"""Daily visits to both sites from Cloudflare's server logs, next to the in-page counter.

Cloudflare Web Analytics (the visit counter) runs a script in the page, and ad blockers block it. Cloudflare's edge
logs see every request instead. This reads them through the GraphQL Analytics API (httpRequestsAdaptiveGroups,
kept 31 days on the free plan) and reports, for each site and New York day:

  server_visits        Cloudflare's own visit count (a page load arriving from another site or none) for HTML pages
                       (200/304, not mcp.*) from real browsers' user agents, leaving out known crawlers, headless
                       browsers and any IP with more than MAX_PAGES_PER_IP pages that day
  server_phone_visits  the same, from phones only: crawlers rarely pretend to be phones, so this is the cleanest figure
  page_views           HTML pages behind server_visits
  counter_visits       what the in-page counter saw (misses ad-blocker users)

The free logs can't tell every crawler that pretends to be a desktop browser from a person, so server_visits runs
high on some days, and counter_visits runs low. Real visits sit between the two. Counts come from Cloudflare's own
sampling-adjusted totals; IP addresses are only used inside the query to drop heavy crawlers, and nothing about a
visitor is stored. The free logs have no referrer, so sources come from the counter, as shares.

Environment: CLOUDFLARE_API_TOKEN with "Zone Analytics: Read" and "Account Analytics: Read".

Usage:
  python scripts/server_visits.py                  # last 7 complete days, both sites, table on stdout
  python scripts/server_visits.py --days 30 --json visits.json --markdown summary.md
"""
import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import requests

API = "https://api.cloudflare.com/client/v4/graphql"
ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "918a87c1185dfe7cc3e869d35cb3ff7a")
SITES = {
    "nycfunevents.com": "13b377eb5fe0babf1d1031ebd7c6c551",
    "wickedbostonevents.com": "4da4e196a7690bf64f574e4394b26751",
}
NY = ZoneInfo("America/New_York")
MAX_PAGES_PER_IP = 50
NOT_A_BROWSER = re.compile(r"bot|crawl|spider|curl|headless|unknown|python|wget|preview|fetch|scrap|http|java|go-|"
                           r"okhttp|node|axios|postman|perl|ruby|php|libwww|apache", re.I)

HTML_Q = """query($zone:String!,$since:Time!,$until:Time!){viewer{zones(filter:{zoneTag:$zone}){
  g: httpRequestsAdaptiveGroups(limit:10000, filter:{datetime_geq:$since, datetime_lt:$until,
      edgeResponseContentTypeName:"html", requestSource:"eyeball", edgeResponseStatus_in:[200,304],
      clientRequestHTTPHost_notlike:"mcp.%"}){
    count sum{ visits } dimensions{ clientIP userAgentBrowser clientDeviceType } } }}}"""
COUNTER_Q = """query($account:String!,$since:Time!,$until:Time!,$host:String!){viewer{accounts(filter:{accountTag:$account}){
  g: rumPageloadEventsAdaptiveGroups(limit:1, filter:{datetime_geq:$since, datetime_lt:$until, requestHost_like:$host}){
    sum{ visits } } }}}"""
SOURCES_Q = """query($account:String!,$since:Time!,$until:Time!,$host:String!){viewer{accounts(filter:{accountTag:$account}){
  g: rumPageloadEventsAdaptiveGroups(limit:20, filter:{datetime_geq:$since, datetime_lt:$until, requestHost_like:$host},
      orderBy:[sum_visits_DESC]){ sum{ visits } dimensions{ refererHost } } }}}"""


def gql(token, query, variables):
    r = requests.post(API, headers={"Authorization": f"Bearer {token}"}, json={"query": query, "variables": variables}, timeout=60)
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise RuntimeError("; ".join(e.get("message", str(e)) for e in body["errors"]))
    return body["data"]["viewer"]


def day_bounds(d):
    start = datetime.combine(d, time(0), NY)
    end = datetime.combine(d + timedelta(days=1), time(0), NY)
    fmt = lambda t: t.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    return fmt(start), fmt(end)


def count_day(html_rows):
    """Server-side totals for one site and day from the HTML log rows. Pure, so it can be tested."""
    per_ip = {}
    for r in html_rows:
        d = r["dimensions"]
        if NOT_A_BROWSER.search(d["userAgentBrowser"] or "unknown"):
            continue
        p = per_ip.setdefault(d["clientIP"], {"pages": 0, "visits": 0, "phone": 0})
        p["pages"] += r["count"]
        p["visits"] += r["sum"]["visits"]
        if d["clientDeviceType"] == "mobile":
            p["phone"] += r["sum"]["visits"]
    people = [p for p in per_ip.values() if p["pages"] <= MAX_PAGES_PER_IP]
    return {
        "server_visits": sum(p["visits"] for p in people),
        "server_phone_visits": sum(p["phone"] for p in people),
        "page_views": sum(p["pages"] for p in people),
    }


def collect(token, days, today=None):
    today = today or datetime.now(NY).date()
    out = {}
    for site, zone in SITES.items():
        out[site] = {}
        for i in range(days, 0, -1):
            d = today - timedelta(days=i)
            since, until = day_bounds(d)
            v = {"zone": zone, "since": since, "until": until}
            day = count_day(gql(token, HTML_Q, v)["zones"][0]["g"])
            try:
                g = gql(token, COUNTER_Q, {"account": ACCOUNT_ID, "since": since, "until": until, "host": f"%{site}"})["accounts"][0]["g"]
                day["counter_visits"] = g[0]["sum"]["visits"] if g else 0
            except Exception:  # noqa: BLE001 - the counter column is extra
                day["counter_visits"] = None
            out[site][d.isoformat()] = day
        since, _ = day_bounds(today - timedelta(days=days))
        _, until = day_bounds(today - timedelta(days=1))
        try:
            rows = gql(token, SOURCES_Q, {"account": ACCOUNT_ID, "since": since, "until": until, "host": f"%{site}"})["accounts"][0]["g"]
            total = sum(r["sum"]["visits"] for r in rows) or 1
            out[site]["_sources_share"] = {(r["dimensions"]["refererHost"] or "direct / app"): round(100 * r["sum"]["visits"] / total)
                                           for r in rows[:8]}
        except Exception as e:  # noqa: BLE001 - sources are extra
            out[site]["_sources_share"] = {"unavailable": str(e)[:120]}
    return out


def markdown(data):
    lines = ["# Daily visits: server logs and the in-page counter", "",
             "Server visits come from Cloudflare's logs, so ad blockers can't hide anyone, but some crawlers that pretend "
             "to be desktop browsers slip in. The counter misses ad-blocker users. Real visits sit between the two; "
             "phone visits are the cleanest server figure.", ""]
    for site, days in data.items():
        lines += [f"## {site}", "", "| Day | Server visits | Phone visits (server) | Page views (server) | Counter visits |",
                  "|---|---:|---:|---:|---:|"]
        for d, v in days.items():
            if d.startswith("_"):
                continue
            counter = "?" if v.get("counter_visits") is None else v["counter_visits"]
            lines.append(f"| {d} | {v['server_visits']} | {v['server_phone_visits']} | {v['page_views']} | {counter} |")
        src = days.get("_sources_share") or {}
        if src:
            lines += ["", "Sources (share of visits the in-page counter saw; ad blockers hide some): "
                      + ", ".join(f"{k} {v}%" for k, v in src.items())]
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json")
    ap.add_argument("--markdown")
    args = ap.parse_args()
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        sys.exit("Set CLOUDFLARE_API_TOKEN (needs Zone Analytics: Read).")
    try:
        data = collect(token, min(max(args.days, 1), 30))
    except (requests.HTTPError, RuntimeError) as e:
        msg = (f"Could not read Cloudflare analytics ({e}). The token needs 'Zone Analytics: Read' for both zones "
               "and 'Account Analytics: Read'.")
        if args.markdown:
            with open(args.markdown, "w") as f:
                f.write(msg + "\n")
        sys.exit(msg)
    text = markdown(data)
    print(text)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(data, f, indent=2)
    if args.markdown:
        with open(args.markdown, "w") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
