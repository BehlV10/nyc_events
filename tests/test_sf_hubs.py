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
            self.assertEqual(len(written), len(sf_hubs.SF_HUBS) + 1)   # + /sanfrancisco/free-museum-days/
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "free-museum-days", "index.html")))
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

    def test_styled_hubs_use_the_nyc_designs_with_bay_area_regions(self):
        events = _make_sample_events()
        dated = [e for e in events if not e.get("film_only")]
        expect = {"comedy": '<body class="comedy-hub ch-comedy">', "edm": '<body class="comedy-hub ch-edm">',
                  "live-music": '<body class="comedy-hub ch-music">', "markets": '<body class="comedy-hub ch-markets">',
                  "theater": '<body class="comedy-hub ch-theater">', "tech": '<body class="tech-hub">',
                  "film": '<body class="film-hub">'}
        for slug, body_tag in expect.items():
            with self.subTest(slug=slug):
                html = sf_hubs.render_sf_hub_page(slug, events if slug == "film" else dated,
                                                  site_url="https://nycfunevents.com")
                self.assertIn(body_tag, html)
                self.assertNotIn("Manhattan", html)
                self.assertNotIn(">Borough<", html)   # the filter title (JS comments may say borough)
                self.assertNotIn("New York", html)
                self.assertNotIn("NYC Comedy Club", html)
        comedy = sf_hubs.render_sf_hub_page("comedy", dated, site_url="https://nycfunevents.com")
        self.assertIn("Stand-Up Showcase", comedy)
        self.assertIn('<p class="ch-fg-title">Region</p>', comedy)
        self.assertIn("San Francisco (", comedy)
        self.assertIn('data-tz="America/Los_Angeles"', comedy)
        self.assertIn('data-center="37.79,-122.33,9"', comedy)
        self.assertIn("Comedy Shows · SF Bay Area", comedy)
        tech = sf_hubs.render_sf_hub_page("tech", dated, site_url="https://nycfunevents.com")
        self.assertIn("SF Bay Area Tech, AI &amp; Startup Events", tech)
        self.assertIn('"tz": "America/Los_Angeles"', tech)
        film = sf_hubs.render_sf_hub_page("film", events, site_url="https://nycfunevents.com")
        self.assertIn("Vertigo", film)
        self.assertIn('data-store="sffun_film_theaters_v1"', film)
        # Unstyled hubs keep the day-by-day list
        self.assertIn('class="grid"', sf_hubs.render_sf_hub_page("jazz", dated, site_url="https://nycfunevents.com"))

    def test_showtimes_are_shown_in_pacific_time(self):
        ev = dict(_make_sample_events()[1])
        ev["_time"] = datetime(2099, 1, 15, 20, 30, tzinfo=cities.PACIFIC)
        html = sf_hubs.render_sf_hub_page("comedy", [ev], site_url="https://nycfunevents.com")
        self.assertIn("8:30 PM", html)
        self.assertNotIn("11:30 PM", html)

    def test_styled_pages_write_their_show_data_beside_the_page(self):
        events = _make_sample_events()
        dated = [e for e in events if not e.get("film_only")]
        with tempfile.TemporaryDirectory() as tmpdir:
            sf_hubs.write_sf_hub_pages(tmpdir, dated, events, total_events=len(dated), n_sources=5,
                                       site_url="https://nycfunevents.com")
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "comedy", "shows.json")))
            with open(os.path.join(tmpdir, "comedy", "index.html"), encoding="utf-8") as f:
                self.assertIn('data-src="shows.json?v=', f.read())
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "jazz", "shows.json")))

    def test_nyc_hub_layouts_keep_their_defaults(self):
        import comedy_hub
        import hub_area
        self.assertEqual(hub_area.NYC.order, comedy_hub.BOROUGH_ORDER)
        self.assertEqual(hub_area.NYC.display, comedy_hub.BOROUGH_DISPLAY)
        nyc = {"name": "Late Show", "venue": "Comedy Cellar", "url": "https://example.com/c", "category": "comedy",
               "_time": datetime(2099, 1, 15, 21, 0, tzinfo=cities.ZoneInfo("America/New_York"))}
        hero, _filters, body = comedy_hub.render_body([nyc], lambda e: "manhattan", lambda e: False, "", "Comedy", "",
                                                      {"manhattan": "Manhattan"})
        self.assertIn('<p class="ch-fg-title">Borough</p>', body)
        self.assertNotIn("data-tz=", body)
        self.assertNotIn("SF Bay Area", hero)

    def test_sf_main_page_has_no_nyc_guides_and_opens_the_map_on_the_bay(self):
        soon = (datetime.now(cities.PACIFIC) + timedelta(hours=3)).isoformat()
        payload = {"city": "sf", "weather": {"temp": 63, "icon": "☀️", "label": "Clear"},
                   "venues": [{"venue": "The Fillmore", "url": "https://www.thefillmore.com/", "events": [{
                       "name": "SF Rock Night", "date": soon, "url": "https://example.com/rock", "venue": "The Fillmore",
                       "address": "1805 Geary Blvd, San Francisco, CA 94115", "category": "music"}]}]}
        html = template.render_page(payload, city_config=cities.SF_CONFIG)
        self.assertNotIn('href="highlights/"', html)        # NYC's guides are relative: /sanfrancisco/highlights/ 404s
        self.assertNotIn('href="things-to-do/"', html)
        self.assertNotIn("Things to do in NYC", html)
        lat, lng = cities.SF_CONFIG.map_center
        self.assertIn(f"center: [{lng:.4f}, {lat:.4f}]", html)   # the vector map
        self.assertNotIn("center: [-73.9900, 40.7300]", html)
        # Page text, map and links are the Bay Area's, not NYC's
        for nyc in ("NYC Live Map", "Center NYC", "New York NY`", "Happy Thanksgiving, New York", "across New York City",
                    "Add NYC Fun Events", "Add to NYC Fun Events", "Discovered on NYC Fun Events", 'value="manhattan"',
                    "The best of NYC in your inbox", 'href="privacy/"', 'href="schedule/"'):
            self.assertNotIn(nyc, html)
        self.assertIn("SF Bay Area Live Map", html)
        self.assertNotIn("pill-refresh", html)   # no city switch: each city's page stands alone
        self.assertIn('href="/privacy/"', html)
        self.assertIn('<option value="east_bay">East Bay</option>', html)
        self.assertIn("SF Bay Area, CA", html)   # map popup "Open in Google Maps" search


if __name__ == "__main__":
    unittest.main()


class SFHighlightsTest(unittest.TestCase):
    """/sanfrancisco/highlights/ lists the Bay Area editor's picks from sf_highlights.json, not NYC's."""

    def test_picks_file_is_well_formed(self):
        import json, os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sf_highlights.json")
        picks = json.load(open(path, encoding="utf-8"))
        self.assertTrue(picks)
        ids = [p["id"] for p in picks]
        self.assertEqual(len(ids), len(set(ids)))
        for p in picks:
            self.assertTrue(p["match"].get("name_contains"), p["id"])
            self.assertTrue(p.get("note") and p.get("badge"), p["id"])

    def test_highlights_hub_uses_sf_picks(self):
        from datetime import datetime, timedelta
        from unittest import mock
        import sf_hubs
        from cities import PACIFIC
        t = datetime.now(PACIFIC).replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=1)
        day = t.date().isoformat()
        picked = {"name": "Primus", "venue": "Fox Theater - Oakland", "_time": t, "date": t.isoformat(), "category": "music", "url": "https://x/1"}
        other = {"name": "Some Band", "venue": "Fox Theater - Oakland", "_time": t, "date": t.isoformat(), "category": "music", "url": "https://x/2"}
        picks = [{"id": "p", "match": {"name_contains": "primus", "venue_contains": "fox"}, "badge": "Concert Pick",
                  "note": "n", "start_date": day, "expires": day}]
        with mock.patch("template._load_highlights", side_effect=lambda f=None: picks if f == "sf_highlights.json" else []):
            got = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["highlights"], [picked, other])
        self.assertEqual([e["name"] for e in got], ["Primus"])

    def test_sf_guides_link_sf_highlights(self):
        import sf_hubs
        self.assertIn('href="/sanfrancisco/highlights/"', sf_hubs.build_sf_featured_guides_html())
        self.assertEqual(sf_hubs.SF_HUBS["highlights"]["style"], "highlights")

    def test_highlights_hub_deduplicates_same_pick_same_day(self):
        from datetime import datetime, timedelta
        from unittest import mock
        import sf_hubs
        from cities import PACIFIC
        t1 = datetime.now(PACIFIC).replace(hour=18, minute=30, second=0, microsecond=0) + timedelta(days=1)
        t2 = t1.replace(hour=19, minute=30)
        day = t1.date().isoformat()
        short_ev = {"name": "Rango", "venue": "The Castro", "_time": t1, "date": t1.isoformat(), "category": "film", "url": "https://x/1"}
        full_ev = {"name": "RANGO 15th Anniversary in 35MM", "venue": "The Castro Theatre", "_time": t2, "date": t2.isoformat(), "category": "film", "url": "https://x/2"}
        picks = [{"id": "sf-dec-rango", "match": {"name_contains": "rango", "venue_contains": "castro"}, "badge": "Film Pick",
                  "note": "n", "start_date": day, "expires": day}]
        with mock.patch("template._load_highlights", side_effect=lambda f=None: picks if f == "sf_highlights.json" else []):
            got = sf_hubs.sf_hub_events(sf_hubs.SF_HUBS["highlights"], [short_ev, full_ev])
        self.assertEqual([e["name"] for e in got], ["RANGO 15th Anniversary in 35MM"])

    def test_no_everyday_glow_pick_and_rango_pick_is_specific(self):
        import json, os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sf_highlights.json")
        picks = json.load(open(path, encoding="utf-8"))
        ids = {p["id"]: p for p in picks}
        self.assertNotIn("sf-dec-glow", ids)
        self.assertIn("sf-dec-rango", ids)
        nc = ids["sf-dec-rango"]["match"]["name_contains"].lower()
        self.assertIn("15th anniversary", nc)
        self.assertNotIn(nc, "rango")


class SFSidebarOrderTest(unittest.TestCase):
    def test_sf_featured_guides_head_the_sidebar(self):
        import re
        import template
        from cities import SF_CONFIG
        html = template.render_page({}, city_config=SF_CONFIG)
        aside = html[html.index('<aside class="useful">'):]
        aside = aside[:aside.index("</aside>")]
        heads = re.findall(r"<h3[^>]*>(.*?)</h3>", aside)
        self.assertEqual(heads[0], "Featured Guides")
        self.assertEqual(aside.count("Featured Guides"), 1)


class NoCitySwitchTest(unittest.TestCase):
    def test_nyc_page_has_no_city_switch_or_banner_rule(self):
        import template
        html = template.render_page({})
        self.assertNotIn("pill-refresh\"", html)
        self.assertNotIn('href="/sanfrancisco/" class=', html)
        banner_css = html[html.index("  .banner {"):]
        banner_css = banner_css[:banner_css.index("}")]
        self.assertNotIn("border-bottom", banner_css)


class EmptyStateTest(unittest.TestCase):
    def test_empty_message_waits_for_loading_days(self):
        import template
        html = template.render_page({})
        self.assertIn('id="no-events-text"', html)
        self.assertIn("Loading events…", html)
        self.assertIn("Check your filters", html)
        self.assertIn("deferredChunks.some(c => c.state === 'loading')", html)


class BottomWeekNavTest(unittest.TestCase):
    def test_bottom_date_label_is_not_squeezed(self):
        import template
        html = template.render_page({})
        self.assertNotIn(".week-nav.bottom #week-label-b { flex: 0;", html)
        self.assertIn(".week-nav.bottom #week-label-b { flex: 0 1 auto;", html)


class TestSFHubPhotos(unittest.TestCase):
    """Plain SF hubs get a photo hero, a carousel of upcoming events with pictures, and listing thumbnails."""

    def _events(self):
        events = [e for e in _make_sample_events() if not e.get("film_only")]
        for e in events:
            if e["name"] == "Oakland Free Jazz in the Park":
                e["image"] = "https://example.com/jazz.jpg"
            if e["name"] == "SF AI Founders Hackathon":
                e["image"] = "https://example.com/hack.jpg"
        return events

    def test_plain_hub_has_photo_hero_carousel_and_thumbnails(self):
        html = sf_hubs.render_sf_hub_page("jazz", self._events(), site_url="https://nycfunevents.com")
        self.assertIn('class="hero sf-photo-hero"', html)
        self.assertIn('url("/banner-sf.webp?v=', html)
        self.assertIn('class="fc-wrap fc-list"', html)
        self.assertEqual(html.count('class="fc-card"'), 1)
        self.assertIn('class="card has-img"', html)
        self.assertIn('<img src="https://example.com/jazz.jpg"', html)

    def test_listing_without_picture_has_no_thumbnail(self):
        html = sf_hubs.render_sf_hub_page("today", self._events(), site_url="https://nycfunevents.com")
        self.assertNotIn('class="card has-img"', html)   # today's events have no pictures
        self.assertNotIn('class="fc-wrap', html)          # nothing to feature: no empty carousel
        self.assertIn('class="hero sf-photo-hero"', html)

    def test_free_hub_carousel_drops_the_redundant_free_tag(self):
        html = sf_hubs.render_sf_hub_page("free", self._events(), site_url="https://nycfunevents.com")
        self.assertIn('class="fc-card"', html)
        self.assertNotIn('class="fc-tag">Free', html)
        east = sf_hubs.render_sf_hub_page("east-bay", self._events(), site_url="https://nycfunevents.com")
        self.assertIn('class="fc-tag">Free', east)

    def test_tech_hub_gets_a_carousel(self):
        html = sf_hubs.render_sf_hub_page("tech", self._events(), site_url="https://nycfunevents.com")
        self.assertIn('class="fc-wrap fc-tech"', html)
        self.assertIn("https://example.com/hack.jpg", html)

    def test_photo_picks_spread_over_days_and_venues_and_merge_repeats(self):
        today = datetime.now(cities.PACIFIC).date()
        base = datetime.now(cities.PACIFIC).replace(hour=19, minute=0, second=0, microsecond=0)
        evs = []
        for day in range(3):
            for i in range(5):
                evs.append({"name": f"Show {day}-{i}", "venue": f"Room {i}", "image": f"https://x/{day}{i}.jpg",
                            "url": "https://x", "_time": base + timedelta(days=day)})
        evs.append({"name": "Show 0-0", "venue": "Room 0", "image": "https://x/r.jpg", "url": "https://x",
                    "_time": base + timedelta(days=4)})
        evs.append({"name": "No Picture", "venue": "Room 9", "url": "https://x", "_time": base})
        picks = sf_hubs._sf_photo_picks(evs, today, per_day=3, per_venue=2)
        by_day = {}
        for c in picks:
            by_day[c["t"].date()] = by_day.get(c["t"].date(), 0) + 1
        self.assertTrue(all(n <= 3 for n in by_day.values()))
        self.assertNotIn("No Picture", [c["title"] for c in picks])
        self.assertEqual(next(c for c in picks if c["title"] == "Show 0-0")["more"], 1)
        venues = [c["venue"] for c in picks]
        self.assertTrue(all(venues.count(v) <= 2 for v in venues))
