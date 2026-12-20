#!/usr/bin/env python3
"""Check that Eventbrite's v3 API answers this runner, with and without EVENTBRITE_TOKEN.

Prints only HTTP status codes and event counts, never the token. Exit 1 when the token is set but
Eventbrite still refuses it."""
import os
import sys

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
    if token and not ok:
        print("Eventbrite refused the token on every organizer.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
