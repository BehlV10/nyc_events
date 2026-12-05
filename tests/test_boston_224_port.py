"""Port of boston_events#224: no "Big room" pill, arenas outrank other big rooms, RA keeps EDM nights electronic."""
import unittest
from datetime import datetime, timedelta

import comedy_hub
import edm_hub
import feature_carousel as fc
import template
from scrapers import EASTERN, infer_music_genre


def _ev(name, venue, days, image=None):
    t = datetime.now(EASTERN).replace(hour=22, minute=0, second=0, microsecond=0) + timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "url": "https://x/" + name.replace(" ", "-"), "image": image}


class BigRoomPort(unittest.TestCase):
    def test_tiered_rooms_and_untagged_default(self):
        today = datetime.now(EASTERN).date()
        scorer = lambda v: 4 if "barclays" in v.lower() else (3 if "bowery" in v.lower() else 0)  # noqa: E731
        evs = [_ev("Club Show", "Bowery Ballroom", 2, image="https://i/1.jpg"),
               _ev("Arena Show", "Barclays Center", 4, image="https://i/2.jpg")]
        cards = fc.pick(evs, lambda e: e["_time"], scorer, today, limit=1)
        self.assertEqual([c["title"] for c in cards], ["Arena Show"])
        self.assertEqual(cards[0]["tag"], "")
        self.assertNotIn('class="fc-tag"', fc.render(cards, "Big shows", today))

    def test_no_big_room_pill_on_music_or_edm(self):
        for kind in ("music", "edm"):
            self.assertEqual(comedy_hub.PROFILES[kind]["big_tag"], "")
            self.assertTrue(comedy_hub._profile(kind)["headline_rooms"])

    def test_headline_rooms_are_big_rooms(self):
        for room in edm_hub.HEADLINE_ROOMS:
            self.assertIn(room, edm_hub.BIG_ROOMS)

    def test_resident_advisor_electronic_outranks_ticketmaster(self):
        ra = {"_source_venue": "Resident Advisor NYC", "genre": "electronic", "url": "https://ra.co/events/1"}
        tm = {"_source_venue": "Ticketmaster NYC", "genre": "rock_indie", "url": "https://www.ticketmaster.com/x"}
        self.assertGreater(template._genre_rank(ra), template._genre_rank(tm))
        # An RA listing tagged something else gets no special rank
        self.assertEqual(template._genre_rank(dict(ra, genre="rock_indie")), 1)

    def test_wider_edm_patterns(self):
        self.assertEqual(infer_music_genre("ALLEYCVT", description="heavy bass drops all night"), "electronic")
        self.assertEqual(infer_music_genre("Daily Bread", description="b2b open to close"), "electronic")


class TbaAfterTimed(unittest.TestCase):
    """Port of boston_events#254: "Time TBA" listings sort after the day's timed ones."""
    def test_sort_key(self):
        day = datetime.now(EASTERN).replace(hour=0, minute=0, second=0, microsecond=0)
        tba = {"name": "Con day", "_time": day, "_time_unknown": True}
        late = {"name": "Late show", "_time": day.replace(hour=22)}
        early = {"name": "Matinee", "_time": day.replace(hour=14)}
        order = sorted([tba, late, early], key=template.event_sort_key)
        self.assertEqual([e["name"] for e in order], ["Matinee", "Late show", "Con day"])


class MultidayDayEnd(unittest.TestCase):
    def test_day_end_or_run_end(self):
        start = datetime(2027, 1, 23, 10, 0, tzinfo=EASTERN)
        midnight = datetime(2027, 1, 24, 0, 0, tzinfo=EASTERN)
        self.assertEqual(template.multiday_day_end_epoch({"_time": start}), int(midnight.timestamp()))
        closes = datetime(2027, 1, 23, 18, 0, tzinfo=EASTERN)
        self.assertEqual(template.multiday_day_end_epoch({"_time": start, "end": closes.isoformat()}),
                         int(closes.timestamp()))

    def test_page_reads_end_epoch(self):
        import inspect
        self.assertIn("m.endEpoch > 0 ? m.endEpoch <= nowEpoch", inspect.getsource(template))


if __name__ == "__main__":
    unittest.main()
