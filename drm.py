"""DRM mode: Digital Radio Mondiale (DRM30: LW, MW and HF broadcasting) with Dream (lib\\drm\\dream.exe).

Dream (Volker Fischer, Alexander Kurpiers, Julian Cable and others, GPLv2+, https://sourceforge.net/projects/drm/)
does the whole receiver: OFDM sync, channel estimation, FAC / SDC / MSC, multi-level decoding and the audio codec
(AAC + SBR + PS through FAAD2). It runs as a separate process, one per VFO, built with our patch
(installer\\build_drm.sh, installer\\dream_radimcom.patch):

    channel baseband (fs / DECIM, the tuned frequency at 0 Hz) --polyphase resampler--> 48 kHz I/Q, S16
        --> dream stdin  (-c 6: I/Q with the DRM signal centred at 0 Hz)
    dream stdout --48 kHz S16 stereo--> resampler --> VFO audio (in place of the demodulator)
    dream stderr --one JSON line every 0.5 s--> state (sync, SNR, robustness mode, services, text message)

Dream 2.1.1 does not decode xHE-AAC (audio coding 11 of the newer DRM standard, used by some stations since 2020):
the patch reports it ("xhe"), and the page says so instead of staying silent without a reason.
Without a signal Dream writes no audio: the VFO is silent.
"""
import collections
import json
import os
import queue
import subprocess
import threading
import time
from fractions import Fraction

import numpy as np

from paths import BASE, data

EXE = os.path.join(BASE, "lib", "drm", "dream.exe")
NOT_INSTALLED = "DRM decoder is not installed: lib\\drm\\dream.exe is missing (installer\\build_drm.sh builds it)"
RATE = 48000              # Dream: signal and audio sample rate
DRM_BW = 10000.0          # channel width of the DRM mode (most DRM30 stations; 20 kHz ones lose only the edges' SNR)
INPUT_RMS = 2500.0        # slow AGC: RMS of the I/Q sent to Dream (int16; peaks of OFDM ~4x RMS stay under 32767)
AGC_ALPHA = 0.05          # per block (~10 blocks / s): ~2 s time constant, OFDM channel estimation follows it easily
PREBUFFER_S = 0.4         # audio collected before playing (Dream gives it in 400 ms frames)
OUTPUT_MAX_S = 3.0        # more than this in the buffer (clock drift): drop to PREBUFFER_S
RESTART_S = 5.0           # dream ended by itself: the next start not sooner
RETUNE_HZ = 2000          # a retune by more than this restarts Dream (another station: fresh acquisition, no old audio)
STATE_STALE_S = 3.0       # no state line for this long: Dream hangs or does not get samples
MAX_HISTORY = 300         # stations / text messages kept for the DRM tab
DREAM_IF_HZ = 6000.0      # Dream's VIRTUAL_INTERMED_FREQ: its "dc" minus this = the offset of the DRM signal from the tuning


class PolyResampler:
    """Rational polyphase resampler (complex, mono) that continues from block to block.
    y[m] = sum_k h[p + k*up] * x[j - k],  j = m*down // up,  p = m*down % up.
    Stereo goes through it as L + jR (the filter is real)."""

    def __init__(self, rate_in, rate_out, taps_per_phase=24):
        from scipy.signal import firwin
        fr = Fraction(int(round(rate_out)), int(round(rate_in))).limit_denominator(2000)
        self.up, self.down = fr.numerator, fr.denominator
        self.k = taps_per_phase
        h = firwin(self.k * self.up, 0.9 / max(self.up, self.down)) * self.up
        self.hp = h.reshape(self.k, self.up).T.astype(np.complex64)      # hp[p, k] = h[p + k*up]
        self.hist = np.zeros(self.k - 1, np.complex64)
        self.n_in = 0             # input samples consumed so far
        self.m = 0                # index of the next output sample

    def run(self, x):
        if self.up == self.down == 1:
            return x.astype(np.complex64)
        buf = np.concatenate((self.hist, x.astype(np.complex64)))
        offset = self.n_in - (self.k - 1)                    # global index of buf[0]
        total = self.n_in + len(x)
        m_end = (total * self.up + self.down - 1) // self.down
        ms = np.arange(self.m, m_end, dtype=np.int64)
        j = ms * self.down // self.up
        p = ms * self.down % self.up
        idx = (j - offset)[:, None] - np.arange(self.k)[None, :]
        y = np.einsum("mk,mk->m", buf[idx], self.hp[p])
        self.hist = buf[-(self.k - 1):]
        self.n_in, self.m = total, m_end
        return y


class _Session:
    """One running dream.exe."""

    def __init__(self, proc, tune_hz):
        self.proc = proc
        self.tune_hz = tune_hz
        self.q = queue.Queue(maxsize=30)     # ~3 s of input blocks
        self.stop = False


class DrmDecoder:
    def __init__(self, on_event=None):
        self.on_event = on_event      # on_event("drm", record): a station heard (label / text changed), for the log
        self.enabled = False
        self.error = None
        self.lock = threading.Lock()
        self.session = None
        self.starting = False
        self.next_start = 0.0
        self.dropped = 0
        self.state = {}               # the last JSON line of Dream
        self.state_t = 0.0
        self.tune_hz = 0
        self.out_lock = threading.Lock()
        self.fs = 0.0
        self.to_input = None
        self.to_output = None
        self.gain = None
        self.out = np.zeros((0, 2), np.float32)
        self.playing = False
        self.heard = None             # (label, text) last reported by on_event
        self.history = collections.deque(maxlen=MAX_HISTORY)   # stations and their text messages, newest last

    # ---------- control ----------

    def set_enabled(self, on):
        on = bool(on)
        with self.lock:
            if on == self.enabled:
                return
            self.enabled = on
            self.error = None
            self.next_start = 0.0
            self._stop()

    def info(self):
        """State for the page: Dream's last line (empty when stale) + our own fields."""
        t = time.time()
        st = dict(self.state) if t - self.state_t < STATE_STALE_S else {}
        return dict(st, enabled=self.enabled, installed=os.path.exists(EXE), error=self.error,
                    running=self.session is not None, dropped=self.dropped)

    def status(self):
        """For app.state(): the DRM state only while the mode is on (the status goes out 5x a second)."""
        return {"drm": self.info() if self.enabled else None}

    def clear(self):
        self.history.clear()

    # ---------- samples from the receiver thread ----------

    def process(self, base, n, fs, tune_hz):
        """base: channel baseband (complex, rate fs, the tuned frequency at 0 Hz). Returns n samples of float32
        stereo audio (Dream's decoded sound, or silence)."""
        if not self.enabled:
            return np.zeros((n, 2), np.float32)
        if fs != self.fs:
            self._set_rate(fs)
        s = self.session
        if s is not None and abs(tune_hz - s.tune_hz) > RETUNE_HZ:
            with self.lock:
                if self.session is s:
                    self.next_start = 0.0
                    self._stop()
            s = None
        self.tune_hz = tune_hz
        if s is None:
            self._start_later()
        else:
            x = self.to_input.run(base)
            rms = float(np.sqrt(np.mean(x.real ** 2 + x.imag ** 2) / 2)) if len(x) else 0.0
            if rms > 0:
                g = INPUT_RMS / rms
                self.gain = g if self.gain is None else self.gain * (g / self.gain) ** AGC_ALPHA
            iq = np.empty(2 * len(x), np.float32)
            iq[0::2], iq[1::2] = x.real, x.imag
            pcm = np.clip(iq * (self.gain or 1.0), -32767, 32767).astype("<i2")
            try:
                s.q.put_nowait(pcm.tobytes())
            except queue.Full:
                self.dropped += 1
        return self._pop(n)

    def _set_rate(self, fs):
        with self.out_lock:
            self.fs = fs
            self.to_input = PolyResampler(fs, RATE)
            self.to_output = PolyResampler(RATE, fs)
            self.out = self.out[:0]
            self.playing = False

    def _pop(self, n):
        with self.out_lock:
            have = len(self.out)
            if not self.playing:
                if have < n + PREBUFFER_S * self.fs:
                    return np.zeros((n, 2), np.float32)
                self.playing = True
            if have >= n:
                y, self.out = self.out[:n], self.out[n:]
                return y
            y = np.concatenate((self.out, np.zeros((n - have, 2), np.float32)))
            self.out = self.out[:0]
            self.playing = False
            return y

    def _push_audio(self, data):
        x = np.frombuffer(data, "<i2").astype(np.float32).reshape(-1, 2) / 32768
        with self.out_lock:
            if self.to_output is None or not len(x):
                return
            z = self.to_output.run(x[:, 0] + 1j * x[:, 1])
            y = np.stack((z.real, z.imag), axis=1).astype(np.float32)
            self.out = np.concatenate((self.out, y))
            if len(self.out) > OUTPUT_MAX_S * self.fs:
                self.out = self.out[-int(PREBUFFER_S * self.fs):]

    # ---------- process ----------

    def _start_later(self):
        now = time.time()
        with self.lock:
            if self.starting or not self.enabled or now < self.next_start or self.session:
                return
            self.starting = True
            self.next_start = now + RESTART_S
        threading.Thread(target=self._start, name="drm-start", daemon=True).start()   # not in the receiver thread

    def _start(self):
        try:
            if not os.path.exists(EXE):
                self.error = NOT_INSTALLED
                return
            work = data("drm")            # Dream may write its dream.ini / logs into its working folder
            os.makedirs(work, exist_ok=True)
            cmd = [EXE, "-c", "6", "--sigsrate", str(RATE), "--audsrate", str(RATE), "-I", "-", "-O", "-"]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=work, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            s = _Session(proc, self.tune_hz)
            with self.lock:
                self.session = s
                self.error = None
                self.gain = None
                if not self.enabled:           # switched off in the meantime
                    self._stop()
                    return
            for target, name in ((self._writer, "in"), (self._audio, "audio"), (self._reader, "state")):
                threading.Thread(target=target, args=(s,), name=f"drm-{name}", daemon=True).start()
        except OSError as e:
            self.error = f"cannot start dream: {e}"
        finally:
            self.starting = False

    def _stop(self):
        """Called with self.lock held."""
        s, self.session = self.session, None
        if s:
            s.stop = True
            try:
                s.proc.kill()
            except OSError:
                pass
        self.state, self.state_t, self.heard = {}, 0.0, None
        with self.out_lock:
            self.out = self.out[:0]
            self.playing = False

    def _writer(self, s):
        while not s.stop:
            try:
                block = s.q.get(timeout=1)
            except queue.Empty:
                continue
            try:
                s.proc.stdin.write(block)
                s.proc.stdin.flush()
            except (OSError, ValueError):
                return

    def _audio(self, s):
        while not s.stop:
            try:
                data_ = s.proc.stdout.read1(19200) if hasattr(s.proc.stdout, "read1") else s.proc.stdout.read(4800)
            except (OSError, ValueError):
                return
            if not data_:
                return
            if s.stop:
                return
            self._push_audio(data_[:len(data_) & ~3])

    def _reader(self, s):
        for raw in s.proc.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("{"):
                continue                  # Dream's own messages (FAAC / Opus not found …)
            try:
                st = json.loads(line)
            except ValueError:
                continue
            if s.stop:
                break
            if st.get("dc") is not None:      # Dream's DC frequency = its virtual IF + the offset of the signal
                st["offset_hz"] = round(st["dc"] - DREAM_IF_HZ, 1)
            self.state, self.state_t = st, time.time()
            try:
                self._heard(st, s.tune_hz)
            except Exception:
                pass                      # the log must never stop the decoder
        with self.lock:
            if self.session is s and self.enabled:
                self.error = f"dream ended (code {s.proc.poll()})"
                self._stop()

    def _heard(self, st, tune_hz):
        """A station decoded (its label, then each new text message): one event for the daily log."""
        svc = selected_service(st)
        if not svc or not svc.get("label") or st.get("fac") != "O":
            return
        key = (svc["label"], svc.get("text", ""))
        if key == self.heard:
            return
        if (self.heard is None or self.heard[0] != key[0]) and not st.get("snr"):
            return                        # a new station: logged once Dream has its SNR (the first lines have 0)
        first = self.heard is None or self.heard[0] != key[0]
        self.heard = key
        rec = {"t": round(time.time(), 1), "freq_hz": tune_hz, "label": svc["label"], "id": svc.get("id"),
               "text": svc.get("text", ""), "new": first, "snr": st.get("snr"), "mode": st.get("mode"),
               "bw": st.get("bw"), "codec": svc.get("codec"), "kbps": svc.get("kbps"), "lang": svc.get("lang"),
               "country": svc.get("country")}
        self.history.append(rec)
        if self.on_event:
            self.on_event("drm", rec)


def register(app, dec):
    """/api/drm: GET = the state + the stations heard (DRM tab), POST {clear: true} empties the list."""
    from flask import jsonify, request

    @app.route("/api/drm", methods=["GET"])
    def api_drm():
        return jsonify(dict(dec.info(), history=list(dec.history)))

    @app.route("/api/drm", methods=["POST"])
    def api_drm_cmd():
        body = request.get_json(force=True, silent=True) or {}
        if body.get("clear"):
            dec.clear()
        return jsonify(dict(dec.info(), history=list(dec.history)))


def log_line(rec):
    """A line of the daily DRM log: the station when first decoded, then each new text message."""
    head = f"{rec['freq_hz'] / 1e6:.4f} MHz {rec['label']}"
    if rec["new"]:
        snr = f" SNR {rec['snr']:.1f} dB" if rec.get("snr") is not None else ""
        return (f"{head} | mode {rec.get('mode') or '?'} {rec.get('bw') or '?'} kHz{snr} | {rec.get('codec') or '?'} "
                f"{rec.get('kbps') or 0:.1f} kbps | {rec.get('lang') or ''} {rec.get('country') or ''}".rstrip()
                + (f" | {rec['text']}" if rec["text"] else ""))
    return f"{head} | {rec['text']}"


def selected_service(st):
    """The audio service Dream plays (the selected one, else the first audio service)."""
    svcs = st.get("svc") or []
    sel = st.get("sel")
    for s in svcs:
        if s.get("i") == sel and s.get("audio"):
            return s
    return next((s for s in svcs if s.get("audio")), None)
