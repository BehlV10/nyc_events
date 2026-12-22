#!/usr/bin/env python3
"""Snapshot Posh's NYC explore listings into posh_snapshot.json, gently, from a home connection.

Posh answers GitHub Actions with 403 (datacenter IPs), so the scrape reads this committed snapshot
instead (scrapers.scrape_posh_snapshot). Run twice a week (Mon/Thu) on the Mac by launchd (see
scripts/launchd/com.nycfunevents.posh-snapshot.plist):

    python3 scripts/snapshot_posh.py            # write posh_snapshot.json
    python3 scripts/snapshot_posh.py --commit   # ...and commit + push it to main with [skip ci]

Politeness: one request at a time, GAP seconds apart (~90 pages, ~8 minutes), and it stops at the
first error or non-200 answer without touching the existing snapshot. Standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://posh.vip/api/bff/v1/explore/events"
PARAMS = {"lat": "40.7128", "lng": "-74.006", "timezone": "America/New_York", "when": "This Month"}
FIELDS = ("url", "title", "venueName", "startDate", "timezone", "groupName", "minTicketPrice", "imageUrl")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
GAP = 5.0
MAX_PAGES = 150
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "posh_snapshot.json")


def fetch_all(gap=GAP, max_pages=MAX_PAGES):
    """All pages of the explore listing, or raise on the first failure (nothing partial is kept)."""
    events, cursor = [], None
    for page in range(max_pages):
        if page:
            time.sleep(gap)
        params = dict(PARAMS, **({"cursor": str(cursor)} if cursor is not None else {}))
        req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # HTTPError (403/429/5xx) propagates
            data = json.load(resp)
        events.extend({k: e.get(k) for k in FIELDS if k != "imageUrl" or e.get(k)} for e in data.get("events") or [])
        cursor = data.get("nextCursor")
        if cursor is None:
            return events
    raise RuntimeError(f"still paging after {max_pages} pages; not saving a cut-off list")


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True, text=True).stdout


def commit_and_push(count):
    git("pull", "--rebase", "--autostash", "-q", "origin", "main")
    git("add", "posh_snapshot.json")
    if not git("status", "--porcelain", "--", "posh_snapshot.json").strip():
        print("snapshot unchanged; nothing to commit")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    git("commit", "-q", "-m", f"Update Posh snapshot: {count} listings, {stamp} [skip ci]", "--", "posh_snapshot.json")
    for attempt in range(3):
        try:
            git("push", "-q", "origin", "HEAD:main")
            print("pushed")
            return
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(10)
            git("pull", "--rebase", "-q", "origin", "main")


def _site_lock(site):
    """The shared one-run-per-site lock (scripts/home_lock.py), so two home crawls of one site never overlap."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from home_lock import site_lock
    return site_lock(site)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", action="store_true", help="commit and push posh_snapshot.json to main")
    ap.add_argument("--gap", type=float, default=GAP, help="seconds between requests (default %(default)s)")
    args = ap.parse_args()
    try:
        with _site_lock("posh"):  # NYC's and Boston's jobs share one home IP
            started = time.time()
            events = fetch_all(gap=max(args.gap, 3.0))
    except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
        print(f"Posh snapshot failed, keeping the old one: {exc}", file=sys.stderr)
        return 1
    if not events:
        print("Posh returned no listings; keeping the old snapshot", file=sys.stderr)
        return 1
    snap = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "events": events}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    print(f"{len(events)} listings in {time.time() - started:.0f}s -> {OUT}")
    if args.commit:
        commit_and_push(len(events))
    return 0


if __name__ == "__main__":
    sys.exit(main())
