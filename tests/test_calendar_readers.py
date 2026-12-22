"""The readers in calendar_readers.py, on trimmed copies of the real pages, and the Dec 22, 2026 batch of sources."""
import json
import os
import re
import sys
import unittest
from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calendar_readers  # noqa: E402
import scrapers  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "calendar_readers")


def page(name):
    with open(os.path.join(FIXTURES, name + ".html"), encoding="utf-8") as f:
        return f.read()


def when(event):
    return datetime.fromisoformat(event["date"]).astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M")


def rows():
    with open(os.path.join(ROOT, "discovered_sources.json"), encoding="utf-8") as f:
        return {r["name"]: r for r in json.load(f)["sources"]}


class SquarespacePage(unittest.TestCase):
    def test_one_building(self):
        evs = calendar_readers.parse_squarespace_page(page("gleasons"), "https://www.gleasonsgym.com/events",
                                                      venue="Gleason's Gym", address="130 Water St, Brooklyn, NY 11201")
        got = {e["name"]: when(e) for e in evs}
        self.assertEqual(got["Ringmasters Tournament: opening Night"], "2027-01-23 17:00")
        self.assertEqual(got["Master’s Sparring Technique Clinic - 2 Days"], "2027-01-09 09:00")  # first of two days
        self.assertFalse([n for n in got if "Closing Notice" in n])
        self.assertTrue(all(e["venue"] == "Gleason's Gym" for e in evs))
        self.assertTrue(all(e["url"].startswith("https://www.gleasonsgym.com/events/") for e in evs))

    def test_own_hall_and_the_printed_time(self):
        event, = calendar_readers.parse_squarespace_page(page("mb1800"), "https://mb1800.org/concerts", own_location=True)
        self.assertEqual(when(event), "2027-01-24 17:00")  # the JSON copy says 11 AM
        self.assertEqual((event["venue"], event["address"]),
                         ("Corpus Christi Church", "529 West 121st Street New York, NY, 10027"))

    def test_office_address_is_not_a_hall(self):
        kwargs = rows()["Musica Reginae (own calendar)"]["kwargs"]
        evs = calendar_readers.parse_squarespace_page(page("musicareginae"), "https://www.musicareginae.org/current-season", **kwargs)
        self.assertEqual([e["name"] for e in evs], ["MARIMBA POETICA", "SEVEN SOULS"])
        self.assertEqual({e["venue"] for e in evs}, {"The Church-in-the-Gardens"})

    def test_event_without_a_hall_is_dropped(self):
        bare = re.sub(r'(?s)<li class="eventlist-meta-item eventlist-meta-address.*?</li>', "", page("mb1800"))
        self.assertEqual(calendar_readers.parse_squarespace_page(bare, "https://mb1800.org/concerts", own_location=True), [])


class MuseumsAndStage(unittest.TestCase):
    def test_momath_keeps_in_person_rows(self):
        evs = calendar_readers.parse_momath(page("momath"), "https://momath.org/upcoming-events/", today=date(2026, 12, 22))
        self.assertEqual([when(e) for e in evs], ["2026-12-27 11:00", "2026-12-27 15:00", "2027-01-06 16:00",
                                                  "2027-01-06 19:00", "2027-01-08 18:30"])
        self.assertEqual([e["price"] for e in evs], [None, None, "Free", "Free", "Free"])
        self.assertTrue(evs[2]["name"].startswith("Math Encounters: “Off to the Races"))
        self.assertFalse([e for e in evs if "in person" in e["name"] or "Ask a" in e["name"] or "My Friend" in e["name"]])

    def test_intrepid_leaves_out_virtual_and_undated(self):
        evs = calendar_readers.parse_intrepid(page("intrepid"), "https://intrepidmuseum.org/events/calendar")
        got = {e["name"]: when(e) for e in evs}
        self.assertEqual(got["Inspiration Academy: New Year Kick-Off!"], "2027-01-12 18:00")
        self.assertEqual(got["Overnights January 16"], "2027-01-16 18:00")
        self.assertFalse([n for n in got if "Virtual" in n or n == "Concorde Tour"])

    def test_intrepid_stops_past_the_last_day(self):
        asked = []

        def get(url):
            asked.append(url)
            return page("intrepid")
        with mock.patch.object(calendar_readers.time, "sleep"):
            calendar_readers.fetch_intrepid(get, "https://x/c", date(2027, 1, 1))
            self.assertEqual(asked, ["https://x/c"])
            calendar_readers.fetch_intrepid(get, "https://x/c", date(2030, 1, 1), pages=3)
        self.assertEqual(asked[1:], ["https://x/c", "https://x/c?page=1", "https://x/c?page=2"])

    def test_qpac(self):
        evs = calendar_readers.parse_qpac(page("qpac"), "https://qpac.qcc.cuny.edu/all-events.html")
        got = {e["name"]: when(e) for e in evs}
        self.assertEqual(got["The Rainbow Fish Musical"], "2027-02-27 11:30")
        self.assertEqual(got["GRAND SHANGHAI CIRCUS"], "2027-02-28 15:00")
        self.assertTrue(all(e["url"].startswith("https://qpac.qcc.cuny.edu/QPAC-Events/") for e in evs))


class BatchRows(unittest.TestCase):
    def test_drop_rules(self):
        cases = {
            "Casa Belvedere (own calendar)": ("Adult Cooking Class", "Writing the Italian in Your Memories: Virtual Writing Workshop"),
            "Marine Park Alliance (own calendar)": ("Mulchfest ’27", "Marine Park Blood Drive"),
            "Gleason's Gym (own calendar)": ("Ringmasters Tournament: opening Night", "TBA: Club or Tournament Show"),
            "New York Society for Ethical Culture (own calendar)": ("Practical Ethics: To Whom the Greater Duty?", "Midweek Meditation (Online)"),
        }
        have = rows()
        for name, (keep, drop) in cases.items():
            rx = re.compile(have[name]["drop_re"])
            self.assertIsNone(rx.search(keep), name)
            self.assertIsNotNone(rx.search(drop), name)

    def test_every_row_loads_with_its_settings(self):
        loaded = {s["name"]: s for s in scrapers.load_discovered_sources()}
        batch = {n: r for n, r in rows().items() if r.get("added") == "2026-12-22"}
        self.assertEqual(len(batch), 16)
        for name, row in batch.items():
            self.assertEqual(loaded[name].get("kwargs", {}), row.get("kwargs", {}), name)

    def test_event_without_a_place_is_dropped(self):
        def feed(url, ua):
            return [{"name": "Storytime", "venue": None}, {"name": "Walk", "venue": "Salt Marsh Nature Center"}]
        run = scrapers._discovered_scraper(feed, venue_name="Somewhere", require_place=True)
        self.assertEqual([e["name"] for e in run("u", "ua")], ["Walk"])
        self.assertEqual(len(scrapers._discovered_scraper(feed)("u", "ua")), 2)

    def test_pins(self):
        for venue, hood in (("Intrepid Museum", "Hell's Kitchen"), ("Salt Marsh Nature Center", "Marine Park")):
            self.assertEqual(resolve_event_geo({"name": "x", "venue": venue})["neighborhood"], hood)


if __name__ == "__main__":
    unittest.main()
