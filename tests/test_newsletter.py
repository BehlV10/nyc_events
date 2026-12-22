"""Tests for the NYC Fun Events Weekly sign-up page and the footer box that links to it."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import newsletter  # noqa: E402
import seo  # noqa: E402
from scrapers import EASTERN  # noqa: E402


def _dated():
    d = (datetime.now(EASTERN) + timedelta(days=1)).date()
    t = datetime(d.year, d.month, d.day, 20, tzinfo=EASTERN)
    ev = {"name": "Free Jazz Night", "venue": "Elsewhere Brooklyn", "_source_venue": "Elsewhere Brooklyn",
          "category": "music", "_time": t, "date": t.astimezone(timezone.utc).isoformat(),
          "url": "https://x.com/jazz", "price": "Free"}
    return [(d, [ev])]


class FooterBoxTests(unittest.TestCase):
    def test_box_links_to_on_site_signup_page(self):
        self.assertIn('href="newsletter/"', newsletter.newsletter_signup_html())
        self.assertIn('href="../newsletter/"', newsletter.newsletter_signup_html("../"))

    def test_box_loads_no_third_party_script(self):
        html = newsletter.newsletter_signup_html()
        self.assertNotIn("<script src", html)
        self.assertNotIn("<iframe", html)
        # HubSpot's script is only added by the button's click handler
        self.assertLess(html.index("addEventListener('click'"), html.index("hsforms"))

    def test_hub_pages_include_box_before_footer(self):
        page = seo.render_hub_page("free", _dated())
        self.assertIn('href="../newsletter/"', page)
        self.assertLess(page.index('class="nl-signup"'), page.index("<footer>"))


class SignupPageTests(unittest.TestCase):
    def test_page_embeds_hubspot_form(self):
        page = seo.render_newsletter_page("https://nycfunevents.com/")
        self.assertIn(f'src="{newsletter.EMBED_SCRIPT_URL}"', page)
        self.assertIn(f'data-form-id="{newsletter.HUBSPOT_FORM_ID}"', page)
        self.assertIn(f'data-portal-id="{newsletter.HUBSPOT_PORTAL_ID}"', page)
        self.assertIn('<link rel="canonical" href="https://nycfunevents.com/newsletter/">', page)

    def test_page_has_fallback_link_to_hosted_form(self):
        page = seo.render_newsletter_page("https://nycfunevents.com/")
        self.assertIn(f'href="{newsletter.HOSTED_FORM_URL}"', page)
        self.assertIn("<noscript>", page)

    def test_page_does_not_link_to_itself_in_footer_box(self):
        page = seo.render_newsletter_page("https://nycfunevents.com/")
        self.assertNotIn('class="nl-signup"', page)

    def test_written_and_in_sitemap(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = seo.write_seo_files(tmp, _dated(), 1, 1, "https://nycfunevents.com/")
            self.assertIn(os.path.join(tmp, "newsletter", "index.html"), written)
            with open(os.path.join(tmp, "sitemap-guides.xml"), encoding="utf-8") as f:
                self.assertIn("<loc>https://nycfunevents.com/newsletter/</loc>", f.read())


if __name__ == "__main__":
    unittest.main()


class NewsletterThemeTests(unittest.TestCase):
    def test_page_follows_light_and_dark(self):
        import newsletter
        import seo
        html = seo.render_newsletter_page("https://example.com/")
        self.assertIn("nyc_events_theme", html)           # same saved choice as the main calendar
        self.assertIn('id="hub-theme-toggle"', html)
        self.assertIn(newsletter.HUBSPOT_FORM_ID, html)        # dark form by default
        self.assertIn(newsletter.HUBSPOT_FORM_ID_LIGHT, html)  # light copy swapped in for light mode
        self.assertNotIn(".nl-card { background:#fff", html)

    def test_mobile_header_keeps_toggle_with_logo_and_scrolls_nav(self):
        import seo
        html = seo.render_newsletter_page("https://example.com/")
        # Theme toggle sits outside .hub-nav so mobile can place it beside the logo while nav scrolls in one row.
        self.assertLess(html.index("</nav>"), html.index('id="hub-theme-toggle"'))
        self.assertIn("overflow-x:auto;", html)
        self.assertIn("flex-wrap:nowrap;", html)
