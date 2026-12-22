import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import browser_pages as b

POST = """## 📅 THURSDAY, DEC 31
* **[Old](https://a.com/old)** @ A · 7PM
## 📅 FRIDAY, JAN 1
* **[Jazz (late) Set](https://a.com/jazz_(late))** @ A · 9PM — Fun
## 🎄 ALL WEEKEND (FRI–SUN)
* **[Market](https://b.com/m)** @ B
"""


class BrowserPagesTest(unittest.TestCase):
    def test_weekend(self):
        for d in (24, 26, 27):
            self.assertEqual(b.weekend(date(2026, 12, d)), (date(2026, 12, 25), date(2026, 12, 27)))

    def test_only_weekend_picks_are_taken(self):
        with tempfile.TemporaryDirectory() as t:
            for f in ("nyc_weekday_2026-12-28.md", "nyc_weekend_2027-01-01.md", "nyc_weekend_2026-12-25.md"):
                with open(os.path.join(t, f), "w", encoding="utf-8") as h:
                    h.write(POST)
            found, files = b.weekend_picks(t, date(2027, 1, 1), date(2027, 1, 3))
        self.assertEqual(files, ["nyc_weekday_2026-12-28.md", "nyc_weekend_2027-01-01.md"])
        self.assertEqual({k: v["day"] for k, v in found.items()}, {"https://a.com/jazz_(late)": "2027-01-01", "https://b.com/m": "all weekend"})

    def test_a_refusing_site_is_asked_once_and_problems_come_first(self):
        asked = []

        def get(url, session, agent):
            asked.append(url)
            return ("refused", "") if "no.com" in url else ("dead", "") if "gone" in url else ("ok", "<h1>x</h1>")
        found = {u: {"event": "Jazz", "link": u, "day": "2027-01-01"} for u in ("https://no.com/1", "https://no.com/2", "https://ok.com/gone", "https://ok.com/x")}
        fine, look = b.sort_picks(found, date(2027, 1, 1), get=get)
        self.assertEqual(sum("no.com" in u for u in asked), 1)
        self.assertEqual([p["link"] for p in fine], ["https://ok.com/x"])
        self.assertEqual(look[0]["why"], "page not found")
        self.assertEqual(len(look), 3)

    def test_rotation_takes_the_oldest_and_skips_bot_checks(self):
        refused = [{"link": f"https://{h}/e"} for h in ("a.com", "a.com", "b.com", "new.com", "www.harvard.com")]
        got = b.rotation(refused, {"a.com": "2026-12-17", "b.com": "2026-12-10"}, 2)
        self.assertEqual([e["link"] for e in got], ["https://new.com/e", "https://b.com/e"])


if __name__ == "__main__":
    unittest.main()
