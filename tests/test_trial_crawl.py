import os
import re
import sys
import types
import unittest
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import trial_crawl as t  # noqa: E402


def workflow(name):
    with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
        return f.read()


class TrialCrawl(unittest.TestCase):
    def test_reports_what_a_check_changed(self):
        a, b, c = ({"name": n, "date": "2027-01-01T20:00", "price": "$5", "url": n} for n in "ABC")
        results, log = [{"venue": "V", "events": [a, b, c]}], []

        def check(res):
            res[0]["events"] = [a, b]
            a["price"], b["sold_out"] = "$9", True
        m = types.SimpleNamespace(__name__="m", check=check)
        t.watch(m, "check", log, 0, lambda: False)
        m.check(results)
        self.assertEqual({k: len(v) for k, v in log[0]["changes"].items() if v}, {"removed": 1, "price": 1, "sold out": 1})
        text = t.report(log, Counter({("_fetch", "answered"): 2}), 50, 65, 2)
        self.assertIn("$5 -> $9", text)
        self.assertIn("fetch: answered x2", text)

    def test_refusals_are_counted_and_still_raised(self):
        class Refused(Exception):
            response = types.SimpleNamespace(status_code=403)

        def fetch(ids):
            raise Refused()
        m, seen = types.SimpleNamespace(f=fetch), Counter()
        t.count_answers(m, "f", seen)
        with self.assertRaises(Refused):
            m.f([])
        self.assertEqual(seen, {("f", "Refused 403"): 1})

    def test_the_trial_publishes_nothing_and_has_the_live_time_budget(self):
        trial, budget = workflow("trial-crawl.yml"), r'SCRAPE_SOFT_DEADLINE_SECS: "(\d+)"'
        self.assertEqual(re.findall(budget, trial), re.findall(budget, workflow("scrape.yml")))
        self.assertNotRegex(trial, r"wrangler|CLOUDFLARE|git push|: write|publish_api|actions/cache@")


if __name__ == "__main__":
    unittest.main()
