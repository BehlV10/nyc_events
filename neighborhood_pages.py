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
"""

import os
import re
import shutil
from datetime import datetime, timedelta
from html import escape

import nyc_geo
import seo
import venue_pages
from scrapers import EASTERN

NEIGHBORHOOD_DAYS = 7
PER_DAY = 30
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
    version of a hand-drawn one. Unpinned events: the feed's tag, for the hand-drawn four only."""
    if "_hoods" in e and geo is None:
        return e["_hoods"]
    geo = _usable_geo(e, geo)
    if geo is not None and geo.get("lat") is not None:
        lat, lng = geo["lat"], geo["lng"]
        drawn = _near_outlines(lat, lng)
        city = [s for s in (venue_pages.venue_slug(n) for n in nyc_geo.areas_at(lat, lng)) if s not in NEIGHBORHOODS]
        slugs = (drawn[:1] + city + drawn[1:]) if drawn and neighborhood_at(lat, lng) else city + drawn
    else:
        tag = _tag_slug(e)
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
    """What the page shows: repeating listings once, at most PER_DAY a day."""
    return seo._share_across_days(seo._collapse_series(n["events"]), PER_DAY * NEIGHBORHOOD_DAYS)


def _card(e):
    from template import _is_event_free

    t = e["_time"]
    when = t.strftime("%-I:%M %p") if (t.hour or t.minute) and not e.get("_time_unknown") else "All day"
    if _is_event_free(e):
        badge = '<span class="badge free">Free</span>'
    elif e.get("price"):
        badge = f'<span class="badge price">{escape(str(e["price"]))[:24]}</span>'
    else:
        badge = ""
    venue = e.get("venue") or e.get("_source_venue") or ""
    href = venue_pages.venue_href(e, "../../")
    venue_html = (f'<a href="{escape(href)}">{escape(venue)}</a>' if href and venue else escape(venue))
    cat = (e.get("category") or "").title()
    line = " · ".join(x for x in (venue_html, escape(cat)) if x)
    also = f'<div class="also">{escape(e["_also"])}</div>' if e.get("_also") else ""
    return (f'<article class="card"><div class="meta"><time datetime="{t.isoformat()}">{when}</time><span>{badge}</span></div>'
            f'<h3><a href="{escape(e.get("url") or "../../")}" target="_blank" rel="noopener">{escape(e.get("name") or "Event")}</a></h3>'
            + (f'<div class="venue">{line}</div>' if line else "") + also + "</article>")


def _day_sections(events):
    sections, cards, cur = [], [], None
    for e in events:
        d = e["_time"].date()
        if d != cur:
            if cards:
                sections.append(f'<div class="grid">{"".join(cards)}</div>')
                cards = []
            sections.append(f'<h2 class="day">{e["_time"].strftime("%A, %B")} {d.day}</h2>')
            cur = d
        cards.append(_card(e))
    if cards:
        sections.append(f'<div class="grid">{"".join(cards)}</div>')
    return "\n".join(sections)


_HOOD_CSS = """
  .hood-about { color:var(--muted); margin:8px 0 0; max-width:760px; }
  .hood-cal { margin:10px 0 0; }
  .hood-cal a { color:var(--accent); text-decoration:none; font-weight:600; }
  .card .also { color:var(--muted); font-size:12px; margin-top:4px; }
  .card .venue a { color:inherit; }
"""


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
    picks = [s for s in dict.fromkeys(order) if s != slug and _listed(s, hoods)][:limit]
    lis = "".join(f'<li><a href="../{o}/">{escape(area_info(o)["name"])}<span>{escape(_borough_label(o))} · '
                  f'{event_count(hoods[o]) if o in hoods else 0:,} this week</span></a></li>' for o in picks)
    return (f'<nav class="nearby" aria-label="Other neighborhoods"><h2>Nearby and other neighborhoods</h2><ul>{lis}</ul>'
            f'<p><a href="../">All neighborhoods</a></p></nav>')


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
    if shown:
        count = (f"{total:,} event{'s' if total != 1 else ''} in the next {NEIGHBORHOOD_DAYS} days"
                 + (f"; the first {PER_DAY} each day are shown here, the calendar has them all" if total > len(shown) else "")
                 + ".")
        body = f'<div class="count">{count}</div>\n  {_day_sections(shown)}'
    else:
        body = '<div class="count">Nothing listed here in the next week yet. The calendar updates twice a day.</div>'
    main_html = f"""  <div class="hero">
    <h1>Things to do in {escape(h['place'])} this week</h1>
    <p class="hood-about">{escape(borough)}{(": " + escape(h["about"])) if h.get("about") else ""}</p>
    <p class="hood-cal"><a href="{escape(_calendar_href(slug))}">See it on the map and calendar →</a></p>
  </div>
  {body}
  {_others_html(slug, hoods)}"""
    lead = f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, h["name"])}</p>'
    return _shell(meta, [lst, crumbs], main_html, lead, "../../")


def render_neighborhood_directory(hoods, site_url=None):
    from template import CITY_LABELS

    site_url = site_url or seo.get_site_url()
    listed = [s for s in hoods if area_info(s) and _listed(s, hoods)]
    meta = seo.build_seo_meta_tags(
        title=f"NYC Neighborhoods: Things to Do This Week · {seo.SITE_NAME}",
        description=f"This week's events neighborhood by neighborhood across {len(listed):,} New York City neighborhoods, "
                    "including " + ", ".join(h["name"] for h in NEIGHBORHOODS.values()) + ". Updated twice a day.",
        path="neighborhoods/", site_url=site_url)
    groups = []
    for city in ("manhattan", "brooklyn", "queens", "bronx", "staten_island"):
        slugs = sorted((s for s in listed if area_info(s)["borough"] == city), key=lambda s: area_info(s)["name"])
        if not slugs:
            continue
        lis = "".join(f'<li><a href="{s}/">{escape(area_info(s)["name"])}<span>{event_count(hoods[s]):,} events this week'
                      f'</span></a></li>' for s in slugs)
        groups.append(f'<h2>{escape(CITY_LABELS.get(city, city.title()))}</h2><ul>{lis}</ul>')
    main_html = f"""  <div class="hero">
    <h1>NYC Neighborhoods</h1>
    <p>What's on this week, neighborhood by neighborhood. Each page lists the next {NEIGHBORHOOD_DAYS} days and has its own calendar feed; places on a border are listed in both neighborhoods.</p>
  </div>
  <div class="venue-dir">{"".join(groups)}</div>"""
    return _shell(meta, [venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"))], main_html, "", "../")


def _shell(meta, ld_blocks, main_html, footer_lead, prefix):
    html = venue_pages._shell(meta, ld_blocks, main_html, footer_lead, prefix)
    return html.replace("</style>", _HOOD_CSS + "</style>", 1)


def write_neighborhood_pages(base_dir, hoods, site_url=None):
    """Write /neighborhoods/ and every neighbourhood's page + feeds. Returns (files written, sitemap rows)."""
    from export_feeds import write_page_feeds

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
        written.extend(write_page_feeds(d, n["events"], f"neighborhoods/{slug}/", h["name"],
                                        f"This week's events in {h['name']}, New York.", site_url))
        if not is_thin_neighborhood(n):
            sitemap.append((f"neighborhoods/{slug}/", "daily", "0.7"))
    return written, sitemap
