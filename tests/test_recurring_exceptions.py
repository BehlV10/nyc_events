import unittest
from datetime import date, datetime
import scrapers as S


class TestRecurringExceptionsAndBlackouts(unittest.TestCase):
    def test_us_major_holidays_2026(self):
        hols = S._us_major_holidays(2026)
        self.assertIn(date(2026, 1, 1), hols)
        self.assertIn(date(2026, 11, 26), hols)  # 4th Thursday of Nov 2026
        self.assertIn(date(2026, 12, 25), hols)

    def test_thanksgiving_blackout_and_open_override(self):
        exc = {
            "us_holiday_blackout": True,
            "holiday_open_overrides": {"2026-11-26": ["Confirmed Open Venue"]},
            "cancellations": {},
        }
        self.assertTrue(S._is_recurring_cancelled(date(2026, 11, 26), "Tomi Jazz", "Live Jazz", exceptions=exc))
        self.assertFalse(S._is_recurring_cancelled(date(2026, 11, 26), "Confirmed Open Venue", "Show", exceptions=exc))
        self.assertFalse(S._is_recurring_cancelled(date(2026, 11, 27), "Tomi Jazz", "Live Jazz", exceptions=exc))

    def test_single_occurrence_exdate_cancellation(self):
        exc = {
            "us_holiday_blackout": False,
            "holiday_open_overrides": {},
            "cancellations": {
                "Grace Church": ["2026-11-27"],
                "Paddy Reilly's Music Bar :: Thursday Night Live Irish Music Session": ["2026-12-03"],
            },
        }
        # Venue-level cancellation
        self.assertTrue(S._is_recurring_cancelled(date(2026, 11, 27), "Grace Church", "Bach at Noon", exceptions=exc))
        self.assertFalse(S._is_recurring_cancelled(date(2026, 12, 4), "Grace Church", "Bach at Noon", exceptions=exc))
        # Event-specific cancellation
        self.assertTrue(S._is_recurring_cancelled(date(2026, 12, 3), "Paddy Reilly's Music Bar", "Thursday Night Live Irish Music Session", exceptions=exc))
        self.assertFalse(S._is_recurring_cancelled(date(2026, 12, 3), "Paddy Reilly's Music Bar", "Sunday Afternoon Traditional Irish Session", exceptions=exc))
        # Inline exdate
        self.assertTrue(S._is_recurring_cancelled(date(2026, 12, 10), "Any Venue", "Any Event", exdates=["2026-12-10"], exceptions=exc))

    def test_expand_manual_recurring_skips_thanksgiving_and_winter_smorgasburg(self):
        class MockThanksgivingWeek(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 25, 12, 0, tzinfo=tz)

        orig_dt = S.datetime
        try:
            S.datetime = MockThanksgivingWeek
            res = S._expand_manual_recurring(weeks=2)
        finally:
            S.datetime = orig_dt

        # Zero manual recurring weekly events should land on Thanksgiving 2026-11-26 ET
        # (annual landmark holiday events like Macy's Thanksgiving Day Parade are kept)
        for v in res:
            if v["venue"] == "NYC Landmark Celebrations & Annual Parades":
                continue
            for ev in v["events"]:
                dt_et = datetime.fromisoformat(ev["date"]).astimezone(S.EASTERN)
                self.assertNotEqual(
                    dt_et.date(),
                    date(2026, 11, 26),
                    f"Manual recurring event {v['venue']} / {ev['name']} should be blacked out on Thanksgiving",
                )
                if v["venue"] == "Grace Church":
                    self.assertNotEqual(dt_et.date(), date(2026, 11, 27), "Grace Church closed Nov 27 via recurring_exceptions.json")

        smorg = next((v for v in res if v["venue"] == "Smorgasburg NYC"), None)
        if smorg is not None:
            self.assertEqual(len(smorg["events"]), 0, "Smorgasburg outdoor market should not emit events in late Nov")

    def test_grownyc_skips_thanksgiving_thursday(self):
        class MockThanksgivingWeek(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 25, 12, 0, tzinfo=tz)

        orig_dt = S.datetime
        try:
            S.datetime = MockThanksgivingWeek
            evs = S._recurring_market_events(
                "Columbia Greenmarket", "Columbia Greenmarket", "Broadway & 114th St",
                40.807, -73.964, "https://grownyc.org/", [(3, "8:00 am - 4:00 pm", None)], "Market", weeks=2
            )
        finally:
            S.datetime = orig_dt

        dates = {datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).date() for e in evs}
        self.assertNotIn(date(2026, 11, 26), dates)
        self.assertIn(date(2026, 12, 3), dates)

    def test_closure_title_filter(self):
        self.assertTrue(S._CLOSURE_TITLE_RE.search("CLOSED - HAPPY THANKSGIVING!"))
        self.assertTrue(S._CLOSURE_TITLE_RE.search("Happy Thanksgiving! Bar opens at 8pm."))
        self.assertTrue(S._CLOSURE_TITLE_RE.search("Christmas"))
        self.assertFalse(S._CLOSURE_TITLE_RE.search("Christmas Jazz Spectacular"))
        self.assertFalse(S._CLOSURE_TITLE_RE.search("Live Irish Music Session"))


class TestWeeksOfMonth(unittest.TestCase):
    def test_queer_pong_skips_fourth_thursday(self):
        from unittest import mock
        rows = [("Test Bar", "https://example.com/", "gaming", [
            ("Pong", "https://example.com/", 3, 22, 0, None, None, None, (1, 2, 3, 5)),
        ])]
        with mock.patch.object(S, "MANUAL_RECURRING_EVENTS", rows), \
                mock.patch.object(S, "_load_recurring_exceptions", return_value={"us_holiday_blackout": False}):
            out = S._expand_manual_recurring(weeks=10)
        days = [datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).day for e in out[0]["events"]]
        self.assertTrue(days)
        self.assertFalse([d for d in days if 22 <= d <= 28])
        self.assertTrue(all(d <= 21 or d >= 29 for d in days))

    def test_bars_with_a_reader_are_not_typed_in(self):
        typed = {v[0] for v in S.MANUAL_RECURRING_EVENTS}
        self.assertFalse(typed & {"Phoenix Bar", "The Stonewall Inn"})
        self.assertTrue({"Phoenix Bar (own page)", "The Stonewall Inn (own weekly nights)"} <= {d["name"] for d in S.DIRECT_CALENDARS})

    def test_threes_brewing_skips_cancelled_date_only(self):
        from unittest import mock

        class MockDec28(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 28, 12, 0, tzinfo=tz)

        html = """
        <section class="day">
          <h3>Monday, December 28</h3>
          <a class="ev" href="/events/scott-free-trivia-in-the-main-bar-2026-12-28">
            <span class="evname">&quot;Scott Free&quot; Trivia in the Main Bar</span>
            <span class="evtime">7:30pm to 10pm &middot; Gowanus</span>
          </a>
        </section>
        <section class="day">
          <h3>Monday, January 4</h3>
          <a class="ev" href="/events/scott-free-trivia-in-the-main-bar-2027-01-04">
            <span class="evname">&quot;Scott Free&quot; Trivia in the Main Bar</span>
            <span class="evtime">7:30pm to 10pm &middot; Gowanus</span>
          </a>
        </section>
        """
        orig_dt = S.datetime
        try:
            S.datetime = MockDec28
            with mock.patch.object(S, "fetch_soup", return_value=S.BeautifulSoup(html, "html.parser")):
                evs = S.scrape_threes_brewing("https://events.threesbrewing.com/events", S.UA_CHROME)
        finally:
            S.datetime = orig_dt
        dates = [datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).date() for e in evs]
        self.assertNotIn(date(2026, 12, 28), dates)
        self.assertIn(date(2027, 1, 4), dates)

    def test_good_fork_pub_weekly_trivia_skips_jan_4(self):
        class MockDec28(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 28, 12, 0, tzinfo=tz)

        orig_dt = S.datetime
        try:
            S.datetime = MockDec28
            res = S._expand_manual_recurring(weeks=4)
        finally:
            S.datetime = orig_dt
        good_fork = next((v for v in res if v["venue"] == "The Good Fork Pub"), None)
        self.assertIsNotNone(good_fork)
        dts = [datetime.fromisoformat(e["date"]).astimezone(S.EASTERN) for e in good_fork["events"]]
        dates = {dt.date() for dt in dts}
        self.assertIn(date(2026, 12, 28), dates)
        self.assertNotIn(date(2027, 1, 4), dates)
        self.assertIn(date(2027, 1, 11), dates)
        self.assertTrue(all((dt.hour, dt.minute) == (19, 30) for dt in dts))


if __name__ == "__main__":
    unittest.main()
