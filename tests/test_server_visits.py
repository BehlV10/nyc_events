import importlib.util
import os
import sys
import unittest

_spec = importlib.util.spec_from_file_location("server_visits", os.path.join(os.path.dirname(__file__), "..", "scripts", "server_visits.py"))
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)


def html(ip, browser, n=1, visits=1, device="mobile"):
    return {"count": n, "sum": {"visits": visits}, "dimensions": {"clientIP": ip, "userAgentBrowser": browser, "clientDeviceType": device}}


class ServerVisitsTest(unittest.TestCase):
    def test_counts_browsers_and_skips_crawlers(self):
        rows = [html("1", "MobileSafari", 3, 1), html("1", "MobileSafari", 1, 0),
                html("2", "Chrome", 2, 1, "desktop"),
                html("3", "GoogleBot", 5, 5), html("4", "Unknown", 9, 9), html("7", "ChromeHeadless", 4, 4, "desktop"),
                html("5", "Chrome", 200, 150, "desktop"),     # far too many pages for a person
                html("6", "ChromeMobile", 1, 1)]
        self.assertEqual(V.count_day(rows), {"server_visits": 3, "server_phone_visits": 2, "page_views": 7})

    def test_day_bounds_are_new_york_midnights(self):
        from datetime import date
        self.assertEqual(V.day_bounds(date(2026, 12, 21)), ("2026-12-21T05:00:00Z", "2026-12-22T05:00:00Z"))
        self.assertEqual(V.day_bounds(date(2026, 7, 4)), ("2026-07-04T04:00:00Z", "2026-07-05T04:00:00Z"))


if __name__ == "__main__":
    unittest.main()
