"""Le Bain's own schedule: the free afternoon parties, and nights Resident Advisor doesn't list."""
import json
import os
import sys
import unittest
from datetime import date, datetime
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

PAGE = """<h1>UPCOMING EVENTS</h1><h2>—</h2>
<h2><strong>WEDNESDAY 12/23</strong><br><strong>(10pm) Dance Dance Dance: DJ Moma &amp; Friends</strong> <strong>(Each &amp; Every Wednesday)</strong></h2>
<h2><strong>FRIDAY 12/25</strong> <strong>(2pm) Le Bain Sunset</strong> <strong>(10pm) Vanessa Damiani &amp; Hypebeck</strong></h2>
<h2><strong>SATURDAY 12/26</strong> <strong>(2pm) Le Bain Sunset: closed</strong> <strong>(10:30pm) Saint James Joy with GE-OLOGY</strong> —</h2>
<h3><strong>THURSDAY 12/31</strong> <a href="https://www.eventbrite.com/e/2005170033548"><strong>(9pm) Le Bain New years Eve 2027</strong></a><strong>: AQUTIE</strong></h3>
<h2><strong>SATURDAY 1/2</strong> <strong>(2pm) Le Bain Sunset</strong></h2>
<p>Tables: call (212) 645-7600 (10pm) Not an event</p>"""


def local(e):
    return datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).strftime("%Y-%m-%d %H:%M")


class LeBainTest(unittest.TestCase):
    def test_schedule_is_read(self):
        got = scrapers.parse_le_bain(PAGE, today=date(2026, 12, 22))
        self.assertEqual([(local(e), e["name"]) for e in got], [
            ("2026-12-23 22:00", "Dance Dance Dance: DJ Moma & Friends"),
            ("2026-12-25 14:00", "Le Bain Sunset"),
            ("2026-12-25 22:00", "Vanessa Damiani & Hypebeck"),
            ("2026-12-26 22:30", "Saint James Joy with GE-OLOGY"),
            ("2026-12-31 21:00", "Le Bain New years Eve 2027: AQUTIE"),
            ("2027-01-02 14:00", "Le Bain Sunset")])
        self.assertEqual(got[4]["url"], "https://www.eventbrite.com/e/2005170033548")
        self.assertEqual({e["venue"] for e in got}, {"Le Bain"})

    def test_nights_resident_advisor_lists_are_left_to_it(self):
        ra = [{"name": "DANCE DANCE DANCE", "date": "2099-12-24T03:00:00+00:00"},
              {"name": "Le Bain Xmas feat. hypebeck, DJ Kamala & Vanessa Damiani", "date": "2099-12-26T03:00:00+00:00"},
              {"name": "Le Bain NYE '27 feat. AQUTIE, Zillion & Ultra Violet", "date": "2100-01-01T02:00:00+00:00"}]
        own = [dict(e, date=e["date"].replace("2026", "2099").replace("2027", "2100"))
               for e in scrapers.parse_le_bain(PAGE, today=date(2026, 12, 22))]
        with patch.object(scrapers, "scrape_ra_venue", return_value=ra), patch.object(scrapers, "parse_le_bain", return_value=own), \
                patch.object(scrapers, "fetch_text", return_value=(200, "")):
            got = scrapers.scrape_le_bain("https://www.lebainnewyork.com/", "UA")
        self.assertEqual([e["name"] for e in got], ["Le Bain Sunset", "Saint James Joy with GE-OLOGY", "Le Bain Sunset"])

    def test_both_sources_are_read(self):
        self.assertIn("Le Bain (own schedule)", {v["name"] for v in scrapers.VENUES})
        with open(os.path.join(os.path.dirname(scrapers.__file__), "eventbrite_organizers.json"), encoding="utf-8") as f:
            self.assertIn("108486086741", {s["id"] for s in json.load(f)["sources"]})


if __name__ == "__main__":
    unittest.main()
