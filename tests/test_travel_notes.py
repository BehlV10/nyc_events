"""'Before you go' box: rain warnings and weekend subway work, read from the scrape's saved notes."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import seo  # noqa: E402
import travel_notes as T  # noqa: E402

E = T.EASTERN


def _alert(kind, header, start, end, routes):
    return {"alert": {"transit_realtime.mercury_alert": {"alert_type": kind},
                      "active_period": [{"start": int(start.timestamp()), "end": int(end.timestamp())}],
                      "informed_entity": [{"route_id": r} for r in routes],
                      "header_text": {"translation": [{"language": "en", "text": header}]}}}


class Window(unittest.TestCase):
    def test_weekend_window(self):
        for today, friday in ((date(2026, 12, 7), date(2026, 12, 11)), (date(2026, 12, 11), date(2026, 12, 11)),
                              (date(2026, 12, 12), date(2026, 12, 11)), (date(2026, 12, 13), date(2026, 12, 11))):
            start, end = T.weekend_window(today)
            self.assertEqual((start.date(), start.hour), (friday, 21))
            self.assertEqual((end.date(), end.hour), (date(2026, 12, 14), 5))


class Subway(unittest.TestCase):
    def test_keeps_major_weekend_work_only(self):
        sat = datetime(2026, 12, 12, 6, tzinfo=E)
        tue = datetime(2026, 12, 15, 22, tzinfo=E)
        feed = {"entity": [
            _alert("Planned - Suspended", "[C] is suspended - take [A][F]", sat, sat.replace(hour=23), ["C"]),
            _alert("Planned - Suspended", "[C] is suspended - take [A][F]", sat, sat.replace(hour=23), ["C"]),
            _alert("Planned - Stops Skipped", "[1] skips 50 St", sat, sat.replace(hour=23), ["1"]),
            _alert("Planned - Reroute", "[R] rerouted", tue, tue.replace(hour=23), ["R"]),
            _alert("Planned - Part Suspended", "No [5] between E 180 St and Bowling Green", sat, sat.replace(hour=20), ["5"]),
        ]}
        start, end = T.weekend_window(date(2026, 12, 9))
        got = T.subway_changes(feed, start, end)
        self.assertEqual([c["text"] for c in got], ["[C] is suspended - take [A][F]", "No [5] between E 180 St and Bowling Green"])


class Box(unittest.TestCase):
    NOTES = {"rain": {"2026-12-11": 10, "2026-12-12": 80, "2026-12-13": 60},
             "subway": {"weekend_of": "2026-12-11", "changes": [
                 {"routes": ["C"], "text": "[C] is suspended - take [A][F]", "type": "Planned - Suspended"}]}}

    def test_weekend_box(self):
        today = date(2026, 12, 9)
        out = T.box_html(self.NOTES, seo._weekend_dates(today), subway=True, today=today)
        self.assertIn("Saturday: 80% chance of rain", out)
        self.assertIn("Sunday: 60% chance of rain", out)
        self.assertNotIn("Friday", out)
        self.assertIn('<span class="byg-route">C</span> is suspended - take <span class="byg-route">A</span>', out)

    def test_evening_skips_today(self):
        notes = {"rain": {"2026-12-12": 90, "2026-12-13": 90}}
        sat = date(2026, 12, 12)
        days = seo._weekend_dates(sat)
        morning = T.box_html(notes, days, today=sat, now=datetime(2026, 12, 12, 9, tzinfo=E))
        evening = T.box_html(notes, days, today=sat, now=datetime(2026, 12, 12, 19, tzinfo=E))
        self.assertIn("Today: 90%", morning)
        self.assertNotIn("Today", evening)
        self.assertIn("Tomorrow: 90%", evening)

    def test_nothing_to_say(self):
        today = date(2026, 12, 9)
        self.assertEqual(T.box_html(None, {today}, today=today), "")
        dry = {"rain": {"2026-12-12": 20}, "subway": self.NOTES["subway"]}
        self.assertEqual(T.box_html(dry, seo._weekend_dates(today), subway=False, today=today), "")
        stale = {"rain": {}, "subway": {"weekend_of": "2026-12-04", "changes": self.NOTES["subway"]["changes"]}}
        self.assertEqual(T.box_html(stale, seo._weekend_dates(today), subway=True, today=today), "")

    def test_refresh_keeps_old_halves_when_a_fetch_fails(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notes.json")
            with open(path, "w") as f:
                json.dump(self.NOTES, f)
            broken = mock.Mock(get=mock.Mock(side_effect=OSError("offline")))
            notes = T.refresh(path=path, session=broken, now=datetime(2026, 12, 9, 9, tzinfo=E))
        self.assertEqual(notes["rain"], self.NOTES["rain"])
        self.assertEqual(notes["subway"], self.NOTES["subway"])

    def test_hub_pages_show_it(self):
        self.assertEqual(seo.TRAVEL_NOTE_HUBS, {"this-weekend", "free-this-weekend", "outdoors", "markets-festivals"})
        with mock.patch.object(T, "load", return_value=self.NOTES), \
                mock.patch.object(T, "box_html", return_value='<aside class="before-you-go">X</aside>') as box:
            page = seo.render_hub_page("this-weekend", [])
        self.assertIn('<aside class="before-you-go">X</aside>', page)
        self.assertTrue(box.call_args.kwargs["subway"])


if __name__ == "__main__":
    unittest.main()
