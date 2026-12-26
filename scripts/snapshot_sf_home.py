#!/usr/bin/env python3
"""Copy the few calendars that refuse GitHub's servers into sf_home_snapshot.json, from a home connection.

Two are in San Francisco, where this started; Signature Theatre is in New York.

The scrape reads the committed copy (sf_weekly_nights.scrape_home_snapshot). Run twice a week on the
Mac by launchd (scripts/launchd/com.nycfunevents.sf-home-snapshot.plist), with the site's Python:

    ~/sites-ops/.venv/bin/python scripts/snapshot_sf_home.py            # write sf_home_snapshot.json
    ~/sites-ops/.venv/bin/python scripts/snapshot_sf_home.py --commit   # ...and push it to main [skip ci]

One source at a time. A source that fails or reads empty keeps its old copy, and nothing is retried: if a
site refuses the Mac too, its copy goes stale and the source health summary says so.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import sf_weekly_nights as nights  # noqa: E402

NAME = os.path.basename(nights.SF_HOME_SNAPSHOT_FILE)


def take(old, sources, now=None):
    """(new snapshot, names that failed). Only dates a scrape could use before the copy goes stale."""
    now = now or datetime.now(timezone.utc)
    last = now + timedelta(days=nights.HORIZON_DAYS + nights.SF_HOME_SNAPSHOT_MAX_AGE_DAYS)
    snap, failed = dict(old), []
    for name, (url, reader) in sources.items():
        try:
            events = [e for e in reader(url, nights.UA_CHROME)
                      if now - timedelta(days=1) <= datetime.fromisoformat(e["date"]) <= last]
            if not events:
                raise RuntimeError("no upcoming events")
        except Exception as exc:
            print(f"{name}: kept the old copy ({exc})", file=sys.stderr)
            failed.append(name)
            continue
        snap[name] = {"fetched_at": now.isoformat(timespec="seconds"), "events": events}
        print(f"{name}: {len(events)} events")
    return {n: snap[n] for n in sources if n in snap}, failed


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True, text=True).stdout


def commit_and_push():
    git("add", NAME)
    if not git("status", "--porcelain", "--", NAME).strip():
        print("copy unchanged; nothing to commit")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    git("commit", "-q", "-m", f"Update home snapshot, {stamp} [skip ci]", "--", NAME)
    for attempt in range(3):
        try:
            git("pull", "--rebase", "-q", "origin", "main")
            git("push", "-q", "origin", "HEAD:main")
            print("pushed")
            return
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", action="store_true", help=f"commit and push {NAME} to main")
    args = ap.parse_args()
    try:
        with open(nights.SF_HOME_SNAPSHOT_FILE, encoding="utf-8") as fh:
            old = json.load(fh)
    except FileNotFoundError:
        old = {}
    snap, failed = take(old, nights.HOME_READ_SOURCES)
    if len(failed) == len(nights.HOME_READ_SOURCES):
        return 1
    with open(nights.SF_HOME_SNAPSHOT_FILE, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    if args.commit:
        commit_and_push()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
