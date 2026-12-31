#!/usr/bin/env python3
"""Copy the calendars that refuse GitHub's servers into sf_home_snapshot.json, from a home connection.

It started with two in San Francisco; most are in New York now (sf_weekly_nights.HOME_READ_SOURCES and
NYC_HOME_SNAPSHOT_NAMES). The scrape reads the committed copy (sf_weekly_nights.scrape_home_snapshot).
scripts/home_job.py runs this every day on the Mac, with the site's Python:

    ~/sites-ops/.venv/bin/python scripts/snapshot_sf_home.py            # read them all, write sf_home_snapshot.json
    ~/sites-ops/.venv/bin/python scripts/snapshot_sf_home.py --due      # only the copies 3 days old or missing
    ~/sites-ops/.venv/bin/python scripts/snapshot_sf_home.py --commit   # ...and push it to main [skip ci]

How it reads (pace, turns, robots.txt, refusals) is in home_reader.py.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import home_lock  # noqa: E402
import home_reader  # noqa: E402
import scrapers  # noqa: E402
import sf_weekly_nights as nights  # noqa: E402


def all_sources():
    """HOME_READ_SOURCES plus the GitHub-blocked NYC sources from scrapers.VENUES."""
    sources = dict(nights.HOME_READ_SOURCES)
    by_name = {v["name"]: v for v in scrapers.VENUES}
    for name in nights.NYC_HOME_SNAPSHOT_NAMES:
        v = by_name.get(name)
        if v:
            sources[name] = (v["url"], lambda url, ua, v=v: v["scraper"](url, v["ua"], **(v.get("kwargs") or {})))
    return sources


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--due", action="store_true", help="only the copies that are 3 days old or missing")
    ap.add_argument("--commit", action="store_true", help="commit and push the copy to main")
    args = ap.parse_args()
    return home_reader.run(nights.SF_HOME_SNAPSHOT_FILE, all_sources(), scrapers, home_lock.site_lock,
                           keep_days=nights.HORIZON_DAYS + nights.SF_HOME_SNAPSHOT_MAX_AGE_DAYS,
                           due_only=args.due, commit=args.commit)


if __name__ == "__main__":
    sys.exit(main())
