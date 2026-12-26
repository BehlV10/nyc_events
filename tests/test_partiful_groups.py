"""Partiful groups followed on their own: found on pages we read anyway, checked once, read weekly when quiet."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

DAY = 86400


def gid(letter):
    return letter * 20


def when(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT22:00:00.000Z")


def listed(n, day=10, tz="America/New_York", public=True):
    return [{"id": f"e{i}", "title": f"Night {i}", "startDate": when(day), "timezone": tz, "isPublic": public} for i in range(n)]


def profile(name, events, managed=True):
    return {"user": {"name": name, "isManaged": managed}, "initialPublishedEvents": events}


class LeadsTest(unittest.TestCase):
    def test_pages_already_read_give_the_hosts(self):
        page = {"items": [{"item": {"event": {"id": "a", "title": "Party", "startDate": when(3), "isPublic": True,
                                              "ownerIds": [gid("A"), "p" * 28], "locationInfo": {"value": "x"}}}},
                          {"item": {"event": {"id": "b", "title": "Secret", "startDate": when(3), "isPublic": False,
                                              "ownerIds": [gid("B")]}}}]}
        with tempfile.TemporaryDirectory() as tmp, \
                patch("scrapers._partiful_page_props", return_value=page) as read, \
                patch("scrapers._get_partiful_targets", return_value=["https://partiful.com/explore/l/nyc/events"]):
            scrapers.scrape_partiful("x", scrapers.UA_CHROME, cache_path=os.path.join(tmp, "c.json"))
            with open(os.path.join(tmp, scrapers.PARTIFUL_LEADS_FILE)) as f:
                self.assertEqual(list(json.load(f)), [gid("A")])  # not the person, not the private party's host
        self.assertEqual(read.call_count, 1)


class MainPageTest(unittest.TestCase):
    def read(self, pages):
        reads = []

        def props(url, headers):
            reads.append(url)
            return pages.get(url.rsplit("/", 1)[-1], {})

        with tempfile.TemporaryDirectory() as tmp, patch("scrapers._partiful_page_props", side_effect=props):
            try:
                return reads, scrapers.scrape_partiful(scrapers.PARTIFUL_NYC_URL, scrapers.UA_CHROME,
                                                       cache_path=os.path.join(tmp, "c.json")), None
            except scrapers.IncompleteListing as exc:
                return reads, exc.events, exc

    def event(self, name):
        return {"id": name, "title": f"Night {name}", "startDate": when(3), "isPublic": True,
                "locationInfo": {"mapsInfo": {"addressLines": ["1 Broadway", "New York, NY 10004"]}}}

    def test_sections_trending_feed_and_category_pages(self):
        a, b, c, d = (self.event(x) for x in "abcd")
        main = {"trendingSection": {"items": [{"event": a}]}, "sections": [{"items": [{"event": a}, {"event": b}]}, {"items": None}],
                "feedItems": [{"event": c}, {"event": None}, {}]}
        reads, events, error = self.read({"nyc": main, "raves": {"items": [{"item": {"event": d}}, {"item": {"event": a}}]}})
        self.assertEqual([e["name"] for e in events], ["Night a", "Night b", "Night c", "Night d"])
        self.assertIsNone(error)
        self.assertEqual(len(reads), 5)

    def test_a_missing_main_page_keeps_earlier_listings(self):
        _reads, events, error = self.read({"raves": {"items": [{"item": {"event": self.event("d")}}]}})
        self.assertEqual([e["name"] for e in events], ["Night d"])
        self.assertIsNotNone(error)


class DiscoverTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, "venues")
        os.makedirs(self.folder)
        self.pages, self.reads, self.scraped = {}, [], []

    def leads(self, *ids):
        with open(os.path.join(self.folder, scrapers.PARTIFUL_LEADS_FILE), "w") as f:
            json.dump({i: 1 for i in ids}, f)

    def state(self):
        with open(os.path.join(self.folder, "_partiful_discovered_groups.json")) as f:
            return json.load(f)

    def run_it(self, results=None, events=1, **kw):
        def fetch(url):
            self.reads.append(url.split("partiful.com")[1])
            page = self.pages.get(url.rsplit("/", 1)[-1], {})
            if isinstance(page, Exception):
                raise page
            return page

        def scrape(v, live):
            self.scraped.append((v["name"], live))
            return {"venue": v["name"], "url": v["url"], "events": [{"name": "x"}] * events}

        results = [] if results is None else results
        with patch("builtins.print"):
            n = scrapers._discover_partiful_groups(results, folder=self.folder, scrape=scrape, fetch=fetch,
                                                   tracked=kw.pop("tracked", set()), **kw)
        return n, results

    def test_active_groups_are_followed_and_others_wait(self):
        self.pages = {gid("A"): profile("Active", listed(3)), gid("B"): profile("One-off", listed(1)),
                      gid("C"): profile("LA Club", listed(9, tz="America/Los_Angeles")),
                      gid("D"): profile("Private", listed(9, public=None)), gid("E"): profile("Old", listed(9, day=-200)),
                      gid("F"): profile("A person", listed(9), managed=False), gid("G"): {}}
        self.leads(*self.pages)
        n, results = self.run_it()
        self.assertEqual((n, [r["venue"] for r in results]), (1, ["Active (own Partiful)"]))
        self.assertEqual(len(self.reads), 7)
        self.reads.clear()
        n, results = self.run_it()
        self.assertEqual((n, len(results)), (0, 1))
        self.assertEqual(self.reads, [f"/u/{gid('G')}"])  # only the page that didn't load is asked again

    def test_known_and_skipped_groups_are_left_alone(self):
        self.leads(gid("A"), *scrapers.PARTIFUL_SKIP_GROUPS)
        self.assertEqual(self.run_it(tracked={gid("A")}), (0, []))
        self.assertEqual(self.reads, [])

    def test_limits(self):
        ids = [gid(c) for c in "ABCDE"]
        self.pages = {i: profile(i[:2], listed(3)) for i in ids}
        self.leads(*ids)
        self.assertEqual(self.run_it(max_new=2)[0], 2)
        self.assertEqual(self.run_it(max_total=3)[0], 1)

    def test_links_from_other_sources_and_reddit(self):
        self.pages = {gid("e"): {"event": {"isPublic": True, "ownerIds": [gid("A")]}},
                      **{gid(c): profile(c, listed(3)) for c in "ABC"}}
        reddit = os.path.join(self.folder, "reddit.json")
        with open(reddit, "w") as f:
            json.dump([{"kind": "partiful_host", "url": f"https://partiful.com/u/{gid('C')}"}], f)
        results = [{"venue": "Guide", "url": "https://guide.com", "events": [
            {"url": f"https://partiful.com/e/{gid('e')}?x=1"}, {"url": f"https://partiful.com/u/{gid('B')}"},
            {"url": "https://partiful.com/u/" + "p" * 28}]}]
        self.assertEqual(self.run_it(results, reddit_path=reddit)[0], 3)
        self.reads.clear()
        self.run_it(results[:1], reddit_path=reddit)
        self.assertEqual(self.reads, [])  # the event link is opened once

    def test_a_refusal_stops_reading(self):
        self.pages = {gid("A"): profile("A", listed(3)), gid("B"): scrapers.SiteRefused("no"), gid("C"): profile("C", listed(3))}
        self.leads(gid("A"), gid("B"), gid("C"))
        self.run_it()
        self.assertEqual(len(self.reads), 2)
        self.assertEqual(self.scraped, [("A (own Partiful)", False)])  # its saved copy only

    def test_a_group_gone_silent_is_let_go(self):
        self.pages = {gid("A"): profile("A", listed(3))}
        self.leads(gid("A"))
        self.run_it()
        state = self.state()
        state["groups"][gid("A")]["live"] = time.time() - 91 * DAY
        with open(os.path.join(self.folder, "_partiful_discovered_groups.json"), "w") as f:
            json.dump(state, f)
        self.run_it(events=0)
        self.assertEqual(self.state()["groups"][gid("A")]["status"], "rejected")


class QuietTest(unittest.TestCase):
    def read(self, tmp, pages):
        reads = []

        def props(url, headers):
            reads.append(url.rsplit("/", 1)[-1])
            return pages.get(url.rsplit("/", 1)[-1], {})

        with patch("scrapers.CACHE_DIR", tmp), patch("scrapers._partiful_page_props", side_effect=props):
            events = scrapers.scrape_partiful_venue("https://partiful.com/u/host", scrapers.UA_CHROME, only_nyc=True)
        return reads, len(events)

    def test_nothing_in_the_city_is_read_weekly(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages = {"host": profile("Tour", listed(2, tz="America/Los_Angeles"))}
            self.assertEqual(self.read(tmp, pages), (["host"], 0))  # and its LA event pages stay unopened
            self.assertEqual(self.read(tmp, pages), ([], 0))
            path = os.path.join(tmp, "_partiful_host_host.json")
            with open(path, "w") as f:
                json.dump({"_quiet": {"ts": time.time() - 7 * DAY}}, f)
            self.assertEqual(self.read(tmp, pages)[0], ["host"])

    def test_a_page_that_did_not_load_is_not_quiet(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.read(tmp, {}), (["host"], 0))
            self.assertEqual(self.read(tmp, {"host": profile("G", listed(1))}), (["host", "e0"], 0))
            place = {"mapsInfo": {"addressLines": ["1 Broadway", "New York, NY 10004"]}}
            pages = {"host": profile("G", listed(1)), "e0": {"event": dict(listed(1)[0], locationInfo=place)}}
            self.assertEqual(self.read(tmp, pages), (["host", "e0"], 1))


if __name__ == "__main__":
    unittest.main()
