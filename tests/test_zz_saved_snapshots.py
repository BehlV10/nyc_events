"""Page renders in tests use the saved theater deals and exhibitions. They used to refresh them when the copy was
some hours old: tests went online, and a test run rewrote theater_deals.json and exhibitions.json in the checkout.
Discovery imports every test file before running any, so this covers them all (Boston: tests/test_zz_offline.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import exhibitions  # noqa: E402
import theater_deals  # noqa: E402

_refresh_deals, _refresh_exhibitions = theater_deals.refresh, exhibitions.refresh


# Tests of the refresh itself bring their own pages (fetch=)
def _saved_deals(city, path=theater_deals.SNAPSHOT, **kwargs):
    return _refresh_deals(city, path, **kwargs) if "fetch" in kwargs else theater_deals.load(path)


def _saved_exhibitions(path=exhibitions.SNAPSHOT, *args, **kwargs):
    return _refresh_exhibitions(path, *args, **kwargs) if "fetch" in kwargs else exhibitions.load_snapshot(path)


theater_deals.refresh = _saved_deals
exhibitions.refresh = _saved_exhibitions


class SavedSnapshots(unittest.TestCase):
    def test_a_render_does_not_refresh_the_tracked_files(self):
        files = (theater_deals.SNAPSHOT, exhibitions.SNAPSHOT)
        before = [os.stat(f).st_mtime_ns for f in files]
        theater_deals.refresh("nyc", max_age_hours=0)
        exhibitions.refresh(max_age_hours=0)
        self.assertEqual([os.stat(f).st_mtime_ns for f in files], before)


if __name__ == "__main__":
    unittest.main()
