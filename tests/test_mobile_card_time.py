"""Phones show each card's time in small text at the start of its venue line."""
import os
import unittest

SRC = open(os.path.join(os.path.dirname(__file__), "..", "template.py"), encoding="utf-8").read()


class MobileCardTimeTest(unittest.TestCase):
    def test_on_the_hour_cards_keep_their_time(self):
        # The old rule hid a 7:00 card's time behind the "7 PM" chip, which scrolls away.
        self.assertNotIn("on-hour-only", SRC)

    def test_venue_line_time_is_phone_only(self):
        self.assertIn(".vt-time {{ display: none; }}", SRC)  # desktop keeps its time column
        mobile = SRC[SRC.index("@media (max-width: 860px)"):]
        self.assertIn(".event.vt-only .when {{", mobile)
        self.assertIn("display: inline;", mobile[mobile.index(".vt-time {{"):])

    def test_filter_copies_time_and_alt_times_into_venue_line(self):
        self.assertIn("vt.className = 'vt-time'", SRC)
        self.assertIn("w.querySelectorAll('.when-alt').forEach(a => vt.append(' ', a.cloneNode(true)))", SRC)
        self.assertIn("vtag.prepend(vt)", SRC)


if __name__ == "__main__":
    unittest.main()
