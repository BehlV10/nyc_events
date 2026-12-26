"""Visual identity, polygon silhouettes, and MTA subway lines for NYC neighborhood pages.

Gives every neighborhood page its own look and feel without hand-designing 240+ templates:
- Real polygon outlines (from neighborhood_pages.NEIGHBORHOODS + nyc_neighborhoods.json) rendered
  as inline SVG stamps in the hero with live event pins plotted on top.
- Auto-matched MTA subway lines from nyc_subway.json.
- Four curated editorial archetypes (broadsheet, stage, waterfront, zine) + subway-trunk accent
  palettes, with bespoke overrides for flagship neighborhoods.
- A compact shapes.json payload so combined pages (/neighborhoods/a+b/ and /neighborhoods/mix/)
  can stitch adjacent polygons together or show a cross-city NYC corridor map live in the browser.
"""

import json
import math
import os
from collections import Counter
from functools import lru_cache
from html import escape

import nyc_geo
import venue_pages

_ROOT = os.path.dirname(os.path.abspath(__file__))

# Curated overrides for flagship neighborhoods: archetype, (light_accent, dark_accent), and local deck.
OVERRIDES = {
    "east-village": {
        "arch": "stage",
        "accent": ("#D9381E", "#FF6347"),
        "deck": "St. Mark's to Ave D — 4th St theaters, basement comedy, late-night vinyl & community gardens.",
    },
    "prospect-heights": {
        "arch": "broadsheet",
        "accent": ("#2D6A4F", "#52B788"),
        "deck": "Vanderbilt & Washington Aves, Grand Army Plaza, the Brooklyn Museum, Botanic Garden & Prospect Park.",
    },
    "crown-heights": {
        "arch": "broadsheet",
        "accent": ("#C85A32", "#F07B52"),
        "deck": "Franklin, Nostrand & Rogers Aves, Eastern Parkway, Weeksville Heritage Center & late-night listening bars.",
    },
    "astoria": {
        "arch": "waterfront",
        "accent": ("#B87D14", "#F0B429"),
        "deck": "Ditmars to 36th Ave — Museum of the Moving Image, Noguchi, Socrates Sculpture Park & Steinway nights.",
    },
    "bushwick": {
        "arch": "zine",
        "accent": ("#4D7C0F", "#A3E635"),
        "deck": "Jefferson to Myrtle-Wyckoff — warehouse club nights, DIY music rooms, open studios & late sets.",
    },
    "lower-east-side": {
        "arch": "zine",
        "accent": ("#DC2626", "#F87171"),
        "deck": "Houston to Canal — indie rock rooms, Orchard St galleries, basement comedy & late-night lounges.",
    },
    "williamsburg": {
        "arch": "zine",
        "accent": ("#4F46E5", "#818CF8"),
        "deck": "Bedford Ave to the East River — concert halls, rooftop listening bars, indie cinemas & waterfront markets.",
    },
    "greenpoint": {
        "arch": "waterfront",
        "accent": ("#0F766E", "#2DD4BF"),
        "deck": "Franklin & Manhattan Aves — vinyl bars, warehouses, indie bookstores & East River galleries.",
    },
    "bedford-stuyvesant": {
        "arch": "broadsheet",
        "accent": ("#1D4ED8", "#60A5FA"),
        "deck": "Tompkins & Lewis Aves — brownstone jazz parlors, indie bookstores & Fulton Street stages.",
    },
    "park-slope": {
        "arch": "broadsheet",
        "accent": ("#15803D", "#4ADE80"),
        "deck": "5th & 7th Aves along Prospect Park — neighborhood jazz rooms, author talks, trivia & family matinees.",
    },
    "west-village": {
        "arch": "stage",
        "accent": ("#9D174D", "#F472B6"),
        "deck": "Bleecker to Hudson — legendary jazz cellars, off-Broadway stages, comedy clubs & quiet side-street bars.",
    },
    "greenwich-village": {
        "arch": "stage",
        "accent": ("#B45309", "#FBBF24"),
        "deck": "Washington Square to MacDougal — late-night stand-up, folk rooms, talks & repertory film.",
    },
    "midtown-times-square": {
        "arch": "stage",
        "accent": ("#B91C1C", "#F87171"),
        "deck": "Broadway marquees, comedy clubs, concert halls & theater-district stages.",
    },
    "harlem": {
        "arch": "broadsheet",
        "accent": ("#9A3412", "#FB923C"),
        "deck": "Historic jazz rooms, uptown stages, literary salons & neighborhood dance nights.",
    },
    "chinatown-two-bridges": {
        "arch": "zine",
        "accent": ("#BE123C", "#FB7185"),
        "deck": "Doyers to East Broadway — underground art spaces, indie screenings & DIY shows.",
    },
    "long-island-city-hunters-point": {
        "arch": "waterfront",
        "accent": ("#7E22CE", "#C084FC"),
        "deck": "MoMA PS1, Gantry Plaza waterfront, brewery taprooms & Queens studio openings.",
    },
    "carroll-gardens-cobble-hill-gowanus-red-hook": {
        "arch": "waterfront",
        "accent": ("#0369A1", "#38BDF8"),
        "deck": "Gowanus music venues, Red Hook piers & breweries, and Carroll Gardens neighborhood bars.",
    },
    "ridgewood": {
        "arch": "zine",
        "accent": ("#65A30D", "#A3E635"),
        "deck": "Queens-Brooklyn border — DIY venues, listening bars, print shops & late-night dancefloors.",
    },
    "soho-little-italy-hudson-square": {
        "arch": "stage",
        "accent": ("#0F766E", "#2DD4BF"),
        "deck": "Cast-iron galleries, indie cinemas, downtown jazz rooms & Crosby Street pop-ups.",
    },
}

SUBWAY_PALETTE = {
    "1": ("#C82820", "#F87171"), "2": ("#C82820", "#F87171"), "3": ("#C82820", "#F87171"),
    "4": ("#157A3C", "#4ADE80"), "5": ("#157A3C", "#4ADE80"), "6": ("#157A3C", "#4ADE80"),
    "7": ("#8E2486", "#D946EF"),
    "A": ("#0039A6", "#60A5FA"), "C": ("#0039A6", "#60A5FA"), "E": ("#0039A6", "#60A5FA"),
    "B": ("#C84B11", "#FB923C"), "D": ("#C84B11", "#FB923C"), "F": ("#C84B11", "#FB923C"), "M": ("#C84B11", "#FB923C"),
    "G": ("#3D7A22", "#86EFAC"),
    "J": ("#855320", "#D97706"), "Z": ("#855320", "#D97706"),
    "L": ("#4B5563", "#A1A1AA"),
    "N": ("#A16207", "#FACC15"), "Q": ("#A16207", "#FACC15"), "R": ("#A16207", "#FACC15"), "W": ("#A16207", "#FACC15"),
}

MTA_BULLET_COLORS = {
    "1": ("#EE352E", "#fff"), "2": ("#EE352E", "#fff"), "3": ("#EE352E", "#fff"),
    "4": ("#00933C", "#fff"), "5": ("#00933C", "#fff"), "6": ("#00933C", "#fff"),
    "7": ("#B933AD", "#fff"),
    "A": ("#0039A6", "#fff"), "C": ("#0039A6", "#fff"), "E": ("#0039A6", "#fff"),
    "B": ("#FF6319", "#fff"), "D": ("#FF6319", "#fff"), "F": ("#FF6319", "#fff"), "M": ("#FF6319", "#fff"),
    "G": ("#6CBE45", "#fff"),
    "J": ("#996633", "#fff"), "Z": ("#996633", "#fff"),
    "L": ("#A7A9AC", "#fff"),
    "N": ("#FCCC0A", "#111"), "Q": ("#FCCC0A", "#111"), "R": ("#FCCC0A", "#111"), "W": ("#FCCC0A", "#111"),
}

BOROUGH_FALLBACK_ACCENT = {
    "manhattan": ("#B91C1C", "#F87171"),
    "brooklyn": ("#1D4ED8", "#60A5FA"),
    "queens": ("#B45309", "#FBBF24"),
    "bronx": ("#15803D", "#4ADE80"),
    "staten_island": ("#0369A1", "#38BDF8"),
}

PAPER_TINTS = {
    "broadsheet": ("#FAF7F2", "#121412"),
    "stage": ("#FBF9F6", "#111010"),
    "waterfront": ("#F7F9F8", "#101415"),
    "zine": ("#F6F7F3", "#0D0E0C"),
}

_LINE_ORDER = "1234567ACEBDFMGLJZNQRW"
_WATERFRONT_WORDS = (
    "beach", "bay", "harbor", "hook", "point", "island", "port", "pier",
    "park", "astoria", "greenpoint", "dumbo", "rockaway", "soundview", "river",
)

FONTS_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700'
    '&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">\n'
)


def _round(ring):
    out = []
    for x, y in ring:
        p = [round(x, 4), round(y, 4)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def _seg_dist(p, a, b):
    """(degrees from p to the line a-b, how far along it), degrees taken as a flat grid."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1e-18)))
    return ((p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dy) ** 2) ** 0.5, t


def _keep_corners(pts, tol):
    """Douglas-Peucker: drops a point only where the line without it stays within tol. The same line drawn the other way
    round gives the same points, so two neighbors keep one shared border."""
    keep, todo = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d, _p, i = max((_seg_dist(pts[i], pts[a], pts[b])[0], pts[i], i) for i in range(a + 1, b))
        if d > tol:
            keep.add(i)
            todo += [(a, i), (i, b)]
    return [pts[i] for i in sorted(keep)]


_WELD = 0.00015   # degrees: the source keeps shared borders to within 0.0001 of each other (scripts/build_neighborhoods.py)


def _simplify_together(rings, tol):
    """Simplify the rings of a whole map ([[x, y], ...], closed) so each keeps its shape and neighbors still meet."""
    rings = [[tuple(p) for p in (r if r[0] == r[-1] else [*r, r[0]])] for r in rings]
    # A border point only one neighbor has goes into the other's line too
    size, grid = 0.005, {}
    for n, r in enumerate(rings):
        for p in set(r):
            grid.setdefault((int(p[0] // size), int(p[1] // size)), []).append((p, n))
    welded = []
    for n, r in enumerate(rings):
        have, out = set(r), [r[0]]
        for a, b in zip(r, r[1:]):
            found = {}
            for gx in range(int((min(a[0], b[0]) - _WELD) // size), int((max(a[0], b[0]) + _WELD) // size) + 1):
                for gy in range(int((min(a[1], b[1]) - _WELD) // size), int((max(a[1], b[1]) + _WELD) // size) + 1):
                    for p, m in grid.get((gx, gy), ()):
                        if m != n and p not in have:
                            d, t = _seg_dist(p, a, b)
                            if d <= _WELD and 0 < t < 1:
                                found[p] = t
            have.update(found)
            out += sorted(found, key=found.get) + [b]
        welded.append(out)
    owners = {}
    for n, r in enumerate(welded):
        for p in r:
            owners.setdefault(p, set()).add(n)
    result = []
    for r in welded:
        ring, n = r[:-1], len(r) - 1
        ends = [i for i in range(n) if not owners[ring[i]] == owners[ring[i - 1]] == owners[ring[(i + 1) % n]]]   # where a border starts or stops
        if len(ends) < 2:   # an island, or an area inside one other: cut at a point both would choose, and at the one farthest from it
            a = min(range(n), key=lambda i: ring[i])
            ends = sorted({a, max(range(n), key=lambda i: ((ring[i][0] - ring[a][0]) ** 2 + (ring[i][1] - ring[a][1]) ** 2, ring[i]))})
        out = []
        for a, b in zip(ends, ends[1:] + [ends[0] + n]):
            out += _keep_corners([ring[i % n] for i in range(a, b + 1)], tol)[:-1]
        out = _round(out + out[:1])
        result.append(out if len(out) >= 4 else _round(r))
    return result


@lru_cache(maxsize=1)
def _subway_stations():
    try:
        with open(os.path.join(_ROOT, "nyc_subway.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


@lru_cache(maxsize=1)
def _nta_polys():
    try:
        with open(os.path.join(_ROOT, "nyc_neighborhoods.json"), encoding="utf-8") as f:
            raw = json.load(f)["neighborhoods"]
    except (OSError, ValueError, KeyError):
        return {}
    out = {}
    for name, entry in raw.items():
        slug = venue_pages.venue_slug(name)
        polys = [poly[0] for poly in entry.get("polygons", []) if len(poly[0]) >= 4]
        if polys:
            out[slug] = polys
    drawn = iter(_simplify_together([r for polys in out.values() for r in polys], 0.0003))   # about 30 m, a pixel or two
    out = {slug: [next(drawn) for _r in polys] for slug, polys in out.items()}
    return {slug: [r for r in rings if len(r) >= 4] or rings for slug, rings in out.items()}   # not the slivers a few meters wide


@lru_cache(maxsize=1)
def borough_silhouettes():
    try:
        with open(os.path.join(_ROOT, "nyc_boroughs.json"), encoding="utf-8") as f:
            raw = json.load(f)["boroughs"]
    except (OSError, ValueError, KeyError):
        return {}
    out = {}
    for bname, polys in raw.items():
        kept = [poly[0] for poly in polys if len(poly[0]) >= 12]
        if kept:
            out[bname] = kept
    drawn = iter(_simplify_together([r for polys in out.values() for r in polys], 0.001))   # only seen from far out
    return {bname: [next(drawn) for _r in polys] for bname, polys in out.items()}


def polys_for(slug):
    """Simplified [lng, lat] rings for any neighborhood slug."""
    import neighborhood_pages as N

    if slug in N.NEIGHBORHOODS:
        ring = [(lng, lat) for lat, lng in N.NEIGHBORHOODS[slug]["ring"]]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return [_round(ring)]
    return _nta_polys().get(slug, [])


@lru_cache(maxsize=512)
def subway_lines(slug):
    """MTA subway lines with a station inside or within 280m of this neighborhood."""
    polys = polys_for(slug)
    if not polys:
        return ()
    xs = [p[0] for r in polys for p in r]
    ys = [p[1] for r in polys for p in r]
    x0, x1, y0, y1 = min(xs) - 0.004, max(xs) + 0.004, min(ys) - 0.004, max(ys) + 0.004
    found = set()
    for _name, lstr, _sid, slat, slng in _subway_stations():
        if not (x0 <= slng <= x1 and y0 <= slat <= y1):
            continue
        if any(nyc_geo._in_ring(slng, slat, r) or nyc_geo._dist_to_ring_m(slng, slat, r) <= 280 for r in polys):
            for tok in lstr.split():
                if tok in MTA_BULLET_COLORS:
                    found.add(tok)
    return tuple(sorted(found, key=lambda c: _LINE_ORDER.index(c) if c in _LINE_ORDER else 99))


def subway_bullets_html(lines):
    if not lines:
        return ""
    spans = "".join(
        f'<span class="mta" style="background:{MTA_BULLET_COLORS[l][0]};color:{MTA_BULLET_COLORS[l][1]}">{l}</span>'
        for l in lines if l in MTA_BULLET_COLORS
    )
    return f'<span class="mta-row" role="img" aria-label="Subway lines {", ".join(lines)}">{spans}</span>' if spans else ""


def coords_label(slug):
    polys = polys_for(slug)
    if not polys:
        return ""
    pts = [p for r in polys for p in r]
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return f"{cy:.3f}°N · {abs(cx):.3f}°W"


def short_label(slug, name):
    if slug == "bedford-stuyvesant":
        return "Bed-Stuy"
    if slug == "prospect-heights":
        return "Prospect Heights"
    if len(name) > 26 and "-" in name:
        return name.split("-")[0].strip()
    return name


# What people call an area, for a map with no room for the full name
NICKNAMES = {
    "lower-east-side": "LES", "long-island-city-hunters-point": "LIC", "upper-west-side": "UWS", "upper-west-side-lincoln-square": "Lincoln Sq",
    "upper-west-side-manhattan-valley": "Manhattan Valley", "upper-east-side-lenox-hill-roosevelt-island": "UES", "upper-east-side-yorkville": "Yorkville",
    "upper-east-side-carnegie-hill": "Carnegie Hill", "financial-district-battery-park-city": "FiDi", "prospect-lefferts-gardens-wingate": "PLG",
    "stuyvesant-town-peter-cooper-village": "Stuy Town", "downtown-brooklyn-dumbo-boerum-hill": "Downtown BK", "midtown-times-square": "Times Sq",
    "east-midtown-turtle-bay": "Turtle Bay", "green-wood-cemetery": "Green-Wood", "co-op-city": "Co-op City", "washington-heights": "Wash Heights", "east-williamsburg": "E Williamsburg", "south-williamsburg": "S Williamsburg",
}


def nickname(slug, name):
    """A shorter name than short_label, or "": a common nickname, the first part of a joined name, or "Hts" for Heights."""
    label = short_label(slug, name)
    nick = NICKNAMES.get(slug) or label.split("-")[0].strip().replace(" Heights", " Hts")
    return nick if len(nick) < len(label) and label != "Bed-Stuy" else ""


def theme_for(slug, info, rows=()):
    """Visual identity dict for one neighborhood: arch, accent, accent_dark, paper_light, paper_dark, subway, deck, coords."""
    ov = OVERRIDES.get(slug, {})
    lines = subway_lines(slug)

    if "arch" in ov:
        arch = ov["arch"]
    else:
        n_low = (info.get("name") or "").lower()
        total = max(1, len(rows))
        night = sum(1 for r in rows if r.get("c") in ("nightlife", "clubbing", "party", "music", "dance")) / total
        stage = sum(1 for r in rows if r.get("c") in ("theater", "comedy", "film")) / total
        if any(w in n_low for w in _WATERFRONT_WORDS):
            arch = "waterfront"
        elif night >= 0.55 and len(rows) >= 4:
            arch = "zine"
        elif stage >= 0.35 and len(rows) >= 4:
            arch = "stage"
        else:
            arch = "broadsheet"

    if "accent" in ov:
        acc_l, acc_d = ov["accent"]
    elif lines and lines[0] in SUBWAY_PALETTE:
        acc_l, acc_d = SUBWAY_PALETTE[lines[0]]
    else:
        acc_l, acc_d = BOROUGH_FALLBACK_ACCENT.get(info.get("borough", ""), ("#2D6A4F", "#52B788"))

    paper_l, paper_d = PAPER_TINTS[arch]
    deck = ov.get("deck") or ""
    if not deck and rows:
        cats = Counter(r.get("c") for r in rows if r.get("c") and r.get("c") != "other")
        top = [c.title() for c, _ in cats.most_common(3)]
        if top:
            deck = f"This week's listings lean {', '.join(c.lower() for c in top)}."

    return {
        "arch": arch,
        "accent": acc_l,
        "accent_dark": acc_d,
        "paper_light": paper_l,
        "paper_dark": paper_d,
        "subway": lines,
        "deck": deck,
        "coords": coords_label(slug),
        "short": short_label(slug, info.get("name") or slug),
    }


ZOOM = 0.62  # how much of the map one neighborhood fills; the rest shows what's around it


@lru_cache(maxsize=1)
def _boxes():
    """{slug: (min lng, min lat, max lng, max lat)} for every outline, the hand-drawn neighborhoods first: they are
    drawn over the city areas they cover."""
    import neighborhood_pages as N

    out = {}
    for s in {**N.NEIGHBORHOODS, **N.city_areas()}:
        pts = [p for r in polys_for(s) for p in r]
        if pts:
            out[s] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    return out


def _clickable(slug, hoods):
    import neighborhood_pages as N

    return slug in hoods and bool(N.area_info(slug))


def surroundings_svg(slug, hoods, proj, unproj, width, height):
    """(outlines, names) of what's around a neighborhood, each a link to its page. The page's script turns a click into
    adding that neighborhood, and draws the same thing for combined ones (around() in neighborhood_v2.py: keep in step)."""
    import neighborhood_pages as N

    x0, y0 = unproj(0, height)
    x1, y1 = unproj(width, 0)
    boxes = _boxes()
    seen = [s for s, b in boxes.items() if s != slug and b[0] < x1 and b[2] > x0 and b[1] < y1 and b[3] > y0]

    def hit(s, x, y):
        b = boxes[s]
        return b[0] <= x <= b[2] and b[1] <= y <= b[3] and any(nyc_geo._in_ring(x, y, r) for r in polys_for(s))

    shapes = []
    for s in reversed(seen):
        d = "".join(f'M{"L".join(",".join(proj(*p)) for p in ring)}Z' for ring in polys_for(s))
        if _clickable(s, hoods):
            name = escape(N.area_info(s)["name"])
            shapes.append(f'<a href="../{s}/" class="ctx" tabindex="-1" data-map-add="{s}" data-name="{name}" data-short="{N.area_token(s)}">'
                          f'<title>{name}</title><path d="{d}"/></a>')
        else:
            shapes.append(f'<path class="ctx" d="{d}"/>')

    # A name goes where most of its area shows, clear of the other names and of the neighborhood itself. The full name if
    # it stays inside its area (or runs over water), else a nickname such as LES or LIC
    def owner(px, py):
        at = unproj(px, py)
        return slug if hit(slug, *at) else next((s for s in seen if hit(s, *at)), None)

    cells = {}
    for px in range(6, width, 12):
        for py in range(6, height, 12):
            s = owner(px, py)
            if s and s != slug:
                cells.setdefault(s, []).append((px, py))
    used, taken, names = set(), [], []
    for s, spots in sorted(cells.items(), key=lambda kv: -len(kv[1])):
        if len(spots) < 5 or len(names) == 14 or not _clickable(s, hoods):
            continue
        full = N.area_info(s)["name"]
        text, nick = short_label(s, full), nickname(s, full)
        mx, my = (sum(p[i] for p in spots) / len(spots) for i in (0, 1))
        spots.sort(key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2)

        def place(label, inside):
            half = len(label) * 2.15 + 2
            for px, py in spots:
                if (px - half < 2 or px + half > width - 2 or py < 10 or py > height - 6
                        or any(abs(px - tx) < half + th and abs(py - ty) < 11 for tx, ty, th in taken)):
                    continue
                under = [owner(px + k * half, py) for k in (-1, -.6, -.3, 0, .3, .6, 1)]
                if slug not in under and not (inside and any(o not in (s, None) for o in under)):
                    return px, py, half
            return None

        for label, inside in ((text, True), (nick or text, False)):
            if label in used or (label == text and len(spots) < 9):
                continue
            at = place(label, inside)
            if at:
                used.add(label)
                taken.append(at)
                names.append(f'<text class="ctx-name" x="{at[0]}" y="{at[1] + 2}">{escape(label.upper())}</text>')
                break
    return "".join(shapes), "".join(names)


def hero_svg(slug, rows, hoods=None, width=300, height=176):
    """Inline SVG outline of this neighborhood among the ones around it, with this week's geocoded event pins on top."""
    polys = polys_for(slug)
    if not polys:
        return ""
    xs = [p[0] for r in polys for p in r]
    ys = [p[1] for r in polys for p in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cos_lat = math.cos(math.radians((y0 + y1) / 2))
    dx = max((x1 - x0) * cos_lat, 0.004)
    dy = max(y1 - y0, 0.004)
    scale = min(width * ZOOM / dx, height * ZOOM / dy)
    ox = (width - dx * scale) / 2
    oy = (height - dy * scale) / 2

    def proj(lng, lat):
        px = ox + (lng - x0) * cos_lat * scale
        py = height - oy - (lat - y0) * scale
        return f"{px:.1f}", f"{py:.1f}"

    def unproj(px, py):
        return x0 + (px - ox) / (cos_lat * scale), y0 + (height - oy - py) / scale

    around, names = surroundings_svg(slug, hoods or {}, proj, unproj, width, height)
    paths = "".join(
        f'<path class="here" d="M{"L".join(",".join(proj(p[0], p[1])) for p in ring)}Z" fill="var(--card)"/>'
        f'<path class="here" d="M{"L".join(",".join(proj(p[0], p[1])) for p in ring)}Z" '
        f'fill="var(--hood-accent)" fill-opacity=".16" stroke="var(--hood-accent)" stroke-width="2" stroke-linejoin="round"/>'
        for ring in polys
    )

    seen_pts, circles = set(), []
    for r in rows:
        ll = r.get("ll")
        if not ll:
            continue
        try:
            lat, lng = (float(v) for v in ll.split(","))
        except ValueError:
            continue
        key = (round(lat, 4), round(lng, 4))
        if key in seen_pts:
            continue
        seen_pts.add(key)
        px, py = proj(lng, lat)
        rad = "3.8" if (r.get("q") or 0) >= 5 else "2.8"
        title = escape(f"{r.get('n', '')} @ {r.get('v', '')}")
        circles.append(
            f'<circle cx="{px}" cy="{py}" r="{rad}" fill="var(--hood-accent)" stroke="var(--bg)" stroke-width="1.1">'
            f"<title>{title}</title></circle>"
        )

    pin_note = f"{len(seen_pts)} venue{'s' if len(seen_pts) != 1 else ''} mapped" if seen_pts else "Neighborhood outline"
    return (
        f'<div class="hood-map-card" id="hood-hero-map">'
        f'<svg class="hood-svg" viewBox="0 0 {width} {height}" role="img" aria-label="Map of the neighborhood and the ones around it">'
        f"{around}{paths}{''.join(circles)}{names}</svg>"
        f'<div class="hood-map-cap"><span id="hood-map-cap-l">Pick an area to add it</span>'
        f'<span id="hood-map-cap-r">{pin_note}</span></div></div>'
    )


def nyc_outline_svg(width=300, height=176, pad=12):
    """Minimal NYC borough silhouette for the empty /neighborhoods/mix/ hero so adding neighborhoods never jumps."""
    boros = borough_silhouettes()
    rings = [r for b in ("manhattan", "brooklyn", "queens", "bronx") for r in boros.get(b, ())]
    if not rings:
        return '<div class="hood-map-card" id="hood-hero-map"><div class="hood-svg"></div></div>'
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cos_lat = math.cos(math.radians((y0 + y1) / 2))
    dx, dy = max((x1 - x0) * cos_lat, 0.01), max(y1 - y0, 0.01)
    scale = min((width - pad * 2) / dx, (height - pad * 2) / dy)
    ox, oy = (width - dx * scale) / 2, (height - dy * scale) / 2

    def proj(lng, lat):
        return f"{ox + (lng - x0) * cos_lat * scale:.1f},{height - oy - (lat - y0) * scale:.1f}"

    paths = "".join(
        f'<path d="M{"L".join(proj(p[0], p[1]) for p in r)}Z" fill="currentColor" fill-opacity=".07" '
        f'stroke="currentColor" stroke-opacity=".2" stroke-width=".8"/>'
        for r in rings
    )
    return (
        f'<div class="hood-map-card" id="hood-hero-map">'
        f'<svg class="hood-svg" viewBox="0 0 {width} {height}" role="img" aria-label="New York City map">{paths}</svg>'
        f'<div class="hood-map-cap"><span>Pick neighborhoods to stitch</span><span>NYC</span></div></div>'
    )


def shapes_payload(hoods):
    """Compact JSON payload written to /neighborhoods/shapes.json for live combined-neighborhood maps & theming."""
    import neighborhood_pages as N

    every = {**N.NEIGHBORHOODS, **N.city_areas()}
    out_hoods = {}
    for slug, info in every.items():
        polys = polys_for(slug)
        if not polys:
            continue
        rows = N.page_rows(hoods[slug]) if slug in hoods else ()
        t = theme_for(slug, info, rows)
        out_hoods[slug] = {
            "p": polys,
            "a": [t["accent"], t["accent_dark"]],
            "s": t["short"],
            "b": info.get("borough", ""),
            "m": list(t["subway"]),
            "n": info["name"],
            "k": nickname(slug, info["name"]),
            **({"t": N.area_token(slug)} if _clickable(slug, hoods) else {}),   # none: drawn on the maps, but has no page
        }
    return {"hoods": out_hoods, "boroughs": borough_silhouettes()}
