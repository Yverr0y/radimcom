"""WEFAX (radio fax) decoder from the receiver's baseband with automatic format detection.

Signal: FM subcarrier, black = centre - 400 Hz, white = centre + 400 Hz (with USB tuned to the
assigned frequency - 1.9 kHz the centre is at 1900 Hz). Course of a transmission:
  start tone (300 Hz = IOC 576, 675 Hz = IOC 288) -> phasing (lines with a pulse at the start)
  -> image -> stop tone 450 Hz.
Automation: AFC finds the signal centre within ±3 kHz of the tuned frequency, IOC is taken from the start
tone, the line rate (LPM) from autocorrelation and the line start from the phasing pulses. Without the start
tone (turned on in the middle of a transmission) the image starts by itself when the signal has a line periodicity.
AFC VFO (on by default): once the signal is locked, the VFO is retuned so that the centre is at 1900 Hz; the
decoder compensates the retune itself, so the image goes on without a break.
"""
import base64
import math
import os
import struct
import threading
import time
import zlib

import numpy as np

from paths import data
from sdr import lowpass

LPMS = (60, 90, 120, 240)
IOCS = (576, 288)
DEV = 400.0            # Hz, black/white offset from the centre
DEFAULT_CENTER = 1900.0
RATE = 8000.0          # Hz, sample rate after FM demodulation
START_TONES = {300.0: 576, 675.0: 288}
STOP_TONE = 450.0
TONE_BLOCKS = 8        # a tone must last 8 × 0.25 s
SLANT_MAX = 3000.0     # ppm, limit of the slant correction (sample clock error of the SDR)
AFC_VFO_MIN = 25.0     # Hz, AFC retunes the VFO when the signal centre is further than this from 1900 Hz
AFC_VFO_HOLD = 4.0     # s, at most one VFO retune in this time
AFC_VFO_SETTLED = 15.0 # Hz, the fine AFC step must be this small (centre settled) before a VFO retune
SAVE_DIR = data("wefax")
# Assigned frequencies of DWD Pinneberg and Northwood GYA (Royal Navy, UK; 2618.5 kHz mainly at night),
# both 120 LPM, IOC 576.
WEFAX_FREQS = ((3855000, "DWD 3855"), (7880000, "DWD 7880"), (13882500, "DWD 13882"),
               (2618500, "GYA 2618"), (4610000, "GYA 4610"), (8040000, "GYA 8040"), (11086500, "GYA 11086"))


def ioc_width(ioc):
    return int(round(math.pi * ioc))


def png_gray(rows, width):
    """8-bit greyscale PNG without extra libraries."""
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def rotate_right(rows, width):
    """Image turned 90° to the right: column j read from the last line up becomes row j (one pass, no numpy)."""
    flat = b"".join(bytes(r[:width]).ljust(width, b"\x00") for r in reversed(rows))
    return [flat[j::width] for j in range(width)]


class WefaxDecoder:
    def __init__(self, on_event, save_dir=SAVE_DIR, on_retune=None):
        self.on_event = on_event
        self.on_retune = on_retune   # on_retune(old_dial_hz, new_dial_hz): AFC asks for a VFO retune
        self.save_dir = save_dir
        self.enabled = False
        self.afc_vfo = True          # AFC also retunes the VFO (signal centre to 1900 Hz)
        self.afc_shift = None        # Hz, the last VFO correction made by AFC
        self._retune_at = 0.0
        self.lpm_mode = "auto"
        self.ioc_mode = "auto"
        self.slant_ppm = 0.0   # slant correction: the line is longer by this many ppm
        self.lock = threading.Lock()
        self.state = "idle"
        self.lpm = 120
        self.ioc = 576
        self.rows = []
        self.image_id = 0
        self.saved = None
        self._saved_id = None
        self.center = DEFAULT_CENTER
        self.afc_lock = False
        self.lpm_conf = 0.0
        self.dial = None
        self._fs = None
        self._state_at = 0.0

    # ---------- control ----------

    def set_enabled(self, on):
        with self.lock:
            if self.enabled and not on:
                self._finish()
            self.enabled = bool(on)
            self._fs = None
            self.state = "idle"
        self._emit_state()

    def command(self, b):
        """Commands from the web page: action new/phase, lpm_mode, ioc_mode, slant_ppm, afc_vfo, delete."""
        with self.lock:
            if "afc_vfo" in b:
                self.afc_vfo = bool(b["afc_vfo"])
            if "slant_ppm" in b:
                self._set_slant(float(b["slant_ppm"]))
            if "lpm_mode" in b:
                m = str(b["lpm_mode"])
                if m != "auto" and int(m) not in LPMS:
                    raise ValueError("unsupported LPM")
                self.lpm_mode = m
                if m != "auto" and int(m) != self.lpm:
                    self.lpm = int(m)
                    if self.state != "idle":
                        self._start_image("free")
            if "ioc_mode" in b:
                m = str(b["ioc_mode"])
                if m != "auto" and int(m) not in IOCS:
                    raise ValueError("unsupported IOC")
                self.ioc_mode = m
                if m != "auto" and int(m) != self.ioc:
                    self.ioc = int(m)
                    if self.state != "idle":
                        self._start_image("free")
            if b.get("action") == "new" and self._fs:
                self._start_image("free")
            if b.get("action") == "phase" and self._fs and self.state != "idle":
                # Click in the image: the chosen spot becomes the left edge of the following lines.
                x = float(b.get("x", 0)) % 1.0
                self.pos += (x - 1 if x > 0.5 else x) * self._line_len()
            if b.get("action") == "shift":
                self._shift(float(b.get("dx", 0)))
        if "delete" in b:
            self._delete(b["delete"])
        self._emit_state()

    def _delete(self, what):
        """Deletes a saved image (file name) or all of them ("all"). Only wefax_*.png files in the folder."""
        try:
            names = [n for n in os.listdir(self.save_dir) if n.startswith("wefax_") and n.endswith(".png")]
        except OSError:
            names = []
        if what == "all":
            targets = names
        elif isinstance(what, str) and what in names:
            targets = [what]
        else:
            raise ValueError("no such WEFAX image")
        for n in targets:
            try:
                os.remove(os.path.join(self.save_dir, n))
            except OSError:
                pass
            if n == self.saved:
                self.saved = None

    def files(self):
        try:
            names = [n for n in os.listdir(self.save_dir) if n.endswith(".png")]
        except OSError:
            return []
        return sorted(names, reverse=True)[:12]

    def _set_slant(self, ppm):
        """New slant correction. The lines already received are straightened too: line k drifted by
        d px per line against the last one, so it is shifted (circularly) by d × (last - k)."""
        if not math.isfinite(ppm) or abs(ppm) > SLANT_MAX:
            raise ValueError("slant out of range")
        ppm = round(ppm, 1)
        delta, self.slant_ppm = ppm - self.slant_ppm, ppm
        if not self.rows or not delta:
            return
        W, last = len(self.rows[0]), len(self.rows) - 1
        d = delta * 1e-6 * W
        self.rows = [np.roll(np.frombuffer(r, np.uint8), int(round(d * (last - k)))).tobytes()
                     for k, r in enumerate(self.rows)]
        self._resave()
        self.on_event("wefaxreload", {"id": self.image_id})

    def _shift(self, dx):
        """The image dragged sideways by dx of its width (+ = to the right), wrapping round: the lines received so far
        are rolled, the following ones start that much earlier, so the whole image keeps the new alignment. An image
        already saved is saved again."""
        if not math.isfinite(dx):
            raise ValueError("wrong shift")
        dx = (dx + 0.5) % 1.0 - 0.5                 # -0.5 … 0.5 of the width
        if not self.rows or not dx:
            return
        W = len(self.rows[0])
        px = int(round(dx * W))
        if not px:
            return
        self.rows = [np.roll(np.frombuffer(r, np.uint8), px).tobytes() for r in self.rows]
        if self._fs and self.state != "idle":
            self.pos -= px / W * self._line_len()
        self._resave()
        self.on_event("wefaxreload", {"id": self.image_id})

    def _resave(self):
        """The image changed after it was saved (shift, slant): its file is written again."""
        if self._saved_id == self.image_id and self.saved and self.rows:
            try:
                with open(os.path.join(self.save_dir, self.saved), "wb") as f:
                    f.write(png_gray(rotate_right(self.rows, len(self.rows[0])), len(self.rows)))
            except OSError:
                pass

    def info(self):
        return {
            "enabled": self.enabled, "state": self.state, "lpm": self.lpm, "ioc": self.ioc,
            "width": ioc_width(self.ioc), "rows": len(self.rows), "image_id": self.image_id,
            "center_hz": round(self.center), "afc": self.afc_lock, "lpm_mode": self.lpm_mode,
            "ioc_mode": self.ioc_mode, "saved": self.saved, "conf": round(self.lpm_conf, 2),
            "slant_ppm": self.slant_ppm, "files": self.files(),
            "afc_vfo": self.afc_vfo, "afc_shift": self.afc_shift,
            "freqs": WEFAX_FREQS,
        }

    def image_png(self):
        with self.lock:
            if not self.rows:
                return None
            return png_gray(list(self.rows), len(self.rows[0]))

    # ---------- signal processing ----------

    @property
    def n(self):
        """Absolute index of the next sample after the end of the buffer."""
        return self.v0 + len(self.v)

    def _setup(self, fs):
        self._fs = fs
        self.D = max(1, int(round(fs / RATE)))
        self.r = fs / self.D
        self.h = lowpass(1100.0, fs, 129)
        self.hist = np.zeros(len(self.h) - 1, np.complex64)
        self.nco = 0.0
        self.dec_off = 0
        self.zprev = np.complex64(1)
        self.v = np.zeros(0, np.float32)
        self.f = np.zeros(0, np.float32)
        self.v0 = 0
        self.pos = 0.0
        self.tone_cnt = {t: 0 for t in (*START_TONES, STOP_TONE)}
        self.tone_seen = -10 ** 9
        self.next_tone = self.next_lpm = self.next_afc = 0
        self.spec = None
        self.afc_blocks = 0
        self.afc_bad = 0
        self.vote = (None, 0)
        self.weak = 0
        self.nolock = 0
        self.levels_ok = False
        self.phase_rows = []
        self.pending = []
        self.nonphase = 0

    def feed(self, base, fs, dial_hz):
        if not self.enabled:
            return
        with self.lock:
            if fs != self._fs:
                self._setup(fs)
            if dial_hz != self.dial:
                if self.dial is not None and self.afc_lock and abs(dial_hz - self.dial) < 3000:
                    # small retune (AFC VFO or fine tuning by hand): the same signal, only its offset moved
                    self.center -= dial_hz - self.dial
                else:
                    self.afc_lock = False
                    self.afc_shift = None
                self.dial = dial_hz
            self._coarse_afc(base, fs)
            self._demod(base, fs)
            self._fine_afc()
            self._tones()
            self._auto_lpm()
            self._lines()
            keep = int(self.r * 12)
            if len(self.v) > keep:
                cut = len(self.v) - keep
                self.v, self.f, self.v0 = self.v[cut:], self.f[cut:], self.v0 + cut
        if time.time() - self._state_at > 1.0:
            self._emit_state()

    def _demod(self, base, fs):
        n = len(base)
        step = -2 * np.pi * self.center / fs
        mix = np.exp(1j * (self.nco + step * np.arange(n))).astype(np.complex64)
        self.nco = (self.nco + step * n) % (2 * np.pi)
        buf = np.concatenate((self.hist, base * mix))
        self.hist = buf[-(len(self.h) - 1):]
        y = np.convolve(buf, self.h, mode="valid")
        z = y[self.dec_off::self.D]
        self.dec_off += self.D * len(z) - n
        if not len(z):
            return
        zz = np.concatenate(([self.zprev], z))
        self.zprev = z[-1]
        f = (np.angle(zz[1:] * np.conj(zz[:-1])) * (self.r / (2 * np.pi))).astype(np.float32)
        self.f = np.concatenate((self.f, f))
        self.v = np.concatenate((self.v, np.clip((f + DEV) / (2 * DEV), 0, 1)))

    def _coarse_afc(self, base, fs):
        """Without AFC lock: centre = centre of the strongest 900 Hz window within ±3 kHz."""
        if self.afc_lock:
            self.spec = None
            return
        n = len(base)
        p = np.abs(np.fft.fftshift(np.fft.fft(base * np.hanning(n)))) ** 2
        fr = np.fft.fftshift(np.fft.fftfreq(n, 1 / fs))
        sel = np.abs(fr) <= 3000
        p, fr = p[sel], fr[sel]
        self.spec = p if self.spec is None or len(self.spec) != len(p) else 0.85 * self.spec + 0.15 * p
        self.afc_blocks += 1
        if self.afc_blocks % 8:
            return
        win = max(3, int(round(900 / (fs / n))))
        cs = np.convolve(self.spec, np.ones(win), mode="valid")
        k = int(np.argmax(cs))
        if cs[k] / win > 4 * (np.median(self.spec) + 1e-30):
            self.center = float(fr[k + win // 2])

    def _fine_afc(self):
        """Centre from percentiles of the instantaneous frequency (black and white are ±400 Hz)."""
        if self.n < self.next_afc:
            return
        self.next_afc = self.n + int(2 * self.r)
        f = self.f[-int(2 * self.r):]
        if len(f) < self.r:
            return
        # The signal is present when the instantaneous frequency stays within ±600 Hz (noise scatters it
        # over the whole ±4 kHz). Fine tuning only when both levels (black and white) are in the signal.
        present = float(np.mean(np.abs(f) < 600)) > 0.8
        lo, hi = np.percentile(f, [2, 98])
        self.levels_ok = present and 550 < hi - lo < 1600  # 800 Hz + noise at the edges
        self.afc_step = None
        if self.levels_ok:
            self.afc_step = float(lo + hi) / 2      # remaining error of the centre
            self.center += 0.7 * self.afc_step
        self.afc_bad = 0 if present else self.afc_bad + 1
        if present:
            self.afc_lock = True
        elif self.afc_bad >= 2:
            self.afc_lock = False
        self._afc_vfo()

    def _afc_vfo(self):
        """Signal locked (both levels seen) but not at 1900 Hz: asks for a VFO retune by the difference.
        The retune comes back as a new dial in feed(), where the centre is moved by the same amount."""
        if not (self.afc_vfo and self.on_retune and self.levels_ok and self.dial is not None):
            return
        if abs(self.afc_step) > AFC_VFO_SETTLED:
            return                                  # fine AFC is still converging: the centre is not known yet
        shift = round(self.center - DEFAULT_CENTER)
        now = time.time()
        if abs(shift) < AFC_VFO_MIN or now - self._retune_at < AFC_VFO_HOLD:
            return
        self._retune_at = now
        self.afc_shift = shift
        self.on_retune(self.dial, self.dial + shift)

    def _tones(self):
        if self.n < self.next_tone:
            return
        self.next_tone = self.n + int(self.r / 4)
        N = int(self.r)
        if len(self.v) < N:
            return
        x = self.v[-N:] - self.v[-N:].mean()
        X = np.abs(np.fft.rfft(x * np.hanning(N))) ** 2
        fr = np.fft.rfftfreq(N, 1 / self.r)
        tot = X[(fr > 100) & (fr < 1500)].sum() + 1e-12
        for tone in self.tone_cnt:
            hit = x.std() > 0.15 and X[np.abs(fr - tone) < 12].sum() / tot > 0.35
            if hit:
                self.tone_seen = self.n
            self.tone_cnt[tone] = self.tone_cnt[tone] + 1 if hit else 0
            if self.tone_cnt[tone] == TONE_BLOCKS:
                if tone == STOP_TONE:
                    if self.state != "idle":
                        # Lines from the stop tone (1 s window + 2 s confirmation) do not belong in the image.
                        drop = min(len(self.rows), math.ceil(3.0 * self.lpm / 60))
                        del self.rows[len(self.rows) - drop:]
                        self.on_event("wefaxtrim", {"id": self.image_id, "rows": len(self.rows)})
                        self._finish()
                        self.state = "idle"
                        self._emit_state()
                else:
                    self._start_image("phasing", START_TONES[tone])

    def _auto_lpm(self):
        if self.n < self.next_lpm:
            return
        self.next_lpm = self.n + int(2 * self.r)
        start = max(len(self.v) - int(8 * self.r), self.tone_seen + int(0.3 * self.r) - self.v0, 0)
        x = self.v[start:]
        if len(x) < 3 * self.r or self.lpm_mode != "auto" and self.state != "idle":
            return
        x = x - x.mean()
        # WEFAX signal: AFC locked (offset ±400 Hz) and the brightness really changes; otherwise noise or a carrier.
        sig_ok = self.afc_lock and self.levels_ok and x.std() > 0.15
        self.nolock = 0 if self.afc_lock else self.nolock + 1
        scores = {}
        for lpm in LPMS:
            lag = int(round(self.r * 60 / lpm))
            if lag > len(x) - self.r:
                continue
            a, b = x[:-lag], x[lag:]
            scores[lpm] = float(a @ b / (math.sqrt((a @ a) * (b @ b)) + 1e-12))
        if not scores:
            return
        best = max(scores.values())
        # Multiples of the period correlate too: of the almost equally good ones we take the shortest period.
        # With all scores negative (noise) no score reaches 0.85 × best: then the best one itself
        # (an empty max() used to stop the whole receiver of the VFO every few seconds).
        pick = max((l for l, c in scores.items() if c >= 0.85 * best), default=max(scores, key=scores.get))
        if self.lpm_mode != "auto":
            pick = int(self.lpm_mode)
        self.lpm_conf = best
        self.weak = self.weak + 1 if best < 0.3 else 0
        same = self.vote[0] == pick
        self.vote = (pick, self.vote[1] + 1 if same else 1)
        if self.state == "idle":
            if sig_ok and best > 0.7 and self.vote[1] >= 3:
                self.lpm = pick
                self._start_image("free")
        elif self.state == "phasing":
            # After alignment (16 lines) the LPM is not changed any more: the window would catch the transition into the image.
            if best > 0.5 and pick != self.lpm and self.lpm_mode == "auto" and len(self.phase_rows) < 16:
                self.lpm = pick
                self.phase_rows, self.pending = [], []
        elif self.state == "rx":
            # After a proper start and phasing the format is known, we only watch for the end of the signal.
            if self.weak >= 15 or self.nolock >= 10:
                self._finish()
                self.state = "idle"
        else:
            if sig_ok and best > 0.7 and pick != self.lpm and self.vote[1] >= 3:
                self.lpm = pick
                self._start_image("free")
            elif self.weak >= 15 or self.nolock >= 5:  # the signal disappeared or has no line structure
                self._finish()
                self.state = "idle"

    def _line_len(self):
        return self.r * 60 / self.lpm * (1 + self.slant_ppm * 1e-6)

    def _lines(self):
        if self.state == "idle":
            self.pos = float(self.n)
            return
        L = self._line_len()
        W = ioc_width(self.ioc)
        if self.pos < self.v0:
            self.pos += math.ceil((self.v0 - self.pos) / L) * L
        if self.pos + L > self.n:
            return
        cs = np.concatenate(([0.0], np.cumsum(self.v, dtype=np.float64)))
        grid = np.arange(len(cs))
        while self.pos + L <= self.n:
            # Mean of the samples within each pixel (integral via a cumulative sum).
            edges = self.pos - self.v0 + np.arange(W + 1) * (L / W)
            row = np.diff(np.interp(edges, grid, cs)) / (L / W)
            self.pos += L
            self._row(np.clip(row * 255 + 0.5, 0, 255).astype(np.uint8))

    def _row(self, row):
        if self.state == "phasing":
            self.phase_rows.append(row.astype(np.float32) / 255)
            k = len(self.phase_rows)
            if k in (8, 16):
                self._align()
                return
            if k > 16:
                W = len(row)
                # Smoothing, so noise (at 240 LPM ~1 sample per pixel) does not look like image content.
                k = max(3, W // 100)
                r = np.convolve(self.phase_rows[-1], np.ones(k) / k, mode="same")
                rest = r[int(0.1 * W):-k]
                is_phase = rest.std() < 0.12 and abs(r[:int(0.04 * W)].mean() - rest.mean()) > 0.35
                self.nonphase = 0 if is_phase else self.nonphase + 1
                self.pending = [] if is_phase else self.pending + [row]
                if self.nonphase < 2 and k < 90:
                    return
                self.state = "rx"
                rows, self.pending = self.pending or [row], []
                for r in rows:
                    self._add_row(r)
                self._emit_state()
            return
        self._add_row(row)

    def _add_row(self, row):
        self.rows.append(row.tobytes())
        self.on_event("wefaxrow", {"id": self.image_id, "row": base64.b64encode(row.tobytes()).decode()})

    def _align(self):
        """Phasing: the pulse at the start of the line is moved to the left edge."""
        prof = np.mean(self.phase_rows[-8:], axis=0)
        W = len(prof)
        d = np.abs(prof - np.median(prof))
        k = max(3, W // 50)
        ds = np.convolve(np.concatenate((d[-k:], d, d[:k])), np.ones(k) / k, mode="same")[k:-k]
        shift = int(np.argmax(ds)) / W - 0.025
        if shift > 0.5:
            shift -= 1
        self.pos += shift * self._line_len()

    def _start_image(self, state, ioc=None):
        self._finish()
        if self.ioc_mode != "auto":
            self.ioc = int(self.ioc_mode)
        elif ioc:
            self.ioc = ioc
        if self.lpm_mode != "auto":
            self.lpm = int(self.lpm_mode)
        self.rows = []
        self.image_id += 1
        self.state = state
        self.phase_rows, self.pending, self.nonphase = [], [], 0
        self.weak = 0
        self.pos = float(self.n)
        self.on_event("wefaxnew", {"id": self.image_id, "width": ioc_width(self.ioc)})
        self._emit_state()

    def _finish(self):
        """Saves the finished image (at least 30 lines) to the wefax/ folder, turned 90° to the right."""
        if len(self.rows) < 30 or self._saved_id == self.image_id:
            return
        os.makedirs(self.save_dir, exist_ok=True)
        name = time.strftime("wefax_%Y%m%d_%H%M%S.png")
        with open(os.path.join(self.save_dir, name), "wb") as f:
            f.write(png_gray(rotate_right(self.rows, len(self.rows[0])), len(self.rows)))
        self.saved = name
        self._saved_id = self.image_id

    def _emit_state(self):
        self._state_at = time.time()
        self.on_event("wefaxstate", self.info())
