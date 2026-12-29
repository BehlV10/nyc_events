"""Comedy clubs' drink/item minimums are added to the finished card, never in place of a price."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import template as T  # noqa: E402


def card(name="Stand Up Comedy", price=None, venue="Broadway Comedy Club", **kw):
    return T._apply_club_minimum({"name": name, "price": price, "venue": venue, "category": "comedy", **kw})


class ClubMinimums(unittest.TestCase):
    def test_a_copys_price_still_shows(self):
        day = (datetime.now(T.EASTERN) + timedelta(days=3)).replace(hour=20, minute=0, second=0, microsecond=0).isoformat()

        def feed(source, url, price):
            return {"venue": source, "url": url, "default_category": "comedy", "events": [
                {"name": "Saturday Showcase", "date": day, "venue": "Eastville Comedy Club", "url": url + "/1", "price": price,
                 "category": "comedy"}]}
        dated, _, _ = T.group_by_date([feed("Eastville Comedy Club", "https://www.eastvillecomedy.com", None),
                                       feed("Eventbrite", "https://www.eventbrite.com/e", "$7.18")])
        cards = [e for _, evs in dated for e in evs]
        self.assertEqual([c["price"] for c in cards], ["$7.18 + 2-drink min"])

    def test_labels(self):
        self.assertEqual(card(price="$20")["price"], "$20 + 2-drink min")
        self.assertEqual(card()["price"], "2-drink min")
        self.assertEqual(card(price="$20", venue="The Grisly Pear Midtown")["price"], "$20 + 2-item min")

    def test_free_stays_free(self):
        for price in ("Free", "$0"):
            e = card(price=price)
            self.assertEqual(e["price"], "Free + 2-drink min")
            self.assertTrue(T._is_event_free(e))

    def test_a_paid_copy_still_beats_free(self):
        self.assertFalse(T._is_event_free(card(price="Free", _alt_sources=[{"price": "$15"}])))

    def test_not_a_club_show(self):
        for name in ("Lectures on Tap-\"Dark Medical History\"", "After5NYC - The Anatomy of a Cult", "Comedy Workshop with Becky", "Stand-Up Comedy Intensive",
                     "NYE PARTY + VIP DRINK PACKAGES @ GP MIDTOWN", "Startup Pitch Night: $5K Cash Prize"):
            self.assertEqual(card(name, "$40", "The Grisly Pear Midtown")["price"], "$40", name)


if __name__ == "__main__":
    unittest.main()
