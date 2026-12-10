"""scripts/home_lock.py: one home crawl per site at a time, shared with boston_events."""
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import home_lock  # noqa: E402


class HomeLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = home_lock.LOCK_DIR
        home_lock.LOCK_DIR = self.tmp.name

    def tearDown(self):
        home_lock.LOCK_DIR = self.old
        self.tmp.cleanup()

    def _hold_in_child(self, site, seconds):
        """Another process (as NYC's and Boston's jobs are) holding `site` for `seconds`."""
        code = textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {os.path.join(ROOT, 'scripts')!r})
            import home_lock
            home_lock.LOCK_DIR = {self.tmp.name!r}
            with home_lock.site_lock({site!r}):
                print("held", flush=True)
                time.sleep({seconds})
        """)
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        self.assertEqual(child.stdout.readline().strip(), "held")
        return child

    def test_second_run_on_same_site_waits_for_the_first(self):
        child = self._hold_in_child("posh", 1.5)
        start = time.monotonic()
        with home_lock.site_lock("posh", wait=30, poll=0.1, log=lambda m: None):
            waited = time.monotonic() - start
        child.wait()
        self.assertGreater(waited, 0.8)

    def test_different_sites_do_not_wait(self):
        child = self._hold_in_child("posh", 3)
        start = time.monotonic()
        with home_lock.site_lock("eventbrite", wait=0):
            pass
        self.assertLess(time.monotonic() - start, 1)
        child.kill()
        child.wait()

    def test_gives_up_after_wait_and_names_the_holder(self):
        child = self._hold_in_child("nominatim", 5)
        with self.assertRaises(home_lock.LockTimeout) as cm:
            with home_lock.site_lock("nominatim", wait=0.3, poll=0.1, log=lambda m: None):
                pass
        self.assertIn("pid", str(cm.exception))
        child.kill()
        child.wait()

    def test_crashed_holder_releases_the_lock(self):
        child = self._hold_in_child("overpass", 30)
        child.kill()
        child.wait()
        with home_lock.site_lock("overpass", wait=0):
            pass

    def test_rejects_path_like_site_names(self):
        with self.assertRaises(ValueError):
            home_lock.lock_path("../posh")


class ScriptsTakeTheirLockTest(unittest.TestCase):
    """Each home script names the site it crawls, so a future copy can't silently drop the lock."""
    SITES = {
        "snapshot_posh.py": '_site_lock("posh")',
        "discover_eventbrite.py": '_site_lock("eventbrite")',
        "harvest_eventbrite_organizers.py": '_site_lock("eventbrite")',
        "geocode_venues.py": '_site_lock("nominatim")',
        "discover_venues.py": "overpass_client.query",
        "overpass_client.py": 'site_lock("overpass")',
    }

    def test_each_script_locks_its_site(self):
        for script, call in self.SITES.items():
            with open(os.path.join(ROOT, "scripts", script), encoding="utf-8") as f:
                self.assertIn(call, f.read(), script)

    def test_posh_snapshot_finds_the_lock_under_isolated_mode(self):
        """launchd runs it with `python3 -I`, which leaves scripts/ off sys.path."""
        code = ("import runpy, sys; sys.argv=['x']; "
                f"m = runpy.run_path({os.path.join(ROOT, 'scripts', 'snapshot_posh.py')!r}, run_name='not_main'); "
                "print(type(m['_site_lock']('posh')).__name__)")
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                             env={**os.environ, "HOME_CRAWL_LOCK_DIR": tempfile.gettempdir()})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("contextmanager", out.stdout.lower())


if __name__ == "__main__":
    unittest.main()
