"""A push to main rebuilds from the last snapshot, so sources merged since that scrape are scraped into it
(scripts/scrape_sources.py --new in scrape.yml). Without it a new source waited for the next full scrape:
Victoria Rushton's figure drawing (Dec 2026) did, after the full scrape started for it was replaced in the
queue by a later push."""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("scrape_sources", os.path.join(ROOT, "scripts", "scrape_sources.py"))
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)


def _scraper(url, ua):
    return []


VENUES = [
    {"name": "Old Venue", "url": "https://old.example", "scraper": _scraper},
    {"name": "New Venue", "url": "https://new.example", "scraper": _scraper},
    {"name": "AMNH Origami Holiday Tree", "url": "https://amnh.example", "scraper": ss.scrapers.scrape_holiday_display},
]


class NewSources(unittest.TestCase):
    def test_sources_missing_from_the_snapshot(self):
        data = {"venues": [{"venue": "Old Venue", "events": []}, {"venue": "Seasonal display: The Origami Holiday Tree"}]}
        self.assertEqual(ss.new_sources(data, VENUES), {"New Venue"})

    def test_holiday_displays_count_only_without_the_editor_desk(self):
        data = {"venues": [{"venue": "Old Venue", "events": []}]}
        self.assertEqual(ss.new_sources(data, VENUES), {"New Venue", "AMNH Origami Holiday Tree"})

    def test_a_source_that_found_nothing_is_not_new(self):
        data = {"venues": [{"venue": n, "events": []} for n in ("Old Venue", "New Venue")]
                + [{"venue": "Seasonal display: X"}]}
        self.assertEqual(ss.new_sources(data, VENUES), set())

    def test_the_rushton_source_is_picked_when_missing(self):
        names = ss.new_sources({"venues": [{"venue": "Seasonal display: X"}]}, ss.scrapers.VENUES)
        self.assertIn("Victoria Rushton Figure Drawing (Salon on Kingston)", names)

    def test_workflow_scrapes_new_sources_on_a_snapshot_rebuild(self):
        with open(os.path.join(ROOT, ".github", "workflows", "scrape.yml")) as f:
            wf = f.read()
        self.assertIn("scripts/scrape_sources.py --file events.json --new", wf)
        step = wf[wf.index("Scrape sources added since the snapshot"):]
        self.assertIn("if: steps.restore.outputs.scrape == 'false'", step.split("- name:")[0])
        self.assertIn("continue-on-error: true", step.split("- name:")[0])
        # and before the site is built from the snapshot
        self.assertLess(wf.index("--new --max"), wf.index("server.py export html index.html"))


if __name__ == "__main__":
    unittest.main()
