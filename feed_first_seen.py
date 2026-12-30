"""When each event was first listed, for the RSS feeds (export_feeds.build_rss).

An RSS reader wants the newest item first, dated when it was published, and never the same item twice. So an item is
an event at a venue (rss_key: every date of a weekly trivia night is one item), and its date is the scrape that first
listed it. Those dates live in feed_first_seen.json on the `data` branch, next to events.json:

    {"<rss_key>": ["2026-12-29T18:59:12+00:00", "2027-02-10"]}     first listed, last date it had

Only a run that scraped adds to the file (server.py export html with RECORD_FIRST_SEEN=1, see scrape.yml). A rebuild
from the saved events.json reads it, so the feeds come out the same. An event missing from one scrape keeps its date:
entries go KEEP_DAYS after the event's last known date, not when a source fails to load.
"""
import hashlib
import json
import os
import re
from datetime import datetime, time, timedelta, timezone

from scrapers import EASTERN

FILE = "feed_first_seen.json"
KEEP_DAYS = 60

# This build's: the dates (None: no file, so every event counts as listed at the last scrape) and the scrape's time
_state = {"seen": None, "as_of": None}


def rss_key(e):
    """The event's id in the RSS feeds: its name and venue, not its start time. (The calendars' UIDs keep the time:
    export_feeds._event_uid.)"""
    text = [re.sub(r"[\W_]+", " ", str(s or "").lower()).strip() for s in (e.get("name"), e.get("venue") or e.get("_source_venue"))]
    return hashlib.sha1("|".join(text).encode("utf-8")).hexdigest()[:20]


def _parse(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def load(path):
    """The saved dates, or None when there's no readable file."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {k: v for k, v in data.items() if isinstance(v, list) and len(v) == 2 and _parse(v[0])} or None


def begin(generated_at=None, path=None):
    """Before anything is written: this build's dates, and when its events were scraped (events.json's generated_at)."""
    _state["as_of"] = _parse(generated_at) if generated_at else None
    _state["seen"] = load(path) if path else None


def as_of():
    """When the events were scraped; now, if that isn't known. Never in the future."""
    now = datetime.now(timezone.utc)
    return min(_state["as_of"] or now, now).astimezone(timezone.utc).replace(microsecond=0)


def cutoff():
    """What the RSS feeds list is still ahead (or on) at this time: the scrape's, so a rebuild later that day lists
    the same events. From midnight on it's the new day, as on the site."""
    midnight = datetime.combine(datetime.now(EASTERN).date(), time(), EASTERN)
    return max(as_of().astimezone(EASTERN), midnight)


def first_seen(key):
    """When the event was first listed. None: it came after the last scrape (a source added by a push), so it waits
    for the next one, which dates it."""
    if _state["seen"] is None:
        return as_of()
    row = _state["seen"].get(key)
    return min(_parse(row[0]).astimezone(timezone.utc), as_of()) if row else None


def record(events, path):
    """After a scrape: date the events that are new, forget the ones long over, and save the file."""
    seen, stamp = dict(_state["seen"] or {}), as_of().isoformat()
    for e in events:
        if not isinstance(e.get("_time"), datetime):
            continue
        key, day = rss_key(e), e["_time"].date().isoformat()
        old = seen.get(key)
        seen[key] = [old[0], max(old[1], day)] if old else [stamp, day]
    oldest = (as_of().date() - timedelta(days=KEEP_DAYS)).isoformat()
    seen = {k: v for k, v in sorted(seen.items()) if v[1] >= oldest}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f, separators=(",", ":"))
    os.replace(tmp, path)
    _state["seen"] = seen
    return seen
