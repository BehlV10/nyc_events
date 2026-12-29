"""Brooklyn listings whose "venue" is only a feed's name ("The Skint NYC", "BlkTivity NYC") were put in
Manhattan by the generic "nyc" needle; a specific place in the title now decides. A curated pin also
no longer overrides an event whose own ZIP is in another borough (Alamo Drafthouse Lower Manhattan)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import template as T  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402


def _city(venue, source, name, **kw):
    e = {"venue": venue, "_source_venue": source, "name": name, **kw}
    return T._event_city(venue, source, geo=resolve_event_geo(e), event=e)


class FeedNameIsNotAPlace(unittest.TestCase):
    def test_title_place_beats_a_feed_name(self):
        for venue, source, name in (
            ("28 through Dec. 6! For nine days, the neighborhood turns int", "NYC for FREE (Pop-ups & Experiences)",
             "Shop Small Greenpoint Fall Crawl"),
            ("BlkTivity NYC -  for the Culture", "Meetup group: tivity", "Pickelball (Brooklyn)"),
            ("CourseHorse NYC Classes (pottery, cocktails, crafts)", "CourseHorse NYC Classes", "One Day Wheel Throwing (Williamsburg)"),
            ("The Skint NYC (Ongoing)", "The Skint NYC (Ongoing)", "Roebling Rink at Brooklyn Bridge Park"),
        ):
            self.assertEqual(_city(venue, source, name), "brooklyn", name)

    def test_real_manhattan_locations_stay(self):
        self.assertEqual(_city("121 University Pl (New York, NY)", "Perreo", "Latin Dance Party in Brooklyn"), "manhattan")
        self.assertEqual(_city("Comedy Cellar", "Comedy Cellar", "Brooklyn's Best Comics"), "manhattan")
        self.assertEqual(_city("Studio (Manhattan)", "Meetup", "Williamsburg Alumni Night"), "manhattan")
        self.assertEqual(_city("The Skint NYC (Ongoing)", "The Skint NYC (Ongoing)", "Union Square Holiday Market"), "manhattan")

    def test_venue_names_in_a_title_do_not_count(self):
        # "Sip & Play" is a Park Slope café and "the keep" a Bushwick bar; neither is a place in these titles.
        self.assertEqual(_city("Posh NYC", "Posh NYC", "Sip & Play Friday's"), "citywide")
        self.assertEqual(_city("NYC Pop-up / Experience", "NYC for FREE", "The Keepsake Café"), "manhattan")

    def test_skint_is_not_a_manhattan_needle(self):
        self.assertNotIn("the skint", dict(T.CITY_RULES)["manhattan"])


    def test_bare_new_york_ny_placeholder_does_not_beat_the_title(self):
        self.assertEqual(_city("New York, N.Y.", "AllEvents NYC (All)", "Christmas lighting 📍 DUMBO Archway + Plaza, Brooklyn.",
                               address="New York, NY"), "brooklyn")
        self.assertEqual(_city("Bar 13 (New York, NY)", "AllEvents", "Williamsburg Night", address="35 E 13th St, New York, NY"),
                         "manhattan")


    def test_nothing_but_the_feed_name_is_location_tba(self):
        # "NYC" in the feed's name put a Williamsburg cover show and Bronx parties in Manhattan (2026-12-21)
        for venue, source, name in (("The Skint NYC (Ongoing)", "The Skint NYC (Ongoing)", "Free Jazz at Smalls"),
                                    ("The Example", "Posh NYC", "Ho Ho Hoes"), ("TBA", "Resident Advisor NYC", "Warehouse party"),
                                    ("New York City", "The Skint NYC", "Cookie swap")):
            self.assertEqual(_city(venue, source, name), "citywide", venue)
        self.assertEqual(_city("The Bush", "Posh NYC", "Ho Ho Hoes"), "brooklyn")  # its address is checked now
        self.assertEqual(_city("Rockbar NYC", "DoNYC Citywide", "Drag"), "manhattan")
        self.assertEqual(_city("ClampArt", "Artwrld (NYC gallery openings)", "Opening", neighborhood="Chelsea"), "manhattan")


class CuratedPinRespectsZip(unittest.TestCase):
    def test_alamo_lower_manhattan_uses_its_own_coordinates(self):
        e = {"venue": "Alamo Drafthouse (Lower Manhattan)", "address": "28 Liberty Street, Suite SC301, New York, NY 10005",
             "lat": 40.707858, "lng": -74.008983}
        geo = resolve_event_geo(e)
        self.assertAlmostEqual(geo["lat"], 40.70786, places=4)
        self.assertNotIn("Brooklyn", geo["neighborhood"])
        self.assertEqual(T._event_city(e["venue"], "", geo=geo, event=e), "manhattan")

    def test_alamo_brooklyn_keeps_the_pin(self):
        geo = resolve_event_geo({"venue": "Alamo Drafthouse (Downtown Brooklyn)", "address": "445 Albee Square West, Brooklyn, NY 11201"})
        self.assertEqual(geo["neighborhood"], "Downtown Brooklyn")


if __name__ == "__main__":
    unittest.main()
