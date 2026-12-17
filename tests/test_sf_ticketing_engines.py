"""Ticketing-platform readers added for the SF venues PR #338 left as follow-ups: VBO Tickets (SF Playhouse),
OvationTix with a Pacific clock (Z Space), EventON on WordPress (Bazaar Cafe), the xdgp calendar a
PatronTicket venue runs on WordPress (Bankhead Theater) and the PatronTicket "Performances" cards on
The Lost Church's home page. Fixtures in tests/fixtures/sf_ticketing were saved from the live pages on
2026-12-16 (trimmed); the clock is frozen at that morning so dates stay upcoming."""

import json
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers
import sf_scrapers

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sf_ticketing")
PACIFIC = sf_scrapers.PACIFIC
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=PACIFIC)


def _fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def _resp(text="", payload=None):
    r = MagicMock()
    r.status_code = 200
    r.text = text
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def frozen():
    return patch("scrapers.datetime", _FrozenDatetime)


def _local(e):
    return datetime.fromisoformat(e["date"]).astimezone(PACIFIC)


class VboTest(unittest.TestCase):
    PAGE = "https://www.sfplayhouse.org/sfph/get-tickets"

    def test_listing_reads_hall_address_and_price(self):
        info = scrapers.parse_vbo_listing(_fixture("vbo_showevents.html"))
        self.assertEqual(info["196481"]["name"], "Rent")
        self.assertEqual(info["196481"]["venue"], "San Francisco Playhouse")
        self.assertEqual(info["196481"]["address"], "450 Post Street, San Francisco, CA 94102")
        self.assertEqual(info["196481"]["price"], "$60+")
        daughter = next(v for v in info.values() if v["name"] == "Perfect Daughter")
        self.assertEqual(daughter["venue"], "Creativity Theater")
        self.assertEqual(daughter["address"], "221 4th St., San Francisco, CA 94103")
        self.assertEqual(daughter["price"], "$41+")

    def test_calendar_rows_are_pacific_and_link_to_the_performance(self):
        rows = json.loads(_fixture("vbo_loadcalendar.json"))
        info = scrapers.parse_vbo_listing(_fixture("vbo_showevents.html"))
        evs = scrapers.parse_vbo_calendar(rows, info, self.PAGE, "San Francisco Playhouse",
                                          "450 Post St, San Francisco, CA 94102", PACIFIC, NOW)
        self.assertEqual(len(evs), 4)
        first = evs[0]
        self.assertEqual(first["name"], "Rent")
        self.assertEqual(_local(first).strftime("%Y-%m-%d %H:%M"), "2026-12-16 19:00")
        self.assertEqual(first["date"], "2026-12-17T03:00:00+00:00")
        self.assertEqual(first["url"], self.PAGE + "?eid=196481&edid=696834")
        self.assertEqual(first["address"], "450 Post St, San Francisco, CA 94102")
        self.assertEqual(first["price"], "$60+")
        self.assertTrue(first["end"] > first["date"])

    def test_show_in_another_hall_keeps_that_hall(self):
        info = scrapers.parse_vbo_listing(_fixture("vbo_showevents.html"))
        eid = next(k for k, v in info.items() if v["name"] == "Perfect Daughter")
        rows = [{"eventID": int(eid), "eventDateID": 1, "eventName": "Perfect Daughter", "eventDate": "2026-12-20T19:30:00",
                 "eventDateEnd": "2026-12-20T21:00:00", "eventDateStatus": "Online", "eventDateIsActive": True,
                 "eventTimesDisplay": True},
                {"eventID": 9, "eventDateID": 2, "eventName": "2026/27 Season Subscriptions Available",
                 "eventDate": "2026-12-20T19:30:00", "eventDateIsActive": True},
                {"eventID": 9, "eventDateID": 3, "eventName": "Rent", "eventDate": "2026-12-21T19:30:00",
                 "eventDateStatus": "Cancelled", "eventDateIsActive": True}]
        evs = scrapers.parse_vbo_calendar(rows, info, self.PAGE, "San Francisco Playhouse", "450 Post St", PACIFIC, NOW)
        self.assertEqual([(e["name"], e["venue"]) for e in evs], [("Perfect Daughter", "Creativity Theater")])
        self.assertEqual(evs[0]["address"], "221 4th St., San Francisco, CA 94103")

    def test_scrape_reads_site_id_opens_session_and_reads_each_month(self):
        calls = []

        def fake_get(url, params=None, **kw):
            calls.append((url, params or {}))
            if url.endswith("/plugin/loadplugin"):
                return _resp(_fixture("vbo_loadplugin.html").replace("SESSION", "11111111-2222-3333-4444-555555555555"))
            if url.endswith("/showevents"):
                return _resp(_fixture("vbo_showevents.html"))
            if url.endswith("/loadcalendar"):
                rows = json.loads(_fixture("vbo_loadcalendar.json")) if "December" in params["startDate"] else []
                return _resp(payload=rows)
            raise AssertionError(url)

        with frozen(), patch("scrapers.fetch_text", return_value=(200, _fixture("vbo_venue_page.html"))), \
                patch("scrapers._SESSION.get", side_effect=fake_get):
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["vbo"](self.PAGE, "UA", venue="San Francisco Playhouse",
                                                         address="450 Post St, San Francisco, CA 94102")
        self.assertEqual(calls[0][1]["siteid"], "FB140149-0C53-462C-B321-C123ABAE2224")
        months = [p["startDate"] for u, p in calls if u.endswith("/loadcalendar")]
        self.assertEqual(months, ["Tuesday, December 1, 2026", "Friday, January 1, 2027"])
        self.assertTrue(all(p.get("s") == "11111111-2222-3333-4444-555555555555" for u, p in calls[1:]))
        self.assertEqual(len(evs), 4)
        self.assertEqual(_local(evs[0]).hour, 19)


class OvationtixPacificTest(unittest.TestCase):
    BASE = "https://web.ovationtix.com/trs/cal/34231"

    def test_zspace_grid_reads_as_pacific(self):
        evs = scrapers._ovationtix_month(_fixture("ovationtix_zspace.html"), self.BASE, "Z Space",
                                         "450 Florida St, San Francisco, CA 94110", NOW, tz=PACIFIC)
        self.assertEqual([(e["name"], _local(e).strftime("%Y-%m-%d %H:%M")) for e in evs],
                         [("Wide Open to the Night", "2027-01-18 19:00")])
        self.assertEqual(datetime.fromisoformat(evs[0]["date"]).astimezone(timezone.utc).hour, 3)
        self.assertIn("performanceId=11902219", evs[0]["url"])

    def test_eastern_default_unchanged(self):
        evs = scrapers._ovationtix_month(_fixture("ovationtix_zspace.html"), self.BASE, "Z Space", None, NOW)
        self.assertEqual(datetime.fromisoformat(evs[0]["date"]).utcoffset().total_seconds(), -5 * 3600)

    def test_next_page_follows_the_month_menu(self):
        self.assertIsNone(scrapers._ovationtix_next_month(_fixture("ovationtix_zspace.html")))
        dec = _fixture("ovationtix_zspace.html").replace("'1796101200000'  >", "'1796101200000' SELECTED >", 1) \
                                                .replace("'1798779600000' SELECTED >", "'1798779600000' >", 1)
        self.assertEqual(scrapers._ovationtix_next_month(dec), "1798779600000")
        pages = []

        def fake_get(url, **kw):
            pages.append(url)
            return _resp(dec if url == self.BASE else _fixture("ovationtix_zspace.html"))

        with frozen(), patch("scrapers._SESSION.get", side_effect=fake_get):
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["ovationtix"](self.BASE, "UA", venue="Z Space")
        self.assertEqual(pages, [self.BASE, self.BASE + "/1798779600000"])  # January's page has no next month
        self.assertEqual([_local(e).strftime("%m-%d %H:%M") for e in evs], ["12-18 19:00", "01-18 19:00"])


class EventonTest(unittest.TestCase):
    def test_offset_without_leading_zero(self):
        self.assertEqual(scrapers._fix_iso_offset("2026-12-19T14:00-8:00"), "2026-12-19T14:00-08:00")
        self.assertEqual(scrapers._fix_iso_offset("2026-12-19T14:00-08:00"), "2026-12-19T14:00-08:00")

    def test_jsonld_start_and_end(self):
        recs = scrapers.parse_eventon_jsonld(_fixture("eventon_event.html"), tz=PACIFIC)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["name"], "Solstice Celebration, Ruckus and the Dan Arwady Trio")
        self.assertEqual(recs[0]["date"], "2026-12-19T22:00:00+00:00")
        self.assertEqual(recs[0]["end"], "2026-12-20T05:30:00+00:00")
        self.assertTrue(recs[0]["image"].startswith("https://bazaarcafe.com/wp-content/uploads/"))
        self.assertIn("solstice celebration", recs[0]["description"].lower())

    def test_scrape_lists_posts_then_reads_each_page(self):
        posts = json.loads(_fixture("eventon_rest.json"))
        posts.append({"id": 1, "date": "2020-01-19T10:00:00", "link": "https://bazaarcafe.com/events/old/", "title": {}})
        fetched = []

        def fake_fetch(url, headers=None, **kw):
            fetched.append(url)
            return 200, _fixture("eventon_event.html")

        with frozen(), patch("scrapers._SESSION.get", return_value=_resp(payload=posts)) as get, \
                patch("scrapers.fetch_text", side_effect=fake_fetch):
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["eventon"]("https://bazaarcafe.com/calendar/", "UA",
                                                             venue="Bazaar Cafe", address="5927 California St, San Francisco, CA 94121")
        self.assertEqual(get.call_args.args[0], "https://bazaarcafe.com/wp-json/wp/v2/ajde_events")
        self.assertNotIn("https://bazaarcafe.com/events/old/", fetched)  # posted years ago: not read
        self.assertEqual(len(fetched), 3)
        self.assertEqual(len(evs), 1)  # every page here carries the same show
        self.assertEqual(evs[0]["venue"], "Bazaar Cafe")
        self.assertEqual(evs[0]["address"], "5927 California St, San Francisco, CA 94121")
        self.assertEqual(evs[0]["url"], posts[0]["link"])
        self.assertEqual(_local(evs[0]).strftime("%Y-%m-%d %H:%M"), "2026-12-19 14:00")


class XdgpCalendarTest(unittest.TestCase):
    URL = "https://livermorearts.org/event-calendar/"
    KW = dict(venue="Bankhead Theater", address="2400 First St, Livermore, CA 94550", skip_genres=["classes"],
              genre_venues=[["performing-arts", "Bankhead Theater", "2400 First St, Livermore, CA 94550"],
                            ["visual-arts", "Bothwell Arts Center", "2466 8th St, Livermore, CA 94550"]])

    def _scrape(self):
        pages = {self.URL: _fixture("xdgp_bankhead.html"),
                 self.URL + "?month=January+2027": _fixture("xdgp_bankhead_next.html")}
        fetched = []

        def fake_fetch(url, headers=None, **kw):
            fetched.append(url)
            return 200, pages[url]

        with frozen(), patch("scrapers.fetch_text", side_effect=fake_fetch):
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["xdgp"](self.URL, "UA", **self.KW)
        return evs, fetched

    def test_two_months_pacific_times(self):
        evs, fetched = self._scrape()
        self.assertEqual(fetched, [self.URL, self.URL + "?month=January+2027"])
        first = evs[0]
        self.assertEqual(first["name"], "Kat Edmonson Have Your Merry Christmas With Me")
        self.assertEqual(_local(first).strftime("%Y-%m-%d %H:%M"), "2026-12-16 19:30")
        self.assertEqual(first["url"], "https://livermorearts.org/events/kat-edmonson-merry-christmas/")
        self.assertEqual(first["venue"], "Bankhead Theater")
        names = {e["name"] for e in evs}
        self.assertIn("The Carole King Tribute: Home Again", names)
        self.assertNotIn("Giving Tuesday", names)  # Dec 1: already past
        self.assertFalse(any("Class" in n for n in names))  # classes left out

    def test_vip_add_on_not_listed_as_a_second_show(self):
        evs, _ = self._scrape()
        sopranos = [_local(e).strftime("%H:%M") for e in evs if "Sopranos" in e["name"]]
        self.assertEqual(sopranos, ["20:00"])

    def test_genre_picks_the_building(self):
        page = _fixture("xdgp_bankhead.html")
        evs = scrapers.parse_xdgp_month(page, tz=PACIFIC, genre_venues=self.KW["genre_venues"],
                                        now=datetime(2026, 12, 1, tzinfo=PACIFIC), venue="Bankhead Theater")
        classes = [e for e in evs if "Class" in e["name"]]
        self.assertTrue(classes)
        self.assertTrue(all(e["venue"] == "Bothwell Arts Center" for e in classes))
        free = scrapers.parse_xdgp_month(page.replace("performance--free  performance--pending performance--past",
                                                              "performance--free  performance--pending"),
                                                 tz=PACIFIC, now=datetime(2026, 12, 1, tzinfo=PACIFIC))
        self.assertEqual(next(e for e in free if e["name"] == "Giving Tuesday")["price"], "Free")
        self.assertNotIn("Giving Tuesday", {e["name"] for e in evs})  # marked past by the calendar itself


class PatronTicketWpTest(unittest.TestCase):
    SECTIONS = {"san francisco": ["The Lost Church", "988 Columbus Ave, San Francisco, CA 94133"]}

    def test_sf_cards_only_with_placeholder_time(self):
        evs = scrapers.parse_patronticket_wp_cards(_fixture("patronticket_wp_lostchurch.html"), self.SECTIONS,
                                                   PACIFIC, "19:30", NOW)
        self.assertEqual(len(evs), 9)
        first = evs[0]
        self.assertEqual(first["name"], "Deep Thicket Dwellers (Album Release) w/ Scott Gates")
        self.assertEqual(_local(first).strftime("%Y-%m-%d %H:%M"), "2026-12-17 19:30")
        self.assertTrue(first["time_unknown"])
        self.assertEqual(first["venue"], "The Lost Church")
        self.assertEqual(first["address"], "988 Columbus Ave, San Francisco, CA 94133")
        self.assertEqual(first["url"], "https://thelostchurch.my.salesforce-sites.com/ticket#/instances/a0FUh00000E71H3MAJ")
        self.assertTrue(all(e["address"].endswith("94133") for e in evs))

    def test_without_sections_every_card_is_read(self):
        evs = scrapers.parse_patronticket_wp_cards(_fixture("patronticket_wp_lostchurch.html"), None, PACIFIC, None, NOW)
        self.assertEqual(len(evs), 18)
        self.assertFalse(any(e["name"].endswith(("– SF", "Santa Rosa")) for e in evs))


class RegistrationTest(unittest.TestCase):
    def test_five_venues_load_with_pacific_engines(self):
        srcs = {s["name"]: s for s in sf_scrapers.load_sf_discovered_sources()}
        expected = {
            "San Francisco Playhouse (VBO box office)": "vbo",
            "Z Space (OvationTix)": "ovationtix",
            "Bazaar Cafe (EventON)": "eventon",
            "The Lost Church San Francisco (PatronTicket)": "patronticket_wp",
            "Bankhead Theater / Livermore Valley Arts (event calendar)": "xdgp",
        }
        for name, engine in expected.items():
            self.assertIn(name, srcs)
            scraper = srcs[name]["scraper"]
            inner = getattr(scraper, "func", None)
            if inner is None:  # wrapped by _discovered_scraper (drop_re)
                self.assertEqual(name, "Bankhead Theater / Livermore Valley Arts (event calendar)")
                continue
            self.assertIs(scraper, sf_scrapers.SF_GENERIC_SCRAPERS[engine])
            self.assertEqual(scraper.keywords["tz"], PACIFIC)
        self.assertIn("sections", srcs["The Lost Church San Francisco (PatronTicket)"]["kwargs"])
        self.assertIn("genre_venues", srcs["Bankhead Theater / Livermore Valley Arts (event calendar)"]["kwargs"])


if __name__ == "__main__":
    unittest.main()
