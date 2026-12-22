#!/usr/bin/env python3
"""Choose the ~30 pages the Thursday browser check opens (the scheduled Claude task "weekend-page-check").

First every pick in this weekend's Reddit posts (the emails use the same picks) is opened the way
check_pages.py does. Picks that read fine are done; the rest go to the browser. The remaining places go to
sites that refuse check_pages.py, the ones looked at longest ago first, so each comes up about once a month.
Sites that show a bot check even in a browser are listed for a person to open.

Usage:
  python scripts/browser_pages.py            # print the lists as JSON
  python scripts/browser_pages.py --write    # and remember which sites were chosen
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_pages as c  # noqa: E402

POSTS = os.path.expanduser("~/Documents/event_roundups")
HISTORY = os.path.join(c.LOGS, "browser-check-history.json")
PAGES, PICKS = 30, 20
BOT_CHECK = re.compile(r"(?:^|\.)(?:tridentbookscafe\.com|brooklinebooksmith\.com|harvard\.com|gardnermuseum\.org|"
                       r"portersquarebooks\.com|10times\.com|tickets\.taogroup\.com)$", re.I)
_PICK = re.compile(r"^\* \*\*\[(.+?)\]\((https?://\S+?)\)\*\*\s*(.*)$")
_DAY = re.compile(r"^## .*?\b(?:MON|TUES|WEDNES|THURS|FRI|SATUR|SUN)DAY, ([A-Z]{3})[A-Z]* (\d{1,2})\b")


def host(url):
    return re.sub(r"^www\.", "", urlparse(url).netloc.lower())


def weekend(today):
    """This week's Friday to Sunday (on a Saturday or Sunday, the one we are in)."""
    friday = today - timedelta(days=today.weekday() - 4)
    return friday, friday + timedelta(days=2)


def picks(text, first):
    """[(title, url, day or None, the rest of the line)] in a post whose first day is `first`."""
    out, day = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            m = _DAY.match(line)
            day = c._day(None, c.MONTHS[m.group(1).lower()], int(m.group(2)), first) if m else None
        m = _PICK.match(line)
        if m:
            out.append((m.group(1), m.group(2), day, m.group(3)))
    return out


def weekend_picks(folder, friday, sunday):
    """{url: pick} from the posts that cover the weekend, and the files read."""
    found, files = {}, []
    for f in sorted(os.listdir(folder)):
        m = re.match(r"(nyc|sf|boston)_.*?(\d{4}-\d{2}-\d{2})\.md$", f)
        if not m or not friday - timedelta(days=4) <= date.fromisoformat(m.group(2)) <= sunday:
            continue
        first = date.fromisoformat(m.group(2))
        with open(os.path.join(folder, f), encoding="utf-8") as h:
            these = [p for p in picks(h.read(), first) if (friday <= p[2] <= sunday if p[2] else first >= friday)]
        if these:
            files.append(f)
        for title, url, day, rest in these:
            found.setdefault(url, {"event": title, "link": url, "day": day.isoformat() if day else "all weekend",
                                   "we_say": rest[:160], "posts": []})["posts"].append(f)
    return found, files


def sort_picks(found, friday, get=c.fetch, agent=""):
    """(read fine, needs the browser). One request at a time per site, and none after a refusal."""
    import requests
    from concurrent.futures import ThreadPoolExecutor
    hosts, fine, look = defaultdict(list), [], []
    for p in found.values():
        hosts[host(p["link"])].append(p)

    def run(items):
        session, refused = requests.Session(), False
        for p in items:
            state, html = ("refused", "") if refused else get(p["link"], session, agent)
            refused = refused or state == "refused"
            day = date.fromisoformat(p["day"]) if p["day"] != "all weekend" else None
            wrong = c.read_page(html, p["event"], day or friday, p["link"], many=not day) if state == "ok" else None
            p["why"] = f"{wrong[0]}: {wrong[1][:160]}" if wrong else {
                "ok": "", "refused": "refuses scripts", "dead": "page not found", "no site": "the site does not load"}.get(state, "did not load")
            (look if p["why"] else fine).append(p)
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(run, hosts.values()))
    # A page that contradicts us or is gone matters more than one that only refuses scripts
    return fine, sorted(look, key=lambda p: (p["why"] == "refuses scripts", p["day"], p["link"]))


def rotation(refused, history, room, skip=()):
    """One page from each site that refuses the daily check, the ones looked at longest ago first."""
    by_host = {}
    for e in refused:
        by_host.setdefault(host(e["link"]), e)
    hosts = sorted((h for h in by_host if h not in skip and not BOT_CHECK.search(h)), key=lambda h: (history.get(h, ""), h))
    return [by_host[h] for h in hosts[:max(0, room)]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--posts", default=POSTS)
    args = ap.parse_args()
    import scrapers
    today = datetime.now(ZoneInfo("America/New_York")).date()
    friday, sunday = weekend(today)
    found, files = weekend_picks(args.posts, friday, sunday)
    fine, look = sort_picks(found, friday, agent=scrapers.UA_CHROME)
    by_hand = [p for p in look if BOT_CHECK.search(host(p["link"]))]
    look = [p for p in look if p not in by_hand]
    history = c._json(HISTORY)
    refused = [e for k in ("nyc", "boston") for e in c._json(os.path.join(c.LOGS, f"{k}-page-check.json")).get("refused", [])
               if e["date"] >= today.isoformat()]
    rest = rotation(refused, history, PAGES - min(len(look), PICKS), {host(p["link"]) for p in look[:PICKS]})
    print(json.dumps({
        "weekend": [friday.isoformat(), sunday.isoformat()], "posts_read": files, "picks": len(found), "picks_read_fine": len(fine),
        "open_picks": look[:PICKS], "picks_with_no_room": look[PICKS:], "open_sample": rest, "for_the_user_to_open": by_hand,
    }, indent=1, ensure_ascii=False))
    if args.write:
        history.update({host(p["link"]): today.isoformat() for p in look[:PICKS] + rest})
        c._write(HISTORY, json.dumps(history, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
