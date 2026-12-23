import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

import neighborhood_alerts as na  # noqa: E402


class TestNeighborhoodAlerts(unittest.TestCase):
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
        self.assertIn("Brooklyn: 2 picks for This Weekend", digest["subject"])
        self.assertIn("Late Night Jazz Trio", digest["html"])
        self.assertIn("https://nycfunevents.com/e/late-night-jazz-trio/", digest["html"])
        self.assertIn("FREE", digest["html"])
        self.assertIn("Intimate two-set show", digest["html"])
        self.assertIn("Plus <strong>10 more events</strong>", digest["html"])
        self.assertIn("https://alerts.example.workers.dev/preferences?token=", digest["html"])
        self.assertIn("https://alerts.example.workers.dev/unsubscribe?token=", digest["unsubscribe_url"])
        self.assertIn("Late Night Jazz Trio", digest["text"])

    def test_errors_and_logs_hide_addresses(self):
        self.assertEqual(na.hide_emails('only to your own address (a.b+c@mail.example.com).'),
                         "only to your own address ((address hidden)).")

    def test_batch_gives_weekly_subscribers_seven_days_and_survives_one_bad_row(self):
        spans, sent = {}, []

        def render(sub, _events, _total, days, **_kw):
            spans[sub["email"]] = len(days)
            return {}

        def select(_dated, sub, **_kw):
            if sub["email"] == "bad@example.com":
                raise ValueError("bad row for bad@example.com")
            return [{}], 1
        subs = [{"email": "bad@example.com", "cadence": "weekend"}, {"email": "w@example.com", "cadence": "weekly"}]
        env = {"RESEND_API_KEY": "k", "ALERTS_WORKER_URL": "https://w.example", "ALERTS_ADMIN_TOKEN": "a", "ALERTS_SIGNING_SECRET": "s"}
        out = io.StringIO()
        with mock.patch.dict("os.environ", env), mock.patch.object(na, "_load_dated_and_highlights", return_value=([], [])), \
                mock.patch.object(na, "fetch_subscribers", return_value=subs), mock.patch.object(na, "select_events", select), \
                mock.patch.object(na, "render_digest", render), mock.patch.object(na.time, "sleep"), \
                mock.patch.object(na, "send_via_resend", lambda to, *_a, **_k: sent.append(to)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(na.main(["--send-all", "--no-weather"]), 0)
            os.environ["ALERTS_SIGNING_SECRET"] = ""
            self.assertEqual(na.main(["--send-all", "--no-weather"]), 2)   # never send without an unsubscribe link
        self.assertEqual((sent, spans), (["w@example.com"], {"w@example.com": 7}))
        self.assertNotIn("bad@example.com", out.getvalue())


WORKER = r"""
const { default: worker, signToken } = await import(process.argv[1]);
const rows = new Map(), out = {};
const db = { prepare: sql => ({ bind: (...a) => ({
  run: async () => {
    if (sql.includes('INSERT')) { if (!rows.has(a[0]) || !sql.includes('DO NOTHING')) rows.set(a[0], { email: a[0], neighborhoods: a[1], categories: a[2], cadence: a[3], free_only: a[4], status: 'active' }); }
    else if (sql.includes("'unsubscribed'")) rows.get(a[1]).status = 'unsubscribed';
    else throw new Error('unexpected ' + sql);
  },
  first: async () => rows.get(a[0]) || null }) }) };
const env = { ALERTS_DB: db, ALERTS_SIGNING_SECRET: 's3cret', ALERTS_ADMIN_TOKEN: 'admin' };
const call = (path, opts) => worker.fetch(new Request('https://w.example' + path, opts), env);
const join = hoods => call('/subscribe', { method: 'POST', body: JSON.stringify({ email: 'me@example.com', neighborhoods: hoods }) });
const token = await signToken('me@example.com', env.ALERTS_SIGNING_SECRET), unsub = '/unsubscribe?token=' + encodeURIComponent(token);
const first = await (await join(['astoria'])).text();
out.leaks = first.includes(token.split('.')[1]);
const second = await (await join(['soho'])).text();
out.sameShape = Object.keys(JSON.parse(first)).join() === Object.keys(JSON.parse(second)).join();
out.kept = rows.get('me@example.com').neighborhoods;
const page = await call(unsub);
out.afterGet = rows.get('me@example.com').status;
out.asks = (await page.text()).includes('<form method="POST" action="/unsubscribe?token=');
out.badBodies = [(await call('/subscribe', { method: 'POST', body: 'null' })).status,
  (await call('/preferences', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{' })).status];
out.oneClick = await (await call(unsub, { method: 'POST', body: 'List-Unsubscribe=One-Click' })).json();
out.afterPost = rows.get('me@example.com').status;
out.button = (await (await call(unsub, { method: 'POST', headers: { Accept: 'text/html' } })).text()).includes("You're unsubscribed");
await join(['soho']);
out.afterRejoin = rows.get('me@example.com').status;
out.forged = (await call('/unsubscribe?token=' + token.split('.')[0] + '.AAAA', { method: 'POST' })).status;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class WorkerTest(unittest.TestCase):
    def test_strangers_cannot_read_change_or_end_a_subscription(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = os.path.join(tmp, "worker.mjs")
            shutil.copy(os.path.join(na.ROOT, "alerts-worker", "worker.js"), worker)
            run = subprocess.run(["node", "--input-type=module", "-e", WORKER, worker], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), {
            "leaks": False, "sameShape": True, "kept": '["astoria"]', "afterGet": "active", "asks": True,
            "badBodies": [400, 400], "oneClick": {"ok": True, "unsubscribed": True}, "afterPost": "unsubscribed",
            "button": True, "afterRejoin": "unsubscribed", "forged": 400})


if __name__ == "__main__":
    unittest.main()
