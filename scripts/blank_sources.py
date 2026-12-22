#!/usr/bin/env python3
"""List the sources that used to have events and have been blank for three weeks or more.

A calendar that moved to a new address or ticket seller usually fails without an error: its old page still loads,
with nothing on it. This compares the latest events.json with older ones to find those.

    python scripts/blank_sources.py                 # latest data, blank for 21+ days
    python scripts/blank_sources.py --days 10 --organizers

The `data` branch keeps one commit, so the older copies are the ones this clone fetched (its reflog; one a day is
read). The crawl's own history (.cache/venues/_source_history.json, see source_health.track_history) fills in days
this clone never fetched. Eventbrite organizers and Meetup groups go quiet all the time and are only counted,
unless --organizers. "nothing before <date>" means the source works and its next event is past the site's window.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import source_health  # noqa: E402

HISTORY_FILES = [os.path.join(BASE_DIR, source_health.HISTORY_PATH),
                 os.path.expanduser(os.path.join("~/sites-ops/nyc_events", source_health.HISTORY_PATH))]


def _git(*args):
    return subprocess.run(["git", "-C", BASE_DIR, *args], capture_output=True, text=True, check=False).stdout


def snapshots(ref="origin/data"):
    """events.json from each copy of the data branch this clone has fetched, newest first, one a day."""
    seen = set()
    for line in _git("log", "-g", "--format=%H %cs", ref).splitlines():
        sha, day = line.split()
        if day in seen:
            continue
        try:
            data = json.loads(_git("show", f"{sha}:events.json"))
        except ValueError:
            continue  # pruned by git, or not a data commit
        seen.add(day)
        yield data


def counts(data):
    """(day, {source: events}) for one events.json. Two entries under one name add up."""
    out = {}
    for v in data.get("venues") or []:
        out[v.get("venue")] = out.get(v.get("venue"), 0) + len(v.get("events") or [])
    return date.fromisoformat(data["generated_at"][:10]), out


def kind(url):
    url = url or ""
    return "meetup" if "meetup.com" in url else "eventbrite" if "eventbrite.com" in url else "venue"


def blank_sources(latest, older, history=None, days=source_health.BLANK_DAYS):
    """Rows for the sources blank in `latest` whose last events are `days` or more before it, biggest first.
    older: earlier events.json contents; history: the crawl's _source_history.json."""
    today, now_counts = counts(latest)
    last, most = {}, {}

    def saw(name, day, n):
        if n and day <= today:
            last[name] = max(last.get(name, day), day)
            most[name] = max(most.get(name, 0), n)

    for data in older:
        day, found = counts(data)
        for name, n in found.items():
            saw(name, day, n)
    for key, h in (history or {}).items():
        if h.get("last_events"):
            saw(key.split("\t")[0], date.fromisoformat(h["last_events"]), h.get("most_events") or 1)
    rows, done = [], set()
    for v in latest.get("venues") or []:
        name = v.get("venue")
        if now_counts[name] or v.get("without_place") or name in done or name not in last or (today - last[name]).days < days:
            continue
        done.add(name)
        rows.append({"source": name, "url": v.get("url"), "kind": kind(v.get("url")), "last_events": last[name].isoformat(),
                     "days": (today - last[name]).days, "most_events": most[name], "error": v.get("error"),
                     "next_later": v.get("next_later")})
    return sorted(rows, key=lambda r: (r["kind"] != "venue", -r["most_events"], r["source"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=source_health.BLANK_DAYS)
    ap.add_argument("--file", help="an events.json to use as the latest data (default: the newest fetched data branch)")
    ap.add_argument("--organizers", action="store_true", help="also list Eventbrite organizers and Meetup groups")
    args = ap.parse_args()

    snaps = list(snapshots())
    if args.file:
        with open(args.file, encoding="utf-8") as f:
            snaps.insert(0, json.load(f))
    if not snaps:
        sys.exit("No events.json found: run `git fetch origin data:refs/remotes/origin/data` or pass --file")
    history = {}
    for path in HISTORY_FILES:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for key, h in json.load(f).items():
                    if (h.get("last_events") or "") > (history.get(key, {}).get("last_events") or ""):
                        history[key] = h
    rows = blank_sources(snaps[0], snaps[1:], history, args.days)
    first = min(counts(s)[0] for s in snaps)
    age = (datetime.now(timezone.utc).date() - counts(snaps[0])[0]).days
    print(f"Data from {counts(snaps[0])[0]} ({age} days old), compared with {len(snaps) - 1} older copies back to {first}.")
    shown = [r for r in rows if args.organizers or r["kind"] == "venue"]
    print(f"{len(shown)} sources had events before and have been blank for {args.days}+ days:")
    for r in shown:
        note = f"nothing before {r['next_later']}" if r["next_later"] else (r["error"] or "")[:80]
        print(f"  {r['days']:3d} days  most {r['most_events']:3d}  {r['source']}  {r['url']}" + (f"  ({note})" if note else ""))
    if not args.organizers:
        print(f"Also blank: {sum(r['kind'] == 'eventbrite' for r in rows)} Eventbrite organizers, "
              f"{sum(r['kind'] == 'meetup' for r in rows)} Meetup groups (--organizers lists them).")


if __name__ == "__main__":
    main()
