#!/usr/bin/env python3
"""Copy the picks from a Reddit roundup post into highlights.json, so the site shows the same picks.

    python3 scripts/sync_post_highlights.py reddit/weekend_post_nov27-29.md [--year 2026] [--dry-run]

Supports both indented description lines and inline ` — ` descriptions.
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from scrapers import EASTERN  # noqa: E402
from template import _get_event_highlight  # noqa: E402

HIGHLIGHTS_FILE = os.path.join(BASE_DIR, "highlights.json")
EVENTS_FILE = os.path.join(BASE_DIR, "events.json")
MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
DAY_RE = re.compile(r"^##\s+\S*\s*[A-Z]+,?\s+([A-Z]{3})[A-Z]*\.?\s+(\d{1,2})\b")
PICK_RE = re.compile(r"^\*\s+(?:\*\([^)]+\)\*\s+)?\*\*\[(.+?)\]\((\S+?)\)\*\*\s+@\s+(.+?)\s+·")


def _fold(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _url_key(u):
    u = (u or "").strip().lower().split("#")[0]
    u = re.sub(r"^https?://(www\.)?", "", u)
    return u.split("?")[0].rstrip("/")


def parse_post(text, year):
    picks, day, last = [], None, None
    for line in text.splitlines():
        m = DAY_RE.match(line.upper())
        if m:
            day = date(year, MONTHS[m.group(1)], int(m.group(2)))
            continue
        m = PICK_RE.match(line)
        if m and day:
            title = re.sub(r"^[☆★✨*\s]+", "", m.group(1)).strip()
            inline_note = ""
            last_dot = line.rfind(" · ")
            if last_dot != -1:
                dash = line.find(" — ", last_dot + 3)
                if dash != -1:
                    inline_note = line[dash + 3:].strip()
            last = [day, title, m.group(2), m.group(3).strip(), inline_note]
            picks.append(last)
            continue
        if last and line.startswith((" ", "\t")) and line.strip() and not last[4]:
            last[4] = line.strip()
        elif not line.strip() or line.startswith("#"):
            last = None
    return [tuple(p) for p in picks]


def _event_day(e):
    try:
        dt = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt.astimezone(EASTERN) if dt.tzinfo else dt).date()


def load_events_by_day(path=EVENTS_FILE):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    by_day = {}
    for v in data.get("venues", []):
        for e in v.get("events", []):
            d = _event_day(e)
            if d:
                by_day.setdefault(d, []).append(dict(e, _source_venue=v.get("venue")))
    return by_day


def find_listing(day_events, title, url):
    uk = _url_key(url)
    ft = _fold(title)
    words = set(ft.split()) - {"the", "a", "an", "of", "and", "at", "with", "w"}

    def overlap(e):
        return len(words & set(_fold(e.get("name")).split())) / max(len(words), 1)

    url_hits = [e for e in day_events if uk and _url_key(e.get("url")) == uk and overlap(e) >= 0.5]
    if url_hits:
        return max(url_hits, key=overlap)
    hits = [e for e in day_events if ft and ft in _fold(e.get("name"))]
    if not hits:
        hits = [e for e in day_events if words and words <= set(_fold(e.get("name")).split())]
    return min(hits, key=lambda e: len(e.get("name") or "")) if hits else None


def _match_needle(name):
    s = (name or "").strip().lower()
    s = re.sub(r"\s*[:|\-–—]\s+.*$", "", s)
    return (s if len(s) >= 4 else (name or "").strip().lower())[:50].strip()


def sync(md_path, year, dry_run=False):
    with open(md_path, encoding="utf-8") as f:
        picks = parse_post(f.read(), year)
    with open(HIGHLIGHTS_FILE, encoding="utf-8") as f:
        highlights = json.load(f)
    by_day = load_events_by_day()

    existing_ids = {h.get("id") for h in highlights if isinstance(h, dict)}
    added, upgraded, skipped, missing = 0, 0, 0, []
    for day, title, url, venue, note in picks:
        ev = find_listing(by_day.get(day, []), title, url)
        if not ev:
            missing.append((day, title, venue))
            continue
        cur = _get_event_highlight(ev, highlights)
        if cur:
            if cur.get("auto") and note:
                cur["auto"] = False
                cur["note"] = note
                cur["badge"] = cur.get("badge") or "✨ Editor's Pick"
                upgraded += 1
            else:
                skipped += 1
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", _fold(title))[:24].strip("-")
        hid = f"{day.strftime('%b%d').lower()}-{slug}"
        n = 2
        while hid in existing_ids:
            hid = f"{day.strftime('%b%d').lower()}-{slug}-{n}"
            n += 1
        existing_ids.add(hid)
        entry = {
            "id": hid,
            "match": {
                "name_contains": _match_needle(ev.get("name") or title),
                "venue_contains": (ev.get("venue") or ev.get("_source_venue") or venue).strip().lower()[:30],
            },
            "badge": "✨ Editor's Pick",
            "spotlight": True,
            "start_date": day.isoformat(),
            "expires": day.isoformat(),
            "note": note,
        }
        highlights.append(entry)
        added += 1
        print(f"add   {day}  {entry['match']['name_contains']}")

    if not dry_run and (added or upgraded):
        with open(HIGHLIGHTS_FILE, "w", encoding="utf-8") as f:
            json.dump(highlights, f, indent=2, ensure_ascii=False)
            f.write("\n")
    print(f"{added} added, {upgraded} upgraded from auto, {skipped} already highlighted, {len(missing)} not found in events.json")
    for day, title, venue in missing[:15]:
        print(f"  not found: {day}  {title} @ {venue}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("post")
    ap.add_argument("--year", type=int, default=datetime.now(EASTERN).year)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    sync(args.post, args.year, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
