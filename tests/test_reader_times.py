"""Start times that only the event's own page, box office or ticket seller knows."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dance_text
import scrapers as S  # noqa: E402

DAY = date(2030, 11, 18)  # a Monday
MIDNIGHT = "2030-11-18T05:00:00+00:00"


def local(e):
    return datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).strftime("%Y-%m-%d %H:%M")


class PageTimes(unittest.TestCase):
    def test_list_of_dates_then_the_time(self):
        page = "Mondays November 11, 2030 November 18, 2030 November 25, 2030 7:00pm – 9:00pm $80"
        self.assertEqual(S.start_time_from_page(page, DAY), (19, 0))

    def test_show_time_wins_over_doors(self):
        self.assertEqual(S.start_time_from_page("Monday Nov 18 DOORS 5:30pm | SHOW 6:30pm", DAY), (18, 30))
        self.assertEqual(S.start_time_from_page("Monday Nov 18 Doors 5:30pm", DAY), (17, 30))

    def test_weekly_night_only_on_its_weekday(self):
        page = "Every Monday · 7 PM–midnight, Happy hour 6-8pm"
        self.assertEqual(S.start_time_from_page(page, DAY), (19, 0))
        self.assertIsNone(S.start_time_from_page(page, DAY + timedelta(days=1)))

    def test_site_search_tag_is_wall_clock(self):
        for stamp in ("2030-11-18T19:30:00Z", "2030-11-18T19:30:00-05:00"):
            page = f'<meta class="swiftype" name="start_date" data-type="date" content="{stamp}">'
            self.assertEqual(S.start_time_from_page(page, DAY), (19, 30))

    def test_several_performances_need_the_same_title(self):
        node = '{"@type":"Event","name":"%s","startDate":"2030-11-18T%s:00-05:00"}'
        page = "<script type=\"application/ld+json\">[" + ",".join(
            [node % ("Kids Day - Mon at 11:45AM", "11:45"), node % ("Kids Day - Mon at 1:30PM", "13:30"), node % ("Other", "20:00")]) + "]</script>"
        self.assertEqual(S.performances_from_page(page, DAY, "Kids Day"), [(11, 45), (13, 30)])
        self.assertEqual(S.performances_from_page(page, DAY, "Other"), [])
        two = "Monday Nov 18 DOORS 5:30pm | SHOW 6:30pm get tickets Monday Nov 18 DOORS 8:00pm | SHOW 9:00pm"
        self.assertEqual(S.performances_from_page(two, DAY, "Jazz Room"), [(18, 30), (21, 0)])


    def test_theatre_guide_performance_list(self):
        page = '"schemaRun":{"occurrences":[{"startsAt":"2030-11-18T14:00:00-05:00"},{"startsAt":"2030-11-18T19:30:00-05:00"},{"startsAt":"2030-11-19T14:00:00-05:00"}]}'
        self.assertEqual(S.performances_from_page(page, DAY, "Nutcracker"), [(14, 0), (19, 30)])

    def test_pinball_start_without_am_or_pm(self):
        self.assertEqual(S._parse_ifpa_tournament("<p>Sign ups at 5, starts at 5:30. $10</p>")["hm"], (17, 30))
        self.assertIsNone(S._parse_ifpa_tournament("<p>Signups: 3:00 PM</p>")["hm"])


class FillMissingTimes(unittest.TestCase):
    def fill(self, events, page, cache=None):
        results = [{"venue": "Hall", "url": "https://h.example/", "events": events}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.json")
            if cache is not None:
                with open(path, "w") as f:
                    json.dump(cache, f)
            S._fill_missing_times(results, path=path, fetch=lambda u: page)
            again = [{"venue": "Hall", "url": "https://h.example/", "events": [dict(e) for e in self.before]}]
            S._fill_missing_times(again, path=path, fetch=lambda u: self.fail("not cached"))
        self.assertEqual([local(e) for e in again[0]["events"]], [local(e) for e in results[0]["events"]])
        return results[0]["events"]

    def setUp(self):
        self.before = [{"name": "Jazz Room", "date": MIDNIGHT, "url": "https://h.example/a", "time_unknown": True}]

    def test_two_shows_become_two_listings(self):
        page = "Monday Nov 18 DOORS 5:30pm | SHOW 6:30pm x Monday Nov 18 DOORS 8:00pm | SHOW 9:00pm"
        out = self.fill([dict(e) for e in self.before], page)
        self.assertEqual([local(e) for e in out], ["2030-11-18 18:30", "2030-11-18 21:00"])
        self.assertFalse(any(e.get("time_unknown") for e in out))

    def test_an_old_no_time_answer_is_read_again(self):
        import time
        old = {"https://h.example/a|2030-11-18": {"ts": time.time(), "hm": None}}
        (e,) = self.fill([dict(x) for x in self.before], "Monday Nov 18 at 8 PM", cache=old)
        self.assertEqual(local(e), "2030-11-18 20:00")

    def test_midnight_movie_is_a_real_time(self):
        self.before = [{"name": "Film", "date": MIDNIGHT, "url": "https://h.example/f", "showtimes": [MIDNIGHT]}]
        (e,) = self.fill([dict(x) for x in self.before], "")
        self.assertNotIn("time_unknown", e)


class EventbriteSessions(unittest.TestCase):
    def run_fill(self, events, answers):
        results = [{"venue": "AllEvents NYC", "events": events}]
        with tempfile.TemporaryDirectory() as tmp:
            S._fill_eventbrite_sessions(results, path=os.path.join(tmp, "s.json"), lookup=lambda i, ua: answers[i], sleep=lambda s: None)
        return results[0]["events"]

    def listing(self, **kw):
        return {"name": "Class", "date": MIDNIGHT, "url": "https://www.eventbrite.com/e/2003557068125", "time_unknown": True, **kw}

    def test_time_and_link_of_that_days_session(self):
        got = {"2003557068125": {"sessions": [["11", "2030-11-11T13:00:00"], ["12", "2030-11-18T17:00:00"]], "complete": True}}
        (e,) = self.run_fill([self.listing()], got)
        self.assertEqual((local(e), e["url"]), ("2030-11-18 17:00", "https://www.eventbrite.com/e/12"))
        self.assertNotIn("time_unknown", e)

    def test_two_sessions_a_day(self):
        got = {"2003557068125": {"sessions": [["12", "2030-11-18T17:00:00"], ["13", "2030-11-18T20:00:00"]], "complete": True}}
        self.assertEqual([local(e) for e in self.run_fill([self.listing()], got)], ["2030-11-18 17:00", "2030-11-18 20:00"])

    def test_a_day_eventbrite_does_not_have_is_dropped_only_when_the_list_is_complete(self):
        got = {"2003557068125": {"sessions": [["11", "2030-11-11T13:00:00"]], "complete": True}}
        timed = self.listing(time_unknown=False)
        self.assertEqual(self.run_fill([self.listing(), timed], got), [timed])
        got["2003557068125"]["complete"] = False
        self.assertEqual(len(self.run_fill([self.listing()], got)), 1)

    def test_midnight_is_a_time_left_blank(self):
        got = {"2003557068125": {"sessions": [["12", "2030-11-18T00:00:00"]], "complete": True}}
        self.assertEqual(self.run_fill([self.listing()], got), [self.listing()])

    def test_a_failed_lookup_changes_nothing(self):
        self.assertEqual(self.run_fill([self.listing()], {}), [self.listing()])

    def test_series_parent_and_one_off(self):
        class R:
            def __init__(self, d): self.d = d
            def raise_for_status(self): pass
            def json(self): return self.d
        def get(url, **kw):
            if "/series/7" in url:
                return R({"events": [{"id": 8, "start": {"local": "2030-11-18T17:00:00"}}], "pagination": {"has_more_items": True}})
            return R({"series_id": "7"} if "/events/8/" in url else {"start": {"local": "2030-11-01T10:00:00"}})
        with patch.object(S._SESSION, "get", get):
            self.assertEqual(S._eventbrite_sessions("8", "ua", sleep=lambda s: None),
                             {"sessions": [["8", "2030-11-18T17:00:00"]], "complete": False})
            self.assertEqual(S._eventbrite_sessions("9", "ua"), {"sessions": [["9", "2030-11-01T10:00:00"]], "complete": True})


class Performances(unittest.TestCase):
    def setUp(self):
        self.day = (datetime.now(S.EASTERN) + timedelta(days=5)).replace(hour=19, minute=0, second=0, microsecond=0)
        self.card = {"name": "Play", "url": "https://x.example/play", "venue": "X", "date": None, "ends": "2099-01-01", "_exhibition": True}

    def test_spektrix_widget(self):
        rows = [{"start": self.day.strftime("%Y-%m-%d %H:%M:%S"), "lowestPrice": "50.00", "cancelled": 0},
                {"start": self.day.strftime("%Y-%m-%d 14:00:00"), "lowestPrice": "50.00", "cancelled": 1}]
        page = f"<event-instances :instances='{json.dumps(rows)}'></event-instances>"
        with patch.object(S, "fetch_text", lambda u, headers=None: (None, page)):
            (e,) = S._show_performances(self.card, S._spektrix_shows, "ua")
        self.assertEqual((local(e), e["price"]), (self.day.strftime("%Y-%m-%d 19:00"), "$50+"))
        self.assertNotIn("_exhibition", e)

    def test_ovationtix_link_on_the_show_page(self):
        data = {"performances": [{"startDate": self.day.strftime("%Y-%m-%d %H:%M")}, {"startDate": self.day.strftime("%Y-%m-%d 00:00"), "allDay": True}]}
        with patch.object(S, "_ovationtix_production", lambda c, p, ua: data if (c, p) == ("42", "9") else self.fail()):
            self.assertEqual(S._ovationtix_shows('href="https://ci.ovationtix.com/42/production/9"', "ua"), [(self.day, None)])
            self.assertEqual(S._ovationtix_shows("ci.ovationtix.com/42/production/9 ci.ovationtix.com/42/production/8", "ua"), [])

    def test_no_performances_or_no_page_keeps_the_run(self):
        self.assertEqual(S._by_performance(self.card, []), [self.card])
        def refuse(u, headers=None):
            raise S.SiteRefused("no")
        with patch.object(S, "fetch_text", refuse):
            self.assertEqual(S._show_performances(self.card, S._spektrix_shows, "ua"), [self.card])


class SwingNightOff(unittest.TestCase):
    def test_the_start_of_a_range(self):
        for text, hm in (("7:30-9:30 pm", (19, 30)), ("9:30-12:00 midnight or later", (21, 30)), ("(8:30 to 12:30am)", (20, 30)),
                         ("6:00pm – 9:00pm", (18, 0)), ("28 Liberty Street", None), ("11am-2pm", (11, 0))):
            self.assertEqual(dance_text.swing_clock(text), hm, text)

    def test_a_night_called_off_is_not_listed(self):
        day = datetime.now(S.EASTERN) + timedelta(days=4)
        head = f"{day:%A}, {day:%B} {day.day}"
        def post(body):
            class R:
                def raise_for_status(self): pass
                def json(self): return [{"link": "https://s.example/", "content": {"rendered": f"<p><strong>{head}</strong></p><h4>Friday Night Blues</h4><p>{body}</p>"}}]
            return R()
        for body, n in (("No Friday Night Blues this week. Happy Holidays!", 0), ("Christmas Break – Returns January 5th.", 0), ("Hungarian House, 8:00pm, $20", 1)):
            with patch.object(S._SESSION, "get", lambda *a, **k: post(body)):
                self.assertEqual(sum(not e.get("_cancelled") for e in S.scrape_thisweekinswingnyc("https://s.example/", "ua")), n, body)


if __name__ == "__main__":
    unittest.main()
