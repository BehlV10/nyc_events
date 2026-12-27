"""Eventbrite's v3 API refuses unauthenticated requests from GitHub's runners since Dec 15, 2026;
the EVENTBRITE_TOKEN secret sends the documented Bearer token instead."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers  # noqa: E402


class EventbriteTokenTest(unittest.TestCase):
    def test_token_sent_when_set(self):
        with mock.patch.dict(os.environ, {"EVENTBRITE_TOKEN": "abc123"}):
            h = scrapers._eventbrite_api_headers("ua")
        self.assertEqual(h["Authorization"], "Bearer abc123")
        self.assertEqual(h["User-Agent"], "ua")

    def test_no_token_no_header(self):
        with mock.patch.dict(os.environ, {"EVENTBRITE_TOKEN": ""}):
            self.assertNotIn("Authorization", scrapers._eventbrite_api_headers())

    def test_organizer_feed_and_event_lookup_use_it(self):
        resp = mock.Mock()
        resp.raise_for_status = lambda: None
        resp.json.return_value = {"events": [], "pagination": {"has_more_items": False}}
        with mock.patch.dict(os.environ, {"EVENTBRITE_TOKEN": "abc123"}), \
                mock.patch.object(scrapers._SESSION, "get", return_value=resp) as get:
            scrapers.scrape_eventbrite_organizer("https://www.eventbrite.com/api/v3/organizers/123/events/", "ua")
            scrapers._eventbrite_event_details("456", "ua")
        for call in get.call_args_list:
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer abc123")

    def test_workflow_passes_the_secret(self):
        with open(os.path.join(ROOT, ".github", "workflows", "scrape.yml"), encoding="utf-8") as f:
            self.assertIn("EVENTBRITE_TOKEN: ${{ secrets.EVENTBRITE_TOKEN }}", f.read())



class EventbriteRefusalScopeTest(unittest.TestCase):
    """Dec 15-20, 2026: one 403 on www.eventbrite.com stopped all ~480 organizer feeds for the run,
    though the API itself still answered. The API now has its own refusal."""

    def setUp(self):
        scrapers.HOST_GATE.reset()

    def tearDown(self):
        scrapers.HOST_GATE.reset()

    def test_page_refusal_does_not_stop_the_api(self):
        api = "https://www.eventbrite.com/api/v3/organizers/1/events/"
        page = "https://www.eventbrite.com/d/ny--new-york/nypl/"
        self.assertEqual(scrapers._refusal_key(api, "www.eventbrite.com"), "www.eventbrite.com/api")
        self.assertEqual(scrapers._refusal_key(page, "www.eventbrite.com"), "www.eventbrite.com")
        self.assertEqual(scrapers._refusal_key("https://example.com/api/x", "example.com"), "example.com")
        scrapers.HOST_GATE.refuse("www.eventbrite.com", "403")
        ok = mock.Mock(status_code=200)
        with mock.patch("requests.Session.request", return_value=ok):
            self.assertIs(scrapers._SESSION.get(api), ok)
            with self.assertRaises(scrapers.SiteRefused):
                scrapers._SESSION.get(page)

    def test_one_private_event_does_not_refuse_the_feeds(self):
        """Dec 20 run: '/api/v3/events/2007029931553/' answered 403 after every source had been read,
        and the report then called all ~480 organizer feeds refused."""
        lookup = "https://www.eventbrite.com/api/v3/events/2007029931553/?expand=ticket_availability,ticket_classes,organizer"
        feed = "https://www.eventbrite.com/api/v3/organizers/1/events/"
        self.assertTrue(scrapers._is_eventbrite_event_lookup(lookup))
        self.assertFalse(scrapers._is_eventbrite_event_lookup(feed))
        with mock.patch("requests.Session.request", return_value=mock.Mock(status_code=403)):
            self.assertEqual(scrapers._SESSION.get(lookup).status_code, 403)
        self.assertNotIn("www.eventbrite.com/api", scrapers.HOST_GATE.refused)
        with mock.patch("requests.Session.request", return_value=mock.Mock(status_code=403)):
            scrapers._SESSION.get(feed)
        self.assertIn("www.eventbrite.com/api", scrapers.HOST_GATE.refused)   # a refused feed still stops

    def test_health_report_keeps_them_apart(self):
        import source_health
        venues = [{"venue": "Org", "url": "https://www.eventbrite.com/api/v3/organizers/1/events/", "events": []},
                  {"venue": "Search", "url": "https://www.eventbrite.com/d/ny--new-york/nypl/", "events": []}]
        rows = {r["source"]: r["status"] for r in source_health.source_status(venues, {"www.eventbrite.com": "403"})}
        self.assertEqual(rows["Search"], "refused")
        self.assertNotEqual(rows["Org"], "refused")

if __name__ == "__main__":
    unittest.main()
