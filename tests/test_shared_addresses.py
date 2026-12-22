"""Listings that only name their venue take the pin and street address other feeds give for it."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers
import venues_geo


def ev(venue, address=None, lat=None, lng=None, name="x"):
    e = {"name": name, "venue": venue}
    if address:
        e["address"] = address
    if lat:
        e["lat"], e["lng"] = lat, lng
    return e


SOMEWHERE = ("Zebra Dance Hall", "315 Meserole St, Brooklyn, NY 11206", 40.70921, -73.93501)


def learn(*events, feeds=1, known=SOMEWHERE):
    """Runs the pass over `events` (a guide's) next to `feeds` other feeds that know the place."""
    results = [{"venue": f"Feed {i}", "events": [ev(*known)]} for i in range(feeds)]
    scrapers._apply_learned_pins(results + [{"venue": "The Guide", "events": list(events)}])
    return events[0] if len(events) == 1 else events


class VenuePinsTest(unittest.TestCase):
    def test_pacha_is_in_brooklyn(self):
        for name in ("Pacha NYC", "Pacha New York", "Brooklyn Pacha", "Pacha"):
            self.assertIn("140 Stewart Ave", venues_geo.resolve_event_geo({"venue": name})["address"], name)

    def test_places_guides_list_by_name_alone(self):
        for name, street in (("Keybar", "143 Troutman St"), ("KEYBAR", "143 Troutman St"),
                             ("Metropolitan Bar", "559 Lorimer St"), ("Listen Brooklyn", "198 Randolph St"),
                             ("PUBLIC Hotel Artspace", "215 Chrystie St"), ("Harriet's Lounge", "60 Furman St"),
                             ("The Africa Center", "1280 5th Ave"), ("Alke Café", "1838 Adam Clayton Powell Jr Blvd")):
            self.assertIn(street, venues_geo.resolve_event_geo({"venue": name})["address"], name)


class SharedAddressTest(unittest.TestCase):
    def test_name_only_listing_gets_pin_and_address(self):
        e = learn(ev("Zebra Dance Hall"))
        self.assertEqual((e["lat"], e["address"]), (40.70921, SOMEWHERE[1]))

    def test_pinned_listing_gets_the_address_and_keeps_its_pin(self):
        e = learn(ev("Zebra Dance Hall", "New York, NY", 40.7093, -73.9351))
        self.assertEqual((e["lat"], e["address"]), (40.7093, SOMEWHERE[1]))

    def test_another_branch_of_the_same_name_keeps_its_own_place(self):
        known = [{"venue": f"Feed {i}", "events": [ev(*SOMEWHERE)]} for i in range(5)]
        other = ev("Zebra Dance Hall", None, 40.7805, -73.9805)
        scrapers._apply_learned_pins(known + [{"venue": "Guide", "events": [other]}])
        self.assertEqual((other["lat"], other.get("address")), (40.7805, None))

    def test_a_real_address_is_never_replaced(self):
        for own in ("42nd St & 6th Ave, New York, NY 10018", "317 Meserole Street, Brooklyn, NY"):
            self.assertEqual(learn(ev("Zebra Dance Hall", own, 40.7092, -73.9350))["address"], own)

    def test_one_word_names_need_three_feeds(self):
        known = ("Zebrahaus",) + SOMEWHERE[1:]
        self.assertNotIn("lat", learn(ev("Zebrahaus"), feeds=2, known=known))
        self.assertEqual(learn(ev("Zebrahaus"), feeds=3, known=known)["address"], SOMEWHERE[1])

    def test_areas_and_parks_do_not_get_an_address(self):
        area = ("Chinatown", "20 Mott St, New York, NY 10013", 40.7143, -73.9985)
        self.assertNotIn("address", learn(ev("Chinatown"), feeds=4, known=area))
        park = ("Bryant Park", "1065 Avenue of the Americas, Suite 2400, New York, NY 10018", 40.7536, -73.9832)
        self.assertNotIn("address", learn(ev("Bryant Park"), feeds=4, known=park))

    def test_repeated_city_is_trimmed(self):
        known = ("Zebra Dance Hall", SOMEWHERE[1] + ", USA, New York, NY, New York, NY") + SOMEWHERE[2:]
        self.assertEqual(learn(ev("Zebra Dance Hall"), known=known)["address"], SOMEWHERE[1])


class VenueInTitleTest(unittest.TestCase):
    def test_a_listing_without_a_venue_is_placed_from_its_title(self):
        for title in ("Holiday Party at Zebra Dance Hall", "Salsa @ the Zebra Dance Hall with DJ Ana"):
            for venue in ("", "TBA", "The Guide"):
                e = learn(ev(venue, name=title))
                self.assertEqual((e["venue"], e.get("address")), ("Zebra Dance Hall", SOMEWHERE[1]), title)

    def test_the_name_has_to_end_there(self):
        e = learn(ev("TBA", name="Train Show at Zebra Dance Hall's Grand Central Gallery"))
        self.assertEqual(e["venue"], "TBA")

    def test_a_named_venue_wins_over_the_title(self):
        e = learn(ev("Some Other Room", name="Afterparty for the show at Zebra Dance Hall"))
        self.assertEqual((e["venue"], e.get("lat")), ("Some Other Room", None))


class TicketingAddressTest(unittest.TestCase):
    def test_fields_make_one_address(self):
        self.assertEqual(scrapers._ticketing_address("222 W 51st St", "New York", "10019"), "222 W 51st St, New York, NY 10019")
        self.assertEqual(scrapers._ticketing_address("52-19 Flushing Ave", "Queens", None), "52-19 Flushing Ave, Queens, NY")

    def test_no_street_no_address(self):
        for street in (None, "", "Broadway at 50th Street", "Gershwin Theatre"):
            self.assertIsNone(scrapers._ticketing_address(street, "New York", "10019"))


if __name__ == "__main__":
    unittest.main()
