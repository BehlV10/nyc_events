#!/usr/bin/env python3
"""Find a link we can use in posts for each weekly trivia night on NYC Trivia List.

scrape_nyc_trivia_list reads every venue's quiz night from one NYC Trivia List page, but that page has no
link except NYC Trivia List's own venue page, and the roundups don't link to aggregators. Each venue page
does: the quiz host's page for that bar ("Host Page", e.g. geekswhodrink.com/venues/<id>/) or the bar's own
website. This opens the venue pages and saves the best one to trivia_links.json ({slug: url}), which the
scraper uses; venues without one keep the NYC Trivia List link.

NYC Trivia List asks crawlers to wait 10 seconds between requests, so this is slow by design (about six
venue pages a minute) and isn't part of the scrape. Run it now and then, and after adding neighbourhoods:

  python3 scripts/refresh_trivia_links.py                       # the roundup neighbourhoods
  python3 scripts/refresh_trivia_links.py --hoods "Park Slope" "Williamsburg"
  python3 scripts/refresh_trivia_links.py --all                 # every venue (~300, about 55 minutes)
"""
import argparse
import json
import os
import re
import sys
import time
from html import unescape

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

DEFAULT_HOODS = ("Crown Heights", "Prospect Heights", "Prospect Lefferts Gardens", "Astoria", "East Village",
                 "Alphabet City")
_SKIP_HOSTS = re.compile(r"(?i)instagram\.com|facebook\.com|google\.|ko-fi\.com|nyctrivialist\.com|eventbrite\.|"
                         r"linktr\.ee|tiktok\.com|twitter\.com|x\.com/")


def best_link(page_html):
    """The host's page for this venue, else the bar's own website, else None."""
    anchors = [(unescape(m.group(1)), " ".join(re.sub(r"<[^>]+>", " ", m.group(2)).split()))
               for m in re.finditer(r'<a [^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', page_html, re.S)]
    for url, text in anchors:
        if text.lower() == "host page" and not _SKIP_HOSTS.search(url):
            return url
    for url, text in anchors:   # the bar's site is shown as its own address
        if text and text.lower() not in ("website", "google maps") and not _SKIP_HOSTS.search(url) \
                and re.sub(r"^https?://(www\.)?", "", url).rstrip("/").lower().startswith(text.lower().rstrip("/")[:12]):
            return url
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hoods", nargs="*", default=list(DEFAULT_HOODS))
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    venues = scrapers.nyc_trivia_list_venues(scrapers.UA_CHROME)
    if not venues:
        raise SystemExit("NYC Trivia List gave no venues")
    want = [v for v in venues if args.all or (v.get("neighborhood") or {}).get("name") in args.hoods]
    try:
        with open(scrapers.TRIVIA_LINKS_FILE, encoding="utf-8") as f:
            links = json.load(f)
    except (OSError, ValueError):
        links = {}
    print(f"{len(want)} venues to check ({len(venues)} on the list)", file=sys.stderr)
    for i, v in enumerate(want):
        slug = v["slug"]["current"]
        time.sleep(10)   # NYC Trivia List's robots.txt crawl delay
        try:
            r = scrapers._SESSION.get(f"https://www.nyctrivialist.com/venue/{slug}",
                                      headers={"User-Agent": scrapers.UA_CHROME}, timeout=20)
            r.raise_for_status()
        except Exception as ex:
            print(f"  {slug}: {type(ex).__name__}", file=sys.stderr)
            continue
        url = best_link(r.text)
        if url:
            links[slug] = url
        print(f"  [{i + 1}/{len(want)}] {v['name']}: {url or '-'}", file=sys.stderr)
    with open(scrapers.TRIVIA_LINKS_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(links.items())), f, indent=1, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
