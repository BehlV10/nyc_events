"""Volo Sports, read from part of a saved copy of
https://www.volosports.com/discover/new-york-metro-area?category=daily-sports (2026-12-26)."""
import os
import unittest
from unittest.mock import patch

from scrapers import UA_CHROME, _volo_borough, scrape_volo_daily

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "volo_nyc.html")
URL = "https://www.volosports.com/discover/new-york-metro-area?category=daily-sports"


class TestVolo(unittest.TestCase):
    def test_sessions(self):
        with open(FIXTURE) as f:
            page = f.read()
        with patch("scrapers._SESSION.get") as get:
            get.return_value.text = page
            events = scrape_volo_daily(URL, UA_CHROME)
        self.assertEqual(len(events), 15)
        first = events[0]
        self.assertEqual(first["date"], "2027-01-02T14:00:00-05:00")   # 19:00 UTC
        self.assertEqual((first["venue"], first["city"]), ("DeWitt Clinton Park", "manhattan"))
        self.assertTrue(first["url"].startswith("https://www.volosports.com/d/"))
        self.assertEqual({e["city"] for e in events}, {"manhattan", "brooklyn"})

    def test_borough_from_zip(self):
        self.assertEqual(_volo_borough("31-00 47th Ave, Long Island City, NY 11101"), "queens")
        self.assertIsNone(_volo_borough("1 Washington St, Hoboken, NJ 07030"))

    def test_changed_page_is_an_error(self):
        with patch("scrapers._SESSION.get") as get:
            get.return_value.text = "<html></html>"
            with self.assertRaises(ValueError):
                scrape_volo_daily(URL, UA_CHROME)


if __name__ == "__main__":
    unittest.main()
