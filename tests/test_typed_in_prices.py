"""Prices and weekly nights come from the venue's own page; an unknown price stays blank."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S


class _Resp:
    ok, status_code = True, 200

    def __init__(self, text="", data=None):
        self.text, self.content, self._data = text, text.encode(), data

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


class SeshComedy(unittest.TestCase):
    PAGE = """<h2>Lil Pete and Friends</h2><p>Saturday, January 16, 2027 · 11:45 PM</p><p>$20.00 – $30.00</p>
      <p>55 Chrystie Street</p><p>BYOB Friendly ($7 fee)</p><h3>Other upcoming shows</h3><p>Sat 12/26 · 8:30 PM</p><p>from $20</p>"""

    def test_price_is_the_one_under_the_date(self):
        self.assertEqual(S._parse_sesh_price(self.PAGE), "$20 – $30")
        self.assertEqual(S._parse_sesh_price(self.PAGE.replace("$20.00 – $30.00", "$35.00")), "$35")

    def test_no_price_when_the_page_has_none(self):
        self.assertIsNone(S._parse_sesh_price(self.PAGE.replace("<p>$20.00 – $30.00</p>", "")))
        self.assertIsNone(S._parse_sesh_price(""))

    def test_january_shows_are_next_year_not_past(self):
        class December(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 22, 12, 0, tzinfo=tz)
        listing = """<div class="show" data-title="1/1 Friday Night SESH Showcase" data-when="Fri, Jan 1 — 8:45 PM"
          data-url="event-detail.php?id=A" data-soldout=""></div>"""
        get = lambda url, **k: _Resp(self.PAGE if "detail" in url else listing)
        with mock.patch.object(S, "datetime", December), mock.patch.object(S._SESSION, "get", side_effect=get), \
                mock.patch.object(S, "_is_within_horizon", return_value=True):
            evs = S.scrape_sesh_comedy("https://seshcomedy.com/showcases.php", "ua")
        self.assertEqual([(e["date"][:10], e["price"]) for e in evs], [("2027-01-02", "$20 – $30")])  # UTC


class OtherReaders(unittest.TestCase):
    def test_film_forum_price_is_read_from_the_page(self):
        seen = {}
        def listings(rows, *a, price=None, **k):
            seen["price"] = price
            return []
        for html, want in (("<p>Tickets:<br />$12.00 Member<br />$18.00 General</p>", "$18"), ("<p>Tickets</p>", None)):
            with mock.patch.object(S._SESSION, "get", return_value=_Resp(html)), \
                    mock.patch.object(S, "_cinema_listings", side_effect=listings):
                S.scrape_film_forum("https://filmforum.org/films/now_playing", "ua")
            self.assertEqual(seen["price"], want)

    def test_flop_house_has_no_price(self):
        start = (datetime.now(S.EASTERN) + timedelta(days=3)).timestamp() * 1000
        data = [{"show": {"title": "Town Hall Tuesday"}, "events": [{"startTime": start, "eventbriteId": "1"}]}]
        with mock.patch.object(S._SESSION, "get", return_value=_Resp(data=data)):
            evs = S.scrape_flophouse("https://flophousecomedy.com/", "ua")
        self.assertTrue(evs)
        self.assertEqual({e["price"] for e in evs}, {None})

    def test_petes_candy_store_follows_the_page(self):
        d = datetime.now(S.EASTERN) + timedelta(days=3)
        def page(note, body=""):
            return f"""<p>{note}</p><div class="x styledDate">{d.strftime('%B')} {d.day}th ({d.strftime('%A')})</div>
              <div class="cal__event"><div class="styledContentContainer"><div class="styledTitle">Rabbit Ambush</div>
              <div class="styledContent">8:30pm</div><p>{body}</p></div></div>"""
        price = lambda *a: [e["price"] for e in S.parse_petes_candy_store(page(*a))]
        self.assertEqual(price("All shows are free and 21+ to attend (unless otherwise listed)"), ["Free"])
        self.assertEqual(price("All shows are free (unless otherwise listed)", "Tickets $12"), ["$12"])
        self.assertEqual(price("All shows are free", "With a $500 cash prize on the line"), ["Free"])
        self.assertEqual(price("Showtimes"), [None])

    def test_figure_drawing_without_a_price_stays_blank(self):
        d = datetime.now(S.EASTERN) + timedelta(days=5)
        block = lambda t: [{"_type": "block", "children": [{"text": t}]}]
        doc = {"description": block("6:30-8:30pm every Monday"), "calloutBlock": block(d.strftime("%B %d, %Y") + " with Sam")}
        self.assertEqual({e["price"] for e in S.parse_victoria_rushton(doc)}, {None})

    def test_renegade_lists_nothing_when_the_page_has_no_dates(self):
        with mock.patch.object(S, "fetch_soup", side_effect=OSError("down")):
            self.assertEqual(S.scrape_renegade_craft_fair_nyc("https://www.renegadecraft.com/city/new-york/", "ua"), [])

    def test_renegade_lists_the_dates_on_its_page(self):
        soup = S.BeautifulSoup("<p>New York Holiday Fair December 12 + 13</p>", "html.parser")
        with mock.patch.object(S, "fetch_soup", return_value=soup):
            evs = S.scrape_renegade_craft_fair_nyc("https://www.renegadecraft.com/city/new-york/", "ua")
        self.assertIn(S.scrape_renegade_craft_fair_nyc, {v["scraper"] for v in S.VENUES})
        self.assertEqual([e["date"][5:10] for e in evs], ["12-12", "12-13"])


class WeeklyNights(unittest.TestCase):
    def rows(self, venue):
        return [r for v in S.MANUAL_RECURRING_EVENTS if v[0] == venue for r in v[3]]

    def test_every_price_is_a_price(self):
        for v in S.MANUAL_RECURRING_EVENTS:
            for r in v[3]:
                price = r[5] if len(r) > 5 else None
                self.assertTrue(price is None or price in ("Free", "Free entry", "No Cover") or price.startswith("$"), r)

    def test_nights_match_the_venues_pages(self):
        self.assertEqual({r[2:5] for r in self.rows("Donovan's Pub")}, {(4, 20, 0), (5, 20, 0)})
        self.assertEqual([r[2:5] for r in self.rows("Fifth Hammer Brewing Co.")], [(3, 18, 30)])
        self.assertEqual({r[5] for r in self.rows("Tomi Jazz") if r[2] < 4}, {"$10"})

    def test_venues_read_from_their_own_calendars_have_no_typed_rows(self):
        for v in ("Terraza 7", "Grove 34", "Terra Blues", "Cellar Dog", "Jupiter Disco", "Grand Bazaar NYC", "Nook"):
            self.assertEqual(self.rows(v), [], v)

    def test_seasons_and_breaks(self):
        class December(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 22, 12, 0, tzinfo=tz)
        with mock.patch.object(S, "datetime", December):
            out = {v["venue"]: [e["date"][:10] for e in v["events"]] for v in S._expand_manual_recurring()}
        self.assertEqual(out["Brooklyn Flea (DUMBO Archway)"], [])  # closed after Dec 20
        self.assertEqual(out["31st Avenue Open Street"], ["2026-12-26", "2026-12-27"])
        self.assertEqual(min(out["Grace Church"][1:]), "2027-01-05")
        self.assertIn("2026-12-26", out["Donovan's Pub"])  # Friday Dec 25, 8 PM: on the pub's own calendar

    def test_lunar_new_year_is_the_right_year(self):
        a = next(x for x in S.ANNUAL_LANDMARK_EVENTS if x["name"].startswith("Lunar New Year"))
        self.assertEqual(a["date"], "2027-02-06T11:00:00-05:00")


if __name__ == "__main__":
    unittest.main()
