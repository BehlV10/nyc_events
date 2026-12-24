"""Tests for scripts/harvest_meetup_groups.py."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import harvest_meetup_groups as hm  # noqa: E402
import scrapers  # noqa: E402


class HarvestMeetupGroupsTests(unittest.TestCase):
    def test_in_person_nyc_filter_rejects_nj_westchester_and_hidden_venues(self):
        self.assertTrue(hm.is_in_person_nyc_event({
            "venue": "Wild East Brewing Co.",
            "address": "623 Sackett St, Brooklyn, NY 11217",
            "lat": 40.6789,
            "lng": -73.9841,
        }))
        self.assertFalse(hm.is_in_person_nyc_event({
            "venue": "Lancer's Restaurant",
            "address": "459 Ferry St, Newark, NJ",
        }))
        self.assertFalse(hm.is_in_person_nyc_event({
            "venue": "Mickey Spillane's",
            "address": "431 White Plains Road, Eastchester, NY",
        }))
        self.assertFalse(hm.is_in_person_nyc_event({
            "venue": "SEE EVENT DESCRIPTION / DETAILS",
            "address": "New York, NY",
        }))
        self.assertFalse(hm.is_in_person_nyc_event({
            "venue": "Staten Island Social Club for Ladies",
            "address": "Staten Island Social Club for Ladies",
        }))
        self.assertFalse(hm.is_in_person_nyc_event({
            "venue": "New york (New york city)",
            "address": "New york city, New york city, NY",
        }))
        # Long Island City is in Queens, NY (must not be rejected by "Long Island")
        self.assertTrue(hm.is_in_person_nyc_event({
            "venue": "Culture Lab LIC",
            "address": "5-25 46th Ave, Long Island City, NY 11101",
            "lat": 40.74756,
            "lng": -73.95409,
        }))

    def test_offtopic_filter_catches_singles_churches_poker_and_keeps_hobbies(self):
        self.assertIsNotNone(hm.offtopic_reason("nyc-singles-mixer", ["Friday Drinks"]))
        self.assertIsNotNone(hm.offtopic_reason("nyc-poker-club", ["Texas NLH Poker 5/5"]))
        self.assertIsNotNone(hm.offtopic_reason("fun-group", ["Speed Dating 20s & 30s", "Singles Party"]))
        self.assertIsNotNone(hm.offtopic_reason("nycevents", ["Bible Study"], ["The Rock Churches Queens"]))
        self.assertIsNone(hm.offtopic_reason("uptown-pages", ["The Guest List - Book Club meeting"], ["Bronx Native"]))
        self.assertIsNone(hm.offtopic_reason("netrunner-weekly-casual-meetup", ["NYC Netrunner Weekly"], ["Hex & Co"]))

    def test_infer_category(self):
        self.assertEqual(hm.infer_category("netrunner-weekly-casual-meetup", ["Weekly Card Game"]), "gaming")
        self.assertEqual(hm.infer_category("uptown-pages", ["Book Club meeting"]), "books")
        self.assertEqual(hm.infer_category("timessquaresclub", ["Introduction to Square Dancing"]), "dance")
        self.assertEqual(hm.infer_category("bad-movie-night-brooklyn", ["The Room"]), "film")
        self.assertEqual(hm.infer_category("post-punk-society-brooklyn", ["Goth & Dark Dance Party"]), "clubbing")

    def test_snapshot_candidates_mines_offline_and_deduplicates(self):
        snap = {
            "venues": [
                {
                    "venue": "Meetup: Brooklyn",
                    "events": [
                        {
                            "name": "Bad Movie Night: The Room",
                            "url": "https://www.meetup.com/bad-movie-night-brooklyn/events/111/",
                            "venue": "Wild East Brewing Co.",
                            "address": "623 Sackett St, Brooklyn, NY 11217",
                            "lat": 40.6789,
                            "lng": -73.9841,
                            "category": "film",
                        },
                        {
                            "name": "Speed Dating Party",
                            "url": "https://www.meetup.com/nyc-singles-club/events/222/",
                            "venue": "Sour Mouse",
                            "address": "110 Delancey St, New York, NY 10002",
                            "lat": 40.7188,
                            "lng": -73.9883,
                            "category": "community",
                        },
                        {
                            "name": "Already Tracked Night",
                            "url": "https://www.meetup.com/already-have/events/333/",
                            "venue": "Sip & Play",
                            "address": "471 5th Ave, Brooklyn, NY 11215",
                            "lat": 40.6682,
                            "lng": -73.9866,
                            "category": "gaming",
                        },
                    ],
                }
            ]
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(snap, f)
            tmp = f.name
        try:
            cands = hm.snapshot_candidates(tmp, have={"already-have"})
            self.assertEqual([c["slug"] for c in cands], ["bad-movie-night-brooklyn"])
        finally:
            os.unlink(tmp)

    def test_verify_stops_immediately_on_429_and_respects_dry_run(self):
        resp_429 = requests.Response()
        resp_429.status_code = 429
        err_429 = requests.HTTPError("429 Too Many Requests", response=resp_429)

        with tempfile.TemporaryDirectory() as td:
            groups_path = os.path.join(td, "meetup_groups.json")
            snap_path = os.path.join(td, "events.json")
            with open(groups_path, "w") as f:
                json.dump({"_doc": "test", "groups": []}, f)
            with open(snap_path, "w") as f:
                json.dump({
                    "venues": [{
                        "venue": "Meetup",
                        "events": [
                            {"name": "Book Club A", "url": "https://www.meetup.com/group-a/events/1/",
                             "venue": "Kent Ale House", "address": "51 Kent Ave, Brooklyn, NY 11249",
                             "lat": 40.722, "lng": -73.959, "category": "books"},
                            {"name": "Book Club B", "url": "https://www.meetup.com/group-b/events/2/",
                             "venue": "Kent Ale House", "address": "51 Kent Ave, Brooklyn, NY 11249",
                             "lat": 40.722, "lng": -73.959, "category": "books"},
                        ],
                    }]
                }, f)

            calls = []

            def fake_scrape(url, ua):
                calls.append(url)
                raise err_429

            args = mock.MagicMock(
                events_json=snap_path,
                sweep=False,
                max_searches=0,
                gap=0.0,
                search_gap=0.0,
                min_upcoming=2,
                limit=0,
                skip_areas="",
                skip_slugs="",
                groups_file=groups_path,
                save_pending=False,
                recheck=True,
                dry_run=True,
            )
            with mock.patch.object(scrapers, "scrape_meetup", side_effect=fake_scrape):
                added, pending = hm.harvest(args)
            self.assertEqual(added, [])
            self.assertEqual(pending, [])
            # Must stop after the very first 429 instead of hitting group-b!
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
