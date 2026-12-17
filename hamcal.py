"""SETTINGS › CALENDAR: meteor showers and ham contests (static/hamcal.js / hamcal.css).

METEORS: the showers of the IMO working list (IMO Meteor Shower Calendar). The peak is given by the solar longitude
(J2000.0) and turned into a UTC time for each year here (low-precision Sun, Meeus ch. 25, ~0.01° = ~15 min), so no
internet is needed. The highest altitude of the radiant at the station follows from its declination.

CONTESTS: four sources merged into one list for the next 12 months (a contest found in several is shown once):
  - RULES below: recurring contests ("2nd full weekend of November"), computed locally, always there (offline too);
  - own entries in data\\hamcal.json, the same form: {"contests": [{"name": "...", "months": [7], "when": "fw1",
    "day": 0, "start": "14:00", "hours": 24, "bands": "144 MHz+", "modes": "SSB CW", "cc": "OM"}]}; a one-off contest
    has "date": "2027-05-01" in place of months / when;
  - the SZR calendars of hamradio.sk (Slovak Amateur Radio Association: KV and VKV contests, iCal), first: the Czech
    and Slovak contests with their exact times, modes, bands, organizer; cached in data\\hamcal_szr_kv.ics / _vkv.ics;
  - the WA7BNM Contest Calendar (https://www.contestcalendar.com, 12-month page), cached in data\\hamcal_wa7bnm.html;
    a WA7BNM entry of a contest SZR has too only adds its details link (mode, bands, exchange, rules).
  The online calendars are downloaded at most once a day while the page is used. A rule found online takes the online
  time, keeps its bands / modes / country / log template. If a download or its parsing fails, the cache or the rules
  alone + a note. ▶ CONTEST LOG (hamcal.js) opens a contest in HAMLOG › CONTEST with the template of its rule (tpl), or
  a guessed one (VHF+ = EDI, HF = general).
  when: fwN = the Nth full weekend of the month (both Saturday and Sunday in it; the day counts from that Saturday),
  fw-1 = the last one; satN / sunN … = the Nth Saturday / Sunday … (-1 = the last); dN = the day N of the month.

Cost: nothing runs in the background. Measured: the meteor list ~1 ms, the contest list ~15 ms a request (only when
the page opens, again after 10 min); the three online calendars (~270 kB) are parsed (~35 ms) only when a cache file
changes. Memory ~2.3 MB (the ~1300 parsed online entries), the downloaded files themselves are not kept.

    register(app)   adds /api/hamcal/… to a Flask app (launcher.py and app.py)
"""
import calendar as _cal
import datetime as dt
import html
import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.request

import paths

WA_URL = "https://www.contestcalendar.com/contestcal.php"
WA_DETAIL_URL = "https://www.contestcalendar.com/contestdetails.php?ref={}"
WA_CACHE = paths.data("hamcal_wa7bnm.html")
USER_PATH = paths.data("hamcal.json")
WA_MAX_AGE_S = 86400            # the WA7BNM calendar downloaded at most once a day
WA_RETRY_S = 600                # after a failed download, the next try at the earliest
WA_TIMEOUT_S = 20
WEEKLY_MIN = 20                 # a name seen this often in a calendar is a weekly series (monthly ones stay shown)
UA = "Mozilla/5.0 (RADIMCOM ham receiver)"

# ---------- meteor showers (IMO working list) ----------
# code, name, activity start (M, D), end (M, D), peak λ⊙ (J2000.0, deg), radiant RA, Dec (deg), V∞ (km/s),
# ZHR (None = variable), population index r, daytime (radiant near the Sun: radio / radar only)
SHOWERS = [
    ("QUA", "Quadrantids", (12, 28), (1, 12), 283.15, 230, 49, 41, 80, 2.1, False),
    ("LYR", "April Lyrids", (4, 14), (4, 30), 32.32, 271, 34, 49, 18, 2.1, False),
    ("ETA", "η-Aquariids", (4, 19), (5, 28), 45.5, 338, -1, 66, 50, 2.4, False),
    ("ARI", "Daytime Arietids", (5, 14), (6, 24), 76.6, 44, 24, 38, 30, 2.8, True),
    ("ZPE", "Daytime ζ-Perseids", (5, 20), (7, 5), 78.6, 62, 23, 29, 20, 3.0, True),
    ("JBO", "June Bootids", (6, 22), (7, 2), 95.7, 224, 48, 18, None, 2.2, False),
    ("BTA", "Daytime β-Taurids", (6, 5), (7, 17), 96.7, 86, 19, 29, 10, 3.0, True),
    ("CAP", "α-Capricornids", (7, 3), (8, 15), 127.0, 307, -10, 23, 5, 2.5, False),
    ("SDA", "Southern δ-Aquariids", (7, 12), (8, 23), 127.0, 340, -16, 41, 25, 2.5, False),
    ("PER", "Perseids", (7, 17), (8, 24), 140.0, 48, 58, 59, 100, 2.2, False),
    ("KCG", "κ-Cygnids", (8, 3), (8, 25), 145.0, 286, 59, 23, 3, 3.0, False),
    ("AUR", "Aurigids", (8, 28), (9, 5), 158.6, 91, 39, 66, 6, 2.5, False),
    ("SPE", "September ε-Perseids", (9, 5), (9, 21), 166.7, 48, 40, 64, 5, 3.0, False),
    ("DSX", "Daytime Sextantids", (9, 9), (10, 9), 184.3, 152, 0, 32, 5, 2.5, True),
    ("DRA", "October Draconids", (10, 6), (10, 10), 195.4, 262, 54, 20, None, 2.6, False),
    ("STA", "Southern Taurids", (9, 10), (11, 20), 197.0, 32, 9, 27, 5, 2.3, False),
    ("ORI", "Orionids", (10, 2), (11, 7), 208.0, 95, 16, 66, 20, 2.5, False),
    ("NTA", "Northern Taurids", (10, 20), (12, 10), 230.0, 58, 22, 29, 5, 2.3, False),
    ("LEO", "Leonids", (11, 6), (11, 30), 235.27, 152, 22, 71, 15, 2.5, False),
    ("AMO", "α-Monocerotids", (11, 15), (11, 25), 239.32, 117, 1, 65, None, 2.4, False),
    ("HYD", "σ-Hydrids", (12, 3), (12, 20), 257.0, 125, 2, 58, 7, 3.0, False),
    ("GEM", "Geminids", (12, 4), (12, 20), 262.2, 112, 33, 35, 150, 2.6, False),
    ("URS", "Ursids", (12, 17), (12, 26), 270.7, 217, 76, 33, 10, 3.0, False),
]
DT_TT_S = 69.2                   # TT − UT (2026), enough for a ~15 min result


def _utc(*a):
    return dt.datetime(*a, tzinfo=dt.timezone.utc)


def sol_long(t):
    """Geometric solar longitude, J2000.0 equinox (deg), of an aware UTC datetime."""
    T = (t.timestamp() + DT_TT_S) / 86400 / 36525 - (2451545.0 - 2440587.5) / 36525
    L0 = 280.46646 + 36000.76983 * T + 0.0003032 * T * T
    M = math.radians(357.52911 + 35999.05029 * T - 0.0001537 * T * T)
    C = ((1.914602 - 0.004817 * T - 0.000014 * T * T) * math.sin(M) + (0.019993 - 0.000101 * T) * math.sin(2 * M)
         + 0.000289 * math.sin(3 * M))
    return (L0 + C - 1.397 * T) % 360           # − precession from the equinox of date to J2000.0


def time_of_long(lam, guess):
    """The UTC time near `guess` when the solar longitude (J2000.0) is `lam`."""
    t = guess
    for _ in range(8):
        d = (lam - sol_long(t) + 540) % 360 - 180
        t += dt.timedelta(days=d / 0.98565)
        if abs(d) < 1e-6:
            break
    return t


def _guess(lam, year):
    """A first guess of the date of a solar longitude: the March equinox is λ⊙ ≈ 0 on ~20 March."""
    return _utc(year, 3, 20) + dt.timedelta(days=lam / 0.98565)


def meteors(lat, now=None):
    """The showers whose activity has not ended, with the peak in the next 12 months, by peak time."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for year in (now.year - 1, now.year, now.year + 1):
        for code, name, (sm, sd), (em, ed), lam, ra, dec, v, zhr, r, day in SHOWERS:
            peak = time_of_long(lam, _guess(lam, year))
            py = peak.year
            start = _utc(py, sm, sd)
            if start > peak:
                start = _utc(py - 1, sm, sd)
            end = _utc(py, em, ed, 23, 59)
            if end < peak:
                end = _utc(py + 1, em, ed, 23, 59)
            if end < now or peak > now + dt.timedelta(days=365):
                continue
            alt = 90 - abs(lat - dec)
            out.append({"code": code, "name": name, "start": start.isoformat(), "end": end.isoformat(),
                        "peak": peak.isoformat(), "lam": lam, "ra": ra, "dec": dec, "v": v, "zhr": zhr, "r": r,
                        "day": day, "active": start <= now <= end, "alt": round(alt) if alt > 0 else None})
    out.sort(key=lambda s: s["peak"])
    seen = set()                     # a shower once: the coming (or running) one, not also the next year's
    return [s for s in out if not (s["code"] in seen or seen.add(s["code"]))]


# ---------- contests: built-in rules ----------
# cc: "OK", "OM", "OK-OM" (Czech / Slovak), "" = elsewhere; cls: hf / vhf (VHF and up);
# wa: WA7BNM names of the same contest (compared without case, spaces and punctuation); tpl: HAMLOG › CONTEST template
RULES = [
    {"name": "CQ 160-Meter Contest, CW", "months": [1], "when": "fw-1", "day": -1, "start": "22:00", "hours": 48,
     "bands": "160m", "modes": "CW", "cls": "hf", "wa": ["CQ 160-Meter Contest, CW"]},
    {"name": "CQ 160-Meter Contest, SSB", "months": [2], "when": "fw-1", "day": -1, "start": "22:00", "hours": 48,
     "bands": "160m", "modes": "SSB", "cls": "hf", "wa": ["CQ 160-Meter Contest, SSB"]},
    {"name": "CQ WW WPX RTTY", "months": [2], "when": "fw2", "start": "00:00", "hours": 48,
     "bands": "80–10m", "modes": "RTTY", "cls": "hf", "wa": ["CQ WW RTTY WPX Contest"]},
    {"name": "ARRL International DX Contest, CW", "months": [2], "when": "fw3", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "CW", "cls": "hf", "wa": ["ARRL Inter. DX Contest, CW"]},
    {"name": "ARRL International DX Contest, SSB", "months": [3], "when": "fw1", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "SSB", "cls": "hf", "wa": ["ARRL Inter. DX Contest, SSB"]},
    {"name": "Russian DX Contest", "months": [3], "when": "fw3", "start": "12:00", "hours": 24,
     "bands": "160–10m", "modes": "SSB CW", "cls": "hf", "wa": ["Russian DX Contest"]},
    {"name": "CQ WW WPX Contest, SSB", "months": [3], "when": "fw-1", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "SSB", "cls": "hf", "wa": ["CQ WW WPX Contest, SSB"], "tpl": "cq-wpx-ssb"},
    {"name": "OK/OM DX Contest, SSB", "months": [4], "when": "fw2", "start": "12:00", "hours": 24,
     "bands": "160–10m", "modes": "SSB", "cls": "hf", "cc": "OK-OM", "wa": ["OK/OM DX Contest, SSB"]},
    {"name": "CQ WW WPX Contest, CW", "months": [5], "when": "fw-1", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "CW", "cls": "hf", "wa": ["CQ WW WPX Contest, CW"], "tpl": "cq-wpx-cw"},
    {"name": "IARU Region 1 Field Day, CW", "months": [6], "when": "fw1", "start": "15:00", "hours": 24,
     "bands": "160–10m", "modes": "CW", "cls": "hf", "wa": ["IARU Region 1 Field Day, CW"]},
    {"name": "IARU Region 1 50 MHz Contest", "months": [6], "when": "fw3", "start": "14:00", "hours": 24,
     "bands": "50 MHz", "modes": "SSB CW", "cls": "vhf", "wa": ["IARU Region 1 50 MHz Contest", "IARU Region-1 50 MHz Contest CW/SSB"], "tpl": "vhf-r1"},
    {"name": "Polní den (VHF Field Day)", "months": [7], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz+", "modes": "SSB CW FM", "cls": "vhf", "cc": "OK-OM", "tpl": "vhf-r1"},
    {"name": "IARU HF World Championship", "months": [7], "when": "fw2", "start": "12:00", "hours": 24,
     "bands": "160–10m", "modes": "SSB CW", "cls": "hf", "wa": ["IARU HF World Championship"], "tpl": "iaru-hf"},
    {"name": "IARU Region 1 70 MHz Contest", "months": [7], "when": "fw3", "start": "14:00", "hours": 24,
     "bands": "70 MHz", "modes": "SSB CW", "cls": "vhf", "wa": ["IARU Region 1 70 MHz Contest", "IARU Region-1 70 MHz Contest"], "tpl": "vhf-r1"},
    {"name": "European HF Championship", "months": [8], "when": "sat1", "start": "12:00", "hours": 12,
     "bands": "160–10m", "modes": "SSB CW", "cls": "hf", "wa": ["European HF Championship"]},
    {"name": "WAE DX Contest, CW", "months": [8], "when": "fw2", "start": "00:00", "hours": 48,
     "bands": "80–10m", "modes": "CW", "cls": "hf", "wa": ["WAE DX Contest, CW"]},
    {"name": "IARU Region 1 Field Day, SSB", "months": [9], "when": "fw1", "start": "13:00", "hours": 24,
     "bands": "160–10m", "modes": "SSB", "cls": "hf", "wa": ["IARU Region 1 Field Day, SSB"]},
    {"name": "IARU Region 1 VHF Contest (144 MHz)", "months": [9], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz", "modes": "SSB CW", "cls": "vhf", "wa": ["IARU Region 1 145 MHz Contest", "IARU Region-1 VHF Contest"], "tpl": "vhf-r1"},
    {"name": "WAE DX Contest, SSB", "months": [9], "when": "fw2", "start": "00:00", "hours": 48,
     "bands": "80–10m", "modes": "SSB", "cls": "hf", "wa": ["WAE DX Contest, SSB"]},
    {"name": "CQ WW DX Contest, RTTY", "months": [9], "when": "fw-1", "start": "00:00", "hours": 48,
     "bands": "80–10m", "modes": "RTTY", "cls": "hf", "wa": ["CQ Worldwide DX Contest, RTTY"]},
    {"name": "IARU Region 1 UHF / Microwave Contest", "months": [10], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "432 MHz+", "modes": "SSB CW", "cls": "vhf", "wa": ["IARU Region 1 UHF/Microwave Contest", "IARU Region-1 UHF/MW Contest"],
     "tpl": "vhf-r1"},
    {"name": "Worked All Germany Contest", "months": [10], "when": "fw3", "start": "15:00", "hours": 24,
     "bands": "80–10m", "modes": "SSB CW", "cls": "hf", "wa": ["Worked All Germany Contest"]},
    {"name": "CQ WW DX Contest, SSB", "months": [10], "when": "fw-1", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "SSB", "cls": "hf", "wa": ["CQ Worldwide DX Contest, SSB"], "tpl": "cq-ww-ssb"},
    {"name": "OK/OM DX Contest, CW", "months": [11], "when": "fw2", "start": "12:00", "hours": 24,
     "bands": "160–10m", "modes": "CW", "cls": "hf", "cc": "OK-OM", "wa": ["OK/OM DX Contest, CW", "OK/OM DX CW Contest"],
     "tpl": "ok-om-dx-cw"},
    {"name": "WAE DX Contest, RTTY", "months": [11], "when": "fw2", "start": "00:00", "hours": 48,
     "bands": "80–10m", "modes": "RTTY", "cls": "hf", "wa": ["WAE DX Contest, RTTY"]},
    {"name": "CQ WW DX Contest, CW", "months": [11], "when": "fw-1", "start": "00:00", "hours": 48,
     "bands": "160–10m", "modes": "CW", "cls": "hf", "wa": ["CQ Worldwide DX Contest, CW"], "tpl": "cq-ww-cw"},
    {"name": "ARRL 160-Meter Contest", "months": [12], "when": "fw1", "day": -1, "start": "22:00", "hours": 42,
     "bands": "160m", "modes": "CW", "cls": "hf", "wa": ["ARRL 160-Meter Contest"]},
    {"name": "ARRL 10-Meter Contest", "months": [12], "when": "fw2", "start": "00:00", "hours": 48,
     "bands": "10m", "modes": "SSB CW", "cls": "hf", "wa": ["ARRL 10-Meter Contest"]},
    {"name": "OK DX RTTY Contest", "months": [12], "when": "sat3", "start": "00:00", "hours": 24,
     "bands": "80–10m", "modes": "RTTY", "cls": "hf", "cc": "OK", "wa": ["OK DX RTTY Contest"]},
    # Czech / Slovak series (the dates of the SZR calendar, hamradio.sk): start_dst = the start while the summer time
    # of central Europe runs (the contests keep the local time)
    {"name": "Prevádzkový aktív VKV / VKV Provozní aktiv", "months": list(range(1, 13)), "when": "sun3",
     "start": "08:00", "hours": 3, "bands": "144 MHz – 76 GHz", "modes": "SSB CW FM", "cls": "vhf", "cc": "OK-OM",
     "tpl": "vhf-r1"},
    {"name": "OM Activity Contest", "months": list(range(1, 13)), "when": "sat2", "start": "05:00", "start_dst": "04:00",
     "hours": 2, "bands": "80m", "modes": "CW SSB", "cls": "hf", "cc": "OM"},
    {"name": "SSB Liga", "months": list(range(1, 13)), "when": "sat1", "start": "06:00", "start_dst": "05:00",
     "hours": 2, "bands": "80m", "modes": "SSB", "cls": "hf", "cc": "OK"},
    {"name": "KV provozní aktiv", "months": list(range(1, 13)), "when": "sun1", "start": "06:00", "start_dst": "05:00",
     "hours": 1, "modes": "CW", "cls": "hf", "cc": "OK"},
    {"name": "FM pohár", "months": list(range(1, 13)), "when": "sat2", "start": "09:00", "start_dst": "08:00",
     "hours": 2, "bands": "144 a 432 MHz", "modes": "FM", "cls": "vhf", "cc": "OK", "tpl": "vhf-r1"},
    {"name": "1. subregionální závod", "months": [3], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz+", "modes": "SSB CW", "cls": "vhf", "tpl": "vhf-r1",
     "wa": ["1. subregionálne preteky / 1. subregionální závod"]},
    {"name": "2. subregionální závod", "months": [5], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz – 76 GHz", "modes": "SSB CW", "cls": "vhf", "tpl": "vhf-r1",
     "wa": ["2. subregionálne preteky / 2. subregionální závod"]},
    {"name": "Mikrovlnný závod", "months": [6], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "1,3 – 76 GHz", "modes": "SSB CW", "cls": "vhf", "tpl": "vhf-r1",
     "wa": ["Mikrovlnné preteky / Mikrovlnný závod"]},
    {"name": "3. subregionální závod (Polní den)", "months": [7], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz – 76 GHz", "modes": "SSB CW", "cls": "vhf", "tpl": "vhf-r1",
     "wa": ["3. subregionálne preteky / 3. subregionální závod"]},
    {"name": "A1 Contest (Marconi Memorial)", "months": [11], "when": "fw1", "start": "14:00", "hours": 24,
     "bands": "144 MHz", "modes": "CW", "cls": "vhf", "tpl": "vhf-r1", "wa": ["A1 Contest (Marconi Memorial)"]},
]
_WD = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _anchor(y, m, when):
    """The day of month m of year y that a rule names (fwN, satN…, dN), None if there is none."""
    n_days = _cal.monthrange(y, m)[1]
    days = [dt.date(y, m, d) for d in range(1, n_days + 1)]
    if when.startswith("d"):
        d = int(when[1:])
        return dt.date(y, m, d) if 1 <= d <= n_days else None
    if when.startswith("fw"):
        cand, n = [d for d in days if d.weekday() == 5 and d.day < n_days], int(when[2:])
    else:
        cand, n = [d for d in days if d.weekday() == _WD[when[:3]]], int(when[3:])
    if not n or abs(n) > len(cand):
        return None
    return cand[n - 1] if n > 0 else cand[n]


def _hm(s):
    h, m = (int(x) for x in str(s).split(":"))
    return h, m


def eu_summer(d):
    """True on a day of the central-European summer time (last Sunday of March … the day before the last of October)."""
    return _anchor(d.year, 3, "sun-1") <= d < _anchor(d.year, 10, "sun-1")


def occurrences(rule, frm, to):
    """(start, end) of a rule between two aware UTC datetimes (an occurrence still running at `frm` included)."""
    dur = dt.timedelta(hours=float(rule.get("hours", 24)))

    def at(d):
        h, mi = _hm(rule["start_dst"] if rule.get("start_dst") and eu_summer(d) else rule.get("start", "00:00"))
        return _utc(d.year, d.month, d.day, h, mi)
    out = []
    if rule.get("date"):
        starts = [at(dt.date.fromisoformat(rule["date"]))]
    else:
        starts = []
        for y in range(frm.year - 1, to.year + 1):
            for m in rule["months"]:
                a = _anchor(y, int(m), rule["when"])
                if a:
                    starts.append(at(a + dt.timedelta(days=int(rule.get("day", 0)))))
    for s in sorted(starts):
        if s + dur >= frm and s <= to:
            out.append((s, s + dur))
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _guess_modes(name):
    n = name.upper()
    found = [m for m in ("SSB", "CW", "RTTY", "FT8", "FT4", "PSK", "FM", "AM", "SSTV") if re.search(rf"\b{m}\b", n)]
    if not found and re.search(r"\bPHONE\b", n):
        found = ["SSB"]
    if not found and re.search(r"\bDIGI(TAL)?\b", n):
        found = ["DIGI"]
    return " ".join(found)


def _guess_cc(name):
    if re.search(r"\bOK/OM\b|\bOK-OM\b", name):
        return "OK-OM"
    if re.match(r"OK(\d[A-Z0-9]*)?\b|Czech", name):        # OK, OK1WC; not OKLAHOMA
        return "OK"
    if re.match(r"OM(\d[A-Z0-9]*)?\b|Slovak", name):       # OM, OM3AU; not OMISS
        return "OM"
    return ""


def _guess_cls(name):
    return "vhf" if re.search(r"VHF|UHF|MHz|GHz|Microwave|EME", name, re.I) else "hf"


_STOP = {"contest", "dx", "preteky", "zavod", "the", "of", "and", "a", "test", "s"}
# the same contest named by the country or by its prefix in the two calendars ("Croatian DX" = "9A DX")
_SYN = {"croatian": ("9a",), "hungarian": ("ha",), "polish": ("sp",), "bulgarian": ("lz",), "romanian": ("yo",),
        "slovenian": ("s5",), "cqww": ("cq", "ww"), "worldwide": ("ww",), "spdx": ("sp",), "meter": ("m",)}


def _tok(name):
    """The words of a contest name without accents, case and filler words ("Závod" = "zavod")."""
    s = unicodedata.normalize("NFKD", str(name).lower())
    words = re.findall(r"[a-z0-9]+", "".join(c for c in s if not unicodedata.combining(c)))
    return {x for w in words if w not in _STOP for x in _SYN.get(w, (w,))}


def same_contest(a, b):
    """Two entries of the online calendars (dicts with name, start, end, tok) are the same contest: the same start
    (±3 h) and much the same name, or the very same start and end and a word in common."""
    if abs((a["start"] - b["start"]).total_seconds()) > 3 * 3600:
        return False
    ta, tb = a["tok"], b["tok"]
    if not ta or not tb:
        return False
    common = len(ta & tb)
    if common / len(ta | tb) >= 0.5 or (common >= 2 and (ta <= tb or tb <= ta)):
        return True
    return common >= 1 and a["start"] == b["start"] and a["end"] == b["end"]


# ---------- SZR (hamradio.sk): the KV and VKV contest calendars as iCal ----------
SZR_SRC = (("kv", "https://hamradio.sk/kalendar/kv.ics", "hf"), ("vkv", "https://hamradio.sk/kalendar/vkv.ics", "vhf"))
SZR_PAGE = {"hf": "https://hamradio.sk/prevadzka/kratke-vlny/kalendar-pretekov/",
            "vhf": "https://hamradio.sk/prevadzka/velmi-kratke-vlny/kalendar-pretekov/"}
SZR_OM = re.compile(r"\bOM\b|\bOM\d|preteky|SNP|SARA|Poľný")
SZR_OK = re.compile(r"\bOK\b|\bOK\d|závod|Závod|pohár|Liga|aktiv|Aktivita|Nedělní|\bCUC\b|\bOL\b|VRK")


def _ics_text(v):
    # the SZR feed escapes the line break twice ("\\n"); a plain "\n" is the iCal one
    return v.replace("\\\\n", "\n").replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ics_time(v):
    v = v.strip()
    if re.fullmatch(r"\d{8}", v):
        return _utc(int(v[:4]), int(v[4:6]), int(v[6:]))
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z?", v)
    return _utc(*(int(x) for x in m.groups())) if m else None


def _cc_of(org, name):
    """OK / OM / OK-OM of a contest of the SZR calendar: from its organizer (VKV), else from its name (KV)."""
    if org:
        o = set(re.findall(r"\b(OK|OM)\b", org))
    else:
        o = {"OM"} if SZR_OM.search(name) else set()
        o |= {"OK"} if SZR_OK.search(name) else set()
    return "OK-OM" if o == {"OK", "OM"} else o.pop() if o else ""


def parse_szr(text, cls):
    """The events of an SZR iCal calendar: [{name, start, end, modes, bands, cc, cls}]; raises ValueError if none."""
    text = re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n"))          # unfold the long lines
    items = []
    for ev in re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", text, re.S):
        f = {}
        for line in ev.split("\n"):
            k, _, v = line.partition(":")
            f[k.split(";")[0].upper()] = v
        s, e = _ics_time(f.get("DTSTART", "")), _ics_time(f.get("DTEND", ""))
        summ = " ".join(_ics_text(f.get("SUMMARY", "")).split())
        if not s or not summ:
            continue
        desc = _ics_text(f.get("DESCRIPTION", ""))
        field = lambda k: (re.search(rf"{k}:\s*([^\n]+)", desc) or [None, ""])[1].strip()   # noqa: E731
        m = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", summ)
        name, par = (m.group(1), m.group(2)) if m and m.group(1) else (summ, "")
        org = field("Organizátor") or (par if cls == "vhf" else "")
        modes = (field("Mód") or (par if cls == "hf" else "") or _guess_modes(name)).replace("/", " ")
        items.append({"name": name, "start": s, "end": e if e and e > s else s + dt.timedelta(hours=1),
                      "modes": modes, "bands": field("Pásmo"), "cc": _cc_of(org, name), "cls": cls, "org": org,
                      "url": SZR_PAGE[cls]})
    if not items:
        raise ValueError("no contests in the SZR calendar")
    return items


# ---------- WA7BNM ----------
_lock = threading.Lock()
_details = {}                     # ref → (time, dict)
MON = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
SEG_DAY = re.compile(r"(\d{4})Z-(\d{4})Z, ([A-Z][a-z]{2}) (\d{1,2})")
SEG_SPAN = re.compile(r"(\d{4})Z, ([A-Z][a-z]{2}) (\d{1,2}) to (\d{4})Z, ([A-Z][a-z]{2}) (\d{1,2})")
SEG_DATE = re.compile(r"\b([A-Z][a-z]{2}) (\d{1,2})\b")


def _fetch(url, enc="latin-1"):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=WA_TIMEOUT_S) as r:
        return r.read().decode(enc)


def _when(hhmm, year, mon, day):
    """An aware UTC datetime from "1400" and a date; 2400 = the next midnight."""
    h, m = int(hhmm[:2]), int(hhmm[2:])
    return _utc(year, mon, day) + dt.timedelta(hours=h, minutes=m)


def _year_of(mon, hdr_year, hdr_mon):
    """The year of a "Mon D" under the month heading "<hdr_mon> <hdr_year>" (a span can cross the year)."""
    if hdr_mon == 12 and mon == 1:
        return hdr_year + 1
    if hdr_mon == 1 and mon == 12:
        return hdr_year - 1
    return hdr_year


def parse_wa(text):
    """The contests of the WA7BNM 12-month page: [{name, ref, start, end, time}]; raises ValueError if none."""
    items = []
    hdr = None
    rx = re.compile(r"<strong>([A-Z][a-z]+) (\d{4})</strong>|contestdetails\.php\?ref=(\d+)\">\+</a></span>\s*([^<]+?)"
                    r"\s*</td>\s*<td>(.*?)</td>", re.S)
    for m in rx.finditer(text):
        if m.group(1):
            try:
                hdr = (int(m.group(2)), dt.datetime.strptime(m.group(1), "%B").month)
            except ValueError:
                pass
            continue
        if not hdr:
            continue
        ref, name = m.group(3), html.unescape(m.group(4)).strip()
        tt = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(5))).split())
        spans = []
        for s in SEG_SPAN.finditer(tt):
            y1, y2 = _year_of(MON[s.group(2)], *hdr), _year_of(MON[s.group(5)], *hdr)
            spans.append((_when(s.group(1), y1, MON[s.group(2)], int(s.group(3))),
                          _when(s.group(4), y2, MON[s.group(5)], int(s.group(6)))))
        for s in SEG_DAY.finditer(tt):
            y = _year_of(MON[s.group(3)], *hdr)
            a, b = _when(s.group(1), y, MON[s.group(3)], int(s.group(4))), _when(s.group(2), y, MON[s.group(3)], int(s.group(4)))
            spans.append((a, b if b > a else b + dt.timedelta(days=1)))
        local = False
        if not spans:          # local times ("0600 local, May 1 to 2359 local, May 2"): the whole days, marked
            ds = [(MON[d.group(1)], int(d.group(2))) for d in SEG_DATE.finditer(tt) if d.group(1) in MON]
            if not ds:
                continue
            a = _utc(_year_of(ds[0][0], *hdr), ds[0][0], ds[0][1])
            b = _utc(_year_of(ds[-1][0], *hdr), ds[-1][0], ds[-1][1]) + dt.timedelta(days=1)
            spans, local = [(a, b)], True
        items.append({"name": name, "ref": ref, "start": min(s for s, _ in spans), "end": max(e for _, e in spans),
                      "time": tt, "local": local})
    if not items:
        raise ValueError("no contests found in the WA7BNM page")
    counts = {}
    for it in items:
        counts[it["name"]] = counts.get(it["name"], 0) + 1
    for it in items:
        it["weekly"], it["key"] = counts[it["name"]] >= WEEKLY_MIN, _norm(it["name"])
    return items


class OnlineSource:
    """A calendar on the internet, downloaded at most once a day (or on ⟳) while the page is used, cached in data\\.
    Only a download that parses replaces the cache; offline, the cache (or nothing) stays."""

    def __init__(self, label, url, cache, parse, enc="latin-1"):
        self.label, self.url, self.cache, self.parse, self.enc = label, url, cache, parse, enc
        self.mtime, self.items, self.err, self.tried = None, [], "", 0

    def get(self, force=False):
        """(items, {"err", "at"}) of this source."""
        now = time.time()
        try:
            age = now - os.path.getmtime(self.cache)
        except OSError:
            age = None
        if (force or age is None or age > WA_MAX_AGE_S) and now - self.tried > (60 if force else WA_RETRY_S):
            self.tried = now
            try:
                text = _fetch(self.url, self.enc)
                self.parse(text)
                tmp = self.cache + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, self.cache)
                self.err = ""
            except Exception as e:               # offline, the site down or a new layout
                self.err = f"{self.label}: {e}"[:200]
        try:
            mt = os.path.getmtime(self.cache)
        except OSError:
            self.mtime, self.items = None, []
            return [], {"err": self.err or f"{self.label}: not downloaded yet", "at": None}
        if mt != self.mtime:
            try:
                with open(self.cache, encoding="utf-8") as f:
                    self.items = self.parse(f.read())
                counts = {}
                for it in self.items:
                    counts[it["name"]] = counts.get(it["name"], 0) + 1
                for it in self.items:
                    it["tok"], it["key"], it["weekly"] = _tok(it["name"]), _norm(it["name"]), counts[it["name"]] >= WEEKLY_MIN
            except Exception as e:
                self.items, self.err = [], f"{self.label}: {e}"[:200]
            self.mtime = mt
        return self.items, {"err": self.err, "at": dt.datetime.fromtimestamp(mt, dt.timezone.utc).isoformat()}


WA = OnlineSource("WA7BNM", WA_URL, WA_CACHE, parse_wa)
SZR = [OnlineSource(f"SZR {k.upper()}", url, paths.data(f"hamcal_szr_{k}.ics"), (lambda t, c=cls: parse_szr(t, c)), "utf-8")
       for k, url, cls in SZR_SRC]


def _online(force=False):
    """The items of the SZR calendars and of WA7BNM, and the state of each source for the page."""
    with _lock:
        szr, st = [], []
        for s in SZR:
            items, state = s.get(force)
            szr += items
            st.append(dict(state, name=s.label, n=len(items)))
        wa, state = WA.get(force)
        st.append(dict(state, name=WA.label, n=len(wa)))
        return szr, wa, st


def wa_detail(ref):
    """Mode, bands, exchange and the rules link of a WA7BNM contest (its details page, kept for a day)."""
    ref = str(int(ref))
    hit = _details.get(ref)
    if hit and time.time() - hit[0] < WA_MAX_AGE_S:
        return hit[1]
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", "\n", _fetch(WA_DETAIL_URL.format(ref)))).split("\n"))
    text = re.sub(r"[ \t\xa0]+", " ", text)
    d = {"url": WA_DETAIL_URL.format(ref)}
    for key, label in (("mode", "Mode"), ("bands", "Bands"), ("exchange", "Exchange"), ("focus", "Geographic Focus"),
                       ("rules", "Find rules at")):
        m = re.search(rf"{label}:\s*(.+?)\s*(?=(?:Geographic Focus|Participation|Mode|Bands|Classes|Max operating"
                      rf"|Max power|Exchange|Work stations|QSO Points|Multipliers|Score Calculation|Submit logs"
                      rf"|E-mail logs|Upload log|Mail logs|Find rules at|Cabrillo name|Future Dates|Send comments)\s*:?|$)",
                      text)
        if m:
            d[key] = m.group(1).strip()[:300]
    _details[ref] = (time.time(), d)
    return d


# ---------- the merged contest list ----------

def _user_rules():
    try:
        with open(USER_PATH, encoding="utf-8") as f:
            u = json.load(f)
        return [r for r in (u.get("contests") or []) if isinstance(r, dict) and r.get("name")]
    except (OSError, ValueError, AttributeError):
        return []


def weekend_of(now):
    """Saturday 00:00 → Monday 00:00 UTC of this weekend (Saturday, Sunday) or the coming one."""
    d = now.date() + dt.timedelta(days=5 - now.weekday())      # Sunday: −1 day, Monday: +5 days
    a = _utc(d.year, d.month, d.day)
    return a, a + dt.timedelta(days=2)


def _tpl_names():
    """id → name of the HAMLOG › CONTEST templates (built-in + data\\contests.json)."""
    try:
        import contest
        return {t["id"]: t["name"] for t in contest.templates()}
    except Exception:          # noqa: BLE001 – the calendar works without the contest log
        return {}


def _entry(x, src, **kw):
    e = {"name": x["name"], "start": x["start"], "end": x["end"], "bands": x.get("bands", ""), "modes": x.get("modes", ""),
         "cc": x.get("cc", ""), "cls": x.get("cls") or _guess_cls(x["name"] + " " + x.get("bands", "")), "src": src,
         "tpl": x.get("tpl", ""), "ref": x.get("ref", ""), "weekly": x.get("weekly", False), "time": x.get("time", ""),
         "local": x.get("local", False), "url": x.get("url", ""), "key": x.get("key", ""), "tok": x.get("tok", set())}
    e.update(kw)
    return e


def contests(force=False, now=None):
    """The contests of the next 12 months: the rules (+ data\\hamcal.json) merged with SZR and WA7BNM.
    SZR (hamradio.sk) first: a WA7BNM entry of the same contest only adds its details link; a rule takes the time of
    the online entry it matches (by its names within 4 days, or by much the same name at the same time)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    to = now + dt.timedelta(days=365)
    szr, wa, sources = _online(force)
    szr = [x for x in szr if x["end"] >= now and x["start"] <= to]
    wa = [x for x in wa if x["end"] >= now and x["start"] <= to]
    online, wa_used, wa_day = [], set(), {}
    for i, w in enumerate(wa):
        wa_day.setdefault(w["start"].date(), []).append(i)
    for z in szr:                              # same_contest needs the start within 3 h: that day and its neighbours
        it = _entry(z, "szr")
        d = z["start"].date()
        for i in sorted(i for k in (-1, 0, 1) for i in wa_day.get(d + dt.timedelta(days=k), ())):
            if i not in wa_used and same_contest(z, wa[i]):
                wa_used.add(i)
                it.update(ref=wa[i]["ref"], time=wa[i]["time"], src="szr+wa")
                break
        online.append(it)
    for i, w in enumerate(wa):
        if i not in wa_used:
            if "cc" not in w:                  # guessed once per parse (the items are kept until the file changes)
                w["modes"], w["cc"] = _guess_modes(w["name"]), _guess_cc(w["name"])
            online.append(_entry(w, "wa"))
    used, out, bad = set(), [], 0
    by_day = {}                                # the online entries by their start day: a rule looks ±4 days only
    for i, o in enumerate(online):
        by_day.setdefault(o["start"].date(), []).append(i)
    near = lambda s: sorted(i for k in range(-4, 5) for i in by_day.get(s.date() + dt.timedelta(days=k), ()))  # noqa: E731
    for r, src in [(r, "rule") for r in RULES] + [(r, "own") for r in _user_rules()]:
        try:
            occ = occurrences(r, now, to)
        except (KeyError, ValueError, TypeError):
            bad += 1
            continue
        aliases = {_norm(a) for a in (r.get("wa") or [])} | {_norm(r["name"])}
        tok = _tok(r["name"])
        for s, e in occ:
            it = _entry(dict(r, start=s, end=e), src)
            probe = {"start": s, "end": e, "tok": tok}
            for i in near(s):
                o = online[i]
                if i in used:
                    continue
                if (o["key"] in aliases and abs((o["start"] - s).total_seconds()) < 4 * 86400) or same_contest(probe, o):
                    used.add(i)
                    it.update(start=o["start"], end=o["end"], ref=o["ref"], time=o["time"], url=o["url"],
                              src=f"{src}+{o['src']}", bands=it["bands"] or o["bands"], modes=it["modes"] or o["modes"],
                              cc=it["cc"] or o["cc"])
                    break
            out.append(it)
    out += [o for i, o in enumerate(online) if i not in used]
    out.sort(key=lambda c: (c["start"], c["name"]))
    ws, we = weekend_of(now)
    for c in out:
        c.pop("tok", None)
        c.pop("key", None)
        c["tpl_auto"] = not c["tpl"]           # the log template guessed: VHF+ → EDI, HF → general
        c["tpl"] = c["tpl"] or ("vhf-r1" if c["cls"] == "vhf" else "gen-hf")
        c["running"] = c["start"] <= now < c["end"]
        c["weekend"] = c["start"] < we and c["end"] > ws
        c["start"], c["end"] = c["start"].isoformat(), c["end"].isoformat()
    return {"contests": out, "weekend": [ws.isoformat(), we.isoformat()], "now": now.isoformat(),
            "sources": sources, "rules": len(RULES), "own": len(_user_rules()), "own_bad": bad,
            "own_path": USER_PATH, "templates": _tpl_names()}


def register(app):
    from flask import jsonify, request

    @app.route("/api/hamcal/meteors")
    def api_hamcal_meteors():
        """SETTINGS › CALENDAR › METEORS: the showers of the next 12 months for the latitude of the station."""
        try:
            import station
            lat = float(request.args.get("lat") or station.load()["lat"])
        except (TypeError, ValueError, KeyError, ImportError):
            lat = 48.7
        return jsonify({"lat": lat, "showers": meteors(lat), "now": dt.datetime.now(dt.timezone.utc).isoformat()})

    @app.route("/api/hamcal/contests")
    def api_hamcal_contests():
        """SETTINGS › CALENDAR › CONTESTS: built-in rules + data\\hamcal.json + WA7BNM (refresh=1: download now)."""
        return jsonify(contests(force=request.args.get("refresh") == "1"))

    @app.route("/api/hamcal/detail")
    def api_hamcal_detail():
        """Mode, bands, exchange, rules link of a WA7BNM contest (ref of its details page)."""
        try:
            return jsonify(wa_detail(request.args.get("ref", "")))
        except Exception as e:
            return jsonify({"error": str(e)[:200]}), 502
