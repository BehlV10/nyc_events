"""/redesign/ (redesign.py): one page for both trial layouts, its links pointing at the site root, out of search engines."""
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import redesign
import template

RESULTS = {"venues": [{"venue": "Birdland", "events": [
    {"name": "Late Set", "venue": "Birdland", "date": f"2099-05-{d:02}T21:30:00-04:00", "url": "https://example.com/late", "category": "jazz"} for d in range(1, 12)]}]}


class Redesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(template, "fetch_nyc_weather", return_value=None), mock.patch.object(template, "fetch_luckyseat_nyc", return_value=[]):
            cls.files = dict(redesign.build(RESULTS))
        cls.page = cls.files["index.html"]

    def test_links_and_pictures_start_at_the_site_root(self):
        for name, text in self.files.items():
            if name.endswith(".html"):
                self.assertEqual(re.findall(r'(?:href|src)="(?![a-z]+:|[/#$])[^"]+"', text), [], name)
        self.assertIn('href="/privacy/"', self.page)
        self.assertRegex(self.page, r"url\('/banner")
        self.assertNotIn("URL(/", self.page)
        self.assertIn('data-index=\'search_index.txt?v=', self.page)   # its own days and search index sit beside it

    def test_both_layouts_and_not_for_search_engines(self):
        self.assertIn('data-layout="ledger"', self.page)
        self.assertIn('href="/redesign/?v=b"', self.page)
        self.assertIn('content="noindex', self.page)
        self.assertNotIn("canonical", self.page)

    def test_the_home_page_is_left_alone(self):
        self.assertNotIn("CLEAN_LAYOUT", os.environ)

    def test_a_failed_build_only_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(redesign.finish(redesign.start(tmp, os.path.join(tmp, "missing.json"))))


if __name__ == "__main__":
    unittest.main()
