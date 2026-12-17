"""Javits conventions read from each show's own site (the Javits calendar refuses scripts)."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


class ParseConventionText(unittest.TestCase):
    def test_next_edition_skips_a_past_one(self):
        text = "NYCC 2026 October 08 - 11, 2026 Thank you! See you October 07 - 10, 2027"
        first, last, _ = S.parse_convention_text(text, today=date(2026, 12, 4))
        self.assertEqual((first, last), (date(2027, 10, 7), date(2027, 10, 10)))

    def test_abbreviated_month_and_hours(self):
        text = "ANIME NYC AUG. 26-29, 2027 Thursday 2pm - 8pm Friday-Saturday 10am - 7pm Sunday: 10am - 6pm"
        first, last, hours = S.parse_convention_text(text, today=date(2026, 12, 4))
        self.assertEqual((first, last), (date(2027, 8, 26), date(2027, 8, 29)))
        self.assertEqual(hours[3], (14 * 60, 20 * 60))
        self.assertEqual(hours[5], (10 * 60, 19 * 60))
        self.assertEqual(hours[6], (10 * 60, 18 * 60))

    def test_range_across_months(self):
        first, last, _ = S.parse_convention_text("March 30 - April 2, 2027", today=date(2026, 12, 4))
        self.assertEqual((first, last), (date(2027, 3, 30), date(2027, 4, 2)))

    def test_run_across_new_year_takes_the_year_as_the_last_days(self):
        first, last, _ = S.parse_convention_text("December 29 - January 1, 2027", today=date(2026, 12, 20))
        self.assertEqual((first, last), (date(2026, 12, 29), date(2027, 1, 1)))

    def test_no_dates(self):
        self.assertIsNone(S.parse_convention_text("Tickets on sale soon", today=date(2026, 12, 4)))


class ConventionOnEachDay(unittest.TestCase):
    def test_one_listing_spans_the_run(self):
        first = datetime.now(S.EASTERN).date() + timedelta(days=5)
        last = first + timedelta(days=3)
        text = f"{first.strftime('%B')} {first.day} - {last.strftime('%B')} {last.day}, {last.year}"

        class Soup:
            def get_text(self, _sep=" "):
                return text

        with mock.patch.object(S, "fetch_soup", return_value=Soup()):
            evs = S.scrape_convention_site("https://animenyc.com/faq/", S.UA_CHROME)
        self.assertEqual(len(evs), 1)
        buckets, _tba, _on = T.group_by_date([{"venue": "Anime NYC", "url": "https://animenyc.com/faq/", "events": evs}])
        days = sorted(d for d, cards in buckets if any(c["name"] == "Anime NYC" for c in cards))
        self.assertEqual(days, [first + timedelta(days=i) for i in range(4)])
        city = T._event_city("Javits Center", "Anime NYC", event=evs[0])
        self.assertEqual(city, "manhattan")


if __name__ == "__main__":
    unittest.main()
