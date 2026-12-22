"""Bay Area board game shops read from their own calendars (sf_game_stores)."""

import os
import sys
import unittest
from datetime import date, datetime, time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers
import sf_game_stores as G
import sf_scrapers
import template

U = "https://example.org/"
TODAY = date(2026, 12, 21)


def when(events):
    return [datetime.fromisoformat(e["date"]).astimezone(G.PACIFIC).strftime("%m-%d %H:%M") for e in events]


def ms(*parts):
    return int(datetime(*parts, tzinfo=G.PACIFIC).timestamp() * 1000)


def resp(text="", data=None):
    return mock.Mock(status_code=200, text=text, json=lambda: data, raise_for_status=lambda: None)


class GameStoreCase(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(G, "_today", return_value=TODAY)
        p.start()
        self.addCleanup(p.stop)


class TestGamePost(GameStoreCase):
    def test_reads_the_month_grid_and_drops_closures_and_private_campaigns(self):
        def li(cls, title):
            return f'<li class="event {cls}"><span class="title confirmed">{title}</span></li>'
        page = "<ul>" + "".join([
            li("d20261216 t180000", "Warhammer 40K &amp; AoS"),   # past
            li("d20261223 t180000", "MtG Commander!"),
            li("d20261224_20261225 all-day", "Closing Early - Happy Holidays!"),
            li("d20261224 t180000", "Dungeons &amp; Dragons Adventurere's League!"),
            li("d20261225_20261226 all-day", "Closed - Happy Holidays!"),
            li("d20261225 t180000", "MtG Friday Night Magic"),
            li("d20261229 t183000", "Coriolis: Mercy of the Icons, Session 17"),
            li("d20270107 t170000", "PF1, Alice and Travis"),
            li("d20270107 t180000", "Dungeons &amp; Dragons Adventurere's League!"),
        ]) + "</ul>"
        ev = G.parse_game_post(page, U)
        self.assertEqual(when(ev), ["12-23 18:00", "01-07 18:00"])
        self.assertEqual([e["name"] for e in ev],
                         ["MtG Commander at Game Post", "Dungeons & Dragons Adventurers League at Game Post"])
        self.assertEqual(ev[0]["address"], "689 3rd St, San Francisco, CA 94107")

    def test_a_page_without_its_calendar_is_an_error_not_an_empty_week(self):
        with mock.patch.object(G, "_get", return_value="<p>Game Nights</p>"), self.assertRaises(ValueError):
            G.scrape_game_post(U, None)


class TestDogpatch(GameStoreCase):
    def test_price_place_and_closed_days(self):
        def item(title, start, excerpt="", **loc):
            return {"title": title, "startDate": start, "fullUrl": "/events1/x", "excerpt": excerpt,
                    "location": loc or {"addressTitle": "Dogpatch Games"}}
        ev = G.parse_dogpatch({"upcoming": [
            item("FREE Adult Dungeons and Dragons 101", ms(2026, 12, 21, 18, 30)),
            item("Holiday Hours 10am - 4pm", ms(2026, 12, 24, 10)),
            item("CLOSED", ms(2026, 12, 25, 14)),
            item("MTG Commander Night", ms(2026, 12, 25, 18)),
            item("Learn + Play: The White Castle", ms(2027, 1, 7, 18, 30), "<p>$20 for non-members, $10 Basic Members, Premier Members Free.</p>"),
            item("Recreational Board Game League: Wednesdays", ms(2027, 1, 13, 19)),
            item("Special Event: Game Night at Love Potion Library", ms(2027, 1, 14, 18), "$10", addressTitle="Love Potion Library",
                 addressLine1="284 Noe Street", addressLine2="San Francisco, California, 94114"),
        ]})
        self.assertEqual(when(ev), ["12-21 18:30", "01-07 18:30", "01-14 18:00"])
        self.assertEqual([e["price"] for e in ev], ["Free", "$20", "$10"])
        self.assertEqual([e["address"].split(",")[0] for e in ev], ["1095 Tennessee St", "1095 Tennessee St", "284 Noe Street"])


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:a
DTSTART;TZID=America/Los_Angeles:20260601T180000
RRULE:FREQ=WEEKLY;BYDAY=MO
SUMMARY:Open Gaming Night
DESCRIPTION:Prizing: $18 store credit. Participants may pay the $12/person reservation fee.
END:VEVENT
BEGIN:VEVENT
UID:b
DTSTART;TZID=America/Los_Angeles:20260604T190000
RRULE:FREQ=WEEKLY;BYDAY=TH,FR
SUMMARY:Board Game Night
END:VEVENT
BEGIN:VEVENT
UID:c
DTSTART;VALUE=DATE:20270104
SUMMARY:CLOSED for a private event
END:VEVENT
BEGIN:VEVENT
UID:d
DTSTART;TZID=America/Los_Angeles:20270109T170000
SUMMARY:Board Game Night at Ferry Building
LOCATION:Ferry Building\\, 1 Ferry Building\\, San Francisco\\, CA 94105\\, USA
END:VEVENT
END:VCALENDAR
"""


class TestGoogleCalendarStores(GameStoreCase):
    def setUp(self):
        super().setUp()

        class Now(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 21, 12, tzinfo=G.PACIFIC).astimezone(tz)
        for p in (mock.patch.object(scrapers, "datetime", Now), mock.patch.object(scrapers._SESSION, "get", side_effect=self.fetch)):
            p.start()
            self.addCleanup(p.stop)

    def fetch(self, url, **kw):
        if "basic.ics" in url:
            return resp(ICS)
        if "editmysite" in url:
            self.ids = [v for k, v in kw["params"] if k == "ids[]"]
            return resp(data={"data": [{
                "name": "Board Game Night - 12/24/26", "absolute_site_link": U + "ticket", "price": {"low_formatted": "$5.00"},
                "product_type_details": {"start_date": "2026-12-24", "start_time": "6:30 PM"}}]})
        if url == "https://www.victorypointcafe.com/":
            return resp("<p>Holiday Hours</p> THURS 12/24 : 12pm-6pm<br>FRI 12/25 : CLOSED<br>THURS 12/31: 9am-6pm FRI 01/01: CLOSED")
        return resp('<iframe src="https://calendar.google.com/calendar/embed?src=abc%40group.calendar.google.com"></iframe>'
                    '"featuredEventIds":["AB1","22"],"actionButtonConfig":{}')

    def test_victory_point_drops_nights_outside_its_holiday_hours(self):
        ev = sorted(G.scrape_victory_point(U, None), key=lambda e: e["date"])
        # Dec 24, 25, 31 and Jan 1 come from the home page; Jan 4 from the calendar's own closure.
        self.assertEqual(when(ev)[:6], ["12-21 18:00", "12-28 18:00", "01-07 19:00", "01-08 19:00", "01-09 17:00", "01-11 18:00"])
        self.assertEqual((ev[0]["name"], ev[0]["price"]), ("Open Gaming Night at Victory Point Cafe", "$12"))

    def test_gamescape_ticket_wins_over_the_repeating_entry(self):
        ev = {w: e for e in G.scrape_gamescape(U, None) for w in when([e])}
        self.assertEqual(self.ids, ["AB1", "22"])
        self.assertEqual((ev["12-24 18:30"]["price"], ev["12-24 18:30"]["url"]), ("$5", U + "ticket"))
        self.assertNotIn("12-24 19:00", ev)
        self.assertEqual((ev["01-07 19:00"]["price"], ev["01-07 19:00"]["url"]), (None, U + "#board-game-night"))
        away = ev["01-09 17:00"]
        self.assertEqual((away["name"], away["venue"], away["lat"]), ("Board Game Night at Ferry Building", "Ferry Building", None))


class TestSameHourGames(GameStoreCase):
    def test_games_at_the_same_hour_stay_separate_cards(self):
        page = "".join(f'<li class="event d20261223 t180000"><span class="title">{t}</span></li>'
                       for t in ("MtG Commander!", "Pokemon League", "Warhammer 40K &amp; AoS"))
        ev = [dict(e, _source_venue="Game Post of San Francisco", venue_url=U) for e in G.parse_game_post(page, U)]
        self.assertEqual(len(template._merge_duplicates(ev)), 3)


class TestHolidayHours(unittest.TestCase):
    def test_parse(self):
        got = G.parse_holiday_hours("THURS 12/24 : 12pm-6pm FRI 12/25 : CLOSED SAT 01/02: 10am-1am", TODAY)
        self.assertEqual(got, {date(2026, 12, 24): (time(12), time(18)), date(2026, 12, 25): None, date(2027, 1, 2): (time(10), time(1))})
        self.assertTrue(G._open_at(datetime(2027, 1, 2, 21), got))
        self.assertFalse(G._open_at(datetime(2026, 12, 24, 18), got))
        self.assertFalse(G._open_at(datetime(2026, 12, 25, 13), got))
        self.assertTrue(G._open_at(datetime(2026, 12, 26, 13), got))


class TestGuildhouse(GameStoreCase):
    def test_holidays_prices_and_categories(self):
        def ev(title, start, desc="", tags=(), all_day=False):
            return {"when": {"start": {"millis": start}, "allDay": all_day},
                    "content": {"summary": {"text": title}, "description": {"text": desc}, "tagset": {"tags": {"default": list(tags)}}}}
        magic = ("just show up on any Friday we're open", ("MTG", "Freeplay", "Free"))
        got = G.parse_guildhouse({"events": [
            ev("Riftbound - Nexus Night", ms(2026, 12, 23, 19), "Entry Fee: $10 Pack per win", ("TCG",)),
            ev("Friday Night Magic: Casual Commander", ms(2026, 12, 25, 17), *magic),
            ev("CLOSURE - Parlor Closed All Day", ms(2026, 12, 31), all_day=True),
            ev("New Years Event Ticketed Event", ms(2026, 12, 31, 21), tags=("Party",)),
            ev("Friday Night Magic: Casual Commander", ms(2027, 1, 1, 17), *magic),
            ev("Friday Night Magic: Casual Commander", ms(2027, 1, 8, 17), *magic),
        ]}, U)
        self.assertEqual(when(got), ["12-23 19:00", "12-31 21:00", "01-08 17:00"])
        self.assertEqual([e["price"] for e in got], ["$10", None, "Free"])
        self.assertEqual([e["category"] == "games" for e in got], [True, False, True])


class TestWiring(unittest.TestCase):
    def test_sources_replace_the_typed_table(self):
        names = {s["name"] for s in sf_scrapers.SF_VENUES}
        self.assertLessEqual({s["name"] for s in G.SF_GAME_STORE_SOURCES}, names)
        self.assertNotIn("Bay Area Board Games", names)
        self.assertFalse(hasattr(sf_scrapers, "_BAY_AREA_BOARD_GAMES"))


if __name__ == "__main__":
    unittest.main()
