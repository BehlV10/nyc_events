"""Friend polls (prototype, friend_polls.py): off by default, and nothing people type or any poll link leaks."""
import os
import re
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import friend_polls  # noqa: E402
import policy_pages  # noqa: E402
import template as T  # noqa: E402


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def home():
    when = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(minute=0, second=0, microsecond=0).isoformat()
    return T.render_page({"generated_at": when, "venues": [{"venue": "Bar", "url": "https://bar.example/", "error": None, "events": [
        {"name": "Folk Night", "date": when, "venue": "Bar", "url": "https://bar.example/1", "category": "music"}]}]})


class FriendPolls(unittest.TestCase):
    def test_off_means_the_site_is_unchanged(self):
        self.assertFalse(friend_polls.ENABLED)
        self.assertNotIn("poll", home()[-400:])
        self.assertNotIn("Friend polls", policy_pages._privacy_main())

    def test_on_adds_the_toggle_and_the_privacy_text(self):
        with mock.patch.object(friend_polls, "ENABLED", True):
            self.assertIn('<script src="schedule/poll-share.js"></script>\n</body>', home())
            self.assertIn("Friend polls", policy_pages._privacy_main())
            self.assertEqual(friend_polls.share_tags("../", "sf_"), "")

    def test_what_friends_type_never_becomes_html(self):
        for name in ("poll.js", "poll-share.js"):
            self.assertNotRegex(read("schedule", name), r"innerHTML|insertAdjacentHTML|document\.write")

    def test_the_visit_counter_never_gets_a_poll_link(self):
        self.assertRegex(read("tally.js"), r"parts\[0\] === 'p'\) return 'friend-poll'")

    def test_the_service_code_is_not_published(self):
        self.assertIn('"poll-worker"', re.search(r"PRIVATE_DIRS = .*", read("scripts", "prepare_deploy.py")).group(0))

    def test_poll_service(self):
        try:
            run = subprocess.run(["node", "--test"], cwd=os.path.join(ROOT, "poll-worker"), capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            self.skipTest("no node")
        self.assertEqual(run.returncode, 0, run.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
