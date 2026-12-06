"""A page per NYC venue: /venues/<slug>/, plus the /venues/ directory.

Events are gone the day after they happen, so they don't get URLs of their own. Venues last for
years, and "Bell House events" or "Smalls Jazz Club tonight" is how people actually search, so
the venue is the entity that gets a page.

Only venues with a hand-checked pin get a page (venues_geo._pin_of: VENUE_COORDINATES,
VENUE_RULES and venue_pins.json). Those have a canonical name and street address, so one venue
spelled five ways by five feeds is still one page, and a page never sits under a feed's
misspelling. Venues outside the five boroughs are left out.

A venue with at least one upcoming event gets a page. Fewer than VENUE_MIN_EVENTS keeps it
noindex and out of the sitemap (the same thin-page rule as the guides, see seo.is_thin), so a
venue that has a quiet month doesn't 404 but isn't put in front of search engines either.
Each page also gets its own feed.xml and events.ics.
"""

import json
import os
import re
import shutil
from datetime import datetime
from html import escape
from urllib.parse import quote

import hub_theme
import seo
from newsletter import newsletter_signup_html
from scrapers import EASTERN

VENUE_MIN_EVENTS = 3
MAX_CARDS = 150
_SKIP_CATEGORIES = ("services", "dance class")


def venue_slug(name):
    s = (name or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def venue_href(e, prefix="../"):
    """Link to the event's venue page (see venue_index), or None."""
    slug = e.get("_venue_slug")
    return f"{prefix}venues/{slug}/" if slug else None


# Words that only say which city or borough a place is in ("Brooklyn, NY 11225 United States").
_PLACE_WORDS = {"new", "york", "ny", "nyc", "city", "united", "states", "usa", "us", "of", "america", "manhattan",
                "brooklyn", "queens", "bronx", "the", "staten", "island", "kings", "county", "richmond"}
_STREET_END = re.compile(r"\b(?:st|street|ave|avenue|av|blvd|boulevard|rd|road|pl|place|pkwy|parkway|dr|drive|ln|lane|"
                         r"way|ter|terrace|sq|square|plaza|hwy|highway|broadway|bowery)\.?$", re.I)
_NUMBERED = re.compile(r"^\d+[a-z]?(?:-\d+)?\s+\S", re.I)
_STREET_ABBR = (("avenue", "Ave"), ("street", "St"), ("place", "Pl"), ("road", "Rd"), ("boulevard", "Blvd"),
                ("parkway", "Pkwy"), ("drive", "Dr"), ("lane", "Ln"), ("terrace", "Ter"))


def _place_only(text):
    words = re.findall(r"[a-z]+|\d+", text.lower())
    return bool(words) and all(w in _PLACE_WORDS or re.fullmatch(r"\d{5}|\d{4}", w) for w in words)


def _streetish(text):
    t = text.strip()
    return bool(_NUMBERED.match(t) or _STREET_END.search(t))


def display_venue(name):
    """A feed's venue name tidied for a listing: "Bar Bayeux (Brooklyn, NY)" -> "Bar Bayeux", "1561 Bedford Ave
    Brooklyn, NY 11225 United States" -> "1561 Bedford Ave", "Salon on Kingston, Kingston Avenue, Brooklyn, NY,
    USA" -> "Salon on Kingston", "THE BLUE ROOM BAR" -> "The Blue Room Bar". Parentheses that say something
    ("in St. John's Park", "RSVP for address") stay."""
    s = re.sub(r"\s+", " ", (name or "")).strip()
    while True:
        m = re.search(r"\s*\(([^()]*)\)\s*$", s)
        if not m or m.start() == 0:
            break
        inner = m.group(1)
        if not all(_place_only(p) or _streetish(p) for p in inner.split(",") if p.strip()):
            break
        s = s[:m.start()].strip()
    segs = [p.strip() for p in s.split(",") if p.strip()]
    while len(segs) > 1 and _place_only(segs[-1]):
        segs.pop()
    if len(segs) > 1 and not _NUMBERED.match(segs[0]):
        segs = [segs[0]] + [p for p in segs[1:] if not _streetish(p)]
    s = ", ".join(segs) or s
    if _NUMBERED.match(s):  # an address standing in for the name: keep the street
        s = re.sub(r"\s*#.*$", "", s)
        words = s.split()
        while len(words) > 2 and _place_only(words[-1]):
            words.pop()
        s = " ".join(words)
    if s.isupper() and " " in s:
        s = re.sub(r"\b([a-z])", lambda m: m.group(1).upper(), s.lower())
    return s.rstrip(" ,") or (name or "").strip()


def street_line(e):
    """The street address of an event's venue for a listing ("1066 Nostrand Ave"), or "" when there is no
    numbered street address or the venue name already is one."""
    if _NUMBERED.match(display_venue(e.get("venue") or "")):
        return ""
    for seg in (e.get("address") or "").split(","):
        seg = re.sub(r"\s*#.*$", "", seg.strip())
        if _NUMBERED.match(seg) and _streetish(seg):
            if seg.isupper():
                seg = re.sub(r"\b([a-z])", lambda m: m.group(1).upper(), seg.lower())
            for long, short in _STREET_ABBR:
                seg = re.sub(rf"\b{long}\b\.?", short, seg, flags=re.I)
            return seg
    return ""


def venue_key(e):
    """The venue page slug an event belongs to, or None when its venue has no hand-checked pin."""
    from venues_geo import _pin_of

    hit = _pin_of(e)
    return venue_slug(hit[0]) if hit else None


def venue_index(dated):
    """{slug: venue} for every pinned NYC venue with upcoming events, events in start order.
    A venue is {"slug", "name", "address", "neighborhood", "city", "lat", "lng", "events"}.
    Each event listed on a venue page is tagged e["_venue_slug"], so the calendar and the guides
    link a venue name to its page only when that page exists and lists the event."""
    from template import _event_city, listing_sold_out
    from venues_geo import _pin_of

    out, outside = {}, set()
    for e in seo._upcoming(dated):
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or listing_sold_out(e):
            continue
        hit = _pin_of(e)
        if not hit:
            continue
        name, (lat, lng, neigh, addr, _cname) = hit
        slug = venue_slug(name)
        if not slug or slug in outside:
            continue
        v = out.get(slug)
        if v is None:
            geo = {"lat": lat, "lng": lng, "venue": name, "neighborhood": neigh, "address": addr}
            city = _event_city(name, "", geo=geo, event={"address": addr})
            if city == "other":
                outside.add(slug)
                continue
            v = out[slug] = {"slug": slug, "name": name, "address": addr or "", "neighborhood": neigh or "",
                             "city": city, "lat": lat, "lng": lng, "events": []}
        v["events"].append(e)
        e["_venue_slug"] = slug
    return out


def is_thin_venue(v):
    return len(v["events"]) < VENUE_MIN_EVENTS


def _borough(v):
    from template import CITY_LABELS

    return CITY_LABELS.get(v["city"], "") if v["city"] not in ("citywide", "other") else ""


def _where_line(v):
    return ", ".join(x for x in (v["neighborhood"], _borough(v)) if x)


def _maps_url(v):
    q = f"{v['name']}, {v['address']}" if v["address"] else f"{v['lat']},{v['lng']}"
    return "https://www.google.com/maps/search/?api=1&query=" + quote(q)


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
    cat = (e.get("category") or "").title()
    return (f'<article class="card"><div class="meta"><time datetime="{t.isoformat()}">{when}</time><span>{badge}</span></div>'
            f'<h3><a href="{escape(e.get("url") or "../../")}" target="_blank" rel="noopener">{escape(e.get("name") or "Event")}</a></h3>'
            + (f'<div class="venue">{escape(cat)}</div>' if cat else "") + "</article>")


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


_VENUE_CSS = """
  .venue-where { color:var(--muted); margin:6px 0 0; }
  .venue-where a { color:var(--accent); text-decoration:none; }
  .nearby { margin:36px 0 0; }
  .nearby h2 { font-size:16px; margin:0 0 10px; }
  .nearby ul, .venue-dir ul { list-style:none; padding:0; margin:0; display:grid; gap:8px;
                              grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); }
  .nearby a, .venue-dir a { color:var(--fg); text-decoration:none; font-weight:600; }
  .nearby a:hover, .venue-dir a:hover { color:var(--accent); }
  .nearby span, .venue-dir span { display:block; color:var(--muted); font-size:12px; font-weight:400; }
  .venue-dir h2 { font-size:18px; margin:28px 0 12px; }
"""


def _shell(meta, ld_blocks, main_html, footer_lead, prefix):
    ld = "\n".join(f'<script type="application/ld+json">{json.dumps(b, ensure_ascii=False)}</script>' for b in ld_blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{ld}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{_VENUE_CSS}</style>
</head>
<body>
<header>
  <a href="{prefix}" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(None, prefix)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
{main_html}
</main>
{newsletter_signup_html(prefix)}
<footer>{footer_lead}
  {seo.site_footer_links(prefix)}</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def _crumbs(site_url, *trail):
    items = [(seo.SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": seo.page_url(p, site_url)}
                                for i, (n, p) in enumerate(items)]}


def _nearby(v, venues, limit=8):
    """Other venues with pages in the same neighborhood (else borough), busiest first."""
    others = [o for o in venues.values() if o["slug"] != v["slug"] and not is_thin_venue(o)]
    same = [o for o in others if v["neighborhood"] and o["neighborhood"] == v["neighborhood"]]
    if len(same) < 3:
        same += [o for o in others if o["city"] == v["city"] and o not in same]
    return sorted(same, key=lambda o: -len(o["events"]))[:limit]


def render_venue_page(v, venues, site_url=None):
    site_url = site_url or seo.get_site_url()
    path = f"venues/{v['slug']}/"
    events = v["events"]
    n = len(events)
    where = _where_line(v)
    sample = "; ".join(dict.fromkeys(e.get("name") or "" for e in events[:6]))[:160]
    desc = (f"Upcoming events at {v['name']}{f' ({where})' if where else ''}: {n:,} listing{'s' if n != 1 else ''}"
            f"{f', including {sample}' if sample else ''}. Updated twice a day.")
    meta = seo.build_seo_meta_tags(
        title=f"{v['name']} Events & Tickets · {seo.SITE_NAME}", description=desc, path=path,
        site_url=site_url, noindex=is_thin_venue(v), feed_path=f"{path}feed.xml",
        feed_title=f"{v['name']} · {seo.SITE_NAME}")
    place = {"@context": "https://schema.org", "@type": "Place", "name": v["name"], "url": seo.page_url(path, site_url),
             "geo": {"@type": "GeoCoordinates", "latitude": v["lat"], "longitude": v["lng"]},
             "address": {"@type": "PostalAddress", "streetAddress": v["address"], "addressLocality": _borough(v) or "New York",
                         "addressRegion": "NY", "addressCountry": "US"}}
    items = [s for s in (seo.event_schema(e, site_url) for e in events[:50]) if s]
    if items:
        place["event"] = items
    crumbs = _crumbs(site_url, ("Venues", "venues/"), (v["name"], path))

    shown = events[:MAX_CARDS]
    more = f"Showing the next {len(shown):,} of {n:,} upcoming events." if n > len(shown) else f"{n:,} upcoming event{'s' if n != 1 else ''}."
    addr = escape(v["address"]) if v["address"] else "Map"
    where_html = (f'<p class="venue-where">{escape(where)}{" · " if where else ""}'
                  f'<a href="{escape(_maps_url(v))}" target="_blank" rel="noopener">{addr}</a></p>')
    nearby = _nearby(v, venues)
    nearby_html = ""
    if nearby:
        lis = "".join(f'<li><a href="../{o["slug"]}/">{escape(o["name"])}<span>{escape(_where_line(o))} · '
                      f'{len(o["events"]):,} upcoming</span></a></li>' for o in nearby)
        nearby_html = f'<nav class="nearby" aria-label="Nearby venues"><h2>More venues nearby</h2><ul>{lis}</ul></nav>'
    main_html = f"""  <div class="hero">
    <h1>{escape(v['name'])}</h1>
    {where_html}
  </div>
  {f'<div class="count">{more}</div>' if more else ''}
  {_day_sections(shown)}
  {nearby_html}"""
    lead = f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, v["name"])}</p>'
    return _shell(meta, [place, crumbs], main_html, lead, "../../")


def render_venue_directory(venues, site_url=None):
    """/venues/: every venue that has an indexable page, by borough, busiest first."""
    from template import CITY_LABELS

    site_url = site_url or seo.get_site_url()
    listed = [v for v in venues.values() if not is_thin_venue(v)]
    meta = seo.build_seo_meta_tags(
        title=f"NYC Venues: Upcoming Events at {len(listed):,} Clubs, Bars, Theaters & Stages · {seo.SITE_NAME}",
        description=f"Upcoming concerts, comedy, theater, and parties at {len(listed):,} New York City venues, "
                    "from jazz clubs and comedy cellars to parks and concert halls. Updated twice a day.",
        path="venues/", site_url=site_url)
    groups = []
    order = [k for k in CITY_LABELS if k not in ("other",)] + ["citywide"]
    for city in dict.fromkeys(order):
        vs = sorted((v for v in listed if v["city"] == city), key=lambda v: -len(v["events"]))
        if not vs:
            continue
        lis = "".join(f'<li><a href="{v["slug"]}/">{escape(v["name"])}<span>{escape(v["neighborhood"] or "")}'
                      f'{" · " if v["neighborhood"] else ""}{len(v["events"]):,} upcoming</span></a></li>' for v in vs)
        groups.append(f'<h2>{escape(CITY_LABELS.get(city, "Citywide"))}</h2><ul>{lis}</ul>')
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "NYC venues",
          "url": seo.page_url("venues/", site_url),
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": seo.page_url(f"venues/{v['slug']}/", site_url),
                               "name": v["name"]}
                              for i, v in enumerate(sorted(listed, key=lambda v: -len(v["events"]))[:100])]}
    main_html = f"""  <div class="hero">
    <h1>NYC Venues</h1>
    <p>What's on at {len(listed):,} New York City venues. Each page lists the venue's upcoming events and has its own calendar feed.</p>
  </div>
  <div class="venue-dir">{"".join(groups)}</div>"""
    return _shell(meta, [ld, _crumbs(site_url, ("Venues", "venues/"))], main_html, "", "../")


def write_venue_pages(base_dir, venues, site_url=None):
    """Write /venues/ and every venue's page + feeds. Returns (files written, sitemap rows).
    Folders under venues/ left over from an earlier local build are removed."""
    from export_feeds import write_page_feeds

    site_url = site_url or seo.get_site_url()
    root = os.path.join(base_dir, "venues")
    os.makedirs(root, exist_ok=True)
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in venues:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], [("venues/", "daily", "0.7")]
    path = os.path.join(root, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_venue_directory(venues, site_url))
    written.append(path)
    for slug, v in venues.items():
        d = os.path.join(root, slug)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_venue_page(v, venues, site_url))
        written.append(path)
        written.extend(write_page_feeds(d, v["events"], f"venues/{slug}/", v["name"],
                                        f"Upcoming events at {v['name']}, New York.", site_url))
        if not is_thin_venue(v):
            sitemap.append((f"venues/{slug}/", "daily", "0.6"))
    return written, sitemap
