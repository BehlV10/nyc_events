"""Prices for listings whose source gives none, or only copies one, read from each event's own ticket page. The same read
says whether the event is cancelled (the listing goes) or every ticket is sold.

A guide (DoNYC, AllEvents) keeps the price it was first told, and Partiful's lists leave ticket prices out: for those the
page's price replaces ours, and a guide's start time gives way to the one on the event's own page. Everywhere else it only fills a gap. Eventbrite has its own check (eventbrite_check.py).

Only a price the page states for that event is used: its schema.org offers, or VenuePilot's ticket types. A page with no
price, or only a zero or a few cents (sites use them for "not set"), leaves the listing without one. Answers are remembered, misses too.
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

PER_RUN, PER_HOST, DAYS, TTL = 500, 80, 45, 4 * 86400
SKIP_CATEGORIES = ("film", "sports")   # one price for the whole cinema, or none on the page
_COPIES_PRICES = re.compile(r"(?i)^(?:DoNYC|Do212|AllEvents)")
# What a listing says in its price field that isn't a price: "Live Band & Dancing", "item min."
_NOT_A_PRICE = re.compile(r"(?i)^(?:item min\.?|(?:live band|latin dance|dance (?:class|lesson)|practice social)\b[^$\d]*)$")


# "EUR 205.50": resale links priced for visitors in Europe, for shows sold in dollars. No rate to turn them into
# dollars honestly, so the listing goes without a price and its ticket link has the real one.
_FOREIGN_PRICE = re.compile(r"^(?:from\s+)?(?:(?:EUR|GBP|CAD|AUD|CHF|JPY|INR|MXN)\b|[€£¥₹])\s*\d|^\d[\d.,]*\s*(?:(?:EUR|GBP)\b|[€£])", re.I)
_NOT_ENTRY = re.compile(r"(?i)\b(?:vip|tables?|booths?|bottles?|parking|coat ?check|donation|live ?stream\w*)\b|\bvhx\.tv/")
_DOOR_PRICE_ONLY = ("aftontickets.com",)   # its page data gives the price at the door, not the cheaper one it sells


def _price_from_markup(text):
    """"$24–109" out of a price field that holds a block of HTML (NYU's ticket table), or None."""
    import scrapers as S
    amounts = sorted(float(a.replace(",", "")) for a in re.findall(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)", text.split("Save $")[0]))
    return S._format_price_range(amounts[0], amounts[-1]) if amounts else None


def _tidy(price):
    """A price typed oddly, put right: "usd 15" -> "$15", "9-12" -> "$9–12", "$36.22 - $36" -> "$36 - $36.22"; "$" and
    "$27¢" (a joke in the party's name) say nothing."""
    if re.fullmatch(r"\$\s*(?:\d+\s*¢)?", price):
        return None
    m = re.fullmatch(r"(?i)usd\s*(\d[\d,]*(?:\.\d{1,2})?)", price)
    if m:
        return f"${m.group(1)}"
    m = re.fullmatch(r"(\d{1,3}(?:\.\d\d)?)\s*[-–]\s*(\d{1,3}(?:\.\d\d)?)", price)
    if m and float(m.group(1)) < float(m.group(2)):
        return f"${m.group(1)}–{m.group(2)}"
    m = re.fullmatch(r"\$([\d,]+(?:\.\d+)?)(\s*[-–]\s*)(\$?)([\d,]+(?:\.\d+)?)", price)
    if m and float(m.group(1).replace(",", "")) > float(m.group(4).replace(",", "")):
        return f"${m.group(4)}{m.group(2)}{m.group(3)}{m.group(1)}"
    return price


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
            elif price and _tidy(price) != price:
                e["price"] = _tidy(price)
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
    return facts_from_page(page, url, day)["price"]


def facts_from_page(page, url, day):
    """{"price": text or None, "off": cancelled or postponed, "sold_out": every ticket is} for the event on `day`, and
    "start"/"name" when the page is about one event that day and gives its hour."""
    import scrapers as S
    from bs4 import BeautifulSoup
    amounts, statuses, stock, starts = [], [], set(), {}
    if S._host_matches(S._host_of(url), ("venuepilot.com",)):
        amounts = [float(x) for x in re.findall(r'\\?"price\\?":\s*(\d+(?:\.\d+)?)', page or "")]
    else:
        for ev in S._extract_jsonld_events(BeautifulSoup(page or "", "html.parser"), url):
            off = re.search(r"Cancell?ed|Postponed", str(ev.get("eventStatus") or ""))
            # the usual reader leaves a cancelled event out
            start = S._local_iso_to_utc(ev.get("startDate")) if off else S._parse_iso((S._jsonld_event_to_entry(ev, url) or {}).get("date"))
            if not start or start.astimezone(S.EASTERN).date() != day:
                continue
            statuses.append(bool(off))
            raw = str(ev.get("startDate") or "")
            # "+00:00" is often a local hour with the wrong zone on it, and midnight an hour nobody filled in
            if re.search(r"T\d\d:\d\d", raw) and not re.search(r"(?:Z|\+00:?00)$", raw):
                local = start.astimezone(S.EASTERN)
                starts[local.isoformat() if local.hour or local.minute else ""] = str(ev.get("name") or "")
            else:
                starts[""] = ""
            offers = ev.get("offers") or []
            for o in offers if isinstance(offers, list) else [offers]:
                if not isinstance(o, dict) or o.get("priceCurrency") not in (None, "USD") or _NOT_ENTRY.search(f"{o.get('name') or ''} {o.get('url') or ''}"):
                    continue
                stock.add(str(o.get("availability") or "").rsplit("/", 1)[-1])
                for k in ("price", "lowPrice", "highPrice"):
                    try:
                        amounts.append(float(str(o.get(k)).replace("$", "").replace(",", "")))
                    except ValueError:
                        pass
    amounts = sorted({a for a in amounts if 1 <= a < 5000})
    return {"price": S._format_price_range(amounts[0], amounts[-1]) if amounts else None,
            "off": bool(statuses) and all(statuses), "sold_out": stock == {"SoldOut"},
            **({"start": next(iter(starts)), "name": next(iter(starts.values()))} if len(starts) == 1 and "" not in starts else {})}


def fill_missing_prices(results, limit=PER_RUN, path=None, fetch=None):
    import free_claims
    import scrapers as S
    path = path or os.path.join(S.CACHE_DIR, "_event_prices.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today = time.time(), datetime.now(S.EASTERN).date()
    todo, from_guide = [], set()
    for r in results:
        listing = (r.get("url") or "").rstrip("/")
        for e in r.get("events") or []:
            url, when = (e.get("url") or "").split("#")[0], S._parse_iso(e.get("date"))
            if not when or not url.startswith("http"):
                continue
            day, host = when.astimezone(S.EASTERN).date(), S._host_of(url)
            guide = bool(_COPIES_PRICES.match(str(r.get("venue") or "")))
            copied = guide or S._host_matches(host, ("partiful.com",))
            if S._host_matches(host, ("eventbrite.com",)) or e.get("price") and not copied \
                    or not e.get("price") and (e.get("category") or r.get("default_category")) in SKIP_CATEGORIES:
                continue
            if not today <= day <= today + timedelta(days=DAYS) or not url.startswith("http") or url.rstrip("/") == listing or not S.urlparse(url).path.strip("/") \
                    or S._host_matches(host, S._NO_DETAILS_HOSTS + ("posh.vip", "axs.com", "taogroup.com", "spunknyc.com")):
                # Posh's own list has its prices; AXS and Tao refuse scripts; Spunk sells only its VIP tables online
                continue
            todo.append((day, url, host, e))
            if guide:
                from_guide.add(id(e))
    todo.sort(key=lambda x: (x[0], bool(x[3].get("price"))))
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
            return key, facts_from_page(get(url), url, day), True
        except Exception:   # refused or down: asked again next run
            return key, None, False

    with ThreadPoolExecutor(max_workers=8) as ex:
        for key, found, ok in ex.map(one, ask.items()):
            if ok:
                cache[key] = {"ts": now, **found}
    filled = corrected = gone = timed = 0
    off = set()
    for day, url, host, e in todo:
        found = cache.get(f"{url}|{day}") or {}
        if found.get("off"):
            off.add(id(e))
            continue
        when = S._parse_iso(e.get("date"))
        if id(e) in from_guide and found.get("start") and S._parse_iso(found["start"]) != when and not e.get("all_day") \
                and free_claims._words(found.get("name")) & free_claims._words(e.get("name")):
            e["date"] = S._parse_iso(found["start"]).astimezone(when.tzinfo).isoformat()
            e.pop("end", None)
            e.pop("time_unknown", None)
            timed += 1
        price = found.get("price")
        if price and price != e.get("price") and not (e.get("price") and S._host_matches(host, _DOOR_PRICE_ONLY)):
            corrected += bool(e.get("price"))
            filled += not e.get("price")
            e["price"] = price
        if found.get("sold_out") and not e.get("sold_out"):
            e["sold_out"] = True
            gone += 1
    if off:
        for r in results:
            r["events"] = [e for e in r.get("events") or [] if id(e) not in off]
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * TTL}, f)
    except OSError:
        pass
    print(f"Event prices: {len(todo)} listings to check, {len(ask)} pages read, {filled} prices filled, {corrected} corrected, "
          f"{timed} start times, {gone} sold out, {len(off)} cancelled")
    return filled
