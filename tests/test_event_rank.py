"""event_rank: the order the Reddit post slider and the connector's make_reddit_post take events in."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_rank  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402

DAY = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)


def ev(name, days=0, **kw):
    return {"name": name, "venue": "Corner Bar", "_source_venue": "Corner Bar", "category": "music",
            "_time": DAY + timedelta(days=days), **kw}


class Rank(unittest.TestCase):
    def ranks(self, events, venues=None, highlights=()):
        with mock.patch.object(event_rank, "_venue_posts", lambda: venues or {}), \
                mock.patch.object(template, "_load_highlights", lambda *a: list(highlights)):
            event_rank.tag([(DAY.date(), events)])
        return {e["name"]: e["_rank"] for e in events}

    def test_order(self):
        r = self.ranks(
            [ev("Picked", venue="Elsewhere"), ev("Good Room", venue="The Good Room, Brooklyn"), ev("Once"),
             ev("Weekly"), ev("Weekly", 7), *[ev("Run", i) for i in range(6)], ev("Boat Tour", category="cruises"),
             ev("Feed Listing", _source_venue="Luma NYC"), ev("Breakfast", _time=DAY.replace(hour=8))],
            venues={"good room": 5},
            highlights=[{"match": {"name_contains": "picked"}, "spotlight": True}])
        self.assertGreater(r["Picked"], r["Good Room"])
        self.assertGreater(r["Good Room"], r["Once"])
        for weaker in ("Weekly", "Run", "Boat Tour", "Feed Listing", "Breakfast"):
            self.assertGreater(r["Once"], r[weaker], weaker)
        self.assertGreater(r["Weekly"], r["Run"])
        self.assertTrue(all(0 <= v <= 100 for v in r.values()))

    def test_a_favorite_venue_helps_a_little(self):
        """At most 10 points (20 until Dec 31, 2026, when the same rooms kept winning)."""
        r = self.ranks([ev("New", venue="New Room"), ev("One", venue="One Room"), ev("Many", venue="Many Room")],
                       venues={"one room": 1, "many room": 40})
        self.assertEqual((r["One"] - r["New"], r["Many"] - r["New"]), (4, 10))

    def test_new_venue(self):
        with mock.patch.object(event_rank, "_venue_posts", lambda: {"corner bar": 1}):
            self.assertFalse(event_rank.new_venue({"venue": "The Corner Bar, Downtown"}))
            self.assertTrue(event_rank.new_venue({"venue": "New Room"}))
            self.assertFalse(event_rank.new_venue({"venue": ""}), "a place without a name isn't a find")

    def test_venue_key(self):
        self.assertEqual(event_rank.venue_key("The Bell House, Brooklyn"), event_rank.venue_key("Bell House (Gowanus)"))
        self.assertEqual(event_rank.venue_key("Barzakh Café"), "barzakh café")
        self.assertEqual(event_rank.venue_key(None), "")

    def test_rank_reaches_the_api_and_the_page(self):
        import export_api
        import neighborhood_pages

        e = ev("Show", url="https://x.example/", _rank=63)
        self.assertEqual(export_api.event_record(e, "boston")["rank"], 63)
        self.assertEqual(neighborhood_pages._event_json(e)["q"], 63)


if __name__ == "__main__":
    unittest.main()
