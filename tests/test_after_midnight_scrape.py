"""A full update that runs after midnight keeps last night's events that may still be going.

At 1 AM on Dec 28, 2026 one ran and every Dec 27 event was gone from the site: the sources' date filter kept only
"today" on, and the shared three-hour grace compared New York times with UTC ones as text."""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers as S  # noqa: E402
import template  # noqa: E402

EARLY = {"name": "Early Show", "date": "2027-01-23T20:00:00-05:00"}
LATE = {"name": "Late Set", "date": "2027-01-23T23:00:00-05:00"}
RAVE = {"name": "All Night Rave", "date": "2027-01-24T02:00:00Z", "end": "2027-01-24T09:00:00Z"}  # 9 PM to 4 AM
NO_TIME = {"name": "Some Time Saturday", "date": "2027-01-23T00:00:00-05:00"}
GUESSED = {"name": "Placeholder Time", "date": "2027-01-23T23:00:00-05:00", "time_unknown": True}
SUNDAY = {"name": "Sunday Concert", "date": "2027-01-24T20:00:00-05:00"}
SOURCE = {"name": "Test Club", "url": "https://example.com/cal"}


def _clock(module, hour, minute=0, day=24):
    now = datetime(2027, 1, day, hour, minute, tzinfo=S.EASTERN)

    class _FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)
    return patch.object(module, "datetime", _FakeDT)


def _names(events):
    return {e["name"] for e in events}


class AfterMidnightScrape(unittest.TestCase):
    ALL = [EARLY, LATE, RAVE, NO_TIME, GUESSED, SUNDAY]

    def test_the_date_filter_keeps_what_may_still_be_on(self):
        for hour, kept in ((1, {"Late Set", "All Night Rave", "Sunday Concert"}),
                           (3, {"All Night Rave", "Sunday Concert"}), (5, {"Sunday Concert"})):
            with self.subTest(hour=hour), _clock(S, hour):
                self.assertEqual(_names(e for e in self.ALL if S._is_within_horizon(e)), kept)

    def test_the_grace_compares_times_not_text(self):
        with _clock(S, 1):
            self.assertEqual(_names(S._dedupe_future([EARLY, LATE, RAVE, SUNDAY])),
                             {"Late Set", "All Night Rave", "Sunday Concert"})
        soon = {"name": "Matinee", "date": "2027-01-24T15:00:00-05:00"}
        over = {"name": "Brunch", "date": "2027-01-24T10:00:00-05:00"}
        with _clock(S, 14):  # the 2 PM update used to drop a show starting at 3
            self.assertEqual(_names(S._dedupe_future([soon, over])), {"Matinee"})

    def test_a_source_that_dropped_last_night_keeps_it_from_the_saved_copy(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(S, "CACHE_DIR", tmp), \
                patch.dict(S._last_known_good, clear=True):
            S._save_venue_cache("Test Club", [EARLY, LATE, RAVE], src=S._source_fingerprint(SOURCE))
            with patch.object(S, "_run_scraper", return_value=[dict(SUNDAY)]):
                with _clock(S, 1):
                    got = S._scrape_one(SOURCE, force=True)["events"]
                self.assertEqual(_names(got), {"Late Set", "All Night Rave", "Sunday Concert"})
                with _clock(S, 5):  # the regular morning update
                    got = S._scrape_one(SOURCE, force=True)["events"]
                self.assertEqual(_names(got), {"Sunday Concert"})

    def test_an_event_that_ended_last_night_is_not_on_view_now(self):
        run = {"name": "Ice Rink", "date": "2027-01-23T10:00:00-05:00", "ends": "2027-02-28"}
        events = [{**e, "venue": "Test Club", "category": "music", "url": f"https://example.com/{i}"}
                  for i, e in enumerate([EARLY, LATE, RAVE, SUNDAY, run])]
        with _clock(template, 3):
            days, _tba, on_view = template.group_by_date([{**SOURCE, "venue": "Test Club", "events": events}])
        self.assertEqual(_names(on_view), {"Ice Rink"})
        self.assertEqual({d.day: _names(evs) for d, evs in days}, {23: {"All Night Rave"}, 24: {"Sunday Concert"}})


if __name__ == "__main__":
    unittest.main()
