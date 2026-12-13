#!/usr/bin/env python3
"""Dry run: pull recent Instagram posts for a few venue handles via Apify, extract events with Claude
vision, and report how many are new versus already on nycfunevents.com.

Nothing is written into the site's data. Output goes to --out (default: ./.instagram_dryrun/).

Keys (env, or ~/Documents/event_roundups/.env):
  APIFY_TOKEN        Apify API token (Settings -> API & Integrations)
  ANTHROPIC_API_KEY  for the extraction step

Usage:
  python3 scripts/instagram_dry_run.py nowadays.nyc elsewherebrooklyn ...
  python3 scripts/instagram_dry_run.py --from-raw .instagram_dryrun/raw_posts.json   # re-extract, no Apify spend
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

APIFY_ACTOR = "apify~instagram-post-scraper"
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-5-5")
ENV_FILE = Path.home() / "Documents" / "event_roundups" / ".env"
LIVE_EVENTS = "https://nycfunevents.com/events.json"


def load_env():
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$", line)
        if m and not line.lstrip().startswith("#"):
            os.environ.setdefault(m.group(1), m.group(2).strip().strip('"').strip("'"))


def fetch_posts(handles, per_handle, days):
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        sys.exit(f"APIFY_TOKEN not set (env or {ENV_FILE})")
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    body = {"username": handles, "resultsLimit": per_handle, "onlyPostsNewerThan": since}
    r = requests.post(
        f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items",
        params={"token": token}, json=body, timeout=600)
    r.raise_for_status()
    return r.json()


def fetch_image(url):
    try:
        resp = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
    except requests.RequestException:
        return None
    mt = resp.headers.get("content-type", "image/jpeg").split(";")[0]
    if mt not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        mt = "image/jpeg"
    return mt, resp.content


PROMPT = """Below are recent Instagram posts from the NYC account @{handle}. Today is {today}.
For each post you get its index, post date, caption, and its flyer/photo image(s).

Pick out posts announcing specific upcoming public events with a date we can pin down. Resolve relative
dates ("this Friday", "tmrw") against that post's date. Ignore past recaps, merch, menus, generic
"open daily" posts, giveaways, and anything without a determinable date. One post can hold several events.

Reply with JSON only: {{"events": [{{"post": <index>, "title": str, "date": "YYYY-MM-DD",
"start_time": "HH:MM" or null, "venue": str or null, "address": str or null, "price": str or null,
"ticket_url": str or null, "confidence": "high"|"medium"|"low"}}]}}. Use {{"events": []}} if none.

{posts}"""


def post_images(post, limit=2):
    urls = [post.get("displayUrl")] + [u for u in (post.get("images") or []) if u != post.get("displayUrl")]
    return [img for img in (fetch_image(u) for u in urls[:limit] if u) if img]


def parse_events(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)).get("events", []) if m else []
    except json.JSONDecodeError:
        return []


def extract(handle, posts):
    """All of one handle's posts in one Claude call. Returns events tagged with their post index."""
    today = dt.date.today().isoformat()
    imgs = [post_images(p) for p in posts]
    if os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic
        content = []
        for i, (p, ims) in enumerate(zip(posts, imgs)):
            content.append({"type": "text", "text": f"--- post {i} ({(p.get('timestamp') or '')[:10]}) ---\n"
                                                    f"{(p.get('caption') or '')[:3000]}"})
            content += [{"type": "image", "source": {"type": "base64", "media_type": mt,
                                                     "data": base64.b64encode(b).decode()}} for mt, b in ims]
        content.append({"type": "text", "text": PROMPT.format(handle=handle, today=today, posts="(posts above)")})
        msg = anthropic.Anthropic().messages.create(model=MODEL, max_tokens=4000,
                                                    messages=[{"role": "user", "content": content}])
        return parse_events("".join(b.text for b in msg.content if b.type == "text"))

    # No API key: Claude Code CLI on the Claude subscription, reading the images from a temp folder.
    exe = shutil.which("claude") or next((x for x in (str(Path.home() / ".local/bin/claude"),) if Path(x).exists()), None)
    if not exe:
        sys.exit("No ANTHROPIC_API_KEY and no `claude` CLI found")
    with tempfile.TemporaryDirectory() as cwd:
        blocks = []
        for i, (p, ims) in enumerate(zip(posts, imgs)):
            files = []
            for j, (mt, b) in enumerate(ims):
                f = Path(cwd) / f"post{i}_{j}.{mt.split('/')[1]}"
                f.write_bytes(b)
                files.append(str(f))
            blocks.append(f"--- post {i} ({(p.get('timestamp') or '')[:10]}) ---\nImages (read each one): "
                          f"{', '.join(files) or 'none'}\nCaption:\n{(p.get('caption') or '')[:3000]}")
        env = {k: v for k, v in os.environ.items() if not (k == "ANTHROPIC_API_KEY" and not v)}
        r = subprocess.run(
            [exe, "-p", "--output-format", "json", "--tools", "Read", "--allowedTools", "Read",
             "--strict-mcp-config", "--no-session-persistence", "--model", MODEL, "--effort", "medium"],
            input=PROMPT.format(handle=handle, today=today, posts="\n\n".join(blocks)),
            capture_output=True, text=True, cwd=cwd, env=env, timeout=1200)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        print(f"  @{handle}: Claude Code failed (exit {r.returncode}): {(r.stderr or r.stdout)[:300]}")
        return []
    return parse_events(out.get("result"))


def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower())


def live_index():
    data = requests.get(LIVE_EVENTS, timeout=60).json()
    idx = {}
    for v in data.get("venues", []):
        for e in v.get("events", []):
            day = (e.get("date") or "")[:10]
            idx.setdefault(day, []).append((norm(e.get("name")), norm(e.get("venue") or v.get("venue"))))
    return idx


GENERIC = set("""with night holiday party presents edition live special christmas winter annual
free tickets show music event events social mixer club brooklyn queens manhattan from featuring feat
tonight weekend friday saturday sunday monday tuesday wednesday thursday celebration""".split())


def words(s):
    return {w for w in norm(s).split() if len(w) > 3 and w not in GENERIC}


def already_listed(ev, idx):
    """Same day (+/-1 for UTC offsets) and either most of the distinctive title words match,
    or the venue matches plus at least one distinctive title word."""
    try:
        d = dt.date.fromisoformat(str(ev["date"]))
    except (KeyError, ValueError):
        return False
    tw = words(ev.get("title"))
    venue = norm(ev.get("venue"))
    for day in (d - dt.timedelta(days=1), d, d + dt.timedelta(days=1)):
        for name, ven in idx.get(day.isoformat(), []):
            nw = words(name)
            overlap = tw & nw
            if tw and nw and len(overlap) >= max(2, 0.5 * min(len(tw), len(nw))):
                return True
            if venue and ven and overlap and (venue in ven or ven in venue):
                return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("handles", nargs="*")
    ap.add_argument("--per-handle", type=int, default=12)
    ap.add_argument("--days", type=int, default=14, help="only posts newer than this")
    ap.add_argument("--from-raw", help="reuse a saved raw_posts.json instead of calling Apify")
    ap.add_argument("--out", default=".instagram_dryrun")
    args = ap.parse_args()
    load_env()
    out = Path(args.out)
    out.mkdir(exist_ok=True)

    if args.from_raw:
        posts = json.loads(Path(args.from_raw).read_text())
    else:
        if not args.handles:
            ap.error("give handles or --from-raw")
        posts = fetch_posts([h.lstrip("@") for h in args.handles], args.per_handle, args.days)
        (out / "raw_posts.json").write_text(json.dumps(posts, indent=1))
    for p in posts:
        if p.get("error"):
            print(f"  skipped {p.get('username') or p.get('url') or '?'}: {p.get('errorDescription') or p['error']}")
    posts = [p for p in posts if not p.get("error")]
    print(f"{len(posts)} posts fetched")

    idx = live_index()
    today = dt.date.today().isoformat()
    cutoff = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()
    by_handle = {}
    for p in posts:
        if (p.get("timestamp") or "")[:10] < cutoff:   # pinned old posts come back regardless of the filter
            continue
        # Collab posts list the co-poster as owner; group by the handle we asked for.
        handle = (p.get("inputUrl") or "").rstrip("/").rsplit("/", 1)[-1] or p.get("ownerUsername") or "?"
        by_handle.setdefault(handle, []).append(p)
    seen = set()
    rows, per_handle = [], {}
    for handle, hposts in by_handle.items():
        print(f"  @{handle}: {len(hposts)} posts")
        stats = per_handle[handle] = {"posts": len(hposts), "events": 0, "upcoming": 0, "new": 0}
        for ev in extract(handle, hposts):
            i = ev.get("post")
            post_url = hposts[i].get("url") if isinstance(i, int) and 0 <= i < len(hposts) else None
            key = (handle, ev.get("date"), ev.get("start_time"))
            if key in seen:   # the same show announced in several posts
                continue
            seen.add(key)
            upcoming = str(ev.get("date", "")) >= today
            new = upcoming and not already_listed(ev, idx)
            stats["events"] += 1
            stats["upcoming"] += upcoming
            stats["new"] += new
            rows.append({**ev, "handle": handle, "post": post_url, "upcoming": upcoming, "new": new})

    (out / "extracted.json").write_text(json.dumps(rows, indent=1))
    lines = ["| handle | posts | events | upcoming | new to site |", "|---|---|---|---|---|"]
    for h, s in sorted(per_handle.items()):
        lines.append(f"| @{h} | {s['posts']} | {s['events']} | {s['upcoming']} | {s['new']} |")
    lines += ["", "## New upcoming events", ""]
    for r in sorted((r for r in rows if r["new"]), key=lambda r: (r["date"], r.get("start_time") or "")):
        lines.append(f"- {r['date']} {r.get('start_time') or ''} **{r['title']}** @ {r.get('venue') or r['handle']}"
                     f" ({r.get('price') or 'price ?'}, {r.get('confidence')}) [post]({r['post']})")
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote {out}/report.md, extracted.json")


if __name__ == "__main__":
    main()
