"""Tests for the SEO layer, feeds, curator, themes, and the ported Boston scripts."""

import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (BASE_DIR, os.path.join(BASE_DIR, "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import scrapers  # noqa: E402
import seo  # noqa: E402
import template  # noqa: E402
from export_feeds import _ics_fold, build_ics, build_rss  # noqa: E402
from scrapers import EASTERN  # noqa: E402


def _at(days, hour, minute=0):
    d = (datetime.now(EASTERN) + timedelta(days=days)).date()
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)


def _ev(name, t, venue="Elsewhere Brooklyn", category="music", **kw):
    e = {"name": name, "venue": venue, "_source_venue": kw.pop("source", venue), "category": category,
         "_time": t, "date": t.astimezone(timezone.utc).isoformat(), "url": kw.pop("url", f"https://x.com/{abs(hash(name))}")}
    e.update(kw)
    return e


def _dated(events):
    by = {}
    for e in events:
        by.setdefault(e["_time"].date(), []).append(e)
    return sorted(by.items())


class TestSiteUrl(unittest.TestCase):
    def test_cname_then_env_then_github_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(seo, "ROOT", tmp), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SITE_URL", None)
                self.assertEqual(seo.get_site_url(), "https://behlv10.github.io/nyc_events")
                with patch.dict(os.environ, {"SITE_URL": "https://preview.example/"}):
                    self.assertEqual(seo.get_site_url(), "https://preview.example")
                with open(os.path.join(tmp, "CNAME"), "w") as f:
                    f.write("nycevents.example\n")
                with patch.dict(os.environ, {"SITE_URL": "https://preview.example"}):
                    self.assertEqual(seo.get_site_url(), "https://nycevents.example")

    def test_meta_tags_follow_site_url(self):
        tags = seo.build_seo_meta_tags(title="T & U", description="D", path="comedy-nyc/",
                                       image_path="og-comedy-nyc.jpg", site_url="https://nycevents.example")
        self.assertIn('<link rel="canonical" href="https://nycevents.example/comedy-nyc/">', tags)
        self.assertRegex(tags, r'content="https://nycevents\.example/og-comedy-nyc\.jpg(?:\?v=\d+)?"')
        self.assertIn("<title>T &amp; U</title>", tags)

    def test_crawler_files(self):
        site = "https://nycevents.example"
        paths = seo.guide_paths()
        hubs = [s for s in seo.HUBS if not seo.HUBS[s].get("canonical")]  # aliases point elsewhere (highlights is a hub)
        self.assertEqual(len(paths), 10 + len(hubs))  # home + hubs + newsletter + visitor guide + New Year's Eve + free museum days + exhibitions + michelin + privacy/terms/support
        self.assertIn("run-clubs/", paths)
        self.assertIn(f"Sitemap: {site}/sitemap.xml", seo.build_robots(site))
        self.assertIn(f"{site}/events.ics", seo.build_llms_txt(12345, 600, site))

    def test_robots_allows_search_crawlers_and_blocks_training_crawlers(self):
        from urllib.robotparser import RobotFileParser
        site = "https://nycevents.example"
        rp = RobotFileParser()
        rp.parse(seo.build_robots(site).splitlines())
        for bot in ("Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot", "Claude-User", "SomeBrowser"):
            self.assertTrue(rp.can_fetch(bot, f"{site}/comedy/"), bot)
        for bot in ("GPTBot", "ClaudeBot", "CCBot", "Google-Extended", "Applebot-Extended", "Bytespider"):
            self.assertFalse(rp.can_fetch(bot, f"{site}/comedy/"), bot)

    def test_robots_slows_shapbot_and_no_one_else(self):
        from urllib.robotparser import RobotFileParser
        site = "https://nycevents.example"
        text = seo.build_robots(site)
        self.assertIn("\n\nUser-agent: ShapBot\nAllow: /\nCrawl-delay: 30\n\n", text)
        self.assertEqual(text.count("Crawl-delay"), 1)
        rp = RobotFileParser()
        rp.parse(text.splitlines())
        rp.modified()  # crawl_delay() answers None until the file counts as read
        self.assertTrue(rp.can_fetch("ShapBot", f"{site}/comedy/"))
        self.assertEqual(rp.crawl_delay("ShapBot"), 30)
        for bot in ("Googlebot", "Bingbot", "PerplexityBot", "GPTBot", "SomeBrowser"):
            self.assertIsNone(rp.crawl_delay(bot), bot)

    def test_every_hub_output_is_gitignored(self):
        with open(os.path.join(BASE_DIR, ".gitignore")) as f:
            ignored = f.read()
        for slug in seo.HUBS:
            self.assertIn(f"/{slug}/", ignored, slug)


class TestStructuredData(unittest.TestCase):
    def test_event_schema_has_offset_start_and_offer(self):
        e = _ev("Boy Harsher", _at(2, 21), venue="Knockdown Center", price="$35", address="52-19 Flushing Ave, Maspeth, NY 11378")
        sch = seo.event_schema(e, "https://nycevents.example")
        start = datetime.fromisoformat(sch["startDate"])
        self.assertIsNotNone(start.tzinfo)
        self.assertEqual(start.hour, 21)
        self.assertEqual(sch["offers"]["price"], "35")
        self.assertEqual(sch["location"]["address"]["addressRegion"], "NY")

    def test_price_and_currency_go_together(self):
        cases = {
            "$35": ("35", "USD"), "$12.50": ("12.50", "USD"), "From $20": ("20", "USD"), "Tickets start at $17": ("17", "USD"),
            "$10-15": ("10", "USD"), "$10 – $15": ("10", "USD"), "$25+": ("25", "USD"), "$0-20": ("0", "USD"),
            "$1,250": ("1250", "USD"), "$950-$3,000": ("950", "USD"), "$187.89 - $185.10": ("185.10", "USD"),
            "$15 admission; $10 skate rental": ("15", "USD"), "$15; free for members": ("15", "USD"), "EUR 71.26": ("71.26", "EUR"),
            None: None, "": None, "$": None, "Prices Vary": None, "With museum admission": None, "Suggested donation $10": None,
            "$10 suggested donation": None, "Pay what you wish ($5-$25)": None, "$20 minimum": None, "$5 off": None, "$¥2000": None,
            "Free - $28.52": None, "Free / $10": None, "Free – $25": None, "No cover / $10": None, "$15 after 10 pm": None,
        }
        for text, want in cases.items():
            self.assertEqual(seo.price_and_currency(text), want, text)

    def test_offer_never_has_half_a_price(self):
        offer = lambda **kw: seo.event_offer(_ev("Boy Harsher", _at(2, 21), venue="Knockdown Center", **kw), "https://x.example/e/1")
        for price in ("Free", "Free with RSVP", "Free RSVP", "FREE (Suggested Donation $10)", "No Cover"):
            self.assertEqual((offer(price=price).get("price"), offer(price=price).get("priceCurrency")), ("0", "USD"), price)
        sold_out = offer(price="$40", sold_out=True)
        self.assertEqual((sold_out["price"], sold_out["priceCurrency"]), ("40", "USD"))
        self.assertTrue(sold_out["availability"].endswith("/SoldOut"))
        for price in (None, "Prices Vary", "$10 suggested donation", "Free - $28.52"):
            self.assertNotIn("price", offer(price=price))
            self.assertNotIn("priceCurrency", offer(price=price))

    def test_hub_filters(self):
        events = [
            _ev("Prospect Park Run Club", _at(1, 19), venue="Prospect Park", category="sports"),
            _ev("Bushwick Techno Night", _at(1, 23), venue="Bossa Nova Civic Club (1271 Myrtle Ave, Brooklyn)", category="clubbing"),
            _ev("Toddler Storytime", _at(1, 10), venue="Brooklyn Public Library", category="family"),
            _ev("Free Jazz in the Park", _at(1, 18), venue="Bryant Park", category="music", price="Free"),
        ]
        dated = _dated(events)
        names = lambda slug: [e["name"] for e in seo.hub_events(seo.HUBS[slug], dated)]
        self.assertEqual(names("run-clubs"), ["Prospect Park Run Club"])
        self.assertEqual(names("dance-parties"), ["Bushwick Techno Night"])
        self.assertIn("Free Jazz in the Park", names("free"))
        self.assertNotIn("Toddler Storytime", names("brooklyn"))

    def test_hub_page_renders_json_ld(self):
        dated = _dated([_ev("Comedy Cellar Showcase", _at(1, 20), venue="Comedy Cellar", category="comedy")])
        page = seo.render_hub_page("comedy", dated, "https://nycevents.example")
        blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
        self.assertEqual([b["@type"] for b in blocks], ["ItemList", "BreadcrumbList"])
        self.assertEqual(blocks[0]["itemListElement"][0]["item"]["name"], "Comedy Cellar Showcase")
        self.assertIn('href="https://nycevents.example/comedy/"', page)

    def test_schema_url_sanitizes_event_offer_and_exhibition_urls(self):
        import event_pages
        import exhibitions
        import sf_hubs

        site = "https://nycevents.example"
        raw = "https://www.nyctrivialist.com/venue/murphy’s-irish-pub-nyc"
        want = "https://www.nyctrivialist.com/venue/murphy%E2%80%99s-irish-pub-nyc"
        self.assertEqual(seo.schema_url(raw), want)
        self.assertEqual(seo.schema_url("  https://example.com/a b?q=1%202&p=50%  "), "https://example.com/a%20b?q=1%202&p=50%25")
        self.assertEqual(seo.schema_url("https://café.example/e"), "https://xn--caf-dma.example/e")

        e = _ev("Trivia Night", _at(2, 20), venue="Murphy's", price="$10", url=raw)
        sch = seo.event_schema(e, site)
        self.assertEqual((sch["url"], sch["offers"]["url"], sch["organizer"]["url"]), (want, want, want))
        sf_sch = sf_hubs._sf_event_schema(e, site)
        self.assertEqual((sf_sch["url"], sf_sch["offers"]["url"]), (want, want))

        for bad in (None, "", "/events/1", "www.example.com/show", "mailto:hi@example.com", "https://localhost/x", "https://a.com/x\ny"):
            self.assertIsNone(seo.schema_url(bad), bad)
            bad_ev = _ev("Show", _at(2, 20), venue="Bowery Ballroom", price="$20", url=bad)
            s = seo.event_schema(bad_ev, site)
            self.assertEqual((s["url"], s["offers"]["url"], s["organizer"]["url"]), (f"{site}/", f"{site}/", f"{site}/"), bad)
            self.assertNotIn("url", seo.event_offer(bad_ev, bad), bad)
            no_price = _ev("Open Mic", _at(2, 20), venue="Bowery Ballroom", price=None, url=bad)
            ep = event_pages._ld_events({"slug": "open-mic", "events": [no_price]}, site, "e/open-mic/")[0]
            self.assertEqual((ep["url"], ep["offers"]["url"]), (f"{site}/e/open-mic/", f"{site}/e/open-mic/"), bad)

        ld_html = exhibitions.json_ld([{"title": "Café Show", "venue": "MoMA", "url": raw}], site)
        data = json.loads(re.search(r"<script[^>]*>(.*?)</script>", ld_html, re.S).group(1))
        self.assertEqual(data["itemListElement"][0]["item"]["url"], want)


class TestFeeds(unittest.TestCase):
    def test_ics_uids_stable_and_lines_folded(self):
        events = [_ev("A very long event title " * 6, _at(2, 20), description="x" * 300)]
        first, second = build_ics(events, "https://nycevents.example"), build_ics(events, "https://nycevents.example")
        uid = lambda s: re.search(r"UID:(\S+)", s).group(1)
        self.assertEqual(uid(first), uid(second))
        self.assertTrue(all(len(line.encode()) <= 75 for line in first.split("\r\n")))
        self.assertRegex(first, r"DTSTART:\d{8}T\d{6}Z")
        parsed = scrapers._ical_events(first)
        self.assertEqual(len(parsed), 1)

    def test_fold_handles_multibyte(self):
        line = "SUMMARY:" + "é" * 80
        self.assertTrue(all(len(p.encode()) <= 75 for p in _ics_fold(line).split("\r\n")))

    def test_rss_is_valid_xml(self):
        root = ET.fromstring(build_rss([_ev("Show & Tell <live>", _at(1, 20))], "https://nycevents.example"))
        self.assertEqual(len(list(root.iter("item"))), 1)


class TestCuratorAndHighlights(unittest.TestCase):
    def test_curator_scores_and_caps(self):
        from curate_highlights import curate

        t = _at(1, 20)
        events = [_ev(f"Concert {i}", t, venue="Brooklyn Steel", _alt_sources=[{"url": "u1"}, {"url": "u2"}]) for i in range(8)]
        events += [_ev("ESL Class", t, category="services"), _ev("NJ Show", t, venue="Starland Ballroom, Sayreville, NJ")]
        picks = curate(_dated(events), days=3, per_day=15, recurring_keys=set())
        names = [p["match"]["name_contains"] for p in picks]
        self.assertEqual(len(names), 4)  # MAX_PER_BUCKET for Music & nightlife
        self.assertNotIn("ESL Class", names)
        self.assertNotIn("NJ Show", names)
        self.assertTrue(picks[0]["note"].startswith("Listed on 3 calendars"))

    def test_manual_highlights_preserved(self):
        import curate_highlights

        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "highlights.json")
            with open(out, "w") as f:
                json.dump([{"id": "hand", "match": {"name_contains": "Moth"}, "badge": "Pick"},
                           {"id": "old", "auto": True, "match": {"name_contains": "x"}}], f)
            events = os.path.join(tmp, "events.json")
            with open(events, "w") as f:
                json.dump({"venues": []}, f)
            curate_highlights.main(["--events", events, "--out", out])
            with open(out) as f:
                ids = [h["id"] for h in json.load(f)]
            self.assertEqual(ids, ["hand"])

    def test_highlight_date_window(self):
        t = _at(2, 20)
        hl = [{"match": {"name_contains": "moth", "venue_contains": "bell house"},
               "start_date": t.date().isoformat(), "expires": t.date().isoformat()}]
        self.assertIsNotNone(template._get_event_highlight(_ev("The Moth StorySLAM", t, venue="The Bell House"), hl))
        self.assertIsNone(template._get_event_highlight(_ev("The Moth StorySLAM", t + timedelta(days=1), venue="The Bell House"), hl))


class TestThemesAndBoroughs(unittest.TestCase):
    def test_seasonal_site_themes_2026(self):
        g = lambda m, d: template.get_seasonal_theme(datetime(2026, m, d))[0]
        self.assertEqual(g(10, 31), "halloween")
        self.assertEqual(g(11, 3), "election")       # Tuesday after the first Monday
        self.assertEqual(g(11, 11), "veterans")
        self.assertEqual(g(11, 26), "thanksgiving")  # 4th Thursday
        self.assertEqual(g(11, 27), "blackfriday")
        self.assertEqual(g(11, 30), "cybermonday")
        self.assertEqual(g(11, 1), "marathon")       # first Sunday
        self.assertEqual(g(11, 8), "diwali")
        self.assertIsNone(g(11, 4))

    def test_flyer_seasons(self):
        from themes import get_theme

        self.assertEqual(get_theme(date(2026, 10, 30))["id"], "halloween")
        self.assertEqual(get_theme(date(2026, 11, 9))["id"], "fall")
        self.assertEqual(get_theme(date(2026, 6, 20))["id"], "pride")
        self.assertEqual(get_theme(date(2026, 7, 20))["id"], "summer")

    def test_venue_beats_source_name_for_borough(self):
        city = template._event_city("Canarsie Park (Canarsie Park House)", "NYC Parks Free Public Events", None, {})
        self.assertEqual(city, "brooklyn")
        self.assertEqual(template._event_city("Some Bar", "NYC Trivia League", None, {}), "manhattan")


class TestTopicCategories(unittest.TestCase):
    def test_off_topic_search_results_are_not_forced_into_topic_category(self):
        when = _at(3, 20).astimezone(timezone.utc).isoformat()
        v = {"name": "Eventbrite: Outdoor Adventures", "url": "https://www.eventbrite.com/d/ny--new-york/outdoor-adventure/",
             "ua": "x", "default_category": "outdoors", "topic_terms": scrapers._topic_terms("outdoor-adventure"),
             "scraper": lambda url, ua: [{"name": "Friday Night Lights at Mama Taco", "date": when},
                                         {"name": "Outdoor Adventure Day: Bear Mountain", "date": when},
                                         {"name": "Bottomless Brunch", "date": when}]}
        with patch("scrapers._save_venue_cache"):
            res = scrapers._scrape_one(v, force=True)
        cats = {e["name"]: e["category"] for e in res["events"]}
        self.assertEqual(cats["Friday Night Lights at Mama Taco"], "community")
        self.assertEqual(cats["Outdoor Adventure Day: Bear Mountain"], "outdoors")

    def test_run_terms_do_not_match_brunch(self):
        terms = scrapers._topic_terms("run-club")
        on = lambda t: any(re.search(r"\b" + re.escape(x), t.lower()) for x in terms)
        self.assertTrue(on("Sunday Runners Social"))
        self.assertFalse(on("Bottomless Brunch"))

    def test_eventbrite_challenge_page_raises_for_visible_fallback(self):
        from unittest.mock import MagicMock

        blocked = MagicMock(text="<html>Just a moment...</html>", status_code=200)
        blocked.raise_for_status = MagicMock()
        with patch("scrapers._SESSION.get", return_value=blocked), patch("scrapers.time.sleep"):
            with self.assertRaises(RuntimeError):
                scrapers.scrape_eventbrite_jsonld("https://www.eventbrite.com/d/ny--new-york/dj/", "x")


class TestRsvpFreeClaim(unittest.TestCase):
    def test_meetup_outing_does_not_make_ticketed_show_free(self):
        t = _at(1, 19)
        out = template._merge_duplicates([
            _ev("Christmas Spectacular Starring the Radio City Rockettes", t, venue="Radio City Music Hall",
                source="Meetup: Borough Hoppers", url="https://www.meetup.com/borough-hoppers/events/1/", price="Free"),
            _ev("Christmas Spectacular Starring the Radio City Rockettes", t, venue="Radio City Music Hall",
                source="Radio City Music Hall", url="https://www.ticketmaster.com/event/abc"),
        ])
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0].get("price"))


class TestScripts(unittest.TestCase):
    def test_indexnow_payload(self):
        from ping_indexnow import build_payload

        p = build_payload("https://behlv10.github.io/nyc_events", "abc123")
        self.assertEqual(p["host"], "behlv10.github.io")
        self.assertEqual(p["keyLocation"], "https://behlv10.github.io/nyc_events/abc123.txt")
        self.assertTrue(all(u.startswith("https://behlv10.github.io/nyc_events/") for u in p["urlList"]))

    def test_reddit_week_helpers(self):
        import generate_reddit_week as W

        monday = W._week_start("2026-11-11")
        self.assertEqual(monday.isoformat(), "2026-11-09")
        self.assertEqual(W._venue({"venue": "Sony Hall (New York, NY)"}), "Sony Hall")
        self.assertEqual(W._clean_title("Hadestown - New York"), "Hadestown")
        self.assertEqual(W._price({"price": "Check link", "name": "x", "url": "https://www.ticketmaster.com/e"}), "")
        self.assertTrue(W._is_kids({"name": "Story Time", "category": "family"}))
        self.assertFalse(W._is_kids({"name": "Baby Shoes Comedy Show", "category": "comedy"}))
        self.assertFalse(W._is_kids({"name": "Adult Night", "category": "family"}))
        self.assertTrue(W.OUT_OF_TOWN_RE.search("Sleepy Hollow Day Trip"))

    def test_reddit_roundup_sections(self):
        from generate_reddit_roundup import build_post, weekend_dates

        now = datetime(2026, 11, 4, 12, tzinfo=EASTERN)
        fri = weekend_dates(now)[0]
        t = datetime(fri.year, fri.month, fri.day, 20, tzinfo=EASTERN)
        dated = _dated([
            _ev("Japanese Breakfast", t, venue="Brooklyn Steel", _alt_sources=[{"url": "a"}]),
            _ev("Prospect Park Run Club", t.replace(hour=9), venue="Prospect Park", category="sports", price="Free"),
        ])
        post = build_post(dated, now=now)
        self.assertIn("### 🎵 Concerts & live music", post)
        self.assertIn("Japanese Breakfast", post)
        self.assertIn("Prospect Park Run Club", post)

    def test_audit_parses_headings_and_links(self):
        from audit_coverage import parse_items

        items = parse_items("FRIDAY, NOVEMBER 6\n[Lime Garden @ Elsewhere](https://e.x)\nALL WEEKEND\nSmorgasburg @ Marsha P. Johnson", 2026)
        self.assertEqual(items[0]["date"], "2026-11-06")
        self.assertEqual((items[0]["title"], items[0]["venue"]), ("Lime Garden", "Elsewhere"))
        self.assertIsNone(items[1]["date"])

    def test_select_og_picks_skips_early_morning_and_diversifies_categories(self):
        from export_og import select_og_picks

        events = [
            _ev("3AM Spa Promo", _at(0, 3), venue="Manhattan", category="deals"),
            _ev("6AM Jersey City Run", _at(0, 6), venue="Jersey City, NJ", category="outdoors"),
            _ev("Unlinked Show", _at(0, 20), venue="Bowery Ballroom", category="music", url="https://www.google.com/search?q=x"),
            _ev("Indie Concert", _at(0, 20), venue="Brooklyn Steel", category="music", _alt_sources=[{"url": "a"}]),
            _ev("Second Concert", _at(0, 21), venue="Bowery Ballroom", category="music", _alt_sources=[{"url": "a"}, {"url": "b"}]),
            _ev("Standup Showcase", _at(0, 19, 30), venue="Comedy Cellar", category="comedy"),
            _ev("Off-Broadway Play", _at(0, 19), venue="The Public Theater", category="theater"),
            _ev("Holiday Night Market", _at(0, 17), venue="Bryant Park", category="markets"),
        ]
        picks = select_og_picks(events, count=4)
        names = [e["name"] for e in picks]
        self.assertEqual(len(names), 4)
        self.assertNotIn("3AM Spa Promo", names)
        self.assertNotIn("6AM Jersey City Run", names)
        self.assertNotIn("Unlinked Show", names)
        # Should pick 4 distinct categories and prefer the 3-source concert over the 2-source concert
        self.assertEqual(
            names,
            ["Holiday Night Market", "Off-Broadway Play", "Standup Showcase", "Second Concert"],
        )

    def test_select_og_picks_prefers_highlights_and_strips_emojis(self):
        from export_og import _clean_og_title, select_og_picks

        self.assertEqual(_clean_og_title("🎉 Jazz Night | Sat, Nov 28 @8PM"), "Jazz Night")
        events = [
            _ev("🎉 Speed Dating for Singles (Ages 60+)", _at(0, 19), venue="The Wilson", category="outdoors"),
            _ev("Saturday Night Open Mic", _at(0, 19), venue="Bushwick Comedy Club", category="comedy"),
            _ev("Regular Show", _at(0, 19), venue="Bowery Ballroom", category="music", _alt_sources=[{"url": "a"}]),
            _ev("Curated Headliner", _at(0, 20), venue="Brooklyn Paramount", category="music"),
            _ev("Todd Barry", _at(0, 20), venue="New York Comedy Club", category="comedy"),
        ]
        hl = [{"match": {"name_contains": "curated headliner", "venue_contains": "paramount"}, "spotlight": True}]
        picks = select_og_picks(events, count=2, highlights=hl)
        names = [e["name"] for e in picks]
        self.assertEqual(names, ["Curated Headliner", "Todd Barry"])


if __name__ == "__main__":
    unittest.main()


class TestFetchResilience(unittest.TestCase):
    def test_trickling_server_hits_wall_clock_deadline(self):
        import time as _time

        import requests

        class Trickle:
            def read(self, amt=None, decode_content=True):
                _time.sleep(0.02)
                return b"x" * 10

            def close(self):
                pass

            def release_conn(self):
                pass

        resp = requests.Response()
        resp.status_code = 200
        resp.raw = Trickle()
        with patch("scrapers._SESSION.get", return_value=resp):
            start = _time.monotonic()
            with self.assertRaises(scrapers.FetchDeadlineExceeded):
                scrapers.fetch_text("https://slow.example", max_seconds=0.3)
            self.assertLess(_time.monotonic() - start, 2)

    def test_host_circuit_breaker_fails_fast(self):
        calls = []

        def failing(url, ua):
            calls.append(url)
            raise RuntimeError("throttled")

        v = {"url": "https://www.meetup.com/find/?keywords=dj", "ua": "x", "scraper": failing}
        scrapers._reset_host_breakers()
        try:
            for _ in range(scrapers.HOST_FAILURE_LIMIT + 3):
                with self.assertRaises(RuntimeError):
                    scrapers._run_scraper(v)
            self.assertEqual(len(calls), scrapers.HOST_FAILURE_LIMIT)
        finally:
            scrapers._reset_host_breakers()

    def test_get_all_events_continues_past_pass_failures_and_logs_them(self):
        ran = []
        with tempfile.TemporaryDirectory() as tmp:
            fp = os.path.join(tmp, "run_failures.txt")
            with patch.object(scrapers, "_run_with_lanes", return_value=[{"venue": "V", "url": "https://v.example", "events": [{"name": "Show"}]}]), \
                 patch.object(scrapers, "_pick_rotation_refreshes", return_value=set()), \
                 patch.object(scrapers, "_expand_manual_recurring", return_value=[]), \
                 patch.object(scrapers, "_load_community_events", return_value=[]), \
                 patch.object(scrapers.editor_desk, "load", return_value={"source": "none"}), \
                 patch.object(scrapers, "_enrich_donyc_events", side_effect=RuntimeError("donyc boom")), \
                 patch.object(scrapers, "_enrich_from_primary_pages", side_effect=lambda r: ran.append("primary")), \
                 patch.object(scrapers, "_fill_missing_times", side_effect=lambda r: ran.append("times")), \
                 patch.object(scrapers, "_enrich_event_times", side_effect=lambda r: ran.append("danceus")), \
                 patch.object(scrapers, "_resolve_allevents_links", side_effect=lambda r: ran.append("allevents")), \
                 patch.object(scrapers, "_discover_eventbrite_organizers", side_effect=lambda r: ran.append("eb")), \
                 patch.object(scrapers, "_discover_partiful_groups", side_effect=lambda r: None), \
                 patch.object(scrapers, "_report_allevents_overlap", side_effect=lambda r: ran.append("overlap")), \
                 patch.object(scrapers, "_apply_geocodes", side_effect=lambda r: ran.append("geo")), \
                 patch.object(scrapers, "fetch_nyc_weather", return_value={"temp": 60}), \
                 patch.object(scrapers.travel_notes, "refresh"), \
                 patch.object(scrapers, "fetch_luckyseat_nyc", side_effect=ValueError("ls down")):
                payload = scrapers.get_all_events(force=True, failures_path=fp)
            self.assertEqual(len(payload["venues"]), 1)
            self.assertEqual(payload["weather"], {"temp": 60})
            self.assertEqual(payload["luckyseat"], [])
            self.assertEqual(set(ran), {"primary", "times", "danceus", "allevents", "eb", "overlap", "geo"})
            with open(fp, encoding="utf-8") as f:
                logged = f.read()
            self.assertIn("[donyc_details] RuntimeError: donyc boom", logged)
            self.assertIn("[luckyseat] ValueError: ls down", logged)

    def test_get_all_events_soft_deadline_lets_tracks_finish_and_still_returns_data(self):
        import threading
        import time as _time

        stopped_by_deadline = []

        def cooperative_pass(r):
            # Like the real passes: keep fetching until the deadline, then return on its own.
            stop = _time.monotonic() + 6.0
            while not scrapers._past_run_deadline() and _time.monotonic() < stop:
                _time.sleep(0.02)
            stopped_by_deadline.append(scrapers._past_run_deadline())
            r[0]["events"][0]["timed"] = True

        threads_before = threading.active_count()
        with tempfile.TemporaryDirectory() as tmp:
            fp = os.path.join(tmp, "run_failures.txt")
            with patch.object(scrapers, "_run_with_lanes", return_value=[{"venue": "V", "url": "https://v.example", "events": [{"name": "Show"}]}]), \
                 patch.object(scrapers, "_pick_rotation_refreshes", return_value=set()), \
                 patch.object(scrapers, "_expand_manual_recurring", return_value=[]), \
                 patch.object(scrapers, "_load_community_events", return_value=[]), \
                 patch.object(scrapers, "_enrich_donyc_events", side_effect=lambda r: None), \
                 patch.object(scrapers, "_enrich_from_primary_pages", side_effect=lambda r: None), \
                 patch.object(scrapers, "_fill_missing_times", side_effect=lambda r: None), \
                 patch.object(scrapers, "_enrich_event_times", side_effect=cooperative_pass), \
                 patch.object(scrapers, "_resolve_allevents_links", side_effect=lambda r: None), \
                 patch.object(scrapers, "_discover_eventbrite_organizers", side_effect=lambda r: None), \
                 patch.object(scrapers, "_discover_partiful_groups", side_effect=lambda r: None), \
                 patch.object(scrapers, "_report_allevents_overlap", side_effect=lambda r: None), \
                 patch.object(scrapers, "_apply_geocodes", side_effect=lambda r: None), \
                 patch.object(scrapers, "fetch_nyc_weather", return_value=None), \
                 patch.object(scrapers.travel_notes, "refresh"), \
                 patch.object(scrapers, "fetch_luckyseat_nyc", return_value=[]):
                t0 = _time.monotonic()
                payload = scrapers.get_all_events(force=True, soft_deadline_secs=0.2, failures_path=fp)
                elapsed = _time.monotonic() - t0
            self.assertEqual(stopped_by_deadline, [True])
            self.assertLess(elapsed, 4.0)
            # The track finished (its edit is in the payload) and left no thread behind.
            self.assertTrue(payload["venues"][0]["events"][0].get("timed"))
            self.assertEqual(threading.active_count(), threads_before)
            self.assertIsNone(scrapers._RUN_DEADLINE)
            with open(fp, encoding="utf-8") as f:
                logged = f.read()
            self.assertIn("[enrichment] hit the soft deadline", logged)

    def test_enrichment_pass_past_deadline_fetches_nothing_but_applies_cache(self):
        import time as _time

        day = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        url = "https://www.danceus.org/event/salsa-social"
        results = [{"venue": "DanceUS", "events": [{"name": "Salsa", "url": url, "date": day.isoformat()}]}]
        start = day.replace(hour=19, minute=30).isoformat()
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "times.json")
            other = "https://www.danceus.org/event/uncached"
            results[0]["events"].append({"name": "Bachata", "url": other, "date": day.isoformat()})
            with open(path, "w", encoding="utf-8") as f:
                json.dump({url: {"start": start, "ts": _time.time()}}, f)
            with patch.object(scrapers, "_RUN_DEADLINE", _time.monotonic() - 1):
                scrapers._enrich_event_times(results, path=path, fetch=lambda u, ua: calls.append(u))
        self.assertEqual(calls, [])
        timed = datetime.fromisoformat(results[0]["events"][0]["date"]).astimezone(EASTERN)
        self.assertEqual((timed.hour, timed.minute), (19, 30))
