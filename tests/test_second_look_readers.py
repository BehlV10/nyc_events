"""Readers and sources added by the second look at the citywide sweep, Dec 25, 2026."""
import json
import re
import unittest
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import calendar_readers as cr
import scrapers

ET = ZoneInfo("America/New_York")
TODAY = date(2026, 12, 25)


def starts(events):
    return [datetime.fromisoformat(e["date"]).astimezone(ET).strftime("%Y-%m-%d %H:%M") for e in events]


class WeekdayDates(unittest.TestCase):
    def test_the_weekday_settles_the_year(self):
        self.assertEqual(cr._weekday_day("Thu, Jan 14 / 6-8 pm", TODAY), date(2027, 1, 14))
        self.assertEqual(cr._weekday_day("Friday, Dec 25", TODAY), TODAY)
        self.assertIsNone(cr._weekday_day("Wed, Jan 14 / 6-8 pm", TODAY))  # January 14, 2026: over
        self.assertIsNone(cr._weekday_day("Jan 14", TODAY))


class Icp(unittest.TestCase):
    def card(self, tag, where, clock="06:30 PM"):
        return (f'<div class="views-row-extra-cards__container"><div class="event-date-group__date"><div>2027</div>'
                f'<div>07 <br> Jan</div></div><div class="event-card__tag">{tag}</div><div class="event-card__date">{clock}</div>'
                f'<h3 class="event-card__title"><a href="/events/talk">A Talk</a></h3><div class="event-card__location">{where}</div></div>')

    def test_what_is_kept(self):
        for tag, where, kept in (("Public Programs", "ICP's Library & Online", True), ("Public Programs", "Online", False),
                                 ("School", "ICP", False), ("Member Events", "ICP", False)):
            with self.subTest(tag=tag, where=where):
                events = cr.parse_icp(self.card(tag, where), "https://www.icp.org/events")
                self.assertEqual(starts(events), ["2027-01-07 18:30"] if kept else [])


class Mad(unittest.TestCase):
    def test_title_is_the_event_and_courses_are_left_out(self):
        row = lambda slug, name, when: (f'<div class="views-row"><div class="grid-type"><h2>Workshop</h2></div><h3 class="grid-title">'
                                        f'<a href="{slug}">{name}</a></h3><h4 class="grid-dates">{when}</h4></div>')
        page = (row("/events/paper", "Paper Animals", "Thu, Jan 14 / <span>6</span><span>–</span><span>8 pm</span>")
                + row("/events/tour", "A Tour", "Sat, Jan 9 / 1 – 2:30 pm")
                + row("/events/course", "A Course", "Weds, Jan 20–Feb 17, 2027")
                + row("/exhibition/nike", "Nike", "Through Mar 7, 2027"))
        events = cr.parse_mad_museum(page, "https://www.madmuseum.org/calendar", TODAY)
        self.assertEqual([e["name"] for e in events], ["Paper Animals", "A Tour"])
        self.assertEqual(starts(events), ["2027-01-14 18:00", "2027-01-09 13:00"])


class Signature(unittest.TestCase):
    PAGE = """<div class="jixaw-cal__day" id="cal-2027-01-16">
      <div class="jixaw-cal__row"><span class="jixaw-cal__time">11:00 AM</span><span class="jixaw-cal__name">
        <a href="https://signaturetheatre.org/show/terce/">TERCE</a><span class="jixaw-badge--sold_out">Sold Out</span></span></div>
      <div class="jixaw-cal__row"><span class="jixaw-cal__time">2:00 PM</span><span class="jixaw-cal__name">
        <a href="https://signaturetheatre.org/checkout/?inst=1">TERCE</a></span></div></div>"""

    def test_each_performance_links_to_the_show(self):
        events = cr.parse_signature_theatre(self.PAGE, "https://signaturetheatre.org/calendar/")
        self.assertEqual(starts(events), ["2027-01-16 11:00", "2027-01-16 14:00"])
        self.assertEqual({e["url"] for e in events}, {"https://signaturetheatre.org/show/terce/"})
        self.assertEqual([e.get("sold_out") for e in events], [True, None])


class ChocolateFactory(unittest.TestCase):
    def show(self, *lines):
        return cr.parse_chocolate_factory_show(f'<h2 class="mk-fancy-title"><span><p>{"<br>".join(lines)}</p></span></h2>',
                                               "https://x.org/s/", "S", None)

    def test_list(self):
        card = lambda when, cost: (f'<div class="title-meta-wrapper"><div class="event-data">{when}</div><h3 class="the-title">'
                                   f'<a href="/s/">Ann</a></h3><div class="second-title">HA</div><div class="event-price">{cost}</div></div>')
        rows = cr.parse_chocolate_factory_list(card("January 10-23, 2027", "$15-275") + card("April 2027", "$15-275")
                                               + card("February 4, 2027", "FREE with RSVP") + card("February 28, 2027", "$15-$275"), "https://x.org/")
        self.assertEqual(rows, [("https://x.org/s/", "Ann: HA", p) for p in ("$15–$275", "Free", "$15–$275")])

    def test_performances(self):
        self.assertEqual(starts(self.show("January 10-23, 2027", "Sunday January 10 at 7pm", "Sunday January 17 at 3pm")),
                         ["2027-01-10 19:00", "2027-01-17 15:00"])

    def test_doors_are_not_the_start(self):
        self.assertEqual(starts(self.show("February 4, 2027", "Doors at 6pm", "Event at 7pm")), ["2027-02-04 19:00"])

    def test_no_hour_is_said_so(self):
        self.assertTrue(self.show("February 4, 2027")[0]["time_unknown"])


class Graham(unittest.TestCase):
    def test_headings(self):
        page = "<h3>NEW@Graham :</h3><h3>An Evening</h3><h4>January 14, 2027 at 6:30pm</h4><h3>Acrobats</h3><h4>March 29 &amp; 30, 2027 at 6:30pm</h4>"
        events = cr.parse_graham_studio(page, "https://marthagraham.org/studioseries")
        self.assertEqual([e["name"] for e in events], ["NEW@Graham: An Evening", "Acrobats", "Acrobats"])
        self.assertEqual(starts(events), ["2027-01-14 18:30", "2027-03-29 18:30", "2027-03-30 18:30"])


class AsiaSociety(unittest.TestCase):
    def test_only_new_york_and_in_person(self):
        card = lambda path, kind: (f'<div class="node--type-event"><div class="webcast-label">{kind}</div><h4 class="card-title"><a href="{path}">Film</a>'
                                   '</h4><div class="datetime">Saturday 16 Jan 2027 <br> 7:30 - 9 p.m.</div></div>')
        page = card("/new-york/events/a", "In-person") + card("/new-york/events/b", "Webcast") + card("/texas/events/c", "In-person")
        self.assertEqual(starts(cr.parse_asia_society(page, "https://asiasociety.org/new-york/events")), ["2027-01-16 19:30"])


class AfricaCenter(unittest.TestCase):
    def test_card(self):
        page = ('<div data-event-start-date="2027-01-15" data-event-start-time="6:30PM ET"><h3 class="eventsItemTitle">'
                '<a href="/event-detail-page/details/215/Talk">Talk</a></h3></div>')
        self.assertEqual(starts(cr.parse_africa_center(page, "https://theafricacenter.org/programs")), ["2027-01-15 18:30"])


class HudsonRiverPark(unittest.TestCase):
    def card(self, when, where, kind="Family"):
        return (f'<a class="events-listing__card-link" href="/e/"><span class="events-listing__title-text">Salsa</span>'
                f'<div class="events-listing__date">{when}</div><div class="events-listing__format">{kind}</div>'
                f'<div class="events-listing__location">{where}</div></a>')

    def test_cards(self):
        read = lambda *a: cr.parse_hudson_river_park(self.card(*a), "https://hudsonriverpark.org/visit/events/", TODAY)
        e = read("<span>Saturday,</span> <span>Jan 16</span><br><span>9:00 AM – 5:00 PM</span>", "Pier 84")
        self.assertEqual(starts(e), ["2027-01-16 09:00"])
        self.assertEqual((e[0]["venue"], e[0]["address"]), ("Hudson River Park (Pier 84)", "Pier 84, Hudson River Park, New York, NY"))
        self.assertEqual(read("Thursday, Jan 28 4:30 PM", "Pier 57", "Public Meetings"), [])


class MuseumOfTheDog(unittest.TestCase):
    def test_the_clock_is_new_york_time(self):
        row = lambda where: {"@type": "Event", "name": "Papillon", "startDate": "2026-12-28T12:00:00+00:00", "url": "https://museumofthedog.org/p/",
                             "location": {"address": {"streetAddress": where}}}
        page = "".join(f'<script type="application/ld+json">{json.dumps(row(w))}</script>' for w in ("101 Park Ave", "Orlando"))
        self.assertEqual(starts(cr.parse_museum_of_the_dog(page, "https://museumofthedog.org/")), ["2026-12-28 12:00"])


class Months(unittest.TestCase):
    def test_this_month_and_the_next(self):
        class Dec(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 25, tzinfo=tz)
        with patch.object(scrapers, "datetime", Dec):
            self.assertEqual(scrapers._month_pages("?ym={d:%Y-%m}")("u/"), ["u/?ym=2026-12", "u/?ym=2027-01"])
            self.assertEqual(scrapers._month_pages("?yr={d:%Y}&month={d.month}")("u/"), ["u/?yr=2026&month=12", "u/?yr=2027&month=1"])


class Sources(unittest.TestCase):
    ROWS = [r for r in json.load(open(scrapers.DISCOVERED_SOURCES_FILE, encoding="utf-8"))["sources"]
            if r.get("check", "").startswith("Second look")]

    def test_every_row_has_a_reader(self):
        loaded = {s["name"] for s in scrapers.load_discovered_sources()}
        self.assertEqual(len(self.ROWS), 21)
        for r in self.ROWS:
            self.assertIn(r["name"], loaded)

    def test_leaves_out_what_does_not_belong(self):
        drops = {r["venue"]: r.get("drop_re") for r in self.ROWS}
        for venue, name, dropped in (("Brooklyn Seltzer Museum", "Brooklyn SeltzerFest 2027", True), ("440 Gallery", "Artist Zoom talk", True),
                                     ("Print Center New York", "Members Event | Curator-Led Tour", True), ("Althea's Hideaway", "NYE", True),
                                     ("Althea's Hideaway", "MAX SHUYSKY", False), ("AKC Museum of the Dog", "Special Hours: 11:00am-6:00pm", True),
                                     ("AKC Museum of the Dog", "Breed Spotlight: Papillon", False)):
            with self.subTest(name):
                self.assertEqual(bool(re.search(drops[venue], name)), dropped)


if __name__ == "__main__":
    unittest.main()
