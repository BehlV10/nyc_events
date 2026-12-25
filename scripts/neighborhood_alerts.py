#!/usr/bin/env python3
"""Personalized neighborhood & category email alerts for NYC Fun Events.

Builds a tailored HTML + plain-text digest from events.json + highlights.json for one or more
NYC neighborhoods (and optional categories / free-only filter), and sends via Resend.

Examples:
  # 1. Local preview (writes HTML file, no API keys required):
  python3 scripts/neighborhood_alerts.py \\
      --preview-to you@example.com \\
      --neighborhoods williamsburg,east-village \\
      --cadence weekend \\
      --out email/preview_neighborhood_alert.html

  # 2. Send a real test email to yourself via Resend:
  RESEND_API_KEY=re_... ALERTS_FROM_EMAIL="NYC Fun Events <onboarding@resend.dev>" \\
  python3 scripts/neighborhood_alerts.py \\
      --send-test you@example.com \\
      --neighborhoods williamsburg,astoria \\
      --categories music,comedy \\
      --cadence weekend

  # 3. Scheduled batch send (used by .github/workflows/neighborhood-alerts.yml):
  RESEND_API_KEY=re_... ALERTS_WORKER_URL=https://... ALERTS_ADMIN_TOKEN=... \\
  python3 scripts/neighborhood_alerts.py --send-all --cadence weekend
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SITE_URL = "https://nycfunevents.com"
ACCENT = "#2563eb"
RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_FROM = "NYC Fun Events <alerts@nycfunevents.com>"
DEFAULT_LIMIT = 14

BOROUGH_SLUGS = {
    "manhattan": "Manhattan",
    "brooklyn": "Brooklyn",
    "queens": "Queens",
    "bronx": "The Bronx",
    "staten-island": "Staten Island",
}
_BOROUGH_CITY_KEY = {
    "manhattan": "manhattan",
    "brooklyn": "brooklyn",
    "queens": "queens",
    "bronx": "bronx",
    "staten-island": "staten_island",
}

CATEGORY_OPTIONS = {
    "music": "Live Music",
    "comedy": "Comedy",
    "clubbing": "DJ & Nightlife",
    "theater": "Theater",
    "art": "Art & Galleries",
    "film": "Film",
    "dance": "Social Dancing",
    "food": "Food & Drink",
    "markets": "Markets & Pop-Ups",
    "outdoors": "Outdoors & Fitness",
    "books": "Books & Talks",
    "gaming": "Trivia & Games",
    "family": "Kids & Family",
}

_CATEGORY_SYNONYMS = {
    "music": {"music", "classical", "jazz", "live music", "concerts"},
    "comedy": {"comedy", "stand-up", "improv"},
    "clubbing": {"clubbing", "party", "nightlife", "dj", "edm"},
    "theater": {"theater", "theatre", "stage", "broadway"},
    "art": {"art", "gallery", "museum", "exhibitions"},
    "film": {"film", "cinema", "movies"},
    "dance": {"dance", "swing", "salsa", "latin"},
    "food": {"food", "drink", "dining"},
    "markets": {"markets", "market", "festival", "pop-up"},
    "outdoors": {"outdoors", "fitness", "sports", "parks", "hiking"},
    "books": {"books", "talks", "lectures", "literary"},
    "gaming": {"gaming", "games", "trivia", "board games"},
    "family": {"family", "kids"},
}

SKIP_CATEGORIES = {"services", "dance class", "cruises", "deals"}

_WMO = {
    0: ("☀️", "Clear"), 1: ("🌤️", "Mostly clear"), 2: ("⛅", "Partly cloudy"), 3: ("☁️", "Overcast"),
    45: ("🌫️", "Fog"), 48: ("🌫️", "Fog"),
    51: ("🌦️", "Light drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌧️", "Drizzle"),
    61: ("🌦️", "Light rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    71: ("🌨️", "Light snow"), 73: ("🌨️", "Snow"), 75: ("❄️", "Heavy snow"),
    80: ("🌦️", "Showers"), 81: ("🌧️", "Showers"), 82: ("🌧️", "Heavy showers"),
    95: ("⛈️", "Thunderstorms"),
}


# --- Token signing (matches alerts-worker/worker.js HMAC-SHA256 format) ---

def sign_token(email, secret):
    """Produce a URL-safe signed token `base64url(email).base64url(hmac)` for manage/unsubscribe links."""
    if not secret:
        return ""
    norm = email.strip().lower().encode("utf-8")
    payload = base64.urlsafe_b64encode(norm).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload}.{sig_b64}"


# --- Date windows ---

def cadence_dates(cadence, today):
    """Return sorted list of `date` objects covered by `cadence` starting from `today`."""
    cad = (cadence or "weekend").strip().lower()
    wd = today.weekday()  # Mon=0 .. Sun=6
    if cad == "weekend":
        fri = today + timedelta(days=(4 - wd) % 7) if wd <= 4 else today - timedelta(days=wd - 4)
        return [d for d in (fri, fri + timedelta(days=1), fri + timedelta(days=2)) if d >= today]
    if cad == "weekday":
        if wd <= 3:
            days = [today + timedelta(days=i) for i in range(4 - wd)]
        else:
            next_mon = today + timedelta(days=7 - wd)
            days = [next_mon + timedelta(days=i) for i in range(4)]
        return days
    # "weekly" or fallback: next 7 days
    return [today + timedelta(days=i) for i in range(7)]


def _date_range_label(days):
    if not days:
        return ""
    a, b = days[0], days[-1]
    if a == b:
        return f"{a.strftime('%a, %b')} {a.day}"
    if a.month == b.month:
        return f"{a.strftime('%b')} {a.day}–{b.day}"
    return f"{a.strftime('%b')} {a.day}–{b.strftime('%b')} {b.day}"


# --- Area & category matching ---

def _norm_slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").strip().lower()).strip("-")


def resolve_area_slugs(raw_areas):
    """Normalize user-supplied neighborhood or borough slugs (including aliases like 'les', 'fidi')."""
    np = None
    aliases = None
    out = []
    for raw in raw_areas or []:
        slug = _norm_slug(raw)
        if not slug:
            continue
        if slug in BOROUGH_SLUGS:
            resolved = slug
        else:
            if np is None:
                import neighborhood_pages as np
                aliases = np.area_aliases()
            resolved = aliases.get(slug, slug)
            if not np.area_info(resolved):
                continue
        if resolved not in out:
            out.append(resolved)
    return out


def area_label(slug):
    if slug in BOROUGH_SLUGS:
        return BOROUGH_SLUGS[slug]
    import neighborhood_pages as np

    info = np.area_info(slug)
    return (info.get("short") or info.get("name")) if info else slug.replace("-", " ").title()


def areas_heading(slugs):
    names = [area_label(s) for s in slugs]
    if not names:
        return "NYC"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} & {names[1]}"
    return f"{', '.join(names[:-1])} & {names[-1]}"


_CATEGORY_URLS = {
    "music": "/live-music-nyc/",
    "comedy": "/comedy-nyc/",
    "clubbing": "/dance-parties-nyc/",
    "theater": "/theater-nyc/",
    "art": "/exhibitions/",
    "film": "/film-nyc/",
    "dance": "/dance-nyc/",
    "markets": "/markets-festivals-nyc/",
    "outdoors": "/hiking-outdoors-nyc/",
    "books": "/books-nyc/",
    "gaming": "/board-games-trivia-nyc/",
    "family": "/kids-family-events-nyc/",
}


def browse_url(slugs, categories=None, free_only=False):
    """Direct link to the matching neighborhood mix page, borough page, or category hub on nycfunevents.com."""
    hoods = [s for s in slugs if s not in BOROUGH_SLUGS]
    boroughs = [s for s in slugs if s in BOROUGH_SLUGS]
    if hoods:
        import neighborhood_pages as np

        tokens = [np.area_token(s) for s in hoods]
        return f"{SITE_URL}/neighborhoods/{'+'.join(tokens)}/"
    if len(boroughs) == 1:
        return f"{SITE_URL}/{boroughs[0]}/"
    if free_only and not categories:
        return f"{SITE_URL}/free-events-nyc/"
    if categories and len(categories) == 1 and categories[0] in _CATEGORY_URLS:
        return f"{SITE_URL}{_CATEGORY_URLS[categories[0]]}"
    return f"{SITE_URL}/picks/"


def digest_title(slugs, categories=None, free_only=False):
    """Human-friendly title for the email header & subject line."""
    cats = [CATEGORY_OPTIONS.get(c, c.title()) for c in (categories or []) if c]
    if slugs:
        place = areas_heading(slugs)
        if len(cats) == 1:
            return f"{place} {cats[0]}"
        if free_only and not cats:
            return f"Free {place} Events"
        return place
    if free_only and not cats:
        return "Free NYC Events"
    if len(cats) == 1:
        return f"Free NYC {cats[0]}" if free_only else f"NYC {cats[0]}"
    if len(cats) == 2:
        return f"NYC {cats[0]} & {cats[1]}"
    return "NYC Fun Events"


def _matches_category(event, wanted_cats):
    if not wanted_cats:
        return True
    raw = (event.get("category") or "other").strip().lower()
    for c in wanted_cats:
        syns = _CATEGORY_SYNONYMS.get(c, {c})
        if raw in syns:
            return True
    return False


def _matches_area(event, hood_set, borough_city_keys):
    import neighborhood_pages as np
    import template
    from venues_geo import resolve_event_geo

    if not hood_set and not borough_city_keys:
        return True, []
    event_hoods = np.areas_of(event)
    matched_hoods = [h for h in event_hoods if h in hood_set]
    if matched_hoods:
        return True, matched_hoods
    if borough_city_keys:
        city = template._event_city(
            event.get("venue"), event.get("_source_venue"),
            geo=resolve_event_geo(event), event=event,
        )
        if city in borough_city_keys:
            return True, event_hoods[:1]
    return False, []


def _norm_title(title):
    return " ".join(re.findall(r"[a-z0-9]+", (title or "").lower()))


# --- Event selection & ranking ---

def select_events(dated, subscriber, today=None, highlights=None, limit=DEFAULT_LIMIT):
    """Select ranked, diverse events matching a subscriber's neighborhoods, categories, and cadence.

    Returns (selected_events, matched_total). Each selected event is a shallow copy with
    `_alert_area` (display label) and optional `_alert_note` (highlight blurb).
    """
    import event_rank
    import template
    from scrapers import EASTERN

    now = datetime.now(EASTERN)
    today = today or now.date()
    days = set(cadence_dates(subscriber.get("cadence", "weekend"), today))

    if any(e.get("_time") and "_rank" not in e for _d, evs in dated for e in evs):
        event_rank.tag(dated)

    slugs = resolve_area_slugs(subscriber.get("neighborhoods") or [])
    hood_set = {s for s in slugs if s not in BOROUGH_SLUGS}
    borough_keys = {_BOROUGH_CITY_KEY[s] for s in slugs if s in BOROUGH_SLUGS}
    wanted_cats = [_norm_slug(c) for c in (subscriber.get("categories") or []) if _norm_slug(c)]
    free_only = bool(subscriber.get("free_only"))

    highlights = highlights or []
    cutoff = now - timedelta(hours=1)
    candidates = []

    for d, evs in dated:
        if d not in days:
            continue
        for e in evs:
            t = e.get("_time")
            if not t or e.get("_time_unknown") or e.get("film_only"):
                continue
            if d == today and t < cutoff:
                continue
            if not (e.get("name") or "").strip() or not e.get("url"):
                continue
            cat = (e.get("category") or "other").strip().lower()
            if cat in SKIP_CATEGORIES:
                continue
            if template.listing_sold_out(e):
                continue
            if free_only and not template._is_event_free(e):
                continue
            if not _matches_category(e, wanted_cats):
                continue
            ok, matched_hoods = _matches_area(e, hood_set, borough_keys)
            if not ok:
                continue

            hl = template._get_event_highlight(e, highlights) if highlights else None
            score = e.get("_rank", 0) + (30 if hl else 0)
            candidates.append((score, e, matched_hoods, hl))

    matched_total = len(candidates)
    candidates.sort(key=lambda x: (-x[0], not x[1].get("image"), x[1]["_time"]))

    # Diversity pass: 1 per venue, 1 per show title, capped per category (relaxed if user picked <=2 cats)
    max_per_cat = limit if (wanted_cats and len(wanted_cats) <= 2) else 4
    chosen = []
    seen_venues = set()
    seen_titles = set()
    cat_counts = defaultdict(int)
    deferred_same_venue = []

    for score, e, matched_hoods, hl in candidates:
        title_k = _norm_title(e.get("name"))
        if not title_k or title_k in seen_titles:
            continue
        venue_k = event_rank.venue_key(e.get("venue") or e.get("_source_venue"))
        cat = (e.get("category") or "other").strip().lower()
        if cat_counts[cat] >= max_per_cat:
            continue
        if venue_k and venue_k in seen_venues:
            deferred_same_venue.append((score, e, matched_hoods, hl, title_k, venue_k, cat))
            continue
        seen_titles.add(title_k)
        if venue_k:
            seen_venues.add(venue_k)
        cat_counts[cat] += 1
        item = dict(e)
        item["_alert_area"] = area_label(matched_hoods[0]) if matched_hoods else ""
        item["_alert_note"] = (hl.get("note") or "").strip() if isinstance(hl, dict) else ""
        item["_alert_free"] = bool(template._is_event_free(e))
        chosen.append(item)
        if len(chosen) >= limit:
            break

    # Quiet neighborhoods: allow a 2nd pick at a venue if we found fewer than 6 unique-venue picks
    if len(chosen) < min(6, limit):
        venue_extra = defaultdict(int)
        for _score, e, matched_hoods, hl, title_k, venue_k, cat in deferred_same_venue:
            if title_k in seen_titles or venue_extra[venue_k] >= 1:
                continue
            seen_titles.add(title_k)
            venue_extra[venue_k] += 1
            item = dict(e)
            item["_alert_area"] = area_label(matched_hoods[0]) if matched_hoods else ""
            item["_alert_note"] = (hl.get("note") or "").strip() if isinstance(hl, dict) else ""
            item["_alert_free"] = bool(template._is_event_free(e))
            chosen.append(item)
            if len(chosen) >= min(6, limit):
                break

    chosen.sort(key=lambda e: e["_time"])
    return chosen, matched_total


# --- Weather chip (fetched once per batch run) ---

def fetch_weather_html(days):
    """Fetch NYC high/low forecast for `days` from Open-Meteo. Returns '' on network error."""
    if not days:
        return ""
    want = {d.isoformat() for d in days}
    url = (
        "https://api.open-meteo.com/v1/forecast?latitude=40.7128&longitude=-74.0060"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min"
        "&temperature_unit=fahrenheit&timezone=America%2FNew_York&forecast_days=8"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "NYCFunEvents-Alerts/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return ""
    daily = data.get("daily") or {}
    parts = []
    for t, code, hi, lo in zip(
        daily.get("time") or [],
        daily.get("weather_code") or [],
        daily.get("temperature_2m_max") or [],
        daily.get("temperature_2m_min") or [],
    ):
        if t not in want:
            continue
        d = date.fromisoformat(t)
        icon, _ = _WMO.get(int(code), ("🌡️", ""))
        parts.append(
            f'<span style="white-space:nowrap;"><strong>{d.strftime("%a")}</strong> '
            f'{icon} {round(hi)}&deg;/{round(lo)}&deg;</span>'
        )
    if not parts:
        return ""
    return (
        '<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 14px;'
        'margin:0 0 18px;font-size:13px;color:#334155;line-height:1.4;text-align:center;">'
        f'{" &nbsp;&middot;&nbsp; ".join(parts)}'
        "</div>"
    )


# --- Email HTML & plain-text rendering ---

def _event_href(e):
    if e.get("_page_slug"):
        return f"{SITE_URL}/e/{e['_page_slug']}/"
    return e.get("url") or SITE_URL


def _format_price(e):
    if e.get("_alert_free"):
        return "Free"
    p = (e.get("price") or "").strip()
    return p if p and len(p) <= 18 else ""


def _format_time(t):
    return t.strftime("%-I:%M %p").replace(":00 ", " ")


def render_digest(subscriber, events, matched_total, days, weather_html="",
                  worker_url="", signing_secret=""):
    """Render {subject, preheader, html, text, event_count, matched_total, unsubscribe_url}."""
    slugs = resolve_area_slugs(subscriber.get("neighborhoods") or [])
    cats = [_norm_slug(c) for c in (subscriber.get("categories") or []) if _norm_slug(c)]
    free_only = bool(subscriber.get("free_only"))
    place_title = digest_title(slugs, categories=cats, free_only=free_only)
    range_lbl = _date_range_label(days)
    cad = (subscriber.get("cadence") or "weekend").strip().lower()
    cad_word = "This Weekend" if cad == "weekend" else "This Week" if cad == "weekday" else "Next 7 Days"

    subject = f"{place_title}: {len(events)} picks for {cad_word} ({range_lbl})"
    first_titles = ", ".join(e.get("name", "") for e in events[:3])
    preheader = f"{first_titles} — plus {max(0, matched_total - len(events))} more matching your picks."

    cta_url = browse_url(slugs, categories=cats, free_only=free_only)
    show_area_tag = len(slugs) != 1 or slugs[0] in BOROUGH_SLUGS

    token = sign_token(subscriber.get("email", ""), signing_secret)
    base_worker = (worker_url or "").rstrip("/")
    manage_url = f"{base_worker}/preferences?token={urllib.parse.quote(token)}" if (base_worker and token) else f"{SITE_URL}/newsletter/"
    unsub_url = f"{base_worker}/unsubscribe?token={urllib.parse.quote(token)}" if (base_worker and token) else ""

    by_day = defaultdict(list)
    for e in events:
        by_day[e["_time"].date()].append(e)

    day_blocks_html = []
    day_blocks_text = []

    for d in sorted(by_day):
        heading = f"{d.strftime('%A, %b')} {d.day}"
        rows_html = []
        rows_text = [f"\n{heading.upper()}\n" + "-" * len(heading)]

        for e in by_day[d]:
            name = (e.get("name") or "").strip()
            venue = (e.get("venue") or "").strip()
            time_str = _format_time(e["_time"])
            price_str = _format_price(e)
            href = _event_href(e)
            area_str = e.get("_alert_area") if show_area_tag else ""
            note = e.get("_alert_note") or ""

            meta_parts = [f"<strong>{escape(time_str)}</strong>"]
            if venue:
                meta_parts.append(f"@ {escape(venue)}")
            if area_str:
                meta_parts.append(f'<span style="color:#64748b;">({escape(area_str)})</span>')
            if price_str:
                if price_str == "Free":
                    meta_parts.append(
                        '<span style="background:#dcfce7;color:#166534;font-weight:700;'
                        'font-size:11px;padding:1px 6px;border-radius:4px;">FREE</span>'
                    )
                else:
                    meta_parts.append(f'<span style="color:#475569;">{escape(price_str)}</span>')

            note_html = (
                f'<div style="color:#475569;font-size:13px;margin-top:3px;line-height:1.45;">'
                f"{escape(note)}</div>"
            ) if note else ""

            rows_html.append(
                '<li style="margin:0 0 12px;padding:0;list-style:none;border-bottom:1px solid #f1f5f9;padding-bottom:10px;">'
                f'<a href="{escape(href)}" style="color:{ACCENT};font-weight:700;font-size:15px;'
                f'text-decoration:none;line-height:1.35;">{escape(name)}</a>'
                f'<div style="font-size:13px;color:#334155;margin-top:2px;">{" &middot; ".join(meta_parts)}</div>'
                f"{note_html}"
                "</li>"
            )

            t_bits = [time_str, f"@ {venue}" if venue else "", f"({area_str})" if area_str else "", price_str]
            rows_text.append(f"* {name} — {' · '.join(b for b in t_bits if b)}\n  {href}")
            if note:
                rows_text.append(f"  {note}")

        day_blocks_html.append(
            f'<h2 style="font-size:15px;margin:20px 0 10px;padding:7px 11px;background:#f1f5f9;'
            f'border-left:4px solid {ACCENT};border-radius:4px;color:#0f172a;">{escape(heading)}</h2>'
            f'<ul style="margin:0 0 8px;padding:0;">{"".join(rows_html)}</ul>'
        )
        day_blocks_text.append("\n".join(rows_text))

    more_line = ""
    if matched_total > len(events):
        extra = matched_total - len(events)
        more_line = (
            f'<p style="margin:16px 0 20px;text-align:center;font-size:14px;color:#334155;">'
            f'Plus <strong>{extra} more events</strong> matching your areas. '
            f'<a href="{escape(cta_url)}" style="color:{ACCENT};font-weight:700;text-decoration:none;">'
            f"See all {matched_total} &rarr;</a></p>"
        )

    cat_summary = ""
    if subscriber.get("categories") or subscriber.get("free_only"):
        chips = [CATEGORY_OPTIONS.get(c, c.title()) for c in (subscriber.get("categories") or [])]
        if subscriber.get("free_only"):
            chips.append("Free only")
        cat_summary = (
            f'<div style="font-size:12px;color:#cbd5e1;margin-top:4px;">'
            f'Filtered to: {escape(" · ".join(chips))}</div>'
        )

    unsub_link_html = (
        f' &middot; <a href="{escape(unsub_url)}" style="color:#64748b;text-decoration:underline;">Unsubscribe</a>'
    ) if unsub_url else ""

    html = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(subject)}</title></head>
<body style="margin:0;padding:16px;background:#ffffff;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(preheader)}</div>
<div style="max-width:600px;margin:0 auto;">
  <div style="background:#0f172a;color:#fff;padding:20px;border-radius:12px;margin:0 0 14px;text-align:center;">
    <div style="font-size:11px;letter-spacing:1.2px;text-transform:uppercase;color:#93c5fd;font-weight:700;">NYC Fun Events · Neighborhood Alert</div>
    <div style="font-size:22px;font-weight:800;margin:6px 0 4px;line-height:1.2;">{escape(place_title)}</div>
    <div style="font-size:13px;color:#cbd5e1;">{escape(cad_word)} · {escape(range_lbl)}</div>
    {cat_summary}
    <div style="margin-top:12px;">
      <a href="{escape(cta_url)}" style="display:inline-block;background:{ACCENT};color:#fff;text-decoration:none;font-size:13px;font-weight:700;padding:9px 16px;border-radius:7px;">Browse live {escape(place_title)} calendar &rarr;</a>
    </div>
  </div>
  {weather_html}
  {"".join(day_blocks_html)}
  {more_line}
  <hr style="border:0;border-top:1px solid #e2e8f0;margin:22px 0 14px;">
  <p style="font-size:12px;color:#64748b;text-align:center;line-height:1.5;margin:0;">
    You're receiving this because you signed up for NYC Fun Events neighborhood alerts.<br>
    <a href="{escape(manage_url)}" style="color:{ACCENT};text-decoration:underline;">Edit neighborhoods &amp; preferences</a>{unsub_link_html}
  </p>
</div>
</body>
</html>"""

    text = (
        f"NYC Fun Events — {place_title} ({cad_word}, {range_lbl})\n"
        f"Live calendar: {cta_url}\n"
        + "\n".join(day_blocks_text)
        + f"\n\nEdit preferences: {manage_url}"
        + (f"\nUnsubscribe: {unsub_url}" if unsub_url else "")
        + "\n"
    )

    return {
        "subject": subject,
        "preheader": preheader,
        "html": html,
        "text": text,
        "event_count": len(events),
        "matched_total": matched_total,
        "unsubscribe_url": unsub_url,
    }


# --- Resend & Worker HTTP clients (stdlib only) ---

def send_via_resend(to_email, digest, api_key, from_email=DEFAULT_FROM, reply_to=None):
    """Send a single email via Resend's REST API. Returns parsed JSON response."""
    payload = {
        "from": from_email,
        "to": [to_email],
        "subject": digest["subject"],
        "html": digest["html"],
        "text": digest["text"],
    }
    if reply_to:
        payload["reply_to"] = reply_to
    if digest.get("unsubscribe_url"):
        payload["headers"] = {
            "List-Unsubscribe": f"<{digest['unsubscribe_url']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    req = urllib.request.Request(
        RESEND_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "NYCFunEvents-Alerts/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend API error {exc.code}: {body}") from exc


def fetch_subscribers(worker_url, admin_token, cadence=None):
    """Fetch active subscribers from the Cloudflare alerts worker."""
    base = worker_url.rstrip("/")
    qs = f"?cadence={urllib.parse.quote(cadence)}" if cadence else ""
    req = urllib.request.Request(
        f"{base}/subscribers{qs}",
        headers={
            "Authorization": f"Bearer {admin_token}",
            "User-Agent": "NYCFunEvents-Alerts/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data.get("subscribers") or []


# --- Data loading & CLI ---

def _load_dated_and_highlights(events_path):
    import template
    from template import group_by_date

    with open(events_path, encoding="utf-8") as f:
        payload = json.load(f)
    venues = payload.get("venues") if isinstance(payload, dict) else payload
    dated, _tba, _ongoing = group_by_date(venues)
    highlights = template._load_highlights()
    return dated, highlights


def _csv_list(val):
    return [x.strip() for x in (val or "").split(",") if x.strip()]


def main(argv=None):
    from scrapers import EASTERN

    ap = argparse.ArgumentParser(description="Generate or send personalized NYC neighborhood event alerts.")
    ap.add_argument("--events", default=os.path.join(ROOT, "events.json"), help="Path to events.json")
    ap.add_argument("--cadence", choices=("weekend", "weekday", "weekly"), default="weekend")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Max events per email")
    ap.add_argument("--no-weather", action="store_true", help="Skip live Open-Meteo weather fetch")

    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview-to", metavar="EMAIL", help="Render a single preview HTML locally")
    mode.add_argument("--send-test", metavar="EMAIL", help="Send a single test email via Resend")
    mode.add_argument("--send-all", action="store_true", help="Fetch subscribers from Worker and send via Resend")

    ap.add_argument("--neighborhoods", default="williamsburg,east-village",
                    help="Comma-separated neighborhood or borough slugs (for --preview-to / --send-test)")
    ap.add_argument("--categories", default="", help="Optional comma-separated categories (e.g. music,comedy)")
    ap.add_argument("--free-only", action="store_true", help="Only include free events")
    ap.add_argument("--out", default=os.path.join(ROOT, "email", "preview_neighborhood_alert.html"),
                    help="Output HTML path for --preview-to")
    args = ap.parse_args(argv)

    dated, highlights = _load_dated_and_highlights(args.events)
    today = datetime.now(EASTERN).date()
    days = cadence_dates(args.cadence, today)
    weather_html = "" if args.no_weather else fetch_weather_html(days)

    worker_url = os.environ.get("ALERTS_WORKER_URL", "").strip()
    signing_secret = os.environ.get("ALERTS_SIGNING_SECRET", "").strip()
    from_email = os.environ.get("ALERTS_FROM_EMAIL", DEFAULT_FROM).strip() or DEFAULT_FROM
    reply_to = os.environ.get("ALERTS_REPLY_TO", "").strip() or None

    if args.preview_to or args.send_test:
        target = args.preview_to or args.send_test
        sub = {
            "email": target,
            "neighborhoods": _csv_list(args.neighborhoods),
            "categories": _csv_list(args.categories),
            "cadence": args.cadence,
            "free_only": args.free_only,
        }
        events, total = select_events(dated, sub, today=today, highlights=highlights, limit=args.limit)
        if not events:
            print(f"No matching events for {sub['neighborhoods']} ({args.cadence}).", file=sys.stderr)
            return 1
        digest = render_digest(
            sub, events, total, days, weather_html=weather_html,
            worker_url=worker_url, signing_secret=signing_secret,
        )
        print(f"Subject: {digest['subject']}")
        print(f"Matched: {total} total -> {len(events)} selected ({len(digest['html']):,} bytes HTML)")
        if args.preview_to:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(digest["html"])
            print(f"Wrote preview to {args.out}")
            return 0
        api_key = os.environ.get("RESEND_API_KEY", "").strip()
        if not api_key:
            print("RESEND_API_KEY is required for --send-test.", file=sys.stderr)
            return 2
        res = send_via_resend(target, digest, api_key=api_key, from_email=from_email, reply_to=reply_to)
        print(f"Sent test email (Resend id: {res.get('id')})")  # Actions logs: no address
        return 0

    # --send-all
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    admin_token = os.environ.get("ALERTS_ADMIN_TOKEN", "").strip()
    if not (api_key and worker_url and admin_token and signing_secret):  # no secret, no unsubscribe link
        print("RESEND_API_KEY, ALERTS_WORKER_URL, ALERTS_ADMIN_TOKEN and ALERTS_SIGNING_SECRET are required "
              "for --send-all.", file=sys.stderr)
        return 2

    subs = fetch_subscribers(worker_url, admin_token, cadence=args.cadence)
    print(f"Fetched {len(subs)} active subscribers for cadence={args.cadence}")
    sent, skipped, failed = 0, 0, 0
    for sub in subs:
        events, total = select_events(dated, sub, today=today, highlights=highlights, limit=args.limit)
        if not events:
            skipped += 1
            continue
        digest = render_digest(
            sub, events, total, days, weather_html=weather_html,
            worker_url=worker_url, signing_secret=signing_secret,
        )
        try:
            send_via_resend(sub["email"], digest, api_key=api_key, from_email=from_email, reply_to=reply_to)
            sent += 1
            time.sleep(0.15)  # stay comfortably under Resend's per-second rate limit
        except Exception as exc:
            failed += 1
            print("Failed sending to a subscriber: " + re.sub(r"\S+@\S+", "<address>", str(exc)), file=sys.stderr)
    print(f"Done: sent={sent}, skipped_empty={skipped}, failed={failed}")
    return 1 if failed and not sent else 0


if __name__ == "__main__":
    raise SystemExit(main())
