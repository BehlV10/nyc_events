#!/usr/bin/env python3
"""Daily click totals for both sites, as a Markdown summary (.github/workflows/clicks.yml).

Reads the totals from the click counter (click-counter/worker.js), which only answers this repo's own
GitHub Actions runs: the run proves who it is with GitHub's short-lived signed token, so there's no secret
to set up. Outside Actions, look at the "event-tally" D1 database in the Cloudflare dashboard.

  python scripts/click_report.py --days 14 --json clicks.json --markdown summary.md
  python scripts/click_report.py --file clicks.json      # a saved report
"""
import argparse
import json
import os
import sys

URL = "https://nycfunevents.com/api/tally"
SITES = {"nyc": "NYC Fun Events", "boston": "Wicked Boston Events"}
TOP = {"visit_source": "Where visits came from", "view_page": "Most-viewed pages", "link": "Events people clicked through to", "open": "Events people opened", "link_host": "Where the clicks went",
       "link_page": "Pages the clicks came from"}


def fetch(days):
    import requests

    ask, secret = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not ask or not secret:
        raise SystemExit("Not in a GitHub Actions run with id-token: write; use --file, or the D1 database.")
    r = requests.get(ask, params={"audience": "event-tally"}, headers={"Authorization": f"Bearer {secret}"}, timeout=30)
    r.raise_for_status()
    r = requests.get(URL, params={"days": days}, timeout=30,
                     headers={"Authorization": f"Bearer {r.json()['value']}", "User-Agent": "nyc-events-click-report"})
    if r.status_code != 200:
        raise SystemExit(f"The click counter answered HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


def markdown(data):
    out = [f"## Visits and event clicks since {data['since']}", "",
           "Visits: page loads that came from outside the site (Reddit, Google, a typed address...), sent by the "
           "site's own page, so ad blockers don't hide them. Page views: every page load. Opened: someone opened an "
           "event's details. Clicked through: someone followed a link to the organizer or ticket site. Each event "
           "counts once per page view. Totals only; days are New York days."]
    for site, name in SITES.items():
        days = {}
        for r in data["daily"]:
            if r["site"] == site:
                days.setdefault(r["day"], {})[r["kind"]] = r["n"]
        out += ["", f"### {name}"]
        if not days:
            out += ["", "Nothing counted yet."]
            continue
        out += ["", "| Day | Visits | Page views | Opened | Clicked through |", "| --- | ---: | ---: | ---: | ---: |"]
        out += [f"| {day} | {n.get('visit_device', 0):,} | {n.get('view_page', 0):,} | {n.get('open', 0):,} | {n.get('link', 0):,} |"
                for day, n in sorted(days.items(), reverse=True)]
        phones = [r for r in data["top"] if r["site"] == site and r["kind"] == "visit_device"]
        if phones:
            out += ["", "Visits by device: " + ", ".join(f"{r['name']} {r['n']:,}" for r in phones)]
        for kind, title in TOP.items():
            rows = [r for r in data["top"] if r["site"] == site and r["kind"] == kind][:15]
            if rows:
                out += ["", f"**{title}**", ""] + [f"1. `{r['name']}`: {r['n']:,}" for r in rows]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--file", help="read a saved JSON report instead")
    ap.add_argument("--json", help="save the totals here")
    ap.add_argument("--markdown", help="save the summary here (default: print it)")
    a = ap.parse_args(argv)
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = fetch(a.days)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    text = markdown(data)
    if a.markdown:
        with open(a.markdown, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
