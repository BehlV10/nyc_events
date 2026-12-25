"""Readers and sources added by the citywide sweep of Dec 25, 2026."""
import json
import unittest
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import calendar_readers
import scrapers

ET = ZoneInfo("America/New_York")


def starts(events):
    return [datetime.fromisoformat(e["date"]).astimezone(ET).strftime("%Y-%m-%d %H:%M") for e in events]


class Clocks(unittest.TestCase):
    def test_starts_only(self):
        for text, want in (("6–8pm", [(18, 0)]), ("4pm–1am", [(16, 0)]), ("3–5:30pm", [(15, 0)]), ("11-1pm", [(11, 0)]),
                           ("7:00 PM & 9:00 PM", [(19, 0), (21, 0)]), ("12-2pm", [(12, 0)]), ("6:30 p.m.", [(18, 30)]),
                           ("10am-12pm", [(10, 0)]), ("Ages 6 and up", []), ("", [])):
            with self.subTest(text):
                self.assertEqual(calendar_readers._start_clocks(text), want)

    def test_a_date_needs_its_year(self):
        self.assertEqual(calendar_readers._printed_day("Thursday, January 7, 2027"), date(2027, 1, 7))
        self.assertIsNone(calendar_readers._printed_day("January 11-12 and 15-19, 11am"))
        self.assertIsNone(calendar_readers._printed_day("February 30, 2027"))


class PeoplesTheatre(unittest.TestCase):
    URL = "https://thepeoplestheatre.org/events/a-show/"

    def show(self, schedule, extra=""):
        return calendar_readers.parse_peoples_theatre_show(
            "<title>A Show - The Peoples Theatre</title><h4>Schedule</h4>" + schedule + extra
            + "<p>419 West 206th Street New York</p>", self.URL)

    def day(self, when, info):
        return f'<p class="domino-highlight-date">{when}</p><p class="domino-small-text">{info}</p>'

    def test_two_showings_and_the_lobby_hour_is_not_one(self):
        got = self.show(self.day("Friday, February 12, 2027",
                                 "<strong>Events begin:</strong> 7:00 PM &amp; 9:00 PM<br><strong>Lobby and bar open:</strong> 6:00 PM"))
        self.assertEqual(starts(got), ["2027-02-12 19:00", "2027-02-12 21:00"])
        self.assertEqual({e["name"] for e in got}, {"A Show"})

    def test_reception_with_a_talk_is_one_event(self):
        got = self.show(self.day("Thursday, January 7, 2027", "<strong>Reception:</strong> 6:00–8:00 PM<br>"
                                 "<strong>Artist talk begins:</strong> 6:30 PM<br><strong>Lobby and bar open:</strong> 6:00 PM"),
                        "<p>Free with RSVP</p>")
        self.assertEqual((starts(got), got[0]["price"]), (["2027-01-07 18:00"], "Free"))

    def test_no_hour_yet(self):
        e, = self.show('<p class="domino-highlight-date">Sunday, February 21, 2027</p>', "<p>Tickets: $25 inclusive of fees</p>")
        self.assertEqual((e["time_unknown"], e["price"]), (True, "$25"))

    def test_a_show_somewhere_else_is_left_out(self):
        page = '<title>A Show - The Peoples Theatre</title><p class="domino-highlight-date">Sunday, February 21, 2027</p><p>7 PM</p>'
        self.assertEqual(calendar_readers.parse_peoples_theatre_show(page, self.URL), [])

    def test_reads_every_show_page_on_its_own_site(self):
        rows = json.dumps([{"link": self.URL}, {"link": "https://elsewhere.example/x"}, {}])
        asked = []

        def fetch(u, headers=None):
            asked.append(u)
            return 200, rows if "wp-json" in u else ""
        with patch.object(scrapers, "fetch_text", side_effect=fetch):
            self.assertEqual(scrapers.scrape_peoples_theatre("https://thepeoplestheatre.org/wp-json/x", "ua"), [])
        self.assertEqual(asked[1:], [self.URL])


class SculptureCenter(unittest.TestCase):
    def card(self, title, when, n=1):
        return (f'<div class="item__wrap"><img data-original="/images/a.png"><div class="item__title"><a href="/events/{n}/x">{title}</a></div>'
                f'<div class="item__subtitle"><a href="/events/{n}/x">{when}</a></div></div>')

    def test_reads_dated_cards(self):
        page = (self.card("Opening", "Wed, Jan 27, 2027<br/>6–8pm") * 2 + self.card("ground loop hum", "Feb 13, 2027, 4pm–1am", 2)
                + self.card("Gala", "Wed, Apr 7, 2027", 3) + self.card("Old show", "January 11-12 and 15-19", 4)
                + self.card("Off-Site Program: War Trash", "Sat, Jan 9, 2027<br/>3–5:30pm", 5))
        got = calendar_readers.parse_sculpture_center(page, "https://www.sculpture-center.org/events/")
        self.assertEqual(starts(got)[:2], ["2027-01-27 18:00", "2027-02-13 16:00"])
        self.assertEqual([(e["name"], e["time_unknown"]) for e in got], [("Opening", False), ("ground loop hum", False), ("Gala", True)])
        self.assertEqual(got[0]["url"], "https://www.sculpture-center.org/events/1/x")


class DiaChelsea(unittest.TestCase):
    def read(self, when, place="Dia Chelsea", about="537 West 22nd Street New York, New York Free. Spaces are limited"):
        page = (f'<article><div class="col-image"><img src="/media/a.png"></div><div class="col-content"><h2>Concert</h2><h1><a href="/c/x">Trilogie</a></h1>'
                f'<p><time>{when}</time><br>{place}</p></div><span class="hide description">{about}</span></article>')
        return calendar_readers.parse_dia_chelsea(page, "https://diaart.org/program/calendar/venue/dia-chelsea")

    def test_two_dates_share_the_year(self):
        got = self.read("Friday, January 15, 7 pm, and Saturday, January 16, 2027, 2:30 pm")
        self.assertEqual(sorted(starts(got)), ["2027-01-15 19:00", "2027-01-16 14:30"])
        self.assertEqual({e["price"] for e in got}, {"Free"})

    def test_one_hour_for_both_dates(self):
        self.assertEqual(sorted(starts(self.read("Friday, January 15, and Saturday, January 16, 2027, 7 pm"))),
                         ["2027-01-15 19:00", "2027-01-16 19:00"])

    def test_beacon_is_left_out_and_paid_is_not_free(self):
        self.assertEqual(self.read("Saturday, January 9, 2027, 1 pm", place="Dia Beacon"), [])
        self.assertIsNone(self.read("Saturday, January 9, 2027, 1 pm", about="New York, New York $15 general")[0]["price"])


class PoolsPrice(unittest.TestCase):
    def test_zero_is_free(self):
        listing = BeautifulSoup('<a href="/event/1/x">Sun, Jan 17 at 7pm</a>', "html.parser")
        page = BeautifulSoup('<script type="application/ld+json">{"@type":"Event","name":"Tour","offers":[{"price":"0"}]}</script>', "html.parser")
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: page if "/event/" in u else listing), \
                patch.object(scrapers, "_run_dates", return_value=(date(2099, 1, 17), date(2099, 1, 17))):
            e, = scrapers.scrape_pools_org("https://pools.events/o/x/", "ua", "V", "A")
        self.assertEqual(e["price"], "Free")


class SweepSources(unittest.TestCase):
    ROWS = [r for r in json.load(open(scrapers.DISCOVERED_SOURCES_FILE, encoding="utf-8"))["sources"]
            if r.get("check", "").startswith("Citywide sweep")]

    def test_every_row_has_a_reader_and_a_page(self):
        self.assertEqual(len(self.ROWS), 16)
        loaded = {s["name"] for s in scrapers.load_discovered_sources()}
        for r in self.ROWS:
            with self.subTest(r["name"]):
                self.assertIn(r["name"], loaded)
                if r["scraper"] == "ical":  # an event must open a page, not download the feed
                    self.assertTrue(r["links"][""].startswith("https://"))

    def test_leaves_out_what_is_not_an_event(self):
        drops = {r["venue"]: r.get("drop_re") for r in self.ROWS}
        for venue, name, dropped in (("Boyfriend Co-op", "CO-OP CLOSED", True), ("Boyfriend Co-op", "Carol Screening", False),
                                     ("Bierhaus NYC", "NFL Sundays", True), ("Bierhaus NYC", "Trivia Mondays at Bierhaus NYC", True),
                                     ("Bierhaus NYC", "The Polka Brothers", False), ("Recess Grove", "Foundations Intensive (I + II)", True),
                                     ("Recess Grove", "Beginner Woodshop", False),
                                     ("The City Reliquary", 'Guided Tour of "Designed to Be Red" at Poster House', True)):
            with self.subTest(name):
                self.assertEqual(bool(scrapers.re.search(drops[venue], name)), dropped)


if __name__ == "__main__":
    unittest.main()
