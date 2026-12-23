"""A calendar feed is for the scraper: an event with no link of its own opens a page people can read, not an .ics file."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import scrapers

START = datetime.now(timezone.utc) + timedelta(days=5)
# "Magic" is a title The Brooklyn Strategist's filter lets through
FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:1", f"DTSTART:{START:%Y%m%dT%H%M%SZ}", "SUMMARY:Magic Night{url}",
    "END:VEVENT", "END:VCALENDAR", ""])


def run(source, url=""):
    resp = mock.Mock(status_code=200, text=FEED.replace("{url}", f"\r\nURL:{url}" if url else ""))
    with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
        return source["scraper"](source["url"], source["ua"], **source.get("kwargs", {}))


class FeedLinksTest(unittest.TestCase):
    # a discovered source's wrapper keeps the name of the reader inside it
    sources = [v for v in scrapers._ALL_VENUES if v["scraper"].__name__ == "scrape_ical"]

    def test_no_calendar_source_links_to_its_feed(self):
        self.assertGreater(len(self.sources), 10)
        for v in self.sources:
            with self.subTest(v["name"]):
                events = run(v)
                self.assertEqual(len(events), 1)
                self.assertTrue(events[0]["url"].startswith("https://"))
                self.assertNotEqual(events[0]["url"], v["url"])
                self.assertIsNone(scrapers._FEED_URL_RE.search(events[0]["url"]), events[0]["url"])

    def test_an_events_own_link_is_kept(self):
        for v in self.sources:
            with self.subTest(v["name"]):
                self.assertEqual(run(v, "https://example.com/magic-night")[0]["url"], "https://example.com/magic-night")

    def test_each_hex_store_links_to_its_own_calendar(self):
        pages = {v["name"]: run(v)[0]["url"] for v in self.sources if v["name"].startswith("Hex & Company")}
        self.assertEqual(pages, {
            "Hex & Company West Side (own calendar)": "https://www.hexnyc.com/hexwestevents/",
            "Hex & Company East Side (own calendar)": "https://www.hexnyc.com/hexeastevents/",
            "Hex & Company Union Square (own calendar)": "https://www.hexnyc.com/hexunionevents/"})


if __name__ == "__main__":
    unittest.main()
