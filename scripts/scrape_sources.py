#!/usr/bin/env python3
"""Re-scrape a few sources into an existing events.json, instead of the whole 40-minute scrape.

For a quick refresh of one part of the site, e.g. the neighbourhood pages after adding a source:

  python3 scripts/scrape_sources.py --file ~/sites-ops/nyc_events/events.json \\
      --areas crown-heights prospect-heights astoria east-village --match "NYC Trivia List"
  SKIP_SCRAPE=1 ~/sites-ops/daily.sh nyc      # rebuild and deploy with it

--new picks the sources the file has no entry for yet: the scrape workflow runs it when a push to main rebuilds
from the last snapshot, so a source merged since that scrape shows up right away instead of at the next full
scrape (a full scrape started for it can be replaced in the queue by a later push's rebuild).

--match picks sources whose name matches a pattern (case-insensitive regex). --areas picks every source with
at least --share of its events on those neighbourhood pages (neighborhood_pages.areas_of), which takes the
venues' own calendars and leaves out citywide feeds. Each picked source is scraped live, one at a time, its
events replace that source's old ones (new sources are added), and the file's generated_at moves to now so
daily.sh keeps it over the older shared copy. The enrichment passes of the full scrape (DoNYC details, missing
times) don't run; geocoding and moved-event fixes do.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

GAP_SECS = 3


def _events(data):
    return [(r, e) for r in data.get("venues") or [] for e in r.get("events") or []]


def sources_in_areas(data, areas, share=0.3, min_events=2):
    """Names of the sources with at least `share` (and `min_events`) of their events on these neighbourhood pages."""
    import neighborhood_pages

    want, total, hits = set(areas), {}, {}
    for r, e in _events(data):
        name = r.get("venue")
        total[name] = total.get(name, 0) + 1
        if want & set(neighborhood_pages.areas_of(dict(e))):
            hits[name] = hits.get(name, 0) + 1
    return {n for n, h in hits.items() if h >= min_events and h / total[n] >= share}


def new_sources(data, venues):
    """Names of the sources the file has no entry for (added since it was scraped). The hand-kept holiday
    displays don't count when the file has the editor desk's "Seasonal display: ..." entries, which the full
    scrape puts in their place (scrapers.scrape_all)."""
    have = {r.get("venue") for r in data.get("venues") or []}
    desk = any(str(n or "").startswith("Seasonal display: ") for n in have)
    return {v["name"] for v in venues if v["name"] not in have
            and not (desk and v.get("scraper") is scrapers.scrape_holiday_display)}


def pick(venues, names=(), patterns=()):
    regs = [re.compile(p, re.I) for p in patterns]
    return [v for v in venues if v["name"] in names or any(r.search(v["name"]) for r in regs)]


def merge(data, results):
    """Replace each scraped source's entry (by name) and add new ones. A source that errored keeps its old events."""
    by_name = {r.get("venue"): i for i, r in enumerate(data.get("venues") or [])}
    kept = []
    for res in results:
        i = by_name.get(res["venue"])
        if res.get("error") and i is not None:
            kept.append(res["venue"])
            continue
        if i is None:
            data.setdefault("venues", []).append(res)
        else:
            data["venues"][i] = res
    data["generated_at"] = datetime.now(timezone.utc).isoformat()
    return kept


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", default="events.json")
    ap.add_argument("--match", nargs="*", default=[], help="source name patterns (regex)")
    ap.add_argument("--areas", nargs="*", default=[], help="neighbourhood page slugs")
    ap.add_argument("--share", type=float, default=0.3)
    ap.add_argument("--min-events", type=int, default=2)
    ap.add_argument("--new", action="store_true", help="also every source the file has no entry for yet")
    ap.add_argument("--max", type=int, default=0, help="scrape at most this many sources (0: no limit)")
    ap.add_argument("--dry-run", action="store_true", help="list the sources and stop")
    args = ap.parse_args()

    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    names = sources_in_areas(data, args.areas, args.share, args.min_events) if args.areas else set()
    if args.new:
        names |= new_sources(data, scrapers.VENUES)
    venues = pick(scrapers.VENUES, names, args.match)
    if args.max and len(venues) > args.max:
        # Not a substitute for the full scrape: past this many, leave them to it
        print(f"{len(venues)} sources picked; scraping the first {args.max}", file=sys.stderr)
        venues = venues[:args.max]
    print(f"{len(venues)} sources: " + ", ".join(v["name"] for v in venues), file=sys.stderr)
    if args.dry_run or not venues:
        return
    results, last_hit = [], {}
    for v in venues:
        host = urlparse(v["url"]).netloc
        wait = GAP_SECS - (time.time() - last_hit.get(host, 0))
        if wait > 0:   # one source at a time, and a pause between two on the same site
            time.sleep(wait)
        t0 = time.time()
        res = scrapers._scrape_one(v, force=True)
        print(f"  {v['name']}: {len(res.get('events') or [])} events"
              f"{' ERROR ' + str(res['error'])[:80] if res.get('error') else ''} ({time.time() - t0:.1f}s)", file=sys.stderr)
        results.append(res)
        last_hit[host] = time.time()
    scrapers._apply_geocodes(results)
    scrapers._apply_moved_events(results)
    kept = merge(data, results)
    scrapers.drop_cancelled_events(data["venues"])
    scrapers.drop_donyc_film_forum(data["venues"])
    scrapers.drop_far_away_events(data["venues"])
    scrapers.drop_meetups_without_place(data["venues"])
    scrapers._apply_series_venues(data["venues"])
    if kept:
        print("kept the old events of sources that failed: " + ", ".join(kept), file=sys.stderr)
    tmp = args.file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, args.file)
    print(f"wrote {args.file}: {sum(len(r.get('events') or []) for r in data['venues'])} events", file=sys.stderr)


if __name__ == "__main__":
    main()
