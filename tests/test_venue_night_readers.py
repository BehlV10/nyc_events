"""Nights read from the venues' and hosts' own pages. Each fixture is a trimmed copy saved on 2026-12-22."""
import json
import os
import re
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

import scrapers as S
import venues_geo
import venue_night_readers as v

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "venue_nights")
TODAY = date(2026, 12, 22)  # a Tuesday


class Dec22(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 22, 12, 0, tzinfo=S.EASTERN).astimezone(tz) if tz else datetime(2026, 12, 22, 12, 0)


def page(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def local(event):
    return datetime.fromisoformat(event["date"]).astimezone(S.EASTERN).strftime("%a %m-%d %H:%M")


def source(name):
    return next(d for d in S.DIRECT_CALENDARS if d["name"] == name)


def read(name, body=None, data=None):
    """Run a registered source on a saved answer, on Dec 22."""
    d = source(name)
    resp = mock.Mock(status_code=200, text=body or "")
    resp.json.return_value = data
    with mock.patch.object(S, "datetime", Dec22), mock.patch.object(S, "fetch_text", return_value=(200, body)), \
            mock.patch.object(S._SESSION, "get", return_value=resp), mock.patch.object(v, "_today", return_value=TODAY):
        return d["scraper"](d["url"], d["ua"], **d.get("kwargs", {}))


class Pieces(unittest.TestCase):
    def test_every_flyer_gives_its_night_and_hour(self):
        first = {}
        for e in v.parse_pieces(page("pieces.html"), "u", TODAY):
            first.setdefault(e["name"], e)
        self.assertEqual({n: local(e)[:3] + local(e)[9:] for n, e in first.items()}, {
            "Queen 4 Queen @ Pieces": "Mon 21:00", "Drag Wars @ Pieces": "Mon 22:00",
            "2 Stupid Queens @ Pieces": "Tue 21:00", "Hi-Drag @ Pieces": "Tue 22:00",
            "Busted @ Pieces": "Wed 20:00", "Snatched @ Pieces": "Wed 22:00",
            "Jasmine Live @ Pieces": "Thu 20:00", "Thursdate @ Pieces": "Thu 22:00",
            "Trading Spaces @ Pieces": "Fri 20:00", "Frisky @ Pieces": "Fri 22:00",
            "Get Happy Hour @ Pieces": "Sat 16:00", "Sinful @ Pieces": "Sat 23:00",
            "Drag Bingo @ Pieces": "Sun 16:00", "Caramel Kiss'd @ Pieces": "Sun 20:00", "Spunk @ Pieces": "Sun 22:00"})
        self.assertEqual({n for n, e in first.items() if e["price"]}, {"Drag Wars @ Pieces", "Trading Spaces @ Pieces"})
        self.assertFalse(any(e.get("time_unknown") for e in first.values()))

    def test_a_new_flyer_has_no_hour_until_it_is_read(self):
        events = v.parse_pieces(page("pieces.html").replace("/22607015/", "/99999999/"), "u", TODAY)
        new = [e for e in events if e["name"].startswith("Queen 4")]
        self.assertEqual(len(new), v.WEEKS)
        self.assertTrue(all(e["time_unknown"] for e in new))

    def test_not_on_christmas(self):
        self.assertNotIn("Fri 12-25", {local(e)[:9] for e in read("Pieces Bar (own events page)", page("pieces.html"))})


class WeeklyNotices(unittest.TestCase):
    def test_hartleys(self):
        events = read("Hartley's (own page)", page("hartleys.html"))
        self.assertEqual([local(e) for e in events[:2]], ["Mon 12-28 20:00", "Mon 01-04 20:00"])

    def test_the_day_and_hour_follow_the_page(self):
        moved = page("hartleys.html").replace("every Monday at 8pm", "every Thursday at 7:30pm")
        self.assertEqual(local(read("Hartley's (own page)", moved)[0]), "Thu 12-24 19:30")
        self.assertEqual(read("Hartley's (own page)", page("hartleys.html").replace("every Monday at 8pm", "soon")), [])

    def test_monas(self):
        self.assertEqual(local(read("Mona's Tuesday jazz (Dennis Lichtman)", page("monas_tuesday.html"))[0]), "Tue 12-22 21:00")
        monday = read("Mona's Monday bluegrass (Rick Snell)", page("monas_monday.html"))
        self.assertEqual(local(monday[0]), "Mon 12-28 00:00")
        self.assertTrue(all(e["time_unknown"] and e["price"] is None for e in monday))  # the page gives no hour

    def test_a_night_without_an_hour_is_listed_on_its_own_day(self):
        today = {"name": "a", "date": "2026-12-22T05:00:00+00:00", "time_unknown": True}
        gone = {"name": "b", "date": "2026-12-21T05:00:00+00:00", "time_unknown": True}
        with mock.patch.object(S, "datetime", Dec22):
            self.assertEqual(S._upcoming_nights([today, gone]), [today])


class YuAndMe(unittest.TestCase):
    def test_events(self):
        events = v.parse_yu_and_me(page("yu_and_me.html"), "u", TODAY)
        self.assertEqual([local(e) for e in events[:3]], ["Sat 01-09 14:00", "Thu 01-14 19:00", "Fri 01-15 19:00"])
        away = next(e for e in events if "Ox Ghost" in e["name"])
        self.assertEqual((away["venue"], away["address"]), ("Chatham Square Library", "33 E Broadway"))
        self.assertTrue(all(e["price"] is None for e in events))

    def test_book_club_day_is_the_flyers_not_the_picks_month(self):
        events = v.parse_yu_and_me_book_clubs(page("yu_and_me_clubs.html"), "u", TODAY)
        self.assertEqual([(e["name"], local(e)) for e in events], [("Yu Up? Book Club: Go Tell It on the Mountain", "Fri 01-08 19:00")])
        self.assertEqual(v.parse_yu_and_me_book_clubs(page("yu_and_me_clubs.html"), "u", date(2027, 1, 9)), [])


class SnugHarbor(unittest.TestCase):
    def test_events(self):
        events = v.parse_snug_harbor(json.loads(page("snug_harbor.json")))
        self.assertIn(("Winter Lantern Festival", "Tue 12-22 17:00", v.SNUG_VENUE), {(e["name"], local(e), e["venue"]) for e in events})
        self.assertIn("Staten Island Children's Museum", {e["venue"] for e in events})
        self.assertFalse(any("Certificat" in e["name"] for e in events))
        self.assertTrue(all(e["price"] is None for e in events))  # "$25 & Under" is a band, not a price

    def test_a_full_answer_is_asked_again_in_halves(self):
        rows = [{"name": f"Tour {i}", "date": (TODAY + timedelta(days=i)).isoformat(), "time_start": "11:00:00", "status": "Active"} for i in range(20)]
        ask = lambda a, b: {"data": [r for r in rows if a.isoformat() <= r["date"] <= b.isoformat()][:v.SNUG_PAGE]}
        self.assertEqual(len(v.fetch_snug_harbor(ask, TODAY, TODAY + timedelta(days=34))), 20)


class Calendars(unittest.TestCase):
    def test_eleventh_st_bar_leaves_out_football_and_notices(self):
        data = json.loads(page("eleventh_st_bar.json"))
        self.assertTrue(any("Liverpool" in e["name"] for e in data["events"]))
        d = source("11th St Bar (own calendar)")
        named = [{**e, "event_date": "2099-01-04"} for e in data["events"]] + [
            {"name": n, "event_date": "2099-01-04", "start_time": "12:00"} for n in ("Closed for Christmas", "Open for Christmas Eve!")]
        resp = mock.Mock()
        resp.json.return_value = {"events": named}
        with mock.patch.object(S._SESSION, "get", return_value=resp):
            names = [e["name"] for e in d["scraper"](d["url"], d["ua"], **d["kwargs"])]
        self.assertTrue(names)
        self.assertFalse([n for n in names if re.search("liverpool|christmas", n, re.I)])

    def test_strategist_never_lists_a_customers_booking(self):
        body = page("strategist.ics")
        self.assertIn("UNPAID", body)
        events = read("The Brooklyn Strategist (own calendar)", body)
        self.assertEqual({e["name"] for e in events}, {"MTG: Draft", "Queer Game Night"})
        self.assertNotIn("Fri 12-25", {local(e)[:9] for e in events})

    def test_strategist_booking_titles(self):
        k = source("The Brooklyn Strategist (own calendar)")["kwargs"]
        listed = lambda t: bool(re.search(k["only_re"], t, re.I)) and not re.search(k["skip_re"], t, re.I)
        for t in ("Customer (1 tb UNPAID)", "Customer Birthday (4TBls)", "Customer (4 tables)", "Customer - Warhammer Table (UNPAID)",
                  "Warhammer Table for a customer", "MTG party", "CAMP"):
            self.assertFalse(listed(t), t)
        for t in ("MTG: Commander & Draft", "Chess Club Walk-in", "Kill Team Monthly", "1v1 Nexus Nights!", "Riftbound Summoner Skirmish!",
                  "MTG: The Hobbit Two-Headed Giant Prerelease"):
            self.assertTrue(listed(t), t)

    def test_sanger_hall_leaves_out_drink_specials(self):
        titles = ["HAPPY HOUR! $10 MARGS", "BRUNCH VIBES! HAPPY HOUR FROM 12-4PM", "WACKY WING WEDNESDAY - CHOOSE YOUR DRAFT", "<3",
                  "CHRISTMAS EVE!! NO EVENT BUT TONS OF VIBES", "POETRY SLAM IN NYC, 10PM", "Trivia Night"]
        d = source("Sanger Hall (own calendar)")
        with mock.patch.object(S, "scrape_squarespace_page", return_value=[{"name": t} for t in titles]):
            self.assertEqual([e["name"] for e in d["scraper"](d["url"], d["ua"], **d["kwargs"])], ["Poetry Slam In NYC, 10pm", "Trivia Night"])

    def test_luma_host(self):
        entry = {"event": {"name": "Weekly Walk"}}
        ev = {"name": "Weekly Walk", "date": "2026-12-27T17:00:00+00:00", "lat": 40.77, "lng": -73.97}
        with mock.patch.object(S, "_luma_entry_to_event", return_value=ev):
            out = read("City Girls Who Walk NYC (Luma)", data={"entries": [entry]})
        self.assertEqual([e["name"] for e in out], ["City Girls Who Walk: Weekly Walk"])

    def test_midnight_runners_page_states_no_price(self):
        self.assertIsNone(source("Midnight Runners NYC (Heylo)")["kwargs"]["price"])

    def test_midnight_runners_have_no_fixed_pin(self):
        self.assertIsNone(venues_geo._curated("midnight runners nyc"))  # each run starts somewhere else


class ComedyCellar(unittest.TestCase):
    """Saved on 2026-12-31: a full Saturday, a Thursday with a one-off show, and a night with no line-up yet."""
    @classmethod
    def setUpClass(cls):
        cls.days = json.loads(page("comedy_cellar.json"))

    def read(self, day):
        return v.parse_comedy_cellar(self.days[day], date.fromisoformat(day))

    def test_every_room_and_who_is_on(self):
        events = self.read("2027-01-02")
        self.assertEqual(len(events), 15)
        first = events[0]
        self.assertEqual((local(first), first["name"], first["venue"]),
                         ("Sat 01-02 17:30", "Rich Aronovitch, Marina Franklin, Phil Hanley + 3 more", "Comedy Cellar at Fat Black Pussycat (Bar)"))
        self.assertIn("Lenny Marcus", first["description"])
        self.assertEqual(len({e["venue"] for e in events}), 4)

    def test_a_show_after_midnight_is_dated_the_next_day(self):
        self.assertEqual(local(self.read("2027-01-02")[-1]), "Sun 01-03 00:30")

    def test_the_odd_minute_is_dropped(self):
        self.assertFalse([e for e in self.read("2027-01-02") if datetime.fromisoformat(e["date"]).minute % 5])

    def test_a_one_off_keeps_its_title_and_a_misspelled_room_is_still_a_room(self):
        events = self.read("2027-01-07")
        self.assertIn(("Thu 01-07 19:00", "Sam Morril - Work in Progress"), [(local(e), e["name"]) for e in events])
        self.assertEqual(events[0]["venue"], "Comedy Cellar")   # typed "MacDougal Stree"
        self.assertNotIn("Stree", events[0]["name"])

    def test_no_line_up_yet_and_an_answer_for_another_day(self):
        self.assertEqual(self.read("2027-01-08"), [])
        self.assertEqual(v.parse_comedy_cellar(self.days["2027-01-02"], date(2027, 1, 3)), [])
        self.assertEqual(v.parse_comedy_cellar({}, date(2027, 1, 3)), [])

    def test_rooms_that_start_together_are_not_merged(self):
        import template
        rows = [dict(e, _time=datetime.fromisoformat(e["date"]).astimezone(S.EASTERN), category="comedy", _source_venue="Comedy Cellar")
                for day in ("2027-01-02", "2027-01-07") for e in self.read(day)]
        self.assertEqual(len(template._merge_duplicates(rows)), 25)

    def test_the_source_is_broken_only_when_every_day_fails(self):
        d = source("Comedy Cellar")
        with mock.patch.object(S.time, "sleep"), mock.patch.object(S._SESSION, "post", side_effect=S.requests.ConnectionError("down")):
            self.assertRaises(S.requests.ConnectionError, d["scraper"], d["url"], d["ua"])


class TypedRows(unittest.TestCase):
    def test_nights_with_a_source_are_not_typed_as_well(self):
        typed = {row[0] for row in S.MANUAL_RECURRING_EVENTS}
        for name in ("Comedy Cellar", "Pieces Bar", "Mona's", "Prohibition", "The 11th St Bar", "Hartley's", "Sanger Hall", "Gonzalez y Gonzalez", "Jackbar",
                     "Greenlight Bookstore", "Yu & Me Books", "The Brooklyn Strategist", "Midnight Runners NYC", "City Girls Who Walk NYC",
                     "34th Avenue Open Street"):
            self.assertNotIn(name, typed)

    def test_nights_nobody_confirms_are_gone(self):
        typed = {row[0] for row in S.MANUAL_RECURRING_EVENTS}
        for name in ("Alewife Brewing", "The Windjammer", "Albatross Bar", "The Dead Poet", "The Boobie Trap", "Break Bar & Billiards",
                     "Club Cache", "Iguana NYC", "Salsa Salsa Dance Studios", "Harlem Swing Dance Society", "The Strand Book Store",
                     "The Center for Fiction", "Topos Bookstore Cafe", "Crown Heights Run Club", "Chinatown Runners", "McCarren Parkhouse",
                     "Snug Harbor Cultural Center"):
            self.assertNotIn(name, typed)
        for name in ("The Uncommons", "Queens Distance Runners", "Black Cat LES"):
            self.assertIn(name, typed)

    def test_the_strand_comes_from_its_eventbrite(self):
        strand = [x for x in S.VENUES if x["name"] == "Strand Book Store"]
        self.assertEqual([x["scraper"] for x in strand], [S.scrape_eventbrite_organizer])

    def test_no_link_to_a_lost_domain(self):
        with open(S.__file__, encoding="utf-8") as f:
            code = f.read()
        with open(os.path.join(os.path.dirname(S.__file__), "venue_info.json"), encoding="utf-8") as f:
            code += f.read()
        for host in ("break-ny.com", "iguananewyork.com", "hartleysbrooklyn.com"):
            self.assertNotIn(host, code)


if __name__ == "__main__":
    unittest.main()
