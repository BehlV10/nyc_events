"""Every Eventbrite listing against Eventbrite's own record of that event: is it on, when, for how much, any tickets left.

Guides and AllEvents copy a price or a date once and keep it, and Eventbrite leaves cancelled and postponed events
"live", so a listing can be wrong while its link is fine. Fifty events are asked about in one request. Dates in the
next two weeks are asked again every run, later ones every two days.

  cancelled, postponed    the listing goes
  another day             the link may be to another edition of a weekly night: if its organizer has the same event on our
                          day, the listing links there. If not, it moves to its link's day, or goes when AllEvents
                          repeats one that is over. Until the organizer's list has been read it stays as it is. A repeating series' link says nothing about one of its dates, so those stay.
  another time, price     Eventbrite's
  sold out                set or cleared only on a plain answer; closed sales are neither

An event Eventbrite doesn't answer for stays as it is.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta

SOON_DAYS, SOON_TTL, TTL, BATCH, BATCHES_PER_RUN, LOOKUPS_PER_RUN = 14, 3 * 3600, 2 * 86400, 50, 160, 120
OFF = {"event_cancelled", "event_postponed"}
API = "https://www.eventbrite.com/api/v3/destination/events/"


def _fetch(ids):
    import scrapers as S
    r = S._SESSION.get(API, params={"event_ids": ",".join(ids), "page_size": len(ids), "expand": "ticket_availability,event_sales_status"},
                       headers=S._eventbrite_api_headers(S.UA_CHROME), timeout=30)
    r.raise_for_status()
    return r.json().get("events") or []


def _find_edition(organizer, name, day):
    """The id of the organizer's event of that name on `day`, or "" when there is none."""
    import scrapers as S
    r = S._SESSION.get(f"https://www.eventbrite.com/api/v3/organizers/{organizer}/events/",
                       params={"status": "live", "start_date.range_start": f"{day}T00:00:00", "start_date.range_end": f"{day + timedelta(days=1)}T00:00:00"},
                       headers=S._eventbrite_api_headers(S.UA_CHROME), timeout=20)
    r.raise_for_status()
    return pick_edition(r.json().get("events") or [], name, day)


def pick_edition(events, name, day):
    import scrapers as S
    want = set(S._title_key(name).split())
    for ev in events:
        words = set(S._title_key((ev.get("name") or {}).get("text") or "").split())
        if want and str((ev.get("start") or {}).get("local"))[:10] == day.isoformat() and len(want & words) >= 0.6 * max(len(want), len(words)):
            return str(ev["id"])
    return ""


def _wrong_day(info, when):
    """The day Eventbrite has for a single event listed on another one, or None."""
    import scrapers as S
    if not info or not info.get("start") or info["series"] or info["code"] in OFF:
        return None
    start, local = datetime.fromisoformat(info["start"]).replace(tzinfo=S.EASTERN), when.astimezone(S.EASTERN)
    return start if start.date() != local.date() and abs(start - local) > timedelta(hours=6) else None


def facts(ev):
    """The few things kept about an event."""
    import scrapers as S
    status = ev.get("event_sales_status") or {}
    ta = ev.get("ticket_availability") or {}
    code, left = status.get("message_code"), ta.get("has_available_tickets")
    # "on_sale" is still the status of many events with no ticket left (a waitlist, say); has_available_tickets is right
    return {"code": code, "available": left is True and code != "tickets_sold_out" and status.get("sales_status") == "on_sale",
            "sold_out": code == "tickets_sold_out" or (not code and bool(ta.get("is_sold_out")) and left is False),
            "price": S._eb_price({**ev, "is_free": ta.get("is_free")}) if ta else None,
            "start": f"{ev['start_date']}T{ev['start_time']}" if ev.get("start_date") and ev.get("start_time") else None,
            "organizer": ev.get("primary_organizer_id"),
            "series": bool(ev.get("series_id")) and str(ev.get("series_id")) == str(ev.get("id"))}


def _span(price):
    amounts = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", str(price or ""))]
    if "free" in str(price or "").lower():
        amounts.append(0.0)
    return (min(amounts), max(amounts)) if amounts else None


def _better_price(ours, theirs):
    """Eventbrite's price, unless it has none, says the same, or ours is the door charge its text names while Eventbrite
    shows a free reservation next to a table package."""
    if not theirs or _span(ours) == _span(theirs):
        return ours
    lo = _span(ours)
    return ours if lo and lo[0] > 0 and re.match(r"(?i)free\s*-", theirs) else theirs


def apply(results, known, editions=None):
    """editions: {"id|day": the id of the edition on that day, or "" when there is none}."""
    import scrapers as S
    n = dict.fromkeys(("off", "over", "relinked", "moved", "timed", "priced", "sold_out", "back"), 0)
    today = datetime.now(S.EASTERN).date()
    for r in results:
        keep, days = [], set()
        for e in r.get("events") or []:
            m = S._EB_EVENT_ID_RE.search(e.get("url") or "")
            when = S._parse_iso(e.get("date")) if m else None
            if when and m.group(1) in known:
                days.add((m.group(1), when.astimezone(S.EASTERN).date()))
        for e in r.get("events") or []:
            m = S._EB_EVENT_ID_RE.search(e.get("url") or "")
            info, when = known.get(m.group(1)) if m else None, S._parse_iso(e.get("date"))
            if not info or not when:
                keep.append(e)
                continue
            if _wrong_day(info, when):
                edition = (editions or {}).get(f"{m.group(1)}|{when.astimezone(S.EASTERN).date()}")
                if edition is None or edition and edition not in known:   # not looked up yet
                    keep.append(e)
                    continue
                if edition:
                    e["url"], info = f"https://www.eventbrite.com/e/{edition}", known[edition]
                    n["relinked"] += 1
            if info["code"] in OFF:
                n["off"] += 1
                continue
            start = datetime.fromisoformat(info["start"]).replace(tzinfo=S.EASTERN) if info.get("start") and not info["series"] else None
            local = when.astimezone(S.EASTERN)
            if start and _wrong_day(info, when):
                if start.date() < today:
                    if str(r.get("venue") or "").startswith("AllEvents"):
                        n["over"] += 1
                        continue
                    start = None
                elif (m.group(1), start.date()) in days:   # that day is listed already
                    n["over"] += 1
                    continue
                else:
                    days.add((m.group(1), start.date()))
                    n["moved"] += 1
            elif start and start != local and (start.hour or start.minute):
                n["timed"] += 1
            if start and start != local and (start.date() != local.date() or start.hour or start.minute):
                e["date"] = start.astimezone(when.tzinfo).isoformat()
                e.pop("end", None)
                e.pop("time_unknown", None)
            if not info["series"]:
                price = _better_price(e.get("price"), info.get("price"))
                if price != e.get("price"):
                    e["price"] = price
                    n["priced"] += 1
                if info["sold_out"] and not e.get("sold_out"):
                    e["sold_out"] = True
                    n["sold_out"] += 1
                elif info["available"] and e.get("sold_out"):
                    for key in ("sold_out", "waitlist"):
                        e.pop(key, None)
                    n["back"] += 1
            keep.append(e)
        if "events" in r:
            r["events"] = keep
    return n


def check(results, path=None, fetch=None, sleep=time.sleep, find=None):
    import scrapers as S
    path, fetch = path or os.path.join(S.CACHE_DIR, "_eventbrite_check.json"), fetch or _fetch
    find = find or _find_edition
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    now, today, soonest = time.time(), datetime.now(S.EASTERN).date(), {}
    for r in results:
        for e in r.get("events") or []:
            m, when = S._EB_EVENT_ID_RE.search(e.get("url") or ""), S._parse_iso(e.get("date"))
            if m and when and when.astimezone(S.EASTERN).date() >= today:
                day = when.astimezone(S.EASTERN).date()
                soonest[m.group(1)] = min(day, soonest.get(m.group(1), day))
    ask = [i for i, day in sorted(soonest.items(), key=lambda x: (x[1], x[0]))
           if now - (known.get(i) or {}).get("ts", 0) >= (SOON_TTL if day <= today + timedelta(days=SOON_DAYS) else TTL)]

    def ask_about(todo):
        asked = failed = 0
        for at in range(0, min(len(todo), BATCH * BATCHES_PER_RUN), BATCH):
            if S._past_run_deadline() or failed >= 3:
                break
            if at:
                sleep(S.EVENTBRITE_API_GAP)
            ids = todo[at:at + BATCH]
            try:
                for ev in fetch(ids):
                    known[str(ev.get("id"))] = {**facts(ev), "ts": now}
                asked += len(ids)
                failed = 0
            except S.SiteRefused:
                break
            except Exception:   # listings keep what they have; asked again next run
                failed += 1
        return asked

    asked = ask_about(ask)
    doubtful = {}
    for r in results:
        for e in r.get("events") or []:
            m, when = S._EB_EVENT_ID_RE.search(e.get("url") or ""), S._parse_iso(e.get("date"))
            info = known.get(m.group(1)) if m and when else None
            if _wrong_day(info, when) and info.get("organizer") and when.astimezone(S.EASTERN).date() >= today:
                day = when.astimezone(S.EASTERN).date()
                doubtful[f"{m.group(1)}|{day}"] = day, info["organizer"], e.get("name") or ""
    lookups = 0
    for key, (day, organizer, name) in sorted(doubtful.items(), key=lambda x: x[1][0]):
        if now - (known.get(key) or {}).get("ts", 0) < TTL:
            continue
        if lookups >= LOOKUPS_PER_RUN or S._past_run_deadline():
            break
        sleep(S.EVENTBRITE_API_GAP)
        lookups += 1
        try:
            known[key] = {"edition": find(organizer, name, day), "ts": now}
        except S.SiteRefused:
            break
        except Exception:
            continue
    ask_about(sorted({v["edition"] for v in known.values() if v.get("edition")
                      and now - (known.get(v["edition"]) or {}).get("ts", 0) >= SOON_TTL}))
    known = {k: v for k, v in known.items() if now - v.get("ts", 0) < 2 * TTL}
    n = apply(results, known, {k: v["edition"] for k, v in known.items() if "edition" in v})
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(known, f)
    except OSError:
        pass
    print(f"Eventbrite check: {len(soonest)} events, {asked} asked about; {n['off']} listings cancelled or postponed, {n['relinked']} linked to the right date, {n['over']} on a day "
          f"that isn't theirs dropped, {n['moved']} moved to their day, {n['timed']} times and {n['priced']} prices corrected, "
          f"{n['sold_out']} sold out, {n['back']} back on sale")
    return n
