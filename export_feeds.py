"""NYC Events — RSS 2.0 and iCalendar (.ics) feeds.

feed.xml   the events added last, for feed readers: one item per event and venue, dated when it was first listed
events.ics subscribable calendar of the next week's events for Apple / Google / Outlook

Every guide page and venue page also gets its own pair in its folder (write_page_feeds), so
"subscribe to NYC run clubs" or "subscribe to The Bell House" is one click.

Both are built from group_by_date()'s deduplicated events, so every entry has a real local
start time. iCal UIDs are derived from the event itself (not Python's per-process hash()),
so subscribed calendars update entries in place instead of duplicating them each refresh.
"""

import hashlib
import os
from datetime import datetime, time, timedelta, timezone
from email.utils import format_datetime
from html import escape

import feed_first_seen
from scrapers import EASTERN
from seo import SITE_NAME, _upcoming, get_site_url, page_url
from template import price_with_availability


def _event_uid(e):
    raw = f"{(e.get('name') or '').strip().lower()}|{(e.get('venue') or '').strip().lower()}|{e['_time'].isoformat()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


_FEED_SKIP = ("services", "dance class", "family")
RSS_LIMIT = 150


def feed_events(dated, days=7, limit=150):
    """The next upcoming events in start order (services, dance class and family listings left out)."""
    upcoming = [e for e in _upcoming(dated, days=days, start=datetime.now(EASTERN))
                if (e.get("category") or "") not in _FEED_SKIP]
    return upcoming[:limit]


def rss_events(dated):
    """What feed.xml picks its newest from: everything ahead, however far (a show is news when it's announced)."""
    at = feed_first_seen.cutoff()
    return [e for e in _upcoming(dated, start=at, now=at)
            if (e.get("category") or "") not in _FEED_SKIP and not e.get("film_only")]


def rss_items(events, limit, window=None):
    """[(guid, published, event)] for an RSS feed, newest first: one per event and venue (its next date), dated when it
    was first listed (feed_first_seen). window: the day a today or weekend page's days came up. An event listed weeks
    ago is news there that day, and a nightly show is a new item each time."""
    nearest = {}
    for e in sorted((e for e in events if e.get("_time")), key=lambda e: e["_time"]):
        nearest.setdefault(feed_first_seen.rss_key(e), e)
    out = []
    for key, e in nearest.items():
        seen = feed_first_seen.first_seen(key)
        if seen is None:
            continue
        if window:
            start = datetime.combine(window, time(), EASTERN).astimezone(timezone.utc)
            key, seen = f"{key}-{window:%Y%m%d}", max(seen, start)
        out.append((key, seen, e))
    # A scrape's new events share a date. By id, not start time: else the soonest fill the feed, and each one that
    # passes lets an older item back in at the bottom.
    out.sort(key=lambda row: (-row[1].timestamp(), row[0]))
    return out[:limit]


def build_rss(events, site_url=None, title=None, description=None, path="", limit=None, window=None):
    """path is the page folder the feed belongs to ("" for the whole site, "comedy/" for a guide)."""
    site_url = site_url or get_site_url()
    rows = rss_items(events, limit, window)
    # The site's feed says when the events were scraped: the site-health monitor (boston_events) reads it to tell
    # that scrapes stopped. A page's says when it last got something new.
    built = max(row[1] for row in rows) if path and rows else feed_first_seen.as_of()
    items = []
    for guid, seen, e in rows:
        t = e["_time"]
        venue = e.get("venue") or e.get("_source_venue") or "New York"
        when = ("all day" if e.get("all_day") else "time TBA") if e.get("_time_unknown") else t.strftime("%-I:%M %p")
        item_title = f"{e.get('name')} — {venue} ({t.strftime('%a %b')} {t.day}, {when})"
        desc = e.get("description") or f"{e.get('name')} at {venue}."
        price = price_with_availability(e)
        if price:
            desc = f"{desc} Price: {price}."
        items.append(f"""    <item>
      <title>{escape(item_title)}</title>
      <link>{escape(e.get('url') or page_url('', site_url))}</link>
      <guid isPermaLink="false">{guid}</guid>
      <pubDate>{format_datetime(seen)}</pubDate>
      <category>{escape(e.get('category') or 'event')}</category>
      <description>{escape(desc)}</description>
    </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{escape(f"{title} · {SITE_NAME}" if title else f"{SITE_NAME} · newly added events")}</title>
    <link>{page_url(path, site_url)}</link>
    <description>{escape(description or "Notable concerts, DJ nights, comedy, theater, run clubs, and free events just added in New York City.")}</description>
    <language>en-us</language>
    <ttl>30</ttl>
    <lastBuildDate>{format_datetime(built)}</lastBuildDate>
    <atom:link href="{page_url(path + 'feed.xml', site_url)}" rel="self" type="application/rss+xml" />
{chr(10).join(items)}
  </channel>
</rss>
"""


def _ics_text(s):
    s = " ".join(str(s or "").split())
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def _ics_fold(line):
    """RFC 5545: lines longer than 75 octets are folded with CRLF + space."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def build_ics(events, site_url=None, title=None, description=None):
    site_url = site_url or get_site_url()
    host = site_url.split("://", 1)[-1].split("/")[0]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{SITE_NAME}//Live Calendar//EN",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_text(f'{title} · {SITE_NAME}' if title else f'{SITE_NAME} events')}",
        "X-WR-TIMEZONE:America/New_York", "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        f"X-WR-CALDESC:{_ics_text(description or 'Notable upcoming concerts, comedy, nightlife, and free events in NYC.')}",
    ]
    for e in events:
        t = e["_time"]
        start = t.astimezone(timezone.utc)
        venue = e.get("venue") or e.get("_source_venue") or "New York"
        location = venue if not e.get("address") or e["address"] in venue else f"{venue}, {e['address']}"
        url = e.get("url") or page_url("", site_url)
        price = price_with_availability(e)
        desc = " · ".join(x for x in (e.get("description"), price and f"Price: {price}", url) if x)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_event_uid(e)}@{host}",
            f"DTSTAMP:{stamp}",
            *([f"DTSTART;VALUE=DATE:{t.strftime('%Y%m%d')}"] if e.get("_time_unknown") else [
                f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{(start + timedelta(hours=2)).strftime('%Y%m%dT%H%M%SZ')}",
            ]),
            f"SUMMARY:{_ics_text(e.get('name'))}",
            f"LOCATION:{_ics_text(location)}",
            f"DESCRIPTION:{_ics_text(desc)}",
            f"URL:{url}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


def write_feeds(base_dir, dated, site_url=None):
    events = feed_events(dated)
    out = []
    for name, content in (("feed.xml", build_rss(rss_events(dated), site_url, limit=RSS_LIMIT)), ("events.ics", build_ics(events, site_url))):
        path = os.path.join(base_dir, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        out.append(path)
    return out


PAGE_FEED_DAYS = 60
PAGE_FEED_LIMIT = 200


def write_page_feeds(page_dir, events, path, title, description=None, site_url=None, rss=None, rss_description=None, window=None):
    """feed.xml + events.ics for one guide or venue page, from the events that page lists. Covers the
    next PAGE_FEED_DAYS days, so a subscribed calendar doesn't fill up with a nightly showtime a
    season ahead. The RSS feed picks its newest from `rss` instead, when given: the events with none left out for being
    far ahead (one that came into range weeks after it was listed would show up already old). window: see rss_items."""
    end = datetime.now(EASTERN) + timedelta(days=PAGE_FEED_DAYS)
    evs = sorted((e for e in events if e.get("_time") and e["_time"] <= end), key=lambda e: e["_time"])[:PAGE_FEED_LIMIT]
    os.makedirs(page_dir, exist_ok=True)
    out = []
    for name, content in (("feed.xml", build_rss(events if rss is None else rss, site_url, title, rss_description or description, path, PAGE_FEED_LIMIT, window)),
                          ("events.ics", build_ics(evs, site_url, title, description))):
        fp = os.path.join(page_dir, name)
        with open(fp, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        out.append(fp)
    return out
