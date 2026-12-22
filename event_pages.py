"""One page per event, for Google's event results: /e/<slug>/.

Google's event search experience only uses pages about a single event (a "leaf page" with its own
URL and Event markup); it ignores Event markup on list pages like the calendar and the guides. These
pages exist mainly for search: the calendar's cards still link straight to each event's own listing,
so a click on the site never gains a step. Someone who finds an event on Google lands here, sees the
date, place and price, and goes on to the organizer's page with one button.

- One page per series: a show that repeats at the same venue ("New York Comedy Club Presents" at the
  same club) is one page listing its upcoming dates, with one Event item per date. The URL comes from
  the name and venue only, so it stays the same from day to day and keeps what it has earned in search.
- Built from the same deduplicated events as the cards, so a page never says more than a card does,
  and each one tells the reader to check the organizer's page before going.
- Past dates drop off at the next build, and a series with no dates left in the window loses its page
  (and its sitemap entry), so Google stops showing it.
- Size: Cloudflare Pages takes up to 20,000 files per deploy and the site already ships about 2,600,
  so pages are made for the next WINDOW_DAYS days, nearest first, at most MAX_PAGES. The pages carry
  nothing that changes by the hour, so a deploy only uploads the pages that are new or whose dates moved.

Day pages (/e/ and /e/<date>/) list every event page by date, so crawlers can reach each one by links as
well as through the sitemap. They are noindex: the calendar and the guides are the pages meant to rank
for "events today" searches.
"""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta
from html import escape
from urllib.parse import urlparse

import hub_theme
import seo
from newsletter import newsletter_signup_html
from scrapers import EASTERN

SLUG = "e"
WINDOW_DAYS = 30
MAX_PAGES = 8000
MAX_DATES = 12          # dates listed (and marked up) on one page
_SKIP_CATEGORIES = ("services", "dance class")
NEW_URLS_FILE = os.path.join(".cache", "indexnow_new_urls.txt")


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _slugify(text, limit):
    s = (text or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-")


def series_key(e):
    return (_norm(e.get("name")), _norm(e.get("venue") or e.get("_source_venue")))


def event_slug(e):
    """Stable URL slug from the event's name and venue, with a short hash so two series never collide."""
    from venue_pages import display_venue

    name, venue = series_key(e)
    digest = hashlib.sha1(f"{name}|{venue}".encode("utf-8")).hexdigest()[:6]
    parts = [_slugify(e.get("name"), 60) or "event"]
    vslug = _slugify(display_venue(e.get("venue") or ""), 30)
    if vslug and vslug not in parts[0]:
        parts.append(vslug)
    parts.append(digest)
    return "-".join(parts)


def tag_pages(events, pages):
    """Mark each event with its page's slug, so the guides' details panel can fetch its picture and description."""
    slugs = {series_key(p["events"][0]): slug for slug, p in pages.items()}
    for e in events:
        slug = slugs.get(series_key(e))
        if slug:
            e["_page_slug"] = slug


def event_page_index(dated, now=None, window_days=WINDOW_DAYS, max_pages=MAX_PAGES):
    """{slug: {"slug", "events": [...]}} for events in the next window_days, nearest series first.
    Skips movie showtimes, classes and services, sold-out listings and places outside the five boroughs."""
    from template import _event_city, listing_sold_out
    from venues_geo import resolve_event_geo

    now = now or datetime.now(EASTERN)
    end = now + timedelta(days=window_days)
    out, by_key, outside = {}, {}, set()
    for e in seo._upcoming(dated, start=now - timedelta(hours=2)):
        t = e.get("_time")
        if not t or t > end:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or listing_sold_out(e):
            continue
        if not (e.get("name") or "").strip() or not e.get("url"):
            continue
        key = series_key(e)
        if key in outside:
            continue
        page = by_key.get(key)
        if page is None:
            if len(out) >= max_pages:
                continue
            venue = e.get("venue") or e.get("_source_venue") or ""
            if _event_city(venue, e.get("_source_venue"), geo=resolve_event_geo(e), event=e) in ("other",):
                outside.add(key)
                continue
            slug = event_slug(e)
            page = by_key[key] = out[slug] = {"slug": slug, "events": []}
        if len(page["events"]) < MAX_DATES:
            page["events"].append(e)
    return out


def event_href(slug, prefix="../../"):
    return f"{prefix}{SLUG}/{slug}/"


def _when(e):
    t = e["_time"]
    if e.get("_time_unknown") or not (t.hour or t.minute):
        return t.strftime("%a, %b %-d") + (" · all day" if e.get("all_day") else " · time TBA")
    return t.strftime("%a, %b %-d · %-I:%M %p").replace(":00 ", " ")


def _source_name(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _price_line(e):
    from template import _is_event_free

    if _is_event_free(e):
        return "Free"
    return str(e.get("price") or "").strip()[:60]


def _ld_events(page, site_url, path):
    items = []
    for e in page["events"]:
        item = seo.event_schema(e, site_url)
        if not item:
            continue
        item["@context"] = "https://schema.org"
        item["url"] = seo.page_url(path, site_url)
        if e.get("image"):
            item["image"] = [e["image"]]
        if "offers" not in item:  # still say where tickets and details are, without inventing a price
            item["offers"] = {"@type": "Offer", "url": e.get("url"), "availability": "https://schema.org/InStock"}
        items.append(item)
    return items


_PAGE_CSS = """
  .ev-star { display:inline-flex; align-items:center; gap:8px; min-height:44px; padding:0 18px; margin-left:8px; border:1px solid var(--border);
    border-radius:999px; background:var(--card); font-weight:700; font-size:15px; vertical-align:middle; } .ev-star-i { font-size:18px; }
  main { max-width:760px; margin:0 auto; padding:24px 20px 40px; }
  .crumbs { font-size:13px; color:var(--muted); margin:0 0 14px; }
  .crumbs a { color:var(--muted); }
  h1 { font-size:28px; line-height:1.2; margin:0 0 6px; }
  .where { color:var(--muted); margin:0 0 18px; }
  .where a { color:var(--accent); }
  .ev-hero { width:100%; max-height:360px; object-fit:cover; border-radius:12px; margin:0 0 18px; display:block; }
  .facts { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin:0 0 18px; }
  .facts dt { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin-top:10px; }
  .facts dt:first-child { margin-top:0; }
  .facts dd { margin:2px 0 0; }
  .dates { list-style:none; margin:0; padding:0; }
  .dates li { padding:2px 0; }
  .go { display:inline-block; background:var(--accent); color:#fff; font-weight:700; text-decoration:none;
        padding:12px 20px; border-radius:10px; margin:4px 0 8px; }
  .go:hover { filter:brightness(1.08); }
  .check { font-size:14px; color:var(--muted); margin:0 0 22px; }
  .about { white-space:pre-line; margin:0 0 22px; }
  .more { font-size:14px; }
  .more a { color:var(--accent); }
  .daylist { list-style:none; padding:0; margin:0; }
  .daylist li { padding:6px 0; border-top:1px solid var(--border); }
  .daylist li:first-child { border-top:0; }
  .daylist a { color:var(--fg); }
  .daylist small { color:var(--muted); }
  footer { max-width:760px; margin:0 auto; padding:20px; font-size:13px; color:var(--muted); }
  footer a { color:var(--muted); }
"""


def _meta(title, description, path, site_url, image=None, noindex=False):
    """Head tags without the hourly OG image version seo.build_seo_meta_tags adds, so an unchanged
    page is byte-for-byte the same from build to build and isn't uploaded again."""
    canonical = seo.page_url(path, site_url)
    img = image or seo.page_url("og-image.jpg", site_url)
    robots = "noindex, follow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large"
    t, d = escape(title), escape(description)
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{escape(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{seo.SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(img)}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{escape(seo.page_url('favicon.ico', site_url))}" sizes="48x48">
<link rel="icon" href="{escape(seo.page_url('favicon.svg', site_url))}" type="image/svg+xml">"""


def _shell(meta, ld_blocks, main_html, prefix):
    ld = "\n".join(f'<script type="application/ld+json">{json.dumps(b, ensure_ascii=False)}</script>'
                   for b in ld_blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{ld}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{_PAGE_CSS}</style>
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
<footer>{seo.site_footer_links(prefix)}</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def _crumbs(site_url, *trail):
    items = [(seo.SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n,
                                 "item": seo.page_url(p, site_url)} for i, (n, p) in enumerate(items)]}


def render_event_page(page, site_url=None):
    import comedy_hub
    from venue_pages import display_venue, street_line, venue_href

    site_url = site_url or seo.get_site_url()
    prefix = "../../"
    path = f"{SLUG}/{page['slug']}/"
    events = page["events"]
    first = events[0]
    name = (first.get("name") or "Event").strip()
    venue = display_venue(first.get("venue") or first.get("_source_venue") or "")
    street = street_line(first)
    hood = (first.get("neighborhood") or "").strip()
    url = first.get("url")
    source = _source_name(url) or "the organizer's site"
    price = _price_line(first)
    date_items = "".join(f'<li><time datetime="{e["_time"].isoformat()}">{escape(_when(e))}</time></li>'
                         for e in events)
    vhref = venue_href(first, prefix)
    venue_html = (f'<a href="{escape(vhref)}">{escape(venue)}</a>' if vhref else escape(venue))
    where_bits = [b for b in (venue_html, escape(street), escape(hood)) if b]
    day_slug = first["_time"].date().isoformat()
    desc_text = re.sub(r"\s+", " ", first.get("description") or "").strip()
    about = f'<p class="about">{escape(desc_text[:700])}{"…" if len(desc_text) > 700 else ""}</p>' if desc_text else ""
    hero = (f'<img class="ev-hero" src="{escape(first["image"])}" alt="" loading="lazy" decoding="async" '
            f'referrerpolicy="no-referrer" onerror="this.remove()">' if first.get("image") else "")
    facts = [f'<dt>{"Dates" if len(events) > 1 else "When"}</dt><dd><ul class="dates">{date_items}</ul></dd>']
    if venue:
        facts.append(f"<dt>Where</dt><dd>{' · '.join(where_bits)}</dd>")
    if price:
        facts.append(f"<dt>Price</dt><dd>{escape(price)}</dd>")
    ep = 0 if first.get("_time_unknown") else int(first["_time"].timestamp())
    star = (comedy_hub.star_html(name, ep, venue, url or "", day_slug)
            .replace(">☆</button>", '><span class="ev-star-i">☆</span><span class="ev-star-t">Save</span></button>'))
    main = f"""<p class="crumbs"><a href="{prefix}">All events</a> › <a href="{prefix}{SLUG}/{day_slug}/">{escape(first['_time'].strftime('%A, %B %-d'))}</a></p>
<h1>{escape(name)}</h1>
<p class="where">{' · '.join(where_bits)}</p>
{hero}
<dl class="facts">{''.join(facts)}</dl>
<a class="go" href="{escape(url)}" target="_blank" rel="noopener">Tickets &amp; details on {escape(source)} →</a>
{star}
<p class="check">We list this event from {escape(source)}. Times, prices and tickets can change, so check there before you go.</p>
{about}
<p class="more">More: <a href="{prefix}today/">Today in NYC</a> · <a href="{prefix}this-weekend/">This weekend</a> · <a href="{prefix}free/">Free events</a>{f' · <a href="{escape(vhref)}">All events at {escape(venue)}</a>' if vhref else ''}</p>"""
    when_short = _when(first).replace(" · ", ", ")
    title = f"{name} at {venue} · {when_short}" if venue else f"{name} · {when_short}"
    description = (f"{name}{f' at {venue}' if venue else ''}{f', {hood}' if hood else ''}. "
                   f"{'Next: ' if len(events) > 1 else ''}{when_short}."
                   f"{f' {price}.' if price else ''} Tickets and details from {source}.")
    ld = _ld_events(page, site_url, path) + [
        _crumbs(site_url, (first["_time"].strftime("%A, %B %-d"), f"{SLUG}/{day_slug}/"), (name, path))]
    return _shell(_meta(f"{title} | {seo.SITE_NAME}", description[:300], path, site_url, first.get("image")),
                  ld, main, prefix)


def _days(pages):
    by_day = {}
    for p in pages.values():
        for e in p["events"]:
            by_day.setdefault(e["_time"].date(), []).append((e, p["slug"]))
    return dict(sorted(by_day.items()))


def render_day_page(day, rows, site_url=None):
    from venue_pages import display_venue

    site_url = site_url or seo.get_site_url()
    prefix = "../../"
    rows = sorted(rows, key=lambda r: (r[0]["_time"], (r[0].get("name") or "").lower()))
    items = "".join(
        f'<li><a href="../{slug}/">{escape(e.get("name") or "Event")}</a> '
        f'<small>{escape(_when(e).split(" · ", 1)[-1])} · {escape(display_venue(e.get("venue") or ""))}</small></li>'
        for e, slug in rows)
    label = day.strftime("%A, %B %-d")
    main = (f'<p class="crumbs"><a href="{prefix}">All events</a> › <a href="../">Events by date</a></p>'
            f"<h1>NYC events on {escape(label)}</h1><ul class=\"daylist\">{items}</ul>")
    path = f"{SLUG}/{day.isoformat()}/"
    return _shell(_meta(f"NYC events on {label} | {seo.SITE_NAME}", f"Every event on {label} in New York City.",
                        path, site_url, noindex=True), [], main, prefix)


def render_day_directory(days, site_url=None):
    site_url = site_url or seo.get_site_url()
    items = "".join(f'<li><a href="{d.isoformat()}/">{escape(d.strftime("%A, %B %-d"))}</a> '
                    f"<small>{len(rows)} events</small></li>" for d, rows in days.items())
    main = f'<p class="crumbs"><a href="../">All events</a></p><h1>NYC events by date</h1><ul class="daylist">{items}</ul>'
    return _shell(_meta(f"NYC events by date | {seo.SITE_NAME}", "Every upcoming event in New York City, by date.",
                        f"{SLUG}/", site_url, noindex=True), [], main, "../")


def _live_urls(site_url):
    """Event page URLs in the sitemap that is live now (before this deploy), or None. Only in CI."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        import requests

        resp = requests.get(seo.page_url("sitemap.xml", site_url), timeout=15)
        resp.raise_for_status()
        return set(re.findall(r"<loc>([^<]+)</loc>", resp.text))
    except Exception as exc:  # noqa: BLE001 - only decides which URLs IndexNow hears about first
        print(f"Warning: couldn't read the live sitemap for IndexNow: {exc}")
        return None


def write_event_pages(base_dir, dated, site_url=None, now=None, pages=None):
    """Write /e/, its day pages and every event page. Returns (files written, sitemap rows).
    Event folders from an earlier build that aren't in this one are removed. pages: event_page_index, if already made."""
    site_url = site_url or seo.get_site_url()
    pages = event_page_index(dated, now=now) if pages is None else pages
    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    days = _days(pages)
    keep = set(pages) | {d.isoformat() for d in days}
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in keep:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], []

    def put(rel, html):
        d = os.path.join(root, rel)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        written.append(path)

    put("", render_day_directory(days, site_url))
    for day, rows in days.items():
        put(day.isoformat(), render_day_page(day, rows, site_url))
    for slug, page in pages.items():
        put(slug, render_event_page(page, site_url))
        sitemap.append((f"{SLUG}/{slug}/", "daily", "0.5"))
    live = _live_urls(site_url)
    if live is not None:
        new = [seo.page_url(p, site_url) for p, _cf, _pr in sitemap if seo.page_url(p, site_url) not in live]
        os.makedirs(os.path.dirname(NEW_URLS_FILE), exist_ok=True)
        with open(NEW_URLS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(new))
    print(f"Event pages: {len(pages)} pages over {len(days)} days")
    return written, sitemap
