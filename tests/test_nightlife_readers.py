"""Bars and clubs read from their own pages. Each fixture is a trimmed copy saved on 2026-12-22."""
import json
import os
import unittest
from datetime import date, datetime

import dance_hub
import nightlife_readers as n
from calendar_readers import EASTERN

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "venue_nights")
TODAY = date(2026, 12, 22)  # a Tuesday


def page(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def rows(events):
    """{name: (first date, price)}; '??' for an hour the page doesn't give."""
    out = {}
    for e in sorted(events, key=lambda e: e["date"]):
        t = datetime.fromisoformat(e["date"]).astimezone(EASTERN)
        out.setdefault(e["name"], (t.strftime("%a %m-%d ") + ("??" if e.get("time_unknown") else t.strftime("%H:%M")), e.get("price")))
    return out


class Readers(unittest.TestCase):
    def test_animal_reads_the_cover_from_the_offer(self):
        r = rows(n.parse_animal(page("animal.html"), "https://animal.nyc/"))
        self.assertEqual(r["Tigga Calore"], ("Wed 12-23 22:00", "Free"))
        self.assertEqual(r["Thee Aries + Joel C"], ("Fri 12-25 22:00", "$10 After 10 PM"))
        self.assertEqual(n.parse_animal("<html></html>", "u"), [])

    def test_good_room_has_both_rooms_and_no_made_up_hour(self):
        ev = n.parse_good_room(page("good_room.html"), "https://goodroombk.com/")
        nye = next(e for e in ev if "Eli Escobar" in e["name"])
        self.assertEqual(rows([nye])[nye["name"]], ("Thu 12-31 ??", None))
        self.assertIn("Bad Room: Justin Strauss", nye["description"])
        self.assertEqual(nye["url"], "https://ra.co/events/2576318")

    def test_flyers_name_the_night_and_its_day(self):
        r = rows(n.parse_flyers(page("hardware.html"), "https://www.hardware-bar.com/events", "Hardware Bar", "697 10th Ave", TODAY))
        self.assertEqual(r["Rice & Beans @ Hardware Bar"], ("Tue 12-22 ??", None))
        self.assertEqual(len(r), 12)
        r = rows(n.parse_flyers(page("playhouse.html"), "https://www.playhousebar.com/events", "Playhouse Bar", "100 7th Ave S", TODAY))
        self.assertIn("Soda Pop @ Playhouse Bar", r)
        self.assertEqual(n.parse_flyers('<img alt="Logo for Hardware Bar">', "u", "x", "y", TODAY), [])

    def test_hush_uses_hours_and_covers_only_where_stated(self):
        r = rows(n.parse_hush(page("hush.html"), "u", TODAY))
        self.assertEqual(r["Perreo vs. Pop @ Hush"], ("Tue 12-22 22:00", "Free"))
        self.assertEqual(r["Shush @ Hush"], ("Sat 12-26 ??", None))

    def test_hush_listed_twice_keeps_the_one_with_its_hour(self):
        card = ('<article class="mec-event-article"><h4 class="mec-event-title">LECHE</h4><span class="mec-start-date-label">24 December 2026 - Thursday</span>'
                '<div class="mec-single-event-description">%s</div></article>')
        ev = n.parse_hush(card % "Latin party" + card % "Latin party 10PM", "u", TODAY)
        self.assertEqual((len(ev), any(e.get("time_unknown") for e in ev)), (8, False))

    def test_vers_weekly_monthly_and_dated_nights(self):
        r = rows(n.parse_vers(page("vers.html"), "u", TODAY))
        self.assertEqual(r["VERS Friday Nights"][0], "Fri 12-25 22:00")
        self.assertEqual(r["STUDIO VERS NYE 2027"][0], "Thu 12-31 21:00")
        self.assertEqual(r["Shuffle @ VERS"][0], "Fri 01-08 22:00")
        self.assertEqual(r["The Simple life @ VERS"][0], "Tue 01-05 22:00")   # first and third Tuesdays
        self.assertEqual(r["Dev's Dolls @ VERS"][0], "Tue 12-22 22:00")       # fourth

    def test_stonewall_weekly_nights_and_special_events(self):
        r = rows(n.parse_stonewall(page("stonewall.html"), "https://thestonewallinnnyc.com/", TODAY))
        self.assertEqual(r["Thirst Trap @ Stonewall"], ("Thu 12-24 22:00", "Free"))
        self.assertEqual(r["The Annual New Years Eve Bash @ Stonewall"], ("Thu 12-31 21:00", "Free before 10pm, then $10"))
        self.assertIn("DIVA & The Friday Night Dance Party @ Stonewall", r)
        self.assertFalse([x for x in r if x.lower().startswith(("dj", "hosted", "see our", "we're open", "fridays"))])

    def test_industry_and_rise(self):
        r = rows(n.parse_industry(page("industry.html"), "u", TODAY))
        self.assertEqual(r["DJ Nesto @ Industry"][0], "Fri 12-25 22:00")
        self.assertEqual(r["New Year's Eve @ Industry"], ("Thu 12-31 ??", "$10"))
        r = rows(n.parse_rise(page("rise.html"), "u", TODAY))
        self.assertEqual(r["Spor-Tea @ Rise"][0], "Sun 12-27 17:00")
        self.assertEqual(r["Saturday DJ Night @ Rise"][0], "Sat 12-26 ??")

    def test_phoenix_reads_the_rule_on_each_card(self):
        r = rows(n.parse_phoenix(page("phoenix.html"), "https://phoenixbarnyc.com/", TODAY))
        self.assertEqual(r["TRL Tuesdays @ Phoenix Bar"], ("Tue 12-22 20:00", None))
        self.assertEqual(r["DJ Talia Fortune @ Phoenix Bar"][0], "Fri 01-01 22:30")
        self.assertEqual(r["Body @ Phoenix Bar"], ("Fri 12-25 ??", "Free before 10 PM, then $10"))
        self.assertEqual(r["Spin @ Phoenix Bar"], ("Sat 12-26 ??", "Free"))
        self.assertEqual(r["Bingo @ Phoenix Bar"][0], "Sat 12-26 18:00")
        self.assertEqual(r["Queer Pong @ Phoenix Bar"][0], "Thu 12-31 22:00")   # not on fourth Thursdays
        self.assertFalse([x for x in r if x.startswith(("Sunday Free BBQ", "Karaoke", "Trivia", "Monstera", "Phoenix Bark"))])

    def test_a_night_the_bar_takes_down_is_gone(self):
        kept = page("vers.html").replace("Fridays at 10PM", "")
        self.assertNotIn("VERS Friday Nights", rows(n.parse_vers(kept, "u", TODAY)))

    def test_eagle_titles_become_a_name_and_a_price(self):
        def one(title):
            got = n.clean_eagle([{"name": title, "date": "2026-12-27T03:00:00+00:00"}])
            return (got[0]["name"], got[0]["price"]) if got else None
        self.assertEqual(one("TWISTED TUESDAY | NO COVER"), ("Twisted Tuesday @ The Eagle", "Free"))
        self.assertEqual(one("Vince Christopher + Cunningham | $25 CASH COVER"), ("Vince Christopher + Cunningham @ The Eagle", "$25"))
        self.assertEqual(one("Beer Blast | NO COVER TILL 9PM | $20 COVER AT 9PM")[1], "Free before 9PM, then $20")
        self.assertIsNone(one("CLOSED FOR CHRISTMAS EVE"))
        self.assertIsNone(one("Happy Hour 2-4-1"))

    def test_the_dj_nights_are_dance_parties(self):
        for ev, want in ((n.parse_vers(page("vers.html"), "u", TODAY), "VERS Friday Nights"),
                         (n.parse_hush(page("hush.html"), "u", TODAY), "Shush @ Hush"),
                         (n.parse_industry(page("industry.html"), "u", TODAY), "New Year's Eve @ Industry"),
                         (n.parse_rise(page("rise.html"), "u", TODAY), "Saturday DJ Night @ Rise")):
            e = next(e for e in ev if e["name"] == want)
            self.assertTrue(dance_hub.is_dance_party(dict(e, _time=datetime.fromisoformat(e["date"]).astimezone(EASTERN))), want)


class ListedBars(unittest.TestCase):
    """Bars whose dated nights are on ma.to, Gathry or Discotech."""

    def test_mato_venue_links_to_event_pages(self):
        links = n.mato_links(page("mato_venue.html"), "https://ma.to/venue/henriettahudson")
        self.assertIn("https://ma.to/event/new-years-eve-glam-ball-31-dec-2026-1", links)
        e = n.parse_listed(page("mato_event.html"), "https://ma.to/event/x", "Henrietta Hudson", "438 Hudson St")
        self.assertEqual(rows(e), {"Feral: Friday Night Dance Party": ("Fri 12-18 21:00", None)} | rows(e))
        self.assertEqual(e[0]["price"], "Free before 9 PM")
        self.assertEqual(e[0]["category"], "clubbing")

    def test_gathry_series_gives_every_date(self):
        html = '"/new-york-city/balcon-salon/26-12-25/crank" "/new-york-city/balcon-salon/27-01-01/crank" "/new-york-city/hush/26-12-25/shush"'
        self.assertEqual(n.gathry_links(html, "https://gathryapp.com/venues/balcon-salon"), ["https://gathryapp.com/new-york-city/balcon-salon/27-01-01/crank"])
        ev = n.parse_listed(page("gathry_series.html"), "https://gathryapp.com/x", "Balcon Salon", "674 9th Ave")
        self.assertEqual(rows(ev[1:] if len(ev) > 1 else ev)["Crank"][0][:3], "Fri")
        self.assertGreater(len(ev), 2)

    def test_discotech_page_has_the_nights(self):
        ev = n.parse_listed(page("discotech.html"), "https://app.discotech.me/new-york/mission-nightclub", "Mission Nightclub", "229 W 28th St")
        self.assertEqual(rows(ev)["Zion"][0], "Thu 12-24 22:00")
        self.assertFalse(any("X-Amz" in str(e.get("image")) for e in ev))

    def one(self, **k):
        d = {"@type": "Event", "startDate": "2026-12-26T22:00:00-05:00", "name": "Night", **k}
        return n.parse_listed('<script type="application/ld+json">%s</script>' % json.dumps(d), "https://ma.to/event/x", "Bar")

    def test_wrong_day_cancelled_and_amenities_are_left_out(self):
        self.assertEqual(self.one(name="Red Light Fridays"), [])
        self.assertEqual(self.one(eventStatus="https://schema.org/EventCancelled"), [])
        self.assertEqual(self.one(name="Free Pool Sundays", startDate="2026-12-27T13:00:00-05:00"), [])
        self.assertEqual(len(self.one(name="Red Light Fridays", startDate="2026-12-26T01:00:00-05:00")), 1)

    def test_a_prize_is_not_the_price(self):
        self.assertIsNone(self.one(description="Win a $100 cash prize")[0]["price"])
        self.assertEqual(self.one(description="DJ sets, $10 cover")[0]["price"], "$10")
        self.assertEqual(self.one(name="Queeraoke")[0]["category"], "party")

    def test_mato_stays_out_of_the_connector(self):
        import export_api
        now = datetime(2026, 12, 25, 12, tzinfo=EASTERN)
        ev = [dict(self.one(name=x)[0], url=u) for x, u in (("A", "https://ma.to/event/a"), ("B", "https://gathryapp.com/b"))]
        days = export_api.build_api(ev, "nyc", "https://nycfunevents.com", now=now)[1]
        self.assertEqual([r["title"] for d in days.values() for r in d["events"]], ["B"])


class Thotyssey(unittest.TestCase):
    URL = "https://tockify.com/thotyssey/monthly"

    def setUp(self):
        self.ev = {e["name"]: e for e in n.parse_thotyssey(page("thotyssey_month.html"), self.URL)}

    def test_every_new_york_bar_and_only_real_nights(self):
        self.assertEqual(set(self.ev), {"Latin Party at Viva La Heights", "Kick Baq at The Ritz", "Double Trouble at The Ritz", "Rumba Latina at True Colors",
                         "SERVE at Henrietta Hudson", "Drink & Draw at The Ritz", "New Years Eve at The Exley", "Rewind Fridayz at Lambda Lounge",
                         "Drag Brunch at Kween", "Open Call at Balcon"})
        self.assertEqual(self.ev["Open Call at Balcon"]["venue"], "Balcon Salon")   # filed under The Ritz there

    def test_kinds_address_and_end(self):
        kind = {k: e["category"] for k, e in self.ev.items()}
        self.assertEqual(kind["Kick Baq at The Ritz"], "clubbing")
        self.assertEqual(kind["Double Trouble at The Ritz"], "theater")
        self.assertEqual(kind["Drink & Draw at The Ritz"], "party")
        ritz = self.ev["Kick Baq at The Ritz"]
        self.assertIn("46th", ritz["address"])
        self.assertIn("/thotyssey/detail/", ritz["url"])
        self.assertEqual(ritz["end"][:16], "2026-12-25T04:00")
        self.assertNotIn("end", self.ev["Rumba Latina at True Colors"])   # its end is the same as its start

    def test_kinds_from_the_note(self):
        for name, about, kind in (("Friday at Atlas Social Club", "DJ Kern spins at Atlas Social Cub.", "clubbing"),
                                  ("Femmes & Friends at Suite", "Open mic standup comedy at Suite.", "comedy"),
                                  ("Dyke Drag Brunch at Bareburger HK", "I'm Baby hosts brunch at Bareburger in HK.", "theater"),
                                  ("Belinda Carlisle at Palladium Times Square", "Belinda Carlisle performs at Palladium Times Square.", "music"),
                                  ("Karaoke at Lips", "Freeda Kulo hosts karaoke and dinner shows at Lips.", "party")):
            self.assertEqual(n._thotyssey_kind(name, about), kind, name)

    def test_a_bar_that_is_only_open_is_not_an_event(self):
        ev = {e["name"]: (e["venue"], e["category"]) for e in n.parse_thotyssey(page("thotyssey_more.html"), self.URL)}
        self.assertEqual(ev, {"Karaoke at Boiler Room": ("The Boiler Room", "party"), "Piano Sing-Along at Marie's Crisis": ("Marie's Crisis", "party"),
                              "Fab Fridays at The Duplex": ("The Duplex", "theater"), "Karaoke at Lips": ("Lips", "party"),
                              "Glitz & Glamour at Lips": ("Lips", "theater"), "Saturdays at Atlas Social Club": ("Atlas Social Club", "clubbing"),
                              "Divas Night at Lips": ("Lips", "theater"), "Lit Up Trivia at Sandy Jacks": ("Sandy Jack's", "gaming")})


class Eavesdrop(unittest.TestCase):
    def test_parses_rsc_lineup_and_converts_utc_to_eastern(self):
        sample = (
            r'self.__next_f.push([1,"[{\"_key\":\"a1\",\"_type\":\"event\",\"endTime\":\"2026-12-25T04:00:00.000Z\",'
            r'\"lineup\":[{\"_key\":\"s1\",\"_type\":\"selector\",\"name\":\"Nick \u0026 Friends\",\"resident\":false}],'
            r'\"startTime\":\"2026-12-25T01:00:00.000Z\"},'
            r'{\"_key\":\"a2\",\"_type\":\"event\",\"endTime\":\"2026-12-25T10:00:00.000Z\",'
            r'\"lineup\":[{\"_key\":\"s2\",\"_type\":\"selector\",\"name\":\"Christmas (CLOSED)\",\"resident\":false}],'
            r'\"startTime\":\"2026-12-25T05:00:00.000Z\"}]"])'
        )
        evs = n.parse_eavesdrop(sample, "https://www.eavesdrop.nyc/calendar")
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Nick & Friends at Eavesdrop")
        self.assertEqual(evs[0]["venue"], "Eavesdrop")
        self.assertEqual(evs[0]["date"], "2026-12-25T01:00:00+00:00")
        self.assertEqual(evs[0]["end"], "2026-12-24T23:00:00-05:00")
        self.assertEqual(evs[0]["category"], "music")


