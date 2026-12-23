"""Pins stand at their own address: the hand-entered table, and points supplied by feeds."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import check_venue_coords as C  # noqa: E402
import nyc_geo  # noqa: E402
import scrapers  # noqa: E402


def answers(*rows):
    """A GeoSearch session answering (house, street, borough, lat, lng) rows."""
    s = MagicMock()
    s.get.return_value.json.return_value = {"features": [
        {"properties": {"housenumber": h, "street": st, "borough": b}, "geometry": {"coordinates": [lng, lat]}}
        for h, st, b, lat, lng in rows]}
    return s


class TablePins(unittest.TestCase):
    def test_pins_are_at_their_address(self):
        """Dec 22, 2026: 53 venues were 150 to 600 m from their own address (Q.E.D. Astoria, Alphaville).
        After adding a venue: python scripts/check_venue_coords.py --refresh"""
        self.assertEqual(C.off_their_address(150), [])
        with open(C.SNAPSHOT, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertGreater(sum(bool(p) for p in saved.values()), 500)
        self.assertEqual({pin[3] for pin in C.curated()} - set(saved), set(), "run scripts/check_venue_coords.py --refresh")


class SameStreet(unittest.TestCase):
    WEST_45 = ("405", "WEST 45 STREET", "Manhattan", 40.760747, -73.991584)
    BROOKLYN_45 = ("405", "45 STREET", "Brooklyn", 40.649213, -74.009335)

    def ask(self, address, *rows):
        hit = nyc_geo.geocode(address, session=answers(*rows))
        return hit and hit[:2]

    def test_east_is_not_west(self):
        self.assertIsNone(self.ask("405 e 45th st, new york", self.WEST_45, self.BROOKLYN_45))
        self.assertEqual(self.ask("405 w 45th st, new york", self.WEST_45), (40.760747, -73.991584))
        self.assertEqual(self.ask("405 45th st, new york", self.WEST_45), (40.760747, -73.991584))

    def test_an_avenue_is_not_a_street(self):
        self.assertIsNone(self.ask("435 6th ave, manhattan", ("435", "EAST 6 STREET", "Manhattan", 40.725912, -73.98458)))

    def test_51st_street_in_brooklyn_is_not_east_51st(self):
        self.assertIsNone(self.ask("43 51st st, brooklyn", ("43", "EAST 51 STREET", "Brooklyn", 40.661197, -73.930155)))

    def test_queens_numbers_are_whole_and_ranges_start_anywhere(self):
        self.assertIsNone(self.ask("7-02 seneca ave, ridgewood", ("7", "SENECA AVENUE", "Brooklyn", 40.710452, -73.921621)))
        self.assertIsNotNone(self.ask("6530 kissena blvd, queens", ("65-30", "KISSENA BOULEVARD", "Queens", 40.73619, -73.81616)))
        self.assertIsNotNone(self.ask("500-510 8th ave, manhattan", ("500", "8 AVENUE", "Manhattan", 40.75303, -73.99242)))


class FeedPoints(unittest.TestCase):
    def place(self, venue, address, lat, lng, *rows):
        e = {"name": "x", "venue": venue, "address": address, "lat": lat, "lng": lng, "date": "2027-01-05T20:00:00-05:00"}
        with tempfile.TemporaryDirectory() as d, patch.object(scrapers, "_SESSION", answers(*rows)):
            scrapers._apply_geocodes([{"venue": "Feed", "events": [e]}], gap=0, cache_path=os.path.join(d, "c.json"))
        return e["lat"], e["lng"]

    STEINWAY = ("32-23", "STEINWAY STREET", "Queens", 40.75842, -73.9191)

    def test_a_point_far_from_its_own_address_is_replaced(self):
        self.assertEqual(self.place("Ritmos 60 (Queens, NY)", "32-23 Steinway Street, Queens, NY 11103", 40.773231, -73.923594, self.STEINWAY),
                         (40.75842, -73.9191))

    def test_a_point_near_its_address_is_kept(self):
        self.assertEqual(self.place("Ritmos 60", "32-23 Steinway Street, Queens, NY 11103", 40.759231, -73.918594, self.STEINWAY),
                         (40.759231, -73.918594))

    def test_a_park_keeps_its_own_point(self):
        self.assertEqual(self.place("Van Cortlandt Park", "80 Van Cortlandt Park South, Bronx, NY 10463", 40.897231, -73.886194,
                                    ("80", "VAN CORTLANDT PARK SOUTH", "Bronx", 40.88467, -73.89067)), (40.897231, -73.886194))

    def test_another_boroughs_street_of_that_name_is_not_used(self):
        self.assertEqual(self.place("Bonus Room", "9-91 Wyckoff Ave, Queens, NY 11385", 40.698231, -73.903594,
                                    ("9", "WYCKOFF AVENUE", "Brooklyn", 40.70706, -73.9232)), (40.698231, -73.903594))
        self.assertEqual(self.place("Qahwah House Williamsburg", "162 Bedford Ave, Long Island City, NY", 40.718581, -73.957181,
                                    ("162", "BEDFORD AVENUE", "Staten Island", 40.5801, -74.10487)), (40.718581, -73.957181))


if __name__ == "__main__":
    unittest.main()
