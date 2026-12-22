"""Daily visits to both sites from Cloudflare's server logs, so ad blockers can't hide anyone.

Cloudflare Web Analytics (the visit counter) runs a script in the page, and ad blockers block it. Cloudflare's edge
logs see every request instead. This reads them through the GraphQL Analytics API (httpRequestsAdaptiveGroups,
kept 31 days on the free plan) and counts, for each site and New York day:

  visitors    distinct client IPs that loaded an HTML page (200/304, not mcp.*) with a real browser's user agent,
              made at most MAX_PAGES_PER_IP HTML requests that day, and also fetched a page asset (icon, manifest,
              image, script or stylesheet). Crawlers that pretend to be browsers usually fetch only the HTML.
  page_views  their HTML requests
  devices     visitors by device type
  top_pages   most-viewed paths

The free logs have no referrer, so sources (Reddit, Google...) come from Web Analytics, which ad blockers can
hide: shares, not totals. IP addresses are only used inside the counting; nothing about a visitor is stored.

Environment: CLOUDFLARE_API_TOKEN with "Zone Analytics: Read" (and "Account Analytics: Read" for sources).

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
ASSET_TYPES = {"svg", "webmanifest", "png", "jpeg", "gif", "webp", "avif", "ico", "js", "css", "woff", "woff2"}

HTML_Q = """query($zone:String!,$since:Time!,$until:Time!){viewer{zones(filter:{zoneTag:$zone}){
  g: httpRequestsAdaptiveGroups(limit:10000, filter:{datetime_geq:$since, datetime_lt:$until,
      edgeResponseContentTypeName:"html", requestSource:"eyeball", edgeResponseStatus_in:[200,304],
      clientRequestHTTPHost_notlike:"mcp.%"}){
    count dimensions{ clientIP userAgentBrowser clientDeviceType clientRequestPath } } }}}"""
ASSET_Q = """query($zone:String!,$since:Time!,$until:Time!){viewer{zones(filter:{zoneTag:$zone}){
  g: httpRequestsAdaptiveGroups(limit:10000, filter:{datetime_geq:$since, datetime_lt:$until,
      edgeResponseContentTypeName_neq:"html", requestSource:"eyeball", clientRequestHTTPHost_notlike:"mcp.%"}){
    count dimensions{ clientIP edgeResponseContentTypeName } } }}}"""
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


def count_day(html_rows, asset_rows):
    """Totals for one site and day from the two log queries. Pure, so it can be tested."""
    with_assets = {r["dimensions"]["clientIP"] for r in asset_rows
                   if r["dimensions"]["edgeResponseContentTypeName"] in ASSET_TYPES}
    per_ip, device, paths = Counter(), {}, {}
    for r in html_rows:
        d = r["dimensions"]
        if NOT_A_BROWSER.search(d["userAgentBrowser"] or "unknown"):
            continue
        per_ip[d["clientIP"]] += r["count"]
        device.setdefault(d["clientIP"], d["clientDeviceType"] or "unknown")
        paths.setdefault(d["clientIP"], Counter())[d["clientRequestPath"]] += r["count"]
    people = [ip for ip, n in per_ip.items() if n <= MAX_PAGES_PER_IP and ip in with_assets]
    pages = Counter()
    for ip in people:
        pages.update(paths[ip])
    return {
        "visitors": len(people),
        "page_views": sum(per_ip[ip] for ip in people),
        "devices": dict(Counter(device[ip] for ip in people).most_common()),
        "top_pages": dict(pages.most_common(10)),
        "browser_ips_before_filters": len(per_ip),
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
            html = gql(token, HTML_Q, v)["zones"][0]["g"]
            assets = gql(token, ASSET_Q, v)["zones"][0]["g"]
            out[site][d.isoformat()] = count_day(html, assets)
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
    lines = ["# Visits from Cloudflare's server logs", "",
             "Counted on the server, so ad blockers can't hide anyone. Crawlers and bots pretending to be browsers are "
             "left out as well as the logs allow.", ""]
    for site, days in data.items():
        lines += [f"## {site}", "", "| Day | Visitors | Page views | Phones |", "|---|---:|---:|---:|"]
        for d, v in days.items():
            if d.startswith("_"):
                continue
            lines.append(f"| {d} | {v['visitors']} | {v['page_views']} | {v['devices'].get('mobile', 0)} |")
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
               "(and 'Account Analytics: Read' for sources).")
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
