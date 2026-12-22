"""Sources behind GitHub issues #460 (Bryant Park and QNS returning far fewer events) and #438 (KWEEN)."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers


def _at(fixed):
    class _Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
    return mock.patch.object(scrapers, "datetime", _Fixed)


def _html(body):
    return mock.Mock(status_code=200, text=body)


class BryantParkMonths(unittest.TestCase):
    NOW = datetime(2026, 12, 29, 9, 0, tzinfo=scrapers.EASTERN)

    def _scrape(self, pages):
        asked = []

        def get(url, **_kw):
            asked.append(url)
            page = pages[url]
            if isinstance(page, Exception):
                raise page
            return page
        with _at(self.NOW), mock.patch.object(scrapers._SESSION, "get", side_effect=get):
            return scrapers.scrape_bryant_park("https://bryantpark.org/calendar/month", "ua"), asked

    @staticmethod
    def _link(slug, day, name):
        return f'<a href="/calendar/event/{slug}/{day}">{name}<span>6:00pm-8:00pm</span></a>'

    def test_next_month_is_read_across_the_new_year_without_repeats(self):
        shared = self._link("winter-dance", "2027-01-01", "Winter Dance")  # both month grids show the edge days
        events, asked = self._scrape({
            "https://bryantpark.org/calendar/month": _html(self._link("juggling", "2026-12-30", "Juggling Class") + shared),
            "https://bryantpark.org/calendar/month/2027/01": _html(shared + self._link("vinyl", "2027-01-20", "Vinyl Nights")),
        })
        self.assertEqual(asked[1], "https://bryantpark.org/calendar/month/2027/01")
        self.assertEqual([(e["name"], e["date"][:10]) for e in events], [
            ("Bryant Park: Juggling Class", "2026-12-30"), ("Bryant Park: Winter Dance", "2027-01-01"),
            ("Bryant Park: Vinyl Nights", "2027-01-20")])

    def test_a_missing_next_month_keeps_this_one(self):
        this_month = _html(self._link("juggling", "2026-12-30", "Juggling Class"))
        for broken in (mock.Mock(status_code=404, text=""), ConnectionError("down")):
            events, _ = self._scrape({"https://bryantpark.org/calendar/month": this_month,
                                      "https://bryantpark.org/calendar/month/2027/01": broken})
            self.assertEqual(len(events), 1)


class CommunityPaperSteps(unittest.TestCase):
    API = "https://events.qns.com/wp-json/tribe/events/v1/events?per_page=50"

    @staticmethod
    def _row(title, day, clock="18:00:00"):
        return {"title": title, "url": "https://events.qns.com/event/x/", "start_date": f"{day} {clock}",
                "end_date": f"{day} 20:00:00", "timezone": "America/New_York", "venue": {"venue": "Hall"}}

    def _scrape(self, url, answer):
        asked = []

        def get(u, **_kw):
            asked.append(re.search(r"start_date=([\d-]+)", u).group(1))
            data = answer(asked[-1])
            if isinstance(data, Exception):
                raise data
            return mock.Mock(json=lambda: data)
        with mock.patch.object(scrapers._SESSION, "get", side_effect=get):
            return scrapers.scrape_tribe_events_api(url, "ua"), asked

    def test_start_date_moves_on_from_the_last_row_or_by_a_day(self):
        today = datetime.now(scrapers.EASTERN).date()
        day = [(today + timedelta(days=n)).isoformat() for n in range(6)]
        answers = {day[0]: [self._row("A", day[0]), self._row("B", day[2])],  # next: the last row's day
                   day[2]: [self._row("B", day[2]), self._row("C", day[2])],  # one full day: next is the day after
                   day[3]: [self._row("D", day[3])]}
        events, asked = self._scrape(self.API, lambda d: {"events": answers.get(d, [])})
        self.assertEqual(asked, [day[0], day[2], day[3], day[4]])
        self.assertEqual([e["name"] for e in events], ["A", "B", "C", "D"])

    def test_steps_are_limited_and_a_late_failure_keeps_what_was_read(self):
        _, asked = self._scrape(self.API, lambda d: {"events": [self._row("Every day", d)]})
        self.assertEqual(len(asked), scrapers._COMMUNITY_PAPER_STEPS)
        today = datetime.now(scrapers.EASTERN).date().isoformat()
        events, _ = self._scrape(self.API, lambda d: {"events": [self._row("A", d)]} if d == today else ConnectionError("down"))
        self.assertEqual([e["name"] for e in events], ["A"])

    def test_other_calendars_still_make_one_request_without_a_next_page(self):
        _, asked = self._scrape("https://venue.example/wp-json/tribe/events/v1/events?per_page=50",
                                lambda d: {"events": [self._row("A", d)]})
        self.assertEqual(len(asked), 1)


class Kween(unittest.TestCase):
    NOW = datetime(2026, 12, 21, 9, 0, tzinfo=scrapers.EASTERN)

    def _scrape(self, text):
        with _at(self.NOW), mock.patch.object(scrapers._SESSION, "get", return_value=_html(f"<h2>{text}</h2>")):
            return scrapers.scrape_kween("https://www.kweenastoria.com/", "ua")

    def test_schedule_comes_from_the_page(self):
        events = self._scrape("Best Drag Brunch NYC 2026 GLAM AWARD Winner</h2><h2>Saturdays &amp; Sundays at 1 &amp; 3:30pm")
        self.assertEqual([e["date"] for e in events[:3]],
                         ["2026-12-26T13:00:00-05:00", "2026-12-27T13:00:00-05:00", "2027-01-02T13:00:00-05:00"])
        self.assertIn("1:00 PM and 3:30 PM", events[0]["description"])
        self.assertEqual({datetime.fromisoformat(e["date"]).weekday() for e in self._scrape("Drag Brunch Sundays at 12pm")}, {6})

    def test_no_schedule_on_the_page_means_no_events(self):
        self.assertEqual(self._scrape("Best Drag Brunch in Queens. Open Saturdays 12pm - 4am"), [])

    def test_it_is_a_source(self):
        self.assertIn("scrape_kween", {v["scraper"].__name__ for v in scrapers._ALL_VENUES if v["name"] == "KWEEN Astoria"})


if __name__ == "__main__":
    unittest.main()
