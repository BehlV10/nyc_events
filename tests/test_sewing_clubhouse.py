import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrapers  # noqa: E402


class SewingClubhouseTimes(unittest.TestCase):
    def test_the_start_borrows_the_ends_am_or_pm(self):
        day = datetime.now(scrapers.EASTERN) + timedelta(days=5)
        label = f"{day.strftime('%b')} {day.day}th"
        said = {"(LIC): 6:30-9:30pm": "18:30", "(Brooklyn): 10am-1pm": "10:00", "(LIC): 10-1pm": "10:00",
                "(LIC): Bootcamp: 10am-6pm (one spot left)": "10:00", "(Brooklyn): 2:30-5:30pm": "14:30", "(LIC)": None}
        items = [{"title": "Sew", "fullUrl": "/p/sew", "structuredContent": {"variants": [
            {"attributes": {"Date": f"{label} {t}"}} for t in said]}}]
        resp = mock.Mock(json=lambda: {"items": items})
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            got = scrapers.scrape_sewing_clubhouse("https://x.org/?format=json", "ua")
        times = [None if e.get("_time_unknown") else
                 datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).strftime("%H:%M") for e in got]
        self.assertEqual(times, list(said.values()))


if __name__ == "__main__":
    unittest.main()
