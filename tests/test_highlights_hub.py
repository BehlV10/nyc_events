"""/highlights/: Boston's highlights page on the shared hub layout (comedy_hub "highlights")."""
import datetime as _dt
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as ch  # noqa: E402
import seo  # noqa: E402
from scrapers import EASTERN  # noqa: E402

PICKS = [{"match": {"name_contains": "bonobo"}, "note": "Live set.", "badge": "✨ Editor's pick"},
         {"match": {"name_contains": "family day"}, "auto": True}]


def _ev(name, venue, days, category="music"):
    t = _dt.datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "category": category, "url": "https://t/" + name.replace(" ", ""),
            "image": "https://img/" + name.replace(" ", "") + ".jpg"}


class HighlightsHub(unittest.TestCase):
    def test_hub_is_on_the_shared_layout(self):
        self.assertEqual(seo.HUBS["highlights"]["style"], "highlights")
        self.assertIn("highlights", ch.PROFILES)
        self.assertEqual(seo.HUB_REDIRECTS["event-highlights"], "highlights")

    def test_only_picks_are_listed_whatever_the_category(self):
        evs = [_ev("Bonobo", "Brooklyn Paramount", 2), _ev("Museum Family Day", "AMNH", 3, category="family"),
               _ev("Some Other Show", "Brooklyn Paramount", 4)]
        with mock.patch("template._load_highlights", return_value=PICKS):
            got = seo.hub_events(seo.HUBS["highlights"], [("d", evs)])
        self.assertEqual([e["name"] for e in got], ["Bonobo", "Museum Family Day"])

    def test_page_has_the_carousel_and_editors_picks(self):
        evs = [_ev("Bonobo", "Brooklyn Paramount", 2), _ev("Museum Family Day", "AMNH", 3, category="family")]
        with mock.patch("template._load_highlights", return_value=PICKS):
            hero, _f, body = ch.render_body(evs, lambda e: "brooklyn", lambda e: False, "", "", "", {},
                                            kind="highlights", big_rooms=("brooklyn paramount",))
        self.assertIn("Top Editor&#x27;s Picks", hero.replace("'", "&#x27;"))
        self.assertIn("Bonobo", re.search(r'id="ch-carousel">(.*)', hero, re.S).group(1))
        self.assertIn("Editor&#x27;s Pick", hero.replace("'", "&#x27;"))

    def test_nav_links_the_hub(self):
        nav = seo._hub_nav("highlights")
        self.assertIn('href="../highlights/" class="active" aria-current="page">Highlights</a>', nav)
        self.assertNotIn("event-highlights", nav)


if __name__ == "__main__":
    unittest.main()
