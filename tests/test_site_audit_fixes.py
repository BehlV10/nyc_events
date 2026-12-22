"""Fixes from a desktop + mobile pass over every page type of the live site."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import camps_hub  # noqa: E402
import scrapers  # noqa: E402
import seo  # noqa: E402
import template as T  # noqa: E402
from tests.test_hubs import _dated, _day_at  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PriceRangeCents(unittest.TestCase):
    def test_cents_keep_two_digits(self):
        self.assertEqual(scrapers._format_price_range(12.51, 55.2), "$12.51–55.20")
        self.assertEqual(scrapers._format_price_range(60.54, 87.21), "$60.54–87.21")

    def test_whole_dollars_drop_cents(self):
        self.assertEqual(scrapers._format_price_range(25.0, 40.0), "$25–40")
        self.assertEqual(scrapers._format_price_range(None, 30), "$30")


class MojibakeTitles(unittest.TestCase):
    def test_lost_apostrophe_dash_and_emoji(self):
        fix = scrapers._repair_mojibake
        self.assertEqual(fix("Rouvali Conducts Schubert???s Great Symphony"), "Rouvali Conducts Schubert’s Great Symphony")
        self.assertEqual(fix("New York Philharmonic: Handel???s Messiah"), "New York Philharmonic: Handel’s Messiah")
        self.assertEqual(fix("Rave Jesus ??? Rave Revival Fall Tour"), "Rave Jesus – Rave Revival Fall Tour")
        self.assertEqual(fix("A Pole In It – December ?????? Edition"), "A Pole In It – December Edition")

    def test_real_question_marks_stay(self):
        for t in ("Who Did It???", "What??? Really", "Trivia?? Night", "Name That Tune?"):
            self.assertEqual(scrapers._repair_mojibake(t), t)

    def test_applied_when_cleaning_a_source(self):
        out = scrapers._clean_scraped_events([{"name": "Handel???s Messiah", "date": "2026-12-10T19:30:00"}])
        self.assertEqual(out[0]["name"], "Handel’s Messiah")


class HubHeaderAndFooter(unittest.TestCase):
    def setUp(self):
        self.dated = _dated({"Some Bookshop": [("Author Talk: A Novel", _day_at(1, 19), {})]})

    def test_desktop_header_keeps_toggle_on_the_nav_row(self):
        css = seo._HUB_CSS
        m = re.search(r"@media \(min-width:761px\) \{(.*?)\n  \}", css, re.S)
        self.assertIsNotNone(m, "desktop header rules missing")
        self.assertIn("header { flex-wrap:nowrap; }", m.group(1))
        self.assertNotIn("text-overflow", m.group(1))   # the open guide's name is never cut; the bar slides to it
        self.assertIn(".hub-nav { min-width:0; flex-wrap:nowrap;", m.group(1))

    def test_one_footer_link_set(self):
        hub = seo.render_hub_page("books", self.dated)
        news = seo.render_newsletter_page()
        for page in (hub, news):
            foot = page[page.rindex("<footer"):]
            for href in ('href="../venues/"', 'href="../newsletter/"', 'href="../feed.xml"', 'href="../events.ics"'):
                self.assertIn(href, foot)

    def test_styled_hub_has_no_contradicting_generic_count(self):
        dated = _dated({"Comedy Cellar": [(f"Stand-Up Night {i}", _day_at(1 + i % 5, 20), {}) for i in range(5)]})
        page = seo.render_hub_page("comedy", dated)
        self.assertNotRegex(page, r'class="count">[^<]*upcoming listings')


class OldGuideUrlsRedirect(unittest.TestCase):
    """/weekend/, /weekdays/ and the weekend/weekday guides were folded into /highlights/ (as in Boston)."""

    def test_old_urls_forward_to_highlights(self):
        for slug in ("event-highlights", "weekend", "weekdays", "weekend-guide", "weekday-guide"):
            self.assertEqual(seo.HUB_REDIRECTS[slug], "highlights")
            self.assertNotIn(slug, seo.HUBS)
        page = seo.render_redirect_page("highlights", "https://nycfunevents.com")
        self.assertIn('location.replace("../highlights/"', page)
        self.assertEqual(seo.HUBS["highlights"]["style"], "highlights")

    def test_retired_hubs_are_real_301s_not_noindex_stubs(self):
        """Search Console listed the stub pages under "Excluded by noindex"; _redirects 301s them instead."""
        rules = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_redirects")).read()
        slugs = set(seo.redirected_slugs())
        for old, new in seo.HUB_REDIRECTS.items():
            if "#" in new:  # a fragment can't ride a server redirect: that one stays a stub page
                continue
            self.assertIn(old, slugs)
            self.assertRegex(rules, rf"(?m)^/{old}/ /{new}/ 301$")

    def test_no_stub_page_is_written_for_a_301(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.object(seo, "HUBS", {}), \
                mock.patch("theater_deals.refresh"):
            seo.write_seo_files(d, {}, 0, 0, site_url="https://nycfunevents.com", venues={})
            for slug in ("weekend", "weekdays", "weekend-guide", "weekday-guide", "comedy-nyc"):
                self.assertFalse(os.path.exists(os.path.join(d, slug)), slug)
            self.assertTrue(os.path.exists(os.path.join(d, "christmas-markets-nyc", "index.html")))

    def test_page_copies_and_fragments_are_noindex(self):
        headers = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_headers")).read()
        for path in ("/events", "/events.html", "/deferred_days_*", "/sanfrancisco/deferred_days_*"):
            self.assertRegex(headers, rf"(?m)^{re.escape(path)}\n  X-Robots-Tag: noindex$")

    def test_sitemap_has_highlights_not_the_old_urls(self):
        sm = seo.build_sitemap(site_url="https://nycfunevents.com")
        for slug in ("event-highlights", "weekend", "weekdays", "weekend-guide", "weekday-guide"):
            self.assertNotIn(f"<loc>https://nycfunevents.com/{slug}/</loc>", sm)
        self.assertIn("<loc>https://nycfunevents.com/highlights/</loc>", sm)
        self.assertIn("<loc>https://nycfunevents.com/this-weekend/</loc>", sm)


class CampsDatesOnPhones(unittest.TestCase):
    def test_date_rows_stack_under_560px(self):
        m = re.search(r"@media \(max-width: 560px\) \{(.*?)\n  \}", camps_hub._CAMPS_CSS, re.S)
        self.assertIsNotNone(m)
        self.assertIn(".camp-date-list li { grid-template-columns: minmax(0, 1fr)", m.group(1))
        self.assertIn("white-space: normal", m.group(1))


class OneSiteName(unittest.TestCase):
    def test_schedule_page_and_homepage_footer_say_nyc_fun_events(self):
        with open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8") as f:
            sched = f.read()
        self.assertNotRegex(sched, r"NYC Events(?!\w)")
        self.assertIn('class="brand" href="../">NYC Fun Events<', sched)
        with open(os.path.join(ROOT, "template.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("<p>NYC Events ·", src)
        self.assertNotIn("Add NYC Events to your home screen", src)

    def test_homepage_theme_pills_are_tappable_on_phones(self):
        with open(os.path.join(ROOT, "template.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertRegex(src, r"\.theme-pill-btn \{\{ padding: 6px 8px; font-size: 13px; min-width: 32px; \}\}")


if __name__ == "__main__":
    unittest.main()
