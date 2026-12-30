"""New York Modular Society: its calendar, its events' "Add to Calendar" entries, and the Patchbay page (as read Dec 30, 2026)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calendar_readers as cr  # noqa: E402
import scrapers  # noqa: E402
import template  # noqa: E402

CAL = "https://nyms.love/calendar/"
PATCHBAY = "https://www.patchbay.nyc/"


def calendar(*upcoming):
    links = "".join(f'<div><figure><a href="{u}"><img></a></figure><a href="{u}">Night</a><span>Sat, May 30</span></div>' for u in upcoming)
    return (f'<nav><a href="https://nyms.love/">New York Modular Society</a></nav><h1>Upcoming Events</h1><div>{links}</div>'
            '<div><h1>Past Events</h1><a href="https://nyms.love/events/patchbay-8/">Patchbay</a><span>Sat, Apr 18</span></div>')


def event_page(start="20270418T150000", end="20270418T190000", name="Patchbay", price="FREE",
               place="Transmitter Brewing 141 Flushing Ave Brooklyn 11205"):
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:6b348cc9e5f11\r\nDTSTAMP:20261230T044705\r\n"
           f"DTSTART:{start}\r\nDTEND:{end}\r\nSUMMARY:{name}\r\nDESCRIPTION:Bring your synths &amp; art.\nLive sets:\n3:15pm — Tim Cox\n\r\n"
           f"LOCATION:{place}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    return (f'<h4>Sat, Apr 18</h4><p>3:00 pm</p><a href="data:text/calendar;charset=utf-8,{quote(ics)}">Add to Calendar</a>'
            f"<h2>{name}</h2><span>{price}</span><span>/</span><span>All Ages</span>")


def patchbay(when="Friday, December 11, 2026"):
    return f"""<h1>Patchbay</h1><p>Friday, December 11, 5 to 8 PM</p>
      <section id="info"><dl><div><dt>When</dt><dd><strong>{when}</strong>5:00 to 8:00 PM, doors at five</dd></div>
      <div><dt>Where</dt><dd><strong>Transmitter Brewing</strong>141 Flushing Ave, Building 77, Suite 1208, Brooklyn Navy Yard, NY 11205</dd></div>
      <div><dt>Cost</dt><dd><strong>Free</strong>No ticket. All ages welcome in the taproom (beer for 21+).</dd></div></dl></section>
      <section id="lineup"><article><h3>Kelly Tsai</h3></article><article><h3>Saga</h3></article><article><h3>More performers soon</h3></article></section>
      <section id="venue"><dl><dt>Venue</dt><dd>Transmitter Brewing</dd></dl></section>"""


def when(e):
    return datetime.fromisoformat(e["date"]).astimezone(cr.EASTERN).strftime("%Y-%m-%d %H:%M")


class ModularSociety(unittest.TestCase):
    def test_only_upcoming_events_are_opened(self):
        self.assertEqual(cr.parse_modular_society_links(calendar(), CAL), [])
        self.assertEqual(cr.parse_modular_society_links(calendar("https://nyms.love/events/patchbay-9/"), CAL),
                         ["https://nyms.love/events/patchbay-9/"])
        with self.assertRaises(RuntimeError):
            cr.parse_modular_society_links("<h1>Page not found</h1>", CAL)

    def test_event_page(self):
        [e] = cr.parse_modular_society_event(event_page(), "https://nyms.love/events/patchbay-9/")
        self.assertEqual((e["name"], when(e), e["venue"], e["address"], e["price"]),
                         ("Patchbay", "2027-04-18 15:00", "Transmitter Brewing", "141 Flushing Ave Brooklyn 11205", "Free"))
        self.assertEqual((e["host"], e["time_unknown"]), ("New York Modular Society", False))
        self.assertEqual(datetime.fromisoformat(e["ends_at"]).astimezone(cr.EASTERN).hour, 19)
        self.assertEqual(e["description"], "Bring your synths & art. Live sets: 3:15pm — Tim Cox")
        [e] = cr.parse_modular_society_event(event_page("20270913T160000", "20270913T230000", "Anniversary", "$10",
                                                        "Culture Lab LIC 5-25 46th Avenue Long Island City NY"), "u")
        self.assertEqual((e["venue"], e["address"], e["price"]), ("Culture Lab LIC", "5-25 46th Avenue Long Island City NY", "$10"))

    def test_midnight_means_no_hour_and_no_entry_means_no_event(self):
        [e] = cr.parse_modular_society_event(event_page("20270419T000000", "20270419T000000"), "u")
        self.assertTrue(e["time_unknown"])
        self.assertNotIn("ends_at", e)
        self.assertEqual(cr.parse_modular_society_event("<h2>Patchbay</h2>", "u"), [])

    def test_patchbay_page(self):
        [e] = cr.parse_patchbay(patchbay(), PATCHBAY)
        self.assertEqual((when(e), e["venue"], e["address"], e["price"]),
                         ("2026-12-11 17:00", "Transmitter Brewing", "141 Flushing Ave, Building 77, Suite 1208, Brooklyn Navy Yard, NY 11205", "Free"))
        self.assertIn("from Kelly Tsai, Saga, with", e["description"])
        with self.assertRaises(RuntimeError):
            cr.parse_patchbay("<h1>Patchbay</h1>", PATCHBAY)

    def test_each_source_reads_its_own_pages(self):
        day = datetime.now(cr.EASTERN) + timedelta(days=20)
        night = "https://nyms.love/events/patchbay-9/"
        pages = {CAL: calendar(night), night: event_page(f"{day:%Y%m%d}T170000", f"{day:%Y%m%d}T200000"),
                 PATCHBAY: patchbay(f"{day:%A, %B} {day.day}, {day.year}")}
        with mock.patch.object(scrapers, "fetch_text", lambda u, headers=None: (200, pages[u])):
            [a], [b] = (scrapers.GENERIC_SCRAPERS[k](u, "ua") for k, u in (("modular_society", CAL), ("patchbay", PATCHBAY)))
            self.assertEqual((a["url"], b["url"]), (night, PATCHBAY))
            pages[PATCHBAY], pages[CAL] = patchbay(), calendar()   # last month's page, and nothing announced
            self.assertEqual(scrapers.GENERIC_SCRAPERS["patchbay"](PATCHBAY, "ua"), [])
            self.assertEqual(scrapers.GENERIC_SCRAPERS["modular_society"](CAL, "ua"), [])
        both = [dict(e, _source_venue=src, _time=datetime.fromisoformat(e["date"]).astimezone(cr.EASTERN)) for e, src in ((a, "nyms"), (b, "patchbay"))]
        self.assertEqual(len(template._merge_duplicates(both)), 1)

    def test_sources_are_registered(self):
        names = {s["name"] for s in scrapers.load_discovered_sources()}
        self.assertLessEqual({"New York Modular Society (nyms.love)", "Patchbay (New York Modular Society)"}, names)
        self.assertIn(("organizer", "121847775390", "New York Modular Society", "music"), scrapers._load_eventbrite_organizers())

    def test_submitted_show_is_one_card_with_the_venues_listing(self):
        """The visitor's "New York Modular Society New Year" and DICE's "NYMS NEW YEAR 2027" shared no telling word."""
        [sub] = [e for r in scrapers._load_community_events() for e in r["events"] if "NYMS" in e["name"]] or [
            {"name": "NYMS New Year 2027: New York Modular Society", "date": "2027-01-09T19:00:00-05:00", "venue": "The Sultan Room",
             "category": "music", "url": "https://dice.fm/x", "_source_venue": "Community Submission", "address": "234 Starr St, Brooklyn, NY 11237"}]
        dice = {"name": "NYMS NEW YEAR 2027", "date": "2027-01-10T00:00:00+00:00", "venue": "The Sultan Room (New York)", "category": "music",
                "url": "https://dice.fm/event/6b2a9e7486faa700010b4d74", "price": "$20.09", "address": "234 Starr St, Brooklyn, NY 11237, USA"}
        out = []
        for e, src in ((sub, "Community Submissions"), (dice, "The Sultan Room")):
            out.append(dict(e, _source_venue=src, _time=datetime.fromisoformat(e["date"]).astimezone(cr.EASTERN)))
        self.assertEqual(len(template._merge_duplicates(out)), 1)


if __name__ == "__main__":
    unittest.main()
