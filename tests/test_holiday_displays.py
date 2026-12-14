import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import venues_geo  # noqa: E402


def _run(start, end):
    return scrapers.scrape_holiday_display(
        "https://example.org/tree", "ua", name="Tree", venue="The Metropolitan Museum of Art",
        address="1000 5th Ave, New York, NY 10028", start=start.isoformat(), end=end.isoformat(),
        description="A tree.", price="With museum admission")


class HolidayDisplayTests(unittest.TestCase):
    def test_opening_day_then_on_view_then_gone(self):
        today = datetime.now(scrapers.EASTERN).date()
        (e,) = _run(today + timedelta(days=5), today + timedelta(days=40))
        self.assertNotIn("_exhibition", e)
        self.assertEqual(datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).date(), today + timedelta(days=5))
        (e,) = _run(today - timedelta(days=2), today + timedelta(days=40))
        self.assertTrue(e["_exhibition"])
        self.assertIsNone(e["date"])
        self.assertEqual(e["ends"], (today + timedelta(days=40)).isoformat())
        (e,) = _run(today - timedelta(days=40), today)
        self.assertTrue(e["_exhibition"])
        self.assertEqual(_run(today - timedelta(days=40), today - timedelta(days=1)), [])

    def test_never_fetches(self):
        today = datetime.now(scrapers.EASTERN).date()
        with patch.object(scrapers, "fetch_soup", side_effect=AssertionError("must not fetch")), \
                patch.object(scrapers._SESSION, "get", side_effect=AssertionError("must not fetch")):
            self.assertEqual(len(_run(today, today + timedelta(days=3))), 1)

    def test_registered_sources_are_valid_and_pinned(self):
        srcs = {v["name"]: v for v in scrapers.VENUES if v["scraper"] is scrapers.scrape_holiday_display}
        self.assertEqual(set(srcs), {"AMNH Origami Holiday Tree", "Met Christmas Tree and Neapolitan Baroque Creche",
                                     "Brooklyn Museum: Art of Manga"})
        for v in srcs.values():
            kw = v["kwargs"]
            self.assertLess(kw["start"], kw["end"])
            event = {"name": kw["name"], "venue": kw["venue"], "address": kw["address"]}
            geo = venues_geo.resolve_event_geo(event)
            self.assertIsNotNone(geo, f"{kw['venue']} must resolve to coordinates")
            self.assertAlmostEqual(geo["lat"], 40.67 if "Brooklyn" in kw["address"] else 40.78, delta=0.01)


if __name__ == "__main__":
    unittest.main()
