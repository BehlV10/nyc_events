"""Print how often the MCP connector's tools were called, per day (New York dates).

The connector (connector/worker.js) keeps counts only: calls per tool, per city, and how many returned
an error. No arguments, query text, locations or IP addresses are stored. Each Worker isolate writes its
running totals as the metadata of a "usage:<YYYY-MM-DD>:<isolate>" key in the EVENTS_API KV namespace;
this script lists those keys with Wrangler's own login (one request) and adds them up.

Usage:
  python scripts/connector_usage.py               # last 14 days
  python scripts/connector_usage.py --days 60
  python scripts/connector_usage.py --json        # totals as JSON
  python scripts/connector_usage.py --file keys.json   # a saved `wrangler kv key list` output
"""
import argparse
import json
import subprocess
import sys
from datetime import date, timedelta

NAMESPACE_ID = "fca3e9db46694a69a7661f36d6f26e0f"   # EVENTS_API, as in connector/wrangler.toml
TOOLS = ["search_events", "events_near", "get_event", "list_categories", "list_areas", "make_reddit_post"]
CITIES = ["nyc", "boston", "sf"]


def list_keys(namespace_id=NAMESPACE_ID):
    cmd = ["npx", "--yes", "wrangler@4", "kv", "key", "list", "--namespace-id", namespace_id, "--prefix", "usage:", "--remote"]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"wrangler failed ({out.returncode}): {out.stderr.strip() or out.stdout.strip()}\n"
                 "Log in first with: npx wrangler login")
    text = out.stdout
    return json.loads(text[text.index("["):])   # skip any banner Wrangler prints first


def totals(keys, since=None):
    """{day: {"tools": {name: n}, "cities": {city: n}, "errors": n, "calls": n}} from the key listing."""
    days = {}
    for k in keys:
        parts = (k.get("name") or "").split(":")
        meta = k.get("metadata") or {}
        if len(parts) != 3 or parts[0] != "usage" or not isinstance(meta, dict):
            continue
        day = parts[1]
        if since and day < since:
            continue
        d = days.setdefault(day, {"tools": {}, "cities": {}, "errors": 0, "calls": 0})
        for name, n in (meta.get("tools") or {}).items():
            d["tools"][name] = d["tools"].get(name, 0) + int(n)
            d["calls"] += int(n)
        for city, n in (meta.get("cities") or {}).items():
            d["cities"][city] = d["cities"].get(city, 0) + int(n)
        d["errors"] += int(meta.get("errors") or 0)
    return dict(sorted(days.items()))


def table(days):
    tools = TOOLS + sorted({t for d in days.values() for t in d["tools"]} - set(TOOLS))
    cols = ["day", "calls", *tools, *CITIES, "errors"]
    head = {"search_events": "search", "events_near": "near", "get_event": "get", "list_categories": "cats",
            "list_areas": "areas", "make_reddit_post": "reddit"}
    rows = [[head.get(c, c) for c in cols]]
    for day, d in days.items():
        rows.append([day, d["calls"], *(d["tools"].get(t, 0) for t in tools), *(d["cities"].get(c, 0) for c in CITIES), d["errors"]])
    if len(days) > 1:
        rows.append(["total", *(sum(r[i] for r in rows[1:]) for i in range(1, len(cols)))])
    widths = [max(len(str(r[i])) for r in rows) for i in range(len(cols))]
    return "\n".join("  ".join(str(v).rjust(w) if i else str(v).ljust(w) for i, (v, w) in enumerate(zip(r, widths))) for r in rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=14, help="how many days back (default 14)")
    ap.add_argument("--json", action="store_true", help="print the totals as JSON")
    ap.add_argument("--file", help="read a saved key listing instead of calling Wrangler")
    args = ap.parse_args(argv)
    if args.file:
        with open(args.file, encoding="utf-8") as f:
            keys = json.load(f)
    else:
        keys = list_keys()
    since = (date.today() - timedelta(days=args.days - 1)).isoformat()
    days = totals(keys, since)
    if args.json:
        print(json.dumps(days, indent=1))
    elif not days:
        print(f"No connector usage counted since {since}.")
    else:
        print(table(days))


if __name__ == "__main__":
    main()
