import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

_spec = importlib.util.spec_from_file_location("connector_usage", os.path.join(os.path.dirname(__file__), "..", "scripts", "connector_usage.py"))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)

KEYS = [
    {"name": "usage:2099-01-02:aaaa", "metadata": {"tools": {"search_events": 3, "get_event": 1}, "cities": {"nyc": 3, "sf": 1}, "errors": 1}},
    {"name": "usage:2099-01-02:bbbb", "metadata": {"tools": {"search_events": 2}, "cities": {"boston": 2}, "errors": 0}},
    {"name": "usage:2099-01-03:aaaa", "metadata": {"tools": {"events_near": 4}, "cities": {"nyc": 4}}},
    {"name": "usage:2098-12-01:old", "metadata": {"tools": {"search_events": 9}}},
    {"name": "nyc:index"},
    {"name": "usage:2099-01-03:broken", "metadata": None},
]


class ConnectorUsageTest(unittest.TestCase):
    def test_totals_add_isolates_per_day(self):
        days = U.totals(KEYS, since="2099-01-01")
        self.assertEqual(list(days), ["2099-01-02", "2099-01-03"])
        d = days["2099-01-02"]
        self.assertEqual(d["tools"], {"search_events": 5, "get_event": 1})
        self.assertEqual(d["cities"], {"nyc": 3, "sf": 1, "boston": 2})
        self.assertEqual((d["calls"], d["errors"]), (6, 1))
        self.assertEqual(days["2099-01-03"]["calls"], 4)

    def test_table_has_a_total_row(self):
        out = U.table(U.totals(KEYS, since="2099-01-01")).splitlines()
        self.assertTrue(out[0].startswith("day"))
        self.assertIn("search", out[0])
        self.assertEqual(out[-1].split()[:2], ["total", "10"])

    def test_main_reads_a_saved_listing(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(KEYS, f)
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                U.main(["--file", f.name, "--days", "100000", "--json"])
            self.assertIn("2098-12-01", json.loads(buf.getvalue()))
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
