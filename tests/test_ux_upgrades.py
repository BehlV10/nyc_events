"""The December 2026 page upgrades: guides on the shared layout, stars everywhere, offline schedule, topic rules."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import carousel_images  # noqa: E402
import comedy_hub  # noqa: E402
import guide_hubs  # noqa: E402
import not_found  # noqa: E402
import seo  # noqa: E402
import venue_pages  # noqa: E402
from scrapers import EASTERN, is_placeholder_or_closed_event  # noqa: E402
from template import group_by_date, render_page  # noqa: E402


def _at(days, hour):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def _payload(rows):
    evs = [{"name": n, "venue": v, "category": c, "date": _at(d, h).isoformat(), "url": f"https://x.com/{i}", **more}
           for i, (n, v, c, d, h, more) in enumerate(rows)]
    return {"venues": [{"venue": "Feed", "url": "https://x.com", "events": evs}]}


class TopicRules(unittest.TestCase):
    def test_closure_notices_arent_events(self):
        for t in ("Closing: Christmas 2026", "Christmas Eve (Holiday Hours)", "New Year's Eve: Early Closing",
                  "Christmas Day - CLOSED (except Huntington)", "NYU Closed for Winter Recess", "OS NYC Closed",
                  "Poly Munch Postponed due to weather", "Cat and Mouse Comedy Show cancelled"):
            self.assertTrue(is_placeholder_or_closed_event(t), t)
        for t in ("Behind Closed Doors: A Speakeasy Dinner", "Closing Reception for Nature In Absentia", "Eyes Wide Closed",
                  "ETERNIA Closing: Sasha, DJ Vibe", "Winter Recess Cabaret", "Office Hours: Dubinsurgent"):
            self.assertFalse(is_placeholder_or_closed_event(t), t)

    def test_topics_leave_out_lookalikes(self):
        no = (("goth", "Christmas Day Buffet", "community", "In a gothic hall"), ("classical", "Harlem Globetrotters", "music", ""),
              ("classical", "Live Salsa Orchestra & Dance Party", "clubbing", ""), ("art", "Yoga | City Island Gallery", "art", ""),
              ("talks", "Figure Drawing at Salon on Kingston", "art", ""), ("metal", "TALK I Magic in Metal: the Art of Bronze", "music", ""),
              ("fitness", "Lightscape at the Botanic Garden", "outdoors", ""))
        for niche, name, cat, desc in no:
            self.assertFalse(seo.matches_niche(niche, {"name": name, "category": cat, "description": desc}), (niche, name))
        yes = (("goth", "Love + evoL: Darkwave", "music"), ("classical", "New York Philharmonic", "music"), ("fitness", "Mt Beacon Sunrise Hike", "outdoors"))
        for niche, name, cat in yes:
            self.assertTrue(seo.matches_niche(niche, {"name": name, "category": cat}), (niche, name))

    def test_keywords_match_whole_words(self):
        self.assertTrue(seo._word_match(("5k",), "wednesday 5k run"))
        self.assertFalse(seo._word_match(("5k",), "$25k cash drawing"))


class Guides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = [(f"Free Show {i}", "Elsewhere", "music", 1, 19, {"price": "Free", "address": "599 Johnson Ave, Brooklyn, NY 11237"}) for i in range(4)]
        cls.dated = group_by_date(_payload(rows)["venues"])
        cls.dated = cls.dated[0] if isinstance(cls.dated, tuple) else cls.dated
        cls.html = seo.render_hub_page("free", cls.dated)

    def test_every_plain_guide_has_the_shared_layout(self):
        self.assertGreaterEqual(len(guide_hubs.SPECS), 27)
        for slug in guide_hubs.SPECS:
            self.assertIn(slug, comedy_hub.PROFILES)
            self.assertEqual(seo.HUBS[slug]["style"], slug)

    def test_menu_star_and_related(self):
        for part in ('id="hub-more"', 'class="ev-star"', 'aria-label="Keep exploring"', "skip-link", "prefers-reduced-motion"):
            self.assertIn(part, self.html)

    def test_star_key_matches_the_calendar(self):
        """hub_theme's script saves day|epoch|title; the calendar's eventKey builds the same from its card."""
        stars = [json.loads(unescape(m)) for m in re.findall(r'data-star="(\[&quot;[^"]+)"', self.html)]
        title, epoch, venue, url, day = stars[0]
        page = render_page(_payload([("Free Show 0", "Elsewhere", "music", 1, 19, {"address": "599 Johnson Ave, Brooklyn, NY 11237"})]))
        page = page[0] if isinstance(page, tuple) else page
        self.assertIn(f'data-epoch="{epoch}"', page)
        self.assertIn(f'data-date="{day}"', page)

    def test_more_menu_links_exist(self):
        have = set(seo.HUBS) | {"neighborhoods", "feed", "venues", "classes", "exhibitions", "free-museum-days", "summer-camps", "new-years-eve", "michelin", ""}
        for slug in re.findall(r'href="\.\./([\w-]*)/?"', guide_hubs.more_menu_html("../")):
            self.assertIn(slug, have)


class SmallPages(unittest.TestCase):
    def test_venue_kinds(self):
        kinds = {k: rx for k, _l, rx in venue_pages._KIND_GROUPS}
        self.assertTrue(kinds["comedy"].search("Comedy club") and kinds["bar"].search("Bar & music venue") and kinds["music"].search("Bar & music venue"))
        self.assertFalse(kinds["bar"].search("Barn") or kinds["club"].search("Comedy club"))

    def test_not_found_has_search_and_event_help(self):
        html = not_found.render("Site", ["comedy"], [("/comedy/", "Comedy")])
        for part in ('role="search"', "/#q=", "This event is over", "fetch('/venues/')"):
            self.assertIn(part, html)

    def test_schedule_page_and_worker(self):
        page = open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8").read()
        self.assertIn("nyc_schedule_events", page)
        self.assertIn(r"replace(/;/g, '\\;')", page)
        sw = open(os.path.join(ROOT, "sw.js"), encoding="utf-8").read()
        self.assertIn("mode !== 'navigate'", sw)   # everything but page loads is left alone


class CarouselPictures(unittest.TestCase):
    def test_shrink_and_localize(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (2400, 1800), (200, 40, 40)).save(buf, "PNG")
        small = carousel_images.shrink(buf.getvalue())
        with Image.open(io.BytesIO(small)) as im:
            self.assertEqual((im.format, im.size), ("WEBP", (520, 320)))
        tall = Image.new("RGB", (600, 1200), (0, 0, 200))
        tall.paste((255, 255, 255), (0, 100, 600, 300))   # a face near the top
        buf = io.BytesIO()
        tall.save(buf, "PNG")
        with Image.open(io.BytesIO(carousel_images.shrink(buf.getvalue(), top=True))) as im:
            self.assertEqual(im.size, (520, 320))
            self.assertGreater(im.convert("RGB").getpixel((120, 30))[0], 200)
        self.assertIsNone(carousel_images.shrink(b"<html>not a picture</html>"))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "music"))
            page = os.path.join(d, "music", "index.html")
            card = '<a class="ch-feat-media" href="#"><img src="https://a.com/{}.jpg?x=1&amp;y=2" alt=""></a>'
            with open(page, "w") as f:
                f.write(card.format("good") + card.format("bad"))
            real = carousel_images._fetch
            carousel_images._fetch = lambda u, p, dl: "good" in u and bool(open(p, "wb").write(small))
            try:
                used = carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            html = open(page).read()
            self.assertEqual(len(used), 1)
            self.assertRegex(html, r'src="\.\./carousel/[0-9a-f]{16}\.webp"')
            self.assertIn('src="https://a.com/bad.jpg?x=1&amp;y=2"', html)

    def test_only_a_large_picture_may_lead_the_picks(self):
        """A 150-pixel logo stretched across the page led Boston's picks when they first got large photos (Dec 31, 2026)."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "index.html"), "w") as f:
                f.write('<li data-img="https://a.com/logo.jpg"></li><li data-img="https://a.com/photo.jpg"></li><li data-img="https://a.com/broken.jpg"></li>')

            def fetch(url, path, deadline):
                if "broken" in url:
                    return bool(open(path, "wb").write(b"x"))
                Image.new("RGB", (150, 90) if "logo" in url else (520, 320)).save(path, "WEBP")
                return True

            real = carousel_images._fetch
            carousel_images._fetch = fetch
            try:
                carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            html = open(os.path.join(d, "index.html")).read()
            self.assertEqual([' data-wide="1"' in li for li in html.split("<li")[1:]], [False, True, False])

    def test_the_home_page_picks_get_small_copies_too(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("index.html", "deferred_days_1.html"):
                with open(os.path.join(d, name), "w") as f:
                    f.write('<li data-img="https://a.com/good.jpg?x=1&amp;y=2"></li><li data-img="https://a.com/bad.jpg"></li>')
            real = carousel_images._fetch
            carousel_images._fetch = lambda u, p, dl: "good" in u and bool(open(p, "wb").write(b"x"))
            try:
                carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            for name in ("index.html", "deferred_days_1.html"):
                html = open(os.path.join(d, name)).read()
                self.assertRegex(html, r'data-img="carousel/[0-9a-f]{16}-top\.webp"')
                self.assertIn('data-img="https://a.com/bad.jpg"', html)


class FreeMeansFree(unittest.TestCase):
    def test_words_that_ask_for_money(self):
        from template import _free_kind

        def kind(name, desc="", price="Free", url="https://x.com/1"):
            return _free_kind({"name": name, "description": desc, "price": price, "url": url})
        meet = "https://www.meetup.com/x/events/1/"
        for name, desc, url in (("Open mic Thursdays", "$5 for 5 minutes", meet), ("$1/3 NLH Game @ LIC!", "", meet), ("$30 AYCE Pastagasm @ PARM", "", meet),
                                ("Bilingual Comedy", "To buy tickets to this event, you must use this link!", meet), ("Dim Sum Brunch at Hutong", "", meet),
                                ("El Maldito Brunch", "with a $44.99 brunch and unlimited mimosas", "https://eventbrite.com/e/1")):
            self.assertIsNone(kind(name, desc, url=url), name)
        self.assertEqual(kind("Ladies' Mic", "Free with $5 purchase from the bar"), "catch")
        for name, desc in (("Trivia Night", "$3 chicken tacos and $10 margaritas"), ("Small Works: $100 & Under", ""), ("$1 Book Sale", ""),
                           ("Founders Meetup", "We back founders with $100K-$2M"), ("Free Christmas Dinner", "")):
            self.assertEqual(kind(name, desc, url=meet if "Dinner" in name else "https://x.com/1"), "free", name)


class HomeTopBar(unittest.TestCase):
    def test_menu_bar_and_phone_labels(self):
        page = render_page(_payload([("Show", "Elsewhere", "music", 1, 19, {})]))
        page = page[0] if isinstance(page, tuple) else page
        for part in ('id="home-nav"', 'popovertarget="hub-more"', '<span class="only-phone">Weekend</span>', ".bucket-more[hidden]"):
            self.assertIn(part, page)
        self.assertLess(page.index('id="home-nav"'), page.index('class="banner"'))


class FilmStaysOnFilm(unittest.TestCase):
    def test_a_chain_cinema_showtime_isnt_an_event(self):
        import template

        self.assertTrue(template._CINEMA_CHAIN_RE.search("AMC Lincoln Square 13"))
        self.assertFalse(template._CINEMA_CHAIN_RE.search("Lincoln Center"))


class DesktopRowsTest(unittest.TestCase):
    """Computers: two rows of buttons, the rest in a View menu, and the map beside the first day."""
    def test_view_menu_holds_the_sorting_buttons(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertIn("move(document.querySelector('main > .view-switch-bar'), uxViewMenu);", src)

    def test_map_row_follows_the_filter_tags(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertIn("grid-column:2; grid-row:3 / span 400;", src)
        self.assertIn(".tag-row:not([hidden]) ~ #map-view-wrapper { grid-row-start:4; }", src)


class UpcomingFirstTest(unittest.TestCase):
    """The first ten in each category are still to come; what started over 30 minutes ago waits behind the button."""
    def test_lead_picks_upcoming_and_fills_with_the_latest_started(self):
        import json
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        js = src[src.index("    const UX_LIMIT = 10;"):src.index("    function uxLimitBucket(")]
        run = """
const now = Date.now() / 1000, card = m => ({ m, dataset: m === null ? {} : { epoch: String(now + m * 60) } });
const pick = ms => { const l = ms.map(card), s = uxLead(l); return l.filter(c => s.has(c)).map(c => c.m); };
const soon = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120];
const out = [pick([-100, -60, -10, ...soon]), pick([-100, -60, -45, 10, 20, 30, 40, 50, 60, 70, 80])];
showPastToday = true; out.push(pick([-100, -60, ...soon])); console.log(JSON.stringify(out));
"""
        r = subprocess.run([node, "-e", "let showPastToday = false;" + js + run], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        mixed, few_left, asked_for_earlier = json.loads(r.stdout)
        self.assertEqual(mixed, [-10, 10, 20, 30, 40, 50, 60, 70, 80, 90])          # just started still counts
        self.assertEqual(few_left, [-60, -45, 10, 20, 30, 40, 50, 60, 70, 80])      # latest started fill the gap
        self.assertEqual(asked_for_earlier[:2], [-100, -60])                        # "Show them" shows them


class DefaultAreaTest(unittest.TestCase):
    def test_opens_on_every_borough_but_builds_in_only_manhattan(self):
        import template
        self.assertEqual(template.DEFAULT_VIEW_CITIES, template.DEFAULT_CITIES)
        self.assertEqual(template.INLINE_CITIES, ("manhattan",))   # keeps index.html small


class ReviewFixesTest(unittest.TestCase):
    def test_boardgames_is_found_as_board_games(self):
        """"Boardgames at The Hugh" came up for "boardgame" but not for "board game"."""
        import ux_home
        for text in ("Boardgames", "board games", "Board-Games"):
            self.assertEqual(ux_home.words(text), ["board", "games"])
        self.assertEqual(ux_home.words("Skateboard games"), ["skateboard", "games"])
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js = re.search(r"function uxWords\(text\) \{.*?\n    \}", ux_home.HOME_JS, re.S).group(0)
        out = subprocess.run([node, "-e", js + "console.log(JSON.stringify(['Boardgames at The Hugh', 'boardgame'].map(uxWords)))"],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [ux_home.words("Boardgames at The Hugh"), ["board", "game"]])

    def test_a_meetup_is_found_by_its_group(self):
        """Light Game Night never says "board game"; its group, meetup.com/boardgames-boston, does."""
        import ux_home
        url = "https://www.meetup.com/boardgames-boston/events/315167947/"
        self.assertEqual(ux_home.meetup_group_name({"url": url}), "boardgames boston")
        self.assertEqual(ux_home.meetup_group_name({"url": "https://x.com/1", "_alt_sources": [{"url": url}]}), "boardgames boston")
        self.assertEqual(ux_home.meetup_group_name({"url": "https://www.meetup.com/find/?keywords=games"}), "")
        self.assertEqual(ux_home.meetup_group_name({}), "")
        rows = [("Light Night", "Main Lobby", "music", 2, 19, {"url": url, "address": "325 Broadway, New York, NY 10007"})]
        files = dict(render_page(_payload(rows), split_deferred=True)[1])
        words = {line.split("\t")[0] for line in files["search_index.txt"].split("\n")[1:]}
        self.assertIn("board", words)

    def test_search_index_carries_area_and_category(self):
        files = dict(render_page(_payload([("Blue Note Trio", "Blue Note", "music", 2, 20, {})]), split_deferred=True)[1])
        words = {line.split("\t")[0] for line in files["search_index.txt"].split("\n")[1:]}
        self.assertTrue({":b-music-nightlife"} <= words, sorted(w for w in words if w.startswith(":")))
        self.assertTrue(any(w.startswith(":c-") for w in words))

    def test_panel_map_draws_its_own_pin(self):
        """OpenStreetMap's embedded map took the dark filter as a whole, so its pin went dark green on a dark map."""
        js, css = __import__("event_panel").JS, __import__("event_panel").CSS
        self.assertNotIn("export/embed.html", js)
        self.assertIn("className: 'ev-pin'", js)
        self.assertIn('.ev-map .leaflet-tile-pane { filter:', css)   # only the streets are darkened
        self.assertNotRegex(css, r'\.ev-map \{ filter:')

    def test_swiping_the_sheet_down_closes_it(self):
        for js, css in ((__import__("ux_home").HOME_JS, __import__("ux_home").HOME_CSS), (__import__("event_panel").script(), __import__("event_panel").CSS)):
            self.assertEqual(js.count("function evSwipeClose("), 1)
            self.assertRegex(js, r"evSwipeClose\((?:box|uxPanel)\);")
            self.assertIn("box.scrollTop <= 0", js)   # further down the sheet, the finger scrolls
            self.assertIn(".ev-top::before", css)

    def test_no_button_for_zero_started_events_and_city_time(self):
        import hub_theme
        import ux_home
        self.assertIn("if (hiddenLive) moreLive();", ux_home.HOME_JS)
        self.assertNotIn(".getHours()", ux_home.HOME_JS)
        self.assertNotIn("hour12: false", ux_home.HOME_JS)
        self.assertIn("'T17:00:00Z'", hub_theme.SITE_JS)   # noon in New York, the same date in the city from anywhere

    def test_schedule_links_work_from_any_address_offline(self):
        with open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8") as f:
            self.assertNotIn("../#", f.read())


class SortAndHoursTest(unittest.TestCase):
    def setUp(self):
        import ux_home
        self.js = ux_home.HOME_JS

    def test_distance_buttons_are_on_the_page(self):
        self.assertIn("['btn-simple-view', 'btn-near-me', 'btn-drop-pin', 'btn-view-map'].forEach(id => move(uxEl(id), quick));", self.js)

    def test_filters_stay_open_and_hours_do_not_change_the_order(self):
        self.assertNotIn("uxSheet.addEventListener('click'", self.js)
        self.assertNotIn("uxByTime = true;", self.js)


class ShowMoreTest(unittest.TestCase):
    def test_opens_once_and_holds_the_scroll_position(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertNotIn("Show fewer", src)
        self.assertIn("window.scrollBy({ top: last.getBoundingClientRect().top - top, behavior: 'instant' });", src)


class EventPanelTest(unittest.TestCase):
    """A card opens its details in a panel; the ticket link leads it, and modified clicks go straight to the site."""
    SRC = open(os.path.join(os.path.dirname(__file__), "..", "event_panel.py"), encoding="utf-8").read()
    HOME = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()

    def test_ticket_link_comes_before_the_other_buttons(self):
        acts = self.SRC[self.SRC.index('<div class="ev-acts">'):]
        self.assertLess(acts.index('class="ev-go"'), acts.index('data-act="save"'))

    def test_new_tab_clicks_and_card_buttons_skip_the_panel(self):
        self.assertIn("e.metaKey || e.ctrlKey || e.shiftKey || e.altKey", self.SRC)
        self.assertIn("e.target.closest('a, button, input, label')", self.SRC)

    def test_back_button_closes_it(self):
        self.assertIn("window.addEventListener('popstate'", self.SRC)

    def test_share_sends_the_organizers_link(self):
        """Our page only when the link isn't about this one event (data-sp)."""
        import event_panel
        import neighborhood_pages
        import ux_home
        self.assertIn("ev.url && !(own && ev.sharePage) ? ev.url : own", event_panel.JS)
        self.assertIn("sharePage: !!li.dataset.sp", ux_home.HOME_JS)
        self.assertIn(("sp", "sp"), neighborhood_pages._ROW_DATA)

    def test_the_home_page_uses_the_shared_panel(self):
        import event_panel
        import ux_home
        self.assertEqual(ux_home.HOME_JS.count("function eventPanel(host)"), 1)
        self.assertIn(event_panel.CSS, ux_home.HOME_CSS)
        self.assertNotIn("showModal", self.HOME)   # no second copy
        self.assertIn("eventPanel({", self.HOME)

    def test_cards_name_the_event_page_the_panel_reads(self):
        import event_pages
        import template as T
        from datetime import datetime, timedelta, timezone
        when = (datetime.now(event_pages.EASTERN) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
        ev = {"name": "Panel Test Trio", "date": when.astimezone(timezone.utc).isoformat(), "venue": "Mezzrow",
              "url": "https://x.example/e/1", "category": "music", "image": "https://x.example/a.jpg"}
        data = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "venues": [{"venue": "Mezzrow", "url": "https://x.example/", "error": None, "events": [ev]}]}
        html, files = T.render_page(data, split_deferred=True)
        html += "".join(body for _, body in files)
        self.assertIn(f'data-e="{event_pages.event_slug(ev)}" data-pic="1"', html)

    def test_top_row_filters_get_no_tag_on_computers(self):
        self.assertIn("if (!wide && freeOnlyChk && freeOnlyChk.checked) add('Free'", self.HOME)
        self.assertNotIn("uxSaveArea(); });\n      }\n      if (activeSubarea", self.HOME)


class CategoryTagTest(unittest.TestCase):
    """The tag above the list names only what differs from the usual categories, some of which start unchecked."""

    @classmethod
    def setUpClass(cls):
        import scrapers
        import template
        import ux_home
        js = ux_home.HOME_JS
        cls.fns = js[js.index("function uxCatLabel("):js.index("function uxTags()")]
        cls.names = [b for b, _ in scrapers.CATEGORY_BUCKETS]
        cls.off = sorted(template.DEFAULT_UNCHECKED_BUCKETS)

    def _run(self, expr, unchecked):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        boxes = [{"value": n, "checked": n not in unchecked} for n in self.names]
        src = f"""const usualOff = new Set({json.dumps(self.off)}), boxes = {json.dumps(boxes)};
const isUsual = b => !usualOff.has(b.value);
{self.fns}
console.log(JSON.stringify({expr}));"""
        done = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def _label(self, unchecked):
        return self._run("uxCatLabel(boxes, isUsual)", unchecked)

    def test_no_tag_for_the_usual_categories(self):
        self.assertTrue(self.off)
        self.assertEqual(self._label(self.off), "")

    def test_label_counts_only_the_changes(self):
        without_kids = [c for c in self.off if c != "Kids & Family"]
        self.assertEqual(self._label(self.off + ["Community"]), "Community hidden")
        self.assertEqual(self._label(self.off + ["Community", "Stage"]), "2 categories hidden")
        self.assertEqual(self._label(without_kids), "Kids & Family shown")
        self.assertEqual(self._label(self.off[2:]), "2 extra categories shown")
        self.assertEqual(self._label(without_kids + ["Community"]), "Kids & Family shown, Community hidden")
        self.assertEqual(self._label([]), "All categories shown")
        self.assertEqual(self._label(self.names), "All categories hidden")
        self.assertEqual(self._label([n for n in self.names if n != "Stage"]), "Stage")

    def test_saved_choice_holds_only_the_changes(self):
        without_kids = [c for c in self.off if c != "Kids & Family"]
        self.assertEqual(self._run("uxCatChanges(boxes, isUsual)", without_kids + ["Community"]),
                         {"v": 2, "on": ["Kids & Family"], "off": ["Community"]})

    def test_older_saved_choice_follows_tech_becoming_a_usual_category(self):
        def off(saved, names):
            return self._run(f"Array.from(uxSavedOff({json.dumps(saved)}, new Set({json.dumps(names)}), boxes, isUsual))", [])
        tech = "Tech & Startups"
        self.assertNotIn(tech, off({}, self.off + [tech]))
        self.assertIn(tech, off({"v": 2}, [tech]))                              # hidden on purpose since
        self.assertIn(tech, off({}, [n for n in self.names if n != "Stage"]))   # only Stage was picked


class TopButtonsTest(unittest.TestCase):
    def test_computer_buttons_are_tight_enough_for_two_rows(self):
        """At 1280px the middle column is 716px (701 with a scrollbar): the eight buttons fit with these sizes."""
        import ux_home
        css = ux_home.HOME_CSS
        wide = css[css.index("@media (min-width:861px)"):]
        wide = wide[:wide.index("\n  }\n")]
        self.assertIn(".home-bar .week-nav, .home-bar .quick-row { gap:6px; }", wide)
        self.assertIn(".home-bar .quick-row > button, .view-menu-wrap > button { padding:0 8px; }", wide)


if __name__ == "__main__":
    unittest.main()
