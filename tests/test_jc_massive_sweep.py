"""Tests for Jersey City parsers (Tockify, Dungeon Books, LSC After Dark), geo guards, and JC pins."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calendar_readers as cr  # noqa: E402
import nyc_geo  # noqa: E402
import scrapers  # noqa: E402
import venues_geo  # noqa: E402


class TockifyParserTests(unittest.TestCase):
    def test_parses_events_with_custom_link_detail_fallback_and_categories(self):
        payload = {
            "events": [
                {
                    "eid": {"uid": "1022", "tid": 1799364600000},
                    "when": {
                        "start": {"millis": 1799364600000},
                        "end": {"millis": 1799371800000},
                        "allDay": False,
                    },
                    "content": {
                        "summary": {"text": "Olive Oil Mixer"},
                        "description": {"text": "Tasting and networking."},
                        "place": "Casa Colombo",
                        "address": "380 Monmouth St, Jersey City, NJ 07302",
                        "customButtonLink": "https://example.com/tickets",
                        "location": {"latitude": 40.7225, "longitude": -74.0491},
                        "tagset": {"tags": {"default": ["Music"]}},
                    },
                },
                {
                    "eid": {"uid": "1021", "tid": 1799503200000},
                    "when": {"start": {"millis": 1799503200000}, "allDay": True},
                    "content": {
                        "summary": {"text": "Spring Open House"},
                        "place": "Nimbus Arts Center",
                        "address": "329 Warren St, Jersey City, NJ 07302",
                        "tagset": {"tags": {"default": ["Dance"]}},
                    },
                },
                {
                    "when": {"start": {"millis": 1799517600000}},
                    "content": {
                        "summary": {"text": "Fallback Page Link"},
                        "address": "157A First St, Jersey City, NJ",
                        "tagset": {"tags": {"default": ["Comedy"]}},
                    },
                },
                # Skipped cases: virtual venue, missing title, missing place+address
                {
                    "when": {"start": {"millis": 1799517600000}},
                    "content": {"summary": {"text": "Zoom Talk"}, "place": "Online Webinar"},
                },
                {
                    "when": {"start": {"millis": 1799517600000}},
                    "content": {"summary": {"text": ""}, "place": "SMUSH Gallery"},
                },
                {
                    "when": {"start": {"millis": 1799517600000}},
                    "content": {"summary": {"text": "No Location Event"}},
                },
            ]
        }
        evs = cr.parse_tockify(
            json.dumps(payload),
            calname="jcartevents",
            page_url="https://jerseycityartscouncil.org/calendar",
            default_category="art",
        )
        self.assertEqual(len(evs), 3)
        self.assertEqual(evs[0]["name"], "Olive Oil Mixer")
        self.assertEqual(evs[0]["url"], "https://example.com/tickets")
        self.assertEqual(evs[0]["category"], "music")
        self.assertEqual(evs[0]["lat"], 40.7225)
        self.assertIn("ends_at", evs[0])
        self.assertFalse(evs[0]["time_unknown"])

        self.assertEqual(evs[1]["url"], "https://tockify.com/jcartevents/detail/1021/1799503200000")
        self.assertEqual(evs[1]["category"], "dance")
        self.assertTrue(evs[1]["time_unknown"])

        self.assertEqual(evs[2]["url"], "https://jerseycityartscouncil.org/calendar")
        self.assertEqual(evs[2]["venue"], "157A First St")
        self.assertEqual(evs[2]["category"], "comedy")

    def test_category_branches_and_invalid_payload(self):
        self.assertEqual(cr._tockify_category(["Theater"], "art"), "theater")
        self.assertEqual(cr._tockify_category(["Film"], "art"), "film")
        self.assertEqual(cr._tockify_category(["Literary"], "art"), "books")
        self.assertEqual(cr._tockify_category(["Visual Art"], "community"), "art")
        self.assertEqual(cr._tockify_category(["Other"], None), "community")
        with self.assertRaises(RuntimeError):
            cr.parse_tockify({"bad": True}, calname="jcartevents")


class DungeonBooksParserTests(unittest.TestCase):
    def test_parses_cards_dedupes_featured_and_skips_bad_dates(self):
        html = """
        <ul>
          <li data-day="2027-01-25">
            <img src="https://ik.imagekit.io/hievents/rpg.png" />
            <p>Tabletop RPG</p>
            <h3>Dungeons &amp; Dragons: Monday Table</h3>
            <p>Mon Jan 25, 7pm</p>
            <span>From $30</span>
            <a href="https://app.hi.events/event/1/dd">Get tickets</a>
          </li>
          <li data-day="2027-01-25">
            <p>Tabletop RPG</p>
            <h4>Dungeons &amp; Dragons: Monday Table</h4>
            <p>Mon Jan 25, 7pm</p>
            <span>From $30</span>
            <a href="https://app.hi.events/event/1/dd">Get tickets</a>
          </li>
          <li data-day="2027-01-28">
            <p>Books &amp; clubs</p>
            <h4>Sci-Fi Book Club: Neuromancer</h4>
            <p>Thu Jan 28, 7:30pm</p>
            <span>Free</span>
            <a href="/event/2/scifi">Get tickets</a>
          </li>
          <li data-day="not-a-date"><h4>Invalid Date</h4></li>
          <li data-day="2027-01-29"><p>No Title</p></li>
        </ul>
        """
        evs = cr.parse_dungeon_books(html, "https://dungeonbooks.com/events")
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["name"], "Dungeons & Dragons: Monday Table")
        self.assertEqual(evs[0]["category"], "games")
        self.assertEqual(evs[0]["price"], "From $30")
        self.assertEqual(evs[0]["image"], "https://ik.imagekit.io/hievents/rpg.png")
        self.assertEqual(evs[0]["venue"], "Dungeon Books")
        self.assertEqual(evs[1]["category"], "books")
        self.assertEqual(evs[1]["price"], "Free")
        self.assertEqual(evs[1]["url"], "https://dungeonbooks.com/event/2/scifi")
        self.assertEqual(cr.parse_dungeon_books("", "https://dungeonbooks.com/events"), [])


class LscAfterDarkParserTests(unittest.TestCase):
    def test_parses_events_and_ignores_invalid_or_duplicate_links(self):
        html = """
        <div class="container wysiwyg">
          <p><img src="https://lsc.org/download_file/view_inline/15855" /></p>
          <h3>Twilight Rave<br/>(January 23)</h3>
          <p>On January 23rd, sink your teeth into LSC After Dark: Twilight Rave with music and food.</p>
          <a href="https://lsc.org/buy-tickets/lsc-after-dark/2027-01-23">Get tickets now!</a>
          <a href="https://lsc.org/buy-tickets/lsc-after-dark/2027-01-23">Duplicate link</a>
        </div>
        <div class="container wysiwyg">
          <h3>LSC After Dark: Space Disco (Feb 18)</h3>
          <a href="/buy-tickets/lsc-after-dark/2027-02-18">Tickets</a>
        </div>
        <div class="container wysiwyg">
          <a href="/buy-tickets/lsc-after-dark/2027-02-31">Bad date</a>
        </div>
        """
        evs = cr.parse_lsc_after_dark(html, "https://lsc.org/explore/lsc-after-dark")
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["name"], "LSC After Dark: Twilight Rave")
        self.assertEqual(evs[0]["venue"], "Liberty Science Center")
        self.assertEqual(evs[0]["category"], "nightlife")
        self.assertIn("ends_at", evs[0])
        self.assertEqual(evs[0]["image"], "https://lsc.org/download_file/view_inline/15855")
        self.assertIn("sink your teeth", evs[0]["description"])
        self.assertEqual(evs[1]["name"], "LSC After Dark: Space Disco")
        self.assertEqual(evs[1]["url"], "https://lsc.org/buy-tickets/lsc-after-dark/2027-02-18")
        self.assertEqual(cr.parse_lsc_after_dark("", "https://lsc.org/explore/lsc-after-dark"), [])


class JerseyCityGeoAndPinsTests(unittest.TestCase):
    def test_jc_heights_classified_as_jersey_city_while_hoboken_stays_nj(self):
        self.assertEqual(nyc_geo.outside_area("", 40.74532, -74.04889), "jersey_city")  # The Hutton (JC Heights)
        self.assertEqual(nyc_geo.outside_area("", 40.7520, -74.0510), "jersey_city")    # North JC Heights
        self.assertEqual(nyc_geo.outside_area("", 40.7440, -74.0324), "nj")             # Hoboken

    def test_nyc_zip_never_resolves_to_jersey_city_pin(self):
        # Curated JC pin must resolve for JC address, never for an NYC ZIP code
        g_jc = venues_geo.resolve_event_geo({"venue": "Barrow Mansion", "address": "83 Wayne St, Jersey City, NJ 07302"})
        self.assertIsNotNone(g_jc)
        self.assertEqual(g_jc["neighborhood"], "Jersey City")
        self.assertIsNone(venues_geo.resolve_event_geo({"venue": "Barrow Mansion", "address": "83 Wayne St, New York, NY 10012"}))

        # Verified JC OSM pin in venue_pins.json must also reject an NYC ZIP code
        g_ver = venues_geo.resolve_event_geo({"venue": "Keyhole Bar", "address": "242 Bay St, Jersey City, NJ 07302"})
        self.assertIsNotNone(g_ver)
        self.assertEqual(g_ver["neighborhood"], "Jersey City")
        self.assertIsNone(venues_geo.resolve_event_geo({"venue": "Keyhole Bar", "address": "100 Main St, New York, NY 10001"}))

    def test_registry_and_verified_jc_pins_integrity(self):
        self.assertIn("tockify", scrapers.GENERIC_SCRAPERS)
        names = [v["name"] for v in scrapers._ALL_VENUES]
        urls = [v["url"] for v in scrapers._ALL_VENUES]
        self.assertEqual(len(names), len(set(names)), "Duplicate scraper names in _ALL_VENUES")
        self.assertEqual(len(urls), len(set(urls)), "Duplicate scraper URLs in _ALL_VENUES")

        with open(os.path.join(ROOT, "venue_pins.json"), encoding="utf-8") as f:
            pins = json.load(f)["pins"]
        jc_pins = [p for p in pins.values() if p.get("neighborhood") == "Jersey City"]
        self.assertGreaterEqual(len(jc_pins), 1000)
        for p in jc_pins:
            self.assertEqual(nyc_geo.outside_area("", p["lat"], p["lng"]), "jersey_city", p["name"])


if __name__ == "__main__":
    unittest.main()
