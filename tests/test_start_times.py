"""Listings whose source gives no start time get it from the event's own page, or show no time."""
import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import template as T  # noqa: E402

DAY = date(2030, 11, 18)


class StartTimeFromPage(unittest.TestCase):
    def test_json_ld_for_that_day(self):
        page = '{"startDate":"2030-11-18T19:30:00-05:00"} {"startDate":"2030-11-19T14:00:00-05:00"}'
        self.assertEqual(scrapers.start_time_from_page(page, DAY), (19, 30))

    def test_time_element_and_utc_stamp(self):
        self.assertEqual(scrapers.start_time_from_page('<time datetime="2030-11-18T18:00:00-05:00">6pm</time>', DAY), (18, 0))
        self.assertEqual(scrapers.start_time_from_page('"startDate": "2030-11-19T00:30:00Z"', DAY), (19, 30))

    def test_clock_written_after_the_date(self):
        page = "<p>Open daily 11 am to 6 pm.</p><h2>Monday, November 18, 2030 at 7:30 PM</h2><p>Doors 6:30 PM</p>"
        self.assertEqual(scrapers.start_time_from_page(page, DAY), (19, 30))

    def test_several_showtimes_or_only_opening_hours_stay_unknown(self):
        films = '{"startDate":"2030-11-18T16:35:00-05:00"}{"startDate":"2030-11-18T19:25:00-05:00"}'
        self.assertIsNone(scrapers.start_time_from_page(films, DAY))
        self.assertIsNone(scrapers.start_time_from_page("<p>Gallery hours: 11 am</p><p>Nov 18</p>" + "x" * 80, DAY))
        self.assertIsNone(scrapers.start_time_from_page('{"startDate":"2030-11-18"}', DAY))


    def test_end_after_until_and_zero_padded_days(self):
        page = "November 18, 2030 09:30 PM until November 18, 2030 11:30 PM"
        self.assertEqual(scrapers.start_time_from_page(page, DAY), (21, 30))
        self.assertEqual(scrapers.start_time_from_page("Date Jan 01 2031 Time 7:00 pm - 10:00 pm", date(2031, 1, 1)), (19, 0))

    def test_pinball_start_written_in_the_description(self):
        self.assertEqual(scrapers._parse_ifpa_tournament("<p>$6 + coindrop. Starts 8PM</p>")["hm"], (20, 0))
        self.assertIsNone(scrapers._parse_ifpa_tournament("<p>Starts 8PM. Finals start 10 pm</p>")["hm"])


class NotEvents(unittest.TestCase):
    def test_notices_are_dropped_and_events_kept(self):
        for t in ("Final Exam Period", "Incomplete Grade Request Deadline", "NYU Closed for Winter Recess", "Winter Recess for Students",
                  "OPEN 12p-5p", "CLOSED New Year's Day", "Closing: Christmas 2026", "Gift Certificates", "Happy Holidays, From Meyers",
                  "Korean Challenge — Write & Get Feedback 💙", "Weeklong Trip to Ischgl, Austria", "Brainery Annual Membership",
                  "Open Call: Marvels of Media at the Museum of the Moving Image", "Martin Luther King Jr. Day – Garden is OPEN"):
            self.assertTrue(scrapers.is_placeholder_or_closed_event(t), t)
        for t in ("Open Mic Night", "Winter Break Art Camp", "Closing Night Party", "Closing Reception: Holiday Lights", "Open Play",
                  "Spring Break Rave", "Final Exam: A Comedy Show"):
            self.assertFalse(scrapers.is_placeholder_or_closed_event(t), t)

    def test_park_amenities_are_not_typed_in_as_events(self):
        names = {row[0] for v in scrapers.MANUAL_RECURRING_EVENTS for row in v[3]}
        self.assertFalse([n for n in names if "Ping Pong" in n and "Bryant" in n or "Speed Chess" in n])


class CommunityPaperRuns(unittest.TestCase):
    def test_daily_all_day_runs_are_dropped_and_timed_or_single_ones_kept(self):
        day = (datetime.now(scrapers.EASTERN) + timedelta(days=2)).strftime("%Y-%m-%d")
        daily = {"rules": [{"type": "Custom"}]}

        def item(title, clock, all_day, recurrence):
            return {"title": title, "url": "https://events.amny.com/event/x/", "all_day": all_day, "recurrence": recurrence,
                    "start_date": f"{day} {clock}", "end_date": f"{day} 23:59:59", "timezone": "America/New_York",
                    "venue": {"venue": "Hall"}}
        data = {"events": [item("The Elf Experience", "00:00:00", True, daily), item("Lantern Festival", "17:30:00", False, daily),
                           item("Street Fair", "00:00:00", True, None)]}
        resp = mock.Mock(json=lambda: data)
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            events = scrapers.scrape_tribe_events_api("https://events.amny.com/wp-json/tribe/events/v1/events", "ua")
        self.assertEqual({e["name"] for e in events}, {"Lantern Festival", "Street Fair"})


class AllDayRuns(unittest.TestCase):
    def _source(self, venue, days):
        first = datetime(2030, 11, 18, tzinfo=scrapers.EASTERN)
        return {"venue": venue, "events": [{"name": "Santa Photos", "venue": "Mall", "time_unknown": True,
                                            "date": (first + timedelta(days=d)).isoformat()} for d in days]}

    def test_three_days_running_is_all_day_a_single_day_is_not(self):
        run, weekly, seller = self._source("Mall", (0, 1, 2)), self._source("Bar", (0, 7, 14)), self._source("SeatGeek NYC", (0, 1, 2))
        self.assertEqual(scrapers.mark_all_day_runs([run, weekly, seller]), 3)
        self.assertEqual(T._format_when_base({"_time_unknown": True, **run["events"][0]}), "All day")
        self.assertEqual(T._format_when_base({"_time_unknown": True, **weekly["events"][0]}), "Time TBA")


    def test_a_show_run_is_not_all_day(self):
        run = self._source("New York Theatre Guide", (0, 1, 2))
        for e in run["events"]:
            e["category"] = "theater"
        self.assertEqual(scrapers.mark_all_day_runs([run]), 0)


class FillMissingTimes(unittest.TestCase):
    def test_placeholder_times_are_replaced_cached_or_left_unknown(self):
        when = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).replace(hour=12, minute=0, second=0, microsecond=0)
        iso = when.astimezone(timezone.utc).isoformat()
        stamp = when.replace(hour=19, minute=30).isoformat()
        known = {"name": "Quartet", "date": iso, "url": "https://hall.example/e/1", "time_unknown": True}
        film = {"name": "Film", "date": iso, "url": "https://hall.example/e/2", "time_unknown": True}
        real_noon = {"name": "Lunch Concert", "date": iso, "url": "https://hall.example/e/3"}
        agg = {"name": "Party", "date": iso, "url": "https://allevents.in/x/1", "time_unknown": True}
        results = [{"venue": "Hall (own calendar)", "url": "https://hall.example/", "events": [known, film, real_noon]},
                   {"venue": "AllEvents NYC", "url": "https://allevents.in", "events": [agg]}]
        pages = {"https://hall.example/e/1": f'{{"startDate":"{stamp}"}}', "https://hall.example/e/2": "<p>no times here</p>"}
        asked = []
        fetch = lambda u: asked.append(u) or pages[u]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.json")
            self.assertEqual(scrapers._fill_missing_times(results, path=path, fetch=fetch), 1)
            self.assertEqual(sorted(asked), ["https://hall.example/e/1", "https://hall.example/e/2"])  # not the aggregator, not the real noon
            again = []
            scrapers._fill_missing_times(results, path=path, fetch=lambda u: again.append(u) or pages[u])
            self.assertEqual(again, [])  # answers and misses are cached
        self.assertEqual(datetime.fromisoformat(known["date"]).astimezone(scrapers.EASTERN).strftime("%H:%M"), "19:30")
        self.assertNotIn("time_unknown", known)
        self.assertTrue(film["time_unknown"])
        self.assertEqual(real_noon["date"], iso)

    def test_unknown_time_reaches_the_card(self):
        results = [{"venue": "Hall (own calendar)", "url": "https://hall.example/", "events": [
            {"name": "Mystery Film", "date": "2030-01-08T12:00:00-05:00", "url": "https://hall.example/e/2", "time_unknown": True},
            {"name": "Lunch Concert", "date": "2030-01-08T12:00:00-05:00", "url": "https://hall.example/e/3"}]}]
        dated, _t, _o = T.group_by_date(results)
        flags = {e["name"]: bool(e.get("_time_unknown")) for _d, evs in dated for e in evs}
        self.assertEqual(flags, {"Mystery Film": True, "Lunch Concert": False})


if __name__ == "__main__":
    unittest.main()
