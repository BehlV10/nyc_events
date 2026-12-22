"""A bad Ticketmaster key never drops listings: on 2026-12-22 the secret held the command that sets it
instead of the key, and Ticketmaster answered 401 to every request."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers
import sf_scrapers

PASTED = "gh secret set TICKETMASTER_API_KEY -R someone/some_repo"
SOON = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _reply(status, names=()):
    r = requests.Response()
    r.status_code, r.reason, r.url = status, "Unauthorized", "https://app.ticketmaster.com/discovery/v2/events.json"
    r._content = json.dumps({"_embedded": {"events": [
        {"name": n, "url": f"https://www.ticketmaster.com/{n}", "dates": {"start": {"dateTime": SOON}},
         "_embedded": {"venues": [{"name": "The Hall", "city": {"name": "New York"}, "state": {"stateCode": "NY"}}]}}
        for n in names]}}).encode()
    return r


class BadKey(unittest.TestCase):
    source = {"name": "Ticketmaster NYC", "url": "https://www.ticketmaster.com/", "ua": "ua",
              "scraper": scrapers.scrape_ticketmaster_nyc}

    def _run(self, key, replies):
        """One run of the source with two saved shows; returns its result, the names now saved, and the requests."""
        saved = [{"name": n, "date": SOON, "venue": "The Hall", "url": "https://x.example"} for n in ("Kept One", "Kept Two")]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(scrapers, "CACHE_DIR", tmp), \
                mock.patch.dict(scrapers._last_known_good, clear=True), \
                mock.patch.dict("os.environ", {"TICKETMASTER_API_KEY": key}), mock.patch("scrapers.time.sleep"), \
                mock.patch.object(scrapers._SESSION, "get", side_effect=replies) as get:
            scrapers._save_venue_cache(self.source["name"], saved, src=scrapers._source_fingerprint(self.source))
            result = scrapers._scrape_one(self.source, force=True)
            on_disk = scrapers._load_venue_cache(self.source["name"])["events"]
        return result, {e["name"] for e in on_disk}, get.call_count

    def test_a_pasted_command_is_never_sent_and_listings_stay(self):
        result, on_disk, calls = self._run(PASTED, [])
        self.assertEqual({e["name"] for e in result["events"]}, {"Kept One", "Kept Two"})
        self.assertEqual(on_disk, {"Kept One", "Kept Two"})
        self.assertEqual(calls, 0)
        self.assertIn("isn't a key", result["error"])
        self.assertNotIn("gh secret", result["error"])

    def test_a_refused_key_keeps_listings(self):
        result, on_disk, _ = self._run("a1" * 16, lambda *a, **k: _reply(401))
        self.assertEqual({e["name"] for e in result["events"]}, {"Kept One", "Kept Two"})
        self.assertEqual(on_disk, {"Kept One", "Kept Two"})
        self.assertIn("401", result["error"])

    def test_a_key_refused_partway_adds_to_the_listings(self):
        replies = [_reply(200, ["New Show"])] + [_reply(401)] * 3
        result, on_disk, _ = self._run("a1" * 16, replies)
        self.assertEqual({e["name"] for e in result["events"]}, {"Kept One", "Kept Two", "New Show"})
        self.assertEqual(on_disk, {"Kept One", "Kept Two"})

    def test_the_bay_area_page_keeps_its_listings(self):
        source = {"name": "Ticketmaster (Bay Area)", "url": "https://www.ticketmaster.com/", "ua": "ua",
                  "scraper": sf_scrapers.scrape_ticketmaster_sf}
        for key, replies in ((PASTED, []), ("a1" * 16, [_reply(200)] + [_reply(401)] * 3)):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(sf_scrapers, "SF_CACHE_DIR", tmp), \
                    mock.patch.dict("os.environ", {"TICKETMASTER_API_KEY": key}), \
                    mock.patch.object(sf_scrapers._SESSION, "get", side_effect=replies), mock.patch("time.sleep"):
                with open(sf_scrapers._sf_cache_path(source["name"]), "w", encoding="utf-8") as f:
                    json.dump({"ts": time.time() - 86400, "events": [{"name": "Kept", "date": SOON}]}, f)
                result = sf_scrapers._scrape_sf_one(source)
            self.assertEqual([e["name"] for e in result["events"]], ["Kept"])


if __name__ == "__main__":
    unittest.main()
