#!/usr/bin/env python3
"""Find venues and organizers people link to on Reddit that the calendar doesn't scrape yet.

Reddit is used only to discover sources. Nothing from Reddit goes on the site: this keeps no
post text, titles or usernames, only the links in posts and comments, and writes a report for a
person to review. Each lead is then added the usual way, as the venue's or organizer's own
calendar (see discover_venues.py and eventbrite_organizers.json), so listings come from the
source and keep working after the Reddit post is gone.

  1. Read: new posts in a few local subreddits through Reddit's official Data API (OAuth,
     application-only), plus the comments of event threads ("this weekend", "weekly events"...).
     Low volume: one request a second, a few dozen per run.
  2. Extract: every outbound link. Ticket links are reduced to the organizer or venue behind
     them (Eventbrite organizer, DICE venue, Luma calendar, RA club); other links to their site.
  3. Skip what's covered: sites and organizers already scraped, pending or excluded, links to
     events already on the calendar, and social/link-shortener/ticketing hosts.
  4. Report: leads ranked by how many different posts mention them, with Reddit permalinks as
     evidence. --probe also tries the generic calendar readers on new sites and counts upcoming
     events.

Needs Reddit API access (an approved app under Reddit's Developer Terms). Set
REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET and REDDIT_USER_AGENT (e.g.
"script:nycfunevents-discovery:1.0 (by /u/yourname)"). Respect each subreddit's rules on bots.

usage:
  python3 scripts/discover_reddit.py                       # read the API, write the report
  python3 scripts/discover_reddit.py --probe 20            # ...and try readers on the top 20 sites
  python3 scripts/discover_reddit.py --from-json dump.json # read saved API responses instead (offline)

The report (.cache/reddit_discovery.md and .json) is rebuilt on every run and never committed,
so links from deleted posts don't linger.
"""
import argparse
import collections
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import discover_venues as dv  # noqa: E402

# --- Per-site settings (the Boston copy of this file differs only here) ---------------------
SUBREDDITS = ("nyc", "AskNYC", "Brooklyn", "Queens", "bronx", "statenisland", "NYCbitcheswithtaste")
# ---------------------------------------------------------------------------------------------

EVENT_THREAD = re.compile(r"(?i)\b(?:this weekend|weekend plans|things to do|what'?s happening|"
                          r"events?\b|this week|tonight|recommendations?)")
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
REQUEST_GAP = 1.0          # seconds between API calls (Reddit allows 100 a minute)
POSTS_PER_SUB = 100
MAX_THREADS = 15           # event threads whose comments are read per run
MIN_POSTS = 1              # leads need this many different posts

_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|]+")
_PATHS = [  # (kind, host pattern, path pattern) -> the organizer or venue a ticket link points at
    ("eventbrite_organizer", re.compile(r"(?:^|\.)eventbrite\.[a-z.]+$"), re.compile(r"^/o/[^/]*?-?(\d{8,14})")),
    ("eventbrite_event", re.compile(r"(?:^|\.)eventbrite\.[a-z.]+$"), re.compile(r"^/e/[^/]*?-?(\d{8,14})")),
    ("dice_venue", re.compile(r"(?:^|\.)dice\.fm$"), re.compile(r"^/venue/([a-z0-9-]+)")),
    ("ra_club", re.compile(r"(?:^|\.)ra\.co$"), re.compile(r"^/clubs/(\d+)")),
    ("luma_calendar", re.compile(r"^(?:lu\.ma|luma\.com)$"), re.compile(r"^/(?!e/|event/|user/|discover|signin)([a-z0-9-]{3,})/?$")),
    ("partiful_host", re.compile(r"^partiful\.com$"), re.compile(r"^/u/([A-Za-z0-9_-]+)")),
]
_NOT_A_LEAD = {"reddit.com", "redd.it", "redditmedia.com", "redditstatic.com", "imgur.com",
               "giphy.com", "wikipedia.org", "nytimes.com", "gothamist.com", "timeout.com",
               "maps.apple.com", "goo.gl", "nyc.gov", "mta.info", "amazon.com", "yelp.com",
               "theinfatuation.com", "eater.com", "nycfunevents.com", "wickedbostonevents.com"}


# --- 1. read ---------------------------------------------------------------------------------

class RedditAPI:
    """Application-only OAuth client for Reddit's Data API, one request per REQUEST_GAP."""

    def __init__(self, client_id, secret, user_agent, session=None):
        import requests
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = user_agent
        r = self.s.post(TOKEN_URL, auth=(client_id, secret), data={"grant_type": "client_credentials"}, timeout=30)
        r.raise_for_status()
        self.s.headers["Authorization"] = f"bearer {r.json()['access_token']}"
        self._last = 0.0

    def get(self, path, **params):
        wait = self._last + REQUEST_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        r = self.s.get(f"{API}{path}", params={"raw_json": 1, **params}, timeout=30)
        self._last = time.monotonic()
        if float(r.headers.get("x-ratelimit-remaining", 100) or 100) < 5:
            time.sleep(float(r.headers.get("x-ratelimit-reset", 60) or 60))
        r.raise_for_status()
        return r.json()


def read_reddit(api, subreddits=SUBREDDITS, posts=POSTS_PER_SUB, max_threads=MAX_THREADS):
    """Raw API responses: [{"sub", "listing"}] and [{"sub", "thread"}], the same shape --from-json reads."""
    listings, threads = [], []
    for sub in subreddits:
        try:
            listing = api.get(f"/r/{sub}/new", limit=min(posts, 100))
        except Exception as ex:  # private, banned or renamed subreddits shouldn't stop the run
            print(f"r/{sub}: {type(ex).__name__}: {ex}", file=sys.stderr)
            continue
        listings.append({"sub": sub, "listing": listing})
    for sub, post in pick_threads(listings, max_threads):
        try:
            threads.append({"sub": sub, "thread": api.get(f"/comments/{post['id']}", limit=500, depth=4)})
        except Exception as ex:
            print(f"thread {post['id']}: {type(ex).__name__}", file=sys.stderr)
    return {"listings": listings, "threads": threads}


def _children(listing):
    return [c.get("data") or {} for c in ((listing or {}).get("data") or {}).get("children") or []]


def pick_threads(listings, max_threads=MAX_THREADS):
    """Event threads worth reading the comments of: an event-ish title and some comments."""
    picked = []
    for item in listings:
        for p in _children(item["listing"]):
            if EVENT_THREAD.search(p.get("title") or "") and (p.get("num_comments") or 0) >= 3:
                picked.append((item["sub"], p))
    picked.sort(key=lambda sp: -(sp[1].get("num_comments") or 0))
    return picked[:max_threads]


# --- 2. extract ------------------------------------------------------------------------------

def _comment_bodies(node):
    """Every comment body in a comments tree (Listing / t1 / replies)."""
    if isinstance(node, list):
        for n in node:
            yield from _comment_bodies(n)
        return
    if not isinstance(node, dict):
        return
    data = node.get("data") or {}
    if node.get("kind") == "t1" and data.get("body"):
        yield data["body"]
    if node.get("kind") == "Listing":
        for c in data.get("children") or []:
            yield from _comment_bodies(c)
    replies = data.get("replies")
    if isinstance(replies, dict):
        yield from _comment_bodies(replies)


def links(dump):
    """[(url, sub, post_id, permalink, created)] from posts and comments. No text is kept."""
    out = []
    for item in dump.get("listings") or []:
        for p in _children(item["listing"]):
            if p.get("removed_by_category") or p.get("author") == "[deleted]":
                continue
            meta = (item["sub"], p.get("id"), p.get("permalink"), p.get("created_utc"))
            urls = [p.get("url_overridden_by_dest") or ""] + _URL.findall(p.get("selftext") or "")
            out += [(u, *meta) for u in urls if u.startswith("http")]
    for item in dump.get("threads") or []:
        thread = item["thread"] if isinstance(item["thread"], list) else [item["thread"]]
        post = (_children(thread[0]) or [{}])[0] if thread else {}
        meta = (item["sub"], post.get("id"), post.get("permalink"), post.get("created_utc"))
        for body in _comment_bodies(thread[1:]):
            out += [(u, *meta) for u in _URL.findall(body)]
    return out


def _clean(url):
    url = url.rstrip(".,;:!?*_~)]}>")
    if "google.com/url" in url or "l.facebook.com" in url or "out.reddit.com" in url:
        q = parse_qs(urlparse(url).query)
        url = (q.get("q") or q.get("u") or q.get("url") or [url])[0]
    return url


def lead_for(url):
    """(kind, key, label) for the venue/organizer a link points at, or None when it isn't one."""
    url = _clean(url)
    parsed = urlparse(url)
    host = dv._domain(url)
    if not host or "." not in host:
        return None
    platform = False
    for kind, host_rx, path_rx in _PATHS:
        if host_rx.search(host):
            platform = True
            m = path_rx.match(parsed.path or "/")
            if not m or (kind == "luma_calendar" and re.fullmatch(r"(?=.*\d)[a-z0-9]{8}", m.group(1))):
                continue  # lu.ma/x7k2abcd is one event, not a calendar
            return (kind, m.group(1).lower() if kind != "partiful_host" else m.group(1), url)
    if platform:
        return None
    base = dv._base_domain(host)
    if base in _NOT_A_LEAD or host in _NOT_A_LEAD or dv._skip_domain(host):
        return None
    return ("site", base, f"https://{host}/")


# --- 3. skip what's covered ------------------------------------------------------------------

def covered(root=ROOT, scrapers_mod=None):
    """{kind: set(keys)} already scraped, pending or excluded, plus event URLs on the calendar."""
    out = collections.defaultdict(set)
    if scrapers_mod is not None:
        for v in getattr(scrapers_mod, "_ALL_VENUES", []):
            for field in ("url", "website", "from_website"):
                d = dv._domain(v.get(field) or "")
                if d:
                    out["site"].add(dv._base_domain(d))
            text = json.dumps(v, default=str)
            for kind, host_rx, path_rx in _PATHS:
                for u in _URL.findall(text):
                    lead = lead_for(u)
                    if lead and lead[0] == kind:
                        out[kind].add(lead[1])
    for rows in dv.load_discovered(os.path.join(root, "discovered_sources.json")).values():
        for r in rows:
            d = dv._domain(r.get("from_website") or r.get("url") or "")
            if d:
                out["site"].add(dv._base_domain(d))
    try:
        with open(os.path.join(root, "eventbrite_organizers.json"), encoding="utf-8") as f:
            eb = json.load(f)
        for k in ("sources", "excluded", "pending"):
            out["eventbrite_organizer"] |= {str(r.get("id")) for r in eb.get(k) or [] if r.get("id")}
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(root, "events.json"), encoding="utf-8") as f:
            data = json.load(f)
        for v in data.get("venues") or []:
            for e in v.get("events") or []:
                if e.get("url"):
                    out["event_url"].add(_clean(e["url"]).split("?")[0].rstrip("/").lower())
    except (OSError, ValueError):
        pass
    return out


# --- 4. rank and report ----------------------------------------------------------------------

def rank(found_links, known, min_posts=MIN_POSTS):
    """Leads not yet covered, most-mentioned first: [{kind, key, url, posts, mentions, subs, permalinks}]."""
    leads = {}
    for url, sub, post_id, permalink, created in found_links:
        if _clean(url).split("?")[0].rstrip("/").lower() in known.get("event_url", ()):
            continue
        lead = lead_for(url)
        if not lead:
            continue
        kind, key, example = lead
        if key in known.get(kind, ()):
            continue
        L = leads.setdefault((kind, key), {"kind": kind, "key": key, "url": example, "posts": set(),
                                           "mentions": 0, "subs": collections.Counter(), "permalinks": []})
        L["mentions"] += 1
        L["subs"][sub] += 1
        if post_id and post_id not in L["posts"]:
            L["posts"].add(post_id)
            if permalink and len(L["permalinks"]) < 3:
                L["permalinks"].append(f"https://www.reddit.com{permalink}")
    out = []
    for L in leads.values():
        if len(L["posts"]) >= min_posts:
            out.append({**L, "posts": len(L["posts"]), "subs": [s for s, _ in L["subs"].most_common()]})
    out.sort(key=lambda L: (-L["posts"], -L["mentions"], L["kind"], L["key"]))
    return out


def probe(lead, ua):
    """For a new site: the first generic reader that finds upcoming events there, else None."""
    engines = dv._engines()
    for key, url, extra in dv.candidates(lead["url"], ua):
        try:
            found = dv._upcoming(engines[key](url, ua, **dv._kwargs(key, {"name": lead["key"]}, extra)))
        except Exception:
            continue
        if found:
            outside = sum(1 for e in found if dv._address_outside_region(e.get("address")))
            return {"scraper": key, "url": url, "upcoming": len(found), "outside_area": outside}
    return None


_HOW = {
    "site": "check its own calendar (discover_venues engines, or a hand-written scraper)",
    "eventbrite_organizer": "add the id to eventbrite_organizers.json if it has 2+ upcoming local events",
    "eventbrite_event": "open the event, find its organizer, and treat that as an organizer lead",
    "dice_venue": "check the DICE venue page; add the venue if its own site has no calendar",
    "ra_club": "check the club's own site, then its RA page",
    "luma_calendar": "add to the followed Luma calendars",
    "partiful_host": "one-off parties are usually private; add only public recurring series",
}


def report(leads, n_links, n_posts, probed=None):
    probed = probed or {}
    lines = [f"# Reddit source discovery ({datetime.now(timezone.utc):%Y-%m-%d})", "",
             f"{n_links} links from {n_posts} posts and threads; {len(leads)} uncovered leads.",
             "Reddit is evidence only: add each lead from its own calendar, never from the post.", ""]
    by_kind = collections.defaultdict(list)
    for L in leads:
        by_kind[L["kind"]].append(L)
    for kind, rows in by_kind.items():
        lines += [f"## {kind.replace('_', ' ').title()} ({len(rows)})", "", f"Next step: {_HOW[kind]}.", "",
                  "| Lead | Posts | Subreddits | Calendar check | Seen in |", "| --- | --- | --- | --- | --- |"]
        for L in rows:
            p = probed.get((L["kind"], L["key"]))
            check = (f"{p['scraper']}: {p['upcoming']} upcoming" + (f", {p['outside_area']} outside the area"
                     if p.get("outside_area") else "")) if p else ("none found" if (L["kind"], L["key"]) in probed else "")
            seen = " ".join(f"[{i + 1}]({u})" for i, u in enumerate(L["permalinks"]))
            lines.append(f"| [{L['key']}]({L['url']}) | {L['posts']} | {', '.join('r/' + s for s in L['subs'])} "
                         f"| {check} | {seen} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-json", help="read saved API responses ({listings, threads}) instead of the API")
    ap.add_argument("--save-json", help="also save the API responses here (for --from-json later)")
    ap.add_argument("--probe", type=int, default=0, metavar="N", help="try calendar readers on the top N new sites")
    ap.add_argument("--min-posts", type=int, default=MIN_POSTS)
    ap.add_argument("--report", default=os.path.join(ROOT, ".cache", "reddit_discovery.md"))
    ap.add_argument("--json-out", default=os.path.join(ROOT, ".cache", "reddit_discovery.json"))
    args = ap.parse_args(argv)

    if args.from_json:
        with open(args.from_json, encoding="utf-8") as f:
            dump = json.load(f)
    else:
        env = {k: os.environ.get(k) for k in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USER_AGENT")}
        missing = [k for k, v in env.items() if not v]
        if missing:
            print(f"Missing {', '.join(missing)}: this needs an approved Reddit API app (see the docstring), "
                  "or --from-json with saved responses.", file=sys.stderr)
            return 2
        dump = read_reddit(RedditAPI(env["REDDIT_CLIENT_ID"], env["REDDIT_CLIENT_SECRET"], env["REDDIT_USER_AGENT"]))
        if args.save_json:
            with open(args.save_json, "w", encoding="utf-8") as f:
                json.dump(dump, f)

    import scrapers
    found = links(dump)
    leads = rank(found, covered(scrapers_mod=scrapers), args.min_posts)
    probed = {}
    for L in [L for L in leads if L["kind"] == "site"][:args.probe]:
        probed[(L["kind"], L["key"])] = probe(L, scrapers.UA_CHROME)
    n_posts = len({(s, p) for _, s, p, _, _ in found})
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report(leads, len(found), n_posts, probed))
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump([{**L, "probe": probed.get((L["kind"], L["key"]))} for L in leads], f, indent=1)
    print(f"{len(leads)} leads from {len(found)} links in {n_posts} posts -> {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
