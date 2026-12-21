"""Victoria Rushton's figure drawing at Salon on Kingston: dates come from the page's Sanity document."""
import os
import sys
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers as S  # noqa: E402


def _block(text, style="normal"):
    return {"_type": "block", "style": style, "children": [{"_type": "span", "text": text}]}


class VictoriaRushton(unittest.TestCase):
    def test_lists_posted_dates_with_hours_and_model(self):
        past = (datetime.now(S.EASTERN) - timedelta(days=14)).date()
        nxt = (datetime.now(S.EASTERN) + timedelta(days=3)).date()
        later = nxt + timedelta(days=7)
        doc = {
            "calloutBlock": [
                _block("Upcoming Sessions", "h3"),
                _block(f"{past:%b} {past.day}, {past.year} (with Old!)\n"
                       f"{nxt:%b} {nxt.day}, {nxt.year} (with model Alfonso!)\n"
                       f"{later:%b} {later.day}, {later.year}"),
            ],
            "description": [
                {"_type": "image"},
                _block("I host weekly figure drawing sessions in Crown Heights, Brooklyn!\n\n$20 cash or venmo, "
                       "which includes materials!\n\n6:30-8:30pm every Monday\nSalon on Kingston\n105 Kingston Ave"),
            ],
        }
        evs = S.parse_victoria_rushton(doc)
        self.assertEqual(len(evs), 2)
        first = evs[0]
        start = datetime.fromisoformat(first["date"]).astimezone(S.EASTERN)
        end = datetime.fromisoformat(first["end"]).astimezone(S.EASTERN)
        self.assertEqual((start.date(), start.hour, start.minute), (nxt, 18, 30))
        self.assertEqual((end.hour, end.minute), (20, 30))
        self.assertEqual((first["venue"], first["price"], first["category"]), ("Salon on Kingston", "$20", "art"))
        self.assertIn("(Alfonso)", first["description"])
        self.assertNotIn("(", evs[1]["description"].split(",")[0])

    def test_registered_as_a_source(self):
        rows = [v for v in S.VENUES if v.get("scraper") is S.scrape_victoria_rushton]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["default_category"], "art")


if __name__ == "__main__":
    unittest.main()
