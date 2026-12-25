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
    "harlem-north": {
        "arch": "broadsheet",
        "accent": ("#9A3412", "#FB923C"),
        "deck": "Historic jazz rooms, uptown stages, literary salons & neighborhood dance nights.",
    },
    "harlem-south": {
        "arch": "broadsheet",
        "accent": ("#9A3412", "#FB923C"),
        "deck": "116th to 125th — jazz clubs, community arts centers, live music & neighborhood galleries.",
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


def _simplify(ring, max_pts=34):
    if len(ring) <= max_pts:
        pts = ring
    else:
        step = max(1, len(ring) // max_pts)
        pts = ring[::step]
        if pts[-1] != ring[-1]:
            pts.append(ring[-1])
    return [[round(p[0], 4), round(p[1], 4)] for p in pts]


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
        polys = [_simplify(poly[0], 34) for poly in entry.get("polygons", []) if len(poly[0]) >= 4]
        if polys:
            out[slug] = polys
    return out


@lru_cache(maxsize=1)
def borough_silhouettes():
    try:
        with open(os.path.join(_ROOT, "nyc_boroughs.json"), encoding="utf-8") as f:
            raw = json.load(f)["boroughs"]
    except (OSError, ValueError, KeyError):
        return {}
    out = {}
    for bname, polys in raw.items():
        kept = [_simplify(poly[0], 40) for poly in polys if len(poly[0]) >= 12]
        if kept:
            out[bname] = kept
    return out


def polys_for(slug):
    """Simplified [lng, lat] rings for any neighborhood slug."""
    import neighborhood_pages as N

    if slug in N.NEIGHBORHOODS:
        ring = [(lng, lat) for lat, lng in N.NEIGHBORHOODS[slug]["ring"]]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return [_simplify(ring, 45)]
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
    return tuple(sorted(found, key=lambda c: _LINE_ORDER.index(c) if c in _LINE_ORDER else 99)[:6])


def subway_bullets_html(lines):
    if not lines:
        return ""
    spans = "".join(
        f'<span class="mta" style="background:{MTA_BULLET_COLORS[l][0]};color:{MTA_BULLET_COLORS[l][1]}">{l}</span>'
        for l in lines if l in MTA_BULLET_COLORS
    )
    return f'<span class="mta-row" aria-label="Subway lines {", ".join(lines)}">{spans}</span>' if spans else ""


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


def hero_svg(slug, rows, width=300, height=180, pad=14):
    """Inline SVG silhouette of this neighborhood with this week's geocoded event pins plotted on top."""
    polys = polys_for(slug)
    if not polys:
        return ""
    xs = [p[0] for r in polys for p in r]
    ys = [p[1] for r in polys for p in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cos_lat = math.cos(math.radians((y0 + y1) / 2))
    dx = max((x1 - x0) * cos_lat, 0.004)
    dy = max(y1 - y0, 0.004)
    scale = min((width - pad * 2) / dx, (height - pad * 2) / dy)
    ox = (width - dx * scale) / 2
    oy = (height - dy * scale) / 2

    def proj(lng, lat):
        px = ox + (lng - x0) * cos_lat * scale
        py = height - oy - (lat - y0) * scale
        return f"{px:.1f}", f"{py:.1f}"

    paths = "".join(
        f'<path d="M{"L".join(",".join(proj(p[0], p[1])) for p in ring)}Z" '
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
        f'<svg class="hood-svg" viewBox="0 0 {width} {height}" role="img" aria-label="Neighborhood outline map">'
        f"{paths}{''.join(circles)}</svg>"
        f'<div class="hood-map-cap"><span id="hood-map-cap-l">Neighborhood footprint</span>'
        f'<span id="hood-map-cap-r">{pin_note}</span></div></div>'
    )


def nyc_outline_svg(width=300, height=176, pad=12):
    """Minimal NYC borough silhouette for the empty /neighborhoods-v2/mix/ hero so adding neighborhoods never jumps."""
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
        }
    return {"hoods": out_hoods, "boroughs": borough_silhouettes()}
