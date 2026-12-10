"""Bay Area university calendars: Localist (Stanford, San Jose State, UCSF) and LiveWhale
(UC Berkeley) public JSON APIs.

Campus calendars mix public programs (concerts, films, talks, tours, games) with internal ones
(grand rounds, deadlines, staff trainings, gym classes). Only in-person events tagged for the
public, or untagged and of a public kind, are kept; ongoing exhibitions are left out because they
would fill every day of the calendar.
"""
import html
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from scrapers import HORIZON_DAYS, UA_CHROME, _SESSION, guess_category

PACIFIC = ZoneInfo("America/Los_Angeles")

# Localist event types that are never for the public (names differ per school)
_LOCALIST_SKIP_TYPES = {
    "academic dates", "meeting", "phd defense", "support space", "town halls", "professional development",
    "research & academia", "conferences, training, workshops", "info sessions, fairs and events",
    "exhibition", "exhibitions", "awards & celebrations", "advocacy & fundraising", "religious/spiritual",
}
_CANCELLED_RE = re.compile(r"(?i)^\W*(?:cancell?ed|postponed)\b")
# "San Jose, Calif." / "Stanford, CA": a city, not a venue
_CITY_ONLY_RE = re.compile(r"^[A-Za-z .]+,\s*(?:Calif\.?|CA|California)$")
_PUBLIC_AUDIENCE = {"everyone", "general public", "local community", "public", "community members",
                    "open to the public", "alumni", "families", "visitors"}
# Titles that are internal even when tagged for everyone
_INTERNAL_TITLE_RE = re.compile(
    r"(?i)\b(?:grand rounds|office hours|deadline|orientation|advising|career clinic|dissertation|defen[sc]e|"
    r"faculty meeting|staff meeting|senate|commencement rehearsal|registration (?:opens|closes)|"
    r"study (?:hall|break)|finals?\b|exam|holiday closure|campus closed|no classes|training session|"
    r"blood drive|flu (?:shot|clinic)|seminar series|colloquium|journal club|lab meeting|"
    r"info(?:rmation)? session|open house for (?:admitted|prospective)|webinar|wellness check)\b")
_CATEGORY_BY_TYPE = (
    (re.compile(r"(?i)perform|concert|music|theat|dance"), "music"),
    (re.compile(r"(?i)film|screen|cinema"), "film"),
    (re.compile(r"(?i)lecture|talk|presentation|reading|panel"), "talks"),
    (re.compile(r"(?i)athlet|sport"), "sports"),
    (re.compile(r"(?i)tour|visitor"), "art"),
    (re.compile(r"(?i)workshop|class"), "community"),
    (re.compile(r"(?i)social|reception|fun|recreation|festival"), "community"),
)


def _category(types, title, venue):
    for t in types:
        for rx, cat in _CATEGORY_BY_TYPE:
            if rx.search(t):
                if cat == "music" and re.search(r"(?i)\b(?:play|theat(?:er|re)|drama|musical)\b", title):
                    return "theater"
                if cat == "music" and re.search(r"(?i)\bdance\b", title + " " + t):
                    return "dance"
                return cat
    return guess_category(title, "community", venue=venue)


def _clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(s or ""))).split())


def scrape_localist(url, ua, school="", default_venue="", city="", max_pages=4):
    """A Localist calendar's public API (https://<host>/api/2/events): each in-person, public
    occurrence in the next HORIZON_DAYS days."""
    base = url.split("/api/")[0].rstrip("/")
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events, seen = [], set()
    for page in range(1, max_pages + 1):
        try:
            r = _SESSION.get(f"{base}/api/2/events", params={"days": HORIZON_DAYS, "pp": 100, "page": page},
                             headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=20)
            r.raise_for_status()
            data = r.json()
        except Exception:
            if page == 1:
                raise
            break
        for wrap in data.get("events") or []:
            ev = wrap.get("event") or {}
            title = _clean(ev.get("title"))
            if not title or ev.get("private") or ev.get("status") == "canceled" or _CANCELLED_RE.search(title):
                continue
            if (ev.get("experience") or "inperson") == "virtual":
                continue
            filters = ev.get("filters") or {}
            types = [t.get("name", "") for t in filters.get("event_types") or []]
            if any(t.lower() in _LOCALIST_SKIP_TYPES for t in types):
                continue
            audience = [a.get("name", "").lower() for key in ("event_audience", "event_target_audience")
                        for a in filters.get(key) or []]
            if audience and not (set(audience) & _PUBLIC_AUDIENCE):
                continue
            if _INTERNAL_TITLE_RE.search(title):
                continue
            venue = _clean(ev.get("location_name")) or default_venue
            if _CITY_ONLY_RE.match(venue) or re.search(r"(?i)provided upon registration|^in person at", venue):
                venue = default_venue
            if school and school.lower() not in venue.lower():
                venue = f"{venue} ({school})" if venue else school
            address = _clean(ev.get("address"))
            if city and address and city.lower() not in address.lower():
                address = f"{address}, {city}"
            geo = ev.get("geo") or {}
            cost = _clean(ev.get("ticket_cost"))
            price = "Free" if ev.get("free") else (cost[:60] if cost and not cost.startswith("http") else None)
            link = ev.get("localist_url") or ev.get("url") or base
            cat = _category(types, title, venue)
            instances = ev.get("event_instances") or []
            if len(instances) > 8:
                continue  # a daily exhibition or drop-in hours, not an event
            for inst_wrap in instances:
                inst = inst_wrap.get("event_instance") or {}
                start = inst.get("start")
                if not start:
                    continue
                try:
                    dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=PACIFIC)
                if dt < now - timedelta(hours=2) or dt > horizon:
                    continue
                key = (title.lower(), dt.isoformat())
                if key in seen:
                    continue
                seen.add(key)
                e = {"name": title[:140], "date": dt.astimezone(timezone.utc).isoformat(), "url": link,
                     "venue": venue[:120], "price": price, "category": cat}
                if inst.get("all_day"):
                    e["time_unknown"] = True
                if inst.get("end"):
                    try:
                        end = datetime.fromisoformat(inst["end"].replace("Z", "+00:00"))
                        if end > dt:
                            e["end"] = end.astimezone(timezone.utc).isoformat()
                    except ValueError:
                        pass
                if address:
                    e["address"] = address
                try:
                    if geo.get("latitude") and geo.get("longitude"):
                        e["lat"], e["lng"] = float(geo["latitude"]), float(geo["longitude"])
                except (TypeError, ValueError):
                    pass
                if ev.get("photo_url") and "default" not in ev["photo_url"]:
                    e["image"] = ev["photo_url"]
                desc = _clean(ev.get("description_text"))
                if desc:
                    e["description"] = desc[:500]
                events.append(e)
        page_info = data.get("page") or {}
        if not page_info.get("next_page"):
            break
    return events


# LiveWhale (UC Berkeley): groups whose events are for members only
_LIVEWHALE_SKIP_GROUPS = re.compile(r"(?i)recreational sports|cal parents|career|extension|admissions|"
                                    r"human resources|graduate division|registrar|it client|financial aid")
_LIVEWHALE_PUBLIC_TYPES = re.compile(r"(?i)performing arts|lectures?|films?|sports|readings?|tours?|"
                                     r"festivals?|workshops?|conferences?|exhibits?|other")


def scrape_livewhale(url, ua, school="", default_venue="", city="", address=None, lat=None, lng=None):
    """A LiveWhale calendar's JSON feed (https://<host>/live/json/events/...), read a few days at a
    time (the feed returns at most 100 rows and ignores page numbers)."""
    host = url.split("/live/")[0].rstrip("/")
    fields = "location,event_types,cost,group_title,thumbnail,is_online"
    today = datetime.now(PACIFIC).date()
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for i in range(0, HORIZON_DAYS + 1, 3):
        day = (today + timedelta(days=i)).isoformat()
        last = (today + timedelta(days=i + 2)).isoformat()
        try:
            r = _SESSION.get(f"{host}/live/json/events/start_date/{day}/end_date/{last}/max/100/response_fields/{fields}",
                             headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=20)
            r.raise_for_status()
            rows = (r.json() or {}).get("data") or []
        except Exception:
            if i == 0:
                raise
            continue
        for ev in rows:
            title = _clean(ev.get("title"))
            if (not title or ev.get("is_canceled") or ev.get("is_online") or ev.get("is_all_day")
                    or _CANCELLED_RE.search(title)):
                continue
            types = [html.unescape(t) for t in ev.get("event_types") or []]
            group = html.unescape(ev.get("group_title") or "")
            if (not types or not any(_LIVEWHALE_PUBLIC_TYPES.search(t) for t in types)
                    or any(re.search(r"(?i)academic|exclude from main", t) for t in types)):
                continue
            if any(re.search(r"(?i)^exhibits?$", t) for t in types) and len(types) == 1:
                continue  # ongoing gallery shows
            if (_LIVEWHALE_SKIP_GROUPS.search(group) or _INTERNAL_TITLE_RE.search(title)
                    or re.search(r"(?i)seminar", title + " " + (ev.get("url") or ""))):
                continue
            title = re.sub(r"^(?:Performance|Lecture|Film|Reading|Tour|Workshop|Talk)\s*\|\s*", "", title)
            try:
                dt = datetime.fromisoformat(ev["date_iso"])
            except (KeyError, ValueError):
                continue
            if dt < now - timedelta(hours=2):
                continue
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            loc = _clean(ev.get("location"))
            venue = loc or default_venue
            if school and school.lower() not in venue.lower():
                venue = f"{venue} ({school})" if venue else school
            cost = _clean(ev.get("cost"))
            e = {"name": title[:140], "date": dt.astimezone(timezone.utc).isoformat(),
                 "url": ev.get("url") or host, "venue": venue[:120],
                 "price": "Free" if re.search(r"(?i)^free\b", cost) else (cost[:60] or None),
                 "category": _category(types, title, venue)}
            if address:
                e["address"] = address
            if lat is not None and lng is not None:
                e["lat"], e["lng"] = lat, lng
            if ev.get("date2_iso"):
                try:
                    end = datetime.fromisoformat(ev["date2_iso"])
                    if end > dt:
                        e["end"] = end.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
            thumb = ev.get("thumbnail") or ""
            m = re.search(r'src="([^"]+)"', thumb)
            if m:
                e["image"] = html.unescape(m.group(1))
            events.append(e)
    return events
