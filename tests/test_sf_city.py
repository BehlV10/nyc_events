"""Unit tests for SF Bay Area multi-city config, scrapers, and /sanfrancisco/ rendering."""

import os
import unittest
from datetime import datetime, timedelta, timezone

import cities
import template


class TestSFCityConfig(unittest.TestCase):
    def test_region_inference(self):
        self.assertEqual(cities.sf_infer_city("The Fillmore", "", event={"address": "1805 Geary Blvd, San Francisco, CA 94115"}), "sf")
        self.assertEqual(cities.sf_infer_city("Fox Theater Oakland", "", event={"address": "1807 Telegraph Ave, Oakland, CA 94612"}), "east_bay")
        self.assertEqual(cities.sf_infer_city("SAP Center", "", event={"address": "525 W Santa Clara St, San Jose, CA 95113"}), "south_bay")
        self.assertEqual(cities.sf_infer_city("Frost Amphitheater", "", event={"address": "Stanford, CA 94305"}), "peninsula")
        self.assertEqual(cities.sf_infer_city("Sweetwater Music Hall", "", event={"address": "Mill Valley, CA 94941"}), "north_bay")
        self.assertEqual(cities.sf_infer_city("Madison Square Garden", "", event={"address": "New York, NY"}), "other")

    def test_outside_area(self):
        self.assertFalse(cities.sf_outside_area(37.7749, -122.4194))  # SF
        self.assertFalse(cities.sf_outside_area(37.8044, -122.2712))  # Oakland
        self.assertFalse(cities.sf_outside_area(37.3382, -121.8863))  # San Jose
        self.assertTrue(cities.sf_outside_area(40.7128, -74.0060))    # NYC
        self.assertTrue(cities.sf_outside_area(34.0522, -118.2437))   # LA

    def test_subarea_resolution(self):
        label, slug = cities.sf_resolve_subarea("sf", {"venue": "The Chapel", "address": "777 Valencia St, San Francisco"})
        self.assertEqual(slug, "sf_mission_castro")
        label2, slug2 = cities.sf_resolve_subarea("east_bay", {"venue": "Fox Theater", "address": "Oakland, CA"})
        self.assertEqual(slug2, "eb_oakland")

    def test_bayside_coords_split_peninsula_from_east_bay(self):
        cases = {
            (37.563, -122.322): "peninsula",   # San Mateo
            (37.558, -122.271): "peninsula",   # Foster City
            (37.485, -122.236): "peninsula",   # Redwood City
            (37.386, -122.084): "peninsula",   # Mountain View
            (37.427, -122.081): "peninsula",   # Shoreline Amphitheatre
            (37.669, -122.081): "east_bay",    # Hayward
            (37.548, -121.988): "east_bay",    # Fremont
            (37.936, -122.348): "east_bay",    # Richmond
            (37.432, -121.899): "south_bay",   # Milpitas
            (37.369, -122.036): "south_bay",   # Sunnyvale
            (37.859, -122.485): "north_bay",   # Sausalito
        }
        for (lat, lng), want in cases.items():
            with self.subTest(lat=lat, lng=lng):
                self.assertEqual(cities._sf_region_from_coords(lat, lng), want)

    def test_mission_street_and_zip_subareas(self):
        sub = lambda v, a: cities.sf_resolve_subarea("sf", {"venue": v, "address": a})[1]
        self.assertEqual(sub("Yerba Buena Center", "701 Mission St, San Francisco"), "sf_soma_mission_bay")
        self.assertEqual(sub("Contemporary Jewish Museum", "736 Mission St, San Francisco, CA 94103"), "sf_soma_mission_bay")
        self.assertEqual(sub("Corner Bar", "2500 Mission St, San Francisco"), "sf_mission_castro")
        self.assertEqual(sub("Beaux", "2344 Market St, San Francisco, CA 94114"), "sf_mission_castro")
        self.assertEqual(sub("Chase Center", "1 Warriors Way, San Francisco, CA 94158"), "sf_soma_mission_bay")

    def test_short_punctuated_needles_match(self):
        self.assertEqual(cities.sf_infer_city("Bar Name (SF)"), "sf")
        self.assertEqual(cities.sf_infer_city("Tiny Bar", "", event={"address": "123 Some St, SF, CA"}), "sf")

    def test_nyc_placeholder_venues_debranded(self):
        import sf_scrapers
        ev = sf_scrapers._debrand_nyc({"venue": "NYC Meetup (San Francisco)", "url": "https://www.google.com/search?q=Party+Bar+NYC"})
        self.assertEqual(ev["venue"], "Meetup (San Francisco)")
        self.assertNotIn("NYC", ev["url"])
        self.assertEqual(sf_scrapers._debrand_nyc({"venue": "NYC Community Location"})["venue"], "Bay Area Community Location")
        self.assertEqual(sf_scrapers._debrand_nyc({"venue": "NYC Venue"})["venue"], "Bay Area Venue")
        self.assertEqual(sf_scrapers._debrand_nyc({"venue": "NYC Ferry Pier 1"})["venue"], "NYC Ferry Pier 1")

    def test_sf_page_uses_pacific_time_in_js(self):
        page = template.render_page({"venues": []}, city_config=cities.SF_CONFIG)
        if isinstance(page, tuple):
            page = page[0]
        self.assertIn("timeZone: 'America/Los_Angeles'", page)
        self.assertNotIn("America/New_York", page)
        self.assertEqual(template._tz(), template.EASTERN)  # reset after render

    def test_render_sf_page_and_isolation(self):
        soon = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
        payload = {
            "city": "sf",
            "weather": {"temp": 62, "icon": "☀️", "label": "Clear"},
            "venues": [
                {
                    "venue": "Ticketmaster (Bay Area)",
                    "url": "https://www.ticketmaster.com/",
                    "events": [
                        {
                            "name": "SF Indie Show",
                            "date": soon,
                            "url": "https://example.com/sf-show",
                            "venue": "The Independent",
                            "address": "628 Divisadero St, San Francisco, CA 94117",
                            "lat": 37.7755,
                            "lng": -122.4376,
                            "price": "$25",
                            "category": "music",
                        },
                        {
                            "name": "Oakland Jazz Night",
                            "date": soon,
                            "url": "https://example.com/oakland-jazz",
                            "venue": "Yoshi's Oakland",
                            "address": "510 Embarcadero West, Oakland, CA 94607",
                            "lat": 37.7959,
                            "lng": -122.2784,
                            "price": "$30",
                            "category": "music",
                        },
                    ],
                }
            ],
        }
        ctx = {}
        html, deferred = template.render_page(payload, split_deferred=True, context_out=ctx, city_config=cities.SF_CONFIG)
        self.assertIn("SF Bay Area Fun Events", html)
        self.assertIn("SF Indie Show", html)
        self.assertIn("Oakland Jazz Night", html)
        self.assertIn("East Bay", html)
        self.assertIn("San Francisco", html)
        self.assertIn("center: [37.7749, -122.4194]", html)
        self.assertIn("sf_nyc_starred_events", html)
        self.assertIn("All SF Bay Area", html)
        self.assertNotIn('data-city="all">All Boroughs', html)
        self.assertIn("/banner-sf.webp", html)
        # Link previews show the SF card, never NYC's og-image.jpg
        self.assertRegex(html, r'<meta property="og:image" content="https://[^"]+/sf-share\.jpg\?v=\d+">')
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', html)
        self.assertRegex(html, r'<meta name="twitter:image" content="[^"]+/sf-share\.jpg')
        self.assertNotIn("og-image.jpg", html)
        self.assertEqual(ctx["total"], 2)
        # The active city must be cleared after rendering so later NYC renders are unaffected
        self.assertIsNone(template._active_city())


class SfShareImageTest(unittest.TestCase):
    def test_share_image_is_a_committed_1200x630_jpeg(self):
        from PIL import Image
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cities.SF_CONFIG.share_image)
        with Image.open(path) as im:
            self.assertEqual((im.format, im.size), ("JPEG", (1200, 630)))
        self.assertLess(os.path.getsize(path), 600_000)

    def test_hub_meta_tags_use_share_image(self):
        import sf_hubs
        tags = sf_hubs.build_sf_meta_tags("Comedy", "desc", "sanfrancisco/comedy/", site_url="https://example.com")
        self.assertRegex(tags, r'og:image" content="https://example\.com/sf-share\.jpg\?v=\d+"')
        self.assertIn('og:image:width" content="1200"', tags)
        self.assertNotIn("banner-sf", tags)


class SfSeasonalDisplaysTest(unittest.TestCase):
    def test_dickens_fair_is_weekends_only_in_pacific_time(self):
        from datetime import date
        from zoneinfo import ZoneInfo
        import sf_scrapers
        (fair,) = [v for v in sf_scrapers.SF_SEASONAL_DISPLAYS if "Dickens" in v["name"]]
        self.assertIn(fair, sf_scrapers.SF_VENUES)
        kw = dict(fair["kwargs"], start="2000-01-01", end="2100-01-01")
        evs = fair["scraper"](fair["url"], "ua", **kw)
        pac = ZoneInfo("America/Los_Angeles")
        self.assertTrue(evs)
        for e in evs:
            t = datetime.fromisoformat(e["date"]).astimezone(pac)
            self.assertIn(t.weekday(), (5, 6))
            self.assertEqual((t.hour, datetime.fromisoformat(e["end"]).astimezone(pac).hour), (10, 18))
        self.assertLess(date.fromisoformat(fair["kwargs"]["start"]), date.fromisoformat(fair["kwargs"]["end"]))


if __name__ == "__main__":
    unittest.main()
