"""Off-Broadway houses read from their own sites, and paged listings that stop when a page won't load
(Songkick kept 36 of ~350 concerts on 2026-12-13 because a failed page looked like the end of the list)."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

TODAY = datetime.now(scrapers.EASTERN).date()


def _soup(text):
    return BeautifulSoup(text, "html.parser")


def _md(d):
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _http_error(status):
    resp = requests.Response()
    resp.status_code = status
    return requests.HTTPError(f"{status}", response=resp)


class RunText(unittest.TestCase):
    def test_theater_date_styles(self):
        today = date(2026, 12, 13)

        def run(text):
            return scrapers._run_dates(scrapers._plain_run_text(text), today)
        self.assertEqual(run("Wed Jan 13 – Sat Jan 16, 2027"), (date(2027, 1, 13), date(2027, 1, 16)))
        self.assertEqual(run("Dec 5, 2026 – Jan 3, 2027"), (date(2026, 12, 5), date(2027, 1, 3)))
        self.assertEqual(run("Jan 15 – 24, 2027"), (date(2027, 1, 15), date(2027, 1, 24)))
        self.assertEqual(run("September 17th - December 20th | Tickets"), (date(2026, 9, 17), date(2026, 12, 20)))
        self.assertIsNone(run("January 2027"))          # a month, not January 20
        self.assertIsNone(run("Starting September 2026"))


class RunCards(unittest.TestCase):
    def scrape(self, page, **kw):
        with patch.object(scrapers, "fetch_soup", return_value=_soup(page)):
            return scrapers.scrape_run_cards("https://t.org/", None, "The T", "1 Main St", r"^/show/[^/]+/?$", **kw)

    def test_running_upcoming_past_and_undated(self):
        soon = TODAY + timedelta(days=10)
        page = "<div>" + "".join(
            f'<div><h2>{n}</h2><p>{when}</p><a href="/show/{n.lower()}">Info</a></div>' for n, when in (
                ("Now", f"{_md(TODAY - timedelta(days=5))} – {_md(soon)}"),
                ("Later", f"{_md(soon)} – {_md(soon + timedelta(days=9))}"),
                ("Gone", f"{_md(TODAY - timedelta(days=30))} – {_md(TODAY - timedelta(days=3))}"),
                ("Undated", "Coming soon"))) + "</div>"
        got = {e["name"]: e for e in self.scrape(page)}
        self.assertEqual(set(got), {"Now", "Later"})   # Undated must not borrow a neighbour's dates
        self.assertTrue(got["Now"]["_exhibition"])
        self.assertEqual(got["Now"]["ends"], soon.isoformat())
        self.assertEqual(datetime.fromisoformat(got["Later"]["date"]).astimezone(scrapers.EASTERN).date(), soon)

    def test_date_heading_is_not_the_name(self):
        soon = TODAY + timedelta(days=10)
        page = f'<div><h6>On Sale Now!</h6><h6>{_md(soon)}</h6><h5><a href="/show/x">Where We Meet</a></h5></div>'
        self.assertEqual([e["name"] for e in self.scrape(page)], ["Where We Meet"])

    def test_other_building_and_single_show_time(self):
        soon = TODAY + timedelta(days=10)
        page = (f'<div><h2>The Dead</h2><p>{_md(soon)}, at  3pm</p><p>The Old Hall</p>'
                f'<a href="/show/dead">Info</a></div>')
        e, = self.scrape(page, elsewhere={"Old Hall": "991 5th Ave"})
        self.assertEqual((e["venue"], e["address"]), ("Old Hall", "991 5th Ave"))
        self.assertEqual(datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).hour, 15)

    def test_no_production_links_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self.scrape("<p>redesigned</p>")


class PerformanceCalendars(unittest.TestCase):
    def test_59e59_reads_times_and_skips_the_neighbouring_month(self):
        def cell(d, cls=""):
            return (f'<div class="calendar-day {cls}"><div class="calendar-day-number">{d}</div><ul class="calendar-events">'
                    f'<li><a class="event-name" href="/show/f?inst=1">Fantasma</a><i class="event-time">7:15 PM</i></li></ul></div>')
        tomorrow = TODAY + timedelta(days=1)

        def page(url, ua):
            mine = url.endswith(f"year={tomorrow.year}&month={tomorrow.month}")
            return _soup(cell(28, "other-month") + (cell(tomorrow.day) if mine else cell(1, "other-month")))
        with patch.object(scrapers, "fetch_soup", side_effect=page):
            e, = scrapers.scrape_59e59("https://www.59e59.org/shows/calendar-listing/", None)
        when = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((when.date(), when.hour, when.minute), (tomorrow, 19, 15))

    def test_atlantic_uses_the_stage_on_the_run_line(self):
        show = TODAY + timedelta(days=6)
        run = f"{_md(TODAY - timedelta(days=2))} – {_md(TODAY + timedelta(days=20))}"
        home = f'<div><h2>Finn</h2><p>{run}</p><a href="/production/finn/">Info</a></div>'
        page = (f'<p>{run}</p><p>Atlantic Stage 2</p><div class="atc-bookings-single-instance">'
                f'<p class="atc-bookings-single-instance-date">{show.strftime("%a, %b")} {show.day}</p>'
                f'<p class="atc-bookings-single-instance-time">4:00 PM</p></div><footer>Linda Gross Theater</footer>')
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: _soup(page if "finn" in u else home)):
            e, = scrapers.scrape_atlantic_theater("https://atlantictheater.org/", None)
        self.assertEqual(e["venue"], "Atlantic Stage 2")
        self.assertEqual(datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).hour, 16)
        self.assertNotIn("_exhibition", e)


class CutShortListings(unittest.TestCase):
    def songkick(self, pages):
        """pages: {n: soup or exception}"""
        def fetch(url, ua):
            got = pages[int(url.split("page=")[1]) if "page=" in url else 1]
            if isinstance(got, Exception):
                raise got
            return got
        with patch.object(scrapers, "fetch_soup", side_effect=fetch), patch.object(scrapers.time, "sleep"):
            return scrapers.scrape_songkick_metro("https://www.songkick.com/metro-areas/1", None)

    def page(self, name):
        when = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).isoformat()
        return _soup('<script type="application/ld+json">{"@type":"MusicEvent","name":"%s","startDate":"%s",'
                     '"url":"https://www.songkick.com/concerts/1","location":{"@type":"Place","name":"V"}}</script>' % (name, when))

    def test_failed_later_page_raises_with_what_was_read(self):
        with self.assertRaises(scrapers.IncompleteListing) as cm:
            self.songkick({1: self.page("A"), 2: scrapers.SiteRefused("403")})
        self.assertEqual([e["name"] for e in cm.exception.events], ["A"])

    def test_missing_page_is_the_end_of_the_list(self):
        self.assertEqual([e["name"] for e in self.songkick({1: self.page("A"), 2: _http_error(404)})], ["A"])

    def test_retries_a_server_error_but_never_a_refusal(self):
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise _http_error(503)
            return "ok"
        with patch.object(scrapers.time, "sleep") as nap:
            self.assertEqual(scrapers._listing_page(flaky), "ok")
            self.assertEqual([c.args[0] for c in nap.call_args_list], list(scrapers.LISTING_RETRY_WAITS))
        for exc in (_http_error(403), _http_error(429), scrapers.SiteRefused("x")):
            calls.clear()

            def refused(exc=exc):
                calls.append(1)
                raise exc
            with patch.object(scrapers.time, "sleep"), self.assertRaises(requests.RequestException):
                scrapers._listing_page(refused)
            self.assertEqual(len(calls), 1)

    def test_short_list_is_added_to_the_last_full_copy_and_not_saved(self):
        when = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).isoformat()

        def ev(n):
            return {"name": n, "date": when, "url": "https://x.org/" + n, "venue": "V", "category": "music"}

        def cut(url, ua):
            raise scrapers.IncompleteListing([ev("Fresh")], "page 2")
        v = {"name": "Cut Short Test", "url": "https://x.org/", "ua": None, "scraper": cut, "default_category": "music"}
        with patch.object(scrapers, "_load_venue_cache", side_effect=lambda *a, **k: None if k.get("max_age") else {"events": [ev("Kept")]}), \
                patch.object(scrapers, "_save_venue_cache") as save:
            r = scrapers._scrape_one(v, force=True)
        self.assertEqual({e["name"] for e in r["events"]}, {"Fresh", "Kept"})
        self.assertIn("cut short", r["error"])
        save.assert_not_called()


class PresenterLocations(unittest.TestCase):
    def test_each_concert_keeps_its_own_hall(self):
        ms = int((datetime.now().timestamp() + 86400) * 1000)

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return {"upcoming": [{"title": "Quartet", "startDate": ms, "fullUrl": "/q", "location": {
                    "addressTitle": "The Town Hall", "addressLine1": "123 W 43rd Street", "addressLine2": "New York, NY, 10036"}}]}
        with patch.object(scrapers._SESSION, "get", return_value=R()):
            e, = scrapers.scrape_squarespace_calendar("https://p.org/calendar", None, own_location=True)
            plain, = scrapers.scrape_squarespace_calendar("https://p.org/calendar", None, venue="House")
        self.assertEqual((e["venue"], e["address"]), ("The Town Hall", "123 W 43rd Street, New York, NY, 10036"))
        self.assertEqual(plain["venue"], "House")

    def test_online_classes_never_get_the_building_s_name(self):
        rows = [{"name": "Reading", "venue": None, "url": "https://p.org/1"},
                {"name": "Seminar", "venue": "Zoom Online Video Conference", "url": "https://p.org/2"}]
        run = scrapers._discovered_scraper(lambda url, ua: rows, "Poets House", category="books")
        self.assertEqual([(e["name"], e["venue"], e["category"]) for e in run("https://p.org", None)],
                         [("Reading", "Poets House", "books")])


class _Json:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def _local(e):
    return datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)


class MoreTheaters(unittest.TestCase):
    def test_followed_runs_read_the_newest_season_and_each_show_page(self):
        run = f"{_md(TODAY - timedelta(days=2))} - {_md(TODAY + timedelta(days=20))}"
        pages = {
            "https://t.org/shows": '<a href="/season/2526">Old</a><a href="/season/2627">Upcoming</a>',
            "https://t.org/season/2627": '<a href="/season/2627/hole">x</a><a href="/season/2627/hole#book">Tix</a><a href="/season/2627/tba">y</a>',
            "https://t.org/season/2627/hole": f'<meta property="og:title" content="HOLE! | The T"><b class="d">{run}</b>',
            "https://t.org/season/2627/tba": '<meta property="og:title" content="TBA">',
        }
        args = ("https://t.org/shows", None, "The T", "1 Main St", r"^/season/\d{4}/[^/]+$", ".d", 'meta[property="og:title"]')
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: _soup(pages[u])):
            e, = scrapers.scrape_followed_runs(*args, index_re=r"^/season/\d{4}$")
        self.assertEqual((e["name"], e["_exhibition"]), ("HOLE!", True))

        def broken(u, ua):
            if u.endswith("tba"):
                raise scrapers.SiteRefused("403")
            return _soup(pages[u])
        with patch.object(scrapers, "fetch_soup", side_effect=broken), self.assertRaises(scrapers.IncompleteListing) as cm:
            scrapers.scrape_followed_runs(*args, index_re=r"^/season/\d{4}$")
        self.assertEqual(len(cm.exception.events), 1)

    def test_nytw_grid_days_around_the_month(self):
        def cell(day, *slots):
            return (f'<div class="spektrix_calendar_day"><div class="spektrix_calendar_day_num">Day {day}</div>'
                    + "".join(f'<div class="spektrix_calendar_time">{s}</div>' for s in slots) + "</div>")
        page = ('<div class="spektrix_calendar_month"><h3>December 2026</h3>' + cell(29, "2pm") + cell(30) + cell(1, "7pm")
                + "".join(cell(d) for d in range(2, 31)) + cell(31, "2pm - $109", "7:30pm - $89") + cell(1) + cell(2, "2pm") + "</div>")
        got = scrapers._nytw_performances(_soup(page))
        self.assertEqual([(w.strftime("%Y-%m-%d %H:%M"), p) for w, p in got], [
            ("2026-11-29 14:00", None), ("2026-12-01 19:00", None), ("2026-12-31 14:00", "$109+"),
            ("2026-12-31 19:30", "$89+"), ("2027-01-02 14:00", None)])

    def test_signature_calendar_rows(self):
        day = TODAY + timedelta(days=3)
        page = (f'<div class="jixaw-cal__day" id="cal-{day.isoformat()}"><div class="jixaw-cal__row"><span class="jixaw-cal__time">'
                '7:30 PM</span><span class="jixaw-cal__name"><a href="https://signaturetheatre.org/show/t/">TERCE</a>'
                '<span class="jixaw-badge--sold_out">Sold Out</span></span></div></div>')
        with patch.object(scrapers, "fetch_soup", return_value=_soup(page)):   # the same page for each month
            e, = scrapers.scrape_signature_theatre("https://signaturetheatre.org/calendar/", None)
        self.assertEqual((e["name"], _local(e).date(), _local(e).hour, e["sold_out"]), ("TERCE", day, 19, True))

    def test_repertorio_lists_live_nights_only(self):
        when = (datetime.now(scrapers.timezone.utc) + timedelta(days=4)).replace(microsecond=0)

        def inst(fmt):
            return {"contentFormat": fmt, "nonTimed": False, "soldOut": False, "purchaseUrl": "https://r.org/1",
                    "formattedDates": {"ISO8601": when.strftime("%Y-%m-%dT%H:%M:%S.000Z")},
                    "allocations": [{"levels": [{"price": 69}, {"price": 35}]}]}
        data = {"data": {"events": [{"type": "Tickets", "name": "TOC TOC", "instances": [inst("Standard"), inst("Video on Demand")]}]}}
        with patch.object(scrapers._SESSION, "get", return_value=_Json(data)):
            e, = scrapers.scrape_repertorio("https://repertorio.nyc/api/data", None)
        self.assertEqual((e["price"], datetime.fromisoformat(e["date"])), ("$35+", when))

    def test_japan_society_ignores_leftover_dates_and_classes(self):
        day = TODAY + timedelta(days=5)

        def row(title, slug, **days):
            return {"title": title, "permalink": "https://japansociety.org/events/x/", "imgSet": {},
                    "terms": {"events_categories": [{"slug": slug}]}, "days": days}
        stale = {"date_start": _md(TODAY), "date_end": _md(TODAY + timedelta(days=2))}
        data = {"events": [
            row("Noh &amp; Dance", "performing-arts", type="single_day", milti_day_events=stale,
                single_day_events=[{"date": _md(day), "time_start": "7:30 pm"}]),
            row("No date yet", "performing-arts", type="single_day", milti_day_events=stale, single_day_events=None),
            row("Trial Lesson", "language-center", type="single_day", single_day_events=[{"date": _md(day), "time_start": "6:00 pm"}]),
        ]}
        with patch.object(scrapers._SESSION, "get", return_value=_Json(data)):
            e, = scrapers.scrape_japan_society("https://japansociety.org/wp-json/events/v1/data", None)
        self.assertEqual((e["name"], e["category"], _local(e).date(), _local(e).hour), ("Noh & Dance", "theater", day, 19))


class MapExtractVenues(unittest.TestCase):
    def test_low_cinema_month_grid(self):
        day = TODAY + timedelta(days=1)

        def page(url, ua):
            y, m = int(url.split("year=")[1][:4]), int(url.split("month=")[1])
            cell = (f'<td><span class="day-number">{day.day}</span><a class="showing-link" href="/checkout/1/">'
                    '<span class="showing-title">Marjoe</span><span class="showing-time">8:15 PM</span></a></td>')
            return _soup(f'<span class="nav-title">{date(y, m, 1):%B %Y}</span><table class="month"><tr>'
                         + (cell if (y, m) == (day.year, day.month) else "") + "</tr></table>")
        with patch.object(scrapers, "fetch_soup", side_effect=page):
            e, = scrapers.scrape_low_cinema("https://lowcinema.com/month/", None)
        self.assertEqual((_local(e).date(), _local(e).hour, e["category"]), (day, 20, "film"))
        with patch.object(scrapers, "fetch_soup", return_value=_soup('<span class="nav-title">May 2020</span>')), \
                self.assertRaises(RuntimeError):
            scrapers.scrape_low_cinema("https://lowcinema.com/month/", None)

    def test_pools_film_on_several_nights(self):
        a, b, gone = TODAY + timedelta(days=2), TODAY + timedelta(days=6), TODAY - timedelta(days=3)

        def said(d, clock):
            return f"{d:%A}, {d:%B} {d.day} \u2013 {clock}".upper()
        listing = (f'<a href="/event/1/x/">{a:%a}, {a:%b} {a.day} at 7:30pm thru {b:%b} {b.day}</a><a href="/event/1/x/">X</a>'
                   f'<a href="/event/2/y/">{a:%a}, {a:%b} {a.day} at 5pm</a>')
        pages = {
            "/o/s/": listing,
            "/event/1/x/": json.dumps({"@type": "Event", "name": "X", "offers": [{"price": "6.63"}],
                                       "description": said(gone, "7:30PM") + " " + said(a, "7:30PM") + said(b, "10PM") + "From the DVD"}),
            "/event/2/y/": json.dumps({"@type": "ScreeningEvent", "name": "Y", "description": ""}),
        }

        def fetch(url, ua):
            body = pages[url.split("pools.events")[1]]
            return _soup(body if body.startswith("<a") else f'<script type="application/ld+json">{body}</script>')
        with patch.object(scrapers, "fetch_soup", side_effect=fetch):
            got = scrapers.scrape_pools_org("https://pools.events/o/s/", None, "S", "124 S 3rd St")
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour) for e in got], [("X", a, 19), ("X", b, 22), ("Y", a, 17)])
        self.assertEqual(got[0]["price"], "$6.63")

    def test_cherry_lane_uses_ticket_tiles(self):
        start = (datetime.now(scrapers.timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:30:00.000Z")
        tile = ('{\\"id\\":\\"6\\",\\"parentShow\\":{\\"name\\":\\"Jazz  Residency\\",\\"vivenuEventId\\":\\"1\\",\\"category\\":\\"Music\\"},'
                '\\"startDate\\":\\"%s\\"}' % start)
        pages = {"https://c.org/": '<a href="/shows">All</a><a href="/shows/sotc">S</a>', "https://c.org/shows/sotc": f"<script>{tile}</script>"}
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: _soup(pages[u])):
            e, = scrapers.scrape_cherry_lane("https://c.org/", None)
        self.assertEqual((e["name"], e["category"], e["url"]), ("Jazz Residency", "music", "https://c.org/shows/sotc"))


def _day(d, short=False):
    return f"{d:%b} {d.day}" if short else f"{d:%B} {d.day}"


class CustomVenueReaders(unittest.TestCase):
    def _read(self, scraper, pages, url="https://x.org/"):
        def fetch(u, ua):
            return _soup(pages[u.split("x.org")[1]])
        with patch.object(scrapers, "fetch_soup", side_effect=fetch):
            return scraper(url, None)

    def test_danspace_shows_within_the_run(self):
        a, b, dress = TODAY + timedelta(days=5), TODAY + timedelta(days=6), TODAY + timedelta(days=4)

        def card(place):
            return (f'<article class="calendar-event"><a href="https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fx.org%2Fcalendar%2Fs%2F">F</a>'
                    f'<h1 class="event-title">Off-Season Rental: Bound</h1><li class="event-date">{_day(a)}\u2013{_day(b)}, {b.year}</li>'
                    f'<li class="event-price">$20+ ($10+ with membership)</li><li class="event-location">{place}</li>'
                    f'<p>{a:%A}, {_day(a)} | 7:30PM {b:%A}, {_day(b)} | 6PM* Open Dress Rehearsal* {dress:%A}, {_day(dress)} | 7:30PM</p></article>')
        got = self._read(scrapers.scrape_danspace, {"/": card("Danspace Project") + card("Mabou Mines")})
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour, e["price"], e["url"]) for e in got],
                         [("Bound", a, 19, "$20", "https://x.org/calendar/s/"), ("Bound", b, 18, "$20", "https://x.org/calendar/s/")])

    def test_abrons_reads_showtimes_from_a_runs_page(self):
        a, b = TODAY + timedelta(days=5), TODAY + timedelta(days=7)

        def card(slug, name, when):
            return f'<a class="program_thumb" href="/programs/{slug}"><h1><span>Series</span><em>{name}</em></h1><h2>{when}</h2></a>'
        run = f"{_day(a)}\u2013{_day(b)}, {b.year}"
        rows = "".join(f'<li><h1><span>{_day(d, True)}</span> <span>{_day(d)}</span></h1><h2><span>7:30pm</span></h2></li>' for d in (a, b))
        got = self._read(scrapers.scrape_abrons, {
            "/": card("one", "Workshop", f"{_day(a)}, {a.year}, 4:30pm") + card("run", "Dance Play", run)
            + card("ex", "Exhibition: Roots", run) + card("aud", "Auditions 2026", run),
            "/programs/run": f'<ul class="ul--rows">{rows}</ul>'})
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour, e["category"]) for e in got],
                         [("Workshop", a, 16, "theater"), ("Dance Play", a, 19, "theater"), ("Dance Play", b, 19, "theater"), ("Roots", a, 0, "art")])

    def test_irish_arts_center(self):
        a, b = TODAY + timedelta(days=4), TODAY + timedelta(days=200)

        def item(title, start, end, at, kind="Music", tickets="https://tickets.irishartscenter.org/1"):
            return {"title": title, "slug": title.split()[0].lower(), "start_date": f"{start}T00:00:00.000000Z", "end_date": f"{end}T00:00:00.000000Z",
                    "start_time": at, "event_categories": [{"title": kind}] if kind else [], "ticket_link": {"url": tickets}, "description": "<p>Hi</p>"}

        class Reply:
            def raise_for_status(self):
                pass

            def json(self):
                return {"data": [item("Concert", a, a, "19:30"), item("Folk Club (Fall 2026 / Spring 2027)", TODAY - timedelta(days=60), b, "19:00"),
                                 item("Art", TODAY - timedelta(days=9), b, None, "Visual Arts"), item("Elsewhere", a, a, "20:00", tickets="https://www.carnegiehall.org/x"),
                                 item("Gift", a, a, "20:00", None)]}
        with patch.object(scrapers._SESSION, "get", return_value=Reply()):
            got = self._read(scrapers.scrape_irish_arts_center, {"/event/folk": f"<p>{a:%A}, {_day(a)} Jo Kroger</p>"}, "https://x.org/whats-on")
        self.assertEqual([(e["name"], e["category"]) for e in got], [("Concert", "music"), ("Folk Club", "music"), ("Art", "art")])
        self.assertEqual([(_local(e).date(), _local(e).hour) for e in got[:2]], [(a, 19), (a, 19)])
        self.assertEqual((got[2]["date"], got[2]["ends"]), (None, b.isoformat()))

    def test_tibet_house_in_person_only(self):
        a = TODAY + timedelta(days=3)

        def card(tag):
            return (f'<a class="thus-events__card" href="https://shop.x.org/p"><div class="thus-events__tags">{tag}</div>'
                    f'<p class="thus-events__ctime"><b>6:30pm</b>{a:%A}, {_day(a, True)}</p><h3 class="thus-events__ctitle">{tag} Bath</h3></a>')
        got = self._read(scrapers.scrape_tibet_house, {"/": card("IN-PERSON ONLY") + card("ONLINE ONLY") + card("HYBRID | IN-PERSON | ONLINE")})
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour) for e in got],
                         [("IN-PERSON ONLY Bath", a, 18), ("HYBRID | IN-PERSON | ONLINE Bath", a, 18)])

    def test_center_for_architecture_keeps_its_own_public_events(self):
        a = TODAY + timedelta(days=2)

        def card(n, kind, place):
            return (f'<div class="event"><div class="preheader"><a href="/category/x/">{kind}</a></div>'
                    f'<h2><a href="https://x.org/{a:%Y/%m/%d}/{n}/">E{n}</a></h2><div class="subheader">{a:%A}, 6pm - 8pm</div><div class="TextM">{place}</div></div>')
        page = card(1, "Talk", "Center for Architecture") + card(2, "Networking", "Center for Architecture") + card(3, "Tour", "A bar")
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: _soup(page)):
            e, = scrapers.scrape_center_for_architecture("https://x.org/", None)
        self.assertEqual((e["name"], _local(e).date(), _local(e).hour), ("E1", a, 18))

    def test_classic_stage_uses_the_shows_own_extended_run(self):
        start, end = TODAY - timedelta(days=3), TODAY + timedelta(days=40)
        show = f"<title>Penelope \u2013 Classic Stage Company</title><p>NOW EXTENDED! {_day(start).upper()}, {start.year} \u2013 {_day(end).upper()}, {end.year}</p>"
        e, = self._read(scrapers.scrape_classic_stage, {
            "/": '<ul><li><a href="/26-27/">Mainstage Season</a><ul><li><a href="/penelope/">P</a></li></ul></li></ul>', "/penelope/": show})
        self.assertEqual((e["name"], e["date"], e["ends"]), ("Penelope", None, end.isoformat()))

    def test_a_choreographers_performances_are_not_a_class(self):
        self.assertFalse(scrapers.is_dropin_dance_class("Special Performances of Kyle Marshall Choreography: Bound", "dance"))
        self.assertTrue(scrapers.is_dropin_dance_class("Contemporary Choreography", "dance"))


class ElevenVenueReaders(unittest.TestCase):
    def _read(self, scraper, pages, url="https://x.org/"):
        with patch.object(scrapers, "fetch_soup", side_effect=lambda u, ua: _soup(pages[u.split("x.org")[1]])):
            return scraper(url, None)

    def _times(self, events):
        return [(e["name"], _local(e).date(), _local(e).hour) for e in events]

    def test_stage_clock_reads_the_start_of_a_range(self):
        for text, want in (("6\u20138pm", (18, 0)), ("11-1pm", (11, 0)), ("11am-1pm", (11, 0)), ("5:30-8:30 p.m.", (17, 30)),
                           ("7:30pm - $129", (19, 30)), ("December 1 - 7:30PM", (19, 30)), ("10-12pm", (10, 0)), ("no time", None)):
            self.assertEqual(scrapers._stage_clock(text), want, text)

    def test_irondale(self):
        a, b = TODAY + timedelta(days=5), TODAY - timedelta(days=5)

        def show(name, lines, closed=False):
            return ('<div class="home-hero-hedding-div"><div class="w-richtext">' + "".join(f"<p>{x}</p>" for x in lines)
                    + f'</div><h1>{name}</h1><div class="is-closed-text{"" if closed else " w-condition-invisible"}">closed</div></div>')
        got = self._read(scrapers.scrape_irondale, {
            "/": "".join(f'<a href="/on-stage/{n}">INFO</a>' for n in ("party", "run", "gone", "group")),
            "/on-stage/party": show("Party", [_day(a), "DOORS OPENS at 5PM", "READING at 6PM"]),
            "/on-stage/run": show("Miss Julie", [f"{_day(b)} - {_day(a)}", "Monday-Saturday at 7:30 PM"]),
            "/on-stage/gone": show("Gone", [_day(a), "at 6PM"], closed=True),
            "/on-stage/group": show("NextGen", [f"Miss Julie, the first production, runs {_day(b)} - {_day(a)}"])})
        self.assertEqual(self._times(got[:1]), [("Party", a, 18)])
        self.assertEqual([(e["name"], e["date"], e["ends"]) for e in got[1:]], [("Miss Julie", None, a.isoformat())])

    def test_baruch(self):
        a, b = TODAY + timedelta(days=5), TODAY + timedelta(days=7)
        e, = self._read(scrapers.scrape_baruch_pac, {"/": "<h1>Tickets</h1><h2>Company Presents BRUJAS (world premiere)<br/>"
                        f'{_day(a)} - {_day(b)}, {b.year}<br/>$30 general / $15 students <a href="https://t.org/1">Purchase</a></h2>'})
        self.assertEqual((e["name"], _local(e).date(), e["price"], e["url"]), ("Company Presents BRUJAS (world premiere)", a, "$30", "https://t.org/1"))

    def test_target_margin_names_the_show_not_the_people(self):
        a, b = TODAY + timedelta(days=5), TODAY + timedelta(days=6)
        when = f"{_day(a)} \u2013 {b.day} at 7:30pm" if a.month == b.month else f"{_day(a)} \u2013 {_day(b)} at 7:30pm"
        got = self._read(scrapers.scrape_target_margin, {
            "/": '<ul><li><a href="#">What\u2019s Happening</a><ul><li><a href="/fest">F</a></li><li><a href="/cafe">C</a></li></ul></li></ul>',
            "/fest": f"<h1>TMT Hosts: Festival</h1><p>Party Dish</p><p>Created and Performed by</p><p>Amanda H</p><p>Directed by</p><p>Molly</p><p>Performances:</p><p>{when}</p>",
            "/cafe": f"<h1>Community Caf\u00e9</h1><p>HOLIGAY SOIR\u00c9E</p><p>{a:%A}, {_day(a)}, 6-9 PM</p>"})
        self.assertEqual(self._times(got), [("Party Dish", a, 19), ("Party Dish", b, 19), ("Holigay Soir\u00e9e", a, 18)])

    def test_hostos_cards(self):
        a, b = TODAY + timedelta(days=5), TODAY + timedelta(days=60)
        start, end = TODAY - timedelta(days=5), TODAY + timedelta(days=40)

        def card(head, when, link):
            rich = lambda lines: '<div class="wixui-rich-text">' + "".join(f"<p>{x}</p>" for x in lines) + "</div>"
            return (f'<div class="wixui-repeater__item">{rich(head)}{rich(when)}{rich(["A blurb about the show."])}'
                    f'<a href="{link}">MORE INFO</a><a href="https://mpv.tickets.com/1">TICKETS</a></div>')
        got = self._read(scrapers.scrape_hostos, {"/": "".join([
            card(["FOR SCHOOLS &amp; DAYTIME GROUPS", "Papo Vázquez", "Holiday Jazz", "&amp; Latin Jazz Parranda", "FREE ADMISSION | RSVP REQUIRED"],
                 [f"{a:%A}, {_day(a)} | 11:00 AM", f"{a:%A}, {_day(a)} | 12:30 PM"], "/day"),
            card(["A Grand Pistachio Production", "LAYER THE WALLS PART II"], [f"{a:%A}, {_day(a)} | 2:00 PM"], "/walls"),
            card(["Too Far Out"], [f"{b:%A}, {_day(b)} | 3:00 PM"], "/far"),
            card(["Residency Exhibition"], ["On View:", f"{_day(start)}, {start.year} -", f"{_day(end)}, {end.year}"], "/show")])})
        shows = [e for e in got if e["date"]]
        self.assertEqual(self._times(shows), [
            ("Papo Vázquez: Holiday Jazz & Latin Jazz Parranda (daytime show for schools & groups)", a, 11),
            ("Papo Vázquez: Holiday Jazz & Latin Jazz Parranda (daytime show for schools & groups)", a, 12),
            ("Layer the Walls Part II", a, 14)])
        self.assertEqual((shows[0]["price"], shows[0]["url"], shows[2]["price"]), ("Free", "https://x.org/day", None))
        ex, = [e for e in got if not e["date"]]
        self.assertEqual((ex["name"], ex["ends"], ex["category"]), ("Residency Exhibition", end.isoformat(), "art"))

    def test_triskelion(self):
        a = TODAY + timedelta(days=5)
        got = self._read(scrapers.scrape_triskelion, {
            "/": '<a href="/fall-2026-performances">F</a>',
            "/fall-2026-performances": f'<a class="grid-item" href="/fall-2026-performances/k"><h3>KAYLA F | {_day(a, True).upper()}</h3></a><a class="grid-item" href="/s"><h3>SUPPORT</h3></a>',
            "/fall-2026-performances/k": "<p>DOORS: 7:30 PM CURTAIN: 8 PM</p>"})
        self.assertEqual(self._times(got), [("Kayla F", a, 20)])

    def test_heights_players_skips_auditions(self):
        a, b = TODAY + timedelta(days=5), TODAY + timedelta(days=15)
        got = self._read(scrapers.scrape_heights_players, {
            "/": '<a href="/season-71">S</a>',
            "/season-71": '<nav><a href="/lobby-hero">Lobby Hero</a></nav><p>Lobby Hero</p><p>by Kenneth</p>'
                          f"<p>{_day(a)}th-{_day(b)}th, {b.year}</p><p>Auditions {_day(a)}, {a.year}</p>"})
        self.assertEqual([(e["name"], _local(e).date(), e["url"]) for e in got], [("Lobby Hero", a, "https://x.org/lobby-hero")])

    def test_theater_555(self):
        a, b = TODAY - timedelta(days=5), TODAY + timedelta(days=15)
        e, = self._read(scrapers.scrape_theater_555, {"/": "<p>COMING SOON...</p><p>X AND</p><p>PRESENT</p><p>THAT</p><p>TAP DANCE</p><p>SHOW</p><p>THATSHOW.COM</p>"
                        f"<p>{_day(a, True).upper()}, {a.year} - {_day(b, True).upper()}, {b.year}</p>"})
        self.assertEqual((e["name"], e["ends"]), ("That Tap Dance Show", b.isoformat()))

    def _reply(self, data):
        return type("Reply", (), {"raise_for_status": lambda self: None, "json": lambda self: data})()

    def test_company_xiv(self):
        a = TODAY + timedelta(days=2)
        rows = [{"planyo_id": 1, "start_timestamp": f"{a} 20:00:00", "num_seats": 0}]
        page = {"/": "<p>To make a reservation for Nutcracker Rouge : Click on a date</p>"}
        with patch.object(scrapers._SESSION, "post", return_value=self._reply(rows)):
            e, = self._read(scrapers.scrape_company_xiv, page)
        self.assertEqual((e["name"], _local(e).hour, e["sold_out"]), ("Company XIV: Nutcracker Rouge", 20, True))
        with patch.object(scrapers._SESSION, "post", return_value=self._reply(rows + [{**rows[0], "planyo_id": 2}])):
            self.assertEqual({e["name"] for e in self._read(scrapers.scrape_company_xiv, page)}, {"Company XIV"})

    def test_paris_theater(self):
        a = TODAY + timedelta(days=2)
        show = {"id": "9", "filmId": "F", "isSoldOut": False, "attributeIds": ["q", "z"], "schedule": {"startsAt": f"{a}T18:30:00-05:00"}}
        day = {"showtimes": [show], "relatedData": {"films": [{"id": "F", "title": {"text": "Ink"}}],
               "attributes": [{"id": "q", "name": {"text": "Q&A"}}, {"id": "z", "name": {"text": "Open Captioning"}}]}}
        dates = {"datesByFilm": {"F": [str(a), str(a)], "G": [str(TODAY + timedelta(days=300))]}}
        with patch.object(scrapers._SESSION, "get", side_effect=[self._reply(dates), self._reply(day)]):
            e, = scrapers.scrape_paris_theater("https://x.org/", None, pause=0)
        self.assertEqual((e["name"], e["category"], _local(e).date()), ("Ink (Q&A)", "film", a))
        with patch.object(scrapers._SESSION, "get", side_effect=[self._reply(dates), scrapers.requests.ConnectionError("x")]), \
                self.assertRaises(scrapers.IncompleteListing):
            scrapers.scrape_paris_theater("https://x.org/", None, pause=0)

    def test_harvestworks_needs_a_public_address(self):
        a = TODAY + timedelta(days=3)

        def card(slug, kind):
            return (f'<li class="type-event event-category-{kind}"><p>{_day(a, True)}</p>'
                    f'<a class="gb-text" href="https://x.org/event/{slug}"><span>Performance</span>: {slug}</a></li>')

        def fetch(u, ua):
            if "?date=" in u:
                return _soup('<a href="?date=202612&amp;d=1">1</a>' + card("here", "performance") + card("secret", "performance") + card("call", "open-call"))
            return _soup(f"<p>{_day(a)}, {a.year} 6:30pm \u2013 8pm</p><p>" + ("596 Broadway, #602" if "here" in u else "Address after purchase") + "</p>")
        with patch.object(scrapers, "fetch_soup", side_effect=fetch):
            e, = scrapers.scrape_harvestworks("https://x.org/events/", None)
        self.assertEqual((e["name"], _local(e).hour, e["address"]), ("here", 18, "596 Broadway, New York, NY 10012"))

    def test_bandzoogle_calendar(self):
        a = TODAY + timedelta(days=3)

        def row(name, place, day=a):
            return (f'<tr><td><span class="date-long"><time class="from"><span class="date">{day:%A}, {_day(day)}</span> @ <span class="time">7:00PM</span></time></span></td>'
                    f'<td class="event-name"><span class="text">{name}</span><span class="text">{place}</span></td>'
                    f'<td class="event-location"><span class="text">{place}</span></td></tr>')
        page = ('<div class="zoogle-feature"><table>' + row("PIGPLAY", "The Makers\u2019 Space, Brooklyn, NY") + row("Away", "The Brick, Brooklyn, NY")
                + row("Past", "", TODAY - timedelta(days=3)) + "</table></div>")
        with patch.object(scrapers, "fetch_soup", return_value=_soup(page)):
            here, away = scrapers.scrape_bandzoogle_calendar("https://x.org/calendar", None, "The Makers' Space", "281 N 7th St")
        self.assertEqual((here["name"], _local(here).date(), _local(here).hour, here["venue"], here["address"]), ("PIGPLAY", a, 19, "The Makers' Space", "281 N 7th St"))
        self.assertEqual((away["venue"], "address" in away), ("The Brick", False))


if __name__ == "__main__":
    unittest.main()
