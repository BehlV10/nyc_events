"""Prices for night-out listings whose source gives none, read from each event's own ticket page.

Only a price the page states for that event is used: its schema.org offers, or VenuePilot's ticket types. A page with no
price, or only a zero (sites use 0 for "not set"), leaves the listing without one. Answers are remembered, misses too.
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

PER_RUN, PER_HOST, DAYS, TTL = 250, 60, 45, 4 * 86400
NIGHT_CATEGORIES = ("clubbing", "party", "music", "dance", "lgbtq", "community", "cruises", "theater", "comedy")
# What a listing says in its price field that isn't a price: "Live Band & Dancing", "item min."
_NOT_A_PRICE = re.compile(r"(?i)^(?:item min\.?|(?:live band|latin dance|dance (?:class|lesson)|practice social)\b[^$\d]*)$")


# "EUR 205.50": resale links priced for visitors in Europe, for shows sold in dollars. No rate to turn them into
# dollars honestly, so the listing goes without a price and its ticket link has the real one.
_FOREIGN_PRICE = re.compile(r"^(?:from\s+)?(?:(?:EUR|GBP|CAD|AUD|CHF|JPY|INR|MXN)\b|[€£¥₹])\s*\d|^\d[\d.,]*\s*(?:(?:EUR|GBP)\b|[€£])", re.I)
_NOT_ENTRY = re.compile(r"(?i)\b(?:vip|tables?|booths?|bottles?|parking|coat ?check|donation)\b")


def _price_from_markup(text):
    """"$24–109" out of a price field that holds a block of HTML (NYU's ticket table), or None."""
    import scrapers as S
    amounts = sorted(float(a.replace(",", "")) for a in re.findall(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)", text.split("Save $")[0]))
    return S._format_price_range(amounts[0], amounts[-1]) if amounts else None


def drop_non_prices(results):
    n = 0
    for r in results:
        for e in r.get("events") or []:
            if "<" in str(e.get("price") or ""):
                e["price"] = _price_from_markup(e["price"])
                n += 1
            price = str(e.get("price") or "").strip()
            if _NOT_A_PRICE.match(price) or _FOREIGN_PRICE.match(price):
                e["price"] = None
                n += 1
    return n


_FREE_RANGE = re.compile(r"(?i)^free\s*[-–]\s*\$")
_STATED_CHARGE = re.compile(r"(?i)\$\s?(\d{1,3}(?:\.\d\d)?)\s+(?:music (?:charge|fee)|cover(?: charge)?)\b")
_FREE_EARLY = re.compile(r"(?i)\b(?:free (?:entry )?(?:before|until|till|b4)|no cover (?:before|until|till|b4))\b")


def use_stated_charges(results):
    """A "Free - $251.81" range is a free reservation next to a table package; when the listing names the
    charge at the door ("$15 Music Charge"), that is the price."""
    n = 0
    for r in results:
        for e in r.get("events") or []:
            if not _FREE_RANGE.match(str(e.get("price") or "")):
                continue
            text = f"{e.get('name') or ''} {e.get('description') or ''}"
            charges = {m.group(1) for m in _STATED_CHARGE.finditer(text)}
            if len(charges) == 1 and not _FREE_EARLY.search(text):
                e["price"] = f"${charges.pop()}"
                n += 1
    return n


def price_from_page(page, url, day):
    """'$20' or '$20–30' for the event on `day`, or None."""
    import scrapers as S
    from bs4 import BeautifulSoup
    amounts = []
    if S._host_matches(S._host_of(url), ("venuepilot.com",)):
        amounts = [float(x) for x in re.findall(r'\\?"price\\?":\s*(\d+(?:\.\d+)?)', page or "")]
    else:
        for ev in S._extract_jsonld_events(BeautifulSoup(page or "", "html.parser"), url):
            start = S._parse_iso((S._jsonld_event_to_entry(ev, url) or {}).get("date"))
            if not start or start.astimezone(S.EASTERN).date() != day:
                continue
            offers = ev.get("offers") or []
            for o in offers if isinstance(offers, list) else [offers]:
                if not isinstance(o, dict) or o.get("priceCurrency") not in (None, "USD") or _NOT_ENTRY.search(str(o.get("name") or "")):
                    continue
                for k in ("price", "lowPrice", "highPrice"):
                    try:
                        amounts.append(float(str(o.get(k)).replace("$", "").replace(",", "")))
                    except ValueError:
                        pass
    amounts = sorted({a for a in amounts if 0 < a < 5000})
    return S._format_price_range(amounts[0], amounts[-1]) if amounts else None


def fill_missing_prices(results, limit=PER_RUN, path=None, fetch=None):
    import scrapers as S
    path = path or os.path.join(S.CACHE_DIR, "_event_prices.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today = time.time(), datetime.now(S.EASTERN).date()
    todo = []
    for r in results:
        listing = (r.get("url") or "").rstrip("/")
        for e in r.get("events") or []:
            url, when = (e.get("url") or "").split("#")[0], S._parse_iso(e.get("date"))
            if e.get("price") or not when or (e.get("category") or r.get("default_category")) not in NIGHT_CATEGORIES:
                continue
            day, host = when.astimezone(S.EASTERN).date(), S._host_of(url)
            if not today <= day <= today + timedelta(days=DAYS) or not url.startswith("http") or url.rstrip("/") == listing or not S.urlparse(url).path.strip("/") \
                    or S._host_matches(host, S._NO_DETAILS_HOSTS + ("posh.vip", "axs.com", "taogroup.com", "spunknyc.com")):
                # Posh's own list has its prices; AXS and Tao refuse scripts; Spunk sells only its VIP tables online
                continue
            todo.append((day, url, host, e))
    todo.sort(key=lambda x: x[0])
    ask, per_host = {}, {}
    for day, url, host, _e in todo:
        key = f"{url}|{day}"
        if key in ask or now - (cache.get(key) or {}).get("ts", 0) < TTL or len(ask) >= limit or per_host.get(host, 0) >= PER_HOST:
            continue
        ask[key] = url, day
        per_host[host] = per_host.get(host, 0) + 1
    get = fetch or (lambda url: S.fetch_text(url, headers={"User-Agent": S.UA_CHROME})[1])

    def one(item):
        key, (url, day) = item
        if S._past_run_deadline():
            return key, None, False
        try:
            return key, price_from_page(get(url), url, day), True
        except Exception:   # refused or down: asked again next run
            return key, None, False

    with ThreadPoolExecutor(max_workers=8) as ex:
        for key, price, ok in ex.map(one, ask.items()):
            if ok:
                cache[key] = {"ts": now, "price": price}
    filled = 0
    for day, url, _host, e in todo:
        price = (cache.get(f"{url}|{day}") or {}).get("price")
        if price:
            e["price"] = price
            filled += 1
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * TTL}, f)
    except OSError:
        pass
    print(f"Event prices: {len(todo)} night-out listings without one, {len(ask)} pages read, {filled} filled")
    return filled
