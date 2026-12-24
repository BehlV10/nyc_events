"""Tests for Flushing, Long Island City, and Niantic Campfire Pokemon GO sources."""
import json
import os
import sys
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calendar_readers  # noqa: E402
import scrapers  # noqa: E402
import venue_night_readers  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

EASTERN = ZoneInfo("America/New_York")


def _when_et(event):
    return datetime.fromisoformat(event["date"]).astimezone(EASTERN).strftime("%Y-%m-%d %H:%M")


class ProjectTcgReader(unittest.TestCase):
    def test_parses_flushing_and_queens_shows(self):
        path = os.path.join(ROOT, "tests", "fixtures", "calendar_readers", "project_tcg.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        evs = calendar_readers.parse_project_tcg(html, "https://projecttcg.com/upcoming-card-shows/",
                                                 today=date(2026, 12, 23))
        self.assertEqual(len(evs), 3)
        by_venue = {e["venue"]: e for e in evs}
        qcm = by_venue["Queens Center Mall"]
        self.assertEqual(_when_et(qcm), "2027-01-02 00:00")
        self.assertTrue(qcm["time_unknown"])
        self.assertEqual(qcm["price"], "Free")
        self.assertIn("end", qcm)

        sheraton = by_venue["Sheraton LaGuardia East Hotel"]
        self.assertEqual(_when_et(sheraton), "2027-01-09 00:00")
        self.assertEqual(sheraton["address"], "135-20 39th Ave, Flushing, NY 11354")
        self.assertIn("sheraton-hotel-trading-card-show-jan-9th-2027", sheraton["url"])

        qc = by_venue["Queens College"]
        self.assertEqual(qc["address"], "65-30 Kissena Blvd, Flushing, NY 11367")
        self.assertEqual(qc["url"], "https://projecttcg.com/upcoming-card-shows/")


class CardQuestReader(unittest.TestCase):
    def test_reads_weekly_tournaments_and_skips_monthly(self):
        path = os.path.join(ROOT, "tests", "fixtures", "venue_nights", "card_quest.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        evs = venue_night_readers.parse_card_quest(html, "https://www.cardquestinc.com/events",
                                                   today=date(2026, 12, 23))
        names = {e["name"] for e in evs}
        self.assertEqual(names, {"Friday Night Magic Draft", "Yu-Gi-Oh! OTS Tournament", "Digimon Tournament"})
        self.assertNotIn("Yu-Gi-Oh! Goat Format Tournament", names)
        first_fnm = min((e for e in evs if e["name"] == "Friday Night Magic Draft"), key=lambda e: e["date"])
        self.assertEqual(_when_et(first_fnm), "2026-12-25 18:30")
        self.assertEqual(first_fnm["price"], "$15")
        self.assertEqual(first_fnm["venue"], "Card Quest Inc.")


class CampfireReader(unittest.TestCase):
    def test_filters_to_nyc_and_builds_direct_campfire_links(self):
        sample = [
            {
                "id": "m1",
                "mapObjectType": "CA_EVENT",
                "event": {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "name": "Lugia Raid Hour (Flushing)",
                    "eventTime": "2026-12-30T22:50:00Z",
                    "eventEndTime": "2026-12-30T23:50:00Z",
                    "address": "Queens Library at Flushing, Flushing, NY, USA",
                    "details": "Meet in front of the library before 6 PM!",
                    "createdByCommunityAmbassador": True,
                    "club": {"id": "c1", "name": "Pokémon Go Flushing Community", "game": "PGO"},
                    "members": {"totalCount": 43},
                    "mapObjectLocation": {"latitude": 40.7577, "longitude": -73.8288},
                },
            },
            {
                "id": "m2",
                "mapObjectType": "CA_EVENT",
                "event": {
                    "id": "22222222-2222-2222-2222-222222222222",
                    "name": "Raid Hour Lugia",
                    "eventTime": "2026-12-30T22:30:00Z",
                    "address": "Pier A Park, Hoboken, NJ, USA",
                    "createdByCommunityAmbassador": True,
                    "club": {"id": "c2", "name": "Hoboken Trainer Club", "game": "PGO"},
                    "members": {"totalCount": 20},
                    "mapObjectLocation": {"latitude": 40.7368, "longitude": -74.0273},
                },
            },
            {
                "id": "m3",
                "mapObjectType": "EVENT",
                "event": {
                    "id": "33333333-3333-3333-3333-333333333333",
                    "name": "Solo test raid",
                    "eventTime": "2027-01-06T22:00:00Z",
                    "address": "Bryant Park, New York, NY, USA",
                    "createdByCommunityAmbassador": False,
                    "club": {"id": "c3", "name": "Test Group", "game": "PGO"},
                    "members": {"totalCount": 1},
                    "mapObjectLocation": {"latitude": 40.7536, "longitude": -73.9832},
                },
            },
        ]
        evs = calendar_readers.parse_campfire_map_objects(sample)
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertEqual(ev["name"], "Pokémon GO: Lugia Raid Hour (Flushing)")
        self.assertEqual(ev["url"], "https://campfire.scopely.com/discover/meetup/11111111-1111-1111-1111-111111111111")
        self.assertEqual(ev["venue"], "Queens Library at Flushing")
        self.assertEqual(ev["address"], "Queens Library at Flushing, Flushing, NY")
        self.assertEqual(ev["price"], "Free")
        self.assertIn("Pokémon Go Flushing Community", ev["description"])
        self.assertIn("43 going", ev["description"])
        self.assertIn("end", ev)

    def test_includes_bronx_and_yonkers_while_dropping_nj_across_hudson(self):
        sample = [
            {
                "id": "bx1",
                "mapObjectType": "CA_EVENT",
                "event": {
                    "id": "44444444-4444-4444-4444-444444444444",
                    "name": "Legendary Year-End Showdown",
                    "eventTime": "2026-12-30T22:45:00Z",
                    "address": "Dunkin'",
                    "createdByCommunityAmbassador": True,
                    "club": {"id": "cbx", "name": "Co-op City PoGo Raids Squad", "game": "PGO"},
                    "members": {"totalCount": 9},
                    "mapObjectLocation": {"latitude": 40.8698, "longitude": -73.8295},
                },
            },
            {
                "id": "yk1",
                "mapObjectType": "CA_EVENT",
                "event": {
                    "id": "55555555-5555-5555-5555-555555555555",
                    "name": "Treecko Community Day Classic",
                    "eventTime": "2027-01-02T19:00:00Z",
                    "address": "Untermyer Park, 945 N Broadway, Yonkers, NY, USA",
                    "createdByCommunityAmbassador": True,
                    "club": {"id": "cyk", "name": "Yonkers PoGO Trainers", "game": "PGO"},
                    "members": {"totalCount": 14},
                    "mapObjectLocation": {"latitude": 40.9675, "longitude": -73.8888},
                },
            },
            {
                "id": "nj-alpine",
                "mapObjectType": "CA_EVENT",
                "event": {
                    "id": "66666666-6666-6666-6666-666666666666",
                    "name": "Alpine Palisades Raid",
                    "eventTime": "2027-01-02T19:00:00Z",
                    "address": "Alpine Boat Basin, Alpine, NJ, USA",
                    "createdByCommunityAmbassador": True,
                    "club": {"id": "cnj", "name": "Bergen PoGO", "game": "PGO"},
                    "members": {"totalCount": 12},
                    "mapObjectLocation": {"latitude": 40.9465, "longitude": -73.9185},
                },
            },
        ]
        evs = calendar_readers.parse_campfire_map_objects(sample)
        by_url = {e["url"]: e for e in evs}
        self.assertEqual(len(by_url), 2)
        bx = by_url["https://campfire.scopely.com/discover/meetup/44444444-4444-4444-4444-444444444444"]
        self.assertEqual(bx["venue"], "Dunkin' (Co-op City)")
        self.assertEqual(bx["neighborhood"], "Co-op City")
        yk = by_url["https://campfire.scopely.com/discover/meetup/55555555-5555-5555-5555-555555555555"]
        self.assertEqual(yk["venue"], "Untermyer Park")
        self.assertEqual(yk["neighborhood"], "Yonkers")
        self.assertEqual(yk["address"], "Untermyer Park, 945 N Broadway, Yonkers, NY")
        self.assertNotIn("https://campfire.scopely.com/discover/meetup/66666666-6666-6666-6666-666666666666", by_url)


class NewSourcesAndPins(unittest.TestCase):
    def test_batch_loads_in_scrapers(self):
        with open(os.path.join(ROOT, "discovered_sources.json"), encoding="utf-8") as f:
            rows = {r["name"]: r for r in json.load(f)["sources"] if r.get("added") == "2026-12-23"}
        loaded = {s["name"]: s for s in scrapers.load_discovered_sources()}
        self.assertEqual(len(rows), 8)
        for name, row in rows.items():
            self.assertIn(name, loaded)
            self.assertEqual(loaded[name].get("kwargs", {}), row.get("kwargs", {}), name)

    def test_luma_seed_and_pins(self):
        self.assertIn("cal-PzcaDOjPfZD7GpC", scrapers.LUMA_CALENDAR_SEEDS)
        for venue, hood in (
            ("Glow Cultural Center", "Flushing"),
            ("Sheraton LaGuardia East Hotel", "Flushing"),
            ("Four Points by Sheraton Flushing", "Flushing"),
            ("Queens Library at Flushing", "Flushing"),
            ("Cozy Art Land", "Long Island City"),
            ("Card Quest Inc.", "Corona"),
        ):
            geo = resolve_event_geo({"name": "x", "venue": venue})
            self.assertIsNotNone(geo, venue)
            self.assertEqual(geo["neighborhood"], hood, venue)


if __name__ == "__main__":
    unittest.main()
