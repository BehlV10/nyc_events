"""How strong a listing is as a pick, 0–100, for anything that has to choose a few events out of many: the
"Make a Reddit post" slider on the neighborhood pages (week.json "q") and the connector's make_reddit_post
(api/v1 "rank").

Same reasoning as the weekly roundups' own order (event_roundups generate_roundup._rank_key): an editor's or
roundup pick first, then a venue past roundups keep choosing (roundup_venues.json), something that's on once over something that's on every week, a venue's own page over
a listing site, and no category better than another apart from the few that sink (tours, cruises, tech). It
knows nothing about how good a band is: it sorts the pile, a person still makes the list. Titles that are
routine whatever their dates (classes, trivia, support groups) are judged by connector/reddit_post.js.
"""
import json
import math
import os
import re
from collections import defaultdict

BASE = 50
_CATEGORY = {"film": -7, "experiences": -8, "cruises": -8, "tech": -8, "dance class": -15}
_REPEAT = {"one-off": 0, "repeats": -6, "weekly": -15, "run": -20}

_CITY_RE = re.compile(r"(?i)\b(?:first night|fireworks|parade|procession|marathon)\b")


def venue_key(name):
    """"The Bell House, Brooklyn" and "Bell House" as one place."""
    s = re.sub(r"\(.*?\)", " ", (name or "").lower()).split(",")[0]
    return re.sub(r"^the ", "", " ".join(re.findall(r"[^\W_]+", s)))


def _venue_posts():
    """{venue_key: roundup posts that picked something there} (scripts/roundup_venues.py)."""
    if not hasattr(_venue_posts, "_cache"):
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "roundup_venues.json"), encoding="utf-8") as f:
                _venue_posts._cache = json.load(f)
        except (OSError, ValueError):
            _venue_posts._cache = {}
    return _venue_posts._cache


def _repeats(dated, weekly, runs):
    """{run_key: how often the listing comes round}, for those on more than one date."""
    import template

    dates = defaultdict(set)
    for _, events in dated:
        for e in events:
            if e.get("_time"):
                dates[template.run_key(e)].add(e["_time"].date())
    return {k: "run" if k in runs else "weekly" if k in weekly else "repeats" for k, ds in dates.items() if len(ds) > 1}


def new_venue(e):
    """True for a named place that no roundup has picked from yet. A list of picks keeps one spot for these."""
    key = venue_key(e.get("venue"))
    return bool(key) and key not in _venue_posts()


def score(e, repeat, highlight):
    import template

    s = BASE + _REPEAT[repeat] + _CATEGORY.get((e.get("category") or "").lower(), 0)
    if highlight:
        s += 30 if highlight.get("spotlight") else 25
        if repeat == "one-off" and _CITY_RE.search(e.get("name") or ""):
            s += 8   # the whole city is out for it, so it goes before a good night at one bar
    if not template._is_aggregator_source(e.get("_source_venue")):
        s += 5   # from the venue's or organizer's own calendar
    posts = _venue_posts().get(venue_key(e.get("venue")), 0)
    s += min(10, round(4 * math.log2(1 + posts)))   # 1 post: 4, 3: 8, 5 or more: 10. It was twice that: old favorites kept winning
    t = e["_time"]
    if e.get("_time_unknown") or not 11 <= t.hour <= 22:
        s -= 6
    return max(0, min(100, s))


def tag(dated):
    """Set e["_rank"] on every event of `dated` ([(day, events)])."""
    import template

    runs = template.compute_runs(dated)
    # compute_recurring files events under (name, source, venue); here one key per (name, venue) is enough
    weekly = {(name, venue) for name, _source, venue in template.compute_recurring(dated)}
    repeats = _repeats(dated, weekly, runs)
    cfg = template._active_city()
    highlights = template._load_highlights() if cfg is None or cfg.include_highlights else []
    for _, events in dated:
        for e in events:
            if e.get("_time"):
                e["_repeat"] = repeats.get(template.run_key(e), "one-off")
                e["_rank"] = score(e, e["_repeat"], template._get_event_highlight(e, highlights))
