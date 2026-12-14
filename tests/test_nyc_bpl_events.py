"""Brooklyn Public Library calendar reader (discover.bklynlibrary.org Solr index)."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402


class FakeResp:
    def __init__(self, data):
        self._data, self.status_code = data, 200

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def _doc(title, location="Greenpoint Library", tags=(), alias="/calendar/x-greenpoint-20261212", offsite=None):
    attrs = {"path": {"alias": alias}, "field_event_offsite": bool(offsite),
             "field_event_offsite_address": offsite or {}}
    return {"ts_title": title, "ds_event_start_date": "2026-12-12T20:00:00Z", "ds_event_end_date": "2026-12-12T21:00:00Z",
            "ss_event_location": location, "ts_event_location_master": location, "tm_event_tags": list(tags),
            "ts_body": "<p>Come play.</p>", "ss_node_json": json.dumps({"data": {"attributes": attrs}})}


class BPLTest(unittest.TestCase):
    def run_docs(self, docs):
        with mock.patch.object(scrapers._SESSION, "get", return_value=FakeResp({"response": {"docs": docs}})):
            return scrapers.scrape_bpl_events(None, "ua")

    def test_pins_branch_and_links_calendar(self):
        out = self.run_docs([_doc("Teen Dungeons & Dragons", tags=["video games"])])
        self.assertEqual(len(out), 1)
        e = out[0]
        self.assertEqual(e["venue"], "Greenpoint Library")
        self.assertEqual(e["url"], "https://www.bklynlibrary.org/calendar/x-greenpoint-20261212")
        self.assertIn("107 Norman Avenue", e["address"])
        self.assertEqual(e["borough"], "Brooklyn")
        self.assertEqual(e["price"], "Free")
        self.assertIn("end", e)

    def test_skips_services_and_storytimes(self):
        out = self.run_docs([_doc("Toddler Time"), _doc("Free Notary Services"), _doc("Grab & Go Craft Kits"),
                             _doc("Chess Club", tags=["storytime"]), _doc("Bookmobile @ Katz Pharmacy")])
        self.assertEqual(out, [])

    def test_keeps_story_and_craft_for_school_age_kids(self):
        kids = dict(_doc("Ezra Jack Keats Story and Craft ", tags=["ezra jack keats", "storytime"]), ts_event_age="Kids")
        babies = dict(_doc("Story & Craft", tags=["storytime", "first five years"]), ts_event_age="Birth to Five Years")
        plain = dict(_doc("Happy New Year Storytime & Craft", tags=["storytime"]), ts_event_age="Kids")
        self.assertEqual([e["name"] for e in self.run_docs([kids, babies, plain])], ["Ezra Jack Keats Story and Craft"])

    def test_offsite_address_used(self):
        off = {"address_line1": "58-02 Vermont Pl", "locality": "Glendale ", "postal_code": "11385",
               "organization": "Highland Park - Ridgewood Reservoir"}
        out = self.run_docs([_doc("Birding in Highland Park", location="Highland Park", offsite=off)])
        self.assertEqual(out[0]["venue"], "Highland Park - Ridgewood Reservoir")
        self.assertIn("Glendale, NY 11385", out[0]["address"])
        self.assertNotIn("borough", out[0])

    def test_registered(self):
        self.assertTrue(any(v["name"] == "Brooklyn Public Library (own calendar)" for v in scrapers.VENUES))


if __name__ == "__main__":
    unittest.main()
