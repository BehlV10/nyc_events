"""Unit tests for Issue #329 scraper fixes and duplicate source-name health tracking."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import source_health  # noqa: E402


class LincolnSquareBidTests(unittest.TestCase):
    def test_parses_real_times_year_rollover_and_ajax_pagination(self):
        # 2026-12-12 23:50 UTC == 18:50 ET (after the old hardcoded 18:00 cutoff).
        fixed_now = datetime(2026, 12, 12, 23, 50, tzinfo=timezone.utc)
        page1_html = """
        <div data-archive="events" data-config='{"type":"events","page_id":4481}' data-signature="sig123" data-page="1">
          <div class="event-item">
            <div class="event-item-content">
              <h3><a href="https://www.lincolnsquarebid.org/events/evening-show/">Evening Concert</a></h3>
              <p>12/12  7:30pm</p>
              <p>Merkin Hall</p>
            </div>
          </div>
          <div class="event-item">
            <div class="event-item-content">
              <h3><a href="https://www.lincolnsquarebid.org/events/all-day/">All-Day Exhibition</a></h3>
              <p>12/12</p>
              <p>NYPL Performing Arts</p>
            </div>
          </div>
          <div class="event-item">
            <div class="event-item-content">
              <h3><a href="https://www.lincolnsquarebid.org/events/past-morning/">Past Morning Talk</a></h3>
              <p>12/12  9am - 11am</p>
              <p>Lincoln Center</p>
            </div>
          </div>
        </div>
        """
        page2_html = """
        <div class="event-item">
          <div class="event-item-content">
            <h3><a href="https://www.lincolnsquarebid.org/events/next-day/">Next Day Matinee</a></h3>
            <p>12/13  3pm - 5pm</p>
            <p>Peter Jay Sharp Theatre</p>
          </div>
        </div>
        """
        get_resp = mock.Mock(status_code=200, text=page1_html)
        get_resp.raise_for_status = mock.Mock()
        post_resp = mock.Mock(
            status_code=200,
            json=mock.Mock(return_value={"success": True, "data": {"html": page2_html, "page": 2, "pages": 2}}),
        )

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_now.astimezone(tz) if tz else fixed_now.replace(tzinfo=None)

        with mock.patch.object(scrapers, "datetime", _FixedDatetime), \
             mock.patch.object(scrapers._SESSION, "get", return_value=get_resp), \
             mock.patch.object(scrapers._SESSION, "post", return_value=post_resp) as mock_post:
            events = scrapers.scrape_lincoln_square_bid("https://www.lincolnsquarebid.org/events", "ua")

        names = [e["name"] for e in events]
        self.assertIn("Evening Concert", names)
        self.assertIn("All-Day Exhibition", names)
        self.assertIn("Next Day Matinee", names)
        self.assertNotIn("Past Morning Talk", names)
        evening = next(e for e in events if e["name"] == "Evening Concert")
        self.assertEqual(evening["date"], "2026-12-13T00:30:00+00:00")
        self.assertFalse(evening["time_unknown"])
        self.assertEqual(mock_post.call_count, 1)


class NewSchoolRecurringTests(unittest.TestCase):
    def test_advances_past_first_date_to_next_upcoming_tns_date(self):
        fixed_now_ms = int(datetime(2026, 12, 12, 23, 0, tzinfo=timezone.utc).timestamp() * 1000)
        next_ts = int(datetime(2026, 12, 14, 1, 30, tzinfo=timezone.utc).timestamp() * 1000)
        past_ts = int(datetime(2026, 12, 2, 1, 30, tzinfo=timezone.utc).timestamp() * 1000)
        payload = {
            "hits": [
                {
                    "title": "The Stone at The New School: December Calendar",
                    "first_date": "2026-12-01T20:30:00-05:00",
                    "tns_dates": [past_ts, next_ts],
                    "location_name": "The Glassbox Theater",
                    "url": "https://event.newschool.edu/thestone1226",
                }
            ]
        }
        resp = mock.Mock(status_code=200, json=mock.Mock(return_value=payload))
        resp.raise_for_status = mock.Mock()
        with mock.patch.object(scrapers.time, "time", return_value=fixed_now_ms / 1000.0), \
             mock.patch.object(scrapers._SESSION, "post", return_value=resp):
            events = scrapers.scrape_new_school(None, "ua")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["date"], "2026-12-14T01:30:00+00:00")


class GrandBazaarTests(unittest.TestCase):
    def test_parses_events_archive_skips_closed_and_rolls_year(self):
        fixed_now = datetime(2026, 12, 12, 12, 0, tzinfo=scrapers.EASTERN)
        html_doc = """
        <a href="https://grandbazaarnyc.org/events/holiday-bazaar/">
          <div><span class="date-second text-uppercase">13 December</span><small> 10:00 AM - 5:00 PM</small></div>
          <h3>Holiday Bazaar</h3>
        </a>
        <a href="https://grandbazaarnyc.org/events/grand-bazaar-nyc-is-closed-2/">
          <div><span class="date-second text-uppercase">27 December</span><small> 10:00 AM - 5:00 PM</small></div>
          <h3>Grand Bazaar NYC is CLOSED</h3>
        </a>
        <a href="https://grandbazaarnyc.org/events/winter-wellness/">
          <div><span class="date-second text-uppercase">10 January</span><small> 10:00 AM - 4:30 PM</small></div>
          <h3>Winter Wellness and Welcome Back Bazaar</h3>
        </a>
        """
        resp = mock.Mock(status_code=200, text=html_doc)

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_now.astimezone(tz) if tz else fixed_now.replace(tzinfo=None)

        with mock.patch.object(scrapers, "datetime", _FixedDatetime), \
             mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            events = scrapers.scrape_grand_bazaar_nyc("https://grandbazaarnyc.org/events/", "ua")

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["name"], "Grand Bazaar NYC: Holiday Bazaar")
        self.assertTrue(events[0]["date"].startswith("2026-12-13"))
        self.assertEqual(events[1]["name"], "Grand Bazaar NYC: Winter Wellness and Welcome Back Bazaar")
        self.assertTrue(events[1]["date"].startswith("2027-01-10"))


class BryantParkCalendarTests(unittest.TestCase):
    def test_parses_month_calendar_strips_span_time_and_sets_start_time(self):
        fixed_now = datetime(2026, 12, 12, 9, 0, tzinfo=scrapers.EASTERN)
        html_doc = """
        <a class="calendarEvent" href="/calendar/event/ice-skating/2026-12-13">
            Ice Skating<span>8:00am-11:59pm</span>
        </a>
        <a class="calendarEvent" href="/calendar/event/juggling/2026-12-14">
            Juggling Class<span>11:30am-2:00pm</span>
        </a>
        <a class="calendarEvent" href="/calendar/event/past-event/2026-12-01">
            Past Event<span>10:00am-11:00am</span>
        </a>
        """
        resp = mock.Mock(status_code=200, text=html_doc)

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_now.astimezone(tz) if tz else fixed_now.replace(tzinfo=None)

        with mock.patch.object(scrapers, "datetime", _FixedDatetime), \
             mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            events = scrapers.scrape_bryant_park("https://bryantpark.org/calendar/month", "ua")

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["name"], "Bryant Park: Ice Skating")
        self.assertEqual(events[0]["date"], "2026-12-13T08:00:00-05:00")
        self.assertFalse(events[0]["time_unknown"])
        self.assertEqual(events[1]["name"], "Bryant Park: Juggling Class")
        self.assertEqual(events[1]["date"], "2026-12-14T11:30:00-05:00")


class SourceHealthDuplicateNameTests(unittest.TestCase):
    def test_duplicate_source_names_with_distinct_urls_do_not_collide(self):
        soon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        venues = [
            {"venue": "Pete's Candy Store", "url": "https://www.petescandystore.com/calendar/", "events": [{"date": soon}] * 82},
            {"venue": "Pete's Candy Store", "url": "https://www.petescandystore.com/", "events": [{"date": soon}] * 8},
            {"venue": "Bryant Park", "url": "https://bryantpark.org/activities/dance-party", "events": []},
            {"venue": "Bryant Park", "url": "https://bryantpark.org/activities/games", "events": [{"date": soon}] * 24},
        ]
        with tempfile.TemporaryDirectory() as d:
            kw = dict(
                path=os.path.join(d, "status.json"),
                history_path=os.path.join(d, "history.json"),
                alerts_path=os.path.join(d, "alerts.md"),
            )
            with mock.patch("builtins.print"):
                for _ in range(7):
                    rows = source_health.write_report(venues, **kw)
            self.assertFalse(os.path.exists(kw["alerts_path"]))
            self.assertTrue(all(not r.get("shrunk_from") for r in rows))


if __name__ == "__main__":
    unittest.main()
