"""Looks of the sub pages: the holiday guide's dark mode, the calendar of days and its day pages, picks and prices."""
import os
import re
import sys
import unittest
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import event_pages  # noqa: E402
import event_prices  # noqa: E402
import hub_theme  # noqa: E402
import markets_hub  # noqa: E402
import picks  # noqa: E402
import seo  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://nycfunevents.com"
DAY = date(2026, 12, 31)


def ev(name, hour, minute=0, **kw):
    return {"name": name, "venue": "Bowery Ballroom", "category": "music", "url": "https://x.example/" + name,
            "_time": datetime(2026, 12, 31, hour, minute, tzinfo=EASTERN), **kw}


class Theme(unittest.TestCase):
    def test_every_markets_look_has_its_dark_colors(self):
        """/holiday/ had a style name of its own and no colors for it, so dark mode was dark on dark."""
        self.assertEqual(seo.HUBS["holiday"]["style"], "holiday")
        self.assertIn('[data-theme="dark"]', hub_theme.STYLE_CSS["holiday"])

    def test_empty_distance_pill_stays_hidden(self):
        with open(markets_hub.__file__, encoding="utf-8") as f:
            self.assertIn(".mk-dist-badge[hidden] { display: none; }", f.read())


class Prices(unittest.TestCase):
    def test_markup_becomes_a_price(self):
        """NYU's ticket table came through as HTML and was printed on the card."""
        rows = [{"events": [{"price": "<p><strong>$24*- NYU Students</strong></p><p>$109 - General</p>"},
                            {"price": "<p>See site</p>"}, {"price": "$20"}]}]
        event_prices.drop_non_prices(rows)
        got = [e["price"] for e in rows[0]["events"]]
        self.assertRegex(got[0], r"^\$24\D+109$")
        self.assertEqual(got[1:], [None, "$20"])


class ForeignPrices(unittest.TestCase):
    def test_only_other_currencies_are_dropped(self):
        prices = ["EUR 205.50", "€20", "£15 - £30", "20 EUR", "$25", "Free - $40", "CADillac night $5", "20"]
        rows = [{"events": [{"price": p} for p in prices]}]
        event_prices.drop_non_prices(rows)
        self.assertEqual([e["price"] for e in rows[0]["events"]], [None] * 4 + prices[4:])


class DayPages(unittest.TestCase):
    def test_listings_are_grouped_by_part_of_the_day(self):
        rows = [(ev("Night", 22), "night"), (ev("Brunch", 11), "brunch"), (ev("Someday", 0, _time_unknown=True), "someday"),
                (ev("Matinee", 14), "matinee"), (ev("Dinner", 17), "dinner")]
        html = event_pages.render_day_page(DAY, rows, SITE, DAY - timedelta(days=1), None)
        self.assertEqual(re.findall(r'<section class="part" id="([\w-]+)"', html),
                         ["morning", "afternoon", "evening", "late", "any-time"])
        self.assertEqual(re.findall(r'<a href="#([\w-]+)">', html), ["morning", "afternoon", "evening", "late", "any-time"])
        self.assertIn('href="../2026-12-30/"', html)
        self.assertNotIn('href="../2027-01-01/"', html)
        self.assertIn("Time TBA", html)

    def test_long_parts_fold_but_keep_every_link(self):
        rows = [(ev(f"Show {i}", 20), f"show-{i}") for i in range(40)]
        html = event_pages.render_day_page(DAY, rows, SITE)
        self.assertIn("<summary>Show 16 more</summary>", html)
        self.assertEqual(len(set(re.findall(r'href="\.\./(show-\d+)/"', html))), 40)

    def test_calendar_lines_days_up_with_their_weekday(self):
        days = {date(2026, 12, 31): [1] * 1083, date(2027, 1, 1): [1]}
        html = event_pages.render_day_directory(days, SITE)
        self.assertEqual(re.findall(r"<h2>(\w+ \d{4})</h2>", html), ["December 2026", "January 2027"])
        january = html.split("January 2027")[1].split("</ul>")[0]
        self.assertEqual(january.count("<li></li>"), 5)      # a Friday, in a week that starts on Sunday
        self.assertEqual(january.count('<li><span class="off">'), 30)
        self.assertIn('aria-label="Thursday, December 31, 1,083 events"', html)
        self.assertIn('aria-label="Friday, January 1, 1 event"', html)


class Picks(unittest.TestCase):
    def test_cards_have_a_picture_or_an_icon(self):
        html = picks.cards_html([ev("With", 20, image="https://img.example/a.jpg"), ev("Without", 21)])
        self.assertEqual(html.count('class="pic"'), 2)
        self.assertEqual(html.count("<img "), 1)


class SchedulePage(unittest.TestCase):
    def test_follows_the_device_theme_like_the_other_pages(self):
        with open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8") as f:
            self.assertIn("prefers-color-scheme: light", f.read())


if __name__ == "__main__":
    unittest.main()
