"""Add Event submissions wait for review in a pull request, and approved ones reach the site
without a full re-scrape (Dec 2026)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts import add_community_event as ace  # noqa: E402


class CommunityReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.community = os.path.join(self.tmp.name, "community_events.json")
        with open(self.community, "w") as f:
            json.dump([], f)
        p = mock.patch.object(ace, "COMMUNITY_FILE", self.community)
        p.start()
        self.addCleanup(p.stop)

    def test_naive_time_is_new_york_time(self):
        year = datetime.now(timezone.utc).year + 1   # a past date is refused
        winter = ace.validate_and_normalize({"name": "Show", "venue": "Club", "date": f"{year}-01-09T19:30:00"})
        self.assertTrue(winter["date"].endswith("-05:00"), winter["date"])
        summer = ace.validate_and_normalize({"name": "Show", "venue": "Club", "date": f"{year}-07-09T19:30:00"})
        self.assertTrue(summer["date"].endswith("-04:00"), summer["date"])

    def test_prepare_review_saves_and_writes_pr_files(self):
        day = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")
        out = os.path.join(self.tmp.name, "review")
        with mock.patch.object(ace, "rebuild") as rebuild:
            ace.prepare_review({"name": "Swing | Night", "venue": "Swing 46", "date": f"{day}T19:30:00",
                                "url": "https://swing46.nyc", "city": "manhattan"}, out)
        rebuild.assert_not_called()
        with open(self.community) as f:
            saved = json.load(f)
        self.assertEqual([e["name"] for e in saved], ["Swing | Night"])
        branch = open(os.path.join(out, "branch.txt")).read().strip()
        self.assertTrue(branch.startswith("event-submission/"), branch)
        self.assertRegex(branch, r"^[a-z0-9/-]+$")
        self.assertIn(day, open(os.path.join(out, "title.txt")).read())
        body = open(os.path.join(out, "body.md")).read()
        self.assertIn("Swing / Night", body)   # a pipe would break the table
        self.assertIn("To reject", body)

    def test_refresh_puts_community_events_into_the_snapshot(self):
        events_json = os.path.join(self.tmp.name, "events.json")
        with open(events_json, "w") as f:
            json.dump({"venues": [{"venue": "Bowery Ballroom", "events": [{"name": "A"}]},
                                  {"venue": "Community Submissions", "events": [{"name": "old"}]}],
                       "weather": {"x": 1}}, f)
        fresh = [{"venue": "Community Submissions", "url": "", "events": [{"name": "new"}], "error": None}]
        with mock.patch.object(ace, "BASE_DIR", self.tmp.name), \
             mock.patch("scrapers._load_community_events", return_value=fresh):
            ace.refresh_events_json()
        with open(events_json) as f:
            data = json.load(f)
        self.assertEqual([v["venue"] for v in data["venues"]], ["Bowery Ballroom", "Community Submissions"])
        self.assertEqual(data["venues"][1]["events"], [{"name": "new"}])
        self.assertEqual(data["weather"], {"x": 1})


if __name__ == "__main__":
    unittest.main()
