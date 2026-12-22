"""Listings found wrong on 2026-12-13: finished Film Forum Q&As, cancelled shows, UCB's Los Angeles theatre,
door times shown as start times, and the Q.E.D. Astoria crash."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chicago_scrapers  # noqa: E402
import scrapers  # noqa: E402
import sf_scrapers  # noqa: E402

EASTERN = ZoneInfo("America/New_York")
CENTRAL = ZoneInfo("America/Chicago")
PACIFIC = ZoneInfo("America/Los_Angeles")


def _local(e, tz):
    return datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(tz)


def _cards(html_text, **kwargs):
    with mock.patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(html_text, "html.parser")):
        return scrapers.scrape_html_cards(kwargs.pop("url"), "ua", **kwargs)


def _source(rows, name):
    return next(v for v in rows if v["name"] == name)


class FilmForumTests(unittest.TestCase):
    def test_donyc_rows_are_dropped_and_the_cinemas_own_stay(self):
        results = [
            {"venue": "DoNYC Citywide", "events": [
                {"name": "ROME, OPEN CITY Introduced by Ingrid and Isabella Rossellini", "venue": "Film Forum",
                 "date": "2026-12-19T00:50:00+00:00", "url": "https://filmforum.org/films/now_playing"},
                {"name": "Son of a Band", "venue": "Union Pool", "date": "2026-12-19T01:00:00+00:00", "url": "https://x.com/a"}]},
            {"venue": "Film Forum", "events": [
                {"name": "FATHERLAND", "venue": "Film Forum", "date": "2026-12-17T21:40:00+00:00",
                 "url": "https://filmforum.org/film/fatherland"}]},
        ]
        self.assertEqual(scrapers.drop_donyc_film_forum(results), 1)
        self.assertEqual([e["name"] for r in results for e in r["events"]], ["Son of a Band", "FATHERLAND"])

    def test_stale_highlights_are_gone(self):
        with open(os.path.join(os.path.dirname(scrapers.__file__), "highlights.json"), encoding="utf-8") as f:
            stale = [h["id"] for h in json.load(f) if str(h.get("start_date", "")).startswith("2026-12")
                     and (h.get("match") or {}).get("name_contains", "").startswith(("rome, open city", "nelly and monsieur"))]
        self.assertEqual(stale, [])


class CancelledShowTests(unittest.TestCase):
    URL = "https://pioneerworks.org/programs"

    def setUp(self):
        self.first = datetime.now(EASTERN).date() + timedelta(days=5)
        if self.first.day > 27:   # keep "Month 18 – 19" inside one month
            self.first = (self.first + timedelta(days=5)).replace(day=2)
        self.second = self.first + timedelta(days=1)
        self.page = (
            f'<article><a href="/programs/son-lux"></a><header><ul><li>{self.first:%B} {self.first.day} – {self.second.day}, '
            f'{self.first.year}</li></ul><a href="/programs/son-lux"><h3>[Cancelled] Son Lux with Samora Pinderhughes, Vines'
            f'</h3></a></header></article>'
            f'<article><header><ul><li>{self.first:%B} {self.first.day}, {self.first.year}</li></ul>'
            f'<a href="/programs/3etv"><h3>3ETV</h3></a></header></article>')

    def _event(self, name, venue, day, url="https://seatgeek.com/x"):
        return {"name": name, "venue": venue, "url": url,
                "date": datetime(day.year, day.month, day.day, 20, tzinfo=EASTERN).isoformat()}

    def test_venue_cancellation_removes_every_sources_listing(self):
        # Pioneer Works' own data (pioneerworks.org/programs __NEXT_DATA__) keeps cancelled programs with
        # "[Cancelled]" in the title; the reader turns each night into a note.
        self.assertIs(_source(scrapers.VENUES, "Pioneer Works")["scraper"], scrapers.scrape_pioneer_works)
        docs = [{"_type": "program", "slug": {"current": "son-lux"},
                 "title": "[Cancelled] Son Lux with Samora Pinderhughes, Vines",
                 "calendar": {"startDate": self.first.isoformat(), "endDate": self.second.isoformat(), "startTime": "19:30"}},
                {"_type": "program", "slug": {"current": "3etv"}, "title": "3ETV",
                 "calendar": {"startDate": self.first.isoformat(), "startTime": ""}}]
        own = scrapers.parse_pioneer_works({"props": {"pageProps": {"data": docs}}})
        self.assertEqual([_local(e, EASTERN).date() for e in own if e.get("_cancelled")], [self.first, self.second])
        results = [
            {"venue": "Pioneer Works", "events": own},
            {"venue": "SeatGeek NYC", "events": [self._event("Son Lux", "Pioneer Works (Brooklyn, NY)", self.first)]},
            {"venue": "DoNYC Citywide", "events": [
                self._event("Son Lux (Night #1)", "Pioneer Works", self.first),
                self._event("Son Lux (Night #2)", "Pioneer Works", self.second),
                self._event("Some Other Band", "Pioneer Works", self.second),
                self._event("LPR Presents: Son Lux & Friends", "Elsewhere - The Hall", self.second),
                self._event("Son Lux", "Pioneer Works", self.second + timedelta(days=7))]},
        ]
        self.assertEqual(scrapers.drop_cancelled_events(results), 3)
        self.assertEqual([e["name"] for r in results for e in r["events"]],
                         ["3ETV", "Some Other Band", "LPR Presents: Son Lux & Friends", "Son Lux"])

    def test_notes_are_opt_in(self):
        self.assertEqual([e["name"] for e in _cards(self.page, url=self.URL, link_re="^/programs/")], ["3ETV"])

    def test_show_the_venue_still_lists_that_day_stays(self):
        note = dict(self._event("Cellar Dogs", "Smalls Live", self.first, "https://s.com/late"), _cancelled=True)
        results = [{"venue": "Smalls", "events": [note, self._event("Cellar Dogs", "Smalls Live", self.first, "https://s.com/early")]}]
        self.assertEqual(scrapers.drop_cancelled_events(results), 0)
        self.assertEqual([e["url"] for e in results[0]["events"]], ["https://s.com/early"])

    def test_freight_show_confirmed_off_by_hand(self):
        when = datetime(2026, 12, 16, 20, tzinfo=PACIFIC).isoformat()
        results = [
            {"venue": "Freight & Salvage", "events": [
                {"name": "East Marries West: Pt. Shubhendra Rao (Sitar) & Saskia Rao-de Haas (Indian Cello)", "date": when,
                 "venue": "Freight & Salvage", "url": "https://secure.thefreight.org/16253/16254-east-marries-west-261216"},
                {"name": "For the Love of Dolly", "date": when, "venue": "Freight & Salvage", "url": "https://secure.thefreight.org/1/2"}]},
            {"venue": "Bay Area Direct Venues (via DoTheBay leads)", "events": [
                {"name": "East Marries West", "date": when, "venue": "The Freight", "url": "https://dothebay.com/x"}]},
        ]
        self.assertEqual(scrapers.drop_cancelled_events(results, tz=PACIFIC), 2)
        self.assertEqual([e["name"] for r in results for e in r["events"]], ["For the Love of Dolly"])

    def test_all_sf_events_runs_the_pass(self):
        when = datetime(2026, 12, 16, 20, tzinfo=PACIFIC).isoformat()
        row = {"venue": "Freight & Salvage", "events": [{"name": "East Marries West", "date": when, "venue": "The Freight", "url": ""}]}
        with mock.patch.object(sf_scrapers, "SF_VENUES", [{"name": "Freight & Salvage"}]), \
                mock.patch.object(sf_scrapers, "_scrape_sf_one", return_value=row), \
                mock.patch.object(sf_scrapers, "fetch_sf_weather", return_value={}):
            self.assertEqual(sf_scrapers.get_all_sf_events()["venues"][0]["events"], [])

    def test_new_york_shows_confirmed_off_by_hand(self):
        def ev(name, venue, day, hour=20):
            return {"name": name, "venue": venue, "url": "https://x.com/e",
                    "date": datetime(2026, 12, day, hour, tzinfo=EASTERN).isoformat()}
        results = [{"venue": "DoNYC Citywide", "events": [
            ev("Patrice Roberts - I Am Woman", "Brooklyn Paramount", 20, 19),
            ev("Patrice Roberts in New York", "Brooklyn Paramount", 20, 19),
            ev("Azealia Banks - Liquorice Champagne: A Holiday Jazz Revue", "Sony Hall", 14),
            ev("Patrice Roberts - I Am Woman", "Big Night Live", 17),
            ev("Patrice Roberts", "Big Night Live", 20),
            ev("The 8-Bit Big Band", "Sony Hall", 18)]}]
        self.assertEqual(scrapers.drop_cancelled_events(results), 3)
        self.assertEqual([(e["name"], e["venue"]) for e in results[0]["events"]], [
            ("Patrice Roberts - I Am Woman", "Big Night Live"), ("Patrice Roberts", "Big Night Live"),
            ("The 8-Bit Big Band", "Sony Hall")])

    def test_dogpatch_meetups_when_the_store_is_closed(self):
        def ev(name, group, eid, when):
            return {"name": name, "date": when.replace(tzinfo=PACIFIC).astimezone(timezone.utc).isoformat(),
                    "venue": "Dogpatch Games (1095 Tennessee St, San Francisco)",
                    "url": f"https://www.meetup.com/{group}/events/{eid}/"}
        ladies, playtest = "Ladies Night Board Games", "Board Game Playtesting at Dogpatch Games (San Francisco)"
        results = [
            {"venue": "Meetup: SF Board Games & Trivia", "events": [
                ev(ladies, "dogpatchgames", 317719996, datetime(2026, 12, 25, 18, 30))]},
            {"venue": "Meetup group: dogpatchgames", "events": [
                ev(ladies, "dogpatchgames", 317719996, datetime(2026, 12, 25, 18, 30)),
                ev(ladies, "dogpatchgames", 317806294, datetime(2027, 1, 1, 18, 30)),
                ev(ladies, "dogpatchgames", 1, datetime(2027, 1, 8, 18, 30))]},
            {"venue": "Meetup group: playgoldengate", "events": [
                ev(playtest, "playgoldengate", 317271817, datetime(2026, 12, 31, 18)),
                ev(playtest, "playgoldengate", 2, datetime(2027, 1, 7, 18))]},
        ]
        self.assertEqual(scrapers.drop_cancelled_events(results, tz=PACIFIC), 4)
        self.assertEqual([e["url"][-3:] for r in results for e in r["events"]], ["/1/", "/2/"])

    def test_hand_list_shape(self):
        for day, name, venues, url in scrapers.CANCELLED_EVENTS:
            self.assertIsInstance(day, date)
            self.assertTrue(name and venues and url.startswith("https://"))


class UcbTests(unittest.TestCase):
    def test_los_angeles_theatre_is_left_out(self):
        day = datetime.now(EASTERN).date() + timedelta(days=3)
        stamp = f"{day:%A}, {day:%B} {day.day}, {day.year}"

        def card(slug, title, when, where):
            return (f'<div class="card"><a href="/show/{slug}/"></a><div class="body"><div>{stamp} @ {when}</div>'
                    f'<div><span>{where}</span></div><h3><a href="/show/{slug}/">{title}</a></h3></div></div>')
        page = (card("the-punch-up-1", "The Punch-up with Beth Stelling", "8:30 PM PST", "LA - FRANKLIN")
                + card("jam-2", "Sketch Jam", "8:00 PM PDT", "LA - ANNEX")
                + card("asssscat-ny-3", "ASSSSCAT NY", "9:00 PM EST", "NY - 14TH ST. Mainstage"))
        src = _source(scrapers.VENUES, "UCB Theatre (own calendar)")
        events = _cards(page, url=src["url"], **src["kwargs"])
        self.assertEqual([e["name"] for e in events], ["ASSSSCAT NY"])
        self.assertIn("14th St", events[0]["address"])


class StartTimeTests(unittest.TestCase):
    def test_card_time_prefers_the_show_over_the_doors(self):
        for text, want in (("Dec 18 moe. Doors 5:30PM / Show 7:00PM", (19, 0)), ("Doors: 7 pm | Show: 8 pm", (20, 0)),
                           ("7PM doors / 8PM show", (20, 0)), ("doors 7PM show 8PM", (20, 0)), ("Doors 5:30PM", (17, 30)),
                           ("Show 9PM", (21, 0)), ("5:30–8:30 p.m.", (17, 30))):
            self.assertEqual(scrapers._card_time(text), want, text)

    def test_garcias_chicago_starts_at_the_show(self):
        day = datetime.now(CENTRAL).date() + timedelta(days=5)
        page = (f'<div class="featured"><h3>moe.</h3><p>{day:%B} {day.day} · Doors 5:30PM</p><a href="/garcias-events/moe">More Info</a></div>'
                f'<div class="item"><span>{day:%b} {day.day}</span><h3>moe.</h3><p>Doors 5:30PM / Show 7:00PM</p>'
                f'<a href="/garcias-events/moe">More Info</a></div>'
                f'<div class="item"><span>{day:%b} {day.day}</span><h3>PROMOTED BY VENUE</h3><p>Doors 5:30PM / Show</p>'
                f'<a href="/garcias-events/moe-3-day-pass">More Info</a></div>')
        src = _source(chicago_scrapers.CHI_VENUES, "Garcia's Chicago (own calendar)")
        with mock.patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(page, "html.parser")):
            events = src["scraper"](src["url"], "ua", **src["kwargs"])
        self.assertEqual([(e["name"], _local(e, CENTRAL).strftime("%H:%M")) for e in events], [("moe.", "19:00")])

    def test_exploratorium_after_dark_starts_at_six(self):
        day = datetime.now(PACIFIC).date() + timedelta(days=5)
        at = lambda h: datetime(day.year, day.month, day.day, h, tzinfo=PACIFIC).isoformat()  # noqa: E731
        page = (f'<a class="card" href="/visit/calendar/after-dark-solstice"><div class="card-title">After Dark: Solstice</div>'
                f'<div><time datetime="{at(18)}">{day:%a}, {day:%b} {day.day} {day.year} • 6</time> - '
                f'<time datetime="{at(22)}">10pm</time></div></a>')
        src = _source(sf_scrapers.SF_VENUES, "Exploratorium")
        with mock.patch.object(sf_scrapers._SESSION, "get", return_value=mock.Mock(text=page)):
            events = src["scraper"](src["url"], "ua", **src["kwargs"])
        self.assertEqual([_local(e, PACIFIC).strftime("%H:%M") for e in events], ["18:00"])

    def test_time_element_needs_a_real_offset_and_the_same_day(self):
        day = date(2026, 12, 17)
        for stamp in ("2026-12-17T18:00:00Z", "2026-12-17", "2026-12-01T09:00:00-08:00"):
            card = BeautifulSoup(f'<div><time datetime="{stamp}">x</time></div>', "html.parser")
            self.assertIsNone(sf_scrapers._time_element_start(card, day), stamp)


class QedAstoriaTests(unittest.TestCase):
    def test_returns_events_without_an_error(self):
        start = (datetime.now(EASTERN) + timedelta(days=4)).replace(hour=19, minute=0, second=0, microsecond=0)
        item = {"title": "Laugh It Up", "start": start.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z"),
                "url": "http://qedastoria.com/products/laugh-it-up", "source_data": {"min_price": "10.00", "max_price": "10.00"}}
        resp = mock.Mock()
        resp.json.return_value = {"schedule": [item]}
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp), mock.patch("builtins.print") as out:
            events = scrapers.scrape_qed_astoria("https://qedastoria.com", "ua")
        out.assert_not_called()
        self.assertEqual([(e["name"], _local(e, EASTERN).hour) for e in events], [("Laugh It Up", 19)])


if __name__ == "__main__":
    unittest.main()
