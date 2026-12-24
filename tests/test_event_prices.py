import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta

import event_prices as p
import scrapers as S

DAY = date(2026, 12, 30)


def ld(offers, day="2026-12-30"):
    return '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@type": "Event", "name": "Party", "startDate": f"{day}T22:00:00-05:00",
                                                               "location": {"@type": "Place", "name": "Club"}, "offers": offers}) + "</script>"


class Prices(unittest.TestCase):
    def test_offers_on_the_day(self):
        self.assertEqual(p.price_from_page(ld([{"price": 20, "priceCurrency": "USD"}, {"price": "30.00"}]), "https://x.com/e/1", DAY), "$20–30")
        self.assertIsNone(p.price_from_page(ld({"price": 20}, "2026-12-31"), "https://x.com/e/1", DAY))

    def test_zero_vip_and_missing_are_not_a_price(self):
        for offers in ({"price": 0}, {"price": 180, "name": "VIP Table"}, {"availability": "InStock"}, []):
            self.assertIsNone(p.price_from_page(ld(offers), "https://x.com/e/1", DAY))

    def test_venuepilot_ticket_types(self):
        self.assertEqual(p.price_from_page('{"price":0},{"price":25},{"price":20}', "https://tickets.venuepilot.com/e/a", DAY), "$20–25")

    def test_fill_leaves_known_prices_and_remembers(self):
        when = datetime.now(S.EASTERN).replace(hour=22, minute=0) + timedelta(days=3)
        e = {"name": "Party", "date": when.isoformat(), "url": "https://x.com/e/1", "category": "clubbing"}
        known = dict(e, url="https://x.com/e/2", price="$5")
        asked = []

        def fetch(url):
            asked.append(url)
            return ld({"price": 15}, when.date().isoformat())
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            for _ in range(2):
                e.pop("price", None)
                p.fill_missing_prices([{"url": "https://x.com", "events": [e, known]}], path=path, fetch=fetch)
        self.assertEqual((e["price"], known["price"], asked), ("$15", "$5", ["https://x.com/e/1"]))

    def test_non_prices_dropped(self):
        ev = [{"price": x} for x in ("Live Band & Dancing", "item min.", "Dance Class & Social", "$10", "Free", "With museum admission", "Live band $10")]
        self.assertEqual(p.drop_non_prices([{"events": ev}]), 3)
        self.assertEqual([e["price"] for e in ev][3:], ["$10", "Free", "With museum admission", "Live band $10"])

class StatedCharges(unittest.TestCase):
    def test_free_range_with_a_named_charge(self):
        ev = [{"price": "Free - $251.81", "description": "Show until 12:30 am | $15 Music Charge & 2 Item Minimum"},
              {"price": "Free - $482.02", "description": "Rooftop party"},
              {"price": "Free - $30", "description": "Free before 11PM, $20 cover after"}]
        self.assertEqual(p.use_stated_charges([{"events": ev}]), 1)
        self.assertEqual([e["price"] for e in ev], ["$15", "Free - $482.02", "Free - $30"])

    def test_free_range_is_not_a_starting_price(self):
        import comedy_hub
        self.assertEqual(comedy_hub._cta_label("Free - $251.81", False, False), "Get Tickets →")

