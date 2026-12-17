"""MIC NR (micnr.py) and MIC TX's DEXP in FM: NR lowers a steady room noise and keeps its estimate between
transmissions; DEXP opens in FM within a few dB of the same syllable level as in USB (until 1.4beta4 FM's gate
compared the block's RMS and cut ~11 dB more); the settings accept only the known NR algorithms; the cost.

Run: python -m unittest tests.test_micnr
"""
import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import micnr  # noqa: E402
import mictx  # noqa: E402

FS = 16000
B = 800


def voice(s, db, rng, f0=140):
    t = np.arange(int(s * FS)) / FS
    x = sum(np.sin(2 * np.pi * f0 * k * t + rng.uniform(0, 6.28)) / k ** 0.7 for k in range(2, int(2700 / f0)))
    x = x * np.sin(np.pi * t / s) ** 0.5
    return x / np.max(np.abs(x)) * 10 ** (db / 20)


def pink(n, db, rng):
    w = np.fft.rfft(rng.normal(size=n))
    x = np.fft.irfft(w / np.sqrt(np.arange(len(w)) + 1), n)
    return x / np.sqrt(np.mean(x * x)) * 10 ** (db / 20)


def gate_opens_at(mode):
    """The peak level (dBFS) of the quietest syllable that opens DEXP (-45 dBFS) for most of its length."""
    cfg = dict(mictx.DEFAULTS, dexp_db=-45.0, dexp_depth_db=20.0, preemph=True)
    for db in np.arange(-60, -20, 1.0):
        rng = np.random.default_rng(3)
        s = mictx.build(cfg, FS, mode)
        x = np.concatenate((pink(FS, -75, rng), voice(0.4, db, rng) + pink(int(0.4 * FS), -75, rng)))
        g = []
        for i in range(0, len(x), B):
            mictx.voice(s, x[i:i + B])
            g.append(s["ssb"].gate if s.get("ssb") is not None else s["chain"].gate_gain)
        if np.mean(np.array(g[20:28]) > 0.5) >= 0.75:
            return db
    return None


class TestDexpFm(unittest.TestCase):
    def test_fm_gate_as_ssb(self):
        usb, fm = gate_opens_at("USB"), gate_opens_at("FM")
        self.assertIsNotNone(fm)
        self.assertLessEqual(abs(fm - usb), 4.0, f"USB opens at {usb}, FM at {fm} dBFS")


class TestMicNr(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(7)
        parts = []
        for i in range(8):
            parts += [voice(0.6, -12, rng, 120 + 15 * (i % 4)), np.zeros(int(0.4 * FS))]
        self.clean = np.concatenate(parts)
        self.noise = pink(len(self.clean), -40, rng)

    def _pause_noise_db(self, algo):
        nr = micnr.make(algo, FS, 5)
        y = np.concatenate([nr.process((self.clean + self.noise)[i:i + B]) for i in range(0, len(self.clean), B)])
        # the last pause (the last 0.4 s, minus the 32 ms delay of NR)
        tail = y[-int(0.35 * FS):]
        return 10 * np.log10(np.mean(tail ** 2)) - 10 * np.log10(np.mean(self.noise[-int(0.35 * FS):] ** 2))

    def test_reduces_noise(self):
        for algo in ("dnr", "nr4"):
            self.assertLess(self._pause_noise_db(algo), -6.0, algo)

    def test_keeper_keeps_the_noise(self):
        k = micnr.Keeper()
        a = k.get("dnr", FS, 3)
        a.process(self.clean + self.noise)
        noise = a.noise.copy()
        b = k.get("dnr", FS, 5)
        self.assertIs(a, b)
        self.assertEqual(b.level, 5)
        np.testing.assert_array_equal(b.noise, noise)
        self.assertFalse(np.any(b.pending) or np.any(b.inp))      # no tail of the last over
        self.assertIsNot(k.get("nr4", FS, 3), a)
        self.assertIsNone(k.get("", FS, 3))

    def test_settings(self):
        c = mictx.clean({"nr": "nr4", "nr_level": 6}, mictx.DEFAULTS)
        self.assertEqual((c["nr"], c["nr_level"]), ("nr4", 6.0))
        with self.assertRaises(ValueError):
            mictx.clean({"nr": "rnn"}, mictx.DEFAULTS)
        with self.assertRaises(ValueError):
            mictx.clean({"nr_level": 11}, mictx.DEFAULTS)

    def test_cpu(self):
        x = self.clean + self.noise
        for algo in ("dnr", "nr4"):
            nr = micnr.make(algo, FS)
            t0 = time.process_time()
            for i in range(0, len(x), B):
                nr.process(x[i:i + B])
            share = (time.process_time() - t0) / (len(x) / FS)
            print(f"\nMIC NR {algo}: {share * 100:.2f} % of one core at {FS} Hz, 50 ms blocks")
            self.assertLess(share, 0.05)


if __name__ == "__main__":
    unittest.main()
