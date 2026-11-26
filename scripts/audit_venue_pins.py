#!/usr/bin/env python3
"""List the curated venue pins (venues_geo.py) that the feeds' own coordinates or street
addresses contradict, from a scraped events.json.

A pin is listed when listings from two or more different feeds disagree with it: a venue that
moved (its listings now carry the new address), a second location sharing the name, or a name
needle catching a different venue ("Palace Theatre" inside "United Palace Theatre"). Fix the
pin or needle in venues_geo.py; the scrape prints the top of this list on every run.

Usage:
    git fetch origin data && git show FETCH_HEAD:events.json > /tmp/events.json
    python scripts/audit_venue_pins.py /tmp/events.json
    python scripts/audit_venue_pins.py /tmp/events.json --json pins.json --min-sources 1
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import venues_geo  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("events", nargs="?", default=os.path.join(ROOT, "events.json"))
    ap.add_argument("--min-sources", type=int, default=2, help="feeds that must disagree (default 2)")
    ap.add_argument("--min-km", type=float, default=1.2, help="distance from the pin that counts (default 1.2)")
    ap.add_argument("--json", help="also write the rows to this file")
    args = ap.parse_args(argv)
    with open(args.events, encoding="utf-8") as f:
        data = json.load(f)
    rows = venues_geo.audit_venue_pins(data.get("venues") or [], min_km=args.min_km, min_sources=args.min_sources)
    for r in rows:
        print(f"{r['venue']}  (pin {r['pin'][0]:.4f}, {r['pin'][1]:.4f}; {r['address']})")
        print(f"  {r['listings']} listings from {', '.join(r['sources'])}")
        for ex in r["examples"]:
            print(f"    - {ex['source']}: {ex['name']!r}: {ex['why']}")
    print(f"{len(rows)} pins to check")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
