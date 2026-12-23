"""API keys never reach the saved error text: on 2026-12-21 a refused Ticketmaster request put its whole
address, apikey included, in the published crawl snapshot."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests  # noqa: E402

import scrapers  # noqa: E402
import serpapi_showtimes  # noqa: E402
import sf_scrapers  # noqa: E402

ADDRESS = "https://app.ticketmaster.com/discovery/v2/events.json?apikey=SECRETSECRET1234&size=200"


class HideKeys(unittest.TestCase):
    def test_key_parameters_are_hidden_and_the_rest_kept(self):
        self.assertEqual(scrapers.hide_keys(f"401 Client Error: Unauthorized for url: {ADDRESS}"),
                         "401 Client Error: Unauthorized for url: "
                         "https://app.ticketmaster.com/discovery/v2/events.json?apikey=hidden&size=200")
        for param in ("api_key", "apiKey", "key", "token", "access_token"):
            self.assertNotIn("SECRET", scrapers.hide_keys(f"failed: https://x.example/?a=1&{param}=SECRETSECRET1234"))
        self.assertEqual(scrapers.hide_keys("404 for https://x.example/monkey=bars?page=2"), "404 for https://x.example/monkey=bars?page=2")

    def test_a_key_we_hold_is_hidden_anywhere(self):
        with mock.patch.dict("os.environ", {"SOME_API_KEY": "abcd1234efgh5678"}):
            self.assertEqual(scrapers.hide_keys("bad header abcd1234efgh5678"), "bad header hidden")

    def _failing_source(self, last_good):
        def fail(_url, _ua, **_kw):
            raise RuntimeError(f"401 for url: {ADDRESS}")
        source = {"name": "Keyed source", "url": "https://keyed.example/", "ua": "ua", "scraper": fail, "default_category": "music"}
        with mock.patch.object(scrapers, "_load_venue_cache", return_value=last_good):
            return scrapers._scrape_one(source, force=True)

    def test_a_failed_source_is_saved_without_the_key(self):
        soon = (scrapers.datetime.now(scrapers.timezone.utc) + scrapers.timedelta(days=2)).isoformat()
        for last_good in (None, {"events": [{"name": "Show", "date": soon, "venue": "Hall", "url": "https://keyed.example/1"}]}):
            saved = json.dumps(self._failing_source(last_good), default=str)
            self.assertIn("apikey=hidden", saved)
            self.assertNotIn("SECRET", saved)

    def test_a_refused_request_is_printed_without_the_key(self):
        """The log too: Carnegie Hall's Ticketmaster request printed its key in the Mac's log until 2026-12-23."""
        def refuse(url, params=None, **_kw):
            resp = requests.Response()
            resp.status_code = 401
            resp.url = requests.Request("GET", url, params=params).prepare().url
            return resp
        env = {"TICKETMASTER_API_KEY": "SECRETSECRET1234", "SEATGEEK_CLIENT_ID": "SECRETSECRET1234"}
        for scrape in (scrapers.scrape_carnegie_hall_tm, scrapers.scrape_ticketmaster_nyc,
                       scrapers.scrape_seatgeek_nyc, sf_scrapers.scrape_ticketmaster_sf):
            log = io.StringIO()
            with self.subTest(scrape.__name__), mock.patch.dict("os.environ", env), \
                    mock.patch.object(scrapers._SESSION, "get", refuse), mock.patch.object(sf_scrapers._SESSION, "get", refuse), \
                    mock.patch("time.sleep"), contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                try:
                    scrape("https://keyed.example/", "ua")
                except Exception as exc:
                    log.write(scrapers.hide_keys(exc))   # how _scrape_one records it
                self.assertIn("hidden", log.getvalue())
                self.assertNotIn("SECRET", log.getvalue())

    def test_the_published_showtimes_snapshot_has_no_key(self):
        def refuse(key, *_a):
            raise requests.HTTPError(f"401 for url: https://serpapi.com/search.json?q=x&api_key={key}")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"SERPAPI_KEY": "SECRETSECRET1234"}), \
                mock.patch.object(serpapi_showtimes, "_searches_left", return_value=None), \
                mock.patch.object(serpapi_showtimes, "_search", refuse):
            path = os.path.join(tmp, "snap.json")
            serpapi_showtimes.refresh([{"name": "Cinema", "address": "1 Main St"}], path, "New York", timezone.utc,
                                      force=True, log=lambda *_: None)
            with open(path, encoding="utf-8") as f:
                saved = f.read()
        self.assertIn("401 for url", saved)
        self.assertNotIn("SECRET", saved)


if __name__ == "__main__":
    unittest.main()
