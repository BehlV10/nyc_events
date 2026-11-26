"""Editor's-pick cards ("Why we picked it") carry a link to the newsletter sign-up page."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import template as T  # noqa: E402
from newsletter import PAGE_SLUG  # noqa: E402


def _render(highlights):
    when = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    with mock.patch.object(T, "_load_highlights", return_value=highlights):
        return T.render_page({"generated_at": when.isoformat(), "venues": [
            {"venue": "Rockwood Music Hall", "url": "https://rockwood.example/", "error": None,
             "events": [{"name": "Folk Night", "date": when.isoformat(), "venue": "Rockwood Music Hall",
                         "url": "https://rockwood.example/e/1", "price": "$20", "category": "music"}]}]})


class HighlightNewsletterLinkTest(unittest.TestCase):
    def test_note_links_to_newsletter(self):
        html = _render([{"id": "t", "match": {"name_contains": "folk night"}, "badge": "Pick",
                         "spotlight": True, "note": "A great night."}])
        self.assertIn("Why we picked it:", html)
        self.assertIn(f'class="note-nl" href="', html)
        self.assertIn(f'/{PAGE_SLUG}/">📬 Get picks like these weekly</a>', html)

    def test_no_link_without_a_note(self):
        html = _render([])
        self.assertNotIn('class="note-nl" href=', html)


if __name__ == "__main__":
    unittest.main()
