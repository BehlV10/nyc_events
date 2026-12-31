"""Tests for 54 Below calendar parser, Harbor NYC parser, and zero-event drop alerts."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import calendar_readers  # noqa: E402
import source_health  # noqa: E402


class Test54BelowParser(unittest.TestCase):
    def test_parses_days_skips_adj_month_and_livestreams(self):
        html = """
        <div class="date day Thu has_perfs adj-month">
          <span class="day__month">Dec</span><span class="day__number">31</span>
          <ul class="events"><li class="event-image">
            <a href="https://54below.org/events/old-show/">Old Show</a> 7:00pm BUY
          </li></ul>
        </div>
        <div class="date day Sat has_perfs day--has-events">
          <span class="day__month">Jan</span><span class="day__number">2</span>
          <ul class="events">
            <li class="event-image event-1">
              <a href="#"></a>
              <a href="https://54below.org/events/the-scarlet-pimpernel-in-concert-2/">The Scarlet Pimpernel in Concert</a>
              <a href="https://54below.my.salesforce-sites.com/ticket/#/1">7:00pm BUY</a>
            </li>
            <li class="event-image event-2 live">
              <a href="https://54below.org/events/livestream-scarlet/">LIVESTREAM | Scarlet</a> 7:00pm BUY
            </li>
            <li class="event-image event-3">
              <a href="https://54below.org/events/jekyll-hyde-in-concert/">Jekyll &amp; Hyde: In Concert!</a>
              <a href="https://54below.my.salesforce-sites.com/ticket/#/2">9:30pm BUY</a>
            </li>
          </ul>
        </div>
        """
        events = calendar_readers.parse_54_below(html, "https://54below.org/calendar/?month=January+2027")
        self.assertEqual([(e["name"], e["date"], e["venue"]) for e in events], [
            ("The Scarlet Pimpernel in Concert", "2027-01-03T00:00:00+00:00", "Feinstein's/54 Below"),
            ("Jekyll & Hyde: In Concert!", "2027-01-03T02:30:00+00:00", "Feinstein's/54 Below"),
        ])

    def test_raises_when_layout_changes(self):
        with self.assertRaises(RuntimeError):
            calendar_readers.parse_54_below("<html><body>No calendar</body></html>", "https://54below.org/calendar/")


class TestHarborNycParser(unittest.TestCase):
    def test_parses_events_and_disambiguates_rooms(self):
        html = """
        <script>
        (function(){
          var EVENTS = [
            {id:'EVE-ZJO6CX', pin:1, t:'New Year\\u2019s Eve 2027', room:'harbor', start:'2026-12-31T20:00:00-05:00', f:'a.jpg', tk:'matanlevi', n:'5-hour open bar', p:'Open bar <b>$148.38</b><br>After 1 AM from <b>$43.64</b>'},
            {id:'EVE-1555MX', pin:1, t:'New Year\\u2019s Eve 2027', room:'stafford', start:'2026-12-31T20:00:00-05:00', f:'b.jpg', tk:'matanlevi', p:'<b>$32.00</b>'},
            {id:'EVE-WY57I8', t:'Good Life New Year Edition', room:'harbor', start:'2027-01-02T23:00:00-05:00', f:'c.jpg'}
          ];
        })();
        </script>
        """
        events = calendar_readers.parse_harbor_nyc(html, "https://www.harbornewyorkcity.com/events")
        self.assertEqual(len(events), 3)
        self.assertEqual((events[0]["name"], events[0]["venue"], events[0]["price"], events[0]["url"]),
                         ("New Year’s Eve 2027", "Harbor NYC Rooftop", "From $43.64", "https://spkeasy.com/event/EVE-ZJO6CX?t=matanlevi"))
        self.assertEqual((events[1]["name"], events[1]["venue"], events[1]["price"]),
                         ("New Year’s Eve 2027 (The Stafford Room)", "The Stafford Room", "$32"))
        self.assertEqual((events[2]["name"], events[2]["venue"], events[2]["price"], events[2]["url"]),
                         ("Good Life New Year Edition", "Harbor NYC Rooftop", None, "https://speakeasygo.com/event/EVE-WY57I8"))

    def test_raises_when_events_array_missing(self):
        with self.assertRaises(RuntimeError):
            calendar_readers.parse_harbor_nyc("<html><body>Changed</body></html>", "https://www.harbornewyorkcity.com/events")


class TestZeroDropAlert(unittest.TestCase):
    def test_triggers_once_when_steady_source_drops_to_zero_and_writes_alert(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)

        def run(day, n, **extra):
            now = start + timedelta(days=day)
            events = [{"date": (now + timedelta(days=1)).isoformat()}] * n
            rows = source_health.source_status([{"venue": "Club X", "url": "https://clubx.example/", "events": events, **extra}], now=now)
            return source_health.track_history(rows, hpath, now=now)

        with tempfile.TemporaryDirectory() as d:
            hpath = os.path.join(d, "h.json")
            self.assertEqual(run(0, 5), [])
            self.assertEqual(run(1, 6), [])
            # Drops to 0 cleanly -> immediate alert
            fresh = run(2, 0)
            self.assertEqual([(r["source"], r.get("dropped_to_zero")) for r in fresh], [("Club X", 6)])
            # Doesn't repeat on next crawl while still 0
            self.assertEqual(run(3, 0), [])
            # Recovers -> clears flag, then drops via error -> alerts again
            self.assertEqual(run(4, 4), [])
            self.assertEqual(run(5, 4), [])
            fresh_err = run(6, 0, error="403 Forbidden")
            self.assertEqual([(r["source"], r.get("dropped_to_zero"), r.get("error")) for r in fresh_err],
                             [("Club X", 4, "403 Forbidden")])

    def test_write_report_includes_dropped_to_zero_table(self):
        with tempfile.TemporaryDirectory() as d:
            kw = {k: os.path.join(d, k) for k in ("path", "history_path", "alerts_path", "problems_path")}
            with open(kw["history_path"], "w") as f:
                json.dump({"Club X": {"counts": [5, 6], "flagged": False, "last_events": "2026-12-30", "most_events": 6}}, f)
            with mock.patch("builtins.print"), mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
                source_health.write_report([{"venue": "Club X", "url": "https://clubx.example/", "events": []}], **kw)
            with open(kw["alerts_path"]) as f:
                text = f.read()
        self.assertIn("dropped to 0", text)
        self.assertIn("| [Club X](https://clubx.example/) | 6 | empty |", text)


class TestJerseyCityAndTinyCupboard(unittest.TestCase):
    def test_jersey_city_subarea_and_pins(self):
        import nyc_geo
        import template
        import venues_geo
        self.assertEqual(nyc_geo.outside_area("White Eagle Hall, Jersey City, NJ 07302"), "jersey_city")
        self.assertEqual(nyc_geo.outside_area("", 40.72410, -74.05105), "jersey_city")
        self.assertEqual(nyc_geo.outside_area("", 40.744, -74.032), "nj")  # Hoboken stays nj
        self.assertEqual(template.resolve_subarea("other", {"venue": "White Eagle Hall"}, None), ("Jersey City", "jersey_city"))
        self.assertIn("white eagle hall", venues_geo.VENUE_COORDINATES)
        self.assertIn("art house productions", venues_geo.VENUE_COORDINATES)

    def test_art_house_jc_parser(self):
        payload = json.dumps({"products": [{
            "title": "Snow Ball Gala | January 30, 2027",
            "handle": "snow-ball-gala",
            "body_html": "<p>Join us at 7:00 PM in Jersey City.</p>",
            "variants": [{"price": "75.00"}, {"price": "125.00"}],
            "images": [{"src": "https://cdn.example/gala.jpg"}],
        }]})
        events = calendar_readers.parse_art_house_jc(payload, "https://www.arthouseproductions.org/collections/upcomingevents/products.json")
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["name"], events[0]["venue"], events[0]["price"]),
                         ("Snow Ball Gala", "Art House Productions", "From $75"))

    def test_tiny_cupboard_multi_param_day_fn(self):
        import tiny_cupboard
        bundle = (
            'var mb={"2027-01-01":[{title:"Party",time:"8pm"}]},'
            'Ku=(e,t)=>{var O;if(!e)return[];const[r,s,a]=e.split("-").map(Number);'
            'const i=new Date(r,s-1,a,12);switch(i.getDay()){default:return mb[e]||[]}}'
            'Weekly Schedule | The Tiny Cupboard'
        )
        src, one_offs, day_fn, takes_text = tiny_cupboard.schedule_source(bundle)
        self.assertEqual((one_offs, day_fn, takes_text), ("mb", "Ku", True))

    def test_jclibrary_libcal_parser(self):
        payload = json.dumps({"results": [
            {"title": "CLOSED", "startdt": "2026-12-31 00:00:00", "all_day": True, "online_event": False},
            {"title": "Online Workshop", "startdt": "2027-01-04 14:00:00", "all_day": False, "online_event": True},
            {"title": "Story Time", "startdt": "2027-01-04 11:30:00", "all_day": False, "online_event": False,
             "location": "Miller Branch", "url": "https://jclibrary.libcal.com/event/123", "shortdesc": "<p>Books and songs.</p>"},
        ]})
        evs = calendar_readers.parse_jclibrary_libcal(payload, "https://jclibrary.libcal.com/")
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["name"], evs[0]["venue"], evs[0]["price"], evs[0]["date"]),
                         ("Story Time", "Miller Branch", "Free", "2027-01-04T16:30:00+00:00"))

    def test_tickettailor_select_date_parser(self):
        page = r"""
            var thisDate = { available: true, sold_out: false, low_availability: false };
            thisDate.availability_note = $("#occurrence_2027\x2D01\x2D02 .time_portion").text();
            var times = [];
            var time = {
                id: "7080023",
                url: "\x2Fcheckout\x2Fview\x2Devent\x2Fid\x2F7080023\x2Fchk\x2F8da1\x2F",
                date_string: "\x20\x3Cvar\x3E6\x3A30\x20PM\x3C\x2Fvar\x3E\x20\x2D\x20\x3Cvar\x3E8\x3A10\x20PM\x3C\x2Fvar\x3E\x20EST",
            }
            times.push(time);
            var time = {
                id: "7080024",
                url: "\x2Fcheckout\x2Fview\x2Devent\x2Fid\x2F7080024\x2Fchk\x2F12be\x2F",
                date_string: "\x20\x3Cvar\x3E9\x3A00\x20PM\x3C\x2Fvar\x3E\x20\x2D\x20\x3Cvar\x3E10\x3A40\x20PM\x3C\x2Fvar\x3E\x20EST",
            }
            times.push(time);
            thisDate.times = times;
            var thisDate = { available: false, sold_out: true, low_availability: false };
            thisDate.availability_note = $("#occurrence_2027\x2D01\x2D03 .time_portion").text();
            var times = [];
            var time = { url: "\x2Fcheckout\x2Fview\x2Devent\x2Fid\x2F999\x2F", date_string: "8:00 PM EST" }
            thisDate.times = times;
        """
        evs = calendar_readers.parse_tickettailor_select_date(
            page,
            "https://www.tickettailor.com/events/thelaughtourcomedyclub/1037240/select-date",
            title="Live Stand-Up Comedy at The Laugh Tour",
            venue="The Laugh Tour Comedy Club at Dorrian's",
            address="555 Washington Blvd, Jersey City, NJ 07310",
        )
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["date"], "2027-01-02T23:30:00+00:00")
        self.assertEqual(evs[0]["url"], "https://www.tickettailor.com/checkout/view-event/id/7080023/chk/8da1/")
        self.assertEqual(evs[1]["date"], "2027-01-03T02:00:00+00:00")

    def test_smithmade_events_parser(self):
        html = """
        <section class="events-listing">
          <div>January 2027</div>
          <div class="results">
            <div class="border-b">
              <div class="grid"><div class="date"><p>Friday</p><p class="type--h2">1</p></div>
              <div class="event-listing-block">
                <h2>New Year's Eve with Guilty Pleasure</h2>
                <div class="event-meta">Porta Jersey City (Main Floor) 9:00 to 2:00 AM</div>
              </div></div>
            </div>
          </div>
        </section>
        """
        evs = calendar_readers.parse_smithmade_events(html, "https://www.smithmade.org/events/location/porta-jersey-city")
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["name"], evs[0]["venue"], evs[0]["date"]),
                         ("New Year's Eve with Guilty Pleasure", "Porta Jersey City", "2027-01-02T02:00:00+00:00"))


if __name__ == "__main__":
    unittest.main()

