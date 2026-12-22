import importlib.util
import os
import sys
import unittest

_spec = importlib.util.spec_from_file_location("server_visits", os.path.join(os.path.dirname(__file__), "..", "scripts", "server_visits.py"))
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)


def html(ip, browser, n=1, device="mobile", path="/"):
    return {"count": n, "dimensions": {"clientIP": ip, "userAgentBrowser": browser, "clientDeviceType": device, "clientRequestPath": path}}


def asset(ip, kind="svg"):
    return {"count": 1, "dimensions": {"clientIP": ip, "edgeResponseContentTypeName": kind}}


class ServerVisitsTest(unittest.TestCase):
    def test_counts_browsers_that_load_assets_and_skips_bots(self):
        rows = [html("1", "MobileSafari", 3, path="/"), html("1", "MobileSafari", 1, path="/music/"),
                html("2", "Chrome", 2, "desktop"),            # HTML only: a disguised crawler
                html("3", "GoogleBot", 5), html("4", "Unknown", 9),
                html("5", "Chrome", 200, "desktop"),          # far too many pages for a person
                html("6", "ChromeMobile", 1, path="/music/")]
        assets = [asset("1"), asset("3"), asset("4"), asset("5", "js"), asset("6", "webmanifest"), asset("2", "xml")]
        out = V.count_day(rows, assets)
        self.assertEqual(out["visitors"], 2)
        self.assertEqual(out["page_views"], 5)
        self.assertEqual(out["devices"], {"mobile": 2})
        self.assertEqual(out["top_pages"], {"/": 3, "/music/": 2})

    def test_day_bounds_are_new_york_midnights(self):
        from datetime import date
        self.assertEqual(V.day_bounds(date(2026, 12, 21)), ("2026-12-21T05:00:00Z", "2026-12-22T05:00:00Z"))
        self.assertEqual(V.day_bounds(date(2026, 7, 4)), ("2026-07-04T04:00:00Z", "2026-07-05T04:00:00Z"))


if __name__ == "__main__":
    unittest.main()
