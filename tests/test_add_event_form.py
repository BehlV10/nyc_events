"""Add Event form: say an event is added only when the server accepted it.

Dec 2026: the form showed the submission in the visitor's own browser and said "It is now live in
your feed" whatever happened. No submission endpoint is set for this site, so no submission ever
reached it."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
        self.assertLess(h.index("if (!sent)"), h.index("showFormStatus('🎉"))

    def test_without_endpoint_says_not_taking_submissions(self):
        self.assertIn("not taking event submissions yet", self.handler)


if __name__ == "__main__":
    unittest.main()
