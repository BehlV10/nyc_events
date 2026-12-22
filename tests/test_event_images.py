import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub
import market_images
import scrapers


class EventImageExtractionTests(unittest.TestCase):
    def test_pick_aeg_image_prefers_real_media_over_defaults(self):
        ev = {
            "media": {
                "81": {"file_name": "https://s.axs.com/axs/bundles/aegaxs/images/defaults/1/1_1770_580.png"},
                "17": {"file_name": "https://images.discovery-prod.axs.com/2026/01/show_17.jpg"},
            }
        }
        self.assertEqual(
            scrapers._pick_aeg_image(ev),
            "https://images.discovery-prod.axs.com/2026/01/show_17.jpg",
        )

    def test_pick_aeg_image_skips_defaults_only(self):
        ev = {
            "media": {
                "81": {"file_name": "https://s.axs.com/axs/bundles/aegaxs/images/defaults/1/1_1770_580.png"},
            }
        }
        self.assertIsNone(scrapers._pick_aeg_image(ev))

    def test_stand_cards_extracts_show_image(self):
        html = (
            '<div class="show_row">'
            '<img src="https://thestandnyc.com/images/shows/_sized/abc.png" />'
            '<a href="/shows/show/123/2026-12-25-200000">Holiday Comedy</a>'
            '</div>'
        )
        cards = scrapers._stand_cards(BeautifulSoup(html, "html.parser"), "https://thestandnyc.com/", skip_west=True)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0][3], "https://thestandnyc.com/images/shows/_sized/abc.png")

    def test_posh_events_from_raw_extracts_image_url(self):
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT03:00:00Z")
        raw = [
            {
                "url": "nyc-party",
                "title": "Late Night House",
                "venueName": "Elsewhere",
                "startDate": tomorrow,
                "timezone": "America/New_York",
                "groupName": "Night Crew",
                "minTicketPrice": 20,
                "imageUrl": "https://images.posh.vip/originals/abc123",
            }
        ]
        evs = scrapers._posh_events_from_raw(raw)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].get("image"), "https://images.posh.vip/originals/abc123")


class HubImagePropagationTests(unittest.TestCase):
    def test_all_hub_profiles_prefer_featured_images(self):
        for kind in ("comedy", "music", "edm", "markets", "kids", "theater", "highlights"):
            self.assertTrue(
                comedy_hub.PROFILES[kind].get("feat_prefer_image"),
                f"{kind} profile should set feat_prefer_image=True",
            )

    def test_cached_image_reads_cache_without_network(self):
        fake_cache = {"https://example.com/ev": {"image": "https://cdn.example.com/a.jpg", "checked": "2026-12-21"}}
        with mock.patch.object(market_images, "_load_cache", return_value=fake_cache):
            self.assertEqual(market_images.cached_image("https://example.com/ev"), "https://cdn.example.com/a.jpg")
            self.assertEqual(market_images.cached_image("https://example.com/miss"), "")

    def test_music_hub_propagates_cached_and_title_images_to_list_cards(self):
        t1 = datetime.now(comedy_hub.EASTERN) + timedelta(days=1)
        t2 = t1 + timedelta(days=1)
        events = [
            {
                "name": "The Midnight Quartet",
                "venue": "Bowery Ballroom",
                "url": "https://example.com/show-1",
                "image": "https://cdn.example.com/midnight.jpg",
                "_time": t1,
                "category": "music",
            },
            {
                "name": "The Midnight Quartet | Night 2",
                "venue": "Bowery Ballroom",
                "url": "https://example.com/show-2",
                "_time": t2,
                "category": "music",
            },
            {
                "name": "Cached Photo Band",
                "venue": "Mercury Lounge",
                "url": "https://example.com/cached-show",
                "_time": t2,
                "category": "music",
            },
        ]
        fake_cache = {
            "https://example.com/cached-show": {"image": "https://cdn.example.com/cached.jpg", "checked": "2026-12-21"}
        }
        files_out = {}
        with mock.patch.object(market_images, "_load_cache", return_value=fake_cache):
            comedy_hub.render_body(
                events,
                lambda _e: "manhattan",
                lambda _e: False,
                "",
                "Live Music",
                "",
                {"manhattan": "Manhattan"},
                files_out=files_out,
                kind="music",
            )
        payload = json.loads(files_out[comedy_hub.DATA_FILE])
        by_title = {s["t"]: s.get("i") for s in payload["shows"]}
        self.assertEqual(by_title["The Midnight Quartet"], "https://cdn.example.com/midnight.jpg")
        self.assertEqual(by_title["The Midnight Quartet | Night 2"], "https://cdn.example.com/midnight.jpg")
        self.assertEqual(by_title["Cached Photo Band"], "https://cdn.example.com/cached.jpg")


if __name__ == "__main__":
    unittest.main()
