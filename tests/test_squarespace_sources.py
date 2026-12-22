"""Which address each Squarespace source reads. Squarespace's robots.txt closes ?format=json and /api/; the events pages
are open, so a source only stays on a closed address when its page doesn't have the events."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import scrapers  # noqa: E402
import sf_scrapers  # noqa: E402
from test_squarespace_pages import saved  # noqa: E402

CLOSED_ADDRESS = {"Bar LunÀtico (own calendar)", "Maysles Documentary Center (own calendar)",
                  "Steel Bonnet Brewing Company (own calendar)"}


def _article(title="Quartet", clock="8:00 PM"):
    day = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).date()
    return day, (f'<article class="eventlist-event eventlist-event--upcoming"><a class="eventlist-title-link" href="/e/1">{title}</a>'
                 f'<time class="event-date" datetime="{day}"></time><time class="event-time-localized-start">{clock}</time>'
                 f'<div class="eventlist-description"><p>$20 cover</p></div></article>')


class Sources(unittest.TestCase):
    def test_only_three_sources_use_a_closed_address(self):
        closed = {v["name"] for v in scrapers.VENUES + sf_scrapers.SF_VENUES
                  if getattr(v["scraper"], "__name__", "") in ("scrape_squarespace_calendar", "scrape_squarespace_months")}
        # the Steel Bonnet's reader is wrapped to drop its closing notices
        closed |= {v["name"] for v in sf_scrapers.SF_VENUES if "steelbon.net" in v["url"]}
        self.assertEqual(closed, CLOSED_ADDRESS)
        self.assertFalse([v["name"] for v in scrapers.VENUES + sf_scrapers.SF_VENUES if "format=json" in v["url"]
                          and "squarespace" in getattr(v["scraper"], "__name__", "")])

    def test_steel_bonnet_reads_the_json_copy(self):
        v = next(v for v in sf_scrapers.SF_VENUES if "steelbon.net" in v["url"])
        with mock.patch.object(scrapers._SESSION, "get", side_effect=OSError) as get:
            v["scraper"](v["url"], v["ua"], **v.get("kwargs", {}))
        self.assertEqual(get.call_args.args[0], "https://www.steelbon.net/events?format=json")

    def test_listing_reads_the_public_page(self):
        day, page = _article()
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page)) as get:
            event, = scrapers.scrape_squarespace_listing("https://v.example/events?format=json", "ua", venue="Room")
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], "https://v.example/events")
        self.assertEqual((event["name"], event["url"], event["venue"], event["price"]), ("Quartet", "https://v.example/e/1", "Room", "$20"))
        self.assertEqual(datetime.fromisoformat(event["date"]).astimezone(scrapers.EASTERN).strftime("%Y-%m-%d %H:%M"), f"{day} 20:00")

    def test_bay_area_times_are_pacific(self):
        day, page = _article()
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page)):
            event, = sf_scrapers.scrape_squarespace_sf("https://v.example/events", "ua", venue="Room")
        self.assertEqual(datetime.fromisoformat(event["date"]).astimezone(sf_scrapers.PACIFIC).strftime("%Y-%m-%d %H:%M"), f"{day} 20:00")

    def test_dogpatch_links(self):
        import sf_game_stores
        _day, page = _article("Learn + Play: DNUP", "11:00 AM")
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page)):
            event, = sf_game_stores.scrape_dogpatch("https://www.dogpatch.games/events1", "ua")
        self.assertEqual(event["url"], "https://www.dogpatch.games/e/1")


class SkipTheSmallTalkPages(unittest.TestCase):
    def test_shop_page(self):
        other, night, online = scrapers._skip_small_talk_cards(saved("store"))
        self.assertNotIn("category-new-york-city", other["classes"])
        self.assertEqual(night["title"], "Millennial Speed-Dating (Monogamous): Tuesday, January 12, 2027")
        self.assertIn("category-new-york-city", night["classes"])
        self.assertIn("category-online", online["classes"])

    def test_night_s_own_page(self):
        night = scrapers._skip_small_talk_night(saved("store_night"))
        self.assertEqual(night["cents"], 3500)
        self.assertRegex(night["text"], r"EVENT START-END TIME \| 7:00 pm")
        self.assertIn("WHERE | Liz's Book Bar, 315 Smith St, Brooklyn, NY 11231", night["text"].replace("’", "'"))


if __name__ == "__main__":
    unittest.main()
