"""Two wrong cards found on Dec 9, 2026:

- The Mountain Goats at Carnegie Hall showed "12:00 AM thru Fri Dec 11" on Wednesday. AllEvents
  filed the Thursday and Friday 8 PM shows as one Dec 9-11 run, and once the card's link became
  Carnegie's calendar the AllEvents wrong-night filter no longer saw it as AllEvents'.
- The Jazz Gallery's Hannah Marks residency showed at "Flatiron NoMad Partnership", the business
  district whose calendar names the venue only in the title ("The Jazz Gallery: Hannah Marks").
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scrapers  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402


class AllEventsStandInLinkTest(unittest.TestCase):
    def _card(self, day, hour, **kw):
        t = datetime(day.year, day.month, day.day, hour, 0, tzinfo=EASTERN)
        return {"name": "The Mountain Goats", "venue": "Carnegie Hall", "_time": t, **kw}

    def test_allevents_card_with_carnegie_calendar_link_still_counts_as_allevents(self):
        card = {"url": template.CARNEGIE_CALENDAR_URL, "_source_venue": "AllEvents NYC (All)",
                "_alt_sources": [{"url": "https://allevents.in/new-york/the-mountain-goats/3200030002336621"}]}
        self.assertTrue(template._is_allevents_only(card))

    def test_merged_card_with_a_real_seller_is_not_allevents_only(self):
        card = {"url": template.CARNEGIE_CALENDAR_URL, "_source_venue": "AllEvents NYC (All)",
                "_alt_sources": [{"url": "https://allevents.in/new-york/x/1"},
                                 {"url": "https://www.axs.com/events/1363595/the-mountain-goats-tickets"}]}
        self.assertFalse(template._is_allevents_only(card))
        self.assertFalse(template._is_allevents_only({"url": "https://www.carnegiehall.org/calendar",
                                                      "_source_venue": "Carnegie Hall"}))

    def test_bogus_allevents_span_night_is_dropped(self):
        d9, d10, d11 = date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)
        alt = [{"url": "https://allevents.in/new-york/the-mountain-goats/3200030002336621"}]
        buckets = {
            d9: [self._card(d9, 0, url=template.CARNEGIE_CALENDAR_URL, _source_venue="AllEvents NYC (All)",
                            _alt_sources=alt)],
            d10: [self._card(d10, 20, url="https://www.axs.com/events/1363595/the-mountain-goats-tickets",
                             _source_venue="The Bowery Presents")],
            d11: [self._card(d11, 20, url="https://www.axs.com/events/1354224/the-mountain-goats-tickets",
                             _source_venue="The Bowery Presents")],
        }
        template._drop_allevents_off_nights(buckets)
        self.assertNotIn(d9, buckets)
        self.assertEqual(len(buckets[d10]), 1)
        self.assertEqual(len(buckets[d11]), 1)


class FlatironNomadTitleVenueTest(unittest.TestCase):
    def test_venue_from_title_prefix(self):
        f = scrapers._venue_from_title_prefix
        self.assertEqual(f("The Jazz Gallery: Hannah Marks"), ("The Jazz Gallery", "Hannah Marks"))
        self.assertEqual(f("Virgin Hotels NYC: Disco After Dark: NYE Party"),
                         ("Virgin Hotels NYC", "Disco After Dark: NYE Party"))
        self.assertIsNone(f("New Year’s Eve at The Maze: An Alcohol-Free Celebration"))
        self.assertIsNone(f("Living Room Production’s: Twelfth Night: 1941"))
        self.assertIsNone(f("Christmas in Red | TEN11 Christmas Party with Santa DJ"))
        self.assertIsNone(f("Ugly Sweater Brunch"))

    def _run(self, url, item):
        resp = MagicMock()
        resp.json.return_value = {"events": [item]}
        resp.raise_for_status = MagicMock()
        with patch("scrapers._SESSION.get", return_value=resp):
            return scrapers.scrape_tribe_events_api(url, "TestUA")

    def _item(self, title, venue):
        start = (datetime.now(EASTERN) + timedelta(days=2)).replace(hour=19, minute=0, second=0, microsecond=0)
        return {"title": title, "start_date": start.strftime("%Y-%m-%d %H:%M:%S"),
                "end_date": (start + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"),
                "url": "https://flatironnomad.nyc/event/the-jazz-gallery-hannah-marks-61096/", "venue": venue}

    def test_flatiron_nomad_event_takes_venue_from_title(self):
        evs = self._run("https://flatironnomad.nyc/wp-json/tribe/events/v1/events?per_page=50",
                        self._item("The Jazz Gallery: Hannah Marks", []))
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["venue"], "The Jazz Gallery")
        self.assertEqual(evs[0]["name"], "Hannah Marks")

    def test_title_without_venue_prefix_keeps_district_name(self):
        evs = self._run("https://flatironnomad.nyc/wp-json/tribe/events/v1/events?per_page=50",
                        self._item("New Year’s Eve at The Maze: An Alcohol-Free Celebration", []))
        self.assertEqual(evs[0]["venue"], "Flatiron NoMad Partnership")

    def test_other_tribe_feeds_keep_their_titles(self):
        evs = self._run("https://comedyvillage.com/wp-json/tribe/events/v1/events?per_page=50",
                        self._item("Headliners: Late Show", {"venue": "Comedy Village"}))
        self.assertEqual(evs[0]["name"], "Headliners: Late Show")


if __name__ == "__main__":
    unittest.main()
