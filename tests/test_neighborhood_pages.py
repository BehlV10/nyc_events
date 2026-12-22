"""Neighbourhood pages: /neighborhoods/<slug>/ (neighborhood_pages.py)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
import seo  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

SITE = "https://nycfunevents.com/"


class Outlines(unittest.TestCase):
    def test_places_inside(self):
        for name, (lat, lng), slug in (
            ("Brooklyn Museum", (40.6712, -73.9636), "prospect-heights"),
            ("Barclays Center", (40.6826, -73.9754), "prospect-heights"),
            ("Long Meadow", (40.6660, -73.9735), "prospect-heights"),
            ("Central Library", (40.6725, -73.9682), "prospect-heights"),
            ("Brooklyn Children's Museum", (40.6745, -73.9439), "crown-heights"),
            ("Weeksville Heritage Center", (40.6741, -73.9256), "crown-heights"),
            ("Franklin Ave & Eastern Pkwy", (40.6707, -73.9580), "crown-heights"),
            ("Museum of the Moving Image", (40.7563, -73.9239), "astoria"),
            ("Noguchi Museum", (40.7668, -73.9381), "astoria"),
            ("Socrates Sculpture Park", (40.7686, -73.9366), "astoria"),
            ("Bohemian Hall", (40.7726, -73.9156), "astoria"),
            ("Tompkins Square Park", (40.7265, -73.9815), "east-village"),
            ("Webster Hall", (40.7317, -73.9891), "east-village"),
            ("La MaMa, E 4th St", (40.7262, -73.9905), "east-village"),
        ):
            self.assertEqual(N.neighborhood_at(lat, lng), slug, name)

    def test_places_outside(self):
        for name, (lat, lng) in (
            ("Park Slope, 5th Ave", (40.6705, -73.9845)),
            ("Kings Theatre, Flatbush", (40.6460, -73.9574)),
            ("Prospect Lefferts Gardens", (40.6580, -73.9510)),
            ("Bed-Stuy, Fulton St", (40.6810, -73.9420)),
            ("Court Square, LIC", (40.7471, -73.9447)),
            ("Icahn Stadium, Randalls Island", (40.7957, -73.9256)),
            ("Bowery Ballroom, LES", (40.7204, -73.9934)),
            ("Joe's Pub, Lafayette St", (40.7291, -73.9921)),
            ("Stuyvesant Town", (40.7320, -73.9780)),
            ("Williamsburg waterfront", (40.7140, -73.9640)),
        ):
            self.assertIsNone(N.neighborhood_at(lat, lng), name)

    def test_pin_beats_the_feeds_tag(self):
        pinned_elsewhere = {"venue": "Kings Theatre", "neighborhood": "Crown Heights"}
        geo = {"lat": 40.6460, "lng": -73.9574}
        self.assertIsNone(N.neighborhood_of(pinned_elsewhere, geo=geo))

    def test_tag_used_when_there_is_no_pin(self):
        e = {"venue": "Some Basement Nobody Pinned", "neighborhood": "Astoria"}
        self.assertEqual(N.neighborhood_of(e, geo=None), "astoria")
        self.assertIsNone(N.neighborhood_of({"venue": "x", "neighborhood": "Bushwick"}, geo=None))

    def test_area_only_venue_ignores_its_made_up_pin(self):
        junk = {"venue": "Long Island City (Queens)", "address": "Long Island City, Queens, NY",
                "lat": 40.75315, "lng": -73.92279}  # a feed's arbitrary point, which lands in Astoria
        self.assertIsNone(N.neighborhood_of(junk))
        self.assertIsNone(N.neighborhood_of({"venue": "Manhattan (RSVP for address)", "lat": 40.7265, "lng": -73.9815}))
        self.assertEqual(N.neighborhood_of({"venue": "Astoria (RSVP for address)", "lat": 40.7, "lng": -73.9}), "astoria")

    def test_oceana_theater_is_in_brighton_beach(self):
        self.assertIsNone(N.neighborhood_of({"venue": "Oceana Theater", "lat": 40.678177, "lng": -73.94416}))


def _sample():
    return _dated({
        "Webster Feed": [(f"Webster Show {i}", _day_at(i + 1, 20), {"venue": "Webster Hall", "category": "music"})
                         for i in range(3)],
        "Tompkins Feed": [("Tompkins Market", _day_at(2, 11),
                           {"venue": "Tompkins Square Park", "category": "markets", "lat": 40.7265, "lng": -73.9815})],
        "MoMI Feed": [("Screening Talk", _day_at(2, 19), {"venue": "Museum of the Moving Image", "category": "film"})],
        "LES Feed": [("Bowery Show", _day_at(1, 20), {"venue": "Bowery Ballroom", "category": "music"})],
        "Far Feed": [("Next Month", _day_at(20, 20), {"venue": "Webster Hall", "category": "music"})],
    })


class Pages(unittest.TestCase):
    def test_index_keeps_this_week_in_each_neighbourhood(self):
        hoods = N.neighborhood_index(_sample())
        ev = [e["name"] for e in hoods["east-village"]["events"]]
        self.assertEqual(sorted(ev), sorted(["Webster Show 0", "Webster Show 1", "Webster Show 2", "Tompkins Market"]))
        self.assertNotIn("Next Month", ev, "only the next week")
        self.assertEqual([e["name"] for e in hoods["astoria"]["events"]], ["Screening Talk"])
        self.assertFalse(N.is_thin_neighborhood(hoods["east-village"]))
        self.assertTrue(N.is_thin_neighborhood(hoods["astoria"]))
        self.assertEqual(hoods["crown-heights"]["events"], [])

    def test_written_pages_sitemap_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "neighborhoods", "old-hood")
            os.makedirs(stale)
            seo.write_seo_files(d, _sample(), 6, 5, SITE)
            self.assertFalse(os.path.exists(stale), "leftover folders are cleaned up")
            page = open(os.path.join(d, "neighborhoods", "east-village", "index.html")).read()
            self.assertIn('<h1><span class="pre">Things to do in</span><span class="name">East Village</span>'
                          '<span class="post">this week</span></h1>', page)
            self.assertIn("<title>Things to Do in the East Village This Week", page)
            self.assertIn("Webster Show 1", page)
            self.assertNotIn("Bowery Show", page)
            self.assertIn('href="../../venues/webster-hall/"', page, "venue names link their venue pages")
            self.assertIn('href="../../#city=manhattan&amp;sub=les_ev"', page, "links the filtered calendar")
            self.assertIn('href="../astoria/"', page)
            self.assertNotIn("noindex", page)
            self.assertIn("webcal://nycfunevents.com/neighborhoods/east-village/events.ics", page)
            self.assertIn("SUMMARY:Webster Show 2",
                          open(os.path.join(d, "neighborhoods", "east-village", "events.ics")).read())
            thin = open(os.path.join(d, "neighborhoods", "astoria", "index.html")).read()
            self.assertIn('content="noindex, follow"', thin)
            empty = open(os.path.join(d, "neighborhoods", "crown-heights", "index.html")).read()
            self.assertIn("Nothing listed here in the next week yet", empty)
            sm = open(os.path.join(d, "sitemap-places.xml")).read()
            self.assertIn("https://nycfunevents.com/neighborhoods/", sm)
            self.assertIn("https://nycfunevents.com/neighborhoods/east-village/", sm)
            self.assertNotIn("neighborhoods/astoria/", sm)
            directory = open(os.path.join(d, "neighborhoods", "index.html")).read()
            for slug in N.NEIGHBORHOODS:
                self.assertIn(f'href="{slug}/"', directory)
            self.assertIn('href="neighborhoods/"', seo.build_seo_directory_html())

    def test_last_day_runs_to_midnight(self):
        from datetime import datetime, timedelta
        from scrapers import EASTERN
        late = (datetime.now(EASTERN) + timedelta(days=N.NEIGHBORHOOD_DAYS)).replace(hour=23, minute=0, second=0, microsecond=0)
        dated = [(late.date(), [{"name": "Late Show", "_time": late, "venue": "Webster Hall", "category": "music",
                                 "url": "https://x.example/"}])]
        self.assertEqual([e["name"] for e in N.neighborhood_index(dated)["east-village"]["events"]], ["Late Show"])
        too_late = late + timedelta(hours=2)
        dated = [(too_late.date(), [dict(dated[0][1][0], _time=too_late, name="Next Week")])]
        self.assertEqual(N.neighborhood_index(dated)["east-village"]["events"], [])

    def test_dance_classes_are_listed_services_are_not(self):
        dated = _dated({"Studio": [("Swing Level I", _day_at(1, 19), {"venue": "Webster Hall", "category": "dance class"}),
                                   ("Haircuts", _day_at(1, 12), {"venue": "Webster Hall", "category": "services"})]})
        self.assertEqual([e["name"] for e in N.neighborhood_index(dated)["east-village"]["events"]], ["Swing Level I"])

    def test_repeating_listing_is_one_card(self):
        dated = _dated({"Gallery": [("Winter Show", _day_at(i + 1, 12), {"venue": "Webster Hall", "category": "art"})
                                    for i in range(5)]})
        hood = N.neighborhood_index(dated)["east-village"]
        shown = N.page_events(hood)
        self.assertEqual(len(shown), 1)
        self.assertIn("Also", shown[0]["_also"])

    def test_short_links_redirect_to_each_page(self):
        rules = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_redirects")).read()
        for slug in N.NEIGHBORHOODS:
            self.assertIn(f"/{slug} /neighborhoods/{slug}/ 301", rules)
            self.assertIn(f"/{slug}/ /neighborhoods/{slug}/ 301", rules)
            self.assertNotIn(slug, seo.HUBS, "a short link must not shadow a guide")

    def test_pages_are_gitignored(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".gitignore")) as f:
            self.assertIn("/neighborhoods/", f.read())


if __name__ == "__main__":
    unittest.main()
