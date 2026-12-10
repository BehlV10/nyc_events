"""Direct inner-link resolution and destination-page verification for SF Bay Area events.

Instead of trusting aggregator pages (Funcheap SF, DoTheBay, 19hz, Orange Walrus) for event
URLs, start times, or live status, this module:
  1. Extracts the real outbound event/ticket/venue URL from lead pages (e.g. Funcheap posts).
  2. Fetches the destination page (with persistent disk caching in .cache/sf_direct_links.json)
     to verify the page is live (not 404/410/cancelled) and pull authoritative Schema.org Event
     JSON-LD (startDate, venue, address, coordinates, price, eventStatus).
  3. Blocks aggregator/resale/search-fallback domains so every published SF event links directly
     to a venue, primary ticketing system, or organizer page.
"""

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from scrapers import UA_CHROME, _SESSION

PACIFIC = ZoneInfo("America/Los_Angeles")
# Under .cache/venues so it survives between CI runs (actions/cache keeps only that folder): with a
# fresh cache each run, only ~90 of ~300 Funcheap leads were resolved before the fetch budget ran out.
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "venues", "sf_direct_links.json")
CACHE_TTL_SECS = 48 * 3600
MAX_LIVE_FETCHES_PER_RUN = 180

# Domains we NEVER link to as final event URLs (aggregators, blogs, resale, search fallbacks).
BLOCKED_DOMAINS = (
    "sfstation.com",
    "orangewalrus.com",
    "funcheap.com",
    "dothebay.com",
    "do312.com",
    "donyc.com",
    "songkick.com",
    "seatgeek.com",
    "allevents.in",
    "stubhub.com",
    "vividseats.com",
    "viagogo.com",
    "tickpick.com",
    "gametime.co",
    "bandsintown.com",
    "19hz.info",
    "google.com",
)

# Priority order when picking the best direct outbound event link from a lead page.
_DIRECT_TICKET_HOSTS = (
    "eventbrite.com/e/",
    "lu.ma/",
    "luma.com/",
    "dice.fm/event/",
    "tixr.com/",
    "ticketweb.com/event/",
    "seetickets.us/event/",
    "ra.co/events/",
    "ticketmaster.com/",
    "axs.com/events/",
    "etix.com/",
    "showclix.com/",
    "humanitix.com/",
    "partiful.com/e/",
    "posh.vip/e/",
    "shotgun.live/",
    "eventbrite.com/cc/",
    "meetup.com/",
)

_SKIP_OUTBOUND_FRAGMENTS = (
    "funcheap.com",
    "facebook.com/sharer",
    "twitter.com/intent",
    "x.com/intent",
    "pinterest.com",
    "google.com/maps",
    "maps.google.com",
    "amazon.com",
    "doubleclick.net",
    "googlesyndication.com",
    "instagram.com/funcheap",
    "tiktok.com/@funcheap",
    "facebook.com/funcheap",
    "youtube.com/funcheap",
    "mailto:",
    "tel:",
    "javascript:",
)

_CANCELLED_RE = re.compile(r"\b(event\s+cancelled|event\s+canceled|this\s+event\s+has\s+ended|event\s+has\s+passed)\b", re.I)

_cache_lock = threading.Lock()


def is_blocked_aggregator_url(url):
    """True if URL belongs to a disallowed aggregator, resale site, or search fallback."""
    if not url or not str(url).startswith(("http://", "https://")):
        return True
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return True
    if host.startswith("www."):
        host = host[4:]
    return any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS)


def _load_cache(path=None):
    try:
        with open(path or CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"leads": {}, "pages": {}}


def _save_cache(cache, path=None):
    try:
        os.makedirs(os.path.dirname(path or CACHE_PATH), exist_ok=True)
        with open(path or CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass


def extract_direct_link_from_lead(lead_url, ua=UA_CHROME):
    """Fetch a Funcheap SF (or similar) lead post and extract the best direct external event/venue URL."""
    try:
        resp = _SESSION.get(lead_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        if resp.status_code != 200:
            return None
    except Exception:
        return None
    soup = BeautifulSoup(resp.text, "html.parser")
    body = soup.select_one(".entry-content, .post, article, #content") or soup

    candidates = []
    for a in body.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href.startswith(("http://", "https://")):
            continue
        low = href.lower()
        if any(skip in low for skip in _SKIP_OUTBOUND_FRAGMENTS):
            continue
        if is_blocked_aggregator_url(href):
            continue
        label = a.get_text(" ", strip=True).lower()
        # Score candidates: primary ticket links first, then explicit RSVP/Tickets/Official links, then other venue sites
        score = 0
        for idx, pat in enumerate(_DIRECT_TICKET_HOSTS):
            if pat in low:
                score = 100 - idx
                break
        if score == 0:
            if any(k in label for k in ("rsvp", "ticket", "register", "buy", "free", "learn more", "official", "website")):
                score = 50
            elif "instagram.com" in low or "facebook.com" in low:
                score = 10
            else:
                score = 30
        candidates.append((score, href))

    if not candidates:
        return None
    candidates.sort(key=lambda x: -x[0])
    return candidates[0][1]


_OG_IMAGE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image)["\'][^>]*content=["\']([^"\']+)'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image)["\']',
    re.I)
_SKIP_IMAGE_RE = re.compile(r"(?i)(?:favicon|sprite|spacer|pixel|1x1|\.svg(?:\?|$)|(?:/|_|-)logo[-_.])")


def _image_url(val):
    """An http(s) picture from a Schema.org image value (string, list or ImageObject), or None."""
    if isinstance(val, list):
        return next((u for u in (_image_url(v) for v in val) if u), None)
    if isinstance(val, dict):
        val = val.get("url") or val.get("contentUrl")
    if isinstance(val, str) and val.strip().startswith(("http://", "https://")) and not _SKIP_IMAGE_RE.search(val):
        return val.strip()
    return None


def og_image(html_text):
    """The page's og:image / twitter:image, unless it is a logo, icon or tracking pixel."""
    m = _OG_IMAGE_RE.search(html_text[:60000])
    return _image_url((m.group(1) or m.group(2)).replace("&amp;", "&")) if m else None


def parse_destination_jsonld(html_text, tz=None):
    """Extract authoritative Schema.org Event fields from a destination page's HTML (tz: zone for
    times without an offset, Pacific by default)."""
    soup = BeautifulSoup(html_text, "html.parser")
    for sc in soup.find_all("script", type="application/ld+json"):
        raw_txt = sc.string or ""
        if "Event" not in raw_txt:
            continue
        try:
            raw = json.loads(raw_txt)
        except Exception:
            continue
        items = raw if isinstance(raw, list) else raw.get("@graph", [raw])
        for it in items:
            if not isinstance(it, dict):
                continue
            t = str(it.get("@type") or "")
            if "Event" not in t:
                continue
            status = str(it.get("eventStatus") or "").lower()
            if "cancelled" in status or "canceled" in status or "postponed" in status:
                return {"cancelled": True}
            out = {"cancelled": False}
            if it.get("name"):
                out["name"] = str(it["name"]).strip()[:120]
            sd = (it.get("startDate") or "").strip()
            if sd:
                try:
                    parsed = datetime.fromisoformat(sd.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=tz or PACIFIC)
                    out["date"] = parsed.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
            loc = it.get("location")
            if isinstance(loc, list) and loc:
                loc = loc[0]
            if isinstance(loc, dict):
                if loc.get("name"):
                    out["venue"] = str(loc["name"]).strip()[:100]
                addr = loc.get("address")
                if isinstance(addr, dict):
                    parts = [addr.get("streetAddress"), addr.get("addressLocality"), addr.get("addressRegion"), addr.get("postalCode")]
                    joined = ", ".join(str(p).strip() for p in parts if p)
                    if joined:
                        out["address"] = joined
                elif isinstance(addr, str) and addr.strip():
                    out["address"] = addr.strip()
                geo = loc.get("geo")
                if isinstance(geo, dict) and geo.get("latitude") and geo.get("longitude"):
                    try:
                        out["lat"] = float(geo["latitude"])
                        out["lng"] = float(geo["longitude"])
                    except (TypeError, ValueError):
                        pass
            img = _image_url(it.get("image"))
            if img:
                out["image"] = img
            offers = it.get("offers")
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict) and offers.get("price") is not None:
                p = str(offers["price"]).strip()
                if p in ("0", "0.0", "0.00"):
                    out["price"] = "Free"
                elif p.replace(".", "", 1).isdigit():
                    out["price"] = f"${p}"
            if out.get("date") or out.get("venue") or out.get("name"):
                return out
    return None


def verify_destination_page(url, ua=UA_CHROME, tz=None):
    """Fetch a direct event URL to verify it's live and extract Schema.org Event metadata."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=10, allow_redirects=True)
    except Exception:
        return {"ok": True, "unverified": True}  # transient network hiccup: don't drop
    if resp.status_code in (404, 410):
        return {"ok": False, "reason": f"http_{resp.status_code}"}
    if resp.status_code != 200:
        return {"ok": True, "unverified": True}
    text = resp.text
    meta = parse_destination_jsonld(text, tz=tz)
    if meta and meta.get("cancelled"):
        return {"ok": False, "reason": "cancelled"}
    if not meta and _CANCELLED_RE.search(text[:25000]):
        return {"ok": False, "reason": "ended_or_cancelled"}
    result = {"ok": True, "final_url": resp.url}
    if not (meta or {}).get("image"):
        img = og_image(text)   # pages without Schema.org Event data still share a picture
        if img:
            meta = dict(meta or {}, image=img)
    if meta:
        result["meta"] = meta
    return result


def resolve_lead_events(events, ua=UA_CHROME, max_fetches=MAX_LIVE_FETCHES_PER_RUN, tz=None, cache_path=None, area_names=("SF Bay Area", "San Francisco")):
    """Resolve Funcheap/aggregator lead events to their real direct destination URLs, verify each
    destination page directly, and enrich startDate/venue/address/lat/lng/price from JSON-LD.
    Other cities pass their timezone, their own cache file and the placeholder area names a
    destination venue may replace."""
    cache = _load_cache(cache_path)
    leads_cache = cache.setdefault("leads", {})
    pages_cache = cache.setdefault("pages", {})
    now_ts = time.time()
    fetches = [0]
    dirty = [False]

    def process_one(ev):
        lead_url = ev.get("url") or ""
        direct_url = None
        if not is_blocked_aggregator_url(lead_url):
            direct_url = lead_url
        else:
            cached_lead = leads_cache.get(lead_url)
            if isinstance(cached_lead, dict) and now_ts - cached_lead.get("ts", 0) < CACHE_TTL_SECS:
                direct_url = cached_lead.get("direct_url")
            elif fetches[0] < max_fetches:
                with _cache_lock:
                    fetches[0] += 1
                direct_url = extract_direct_link_from_lead(lead_url, ua)
                with _cache_lock:
                    leads_cache[lead_url] = {"ts": now_ts, "direct_url": direct_url}
                    dirty[0] = True

        if not direct_url or is_blocked_aggregator_url(direct_url):
            return None

        # Verify & enrich from destination page (cached)
        cached_page = pages_cache.get(direct_url)
        page_info = None
        if isinstance(cached_page, dict) and now_ts - cached_page.get("ts", 0) < CACHE_TTL_SECS:
            page_info = cached_page.get("info")
        elif fetches[0] < max_fetches:
            with _cache_lock:
                fetches[0] += 1
            page_info = verify_destination_page(direct_url, ua, tz=tz)
            with _cache_lock:
                pages_cache[direct_url] = {"ts": now_ts, "info": page_info}
                dirty[0] = True

        if isinstance(page_info, dict) and page_info.get("ok") is False:
            return None  # 404, 410, cancelled, or ended

        updated = dict(ev)
        final_url = (page_info or {}).get("final_url") or direct_url
        if is_blocked_aggregator_url(final_url):
            final_url = direct_url
        updated["url"] = final_url

        meta = (page_info or {}).get("meta") or {}
        if meta.get("date"):
            # Only adopt destination date if it's upcoming (avoid stale recurring landing pages)
            try:
                dt = datetime.fromisoformat(meta["date"].replace("Z", "+00:00"))
                if dt >= datetime.now(timezone.utc) - timedelta(hours=6):
                    updated["date"] = meta["date"]
                    updated.pop("_time_unknown", None)
            except ValueError:
                pass
        if meta.get("venue") and (not updated.get("venue") or updated["venue"] in area_names):
            updated["venue"] = meta["venue"]
        if meta.get("address") and not updated.get("address"):
            updated["address"] = meta["address"]
        if meta.get("lat") is not None and updated.get("lat") is None:
            updated["lat"] = meta["lat"]
            updated["lng"] = meta["lng"]
        if meta.get("price") and not updated.get("price"):
            updated["price"] = meta["price"]
        if meta.get("image") and not updated.get("image"):
            updated["image"] = meta["image"]
        return updated

    resolved = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(process_one, events):
            if res is not None:
                resolved.append(res)

    if dirty[0]:
        _save_cache(cache, cache_path)
    return resolved
