"""Swing, contra and country dance sources (dance_readers.py), and the checks that catch a misread listing."""
import os
import tempfile
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import dance_readers as D
import listing_checks
import scrapers as S
import source_health
import venues_geo

NOW = datetime(2026, 12, 24, 12, tzinfo=ZoneInfo("America/New_York"))

LINDYLAND = """<p>LINDYLAND SPIRIT OF THE SAVOY<br />At the spectacular St. Paul&#8217;s St. Andrews Sanctuary<br />
7:30 LINDY WORKSHOP | fun material<br />8:15 Free Beginner Swing Class (open)<br />8:45PM LIVE MUSIC</p>
<p>TICKETS:<br />$25 EARLY BIRD GENERAL ADMISSION (thru DEC 5th)<br />$30 GENERAL ADMISSION<br />$35 DOOR (Day of)<br />
$40 LINDY WORKSHOP (in advance)<br />$20 STUDENTS (with valid ID)</p>
<p><a href="https://www.eventbrite.com/e/lindyland-tickets-1">Tickets</a></p>"""


def night(date, title, body):
    return f"<p><strong>{date}</strong></p><h4><span>{title}</span></h4>{body}<hr />"


def week(*nights, modified="2026-12-24T04:48:21"):
    return D.parse_swing_week([{"link": "https://s.example/week/", "modified": modified, "content": {"rendered": "".join(nights)}}], now=NOW)


class SwingWeek(unittest.TestCase):
    def test_price_time_place_and_link(self):
        [e] = week(night("Saturday, December 26", "Lindyland&#8217;s Year Ending Swing Spectacular", LINDYLAND))
        self.assertEqual(e["price"], "$30–$35")   # not "Free", which is the beginner class
        self.assertEqual(e["venue"], "St Paul St Andrew United Methodist Church")
        self.assertEqual(e["url"], "https://www.eventbrite.com/e/lindyland-tickets-1")

    def test_a_date_inside_the_text_starts_no_new_event(self):
        events = week(night("Wednesday, December 30", "New Year&#8217;s Eve Eve",
                            "<p>Wednesday, December 30th, 2026<br />doors at 7pm / ends at 1am<br />Three West Club, 3 West 51st</p>"))
        self.assertEqual([(e["name"], e["venue"]) for e in events], [("New Year’s Eve Eve", "Three West Club")])

    def test_a_night_off_is_a_note_with_its_usual_room(self):
        events = week(night("Tuesday, December 29", "Midtown Swings", "<p>Cancelled</p>"),
                      night("Tuesday, January 5", "Midtown Swings", "<p>Danznik Studios<br />9:00pm<br />$25</p>"))
        off = [e for e in events if e.get("_cancelled")]
        self.assertEqual([(e["name"], e["venue"]) for e in off], [("Midtown Swings", "Danznik Studios")])
        self.assertEqual([e["price"] for e in events if not e.get("_cancelled")], ["$25"])

    def test_a_weekday_copied_from_last_years_calendar(self):
        [e] = week(night("Thursday, January 29", "Friday Night Blues", "<p>Hungarian House, 8:00pm, $20</p>"))
        self.assertTrue(e["date"].startswith("2027-01-30"), e["date"])

    def test_a_listing_without_a_known_room_is_left_out(self):
        self.assertEqual([e for e in week(night("Monday, December 28", "Community Fund", "<p>Please give. 7pm</p>")) if not e.get("_cancelled")], [])

    def test_a_new_layout_raises(self):
        with self.assertRaises(ValueError):
            week("<div>Swing dancing this week</div>")


CARD = ('<a class="event-card" href="/e/{slug}/"><div class="event-card__badge-text">{kind}</div><h3>{name}</h3>'
        '<div class="event-card__details-lines"><div class="event-card__detail-line">{when}</div><div class="event-card__detail-line">{room}</div></div></a>')


class OtherDances(unittest.TestCase):
    def test_contra_prices(self):
        self.assertEqual(D.contra_price("Admission $15 for Regular Admission, $9 For Students"), "$15")

    def test_cdny_titles(self):
        [a, b] = D.tidy_cdny([{"name": "*Boxing Day* Contra Dance "}, {"name": "Winter Meltdown"}, {"name": "Board Meeting"}])
        self.assertEqual((a["name"], b["name"]), ("Boxing Day Contra Dance", "Winter Meltdown (Country Dance New York)"))

    def test_nyc_swings_without_cards_raises(self):
        with self.assertRaises(ValueError):
            D.parse_nyc_swings("<main>Welcome</main>", "https://www.nycswings.net/", now=NOW)

    def test_line_dancing_is_dance_in_any_room(self):
        for title in ("Molly & June's Honky Tonk: Line Dancing & Country Swing", "Weekly Swing Dance Party", "Boxing Day Contra Dance"):
            self.assertEqual(S.guess_category(title, "music"), "dance", title)
        for title, default in (("Aztec Two-Step", "music"), ("Kid Congo & Contra Band", "music"), ("Line Dance Fitness", "dance class")):
            self.assertEqual(S.guess_category(title, default), default, title)

    def test_every_hall_is_on_the_map(self):
        for hall in ("The Church of the Village", "Camp Friendship", "The Empress Room", "Three West Club", "New Yorker Hotel", "Danznik Studios",
                     "St Paul St Andrew United Methodist Church"):
            self.assertIsNotNone(venues_geo.known_pin(hall), hall)

    def test_the_sources_are_crawled(self):
        names = {v["name"] for v in S.VENUES}
        self.assertLessEqual({"NYC Swings", "Country Dance New York (CDNY)", "Brooklyn Contra", "This Week in Swing NYC"}, names)


class CancelledNight(unittest.TestCase):
    def test_other_sources_copies_go_whatever_they_call_the_room(self):
        date = "2026-12-30T02:00:00+00:00"
        row = lambda source, name, venue, **more: {"venue": source, "events": [{"name": name, "date": date, "url": "", "venue": venue, **more}]}
        sources = [row("This Week in Swing NYC", "Midtown Swings", "Danznik Studios", _cancelled=True),
                   row("DanceUS", "Intro to Lindy Hop: Beginner Class at Midtown Swings", "Danznik Studios – NYC (Midtown Swings)"),
                   row("Other", "Tango Night", "Danznik Studios")]
        S.drop_cancelled_events(sources)
        self.assertEqual([e["name"] for v in sources for e in v["events"] if not e.get("_cancelled")], ["Tango Night"])


class GuideCopies(unittest.TestCase):
    def test_the_organizers_listing_stays_and_takes_the_price(self):
        room = "St Paul St Andrew United Methodist Church"
        own = {"name": "Lindyland Spirit of the Savoy", "date": "2026-12-27T00:00:00+00:00", "venue": room, "price": None, "category": "community"}
        guide = [{"name": "Lindyland’s Year Ending Swing Spectacular", "date": "2026-12-27T01:45:00+00:00", "venue": room, "price": "$30–$35", "category": "dance"},
                 {"name": "Late Swing Dance", "date": "2026-12-27T01:45:00+00:00", "venue": room, "price": "$10", "category": "dance"}]
        results = [{"venue": "Jumpin", "events": [own]}, {"venue": "This Week in Swing NYC", "events": guide}]
        self.assertEqual(D.drop_guide_copies(results), 1)
        self.assertEqual((own["price"], own["category"]), ("$30–$35", "dance"))
        self.assertEqual([e["name"] for e in results[1]["events"]], ["Late Swing Dance"])

    def test_a_class_does_not_replace_the_party(self):
        at = {"date": "2027-01-06T02:00:00+00:00", "venue": "Danznik Studios"}
        results = [{"venue": "NYC Swings", "events": [{"name": "Intro to Lindy Hop: Beginner Class at Midtown Swings", "category": "dance", **at}]},
                   {"venue": "This Week in Swing NYC", "events": [{"name": "Midtown Swings", "price": "$25", "category": "dance", **at}]}]
        self.assertEqual(D.drop_guide_copies(results), 0)


class MisreadListings(unittest.TestCase):
    def test_schedule_lines_and_called_off_events_are_dropped(self):
        rows = [{"name": n, "date": "2099-01-05T00:00:00+00:00", "venue": "Hall", "url": "https://g.example/", "description": d} for n, d in (
            ("doors at 7pm / ends at 1am", ""), ("7:00pm - 9:00pm", ""), ("Winter Recital", "THIS EVENT HAS BEEN POSTPONED."), ("Swing Night", "Live band."))]
        self.assertEqual([e["name"] for e in S._clean_scraped_events(rows)], ["Swing Night"])

    def test_real_titles_stay(self):
        for title in ("The Doors Tribute", "21 Savage", "7 Minutes in Heaven", "Ticket to Ride", "Open House New York"):
            self.assertFalse(listing_checks.broken_title(title), title)

    def test_a_contradiction_is_reported_once(self):
        venues = [{"venue": "Guide", "events": [
            {"name": "Lindy Night", "price": "Free", "description": "$30 general admission", "url": "u", "date": "2027-01-01"},
            {"name": "Blues Night", "venue": "This Week in Swing NYC", "url": "u", "date": "2027-01-02"},
            {"name": "Free Jam", "price": "Free", "description": "Free entry, tickets $20 for the VIP table", "url": "u", "date": "2027-01-03"}]}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "seen.json")
            self.assertEqual([p["title"] for p in source_health.new_problems(venues, path)], ["Lindy Night", "Blues Night"])
            self.assertEqual(source_health.new_problems(venues, path), [])


if __name__ == "__main__":
    unittest.main()
