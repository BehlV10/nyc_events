#!/usr/bin/env python3
"""Look for our canary listings (canary_events.json) on other sites. A hit means that site copied
listings from our pages: none of the canaries exists anywhere else.

    python3 scripts/check_canaries.py                      # the built-in checks (Locale's public map API)
    python3 scripts/check_canaries.py https://example.com/events https://example.com/api/events.json

Each extra URL is fetched once and searched for every canary's title, venue and /go/<token>/ link.
Requests are spaced a second apart.
"""
import json
import os
import sys
import time
from datetime import date, timedelta

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
LOCALE_MAP = ("https://locale-backend-production.up.railway.app/api/events/map?latitude=40.72&longitude=-73.93"
              "&radiusMiles=15&startDate={start}&endDate={end}&status%5B%5D=live&status%5B%5D=upcoming&limit=500&offset={offset}")


def load_canaries():
    with open(os.path.join(ROOT, "canary_events.json"), encoding="utf-8") as f:
        return json.load(f)["canaries"]


def needles(c):
    return [c["title"].lower(), c["venue"].lower(), f"/go/{c['token']}/"]


def find_hits(text, canaries):
    low = (text or "").lower()
    return [(c["token"], n) for c in canaries for n in needles(c) if n in low]


def check_locale(canaries, days=14, max_pages=30):
    start = date.today()
    hits, offset = [], 0
    for _ in range(max_pages):
        url = LOCALE_MAP.format(start=start, end=start + timedelta(days=days), offset=offset)
        r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
        r.raise_for_status()
        batch = r.json()
        for e in batch:
            for token, needle in find_hits(json.dumps(e, ensure_ascii=False), canaries):
                hits.append((token, needle, f"https://www.locale-nyc.com/event/{e.get('id')}"))
        if len(batch) < 500:
            break
        offset += 500
        time.sleep(1)
    return hits


def check_url(url, canaries):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
    return [(token, needle, url) for token, needle in find_hits(r.text, canaries)]


def main(urls):
    canaries = load_canaries()
    hits = []
    try:
        hits += check_locale(canaries)
        print("Checked Locale (locale-nyc.com).")
    except Exception as exc:  # a site being down is not a finding
        print(f"Locale check failed: {exc}")
    for url in urls:
        time.sleep(1)
        try:
            hits += check_url(url, canaries)
            print(f"Checked {url}")
        except Exception as exc:
            print(f"{url} failed: {exc}")
    if not hits:
        print("No canary listings found anywhere checked.")
        return 0
    print("CANARY FOUND (copied from our pages):")
    for token, needle, where in sorted(set(hits)):
        print(f"  {token}: '{needle}' at {where}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
