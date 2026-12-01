"""drm.py: the polyphase resampler, the service choice and the log line (Dream itself is not run here)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import drm  # noqa: E402


class ResamplerTest(unittest.TestCase):
    def test_blocks_equal_one_run(self):
        """Any block split gives the same output as one long block (the state carries over)."""
        rng = np.random.default_rng(1)
        x = (rng.standard_normal(20000) + 1j * rng.standard_normal(20000)).astype(np.complex64)
        whole = drm.PolyResampler(32000, 48000).run(x)
        r = drm.PolyResampler(32000, 48000)
        parts, i = [], 0
        for n in (1, 7, 333, 3200, 5000, 11459):
            parts.append(r.run(x[i:i + n]))
            i += n
        np.testing.assert_allclose(np.concatenate(parts), whole, atol=1e-5)
        self.assertEqual(len(whole), 30000)

    def test_tone_kept(self):
        """A 3 kHz complex tone at 37.5 kHz comes out at 48 kHz with unit amplitude and the same frequency."""
        fs = 37500
        t = np.arange(37500) / fs
        y = drm.PolyResampler(fs, 48000).run(np.exp(2j * np.pi * 3000 * t).astype(np.complex64))[2000:-100]
        self.assertAlmostEqual(float(np.abs(y).mean()), 1.0, delta=0.01)
        f = np.angle(np.mean(y[1:] * np.conj(y[:-1]))) * 48000 / (2 * np.pi)
        self.assertAlmostEqual(f, 3000, delta=1)

    def test_down(self):
        """48 kHz stereo (as L + jR) down to 32 kHz: the length follows the ratio."""
        y = drm.PolyResampler(48000, 32000).run(np.ones(4800, np.complex64))
        self.assertEqual(len(y), 3200)


class StateTest(unittest.TestCase):
    def test_selected_service(self):
        st = {"sel": 1, "svc": [{"i": 0, "audio": 1, "label": "A"}, {"i": 1, "audio": 0, "label": "data"}]}
        self.assertEqual(drm.selected_service(st)["label"], "A")      # the selected one is data: the first audio
        st["sel"] = 0
        self.assertEqual(drm.selected_service(st)["label"], "A")
        self.assertIsNone(drm.selected_service({"svc": []}))

    def test_log_line(self):
        rec = {"freq_hz": 6095000, "label": "DW DRM", "new": True, "snr": 20.1, "mode": "B", "bw": 10, "codec": "AAC",
               "kbps": 20.88, "lang": "English", "country": "de", "text": ""}
        self.assertEqual(drm.log_line(rec), "6.0950 MHz DW DRM | mode B 10 kHz SNR 20.1 dB | AAC 20.9 kbps | English de")
        rec.update(new=False, text="News")
        self.assertEqual(drm.log_line(rec), "6.0950 MHz DW DRM | News")

    def test_off_is_silent(self):
        d = drm.DrmDecoder()
        y = d.process(np.zeros(3200, np.complex64), 3200, 32000, 6095000)
        self.assertEqual(y.shape, (3200, 2))
        self.assertFalse(y.any())
        self.assertIsNone(d.session)                 # nothing started while the mode is off
        self.assertEqual(d.status(), {"drm": None})


if __name__ == "__main__":
    unittest.main()
