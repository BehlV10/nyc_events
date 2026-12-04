"""Roundup posts -> highlights.json: day headings, ALL WEEKEND sections, daily posts with no day
heading, the SOLD OUT section, and one-day picks that a weekend post runs all weekend."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import sync_post_highlights as sph  # noqa: E402

# Next week's Friday, so the site's own day filter (it drops past days) never hides the fixtures.
_today = datetime.now(sph.EASTERN).date()
FRI = _today + timedelta(days=7 + (4 - _today.weekday()) % 7)
SAT, SUN = FRI + timedelta(days=1), FRI + timedelta(days=2)
DAYNAME = {d: d.strftime("%A, %b %-d").upper() for d in (FRI, SAT)}
WK = f"nyc_weekend_{FRI.isoformat()}.md"
DY = f"nyc_daily_{FRI.isoformat()}.md"

WEEKEND = """<!-- Title: Best things to do in NYC this weekend -->

Hi NYC! Intro.

## 🎄 ALL WEEKEND (FRI–SUN)

### 🗽 Manhattan
* **[Columbus Circle Holiday Market](https://urbanspacemarkets.com/pages/columbus-circle)** @ Columbus Circle · Daily from 11AM · Free · Midtown West — Over 100 booths.

## 📅 {fri}

### 🗽 Manhattan
* **[Brandee Younger](https://www.birdlandjazz.com/tm-event/brandee-younger/)** @ Birdland · 7PM · $35 · Theater District — Jazz harpist.

## 📅 {sat}

### 🌉 Brooklyn
* **[Bonobo](https://x/bonobo)** @ Brooklyn Paramount · 8PM · Flatbush — Downtempo.

## 🎟️ SOLD OUT SHOWS

* **Fri–Sun · Manhattan:** **[Yo La Tengo](https://x/ylt)** @ Bowery Ballroom · 7:30PM · LES — *Sold out*
""".format(fri=DAYNAME[FRI], sat=DAYNAME[SAT])

DAILY = """<!-- Title: Things to do in NYC today: Friday, Dec 4 -->

Hi NYC!

## 🗽 Manhattan
* **[Brandee Younger](https://www.birdlandjazz.com/tm-event/brandee-younger/)** @ Birdland · 7PM · $35 · Theater District — Jazz harpist.
* **[Columbus Circle Holiday Market](https://urbanspacemarkets.com/pages/columbus-circle)** @ Columbus Circle · From 11AM · Free · Midtown West — Booths.

## 🌉 Brooklyn
* **[Not On The Site](https://x/nope)** @ Somewhere · 8PM · Bushwick — Missing.
"""


def _events():
    def ev(name, venue, d, url):
        return {"name": name, "venue": venue, "date": f"{d.isoformat()}T20:00:00-05:00", "url": url,
                "category": "music"}
    return {"venues": [{"venue": "x", "events": [
        ev("Brandee Younger", "Birdland", FRI, "https://www.birdlandjazz.com/tm-event/brandee-younger/"),
        ev("Bonobo", "Brooklyn Paramount", SAT, "https://x/bonobo"),
        ev("Yo La Tengo", "Bowery Ballroom", FRI, "https://x/ylt"),
    ] + [ev("Columbus Circle Holiday Market", "Columbus Circle", d,
             "https://urbanspacemarkets.com/pages/columbus-circle") for d in (FRI, SAT, SUN)]}]}


class ParsePost(unittest.TestCase):
    def test_edition_days_from_file_name(self):
        self.assertEqual(sph.edition_days("/r/nyc_weekend_2026-12-04.md"),
                         (date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 6)))
        self.assertEqual(sph.edition_days(DY), (FRI,))
        self.assertEqual(len(sph.edition_days("nyc_weekday_2026-11-30.md")), 4)
        self.assertEqual(sph.edition_days("weekend_post_nov27-29.md"), ())

    def test_weekend_sections(self):
        picks = sph.parse_post(WEEKEND, FRI.year, (FRI, SAT, SUN))
        got = {p[1]: p[0] for p in picks}
        self.assertEqual(got["Columbus Circle Holiday Market"], (FRI, SAT, SUN))
        self.assertEqual(got["Brandee Younger"], (FRI,))
        self.assertEqual(got["Bonobo"], (SAT,))
        self.assertNotIn("Yo La Tengo", got)   # sold-out section
        self.assertEqual(picks[0][4], "Over 100 booths.")

    def test_daily_post_without_day_headings(self):
        picks = sph.parse_post(DAILY, FRI.year, (FRI,))
        self.assertEqual([p[1] for p in picks], ["Brandee Younger", "Columbus Circle Holiday Market", "Not On The Site"])
        self.assertTrue(all(p[0] == (FRI,) for p in picks))

    def test_old_format_still_parses(self):
        old = "## Friday, Nov 27\n* **[Seven Guitars](https://x/7)** @ Lincoln Center · 2PM\n    Wilson revival.\n"
        self.assertEqual(sph.parse_post(old, 2026), [((date(2026, 11, 27),), "Seven Guitars", "https://x/7",
                                                      "Lincoln Center", "Wilson revival.")])


class Sync(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.events = os.path.join(self.dir, "events.json")
        self.hl = os.path.join(self.dir, "highlights.json")
        with open(self.events, "w") as f:
            json.dump(_events(), f)
        with open(self.hl, "w") as f:
            json.dump([], f)

    def _post(self, name, text):
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def _sync(self, name, text):
        return sph.sync(self._post(name, text), events_path=self.events, highlights_path=self.hl)

    def _hl(self):
        with open(self.hl) as f:
            return json.load(f)

    def test_daily_then_weekend_extends_the_all_weekend_pick(self):
        added, _u, _s, missing = self._sync(DY, DAILY)
        self.assertEqual(added, 2)
        self.assertEqual([m[1] for m in missing], ["Not On The Site"])
        added, updated, skipped, _m = self._sync(WK, WEEKEND)
        self.assertEqual((added, updated, skipped), (1, 1, 1))   # Bonobo added; market extended; Brandee there
        market = next(h for h in self._hl() if "columbus" in h["match"]["name_contains"])
        self.assertEqual((market["start_date"], market["expires"]), (FRI.isoformat(), SUN.isoformat()))

    def test_rerun_adds_nothing(self):
        self._sync(WK, WEEKEND)
        before = self._hl()
        self.assertEqual(self._sync(WK, WEEKEND)[0], 0)
        self.assertEqual(self._hl(), before)

    def test_picks_show_on_the_site(self):
        import template
        self._sync(WK, WEEKEND)
        hls = self._hl()
        for name, venue, d in (("Bonobo", "Brooklyn Paramount", SAT.isoformat()),
                               ("Columbus Circle Holiday Market", "Columbus Circle", SUN.isoformat())):
            self.assertIsNotNone(template._get_event_highlight({"name": name, "venue": venue, "date": d}, hls), name)


class FindListing(unittest.TestCase):
    def test_other_title_at_the_same_venue(self):
        evs = [{"name": "Daily Bread – Vanishing Point Tour", "venue": "Brooklyn Steel", "url": "https://amny/x"},
               {"name": "Illuminate the Farm", "venue": "Queens County Farm Museum", "url": "https://q/f"},
               {"name": "Daily Bread Bakery Pop-up", "venue": "Smorgasburg", "url": "https://s/x"}]
        self.assertEqual(sph.find_listing(evs, "Daily Bread w/ ProbCause & Noetika", "https://axs/1", "Brooklyn Steel")["url"],
                         "https://amny/x")
        self.assertEqual(sph.find_listing(evs, "Winter Lantern Festival: Illuminate the Farm", "https://q/z",
                                          "Queens County Farm Museum")["url"], "https://q/f")
        self.assertIsNone(sph.find_listing(evs, "Daily Bread w/ Guests", "https://axs/2", "Webster Hall"))


class Needles(unittest.TestCase):
    def test_match_text_survives_other_spellings(self):
        self.assertEqual(sph._match_needle("Daily Bread with ProbCause, Noetika"), "daily bread")
        self.assertEqual(sph._match_needle("Ana Gasteyer: Sugar & Booze"), "ana gasteyer")
        self.assertEqual(sph._match_needle("2:22"), "2:22")
        self.assertEqual(sph._venue_needle("The Bell House (Brooklyn, NY)"), "the bell house")
        self.assertEqual(sph._venue_needle("Terminal 5, New York, NY"), "terminal 5")


if __name__ == "__main__":
    unittest.main()
