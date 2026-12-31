"""Which sources are working, written after every crawl so a broken or quiet venue gets noticed.

The report lists sources that errored, sites that refused us this run, and sources with nothing
in the next two weeks (with each one's next event, so a seasonal venue is easy to tell from a
broken one), plus the sites we know about but can't read. In GitHub Actions it goes on the run's
summary page; locally it's printed and saved to .cache/source_status.json (not published).
"""
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import listing_checks

WINDOW_DAYS = 14

# Sites with real events that we can't read, and why. Kept by hand; re-check now and then.
KNOWN_UNSCRAPABLE = [
    {"venue": "The Met", "url": "https://www.metmuseum.org/events", "reason": "403/429 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "American Museum of Natural History", "url": "https://www.amnh.org/calendar", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "MoMA", "url": "https://www.moma.org/calendar/", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "Brooklyn Museum", "url": "https://www.brooklynmuseum.org/calendar", "reason": "429 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "New-York Historical", "url": "https://www.nyhistory.org/programs", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "The Morgan Library", "url": "https://www.themorgan.org/exhibitions/current", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "The Frick Collection", "url": "https://www.frick.org/exhibitions", "reason": "418 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "El Museo del Barrio", "url": "https://www.elmuseo.org/exhibitions/", "reason": "403 to scripts",
     "next_step": "Public programs now covered via official Eventbrite organizer (16028691897)"},
    {"venue": "New York Public Library", "url": "https://www.nypl.org/events/calendar", "reason": "Incapsula bot check",
     "next_step": "Performing Arts branch now covered via Eventbrite (5993389089); ask NYPL for a system-wide feed"},
    {"venue": "92NY", "url": "https://www.92ny.org/", "reason": "Incapsula bot check",
     "next_step": "Ask for a calendar feed"},
    {"venue": "Queens Public Library", "url": "https://www.queenslibrary.org/calendar", "reason": "Captcha",
     "next_step": "Ask for a calendar feed"},
    {"venue": "Brooklyn Public Library", "url": "https://www.bklynlibrary.org/calendar", "reason": "API access denied, calendar is JS-only",
     "next_step": "Ask for a calendar feed"},
    {"venue": "NYC.gov events", "url": "https://www.nyc.gov/events/", "reason": "Calendar API needs a key",
     "next_step": "Request a key from NYC's developer portal"},
    # Retired Dec 21, 2026: these refused or rate-limited our scraper on every run for days and returned nothing.
    {"venue": "Queens Theatre", "url": "https://queenstheatre.org/events/", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "Poets House", "url": "https://www.poetshouse.org/events/", "reason": "403 to scripts",
     "next_step": "Ask for a calendar feed"},
    {"venue": "OvationTix calendars (Theater for the New City, Performance Space New York, The Wild Project)",
     "url": "https://web.ovationtix.com/trs/cal/35441", "reason": "403 to scripts",
     "next_step": "Thirdwing productions at The Wild Project now covered via Ticket Tailor; ask venues for full feeds"},
    {"venue": "Fort Tryon Park Trust", "url": "https://www.forttryonparktrust.org/events/", "reason": "403 to scripts",
     "next_step": "None needed: its events come through the NYC Parks sources"},
    # Its calendar page is drawn from a JSON feed that answers scripts with a Cloudflare block (Dec 2026)
    {"venue": "Snug Harbor Cultural Center", "url": "https://snug-harbor.org/events-calendar/", "reason": "Calendar feed 403s scripts",
     "next_step": "Ask for a calendar feed; NYC Parks and AllEvents carry some of its events"},
    {"venue": "St. Marks Comedy Club", "url": "https://www.stmarkscomedyclub.com/", "reason": "Site now forwards to Tixr, which 403s scripts",
     "next_step": "None needed: its Eventbrite source and DoNYC cover it"},
    # Live Nation rooms whose own sites 429 scripts; Ticketmaster, SeatGeek and DoNYC carry their full calendars.
    {"venue": "Irving Plaza", "url": "https://www.irvingplaza.com/", "reason": "429 to scripts",
     "next_step": "None needed: covered by Ticketmaster NYC"},
    {"venue": "Gramercy Theatre", "url": "https://thegramercytheatre.com/shows", "reason": "429 to scripts",
     "next_step": "None needed: covered by Ticketmaster NYC"},
    {"venue": "Warsaw Brooklyn", "url": "https://www.warsawconcerts.com/", "reason": "429 to scripts",
     "next_step": "None needed: covered by Ticketmaster NYC"},
    # kgbbar.com's events widget lists the Red Room's shows, which the Red Room source reads; KGB Bar's
    # own nights reach the site through DoNYC.
    {"venue": "KGB Bar", "url": "https://kgbbar.com/", "reason": "Calendar shows only Red Room shows",
     "next_step": "None needed: Red Room source and DoNYC cover it"},
    {"venue": "Five Spot Jazz", "url": "https://www.fivespotjazz.com/calendar", "reason": "Calendar moved to SquadUP API (Cloudflare 403 to scripts)",
     "next_step": "None needed: jazz-nyc.com carries its lineup"},
    {"venue": "Reddit r/nycevents", "url": "https://www.reddit.com/r/nycevents/", "reason": "403 without API credentials",
     "next_step": "Needs a Reddit OAuth app"},
]


def _when(e):
    try:
        t = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _is_active_ongoing(e, today):
    """True for undated ongoing/exhibition items (e.g. The Skint Ongoing, museum shows) whose
    `ends` date is still today or later."""
    if e.get("date") is not None:
        return False
    raw_end = e.get("ends") or e.get("end")
    if not raw_end:
        return False
    try:
        return datetime.fromisoformat(str(raw_end).replace("Z", "+00:00")).date() >= today
    except (TypeError, ValueError):
        return False


def source_status(venues, refused=None, now=None, days=WINDOW_DAYS):
    """One row per source: events overall, in the next `days`, the next event, and a status."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    soon = now + timedelta(days=days)
    refused = refused or {}
    rows = []
    for v in venues:
        ev_list = v.get("events") or []
        times = sorted(t for t in (_when(e) for e in ev_list) if t and t >= now - timedelta(hours=6))
        ongoing = sum(1 for e in ev_list if _is_active_ongoing(e, today))
        left_out = v.get("without_place") or 0  # Meetup events with no public location, dropped on purpose
        near = sum(1 for t in times if t <= soon) + ongoing + left_out
        parsed = urlparse(v.get("url") or "")
        host = parsed.netloc.lower()
        if host.endswith("eventbrite.com") and parsed.path.startswith("/api/"):
            # Eventbrite's API is refused separately from its pages (scrapers._refusal_key).
            refusal = refused.get(host + "/api")
        else:
            refusal = next((r for h, r in refused.items()
                            if "/" not in h and (host == h or host.endswith("." + h) or h.endswith("." + host))), None)
        if str(v.get("error") or "").startswith("skipped:"):
            # Not tried: its site failed several times in a row earlier this run (often the network,
            # not the source), so the scraper served this source's last good events instead.
            status = "skipped"
        elif v.get("error"):
            status = "error"
        elif refusal:
            status = "refused"
        elif near == 0:
            status = "empty"
        else:
            status = "ok"
        rows.append({
            "source": v.get("venue"), "url": v.get("url"), "status": status,
            "events": len(v.get("events") or []) + left_out, "next_two_weeks": near,
            # A source whose events are all past the site's window works: it is between seasons, not broken
            "next_event": times[0].date().isoformat() if times else v.get("next_later"),
            "error": (v.get("error") or refusal or "")[:200] or None,
            "from_cache": bool(v.get("cached")), "kept_last_good": bool(v.get("fallback")),
        })
    order = {"error": 0, "refused": 1, "skipped": 2, "empty": 3, "ok": 4}
    rows.sort(key=lambda r: (order[r["status"]], (r["source"] or "").lower()))
    return rows


HISTORY_PATH = os.path.join(".cache", "venues", "_source_history.json")  # in the CI-cached folder
PROBLEMS_PATH = os.path.join(".cache", "venues", "_listing_problems.json")  # in the CI-cached folder
ALERTS_PATH = os.path.join(".cache", "source_alerts.md")
HISTORY_RUNS = 20        # crawls remembered per source (ten days at two a day)
SHRINK_MIN_RUNS = 5      # history needed before a drop means anything
SHRINK_MIN_MEDIAN = 8    # small calendars swing too much to judge
SHRINK_RATIO = 0.5       # at or under half the usual count
DROP_ZERO_MIN_RUNS = 2   # consecutive non-zero crawls before a drop to 0 triggers an immediate alert
DROP_ZERO_MIN_PREV = 2   # ignore 1-event calendars/meetups that naturally flip 1 -> 0
BLANK_DAYS = 21          # a source that used to have events and has had none for this long gets reported


def _iso_day(text):
    try:
        return datetime.fromisoformat(str(text)).date()
    except (TypeError, ValueError):
        return None


def long_blank(entry, today, days=BLANK_DAYS):
    """How many days a source's history entry has been blank, when it used to have events and has had none for
    `days` or more; else 0. "last_events" is the last crawl that returned any."""
    last = _iso_day((entry or {}).get("last_events"))
    gap = (today - last).days if last else 0
    return gap if gap >= days else 0


def track_history(rows, path=HISTORY_PATH, now=None):
    """Compare each source's event count with its own recent crawls and mark:
    - sources that suddenly dropped from events to 0 (row["dropped_to_zero"] = previous count),
      meaning the scraper likely failed or the site layout changed;
    - sources that shrank to half or less (row["shrunk_from"] = usual count);
    - sources that have been blank for BLANK_DAYS (row["blank_since"] = last date with events).
    Already-flagged sources are not repeated until they recover."""
    today = (now or datetime.now(timezone.utc)).date()
    try:
        with open(path, "r", encoding="utf-8") as f:
            history = json.load(f)
    except (OSError, ValueError):
        history = {}
    name_counts = {}
    for r in rows:
        n = r.get("source")
        if n:
            name_counts[n] = name_counts.get(n, 0) + 1

    def _history_key(r):
        n = r.get("source")
        if not n:
            return None
        # Disambiguate venues that appear both as a live scraper and a manual recurring entry
        # (e.g. Pete's Candy Store, Brooklyn Music Kitchen, Bryant Park) so they don't overwrite each other.
        return f"{n}\t{r.get('url') or ''}" if name_counts.get(n, 0) > 1 else n

    fresh = []
    for r in rows:
        key = _history_key(r)
        if not key:
            continue
        h = history.get(key) or {}
        if h and not h.get("last_events") and any(h["counts"]):
            h["last_events"], h["most_events"] = today.isoformat(), max(h["counts"])  # kept before we noted dates
        counts = h.get("counts") or []
        had_steady_events = (
            len(counts) >= DROP_ZERO_MIN_RUNS
            and all(c >= DROP_ZERO_MIN_PREV for c in counts[-DROP_ZERO_MIN_RUNS:])
        )
        dropped_zero = False
        if (r["events"] or r["next_event"]) and not r.get("kept_last_good") and r["status"] in ("ok", "empty"):
            h = history.setdefault(key, {"counts": [], "flagged": False})
            h["last_events"] = today.isoformat()
            h["most_events"] = max(h.get("most_events") or 0, r["events"])
            h.pop("blank_flagged", None)
            h.pop("zero_flagged", None)
        elif not r["events"] and not r.get("next_event") and r["status"] != "skipped" and had_steady_events:
            # Dropped directly from steady events to 0 (either cleanly via layout change or via error/refusal)
            if r["status"] in ("error", "refused") or (not r.get("from_cache") and not r.get("kept_last_good")):
                h = history.setdefault(key, {"counts": [], "flagged": False})
                r["dropped_to_zero"] = counts[-1]
                dropped_zero = True
                if not h.get("zero_flagged"):
                    fresh.append(r)
                h["zero_flagged"] = True
        if not dropped_zero and not r["events"] and long_blank(h, today):
            r["blank_since"], r["most_events"] = h["last_events"], h.get("most_events")
            if not h.get("blank_flagged"):
                fresh.append(r)
            h["blank_flagged"] = True
        if r["status"] in ("error", "refused", "skipped") or r.get("from_cache") or r.get("kept_last_good"):
            continue  # those crawls say nothing about the source's real size
        h = history.setdefault(key, {"counts": [], "flagged": False})
        past = sorted(h["counts"])
        usual = past[len(past) // 2] if past else 0
        if not dropped_zero and len(past) >= SHRINK_MIN_RUNS and usual >= SHRINK_MIN_MEDIAN and r["events"] <= SHRINK_RATIO * usual:
            r["shrunk_from"] = usual
            if not h["flagged"]:
                fresh.append(r)
            h["flagged"] = True
        elif not dropped_zero:
            h["flagged"] = False
        h["counts"] = (h["counts"] + [r["events"]])[-HISTORY_RUNS:]
    seen = {_history_key(r) for r in rows}
    history = {k: v for k, v in history.items() if k in seen}
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(history, f)
    except OSError:
        pass
    return fresh


def new_problems(venues, path=PROBLEMS_PATH, now=None):
    """Listings that contradict themselves (listing_checks.py) and weren't reported by an earlier crawl. A listing is
    remembered by source, title and problem, so a weekly night is reported once."""
    today = (now or datetime.now(timezone.utc)).date()
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    fresh, seen = [], {}
    for p in listing_checks.problems(venues):
        key = "\t".join(str(p[k] or "") for k in ("source", "title", "problem"))
        if key not in known and key not in seen:
            fresh.append(p)
        seen[key] = today.isoformat()
    keep = (today - timedelta(days=60)).isoformat()   # one that comes and goes isn't news each time
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**{k: d for k, d in known.items() if d >= keep}, **seen}, f)
    except OSError:
        pass
    return fresh


def problems_table(problems):
    cell = lambda x: str(x or "").replace("|", "/")
    return ("These listings contradict themselves. The reader of their source may be misreading its page.\n\n"
            "| Source | Listing | Date | Problem |\n|---|---|---|---|\n"
            + "".join(f"| {cell(p['source'])} | [{cell(p['title'])}]({p['url']}) | {str(p['date'] or '')[:10]} | {cell(p['problem'])} |\n" for p in problems[:40]))


def _markdown(rows):
    count = lambda s: sum(1 for r in rows if r["status"] == s)
    out = ["## Source health", "",
           f"{len(rows)} sources: **{count('ok')} OK**, {count('error')} errored, {count('refused')} refused us, "
           f"{count('empty')} with nothing in the next {WINDOW_DAYS} days, "
           f"{count('skipped')} skipped after their site kept failing (last good events kept).", ""]
    problems = [r for r in rows if r["status"] not in ("ok", "skipped")]
    if problems:
        out += ["| Source | Status | Events | Next event | Note |", "|---|---|---|---|---|"]
        for r in problems:
            note = r["error"] or ("kept last good data" if r["kept_last_good"] else "")
            out.append(f"| [{r['source']}]({r['url']}) | {r['status']} | {r['events']} | {r['next_event'] or '—'} | {note} |")
        out.append("")
    dropped = [r for r in rows if r.get("dropped_to_zero")]
    if dropped:
        out += ["### Sources that dropped to 0 events", "", "Previously returning events and now returning 0. The scraper likely failed or the page changed.", "",
                "| Source | Previously | Status / Error |", "|---|---|---|"]
        out += [f"| [{r['source']}]({r['url']}) | {r['dropped_to_zero']} | {r['error'] or r['status']} |" for r in dropped]
        out.append("")
    shrunk = [r for r in rows if r.get("shrunk_from")]
    if shrunk:
        out += ["### Sources that shrank", "", "Returning half or less of their usual number of events. Check the scraper.", "",
                "| Source | Events now | Usually |", "|---|---|---|"]
        out += [f"| [{r['source']}]({r['url']}) | {r['events']} | {r['shrunk_from']} |" for r in shrunk]
        out.append("")
    out += ["### Venues we can't read", "", "| Venue | Why | Next step |", "|---|---|---|"]
    out += [f"| [{k['venue']}]({k['url']}) | {k['reason']} | {k['next_step']} |" for k in KNOWN_UNSCRAPABLE]
    return "\n".join(out) + "\n"


def write_report(venues, refused=None, path=os.path.join(".cache", "source_status.json"), history_path=HISTORY_PATH,
                 alerts_path=ALERTS_PATH, problems_path=PROBLEMS_PATH):
    rows = source_status(venues, refused)
    fresh = track_history(rows, history_path)
    # Dropped-to-zero, newly shrunk, and long-blank sources go in a file the scrape workflow turns into a GitHub issue.
    dropped = [r for r in fresh if r.get("dropped_to_zero")]
    blank = [r for r in fresh if r.get("blank_since")]
    fresh = [r for r in fresh if not r.get("blank_since") and not r.get("dropped_to_zero")]
    cell = lambda x: str(x or "").replace("|", "/")
    dropped_table = ("These sources previously had events and dropped to 0 in the last crawl. "
                     "The scraper may have failed or the site layout changed.\n\n"
                     "| Source | Previously | Status / Error |\n|---|---|---|\n"
                     + "".join(f"| [{cell(r['source'])}]({r['url']}) | {r['dropped_to_zero']} | {cell(r['error'] or r['status'])} |\n" for r in dropped))
    blank_table = (f"These sources used to have events and have had none for {BLANK_DAYS} days or more. Check whether the venue is "
                   "between seasons, closed, or has a new page.\n\n| Source | Last had events | Most at once |\n|---|---|---|\n"
                   + "".join(f"| [{r['source']}]({r['url']}) | {r['blank_since']} | {r['most_events'] or ''} |\n" for r in blank))
    odd = new_problems(venues, problems_path)
    try:
        sections = []
        if dropped:
            sections.append(dropped_table)
        if blank:
            sections.append(blank_table)
        if fresh:
            sections.append("These sources returned half or less of their usual number of events in the last crawl. "
                            "The scraper may be partly broken.\n\n| Source | Events now | Usually |\n|---|---|---|\n"
                            + "".join(f"| [{r['source']}]({r['url']}) | {r['events']} | {r['shrunk_from']} |\n" for r in fresh))
        if odd:
            sections.append(problems_table(odd))
        if sections:
            os.makedirs(os.path.dirname(alerts_path) or ".", exist_ok=True)
            with open(alerts_path, "w", encoding="utf-8") as f:
                f.write("\n".join(sections))
        elif os.path.exists(alerts_path):
            os.remove(alerts_path)
    except OSError:
        pass
    for r in dropped:
        print(f"source dropped {r['source']}: 0 events (was {r['dropped_to_zero']})" + (f" ({r['error']})" if r["error"] else ""))
    for r in blank:
        print(f"source blank   {r['source']}: no events since {r['blank_since']}")
    for r in fresh:
        print(f"source shrank  {r['source']}: {r['events']} events, usually {r['shrunk_from']}")
    for p in odd:
        print(f"listing check  {p['source']}: {p['title']} ({str(p['date'])[:10]}): {p['problem']}")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(), "window_days": WINDOW_DAYS,
                   "sources": rows, "known_unscrapable": KNOWN_UNSCRAPABLE}, f, indent=1)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(_markdown(rows))
    for r in rows:
        if r["status"] != "ok":
            print(f"source {r['status']:7s} {r['source']}: {r['events']} events, next {r['next_event'] or 'none'}"
                  + (f" ({r['error']})" if r["error"] else ""))
    return rows
