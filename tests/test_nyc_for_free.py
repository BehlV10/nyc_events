"""NYC for FREE cards: the address and hours come from their own pieces of the card, not from the blurb."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402

DAY = datetime.now(scrapers.EASTERN) + timedelta(days=5)
DATE = f"{DAY.strftime('%B')} {DAY.day}, {DAY.year}"


def _card(slug, title, blurb, place, *hours):
    pieces = "".join(f"<div>{p}</div>" for p in (blurb, place, DATE, DATE, *hours))
    return f'<div class="w-dyn-item"><a href="/events/{slug}"><div>Holiday</div><h3>{title}</h3>{pieces}</a></div>'


class NycForFree(unittest.TestCase):
    def _read(self, *cards):
        page = SimpleNamespace(text="".join(cards), raise_for_status=lambda: None)
        with mock.patch.object(scrapers._SESSION, "get", return_value=page):
            return {e["name"]: e for e in scrapers.scrape_nyc_for_free("https://www.nycforfree.co/events", "ua")}

    def test_place_and_hours(self):
        got = self._read(
            _card("a", "Numeral Arrival", "Seven-foot numerals for “2027” arrive in Times Square, where the public can pose",
                  "Father Duffy Square - 7th Ave &amp; W 47th St, New York, NY 10036, USA", "11:00 AM", "-", "1:00 PM"),
            _card("b", "Under the Stars", "A lineup of festive programs", "10 Columbus Circle, New York, NY 10019", "10:00 AM", "-", "8:00 PM"),
            _card("c", "Free Shop", "Next Sunday, 12/27, from 9AM–2PM at The Laundromat Project. Come shop", "1476 Fulton Street", "11:00 AM"),
            _card("d", "Everywhere", "Give 4th in 2027! Start outside the Airstream", "Multiple locations"))
        self.assertEqual({n: e["venue"] for n, e in got.items()}, {
            "Numeral Arrival": "Father Duffy Square - 7th Ave & W 47th St, New York, NY 10036",
            "Under the Stars": "10 Columbus Circle, New York, NY 10019",
            "Free Shop": "1476 Fulton Street",
            "Everywhere": "NYC Pop-up / Experience"})
        start = datetime.fromisoformat(got["Free Shop"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((start.date(), start.hour), (DAY.date(), 11))

    def test_a_street_name_is_not_a_time(self):
        got = self._read(_card("a", "Pharmacy Launch", "Three shops", "687 9th Avenue, New York, NY 10036",
                               '{"locations":[{"address":"6390 Amboy Road, Staten Island"}]}', "8:30 AM", "-", "8:00 PM"),
                         _card("b", "Caroling", "Songs", "Washington Square Park, New York, NY 10012, USA", "5:00 PM"))
        self.assertEqual([datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).strftime("%H:%M") for e in got.values()],
                         ["08:30", "17:00"])

    def test_a_site_that_fails_is_not_an_empty_calendar(self):
        with mock.patch.object(scrapers._SESSION, "get", side_effect=OSError("down")), self.assertRaises(OSError):
            scrapers.scrape_nyc_for_free("https://www.nycforfree.co/events", "ua")


if __name__ == "__main__":
    unittest.main()
