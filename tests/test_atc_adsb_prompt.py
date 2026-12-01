"""ATC ADS-B prompt (atc.py): callsigns spoken, the aircraft around chosen, the prompt built and its echo dropped."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import atc  # noqa: E402


class AdsbPromptTest(unittest.TestCase):
    def test_spoken(self):
        self.assertEqual(atc.spoken("RYR4KP"), "Ryanair four kilo papa")
        self.assertEqual(atc.spoken("WZZ123 "), "Wizz Air one two three")
        self.assertEqual(atc.spoken("OMABC"), "oscar mike alfa bravo charlie")
        self.assertEqual(atc.spoken(""), "")

    def test_near_calls_order_and_filters(self):
        now = time.time()
        acs = [{"flight": "WZZ123", "dist_km": 80, "ground": False, "last": now},
               {"flight": "RYR4KP", "dist_km": 20, "ground": False, "last": now},
               {"flight": "RYR4KP", "dist_km": 25, "ground": False, "last": now},       # the same one from another VFO
               {"flight": "OMABC", "dist_km": 5, "ground": True, "last": now},          # on the ground: after the airborne
               {"flight": "DLH1", "dist_km": 900, "ground": False, "last": now},        # too far
               {"flight": "AUA2", "dist_km": 10, "ground": False, "last": now - 600},   # not heard for long
               {"flight": "", "dist_km": 1, "ground": False, "last": now}]
        self.assertEqual(atc.near_calls(acs, now), ["Ryanair four kilo papa", "Wizz Air one two three",
                                                     "oscar mike alfa bravo charlie"])

    def test_prompt_and_echo(self):
        s = dict(atc.DEFAULTS, adsb_prompt=True)
        calls = ["Ryanair four kilo papa", "Wizz Air one two three", "Austrian five six"]
        kw, tag, used = atc.transcribe_args(s, calls)
        self.assertEqual(kw["initial_prompt"], "Ryanair four kilo papa, Wizz Air one two three, Austrian five six.")
        self.assertIn("ADS-B prompt 3", tag)
        self.assertFalse(atc.echo_of_prompt("Ryanair four kilo papa", kw, used))       # a pilot saying his callsign
        self.assertFalse(atc.echo_of_prompt("Ryanair four kilo papa descend flight level one two zero", kw, used))
        self.assertTrue(atc.echo_of_prompt("Ryanair four kilo papa, Wizz Air one two three, Austrian five six", kw, used))
        kw, tag, used = atc.transcribe_args(dict(s, adsb_prompt=False), calls)
        self.assertNotIn("initial_prompt", kw)
        self.assertEqual(used, [])

    def test_prompt_fits(self):
        s = dict(atc.DEFAULTS, adsb_prompt=True, prompt_on=True)
        calls = [f"Ryanair {' '.join(['one'] * 5)} {i}" for i in range(100)]
        kw, _, used = atc.transcribe_args(s, calls)
        self.assertLessEqual(len(kw["initial_prompt"]), len(atc.DEFAULT_PROMPT) + 1 + atc.ADSB_PROMPT_MAX)
        self.assertTrue(kw["initial_prompt"].startswith(atc.DEFAULT_PROMPT))
        self.assertTrue(0 < len(used) < 100)
        self.assertFalse(atc.echo_of_prompt("Ryanair one one one one one 0", kw, used))
        self.assertTrue(atc.echo_of_prompt("descend maintain squawk", kw, used))      # still the static prompt's echo


if __name__ == "__main__":
    unittest.main()
