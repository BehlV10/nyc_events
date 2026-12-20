#!/usr/bin/env python3
"""Check that Eventbrite's v3 API answers this runner, with and without EVENTBRITE_TOKEN.

Prints only HTTP status codes and event counts, never the token. Exit 1 when the token is set but
Eventbrite still refuses it."""
import json
import os
import sys
import time

import requests

ORGANIZERS = {"Strand Book Store": "30058841244", "Books Are Magic": "17671794664", "Littlefield Brooklyn": "18046024060"}
URL = "https://www.eventbrite.com/api/v3/organizers/{oid}/events/?status=live&order_by=start_asc"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def call(oid, token):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = requests.get(URL.format(oid=oid), headers=headers, timeout=20)
    n = len(r.json().get("events") or []) if r.ok else 0
    return r.status_code, n


def main():
    token = os.environ.get("EVENTBRITE_TOKEN", "").strip()
    print(f"EVENTBRITE_TOKEN set: {bool(token)}")
    ok = 0
    for name, oid in ORGANIZERS.items():
        s0, _ = call(oid, None)
        line = f"{name}: without token {s0}"
        if token:
            s1, n = call(oid, token)
            line += f"; with token {s1}, {n} upcoming events"
            ok += s1 == 200
        print(line)
    # The crawler stops asking a host after its first 403. Show what Eventbrite's own pages answer
    # this runner, since they share www.eventbrite.com with the API.
    for page in ("https://www.eventbrite.com/d/ny--new-york/nypl/", "https://www.eventbrite.com/o/30058841244"):
        r = requests.get(page, headers={"User-Agent": UA}, timeout=20, allow_redirects=True)
        print(f"Page {page.split('.com')[1]}: {r.status_code}")
    # Organizers and venues added since Dec 14, one call each, 2 s apart, without the token: a single
    # one that answers 403 makes the crawler stop asking Eventbrite for the rest of the run.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "eventbrite_organizers.json"), encoding="utf-8") as f:
        recent = [x for x in json.load(f)["sources"] if x.get("added", "") >= "2026-12-14"]
    for x in recent:
        kind = "venues" if x.get("kind") == "venue" else "organizers"
        r = requests.get(f"https://www.eventbrite.com/api/v3/{kind}/{x['id']}/events/?status=live",
                         headers={"User-Agent": UA, "Accept": "application/json"}, timeout=20)
        if r.status_code != 200:
            print(f"Added {x.get('added')} {kind} {x['id']} ({x.get('name')}): {r.status_code} {r.text[:120]!r}")
        time.sleep(2)
    print(f"Checked {len(recent)} sources added since Dec 14")
    if token and not ok:
        print("Eventbrite refused the token on every organizer.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
