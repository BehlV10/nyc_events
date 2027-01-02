"""Places checked against the city's address points in January 2027, and listings from outside the city."""
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import nyc_geo
import scrapers
import template as T
import venues_geo


def city(venue, name="Show", source="DoNYC Citywide", **kw):
    e = dict(venue=venue, name=name, _source_venue=source, **kw)
    return T._event_city(venue, source, venues_geo.resolve_event_geo(e), e)


class Places(unittest.TestCase):
    def near(self, want_lat, want_lng, venue, km=0.1, **kw):
        g = venues_geo.resolve_event_geo(dict(venue=venue, **kw))
        self.assertIsNotNone(g, venue)
        self.assertLess(venues_geo._km(g["lat"], g["lng"], want_lat, want_lng), km, venue)

    def test_wrong_pins_moved(self):
        self.near(40.87461, -73.89284, "Lehman Center for the Performing Arts", address="250 Bedford Park Blvd W, Bronx, NY 10468")
        # NYC Parks sends the middle of the park for a building in it
        self.near(40.6041, -73.9306, "Salt Marsh Nature Center (Marine Park)", address="3301 Avenue U, Brooklyn", lat=40.59646, lng=-73.91931)
        self.near(40.53087, -74.17778, "Blue Heron Nature Center (Blue Heron Park)", address="222 Poillon Avenue, Staten Island", lat=40.53149, lng=-74.17395)
        # Ticketmaster gives a second Westside Theatre an address on the Upper West Side
        self.near(40.75952, -73.99256, "Westside Theatre Upstairs - NY (New York, NY)", address="252 W 81st St, New York, NY 10024", lat=40.785167, lng=-73.979527)
        # SeatGeek gives the Queens Museum the address MoMA once had in Queens
        self.near(40.7458, -73.8467, "Queens Museum", address="33 Street At Queens Blvd, Queens, NY 11368", lat=40.7445, lng=-73.9317)

    def test_the_matriarch_is_in_hells_kitchen(self):
        # its back door is 511 W 41st St
        self.near(40.75966, -73.99663, "Matriarch", address="511 41st St, Brooklyn", lat=40.65, lng=-74.005)

    def test_boroughs_from_new_pins(self):
        self.assertEqual(city("Damballa", source="Posh NYC"), "brooklyn")
        self.assertEqual(city("New York Irish Center", source="New York Irish Center"), "queens")
        self.assertEqual(city("New York Sign Museum", source="New York Sign Museum"), "brooklyn")

    def test_greenmarkets_keep_their_points(self):
        rows = scrapers.scrape_grownyc_greenmarkets("https://www.grownyc.org/greenmarket", "x")
        scrapers_rows = [{"venue": "GrowNYC Greenmarkets", "events": [dict(e) for e in rows]}]
        self.assertTrue(rows)
        self.assertFalse([e["name"] for r in scrapers_rows for e in r["events"]
                          if e.get("lat") is None or nyc_geo.city_level_only(e.get("address"), e.get("venue"))])

    def test_outside_the_city(self):
        atlantic = "https://ticketmaster.com/alanis-morissette-atlantic-city-new-jersey-01-02-2027/event/02006558C6"
        self.assertEqual(city("Ocean Hall", url=atlantic), "other")
        self.assertEqual(city("Northwell Health at Jones Beach Theater"), "other")
        self.assertEqual(city("Vault Lounge", "First Dance, Newark", "Posh NYC"), "other")
        self.assertEqual(city("Vault Lounge", "First Dance", "Posh NYC"), "citywide")
        self.assertEqual(city("Damballa", "From Newark to Brooklyn", "Posh NYC"), "brooklyn")

    def test_far_away(self):
        for e in (dict(venue="Miami, FL", address="New York, NY"), dict(venue="Rae Loft", address="Rae Loft, 97232, New York, NY"),
                  dict(venue="K11 Musea", address="K11 Musea, 18 Salisbury Rd, Tsim Sha Tsui, Hong Kong")):
            self.assertTrue(nyc_geo.far_away_place(dict(e, name="Show")), e)
        for e in (dict(venue="Brooklyn, NY", address="Brooklyn, NY"), dict(venue="Bar", address="97232, New York")):
            self.assertIsNone(nyc_geo.far_away_place(dict(e, name="Show")), e)

    def test_addresses_not_found_are_asked_again(self):
        cache = {f"{n} main st, queens": None for n in range(1, 60)}
        asked = []
        with mock.patch.object(nyc_geo, "geocode", side_effect=lambda a, session=None: asked.append(a)), mock.patch.object(nyc_geo.time, "sleep"):
            nyc_geo.geocode_missing(list(cache), cache)
        self.assertLess(len(asked), 20)
        due = [a for d in range(nyc_geo.MISS_RETRY_DAYS) for a in nyc_geo._misses_due(cache, cache, date.fromordinal(740000 + d))]
        self.assertEqual(sorted(due), sorted(cache))


if __name__ == "__main__":
    unittest.main()
