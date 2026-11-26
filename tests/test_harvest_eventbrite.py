"""harvest_eventbrite_organizers.py against discover_eventbrite's current verify()/save() signatures."""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import harvest_eventbrite_organizers as harvest  # noqa: E402
import home_lock  # noqa: E402


class HarvestTest(unittest.TestCase):
    def test_keeps_venues_and_holds_vendors(self):
        with tempfile.TemporaryDirectory() as tmp:
            orgs_path = os.path.join(tmp, "eventbrite_organizers.json")
            json.dump({"sources": [], "excluded": [], "pending": []}, open(orgs_path, "w"))
            feeds = {"111": (4, "Bushwick Bar", ["Trivia night", "Jazz jam"]),
                     "222": (9, "Harbor Cruises NYC", ["Sunset cruise", "Sunset cruise", "Sunset cruise"])}
            with mock.patch.object(harvest.scrapers, "EVENTBRITE_ORGANIZERS_FILE", orgs_path), \
                    mock.patch.object(harvest.scrapers, "EVENTBRITE_API_GAP", 0), \
                    mock.patch.object(harvest.disc, "API_GAP", 0), \
                    mock.patch.object(harvest.disc, "known_ids", return_value=set()), \
                    mock.patch.object(harvest, "ROOT", tmp), \
                    mock.patch.object(harvest, "snapshot_event_ids", return_value={"e1": ["music"], "e2": ["cruises"]}), \
                    mock.patch.object(harvest, "organizer_of", side_effect=lambda eid: {"e1": ("111", "x"), "e2": ("222", "y")}[eid]), \
                    mock.patch.object(harvest.disc, "verify", side_effect=lambda kind, oid: feeds[oid]), \
                    mock.patch.object(harvest.scrapers, "vendor_signals",
                                      side_effect=lambda name, titles: ["cruise"] if "Cruise" in name else []), \
                    mock.patch.object(home_lock, "LOCK_DIR", tmp):
                harvest.harvest(SimpleNamespace(events_json="unused", dry_run=False, limit=0))
            data = json.load(open(orgs_path))
        self.assertEqual([s["name"] for s in data["sources"]], ["Bushwick Bar"])
        self.assertEqual([p["name"] for p in data["pending"]], ["Harbor Cruises NYC"])


if __name__ == "__main__":
    unittest.main()
