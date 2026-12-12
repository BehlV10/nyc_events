"""Regression tests for three listing bugs found on Dec 9, 2026:

1. Health/medical/injury "screening(s)" (e.g. "Free Balance & Fall-Risk Screenings in Morris Park",
   "Red Flag and Injury Prevention Screening") were categorized as film.
2. Recurring Tribe Events series whose multi-day duration leaked onto every occurrence (e.g.
   events.bxtimes.com Dec 9->13 & Dec 10->14; peoplesforum.org Dec 15->Feb 1 & Dec 22->Feb 8)
   rendered bogus "thru ..." badges and expanded onto wrong days.
3. Flatiron NoMad Partnership listings without a colon prefix ("New Year's Eve at The Maze",
   "A Midnight Affair | New Year's Eve at ZOI Mediterranean NoMad") and already-cached
   Flatiron NoMad Partnership entries in events.json stayed under the BID name instead of the
   real venue.
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scrapers  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402


class HealthScreeningNotFilmTest(unittest.TestCase):
    def test_balance_and_fall_risk_screening_not_film(self):
        title = "Free Balance & Fall-Risk Screenings in Morris Park"
        desc = "Holsman Physical Therapy is offering free 20-minute balance and fall-risk screenings. The screening uses the NO FALL PROTOCOL."
        self.assertNotEqual(scrapers.guess_category(f"{title} {desc}"), "film")
        self.assertTrue(scrapers.film_only_by_health_screening(title, desc))

    def test_injury_prevention_screening_not_film(self):
        title = "Red Flag and Injury Prevention Screening"
        self.assertNotEqual(scrapers.guess_category(title), "film")
        self.assertTrue(scrapers.film_only_by_health_screening(title))

    def test_real_film_screening_stays_film(self):
        self.assertEqual(scrapers.guess_category("35mm Film Screening: Stalker"), "film")
        self.assertEqual(scrapers.guess_category("Documentary Screening on Mental Health"), "film")
        self.assertFalse(scrapers.film_only_by_health_screening("Documentary Screening on Mental Health"))

    def test_cached_film_health_screening_reclassified_in_group_by_date(self):
        day = datetime.now(EASTERN).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        feeds = [{
            "venue": "Bronx Times",
            "url": "https://events.bxtimes.com/events/",
            "events": [{
                "name": "Free Balance & Fall-Risk Screenings in Morris Park",
                "date": day.isoformat(),
                "url": "https://events.bxtimes.com/event/free-balance-fall-risk-screenings-in-morris-park/",
                "venue": "Holsman Physical Therapy",
                "category": "film",
                "description": "Free 20-minute balance and fall-risk screenings at its Morris Park clinic.",
            }],
        }]
        buckets, _, _ = template.group_by_date(feeds)
        ev = buckets[0][1][0]
        self.assertNotEqual(ev["category"], "film")


class OverlappingShiftedEndsTest(unittest.TestCase):
    def test_strips_overlapping_shifted_ends(self):
        d1 = datetime.now(EASTERN).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        d2 = d1 + timedelta(days=1)
        evs = [
            {"name": "Free Balance & Fall-Risk Screenings", "venue": "Holsman PT",
             "date": d1.isoformat(), "end": (d1 + timedelta(days=4, hours=6)).isoformat()},
            {"name": "Free Balance & Fall-Risk Screenings", "venue": "Holsman PT",
             "date": d2.isoformat(), "end": (d2 + timedelta(days=4, hours=6)).isoformat()},
        ]
        scrapers.drop_overlapping_shifted_ends(evs, tz=EASTERN)
        self.assertNotIn("end", evs[0])
        self.assertNotIn("end", evs[1])

    def test_keeps_non_overlapping_weekend_runs(self):
        d1 = datetime.now(EASTERN).replace(hour=11, minute=0, second=0, microsecond=0) + timedelta(days=2)
        d2 = d1 + timedelta(days=7)
        evs = [
            {"name": "Holiday Market", "venue": "Normal New York",
             "date": d1.isoformat(), "end": (d1 + timedelta(days=2, hours=8)).isoformat()},
            {"name": "Holiday Market", "venue": "Normal New York",
             "date": d2.isoformat(), "end": (d2 + timedelta(days=2, hours=8)).isoformat()},
        ]
        scrapers.drop_overlapping_shifted_ends(evs, tz=EASTERN)
        self.assertIn("end", evs[0])
        self.assertIn("end", evs[1])

    def test_group_by_date_drops_bogus_thru_badge(self):
        d1 = datetime.now(EASTERN).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        d2 = d1 + timedelta(days=1)
        feeds = [{
            "venue": "Bronx Times",
            "url": "https://events.bxtimes.com/events/",
            "events": [
                {"name": "Free Balance & Fall-Risk Screenings in Morris Park", "venue": "Holsman Physical Therapy",
                 "date": d1.isoformat(), "end": (d1 + timedelta(days=4, hours=6)).isoformat(),
                 "url": "https://events.bxtimes.com/event/free-balance-fall-risk-screenings-in-morris-park/",
                 "category": "film"},
                {"name": "Free Balance & Fall-Risk Screenings in Morris Park", "venue": "Holsman Physical Therapy",
                 "date": d2.isoformat(), "end": (d2 + timedelta(days=4, hours=6)).isoformat(),
                 "url": "https://events.bxtimes.com/event/free-balance-fall-risk-screenings-in-morris-park/",
                 "category": "film"},
            ],
        }]
        buckets, _, _ = template.group_by_date(feeds)
        self.assertEqual(len(buckets), 2)
        for _, day_evs in buckets:
            self.assertNotIn("thru", template.format_when(day_evs[0]))


class FlatironVenueExtractionTest(unittest.TestCase):
    def test_at_venue_extraction(self):
        self.assertEqual(
            scrapers._venue_from_title_or_at("New Year’s Eve at The Maze: An Alcohol-Free Celebration"),
            ("The Maze", "New Year’s Eve at The Maze: An Alcohol-Free Celebration"),
        )
        self.assertEqual(
            scrapers._venue_from_title_or_at("A Midnight Affair | New Year’s Eve at ZOI Mediterranean NoMad"),
            ("ZOI Mediterranean NoMad", "A Midnight Affair | New Year’s Eve at ZOI Mediterranean NoMad"),
        )
        self.assertEqual(
            scrapers._venue_from_title_or_at("The Jazz Gallery: Hannah Marks"),
            ("The Jazz Gallery", "Hannah Marks"),
        )

    def test_cached_flatiron_partnership_fixed_in_group_by_date(self):
        day = datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=2)
        feeds = [{
            "venue": "Flatiron NoMad Partnership Events",
            "url": "https://flatironnomad.nyc/wp-json/tribe/events/v1/events?per_page=50",
            "events": [{
                "name": "The Jazz Gallery: Hannah Marks",
                "venue": "Flatiron NoMad Partnership",
                "date": day.isoformat(),
                "url": "https://flatironnomad.nyc/event/the-jazz-gallery-hannah-marks-61096/",
                "category": "music",
            }],
        }]
        buckets, _, _ = template.group_by_date(feeds)
        ev = buckets[0][1][0]
        self.assertEqual(ev["venue"], "The Jazz Gallery")
        self.assertEqual(ev["name"], "Hannah Marks")


if __name__ == "__main__":
    unittest.main()
