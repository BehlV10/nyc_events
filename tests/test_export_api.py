import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

_spec = importlib.util.spec_from_file_location("export_api", os.path.join(os.path.dirname(__file__), "..", "export_api.py"))
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)
ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=ET)


def ev(name, date, venue="Caveat", price=None, **kw):
    return {"name": name, "date": date, "venue": venue, "url": f"https://x/{name}", "price": price, "category": "comedy",
            "_source_venue": "Caveat (own calendar)", **kw}


class ExportApiTest(unittest.TestCase):
    def test_description_is_one_short_plain_line(self):
        at = "2026-11-28T23:00:00+00:00"
        long = "Jazz &amp; <b>blues</b>\n with " + "friends " * 60
        events = [ev("A", at, description=long), ev("B", at), ev("C", at, description="\\*GET TICKETS AT - (https://x.org/e/1?a=b) Chess night"),
                  ev("D", at, description="<p> </p>")]
        _index, days = A.build_api(events, "nyc", "https://x", now=NOW)
        a, b, c, d = days["2026-11-28"]["events"]
        self.assertTrue(a["description"].startswith("Jazz & blues with friends"))
        self.assertTrue(a["description"].endswith("friends…"))   # cut at a word
        self.assertLessEqual(len(a["description"]), 240)
        self.assertNotIn("description", b)
        self.assertEqual(c["description"], "GET TICKETS AT - Chess night")
        self.assertNotIn("description", d)

    def test_days_window_dedupe_and_fields(self):
        events = [
            ev("Show A", "2026-11-28T23:00:00+00:00", price="Free"),
            ev("Show A", "2026-11-28T23:00:00+00:00", price="Free"),  # same title/time/venue: once
            ev("Show B", "2026-11-29T02:30:00+00:00", price="$15", sold_out=True),
            ev("Too far", "2027-01-30T23:00:00+00:00"),
            ev("Long gone", "2026-11-27T23:00:00+00:00"),
            ev("Film", "2026-11-29T23:00:00+00:00", film_only=True),
            {"name": "No link", "date": "2026-11-29T23:00:00+00:00"},
        ]
        geo = lambda e: {"lat": 40.72043219, "lng": -73.98412, "neighborhood": "Lower East Side"}
        index, days = A.build_api(events, "nyc", "https://nycfunevents.com/", area_fn=lambda e, g: "manhattan", geo_fn=geo, now=NOW)
        self.assertEqual(sorted(days), ["2026-11-28"])  # Show B is 9:30 PM on the 28th Eastern
        recs = days["2026-11-28"]["events"]
        self.assertEqual([r["title"] for r in recs], ["Show A", "Show B"])
        a, b = recs
        self.assertTrue(a["free"])
        self.assertEqual(a["start"], "2026-11-28T18:00:00-05:00")
        self.assertEqual((a["lat"], a["lng"], a["area"], a["neighborhood"]), (40.72043, -73.98412, "manhattan", "Lower East Side"))
        self.assertTrue(b["sold_out"])
        self.assertNotIn("sold_out", a)
        self.assertEqual(len(a["id"]), 12)
        self.assertEqual(index["days"], [{"date": "2026-11-28", "count": 2, "url": "https://nycfunevents.com/api/v1/days/2026-11-28.json"}])
        self.assertEqual(index["areas"], {"manhattan": 2})
        self.assertEqual((index["first_day"], index["last_day"]), ("2026-11-28", "2026-12-18"))

    def test_dance_parties_are_marked_with_the_pages_rules(self):
        at = datetime(2026, 11, 28, 23, 0, tzinfo=ET)
        party = lambda name, venue, cat="clubbing", **k: ev(name, at.isoformat(), venue, "$20", _time=at, **{**k, "category": cat})  # noqa: E731
        events = [party("Hard Techno All Night", "Signal"), party("Hard Techno All Night Tickets", "Signal", "music"),
                  party("Reggaeton Boat Party", "Pier 36", "cruises"), party("Slate Fridays", "Slate"),
                  party("Stand-up Comedy Night", "Caveat", "comedy")]
        before = [(e["name"], e["price"]) for e in events]
        index, days = A.build_api(events, "nyc", "https://x", now=NOW)
        marked = {r["title"]: r["dance"] for r in days["2026-11-28"]["events"] if "dance" in r}
        self.assertEqual(len(marked), 3, marked)   # the techno night is listed twice and counts once; comedy is out
        self.assertEqual(marked["Reggaeton Boat Party"], ["latin"])
        self.assertEqual(marked["Slate Fridays"], [])
        self.assertEqual(index["dance_parties"]["count"], 3)
        self.assertEqual(index["dance_parties"]["genres"], {"techno": 1, "latin": 1})
        self.assertEqual([(e["name"], e["price"]) for e in events], before)   # the site's own events are left alone
        self.assertNotIn("dance_parties", A.build_api(events, "sf", "https://x", now=NOW)[0])

    def test_helper_failures_do_not_drop_events(self):
        def boom(*a):
            raise RuntimeError("geocoder down")
        _, days = A.build_api([ev("Show", "2026-11-29T00:00:00+00:00")], "nyc", "https://x", area_fn=boom, geo_fn=boom, now=NOW)
        rec = days["2026-11-28"]["events"][0]
        self.assertNotIn("area", rec)
        self.assertNotIn("lat", rec)

    def test_write_api_replaces_old_day_files(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "api", "v1", "days")
            os.makedirs(stale)
            open(os.path.join(stale, "2020-01-01.json"), "w").close()
            out = A.write_api(d, [ev("Show", "2026-11-29T00:00:00+00:00")], "nyc", "https://x", now=NOW)
            self.assertEqual(sorted(os.listdir(stale)), ["2026-11-28.json"])
            with open(os.path.join(d, "api", "v1", "index.json")) as f:
                self.assertEqual(json.load(f)["city"], "nyc")
            self.assertEqual(len(out), 2)

    def test_sf_days_and_times_are_pacific(self):
        pt = ZoneInfo("America/Los_Angeles")
        now = datetime(2026, 11, 28, 12, 0, tzinfo=pt)
        # 10 PM Saturday in San Francisco is already Sunday in New York (and UTC)
        events = [ev("Late Set", "2026-11-29T06:00:00+00:00", venue="The Chapel"),
                  ev("Naive local time", "2026-11-28T20:00:00", venue="Bottom of the Hill")]
        index, days = A.build_api(events, "sf", "https://nycfunevents.com/sanfrancisco", area_fn=lambda e, g: "sf", now=now, tz=pt)
        self.assertEqual(sorted(days), ["2026-11-28"])
        recs = {r["title"]: r for r in days["2026-11-28"]["events"]}
        self.assertEqual(recs["Late Set"]["start"], "2026-11-28T22:00:00-08:00")
        self.assertEqual(recs["Naive local time"]["start"], "2026-11-28T20:00:00-08:00")   # read as Pacific
        self.assertNotIn("neighborhoods", recs["Late Set"])   # NYC neighbourhood pages don't apply
        self.assertEqual((index["city"], index["timezone"]), ("sf", "America/Los_Angeles"))
        self.assertEqual(index["days"][0]["url"], "https://nycfunevents.com/sanfrancisco/api/v1/days/2026-11-28.json")


class PublishKvTest(unittest.TestCase):
    def test_sf_city_and_default_dir(self):
        spec = importlib.util.spec_from_file_location("publish_api_kv", os.path.join(os.path.dirname(__file__), "..", "scripts", "publish_api_kv.py"))
        P = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(P)
        self.assertEqual(P.default_api_dir("sf"), os.path.join("sanfrancisco", "api", "v1"))
        self.assertEqual(P.default_api_dir("nyc"), os.path.join("api", "v1"))
        with tempfile.TemporaryDirectory() as d:
            A.write_api(d, [ev("Show", "2026-11-29T04:00:00+00:00")], "sf", "https://x/sanfrancisco",
                        now=datetime(2026, 11, 28, 12, 0, tzinfo=ZoneInfo("America/Los_Angeles")), tz=ZoneInfo("America/Los_Angeles"))
            keys = [p["key"] for p in P.kv_pairs(os.path.join(d, "api", "v1"), "sf")]
            self.assertEqual(keys, ["sf:index", "sf:day:2026-11-28"])
            with self.assertRaises(SystemExit):
                P.kv_pairs(os.path.join(d, "api", "v1"), "nyc")   # index says sf

    def test_token_without_kv_permission_says_how_to_fix(self):
        spec = importlib.util.spec_from_file_location("publish_api_kv", os.path.join(os.path.dirname(__file__), "..", "scripts", "publish_api_kv.py"))
        P = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(P)

        class Resp:
            status_code, headers = 403, {"content-type": "application/json"}
            text = ""
            def json(self): return {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]}

        class Session:
            def put(self, *a, **k): return Resp()

        with self.assertRaises(PermissionError) as e:
            P.publish([{"key": "k", "value": "v"}], "t", session=Session())
        self.assertIn("Workers KV Storage > Edit", str(e.exception))


class SfGeoTest(unittest.TestCase):
    def test_own_pin_kept_inside_bay_area_only(self):
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        import server
        from cities import SF_CONFIG
        g = server._sf_geo({"lat": "37.7605", "lng": "-122.4212", "neighborhood": "Mission"}, SF_CONFIG)
        self.assertEqual(g, {"neighborhood": "Mission", "lat": 37.7605, "lng": -122.4212})
        self.assertIsNone(server._sf_geo({"lat": 40.72, "lng": -73.98}, SF_CONFIG))   # a NYC pin
        self.assertEqual(server._sf_geo({"address": "1 Main St, Oakland, CA"}, SF_CONFIG), {"address": "1 Main St, Oakland, CA"})


    def test_venue_slug_only_for_nyc_venue_pages(self):
        e = ev("Show", "2026-11-28T23:00:00+00:00", _venue_slug="caveat")
        self.assertEqual(A.event_record(e, "nyc")["venue_slug"], "caveat")
        self.assertNotIn("venue_slug", A.event_record(e, "sf"))
        self.assertNotIn("venue_slug", A.event_record(ev("Show", "2026-11-28T23:00:00+00:00"), "nyc"))

    def test_page_slug_for_site_event_pages(self):
        e = ev("Show", "2026-11-28T23:00:00+00:00", _page_slug="show-caveat")
        self.assertEqual(A.event_record(e, "nyc")["page_slug"], "show-caveat")
        self.assertNotIn("page_slug", A.event_record(e, "sf"))   # the SF section has no /e/ pages
        self.assertNotIn("page_slug", A.event_record(ev("Show", "2026-11-28T23:00:00+00:00"), "nyc"))


if __name__ == "__main__":
    unittest.main()
