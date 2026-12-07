"""Long runs (date-less listings with an end date) on the neighbourhood pages and the theater guide."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import seo  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from test_area_lists import SITE, _sample  # noqa: E402

LA_MAMA = (40.7262, -73.9905)


def _run(name, days, venue="La MaMa", cat="theater", lat=LA_MAMA[0], lng=LA_MAMA[1]):
    ends = (datetime.now(EASTERN).date() + timedelta(days=days)).isoformat()
    return {"name": name, "date": None, "ends": ends, "_exhibition": True, "venue": venue, "category": cat,
            "url": f"https://lamama.org/{name.lower().replace(' ', '-')}/", "lat": lat, "lng": lng}


class RunningNow(unittest.TestCase):
    def test_closing_soonest_first_one_per_show_ended_dropped(self):
        items = seo.running_now([_run("To The Playground", 14), _run("Puppet Festival 2026", 0),
                                 _run("Puppet Festival", 0, venue="La Mama (East Village)"), _run("Gone", -1)])
        self.assertEqual([e["name"] for e in items], ["Puppet Festival 2026", "To The Playground"])
        self.assertEqual(seo._through(items[0]["ends"]), "Last day today")
        self.assertTrue(seo._through(items[1]["ends"]).startswith("Through "))
        self.assertEqual(seo._through(None), "Ongoing")

    def test_on_the_neighbourhood_page_and_theater_guide(self):
        ongoing = [_run("To The Playground", 14), _run("A Gallery Show", 30, venue="Some Gallery", cat="art")]
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 8, 1, SITE, ongoing=ongoing)
            ev = open(os.path.join(d, "neighborhoods", "east-village", "index.html")).read()
            self.assertIn('<section class="run-now"', ev)
            self.assertIn("To The Playground", ev)
            self.assertIn("A Gallery Show", ev)
            theater = open(os.path.join(d, "theater", "index.html")).read()
            self.assertIn("To The Playground", theater)
            self.assertNotIn("A Gallery Show", theater)

    def test_no_strip_without_runs(self):
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 8, 1, SITE)
            self.assertNotIn('<section class="run-now"', open(os.path.join(d, "theater", "index.html")).read())


if __name__ == "__main__":
    unittest.main()
