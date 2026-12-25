#!/usr/bin/env python3
"""Websites the discovery scripts have looked at without getting a source out of them, so the next sweep leaves
them alone until they are worth another look.

checked_sites.json has one line per website: what happened, the day, and how many times in a row it couldn't be
reached. sweep_neighbourhood.py and discover_venues.py skip a site until its next look is due and add what they find;
--recheck looks at everything again. Commit the file after a sweep.

  refused       the site answers our reader with 403: again after 6 months. Never work around it.
  unreachable   no answer, or an error: after 1 month, then 2, 4 and at most 6 while it keeps failing
  no calendar   the site has nothing that looks like one: after 3 months
  links only    an Instagram link, an Events button: after 3 months
  not added     a calendar was found, looked at by hand and left out: after 3 months

A site that should never come back (wrong city, a class timetable) goes in "excluded" in discovered_sources.json
with a reason, as before; the sweep skips those too.

usage:
  python3 scripts/checked_sites.py                                   # how many of each, and how many are due
  python3 scripts/checked_sites.py show example.com
  python3 scripts/checked_sites.py mark https://example.com refused --note "403 on /events"
  python3 scripts/checked_sites.py forget https://example.com        # look at it again next time
"""
import argparse
import collections
import json
import os
import sys
from datetime import date, timedelta
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "checked_sites.json")
ABOUT = ("Websites checked for an event calendar without adding a source; see scripts/checked_sites.py. "
         "Many addresses come from OpenStreetMap (c) OpenStreetMap contributors, ODbL.")
WAIT_DAYS = {"refused": 180, "unreachable": 30, "no calendar": 90, "links only": 90, "not added": 90}
MAX_WAIT_DAYS = 180
OFFLINE_MIN = 20   # with this many sites tried and most of them silent, it's our connection that failed


def host(url):
    h = (urlparse(url if "//" in url else f"//{url}").hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def key(url):
    """A website however it was written: no scheme, www., query or closing slash."""
    path = urlparse(url if "//" in url else f"//{url}").path.rstrip("/")
    return host(url) + path if "." in host(url) else ""   # "https//x.com" on the map is no address


class CheckedSites:
    def __init__(self, path=None, today=None):
        self.path = path or PATH
        self.today = today or date.today()
        try:
            with open(self.path, encoding="utf-8") as f:
                self.sites = json.load(f)["sites"]
        except FileNotFoundError:
            self.sites = {}
        self._refused = {host(k): k for k, row in self.sites.items() if row["result"] == "refused"}

    def next_look(self, row):
        days = WAIT_DAYS[row["result"]]
        if row["result"] == "unreachable":
            days = min(days * 2 ** min(row.get("fails", 1) - 1, 10), MAX_WAIT_DAYS)
        return date.fromisoformat(row["checked"]) + timedelta(days=days)

    def find(self, url):
        """The site's row, or the row of a refusal anywhere on the same site."""
        return self.sites.get(key(url)) or self.sites.get(self._refused.get(host(url)))

    def not_due(self, url):
        """The site's row while it should be left alone, else None."""
        row = self.find(url) if url else None
        return row if row and self.next_look(row) > self.today else None

    def record(self, url, result, note=None):
        k = key(url)
        if not k:
            return
        if result not in WAIT_DAYS:
            raise ValueError(f"unknown result {result!r}")
        old = self.sites.get(k) or {}
        row = {"result": result, "checked": self.today.isoformat()}
        if result == "unreachable":
            again = old.get("result") == "unreachable"
            row["fails"] = old.get("fails", 1) + (old["checked"] != row["checked"]) if again else 1
        if note:
            row["note"] = note
        self.sites[k] = row
        if result == "refused":
            self._refused[host(url)] = k

    def forget(self, url):
        gone = self.sites.pop(key(url), None)
        self._refused = {host(k): k for k, row in self.sites.items() if row["result"] == "refused"}
        return gone

    def record_all(self, looks):
        """looks: (website, result) pairs, result None for a site that gave a calendar. Returns how many were
        written. When most sites were silent it was our own connection, so those aren't held against them."""
        looks = [(u, r) for u, r in looks if u]
        silent = sum(r == "unreachable" for _, r in looks)
        offline = len(looks) >= OFFLINE_MIN and silent > len(looks) / 2
        written = 0
        for url, result in looks:
            if result is None:
                self.forget(url)
            elif not (offline and result == "unreachable"):
                self.record(url, result)
                written += 1
        if offline:
            print(f"{silent} of {len(looks)} sites didn't answer: that looks like our connection, so they aren't recorded",
                  file=sys.stderr)
        return written

    def save(self):
        lines = [f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(self.sites[k], ensure_ascii=False)}"
                 for k in sorted(self.sites)]
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            f.write('{\n "about": ' + json.dumps(ABOUT) + ',\n "sites": {\n' + ",\n".join(lines) + "\n }\n}\n")
        os.replace(self.path + ".tmp", self.path)


def outcome(website, reached, has_links=False):
    """What a look that found no calendar comes to, for record()."""
    import scrapers
    if scrapers.HOST_GATE.refused.get(scrapers._host_of(website)) == "403":
        return "refused"
    if not reached:
        return "unreachable"
    return "links only" if has_links else "no calendar"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("show").add_argument("url")
    sub.add_parser("forget").add_argument("url")
    mark = sub.add_parser("mark")
    mark.add_argument("url")
    mark.add_argument("result", choices=sorted(WAIT_DAYS))
    mark.add_argument("--note")
    args = ap.parse_args(argv)
    sites = CheckedSites()
    if args.cmd == "mark":
        sites.record(args.url, args.result, args.note)
        sites.save()
    elif args.cmd == "forget":
        if not sites.forget(args.url):
            print("not on the list")
            return 1
        sites.save()
        return 0
    if args.cmd in ("mark", "show"):
        row = sites.find(args.url)
        print(f"{key(args.url)}: {json.dumps(row)}, next look {sites.next_look(row)}" if row else "not on the list")
        return 0
    counts = collections.Counter(row["result"] for row in sites.sites.values())
    due = sum(sites.next_look(row) <= sites.today for row in sites.sites.values())
    print(f"{len(sites.sites)} sites: " + ", ".join(f"{n} {r}" for r, n in counts.most_common()) + f"; {due} due for another look")
    return 0


if __name__ == "__main__":
    sys.exit(main())
