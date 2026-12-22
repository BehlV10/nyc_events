"""Bay Area dance nights and pub quizzes read from the organizers' own pages (sf_weekly_nights)."""

import base64
import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sf_direct_venue_pages as sdvp
import sf_scrapers
import sf_weekly_nights as W

U = "https://example.org/"


def when(events):
    return [datetime.fromisoformat(e["date"]).astimezone(W.PACIFIC).strftime("%Y-%m-%d %H:%M") for e in events]


class TestDanceReaders(unittest.TestCase):
    def test_woodchoppers_skips_closed_weeks_and_mends_last_years_number(self):
        page = ("<p>$20 admission</p><h1>December 22, 2026 – Nick Rossi and his Swing Six: 9:00-11:30pm – After-Hours Jam</h1>"
                "<h1>December 29, 2026 – Closed for the Holidays and Floor Refinishing</h1>"
                "<h1>January 5, 2026 – Clint Baker’s Golden Gate Swing Band</h1><h2>Band Schedule</h2>")
        ev = W.parse_woodchoppers(page, U, today=date(2026, 12, 21))
        self.assertEqual(when(ev), ["2026-12-22 21:00", "2027-01-05 21:00"])
        self.assertEqual(ev[0]["name"], "Woodchopper's Ball: Nick Rossi and his Swing Six")
        self.assertEqual({e["price"] for e in ev}, {"$20"})

    def test_cats_corner_keeps_open_wednesdays_at_its_new_hall(self):
        def day(label, title):
            return (f'<dt class="simcal-day-label">{label}</dt><dd><span class="simcal-event-title">{title}</span></dd>')
        page = ("<p>9-11:30 PM- Live Music Dance Party</p><p>$15 general admission</p><p>435 Broadway Street, SF</p><dl>"
                + day("December 23, 2026", "Closed for Holidays") + day("December 26, 2026", "Swing Lesson at Ashkenaz")
                + day("January 13, 2027", "Macy Blackman &amp; The Mighty Fines") + "</dl>")
        ev = W.parse_cats_corner(page, U)
        self.assertEqual(when(ev), ["2027-01-13 21:00"])
        self.assertEqual((ev[0]["name"], ev[0]["price"]), ("Cat's Corner Swing Dance: Macy Blackman & The Mighty Fines", "$15"))
        self.assertEqual(W.parse_cats_corner(page.replace("435 Broadway", "1 New St"), U), [])

    def test_mission_city_swing_reads_each_row(self):
        hall = "Location: Russian Center of San Francisco, 2460 Sutter St, San Francisco, CA 94115"
        page = (f"<table><tr><td>Dec 23, 2026</td><td>{hall} Dance from 9pm – midnight.</td></tr>"
                "<tr><td>Feb 10, 2027</td><td>Venue Closed!</td></tr>"
                "<tr><td>Jan 24, 2027</td><td>Location: Polish Club, 3040 22nd St, San Francisco, CA 94110 Open dancing from 4-6pm</td></tr>"
                "<tr><td>(To be confirmed) March 21, 2027</td><td>Location: Polish Club, 3040 22nd St, San Francisco, CA 94110 "
                "Open dancing from 4-6pm</td></tr></table>")
        ev = W.parse_mission_city_swing(page, U)
        self.assertEqual(when(ev), ["2026-12-23 21:00", "2027-01-24 16:00"])
        self.assertEqual([(e["venue"], e["price"]) for e in ev], [("Russian Center of San Francisco", "$10"), ("Polish Club", "$15")])

    def test_mission_fusion_first_and_third_saturdays(self):
        self.assertEqual(W.mission_fusion_dates({}, date(2026, 12, 21)), [date(2027, 1, 2), date(2027, 1, 16)])
        # Easter 2026 is April 5: the Saturday before it is off, and so is the campout in May.
        self.assertEqual(W.mission_fusion_dates({}, date(2026, 4, 1), 60), [date(2026, 4, 18), date(2026, 5, 2)])

    def test_mission_fusion_list_wins_in_the_year_it_is_for(self):
        listed = W.parse_mission_fusion_list("January 3, 17 June 6 June 20 @ The Grove")
        self.assertEqual(listed, {1: ({3, 17}, set()), 6: ({6}, {20})})
        self.assertEqual(W.mission_fusion_dates(listed, date(2026, 6, 1), 30), [date(2026, 6, 6)])
        self.assertEqual(W.mission_fusion_dates(listed, date(2027, 1, 1), 31), [date(2027, 1, 2), date(2027, 1, 16)])

    def test_lindy_drops_a_rained_out_sunday(self):
        news = "<h2>Sunday, November 29,2026: Lindy in the Park is CANCELED due to rain</h2><h2>30th Anniversary: Aug 30, 2026</h2>"
        self.assertEqual(W.parse_lindy_cancellations(news), {date(2026, 11, 29)})
        events = [{"date": "2026-11-29T19:00:00+00:00"}, {"date": "2026-12-06T19:00:00+00:00"}]
        with mock.patch.object(W, "scrape_verified_venue_page", return_value=events), mock.patch.object(W, "_get", return_value=news):
            self.assertEqual(W.scrape_lindy_in_the_park(U, None), events[1:])

    def test_cigar_bar_calendar_and_event_page(self):
        path = "/index.php/monthly-calendar/cigar-bar-grill/live-salsa/x"
        page = (f'<a href="{path}">Salsa Night with Live Band: Orquesta Selvason - Saturday, January 2, 2027</a>'
                f'<a href="{path}">Takeover Wednesdays: Industry Night – DJ Mobando - December 23, 2026</a>'
                f'<a href="{path}">Cigar Bar - Dining, Cocktails, and Fine Cigars - Sunday, December 27, 2026</a>')
        rows = W.parse_cigar_bar_calendar(page, U)
        self.assertEqual([r[:2] for r in rows], [("Salsa Night with Live Band: Orquesta Selvason", date(2027, 1, 2)),
                                                 ("Takeover Wednesdays: Industry Night – DJ Mobando", date(2026, 12, 23))])
        self.assertEqual(W.parse_cigar_bar_event("<p>Event Date 01-02-2027 9:30 pm Individual Price $20</p>"), ((21, 30), "$20"))
        self.assertEqual(W.parse_cigar_bar_event("<p>Individual Price $8.00</p>"), (None, "$8"))

    def test_wednesday_night_hop_drops_closed_weeks_and_classes(self):
        def e(name, path):
            return {"name": name, "url": f"https://wednesdaynighthop.com/event/{path}/", "category": "music"}
        got = [e("WNH is closed", "20261223-wnh-is-closed"), e("DJ Dance Party", "20270106-dance-party"),
               e("Beginner Lindy Hop", "january-2027-beginners-class-series/2027-01-06")]
        with mock.patch.object(sf_scrapers, "scrape_jsonld_sf", return_value=got):
            self.assertEqual([x["name"] for x in sf_scrapers.scrape_wednesday_night_hop(U, None)], ["Wednesday Night Hop: DJ Dance Party"])

    def test_verdi_club_leaves_the_woodchoppers_ball_to_its_own_page(self):
        got = [{"name": "The Woodchopper’s Ball"}, {"name": "Milonga Malevaje"}]
        with mock.patch.object(sf_scrapers, "scrape_jsonld_sf", return_value=got):
            self.assertEqual(sf_scrapers.scrape_verdi_club(U, None), got[1:])


class TestAlbertos(unittest.TestCase):
    HOME = "<p>Salsa Fridays Lessons All Levels Doors Open 8:00pm 8:30 pm Salsa Lesson</p>"
    ICS = ("BEGIN:VEVENT\nUID:a\nDTSTART;VALUE=DATE:20210528\nRRULE:FREQ=WEEKLY;BYDAY=FR\nEXDATE;VALUE=DATE:20261225\nSUMMARY:Salsa with Pantea\nEND:VEVENT\n"
           "BEGIN:VEVENT\nUID:b\nDTSTART;VALUE=DATE:20260126\nRRULE:FREQ=WEEKLY;UNTIL=20261115;BYDAY=MO\nSUMMARY:Bachata with Alex\nEND:VEVENT\n"
           "BEGIN:VEVENT\nUID:c\nDTSTART;VALUE=DATE:20270108\nSUMMARY:CLOSED private party\nEND:VEVENT\n")

    def test_repeats_exceptions_and_closed_days(self):
        entries = W.ics_dates(self.ICS, date(2026, 12, 18), date(2027, 1, 15))
        ev = W.build_albertos(self.HOME, entries, U)
        self.assertEqual(when(ev), ["2026-12-18 20:30", "2027-01-01 20:30", "2027-01-15 20:30"])

    def test_no_time_on_the_page_is_marked_unknown(self):
        ev = W.build_albertos("<p></p>", [(date(2027, 1, 1), "Salsa")], U)
        self.assertTrue(ev[0]["_time_unknown"])

    def test_calendar_ids(self):
        src = base64.b64encode(b"club@gmail.com").decode().rstrip("=")
        page = f'<iframe src="https://calendar.google.com/calendar/embed?src={src}&amp;src=en.usa%23holiday%40group.v.calendar.google.com"></iframe>'
        self.assertEqual(W._calendar_ids(page), ["club@gmail.com"])


class TestBrainstormer(unittest.TestCase):
    def test_only_dated_bay_area_quizzes(self):
        def box(venue, street, city, rest):
            return f'<div class="row"><div><h3>{venue}</h3><p>{street}</p><p>{city}</p></div><div>{rest}<a href="/Venues/VenueDetail/1">Quiz Info</a></div></div>'
        on = "<span>Wednesday, January 6, 2027</span> <span>7:00 PM - 9:00 PM</span>"
        page = "<div>" + "".join([
            box("Hapa's - San Jose", "59 Barack Obama Blvd", "San Jose, CA 95110", on),
            box("Bay Street", "5616 Bay Street", "Emeryville, CA 94608", "Date of the next quiz to be confirmed."),
            box("Murphys Pourhouse", "350 Main St", "Murphys, CA 95247", on),
            box("The Public Market", "5959 Shellmound St.", "Emeryville, CA 94608", on)]) + "</div>"
        ev = W.parse_brainstormer(page, U)
        self.assertEqual([e["name"] for e in ev], ["Brainstormer Trivia at Hapa's San Jose"])
        self.assertEqual(when(ev), ["2027-01-06 19:00"])
        self.assertEqual(ev[0]["address"], "59 Barack Obama Blvd, San Jose, CA 95110")
        self.assertEqual(ev[0]["url"], U + "Venues/VenueDetail/1")


class TestTypedTablesAreGone(unittest.TestCase):
    def test_no_typed_dance_or_trivia_rows(self):
        self.assertFalse(hasattr(sf_scrapers, "_BAY_AREA_SWING_AND_DANCE"))
        self.assertFalse(hasattr(sf_scrapers, "_BAY_AREA_TRIVIA"))
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        self.assertLessEqual({s["name"] for s in W.SF_WEEKLY_NIGHT_SOURCES} | {"Wednesday Night Hop", "Temescal Brewing", "Pond Farm Brewing"}, names)

    def test_weekly_trivia_pages_match_their_own_words(self):
        said = {"Temescal Brewing": "Weekly trivia with your host RYAN is every Wednesday rain or shine starting at 7PM sharp.",
                "Pond Farm Brewing": "TRIVIA NIGHT EVERY MONDAY • MUSIC EVERY SATURDAY"}
        for s in sdvp.SF_DIRECT_VENUE_PAGE_SOURCES:
            if s["name"] in said:
                self.assertRegex(said.pop(s["name"]).lower(), s["kwargs"]["match_pattern"].lower())
        self.assertFalse(said)


if __name__ == "__main__":
    unittest.main()
