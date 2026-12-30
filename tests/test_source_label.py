"""The names in the venue filter: what visitors read, never our own notes on a source."""
import unittest

from template import source_label


class SourceLabel(unittest.TestCase):
    def test_our_own_notes_are_left_out(self):
        for raw, shown in (("Brooklyn Bowl (own calendar)", "Brooklyn Bowl"),
                           ("Le Pistol (own Partiful)", "Le Pistol"),
                           ("AllEvents: Astoria (all)", "Astoria (AllEvents)"),
                           ("Meetup group: fun-things-to-do-in-nyc-at-night", "Fun Things to Do in NYC at Night (Meetup)"),
                           ("Unveiled (DICE)", "Unveiled (via DICE)")):
            with self.subTest(raw=raw):
                self.assertEqual(source_label(raw), shown)

    def test_a_plain_name_stays_as_it_is(self):
        for name in ("Pioneer Works", "Union Hall (Brooklyn)", "92NY"):
            self.assertEqual(source_label(name), name)


if __name__ == "__main__":
    unittest.main()
