import unittest
from datetime import datetime, timezone

import scrapers

P = "CalendarStyles-module__x__"


def _event(title, first_line):
    return (f'<div class="{P}event"><div class="{P}styledContentContainer">'
            f'<a><h3 class="{P}styledTitle">{title}</h3></a>'
            f'<p class="{P}styledContent">{first_line}</p><div>blurb at 9PM</div></div></div>')


# Day wrappers nest (as html.parser reads the live page), and a day's events can repeat.
PAGE = (
    f'<div class="{P}wrapper"><div class="{P}styledDate">December 30th (Wednesday)</div>'
    + _event("Raspy Girls Mic", "3:00pm") + _event("Late Set", "11:30pm") + _event("Late Set", "11:30pm")
    + f'<div class="{P}wrapper"><div class="{P}styledDate">January 2nd (Saturday)</div>'
    + _event("New Year Show", "8:30pm") + _event("No Time Given", "tickets")
    + "</div></div>"
)


class PetesCandyStoreTest(unittest.TestCase):
    def setUp(self):
        now = datetime(2026, 12, 6, 17, 0, tzinfo=timezone.utc)
        self.events = scrapers.parse_petes_candy_store(PAGE, now=now)
        self.by_name = {e["name"]: e["date"] for e in self.events}

    def test_every_event_once_under_its_own_day(self):
        self.assertEqual([e["name"] for e in self.events],
                         ["Raspy Girls Mic", "Late Set", "New Year Show", "No Time Given"])

    def test_times_come_from_each_event(self):
        self.assertEqual(self.by_name["Raspy Girls Mic"], "2026-12-30T20:00:00+00:00")  # 3pm ET
        self.assertEqual(self.by_name["Late Set"], "2026-12-31T04:30:00+00:00")  # 11:30pm ET

    def test_january_rolls_into_next_year(self):
        self.assertEqual(self.by_name["New Year Show"], "2027-01-03T01:30:00+00:00")

    def test_missing_time_falls_back_to_8pm(self):
        self.assertEqual(self.by_name["No Time Given"], "2027-01-03T01:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
