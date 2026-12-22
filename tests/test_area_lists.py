"""Every event's list of neighbourhoods (border-aware), and pages for the city's other neighbourhoods."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import export_api  # noqa: E402
import neighborhood_pages as N  # noqa: E402
import nyc_geo  # noqa: E402
import seo  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

SITE = "https://nycfunevents.com/"
WASHINGTON_AVE = (40.6760, -73.9633)   # the Prospect Heights / Crown Heights line


class CityAreas(unittest.TestCase):
    def test_areas_at(self):
        self.assertEqual(nyc_geo.areas_at(40.6781, -73.9573), ["Crown Heights"])
        self.assertEqual(nyc_geo.areas_at(*WASHINGTON_AVE), ["Prospect Heights", "Crown Heights"])
        self.assertEqual(nyc_geo.areas_at(40.744, -74.032), [])   # Hoboken
        self.assertEqual(nyc_geo.areas_at(None, None), [])
        self.assertEqual(nyc_geo.neighborhood_boroughs()["Bedford-Stuyvesant"], "brooklyn")


class AreasOf(unittest.TestCase):
    def test_border_street_is_in_both_drawn_neighbourhoods(self):
        e = {"venue": "Washington Ave Bar"}
        self.assertEqual(sorted(N.areas_of(e, geo={"lat": WASHINGTON_AVE[0], "lng": WASHINGTON_AVE[1]})),
                         ["crown-heights", "prospect-heights"])

    def test_city_areas_outside_the_drawn_four(self):
        e = {"venue": "Somewhere in Bed-Stuy"}
        self.assertEqual(N.areas_of(e, geo={"lat": 40.6870, "lng": -73.9400}), ["bedford-stuyvesant"])
        self.assertEqual(N.area_info("bedford-stuyvesant")["borough"], "brooklyn")

    def test_drawn_outline_replaces_the_city_area_of_that_name(self):
        e = {"venue": "Kings Theatre", "neighborhood": "Crown Heights"}
        slugs = N.areas_of(e, geo={"lat": 40.6460, "lng": -73.9574})
        self.assertNotIn("crown-heights", slugs)
        self.assertTrue(slugs)

    def test_unpinned_uses_the_tag(self):
        self.assertEqual(N.areas_of({"venue": "Some Basement Nobody Pinned", "neighborhood": "Astoria"}), ["astoria"])
        self.assertEqual(N.areas_of({"venue": "x", "neighborhood": "Bushwick"}), [])

    def test_withheld_address_goes_on_the_named_neighbourhood(self):
        for venue, address, slug in (
                ("Bushwick (Brooklyn, NY)", "Bushwick, Brooklyn, NY", "bushwick"),
                ("Bushwick, NYC (address on ticket)", "Bushwick, Brooklyn, NY", "bushwick"),
                ("Williamsburg (RSVP for address)", "", "williamsburg"),
                ("TBA - Secret Bushwick Location", "", "bushwick"),
                ("Private Residence in Dumbo, Brooklyn", "", "downtown-brooklyn-dumbo-boerum-hill"),
                ("Dyker Heights, Brooklyn, New York", "New York, New York, New York, NY", "dyker-heights"),
                ("Tribeca, New York", "Tribeca, New York, NY, USA", "tribeca-civic-center"),
                ("Astoria (RSVP for address)", "", "astoria")):
            self.assertEqual(N.areas_of({"venue": venue, "address": address}), [slug], venue)

    def test_made_up_pin_of_an_area_only_venue_is_still_ignored(self):
        e = {"venue": "Long Island City (Queens)", "address": "Long Island City, Queens, NY",
             "lat": 40.75315, "lng": -73.92279}   # a feed's arbitrary point, in Astoria
        self.assertEqual(N.areas_of(e), ["long-island-city-hunters-point"])

    def test_vague_or_elsewhere_stays_off_the_pages(self):
        for venue, address in (
                ("Brooklyn (RSVP for address)", ""), ("TBA - Secret Warehouse", ""), ("TBA", "Brooklyn, NY"),
                ("Secret Restaurant Location in Lower Manhattan/Midtown", ""),
                ("Upper East Side", "New York, NY"),          # three pages share the name
                ("Chelsea", "Chelsea, MA 02150"), ("Chinatown", "Brooklyn, NY"),
                ("Some Bushwick Bar Nobody Pinned", "")):
            self.assertEqual(N.areas_of({"venue": venue, "address": address}), [], venue)


def _sample():
    ev = lambda name, day, lat, lng, venue: (name, _day_at(day, 20), {"venue": venue, "lat": lat, "lng": lng, "category": "music"})
    return _dated({"Feed": [ev(f"Stuy Show {i}", i % 6 + 1, 40.6870 + i * 0.0005, -73.9400, f"Bed-Stuy Room {i}") for i in range(8)]
                   + [ev("Border Gig", 2, WASHINGTON_AVE[0], WASHINGTON_AVE[1], "Washington Ave Bar"),
                      ev("Hoboken Show", 3, 40.744, -74.032, "Hoboken Bar")]})


class Pages(unittest.TestCase):
    def test_index(self):
        hoods = N.neighborhood_index(_sample())
        self.assertEqual(len(hoods["bedford-stuyvesant"]["events"]), 8)
        self.assertEqual([e["name"] for e in hoods["crown-heights"]["events"]], ["Border Gig"])
        self.assertEqual([e["name"] for e in hoods["prospect-heights"]["events"]], ["Border Gig"])
        self.assertEqual(hoods["crown-heights"]["near"], {"prospect-heights": 1})
        self.assertFalse(any("hoboken" in s for s in hoods))

    def test_written_pages(self):
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 8, 1, SITE)
            page = open(os.path.join(d, "neighborhoods", "bedford-stuyvesant", "index.html")).read()
            self.assertIn('<span class="name">Bedford-Stuyvesant</span>', page)
            self.assertIn('href="../../#city=brooklyn"', page)
            self.assertIn('href="../crown-heights/"', page)
            ch = open(os.path.join(d, "neighborhoods", "crown-heights", "index.html")).read()
            self.assertIn("Border Gig", ch)
            directory = open(os.path.join(d, "neighborhoods", "index.html")).read()
            self.assertIn('href="bedford-stuyvesant/"', directory)
            self.assertIn("https://nycfunevents.com/neighborhoods/bedford-stuyvesant/", open(os.path.join(d, "sitemap-places.xml")).read())
            self.assertIn('neighborhoods/">Neighborhoods</a>', open(os.path.join(d, "venues", "index.html")).read())

    def test_api_lists_every_area(self):
        rec = export_api.event_record({"name": "Border Gig", "date": "2030-01-02T01:00:00+00:00", "url": "https://x.example/",
                                       "venue": "Bar", "lat": WASHINGTON_AVE[0], "lng": WASHINGTON_AVE[1]}, "nyc")
        self.assertEqual(sorted(rec["neighborhoods"]), ["Crown Heights", "Prospect Heights & Prospect Park"])


if __name__ == "__main__":
    unittest.main()
