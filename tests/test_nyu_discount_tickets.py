"""NYU's calendar also lists discounted seats at other venues, sold only to NYU ID holders: leave those out."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers


class NyuDiscountTickets(unittest.TestCase):
    def test_only_nyu_events_are_kept(self):
        when = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S")
        rows = [("Christmas Spectacular Starring the Radio City Rockettes", "NYU Box Office - Discounted Tickets"),
                ("The Nutcracker Suite: Dorrance Dance", "Skirball Center for the Performing Arts"),
                ("Candle-Making Event", None)]
        with mock.patch.object(scrapers, "_SESSION") as session:
            session.get.return_value.json.return_value = {
                "data": [{"title": t, "group_title": g, "date_utc": when, "url": "https://events.nyu.edu/event/1"} for t, g in rows]}
            got = [e["name"] for e in scrapers.scrape_livewhale_json("https://events.nyu.edu/x", "ua")]
        self.assertEqual(got, ["The Nutcracker Suite: Dorrance Dance", "Candle-Making Event"])

    def test_the_feed_is_asked_for_the_group(self):
        url = next(v["url"] for v in scrapers.VENUES if v["name"] == "NYU Events (Kimmel Center)")
        self.assertIn("group_title", url)


if __name__ == "__main__":
    unittest.main()
