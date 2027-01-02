"""Tests for cross-midnight carry-over of still-live events and trusted end times."""
import inspect
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import scrapers
import template
from scrapers import EASTERN


class TrustedEndTests(unittest.TestCase):
    def test_accepts_overnight_club_end(self):
        ev = {
            "date": "2027-01-23T22:00:00-05:00",
            "end": "2027-01-24T03:00:00-05:00",
        }
        end = template.trusted_end(ev)
        self.assertEqual(end, datetime(2027, 1, 24, 3, 0, tzinfo=EASTERN))

    def test_rejects_bogus_end_times(self):
        cases = [
            # end == start (e.g. DoNYC placeholder)
            {"date": "2027-01-23T21:00:00-05:00", "end": "2027-01-23T21:00:00-05:00"},
            # under 15 minutes
            {"date": "2027-01-23T21:00:00-05:00", "end": "2027-01-23T21:10:00-05:00"},
            # 11:59 PM placeholder
            {"date": "2027-01-23T20:00:00-05:00", "end": "2027-01-23T23:59:00-05:00"},
            # midnight-to-midnight all-day placeholder
            {"date": "2027-01-23T00:00:00-05:00", "end": "2027-01-24T00:00:00-05:00"},
            # 14-hour overnight (between 12h and 24h)
            {"date": "2027-01-23T19:00:00-05:00", "end": "2027-01-24T09:00:00-05:00"},
            # date-only start
            {"date": "2027-01-23", "end": "2027-01-24T03:00:00-05:00"},
        ]
        for ev in cases:
            with self.subTest(ev=ev):
                self.assertIsNone(template.trusted_end(ev))


class StillLivePastMidnightTests(unittest.TestCase):
    def test_cutoff_at_1230am(self):
        now = datetime(2027, 1, 24, 0, 30, tzinfo=EASTERN)

        # 11 PM start, no end -> within 3h -> live
        e_11pm = {"date": "2027-01-23T23:00:00-05:00", "_time": datetime(2027, 1, 23, 23, 0, tzinfo=EASTERN)}
        self.assertTrue(template._still_live_past_midnight(e_11pm, now))

        # 10:00 PM start, no end -> 2.5h ago -> live
        e_10pm = {"date": "2027-01-23T22:00:00-05:00", "_time": datetime(2027, 1, 23, 22, 0, tzinfo=EASTERN)}
        self.assertTrue(template._still_live_past_midnight(e_10pm, now))

        # 9:30 PM start, no end -> exactly 3h ago -> past
        e_930pm = {"date": "2027-01-23T21:30:00-05:00", "_time": datetime(2027, 1, 23, 21, 30, tzinfo=EASTERN)}
        self.assertFalse(template._still_live_past_midnight(e_930pm, now))

        # 9 PM club with 3 AM end -> still live
        e_club = {
            "date": "2027-01-23T21:00:00-05:00",
            "end": "2027-01-24T03:00:00-05:00",
            "_time": datetime(2027, 1, 23, 21, 0, tzinfo=EASTERN),
        }
        self.assertTrue(template._still_live_past_midnight(e_club, now))

        # 9 PM club with 12:15 AM end -> already ended
        e_ended = {
            "date": "2027-01-23T21:00:00-05:00",
            "end": "2027-01-24T00:15:00-05:00",
            "_time": datetime(2027, 1, 23, 21, 0, tzinfo=EASTERN),
        }
        self.assertFalse(template._still_live_past_midnight(e_ended, now))

        # Unknown / TBA time from yesterday -> never carried over
        e_tba = {"date": "2027-01-23T23:00:00-05:00", "_time": datetime(2027, 1, 23, 23, 0, tzinfo=EASTERN), "_time_unknown": True}
        self.assertFalse(template._still_live_past_midnight(e_tba, now))


class GroupByDateAndRenderTests(unittest.TestCase):
    def test_group_by_date_keeps_live_yesterday_events_after_midnight(self):
        fake_now = datetime(2027, 1, 24, 0, 30, tzinfo=EASTERN)

        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_now if tz is None else fake_now.astimezone(tz)

        feeds = [{
            "venue": "Test Club",
            "url": "https://example.com",
            "events": [
                {"name": "Late 11PM Set", "date": "2027-01-23T23:00:00-05:00", "category": "clubbing"},
                {"name": "All Night Rave", "date": "2027-01-23T21:00:00-05:00", "end": "2027-01-24T04:00:00-05:00", "category": "clubbing"},
                {"name": "Early 8PM Show", "date": "2027-01-23T20:00:00-05:00", "category": "music"},
                {"name": "Sunday Afternoon", "date": "2027-01-24T14:00:00-05:00", "category": "music"},
            ],
        }]
        with patch.object(template, "datetime", _FakeDT):
            dated, _tba, ongoing = template.group_by_date(feeds)

        by_date = dict(dated)
        yday_names = [e["name"] for e in by_date.get(fake_now.date() - timedelta(days=1), [])]
        self.assertIn("Late 11PM Set", yday_names)
        self.assertIn("All Night Rave", yday_names)
        self.assertNotIn("Early 8PM Show", yday_names)
        self.assertEqual(ongoing, [])   # over, so not "On view now" either

    def test_render_emits_end_epoch_for_overnight_event_and_skips_bogus(self):
        day = datetime.now(EASTERN).date() + timedelta(days=1)
        start_ok = datetime(day.year, day.month, day.day, 22, 0, tzinfo=EASTERN)
        end_ok = start_ok + timedelta(hours=5)
        start_bogus = datetime(day.year, day.month, day.day, 21, 0, tzinfo=EASTERN)
        feeds = [{
            "venue": "Test Club",
            "url": "https://example.com",
            "events": [
                {"name": "Overnight Club", "date": start_ok.isoformat(), "end": end_ok.isoformat(), "category": "clubbing"},
                {"name": "Bogus End Show", "date": start_bogus.isoformat(), "end": start_bogus.isoformat(), "category": "music"},
            ],
        }]
        html = template.render_page(feeds)
        m_ok = re.search(r'<li [^>]*data-end-epoch="(\d+)"[^>]*>.*?Overnight Club', html, re.S)
        self.assertIsNotNone(m_ok)
        self.assertEqual(int(m_ok.group(1)), int(end_ok.timestamp()))
        # Bogus end == start must NOT emit data-end-epoch
        m_bogus = re.search(r'<li ([^>]*)>[^<]*<div class="when">.*?Bogus End Show', html, re.S)
        self.assertIsNotNone(m_bogus)
        self.assertNotIn("data-end-epoch=", m_bogus.group(1))

    def test_client_js_carries_over_live_yesterday_events(self):
        src = inspect.getsource(template)
        self.assertIn("inTime = (date === todayISO || date === yesterdayISO);", src)
        self.assertIn("const stillLiveFromYesterday = isYesterday && m.epoch > 0 &&", src)
        self.assertIn("const isPast = (isPastDay && !stillLiveFromYesterday) || isPastTime;", src)


class ResidentAdvisorEndTimeTests(unittest.TestCase):
    def _scrape(self, end_time):
        payload = {
            "data": {
                "eventListings": {
                    "data": [{
                        "event": {
                            "id": "1",
                            "title": "Techno Night",
                            "startTime": "2027-01-23T22:00:00.000",
                            "endTime": end_time,
                            "cost": "25",
                            "contentUrl": "/events/1",
                            "venue": {"name": "Nowadays", "address": "56-06 Cooper Ave", "location": {}},
                        }
                    }]
                }
            }
        }
        empty = {"data": {"eventListings": {"data": []}}}
        resp1, resp2 = MagicMock(), MagicMock()
        resp1.json.return_value = payload
        resp2.json.return_value = empty
        with patch.object(scrapers._SESSION, "post", side_effect=[resp1, resp2]):
            evs = scrapers.scrape_resident_advisor("https://ra.co/events/us/newyorkcity", "ua")
        self.assertEqual(len(evs), 1)
        return evs

    def test_scrape_resident_advisor_stores_end_time(self):
        evs = self._scrape("2027-01-24T04:00:00.000")
        expected_end = datetime(2027, 1, 24, 4, 0, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
        self.assertEqual(evs[0].get("end"), expected_end)

    def test_sixteen_hour_party_keeps_its_end_without_repeating(self):
        evs = self._scrape("2027-01-24T14:00:00.000")
        self.assertNotIn("end", evs[0])
        self.assertEqual(evs[0]["ends_at"], datetime(2027, 1, 24, 14, 0, tzinfo=EASTERN).astimezone(timezone.utc).isoformat())

    def test_marathon_party_is_not_repeated_on_later_days(self):
        evs = self._scrape("2027-01-26T00:00:00.000")  # 50 hours
        self.assertNotIn("end", evs[0])
        self.assertNotIn("ends_at", evs[0])
        before = datetime(2027, 1, 23, 18, 0, tzinfo=EASTERN)

        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return before if tz is None else before.astimezone(tz)

        with patch.object(template, "datetime", _FakeDT):
            dated, _tba, _ongoing = template.group_by_date([{"venue": "Resident Advisor NYC", "url": "https://ra.co", "events": evs}])
        self.assertEqual([d.isoformat() for d, _ in dated], ["2027-01-23"])


if __name__ == "__main__":
    unittest.main()
