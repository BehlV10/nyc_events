"""Unit tests for SF Bay Area hub/category subpages (/sanfrancisco/<slug>/)."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta

import cities
import sf_hubs
import template


def _make_sample_events():
    now_pt = datetime.now(cities.PACIFIC).replace(minute=0, second=0, microsecond=0)
    today_ev = now_pt + timedelta(hours=2)
    # Ensure today_ev stays on today's date in Pacific time if run near midnight
    if today_ev.date() != now_pt.date():
        today_ev = now_pt
    tomorrow_ev = now_pt + timedelta(days=1, hours=3)

    return [
        {
            "name": "Late Night Techno & House Party",
            "venue": "The Midway",
            "address": "900 Marin St, San Francisco, CA 94124",
            "url": "https://example.com/sf-edm",
            "price": "$25",
            "category": "clubbing",
            "_time": today_ev,
        },
        {
            "name": "Stand-Up Showcase",
            "venue": "Punch Line San Francisco",
            "address": "444 Battery St, San Francisco, CA 94111",
            "url": "https://example.com/sf-comedy",
            "price": "$20",
            "category": "comedy",
            "_time": today_ev,
        },
        {
            "name": "Oakland Free Jazz in the Park",
            "venue": "Yoshi's Oakland",
            "address": "510 Embarcadero West, Oakland, CA 94607",
            "url": "https://example.com/oakland-jazz",
            "price": "Free",
            "category": "music",
            "_time": tomorrow_ev,
        },
        {
            "name": "SF AI Founders Hackathon",
            "venue": "Dogpatch Studios",
            "address": "991 Tennessee St, San Francisco, CA 94107",
            "url": "https://example.com/sf-ai",
            "price": "Free",
            "category": "tech",
            "_time": tomorrow_ev,
        },
        {
            "name": "35mm Screening: Vertigo",
            "venue": "Roxie Theater",
            "address": "3117 16th St, San Francisco, CA 94103",
            "url": "https://example.com/roxie-vertigo",
            "price": "$15",
            "category": "film",
            "film_only": True,
            "_time": tomorrow_ev,
        },
        {
            "name": "NYC Only Concert",
            "venue": "Madison Square Garden",
            "address": "4 Pennsylvania Plaza, New York, NY 10001",
            "url": "https://example.com/nyc-msg",
            "price": "$100",
            "category": "music",
            "_time": today_ev,
        },
    ]


class TestSFHubs(unittest.TestCase):
    def test_required_slugs_present(self):
        required = {
            "today", "this-weekend",
            "live-music", "edm", "comedy", "free", "jazz", "film", "markets",
            "dance", "books", "trivia-board-games", "theater", "art", "lgbtq",
            "tech", "karaoke", "outdoors",
            "sf-city", "east-bay", "south-bay", "peninsula", "north-bay",
        }
        self.assertTrue(required.issubset(set(sf_hubs.SF_HUBS.keys())))

    def test_filtering_edm_comedy_free_east_bay_today_film(self):
        events = _make_sample_events()
        dated = [e for e in events if not e.get("film_only")]
        dated_all = events

        edm = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["edm"], dated)
        self.assertEqual([e["name"] for e in edm], ["Late Night Techno & House Party"])

        comedy = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["comedy"], dated)
        self.assertEqual([e["name"] for e in comedy], ["Stand-Up Showcase"])

        free = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["free"], dated)
        free_names = {e["name"] for e in free}
        self.assertIn("Oakland Free Jazz in the Park", free_names)
        self.assertIn("SF AI Founders Hackathon", free_names)
        self.assertNotIn("Stand-Up Showcase", free_names)

        east_bay = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["east-bay"], dated)
        self.assertEqual([e["name"] for e in east_bay], ["Oakland Free Jazz in the Park"])

        today_evs = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["today"], dated)
        today_names = {e["name"] for e in today_evs}
        self.assertIn("Late Night Techno & House Party", today_names)
        self.assertIn("Stand-Up Showcase", today_names)
        self.assertNotIn("NYC Only Concert", today_names)
        self.assertNotIn("35mm Screening: Vertigo", today_names)

        film = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["film"], dated_all)
        self.assertEqual([e["name"] for e in film], ["35mm Screening: Vertigo"])

        jazz = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["jazz"], dated)
        self.assertEqual([e["name"] for e in jazz], ["Oakland Free Jazz in the Park"])

        tech = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["tech"], dated)
        self.assertEqual([e["name"] for e in tech], ["SF AI Founders Hackathon"])

    def test_render_hub_page_canonical_and_no_nyc_copy(self):
        events = _make_sample_events()
        dated = [e for e in events if not e.get("film_only")]
        html = sf_hubs.render_sf_hub_page("edm", dated, site_url="https://nycfunevents.com")
        self.assertIn('<link rel="canonical" href="https://nycfunevents.com/sanfrancisco/edm/">', html)
        self.assertIn("SF Bay Area Fun Events", html)
        self.assertIn("Late Night Techno &amp; House Party", html)
        self.assertIn('href="/sanfrancisco/"', html)
        self.assertIn('href="/sanfrancisco/comedy/"', html)
        self.assertNotIn('href="../', html)
        self.assertIn('id="hub-theme-toggle"', html)
        self.assertIn('"addressRegion": "CA"', html)
        self.assertNotIn("NYC Fun Events", html)
        self.assertNotIn("New York City", html)
        self.assertNotIn("five boroughs", html)

    def test_write_sf_hub_pages_writes_all_files(self):
        events = _make_sample_events()
        dated = [e for e in events if not e.get("film_only")]
        dated_all = events

        with tempfile.TemporaryDirectory() as tmpdir:
            written = sf_hubs.write_sf_hub_pages(
                tmpdir, dated, dated_all, total_events=len(dated), n_sources=5,
                site_url="https://nycfunevents.com",
            )
            self.assertEqual(len(written), len(sf_hubs.SF_HUBS))
            for slug in sf_hubs.SF_HUBS:
                p = os.path.join(tmpdir, slug, "index.html")
                self.assertTrue(os.path.isfile(p), f"Missing {p}")
                with open(p, encoding="utf-8") as f:
                    content = f.read()
                self.assertIn(f'href="https://nycfunevents.com/sanfrancisco/{slug}/"', content)

            with open(os.path.join(tmpdir, "film", "index.html"), encoding="utf-8") as f:
                film_html = f.read()
            self.assertIn("35mm Screening: Vertigo", film_html)

    def test_sf_main_page_includes_featured_guides_and_directory(self):
        soon = (datetime.now(cities.PACIFIC) + timedelta(hours=3)).isoformat()
        payload = {
            "city": "sf",
            "weather": {"temp": 63, "icon": "☀️", "label": "Clear"},
            "venues": [{
                "venue": "The Fillmore",
                "url": "https://www.thefillmore.com/",
                "events": [{
                    "name": "SF Rock Night",
                    "date": soon,
                    "url": "https://example.com/rock",
                    "venue": "The Fillmore",
                    "address": "1805 Geary Blvd, San Francisco, CA 94115",
                    "category": "music",
                }],
            }],
        }
        html = template.render_page(payload, city_config=cities.SF_CONFIG)
        self.assertIn("Featured Guides", html)
        self.assertIn('href="/sanfrancisco/edm/"', html)
        self.assertIn('href="/sanfrancisco/east-bay/"', html)
        self.assertIn("SF Bay Area event guides", html)
        self.assertIn('href="/sanfrancisco/trivia-board-games/"', html)


if __name__ == "__main__":
    unittest.main()
