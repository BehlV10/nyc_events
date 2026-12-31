"""scripts/home_job.py: the one Mac job for both sites runs what is due, and nothing twice."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import home_job as j  # noqa: E402

NOW = datetime(2027, 1, 4, 18, tzinfo=timezone.utc)


def ago(**k):
    return (NOW - timedelta(**k)).isoformat()


class HomeJobTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = t.name
        for p in (mock.patch.object(j, "STATE", os.path.join(t.name, "state.json")), mock.patch.object(j, "log")):
            p.start()
            self.addCleanup(p.stop)
        self.posh = ("posh", self.repo, "copy.json", timedelta(days=2, hours=18), ["posh"])
        self.home = ("home", self.repo, None, None, ["home"])

    def copy(self, fetched_at):
        with open(os.path.join(self.repo, "copy.json"), "w") as fh:
            json.dump({"fetched_at": fetched_at}, fh)

    def test_due_by_the_age_of_the_copy(self):
        self.assertTrue(j.is_due(self.posh, {}, NOW))   # no copy yet
        self.copy(ago(days=1))   # say, by one of the older jobs
        self.assertFalse(j.is_due(self.posh, {}, NOW))
        self.copy(ago(days=3))
        self.assertTrue(j.is_due(self.posh, {}, NOW))

    def test_a_good_run_that_changed_nothing_counts(self):
        self.copy(ago(days=5))
        self.assertFalse(j.is_due(self.posh, {"posh": {"ran": ago(days=1), "ok": ago(days=1)}}, NOW))

    def test_not_again_within_six_hours(self):
        for task in (self.posh, self.home):
            self.assertFalse(j.is_due(task, {task[0]: {"ran": ago(hours=2), "exit": 1}}, NOW))
            self.assertTrue(j.is_due(task, {task[0]: {"ran": ago(hours=8), "exit": 1}}, NOW))

    def test_one_failing_task_does_not_stop_the_next(self):
        calls, codes = [], []

        def call(cmd, cwd, env):
            calls.append(cmd[2:])
            self.assertTrue(cmd[1].startswith(self.repo))
            if cmd[2] == "posh":
                raise OSError("no python")
            return 0
        with mock.patch.object(j, "TASKS", [self.posh, self.home]):
            j.lane(self.repo, codes, call)
        self.assertEqual((calls, codes), ([["posh"], ["home"]], [1, 0]))
        with open(j.STATE) as fh:
            self.assertEqual(json.load(fh)["home"]["exit"], 0)

    def test_new_york_scripts_exist(self):
        for name, repo, _, _, command in j.TASKS:
            if repo == j.NYC:
                script = next(a for a in command if a.endswith(".py"))
                self.assertTrue(os.path.exists(os.path.join(ROOT, script)), script)

    def test_the_installer_deletes_nothing(self):
        with open(os.path.join(ROOT, "scripts", "launchd", "install_home_read.sh")) as fh:
            self.assertIsNone(re.search(r"\brm\b", fh.read()))


if __name__ == "__main__":
    unittest.main()
