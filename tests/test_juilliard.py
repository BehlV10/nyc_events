"""Juilliard's performance calendar: listing pages crawled for JSON-LD, filter queries stripped."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

URL = "https://www.juilliard.edu/stage-beyond/performance/calendar"


def _e(n, name="Chamber Music Recital", query="?tags=All"):
    return {"name": name, "date": f"2026-12-0{n}T20:00:00+00:00",
            "url": f"https://www.juilliard.edu/event/{n}/x{query}", "venue": "The Juilliard School",
            "address": scrapers.JUILLIARD_ADDRESS}


class Juilliard(unittest.TestCase):
    def test_pages_until_nothing_new(self):
        pages = {URL: [_e(1), _e(2, "Historical Performance Chamber Music at Saint Thomas Church")],
                 URL + "?page=1": [_e(2, "Historical Performance Chamber Music at Saint Thomas Church", ""), _e(3)],
                 URL + "?page=2": [_e(3, query="")]}
        with mock.patch.object(scrapers, "scrape_jsonld_crawl", side_effect=lambda u, ua, **kw: [dict(x) for x in pages[u]]) as crawl, \
                mock.patch.object(scrapers.time, "sleep"):
            got = scrapers.scrape_juilliard(URL, "ua", pages=5)
        self.assertEqual(crawl.call_count, 3)
        self.assertEqual([e["url"] for e in got], [f"https://www.juilliard.edu/event/{n}/x" for n in (1, 2, 3)])
        self.assertEqual(got[1]["venue"], "Saint Thomas Church")
        self.assertEqual(got[0]["venue"], "The Juilliard School")
        kw = crawl.call_args.kwargs
        self.assertRegex("/event/188066/chamber-music-recital", kw["link_re"])
        self.assertNotRegex("/stage-beyond/performance/calendar", kw["link_re"])

    def test_registered(self):
        (src,) = [v for v in scrapers.VENUES if v["scraper"] is scrapers.scrape_juilliard]
        self.assertEqual(src["url"], URL)
        self.assertEqual(src["default_category"], "classical")


if __name__ == "__main__":
    unittest.main()
