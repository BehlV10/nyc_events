#!/usr/bin/env python3
"""Try the generic scrapers on the website of an Add Event submission or venue suggestion.

    probe_source.py --payload '<submission json>' --out probe.json   # probe; prints found=true|false
    probe_source.py --apply probe.json                              # add the found source to discovered_sources.json

The website is the submission's `website` field, else its link (`url`) unless that's a ticketing,
social or link site. When run in GitHub Actions it also writes to $GITHUB_OUTPUT:
  found=true, branch, title   a generic scraper found upcoming events: probe_pr.md holds the PR body
  needs_scraper=true, title   the site loaded but no generic scraper found events (a page that builds
                              its calendar in the browser, a custom site): probe_issue.md holds the
                              body of an issue asking for a hand-written scraper
Nothing is added to the site until the PR is merged. Ported from boston_events (Dec 2026).
"""
import argparse
import ipaddress
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import scrapers  # noqa: E402

# Sites that host many organizers' pages or just link elsewhere; a flyer pointing at one of these
# doesn't identify a calendar we could scrape as a single source.
SKIP_DOMAINS = {
    "instagram.com", "facebook.com", "fb.me", "tiktok.com", "x.com", "twitter.com", "linktr.ee",
    "linkin.bio", "bit.ly", "tinyurl.com", "google.com", "forms.gle", "goo.gl", "youtube.com",
    "ticketmaster.com", "livenation.com", "dice.fm", "partiful.com", "meetup.com", "tixr.com",
    "eventbrite.com", "axs.com", "seetickets.us", "venmo.com", "paypal.com", "gofundme.com",
    "posh.vip",  # its terms forbid scrapers; Posh events come in through submissions
    "lu.ma", "luma.com", "resident-advisor.net", "ra.co", "shotgun.live", "universe.com", "showclix.com",
}


def _is_ical(url):
    p = urlparse(url)
    path = p.path.lower()
    return path.endswith(".ics") or "/ical/" in path or "/ics/" in path or "format=ical" in p.query.lower()


def _domain(url):
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _skip_reason(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return "not an http(s) link"
    host = p.hostname.lower()
    try:
        ipaddress.ip_address(host)
        return "IP address, not a website"
    except ValueError:
        pass
    if host == "localhost" or "." not in host:
        return "not a public website"
    dom = _domain(url)
    if _is_ical(url):
        return None  # a calendar feed (Google Calendar, Tockify, ...) is scrapeable wherever it's hosted
    is_eb_org = dom.endswith("eventbrite.com") and "/o/" in p.path
    if not is_eb_org and any(dom == d or dom.endswith("." + d) for d in SKIP_DOMAINS):
        return f"{dom} is a social, ticketing or link site, not the venue's own calendar"
    return None


def known_domains():
    doms = set()
    for v in scrapers._ALL_VENUES:
        url = v.get("url") or ""
        if "eventbrite.com/o/" in url or _is_ical(url):
            doms.add(url.rstrip("/").lower())  # organizer pages share a domain; compare whole URLs
        elif url:
            doms.add(_domain(url))
    return doms


def candidates(url):
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if "eventbrite.com" in p.netloc and "/o/" in p.path:
        return [("eventbrite_org", url)]
    if _is_ical(url):
        return [("ical", url)]
    seen, out = set(), []
    for key, u in (
        ("tribe", f"{base}/wp-json/tribe/events/v1/events"),
        ("squarespace", url),
        ("squarespace", f"{base}/events"),
        ("wix", url),
        ("jsonld", url),
        ("jsonld", f"{base}/events"),
        ("jsonld", f"{base}/calendar"),
    ):
        if (key, u.rstrip("/")) not in seen:
            seen.add((key, u.rstrip("/")))
            out.append((key, u))
    return out


def _upcoming(events):
    now = datetime.now(timezone.utc)
    out = []
    for e in events or []:
        try:
            dt = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=scrapers.EASTERN)
        if dt >= now and e.get("name"):
            out.append(e)
    return out


def probe(website, venue="", category="", ua=None):
    """Return {"found": bool, ...}. found=True includes scraper, url and a sample of events."""
    website = (website or "").strip()
    reason = _skip_reason(website)
    if reason:
        return {"found": False, "website": website, "reason": reason}
    dom = _domain(website)
    known = known_domains()
    shared_host = _is_ical(website) or "eventbrite.com/o/" in website
    if (dom in known and not shared_host) or website.rstrip("/").lower() in known:
        return {"found": False, "website": website, "reason": f"{dom} is already a source"}
    ua = ua or scrapers.UA_CHROME
    tried = []
    for key, url in candidates(website):
        try:
            events = _upcoming(scrapers.GENERIC_SCRAPERS[key](url, ua))
        except Exception as ex:  # a candidate path that 404s or isn't that platform
            tried.append(f"{key} {url}: {type(ex).__name__}")
            continue
        tried.append(f"{key} {url}: {len(events)} upcoming")
        if events:
            events.sort(key=lambda e: e.get("date") or "")
            return {
                "found": True, "website": website, "scraper": key, "url": url,
                "name": (venue or dom).strip()[:120], "venue": (venue or "").strip()[:120],
                "default_category": category or "community",
                "count": len(events),
                "sample": [{"name": e.get("name"), "date": e.get("date"), "url": e.get("url")} for e in events[:8]],
                "tried": tried,
            }
    return {"found": False, "website": website, "name": (venue or dom).strip()[:120],
            "default_category": category or "community", "needs_scraper": True,
            "reason": "no generic scraper found upcoming events", "tried": tried}


def apply(result, path=None):
    path = path or scrapers.DISCOVERED_SOURCES_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = []
    # A plain list, or {sources, pending, excluded} once scripts/discover_venues.py has run
    rows = data if isinstance(data, list) else data.setdefault("sources", [])
    known = rows if isinstance(data, list) else [r for k in ("sources", "pending", "excluded") for r in data.get(k) or []]
    if any(r.get("url") == result["url"] for r in known):
        return False
    row = {"name": result["name"], "url": result["url"], "scraper": result["scraper"],
           "default_category": result["default_category"],
           "added": datetime.now(timezone.utc).date().isoformat(), "from_website": result["website"]}
    if result.get("venue"):
        row["venue"] = result["venue"]
        if result.get("kind") == "venue":
            # A suggested venue is the place itself: name it on every event, as the loader does for
            # venue_name. An event submission's site may be an organizer whose events move around.
            row["venue_name"] = result["venue"]
    rows.append(row)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return True


def _sample_table(result):
    lines = ["| Date | Event |", "|---|---|"]
    for e in result.get("sample") or []:
        name = str(e.get("name") or "").replace("|", "/")[:90]
        lines.append(f"| {str(e.get('date') or '')[:16]} | [{name}]({e.get('url') or result['url']}) |")
    return lines


def _tried(result):
    return ["", "<details><summary>Paths tried</summary>", ""] + [f"- {t}" for t in result.get("tried", [])] + ["", "</details>"]


def _origin(result):
    return {"venue": "A venue suggestion", "event": "An Add Event submission"}.get(result.get("kind"), "A submission")


def pr_body(result):
    lines = [
        f"{_origin(result)} named **{result['website']}**. The `{result['scraper']}` scraper found "
        f"{result['count']} upcoming events at {result['url']}.",
        "",
        "Merging adds it to `discovered_sources.json`, so every scrape reads it. Check that it's a real "
        "New York City venue or organizer and that the sample looks right.",
        "",
        *_sample_table(result),
        *_tried(result),
        "", "Opened automatically by the community-event workflow.",
    ]
    return "\n".join(lines)


def issue_body(result, payload=None):
    shown = {k: (payload or {}).get(k) for k in ("name", "venue", "date", "url", "website", "address", "city",
                                                 "category", "description", "notes") if (payload or {}).get(k)}
    lines = [
        f"{_origin(result)} named **{result['website']}**, but none of the generic scrapers found upcoming "
        "events on it. The page may build its calendar in the browser or use a layout they don't read.",
        "",
        "To add it, write a scraper for this site in `scrapers.py` and add it to the source list (or a row in "
        "`discovered_sources.json` if a generic scraper works on another page of the site). Close this issue "
        "if the site isn't worth following.",
        "",
        "**Submission**",
        "",
        "```json",
        json.dumps(shown, indent=1, ensure_ascii=False),
        "```",
        *_tried(result),
        "", "Opened automatically by the community-event workflow.",
    ]
    return "\n".join(lines)


def _slug(result):
    return re.sub(r"[^a-z0-9]+", "-", _domain(result.get("website") or "").lower()).strip("-")[:40] or "site"


def _write_outputs(result):
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    dom = _domain(result.get("website") or "")
    name = re.sub(r"[\r\n]", " ", str(result.get("name") or dom))
    with open(gh_out, "a", encoding="utf-8") as f:
        f.write(f"found={'true' if result.get('found') else 'false'}\n")
        if result.get("found"):
            title = f"Add source from submission: {name}"
            f.write(f"branch=source/{_slug(result)}\n")
            f.write(f"title={title[:120]}\n")
        elif result.get("needs_scraper"):
            # Starts with the domain, so the workflow can skip an issue that's already open for the site
            title = f"Needs a scraper: {dom} ({name})"
            f.write("needs_scraper=true\n")
            f.write(f"issue_prefix=Needs a scraper: {dom}\n")
            f.write(f"title={title[:120]}\n")


def website_of(payload):
    """The site to probe: the submission's own website field, else its link."""
    return (payload.get("website") or payload.get("url") or "").strip()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--payload", help="submission JSON (an event, or a venue suggestion)")
    ap.add_argument("--kind", choices=["event", "venue"], default="event")
    ap.add_argument("--out", default="probe.json")
    ap.add_argument("--apply", metavar="PROBE_JSON")
    args = ap.parse_args(argv)

    if args.apply:
        with open(args.apply, encoding="utf-8") as f:
            result = json.load(f)
        print("added" if result.get("found") and apply(result) else "nothing to add")
        return 0

    payload = json.loads(args.payload or "{}")
    if isinstance(payload, dict) and "client_payload" in payload:
        payload = payload["client_payload"]
    website = website_of(payload)
    # A venue suggestion's name is the venue; an event's venue is its venue field
    venue = (payload.get("name") if args.kind == "venue" else payload.get("venue")) or ""
    result = probe(website, venue, payload.get("category") or "") if website else \
        {"found": False, "reason": "no website on the submission"}
    result["kind"] = args.kind
    out_dir = os.path.dirname(os.path.abspath(args.out))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    if result.get("found"):
        with open(os.path.join(out_dir, "probe_pr.md"), "w", encoding="utf-8") as f:
            f.write(pr_body(result))
    elif result.get("needs_scraper"):
        with open(os.path.join(out_dir, "probe_issue.md"), "w", encoding="utf-8") as f:
            f.write(issue_body(result, payload))
    _write_outputs(result)
    print(f"found={'true' if result.get('found') else 'false'} {result.get('reason') or result.get('url')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
