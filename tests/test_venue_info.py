"""Venue page redesign: venue_info.json, the opening-hours reader, facts from listings, and the page."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import venue_info as VI  # noqa: E402
import venue_pages  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from tests.test_hubs import _dated, _day_at  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HoursReader(unittest.TestCase):
    def test_common_forms(self):
        w = VI.parse_hours("Mo-Th 17:00-02:00, Fr-Sa 16:00-04:00, Su 15:00-02:00")
        self.assertEqual(VI.hours_rows(w), [("Mon–Thu", "5 PM–2 AM"), ("Fri–Sat", "4 PM–4 AM"), ("Sun", "3 PM–2 AM")])
        self.assertEqual(VI.schema_hours(w)[0], "Mo-Th 17:00-02:00")
        w = VI.parse_hours("Mo, Tu, Th 07:30-19:00; We, Fr-Su 07:30-20:00")
        self.assertEqual(w[2], [(450, 1200)])
        self.assertEqual(VI.hours_rows(VI.parse_hours("17:00-01:00")), [("Every day", "5 PM–1 AM")])
        self.assertEqual(VI.hours_rows(VI.parse_hours("24/7")), [("Every day", "Open 24 hours")])

    def test_past_midnight_and_closed_days(self):
        w = VI.parse_hours("Su 12:00-26:00; Mo-We 14:00-26:00")
        self.assertEqual(w[6], [(720, 1560)])
        self.assertEqual(VI.hours_rows(w), [("Mon–Wed", "2 PM–2 AM"), ("Sun", "noon–2 AM")])
        w = VI.parse_hours("We-Su 12:00-16:00; Th off; Fr off")
        self.assertEqual(VI.hours_rows(w)[1], ("Thu–Fri", "Closed"))
        self.assertIsNone(w[0], "a day no rule names stays unknown, not closed")

    def test_anything_unusual_is_unreadable_rather_than_wrong(self):
        for text in ("Mo-Su 10:00-17:30; Dec 25 off", "Th-Sa 21:00-24:00+", "Su,PH off", '"by appointment"',
                     "Mo-Fr sunrise-sunset", "", None, "Mo-Fr 25:00-26:00"):
            self.assertIsNone(VI.parse_hours(text), text)


class InfoFile(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "venue_info.json"), encoding="utf-8") as f:
            self.info = json.load(f)

    def test_every_entry_reads_well(self):
        self.assertGreater(len(self.info), 400)
        for slug, e in self.info.items():
            self.assertEqual(slug, venue_pages.venue_slug(slug), slug)
            self.assertTrue(e.get("kind") and len(e["kind"]) <= 40, slug)
            about = e.get("about") or ""
            self.assertTrue(25 <= len(about) <= 320, f"{slug}: {len(about)} chars")
            self.assertTrue(about.endswith((".", "!")), slug)
            self.assertNotRegex(about, r"https?://|www\.", slug)
            if "website" in e:
                self.assertRegex(e["website"], r"^https?://[^\s/]+\.[a-z]{2,}", slug)
                self.assertNotRegex(e["website"], r"eventbrite|ticketmaster|facebook\.com|instagram\.com", slug)
            if "hours" in e:
                self.assertIsNotNone(VI.parse_hours(e["hours"]), f"{slug}: {e['hours']}")
            if "wheelchair" in e:
                self.assertIn(e["wheelchair"], ("yes", "limited", "no"))
            if {"phone", "wheelchair"} & set(e):
                self.assertEqual(e.get("source"), "osm", slug)

    def test_known_entries(self):
        self.assertEqual(self.info["smalls-jazz-club"]["kind"], "Jazz club")
        self.assertIn("hours", self.info["blue-note-jazz-club"])
        self.assertNotIn("hours", self.info["bryant-park"], "matched the park's café, not the park")


def _sample():
    return _dated({
        "Arlene Feed": [
            (f"Band Night {i}", _day_at(1 + i, 19), {"venue": "Arlene's Grocery", "category": "music", "price": "$10"})
            for i in range(4)
        ] + [("Live Band Karaoke", _day_at(2, 20), {"venue": "Arlene's Grocery", "category": "music", "price": "$15"}),
             ("Free Comedy", _day_at(3, 21), {"venue": "Arlene's Grocery", "category": "comedy", "price": "Free"}),
             ("Open Mic", _day_at(4, 21), {"venue": "Arlene's Grocery", "category": "comedy", "price": "Free"})],
        "Mercury Feed": [(f"Late Set {i}", _day_at(1 + i, 22), {"venue": "Mercury Lounge", "category": "music"})
                         for i in range(3)],
        "Bowery Feed": [(f"Show {i}", _day_at(1 + i, 20), {"venue": "Bowery Ballroom", "category": "music"})
                        for i in range(3)],
    })


class VenuePage(unittest.TestCase):
    def setUp(self):
        self.venues = venue_pages.venue_index(_sample())
        self.v = self.venues["arlenes-grocery"]
        self.page = venue_pages.render_venue_page(self.v, self.venues, "https://nycfunevents.com")

    def test_description_kind_and_facts(self):
        info = VI.info_for("arlenes-grocery")
        self.assertIn(info["kind"], self.page)
        self.assertIn(info["about"].replace("'", "&#x27;")[:40], self.page)
        self.assertIn("Good to know", self.page)
        self.assertIn("Events start", self.page)
        self.assertIn("<dd>Mostly 7–9 PM</dd>", self.page)
        self.assertRegex(self.page, r"<dt>Tickets</dt><dd>Free–\$1[05]</dd>")
        self.assertIn('id="v-hours"', self.page)
        self.assertIn("OpenStreetMap", self.page)
        self.assertIn("Directions", self.page)
        self.assertIn('href="events.ics"', self.page)

    def test_structured_data(self):
        blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', self.page, re.S)]
        place = blocks[0]
        self.assertEqual(place["@type"], "MusicVenue")
        self.assertEqual(place["description"], VI.info_for("arlenes-grocery")["about"])
        self.assertTrue(place["openingHours"])
        self.assertEqual(len(place["event"]), 7)

    def test_rows_carry_an_end_for_the_past_event_script(self):
        ends = re.findall(r'data-end="([^"]+)"', self.page)
        self.assertEqual(len(ends), 7)
        starts = re.findall(r'<time class="ev-t" datetime="([^"]+)"', self.page)
        self.assertEqual(datetime.fromisoformat(ends[0]) - datetime.fromisoformat(starts[0]), timedelta(hours=3))
        self.assertIn("Date.parse(li.getAttribute('data-end'))<now", self.page)

    def test_category_and_free_chips(self):
        self.assertIn('data-k="cat" data-v="music"', self.page)
        self.assertIn('data-k="cat" data-v="comedy"', self.page)
        self.assertIn('data-k="free"', self.page)

    def test_nearby_venues_by_distance(self):
        near = venue_pages._nearby(self.v, self.venues)
        self.assertEqual([o["slug"] for o, _ in near][:2], ["mercury-lounge", "bowery-ballroom"])
        self.assertIn("Nearby venues", self.page)
        self.assertRegex(self.page, r'href="\.\./mercury-lounge/".*?0\.\d mi')

    def test_venue_without_notes_gets_a_plain_description(self):
        v = dict(self.v, slug="some-new-venue", name="Some New Venue")
        page = venue_pages.render_venue_page(v, self.venues, "https://nycfunevents.com")
        self.assertIn("Some New Venue is a venue in Lower East Side, Manhattan. Its listings here are mostly music and comedy.", page)
        self.assertIn("Music venue", page)
        self.assertNotIn('id="v-hours"', page)

    def test_one_kind_of_listing_gets_no_chips(self):
        page = venue_pages.render_venue_page(self.venues["bowery-ballroom"], self.venues, "https://nycfunevents.com")
        self.assertNotIn('class="v-bar"', page)

    def test_venue_notes_stay_off_the_public_site(self):
        import scripts.prepare_deploy as P
        self.assertIn("venue_info.json", P.PRIVATE_FILES)

    def test_directory_has_kinds_and_search(self):
        page = venue_pages.render_venue_directory(self.venues, "https://nycfunevents.com")
        self.assertIn('id="v-find"', page)
        self.assertIn(VI.info_for("arlenes-grocery")["kind"], page)
        js = page[page.index("<script>\n(function(){"):]
        self.assertLess(js.index("getElementById('v-find')"), js.index("if(!list) return"),
                        "the search box works on the directory, which has no event list")

    def test_writes_pages(self):
        with tempfile.TemporaryDirectory() as d:
            venue_pages.write_venue_pages(d, self.venues, "https://nycfunevents.com")
            self.assertTrue(os.path.exists(os.path.join(d, "venues", "arlenes-grocery", "index.html")))


class FactsFromListings(unittest.TestCase):
    def _e(self, hour, price=None, day=1):
        t = datetime.now(EASTERN).replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=day)
        return {"_time": t, "price": price, "name": "x"}

    def test_start_times(self):
        self.assertEqual(venue_pages._start_text([self._e(19)] * 5 + [self._e(21)]), "Usually 7 PM")
        self.assertEqual(venue_pages._start_text([self._e(19)] * 3 + [self._e(21)] * 3), "Mostly 7–9 PM")
        self.assertIsNone(venue_pages._start_text([self._e(19)]))

    def test_prices(self):
        self.assertEqual(venue_pages._price_text([self._e(19, "Free")] * 3), "Free")
        self.assertEqual(venue_pages._price_text([self._e(19, "$10")] * 4 + [self._e(19, "$25")] * 4), "$10–$25")
        self.assertEqual(venue_pages._price_text([self._e(19, "$20")] * 3), "$20")
        self.assertIsNone(venue_pages._price_text([self._e(19)] * 3))

    def test_nights(self):
        week = [self._e(20, day=d) for d in range(1, 8)]
        self.assertEqual(venue_pages._nights_text(week), "Most nights")
        fri = [e for e in week if e["_time"].weekday() in (4, 5)] * 3
        self.assertEqual(venue_pages._nights_text(fri), "Fridays & Saturdays")


if __name__ == "__main__":
    unittest.main()
