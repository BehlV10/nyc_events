import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

import alerts_signup  # noqa: E402
import neighborhood_alerts as na  # noqa: E402


class TestNeighborhoodAlerts(unittest.TestCase):
    def test_loads_an_events_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "events.json")
            start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
            with open(path, "w") as f:
                json.dump({"venues": [{"venue": "Room", "url": "https://x.test/", "events": [
                    {"name": "A Show", "date": start, "url": "https://x.test/a", "venue": "Room"}]}]}, f)
            dated, _highlights = na._load_dated_and_highlights(path)
        self.assertEqual([e["name"] for _day, events in dated for e in events], ["A Show"])

    def test_cadence_dates_weekend_from_thursday(self):
        # 2026-12-24 is Thursday -> Fri 25, Sat 26, Sun 27
        days = na.cadence_dates("weekend", date(2026, 12, 24))
        self.assertEqual(days, [date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 27)])

    def test_cadence_dates_weekend_from_saturday(self):
        days = na.cadence_dates("weekend", date(2026, 12, 26))
        self.assertEqual(days, [date(2026, 12, 26), date(2026, 12, 27)])

    def test_cadence_dates_weekday_from_monday(self):
        # 2026-12-21 is Monday -> Mon..Thu
        days = na.cadence_dates("weekday", date(2026, 12, 21))
        self.assertEqual(days, [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)])

    def test_cadence_dates_weekly(self):
        days = na.cadence_dates("weekly", date(2026, 12, 22))
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0], date(2026, 12, 22))
        self.assertEqual(days[-1], date(2026, 12, 28))

    def test_sign_token_deterministic_and_normalized(self):
        t1 = na.sign_token("User@Example.COM ", "secret123")
        t2 = na.sign_token("user@example.com", "secret123")
        self.assertEqual(t1, t2)
        self.assertIn(".", t1)
        self.assertNotEqual(t1, na.sign_token("user@example.com", "other"))
        self.assertEqual(na.sign_token("user@example.com", ""), "")

    def test_areas_heading_and_browse_url_borough(self):
        self.assertEqual(na.areas_heading(["brooklyn"]), "Brooklyn")
        self.assertEqual(na.areas_heading(["brooklyn", "queens"]), "Brooklyn & Queens")
        self.assertEqual(na.browse_url(["brooklyn"]), "https://nycfunevents.com/brooklyn/")

    def test_render_digest_html_and_text(self):
        sub = {
            "email": "test@example.com",
            "neighborhoods": ["brooklyn"],
            "categories": ["music"],
            "cadence": "weekend",
            "free_only": False,
        }
        events = [
            {
                "name": "Late Night Jazz Trio",
                "venue": "Baby's All Right",
                "url": "https://example.com/jazz",
                "_page_slug": "late-night-jazz-trio",
                "_time": datetime(2026, 12, 25, 20, 0),
                "price": "$15",
                "_alert_area": "Williamsburg",
                "_alert_note": "Intimate two-set show in the back room.",
                "_alert_free": False,
            },
            {
                "name": "Free Rooftop Vinyl",
                "venue": "Our Wicked Lady",
                "url": "https://example.com/vinyl",
                "_time": datetime(2026, 12, 26, 19, 30),
                "price": "Free",
                "_alert_area": "Bushwick",
                "_alert_note": "",
                "_alert_free": True,
            },
        ]
        days = [date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 27)]
        digest = na.render_digest(
            sub, events, matched_total=12, days=days,
            worker_url="https://alerts.example.workers.dev",
            signing_secret="supersecret",
        )
        self.assertEqual(digest["event_count"], 2)
        self.assertEqual(digest["matched_total"], 12)
        self.assertIn("Brooklyn Live Music: 2 picks for This Weekend", digest["subject"])
        self.assertIn("Late Night Jazz Trio", digest["html"])
        self.assertIn("https://nycfunevents.com/e/late-night-jazz-trio/", digest["html"])
        self.assertIn("FREE", digest["html"])
        self.assertIn("Intimate two-set show", digest["html"])
        self.assertIn("Plus <strong>10 more events</strong>", digest["html"])
        self.assertIn("https://alerts.example.workers.dev/preferences?token=", digest["html"])
        self.assertIn("https://alerts.example.workers.dev/unsubscribe?token=", digest["unsubscribe_url"])
        self.assertIn("Late Night Jazz Trio", digest["text"])

    def test_citywide_category_and_free_titles_and_urls(self):
        self.assertEqual(na.digest_title([], categories=["comedy"]), "NYC Comedy")
        self.assertEqual(na.browse_url([], categories=["comedy"]), "https://nycfunevents.com/comedy-nyc/")
        self.assertEqual(na.digest_title([], free_only=True), "Free NYC Events")
        self.assertEqual(na.browse_url([], free_only=True), "https://nycfunevents.com/free-events-nyc/")
        self.assertEqual(na.digest_title(["brooklyn"], categories=["music"]), "Brooklyn Live Music")

    def test_alerts_signup_page_html_and_presets(self):
        html = alerts_signup.alerts_page_main(worker_url="https://alerts.example.workers.dev")
        self.assertIn('id="al-form"', html)
        self.assertIn("https://alerts.example.workers.dev", html)
        for key in ("astoria", "prospect-heights", "brooklyn", "comedy", "free"):
            self.assertIn(key, alerts_signup.PRESETS)


if __name__ == "__main__":
    unittest.main()
