"""Eventbrite events linked by guides and venue calendars: look up who runs them, then follow the organizer."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

BASE = 1981857176000


def _ev(n, name=None, venue="Parkside Lounge", days=2, **kw):
    return {"name": name or f"Show {n}", "venue": venue, "url": f"https://www.eventbrite.com/e/show-tickets-{BASE + n}?aff=donyc",
            "date": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(), **kw}


def _info(event_id, ua):
    return {"organizer_id": "222", "organizer_name": "Good Org", "price": "$5"}


class LookupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "g.json")

    def _run(self, results, details=_info, **kw):
        asked = []

        def look(event_id, ua):
            asked.append(int(event_id) - BASE)
            return details(event_id, ua)
        scrapers._lookup_guide_organizers(results, path=self.path, details=look, tracked={"Followed"}, sleep=lambda s: None, **kw)
        return asked

    def test_guides_are_looked_up_once(self):
        results = [{"venue": "DoNYC Citywide", "events": [_ev(1)]}]
        self.assertEqual(self._run(results), [1])
        self.assertEqual(json.load(open(self.path))[str(BASE + 1)]["organizer_id"], "222")
        self.assertEqual(self._run(results), [])

    def test_skips_what_other_passes_cover(self):
        results = [
            {"venue": "AllEvents: Brooklyn (all)", "events": [_ev(1)]},
            {"venue": "Followed", "events": [_ev(2, _eb_series=str(BASE + 3))]},
            {"venue": "DoNYC Citywide", "events": [_ev(2, "Same event"), _ev(3, "Its series"), _ev(4, days=-3),
                                                   {**_ev(5), "url": "https://dice.fm/event/x"}]},
        ]
        self.assertEqual(self._run(results), [])

    def test_a_club_is_not_looked_up_night_by_night(self):
        nights = [_ev(i, "Late Show", venue="Club", days=i) for i in range(1, 9)]
        others = [_ev(10 + i, venue="Club", days=10 + i) for i in range(6)]
        results = [{"venue": "Club", "events": nights + others}]
        self.assertEqual(self._run(results), [1, 10, 11])  # three different shows
        self.assertEqual(self._run(results), [])           # and that holds on later runs

    def test_budget_takes_the_soonest(self):
        results = [{"venue": "DoNYC Citywide", "events": [_ev(i, venue=f"V{i}", days=10 - i) for i in range(1, 6)]}]
        self.assertEqual(self._run(results, limit=2), [5, 4])
        self.assertEqual(self._run(results, limit=2), [3, 2])

    def test_stops_when_refused_and_keeps_what_it_has(self):
        results = [{"venue": "DoNYC Citywide", "events": [_ev(i, venue=f"V{i}", days=i) for i in range(1, 5)]}]
        resp = mock.Mock(status_code=405)

        def refuse_second(event_id, ua):
            if int(event_id) == BASE + 2:
                raise requests.HTTPError(response=resp)
            return _info(event_id, ua)
        self.assertEqual(self._run(results, refuse_second), [1, 2])
        self.assertEqual(list(json.load(open(self.path))), [str(BASE + 1)])

    def test_discovery_follows_an_organizer_found_this_way(self):
        self._run([{"venue": "DoNYC Citywide", "events": [_ev(1)]}])
        results = []
        d = os.path.dirname(self.path)
        n = scrapers._discover_eventbrite_organizers(
            results, details_path=os.path.join(d, "none.json"), path=os.path.join(d, "o.json"), guide_path=self.path, tracked=set(),
            scrape=lambda v: {"venue": v["name"], "events": [{"name": "a"}, {"name": "b"}], "error": None}, sleep=lambda s: None)
        self.assertEqual([r["venue"] for r in results], ["Good Org"])
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
