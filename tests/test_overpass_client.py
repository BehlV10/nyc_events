"""scripts/overpass_client.py: every Overpass query is spaced out, status-checked, backs off when
busy, respects a daily cap and stops for good once Overpass says we're banned."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import home_lock  # noqa: E402
import overpass_client as oc  # noqa: E402

FREE = "Connected as: 1\nRate limit: 2\n2 slots available now.\nCurrently running queries:\n"
RESULT = json.dumps({"elements": [{"type": "node", "id": 1, "tags": {"name": "Bar"}}]})


class Resp:
    def __init__(self, code=200, text="", headers=None):
        self.status_code, self.text, self.headers = code, text, headers or {}


class FakeSession:
    def __init__(self, posts, status=FREE):
        self.posts, self.status, self.sent = list(posts), status, []

    def get(self, url, **kw):
        return Resp(200, self.status) if isinstance(self.status, str) else self.status

    def post(self, url, data=None, headers=None, **kw):
        self.sent.append((data["data"], headers["User-Agent"]))
        return self.posts.pop(0)


class Clock:
    def __init__(self):
        self.t, self.slept = 1_000_000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for mod, attr, val in ((home_lock, "LOCK_DIR", self.dir), (oc, "LOCK_DIR", self.dir),
                               (oc, "STOP_FILE", os.path.join(self.dir, "overpass.STOP")),
                               (oc, "LEDGER_FILE", os.path.join(self.dir, "ledger.json"))):
            p = mock.patch.object(mod, attr, val)
            p.start()
            self.addCleanup(p.stop)
        self.clock = Clock()

    def q(self, session, ql="[out:json][timeout:170];node(1);out;"):
        return oc.query(ql, session=session, sleep=self.clock.sleep, clock=self.clock)

    def test_success_caps_timeout_and_names_us(self):
        s = FakeSession([Resp(200, RESULT)])
        self.assertEqual(self.q(s), RESULT)
        ql, ua = s.sent[0]
        self.assertIn("[timeout:120]", ql)
        self.assertIn("nycfunevents.com", ua)

    def test_queries_are_spaced_out(self):
        s = FakeSession([Resp(200, RESULT), Resp(200, RESULT)])
        self.q(s)
        self.q(s)
        self.assertGreaterEqual(sum(self.clock.slept), oc.MIN_GAP)

    def test_busy_backs_off_and_honours_retry_after(self):
        s = FakeSession([Resp(429, "Too Many Requests", {"Retry-After": "900"}), Resp(200, RESULT)])
        self.assertEqual(self.q(s), RESULT)
        self.assertIn(900, self.clock.slept)
        self.assertEqual(len(s.sent), 2)

    def test_gives_up_after_the_backoffs(self):
        s = FakeSession([Resp(504, "Gateway Timeout")] * 5)
        self.assertIsNone(self.q(s))
        self.assertEqual(len(s.sent), len(oc.BACKOFF) + 1)
        for wait in oc.BACKOFF:
            self.assertIn(wait, self.clock.slept)

    def test_no_query_while_status_page_shows_no_slot(self):
        s = FakeSession([], status="# 502 Gateway Timeout\nThis Overpass API server is currently at capacity.")
        self.assertIsNone(self.q(s))
        self.assertEqual(s.sent, [])
        self.assertEqual(self.clock.slept, list(oc.BACKOFF))

    def test_waits_for_the_promised_slot(self):
        s = FakeSession([Resp(200, RESULT)], status="Rate limit: 2\nSlot available after: x, in 40 seconds.\n")
        self.assertEqual(self.q(s), RESULT)
        self.assertIn(45, self.clock.slept)

    def test_ban_writes_stop_file_and_blocks_later_queries(self):
        s = FakeSession([Resp(200, '{"error": "Your queries are permanently banned from overpass-api.de."}')])
        self.assertIsNone(self.q(s))
        self.assertTrue(oc.stopped())
        s2 = FakeSession([Resp(200, RESULT)])
        self.assertIsNone(self.q(s2))
        self.assertEqual(s2.sent, [])

    def test_ban_on_status_page_stops_before_any_query(self):
        s = FakeSession([], status='{"error": "Your queries are permanently banned"}')
        self.assertIsNone(self.q(s))
        self.assertEqual(s.sent, [])
        self.assertTrue(oc.stopped())

    def test_forbidden_stops(self):
        self.assertIsNone(self.q(FakeSession([Resp(403, "Forbidden")])))
        self.assertTrue(oc.stopped())

    def test_banned_inside_real_data_is_not_a_ban(self):
        data = json.dumps({"elements": [{"type": "node", "id": 2, "tags": {"name": "Banned Books Bar"}}]})
        self.assertEqual(self.q(FakeSession([Resp(200, data)])), data)
        self.assertIsNone(oc.stopped())

    def test_timed_out_query_is_retried_not_cached(self):
        partial = json.dumps({"elements": [], "remark": "runtime error: Query timed out in \"query\""})
        s = FakeSession([Resp(200, partial), Resp(200, RESULT)])
        self.assertEqual(self.q(s), RESULT)

    def test_daily_cap(self):
        with open(oc.LEDGER_FILE, "w") as f:
            json.dump([self.clock.t - 3600 - i for i in range(oc.DAILY_CAP)], f)
        s = FakeSession([Resp(200, RESULT)])
        self.assertIsNone(self.q(s))
        self.assertEqual(s.sent, [])

    def test_tiled_merges_and_fails_whole(self):
        self.assertEqual(len(oc.tiles("41.6,-88.3,42.2,-87.52")), 4)
        a = json.dumps({"elements": [{"type": "node", "id": 1}, {"type": "node", "id": 2}]})
        b = json.dumps({"elements": [{"type": "node", "id": 2}, {"type": "way", "id": 2}]})
        s = FakeSession([Resp(200, a), Resp(200, b), Resp(200, a), Resp(200, b)])
        out = json.loads(oc.query_tiled(lambda box: f"[out:json];node({box});out;", "0,0,1,1",
                                        session=s, sleep=self.clock.sleep, clock=self.clock))
        self.assertEqual(len(out["elements"]), 3)
        s = FakeSession([Resp(200, a)] + [Resp(504, "x")] * 3)
        self.assertIsNone(oc.query_tiled(lambda box: "q", "0,0,1,1", session=s,
                                         sleep=self.clock.sleep, clock=self.clock))


if __name__ == "__main__":
    unittest.main()
