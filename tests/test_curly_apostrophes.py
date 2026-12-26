"""Feeds write "Don’t Tell Mama", the pin tables "Don't Tell Mama": both are the same venue page."""
import unittest

import venues_geo


class CurlyApostrophes(unittest.TestCase):
    def test_a_curly_apostrophe_finds_the_venue_page(self):
        for venue, page in (("Don’t Tell Mama NYC", "Don't Tell Mama"), ("Pete’s Candy Store", "Pete's Candy Store"), ("Chilo’s Bed Stuy", "Chilo's")):
            self.assertEqual(venues_geo._pin_of({"venue": venue})[0], page)
            self.assertEqual(venues_geo._pin_of({"venue": venue.replace("’", "'")})[0], page)

    def test_the_two_chilos_are_two_venues(self):
        name, pin = venues_geo._pin_of({"venue": "Chilo’s Greenwood", "address": "740 5th Avenue, Brooklyn, NY 11215"})
        self.assertEqual((name, pin[3]), ("Chilo's Greenwood", "740 5th Ave, Brooklyn, NY 11215"))


if __name__ == "__main__":
    unittest.main()
