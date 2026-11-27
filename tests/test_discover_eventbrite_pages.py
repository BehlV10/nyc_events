"""discover_eventbrite.page_results: search pages and the browse pages category URLs redirect to."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import discover_eventbrite as disc  # noqa: E402


class PageResultsTest(unittest.TestCase):
    def test_search_and_browse_pages(self):
        ev = {"eventbrite_event_id": "1", "primary_organizer_id": "9"}
        search = {"search_data": {"events": {"results": [ev]}}}
        browse = {"search_data": {}, "event_data": {"category_search": {"events": {"results": [ev, ev]}},
                                                    "active_search": {"events": {"results": [ev, ev]}}}}
        self.assertEqual(len(disc.page_results(search)), 1)
        self.assertEqual(len(disc.page_results(browse)), 2)  # /d/<place>/music--events/ -> /b/<place>/music/
        self.assertEqual(disc.page_results({"event_data": {"category_search": None}}), [])
        html = "<script>window.__SERVER_DATA__ = " + json.dumps(browse) + ";</script>"
        self.assertEqual(len(disc.page_results(disc._server_data(html))), 2)


if __name__ == "__main__":
    unittest.main()
