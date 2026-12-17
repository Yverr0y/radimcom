"""Tests of SETTINGS › CALENDAR (hamcal.py): the date rules of the contests, the solar longitude and shower peaks,
the WA7BNM parser (a small copy of its 12-month page layout), the SZR iCal parser (hamradio.sk, its own escaping) and
the merge of the rules with SZR and WA7BNM entries.

Run: python -m unittest tests.test_hamcal
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hamcal  # noqa: E402

U = dt.timezone.utc
WA_SAMPLE = """
<tr><td class="blightblue twhite" colspan="2"><strong>December 2026</strong></td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=204">+</a></span> OK DX RTTY Contest</td><td>0000Z-2400Z, Dec 19</td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=9">+</a></span> Year End Sprint</td><td>2200Z, Dec 31 to 0200Z, Jan 1</td></tr>
<tr><td class="blightblue twhite" colspan="2"><strong>January 2027</strong></td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=1">+</a></span> AGCW VHF/UHF Contest</td><td>1400Z-1700Z, Jan 1 (144) and<br/>&nbsp; 1700Z-1800Z, Jan 1 (432)</td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=2">+</a></span> Some Local Party</td><td>0600 local, Jan 2 to 2359 local, Jan 3</td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=3">+</a></span> No Time At All</td><td>&nbsp;</td></tr>
<tr><td><span class="expandlink"><a target="contestdetails" href="contestdetails.php?ref=206">+</a></span> 9A DX Contest</td><td>1400Z, Dec 19 to 1400Z, Dec 20</td></tr>
"""
# as hamradio.sk sends it: CRLF, the line break in DESCRIPTION escaped twice
SZR_KV = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nDTSTART:20261219T000000Z\r\nDTEND:20261220T000000Z\r\n"
          "SUMMARY:OK DX RTTY Contest (RTTY)\r\nDESCRIPTION:Mód: RTTY\\\\nTrvanie: 24 hod.\\\\nČasy sú v UTC.\r\nEND:VEVENT\r\n"
          "BEGIN:VEVENT\r\nUID:b\r\nDTSTART:20261219T140000Z\r\nDTEND:20261220T140000Z\r\n"
          "SUMMARY:Croatian DX Contest (CW/SSB)\r\nDESCRIPTION:Mód: CW/SSB\r\nEND:VEVENT\r\n"
          "BEGIN:VEVENT\r\nUID:c\r\nDTSTART:20270109T050000Z\r\nDTEND:20270109T070000Z\r\n"
          "SUMMARY:OM Activity Contest (CW/SSB)\r\nEND:VEVENT\r\n"
          "BEGIN:VEVENT\r\nUID:d\r\nDTSTART;VALUE=DATE:20270314\r\nDTEND;VALUE=DATE:20270316\r\n"
          "SUMMARY:DIG QSO Party (SSB)\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
SZR_VKV = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:20261220T080000Z\r\nDTEND:20261220T110000Z\r\n"
           "SUMMARY:Prevádzkový aktív VKV / VKV Provozní aktiv (OM\\, OK)\r\n"
           "DESCRIPTION:Organizátor: OM\\, OK\\\\nPásmo: 144 MHz – 76 GHz\\\\nČasy sú v UTC.\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def prep(items):
    """What OnlineSource.get adds to the parsed items."""
    for it in items:
        it["tok"], it["key"], it["weekly"] = hamcal._tok(it["name"]), hamcal._norm(it["name"]), False
    return items


class Rules(unittest.TestCase):
    def test_full_weekends(self):
        # 2027: WA7BNM dates of the same contests
        self.assertEqual(hamcal._anchor(2027, 11, "fw2"), dt.date(2027, 11, 13))     # OK/OM DX CW
        self.assertEqual(hamcal._anchor(2027, 4, "fw2"), dt.date(2027, 4, 10))       # OK/OM DX SSB
        self.assertEqual(hamcal._anchor(2027, 10, "fw-1"), dt.date(2027, 10, 30))    # CQ WW SSB
        self.assertEqual(hamcal._anchor(2027, 11, "fw-1"), dt.date(2027, 11, 27))    # CQ WW CW
        self.assertEqual(hamcal._anchor(2027, 9, "fw-1"), dt.date(2027, 9, 25))      # CQ WW RTTY
        self.assertEqual(hamcal._anchor(2027, 3, "fw3"), dt.date(2027, 3, 20))       # Russian DX
        self.assertEqual(hamcal._anchor(2027, 6, "fw3"), dt.date(2027, 6, 19))       # IARU R1 50 MHz
        # a month starting on Sunday: the 1st is not a full weekend (May 2027: Sat 1 + Sun 2 is; Aug 2026: Sat 1, Sun 2)
        self.assertEqual(hamcal._anchor(2026, 8, "fw1"), dt.date(2026, 8, 1))
        # a month ending on Saturday: that Saturday is not a full weekend (July 2027 ends on Saturday 31)
        self.assertEqual(hamcal._anchor(2027, 7, "fw-1"), dt.date(2027, 7, 24))

    def test_nth_weekday(self):
        self.assertEqual(hamcal._anchor(2026, 12, "sat3"), dt.date(2026, 12, 19))    # OK DX RTTY (WA7BNM)
        self.assertEqual(hamcal._anchor(2027, 12, "sat3"), dt.date(2027, 12, 18))
        self.assertEqual(hamcal._anchor(2027, 8, "sat1"), dt.date(2027, 8, 7))       # EU HF Championship
        self.assertEqual(hamcal._anchor(2027, 1, "sun-1"), dt.date(2027, 1, 31))
        self.assertIsNone(hamcal._anchor(2027, 2, "sun5"))
        self.assertEqual(hamcal._anchor(2027, 2, "d14"), dt.date(2027, 2, 14))

    def test_occurrence_utc_and_day_offset(self):
        r = next(x for x in hamcal.RULES if x["name"] == "CQ 160-Meter Contest, CW")
        occ = hamcal.occurrences(r, dt.datetime(2027, 1, 1, tzinfo=U), dt.datetime(2027, 2, 15, tzinfo=U))
        self.assertEqual(occ, [(dt.datetime(2027, 1, 29, 22, tzinfo=U), dt.datetime(2027, 1, 31, 22, tzinfo=U))])
        r = next(x for x in hamcal.RULES if x["name"] == "ARRL 160-Meter Contest")
        (s, e), = hamcal.occurrences(r, dt.datetime(2026, 12, 1, tzinfo=U), dt.datetime(2026, 12, 31, tzinfo=U))
        self.assertEqual((s, e), (dt.datetime(2026, 12, 4, 22, tzinfo=U), dt.datetime(2026, 12, 6, 16, tzinfo=U)))

    def test_running_occurrence_kept(self):
        r = {"name": "x", "months": [12], "when": "fw2", "start": "00:00", "hours": 48}
        occ = hamcal.occurrences(r, dt.datetime(2026, 12, 13, 10, tzinfo=U), dt.datetime(2027, 1, 1, tzinfo=U))
        self.assertEqual(occ[0][0], dt.datetime(2026, 12, 12, tzinfo=U))

    def test_one_off_date(self):
        r = {"name": "x", "date": "2027-05-01", "start": "14:00", "hours": 3}
        occ = hamcal.occurrences(r, dt.datetime(2027, 1, 1, tzinfo=U), dt.datetime(2028, 1, 1, tzinfo=U))
        self.assertEqual(occ, [(dt.datetime(2027, 5, 1, 14, tzinfo=U), dt.datetime(2027, 5, 1, 17, tzinfo=U))])

    def test_weekend(self):
        for day, sat in ((14, 19), (18, 19), (19, 19), (20, 19), (21, 26)):     # Mon 14 Dec 2026 … Mon 21
            a, b = hamcal.weekend_of(dt.datetime(2026, 12, day, 12, tzinfo=U))
            self.assertEqual((a, b), (dt.datetime(2026, 12, sat, tzinfo=U), dt.datetime(2026, 12, sat + 2, tzinfo=U)))


class Sun(unittest.TestCase):
    def of_date(self, t):
        T = (t.timestamp() / 86400 + 2440587.5 - 2451545.0) / 36525
        return (hamcal.sol_long(t) + 1.397 * T + 180) % 360 - 180

    def test_equinox_solstice(self):
        # March equinox 2027-03-20 20:24 UTC (2026: 14:46), December solstice 2026-12-21 20:50 UTC (apparent λ 0° / 270° of date)
        self.assertAlmostEqual(self.of_date(dt.datetime(2027, 3, 20, 20, 24, tzinfo=U)), 0, delta=0.02)
        self.assertAlmostEqual(self.of_date(dt.datetime(2026, 12, 21, 20, 50, tzinfo=U)), -90, delta=0.02)

    def test_quadrantids_2025(self):
        # IMO 2025 calendar: Quadrantids maximum January 3, 15h UT (λ⊙ = 283.15°)
        t = hamcal.time_of_long(283.15, hamcal._guess(283.15, 2024))
        self.assertLess(abs((t - dt.datetime(2025, 1, 3, 15, tzinfo=U)).total_seconds()), 3600)

    def test_meteor_list(self):
        now = dt.datetime(2026, 12, 13, 12, tzinfo=U)
        sh = hamcal.meteors(48.9, now)
        codes = [s["code"] for s in sh]
        self.assertEqual(codes[0], "HYD")              # still active, peak Dec 9 behind (end Dec 20)
        self.assertIn("GEM", codes)
        gem = next(s for s in sh if s["code"] == "GEM")
        self.assertTrue(gem["active"])
        self.assertTrue(gem["peak"].startswith("2026-12-14"))
        self.assertEqual(codes.count("QUA"), 1)          # 2027 only (the one of Jan 2026 is over)
        qua = next(s for s in sh if s["code"] == "QUA")
        self.assertTrue(qua["peak"].startswith("2027-01-0"))
        self.assertTrue(qua["start"].startswith("2026-12-28"))
        self.assertEqual(next(s for s in sh if s["code"] == "URS")["alt"], 63)          # 90 − |48.9 − 76|
        self.assertTrue(all(s["peak"] < "2027-12-14" for s in sh))


class Szr(unittest.TestCase):
    def test_parse(self):
        kv = hamcal.parse_szr(SZR_KV, "hf")
        self.assertEqual([k["name"] for k in kv], ["OK DX RTTY Contest", "Croatian DX Contest", "OM Activity Contest", "DIG QSO Party"])
        self.assertEqual((kv[0]["modes"], kv[0]["cc"], kv[0]["start"]), ("RTTY", "OK", dt.datetime(2026, 12, 19, tzinfo=U)))
        self.assertEqual((kv[1]["modes"], kv[1]["cc"]), ("CW SSB", ""))
        self.assertEqual(kv[2]["cc"], "OM")
        self.assertEqual((kv[3]["start"], kv[3]["end"]), (dt.datetime(2027, 3, 14, tzinfo=U), dt.datetime(2027, 3, 16, tzinfo=U)))
        vkv = hamcal.parse_szr(SZR_VKV, "vhf")[0]
        self.assertEqual((vkv["name"], vkv["cc"], vkv["bands"]), ("Prevádzkový aktív VKV / VKV Provozní aktiv", "OK-OM", "144 MHz – 76 GHz"))
        with self.assertRaises(ValueError):
            hamcal.parse_szr("<html>Access Forbidden</html>", "hf")

    def test_cc_by_name(self):
        for name, cc in (("SSB Liga", "OK"), ("Memoriál OTC SARA", "OM"), ("OK/OM DX CW Contest", "OK-OM"), ("Preteky SNP", "OM"),
                         ("Holický pohár", "OK"), ("CQWW 160 m DX CW Contest", ""), ("Memoriál OK1WC", "OK")):
            self.assertEqual(hamcal._cc_of("", name), cc, name)

    def test_summer_time_rules(self):
        # the 2026 dates and times of the SZR calendar (hamradio.sk)
        frm, to = dt.datetime(2026, 1, 1, tzinfo=U), dt.datetime(2026, 12, 31, tzinfo=U)
        rule = lambda n: next(r for r in hamcal.RULES if r["name"] == n)   # noqa: E731
        om = {s.strftime("%m-%d %H:%M") for s, _ in hamcal.occurrences(rule("OM Activity Contest"), frm, to)}
        self.assertTrue({"01-10 05:00", "03-14 05:00", "04-11 04:00", "10-10 04:00", "11-14 05:00", "12-12 05:00"} <= om)
        liga = {s.strftime("%m-%d %H:%M") for s, _ in hamcal.occurrences(rule("SSB Liga"), frm, to)}
        self.assertTrue({"01-03 06:00", "04-04 05:00", "11-07 06:00"} <= liga)
        kva = {s.strftime("%m-%d %H:%M") for s, _ in hamcal.occurrences(rule("KV provozní aktiv"), frm, to)}
        self.assertTrue({"01-04 06:00", "04-05 05:00", "12-06 06:00"} <= kva)
        fm = {s.strftime("%m-%d %H:%M") for s, _ in hamcal.occurrences(rule("FM pohár"), frm, to)}
        self.assertTrue({"01-10 09:00", "06-13 08:00", "12-12 09:00"} <= fm)
        sub3 = hamcal.occurrences(rule("3. subregionální závod (Polní den)"), frm, to)
        self.assertEqual(sub3[0][0], dt.datetime(2026, 7, 4, 14, tzinfo=U))


class Wa7bnm(unittest.TestCase):
    def test_parse(self):
        items = hamcal.parse_wa(WA_SAMPLE)
        by = {i["name"]: i for i in items}
        self.assertEqual(by["OK DX RTTY Contest"]["start"], dt.datetime(2026, 12, 19, tzinfo=U))
        self.assertEqual(by["OK DX RTTY Contest"]["end"], dt.datetime(2026, 12, 20, tzinfo=U))
        self.assertEqual(by["Year End Sprint"]["end"], dt.datetime(2027, 1, 1, 2, tzinfo=U))
        agcw = by["AGCW VHF/UHF Contest"]
        self.assertEqual((agcw["start"].hour, agcw["end"].hour), (14, 18))
        self.assertTrue(by["Some Local Party"]["local"])
        self.assertEqual(by["Some Local Party"]["end"], dt.datetime(2027, 1, 4, tzinfo=U))
        self.assertNotIn("No Time At All", by)

    def test_parse_garbage(self):
        with self.assertRaises(ValueError):
            hamcal.parse_wa("<html>new layout</html>")

    def test_merge(self):
        orig = hamcal._online
        wa = prep(hamcal.parse_wa(WA_SAMPLE))
        szr = prep(hamcal.parse_szr(SZR_KV, "hf") + hamcal.parse_szr(SZR_VKV, "vhf"))
        hamcal._online = lambda force=False: (szr, wa, [])
        try:
            r = hamcal.contests(now=dt.datetime(2026, 12, 14, tzinfo=U))
        finally:
            hamcal._online = orig
        by = lambda n: [c for c in r["contests"] if c["name"] == n]   # noqa: E731
        ok = by("OK DX RTTY Contest")
        self.assertEqual(len(ok), 1)                     # rule + SZR + WA7BNM once (Dec 18 2027 is past the 12 months)
        self.assertEqual((ok[0]["src"], ok[0]["ref"], ok[0]["cc"]), ("rule+szr+wa", "204", "OK"))
        self.assertTrue(ok[0]["weekend"])
        self.assertEqual(ok[0]["tpl"], "gen-hf")
        self.assertTrue(ok[0]["tpl_auto"])
        # the same contest named by the country (SZR) and by the prefix (WA7BNM): once, the SZR name
        self.assertEqual([c["src"] for c in by("Croatian DX Contest")], ["szr+wa"])
        self.assertEqual(by("9A DX Contest"), [])
        # a rule with a start in summer time matched to the SZR entry of the same contest
        om = [c for c in by("OM Activity Contest") if c["start"].startswith("2027-01-09")]
        self.assertEqual((om[0]["src"], om[0]["cc"], om[0]["start"][11:16]), ("rule+szr", "OM", "05:00"))
        aktiv = [c for c in by("Prevádzkový aktív VKV / VKV Provozní aktiv") if c["start"].startswith("2026-12-20")]
        self.assertEqual((aktiv[0]["src"], aktiv[0]["cc"], aktiv[0]["tpl"]), ("rule+szr", "OK-OM", "vhf-r1"))
        self.assertEqual(hamcal._guess_modes("ARRL Rookie Roundup, CW"), "CW")
        self.assertEqual(hamcal._guess_cc("OK1WC Memorial (MWC)"), "OK")
        self.assertEqual(hamcal._guess_cc("OMISS QSO Party"), "")
        self.assertEqual(hamcal._guess_cls("AGCW VHF/UHF Contest"), "vhf")


if __name__ == "__main__":
    unittest.main()
