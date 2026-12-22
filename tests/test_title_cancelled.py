"""A show called off in its title takes other sources' copies of it off the calendar too."""
import copy
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import template
from scrapers import EASTERN, drop_title_cancelled


def _at(days, hour=19):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()


def _ev(name, days, venue="Sugar Mouse", url="https://www.sugarmousenyc.com/events"):
    return {"name": name, "date": _at(days), "venue": venue, "url": url, "category": "comedy"}


class TitleCancelled(unittest.TestCase):
    def setUp(self):
        self.feeds = [
            {"venue": "Sugar Mouse (own calendar)", "url": "https://www.sugarmousenyc.com", "events": [
                _ev("Cat and Mouse Comedy Show cancelled", 1), _ev("Jazz Trio", 1), _ev("Cat and Mouse Comedy Show", 29)]},
            {"venue": "Women's Comedy Collective", "url": "https://www.eventbrite.com/o/1", "events": [
                _ev("CAT & MOUSE COMEDY SHOW", 1, "Sugar Mouse (New York, NY)", "https://www.eventbrite.com/e/1"),
                _ev("CAT & MOUSE COMEDY SHOW", 1, "Another Room", "https://www.eventbrite.com/e/2")]}]

    def test_calendar_drops_the_stale_copy_only(self):
        dated, _tba, _ongoing = template.group_by_date(self.feeds)
        first = dated[0][1]
        self.assertEqual(sorted((e["name"], e["venue"]) for e in first),
                         [("CAT & MOUSE COMEDY SHOW", "Another Room"), ("Jazz Trio", "Sugar Mouse")])
        self.assertEqual(len(dated), 2, "next month's show stays")

    def test_input_is_left_alone(self):
        before = copy.deepcopy(self.feeds)
        drop_title_cancelled(self.feeds)
        self.assertEqual(self.feeds, before)

    def test_a_second_show_the_venue_still_lists_stays(self):
        self.feeds[0]["events"].append(_ev("Cat and Mouse Comedy Show", 1))
        names = [e["name"] for r in drop_title_cancelled(self.feeds) for e in r["events"]]
        self.assertIn("CAT & MOUSE COMEDY SHOW", names)

    def test_word_inside_a_title_is_not_a_cancellation(self):
        feeds = [{"venue": "X", "events": [_ev("Cancelled Too Soon: TV Night", 1)]}]
        self.assertIs(drop_title_cancelled(feeds), feeds)


if __name__ == "__main__":
    unittest.main()
