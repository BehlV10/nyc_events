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


if __name__ == "__main__":
    unittest.main()
