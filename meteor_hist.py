"""GRAVES (meteor.py): HISTORY, every echo of the last KEEP_H hours with its detail and its sound, on disk, in pages.

An echo goes into the archive ARCHIVE_AFTER_S after its start (by then its detail, its fine cells and the satellite /
aircraft found are complete), taken from counter.events. Its detail (the answer of /api/meteors/echo) and its sound go
into one folder per UTC hour:
  data/meteor_hist/<VFO>/YYYYMMDDHH/index.jsonl   one echo per line
                                    <ts>.json.gz   its detail (gzip: ~35 kB instead of ~140 kB)
                                    <ts>.wav       its sound (~35 kB)
Hours older than KEEP_H go (checked every PRUNE_S). The index of the archived echoes is kept in memory for the pages
(GET /api/meteors/hist); a detail is read from disk only when it is opened.

Cost: one thread per VFO that wakes every SCAN_S and only looks at the echoes in memory; ~70 kB written per echo
(~100 echoes an hour: ~350 MB on disk for 48 hours, more in a big shower), ~0.5 kB of index per echo in memory.
"""
import gzip
import json
import os
import shutil
import threading
import time

from paths import data

KEEP_H = 48                             # hours kept (at least: the oldest hour goes when it is wholly older)
ARCHIVE_AFTER_S = 150.0                 # an echo is archived this long after its start
SCAN_S = 10.0
PRUNE_S = 600.0
PAGE_N = 100                            # echoes per page (default)
PAGE_MAX = 500


def kind_ok(e, kind):
    """The filter of the ECHOES table (mtKindOk in app.js)."""
    if kind in ("", "all", None):
        return True
    if kind == "met":
        return e.get("kind") in ("under", "over")
    if kind == "head":
        return bool(e.get("head"))
    return e.get("kind") == kind


class Archive:
    """The archived echoes of one VFO (its counter: meteor.MeteorCounter)."""

    def __init__(self, counter, tag="", root=None, keep_h=KEEP_H):
        self.counter = counter
        self.dir = root or data("meteor_hist", tag or "main")
        self.keep_h = keep_h
        self.lock = threading.Lock()
        self.index = {}                 # ts (2 decimals) -> the echo as archived (+ "hour": its folder)
        self._loaded = False
        self._pruned = 0.0
        self._stop = threading.Event()
        self._thread = None
        self.error = ""

    # ----- where -----
    @staticmethod
    def hour_of(ts):
        return time.strftime("%Y%m%d%H", time.gmtime(ts))

    def _keep_from(self, now):
        """The start of the oldest hour kept (an hour goes when all of it is older than keep_h)."""
        t = now - self.keep_h * 3600
        return t - t % 3600

    def _path(self, e, ext):
        return os.path.join(self.dir, e["hour"], f"{e['ts']:.2f}.{ext}")

    # ----- load, prune -----
    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        idx = {}
        try:
            hours = sorted(os.listdir(self.dir))
        except OSError:
            hours = []
        for h in hours:
            try:
                with open(os.path.join(self.dir, h, "index.jsonl"), encoding="utf-8") as f:
                    for line in f:
                        try:
                            e = json.loads(line)
                            e["hour"] = h
                            idx[round(float(e["ts"]), 2)] = e
                        except (ValueError, KeyError, TypeError):
                            continue        # a line cut by a crash
            except OSError:
                continue
        with self.lock:
            self.index = idx

    def prune(self, now=None):
        now = now or time.time()
        self._pruned = now
        cut = self._keep_from(now)
        keep = self.hour_of(cut)
        try:
            hours = os.listdir(self.dir)
        except OSError:
            hours = []
        for h in hours:
            if len(h) == 10 and h.isdigit() and h < keep:
                shutil.rmtree(os.path.join(self.dir, h), ignore_errors=True)
        with self.lock:
            for ts in [k for k in self.index if k < cut]:
                del self.index[ts]

    # ----- archive -----
    def add(self, echo, detail=None, wav=None):
        """Writes one echo (its detail: the answer of counter.detail, its sound: WAV bytes) -> the archived echo."""
        ts = round(float(echo["ts"]), 2)
        h = self.hour_of(ts)
        e = {k: v for k, v in echo.items() if k != "hour"}
        e.update(ts=ts, det=bool(detail), audio=bool(wav), arch=True)
        d = os.path.join(self.dir, h)
        os.makedirs(d, exist_ok=True)
        if detail:                      # gzip: ~4x smaller (the base64 of the spectrograms)
            tmp = os.path.join(d, f"{ts:.2f}.json.gz.tmp")
            with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
                json.dump(dict(detail, echo=e, audio=bool(wav)), f, separators=(",", ":"))
            os.replace(tmp, os.path.join(d, f"{ts:.2f}.json.gz"))
        if wav:
            with open(os.path.join(d, f"{ts:.2f}.wav"), "wb") as f:
                f.write(wav)
        with open(os.path.join(d, "index.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(e, separators=(",", ":"), ensure_ascii=False) + "\n")
        e["hour"] = h
        with self.lock:
            self.index[ts] = e
        return e

    def scan(self, now=None):
        """Archives the echoes in memory that are ARCHIVE_AFTER_S old and not archived yet."""
        now = now or time.time()
        self._load()
        c = self.counter
        with self.lock:
            have = set(self.index)
        cut = self._keep_from(now)
        with c.lock:
            todo = [dict(e) for e in c.events
                    if cut <= e["ts"] <= now - ARCHIVE_AFTER_S and round(float(e["ts"]), 2) not in have]
        for e in todo:
            if round(float(e["ts"]), 2) in self.index:
                continue                # the same echo twice in the list (published again after an identification)
            self.add(e, c.detail(e["ts"]), c.audio(e["ts"]))
        if now - self._pruned >= PRUNE_S:
            self.prune(now)

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="meteor-hist", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.wait(SCAN_S):
            try:
                if self.counter.events or not self._loaded:
                    self.scan()
                    self.error = ""
            except Exception as x:      # a full disk, a locked file: tried again next time
                self.error = f"meteor history: {x}"

    # ----- read -----
    def _find(self, ts):
        ts = round(float(ts), 2)
        with self.lock:
            e = self.index.get(ts)
            if e is None:
                e = next((v for k, v in self.index.items() if abs(k - ts) < 0.01), None)
        return e

    def detail(self, ts):
        e = self._find(ts)
        if not e or not e.get("det"):
            return None
        for ext, op in (("json.gz", gzip.open), ("json", open)):      # plain .json: the first ones written
            try:
                with op(self._path(e, ext), "rt", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError, EOFError):
                continue
        return None

    def audio(self, ts):
        e = self._find(ts)
        if not e or not e.get("audio"):
            return None
        try:
            with open(self._path(e, "wav"), "rb") as f:
                return f.read()
        except OSError:
            return None

    def meteors_since(self, t):
        """Meteor echoes (underdense, overdense) from t on: the archived ones and those in memory not archived yet
        (the 60 MIN count of the page, right also after a restart). Only the newest part of the index is walked."""
        self._load()
        seen, n = set(), 0
        with self.lock:
            for k in reversed(self.index):          # about in time order; a satellite can be written minutes late
                if k < t - 3600:
                    break
                if k >= t:
                    seen.add(k)
                    n += self.index[k].get("kind") in ("under", "over")
        with self.counter.lock:
            mem = list(self.counter.events)
        for e in mem:
            k = round(float(e["ts"]), 2)
            if k >= t and k not in seen and e.get("kind") in ("under", "over"):
                seen.add(k)
                n += 1
        return n

    def page(self, page=0, n=PAGE_N, kind="all", min_snr=0.0, now=None):
        """One page of the echoes of the last keep_h hours, newest first: the archived ones and those in memory not
        archived yet -> {"events", "page", "pages", "total", "n", "hours"}."""
        now = now or time.time()
        self._load()
        cut = self._keep_from(now)
        with self.lock:
            by = {k: v for k, v in self.index.items() if k >= cut}
        with self.counter.lock:
            mem = list(self.counter.events)
        for e in mem:
            k = round(float(e["ts"]), 2)
            if k >= cut and k not in by:
                by[k] = e
        ev = sorted((e for e in by.values() if kind_ok(e, kind) and float(e.get("snr", 0)) >= min_snr),
                    key=lambda e: e["ts"], reverse=True)
        n = max(1, min(PAGE_MAX, int(n)))
        pages = max(1, -(-len(ev) // n))
        page = max(0, min(pages - 1, int(page)))
        out = [{k: v for k, v in e.items() if k != "hour"} for e in ev[page * n:(page + 1) * n]]
        return {"events": out, "page": page, "pages": pages, "total": len(ev), "n": n, "hours": self.keep_h,
                "since": cut, "error": self.error}


def counts(arch, span_s, bin_s, now=None):
    """Meteor echoes (underdense, overdense) per bin of bin_s over the last span_s, from the archive and the echoes in
    memory not archived yet (STATS › LAST HOUR / LAST DAY) -> {"t0", "bin", "under", "over", "since"}; since: the
    oldest echo known (the archive may be younger than the span)."""
    now = now or time.time()
    arch._load()
    n = max(1, int(round(span_s / bin_s)))
    t1 = now - now % bin_s + bin_s                  # the end of the current bin
    t0 = t1 - n * bin_s
    under, over = [0] * n, [0] * n
    with arch.lock:
        by = dict(arch.index)
    with arch.counter.lock:
        mem = list(arch.counter.events)
    for e in mem:
        by.setdefault(round(float(e["ts"]), 2), e)
    since = min(by) if by else now
    for ts, e in by.items():
        k = e.get("kind")
        if ts >= t0 and k in ("under", "over"):
            i = min(n - 1, int((ts - t0) // bin_s))
            (under if k == "under" else over)[i] += 1
    return {"t0": t0, "bin": bin_s, "under": under, "over": over, "since": since, "now": now}


def register(app, counter, tag):
    """GET /api/meteors/hist?page=&n=&kind=&min=: one page of the last KEEP_H hours (newest first)."""
    from flask import jsonify, request
    hist = counter.hist = Archive(counter, tag)
    hist.start()

    @app.route("/api/meteors/hist")
    def api_meteors_hist():
        a = request.args
        try:
            page, n, mn = int(a.get("page", 0) or 0), int(a.get("n", PAGE_N) or PAGE_N), float(a.get("min", 0) or 0)
        except ValueError:
            return jsonify({"error": "page, n and min must be numbers"}), 400
        return jsonify(hist.page(page, n, a.get("kind", "all"), mn))

    @app.route("/api/meteors/histcounts")
    def api_meteors_histcounts():
        """?span=<s>&bin=<s>: meteor echoes per bin (STATS › LAST HOUR, LAST DAY); span at most KEEP_H hours."""
        try:
            span = min(KEEP_H * 3600.0, max(60.0, float(request.args.get("span", 3600))))
            b = min(span, max(10.0, float(request.args.get("bin", 60))))
        except ValueError:
            return jsonify({"error": "span and bin must be numbers"}), 400
        return jsonify(counts(hist, span, b))
    return hist
