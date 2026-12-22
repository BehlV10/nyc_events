"""scripts/click_report.py: the click totals as a readable summary."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import click_report  # noqa: E402


class ClickReportTest(unittest.TestCase):
    def test_summary(self):
        text = click_report.markdown({
            "since": "2026-12-20",
            "daily": [{"day": "2026-12-21", "site": "nyc", "kind": "open", "n": 1200}, {"day": "2026-12-21", "site": "nyc", "kind": "link", "n": 30},
                      {"day": "2026-12-22", "site": "nyc", "kind": "link", "n": 4}],
            "top": [{"site": "nyc", "kind": "link", "name": "jazz-smalls-abc123", "n": 9}]})
        self.assertIn("| 2026-12-22 | 0 | 4 |\n| 2026-12-21 | 1,200 | 30 |", text)
        self.assertIn("1. `jazz-smalls-abc123`: 9", text)
        self.assertIn("### Wicked Boston Events\n\nNo clicks counted yet.", text)


if __name__ == "__main__":
    unittest.main()
