"""Eastville Comedy Club: parses the server-rendered show list on eastvillecomedy.com."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers as S  # noqa: E402


class EastvilleComedy(unittest.TestCase):
    def test_parses_upcoming_shows_and_skips_past(self):
        future = (datetime.now(S.EASTERN) + timedelta(days=5)).date()
        past = (datetime.now(S.EASTERN) - timedelta(days=5)).date()
        html = (
            "<h2>Available show listings</h2><ul>"
            f'<li><a href="/shows/100">Old Show</a> — {past:%Y-%m-%d} 20:00:00 (America/New_York)</li>'
            f'<li><a href="/shows/200">Brooklyn Power Hour</a> — {future:%Y-%m-%d} 19:30:00 (America/New_York)</li>'
            '<li><a href="/about">About</a></li>'
            "</ul>"
        )
        with patch.object(S, "fetch_soup", return_value=BeautifulSoup(html, "html.parser")):
            evs = S.scrape_eastville_comedy("https://www.eastvillecomedy.com/", "UA")
        self.assertEqual(len(evs), 1)
        e = evs[0]
        start = datetime.fromisoformat(e["date"]).astimezone(S.EASTERN)
        self.assertEqual((start.date(), start.hour, start.minute), (future, 19, 30))
        self.assertEqual(e["name"], "Brooklyn Power Hour")
        self.assertEqual(e["url"], "https://www.eastvillecomedy.com/shows/200")
        self.assertEqual((e["venue"], e["category"]), ("Eastville Comedy Club", "comedy"))


if __name__ == "__main__":
    unittest.main()
