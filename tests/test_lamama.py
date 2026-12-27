"""La MaMa from its own Now Playing page (the old /calendar/ URL now lands on the homepage), its homepage
banners for transfers, and no Ticketmaster/SeatGeek resale shells there."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


def _card(title, run, slug):
    return (f'<div class="e-con"><div><h2>{title}</h2><p>Some Company</p><p>{run}</p><p>A play.</p></div>'
            f'<div><a href="https://lamama.org/{slug}/">More Information</a><a href="https://ci.ovationtix.com/42">Get Tickets</a></div></div>')


def _md(d, year=True):
    return f"{d.strftime('%B')} {d.day}" + (f", {d.year}" if year else "")


class RunDates(unittest.TestCase):
    def test_formats(self):
        today = date(2026, 12, 6)
        self.assertEqual(scrapers._run_dates("December 4-20, 2026", today), (date(2026, 12, 4), date(2026, 12, 20)))
        self.assertEqual(scrapers._run_dates("November 11-December 6", today), (date(2026, 11, 11), date(2026, 12, 6)))
        self.assertEqual(scrapers._run_dates("November 12 – December 6", today), (date(2026, 11, 12), date(2026, 12, 6)))
        self.assertEqual(scrapers._run_dates("December 3 - 6", today), (date(2026, 12, 3), date(2026, 12, 6)))
        self.assertEqual(scrapers._run_dates("December 14", today), (date(2026, 12, 14), date(2026, 12, 14)))
        self.assertEqual(scrapers._run_dates("January 14-17", today), (date(2027, 1, 14), date(2027, 1, 17)))
        self.assertEqual(scrapers._run_dates("December 28-January 3, 2027", today), (date(2026, 12, 28), date(2027, 1, 3)))
        self.assertIsNone(scrapers._run_dates("Runtime: 75 mins", today))
        self.assertEqual(scrapers._run_dates("December 28-30", date(2027, 1, 2)), (date(2026, 12, 28), date(2026, 12, 30)))
        self.assertEqual(scrapers._run_dates("December 30-January 5", date(2027, 1, 2)), (date(2026, 12, 30), date(2027, 1, 5)))


class NowPlaying(unittest.TestCase):
    def test_running_show_is_on_now_and_later_ones_sit_on_opening_day(self):
        today = datetime.now(scrapers.EASTERN).date()
        running = f"{_md(today - timedelta(days=2), year=False)}-{_md(today + timedelta(days=14))}"
        later = _md(today + timedelta(days=5))
        over = f"{_md(today - timedelta(days=20), year=False)}-{_md(today - timedelta(days=1))}"
        page = ("<html><body>" + _card("To The Playground", running, "to-the-playground")
                + _card("Elephant Memory", later, "elephant") + _card("Gone Show", over, "gone") + "</body></html>")
        home = '<div>A VIEW FROM THE BRIDGE can be seen at La MaMa through February 2099 <a href="https://viewfromthebridgeplay.com/?gclid=x">LEARN MORE</a></div>'
        pages = {"https://lamama.org/now-playing/": page, "https://lamama.org/": home}
        with patch.object(scrapers, "fetch_soup", lambda u, ua: BeautifulSoup(pages[u], "html.parser")), \
                patch.object(scrapers, "fetch_text", lambda u, headers=None: (None, "no box office link")), \
                patch.object(scrapers.time, "sleep", lambda s: None):
            events = {e["name"]: e for e in scrapers.scrape_lamama("https://lamama.org/now-playing/", "ua")}
        self.assertEqual(set(events), {"To The Playground", "Elephant Memory", "A View from the Bridge"})
        pg = events["To The Playground"]
        self.assertTrue(pg["_exhibition"])
        self.assertIsNone(pg["date"])
        self.assertEqual(pg["url"], "https://lamama.org/to-the-playground/")
        self.assertEqual(pg["venue"], "La MaMa")
        em = events["Elephant Memory"]
        self.assertEqual(datetime.fromisoformat(em["date"]).astimezone(scrapers.EASTERN).date(), today + timedelta(days=5))
        bridge = events["A View from the Bridge"]
        self.assertEqual(bridge["url"], "https://viewfromthebridgeplay.com/")
        self.assertEqual(bridge["ends"], "2099-02-28")

    def test_source_points_at_now_playing(self):
        (src,) = [s for s in scrapers.VENUES if s["name"] == "La MaMa"]
        self.assertEqual(src["scraper"], scrapers.scrape_lamama)
        self.assertIn("now-playing", src["url"])


class BoxOfficeVenues(unittest.TestCase):
    def test_resale_listing_keeps_its_time_with_the_venue_link(self):
        ev = scrapers._use_box_office({"name": "A View from the Bridge - New York", "date": "2026-12-09T00:30:00Z",
                                       "url": "https://seatgeek.com/x", "price": "$54"},
                                      "The Ellen Stewart Theatre at La Mama Experimental Theatre Club")
        self.assertEqual(ev["name"], "A View from the Bridge")
        self.assertEqual(ev["url"], "https://lamama.org/now-playing/")
        self.assertIsNone(ev["price"])
        self.assertEqual(ev["date"], "2026-12-09T00:30:00Z")
        other = scrapers._use_box_office({"name": "Show", "url": "https://tm/x", "price": "$20"}, "Mama Tried")
        self.assertEqual(other["url"], "https://tm/x")

    def test_run_with_performances_is_shown_by_its_performances(self):
        import template

        today = datetime.now(scrapers.EASTERN).date()
        when = (datetime.now(scrapers.EASTERN) + timedelta(days=2)).replace(hour=19, minute=30).isoformat()
        results = [
            {"venue": "La MaMa", "events": [
                {"name": "A View from the Bridge", "date": None, "ends": (today + timedelta(days=60)).isoformat(),
                 "_exhibition": True, "url": "https://viewfromthebridgeplay.com/", "venue": "La MaMa"},
                {"name": "To The Playground", "date": None, "ends": (today + timedelta(days=10)).isoformat(),
                 "_exhibition": True, "url": "https://lamama.org/to-the-playground/", "venue": "La MaMa"}]},
            {"venue": "Ticketmaster NYC", "events": [scrapers._use_box_office(
                {"name": "A View from the Bridge", "date": when, "url": "https://www.ticketmaster.com/event/Z7r9",
                 "venue": "La MaMa (New York, NY)", "category": "theater"}, "La MaMa")]},
        ]
        dated, _tba, ongoing = template.group_by_date(results)
        self.assertEqual([e["name"] for e in ongoing], ["To The Playground"])
        (show,) = [e for _d, evs in dated for e in evs if e["name"] == "A View from the Bridge"]
        self.assertEqual(show["url"], "https://viewfromthebridgeplay.com/")


if __name__ == "__main__":
    unittest.main()
