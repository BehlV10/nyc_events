"""The Mon–Thu and Fri–Sun editions of the weekly NYC post (the two newsletters)."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "scripts"))
import generate_reddit_week as W  # noqa: E402


class EditionDates(unittest.TestCase):
    def test_weekday_edition_is_this_weeks_until_thursday(self):
        self.assertEqual(W._edition_start("weekday", today=date(2026, 11, 23)), date(2026, 11, 23))  # Mon
        self.assertEqual(W._edition_start("weekday", today=date(2026, 11, 26)), date(2026, 11, 23))  # Thu
        self.assertEqual(W._edition_start("weekday", today=date(2026, 11, 27)), date(2026, 11, 30))  # Fri
        self.assertEqual(W._edition_start("weekday", today=date(2026, 11, 29)), date(2026, 11, 30))  # Sun
        self.assertEqual(W._edition_start("weekday", "2026-12-02"), date(2026, 11, 30))

    def test_weekend_edition_is_the_coming_friday(self):
        self.assertEqual(W._edition_start("weekend", today=date(2026, 11, 23)), date(2026, 11, 27))
        self.assertEqual(W._edition_start("weekend", today=date(2026, 11, 28)), date(2026, 11, 27))  # Sat
        self.assertEqual(W._edition_start("weekend", "2026-11-27"), date(2026, 11, 27))

    def test_every_borough_has_a_heading_and_a_cap(self):
        self.assertEqual(set(W.BOROUGH_HEADINGS), set(W.BOROUGHS))
        self.assertEqual(set(W.BOROUGH_CAPS), set(W.BOROUGHS))
        self.assertEqual((W.EDITION_DAYS["weekday"], W.EDITION_DAYS["weekend"]), (4, 3))


class NotWorthAPick(unittest.TestCase):
    def test_club_listings_without_performers(self):
        for name in ("New York Comedy Club Presents", "Comedy Cellar Showcase", "Stand Up Comedy In The Heart Of NYC",
                     "Free Comedy Show Tickets! Greenwich Village Comedy", "The Stand Presents"):
            self.assertTrue(W.GENERIC_SHOW_RE.search(W._clean_title(name)) and not W.NAMED_ACTS_RE.search(name), name)
        for name in ("The Stand Presents: Tristan Bowling, Oscar Aydin", "Highly Suspicious w/ Aaron Putnam",
                     "Jeff Dye Live", "Adult Spelling Bee!"):
            self.assertFalse(W.GENERIC_SHOW_RE.search(W._clean_title(name)) and not W.NAMED_ACTS_RE.search(name), name)

    def test_sales_tours_and_suburbs(self):
        for name in ("BLACK FRIDAY SALE AT THE SHOP", "Classic Tour at Yankee Stadium", "Early Check In",
                     "Open Mic (Free w/ $5 Bar Purchase!)", "Barclays Center Tours - Nets v. Thunder"):
            self.assertTrue(W.NOT_AN_OUTING_RE.search(name), name)
        self.assertTrue(W.OUTSIDE_NYC_RE.search("Long Island Speed Dating | New Hyde Park"))
        self.assertFalse(W.OUTSIDE_NYC_RE.search("LCD Soundsystem Brooklyn Steel"))
        self.assertEqual(W._clean_title("Human - Brooklyn"), "Human")


if __name__ == "__main__":
    unittest.main()
