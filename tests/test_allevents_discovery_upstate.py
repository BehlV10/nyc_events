"""AllEvents as a lead source, not a listing source: its Bay Area pages feed venue discovery, and
upstate New York listings it (or Meetup) files under NYC are dropped."""
import json
from datetime import datetime, timedelta, timezone
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import template  # noqa: E402


class UpstateAddressTest(unittest.TestCase):
    def test_upstate_zips_are_dropped(self):
        for addr in ("949 NY-36, Hornell, NY 14843",
                     "1101 Clover St, Rochester, NY 14610, United States, Rochester",
                     "Massawepie Rd, Tupper Lake, NY 12986, USA",
                     "Hank Hudson Brewing Company 17 Johnson Road, Mechanicville, NY 12118"):
            self.assertTrue(template._upstate_ny_address({"address": addr}), addr)
        self.assertTrue(template._upstate_ny_address({"venue": "949 NY-36, Hornell, NY 14843",
                                                      "address": "917 Cornell Ave, Bronx, NY 10473"}))

    def test_city_addresses_and_house_numbers_are_kept(self):
        for addr in ("Kiss Entertainment - Queens NY 13035 91st Avenue, Queens, NY 11418",
                     "881 7th Ave, New York, NY 10019", "Brooklyn, NY 11211, United States",
                     "Yonkers, NY 10701", "Hicksville, NY 11801"):
            self.assertFalse(template._upstate_ny_address({"address": addr}), addr)
        self.assertFalse(template._upstate_ny_address({"venue": "Carnegie Hall"}))


class TribeUnnamedVenueTest(unittest.TestCase):
    def _run(self, url, venue):
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch
        import scrapers
        start = (datetime.now(scrapers.EASTERN) + timedelta(days=2)).replace(hour=19, minute=0, second=0, microsecond=0)
        item = {"title": "Irish Marvels, Past and Present", "start_date": start.strftime("%Y-%m-%d %H:%M:%S"),
                "end_date": (start + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
                "url": "https://example.org/event/x/", "venue": venue}
        resp = MagicMock()
        resp.json.return_value = {"events": [item]}
        resp.raise_for_status = MagicMock()
        with patch("scrapers._SESSION.get", return_value=resp):
            return scrapers.scrape_tribe_events_api(url, "TestUA")

    def test_unnamed_venue_without_a_feed_venue_is_skipped(self):
        self.assertEqual(self._run("https://www.irishcentersf.org/wp-json/tribe/events/v1/events",
                                   {"venue": "Unnamed Venue"}), [])

    def test_one_venue_feed_keeps_its_own_venue(self):
        evs = self._run("https://flatironnomad.nyc/wp-json/tribe/events/v1/events", {"venue": "Unnamed Venue"})
        self.assertEqual(evs[0]["venue"], "Flatiron NoMad Partnership")


class AllEventsSfPagesTest(unittest.TestCase):
    def test_sf_pages_are_bay_area_not_new_york(self):
        import sf_scrapers
        paths = [p for p, _ in sf_scrapers.ALLEVENTS_SF_PAGES]
        self.assertTrue(paths)
        self.assertFalse([p for p in paths if "new%20york" in p or "brooklyn" in p])
        self.assertIn("san%20francisco/music", paths)
        self.assertIn("oakland/all", paths)

    def test_allevents_is_not_an_sf_feed(self):
        import sf_scrapers
        self.assertFalse([v for v in sf_scrapers.SF_VENUES if "allevents" in (v.get("url") or "").lower()])


class AllEventsDiscoverySourceTest(unittest.TestCase):
    def setUp(self):
        import discover_venues
        self.dv = discover_venues
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "ae.json")
        soon = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)  # a fixed date would go stale
        self.events = [{"name": "Show", "venue": "Ashkenaz", "date": soon.isoformat()}]

    def test_fetches_then_reads_the_cache(self):
        calls = []
        fetch = lambda: calls.append(1) or self.events
        src = self.dv.allevents_source("sf", path=self.path, fetch=fetch)
        self.assertEqual(src["events"], self.events)
        self.assertEqual(src["venue"], "AllEvents (discovery)")
        self.dv.allevents_source("sf", path=self.path, fetch=fetch)
        self.assertEqual(len(calls), 1)
        with open(self.path) as f:
            self.assertEqual(json.load(f), self.events)

    def test_stale_cache_is_refetched(self):
        with open(self.path, "w") as f:
            json.dump([], f)
        old = time.time() - 2 * 24 * 3600
        os.utime(self.path, (old, old))
        src = self.dv.allevents_source("sf", path=self.path, fetch=lambda: self.events)
        self.assertEqual(src["events"], self.events)


if __name__ == "__main__":
    unittest.main()
