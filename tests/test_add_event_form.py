"""Add Event form: say an event is added only when the server accepted it.

Dec 2026: the form showed the submission in the visitor's own browser and said "It is now live in
your feed" whatever happened. No submission endpoint is set for this site, so no submission ever
reached it."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class AddEventFormTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "template.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.index("communityForm.addEventListener('submit'")
        cls.handler = src[start:src.index("function showFormStatus", start)]

    def test_no_false_success(self):
        h = self.handler
        self.assertNotIn("now live in your feed", h)
        self.assertNotIn("injectUserEventIntoDOM(newEvent)", h)
        self.assertIn("resp.ok", h)
        self.assertLess(h.index("if (!sent)"), h.index("showFormStatus('Thanks!"))

    def test_without_endpoint_says_not_taking_submissions(self):
        self.assertIn("not taking event submissions yet", self.handler)

    def test_form_uses_the_submission_worker_on_nyc_only(self):
        import template
        self.assertIn("{submission_endpoint_js}", self.handler)
        saved = os.environ.pop("EVENT_SUBMISSION_ENDPOINT", None)
        try:
            self.assertEqual(template.submission_endpoint(), template.DEFAULT_SUBMISSION_ENDPOINT)
            self.assertEqual(template.submission_endpoint(object()), "")   # SF / Chicago pages
            os.environ["EVENT_SUBMISSION_ENDPOINT"] = ""
            self.assertEqual(template.submission_endpoint(), "")           # turned off
        finally:
            os.environ.pop("EVENT_SUBMISSION_ENDPOINT", None)
            if saved is not None:
                os.environ["EVENT_SUBMISSION_ENDPOINT"] = saved

    def test_time_is_sent_without_a_fixed_offset(self):
        self.assertIn("const isoDate = `${{dateVal}}T${{timeVal}}:00`;", self.handler)
        self.assertIn("approved", self.handler)

    def test_venue_suggestion_checks_the_answer(self):
        with open(os.path.join(ROOT, "template.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.index("suggestVenueForm.addEventListener('submit'")
        h = src[start:src.index("repositionPastBanner();", start)]
        self.assertIn("resp.ok", h)
        self.assertLess(h.index("if (!venueSent)"), h.index("showVenueFormStatus('Venue suggestion received!"))


if __name__ == "__main__":
    unittest.main()
