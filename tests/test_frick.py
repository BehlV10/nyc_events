"""The Frick's public calendar feed (scrapers.scrape_frick)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

SOON = (datetime.now(scrapers.EASTERN) + timedelta(days=5)).replace(hour=18, minute=0, second=0, microsecond=0, tzinfo=None)


def item(title, template="Lecture", days=0, **more):
    start = SOON + timedelta(days=days)
    return {"title": title, "template": template, "startDateTime": start.isoformat(), "endDateTime": (start + timedelta(hours=1)).isoformat(),
            "location": "The Frick Collection", "locationType": "In-Person", "categoryCalendar": "The Frick Collection|Education",
            "canceled": False, "permaLinkUrl": "https://www.frick.org/calendar?x=1", "description": "<p>About it</p>", **more}


class FrickTest(unittest.TestCase):
    def test_public_events_only(self):
        feed = [item("Talk | &quot;Whistler &amp; The Thames&quot;"), item("Isidore Quartet", "Concerts"),
                item("First Fridays", "Free Nights"), item("Studio", reservationFull=True),
                item("Gallery Talks", "Gallery Talks"), item("Member Morning", "Member Events"), item("Past", days=-30),
                item("Zoom Lecture", location="Online: Zoom"), item("Off", canceled=True)]
        reply = MagicMock()
        reply.json.return_value = feed
        with patch.object(scrapers._SESSION, "get", return_value=reply):
            events = scrapers.scrape_frick("u", "ua")
        self.assertEqual([(e["name"], e["category"], e["price"]) for e in events],
                         [('Talk | "Whistler & The Thames"', "art", None), ("Isidore Quartet", "music", None),
                          ("First Fridays", "art", "Free"), ("Studio", "art", None)])
        self.assertEqual(datetime.fromisoformat(events[0]["date"]), SOON.replace(tzinfo=scrapers.EASTERN))
        self.assertTrue(events[3]["description"].startswith("Full. "))


if __name__ == "__main__":
    unittest.main()
