"""Dated holiday themes recolor the skyline, and the site has real icon files."""
import json
import os
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import holiday_themes as H  # noqa: E402
import seo  # noqa: E402
import template as T  # noqa: E402


class HolidayCalendar(unittest.TestCase):
    def test_nyc_dates(self):
        cases = {date(2026, 11, 1): "marathon", date(2027, 11, 7): "marathon", date(2027, 6, 27): "pride",
                 date(2027, 6, 13): "prparade", date(2026, 11, 8): "diwali", date(2026, 11, 26): "thanksgiving",
                 date(2026, 12, 31): "newyearseve", date(2027, 3, 17): "stpatricks", date(2027, 7, 4): "july4"}
        for d, key in cases.items():
            self.assertEqual(H.holiday_on(d)["key"], key, d)
        self.assertIsNone(H.holiday_on(date(2026, 11, 4)))

    def test_no_boston_holidays_left(self):
        text = json.dumps([{k: v for k, v in h.items() if k in ("key", "label", "greeting")} for h in H.HOLIDAYS])
        for word in ("Boston", "Fenway", "Bunker", "Charles", "Patriots"):
            self.assertNotIn(word, text)

    def test_calendar_lists_each_holiday_day(self):
        cal = H.holiday_calendar(date(2026, 11, 4), 30)
        self.assertEqual(cal["2026-11-11"], "veterans")
        self.assertNotIn("2026-11-04", cal)


class HolidayCss(unittest.TestCase):
    def test_every_holiday_has_a_greeting_rule(self):
        css = H.holiday_theme_css()
        for h in H.HOLIDAYS:
            self.assertIn(f'.holiday-greeting[data-for="{h["key"]}"]', css)

    def test_palette_holidays_recolor_the_skyline(self):
        css = H.holiday_theme_css()
        self.assertRegex(css, r'\[data-theme="diwali"\] \.banner-svg-wrap \{ --sky1: #0b0420;')

    def test_css_braces_balance(self):
        css = H.holiday_theme_css()
        self.assertEqual(css.count("{"), css.count("}"))

    def test_holiday_banners_exist_and_linked(self):
        holidays = ["diwali", "veterans", "thanksgiving", "blackfriday", "cybermonday", "hanukkah", "christmas", "newyearseve", "newyear"]
        css = H.holiday_theme_css()
        for key in holidays:
            b_url = H.banner_url(H._BY_KEY[key])
            self.assertIsNotNone(b_url, f"Missing banner URL for {key}")
            full_path = os.path.join(ROOT, b_url)
            self.assertTrue(os.path.exists(full_path), f"Missing banner file: {full_path}")
            self.assertGreater(os.path.getsize(full_path), 5000, f"Banner file too small: {full_path}")
            self.assertIn(f'[data-theme="{key}"] .banner', css)

    def test_holiday_without_a_photo_keeps_the_skyline(self):
        self.assertIsNone(H.banner_url(H._BY_KEY["mlk"]))
        self.assertNotIn('[data-theme="mlk"] .banner-svg-wrap { display: none', H.holiday_theme_css())

    def test_every_holiday_keeps_the_everyday_banner_height(self):
        self.assertNotRegex(H.holiday_theme_css(), r"\.banner \{[^}]*min-height")

    def test_phone_greetings_fit_beside_the_buttons(self):
        for h in H.HOLIDAYS:
            self.assertLessEqual(len(H.short_greeting(h)), 32, h["key"])
            self.assertGreaterEqual(len(H.short_greeting(h)), 5, h["key"])

    def test_thanksgiving_banner_position_override(self):
        import re
        css = H.holiday_theme_css()
        tg = H._BY_KEY["thanksgiving"]
        pos = re.escape(tg["banner_pos"])
        pos_mobile = re.escape(tg["banner_pos_mobile"])
        self.assertRegex(css, rf'\[data-theme="thanksgiving"\] \.banner \{{[^}}]*background-position: {pos};')
        if os.path.exists(os.path.join(H._ROOT, "static/holidays/thanksgiving_mobile.jpg")):
            self.assertRegex(css, r'@media \(max-width: 860px\) \{ \[data-theme="thanksgiving"\] \.banner \{ background-image: .*thanksgiving_mobile\.webp.*background-position: ' + pos_mobile + r'; \} \}')
        else:
            self.assertRegex(css, rf'@media \(max-width: 860px\) \{{ \[data-theme="thanksgiving"\] \.banner \{{ background-position: {pos_mobile}; \}} \}}')


class HolidayPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        when = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
        cls.html = T.render_page({"generated_at": when, "venues": [
            {"venue": "Rockwood", "url": "https://r.example/", "error": None,
             "events": [{"name": "Folk Night", "date": when, "venue": "Rockwood", "url": "https://r.example/1", "category": "music"}]}]})

    def test_skyline_colors_are_variables_with_the_usual_defaults(self):
        self.assertIn("stop-color: var(--sky1, #0c0926)", self.html)
        self.assertIn("stop-color: var(--water1, #142852)", self.html)

    def test_calendar_and_theme_choice_reach_the_page(self):
        self.assertIn("var HOLIDAY_CALENDAR = ", self.html)
        self.assertIn("var HOLIDAY_META = ", self.html)
        self.assertIn("id=\"theme-pill-holiday\"", self.html)
        self.assertIn("if (holiday) return (pickedOn === today && stored) ? stored : holiday;", self.html)
        self.assertIn("const VALID_THEMES = BASE_THEMES.concat(HOLIDAY_KEYS);", self.html)

    def test_a_pick_lasts_the_day_so_the_next_holiday_still_shows(self):
        self.assertIn("localStorage.setItem(THEME_MANUAL_KEY, localISODate(new Date()))", self.html)

    def test_greetings_rendered(self):
        self.assertEqual(self.html.count('class="holiday-greeting"'), len(H.HOLIDAYS))
        self.assertIn('data-for="thanksgiving" data-lines="2"', self.html)
        self.assertIn("Happy Thanksgiving, New York!", self.html)
        self.assertIn("Macy&#x27;s Parade moved to Saturday", self.html)

    def test_mobile_banner_and_view_bar_layout(self):
        # Add Event sits in the top-right banner-theme-slot; Refresh link is gone
        slot_start = self.html.index('class="banner-theme-slot"')
        meta_start = self.html.index('class="banner-meta-pill"')
        self.assertIn('id="btn-open-submit-modal"', self.html[slot_start:meta_start])
        self.assertNotIn('?refresh=1', self.html)
        # Map venue count sits in the map header rather than crowding .view-actions
        map_header_start = self.html.index('class="map-header-title"')
        self.assertIn('id="map-venue-stat"', self.html[map_header_start:map_header_start + 350])


class Icons(unittest.TestCase):
    def test_files_exist(self):
        for name in ("favicon.ico", "favicon.svg", "apple-touch-icon.png", "logo-192.png", "logo-512.png", "site.webmanifest"):
            self.assertTrue(os.path.getsize(os.path.join(ROOT, name)) > 100, name)

    def test_every_page_links_real_icons(self):
        head = seo.build_seo_meta_tags(site_url="https://behlv10.github.io/nyc_events")
        self.assertIn('href="https://behlv10.github.io/nyc_events/favicon.ico"', head)
        self.assertIn('rel="apple-touch-icon"', head)
        self.assertIn('rel="manifest"', head)
        self.assertNotIn("data:image/svg", open(os.path.join(ROOT, "template.py"), encoding="utf-8").read())

    def test_manifest_paths_stay_under_the_project_path(self):
        m = json.load(open(os.path.join(ROOT, "site.webmanifest"), encoding="utf-8"))
        self.assertEqual(m["start_url"], "./")
        self.assertFalse([i for i in m["icons"] if i["src"].startswith("/")])


class FeedNote(unittest.TestCase):
    """The My Feed and New Year's Eve note takes the greeting's place from Dec 26, 2026 through Jan 1, 2027, then ends by itself."""

    def test_built_through_new_years_day_only(self):
        for d in (date(2026, 12, 26), date(2027, 1, 1)):
            self.assertIn('href="/feed/"', H.feed_note_html(d))
            self.assertIn('href="/new-years-eve/"', H.feed_note_html(d))
        self.assertEqual(H.feed_note_html(date(2027, 1, 2)), "")

    def test_page_checks_the_visitors_date(self):
        self.assertIn(">= '2026-12-26'", H.feed_note_js())
        self.assertIn("<= '2027-01-01'", H.feed_note_js())

    def test_new_years_eve_keeps_its_greeting(self):
        from html import escape
        self.assertIn(escape(H._BY_KEY["newyearseve"]["greeting"]), H.feed_note_html(date(2026, 12, 31)))
        self.assertIn('[data-theme="newyearseve"] .feed-note-hello', H.holiday_theme_css())


if __name__ == "__main__":
    unittest.main()
