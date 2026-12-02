"""Tests for Ticketmaster/AXS on-sale extraction and the Going On Sale Soon strip."""
import datetime as _dt
import unittest

import comedy_hub as ch
import scrapers


class OnSaleExtractionTests(unittest.TestCase):
    def test_tm_sales_info_extracts_future_onsale_and_presales(self):
        now = _dt.datetime(2026, 12, 2, 18, 0, tzinfo=_dt.timezone.utc)
        ev = {
            "sales": {
                "public": {"startDateTime": "2026-12-04T15:00:00Z", "startTBD": False},
                "presales": [
                    {"name": "Artist Presale", "startDateTime": "2026-12-03T15:00:00Z", "endDateTime": "2026-12-04T14:00:00Z"},
                ],
            }
        }
        info = scrapers._tm_sales_info(ev, now=now)
        self.assertEqual(info["onsale"], "2026-12-04T15:00:00Z")
        self.assertEqual(info["presale"], "2026-12-03T15:00:00Z")
        self.assertEqual(info["presale_count"], 1)

    def test_aeg_sales_info_extracts_axs_onsale_and_presale(self):
        now = _dt.datetime(2026, 12, 2, 18, 0, tzinfo=_dt.timezone.utc)
        ev = {
            "onsaleDateTimeUTC": "2026-12-04T15:00:00",
            "presaleDateTimeUTC": "2026-12-03T15:00:00",
            "presaleEndDateTimeUTC": "2026-12-04T14:00:00",
        }
        info = scrapers._aeg_sales_info(ev, now=now)
        self.assertEqual(info["onsale"], "2026-12-04T15:00:00Z")
        self.assertEqual(info["presale"], "2026-12-03T15:00:00Z")
        self.assertEqual(info["presale_count"], 1)

    def test_onsale_strip_renders_and_dedupes(self):
        now_u = _dt.datetime.now(_dt.timezone.utc)
        onsale_iso = (now_u + _dt.timedelta(days=2)).replace(hour=15, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        presale_iso = (now_u - _dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        prof = ch._profile("comedy")
        rows = [
            {
                "title": "John Mulaney",
                "venue": "Beacon Theatre",
                "date_short": "Sat, Apr 17",
                "url": "https://www.ticketmaster.com/event/1",
                "major": True,
                "onsale": onsale_iso,
                "presale": presale_iso,
                "presale_count": 4,
            },
            {
                "title": "John Mulaney",
                "venue": "Beacon Theatre",
                "date_short": "Sat, Apr 17",
                "url": "https://www.ticketmaster.com/event/2",
                "major": True,
                "onsale": onsale_iso,
                "presale": presale_iso,
                "presale_count": 4,
            },
        ]
        html = ch._build_onsale_strip(rows, prof, now_utc=now_u)
        self.assertIn("Going On Sale Soon (1)", html)
        self.assertIn("Presale live", html)
        self.assertIn("calendar.google.com/calendar/render", html)


if __name__ == "__main__":
    unittest.main()
