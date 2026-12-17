"""SETTINGS › RADIMCOM › AUDIO LATENCY: how old the sound is when the speaker plays it, part by part.

The server stamps every audio block along its way (time.perf_counter, the same clock in all threads):
    t_put   the dongle's samples came (the reader thread put the block into the queue of the receiver)
    t_get   the DSP took it from that queue
    t_dsp   its audio was ready (on_audio)
    t_sent  the /api/audio generator of one listener took it to send it
The page asks GET /api/audio/latency?cid=… about once a second while the block is shown: it gets the stamps of the
last blocks sent to its stream (with the byte position where each ends in that stream) and the server clock, joins
them with the times its own chunks came and are played (static/audiolat.js) and adds the network, its buffer and the
sound card. The first sample of a block is the oldest: it waited the whole block in the dongle, so the block length
counts in full.

Nothing is recorded while no page asks (ACTIVE_S after the last request); then a block costs two perf_counter calls.
"""

import collections
import queue
import threading
import time

ACTIVE_S = 5.0          # stamps are kept this long after the last /api/audio/latency
KEEP = 64               # blocks kept per listener (~4 s)
_RING = 32              # produced blocks waiting to be sent (the listener queues hold 12)

_lock = threading.Lock()
_asked = -1e9           # perf_counter of the last request
_last = (0.0, 0.0)      # (t_put, t_get) of the dongle block the DSP works on now
_made = collections.OrderedDict()    # id(pcm) -> (pcm, t_put, t_get, t_dsp): the pcm kept so its id stays its own
_sent = {}              # cid -> deque of (byte end, bytes, t_put, t_get, t_dsp, t_sent, seconds of audio)


def active():
    return time.perf_counter() - _asked < ACTIVE_S


class StampQueue(queue.Queue):
    """The queue of dongle blocks of the receiver: remembers when each came and when the DSP took it."""

    def _put(self, item):
        self.queue.append((time.perf_counter(), item))

    def _get(self):
        global _last
        t, item = self.queue.popleft()
        _last = (t, time.perf_counter())
        return item


def produced(pcm):
    """on_audio: the audio of the current dongle block is ready."""
    if not active():
        return
    t_put, t_get = _last
    with _lock:
        _made[id(pcm)] = (pcm, t_put, t_get, time.perf_counter())
        while len(_made) > _RING:
            _made.popitem(last=False)


def sent(cid, pcm, end, rate, chans=2):
    """The /api/audio generator of listener cid takes pcm; end = its byte position in that stream after it."""
    if not cid or not pcm or not active():
        return
    with _lock:
        m = _made.get(id(pcm))
        if m is None or m[0] is not pcm:
            return
        d = _sent.get(cid)
        if d is None:
            d = _sent[cid] = collections.deque(maxlen=KEEP)
        d.append((end, len(pcm), m[1], m[2], m[3], time.perf_counter(), len(pcm) / (2 * chans) / rate))


def gone(cid):
    with _lock:
        _sent.pop(cid, None)


def register(app):
    from flask import jsonify, request

    @app.route("/api/audio/latency")
    def api_audio_latency():
        global _asked
        _asked = time.perf_counter()
        cid = request.args.get("cid", "")[:40]
        with _lock:
            blocks = list(_sent.get(cid, ()))
        # [byte end in the stream, bytes, t_put, t_get, t_dsp, t_sent, seconds of audio]
        return jsonify({"now": time.perf_counter(), "blocks": [[e, n, round(a, 6), round(b, 6), round(c, 6), round(d, 6), round(s, 6)]
                                                               for e, n, a, b, c, d, s in blocks]})
