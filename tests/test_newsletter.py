"""Tests for the weekly-email sign-up box in page footers."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import newsletter  # noqa: E402
import seo  # noqa: E402
from scrapers import EASTERN  # noqa: E402


class NewsletterSignupTests(unittest.TestCase):
    def test_box_links_to_hosted_signup_page_without_js(self):
        html = newsletter.newsletter_signup_html()
        self.assertIn(f'href="{newsletter.SIGNUP_URL}"', html)
        self.assertTrue(newsletter.SIGNUP_URL.startswith("https://"))

    def test_hubspot_script_not_loaded_up_front(self):
        html = newsletter.newsletter_signup_html()
        # The embed script URL may only appear as a data attribute read on click,
        # never as a <script src=...> that loads on page view.
        self.assertNotIn(f'<script src="{newsletter.EMBED_SCRIPT_URL}"', html)
        self.assertIn(f'data-src="{newsletter.EMBED_SCRIPT_URL}"', html)
        self.assertIn(f'data-form-id="{newsletter.HUBSPOT_FORM_ID}"', html)
        self.assertIn(f'data-portal-id="{newsletter.HUBSPOT_PORTAL_ID}"', html)

    def test_hub_pages_include_signup_box(self):
        d = (datetime.now(EASTERN) + timedelta(days=1)).date()
        t = datetime(d.year, d.month, d.day, 20, tzinfo=EASTERN)
        ev = {"name": "Free Jazz Night", "venue": "Elsewhere Brooklyn", "_source_venue": "Elsewhere Brooklyn",
              "category": "music", "_time": t, "date": t.astimezone(timezone.utc).isoformat(),
              "url": "https://x.com/jazz", "price": "Free"}
        page = seo.render_hub_page("free-events-nyc", [(d, [ev])])
        self.assertIn('id="nl-signup-btn"', page)
        self.assertLess(page.index('class="nl-signup"'), page.index("<footer>"))


if __name__ == "__main__":
    unittest.main()
