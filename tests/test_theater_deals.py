"""theater_deals: parse bwayrush and TodayTix pages, keep the last good snapshot, render the board."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import theater_deals as T  # noqa: E402

BWAYRUSH = """<html><script>kit.start(app, element, { node_ids: [0, 2], data: [{type:"data",data:{},uses:{}},
{type:"data",data:{shows:[{id:215,title:"Aladdin",theater:"New Amsterdam Theatre",theater_level:"broadway",
link:"https://aladdinthemusical.com/",start:"2014-02-26",open:"2014-03-20",end:null,note:null,
thisweek:[{m:null,e:null},{m:null,e:"19:00"},{m:"13:00",e:"19:00"},{m:null,e:null},{m:"14:00",e:"19:30"},
{m:"14:00",e:"19:30"},{m:"15:00",e:null}],rush:null,lotto:[{id:7,price:"$35",fee:"",type:"digital",
link:"https://lottery.broadwaydirect.com/show/aladdin/",note:"",expire:"",new_till:"",special_name:void 0}],
sro:{id:6,price:"$45",fee:null,type:null,link:null,note:null},special:null},
{id:9,title:"Soon \\"Show\\"",theater:"Booth Theatre",theater_level:"broadway",link:"",start:"2027-03-01",
open:"2027-03-20",end:null,note:null,thisweek:[{m:null,e:null},{m:null,e:null},{m:null,e:null},{m:null,e:null},
{m:null,e:null},{m:null,e:null},{m:null,e:null}],rush:null,lotto:null,sro:null,special:null}],
currentMonday:"20261123",today:"2026-11-28",announcements:[]},uses:{}}], form: null });</script></html>"""

TODAYTIX = """<html><a href="/nyc/shows/215-aladdin-on-broadway">x</a><script id="__NEXT_DATA__" type="application/json">
{"props":{"shows":[{"id":215,"displayName":"Aladdin","locationSeoName":"nyc","slug":null,"venue":"New Amsterdam Theatre",
"category":{"name":"Musicals"},"lowPriceForRegularTickets":{"value":62},"lowPriceForLotteryTickets":null},
{"id":300,"displayName":"Off Show","locationSeoName":"nyc","slug":"off-show","venue":"Small Room",
"category":{"name":"Plays"},"lowPriceForRegularTickets":{"value":39},"lowPriceForLotteryTickets":{"value":25}}]}}
</script></html>"""


class Parse(unittest.TestCase):
    def test_bwayrush(self):
        b = T.parse_bwayrush(BWAYRUSH)
        self.assertEqual(b["week_of"], "2026-11-23")
        a = b["shows"][0]
        self.assertEqual(a["week"][2], ["13:00", "19:00"])
        self.assertEqual(a["lottery"][0]["price"], "$35")
        self.assertEqual(a["sro"][0]["price"], "$45")  # one offer, not a list
        self.assertEqual(b["shows"][1]["title"], 'Soon "Show"')

    def test_todaytix(self):
        t = {s["name"]: s for s in T.parse_todaytix(TODAYTIX, "nyc")}
        self.assertEqual(t["Aladdin"]["url"], "https://www.todaytix.com/nyc/shows/215-aladdin-on-broadway")
        self.assertEqual(t["Aladdin"]["price"], 62)
        self.assertEqual(t["Off Show"]["lottery"], 25)
        self.assertEqual(t["Off Show"]["url"], "https://www.todaytix.com/nyc/shows/300-off-show")

    def test_titles_match(self):
        self.assertTrue(T._same_show("Aladdin", "Aladdin on Broadway"))
        self.assertTrue(T._same_show("MJ", "MJ The Musical"))
        self.assertTrue(T._same_show("Adia & Clora Snatch Joy", "Adia and Clora Snatch Joy - Boston"))
        self.assertFalse(T._same_show("Wicked", "Wicked Little Letters Comedy Night"))


class Snapshot(unittest.TestCase):
    def test_failed_fetch_keeps_last_copy(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.json")
            pages = {T.BWAYRUSH_URL: BWAYRUSH, T.TODAYTIX_URL["nyc"]: TODAYTIX}
            now = dt.datetime(2026, 11, 29, 12, tzinfo=dt.timezone.utc)
            snap = T.refresh("nyc", path, now=now, fetch=lambda u: pages[u])
            self.assertEqual(len(snap["broadway"]["shows"]), 2)

            def down(u):
                raise OSError("blocked")
            later = T.refresh("nyc", path, now=now + dt.timedelta(days=1), fetch=down)
            self.assertEqual(len(later["broadway"]["shows"]), 2)
            self.assertEqual(len(later["todaytix"]), 2)
            # fresh enough: no fetch at all
            T.refresh("nyc", path, now=now + dt.timedelta(hours=1), fetch=down)
            self.assertEqual(json.load(open(path))["fetched_at"], now.isoformat(timespec="seconds"))


class Render(unittest.TestCase):
    def test_nyc_board(self):
        snap = {"broadway": T.parse_bwayrush(BWAYRUSH), "todaytix": T.parse_todaytix(TODAYTIX, "nyc"),
                "fetched_at": "2026-11-29T12:00:00+00:00"}
        html = T.render("nyc", dt.date(2026, 11, 25), snap=snap)
        self.assertIn("Aladdin", html)
        self.assertIn("1pm<br>7pm", html)                      # Wednesday's two shows
        self.assertIn("lottery.broadwaydirect.com/show/aladdin", html)
        self.assertIn("from $62", html)                        # TodayTix price on the Broadway card
        self.assertIn("Coming soon to Broadway (1)", html)     # not playing this week
        self.assertIn("Off-Broadway &amp; more on TodayTix (1)", html)
        self.assertIn("bwayrush.com", html)
        self.assertIn(T.PLAYBILL_POLICIES_URL, html)
        self.assertIn("Digital lottery", html)
        self.assertIn("Wed, Nov 25 – Tue, Dec 1", html)
        # Later in the week: starts at Wed 25 and circles back to Mon 30 / Tue 1 instead of past dates
        self.assertNotIn("td-past", html)
        self.assertLess(html.index("Wed 25"), html.index("Sun 29"))
        self.assertLess(html.index("Sun 29"), html.index("Mon 30"))
        self.assertLess(html.index("Mon 30"), html.index("Tue 1"))

    def test_nyc_week_wrap_uses_calendar_and_respects_closing_date(self):
        tz = dt.timezone(dt.timedelta(hours=-5))
        snap = {
            "broadway": {
                "week_of": "2026-11-23",
                "shows": [
                    {
                        "title": "Aladdin", "theater": "New Amsterdam", "link": "", "level": "broadway",
                        "start": "2014-02-26", "open": "2014-03-20", "end": None, "note": "",
                        "week": [[], ["19:00"], ["13:00", "19:00"], [], ["14:00", "19:30"], ["14:00", "19:30"], ["15:00"]],
                        "rush": [{"price": "$45", "type": "in-person", "fee": "", "note": "", "link": ""}],
                        "lottery": [{"price": "$35", "type": "digital", "fee": "", "note": "", "link": "https://x/lotto"}],
                        "sro": [], "special": [],
                    },
                    {
                        "title": "Closing Show", "theater": "Booth", "link": "", "level": "broadway",
                        "start": "2026-10-01", "open": "2026-10-15", "end": "2026-11-29", "note": "",
                        "week": [["19:00"], ["19:00"], ["19:00"], ["19:00"], ["19:00"], ["19:00"], ["15:00"]],
                        "rush": [{"price": "$49", "type": "mobile", "fee": "", "note": "", "link": "https://todaytix.com/x"}],
                        "lottery": [{"price": "$10", "type": "in-person", "fee": "", "note": "", "link": "https://instagram.com/p/x"}],
                        "sro": [], "special": [],
                    },
                ],
            },
            "todaytix": [],
        }
        events = [{"name": "Aladdin", "venue": "New Amsterdam", "url": "https://x/a",
                   "_time": dt.datetime(2026, 12, 1, 20, 0, tzinfo=tz)}]  # shifted to 8pm next Tue
        html = T.render("nyc", dt.date(2026, 11, 27), snap=snap, events=events)
        # Fri 27 .. Thu 3
        self.assertIn("Fri, Nov 27 – Thu, Dec 3", html)
        self.assertIn("8pm", html)  # calendar override for Tue Dec 1
        # Split filter buttons present
        for label in ("Digital rush", "Physical rush", "Digital lottery", "Physical lottery"):
            self.assertIn(label, html)
        self.assertIn('data-flags="lottery-digital rush-physical"', html)
        self.assertIn('data-flags="lottery-physical rush-digital"', html)
        # Closing Show ends Sun Nov 29 so Mon 30..Thu 3 must be empty ("—")
        closing_card = html.split("Closing Show", 1)[1].split("</article>", 1)[0]
        self.assertIn('<span class="td-dname">Mon 30</span>—', closing_card)

    def test_next_week_never_copies_this_weeks_times(self):
        """Dec 28, 2026: a holiday week's extra Monday shows were printed on the dark Monday after it."""
        tz = dt.timezone(dt.timedelta(hours=-5))
        show = {"title": "Chicago", "theater": "Ambassador Theatre", "link": "", "level": "broadway", "start": "1996-10-23",
                "open": "", "end": None, "note": "", "week": [["19:00"], ["14:00", "19:00"], ["19:00"], [], ["20:00"], ["20:00"], ["19:00"]],
                "rush": [], "lottery": [], "sro": [], "special": []}
        snap = {"broadway": {"week_of": "2026-12-28", "shows": [show]}, "todaytix": []}
        events = [{"name": "Chicago", "venue": "Alamo Drafthouse (Staten Island)", "_time": dt.datetime(2027, 1, 4, 18, 45, tzinfo=tz)},
                  {"name": "Chicago", "venue": "Ambassador Theatre-NY (New York, NY)", "_time": dt.datetime(2027, 1, 5, 19, 30, tzinfo=tz)}]
        html = T.render("nyc", dt.date(2026, 12, 30), snap=snap, events=events)
        self.assertIn('Mon 4</span>TBA</div>', html)     # not 7pm (this Monday) and not the film's 6:45pm
        self.assertIn('Tue 5</span>7:30pm</div>', html)
        self.assertIn('Thu 31</span>—</div>', html)      # this week's schedule does say there is no show
        self.assertIn("From Mon, Jan 4, times come from ticket listings", html)
        self.assertNotIn("times come from ticket listings", T.render("nyc", dt.date(2026, 12, 28), snap=snap))

    def test_offer_digital_classification(self):
        self.assertTrue(T._is_digital_offer({"type": "digital", "link": ""}))
        self.assertTrue(T._is_digital_offer({"type": "mobile", "link": "https://todaytix.com/x"}))
        self.assertTrue(T._is_digital_offer({"type": "club 2064", "link": "https://socialtoaster.com/x"}))
        self.assertFalse(T._is_digital_offer({"type": "in-person", "link": "https://instagram.com/p/x"}))
        self.assertFalse(T._is_digital_offer({"type": "student", "link": ""}))
        self.assertFalse(T._is_digital_offer({"type": "30 under 30", "link": ""}))

    def test_boston_board_uses_calendar_and_lucky_seat(self):
        tz = dt.timezone(dt.timedelta(hours=-5))
        today = dt.date(2026, 11, 29)
        snap = {"todaytix": [{"name": "Snatch Joy", "venue": "Huntington", "price": 22, "lottery": None,
                              "url": "https://www.todaytix.com/boston/shows/1-snatch-joy"},
                             {"name": "Arcadia", "venue": "Central Square Theater", "price": 25, "lottery": None,
                              "url": "https://www.todaytix.com/boston/shows/2-arcadia"}]}
        events = [{"name": "Snatch Joy - Boston", "venue": "Huntington", "url": "https://x/joy",
                   "_time": dt.datetime(2026, 12, 1, 19, 0, tzinfo=tz)},
                  {"name": "Central Square Theater: Arcadia", "venue": "Central Square Theater", "url": "https://x/a",
                   "_time": dt.datetime(2027, 2, 4, 19, 30, tzinfo=tz)}]
        lucky = [{"name": "Snatch Joy", "venue": "Huntington", "price": 30.0, "url": "https://www.luckyseat.com/x",
                  "closes": "2026-12-05T00:00:00Z"}]
        html = T.render("boston", today, snap=snap, events=events, lucky=lucky)
        self.assertIn("7pm", html)
        self.assertIn("$30", html)
        self.assertIn("Later this season on TodayTix (1)", html)
        self.assertIn("from Feb 4", html)

    def test_nothing_to_show(self):
        self.assertEqual(T.render("nyc", dt.date(2026, 11, 29), snap={}), "")


if __name__ == "__main__":
    unittest.main()
