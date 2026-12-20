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


if __name__ == "__main__":
    unittest.main()
