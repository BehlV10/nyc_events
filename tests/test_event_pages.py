"""One page per event (/e/<slug>/) for Google's event results."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import event_pages  # noqa: E402
import seo  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

SITE = "https://nycfunevents.com"
ISO = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d[+-]\d\d:\d\d)?")


def _sample():
    return _dated({
        "Bowery Feed": [
            ("Late Show", _day_at(1, 20), {"venue": "Bowery Ballroom", "category": "music", "price": "$25"}),
            ("Late Show", _day_at(2, 20), {"venue": "Bowery Ballroom", "category": "music", "price": "$25"}),
            ("Far Off Show", _day_at(45, 20), {"venue": "Bowery Ballroom", "category": "music"}),
        ],
        "Mercury Feed": [("Jazz Night", _day_at(1, 22), {"venue": "Mercury Lounge", "category": "music",
                                                          "description": "A night of jazz."})],
        "Jersey Feed": [("Jersey Show", _day_at(1, 20), {"venue": "Starland Ballroom", "category": "music",
                                                         "address": "570 Jernee Mill Rd, Sayreville, NJ"})],
    })


def _ld(html):
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


class EventPagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dated = _sample()
        cls.pages = event_pages.event_page_index(cls.dated)

    def _page(self, name):
        return next(p for p in self.pages.values() if p["events"][0]["name"] == name)

    def test_one_page_per_series_within_the_window(self):
        names = sorted(p["events"][0]["name"] for p in self.pages.values())
        self.assertIn("Late Show", names)
        self.assertIn("Jazz Night", names)
        self.assertNotIn("Far Off Show", names)  # beyond WINDOW_DAYS
        self.assertEqual(len(self._page("Late Show")["events"]), 2)

    def test_slug_is_stable_and_readable(self):
        e = self._page("Late Show")["events"][0]
        slug = event_pages.event_slug(e)
        self.assertTrue(slug.startswith("late-show-"))
        self.assertEqual(slug, event_pages.event_slug(dict(e, date="2030-01-01")))  # dates don't change the URL

    def test_page_markup_and_source_button(self):
        page = self._page("Late Show")
        html = event_pages.render_event_page(page, SITE)
        events = [b for b in _ld(html) if b.get("@type") == "Event"]
        self.assertEqual(len(events), 2)
        for ev in events:
            self.assertRegex(ev["startDate"], ISO)
            self.assertEqual(ev["url"], f"{SITE}/e/{page['slug']}/")
            self.assertTrue(ev["offers"]["url"].startswith("https://x.example/"))
        self.assertIn('class="go" href="https://x.example/', html)
        self.assertIn("check there before you go", html)
        self.assertIn(f'<link rel="canonical" href="{SITE}/e/{page["slug"]}/">', html)
        self.assertNotIn("?v=", html)  # no hourly cache-buster: unchanged pages aren't re-uploaded

    def test_write_pages_sitemap_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "e", "old-event-abc123")
            os.makedirs(stale)
            written, sitemap = event_pages.write_event_pages(d, self.dated, SITE)
            self.assertFalse(os.path.exists(stale))
            self.assertEqual(len(sitemap), len(self.pages))
            for path, _cf, _pr in sitemap:
                self.assertTrue(os.path.isfile(os.path.join(d, path, "index.html")))
            day = _day_at(1, 20).date().isoformat()
            with open(os.path.join(d, "e", day, "index.html"), encoding="utf-8") as f:
                day_html = f.read()
            self.assertIn("noindex", day_html)
            self.assertIn("Late Show", day_html)

    def test_cap(self):
        pages = event_pages.event_page_index(self.dated, max_pages=1)
        self.assertEqual(len(pages), 1)

    def test_past_dates_drop_off(self):
        later = _day_at(1, 23) + timedelta(hours=3)
        pages = event_pages.event_page_index(self.dated, now=later)
        late = [p for p in pages.values() if p["events"][0]["name"] == "Late Show"]
        self.assertEqual(len(late[0]["events"]), 1)


class IndexNowNewEventsTest(unittest.TestCase):
    def test_new_event_urls_join_the_ping(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import ping_indexnow

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".cache"))
            with open(os.path.join(d, ".cache", "indexnow_new_urls.txt"), "w") as f:
                f.write(f"{SITE}/e/new-show-abc123/\nhttps://elsewhere.example/x/\n")
            old_root, ping_indexnow.ROOT = ping_indexnow.ROOT, d
            try:
                payload = ping_indexnow.build_payload(SITE, "k" * 32)
            finally:
                ping_indexnow.ROOT = old_root
        self.assertIn(f"{SITE}/e/new-show-abc123/", payload["urlList"])
        self.assertNotIn("https://elsewhere.example/x/", payload["urlList"])


if __name__ == "__main__":
    unittest.main()
