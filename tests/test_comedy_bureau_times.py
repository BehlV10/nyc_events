"""The Comedy Bureau is run from Los Angeles: its New York shows must still come out in New York time."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402

API = "https://thecomedybureau.com/wp-json/tribe/events/v1/events?per_page=50"
VENUE = {"venue": "Bar Bayeux", "address": "1066 Nostrand Avenue", "city": "Brooklyn", "state": "NY", "zip": "11225"}


def item(title, tz, utc_hours, start, end, text):
    utc = lambda t: (datetime.strptime(t, "%Y-%m-%d %H:%M:%S") + timedelta(hours=utc_hours)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    return {"title": title, "url": "https://thecomedybureau.com/show/x/", "timezone": tz, "venue": dict(VENUE),
            "start_date": start, "end_date": end, "utc_start_date": utc(start), "utc_end_date": utc(end),
            "cost": "Free", "description": f"<p>{text}</p>", "excerpt": ""}


def scrape(it):
    resp = MagicMock()
    resp.json.return_value = {"events": [it]}
    with patch.object(scrapers._SESSION, "get", return_value=resp):
        ev, = scrapers.scrape_tribe_events_api(API, "TestUA", only_nyc=True)
    local = lambda k: ev.get(k) and datetime.fromisoformat(ev[k]).astimezone(scrapers.EASTERN).strftime("%m-%d %H:%M")  # noqa: E731
    return local("date"), local("end")


class ComedyBureauTimes(unittest.TestCase):
    def test_pacific_clock_time_uses_the_stated_eastern_time(self):
        got = scrape(item("Post Moves Comedy (in NYC)", "America/New_York", 5, "2030-12-15 17:30:00",
                          "2030-12-16 19:00:00", "1 drink min. Starts 8:30PM ET"))
        self.assertEqual(got, ("12-15 20:30", None))

    def test_los_angeles_tag_on_a_new_york_clock_time(self):
        got = scrape(item("BK Made Comedy (in NYC)", "America/Los_Angeles", 8, "2030-12-16 18:00:00",
                          "2030-12-16 19:30:00", "Starts 6PM ET"))
        self.assertEqual(got, ("12-16 18:00", "12-16 19:30"))

    def test_right_times_are_left_alone(self):
        for text in ("Starts 7PM ET", "Doors 6:30PM ET, show 10PM ET", "Starts 8PM PT", "No time given"):
            got = scrape(item("Show (in NYC)", "America/New_York", 5, "2030-12-16 19:00:00", "2030-12-16 21:00:00", text))
            self.assertEqual(got, ("12-16 19:00", "12-16 21:00"), text)


if __name__ == "__main__":
    unittest.main()
