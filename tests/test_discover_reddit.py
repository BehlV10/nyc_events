"""scripts/discover_reddit.py: Reddit links -> uncovered venue/organizer leads (offline, no API)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import discover_reddit as R  # noqa: E402


def post(pid, title="", selftext="", url="", comments=0, author="someone", removed=None):
    return {"kind": "t3", "data": {"id": pid, "title": title, "selftext": selftext, "author": author,
                                   "url_overridden_by_dest": url, "num_comments": comments,
                                   "permalink": f"/r/nyc/comments/{pid}/x/", "created_utc": 1764460800,
                                   "removed_by_category": removed}}


def listing(*children):
    return {"kind": "Listing", "data": {"children": list(children)}}


def comment(body, *replies):
    return {"kind": "t1", "data": {"body": body, "replies": listing(*replies) if replies else ""}}


DUMP = {
    "listings": [{"sub": "nyc", "listing": listing(
        post("a1", "Free jazz tonight", "Details at https://smallbasementjazz.nyc/calendar and "
             "https://www.eventbrite.com/o/basement-sessions-98765432101"),
        post("a2", "Photo of a bridge", url="https://i.imgur.com/x.jpg"),
        post("a3", "Deleted", "https://deleted-venue.com/", author="[deleted]"),
        post("a4", "What's happening this weekend?", comments=12),
    )}],
    "threads": [{"sub": "nyc", "thread": [
        listing(post("a4", "What's happening this weekend?", comments=12)),
        listing(comment("Go to https://smallbasementjazz.nyc/ !",
                        comment("Also [this](https://lu.ma/brooklyn-makers) and https://lu.ma/x7k2ab9d")),
                comment("Sold out: https://www.eventbrite.com/e/big-show-tickets-12345678901?aff=reddit"),
                comment("https://dice.fm/venue/tiny-room-xk9z and https://instagram.com/somebar")),
    ]}],
}


class ExtractTest(unittest.TestCase):
    def test_links_keep_only_urls_and_post_ids(self):
        found = R.links(DUMP)
        urls = [u for u, *_ in found]
        self.assertIn("https://smallbasementjazz.nyc/calendar", urls)
        self.assertTrue(any("lu.ma/brooklyn-makers" in u for u in urls))
        self.assertFalse(any("deleted-venue" in u for u in urls), "deleted posts are skipped")
        for row in found:
            self.assertEqual(len(row), 5)  # url, sub, post id, permalink, created: no text, no usernames
            self.assertNotIn("someone", json.dumps(row))

    def test_pick_threads_wants_event_titles_with_comments(self):
        picked = [p["id"] for _, p in R.pick_threads(DUMP["listings"])]
        self.assertEqual(picked, ["a4"])

    def test_lead_for(self):
        self.assertEqual(R.lead_for("https://www.eventbrite.com/o/basement-sessions-98765432101")[:2],
                         ("eventbrite_organizer", "98765432101"))
        self.assertEqual(R.lead_for("https://www.eventbrite.com/e/big-show-tickets-12345678901?aff=x")[:2],
                         ("eventbrite_event", "12345678901"))
        self.assertEqual(R.lead_for("https://dice.fm/venue/tiny-room-xk9z")[:2], ("dice_venue", "tiny-room-xk9z"))
        self.assertEqual(R.lead_for("https://lu.ma/brooklyn-makers)")[:2], ("luma_calendar", "brooklyn-makers"))
        self.assertIsNone(R.lead_for("https://lu.ma/x7k2ab9d"), "a single Luma event isn't a calendar")
        self.assertEqual(R.lead_for("https://smallbasementjazz.nyc/calendar")[:2], ("site", "smallbasementjazz.nyc"))
        for skip in ("https://instagram.com/somebar", "https://i.imgur.com/x.jpg", "https://www.reddit.com/r/nyc",
                     "https://dice.fm/event/abc", "https://nycfunevents.com/today/"):
            self.assertIsNone(R.lead_for(skip), skip)
        self.assertEqual(R.lead_for("https://www.google.com/url?q=https://venue.example.org/events")[:2],
                         ("site", "example.org"))


class RankTest(unittest.TestCase):
    def test_uncovered_leads_ranked_by_posts(self):
        leads = R.rank(R.links(DUMP), {"eventbrite_organizer": {"98765432101"}})
        keys = [(L["kind"], L["key"]) for L in leads]
        self.assertEqual(keys[0], ("site", "smallbasementjazz.nyc"))  # two different posts
        self.assertEqual(leads[0]["posts"], 2)
        self.assertEqual(leads[0]["mentions"], 2)
        self.assertEqual(len(leads[0]["permalinks"]), 2)
        self.assertTrue(all(u.startswith("https://www.reddit.com/r/") for u in leads[0]["permalinks"]))
        self.assertNotIn(("eventbrite_organizer", "98765432101"), keys, "already followed")
        self.assertIn(("dice_venue", "tiny-room-xk9z"), keys)
        self.assertIn(("eventbrite_event", "12345678901"), keys)

    def test_known_sites_and_listed_events_are_skipped(self):
        known = {"site": {"smallbasementjazz.nyc"},
                 "event_url": {"https://www.eventbrite.com/e/big-show-tickets-12345678901"}}
        keys = {(L["kind"], L["key"]) for L in R.rank(R.links(DUMP), known)}
        self.assertNotIn(("site", "smallbasementjazz.nyc"), keys)
        self.assertNotIn(("eventbrite_event", "12345678901"), keys)

    def test_min_posts(self):
        leads = R.rank(R.links(DUMP), {}, min_posts=2)
        self.assertEqual([L["key"] for L in leads], ["smallbasementjazz.nyc"])


class CoveredTest(unittest.TestCase):
    def test_reads_sources_organizers_and_calendar(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "eventbrite_organizers.json"), "w") as f:
                json.dump({"sources": [{"id": "111"}], "excluded": [{"id": "222"}]}, f)
            with open(os.path.join(d, "discovered_sources.json"), "w") as f:
                json.dump({"pending": [{"url": "https://pending-venue.com/events"}]}, f)
            with open(os.path.join(d, "events.json"), "w") as f:
                json.dump({"venues": [{"events": [{"url": "https://dice.fm/event/xyz?ref=1"}]}]}, f)
            fake = mock.Mock(_ALL_VENUES=[{"name": "A", "url": "https://www.known-venue.com/calendar"},
                                          {"name": "B", "url": "https://dice.fm/venue/known-room"}])
            k = R.covered(root=d, scrapers_mod=fake)
        self.assertTrue({"known-venue.com", "pending-venue.com"} <= k["site"])
        self.assertEqual(k["eventbrite_organizer"], {"111", "222"})
        self.assertIn("known-room", k["dice_venue"])
        self.assertIn("https://dice.fm/event/xyz", k["event_url"])


class MainTest(unittest.TestCase):
    def test_offline_run_writes_report(self):
        with tempfile.TemporaryDirectory() as d:
            dump = os.path.join(d, "dump.json")
            with open(dump, "w") as f:
                json.dump(DUMP, f)
            md, js = os.path.join(d, "r.md"), os.path.join(d, "r.json")
            with mock.patch.object(R, "covered", return_value={}):
                self.assertEqual(R.main(["--from-json", dump, "--report", md, "--json-out", js]), 0)
            with open(md) as f:
                text = f.read()
            self.assertIn("smallbasementjazz.nyc", text)
            self.assertIn("Reddit is evidence only", text)
            self.assertNotIn("Free jazz tonight", text, "post titles aren't kept")
            with open(js) as f:
                self.assertEqual(json.load(f)[0]["key"], "smallbasementjazz.nyc")

    def test_needs_api_credentials(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(R.main(["--report", os.devnull, "--json-out", os.devnull]), 2)


if __name__ == "__main__":
    unittest.main()
