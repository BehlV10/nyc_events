"""What depends on the clock: the dance page between midnight and 5 AM, and dates without a year in late December.
Found Dec 26, 2026, when two tests failed just after midnight."""
import contextlib
import os
import re
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dance_hub  # noqa: E402
import scrapers  # noqa: E402
import seo  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402


@contextlib.contextmanager
def clock(when, *modules):
    class Same(type):
        def __instancecheck__(cls, x):
            return isinstance(x, datetime)

    class Fake(datetime, metaclass=Same):
        @classmethod
        def now(cls, tz=None):
            return when.astimezone(tz) if tz else when.replace(tzinfo=None)

    with contextlib.ExitStack() as stack:
        for m in modules:
            stack.enter_context(patch.object(m, "datetime", Fake))
        yield


class DancePageAfterMidnight(unittest.TestCase):
    def names(self, now):
        def ev(name, day, hour, end=None):
            t = datetime(2026, 12, day, hour, tzinfo=EASTERN)
            return {"name": name, "venue": f"Club {name.split()[0]}", "address": "599 Johnson Ave, Brooklyn, NY 11237", "date": t.isoformat(), "category": "clubbing",
                    "url": f"https://x.test/{name.replace(' ', '-')}", **({"end": (t + timedelta(hours=end)).isoformat()} if end else {})}
        feed = [{"venue": "Test feed", "url": "https://x.test/", "events": [
            ev("Amber Techno Night", 25, 22, end=6), ev("Bronze Techno Night", 25, 20, end=3), ev("Cobalt Techno Night", 25, 23), ev("Denim Techno Night", 26, 22)]}]
        with clock(now, template, seo, dance_hub):
            page = seo.render_hub_page("dance-parties", template.group_by_date(feed)[0])
        body = page[page.index('id="dp"'):].split("<script")[0]
        self.assertIn(f'data-today="{dance_hub.night_of(now).isoformat()}"', body)
        return re.findall(r"(Amber|Bronze|Cobalt|Denim) Techno Night</a>", body)

    def test_parties_stay_until_they_end(self):
        at = lambda day, h, m=0: datetime(2026, 12, day, h, m, tzinfo=EASTERN)  # noqa: E731
        self.assertEqual(self.names(at(25, 21)), ["Bronze", "Amber", "Cobalt", "Denim"])
        self.assertEqual(self.names(at(26, 0, 16)), ["Amber", "Cobalt", "Denim"])   # Bronze ended at 11 PM
        self.assertEqual(self.names(at(26, 1, 30)), ["Amber", "Cobalt", "Denim"])
        self.assertEqual(self.names(at(26, 3)), ["Amber", "Denim"])                 # no end time: three hours
        self.assertEqual(self.names(at(26, 12)), ["Denim"])


class JanuaryDatesInDecember(unittest.TestCase):
    NOW = datetime(2026, 12, 26, 0, 16, tzinfo=EASTERN)

    def scrape(self, fn, html, now=NOW):
        with clock(now, scrapers), patch.object(scrapers._SESSION, "get", return_value=MagicMock(status_code=200, text=html, json=lambda: {})):
            return [e["date"][:10] for e in fn("https://x.test/", "UA")]

    def test_queens_night_market(self):
        page = "<body>NEXT NIGHT MARKET: {} NEW YORK HALL OF SCIENCE</body>".format
        self.assertEqual(self.scrape(scrapers.scrape_queens_night_market, page("JAN 02")), ["2027-01-02"])
        self.assertEqual(self.scrape(scrapers.scrape_queens_night_market, page("DEC 27")), ["2026-12-27"])
        self.assertEqual(self.scrape(scrapers.scrape_queens_night_market, page("DEC 19")), [])   # last week's
        # Left up from the season's end: not next year's
        for now in (datetime(2026, 12, 20, tzinfo=EASTERN), datetime(2026, 12, 31, tzinfo=EASTERN), datetime(2027, 1, 10, tzinfo=EASTERN)):
            self.assertEqual(self.scrape(scrapers.scrape_queens_night_market, page("OCT 31"), now), [])
        self.assertEqual(self.scrape(scrapers.scrape_queens_night_market, page("APR 17"), datetime(2026, 12, 31, tzinfo=EASTERN)), ["2027-04-17"])

    def test_smalls_home_page(self):
        card = '<div>{}<a href="/events/34425-eliot-zigmund-quintet/">x</a></div>'.format
        with patch.object(scrapers, "_smalls_card", lambda a: (a.parent, "smalls")):
            self.assertEqual(self.scrape(scrapers.scrape_smalls_live, card("Jan 3 7:30 PM")), ["2027-01-03"])
            self.assertEqual(self.scrape(scrapers.scrape_smalls_live, card("Dec 28 7:30 PM")), ["2026-12-28"])


if __name__ == "__main__":
    unittest.main()
