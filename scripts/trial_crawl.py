#!/usr/bin/env python3
"""Run the full NYC crawl exactly as the live job does, publish nothing, and report what the ticket-page checks did.

Used by .github/workflows/trial-crawl.yml. Writes the listings to --events and a Markdown report to --out: how long each
check took and how much of the time budget was left, what Eventbrite answered, and every listing removed, moved,
retimed, repriced or marked sold out.

Usage:
  SCRAPE_SOFT_DEADLINE_SECS=3900 python scripts/trial_crawl.py --events /tmp/events.json --out /tmp/report.md
"""
import argparse
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SHOWN = 60   # listings printed per kind of change


def snapshot(results):
    return {id(e): (e, r.get("venue"), e.get("name"), e.get("date"), e.get("price"), bool(e.get("sold_out")), e.get("url"))
            for r in results for e in r.get("events") or []}


def changes(before, results):
    """{kind: [line, ...]} between a snapshot and the listings now."""
    now, out = {id(e) for r in results for e in r.get("events") or []}, {k: [] for k in ("removed", "moved or retimed", "relinked", "price", "sold out", "back on sale")}
    for key, (e, source, name, date, price, sold, url) in before.items():
        head = f"{source} | {name} | {str(date)[:16]}"
        if key not in now:
            out["removed"].append(f"{head} | {url}")
            continue
        if e.get("date") != date:
            out["moved or retimed"].append(f"{head} -> {str(e.get('date'))[:16]} | {url}")
        if e.get("url") != url:
            out["relinked"].append(f"{head} | {e.get('url')}")
        if e.get("price") != price:
            out["price"].append(f"{head} | {price} -> {e.get('price')}")
        if bool(e.get("sold_out")) != sold:
            out["back on sale" if sold else "sold out"].append(f"{head} | {url}")
    return out


def watch(module, name, log, started, late):
    """Time module.name(results) and note what it changed."""
    real = getattr(module, name)

    def wrapped(results, *args, **kw):
        before, t0, was_late = snapshot(results), time.monotonic(), late()
        try:
            return real(results, *args, **kw)
        finally:
            log.append({"name": f"{module.__name__}.{name}", "at": (t0 - started) / 60, "took": (time.monotonic() - t0) / 60,
                        "late": was_late, "cut": late(), "changes": changes(before, results)})
    setattr(module, name, wrapped)


def count_answers(module, name, answers):
    real = getattr(module, name)

    def wrapped(*args, **kw):
        try:
            out = real(*args, **kw)
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            answers[name, f"{type(exc).__name__} {code or ''}".strip()] += 1
            raise
        answers[name, "answered"] += 1
        return out
    setattr(module, name, wrapped)


def report(log, answers, minutes, budget, total):
    lines = ["## Trial crawl", "", f"{total:,} listings. The crawl took {minutes:.0f} minutes; its budget is {budget:.0f}. Nothing was published.", "",
             "| Check | Started at (min) | Took (min) | Out of time |", "|---|---|---|---|"]
    lines += [f"| {x['name']} | {x['at']:.1f} | {x['took']:.1f} | {'before it began' if x['late'] else 'part-way' if x['cut'] else 'no'} |" for x in log]
    lines += ["", "**Eventbrite's answers:** " + (", ".join(f"{name.strip('_')}: {what} x{n}" for (name, what), n in sorted(answers.items())) or "never asked")]
    for x in log:
        for kind, rows in x["changes"].items():
            if rows:
                lines += ["", f"<details><summary>{x['name']}: {kind} ({len(rows)})</summary>", "", "```"]
                lines += rows[:SHOWN] + ([f"... and {len(rows) - SHOWN} more"] if len(rows) > SHOWN else []) + ["```", "", "</details>"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    import event_prices
    import eventbrite_check
    import free_claims
    import scrapers
    import server
    started, log, answers = time.monotonic(), [], Counter()
    for module, name in ((eventbrite_check, "check"), (event_prices, "fill_missing_prices"), (free_claims, "check_pages")):
        watch(module, name, log, started, scrapers._past_run_deadline)
    for name in ("_fetch", "_find_edition"):
        count_answers(eventbrite_check, name, answers)
    server.export_json(args.events)
    import json
    with open(args.events, encoding="utf-8") as f:
        total = sum(len(v.get("events") or []) for v in json.load(f)["venues"])
    text = report(log, answers, (time.monotonic() - started) / 60, float(os.environ.get("SCRAPE_SOFT_DEADLINE_SECS") or 0) / 60, total)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0 if len(log) == 3 and answers["_fetch", "answered"] else 1


if __name__ == "__main__":
    sys.exit(main())
