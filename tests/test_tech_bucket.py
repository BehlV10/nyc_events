"""Tech & Startups is shown by default, so the listings that made it noisy are filtered:
pay-to-pitch nights, speakers' schools read as tech, members-only classes, and team standups
filed as comedy. (Port of boston_events#295.)"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import template  # noqa: E402


class TechBucket(unittest.TestCase):
    def test_tech_shown_by_default(self):
        self.assertNotIn("Tech & Startups", template.DEFAULT_UNCHECKED_BUCKETS)

    def test_pay_to_pitch_series_are_dropped(self):
        for t in ["Startup Pitch Events NYC: 5 Founders on Stage", "Startup Pitch Night NYC: 5 Founders on Stage",
                  "Startup Pitch & Networking in NYC", "Investor Connect: Pitch & Deal Flow Night in New York"]:
            self.assertTrue(scrapers.is_service_ad(t), t)
        for t in ["Founders & Funders: VC Reverse Pitch", "NYC 1 Million Cups", "Demo Day: Spring Cohort"]:
            self.assertFalse(scrapers.is_service_ad(t), t)

    def test_school_names_are_not_tech(self):
        for t in ["Professor Joe Gauthier, Texas Tech University", "Professor Adrian Figg, Virginia Tech",
                  "Georgia Tech at Columbia", "Caltech Alumni Reception"]:
            self.assertFalse(scrapers.TECH_EVENT_RE.search(t), t)
        for t in ["AgeTech Mixer", "TechCrunch NYC", "Context Engineering Guild of New York City", "NYC Robot Block Party"]:
            self.assertTrue(scrapers.TECH_EVENT_RE.search(t), t)

    def test_members_only_listings_are_dropped(self):
        self.assertTrue(scrapers.is_placeholder_or_closed_event("[member-only] CNC Router: Basic Use & Safety"))
        self.assertTrue(scrapers.is_placeholder_or_closed_event("(Members Only) Laser Cutter Checkout"))
        self.assertFalse(scrapers.is_placeholder_or_closed_event("Members Only Jacket Night"))

    def test_team_standups_are_not_comedy(self):
        for t in ["Weekly Labs Standup", "Weekly Standup - 205 Hudson", "Stand-Up Paddle Yoga"]:
            self.assertNotEqual(scrapers.guess_category(t), "comedy", t)
        for t in ["Brooklyn Stand-Up Showcase", "Weekly Standup Comedy Night", "Standup at the Cellar"]:
            self.assertEqual(scrapers.guess_category(t), "comedy", t)


if __name__ == "__main__":
    unittest.main()
