"""Politely harvest active NYC Meetup groups from events.json and/or targeted neighborhood searches.

Mirrors scripts/harvest_eventbrite_organizers.py, with extra care for Meetup's rate limits:
  - Acquires home_lock.site_lock("meetup") so it never runs alongside a main crawl.
  - Strictly single-threaded (1 request at a time), spaced --gap seconds apart (default 2.5s)
    for group pages and --search-gap seconds apart (default 3.5s) for find/ searches.
  - Filters out non-NYC, online-only, hidden-venue, and spam/promotional slugs offline before
    making any HTTP requests.
  - Stops immediately on HTTP 403, 429, 503, or SiteRefused, saving progress to
    .cache/meetup_harvest_seen.json so reruns resume without re-checking recent slugs.

usage:
  python3 scripts/harvest_meetup_groups.py events.json [--dry-run] [--limit N]
  python3 scripts/harvest_meetup_groups.py --sweep [--max-searches 15] [--dry-run] [--limit N]
  python3 scripts/harvest_meetup_groups.py events.json --sweep --min-upcoming 2
"""
import argparse
import collections
from datetime import date, timedelta
import json
import os
import re
import sys
import time
from urllib.parse import quote

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import neighborhood_pages  # noqa: E402
import nyc_geo  # noqa: E402
import scrapers  # noqa: E402
import venues_geo  # noqa: E402
from home_lock import site_lock  # noqa: E402

GROUP_URL_RE = re.compile(r"https?://(?:www\.)?meetup\.com/([A-Za-z0-9_.\-]+)/events/")
VALID_SLUG_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")

DEFAULT_GROUP_GAP = 2.5   # slower than scrapers.MEETUP_GAP (1.5s) and HOST_POLICY (1.0s)
DEFAULT_SEARCH_GAP = 3.5
SEEN_TTL_DAYS = 30
REFUSAL_STATUSES = (403, 429, 503)

# Slugs that are clearly out-of-NYC, promotional singles/cruise mirrors, churches, MLM/business
# networking, or underground cash poker rooms — dropped offline without spending a request.
OFFTOPIC_SLUG_RE = re.compile(
    r"singles|dating|speed.?dat|matchmak|lovemaze|romantic-cooking|cougars-cubs|"
    r"church|fellowship|ministry|bible|jesus|christ|worship|rosicrucian|gnostic|sahaja|scientolog|kabbalah|"
    r"toastmaster|network(?:ing)?|entrepreneur|founder|investor|crypto|web3|real.?estate|mlm|wealth|"
    r"career|business|\bceo\b|sales|marketing|mergers|traders|accelerator|executive|"
    r"meditat|buddhis|sangha|hindu|spiritual|psychic|tarot|astrolog|reiki|chakra|healing|"
    r"sober|recovery|\baa-|al-anon|divorce|widow|grief|therapy|support.?group|narcissist|letting-?go|"
    r"poker(?:-|$)|holdem|"
    r"\bnj-|new-jersey|hoboken|jersey-city|bergen|westchester|nassau|suffolk|long-island|"
    r"stamford|connecticut|yonkers|white-plains|montclair|morristown|princeton|philadelphia|mahwah",
    re.I,
)

OFFTOPIC_TITLE_RE = re.compile(
    r"speed\s*dating|singles\s*(?:party|stroll|mixer|mingle|event|social|masquerade)|"
    r"\bdate\s*walk\b|\byacht\b|\bcruise\b|register on luma|narcissist|gnostic mass|"
    r"poker\s+(?:nlh|5/5|2/5|no\s*limit)|the\s+rock\s+church|bible\s+study|"
    r"startup\s+pitch|founders?\s+(?:mixer|networking)|emerging\s+entrepreneurs|venture\s+capital|"
    r"\bsangha\b|healing\s*&\s*health\s*meditation|happy\s+science",
    re.I,
)

OUTSIDE_TEXT_RE = re.compile(
    r",\s*(?:NJ|CT|PA|MA|FL|CA|TX)\b|\b(?:New\s+Jersey|Hoboken|Jersey\s+City|Newark|"
    r"Westchester|Eastchester|White\s+Plains|Yonkers|New\s+Rochelle|Mount\s+Vernon|"
    r"Nassau|Suffolk|Stamford|Greenwich,\s*CT|Long\s+Island(?!\s+City))\b",
    re.I,
)

HIDDEN_VENUE_RE = re.compile(
    r"^(?:see\s+event\s+description|needs\s+a\s+location|tbd|tba|none|null|secret\s+.*location|"
    r"online\s+event|zoom|virtual)\b",
    re.I,
)

# Underserved NYC neighborhoods & hobby searches not already covered in scrapers.py's 34 find/ URLs.
# Format: (label, keywords, meetup_location, default_category, skip_if_areas)
SWEEP_SEARCHES = [
    # Underserved Brooklyn neighborhoods
    ("bay-ridge", "Bay Ridge", "us--ny--Brooklyn", "community"),
    ("sunset-park", "Sunset Park", "us--ny--Brooklyn", "community"),
    ("flatbush-ditmas", "Flatbush", "us--ny--Brooklyn", "community"),
    ("crown-heights", "Crown Heights", "us--ny--Brooklyn", "community"),
    ("bed-stuy", "Bed-Stuy", "us--ny--Brooklyn", "community"),
    ("fort-greene", "Fort Greene", "us--ny--Brooklyn", "community"),
    # Underserved Queens neighborhoods (skipping Flushing & LIC)
    ("forest-hills", "Forest Hills", "us--ny--Forest%20Hills", "community"),
    ("ridgewood", "Ridgewood", "us--ny--Ridgewood", "community"),
    ("jackson-heights", "Jackson Heights", "us--ny--Jackson%20Heights", "community"),
    # Upper Manhattan, Bronx & Staten Island
    ("harlem", "Harlem", "us--ny--New%20York", "community"),
    ("washington-heights", "Washington Heights", "us--ny--New%20York", "community"),
    ("inwood", "Inwood", "us--ny--New%20York", "community"),
    ("bronx", "Bronx", "us--ny--Bronx", "community"),
    ("staten-island", "Staten Island", "us--ny--Staten%20Island", "community"),
    # Under-covered hobbies: games, cards, books, dance, trivia, music
    ("chess", "chess", "us--ny--New%20York", "gaming"),
    ("mahjong", "mahjong", "us--ny--New%20York", "gaming"),
    ("dnd", "dungeons and dragons", "us--ny--New%20York", "gaming"),
    ("trading-cards", "magic the gathering", "us--ny--New%20York", "gaming"),
    ("bar-trivia", "trivia night", "us--ny--New%20York", "gaming"),
    ("tango", "tango", "us--ny--New%20York", "dance"),
    ("bachata", "bachata", "us--ny--New%20York", "dance"),
    ("contra-folk-dance", "contra dance", "us--ny--New%20York", "dance"),
    ("karaoke", "karaoke", "us--ny--New%20York", "music"),
    ("poetry-open-mic", "poetry open mic", "us--ny--New%20York", "books"),
    ("film-club", "film club", "us--ny--New%20York", "film"),
]

CAT_RULES = [
    ("gaming", r"\b(?:board\s*games?|tabletop|chess|mahjong|d&d|dungeons|ttrpg|rpg|netrunner|mtg|magic\s+the\s+gathering|pokemon|tcg|backgammon|trivia|word\s*games?|vtes|card\s*games?|puzzle)\b"),
    ("books", r"\b(?:book\s*club|books|reading|lit(?:erary|erature)|novel|sci-?fi|romantasy|jane\s+austen|writers?|writing|poetry|comics?)\b"),
    ("clubbing", r"\b(?:goth|post-?punk|dark\s*dance|techno|house\s*music|nightclub|rave|silent\s*disco)\b"),
    ("dance", r"\b(?:salsa|bachata|tango|swing|lindy|contra|square\s*danc(?:e|ing)|ecstatic\s*danc(?:e|ing)|ballroom|zouk|kizomba|danc(?:e|ing))\b"),
    ("comedy", r"\b(?:comedy|stand-?up|improv)\b"),
    ("film", r"\b(?:movie\s*night|film\s*club|cinema|screening|bad\s*movie)\b"),
    ("music", r"\b(?:jazz|piano|karaoke|choir|chorus|singing|kirtan|drum\s*circle|electronic\s*music|open\s*mic|acoustic|chamber\s*music)\b"),
    ("art", r"\b(?:photo(?:graphy)?|shutterbug|embroid|craft|knit|crochet|fiber|sketch|draw|paint|museum|gallery|art)\b"),
    ("sports", r"\b(?:soccer|football|cricket|skate|skating|climb(?:ing)?|boulder|run(?:ning|ners)?|tennis|volleyball|pickleball|cycling|bike|karate|basketball)\b"),
    ("outdoors", r"\b(?:hike|hiking|walk(?:ing|s)?|birding|park|trail|stroll)\b"),
    ("food", r"\b(?:food(?:ies)?|dining|dinner|vegan|vegetarian|brunch|supper|restaurant|tasting|coffee|tea)\b"),
    ("family", r"\b(?:kids?|family|mommy|parent|toddler|children)\b"),
]


def infer_category(slug, titles, fallback="community"):
    blob = f"{slug.replace('-', ' ')} {' '.join(titles or [])}"
    for cat, pat in CAT_RULES:
        if re.search(pat, blob, re.I):
            return cat
    return fallback if fallback in {c for c, _ in CAT_RULES} | {"community", "theater"} else "community"


def known_slugs(data):
    """Lowercase slugs already tracked, excluded, pending, or hardcoded in scrapers._ALL_VENUES."""
    have = set()
    for section in ("groups", "excluded", "pending"):
        for row in data.get(section) or []:
            sl = (row.get("slug") or "").strip().lower()
            if sl:
                have.add(sl)
    for v in scrapers._ALL_VENUES:
        m = GROUP_URL_RE.match(v.get("url") or "")
        if m:
            have.add(m.group(1).lower())
    return have


def is_in_person_nyc_event(ev):
    """True when the event has a concrete in-person venue inside NYC's five boroughs."""
    vname = (ev.get("venue") or "").strip()
    addr = (ev.get("address") or "").strip()
    if not (vname or addr):
        return False
    if HIDDEN_VENUE_RE.search(vname):
        return False
    # Meetup hides member-only locations by setting venue == address == group name (no street/state).
    if vname.lower() == addr.lower() and not re.search(r"\d+\s+\w+|,\s*NY\b", addr):
        return False
    # Generic citywide placeholder ("New york (New york city)") without a real venue/street.
    if re.fullmatch(r"(?:new\s+york(?:\s+city)?(?:\s*\(new\s+york\s+city\))?|nyc|manhattan|brooklyn|queens|bronx)", vname, re.I) and not re.search(r"\d+\s+\w+", addr):
        return False
    txt = f"{vname} {addr}"
    if OUTSIDE_TEXT_RE.search(txt):
        return False
    geo = venues_geo.resolve_event_geo(ev) or ev
    lat, lng = geo.get("lat"), geo.get("lng")
    if lat is not None and lng is not None:
        return bool(nyc_geo.in_nyc(lat, lng) and not nyc_geo.is_placeholder(lat, lng))
    # Without coordinates, require a street address or explicit NY state alongside an NYC city/borough name.
    has_street_or_ny = bool(re.search(r"\d+\s+[A-Za-z]|,\s*NY\b", txt))
    has_nyc_place = bool(re.search(
        r"\b(?:New\s+York|Manhattan|Brooklyn|Queens|Bronx|Staten\s+Island|"
        r"Astoria|Sunnyside|Woodside|Jackson\s+Heights|Forest\s+Hills|Ridgewood|"
        r"Elmhurst|Jamaica|Bayside|Flushing|Long\s+Island\s+City)\b",
        txt,
        re.I,
    ))
    return has_street_or_ny and has_nyc_place


def event_areas(ev):
    geo = venues_geo.resolve_event_geo(ev) or ev
    return set(neighborhood_pages.areas_of(geo))


def offtopic_reason(slug, titles, venues=None):
    """Return a short reason string if the group looks like spam/off-topic, else None."""
    if OFFTOPIC_SLUG_RE.search(slug or ""):
        return "slug matches non-NYC/singles/business/religious filter"
    titles = [t for t in (titles or []) if t]
    venues = [v for v in (venues or []) if v]
    if titles:
        bad_t = sum(1 for t in titles if OFFTOPIC_TITLE_RE.search(t))
        if bad_t / len(titles) >= 0.25:
            return "titles match singles/cruise/poker/networking filter"
    if venues:
        bad_v = sum(1 for v in venues if OFFTOPIC_TITLE_RE.search(v))
        if bad_v / len(venues) >= 0.5:
            return "venues match church/cruise filter"
    reasons = scrapers.vendor_signals((slug or "").replace("-", " "), titles)
    if reasons:
        return "; ".join(reasons)
    return None


def snapshot_candidates(events_json_path, have, skip_areas=None):
    """Mine uncovered Meetup slugs from an existing events.json completely offline (0 requests)."""
    with open(events_json_path, encoding="utf-8") as f:
        data = json.load(f)
    by_slug = collections.defaultdict(list)
    for v in data.get("venues") or []:
        for e in v.get("events") or []:
            m = GROUP_URL_RE.match(e.get("url") or "")
            if not m:
                continue
            sl = m.group(1)
            if sl.lower() in have or not VALID_SLUG_RE.match(sl):
                continue
            by_slug[sl].append(e)

    cands = []
    for sl, evs in by_slug.items():
        uniq = list({e.get("url"): e for e in evs}.values())
        nyc_evs = [e for e in uniq if is_in_person_nyc_event(e)]
        if not nyc_evs:
            continue
        titles = [e.get("name") or "" for e in nyc_evs]
        venues = [e.get("venue") or "" for e in nyc_evs]
        if offtopic_reason(sl, titles, venues):
            continue
        areas = set()
        cats = collections.Counter()
        for e in nyc_evs:
            areas.update(event_areas(e))
            cats[e.get("category") or "community"] += 1
        if skip_areas and areas and areas.issubset(skip_areas):
            continue
        cands.append({
            "slug": sl,
            "seen": len(nyc_evs),
            "fallback_category": cats.most_common(1)[0][0],
            "source": "snapshot",
        })
    cands.sort(key=lambda c: (-c["seen"], c["slug"].lower()))
    return cands


def _is_refusal(exc):
    if isinstance(exc, scrapers.SiteRefused):
        return True
    resp = getattr(exc, "response", None)
    return resp is not None and resp.status_code in REFUSAL_STATUSES


def sweep_find_pages(have, searches, search_gap, skip_areas=None):
    """Politely fetch curated meetup.com/find/ pages one at a time and return unseen slugs."""
    by_slug = {}
    net_errors = 0
    for idx, (label, keywords, loc, default_cat) in enumerate(searches):
        url = (
            f"https://www.meetup.com/find/?keywords={quote(keywords)}"
            f"&location={loc}&source=EVENTS"
        )
        try:
            evs = scrapers.scrape_meetup(url, scrapers.UA_CHROME)
        except requests.RequestException as e:
            if _is_refusal(e):
                print(f"Meetup refused search '{label}' ({e}); stopping sweep.", flush=True)
                break
            net_errors += 1
            print(f"  ! search '{label}': {type(e).__name__}; skipped", flush=True)
            if net_errors >= 3:
                print("Three network errors in a row; stopping sweep.", flush=True)
                break
            time.sleep(search_gap * 2)
            continue
        net_errors = 0
        found_here = 0
        for ev in evs or []:
            m = GROUP_URL_RE.match(ev.get("url") or "")
            if not m:
                continue
            sl = m.group(1)
            low = sl.lower()
            if low in have or not VALID_SLUG_RE.match(sl):
                continue
            if not is_in_person_nyc_event(ev):
                continue
            if offtopic_reason(sl, [ev.get("name") or ""], [ev.get("venue") or ""]):
                continue
            areas = event_areas(ev)
            if skip_areas and areas and areas.issubset(skip_areas):
                continue
            row = by_slug.setdefault(low, {
                "slug": sl,
                "seen": 0,
                "fallback_category": default_cat,
                "source": f"sweep:{label}",
            })
            row["seen"] += 1
            found_here += 1
        print(f"  [sweep {idx + 1}/{len(searches)}] {label:18s}: {len(evs):2d} evs -> {found_here:2d} new NYC hits", flush=True)
        if idx + 1 < len(searches):
            time.sleep(search_gap)
    cands = list(by_slug.values())
    cands.sort(key=lambda c: (-c["seen"], c["slug"].lower()))
    return cands


def verify_group(slug):
    """Fetch one Meetup group's /events/ page and return (nyc_events, titles, venues, areas) or None if refused."""
    url = f"https://www.meetup.com/{slug}/events/"
    try:
        evs = scrapers.scrape_meetup(url, scrapers.UA_CHROME)
    except requests.RequestException as e:
        if _is_refusal(e):
            return None
        raise
    all_evs = evs or []
    nyc_evs = [e for e in all_evs if is_in_person_nyc_event(e)]
    # Skip global/multi-city groups where NYC is only a minor fraction of listings.
    if all_evs and len(nyc_evs) / len(all_evs) < 0.5:
        nyc_evs = []
    titles = [e.get("name") or "" for e in nyc_evs]
    venues = [e.get("venue") or "" for e in nyc_evs]
    areas = set()
    for e in nyc_evs:
        areas.update(event_areas(e))
    return nyc_evs, titles, venues, areas


def load_seen(path, ttl_days=SEEN_TTL_DAYS):
    """Load {slug_lower: iso_date} cache, pruning entries older than ttl_days."""
    try:
        raw = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    cutoff = (date.today() - timedelta(days=ttl_days)).isoformat()
    return {k.lower(): v for k, v in raw.items() if isinstance(v, str) and v >= cutoff}


def save_seen(path, seen):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(seen.items())), f, indent=1)
        f.write("\n")


def save_registry(data, added, pending, path, dry_run):
    """Append verified groups (and optional pending items) preserving meetup_groups.json formatting."""
    if dry_run:
        print(f"dry run: {len(added)} would be added, {len(pending)} held for review")
        return
    if not added and not pending:
        print("No new groups to save.")
        return
    data.setdefault("groups", []).extend(added)
    if pending:
        data.setdefault("pending", []).extend(pending)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"Added {len(added)} groups to {os.path.relpath(path, ROOT)} ({len(pending)} pending).", flush=True)


def harvest(args):
    path = args.groups_file or scrapers.MEETUP_GROUPS_FILE
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    have = known_slugs(data)
    skip_areas = {a.strip().lower() for a in (args.skip_areas or "").split(",") if a.strip()}
    if args.skip_slugs:
        have |= {s.strip().lower() for s in args.skip_slugs.split(",") if s.strip()}

    seen_path = os.path.join(ROOT, ".cache", "meetup_harvest_seen.json")
    seen = {} if args.recheck else load_seen(seen_path)

    merged = {}
    if args.events_json:
        snap = snapshot_candidates(args.events_json, have, skip_areas=skip_areas)
        print(f"Offline snapshot triage: {len(snap)} clean NYC candidates from {args.events_json}", flush=True)
        for c in snap:
            merged[c["slug"].lower()] = c

    if args.sweep:
        searches = SWEEP_SEARCHES[: args.max_searches] if args.max_searches else SWEEP_SEARCHES
        print(f"Running polite Meetup sweep ({len(searches)} searches, {args.search_gap:.1f}s apart)...", flush=True)
        sw = sweep_find_pages(have, searches, args.search_gap, skip_areas=skip_areas)
        print(f"Sweep yielded {len(sw)} clean NYC candidates", flush=True)
        for c in sw:
            low = c["slug"].lower()
            if low in merged:
                merged[low]["seen"] += c["seen"]
            else:
                merged[low] = c

    queue = [c for low, c in merged.items() if low not in seen]
    queue.sort(key=lambda c: (-c["seen"], c["slug"].lower()))
    if args.limit:
        queue = queue[: args.limit]
    print(f"Verifying {len(queue)} unseen Meetup groups sequentially ({args.gap:.1f}s apart)...", flush=True)

    added, pending = [], []
    net_errors = 0
    today_str = date.today().isoformat()
    try:
        for idx, cand in enumerate(queue):
            slug = cand["slug"]
            try:
                res = verify_group(slug)
            except requests.RequestException as e:
                net_errors += 1
                print(f"  ! {slug}: {type(e).__name__}; skipped", flush=True)
                if net_errors >= 3:
                    print("Three network errors in a row; stopping politely.", flush=True)
                    break
                time.sleep(args.gap * 2)
                continue
            net_errors = 0
            if res is None:
                print(f"Meetup refused {slug}; stopping immediately to stay polite.", flush=True)
                break
            seen[slug.lower()] = today_str
            nyc_evs, titles, venues, areas = res
            if len(nyc_evs) >= args.min_upcoming:
                if skip_areas and areas and areas.issubset(skip_areas):
                    print(f"  - {slug:45s} skipped (only in excluded areas: {sorted(areas)})", flush=True)
                else:
                    reason = offtopic_reason(slug, titles, venues)
                    cat = infer_category(slug, titles, fallback=cand["fallback_category"])
                    if reason:
                        pending.append({
                            "slug": slug,
                            "category": cat,
                            "reason": reason,
                            "upcoming": len(nyc_evs),
                            "sample_titles": list(dict.fromkeys(titles))[:4],
                        })
                        print(f"  ? {slug:45s} {len(nyc_evs):2d} evs  held ({reason})", flush=True)
                    else:
                        added.append({"slug": slug, "category": cat})
                        print(f"  + {slug:45s} {len(nyc_evs):2d} evs  {cat:9s}  {sorted(areas)[:2]}  | {titles[0][:40]}", flush=True)
            else:
                print(f"  . {slug:45s} {len(nyc_evs):2d} NYC evs (< {args.min_upcoming})", flush=True)
            if idx + 1 < len(queue):
                time.sleep(args.gap)
    except KeyboardInterrupt:
        print("Interrupted; saving what was verified so far.", flush=True)
    finally:
        if not args.dry_run:
            save_seen(seen_path, seen)
        save_registry(data, added, pending if args.save_pending else [], path, args.dry_run)
    return added, pending


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("events_json", nargs="?", help="Optional events.json snapshot to mine offline first")
    ap.add_argument("--sweep", action="store_true", help="Also run polite meetup.com/find/ searches for underserved areas & hobbies")
    ap.add_argument("--max-searches", type=int, default=0, help="Cap number of find/ searches during --sweep (0 = all)")
    ap.add_argument("--gap", type=float, default=DEFAULT_GROUP_GAP, help="Seconds between group page requests (default 2.5)")
    ap.add_argument("--search-gap", type=float, default=DEFAULT_SEARCH_GAP, help="Seconds between find/ search requests (default 3.5)")
    ap.add_argument("--min-upcoming", type=int, default=2, help="Minimum upcoming in-person NYC events required (default 2)")
    ap.add_argument("--limit", type=int, default=0, help="Verify at most this many groups per run")
    ap.add_argument("--skip-areas", default="", help="Comma-separated neighborhood slugs to skip if a group only meets there")
    ap.add_argument("--skip-slugs", default="", help="Comma-separated slugs to skip (e.g. from another open PR)")
    ap.add_argument("--groups-file", default="", help="Override path to meetup_groups.json")
    ap.add_argument("--save-pending", action="store_true", help="Also write held borderline groups into pending")
    ap.add_argument("--recheck", action="store_true", help="Ignore .cache/meetup_harvest_seen.json")
    ap.add_argument("--dry-run", action="store_true", help="Preview without modifying meetup_groups.json or cache")
    args = ap.parse_args()
    if not args.events_json and not args.sweep:
        ap.error("Provide events_json and/or --sweep")
    with site_lock("meetup"):
        harvest(args)


if __name__ == "__main__":
    main()
