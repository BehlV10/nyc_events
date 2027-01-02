"""Places, hours and categories of sources added on Jan 1, 2027."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrapers as S  # noqa: E402
import template  # noqa: E402

SOON = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()


def source(part):
    return next(v for v in S._ALL_VENUES if part in v["name"])


def listed(**event):
    dated, _, _ = template.group_by_date([{"venue": "Feed", "url": "https://x.org/", "events": [
        {"date": SOON, "url": "https://x.org/e/1", "venue": "Hall", **event}]}])
    return [e for _, events in dated for e in events]


class NewSourceDetails(unittest.TestCase):
    def test_mario_is_a_game_whatever_the_source_says(self):
        for name in ("Mario Kart World Teen Prix", "Mario Kart Paint & Munch", "Weekly Mario Kart Tournament"):
            self.assertEqual(S.guess_category(name, "family"), "gaming", name)
            self.assertEqual([e["category"] for e in listed(name=name, category="comedy")], ["gaming"], name)

    def test_the_mario_movie_is_a_film(self):
        for name in ("Super Mario Bros (1993)", "The Super Mario Bros. Movie"):
            self.assertEqual(S.guess_category(name, "comedy"), "film", name)
            self.assertEqual([e["category"] for e in listed(name=name, category="comedy")], ["film"], name)
        self.assertEqual(S.guess_category("Super Mario Bros Tournament", "community"), "gaming")

    def test_people_called_mario_are_left_alone(self):
        for name in ("Mario Lanza Tribute Concert", "Marion Grodin, Mike Britt", "The Marionettes", "marionanni: Mia"):
            self.assertFalse(S.is_mario_game(name), name)

    def test_arcadia(self):
        v = source("Arcadia Weekly")
        today = datetime.now(S.EASTERN).date()   # its own run ends Dec 31, 2027, so read it over the coming weeks
        run = {**v["kwargs"], "start": today.isoformat(), "end": (today + timedelta(days=21)).isoformat()}
        events = v["scraper"](v["url"], v["ua"], **run)
        self.assertTrue(events)
        for e in events:
            start = datetime.fromisoformat(e["date"]).astimezone(S.EASTERN)
            self.assertEqual((start.weekday(), start.hour, e["category"]), (1, 20, "gaming"))
            self.assertIn("12-21 Astoria Blvd", e["address"])

    def test_jazz_wahi_events_keep_their_own_venues(self):
        self.assertTrue(source("Jazz WaHi")["kwargs"]["own_location"])

    def test_concerts_at_bard_are_dropped_and_city_ones_stay(self):
        self.assertEqual(listed(name="Beethoven", venue="Fisher Center at Bard", address="Sosnoff Theater"), [])
        self.assertEqual(len(listed(name="Beethoven", venue="Peter Norton Symphony Space", address="2537 Broadway, New York, NY 10025")), 1)


if __name__ == "__main__":
    unittest.main()
