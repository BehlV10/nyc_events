"""A page per NYC neighbourhood: /neighborhoods/<slug>/, plus the /neighborhoods/ directory.

The weekly neighbourhood roundups (event_roundups: Prospect Heights, Astoria, Crown Heights, East
Village) link here for "everything else on this week", and "things to do in Astoria this week" is
how people search, so each page lists the next NEIGHBORHOOD_DAYS days of events in that one place.

An event belongs to a neighbourhood when its map pin (venues_geo.resolve_event_geo: hand-checked
venue pins first, then the feed's own coordinates) falls inside the neighbourhood's outline and in
its borough. The outlines are drawn along the streets residents use as the edges (see each entry);
the borough check keeps a loose line drawn through a river from picking up the far shore. An event
with no pin at all is matched on the feed's neighbourhood tag instead, which is less reliable, so a
pinned event elsewhere never joins on its tag alone.

Repeating listings (a gallery show open every day) collapse to one card at their next date, as on
the guides. Fewer than seo.THIN_MIN_EVENTS events or seo.THIN_MIN_VENUES places keeps a page
noindex and out of the sitemap, so a quiet week doesn't put a near-empty page in front of search
engines. Each page also gets its own feed.xml and events.ics.

Every other part of the city gets a page too, from the city's own neighbourhoods (2020 Neighborhood
Tabulation Areas, nyc_neighborhoods.json; nyc_geo.areas_at). An event can be in more than one: a place
within nyc_geo.BORDER_M of another neighbourhood's edge is listed on both pages (a bar on Washington Ave is
in Prospect Heights and Crown Heights). The four hand-drawn outlines above replace the city's area of the
same name; areas_of(e) is the full list, neighborhood_of(e) only the hand-drawn one.

The page is a list of rows (time, photo or a category tile, title, venue and street). Under the title, the
neighbourhoods that touch this one (nyc_geo.adjacent_areas) are chips: plain links without script, and with it
they add that area's events to the list in place, read from its week.json, and the URL keeps the choice
(/neighborhoods/crown-heights+bed-stuy/). Any neighbourhoods joined by "+" make such an address, typed by hand
or built on /neighborhoods/mix/: _redirects serves the mix page for all of them, and its script reads the names
from the address (area_aliases: "fidi", "gowanus" and "les" work as well as our own page names). The bar above the list stays on screen: search, a time of day, a map of what is listed, and the
day and category chips. A tap on a listing opens the home page's details panel (event_panel.py), which reads the
event's own page, /e/<slug>/.
"""

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta
from html import escape

import comedy_hub
import event_pages
import event_panel
import event_rank
import neighborhood_themes
import nyc_geo
import seo
import venue_pages
from line_icons import ICONS as _ICONS
from scrapers import EASTERN

NEIGHBORHOOD_DAYS = 7
# A day's listings on one page. The busiest areas (Midtown, the East Village) run 60-80 a day; capping at 30 used
# to keep the earliest 30, so every evening show on a busy day was cut.
PER_DAY = 100
# Dance classes stay in: neighbourhood pages are short, and a local swing or salsa class is the kind of
# thing a neighbour is looking for (the venue pages and guides still leave them out).
_SKIP_CATEGORIES = ("services", "deals")

# Outlines are (lat, lng) rings. Keep them in step with the roundups' footprints in
# event_roundups/generate_roundup.py (the "about" line of each neighbourhood edition).
NEIGHBORHOODS = {
    "prospect-heights": {
        "name": "Prospect Heights & Prospect Park",
        "place": "Prospect Heights & Prospect Park",
        "short": "Prospect Heights",
        "borough": "brooklyn",
        "sub": "park_slope_gowanus",
        # Flatbush Ave (Barclays Center side) to Washington Ave, Atlantic Ave down to Eastern Pkwy, plus the
        # Brooklyn Museum and Botanic Garden below it and all of Prospect Park (PPW, PPSW, Parkside, Ocean Ave).
        "ring": [
            (40.6843, -73.9777),  # Flatbush & Atlantic
            (40.6810, -73.9646),  # Atlantic & Washington
            (40.6771, -73.9637),  # Washington Ave down to...
            (40.6723, -73.9628),
            (40.6676, -73.9620),
            (40.6632, -73.9611),  # ...Empire Blvd
            (40.6626, -73.9617),  # Flatbush / Ocean / Empire
            (40.6552, -73.9615),  # Ocean & Parkside
            (40.6512, -73.9721),  # Park Circle
            (40.6611, -73.9796),  # Bartel-Pritchard Square (PPW & 15th St, park side)
            (40.6695, -73.9729),  # Prospect Park West (park side)
            (40.6722, -73.9705),  # Grand Army Plaza
            (40.6745, -73.9711),
            (40.6780, -73.9736),  # Flatbush Ave back up to Atlantic
        ],
        "tags": ("prospect heights", "prospect park"),
        "about": "Vanderbilt and Washington Aves, Grand Army Plaza, the Brooklyn Museum, Brooklyn Botanic Garden, "
                 "the Central Library and Barclays Center, plus Prospect Park itself: the Long Meadow, the Bandshell, "
                 "LeFrak Center, the Audubon Center and Lefferts Historic House.",
    },
    "crown-heights": {
        "name": "Crown Heights",
        "place": "Crown Heights",
        "short": "Crown Heights",
        "borough": "brooklyn",
        "sub": "bedstuy_crown",
        # Atlantic Ave to Empire Blvd / East New York Ave, Washington Ave to Ralph Ave. Kings Theatre, which some
        # feeds tag Crown Heights, is well south of this in Flatbush.
        "ring": [
            (40.6810, -73.9646),  # Atlantic & Washington
            (40.6766, -73.9226),  # Atlantic & Ralph
            (40.6656, -73.9226),  # Ralph & East New York Ave
            (40.6621, -73.9365),  # East New York Ave
            (40.6638, -73.9458),  # Empire Blvd
            (40.6632, -73.9611),  # Empire & Washington
            (40.6676, -73.9620),
            (40.6723, -73.9628),
            (40.6771, -73.9637),  # Washington Ave back up to Atlantic
        ],
        "tags": ("crown heights",),
        "about": "Franklin, Nostrand and Rogers Aves, Eastern Parkway, Brower Park and the Brooklyn Children's Museum, "
                 "Weeksville Heritage Center, Medgar Evers College and the bars and cafés along Franklin Ave.",
    },
    "astoria": {
        "name": "Astoria",
        "place": "Astoria",
        "short": "Astoria",
        "borough": "queens",
        "sub": "astoria_lic",
        # 36th Ave / Northern Blvd up to the water, the river to the BQE and Astoria Heights. Includes Socrates
        # Sculpture Park, the Noguchi Museum, Kaufman Astoria Studios and the Museum of the Moving Image.
        "ring": [
            (40.7610, -73.9462),  # East River at 36th Ave
            (40.7616, -73.9425),  # Vernon Blvd & 36th Ave
            (40.7566, -73.9295),  # 36th Ave & 31st St
            (40.7545, -73.9245),  # 36th Ave & 37th St
            (40.7527, -73.9236),  # Northern Blvd
            (40.7540, -73.9110),  # Northern Blvd & the BQE
            (40.7640, -73.9000),  # BQE up to Astoria Blvd
            (40.7680, -73.8900),  # Astoria Heights
            (40.7850, -73.8900),  # the water by Hazen St
            (40.7850, -73.9150),  # Bowery Bay / Ditmars shore
            (40.7810, -73.9225),  # Astoria Park, Hell Gate
            (40.7700, -73.9395),  # the river south past Hallets Point
        ],
        "tags": ("astoria", "ditmars", "ditmars-steinway", "astoria heights"),
        "about": "Ditmars, Steinway St, 30th and 31st Aves, Astoria Park, Bohemian Hall, Kaufman Astoria Studios, "
                 "the Museum of the Moving Image, the Noguchi Museum and Socrates Sculpture Park.",
    },
    "east-village": {
        "name": "East Village",
        "place": "the East Village",
        "short": "the East Village",
        "borough": "manhattan",
        "sub": "les_ev",
        # 14th St to Houston, the Bowery and 4th Ave/Cooper Square (Webster Hall, Cooper Union) to the East River.
        # The Lower East Side below Houston and NoHo's Lafayette St are left out.
        "ring": [
            (40.7340, -73.9898),  # 4th Ave & 14th St
            (40.7285, -73.9740),  # 14th St & Ave C
            (40.7275, -73.9700),  # the river
            (40.7183, -73.9735),  # FDR at Houston
            (40.7200, -73.9785),  # Houston & Ave D
            (40.7246, -73.9928),  # Houston & Bowery
            (40.7270, -73.9917),  # Bowery up to Cooper Square
            (40.7295, -73.9914),  # Astor Place
        ],
        "tags": ("east village", "alphabet city"),
        "about": "St. Mark's Place, Tompkins Square Park, Avenues A to D, the 4th Street theaters (La MaMa, New York "
                 "Theatre Workshop), Webster Hall, Cooper Union, Anthology Film Archives, the Nuyorican Poets Cafe and "
                 "the community gardens.",
    },
}


def _ring_xy(ring):
    return [(lng, lat) for lat, lng in ring]


_RINGS = {slug: _ring_xy(h["ring"]) for slug, h in NEIGHBORHOODS.items()}


def neighborhood_at(lat, lng):
    """The neighbourhood slug whose outline (and borough) holds this point, or None."""
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    for slug, ring in _RINGS.items():
        if nyc_geo._in_ring(x, y, ring) and nyc_geo.borough_at(y, x) == NEIGHBORHOODS[slug]["borough"]:
            return slug
    return None


def _near_outlines(lat, lng):
    """Hand-drawn neighbourhoods whose outline holds the point or passes within nyc_geo.BORDER_M of it
    (in the same borough), the one it is inside first."""
    y, x = float(lat), float(lng)
    borough = nyc_geo.borough_at(y, x)
    inside = neighborhood_at(y, x)
    out = [inside] if inside else []
    for slug, ring in _RINGS.items():
        if slug != inside and NEIGHBORHOODS[slug]["borough"] == borough \
                and nyc_geo._dist_to_ring_m(x, y, ring + ring[:1]) <= nyc_geo.BORDER_M:
            out.append(slug)
    return out


def city_areas():
    """{slug: info} for the city's neighbourhoods that have no hand-drawn outline here."""
    if not hasattr(city_areas, "_cache"):
        city_areas._cache = {
            venue_pages.venue_slug(name): {"name": name, "place": name, "short": name, "borough": borough}
            for name, borough in nyc_geo.neighborhood_boroughs().items()
            if venue_pages.venue_slug(name) not in NEIGHBORHOODS}
    return city_areas._cache


def area_info(slug):
    return NEIGHBORHOODS.get(slug) or city_areas().get(slug)


def areas_of(e, geo=None):
    """Every neighbourhood page an event is listed on (slugs), the one it is in first. Pinned events: the
    hand-drawn outlines (and their borders), then the city's areas around the pin, leaving out the city's
    version of a hand-drawn one. Unpinned events: the feed's tag, for the hand-drawn four only, else the
    neighbourhood the venue text names when that is all it gives (a secret address in Bushwick)."""
    if "_hoods" in e and geo is None:
        return e["_hoods"]
    geo = _usable_geo(e, geo)
    if geo is not None and geo.get("lat") is not None:
        lat, lng = geo["lat"], geo["lng"]
        drawn = _near_outlines(lat, lng)
        city = [s for s in (venue_pages.venue_slug(n) for n in nyc_geo.areas_at(lat, lng)) if s not in NEIGHBORHOODS]
        slugs = (drawn[:1] + city + drawn[1:]) if drawn and neighborhood_at(lat, lng) else city + drawn
    else:
        tag = _tag_slug(e) or _named_area_slug(e)
        slugs = [tag] if tag else []
    e["_hoods"] = list(dict.fromkeys(slugs))
    return e["_hoods"]


def area_names(e, geo=None):
    """areas_of as display names, for the API ("Crown Heights", "Prospect Heights & Prospect Park")."""
    return [area_info(s)["name"] for s in areas_of(e, geo) if area_info(s)]


def _area_only(e):
    """A venue that is only a borough or area name ("Manhattan (RSVP for address)", "Long Island City
    (Queens)"). Feeds pin those to an arbitrary point, so the pin says nothing about the neighbourhood."""
    name = re.split(r"[(,]", (e.get("venue") or "").lower())[0]
    words = re.findall(r"[a-z0-9]+", name)
    return bool(words) and all(w in nyc_geo._CITY_WORDS for w in words)


def _usable_geo(e, geo=None):
    """The event's pin, or None when it has none or only an area-only venue's made-up point."""
    from venues_geo import _pin_of, resolve_event_geo

    if geo is None:
        geo = resolve_event_geo(e)
        if geo and _area_only(e) and not _pin_of(e):
            return None
    return geo if geo and geo.get("lat") is not None else None


def _tag_slug(e):
    """A hand-drawn neighbourhood named by the feed's tag or by an area-only venue ("Astoria (RSVP...)")."""
    area = re.split(r"[(,]", (e.get("venue") or "").lower())[0].strip() if _area_only(e) else None
    for tag in ((e.get("neighborhood") or "").strip().lower(), area):
        for slug, h in NEIGHBORHOODS.items():
            if tag and tag in h["tags"]:
                return slug
    return None


# Words around a neighbourhood's name when the address is withheld: "TBA - Secret Bushwick Location",
# "Private residence in Dumbo, Brooklyn".
_WITHHELD_RE = re.compile(r"\b(?:tba|tbd|secret|private|undisclosed|hidden|mystery)\b")
_WITHHELD_FILLER = {"tba", "tbd", "secret", "private", "undisclosed", "hidden", "mystery", "location", "venue", "address",
                    "place", "space", "spot", "residence", "home", "apartment", "loft", "warehouse", "in", "at", "near",
                    "the", "a", "to", "be", "announced"}

# Parts of joined area names that are ordinary words or bar names on their own.
_AREA_PART_SKIP = {"bedford", "stuyvesant", "green", "rugby", "utopia", "erasmus", "travis", "concourse", "country club"}


def _area_names():
    """{lowercase name: slug} for every neighbourhood name that means one page: the hand-drawn ones' tags, the
    city areas' full names, then the parts of joined names ("Downtown Brooklyn-DUMBO-Boerum Hill" -> "dumbo").
    A part shared by several areas ("Upper East Side", "Murray Hill") is left out."""
    if not hasattr(_area_names, "_cache"):
        names = {tag: slug for slug, h in NEIGHBORHOODS.items() for tag in h["tags"]}
        parts = {}
        for slug, a in city_areas().items():
            names.setdefault(a["name"].lower(), slug)
            for part in a["name"].lower().split("-"):
                parts.setdefault(part.strip(), set()).add(slug)
        for part, slugs in parts.items():
            if len(slugs) == 1 and len(part) > 3 and part not in _AREA_PART_SKIP:
                names.setdefault(part, next(iter(slugs)))
        if "bedford-stuyvesant" in names:
            names["bed-stuy"] = names["bedford-stuyvesant"]
        _area_names._cache = names
    return _area_names._cache


# What people call places that the city's area names don't, for typed addresses (/neighborhoods/fidi+les/).
_NICKNAMES = {
    "alphabet-city": "east-village", "bed-stuy": "bedford-stuyvesant", "bedstuy": "bedford-stuyvesant",
    "fidi": "financial-district-battery-park-city", "seaport": "financial-district-battery-park-city",
    "south-street-seaport": "financial-district-battery-park-city", "industry-city": "sunset-park",
    "koreatown": "midtown-south-flatiron-union-square", "nomad": "midtown-south-flatiron-union-square",
    "les": "lower-east-side", "lic": "long-island-city-hunters-point", "meatpacking": "west-village",
    "meatpacking-district": "west-village", "midtown-east": "east-midtown-turtle-bay",
    "murray-hill": "murray-hill-kips-bay", "noho": "greenwich-village", "nolita": "soho-little-italy-hudson-square",
    "plg": "prospect-lefferts-gardens-wingate", "vinegar-hill": "downtown-brooklyn-dumbo-boerum-hill",
}
_NICKNAMES_WIDE = {"ues": "upper-east-side", "uws": "upper-west-side"}   # every area whose name starts with this
_ALIAS_SKIP = {venue_pages.venue_slug(p) for p in _AREA_PART_SKIP} | {"op-city", "wood-cemetery"}


def area_aliases():
    """{word in an address: [slugs]} for names that aren't a page's own: nicknames, then the parts of joined names
    ("gowanus"). A part shared by several areas is all of them ("upper-east-side"); a page's own name is always just
    that page."""
    if not hasattr(area_aliases, "_cache"):
        out = {a: [s] for a, s in _NICKNAMES.items()}
        out.update({a: sorted(s for s in city_areas() if s.startswith(full)) for a, full in _NICKNAMES_WIDE.items()})
        parts = {}
        for slug, a in city_areas().items():
            for part in a["name"].split("-"):
                parts.setdefault(venue_pages.venue_slug(part), set()).add(slug)
        for part, slugs in parts.items():
            if len(part) > 3 and part not in _ALIAS_SKIP and not area_info(part):
                out.setdefault(part, sorted(slugs))
        area_aliases._cache = out
    return area_aliases._cache


def area_token(slug):
    """The short name for an area in a combined address: "soho" for SoHo-Little Italy-Hudson Square."""
    if slug == "bedford-stuyvesant":
        return "bed-stuy"
    parts = (venue_pages.venue_slug(p) for p in area_info(slug)["name"].split("-"))
    return slug if slug in NEIGHBORHOODS else next((p for p in parts if area_aliases().get(p) == [slug]), slug)


def _named_area_slug(e):
    """The neighbourhood page for a venue that gives only a neighbourhood ("Bushwick (Brooklyn, NY)",
    "Williamsburg (RSVP for address)", "TBA - Secret Bushwick Location"), or None. Shows at a secret address
    are placed this way."""
    from venues_geo import _named_borough

    venue = (e.get("venue") or "").lower()
    name = re.split(r"[(,]", venue)[0].strip()
    if _WITHHELD_RE.search(name):
        name = " ".join(w for w in re.findall(r"[a-z0-9'-]*[a-z0-9]", name) if w not in _WITHHELD_FILLER)
    slug = _area_names().get(name)
    if not slug:
        return None
    text = f"{venue} {(e.get('address') or '').lower()}"
    if nyc_geo.outside_nyc_text(text) or _named_borough(text) not in (None, area_info(slug)["borough"]):
        return None   # "Chelsea, MA", or Brooklyn's Chinatown
    return slug


def neighborhood_of(e, geo=None):
    """The hand-drawn neighbourhood an event belongs to: by its pin when it has one, else by the feed's tag."""
    geo = _usable_geo(e, geo)
    if geo is not None:
        return neighborhood_at(geo["lat"], geo["lng"])
    return _tag_slug(e)


def neighborhood_index(dated, days=NEIGHBORHOOD_DAYS):
    """{slug: {"slug", "events", "near"}} for the hand-drawn neighbourhoods (always) and every city area with
    events: the next `days` days, start order. "near" counts events shared with each other area (borders)."""
    from template import listing_sold_out

    event_rank.tag(dated)
    out = {slug: {"slug": slug, "events": [], "near": {}} for slug in NEIGHBORHOODS}
    # Whole days: "the next 7 days" runs to midnight on the last one, so on a Sunday afternoon next Sunday
    # evening's shows are listed too (they used to fall off at this time of day a week out).
    last_day = (datetime.now(EASTERN) + timedelta(days=days)).date()
    for e in seo._upcoming(dated, days=days + 1):
        if e["_time"].date() > last_day:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or listing_sold_out(e):
            continue
        slugs = [s for s in areas_of(e) if area_info(s)]
        for slug in slugs:
            n = out.setdefault(slug, {"slug": slug, "events": [], "near": {}})
            n["events"].append(e)
            for other in slugs:
                if other != slug:
                    n["near"][other] = n["near"].get(other, 0) + 1
    return out


def event_count(n):
    """Distinct events this week: a listing repeated every day counts once."""
    return len(seo._collapse_series(n["events"]))


def is_thin_neighborhood(n):
    return seo.is_thin(n["events"])


def page_events(n):
    """What the page shows: repeating listings once, at most PER_DAY a day. A day over the cap keeps listings
    spread over the whole day (not just the earliest), in start order."""
    by_day = {}
    for e in seo._collapse_series(n["events"]):
        by_day.setdefault(e["_time"].date(), []).append(e)
    out = []
    for evs in by_day.values():
        if len(evs) > PER_DAY:
            step = len(evs) / PER_DAY
            evs = [evs[int(i * step)] for i in range(PER_DAY)]
        out.extend(evs)
    return out


# Category -> (icon, hue). The tile stands in for a photo (most listings don't have one); the hue keeps a
# day of music, comedy and classes easy to scan.
_KINDS = {
    "music": ("music", 265), "clubbing": ("moon", 300), "nightlife": ("moon", 300), "party": ("moon", 300),
    "comedy": ("mic", 20), "theater": ("ticket", 345), "film": ("film", 210), "art": ("palette", 40),
    "books": ("book", 160), "talks": ("book", 160), "tech": ("book", 190), "community": ("people", 150),
    "gaming": ("dice", 230), "sports": ("ball", 120), "outdoors": ("tree", 100), "family": ("balloon", 55),
    "markets": ("bag", 30), "food": ("bag", 30), "dance": ("spark", 320), "dance class": ("spark", 320),
    "experiences": ("spark", 190), "cruises": ("wave", 200),
}
_SPRITE = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
           + "".join(f'<symbol id="i-{k}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
                     f'stroke-linecap="round" stroke-linejoin="round">{v}</symbol>' for k, v in _ICONS.items())
           + "</svg>")
# Filter chip labels for categories whose name isn't what a reader would look for.
_CAT_LABELS = {"clubbing": "Nightlife", "dance class": "Dance classes", "books": "Books", "markets": "Markets",
               "outdoors": "Outdoors", "experiences": "Experiences", "gaming": "Games & trivia"}


def _kind(e):
    return _KINDS.get((e.get("category") or "").lower(), ("calendar", 220))


def _event_id(e):
    import hashlib

    key = f'{e.get("name")}|{e["_time"].isoformat()}|{e.get("venue")}|{e.get("url")}'
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:10]


def _event_json(e):
    """One event of week.json: what the page's script needs to draw the same row as _row."""
    from template import _is_event_free, trusted_end

    t = e["_time"]
    timed = (t.hour or t.minute) and not e.get("_time_unknown")
    icon, hue = _kind(e)
    rec = {"id": _event_id(e), "d": t.date().isoformat(), "t": t.isoformat(),
           "w": t.strftime("%-I:%M") if timed else "", "m": t.strftime("%p") if timed else "",
           "n": e.get("name") or "Event", "u": e.get("url") or "", "v": venue_pages.display_venue(
               e.get("venue") or e.get("_source_venue") or ""), "s": venue_pages.street_line(e),
           "c": (e.get("category") or "").lower(), "k": icon, "h": hue}
    if not e.get("_time_unknown"):
        rec["e"] = int(t.timestamp())
    if "_rank" in e:
        rec["q"] = e["_rank"]
    if _is_event_free(e):
        rec["f"] = 1
    elif e.get("price"):
        rec["p"] = str(e["price"])[:24]
    if timed:
        rec["hr"] = t.hour
        end = trusted_end(e)
        if end and end > t:
            rec["x"] = int(end.timestamp())
    geo = _usable_geo(e)
    if geo:
        rec["ll"] = f'{float(geo["lat"]):.5f},{float(geo["lng"]):.5f}'
    page, page_has_picture = e.get("_event_page") or ("", False)
    for key, val in (("vh", venue_pages.venue_href(e, "")), ("i", e.get("image")), ("a", e.get("_also")),
                     ("pg", page), ("pi", int(page_has_picture)), ("sp", int(bool(page) and e.get("_share_page", False)))):
        if val:
            rec[key] = val
    return rec


# What the page script reads off a row: record key -> attribute. _HOOD_JS's row() has the same list.
_ROW_DATA = (("hr", "hr"), ("ll", "ll"), ("x", "end"), ("pg", "e"), ("pi", "pic"), ("sp", "sp"))


def _row(r, prefix="../../", area=None):
    """One listing: time, optional photo (or crisp typographic layout with subtle category icon when no photo),
    title, venue and street, tags. The page script draws the same markup from week.json (see _HOOD_JS's row()),
    so keep the two in step."""
    url = escape(r["u"] or prefix)
    when = (f'{escape(r["w"])}<small>{escape(r["m"])}</small>' if r["w"] else "All<small>day</small>")
    has_img = bool(r.get("i"))
    img_html = (
        f'<a class="ev-img" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
        f'<svg><use href="#i-{r["k"]}"/></svg>'
        f'<img src="{escape(r["i"])}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
        f'onerror="this.remove()"></a>'
        if has_img else ""
    )
    ico_html = (f'<svg class="ev-ico" aria-hidden="true"><use href="#i-{r["k"]}"/></svg>' if not has_img else "")
    venue = escape(r["v"])
    if r.get("vh") and venue:
        venue = f'<a href="{escape(prefix + r["vh"])}">{venue}</a>'
    where = " · ".join(x for x in (venue, escape(r["s"])) if x)
    tags = ('<span class="tag free">Free</span>' if r.get("f") else
            f'<span class="tag">{escape(r["p"])}</span>' if r.get("p") else "")
    if area:
        tags += f'<span class="tag area">{escape(area)}</span>'
    extra = ico_html + tags + (f'<span class="also">{escape(r["a"])}</span>' if r.get("a") else "")
    data = "".join(f' data-{name}="{escape(str(r[key]))}"' for key, name in _ROW_DATA if key in r)
    no_img = "" if has_img else " data-no-img"
    return (f'<li class="ev"{no_img} data-id="{r["id"]}" data-day="{r["d"]}" data-cat="{escape(r["c"])}"'
            f'{" data-free" if r.get("f") else ""}{data}><time class="ev-t" datetime="{r["t"]}">{when}</time>'
            f'{img_html}'
            f'<div class="ev-b"><h3><a href="{url}" target="_blank" rel="noopener">{escape(r["n"])}</a></h3>'
            + (f'<p class="ev-v">{where}</p>' if where else "")
            + (f'<p class="ev-x">{extra}</p>' if extra else "") + "</div>"
            + comedy_hub.star_html(r["n"], r.get("e"), r["v"], r["u"], r["d"]) + "</li>")


def _standouts_html(rows, prefix="../../"):
    """Top 2-3 ranked distinct-venue picks as an editorial feature strip above the full schedule."""
    if len(rows) < 4:
        return ""
    ranked = sorted(rows, key=lambda r: (-(r.get("q") or 0), r["t"]))
    picks, seen_v, seen_c = [], set(), set()
    for r in ranked:
        if len(picks) >= 3:
            break
        vkey = (r.get("v") or "").lower()
        if vkey and vkey in seen_v:
            continue
        if len(picks) >= 1 and r.get("c") and r["c"] in seen_c and len(ranked) > 6:
            continue
        picks.append(r)
        if vkey:
            seen_v.add(vkey)
        if r.get("c"):
            seen_c.add(r["c"])
    if len(picks) < 2:
        return ""
    cards = []
    for r in picks:
        d = datetime.fromisoformat(r["d"])
        when = f'{d.strftime("%a, %b")} {d.day}' + (f' · {r["w"]} {r["m"]}' if r["w"] else "")
        badge = "Free" if r.get("f") else (r.get("p") or _cat_label(r.get("c") or ""))
        where = " · ".join(x for x in (r.get("v"), r.get("s")) if x)
        url = escape(r["u"] or prefix)
        cards.append(
            f'<article class="st-card" data-ref="{r["id"]}">'
            f'<div class="st-top"><span>{escape(when)}</span><span class="st-badge">{escape(badge)}</span></div>'
            f'<h3><a href="{url}" target="_blank" rel="noopener">{escape(r["n"])}</a></h3>'
            f'<p class="st-foot"><strong>{escape(where)}</strong></p></article>'
        )
    return (f'<section class="hood-standouts" id="hood-standouts" aria-label="Standouts this week">'
            f'<p class="st-eyebrow">Standouts this week</p><div class="st-grid">{"".join(cards)}</div></section>')


def _day_sections(rows):
    out, cur, items = [], None, []

    def flush():
        if items:
            d = datetime.fromisoformat(cur)
            out.append(f'<section class="day" data-day="{cur}"><h2>{d.strftime("%A")}<span>{d.strftime("%B")} {d.day}</span>'
                       f'</h2><ul class="evs">{"".join(items)}</ul></section>')

    for r in rows:
        if r["d"] != cur:
            flush()
            cur, items = r["d"], []
        items.append(_row(r))
    flush()
    return "\n".join(out)


def _without_covered(slug, picks):
    """picks less the areas a combined page ("Prospect Heights & Prospect Park") already covers, whether that is
    this page or another pick. Only whole names joined by "&" count: Harlem isn't part of East Harlem, and the
    city's hyphenated areas ("Upper West Side-Lincoln Square") sit beside their namesake, not around it."""
    covered = set()
    for s in [slug, *picks]:
        parts = area_info(s)["name"].split(" & ")
        if len(parts) > 1:
            covered.update(parts)
    return [s for s in picks if area_info(s)["name"] not in covered]


def neighbors_of(slug, hoods, limit=6):
    """The neighbourhoods offered as "add nearby" chips: those sharing a border with this one (the city's
    outlines; nyc_geo.adjacent_areas) or a listed event with it, busiest first."""
    names = {venue_pages.venue_slug(n): n for n in nyc_geo.neighborhood_boroughs()}
    touching = {venue_pages.venue_slug(o) for o in nyc_geo.adjacent_areas().get(names.get(slug), ())}
    touching |= set(hoods.get(slug, {}).get("near", {}))
    picks = sorted((s for s in touching if s != slug and s in hoods and area_info(s) and _listed(s, hoods)),
                   key=lambda s: (-event_count(hoods[s]), s))
    return _without_covered(slug, picks)[:limit]


def page_rows(n):
    """page_events as week.json records (worked out once: the page and its week.json both use them)."""
    if "_rows" not in n:
        n["_rows"] = [_event_json(e) for e in page_events(n)]
    return n["_rows"]


def _venue_strip(n, limit=8, width=105):
    """The places with the most listings here this week, as one line of links to their pages. Only places with a venue
    page (e["_venue_slug"], see venue_pages.venue_index), and as many as fit the line (`width` characters); left out
    when there are fewer than three."""
    from venues_geo import _pin_of

    counts, names = {}, {}
    for e in seo._collapse_series(n["events"]):
        slug, pin = e.get("_venue_slug"), _pin_of(e)
        if slug and pin:
            counts[slug] = counts.get(slug, 0) + 1
            names[slug] = pin[0]
    top, left = [], width
    for s in sorted(counts, key=lambda s: (-counts[s], names[s])):
        if len(top) < limit and len(names[s]) <= left:
            top.append(s)
            left -= len(names[s]) + 3
    if len(top) < 3:
        return ""
    links = " · ".join(f'<a href="../../venues/{s}/">{escape(names[s])}</a>' for s in top)
    return f'<p class="hood-venues" data-fade aria-label="Venues here">{links}</p>'


def _top_categories(rows, limit=5):
    counts = {}
    for r in rows:
        if r["c"]:
            counts[r["c"]] = counts.get(r["c"], 0) + 1
    return [c for c, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n >= 2][:limit]


_HOOD_CSS = """
  main { max-width:960px; }
  #hood {
    --hood-accent: var(--hood-accent-d, var(--accent));
    --hood-radius: 3px;
    --hood-display: "Fraunces","Iowan Old Style",Georgia,serif;
    --hood-mono: "JetBrains Mono",ui-monospace,Menlo,Consolas,monospace;
    --hood-rule: color-mix(in srgb, var(--fg) 72%, transparent);
  }
  [data-theme="light"] #hood {
    --hood-accent: var(--hood-accent-l, var(--accent));
  }
  #hood[data-arch="stage"] { --hood-display: "Syne",-apple-system,sans-serif; --hood-radius: 2px; }
  #hood[data-arch="broadsheet"] { --hood-display: "Fraunces","Iowan Old Style",Georgia,serif; --hood-radius: 3px; }
  #hood[data-arch="waterfront"] { --hood-display: "Instrument Serif","Iowan Old Style",Georgia,serif; --hood-radius: 6px; }
  #hood[data-arch="zine"] { --hood-display: "Archivo Black",-apple-system,sans-serif; --hood-radius: 0px; }
  #hood [hidden] { display:none !important; }

  .hood-hero { padding:24px 0 22px; border-bottom:2px solid var(--hood-rule); }
  #hood[data-arch="broadsheet"] .hood-hero { border-bottom:3px double var(--hood-rule); }
  #hood[data-arch="waterfront"] .hood-hero { border-bottom:1px dashed var(--hood-rule); }
  #hood.is-combo .hood-hero { border-bottom:0; padding-bottom:18px; }
  .combo-rule { height:4px; width:100%; margin:0 0 14px; border-radius:1px; }

  .hood-hero-grid { display:grid; grid-template-columns:minmax(0,1.38fr) minmax(220px,.82fr); gap:24px; align-items:center; }
  .hood-hero-grid.no-map { grid-template-columns:1fr; }
  .hood-top { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin:0 0 12px; }
  .hood-crumb { font-family:var(--hood-mono); font-size:11.5px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); margin:0; }
  .hood-crumb a { color:var(--muted); text-decoration:none; } .hood-crumb a:hover { color:var(--fg); }
  .hood-kicker { display:flex; flex-wrap:wrap; align-items:center; gap:8px 10px; margin:0 0 10px;
    font-family:var(--hood-mono); font-size:11.5px; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); }
  .mta-row { display:inline-flex; gap:4px; align-items:center; }
  .mta { width:19px; height:19px; border-radius:50%; display:inline-flex; align-items:center; justify-content:center;
    font-family:"Helvetica Neue",Helvetica,Arial,sans-serif; font-weight:700; font-size:11px; line-height:1; }

  .hood-hero h1 { margin:0; font-weight:400; line-height:1.02; }
  .hood-hero h1 .pre, .hood-hero h1 .post { display:block; font-family:var(--hood-mono); font-size:11.5px;
    letter-spacing:.07em; text-transform:uppercase; color:var(--muted); }
  .hood-hero h1 .pre { margin-bottom:6px; } .hood-hero h1 .post { margin-top:8px; }
  .hood-hero h1 .name { display:block; font-family:var(--hood-display); font-weight:700;
    font-size:clamp(32px,4.5vw,50px); letter-spacing:-.02em; line-height:.98; }
  #hood[data-arch="waterfront"] .hood-hero h1 .name { font-weight:400; font-size:clamp(38px,5.2vw,58px); letter-spacing:-.01em; }
  #hood[data-arch="zine"] .hood-hero h1 .name { text-transform:uppercase; font-size:clamp(28px,4.2vw,44px); letter-spacing:-.015em; }
  .hood-deck { margin:12px 0 0; font-size:15px; color:var(--muted); max-width:54ch; line-height:1.5; }
  .hood-meta { color:var(--muted); font-family:var(--hood-mono); font-size:12px; margin:12px 0 0; }
  .hood-meta a { color:var(--hood-accent); text-decoration:none; border-bottom:1px solid color-mix(in srgb, var(--hood-accent) 45%, transparent); }
  .hood-venues { margin:12px 0 0; font-size:13.5px; line-height:1.8; color:var(--muted); }
  .hood-venues a { color:var(--fg); text-decoration:none; border-bottom:1px solid var(--border); }
  .hood-venues a:hover { color:var(--hood-accent); border-color:var(--hood-accent); }

  .hood-map-card { background:var(--card); border:1px solid var(--border); border-radius:var(--hood-radius); padding:12px;
    display:flex; flex-direction:column; gap:6px; }
  #hood[data-arch="zine"] .hood-map-card { border:2px solid var(--hood-rule); box-shadow:4px 4px 0 var(--hood-accent); }
  .hood-svg { width:100%; height:176px; display:block; }
  .hood-map-cap { display:flex; justify-content:space-between; gap:8px; font-family:var(--hood-mono);
    font-size:10.5px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }

  .hood-near { padding:12px 0; border-bottom:1px solid var(--border); }
  #hood .hood-near .lbl { margin-left:0; }
  .mix-add { display:contents; }
  .mix-add input { font:inherit; font-size:14px; box-sizing:border-box; height:34px; width:220px; padding:0 6px;
    border:0; border-bottom:1px dashed var(--hood-rule); border-radius:0; background:transparent; color:var(--fg); outline:none; }
  .mix-add input:focus { border-bottom-style:solid; border-bottom-color:var(--hood-accent); }
  .mix-row .chip span { white-space:nowrap; }
  .mix-note { margin:8px 0 0; font-size:14px; color:var(--muted); } .mix-note:empty { display:none; }

  /* Combined territory pulse bar */
  .pulse-wrap { margin:14px 0 4px; padding:12px 14px; background:var(--card); border:1px solid var(--border); border-radius:var(--hood-radius); }
  .pulse-top { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px; }
  .pulse-bar { display:flex; height:9px; border-radius:2px; overflow:hidden; gap:2px; margin-bottom:8px; }
  .pulse-seg { height:100%; cursor:pointer; transition:opacity .15s ease; }
  .pulse-seg:hover { opacity:.8; }
  .pulse-legend { display:flex; flex-wrap:wrap; gap:8px 16px; font-family:var(--hood-mono); font-size:12px; }
  .pulse-key { background:none; border:0; padding:2px 0; font:inherit; color:var(--fg); cursor:pointer;
    display:inline-flex; align-items:center; gap:6px; border-bottom:2px solid transparent; }
  .pulse-key.active { border-bottom-color:var(--fg); font-weight:600; }
  .pulse-swatch { width:9px; height:9px; border-radius:2px; display:inline-block; }
  .split-toggle { display:inline-flex; border:1px solid var(--border); border-radius:var(--hood-radius); overflow:hidden; }
  .split-toggle button { border:0; background:transparent; color:var(--muted); padding:3px 9px; font:inherit; font-size:12px; cursor:pointer; }
  .split-toggle button.active { background:var(--fg); color:var(--bg); font-weight:600; }
  .split-cols { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:26px; margin-top:20px; }
  .split-col-head { display:flex; align-items:baseline; justify-content:space-between; padding-bottom:6px;
    border-bottom:3px solid var(--col-accent, var(--hood-accent)); margin-bottom:6px; }
  .split-col-head h2 { margin:0; font-family:var(--hood-display); font-size:21px; font-weight:600; }
  .split-col-head span { font-family:var(--hood-mono); font-size:11px; color:var(--muted); text-transform:uppercase; }

  /* Editorial filter bar (no pill-soup) */
  .hood-bar { display:none; } .hood-js .hood-bar { display:block; }
  .hood-bar { position:sticky; top:0; z-index:5; background:var(--bg); padding:10px 0 0; margin:0; border-bottom:1px solid var(--border); }
  .hood-find { padding-bottom:10px; }
  .hood-find input, .hood-find select { font:inherit; font-size:14px; box-sizing:border-box; height:34px; padding:0 8px;
    border:0; border-bottom:1px solid var(--border); border-radius:0; background:transparent; color:var(--fg); outline:none; }
  .hood-find input:focus, .hood-find select:focus { border-bottom-color:var(--hood-accent); }
  .hood-find input { flex:1 1 0; min-width:0; } .hood-find select { flex:0 0 auto; cursor:pointer; }
  .hood-find .chip { flex:0 0 auto; min-height:34px; padding:0 12px; font-size:13px; }
  .hood-find [aria-pressed="true"], .hood-find select.on { background:var(--fg); color:var(--bg); border-color:var(--fg); }

  .hood-map { margin:14px 0 0; } .hood-map p { margin:6px 0 0; font-size:13px; color:var(--muted); }
  #hood-map { position:relative; z-index:0; height:380px; border:1px solid var(--border); border-radius:var(--hood-radius); overflow:hidden; background:var(--card); }
  html:not([data-theme="light"]) #hood-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  #hood-map .leaflet-popup-content-wrapper, #hood-map .leaflet-popup-tip { background:var(--card); color:var(--fg); }
  #hood-map .leaflet-popup-content { margin:12px 14px; font-size:13px; }
  .pin-list { list-style:none; margin:4px 0 0; padding:0; }
  .pin-list button { display:block; width:100%; padding:7px 0; border:0; background:none; color:var(--fg); font:inherit; line-height:1.35; text-align:left; cursor:pointer; }
  .pin-list button:hover { color:var(--hood-accent); } .pin-list span { color:var(--muted); }

  #hood .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  #hood .hood-chips { gap:6px 16px; align-items:baseline; }
  #hood .lbl { font-family:var(--hood-mono); font-size:11px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:0 2px 0 4px; white-space:nowrap; }
  .chip { display:inline-flex; align-items:center; gap:6px; padding:5px 10px; border-radius:var(--hood-radius); font:inherit;
    font-size:13px; line-height:1.2; border:1px solid var(--border); background:transparent; color:var(--fg);
    cursor:pointer; text-decoration:none; white-space:nowrap; }
  .chip:hover { border-color:var(--hood-accent); color:var(--hood-accent); }
  .chip span { color:var(--muted); font-size:12px; }
  .chip.here { background:var(--fg); color:var(--bg); border-color:var(--fg); cursor:default; }
  .chip.near { border-style:dashed; border-color:var(--hood-rule); }
  .chip.near[aria-pressed="true"] { background:var(--chip-accent, var(--hood-accent));
    border-style:solid; border-color:var(--chip-accent, var(--hood-accent)); color:#fff; }
  .chip.near[aria-pressed="true"] span { color:rgba(255,255,255,.85); }

  /* Day tabs & category text buttons inside .hood-chips */
  .hood-chips .chip.f[data-k="day"] { border:0; border-bottom:2px solid transparent; border-radius:0;
    padding:4px 0 10px; margin-bottom:-1px; color:var(--muted); font-weight:500; }
  .hood-chips .chip.f[data-k="day"]:hover { color:var(--fg); }
  .hood-chips .chip.f[data-k="day"][aria-pressed="true"] { color:var(--fg); border-bottom-color:var(--hood-accent); font-weight:600; background:none; }
  .hood-chips .chip.f:not([data-k="day"]) { border:0; border-radius:0; padding:4px 0 10px; color:var(--muted); font-size:13px; }
  .hood-chips .chip.f:not([data-k="day"]):hover { color:var(--fg); }
  .hood-chips .chip.f:not([data-k="day"])[aria-pressed="true"] { background:none; color:var(--hood-accent);
    font-weight:600; text-decoration:underline; text-underline-offset:4px; }

  .hood-search { margin-left:auto; }
  .hood-search input { font:inherit; font-size:13px; padding:4px 4px; border:0; border-bottom:1px solid var(--border);
    border-radius:0; width:185px; background:transparent; color:var(--fg); outline:none; }
  .hood-search input:focus { border-bottom-color:var(--hood-accent); }
  .js-only { display:none !important; } .hood-js .js-only { display:flex !important; }
  .hood-count { font-family:var(--hood-mono); font-size:12px; color:var(--muted); margin:12px 0 0; }
  .hood-clear { padding:4px 0; border:0; background:none; color:var(--hood-accent); font:inherit; cursor:pointer; text-decoration:underline; }
  .hood-count .hood-clear { margin-left:6px; }

  /* Standouts strip */
  .hood-standouts { margin:22px 0 6px; }
  .st-eyebrow { font-family:var(--hood-mono); font-size:11px; letter-spacing:.08em; text-transform:uppercase;
    color:var(--hood-accent); font-weight:600; margin:0 0 10px; }
  .st-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; }
  .st-card { background:var(--card); border:1px solid var(--border); border-top:3px solid var(--hood-accent);
    border-radius:var(--hood-radius); padding:13px 15px; display:flex; flex-direction:column; gap:5px; cursor:pointer; }
  .st-top { display:flex; justify-content:space-between; gap:8px; font-family:var(--hood-mono); font-size:11px; color:var(--muted); }
  .st-badge { color:var(--hood-accent); font-weight:600; }
  .st-card h3 { margin:2px 0 4px; font-family:var(--hood-display); font-size:18px; line-height:1.18; font-weight:600; }
  #hood[data-arch="waterfront"] .st-card h3 { font-size:21px; font-weight:400; }
  #hood[data-arch="zine"] .st-card h3 { font-size:16px; }
  .st-card h3 a { color:var(--fg); text-decoration:none; } .st-card h3 a:hover { text-decoration:underline; }
  .st-foot { margin:auto 0 0; padding-top:8px; border-top:1px solid var(--border); font-size:12.5px; color:var(--muted); }
  .st-foot strong { color:var(--fg); font-weight:500; }

  /* Day schedule & rows */
  .day h2 { font-family:var(--hood-display); font-weight:600; font-size:23px; margin:30px 0 0; padding-bottom:7px;
    border-bottom:1.5px solid var(--hood-rule); display:flex; justify-content:space-between; align-items:baseline; gap:10px; }
  .day h2 span { font-family:var(--hood-mono); font-size:11.5px; font-weight:400; color:var(--muted); text-transform:uppercase; }
  .evs { list-style:none; margin:0; padding:0; }
  .ev { position:relative; cursor:pointer; display:grid; grid-template-columns:64px 58px minmax(0,1fr) 40px; gap:14px;
    align-items:start; padding:13px 0; border-bottom:1px solid var(--border); }
  .ev[data-no-img] { grid-template-columns:64px minmax(0,1fr) 40px; }
  .ev.has-stripe { padding-left:13px; }
  .ev.has-stripe::before { content:""; position:absolute; left:0; top:11px; bottom:11px; width:3px;
    background:var(--row-accent, var(--hood-accent)); border-radius:1px; }
  .ev-t { font-family:var(--hood-mono); font-size:13px; font-weight:500; font-variant-numeric:tabular-nums; padding-top:2px; }
  .ev-t small { display:block; font-size:10.5px; font-weight:400; color:var(--muted); text-transform:uppercase; }
  .ev-img { position:relative; width:58px; height:58px; border-radius:var(--hood-radius); overflow:hidden; display:flex;
    align-items:center; justify-content:center; background:var(--card); border:1px solid var(--border); color:var(--muted); }
  .ev-img svg { width:20px; height:20px; opacity:.55; }
  .ev-img img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .ev-ico { width:13px; height:13px; color:var(--muted); flex:none; opacity:.7; }
  .ev-b h3 { margin:0; font-size:15.5px; font-weight:600; line-height:1.3; }
  .ev-b h3 a { color:var(--fg); text-decoration:none; } .ev-b h3 a:hover { text-decoration:underline; }
  .ev-v { margin:3px 0 0; font-size:13.5px; color:var(--muted); }
  .ev-v a { color:var(--fg); text-decoration:none; border-bottom:1px solid var(--border); }
  .ev-x { margin:5px 0 0; font-family:var(--hood-mono); font-size:11.5px; color:var(--muted); display:flex; flex-wrap:wrap; gap:6px 8px; align-items:center; }
  .tag { padding:1px 6px; border-radius:var(--hood-radius); background:transparent; border:1px solid var(--border); color:var(--fg); }
  .tag.free { border-color:transparent; background:color-mix(in srgb, var(--hood-accent) 14%, transparent); color:var(--hood-accent); font-weight:600; }
  .ev-x .also { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; color:var(--muted); }
  .tag.area { border-color:color-mix(in srgb, var(--row-accent, var(--hood-accent)) 45%, transparent); color:var(--row-accent, var(--hood-accent)); }
  .tag.border-tag { border-style:dashed; border-color:var(--hood-rule); color:var(--fg); }
  .hood-empty { margin:0; padding:20px 0; color:var(--muted); }
  .hood-about { margin:36px 0 0; color:var(--muted); font-size:14px; }
  .hood-about summary { cursor:pointer; color:var(--fg); }
  .hood-about p { max-width:680px; }
  .nearby { margin-top:36px; }
  .nearby h2 { font-family:var(--hood-display); font-size:20px; margin:0 0 14px; }
  .nearby ul { list-style:none; padding:0; }
  .nearby li a { display:inline-block; }
  @media (max-width:760px) {
    .hood-hero-grid { grid-template-columns:1fr; gap:16px; }
    .hood-svg { height:136px; }
    .split-cols { grid-template-columns:1fr; }
    .nearby li a { padding:11px 14px; }
  }
  .nearby p { margin:14px 0 0; font-size:14px; } .nearby p a { color:var(--hood-accent); text-decoration:none; }
  .rd-open { margin:14px 0 0; }
  #hood-reddit { margin:12px 0 0; padding:16px; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); font-size:14px; }
  #hood-reddit h2 { margin:0 0 4px; font-size:17px; } #hood-reddit p { margin:0 0 12px; color:var(--muted); }
  #hood-reddit p:last-child { margin:10px 0 0; }
  #hood-reddit select, #hood-reddit .rd-f input, #hood-reddit textarea { font:inherit; font-size:16px; color:var(--fg); background:var(--bg);
    border:1px solid var(--border); border-radius:var(--hood-radius); padding:6px 8px; }
  #hood-reddit .rd-f { display:block; margin:0 0 10px; color:var(--muted); font-size:13px; }
  #hood-reddit .rd-f input, #hood-reddit textarea { display:block; box-sizing:border-box; width:100%; margin-top:4px; }
  #hood-reddit textarea { font:13px/1.45 ui-monospace,Menlo,Consolas,monospace; resize:vertical; }
  #hood-reddit .chip.here { cursor:pointer; } #hood-reddit .chip:disabled { opacity:.5; cursor:default; }
  .rd-row { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:0 0 10px; }
  #hood-reddit .rd-slide span { color:var(--fg); font-size:14px; } #hood-reddit .rd-slide b { margin-left:6px; }
  #hood-reddit .rd-slide input { padding:0; height:28px; border:0; background:none; accent-color:var(--hood-accent); cursor:pointer; }
  #hood-reddit .rd-chars { margin:-4px 0 12px; font-size:13px; font-variant-numeric:tabular-nums; }
  #hood-reddit .rd-chars.over { color:#e5484d; font-weight:600; }
  .rd-check { display:flex; gap:8px; align-items:center; margin:0 0 12px; }
  .rd-on .ev { grid-template-columns:24px 64px 58px minmax(0,1fr) 40px; }
  .rd-on .ev[data-no-img] { grid-template-columns:24px 64px minmax(0,1fr) 40px; }
  .ev-pick { width:20px; height:20px; margin:3px 0 0; accent-color:var(--hood-accent); }
  @media (max-width:640px) {
    .ev { grid-template-columns:50px 48px minmax(0,1fr) 40px; gap:10px; }
    .ev[data-no-img] { grid-template-columns:50px minmax(0,1fr) 40px; }
    .rd-on .ev { grid-template-columns:22px 50px 48px minmax(0,1fr) 40px; }
    .rd-on .ev[data-no-img] { grid-template-columns:22px 50px minmax(0,1fr) 40px; }
    .ev-img { width:48px; height:48px; }
    .hood-search input { width:150px; }
    #hood .row { flex-wrap:nowrap; } #hood .mix-row { flex-wrap:wrap; }
    .mix-row .chip { min-height:42px; max-width:100%; white-space:normal; text-align:left; } .mix-add input { height:42px; font-size:16px; flex:1 1 180px; }
    .hood-js .hood-bar { display:contents; }
    .hood-find { position:sticky; top:0; z-index:5; background:var(--bg); padding:8px 0; margin:4px 0 0; }
    .hood-find input, .hood-find select { height:42px; font-size:16px; } .hood-find select { width:116px; padding:0 6px; }
    .hood-find .chip { min-height:42px; }
    .hood-chips { padding:2px 0 0; border-bottom:1px solid var(--border); }
    #hood-map { height:300px; } .pin-list button { padding:11px 0; }
    .ev-v, .ev-x { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .ev-x { flex-wrap:nowrap; } .ev-x .tag { flex:0 0 auto; } .ev-x .also { min-width:0; overflow:hidden; text-overflow:ellipsis; }
    #hood [data-fade] { overflow-x:auto; white-space:nowrap; scrollbar-width:none; }
    #hood [data-fade]::-webkit-scrollbar { display:none; }
    #hood [data-fade].more { -webkit-mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); }
  }
""" + event_panel.CSS + "  .ev-panel .ev-where a { color:var(--hood-accent, var(--accent)); }\n"

# The page works without this (rows, links to the nearby pages); with it the nearby chips add those areas'
# events to the list in place (from their week.json), and the day and category chips filter.
_HOOD_JS = r"""<script>
(function(){
var root=document.getElementById('hood'); if(!root) return;
document.documentElement.classList.add('hood-js');
var me=root.getAttribute('data-slug'), base=root.getAttribute('data-base');
var list=document.getElementById('hood-list'), countEl=document.getElementById('hood-count');
var serverHTML=list.innerHTML, on=[], day='week', cat='', free=false, words=[], hours='', cache={}, names={}, rd=null;
var find=document.getElementById('hood-find'), hourSel=document.getElementById('hood-hours'), clears=document.querySelectorAll('.hood-clear');
var mapBox=document.getElementById('hood-map'), mapBtn=document.getElementById('hood-map-btn'), mapNote=document.getElementById('hood-map-note'), map=null, pins=null, panel=null;
var heroMap=document.getElementById('hood-hero-map'), serverMapHTML=heroMap?heroMap.innerHTML:'', comboRule=document.getElementById('hood-combo-rule'), pulseEl=document.getElementById('hood-pulse'), standoutsEl=document.getElementById('hood-standouts');
var short={}, home=location.pathname, drawn=0, shapes=null, shapesReq=null, focusArea='', splitView=false, lastRows=[];
document.querySelectorAll('.chip.near').forEach(function(a){var s=a.getAttribute('data-slug'); names[s]=a.getAttribute('data-name'); short[s]=a.getAttribute('data-short');});
// The combined page (/neighborhoods/soho+fidi/) has no area of its own: me is '' and its areas are all in `on`
var mixData=document.getElementById('mix-areas'), mix=mixData?JSON.parse(mixData.textContent):null, edited=false;
if(mix) Object.keys(mix.areas).forEach(function(s){names[s]=mix.areas[s][0]; short[s]=mix.areas[s][1];});
function slugs(){return me?[me].concat(on):on.slice();}
function label(s){return s===me?'':names[s];}
function placeNames(){return slugs().map(function(s){return s===me?root.getAttribute('data-name'):names[s];});}
function joined(a){return a.length>1?a.slice(0,-1).join(', ')+' and '+a[a.length-1]:a[0]||'';}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function isLight(){return document.documentElement.getAttribute('data-theme')==='light';}
function today(){return new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York'}).format(new Date());}
function iso(d){return d.toISOString().slice(0,10);}
function weekend(){var t=today(),d=new Date(t+'T12:00:00Z'),out={},n=0;
  for(var i=0;i<8;i++){var w=d.getUTCDay(); if(w===5||w===6||w===0){out[iso(d)]=1;n++;} else if(n&&w===1) break; d.setUTCDate(d.getUTCDate()+1);} return out;}
function areaColor(slug){
  if(shapes&&shapes.hoods&&shapes.hoods[slug]) return shapes.hoods[slug].a[isLight()?0:1];
  return getComputedStyle(root).getPropertyValue('--hood-accent').trim()||'#2D6A4F';
}
function areaShort(slug){
  if(shapes&&shapes.hoods&&shapes.hoods[slug]) return shapes.hoods[slug].s;
  return slug===me?(root.getAttribute('data-short')||root.getAttribute('data-name')):names[slug]||slug;
}
function loadShapes(){
  if(shapes) return Promise.resolve(shapes);
  if(!shapesReq) shapesReq=fetch('../shapes.json').then(function(r){return r.ok?r.json():null;}).then(function(d){shapes=d; return d;}).catch(function(){return null;});
  return shapesReq;
}
function row(r,area,opts){
  opts=opts||{};
  var url=esc(r.u||base), when=r.w?esc(r.w)+'<small>'+esc(r.m)+'</small>':'All<small>day</small>';
  var hasImg=!!r.i;
  var imgHtml=hasImg?'<a class="ev-img" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><svg><use href="#i-'+r.k+'"/></svg><img src="'+esc(r.i)+'" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()"></a>':'';
  var icoHtml=hasImg?'':'<svg class="ev-ico" aria-hidden="true"><use href="#i-'+r.k+'"/></svg>';
  var v=esc(r.v); if(r.vh&&v) v='<a href="'+esc(base+r.vh)+'">'+v+'</a>';
  var where=[v,esc(r.s)].filter(Boolean).join(' · ');
  var tags=r.f?'<span class="tag free">Free</span>':(r.p?'<span class="tag">'+esc(r.p)+'</span>':'');
  if(opts.border) tags+='<span class="tag border-tag">On border</span>';
  if(area) tags+='<span class="tag area">'+esc(area)+'</span>';
  var extra=icoHtml+tags+(r.a?'<span class="also">'+esc(r.a)+'</span>':'');
  var data=[['hr','hr'],['ll','ll'],['x','end'],['pg','e'],['pi','pic'],['sp','sp']].map(function(k){return k[0] in r?' data-'+k[1]+'="'+esc(r[k[0]])+'"':'';}).join('');
  var cls='ev'+(opts.stripe?' has-stripe':'');
  var noImg=hasImg?'':' data-no-img';
  var st=opts.accent?' style="--row-accent:'+esc(opts.accent)+'"':'';
  var areaAttr=opts.slug?' data-area-slug="'+esc(opts.slug)+'"':'';
  var bAttr=opts.border?' data-border="1"':'';
  return '<li class="'+cls+'"'+noImg+' data-id="'+r.id+'" data-day="'+r.d+'" data-cat="'+esc(r.c)+'"'+(r.f?' data-free':'')+areaAttr+bAttr+data+st+'><time class="ev-t" datetime="'+r.t+'">'+when+'</time>'
   +imgHtml+'<div class="ev-b"><h3><a href="'+url+'" target="_blank" rel="noopener">'+esc(r.n)+'</a></h3>'
   +(where?'<p class="ev-v">'+where+'</p>':'')+(extra?'<p class="ev-x">'+extra+'</p>':'')+'</div>'
   +'<button type="button" class="ev-star" data-star="'+esc(JSON.stringify([r.n,r.e||0,r.v||'',r.u||'',r.d]))+'" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button></li>';
}
function load(slug){
  if(!cache[slug]) cache[slug]=fetch('../'+slug+'/week.json').then(function(r){return r.ok?r.json():[];}).catch(function(){return [];});
  return cache[slug];
}
// Search: every word typed has to start a word of the listing (title, place, street, category, area), accents aside
function plain(s){return (String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g))||[];}
function matches(li){
  if(!words.length) return true;
  if(!li._t) li._t=' '+plain(li.querySelector('.ev-b').textContent+' '+li.getAttribute('data-cat')).join(' ');
  return words.every(function(w){return li._t.indexOf(' '+w)>=0;});
}
// Morning to noon, afternoon to 5, evening to 9, late until 6 AM: the start times on the home page's buttons
function partOf(h){return h<6||h>=21?'late':h<12?'morning':h<17?'afternoon':'evening';}
function inHours(li){var h=li.getAttribute('data-hr'); return !hours||(h!==null&&partOf(+h)===hours);}
function areAdjacent(want){
  if(!shapes||!shapes.hoods||want.length<2) return true;
  var boxes=want.map(function(s){
    var h=shapes.hoods[s]; if(!h||!h.p) return null;
    var x0=999,y0=999,x1=-999,y1=-999;
    h.p.forEach(function(r){r.forEach(function(p){if(p[0]<x0)x0=p[0];if(p[0]>x1)x1=p[0];if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];});});
    return [x0,y0,x1,y1];
  }).filter(Boolean);
  if(boxes.length<2) return true;
  for(var i=0;i<boxes.length;i++){
    var ok=false;
    for(var j=0;j<boxes.length;j++){
      if(i===j) continue;
      if(boxes[i][0]<=boxes[j][2]+0.012&&boxes[i][2]>=boxes[j][0]-0.012&&boxes[i][1]<=boxes[j][3]+0.012&&boxes[i][3]>=boxes[j][1]-0.012) ok=true;
    }
    if(!ok) return false;
  }
  return true;
}
function centroid(polys){
  var sx=0,sy=0,n=0;
  polys.forEach(function(r){r.forEach(function(p){sx+=p[0];sy+=p[1];n++;});});
  return n?[sx/n,sy/n]:[-73.95,40.72];
}
function renderComboSVG(want){
  if(!heroMap||!shapes||!shapes.hoods) return;
  var active=want.filter(function(s){return shapes.hoods[s]&&shapes.hoods[s].p;});
  if(!active.length){heroMap.hidden=true; return;}
  heroMap.hidden=false;
  var W=300,H=176,PAD=14,adj=areAdjacent(active);
  var x0=999,y0=999,x1=-999,y1=-999;
  function exp(r){r.forEach(function(p){if(p[0]<x0)x0=p[0];if(p[0]>x1)x1=p[0];if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];});}
  if(!adj&&shapes.boroughs){
    var hasSI=active.some(function(s){return shapes.hoods[s].b==='staten_island';});
    ['manhattan','brooklyn','queens','bronx'].concat(hasSI?['staten_island']:[]).forEach(function(b){(shapes.boroughs[b]||[]).forEach(exp);});
  } else {
    active.forEach(function(s){shapes.hoods[s].p.forEach(exp);});
  }
  var cosLat=Math.cos(((y0+y1)/2)*Math.PI/180), dx=Math.max((x1-x0)*cosLat,0.004), dy=Math.max(y1-y0,0.004);
  var sc=Math.min((W-PAD*2)/dx,(H-PAD*2)/dy), ox=(W-dx*sc)/2, oy=(H-dy*sc)/2;
  function proj(p){return [(ox+(p[0]-x0)*cosLat*sc).toFixed(1),(H-oy-(p[1]-y0)*sc).toFixed(1)];}
  function pathOf(r){return 'M'+r.map(function(p){return proj(p).join(',');}).join('L')+'Z';}
  var svg='<svg class="hood-svg" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="Combined neighborhoods map">';
  if(!adj&&shapes.boroughs){
    Object.keys(shapes.boroughs).forEach(function(b){shapes.boroughs[b].forEach(function(r){
      svg+='<path d="'+pathOf(r)+'" fill="currentColor" fill-opacity=".06" stroke="currentColor" stroke-opacity=".15" stroke-width=".7"/>';
    });});
    var pts=active.map(function(s){return proj(centroid(shapes.hoods[s].p));});
    for(var i=0;i<pts.length-1;i++) svg+='<line x1="'+pts[i][0]+'" y1="'+pts[i][1]+'" x2="'+pts[i+1][0]+'" y2="'+pts[i+1][1]+'" stroke="currentColor" stroke-opacity=".42" stroke-width="1.4" stroke-dasharray="3 4"/>';
  }
  active.forEach(function(s){
    var col=areaColor(s), dim=focusArea&&focusArea!==s&&focusArea!=='border';
    shapes.hoods[s].p.forEach(function(r){
      svg+='<path d="'+pathOf(r)+'" fill="'+col+'" fill-opacity="'+(dim?'.06':'.18')+'" stroke="'+col+'" stroke-width="'+(adj?'2':'1.5')+'" stroke-linejoin="round" style="cursor:pointer" data-map-area="'+esc(s)+'"/>';
    });
  });
  var seenPts={}, pinN=0;
  list.querySelectorAll('.ev:not([hidden])').forEach(function(li){
    var ll=li.getAttribute('data-ll'); if(!ll) return;
    var parts=ll.split(',').map(Number), key=parts[0].toFixed(4)+','+parts[1].toFixed(4);
    if(seenPts[key]) return; seenPts[key]=1; pinN++;
    var pt=proj([parts[1],parts[0]]), s=li.getAttribute('data-area-slug')||active[0];
    var col=li.hasAttribute('data-border')?'var(--fg)':areaColor(s);
    svg+='<circle cx="'+pt[0]+'" cy="'+pt[1]+'" r="3" fill="'+col+'" stroke="var(--bg)" stroke-width="1"/>';
  });
  if(active.length>1){
    active.forEach(function(s){
      var pt=proj(centroid(shapes.hoods[s].p));
      svg+='<text x="'+pt[0]+'" y="'+pt[1]+'" text-anchor="middle" font-family="JetBrains Mono,monospace" font-size="8.5" font-weight="600" fill="var(--fg)" style="pointer-events:none;text-shadow:0 1px 3px var(--bg),0 -1px 3px var(--bg)">'+esc(areaShort(s).toUpperCase())+'</text>';
    });
  }
  svg+='</svg><div class="hood-map-cap"><span>'+(active.length>1?(adj?'Stitched neighborhoods':'Cross-city corridor'):'Neighborhood footprint')+'</span><span>'+pinN+' venue'+(pinN===1?'':'s')+' mapped</span></div>';
  heroMap.innerHTML=svg;
  heroMap.querySelectorAll('[data-map-area]').forEach(function(p){
    p.addEventListener('click',function(){
      if(active.length<2) return;
      var s=p.getAttribute('data-map-area');
      focusArea=focusArea===s?'':s;
      renderPulse(active); apply();
    });
  });
}
function renderPulse(want){
  if(!pulseEl) return;
  if(want.length<2){pulseEl.hidden=true; pulseEl.innerHTML=''; return;}
  var counts={}, borderN=0, total=lastRows.length;
  want.forEach(function(s){counts[s]=0;});
  lastRows.forEach(function(x){if(x[2]) borderN++; else counts[x[1]]=(counts[x[1]]||0)+1;});
  var toggle=want.length===2?'<div class="split-toggle"><button type="button" data-split="0" class="'+(splitView?'':'active')+'">Unified</button><button type="button" data-split="1" class="'+(splitView?'active':'')+'">Side by side</button></div>':'';
  var segs=want.map(function(s){return '<div class="pulse-seg" data-focus="'+esc(s)+'" style="flex:'+Math.max(counts[s],0.3)+';background:'+areaColor(s)+'" title="'+esc(areaShort(s))+': '+counts[s]+'"></div>';}).join('')
    +(borderN?'<div class="pulse-seg" data-focus="border" style="flex:'+borderN+';background:repeating-linear-gradient(45deg,var(--fg),var(--fg) 4px,transparent 4px,transparent 8px)" title="On the border: '+borderN+'"></div>':'');
  var keys='<button type="button" class="pulse-key'+(focusArea===''?' active':'')+'" data-focus="">All ('+total+')</button>'
    +want.map(function(s){return '<button type="button" class="pulse-key'+(focusArea===s?' active':'')+'" data-focus="'+esc(s)+'"><span class="pulse-swatch" style="background:'+areaColor(s)+'"></span>'+esc(areaShort(s))+' ('+counts[s]+')</button>';}).join('')
    +(borderN?'<button type="button" class="pulse-key'+(focusArea==='border'?' active':'')+'" data-focus="border"><span class="pulse-swatch" style="border:1.5px dashed var(--fg)"></span>On the border ('+borderN+')</button>':'');
  pulseEl.innerHTML='<div class="pulse-top"><span class="lbl" style="margin:0">Combined breakdown · click to isolate</span>'+toggle+'</div><div class="pulse-bar">'+segs+'</div><div class="pulse-legend">'+keys+'</div>';
  pulseEl.hidden=false;
  pulseEl.querySelectorAll('[data-focus]').forEach(function(b){
    b.addEventListener('click',function(){var v=b.getAttribute('data-focus'); focusArea=focusArea===v?'':v; renderPulse(want); apply();});
  });
  pulseEl.querySelectorAll('[data-split]').forEach(function(b){
    b.addEventListener('click',function(){splitView=b.getAttribute('data-split')==='1'; renderList(want); apply();});
  });
}
function renderList(want){
  var isCombo=want.length>1;
  if(isCombo&&splitView&&want.length===2){
    var html='<div class="split-cols">'+want.map(function(s){
      var evs=lastRows.filter(function(x){return x[1]===s;});
      var items=evs.map(function(x){return row(x[0],'',{slug:s,border:x[2],accent:areaColor(s)});}).join('');
      return '<div><div class="split-col-head" style="--col-accent:'+areaColor(s)+'"><h2>'+esc(areaShort(s))+'</h2><span>'+evs.length+' events</span></div><section class="day" data-day="all"><ul class="evs">'+items+'</ul></section></div>';
    }).join('')+'</div>';
    list.innerHTML=html;
    return;
  }
  var html='',cur=null,dt;
  lastRows.forEach(function(x){
    var r=x[0], s=x[1], b=x[2];
    if(r.d!==cur){
      if(cur) html+='</ul></section>';
      cur=r.d; dt=new Date(r.d+'T12:00:00Z');
      html+='<section class="day" data-day="'+r.d+'"><h2>'+dt.toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})
        +'<span>'+dt.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'})+'</span></h2><ul class="evs">';
    }
    html+=row(r,label(s),{stripe:isCombo,slug:s,border:b,accent:isCombo?areaColor(s):''});
  });
  if(cur) html+='</ul></section>';
  list.innerHTML=html;
}
function updateComboChrome(want){
  var isCombo=want.length>1;
  root.classList.toggle('is-combo',isCombo);
  if(standoutsEl) standoutsEl.hidden=isCombo;
  if(comboRule){
    if(isCombo){comboRule.hidden=false; comboRule.style.background='linear-gradient(90deg,'+want.map(areaColor).join(',')+')';}
    else comboRule.hidden=true;
  }
  document.querySelectorAll('.chip.near').forEach(function(a){
    var s=a.getAttribute('data-slug');
    if(a.getAttribute('aria-pressed')==='true') a.style.setProperty('--chip-accent',areaColor(s));
    else a.style.removeProperty('--chip-accent');
  });
}
function draw(){
  var mine=++drawn, want=slugs();
  if(!on.length){
    focusArea=''; splitView=false; lastRows=[];
    list.innerHTML=serverHTML;
    if(heroMap&&serverMapHTML){heroMap.innerHTML=serverMapHTML; heroMap.hidden=false;}
    updateComboChrome(want);
    if(pulseEl){pulseEl.hidden=true; pulseEl.innerHTML='';}
    apply(); return;
  }
  if(want.length!==2) splitView=false;
  Promise.all([loadShapes(),Promise.all(want.map(load))]).then(function(res){
    if(mine!==drawn) return;
    var all=res[1], byId={}, rows=[];
    all.forEach(function(rs,i){rs.forEach(function(r){
      if(!byId[r.id]){byId[r.id]={r:r,s:want[i],n:1}; rows.push(byId[r.id]);}
      else byId[r.id].n++;
    });});
    rows.sort(function(a,b){return a.r.t<b.r.t?-1:a.r.t>b.r.t?1:(a.r.n<b.r.n?-1:1);});
    lastRows=rows.map(function(x){return [x.r,x.s,x.n>1];});
    updateComboChrome(want);
    renderList(want);
    renderPulse(want);
    apply();
  });
}
function apply(){
  var t=today(), we=day==='weekend'?weekend():null, n=0, want=slugs();
  list.querySelectorAll('.day').forEach(function(sec){
    var d=sec.getAttribute('data-day'), any=false;
    sec.querySelectorAll('.ev').forEach(function(li){
      var ld=d==='all'?li.getAttribute('data-day'):d;
      var dayOk=ld>=t&&(day==='week'||(day==='today'&&ld===t)||(we&&we[ld]));
      var areaOk=!focusArea||(focusArea==='border'?li.hasAttribute('data-border'):li.getAttribute('data-area-slug')===focusArea);
      var ok=dayOk&&areaOk&&(!rd||rd.dayOk(ld))&&(!cat||li.getAttribute('data-cat')===cat)&&(!free||li.hasAttribute('data-free'))&&inHours(li)&&matches(li);
      li.hidden=!ok; if(ok){any=true;n++;}
    });
    sec.hidden=!any;
  });
  var where=placeNames();
  var span={week:'in the next 7 days',weekend:'this weekend',today:'today'}[day];
  var narrowed=day!=='week'||cat||free||hours||words.length||focusArea, custom=on.length||narrowed;
  countEl.textContent=!custom?'':n?(n+' event'+(n===1?'':'s')+' '+span+' in '+(where.length>4?where.length+' neighborhoods':joined(where))):'';
  var empty=document.getElementById('hood-empty'); empty.hidden=!!n||!slugs().length;
  clears.forEach(function(b){b.hidden=!narrowed||(!n&&!empty.contains(b));});
  if(want.length>1||(mix&&want.length)) renderComboSVG(want);
  drawMap();
  address();
  if(rd) rd.sync();
}
// The address names every area listed, to share or bookmark. What someone typed is left alone until they change it.
function address(){
  var parts=(me?[me]:[]).concat(on.map(function(s){return short[s]||s;}));
  var more=document.getElementById('hood-more'); if(more) more.href='../mix/?with='+parts.join(',');
  if(!history.replaceState||(mix&&!edited)) return;
  history.replaceState(null,'',(parts.length>1?'../'+parts.join('+')+'/':me?home:'../mix/'+(parts.length?'?with='+parts[0]:''))+location.hash);
}
// The bar stays on screen, so a filter used halfway down the list goes back to the top of the results.
function results(){
  apply();
  var off=countEl.parentNode.getBoundingClientRect().top-find.parentNode.getBoundingClientRect().bottom; if(off<0) window.scrollBy(0,off);
}
find.addEventListener('input',function(){words=plain(find.value); results();});
hourSel.addEventListener('change',function(){hours=hourSel.value; hourSel.classList.toggle('on',!!hours); results();});
function press(k,v){document.querySelectorAll('.chip.f[data-k='+k+']').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')===v?'true':'false');});}
clears.forEach(function(b){b.addEventListener('click',function(){
  find.value=hourSel.value=hours=cat=focusArea=''; words=[]; free=false; day='week'; hourSel.classList.remove('on');
  press('day','week'); press('cat',''); press('free','');
  if(slugs().length>1) renderPulse(slugs());
  results(); find.focus({preventScroll:true});});});

// Standout cards open the matching listing's details panel
if(standoutsEl) standoutsEl.addEventListener('click',function(e){
  var card=e.target.closest('.st-card'); if(!card||e.target.closest('a')) return;
  var li=list.querySelector('.ev[data-id="'+card.getAttribute('data-ref')+'"]');
  if(li&&panel){e.preventDefault(); panel.open(li);}
});

// The map: one pin a place, for whatever the list shows. Leaflet is loaded when it's first opened.
function drawMap(){
  if(!map||mapBox.parentNode.hidden) return;
  var places={}, pts=[], left=0;
  list.querySelectorAll('.day:not([hidden]) .ev:not([hidden])').forEach(function(li){
    var ll=li.getAttribute('data-ll'); if(!ll){left++; return;}
    if(!places[ll]){places[ll]=[]; pts.push(ll.split(',').map(Number));} places[ll].push(li);});
  pins.clearLayers();
  var color=getComputedStyle(root).getPropertyValue('--hood-accent').trim()||getComputedStyle(root).getPropertyValue('--accent').trim();
  Object.keys(places).forEach(function(ll){
    var lis=places[ll];
    L.circleMarker(ll.split(',').map(Number),{radius:Math.min(13,6+Math.sqrt(lis.length)),weight:1.5,color:'#fff',fillColor:color,fillOpacity:.9})
      .bindPopup(function(){return popup(lis);},{maxWidth:250,minWidth:190,maxHeight:190}).addTo(pins);});
  mapNote.textContent=left?left+(left===1?' event has':' events have')+' no exact address, so '+(left===1?'it isn\'t':'they aren\'t')+' on the map. ':'';
  if(pts.length) map.fitBounds(pts,{padding:[28,28],maxZoom:16,animate:false});
}
function popup(lis){
  var box=document.createElement('div'), name=document.createElement('b'), ul=document.createElement('ul');
  name.textContent=info(lis[0]).venue; ul.className='pin-list'; box.appendChild(name); box.appendChild(ul);
  lis.forEach(function(li){
    var ev=info(li), item=document.createElement('li'), b=document.createElement('button'), when=document.createElement('span');
    b.type='button'; when.textContent=[dayWord(ev.iso,0),ev.when].filter(Boolean).join(', ')+' '; b.appendChild(when); b.appendChild(document.createTextNode(ev.title));
    b.addEventListener('click',function(){if(panel) panel.open(li); else window.open(ev.url,'_blank','noopener');});
    item.appendChild(b); ul.appendChild(item);});
  return box;
}
function openMap(){
  mapBox.parentNode.hidden=false; mapBtn.setAttribute('aria-pressed','true');
  if(!map){
    map=L.map(mapBox,{scrollWheelZoom:false}).setView([40.73,-73.95],12);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
    pins=L.layerGroup().addTo(map);
  }
  map.invalidateSize(); drawMap();
  var box=mapBox.getBoundingClientRect(), off=Math.min(box.top-find.parentNode.getBoundingClientRect().height-60,Math.max(0,box.bottom+12-innerHeight));
  if(off) window.scrollBy({top:off,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
}
mapBtn.addEventListener('click',function(){
  if(!mapBox.parentNode.hidden){mapBox.parentNode.hidden=true; mapBtn.setAttribute('aria-pressed','false'); return;}
  if(window.L){openMap(); return;}
  if(mapBtn.disabled) return; mapBtn.disabled=true;
  var css=document.createElement('link'), js=document.createElement('script');
  css.rel='stylesheet'; css.href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'; js.src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
  js.onload=function(){mapBtn.disabled=false; openMap();};
  js.onerror=function(){mapBtn.disabled=false; js.remove(); countEl.textContent='The map could not load. Try again in a moment.';};
  document.head.appendChild(css); document.head.appendChild(js);
});

// Re-tint SVG & pulse bar when user toggles light/dark mode
var themeBtn=document.getElementById('hub-theme-toggle');
if(themeBtn) themeBtn.addEventListener('click',function(){
  setTimeout(function(){var w=slugs(); if(w.length>1){updateComboChrome(w); renderList(w); renderPulse(w); apply();}},0);
});

// A listing's details, for the panel and the map
function dayWord(iso,epoch){return window.evDayWord?evDayWord(iso,epoch,today(),'America/New_York'):'';}
function info(li){
  var s=JSON.parse(li.querySelector('.ev-star').getAttribute('data-star')), ll=(li.getAttribute('data-ll')||'0,0').split(',').map(Number);
  var v=li.querySelector('.ev-v'), also=li.querySelector('.also'), price=li.querySelector('.tag:not(.area):not(.border-tag)'), t=li.querySelector('.ev-t');
  return {title:s[0], epoch:li.hasAttribute('data-hr')?s[1]:0, venue:s[2], url:s[3], iso:s[4], endEpoch:+li.getAttribute('data-end')||0, lat:ll[0], lng:ll[1],
    when:li.hasAttribute('data-hr')?t.firstChild.nodeValue.replace(':00','')+' '+t.lastChild.textContent:s[1]?'all day':'time not listed',
    price:price?price.textContent:'', paid:!!price&&!li.hasAttribute('data-free'), cal:true, slug:li.getAttribute('data-e')||'', sharePage:li.hasAttribute('data-sp'), pic:li.hasAttribute('data-pic'),
    about:'', altHTML:also?also.innerHTML:'', whereHTML:v?v.innerHTML:'', noteHTML:''};
}
function star(li){return li.querySelector('.ev-star');}
if(window.eventPanel) panel=eventPanel({card:'#hood-list .ev', root:function(){return new URL(base,location.href);},
  link:function(li){return li.querySelector('h3 a');}, opens:function(li,el){return !!el.closest('h3 a, .ev-img');}, ready:function(){return true;},
  key:function(li){return li.getAttribute('data-id');}, sameDay:function(iso){return list.querySelectorAll('.day[data-day="'+iso+'"] .ev:not([hidden])');},
  at:function(li){var i=info(li); return {epoch:i.epoch,lat:i.lat,lng:i.lng};}, info:info, dayWord:dayWord,
  saved:function(li){return star(li).getAttribute('aria-pressed')==='true';}, save:function(li){star(li).click();}});

// Rows that scroll sideways on phones fade at the right until their end
var fades=document.querySelectorAll('#hood [data-fade]');
function fade(el){el.classList.toggle('more',el.scrollWidth-el.clientWidth-el.scrollLeft>4);}
fades.forEach(function(el){el.addEventListener('scroll',function(){fade(el);},{passive:true}); fade(el);});
window.addEventListener('resize',function(){fades.forEach(fade);});

var rdBtn=document.getElementById('hood-rd-btn');
function reddit(){
  if(rd){rd.toggle(); return;}
  if(rdBtn.disabled) return; rdBtn.disabled=true;
  var s=document.createElement('script'); s.src=rdBtn.getAttribute('data-src');
  s.onerror=function(){rdBtn.disabled=false; s.remove();};
  s.onload=function(){rdBtn.disabled=false; rd=window.hoodReddit({root:root,list:list,esc:esc,today:today,apply:apply,
    names:placeNames,
    records:function(){var want=slugs(); return Promise.all(want.map(load)).then(function(all){var seen={},out=[];
      all.forEach(function(rs,i){rs.forEach(function(r){if(!seen[r.id]){seen[r.id]=1; out.push(Object.assign({},r,{_area:label(want[i])}));}});}); return out;});}});
    rd.toggle();};
  document.head.appendChild(s);
}
if(rdBtn) rdBtn.addEventListener('click',reddit);
document.querySelectorAll('.chip.near').forEach(function(a){
  a.setAttribute('role','button'); a.setAttribute('aria-pressed','false');
  a.addEventListener('click',function(ev){ev.preventDefault(); var s=a.getAttribute('data-slug'), i=on.indexOf(s);
    if(i<0) on.push(s); else on.splice(i,1); a.setAttribute('aria-pressed',i<0?'true':'false'); draw();});
});
document.querySelectorAll('.chip.f').forEach(function(b){
  b.addEventListener('click',function(){
    var k=b.getAttribute('data-k'), v=b.getAttribute('data-v');
    if(k==='day'){day=v; press('day',v);}
    else if(k==='free'){free=!free; b.setAttribute('aria-pressed',free?'true':'false');}
    else {cat=cat===v?'':v; press('cat',cat);}
    results();
  });
});
var input=document.getElementById('hood-q'), areas=null;
if(input){
  input.addEventListener('focus',function(){ if(areas) return; areas={};
    fetch('../areas.json').then(function(r){return r.json();}).then(function(m){areas=m; var dl=document.getElementById('hood-dl');
      dl.innerHTML=Object.keys(m).sort().map(function(k){return '<option value="'+esc(k)+'">';}).join('');}).catch(function(){});});
  function go(){var v=input.value.trim().toLowerCase(); if(!areas) return;
    for(var k in areas){ if(k.toLowerCase()===v){ location.href='../'+areas[k]+'/'; return; } } }
  input.addEventListener('change',go); input.addEventListener('keydown',function(e){if(e.key==='Enter') go();});
}
var want=(new URLSearchParams(location.search).get('with')||'').split(',').filter(function(s){return names[s];});
if(me) want.forEach(function(s){on.push(s); var a=document.querySelector('.chip.near[data-slug="'+s+'"]'); if(a) a.setAttribute('aria-pressed','true');});
if(mix) startMix(); else if(on.length) draw(); else apply();

function startMix(){
  var picks=document.getElementById('mix-picks'), add=document.getElementById('mix-q'), note=document.getElementById('mix-note'), copy=document.getElementById('mix-copy');
  function key(v){return plain(v).join('-');}
  // A name as typed: a page's own name, else a nickname or part of a joined name, which can be several areas
  function take(v){
    var k=[key(v).replace(/^the-/,''),key(v)].filter(function(x){return mix.areas[x]||mix.alias[x];})[0], got=!k?[]:mix.areas[k]?[k]:mix.alias[k];
    got.forEach(function(s){if(on.indexOf(s)<0){on.push(s); if(got.length===1) short[s]=k;}}); return got.length;
  }
  // "Gowanus" in the heading for someone who asked for Gowanus; the chips under it give the area's whole name
  function called(s){return names[s].split('-').filter(function(p){return key(p)===short[s];})[0]||names[s];}
  function show(){
    var all=on.map(called), title=all.length>3?all.slice(0,2).join(', ')+' and '+(all.length-2)+' more':joined(all);
    picks.innerHTML=on.map(function(s){return '<button type="button" class="chip near" aria-pressed="true" data-slug="'+s+'" aria-label="Remove '+esc(names[s])+'">'
      +esc(names[s])+' <span>'+mix.areas[s][2].toLocaleString('en-US')+' \u00d7</span></button>';}).join('');
    document.querySelector('.hood-hero h1 .name').textContent=title||'your neighborhoods';
    document.title='Things to do in '+(title||'your neighborhoods')+' this week \u00b7 '+root.getAttribute('data-site');
    copy.hidden=!on.length; document.getElementById('mix-start').hidden=!!on.length;
    if(on.length&&!list.children.length) countEl.textContent='Loading events\u2026';
    draw();
  }
  function pick(v){
    if(!v.trim()) return;
    var had=on.length;
    if(!take(v)){
      var k=key(v), near=k?Object.keys(mix.areas).filter(function(s){return key(names[s]).indexOf(k)>=0;}):[];
      if(near.length!==1){note.textContent=near.length?'Several neighborhoods match \u201c'+v.trim()+'\u201d. Pick one from the list.':'No neighborhood called \u201c'+v.trim()+'\u201d. Try a nearby one.'; return;}
      if(on.indexOf(near[0])<0) on.push(near[0]);
    }
    add.value=''; note.textContent=on.length===had?'That one is already here.':''; edited=true; show();
  }
  document.getElementById('mix-dl').innerHTML=Object.keys(mix.areas).filter(function(s){return mix.areas[s][2];})
    .sort(function(a,b){return names[a]<names[b]?-1:1;}).map(function(s){return '<option value="'+esc(names[s])+'">';}).join('');
  add.form.addEventListener('submit',function(e){e.preventDefault(); pick(add.value);});
  add.addEventListener('input',function(e){if(e.inputType==='insertReplacementText'||!e.inputType){if(mix.areas[key(add.value)]) pick(add.value);}});   // chosen from the list
  picks.addEventListener('click',function(e){
    var b=e.target.closest('.chip'); if(!b) return;
    on.splice(on.indexOf(b.getAttribute('data-slug')),1); edited=true; note.textContent=''; show(); (picks.querySelector('.chip')||add).focus({preventScroll:true});});
  copy.addEventListener('click',function(){
    function said(t){copy.textContent=t; setTimeout(function(){copy.textContent='Copy link';},2500);}
    if(navigator.clipboard&&navigator.clipboard.writeText) navigator.clipboard.writeText(location.href.split('#')[0]).then(function(){said('Link copied');},function(){said('Copy it from the address bar');});
    else said('Copy it from the address bar');});
  var last=location.pathname.replace(/\/(index\.html)?$/,'').split('/').pop(), typed;
  try{last=decodeURIComponent(last);}catch(e){}
  typed=last.indexOf('+')>=0?last.split('+'):(new URLSearchParams(location.search).get('with')||'').split(',');
  var unknown=typed.filter(function(v){return v.trim()&&!take(v);});
  if(unknown.length) note.textContent='We don\u2019t know '+joined(unknown.map(function(v){return '\u201c'+v.trim()+'\u201d';}))+'. Add the nearest neighborhood instead.';
  show();
}
function unlisted(){ if(!rdBtn||location.hash!=='#reddit') return; rdBtn.parentNode.hidden=false; if(!rd||document.getElementById('hood-reddit').hidden) reddit(); }
unlisted(); window.addEventListener('hashchange',unlisted);
})();
</script>"""


# "Make a Reddit post" (for a neighborhood subreddit's moderator): not shown to ordinary visitors. Only a link to the
# page's #reddit shows the button and loads this. reddit_post.js is the layout, shared with the connector's make_reddit_post tool; this is the panel.
_REDDIT_PANEL_JS = r"""
window.hoodReddit=function(api){
  var root=api.root, list=api.list, panel=document.getElementById('hood-reddit'), btn=document.getElementById('hood-rd-btn');
  var recs={}, open=false, run=0, count=null, byHand={}, best=[], bestKey='';   // count: the slider, null until it's moved
  panel.innerHTML='<h2>Make a Reddit post</h2>'
    +'<p>Slide to choose how many events, tick or untick any below, then copy. The filters, nearby neighborhoods and dates all apply.</p>'
    +'<div class="rd-row"><label>From <select id="rd-from"></select></label><label>To <select id="rd-to"></select></label>'
    +'</div>'
    +'<label class="rd-f rd-slide"><span>How many events <b id="rd-n"></b></span><input type="range" id="rd-count" min="0" step="1" aria-describedby="rd-how"></label>'
    +'<p id="rd-how">The strongest are added first: our roundup picks, places our roundups keep choosing, then one-off events, with something for every day that has a good one. Weekly nights, classes, support groups and links we avoid on Reddit (Eventbrite, Instagram, Posh) come last.</p>'
    +'<label class="rd-check"><input type="checkbox" id="rd-site" checked> Include one line linking to '+api.esc(root.getAttribute('data-site'))+'</label>'
    +'<label class="rd-f">Title<input id="rd-title" readonly></label>'
    +'<label class="rd-f">Post<textarea id="rd-body" rows="10" readonly aria-describedby="rd-chars"></textarea></label>'
    +'<p id="rd-chars" class="rd-chars"></p>'
    +'<div class="rd-row"><button type="button" class="chip here" id="rd-copy">Copy post</button><button type="button" class="chip" id="rd-copy-title">Copy title</button>'
    +'<button type="button" class="chip" id="rd-close">Close</button><span id="rd-msg" role="status"></span></div>'
    +'<p>On Reddit, switch the post box to Markdown before pasting.</p>';
  function $(id){return document.getElementById(id);}
  var from=$('rd-from'), to=$('rd-to'), body=$('rd-body'), title=$('rd-title'), msg=$('rd-msg'), slide=$('rd-count'), chars=$('rd-chars');
  function pick(r){
    return {title:r.n,url:r.u,venue:r.v,date:r.d,time:r.w?r.t.slice(11,16):null,price:r.p,free:!!r.f,category:r.c,place:r._area,
      also:r.a?r.a.charAt(0).toLowerCase()+r.a.slice(1).replace(/\.$/,''):''};
  }
  // The listed events from strongest to weakest, and how many of them to start with.
  function rank(rows){
    var key=rows.map(function(r){return r.id;}).join();
    if(key!==bestKey){bestKey=key; best=rankPicks(rows.map(function(r){var p=pick(r); p.id=r.id; p.rank=r.q; return p;}));}
    if(count!==null) return Math.min(count,best.length);
    var days={}, good=0;
    best.forEach(function(p){days[p.date]=1; if(postableLink(p.url)&&!isRoutine(p)) good++;});
    return Math.min(good,defaultCount(Object.keys(days).length));
  }
  function shown(){
    var out=[]; list.querySelectorAll('.day').forEach(function(s){ if(!s.hidden) s.querySelectorAll('.ev').forEach(function(li){ if(!li.hidden) out.push(li); }); });
    return out;
  }
  function write(){
    var all=shown().map(function(li){return recs[li.getAttribute('data-id')];}).filter(Boolean), top={};
    var most=rank(all);   // also works out `best`
    best.slice(0,most).forEach(function(p){top[p.id]=1;});
    var on={}, rows=all.filter(function(r){return on[r.id]=r.id in byHand?byHand[r.id]:!!top[r.id];});
    list.querySelectorAll('.ev-pick').forEach(function(x){var id=x.parentNode.getAttribute('data-id'); if(id in on) x.checked=on[id];});
    slide.max=all.length; slide.value=rows.length; $('rd-n').textContent=rows.length+' of '+all.length;
    slide.setAttribute('aria-valuetext',rows.length+' of '+all.length+' events');
    msg.textContent=''; $('rd-copy').disabled=$('rd-copy-title').disabled=!rows.length;
    var names=api.names(), place=names.length>1?names.slice(0,-1).join(', ')+' and '+names[names.length-1]:root.getAttribute('data-place');
    var post=rows.length?redditPost({place:place,from:from.value,to:to.value,picks:collapseRepeats(rows.map(pick)),
      site:$('rd-site').checked?{name:root.getAttribute('data-site'),url:root.getAttribute('data-url'),area:root.getAttribute('data-name')}:null}):{title:'',body:''};
    title.value=post.title; body.value=post.body;
    var n=postLength(post.body), over=n>REDDIT_MAX_CHARS;
    chars.textContent=n.toLocaleString('en-US')+' of '+REDDIT_MAX_CHARS.toLocaleString('en-US')+' characters allowed in a Reddit post'+(over?'. Too long: choose fewer events.':'');
    chars.classList.toggle('over',over);
  }
  function sync(){
    if(!open) return;
    var mine=++run;
    api.records().then(function(rs){
      if(mine!==run||!open) return;
      recs={}; rs.forEach(function(r){recs[r.id]=r;});
      list.querySelectorAll('.ev').forEach(function(li){
        var r=recs[li.getAttribute('data-id')], box=li.querySelector('.ev-pick');
        if(!r) return;
        if(!box){box=document.createElement('input'); box.type='checkbox'; box.className='ev-pick'; box.setAttribute('aria-label','Include '+r.n); li.insertBefore(box,li.firstChild);}
      });
      write();
    });
  }
  function copy(field,what){
    function done(ok){msg.textContent=ok?what+' copied':'Copy didn\u2019t work here: select the text and copy it'; if(!ok){field.focus(); field.select();}}
    if(navigator.clipboard&&navigator.clipboard.writeText) navigator.clipboard.writeText(field.value).then(function(){done(true);},function(){done(false);});
    else {field.focus(); field.select(); var ok=false; try{ok=document.execCommand('copy');}catch(e){} done(ok);}
  }
  function toggle(v){
    open=v; panel.hidden=!v; btn.setAttribute('aria-expanded',v?'true':'false'); root.classList.toggle('rd-on',v);
    if(v) fillDates(); else list.querySelectorAll('.ev-pick').forEach(function(x){x.remove();});
    api.apply();
  }
  function fillDates(){
    if(from.options.length) return;
    var t=api.today(), d=new Date(t+'T12:00:00Z'), html='';
    for(var i=0;i<=7;i++){var iso=d.toISOString().slice(0,10); html+='<option value="'+iso+'">'+shortDate(iso)+'</option>'; d.setUTCDate(d.getUTCDate()+1);}
    from.innerHTML=to.innerHTML=html; to.selectedIndex=6;
  }
  list.addEventListener('change',function(e){ if(e.target.className!=='ev-pick') return;
    byHand[e.target.parentNode.getAttribute('data-id')]=e.target.checked; write(); });
  slide.addEventListener('input',function(){count=Number(slide.value); byHand={}; write();});
  from.addEventListener('change',function(){if(to.value<from.value) to.value=from.value; api.apply();});
  to.addEventListener('change',function(){if(to.value<from.value) from.value=to.value; api.apply();});
  $('rd-site').addEventListener('change',write); $('rd-close').addEventListener('click',function(){toggle(false); btn.focus();});
  $('rd-copy').addEventListener('click',function(){copy(body,'Post');}); $('rd-copy-title').addEventListener('click',function(){copy(title,'Title');});
  return {toggle:function(){toggle(!open);}, sync:sync, dayOk:function(d){return !open||(d>=from.value&&d<=to.value);}};
};
"""


def reddit_js():
    """/neighborhoods/reddit.js: the shared post layout and the page's panel, or "" when the layout file isn't here."""
    if not hasattr(reddit_js, "_cache"):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector", "reddit_post.js")
        try:
            with open(path, encoding="utf-8") as f:
                layout = re.sub(r"(?m)^export ", "", f.read())
            reddit_js._cache = "(function(){\n" + layout + _REDDIT_PANEL_JS + "})();\n"
        except OSError:
            reddit_js._cache = ""
    return reddit_js._cache


def _version(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def _reddit_button():
    js = reddit_js()
    if not js:
        return ""
    return (f'<button type="button" class="chip" id="hood-rd-btn" data-src="../reddit.js?v={_version(js)}" aria-expanded="false" '
            f'aria-controls="hood-reddit">Make a Reddit post</button>')


def _cat_label(c):
    return _CAT_LABELS.get(c) or c.title()


def _borough_label(slug):
    from template import CITY_LABELS

    return CITY_LABELS.get(area_info(slug)["borough"], "")


def _calendar_href(slug):
    h = area_info(slug)
    return f"../../#city={h['borough']}&sub={h['sub']}" if h.get("sub") else f"../../#city={h['borough']}"


def _listed(slug, hoods):
    """On the directory and in "nearby" lists: the hand-drawn four always, a city area when it isn't thin."""
    return slug in NEIGHBORHOODS or (slug in hoods and not is_thin_neighborhood(hoods[slug]))


def _others_html(slug, hoods, limit=10):
    """Neighbourhoods sharing a border with this one (they share events), the roundup four, then the busiest
    others in the same borough."""
    near = sorted(hoods.get(slug, {}).get("near", {}).items(), key=lambda kv: -kv[1])
    order = [s for s, _ in near] + list(NEIGHBORHOODS)
    order += sorted((s for s in hoods if area_info(s) and area_info(s)["borough"] == area_info(slug)["borough"]),
                    key=lambda s: -len(hoods[s]["events"]))
    picks = [s for s in dict.fromkeys(order) if s != slug and _listed(s, hoods)]
    picks = _without_covered(slug, picks)[:limit]
    lis = "".join(f'<li><a href="../{o}/">{escape(area_info(o)["name"])} <span>{escape(_borough_label(o))} · '
                  f'{event_count(hoods[o]) if o in hoods else 0:,} this week</span></a></li>' for o in picks)
    return (f'<nav class="nearby" aria-label="Other neighborhoods"><h2>Nearby and other neighborhoods</h2><ul class="hub-hoods">{lis}</ul>'
            f'<p><a href="../">All neighborhoods</a></p></nav>')


def _bar_html(rows):
    """Search, time of day, map, day and category chips, and the notes under them."""
    day_html = "".join(f'<button type="button" class="chip f" data-k="day" data-v="{v}" aria-pressed="{str(v == "week").lower()}">'
                       f'{label}</button>' for v, label in (("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days")))
    cat_html = '<button type="button" class="chip f" data-k="free" aria-pressed="false">Free</button>' + "".join(
        f'<button type="button" class="chip f" data-k="cat" data-v="{escape(c)}" aria-pressed="false">{escape(_cat_label(c))}</button>'
        for c in _top_categories(rows))
    return f"""  <div class="hood-bar">
    <div class="row hood-find"><input type="search" id="hood-find" placeholder="Search events" aria-label="Search the events on this page" autocomplete="off">
      <select id="hood-hours" aria-label="Start time"><option value="">Any time</option><option value="morning">Morning</option><option value="afternoon">Afternoon</option><option value="evening">Evening</option><option value="late">Late</option></select>
      <button type="button" class="chip" id="hood-map-btn" aria-pressed="false">Map</button></div>
    <div class="row hood-chips" data-fade>{day_html}<span class="lbl"></span>{cat_html}</div>
  </div>
  <p class="hood-count"><span id="hood-count" aria-live="polite"></span> <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <p class="hood-empty" id="hood-empty" hidden>Nothing matches. Try fewer words, another day or a nearby neighborhood. <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <div class="hood-map" hidden><div id="hood-map" role="region" aria-label="Map of the events listed"></div><p id="hood-map-note" role="status"></p></div>
"""


def render_neighborhood_page(n, hoods, site_url=None):
    site_url = site_url or seo.get_site_url()
    slug = n["slug"]
    h = area_info(slug)
    path = f"neighborhoods/{slug}/"
    borough = _borough_label(slug)
    shown = page_events(n)
    total = event_count(n)
    sample = "; ".join(dict.fromkeys(e.get("name") or "" for e in shown[:5]))[:150]
    desc = (f"Things to do in {h['short']}, {borough} this week: {total:,} event{'s' if total != 1 else ''}"
            f"{f', including {sample}' if sample else ''}. Updated twice a day.")
    meta = seo.build_seo_meta_tags(
        title=f"Things to Do in {h['place']} This Week · {h['name']}, {borough} Events",
        description=desc, path=path, site_url=site_url, noindex=is_thin_neighborhood(n),
        feed_path=f"{path}feed.xml", feed_title=f"{h['name']} · {seo.SITE_NAME}")
    lst = {"@context": "https://schema.org", "@type": "ItemList", "name": f"Events in {h['name']}, {borough}",
           "url": seo.page_url(path, site_url),
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": s}
                               for i, s in enumerate(x for x in (seo.event_schema(e, site_url) for e in shown[:50]) if x)]}
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), (h["name"], path))
    rows = page_rows(n)
    near = neighbors_of(slug, hoods)
    near_html = "".join(
        f'<a class="chip near" href="../{s}/" data-slug="{s}" data-name="{escape(area_info(s)["name"])}" data-short="{area_token(s)}">'
        f'+ {escape(area_info(s)["name"])} <span>{event_count(hoods[s]):,}</span></a>' for s in near)
    near_row = (f'<div class="row hood-near" data-fade>{"<span class=lbl>Merge nearby</span>" if near_html else ""}{near_html}'
                f'<a class="chip" id="hood-more" href="../mix/?with={slug}">Add any neighborhood</a></div>')
    theme = neighborhood_themes.theme_for(slug, h, rows)
    kicker_parts = ([f'<span>{escape(theme["coords"])}</span>'] if theme["coords"] else []) + (
        [neighborhood_themes.subway_bullets_html(theme["subway"])] if theme["subway"] else []
    )
    kicker_html = f'<div class="hood-kicker">{"".join(kicker_parts)}</div>' if kicker_parts else ""
    deck_html = f'<p class="hood-deck">{escape(theme["deck"])}</p>' if theme["deck"] else ""
    hero_map_html = neighborhood_themes.hero_svg(slug, rows)
    more = (f" The busiest days show the first {PER_DAY}; the calendar has them all." if total > len(shown) else "")
    count = (f"{total:,} event{'s' if total != 1 else ''} in the next {NEIGHBORHOOD_DAYS} days." if shown else
             "Nothing listed here in the next week yet. The calendar updates twice a day.")
    about = (f'<details class="hood-about"><summary>What counts as {escape(h["name"])}</summary>'
             f'<p>{escape(h["about"])} Places within a block or two of the edge are listed on both neighborhoods\' pages.</p></details>'
             if h.get("about") else "")
    style_vars = (f'--hood-accent-l:{theme["accent"]};--hood-accent-d:{theme["accent_dark"]};'
                  f'--hood-paper-l:{theme["paper_light"]};--hood-paper-d:{theme["paper_dark"]}')
    main_html = f"""  {_SPRITE}
  <div id="hood" data-slug="{slug}" data-name="{escape(h['name'])}" data-short="{escape(theme['short'])}" data-place="{escape(h['place'])}" data-base="../../"
    data-site="{escape(seo.SITE_NAME)}" data-url="{escape(seo.page_url(path, site_url))}" data-arch="{theme['arch']}" style="{style_vars}">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / {escape(borough)}</p>
      <label class="hood-search js-only"><input id="hood-q" list="hood-dl" placeholder="Find a neighborhood" aria-label="Go to another neighborhood"><datalist id="hood-dl"></datalist></label></div>
    <div class="hood-hero-grid{'' if hero_map_html else ' no-map'}">
      <div class="hood-hero-copy">
        {kicker_html}
        <h1><span class="pre">Things to do in</span><span class="name">{escape(h['name'])}</span><span class="post">this week</span></h1>
        {deck_html}
        <p class="hood-meta">{count}{more} <a href="{escape(_calendar_href(slug))}">Full calendar</a></p>
        {_venue_strip(n)}
      </div>
      {hero_map_html}
    </div>
  </div>
  <div class="combo-rule" id="hood-combo-rule" hidden></div>
  {near_row}
  <div class="pulse-wrap" id="hood-pulse" hidden></div>
{_bar_html(rows)}  {_standouts_html(rows)}
  <div class="rd-open js-only" hidden>{_reddit_button() if shown else ""}</div>
  <section id="hood-reddit" aria-label="Make a Reddit post" hidden></section>
  <div id="hood-list">{_day_sections(rows)}</div>
  {about}
  {_others_html(slug, hoods)}
  </div>
<script src="../panel.js?v={_version(event_panel.script())}"></script>
{_HOOD_JS}"""
    lead = f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, h["name"])}</p>'
    return _shell(meta, [lst, crumbs], main_html, lead, "../../")


def render_mix_page(hoods, site_url=None):
    """/neighborhoods/mix/: any neighborhoods together, named in the address (/neighborhoods/soho+fidi/) or picked here.
    Out of search: every combination would be a page of the same listings."""
    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"Your NYC Neighborhoods: Things to Do This Week · {seo.SITE_NAME}",
        description="This week's events in the New York City neighborhoods you pick, in one list with its own link to share.",
        path="neighborhoods/mix/", site_url=site_url, noindex=True)
    every = {**NEIGHBORHOODS, **city_areas()}
    areas = {s: [every[s]["name"], area_token(s), event_count(hoods[s]) if s in hoods else 0] for s in every}
    data = json.dumps({"areas": areas, "alias": area_aliases()}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    rows = list({r["id"]: r for n in hoods.values() if area_info(n["slug"]) for r in page_rows(n)}.values())
    main_html = f"""  {_SPRITE}
  <div id="hood" data-slug="" data-name="" data-base="../../" data-site="{escape(seo.SITE_NAME)}" data-arch="broadsheet">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / Combined</p></div>
    <div class="hood-hero-grid">
      <div class="hood-hero-copy">
        <h1><span class="pre">Things to do in</span><span class="name">your neighborhoods</span><span class="post">this week</span></h1>
      </div>
      <div class="hood-map-card" id="hood-hero-map" hidden></div>
    </div>
  </div>
  <div class="combo-rule" id="hood-combo-rule" hidden></div>
  <noscript><p>This page needs JavaScript. <a href="../">Every neighborhood</a> also has a page of its own.</p></noscript>
  <div class="row hood-near mix-row js-only"><span id="mix-picks" style="display:contents"></span>
    <form class="mix-add"><input id="mix-q" list="mix-dl" placeholder="Add a neighborhood" aria-label="Add a neighborhood" autocomplete="off"><datalist id="mix-dl"></datalist>
      <button class="chip">Add</button></form>
    <button type="button" class="chip" id="mix-copy" hidden>Copy link</button></div>
  <p class="mix-note" id="mix-note" role="status"></p>
  <div class="pulse-wrap" id="hood-pulse" hidden></div>
  <p class="hood-empty" id="mix-start" hidden>Add a few neighborhoods to see their week in one list. The page's address keeps your choice, so you can bookmark or share it.</p>
{_bar_html(rows)}  <div id="hood-list"></div>
  </div>
<script type="application/json" id="mix-areas">{data}</script>
<script src="../panel.js?v={_version(event_panel.script())}"></script>
{_HOOD_JS}"""
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), ("Combined", "neighborhoods/mix/"))
    return _shell(meta, [crumbs], main_html, "", "../../")


def _middle(n):
    """(lat, lng) in the middle of a neighborhood's listings, for Near me and the map on /neighborhoods/."""
    from venues_geo import resolve_event_geo

    pts = [(g["lat"], g["lng"]) for g in (resolve_event_geo(e) or {} for e in n["events"]) if g.get("lat") and g.get("lng")]
    if not pts:
        return None
    mid = len(pts) // 2
    return sorted(p[0] for p in pts)[mid], sorted(p[1] for p in pts)[mid]


def _mostly(events, limit=3):
    """ "Comedy, music and theater": what a neighborhood has most of this week."""
    from collections import Counter

    cats = Counter(_cat_label(c) for c in ((e.get("category") or "").lower() for e in events) if c and c != "other")
    top = [c if i == 0 else c.lower() for i, (c, _n) in enumerate(cats.most_common(limit))]
    return ", ".join(top[:-1]) + f" and {top[-1]}" if len(top) > 1 else "".join(top)


def render_neighborhood_directory(hoods, site_url=None):
    import directory_pages
    from template import CITY_LABELS

    site_url = site_url or seo.get_site_url()
    listed = [s for s in hoods if area_info(s) and _listed(s, hoods)]
    meta = seo.build_seo_meta_tags(
        title=f"NYC Neighborhoods: Things to Do This Week · {seo.SITE_NAME}",
        description=f"This week's events neighborhood by neighborhood across {len(listed):,} New York City neighborhoods, "
                    "including " + ", ".join(h["name"] for h in NEIGHBORHOODS.values()) + ". Updated twice a day.",
        path="neighborhoods/", site_url=site_url)
    places = []
    for s in listed:
        info, events = area_info(s), seo._collapse_series(hoods[s]["events"])
        icon, hue = venue_pages._main_kind({"events": events})
        places.append({"slug": s, "name": info["name"], "city": info["borough"], "ll": _middle(hoods[s]), "events": events,
                       "line": _mostly(events), "count": len(events), "count_word": "this week", "icon": icon, "hue": hue,
                       "group": info["borough"], "alt": CITY_LABELS.get(info["borough"], "")})
    # Each listing once, though border places are in two neighborhoods and a daily one repeats all week
    week = sorted({id(e): e for s in listed for e in hoods[s]["events"]}.values(), key=lambda e: e["_time"])
    main_html = directory_pages.render(
        "neighborhoods", "NYC Neighborhoods", f"What's on over the next {NEIGHBORHOOD_DAYS} days, area by area. "
        "Places on a border count in both.", places,
        [(len(listed), "neighborhoods"), (len(seo._collapse_series(week)), "events this week")],
        "neighborhood", "Busy this week", "Find a neighborhood",
        extra='<a class="ch-qk" href="mix/" style="text-decoration:none">Combine areas</a>')
    return venue_pages._shell(meta, [venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"))], main_html, "", "../",
                              directory="neighborhoods")


def _shell(meta, ld_blocks, main_html, footer_lead, prefix):
    html = venue_pages._shell(meta, ld_blocks, main_html, footer_lead, prefix)
    html = html.replace("<style>", neighborhood_themes.FONTS_HEAD + "<style>", 1)
    return html.replace("</style>", _HOOD_CSS + "</style>", 1)


def write_neighborhood_pages(base_dir, hoods, site_url=None, pages=None):
    """Write /neighborhoods/ and every neighbourhood's page + feeds. Returns (files written, sitemap rows).
    pages: event_pages.event_page_index, so each listing knows the event page its details come from."""
    from export_feeds import write_page_feeds

    by_series = {event_pages.series_key(p["events"][0]): (slug, bool(p["events"][0].get("image") or p["events"][0].get("page_image"))) for slug, p in (pages or {}).items()}
    links = event_pages.link_counts(pages or {})
    for n in hoods.values():
        for e in n["events"]:
            e["_event_page"] = by_series.get(event_pages.series_key(e))
            e["_share_page"] = not event_pages.own_link(e.get("url"), links)

    site_url = site_url or seo.get_site_url()
    root = os.path.join(base_dir, "neighborhoods")
    os.makedirs(root, exist_ok=True)
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in hoods:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], [("neighborhoods/", "daily", "0.7")]
    path = os.path.join(root, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_neighborhood_directory(hoods, site_url))
    written.append(path)
    os.makedirs(os.path.join(root, "mix"), exist_ok=True)
    path = os.path.join(root, "mix", "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_mix_page(hoods, site_url))
    written.append(path)
    path = os.path.join(root, "areas.json")  # {name: slug} for the "another neighborhood" box
    with open(path, "w", encoding="utf-8") as f:
        json.dump({area_info(s)["name"]: s for s in hoods if area_info(s) and _listed(s, hoods)}, f,
                  ensure_ascii=False, separators=(",", ":"))
    written.append(path)
    path = os.path.join(root, "shapes.json")  # polygons, accents and subway lines for live combined-neighborhood maps
    with open(path, "w", encoding="utf-8") as f:
        json.dump(neighborhood_themes.shapes_payload(hoods), f, ensure_ascii=False, separators=(",", ":"))
    written.append(path)
    for name, js in (("reddit.js", reddit_js()), ("panel.js", event_panel.script())):
        if js:
            path = os.path.join(root, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(js)
            written.append(path)
    for slug, n in hoods.items():
        h = area_info(slug)
        if not h:
            continue
        d = os.path.join(root, slug)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_neighborhood_page(n, hoods, site_url))
        written.append(path)
        path = os.path.join(d, "week.json")  # the page script reads a nearby area's events from here
        with open(path, "w", encoding="utf-8") as f:
            json.dump(page_rows(n), f, ensure_ascii=False, separators=(",", ":"))
        written.append(path)
        written.extend(write_page_feeds(d, n["events"], f"neighborhoods/{slug}/", h["name"],
                                        f"This week's events in {h['name']}, New York.", site_url))
        if not is_thin_neighborhood(n):
            sitemap.append((f"neighborhoods/{slug}/", "daily", "0.7"))
    return written, sitemap
