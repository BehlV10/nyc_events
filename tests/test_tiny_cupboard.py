"""The Tiny Cupboard's game bar schedule, run out of the site's JavaScript bundle (tiny_cupboard.py)."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import tiny_cupboard as tc  # noqa: E402

# The real bundle's shape: minified names, a borrowed date formatter (ie) and lookup (DW), dated exceptions.
BUNDLE = r'''x=1;const nJ=()=>{const[e,t]=p.useState(null),r={"2026-12-19":[{title:"🎃 Winter Market",time:"1:30pm-2am",description:"Vendors and \"treats\""}],"2026-12-25":[{title:"🎄 Xmas Party",time:"7pm"}]},s=a=>{var y;if(!a)return[];const i=ie(a,"yyyy-MM-dd"),o=[];if(r[i]&&o.push(...r[i]),i==="2026-12-26")return[{title:"🔒 Private Event",time:"12pm-5pm"}];{const w=DW(a.getDay());w&&o.push({title:`${w.title}`,time:"3pm"})}switch(a.getDay()){case 1:o.push({title:"📖 Poetry, Literary & Performance Open Mic",time:"6:30pm-8pm",description:"Free — just grab a drink.",rsvpLink:"/poetry-open-mic"}),i!=="2026-12-21"&&o.push({title:"♟️ Chess Club",time:"6:30pm",rsvpLink:"https://discord.gg/x"}),o.push({title:"🎭 Stand Up Comedy",time:"8pm"}),o.push({title:"Open Mic",time:"11pm"});break;case 5:o.push({title:"🎤 Free Karaoke",time:"11:30pm"});break}return o};return n.jsxs("div",{children:[n.jsx("title",{children:"Events & Game Nights Brooklyn | Weekly Schedule | The Tiny Cupboard"})]})};'''
PAGE = '<script type="module" crossorigin src="/assets/main-abc.js"></script>'


def fetch(*days, bundle=BUNDLE, **kw):
    return tc.fetch(lambda u: bundle if u.endswith(".js") else PAGE, [date.fromisoformat(d) for d in days], **kw)


class TinyCupboardTest(unittest.TestCase):
    def test_monday_has_the_poetry_open_mic_and_not_the_comedy_clubs_shows(self):
        poetry, chess = fetch("2026-12-14")
        self.assertEqual(poetry["name"], "Poetry, Literary & Performance Open Mic")
        self.assertEqual((poetry["date"], poetry["end"]), ("2026-12-14T23:30:00+00:00", "2026-12-15T01:00:00+00:00"))
        self.assertEqual((poetry["price"], poetry["url"]), ("Free", "https://tinycupboardgames.com/poetry-open-mic"))
        self.assertEqual((chess["name"], chess["price"], chess["url"]), ("Chess Club", None, tc.PAGE_URL))

    def test_the_sites_own_exceptions_apply(self):
        self.assertEqual([e["name"] for e in fetch("2026-12-21")], ["Poetry, Literary & Performance Open Mic"])

    def test_one_off_past_midnight(self):
        market, = fetch("2026-12-19")
        self.assertEqual((market["name"], market["end"]), ("Winter Market", "2026-12-20T07:00:00+00:00"))

    def test_holidays_drop_weekly_nights_but_keep_one_offs(self):
        names = [e["name"] for e in fetch("2026-12-25", cancelled=lambda d, n: d == date(2026, 12, 25))]
        self.assertEqual(names, ["Xmas Party"])

    def test_private_event_or_changed_site_raises_instead_of_emptying_the_source(self):
        for kw in ({}, {"bundle": "nothing here"}):
            with self.assertRaises(ValueError):
                fetch("2026-12-26", **kw)

    def test_categories_follow_the_title_at_this_venue_only(self):
        cat = lambda n, d="comedy", v="The Tiny Cupboard (Brooklyn, NY)": scrapers.guess_category(n, d, venue=v)
        for name, want in (("Poetry, Literary & Performance Open Mic", "books"), ("New Talent Open Mic Show", "comedy"),
                           ("Best of Brooklyn Stand-Up Comedy", "comedy"), ("Free Paint & Sip Night", "art"),
                           ("Free Karaoke", "music"), ("Chess Club", "gaming"), ("Free Movie Night", "film")):
            self.assertEqual(cat(name), want, name)
        self.assertEqual(cat("Catan Club", "gaming"), "gaming")
        self.assertEqual(cat("Poetry Night", v="Comedy Cellar"), "comedy")


if __name__ == "__main__":
    unittest.main()
