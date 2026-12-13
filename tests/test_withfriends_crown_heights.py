"""Withfriends shop calendars, Another World's one-page site, and online-only entries in Wix/iCal feeds."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import venues_geo  # noqa: E402

SOON = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).strftime("%Y-%m-%d")


def _ev(name, label, time="19:00:00", parts=(), free=False, i=1):
    return {"id": str(i), "name": name, "startTime": f"{SOON} {time}", "description": "<p>Hello <b>there</b></p>",
            "publicPresentation": {"locationLabel": label, "freeEvent": free, "actionUrl": f"/event/{i}/x",
                                   "priceParts": [{"kind": "TEXT", "text": p} for p in parts]}}


def _scrape(events, page='<div data-id="42" data-base-url="/shop"></div>', **kwargs):
    resp = mock.Mock()
    resp.json.return_value = {"data": {"business": {"name": "Shop", "events": events}}}
    with mock.patch.object(scrapers, "fetch_text", return_value=(200, page)), \
            mock.patch.object(scrapers._SESSION, "post", return_value=resp) as post:
        out = scrapers.scrape_withfriends("https://withfriends.co/shop/events", "ua", **kwargs)
    return out, post


class WithfriendsTest(unittest.TestCase):
    def test_reads_local_time_link_place_and_price(self):
        out, post = _scrape([_ev("Open Mic", "Shop Uptown - Brooklyn, NY", parts=["$6.62 - $106.90", "sliding scale"])],
                            venue="Shop Uptown", address="1 Main St, Brooklyn, NY 11225")
        self.assertEqual(post.call_args.kwargs["json"]["variables"], {"id": "42"})
        e = out[0]
        local = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((local.strftime("%Y-%m-%d"), local.hour), (SOON, 19))
        self.assertEqual((e["venue"], e["address"]), ("Shop Uptown", "1 Main St, Brooklyn, NY 11225"))
        self.assertEqual(e["url"], "https://withfriends.co/event/1/x")
        self.assertEqual(e["price"], "$6.62–$106.90")
        self.assertIn("Hello", e["description"])

    def test_price(self):
        price = lambda parts, free: scrapers._withfriends_price({"priceParts": [{"text": p} for p in parts], "freeEvent": free})
        self.assertEqual(price(["Membership encouraged"], True), "Free")
        self.assertEqual(price(["$0.00 - $24.51"], True), "$0–$24.51")  # pay what you can, not just "Free"
        self.assertEqual(price(["$5.00"], False), "$5")
        self.assertIsNone(price([], False))

    def test_place_labels(self):
        self.assertEqual(scrapers._withfriends_place("The Hall, 132 West 138th Street, New York, NY, 10030, US"),
                         ("The Hall", "132 West 138th Street, New York, NY, 10030"))
        self.assertEqual(scrapers._withfriends_place("876 Riverside Drive, New York, NY 10032, US"),
                         (None, "876 Riverside Drive, New York, NY 10032"))

    def test_drops_online_members_only_preorders_and_skipped_branches(self):
        out, _ = _scrape([
            _ev("Virtual Club", "Online", i=1),
            _ev("Staff Picks", "Shop - Brooklyn, NY", parts=["Reserved for members"], i=2),
            _ev("ACOTAR 7 Preorder", "Shop - Brooklyn, NY", i=3),
            _ev("Rob Hart", "Shop Jersey City - Jersey City, NJ", i=4),
            _ev("Journal Club", "Shop - Brooklyn, NY", free=True, i=5)], skip_text_re="Jersey City")
        self.assertEqual([e["name"] for e in out], ["Journal Club"])

    def test_a_page_without_a_shop_is_an_error_not_an_empty_calendar(self):
        with self.assertRaises(ValueError):
            _scrape([], page="<title>Not Found</title>")


class AnotherWorldTest(unittest.TestCase):
    PAGE = """<p><span>{d} // 12:30pm-2:30pm<br/><span>General Meeting</span></span></p><p>Join us.</p>
      <p><span>{d} // 3-5pm<br/><span>Self Defense (IN BROWER PARK)</span></span></p><p>Beginner class.</p>
      <p><span>Mon, Oct 5 - Fri, Oct 16<br/>Another World is Closed</span></p>"""

    def _run(self, d, today):
        page = self.PAGE.format(d=f"{d:%a, %b} {d.day}")
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page)):
            return scrapers.scrape_another_world("https://anotherworld.nyc/", "ua", today=today)

    def test_parses_times_titles_and_park(self):
        today = datetime.now(scrapers.EASTERN).date()
        out = self._run(today + timedelta(days=4), today)
        self.assertEqual([(e["name"], e["venue"]) for e in out], [("General Meeting", "Another World"), ("Self Defense", "Brower Park")])
        hours = [datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).strftime("%H:%M") for e in out]
        self.assertEqual(hours, ["12:30", "15:00"])

    def test_stale_dates_do_not_roll_to_next_year(self):
        self.assertEqual(self._run(date(2026, 10, 3), date(2026, 12, 13)), [])


class OnlineEntriesTest(unittest.TestCase):
    def test_ical_skips_virtual_copy_and_names_the_room(self):
        day = SOON.replace("-", "")
        ev = "BEGIN:VEVENT\r\nUID:{u}\r\nDTSTART;TZID=America/New_York:{d}T130000\r\nSUMMARY:General Meeting\r\nLOCATION:{l}\r\nEND:VEVENT\r\n"
        text = "BEGIN:VCALENDAR\r\n" + ev.format(u=1, d=day, l="Virtual Event") \
            + ev.format(u=2, d=day, l="Another World - 629 Nostrand Ave\\, Brooklyn\\, NY 11216\\, USA") + "END:VCALENDAR\r\n"
        resp = mock.Mock(status_code=200, text=text)
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            out = scrapers.scrape_ical("https://x.org/a.ics", "ua")
        self.assertEqual([e["venue"] for e in out], ["Another World"])

    def test_wix_skips_zoom(self):
        evs = [{"title": t, "slug": t, "scheduling": {"config": {"startDate": f"{SOON}T23:00:00.000Z"}}, "location": {"name": n}}
               for t, n in (("group", "Zoom"), ("bazaar", "Pride Center"))]
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, json.dumps({"events": {"events": evs}}))):
            out = scrapers.scrape_wix_events("https://x.org/calendar", "ua")
        self.assertEqual([e["name"] for e in out], ["bazaar"])


class SourcesTest(unittest.TestCase):
    def test_crown_heights_venues_are_followed_and_pinned(self):
        urls = {v["name"]: v["url"] for v in scrapers.VENUES}
        for n in ("The Nonbinarian Bookstore (Withfriends)", "Crown Heights Tenant Union (own calendar)",
                  "Another World (own site)", "Another World (actions.nyc)"):
            self.assertIn(n, urls)
        self.assertTrue(urls["Brooklyn Community Pride Center (own calendar)"].endswith("/calendar"))
        for v in ("another world", "the nonbinarian bookstore", "brooklyn community pride center"):
            self.assertEqual(venues_geo._curated(v)[2], "Crown Heights")


class WordUpTest(unittest.TestCase):
    def test_no_name_variety_show_is_not_read_as_no_show(self):
        self.assertFalse(scrapers.is_placeholder_or_closed_event("No Name Variety Show"))
        self.assertTrue(scrapers.is_placeholder_or_closed_event("No show tonight"))

    def test_same_event_on_both_calendars_is_listed_once(self):
        at = datetime.now(scrapers.EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=3)
        iso = lambda d: d.astimezone(scrapers.timezone.utc).isoformat()
        wf = [{"name": "Our Work Against Power: Andrew Felsher", "date": iso(at), "url": "https://withfriends.co/event/1", "venue": "Recirculation, a project of Word Up"}]
        feed = "https://calendar.google.com/x.ics"
        gc = [{"name": "Between Workers & Bosses: Andrew Felsher", "date": iso(at - timedelta(minutes=30)), "url": feed, "venue": None},
              {"name": "Word Up Story Time", "date": iso(at), "url": feed, "venue": None},
              {"name": "POSTPONED: Conversation Circle", "date": iso(at), "url": feed, "venue": None}]
        with mock.patch.object(scrapers, "scrape_withfriends", return_value=wf), mock.patch.object(scrapers, "scrape_ical", return_value=gc):
            out = scrapers.scrape_word_up_books(feed, "ua")
        self.assertEqual([(e["name"], e["venue"]) for e in out],
                         [("Our Work Against Power: Andrew Felsher", "Recirculation"), ("Word Up Story Time", "Word Up Community Bookshop")])
        self.assertEqual(out[1]["url"], "https://wordupbooks.com/about-events")


if __name__ == "__main__":
    unittest.main()
