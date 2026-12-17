"""meteor_hist.py: the echoes of the last 48 hours with their details on disk, in pages."""
import collections
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import meteor_hist as mh  # noqa: E402

NOW = 1_800_000_000.0


class FakeCounter:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = collections.deque(maxlen=500)

    def detail(self, ts):
        return {"ts": ts, "rows": "AAAA", "n": 1, "echo": {"ts": ts}}

    def audio(self, ts):
        return b"RIFFwav"


def echo(ts, kind="under", snr=15.0, head=None):
    return {"ts": round(ts, 2), "time": "", "dur": 0.3, "snr": snr, "doppler": 0, "drift": 0.0, "kind": kind, "head": head, "det": True}


class HistTest(unittest.TestCase):
    def test_archive_page_detail_prune(self):
        with tempfile.TemporaryDirectory() as d:
            c = FakeCounter()
            a = mh.Archive(c, "C", root=d)
            for i in range(250):                          # one every 10 minutes: ~41 hours
                c.events.append(echo(NOW - 600 * i - 200, "sat" if i % 10 == 0 else "under", 10 + i % 20))
            c.events.append(echo(NOW - 30))               # too new: in the pages from memory, not archived yet
            a.scan(NOW)
            self.assertEqual(len(a.index), 250)
            p = a.page(0, 100, now=NOW)
            self.assertEqual((p["total"], p["pages"], len(p["events"])), (251, 3, 100))
            self.assertEqual(p["events"][0]["ts"], round(NOW - 30, 2))    # newest first, the one in memory too
            self.assertNotIn("hour", p["events"][1])
            self.assertEqual(a.page(2, 100, now=NOW)["events"][-1]["ts"], round(NOW - 600 * 249 - 200, 2))
            self.assertEqual(a.page(0, 100, kind="sat", now=NOW)["total"], 25)
            self.assertEqual(a.page(0, 100, min_snr=29, now=NOW)["total"], 12)
            ts = round(NOW - 1400, 2)
            self.assertEqual(a.detail(ts + 0.004)["echo"]["ts"], ts)     # a float of the page: the nearest
            self.assertEqual(a.audio(ts), b"RIFFwav")
            # the index is read back after a restart
            b = mh.Archive(FakeCounter(), "C", root=d)
            self.assertEqual(b.page(0, 10, now=NOW)["total"], 250)
            # 10 hours later the oldest hours go from the disk and the index
            b.prune(NOW + 10 * 3600)
            left = b.page(0, 500, now=NOW + 10 * 3600)
            self.assertTrue(all(e["ts"] >= NOW + 10 * 3600 - 49 * 3600 for e in left["events"]))
            self.assertLess(left["total"], 250)
            self.assertEqual(len(os.listdir(d)), len({mh.Archive.hour_of(e["ts"]) for e in left["events"]}))

    def test_counts(self):
        with tempfile.TemporaryDirectory() as d:
            c = FakeCounter()
            a = mh.Archive(c, "C", root=d)
            for i in range(30):                           # one every 2 minutes, every third overdense
                c.events.append(echo(NOW - 120 * i - 5, "over" if i % 3 == 0 else "under"))
            c.events.append(echo(NOW - 10, "plane"))     # not a meteor
            a.scan(NOW)
            r = mh.counts(a, 3600, 60, now=NOW)
            self.assertEqual(len(r["under"]), 60)
            self.assertEqual(sum(r["under"]) + sum(r["over"]), 30)
            self.assertEqual(sum(r["over"]), 10)
            self.assertLessEqual(r["t0"], NOW - 3600 + 60)
            self.assertAlmostEqual(r["since"], NOW - 120 * 29 - 5, places=1)
            # 60 MIN: the archived ones and those only in memory, the plane not
            c.events.append(echo(NOW - 20))
            self.assertEqual(a.meteors_since(NOW - 3600), 31)
            # the two younger than ARCHIVE_AFTER_S were only in memory: lost by the restart
            self.assertEqual(mh.Archive(FakeCounter(), "C", root=d).meteors_since(NOW - 3600), 28)

    def test_no_double(self):
        with tempfile.TemporaryDirectory() as d:
            c = FakeCounter()
            a = mh.Archive(c, "C", root=d)
            e = echo(NOW - 500, "sat")
            c.events.extend([e, dict(e, sat={"name": "X"})])   # published twice (before and after the identification)
            a.scan(NOW)
            a.scan(NOW + 20)
            self.assertEqual(len(a.index), 1)
            with open(os.path.join(d, mh.Archive.hour_of(e["ts"]), "index.jsonl"), encoding="utf-8") as f:
                self.assertEqual(len(f.readlines()), 1)


if __name__ == "__main__":
    unittest.main()
