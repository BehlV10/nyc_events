#!/usr/bin/env python3
"""Copy the picks from a Reddit roundup post into highlights.json, so the site shows the same picks.

    python3 scripts/sync_post_highlights.py ~/Documents/event_roundups/nyc_weekend_2026-12-04.md [--events FILE] [--dry-run]

Reads the roundup formats:
  * day headings ("## 📅 FRIDAY, DEC 4" or the older "## Friday, Dec 4");
  * an "ALL WEEKEND" / "ALL WEEK" section, whose picks run every day of the edition;
  * a daily post with no day heading at all (the day comes from the file name, nyc_daily_2026-12-04.md).
The edition's days come from the file name (<city>_<daily|weekend|weekday>_<YYYY-MM-DD>.md). The
"SOLD OUT" section is skipped. Descriptions may be inline (` — `) or on an indented next line.
generate_roundup.py runs this after it writes each NYC post, so the site's highlights match the post.
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from scrapers import EASTERN  # noqa: E402
from template import _get_event_highlight, group_by_date  # noqa: E402

HIGHLIGHTS_FILE = os.path.join(BASE_DIR, "highlights.json")
EVENTS_FILE = os.path.join(BASE_DIR, "events.json")
MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
DAY_RE = re.compile(r"^##\s+\S*\s*(?:MON|TUE|WED|THU|FRI|SAT|SUN)[A-Z]*,?\s+([A-Z]{3})[A-Z]*\.?\s+(\d{1,2})\b")
ALL_DAYS_RE = re.compile(r"^##\s.*\bALL\s+(?:WEEKEND|WEEK)\b")
FILE_RE = re.compile(r"(daily|weekend|weekday)_(\d{4})-(\d{2})-(\d{2})")
EDITION_DAYS = {"daily": 1, "weekend": 3, "weekday": 4}
PICK_RE = re.compile(r"^\*\s+(?:\*\([^)]+\)\*\s+)?\*\*\[(.+?)\]\((\S+?)\)\*\*\s+@\s+(.+?)\s+·")


def _fold(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _url_key(u):
    u = (u or "").strip().lower().split("#")[0]
    u = re.sub(r"^https?://(www\.)?", "", u)
    return u.split("?")[0].rstrip("/")


def edition_days(path):
    """The days a roundup covers, from its file name: nyc_weekend_2026-12-04.md -> Fri, Sat, Sun."""
    m = FILE_RE.search(os.path.basename(path or ""))
    if not m:
        return ()
    start = date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
    return tuple(start + timedelta(days=i) for i in range(EDITION_DAYS[m.group(1)]))


def parse_post(text, year, default_days=()):
    """Picks as (days, title, url, venue, note); days is a tuple: one day, or every day of an
    ALL WEEKEND section (or of a post with no day headings)."""
    picks, last = [], None
    day = tuple(default_days) if default_days else None
    for line in text.splitlines():
        up = line.upper()
        if up.startswith("## "):
            m = DAY_RE.match(up)
            if m:
                d = date(year, MONTHS[m.group(1)], int(m.group(2)))
                if default_days and d < default_days[0] and d.month == 1:
                    d = d.replace(year=year + 1)   # a weekend post that runs into January
                day = (d,)
                last = None
                continue
            if "SOLD OUT" in up:
                day, last = None, None
                continue
            if ALL_DAYS_RE.match(up):
                day, last = (tuple(default_days) or None), None
                continue
            if not default_days or day is None:
                continue   # a section heading that isn't a day ("## 🗽 Manhattan" in a daily post)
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
    """The listings the site shows, by day: de-duplicated by template.group_by_date, so a pick's
    match text is taken from the listing that's on the page, not from a duplicate the site drops."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    by_day = {}
    for _label, evs in group_by_date(data.get("venues", []))[0]:
        for e in evs:
            t = e.get("_time")
            if t:
                by_day.setdefault(t.astimezone(EASTERN).date() if t.tzinfo else t.date(), []).append(e)
    return by_day


def find_listing_on(by_day, days, title, url, venue=""):
    """The first of `days` with a listing for the pick: (day, event) or (None, None)."""
    for d in days:
        ev = find_listing(by_day.get(d, []), title, url, venue)
        if ev:
            return d, ev
    return None, None


def find_listing(day_events, title, url, venue=""):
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
    if not hits and venue:
        # The site may list the show under another title: "Daily Bread – Vanishing Point Tour" for
        # "Daily Bread w/ ProbCause & Noetika", "Illuminate the Farm" for "Winter Lantern Festival:
        # Illuminate the Farm". Either part of the title then counts, but only at the same venue.
        vk = _fold(_venue_needle(venue))
        parts = re.split(r"\s*(?:[:|–—]|\s-\s|\bw/|\bwith\b|\bfeat\.?|\bft\.?)\s*", title or "", flags=re.I)
        parts = [_fold(p) for p in parts if len(_fold(p)) >= 6]
        hits = [e for e in day_events if vk and vk in _fold(f"{e.get('venue') or ''} {e.get('_source_venue') or ''}")
                and any(p in _fold(e.get("name")) for p in parts)]
    return min(hits, key=lambda e: len(e.get("name") or "")) if hits else None


def _match_needle(name):
    """The act part of a listing's name: "Daily Bread with ProbCause, Noetika" -> "daily bread"."""
    full = (name or "").strip().lower()
    s = re.sub(r"\s*[:|\-–—]\s+.*$", "", full)
    s = re.sub(r"\s+(?:with|w/|feat\.?|ft\.?)\s+.*$", "", s)
    return (s if len(s) >= 4 else full)[:50].strip()


def _venue_needle(venue):
    """A venue without its "(Brooklyn, NY)" / ", New York" suffix, as sources spell it differently."""
    v = re.sub(r"\s*\(.*$", "", (venue or "").strip().lower())
    v = re.sub(r",\s*(?:new york|ny|brooklyn|queens|bronx|staten island)\b.*$", "", v)
    return v.strip()[:30]


def sync(md_path, year=None, dry_run=False, events_path=EVENTS_FILE, highlights_path=None):
    """Add the post's picks to highlights.json. Returns (added, upgraded, skipped, missing)."""
    highlights_path = highlights_path or HIGHLIGHTS_FILE
    days = edition_days(md_path)
    year = year or (days[0].year if days else datetime.now(EASTERN).year)
    with open(md_path, encoding="utf-8") as f:
        picks = parse_post(f.read(), year, days)
    with open(highlights_path, encoding="utf-8") as f:
        highlights = json.load(f)
    by_day = load_events_by_day(events_path)

    existing_ids = {h.get("id") for h in highlights if isinstance(h, dict)}
    added, upgraded, skipped, missing = 0, 0, 0, []
    for pick_days, title, url, venue, note in picks:
        day, ev = find_listing_on(by_day, pick_days, title, url, venue)
        if not ev:
            missing.append((pick_days[0], title, venue))
            continue
        cur = _get_event_highlight(ev, highlights)
        if cur:
            last_day = pick_days[-1].isoformat()
            if len(pick_days) > 1 and cur.get("expires") and cur["expires"] < last_day:
                cur["expires"] = last_day   # a one-day pick that the weekend post runs all weekend
                upgraded += 1
                continue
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
                "venue_contains": _venue_needle(ev.get("venue") or ev.get("_source_venue") or venue),
            },
            "badge": "✨ Editor's Pick",
            "spotlight": True,
            # An ALL WEEKEND pick runs from the first day it is listed to the edition's last day.
            "start_date": day.isoformat(),
            "expires": (pick_days[-1] if len(pick_days) > 1 else day).isoformat(),
            "note": note,
        }
        highlights.append(entry)
        added += 1
        print(f"add   {day}  {entry['match']['name_contains']}")

    if not dry_run and (added or upgraded):
        with open(highlights_path, "w", encoding="utf-8") as f:
            json.dump(highlights, f, indent=2, ensure_ascii=False)
            f.write("\n")
    print(f"{added} added, {upgraded} updated, {skipped} already highlighted, {len(missing)} not found in events.json")
    for day, title, venue in missing:
        print(f"  not found: {day}  {title} @ {venue}")
    return added, upgraded, skipped, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("post")
    ap.add_argument("--year", type=int, default=None, help="default: from the file name, else this year")
    ap.add_argument("--events", default=EVENTS_FILE, help="events.json to match against (default: the repo's)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    sync(args.post, args.year, dry_run=args.dry_run, events_path=args.events)


if __name__ == "__main__":
    main()
