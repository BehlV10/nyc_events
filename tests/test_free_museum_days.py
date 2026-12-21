"""/free-museum-days/: rule expansion, closures, the who-filter, and the hand-kept JSON stays well formed."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import free_museum_days as F  # noqa: E402
import seo  # noqa: E402

TODAY = date(2026, 12, 10)


def _museum(programs, **kw):
    return {"museums": [{"id": "x", "name": "X Museum", "url": "https://x.example/", "checked": "2026-12-10",
                         "programs": programs, **kw}], "programs": []}


class RuleDates(unittest.TestCase):
    def test_weekly(self):
        d = F.rule_dates({"type": "weekly", "days": ["fri"]}, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual([x.day for x in d], [4, 11, 18, 25])

    def test_monthly_nth_with_excluded_months(self):
        when = {"type": "monthly", "nth": 1, "day": "fri", "except_months": [1, 9]}
        d = F.rule_dates(when, date(2026, 12, 1), date(2027, 2, 28))
        self.assertEqual(d, [date(2026, 12, 4), date(2027, 2, 5)])

    def test_third_thursday_and_second_sunday(self):
        self.assertEqual(F.rule_dates({"type": "monthly", "nth": 3, "day": "thu"}, date(2026, 12, 1), date(2026, 12, 31)),
                         [date(2026, 12, 17)])
        self.assertEqual(F.rule_dates({"type": "monthly", "nth": 2, "day": "sun"}, date(2026, 12, 1), date(2026, 12, 31)),
                         [date(2026, 12, 13)])

    def test_first_full_weekend(self):
        d = F.rule_dates({"type": "first_full_weekend"}, date(2026, 12, 1), date(2027, 1, 31))
        self.assertEqual(d, [date(2026, 12, 5), date(2026, 12, 6), date(2027, 1, 2), date(2027, 1, 3)])

    def test_explicit_dates_clip_to_window(self):
        d = F.rule_dates({"type": "dates", "dates": ["2026-12-04", "2027-01-08", "2027-03-05"]}, TODAY, date(2027, 1, 31))
        self.assertEqual(d, [date(2027, 1, 8)])


class Occurrences(unittest.TestCase):
    def test_closed_days_and_christmas_drop(self):
        data = _museum([{"name": "Free Fridays", "kind": "free", "who": ["everyone"],
                         "when": {"type": "weekly", "days": ["fri"]}, "time": "5–8 PM"}], closed=["2027-01-01"])
        days = [e["date"] for e in F.occurrences(data, TODAY, date(2027, 1, 31))]
        self.assertNotIn(date(2026, 12, 25), days)
        self.assertNotIn(date(2027, 1, 1), days)
        self.assertIn(date(2026, 12, 11), days)

    def test_one_day_time_override(self):
        data = _museum([{"name": "PWYW", "kind": "pwyw", "who": ["everyone"], "when": {"type": "weekly", "days": ["sun"]},
                         "time": "4–5:30 PM", "times": {"2026-12-27": "5–6:30 PM"}}])
        times = {e["date"]: e["time"] for e in F.occurrences(data, TODAY, date(2026, 12, 31))}
        self.assertEqual(times[date(2026, 12, 13)], "4–5:30 PM")
        self.assertEqual(times[date(2026, 12, 27)], "5–6:30 PM")

    def test_anytime_deals_stay_off_the_calendar(self):
        data = _museum([{"name": "Always", "kind": "free", "who": ["nys"], "when": {"type": "anytime"}}])
        self.assertEqual(F.occurrences(data, TODAY, date(2026, 12, 31)), [])
        self.assertEqual(F.any_day(data, TODAY)["nys"][0][0], "X Museum")

    def test_seasonal_anytime_deal_hidden_out_of_season(self):
        data = _museum([{"name": "Winter", "kind": "pwyw", "who": ["everyone"], "when": {"type": "anytime", "months": [12]}}])
        self.assertIn("everyone", F.any_day(data, TODAY))
        self.assertNotIn("everyone", F.any_day(data, date(2027, 6, 1)))

    def test_sorted_by_start_time(self):
        self.assertLess(F._start_minutes("10–11 AM"), F._start_minutes("1:30–5:30 PM"))
        self.assertLess(F._start_minutes("5–8 PM"), F._start_minutes("5:30–8:30 PM"))
        self.assertEqual(F._start_minutes("12–4 PM"), 12 * 60)


class RealData(unittest.TestCase):
    def setUp(self):
        self.data = F.load()

    def test_rules_are_well_formed(self):
        audiences = {k for k, _, _ in F.AUDIENCES}
        kinds = {"weekly", "monthly", "dates", "anytime", "first_full_weekend"}
        for m in self.data["museums"]:
            date.fromisoformat(m["checked"])
            self.assertTrue(m["url"].startswith("https://"), m["id"])
            for d in m.get("closed", []):
                date.fromisoformat(d)
            for w in m.get("free_for", {}):
                self.assertIn(w, audiences, m["id"])
            for p in m["programs"]:
                self.assertIn(p["kind"], ("free", "pwyw"), m["id"])
                self.assertIn(p["when"]["type"], kinds, m["id"])
                self.assertTrue(set(p["who"]) <= audiences, m["id"])
                for d in p["when"].get("days", []):
                    self.assertIn(d, F.WEEKDAYS)
        for prog in self.data["programs"]:
            self.assertTrue(set(prog["who"]) <= audiences, prog["id"])

    def test_december_2026_calendar(self):
        entries = F.occurrences(self.data, *F.window(TODAY))
        whitney = [e["date"] for e in entries if e["museum"].startswith("Whitney") and e["name"] == "Free Friday Nights"]
        self.assertIn(date(2026, 12, 11), whitney)
        self.assertNotIn(date(2026, 12, 25), whitney)
        moma = [e for e in entries if e["museum"] == "MoMA"]
        self.assertTrue(moma and all(e["who"] == ["nys"] for e in moma))
        frick_first = [e["date"] for e in entries if e["museum"] == "The Frick Collection" and e["name"] == "First Fridays"]
        self.assertEqual(frick_first, [])   # Dec 4 has passed and January is skipped
        noguchi = [e["date"] for e in entries if e["museum"] == "The Noguchi Museum"]
        self.assertEqual(noguchi, [])       # Jan 1, 2027 is its first Friday, and it's closed
        bofa = [e["date"] for e in entries if "Museums on Us" in e["museum"]]
        self.assertEqual(bofa, [date(2027, 1, 2), date(2027, 1, 3)])

    def test_added_nyc_places_and_year_round(self):
        entries = F.occurrences(self.data, *F.window(TODAY))
        by_museum = {}
        for e in entries:
            by_museum.setdefault(e["museum"], set()).add(e["date"])
        self.assertIn(date(2026, 12, 14), by_museum["9/11 Memorial Museum"])        # Monday
        self.assertIn(date(2026, 12, 11), by_museum["The Morgan Library & Museum"]) # Friday
        self.assertIn(date(2026, 12, 11), by_museum["Poster House"])                # Friday
        self.assertIn(date(2026, 12, 20), by_museum["Poster House"])                # 3rd Sunday
        self.assertIn(date(2026, 12, 10), by_museum["Wave Hill"])                   # Thursday
        self.assertIn(date(2026, 12, 10), by_museum["Brooklyn Children's Museum"])  # Thursday
        self.assertIn(date(2026, 12, 16), by_museum["New York Aquarium"])           # Wednesday
        everyone_any = [n for n, _, _ in F.any_day(self.data, TODAY)["everyone"]]
        for name in ("National Museum of the American Indian", "American Folk Art Museum",
                     "MoMA PS1", "The Museum at FIT", "Queens Museum", "Queens Botanical Garden"):
            self.assertIn(name, everyone_any)
        # Queens Botanical Garden switches from winter anytime-free to Wed/Sun free in spring/summer
        self.assertNotIn("Queens Botanical Garden", [n for n, _, _ in F.any_day(self.data, date(2027, 6, 1))["everyone"]])
        qbg_june = [e["date"] for e in F.occurrences(self.data, date(2027, 6, 1), date(2027, 6, 7))
                    if e["museum"] == "Queens Botanical Garden"]
        self.assertEqual(qbg_june, [date(2027, 6, 2), date(2027, 6, 6)])            # Wed Jun 2 & Sun Jun 6

    def test_page_renders(self):
        html = seo.render_free_museum_days_page("https://example.com/", today=TODAY)
        self.assertIn("<title>Free Museum Days in NYC: December 2026 &amp; January 2027", html)
        self.assertIn('data-who="nys"', html)
        self.assertIn('id="any-day"', html)
        self.assertIn('id="fm-date-input"', html)
        self.assertIn('data-date="2026-12-11"', html)
        self.assertIn('class="fm-day-banner"', html)
        self.assertIn("Culture Pass", html)
        self.assertIn('aria-current="page">Free Museum Days</a>', html)
        self.assertIn("Always free &amp; PWYW (Everyone)", html)
        for key, label, _ in F.AUDIENCES:
            self.assertIn(f'data-who="{key}">{label.replace("&", "&amp;")}</button>', html)

    def test_teaser_lists_free_for_everyone_only(self):
        box = F.teaser_html(TODAY)
        self.assertIn("Poster House", box)
        self.assertNotIn("MoMA", box)          # NY State residents only
        self.assertIn("../free-museum-days/", box)

    def test_in_sitemap_and_llms(self):
        self.assertIn("free-museum-days/", seo.build_sitemap("https://example.com/"))
        self.assertIn("free-museum-days/", seo.build_llms_txt(100, 10, "https://example.com/"))
        self.assertIn("free-museum-days/", seo.site_footer_links())


class MonthlyNth(unittest.TestCase):
    def test_last_and_list(self):
        last = F.rule_dates({"type": "monthly", "nth": -1, "day": "thu"}, date(2026, 12, 1), date(2027, 1, 31))
        self.assertEqual(last, [date(2026, 12, 31), date(2027, 1, 28)])
        both = F.rule_dates({"type": "monthly", "nth": [1, 2], "day": "sun"}, date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual(both, [date(2027, 1, 3), date(2027, 1, 10)])


class SanFrancisco(unittest.TestCase):
    def setUp(self):
        self.data = F.load(city="sf")
        self.today = date(2026, 12, 11)

    def test_rules_use_sf_groups(self):
        audiences = {k for k, _, _ in F.SF_AUDIENCES}
        for m in self.data["museums"]:
            date.fromisoformat(m["checked"])
            self.assertTrue(m["url"].startswith("https://"), m["id"])
            self.assertTrue(set(m.get("free_for", {})) <= audiences, m["id"])
            for p in m["programs"]:
                self.assertTrue(set(p["who"]) <= audiences, m["id"])
        for prog in self.data["programs"]:
            date.fromisoformat(prog["checked"])
            self.assertTrue(prog["url"].startswith("https://"), prog["id"])
            self.assertTrue(set(prog["who"]) <= audiences, prog["id"])
            for lk in prog.get("links", []):
                self.assertTrue(lk["url"].startswith("https://"), prog["id"])
                self.assertTrue(lk["label"].strip(), prog["id"])

    def test_calendar(self):
        entries = F.occurrences(self.data, *F.window(self.today))
        famsf = {e["date"]: e["who"] for e in entries if e["museum"].startswith("de Young")}
        self.assertEqual(famsf[date(2026, 12, 12)], ["bay"])            # Free Saturdays, Bay Area residents
        self.assertEqual(famsf[date(2027, 1, 5)], ["everyone"])         # first Tuesday
        self.assertNotIn(date(2026, 12, 1), famsf)
        garden = [e["date"] for e in entries if e["museum"] == "San Francisco Botanical Garden"]
        self.assertIn(date(2026, 12, 25), garden)                       # free on Christmas: "open_on" beats the default closure
        self.assertIn(date(2027, 1, 12), garden)                        # second Tuesday
        self.assertIn(date(2027, 1, 3), [e["date"] for e in entries if e["museum"] == "Asian Art Museum"])

    def test_added_places(self):
        entries = F.occurrences(self.data, *F.window(self.today))
        on = lambda museum: {e["date"]: e["who"] for e in entries if e["museum"] == museum}  # noqa: E731
        self.assertEqual(on("Museum of Craft and Design"), {date(2027, 1, 7): ["everyone"]})
        self.assertEqual(on("GLBT Historical Society Museum"), {date(2027, 1, 6): ["everyone"]})
        self.assertEqual(on("San Francisco Zoo"), {date(2027, 1, 6): ["sf"]})   # Dec 2 is already past
        sf = [n for n, _, _ in F.any_day(self.data, self.today)["sf"]]
        self.assertEqual(sf, ["Conservatory of Flowers", "Japanese Tea Garden", "San Francisco Botanical Garden"])
        everyone = [n for n, _, _ in F.any_day(self.data, self.today)["everyone"]]
        for name in ("Cable Car Museum", "Randall Museum", "Presidio Officers' Club",
                     "CCA Wattis Institute for Contemporary Arts",
                     "Anderson Collection at Stanford University", "ICA San José", "Bolinas Museum"):
            self.assertIn(name, everyone)
        # San José Museum of Art: First Fridays skips Jan 1, 2027 holiday and appears on Feb 5, 2027
        self.assertEqual(on("San José Museum of Art"), {})
        sjma_feb = [e["date"] for e in F.occurrences(self.data, date(2027, 2, 1), date(2027, 2, 28))
                    if e["museum"] == "San José Museum of Art"]
        self.assertEqual(sjma_feb, [date(2027, 2, 5)])
        groups = F.any_day(self.data, self.today)
        self.assertIn("The Lawrence Hall of Science", [n for n, _, _ in groups["ebt"]])
        self.assertIn("UC Botanical Garden at Berkeley", [n for n, _, _ in groups["library"]])
        self.assertIn("Bay Area Discovery Museum", [n for n, _, _ in groups["ebt"]])
        self.assertIn("BAMPFA", [n for n, _, _ in groups["kids"]])
        self.assertIn("Museum of the African Diaspora", [n for n, _, _ in groups["military"]])

    def test_month_grid(self):
        entries = F.occurrences(self.data, *F.window(self.today))
        grid = F.grid_html(entries, self.today)
        self.assertIn('href="#d-2026-12-12" data-who="everyone"', grid.replace(' bay"', '"').replace('"bay ', '"'))
        self.assertIn('fm-g-today', grid)
        self.assertNotIn('href="#d-2026-12-01"', grid)                     # past days are not links
        self.assertEqual(grid.count('class="fm-gmonth"'), 2)

    def test_closed_range(self):
        data = _museum([{"name": "First Tue", "kind": "free", "who": ["everyone"], "when": {"type": "monthly", "nth": 1, "day": "tue"}}],
                       closed_ranges=[["2027-01-20", "2027-02-04"]])
        days = [e["date"] for e in F.occurrences(data, date(2027, 1, 1), date(2027, 3, 31))]
        self.assertEqual(days, [date(2027, 1, 5), date(2027, 3, 2)])

    def test_page(self):
        import sf_hubs
        html = sf_hubs.render_sf_free_museum_days_page("https://example.com", today=self.today)
        self.assertIn("<title>Free Museum Days in San Francisco &amp; the Bay Area: December 2026 &amp; January 2027", html)
        self.assertIn('data-who="bay">Bay Area residents</button>', html)
        self.assertIn('"sf": ["sf", "bay"]', html)                       # SF residents also see Bay Area deals
        self.assertIn("sf-share.jpg", html)
        self.assertIn("$1 for up to four people with an EBT card.", html)
        self.assertNotIn("Free for $", html)
        self.assertIn('aria-current="page">Free Museum Days</a>', html)
        # Direct library pass & card links (PR #350 parity with NYC)
        for url in ("https://sfpl.discoverandgo.net/", "https://discoverandgo.org/members/membernames.php",
                    "https://sfpl.org/free", "https://oaklandlibrary.org/get-a-library-card/",
                    "https://www.berkeleypubliclibrary.org/library/your-card", "https://www.sjpl.org/membership/"):
            self.assertIn(f'href="{url}"', html)
        # SF has no pay-what-you-wish entries, so always-free copy should not say PWYW
        self.assertIn("Always free (Everyone)", html)
        self.assertIn("always free any day", html)
        self.assertNotIn("Always free &amp; PWYW", html)
        self.assertNotIn("free or pay-what-you-wish every day", html)

    def test_teaser_on_sf_free_hub(self):
        box = F.teaser_html(self.today, city="sf")
        self.assertIn("Museum of the African Diaspora", box)
        self.assertNotIn("de Young", box)                                # Bay Area residents only on Saturdays
        self.assertIn('/sanfrancisco/free-museum-days/', sf_hubs_featured())


def sf_hubs_featured():
    import sf_hubs
    return sf_hubs.build_sf_featured_guides_html()


class EveryDayAndBoroughs(unittest.TestCase):
    def test_every_day_museum_on_each_open_day(self):
        data = _museum([{"name": "Free", "kind": "free", "who": ["everyone"], "when": {"type": "anytime", "months": [12]},
                         "days": {"wed": "11 AM–6 PM", "sun": "11 AM–5 PM"}}],
                       borough="Queens", closed=["2026-12-13"])
        got = F.everyday(data, date(2026, 12, 7), date(2027, 1, 10))
        # Wed 9, (Sun 13 closed), Wed 16, Sun 20, Wed 23, Sun 27, Wed 30; January is outside 'months'
        self.assertEqual([e["date"].day for e in got], [9, 16, 20, 23, 27, 30])
        self.assertEqual(got[2]["time"], "11 AM–5 PM")
        self.assertTrue(all(e["every"] and e["borough"] == "Queens" for e in got))

    def test_needs_days_and_everyone(self):
        data = _museum([{"name": "Free", "kind": "free", "who": ["everyone"], "when": {"type": "anytime"}},
                        {"name": "PWYW", "kind": "pwyw", "who": ["nys"], "when": {"type": "anytime"}, "days": {"mon": "all day"}}])
        self.assertEqual(F.everyday(data, date(2026, 12, 7), date(2026, 12, 31)), [])

    def test_page_groups_by_borough_with_every_day_toggle(self):
        html = F.body_html(TODAY)
        self.assertIn('id="fm-every" checked', html)
        self.assertIn('class="fm-boro-btn active" aria-pressed="true" data-boro="">All boroughs', html)
        for b in F.BOROUGHS:
            self.assertIn(f'data-boro="{b}">{b}</button>', html)
        self.assertIn('<p class="fm-boro-h">Manhattan</p>', html)
        self.assertIn('class="fm-card fm-every', html)
        # a museum with its own free day that date is not listed twice
        day = html.split('id="d-2026-12-13"')[1].split('</section>')[0]
        self.assertEqual(day.count('>The Studio Museum in Harlem</a>'), 1)

    def test_nyc_data_has_boroughs_and_days(self):
        data = F.load()
        for m in data["museums"]:
            self.assertIn(m.get("borough"), F.BOROUGHS, m["name"])
            for p in m["programs"]:
                for k in p.get("days") or {}:
                    self.assertIn(k, F.WEEKDAYS, m["name"])
        everyone_always = [m["name"] for m in data["museums"] for p in m["programs"]
                           if p["when"]["type"] == "anytime" and "everyone" in p["who"]]
        with_days = [m["name"] for m in data["museums"] for p in m["programs"]
                     if p["when"]["type"] == "anytime" and "everyone" in p["who"] and p.get("days")]
        self.assertEqual(everyone_always, with_days)

    def test_sf_page_has_no_borough_bar(self):
        html = F.body_html(TODAY, city="sf")
        self.assertNotIn("fm-boro-btn", html)


class StaleCheck(unittest.TestCase):
    def test_flags_old_rules_and_used_up_dates(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import check_free_museum_days as C
        data = _museum([{"name": "Nights", "kind": "free", "who": ["everyone"], "when": {"type": "dates", "dates": ["2027-02-05"]}}])
        self.assertEqual(C.stale(data, TODAY), [])
        later = C.stale(data, date(2027, 3, 20))
        self.assertTrue(any("last checked" in p for p in later))
        self.assertTrue(any("no dates past 2027-02-05" in p for p in later))


if __name__ == "__main__":
    unittest.main()
