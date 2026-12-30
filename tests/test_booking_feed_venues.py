"""Ornithology Jazz Club / Cafe Ornithology (SpotHopper feed) and Café Carlyle (The Carlyle's
events JSON) come from their own calendars, and Hot House's copy folds into the venue's card."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _day(days=2):
    return (datetime.now(S.EASTERN) + timedelta(days=days)).date()


def _resp(data):
    return mock.Mock(status_code=200, text=json.dumps(data), json=mock.Mock(return_value=data),
                     raise_for_status=mock.Mock())


def _spot_event(d, start, name, **kw):
    ev = {"id": 1, "name": name, "text": "Erika Toda (g) Kevin Du (p)", "event_date": f"{d.isoformat()}T00:00:00.000+00:00",
          "start_time": start, "show_on_website": True, "is_template": False, "all_day": False}
    ev.update(kw)
    return ev


class SpotHopper(unittest.TestCase):
    def test_sets_with_local_start_times(self):
        d = _day()
        data = {"events": [
            _spot_event(d, "18:30", "&quot;Yakei&quot; Album Release Show"),
            _spot_event(d, "21:00", "Eden Ladin Quartet"),
            _spot_event(d, "21:00", "Eden Ladin Quartet"),            # duplicate
            _spot_event(d, "22:00", "Hidden", show_on_website=False),
            _spot_event(d, "", "No time"),
            _spot_event(_day(-3), "21:00", "Past show"),
        ]}
        with mock.patch.object(S._SESSION, "get", return_value=_resp(data)) as get:
            evs = S.scrape_spothopper_events("https://ornithologyjazzclub.com/events", S.UA_CHROME, spot_id=491073,
                                             venue="Ornithology Jazz Club", address="6 Suydam St, Brooklyn, NY 11221")
        self.assertIn("/api/spots/491073/events", get.call_args[0][0])
        self.assertEqual([e["name"] for e in evs], ['"Yakei" Album Release Show', "Eden Ladin Quartet"])
        first = datetime.fromisoformat(evs[0]["date"]).astimezone(S.EASTERN)
        self.assertEqual((first.date(), first.hour, first.minute), (d, 18, 30))
        self.assertEqual(evs[0]["venue"], "Ornithology Jazz Club")
        self.assertEqual(evs[0]["url"], "https://ornithologyjazzclub.com/events")
        self.assertIn("Kevin Du", evs[0]["description"])


def _carlyle(start, end, display, name="Isaac Mizrahi at Café Carlyle", location="Café Carlyle",
             time="Dinner Reservations begin at 6:30 pm, Performances begin at 8:45 pm", **kw):
    e = {"startDate": start.isoformat(), "endDate": end if isinstance(end, str) else end.isoformat(), "name": name,
         "location": location, "time": time, "occurrenceDisplayText": display, "hidden": False,
         "detailsCta": "/the-carlyle-new-york/experiences/calendar/isaac-mizrahi"}
    e.update(kw)
    return e


def _fmt(d):
    return f"{d.strftime('%B')} {d.day}"


class CafeCarlyle(unittest.TestCase):
    def test_one_card_per_listed_night(self):
        a = _day(1)
        gap = a + timedelta(days=2)
        b = a + timedelta(days=4)
        display = f"{_fmt(a)} - {(gap - timedelta(days=1)).day}, {a.year} and {_fmt(gap + timedelta(days=1))} - {b.day}, {b.year}"
        if gap.month != a.month or b.month != a.month:
            display = f"{_fmt(a)} - {_fmt(gap - timedelta(days=1))}, {(gap - timedelta(days=1)).year} and {_fmt(gap + timedelta(days=1))} - {_fmt(b)}, {b.year}"
        data = {"eventExperiences": [
            _carlyle(a, b, display),
            _carlyle(a, "9999-12-30", "Nightly", name="Live Music at Bemelmans Bar", location="Bemelmans Bar"),
            _carlyle(a, a, "Upon Reservation", name="Afternoon Tea", location="Dowling's at The Carlyle"),
            _carlyle(a, b, display, name="Hidden Run", hidden=True),
        ]}
        evs = S._parse_cafe_carlyle(data, "Café Carlyle", "35 E 76th St, New York, NY 10021")
        days = [datetime.fromisoformat(e["date"]).astimezone(S.EASTERN) for e in evs]
        self.assertEqual({e["name"] for e in evs}, {"Isaac Mizrahi"})
        self.assertNotIn(gap, [d.date() for d in days])
        self.assertEqual(len(evs), 4)
        self.assertTrue(all((d.hour, d.minute) == (20, 45) for d in days))
        self.assertEqual(evs[0]["url"], "https://www.rosewoodhotels.com/en/the-carlyle-new-york/experiences/calendar/isaac-mizrahi")

    def test_runs_across_new_year(self):
        def nights(text, first="2026-12-28", last="2027-01-02"):
            return [d.strftime("%m-%d") for d in S._carlyle_nights({"startDate": first, "endDate": last, "occurrenceDisplayText": text})]
        self.assertEqual(nights("December 28 - 29, 2026 and December 31 - January 1, 2027"), ["12-28", "12-29", "12-31", "01-01"])
        self.assertEqual(nights("December 31 - January 2"), ["12-31", "01-01", "01-02"])
        self.assertEqual(nights("December 28 and January 2"), ["12-28", "01-02"])

    def test_single_night_and_fallback_to_date_range(self):
        a = _day(3)
        one = _carlyle(a, a, f"Sunday, {_fmt(a)}", name="Earl Rose & Friends", time="Doors 4:00 PM | Performance 5:45 PM")
        run = _carlyle(a, a + timedelta(days=2), "Three nights only", name="Lena Hall at Café Carlyle")
        evs = S._parse_cafe_carlyle({"eventExperiences": [one, run]}, "Café Carlyle", None)
        earl = [datetime.fromisoformat(e["date"]).astimezone(S.EASTERN) for e in evs if e["name"] == "Earl Rose & Friends"]
        self.assertEqual([(d.date(), d.hour, d.minute) for d in earl], [(a, 17, 45)])
        self.assertEqual(sum(e["name"] == "Lena Hall" for e in evs), 3)


class Registered(unittest.TestCase):
    def test_sources_registered(self):
        by_name = {v["name"]: v for v in S.VENUES}
        for name, fn in [("Ornithology Jazz Club (own calendar)", S.scrape_spothopper_events),
                         ("Cafe Ornithology (own calendar)", S.scrape_spothopper_events),
                         ("Café Carlyle (own calendar)", S.scrape_cafe_carlyle)]:
            self.assertIs(by_name[name]["scraper"], fn, name)


class GuideCopyFolds(unittest.TestCase):
    def test_hot_house_copy_gives_way_to_the_club(self):
        d = _day()
        iso = datetime(d.year, d.month, d.day, 21, 0, tzinfo=S.EASTERN).astimezone(timezone.utc).isoformat()
        venues = [
            {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar", "events": [
                {"name": "Eden Ladin 4tet", "venue": "Ornithology Jazz Club", "date": iso, "category": "music",
                 "url": "https://www.hothousejazz.com/event_detail/9"}]},
            {"venue": "Ornithology Jazz Club (own calendar)", "url": "https://ornithologyjazzclub.com/events", "events": [
                {"name": "Eden Ladin Quartet", "venue": "Ornithology Jazz Club", "date": iso, "category": "music",
                 "url": "https://ornithologyjazzclub.com/events"}]},
        ]
        cards = [e for _d, evs in T.group_by_date(venues)[0] for e in evs]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["url"], "https://ornithologyjazzclub.com/events")


if __name__ == "__main__":
    unittest.main()
