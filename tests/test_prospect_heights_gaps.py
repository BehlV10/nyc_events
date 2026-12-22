"""Events a hand-made Prospect Heights list had and the site lacked (Dec 14-20, 2026)."""
import os
import sys
import unittest
from datetime import date, datetime, timezone
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import neighborhood_pages  # noqa: E402
import scrapers  # noqa: E402
import template  # noqa: E402


def _event(name, venue, when, source, url, **extra):
    t = datetime.fromisoformat(when)
    return {"name": name, "venue": venue, "date": when, "_time": t, "_source_venue": source, "url": url,
            "category": "gaming", **extra}


class MergeTest(unittest.TestCase):
    def test_street_name_is_not_a_venue_name(self):
        out = template._merge_duplicates([
            _event("Trivia Night at Washington Commons", "Washington Commons", "2026-12-16T20:00:00-05:00",
                   "NYC Trivia List", "https://a.example/commons", lat=40.6754426, lng=-73.9634657),
            _event("Trivia Night: A Court of Splintered Harmony", "667 Washington Ave (Brooklyn, NY)",
                   "2026-12-16T19:30:00-05:00", "Love & Legends Books", "https://b.example/court",
                   lat=40.6771907, lng=-73.9634223)])
        self.assertEqual(len(out), 2)

    def test_addresses_still_compare_by_street(self):
        words = template._plain_venue_words
        self.assertTrue(words("124b Allen Street, New York, NY 10002") & words("125 Allen St"))
        self.assertTrue(words("667 Washington Ave") & words("667 Washington Avenue (Brooklyn, NY)"))
        self.assertFalse(words("667 Washington Ave (Brooklyn, NY)") & words("Washington Commons"))
        self.assertFalse(words("12 West 31st St") & words("40 West 42nd St"))

    def test_accents_do_not_split_a_show(self):
        out = template._merge_duplicates([
            _event("Joé Dwèt Filé", "Barclays Center", "2026-12-19T19:00:00-05:00", "DoNYC Citywide", "https://a.example/1"),
            _event("Joé Dwet Filé", "Barclays Center (Brooklyn, NY)", "2026-12-19T20:00:00-05:00", "Ticketmaster NYC",
                   "https://www.ticketmaster.com/x/event/300064C49A3754D5")])
        self.assertEqual(len(out), 1)


class LightscapeNightsTest(unittest.TestCase):
    HTML = """<h2>Special Nights</h2>
      <p><strong>Thursday December 10 &amp; 17</strong>: <a href="/visit/event/lightscape_21_plus">21+ Nights</a></p>
      <p><strong>Thursday, December 3 &amp; Friday, December 18, 4&nbsp;p.m.</strong>:
         <a href="/visit/event/lightscape_sensory_friendly">Sensory-Friendly Early Entry</a></p>
      <p><strong>Supporters</strong>: Don't miss the <a href="/visit/event/lightscape_family_benefit"><strong>Lightscape
         Family Benefit</strong></a> on Tuesday, December&nbsp;8.</p>"""

    def nights(self, today):
        return scrapers._lightscape_special_nights(
            BeautifulSoup(self.HTML, "html.parser"), "https://www.bbg.org/lightscape", date(2026, 11, 20), date(2027, 1, 3), today)

    def test_upcoming_nights(self):
        adults, sensory = self.nights(date(2026, 12, 14))
        self.assertEqual((adults["name"], adults["date"]), ("Lightscape 21+ Night", "2026-12-17T05:00:00+00:00"))
        self.assertTrue(adults["time_unknown"])
        self.assertEqual((sensory["name"], sensory["date"]),
                         ("Lightscape Sensory-Friendly Early Entry", "2026-12-18T21:00:00+00:00"))
        self.assertNotIn("time_unknown", sensory)
        self.assertEqual(sensory["url"], "https://www.bbg.org/visit/event/lightscape_sensory_friendly")

    def test_past_nights_drop_and_the_clock_is_not_a_day(self):
        self.assertEqual(len(self.nights(date(2026, 11, 25))), 4)
        self.assertEqual(self.nights(date(2026, 12, 19)), [])


class SourcesTest(unittest.TestCase):
    def test_museum_and_library_land_on_the_prospect_heights_page(self):
        for venue, address in (("Brooklyn Museum", "200 Eastern Parkway, Brooklyn, NY 11238"),
                               ("Brooklyn Public Library Central Branch", "10 Grand Army Plz, Brooklyn, NY 11238")):
            self.assertIn("prospect-heights", neighborhood_pages.areas_of({"name": "x", "venue": venue, "address": address}))

    def test_registered(self):
        names = {v["name"] for v in scrapers.VENUES}
        self.assertLessEqual({"Brooklyn Symphony Orchestra", "Brooklyn Community Board 6", "Brooklyn Museum: Art of Manga"}, names)

    def test_cb6_keeps_public_events_only(self):
        def ev(name, venue="Some Hall", address="1 Main St, Brooklyn, NY"):
            return {"name": name, "venue": venue, "address": address}
        feed = [ev("Brooklyn Community Board Application Workshop"), ev("CB6 Full Board Meeting"),
                ev("Winter Recess — Schools Closed"), ev("Transportation Committee", "Zoom"),
                ev("Grown-Up Bike Bus", None, None), ev("Budget Workshop", "Zoom")]
        with mock.patch.object(scrapers, "scrape_tribe_events_api", return_value=feed):
            out = scrapers.scrape_brooklyn_cb6("https://x", "ua")
        self.assertEqual([e["name"] for e in out], ["Brooklyn Community Board Application Workshop"])

    def test_orchestra_is_named_in_its_titles(self):
        page = "".join(f'''<article class="eventlist-event eventlist-event--upcoming">
            <a class="eventlist-title-link" href="/events/x">{t}</a><time class="event-date" datetime="2099-12-20"></time>
            <time class="event-time-localized-start">7:00 PM</time><div class="eventlist-description"></div></article>'''
                       for t in ("Claire Lewis: Majestic Fifths", "Pop-Up Performance"))
        resp = mock.Mock(status_code=200, text=page, raise_for_status=lambda: None)
        src = next(v for v in scrapers.VENUES if v["name"] == "Brooklyn Symphony Orchestra")
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            out = src["scraper"](src["url"], "ua", **src["kwargs"])
        self.assertEqual([e["name"] for e in out],
                         ["Brooklyn Symphony Orchestra: Majestic Fifths", "Brooklyn Symphony Orchestra: Pop-Up Performance"])


if __name__ == "__main__":
    unittest.main()
