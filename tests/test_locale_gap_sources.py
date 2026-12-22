"""Sources found missing in a comparison against another NYC listings site (Dec 2026): NYC Trivia
League bingo nights, Pioneer Works' own data, Sony Hall's calendar and Artwrld gallery openings."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

import scrapers

SVG = ('<?xml version="1.0" standalone="no"?>\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 20010904//EN"\n'
       ' "http://www.w3.org/TR/2001/REC-SVG-20010904/DTD/svg10.dtd">\n<svg><g><path d="M1 2"/></g></svg>')


def _ntl_card(bar, tagline, cats="Brooklyn Trivia Night"):
    return (f'<article class="card" data-latitude="40.7" data-longitude="-73.9" data-categories="{cats}">'
            f'<a href="https://nyctrivialeague.com/listings/{bar.lower().replace(" ", "-")}/">'
            f'<h2 class="card__title">{bar}</h2><div class="card__tagline">{tagline}</div>'
            f'<footer><ul><li><div class="pin__icon">{SVG}</div></li></ul></footer></a></article>')


class NycTriviaLeagueTest(unittest.TestCase):
    def test_slots_split_trivia_and_bingo_nights(self):
        self.assertEqual(
            scrapers.parse_nyc_trivia_league_slots("Trivia Tuesdays, 7:30pm + Mixtape Bingo Sundays, 7:30pm + Manhattan Trivia Nights"),
            [("trivia", 1, 19, 30), ("bingo", 6, 19, 30)])
        self.assertEqual(scrapers.parse_nyc_trivia_league_slots("Mixtape Bingo Wednesdays 7:30pm + Astoria Bingo Night"),
                         [("bingo", 2, 19, 30)])

    def test_monthly_nights_are_left_out(self):
        self.assertEqual(scrapers.parse_nyc_trivia_league_slots("Monthly Mixtape Bingo Thursdays, 8pm"), [])

    def test_inline_svg_headers_do_not_swallow_later_cards(self):
        html = "".join([
            _ntl_card("Brooklyn Brewery", "Trivia Thursdays, 7pm + Brooklyn Trivia Nights"),
            _ntl_card("The Factory 380", "Trivia Tuesdays, 7:30pm + Mixtape Bingo Sundays, 7:30pm", "Manhattan Trivia Night"),
            _ntl_card("Vacations Bar", "Mixtape Bingo Sundays, 6pm + Brooklyn Bingo Nights"),
        ])
        events = scrapers.parse_nyc_trivia_league(html, today=date(2026, 12, 15), weeks=1)
        names = sorted(e["name"] for e in events)
        self.assertEqual(names, ["Mixtape Bingo @ The Factory 380", "Mixtape Bingo @ Vacations Bar",
                                 "NYC Trivia Night @ Brooklyn Brewery", "NYC Trivia Night @ The Factory 380"])
        bingo = next(e for e in events if e["name"] == "Mixtape Bingo @ Vacations Bar")
        self.assertEqual(bingo["date"], "2026-12-20T23:00:00+00:00")  # Sunday Dec 20, 6 PM
        self.assertEqual(bingo["venue"], "Vacations Bar (Brooklyn)")

    def test_a_bars_page_gives_its_street_address_in_either_order(self):
        for text, want in (("history East 5th Street 531 New York 10009 NY US Get directions", "531 East 5th Street, New York, NY 10009"),
                           ("per person! 31st Avenue 33-17 11106 NY US", "33-17 31st Avenue, Queens, NY 11106"),
                           ("Come by 712 3rd Avenue New York 10017 NY US", "712 3rd Avenue, New York, NY 10017"),
                           ("Avenue A 170 New York 10009 NY US", "170 Avenue A, New York, NY 10009"),
                           ("Trivia at 7:30 Get directions", None), ("Main Street 12 Hoboken 07030 NJ US", None)):
            self.assertEqual(scrapers.parse_trivia_league_address(f"<html><body><p>{text}</p></body></html>"), want)

    def test_bar_pages_are_read_once_and_a_refusal_stops_the_run(self):
        events = scrapers.parse_nyc_trivia_league(
            "".join(_ntl_card(b, "Trivia Thursdays, 7pm") for b in ("Bar One", "Bar Two", "Bar Three")), today=date(2026, 12, 15), weeks=1)
        asked = []

        def fetch(url):
            asked.append(url)
            if "two" in url:
                raise OSError("refused")
            return "<p>3rd Avenue 712 New York 10017 NY US</p>"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.json")
            scrapers._trivia_league_addresses(events, "", path=path, fetch=fetch)
            self.assertEqual([e.get("address") for e in events], ["712 3rd Avenue, New York, NY 10017", None, None])
            self.assertEqual(len(asked), 2)
            scrapers._trivia_league_addresses(events, "", path=path, limit=0, fetch=fetch)
            self.assertEqual(len(asked), 2)
            self.assertEqual(events[0]["address"], "712 3rd Avenue, New York, NY 10017")


def _pw(title, start, end=None, start_time="20:00", slug="show"):
    return {"_type": "program", "title": title, "slug": {"current": slug},
            "calendar": {"startDate": start, "endDate": end or start, "startTime": start_time}}


class PioneerWorksTest(unittest.TestCase):
    NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)

    def parse(self, *docs):
        return scrapers.parse_pioneer_works({"props": {"pageProps": {"data": list(docs)}}}, now=self.NOW)

    def test_two_night_run_keeps_exact_start_times(self):
        events = self.parse(_pw("Jonathan Richman", "2027-03-10", "2027-03-11", slug="jonathan-richman"))
        self.assertEqual([e["date"] for e in events], ["2027-03-11T01:00:00+00:00", "2027-03-12T01:00:00+00:00"])
        self.assertEqual(events[0]["url"], "https://pioneerworks.org/programs/jonathan-richman")

    def test_cancelled_program_becomes_a_note(self):
        (e,) = self.parse(_pw("[Cancelled] Supper Club with Chama Mama", "2026-12-16", start_time="18:00"))
        self.assertTrue(e["_cancelled"])
        self.assertEqual(e["name"], "Supper Club with Chama Mama")

    def test_past_and_classes_skipped_no_time_flagged(self):
        past = _pw("Old Show", "2026-12-01")
        klass = dict(_pw("Printmaking", "2026-12-20"), _type="class")
        (e,) = self.parse(past, klass, _pw("3ETV", "2026-12-18", start_time=""))
        self.assertTrue(e["time_unknown"])


def _sony(title, day, tod="DOORS 6:00pm <span>|</span> SHOW 8:00pm", prefix=""):
    return (f"<li class='show-group' data-eid='TWL1'><div class='listing-title'>"
            f"{f'<div class={chr(39)}prefix-text{chr(39)}>{prefix}</div>' if prefix else ''}"
            f"<h2 ><a href='/shows/?eid=TWL1'>{title}</a></h2></div>"
            f"<div class='event-meta'><div class='date-display'><time datetime='{day}'>x</time></div>"
            f"<div class='tod'>{tod}</div></div><div class='ticket-link'>"
            f"<a href='https://www.ticketmaster.com/event/0000ABC?brand=sonyhall' class='buy-tickets'>get tickets</a></div></li>")


class SonyHallTest(unittest.TestCase):
    NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)

    def test_show_time_and_ticket_link(self):
        (e,) = scrapers.parse_sony_hall(_sony("Candace Bushnell", "2027-01-14"), now=self.NOW)
        self.assertEqual(e["date"], "2027-01-15T01:00:00+00:00")
        self.assertEqual(e["url"], "https://sonyhall.com/shows/?eid=TWL1")
        self.assertIn("ticketmaster.com", e["ticket_url"])
        self.assertEqual(e["venue"], "Sony Hall")

    def test_cancelled_card_is_a_note(self):
        html = _sony("ÖOF TATATÁ ft. Jason Momoa", "2026-12-18", "DOORS 10:30pm <span>|</span> SHOW 11:00pm",
                     prefix="This Event Has Been Canceled")
        (e,) = scrapers.parse_sony_hall(html, now=self.NOW)
        self.assertTrue(e["_cancelled"])
        self.assertEqual(e["date"], "2026-12-19T04:00:00+00:00")


ARTWRLD = """
<a class="cx-card cx-item" data-type="opening" data-date="2026-12-17" href="/exhibit/dana-levy">
  <p class="cx-card-when">Opens Thursday 6:00 – 8:00 PM</p>
  <p class="cx-card-title">Dana Levy: DIARY OF A VACANT HOUSE</p><p class="cx-card-meta">Field Projects · Chelsea</p></a>
<a class="cx-card cx-item" data-type="opening" data-date="2026-12-17" href="/exhibit/maravilla">
  <p class="cx-card-when">Opens Thursday</p>
  <p class="cx-card-title">Guadalupe Maravilla</p><p class="cx-card-meta">Creative Time · Lower East Side</p></a>
<table><tr class="cx-item" data-type="opening" data-date="2027-01-07">
  <td><a href="/exhibit/1996">Richard Renaldi: 1996</a></td><td>ClampArt</td><td>Chelsea</td><td>Thu, Jan 7</td><td>6:00pm - 8:00pm</td></tr>
<tr class="cx-item" data-type="opening" data-date="2027-06-07">
  <td><a href="/exhibit/far">Too Far Out</a></td><td>Somewhere</td><td>Chelsea</td><td>Mon, Jun 7</td><td>—</td></tr></table>
"""


class ArtwrldTest(unittest.TestCase):
    def setUp(self):
        self.events = scrapers.parse_artwrld(ARTWRLD, pins={"dana-levy": (40.75, -74.0)}, today=date(2026, 12, 15))
        self.by_venue = {e["venue"]: e for e in self.events}

    def test_card_reception_time_takes_end_ampm(self):
        e = self.by_venue["Field Projects"]
        self.assertEqual(e["date"], "2026-12-17T23:00:00+00:00")
        self.assertEqual(e["name"], "Opening: Dana Levy: DIARY OF A VACANT HOUSE")
        self.assertEqual((e["lat"], e["lng"]), (40.75, -74.0))
        self.assertEqual(e["url"], "https://www.artwrld.com/exhibit/dana-levy")

    def test_table_rows_kept_and_first_days_without_a_reception_dropped(self):
        self.assertNotIn("Creative Time", self.by_venue)
        self.assertEqual(self.by_venue["ClampArt"]["date"], "2027-01-07T23:00:00+00:00")

    def test_beyond_window_dropped(self):
        self.assertNotIn("Somewhere", self.by_venue)


if __name__ == "__main__":
    unittest.main()
