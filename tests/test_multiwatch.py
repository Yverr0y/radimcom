"""MULTIWATCH (multiwatch.py): added demodulators hear their own signal, in their own place of the stereo field."""

import os
import sys
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import multiwatch  # noqa: E402
import sdr  # noqa: E402

FS = 1_536_000.0
S = sdr.READ_SAMPLES
CENTER = 145_000_000.0


class FakeRx:
    def __init__(self, mode, bw):
        self.cfg = {"center_hz": CENTER, "tune_hz": CENTER + 100_000, "mode": mode, "bandwidth": {mode: bw},
                    "squelch": {}}
        self.fs = FS
        self.dec_cutoff = min(10000.0, FS / sdr.DECIM / 3)
        self.scan = types.SimpleNamespace(on=False)
        self.out_of_band = False

    def squelch_level(self, mode):
        return sdr.SQUELCH_OFF


def fm_block(i, carriers, rng):
    t = (np.arange(S) + i * S) / FS
    x = np.zeros(S, np.complex128)
    for off, tone in carriers:
        x += 0.1 * np.exp(1j * (2 * np.pi * off * t + 2500 / tone * np.sin(2 * np.pi * tone * t)))
    x += 0.003 * (rng.standard_normal(S) + 1j * rng.standard_normal(S))
    return x.astype(np.complex64)


def peak_hz(a, rate):
    sp = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    sp[:5] = 0
    return np.argmax(sp) * rate / len(a)


class MultiWatchTest(unittest.TestCase):
    def test_two_demods_left_and_right(self):
        rx = FakeRx("FM", 12500)
        mw = multiwatch.MultiWatch(rx)
        mw.apply({"mw_click": CENTER - 200_000})
        mw.apply({"mw_click": CENTER + 300_000})
        rng = np.random.default_rng(1)
        silent = np.zeros(S // sdr.DECIM, np.float32)
        out = np.concatenate([mw.process(fm_block(i, [(-200_000, 700.0), (300_000, 1500.0)], rng), silent,
                                         "FM", 12500, 0.0, False) for i in range(6)][2:])
        rate = FS / sdr.DECIM
        self.assertAlmostEqual(peak_hz(out[:, 0], rate), 700, delta=15)
        self.assertAlmostEqual(peak_hz(out[:, 1], rate), 1500, delta=15)
        self.assertEqual(mw.pans["main"], 0.0)

    def test_click_mute_solo_remove_limit(self):
        rx = FakeRx("USB", 2700)
        mw = multiwatch.MultiWatch(rx)
        mw.apply({"mw_click": rx.cfg["tune_hz"]})          # on the first demodulator: refused
        self.assertEqual(rx.cfg["mw"]["ch"], [])
        mw.apply({"mw_click": CENTER})
        self.assertTrue(rx.cfg["mw"]["on"])
        mw.apply({"mw_mute": CENTER + 300})
        self.assertTrue(rx.cfg["mw"]["ch"][0]["mute"])
        mw.apply({"mw_solo": CENTER - 200})
        self.assertEqual(rx.cfg["mw"]["solo"], CENTER)
        mw.apply({"mw_click": CENTER + 500})               # near: removed, the solo with it
        self.assertEqual(rx.cfg["mw"]["ch"], [])
        self.assertIsNone(rx.cfg["mw"]["solo"])
        for k in range(multiwatch.MAX + 3):
            mw.apply({"mw_click": CENTER - 500_000 + k * 20_000})
        self.assertEqual(len(rx.cfg["mw"]["ch"]), multiwatch.MAX)

    def test_move_keeps_the_demodulator(self):
        rx = FakeRx("FM", 12500)
        mw = multiwatch.MultiWatch(rx)
        mw.apply({"mw_click": CENTER - 200_000})
        mw.apply({"mw_solo": CENTER - 200_000})
        silent = np.zeros(S // sdr.DECIM, np.float32)
        rng = np.random.default_rng(2)
        mw.process(fm_block(0, [(-200_000, 700.0)], rng), silent, "FM", 12500, 0.0, False)
        d0 = mw.demods[0]
        ident = rx.cfg["mw"]["ch"][0]["id"]
        mw.apply({"mw_move": {"id": ident, "hz": CENTER + 250_000}})
        out = np.concatenate([mw.process(fm_block(i, [(250_000, 1200.0)], rng), silent, "FM", 12500, 0.0, False)
                              for i in range(1, 6)][2:])
        self.assertIs(mw.demods[0], d0)                     # the same Channel: AGC and squelch go on
        self.assertEqual(rx.cfg["mw"]["solo"], CENTER + 250_000)
        self.assertAlmostEqual(peak_hz(out.mean(axis=1), FS / sdr.DECIM), 1200, delta=15)

    def test_off_passes_audio_through(self):
        rx = FakeRx("WFM", 200000)
        mw = multiwatch.MultiWatch(rx)
        rx.cfg["mw"] = {"on": True, "ch": [{"hz": CENTER, "mute": False}], "solo": None}
        a = np.ones(S // sdr.DECIM, np.float32)
        self.assertIs(mw.process(np.zeros(S, np.complex64), a, "WFM", 200000, 0.0, True), a)
        self.assertFalse(mw.info()["ok"])

    def test_parse(self):
        self.assertEqual(multiwatch.parse({"mw_click": "145000000", "mw_on": 1, "mw_solo": None}),
                         {"mw_click": 145e6, "mw_on": True, "mw_solo": None})
        with self.assertRaises(ValueError):
            multiwatch.parse({"mw_mute": "x"})


if __name__ == "__main__":
    unittest.main()
