"""The home copy of the SF calendars that refuse GitHub's servers (scripts/snapshot_sf_home.py)."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers
import sf_scrapers
import sf_weekly_nights as W

spec = importlib.util.spec_from_file_location("snapshot_sf_home", os.path.join(ROOT, "scripts", "snapshot_sf_home.py"))
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)
home_reader = snapshot.home_reader

NOW = datetime.now(timezone.utc)


def ev(days):
    return {"name": f"in {days} days", "date": (NOW + timedelta(days=days)).isoformat()}


def refuse(url, ua):
    raise RuntimeError("403")


class TestReader(unittest.TestCase):
    def read(self, age_days, source="A"):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.json")
            with open(path, "w") as fh:
                json.dump({"A": {"fetched_at": (NOW - timedelta(days=age_days)).isoformat(), "events": [ev(1)]}}, fh)
            return W.scrape_home_snapshot("u", "ua", source=source, path=path)

    def test_reads_one_source(self):
        self.assertEqual([e["name"] for e in self.read(4)], ["in 1 days"])

    def test_old_or_missing_copy_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "8 days old"):
            self.read(8)
        with self.assertRaisesRegex(RuntimeError, "no home copy of B"):
            self.read(1, source="B")

    def test_ci_never_calls_the_two_sites(self):
        used = {v["name"]: v for v in sf_scrapers.SF_VENUES if v["name"] in W.HOME_READ_SOURCES}
        self.assertEqual(set(used), {"Mission City Swing", "Cigar Bar & Grill"})
        for name, v in used.items():
            self.assertIs(v["scraper"], W.scrape_home_snapshot)
            self.assertEqual(v["kwargs"], {"source": name})

    def test_new_york_reads_signature_theatre_from_the_copy(self):
        source = next(s for s in scrapers.load_discovered_sources() if s["name"] == "Signature Theatre (own calendar)")
        with patch.object(W, "scrape_home_snapshot", return_value=[{**ev(3), "sold_out": True}]) as copy, \
                patch.object(scrapers, "fetch_text", side_effect=AssertionError("asked the site itself")):
            events = source["scraper"](source["url"], source["ua"], **(source.get("kwargs") or {}))
        self.assertEqual(copy.call_args.kwargs, {"source": "Signature Theatre"})
        self.assertEqual([(e["name"], e["sold_out"]) for e in events], [("in 3 days", True)])

    def test_a_home_copy_stands_when_the_site_refuses_this_server(self):
        """Another reader's 403 on the same site used to mix last week's list into the Mac's fresh copy."""
        v = {"name": "Printed Matter", "url": "https://www.printedmatter.org/programs/events", "ua": "ua",
             "scraper": lambda *a, **k: self.fail("asked the site itself")}
        with patch.object(W, "scrape_home_snapshot", return_value=[{**ev(3), "venue": "Printed Matter", "url": "https://www.printedmatter.org/x"}]), \
                patch.object(scrapers, "_load_venue_cache", return_value=None), patch.object(scrapers, "_save_venue_cache"), \
                patch.dict(scrapers._last_known_good, {"Printed Matter": [{**ev(5), "venue": "Printed Matter"}]}), \
                patch.dict(scrapers.HOST_GATE.refused, {"www.printedmatter.org": "403"}):
            row = scrapers._scrape_one(v, force=True)
        self.assertEqual([e["name"] for e in row["events"]], ["in 3 days"])
        self.assertFalse(row.get("fallback"))

    def test_committed_copy_has_every_source(self):
        with open(W.SF_HOME_SNAPSHOT_FILE, encoding="utf-8") as fh:
            snap = json.load(fh)
        self.assertLessEqual(set(W.HOME_READ_SOURCES), set(snap))
        # The New York ones have a live fetch to fall back on, so one the Mac couldn't read may be missing
        self.assertLessEqual(set(snap), set(W.HOME_READ_SOURCES) | set(W.NYC_HOME_SNAPSHOT_NAMES))
        for s in snap.values():
            self.assertTrue(all(e["url"].startswith("https://") and e["venue"] for e in s["events"]))


class TestSnapshot(unittest.TestCase):
    def test_keeps_only_dates_a_scrape_can_use(self):
        snap, failed = home_reader.take({}, {"A": ("u", lambda url, ua: [ev(-5), ev(3), ev(200)])}, now=NOW)
        self.assertEqual([e["name"] for e in snap["A"]["events"]], ["in 3 days"])
        self.assertEqual(failed, [])

    def test_failed_or_empty_source_keeps_its_old_copy_and_date(self):
        old = {"A": {"fetched_at": "x", "events": [1]}, "B": {"fetched_at": "y", "events": [2]}, "Gone": {}}
        with open(os.devnull, "w") as quiet:
            err, sys.stderr = sys.stderr, quiet
            try:
                snap, failed = home_reader.take(old, {"A": ("u", refuse), "B": ("u", lambda url, ua: [])}, now=NOW)
            finally:
                sys.stderr = err
        self.assertEqual(snap, {"A": old["A"], "B": old["B"]})
        self.assertEqual(failed, ["A", "B"])


if __name__ == "__main__":
    unittest.main()
