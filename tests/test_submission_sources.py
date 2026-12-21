"""Submitted websites become sources on their own (Dec 2026, ported from boston_events).

Every Add Event submission and venue suggestion names a website. scripts/probe_source.py tries the
generic scrapers on it: a hit becomes a pull request adding it to discovered_sources.json, which
scripts/ai_review.py merges when the model says it's clearly a real NYC venue; a site no generic
scraper reads becomes a "Needs a scraper" issue (victoriarushton.com, a page built in the browser,
was lost this way before the Add Event form had a backend)."""
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


probe_source = _load("probe_source")
ai = _load("ai_review")

SOON = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()


def _gemini(verdict):
    resp = mock.Mock()
    resp.raise_for_status = lambda: None
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(verdict)}]}}]}
    return mock.Mock(return_value=resp)


class ProbeSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        patcher = mock.patch.object(probe_source, "known_domains", return_value={"knownvenue.com"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, payload, kind="event", scrapers=None):
        out = os.path.join(self.tmp, "probe.json")
        gh_out = os.path.join(self.tmp, "gh_out")
        open(gh_out, "w").close()
        fake = {k: (lambda url, ua: []) for k in probe_source.scrapers.GENERIC_SCRAPERS}
        fake.update(scrapers or {})
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": gh_out}), \
                mock.patch.dict(probe_source.scrapers.GENERIC_SCRAPERS, fake):
            probe_source.main(["--kind", kind, "--payload", json.dumps(payload), "--out", out])
        with open(out) as f:
            result = json.load(f)
        with open(gh_out) as f:
            outputs = dict(line.split("=", 1) for line in f.read().splitlines())
        return result, outputs

    def test_event_link_with_a_readable_calendar_becomes_a_source_pr(self):
        hit = lambda url, ua: [{"name": "Figure Drawing", "date": SOON, "url": url + "/1"}]  # noqa: E731
        result, outputs = self._run(
            {"name": "Figure Drawing", "venue": "Salon on Kingston", "url": "https://example-studio.com/drawing",
             "category": "art"}, scrapers={"squarespace": hit})
        self.assertTrue(result["found"])
        self.assertEqual(result["scraper"], "squarespace")
        self.assertEqual(outputs["found"], "true")
        self.assertEqual(outputs["branch"], "source/example-studio-com")
        self.assertIn("Salon on Kingston", outputs["title"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "probe_pr.md")))

    def test_unreadable_site_asks_for_a_scraper_in_an_issue(self):
        result, outputs = self._run(
            {"name": "Figure Drawing", "venue": "Salon on Kingston",
             "url": "https://www.victoriarushton.com/figure-drawing", "category": "art"})
        self.assertFalse(result["found"])
        self.assertEqual(outputs["needs_scraper"], "true")
        self.assertEqual(outputs["issue_prefix"], "Needs a scraper: victoriarushton.com")
        with open(os.path.join(self.tmp, "probe_issue.md")) as f:
            body = f.read()
        self.assertIn("victoriarushton.com/figure-drawing", body)
        self.assertIn("Salon on Kingston", body)

    def test_venue_suggestion_uses_its_name_and_site(self):
        hit = lambda url, ua: [{"name": "Open mic", "date": SOON}]  # noqa: E731
        result, outputs = self._run({"name": "The Back Room", "url": "https://backroom.example/events",
                                     "category": "music"}, kind="venue", scrapers={"jsonld": hit})
        self.assertTrue(result["found"])
        self.assertEqual(result["name"], "The Back Room")
        self.assertEqual(result["kind"], "venue")

    def test_ticketing_and_known_sites_are_skipped_without_an_issue(self):
        for url in ["https://lu.ma/abc123", "https://www.eventbrite.com/e/123", "https://www.instagram.com/x",
                    "https://knownvenue.com/events"]:
            result, outputs = self._run({"name": "X", "venue": "Y", "url": url})
            self.assertFalse(result["found"], url)
            self.assertNotIn("needs_scraper", outputs, url)

    def test_apply_adds_one_row_to_the_sources_list(self):
        path = os.path.join(self.tmp, "discovered_sources.json")
        with open(path, "w") as f:
            json.dump({"sources": [{"name": "Old", "url": "https://old.example"}], "pending": []}, f)
        result = {"found": True, "name": "Salon on Kingston", "venue": "Salon on Kingston", "website": "https://s.example",
                  "url": "https://s.example/events", "scraper": "squarespace", "default_category": "art"}
        self.assertTrue(probe_source.apply(result, path))
        self.assertFalse(probe_source.apply(result, path))  # not twice
        with open(path) as f:
            rows = json.load(f)["sources"]
        self.assertEqual([r["name"] for r in rows], ["Old", "Salon on Kingston"])
        self.assertEqual(rows[1]["venue"], "Salon on Kingston")
        self.assertNotIn("venue_name", rows[1])  # from an event: the site may be an organizer
        self.assertIn(rows[1]["scraper"], probe_source.scrapers.GENERIC_SCRAPERS)
        venue = dict(result, url="https://s.example/calendar", kind="venue")
        self.assertTrue(probe_source.apply(venue, path))
        with open(path) as f:
            self.assertEqual(json.load(f)["sources"][2]["venue_name"], "Salon on Kingston")
        # The site's loader reads the new rows
        loaded = probe_source.scrapers.load_discovered_sources(path)
        self.assertEqual([v["name"] for v in loaded][-2:], ["Salon on Kingston", "Salon on Kingston"])


class AiSourceReview(unittest.TestCase):
    PROBE = {"found": True, "name": "Salon on Kingston", "website": "https://s.example", "count": 4,
             "sample": [{"name": "Figure Drawing", "date": SOON}]}

    def test_approved_only_with_events_a_key_and_no_concerns(self):
        ok = _gemini({"approve": True, "reason": "Brooklyn art salon", "concerns": []})
        self.assertTrue(ai.review_source(self.PROBE, "key", post=ok)["approve"])
        worried = _gemini({"approve": True, "reason": "x", "concerns": ["may be in New Jersey"]})
        self.assertFalse(ai.review_source(self.PROBE, "key", post=worried)["approve"])
        self.assertFalse(ai.review_source(self.PROBE, "")["approve"])
        self.assertFalse(ai.review_source({"found": False}, "key")["approve"])

    def test_errors_and_the_daily_cap_leave_it_for_review(self):
        err = ai.requests.HTTPError(response=mock.Mock(status_code=429))
        v = ai.review_source(self.PROBE, "key", post=mock.Mock(side_effect=err))
        self.assertFalse(v["approve"])
        self.assertIn("quota", v["reason"])
        post = _gemini({"approve": True, "reason": "x", "concerns": []})
        with mock.patch.dict(os.environ, {"AI_CHECKS_TODAY": str(ai.DAILY_CAP)}):
            self.assertFalse(ai.review_source(self.PROBE, "key", post=post)["approve"])
        post.assert_not_called()

    def test_prompt_is_about_new_york(self):
        self.assertIn("New York City", ai.SOURCE_PROMPT)
        self.assertNotIn("Boston", ai.SOURCE_PROMPT)


class Workflow(unittest.TestCase):
    def test_every_submission_is_probed_and_only_approved_sources_merge(self):
        with open(os.path.join(ROOT, ".github", "workflows", "community-event.yml")) as f:
            wf = f.read()
        self.assertIn('probe_source.py --kind "$SUBMISSION_KIND"', wf)
        self.assertIn("if: steps.ai_source.outputs.approve == 'true'", wf)
        self.assertIn("gh pr merge", wf)
        self.assertIn("steps.probe.outputs.needs_scraper == 'true'", wf)
        self.assertIn("gh issue create", wf)


if __name__ == "__main__":
    unittest.main()
