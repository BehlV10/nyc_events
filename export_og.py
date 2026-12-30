"""NYC Fun Events — OpenGraph (social preview) images, 1200x630 JPEG, rendered with Pillow.

og-image.jpg      main card: brand, live listing count, and the next few upcoming events
og-<hub>.jpg      one card per landing page in seo.HUBS (badge, title, subtitle, listing count)

Rendered during `python server.py export html` and deployed with the Pages artifact rather
than committed, so refreshed cards don't accumulate in git history. If Pillow isn't
installed the export skips these quietly and pages fall back to whatever image exists.
"""

import os
import re

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:  # pragma: no cover - optional dependency
    HAS_PIL = False

W, H = 1200, 630
BG = "#0b0f17"
ACCENT = "#5d9bff"
GOLD = "#ffcc00"
MUTED = "#94a3b8"
CAT_COLORS = {
    "music": "#7aa2f7", "clubbing": "#f7768e", "dance": "#ff7ab2", "comedy": "#bb9af7",
    "theater": "#e0af68", "film": "#7dcfff", "art": "#ffd866", "books": "#9ece6a", "food": "#ff9e64",
    "markets": "#ff9e64", "outdoors": "#73daca", "sports": "#2ac3de", "gaming": "#b4f9f8",
    "community": "#c0caf5", "talks": "#a9b1d6",
}

_FONT_CANDIDATES = {
    True: [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    False: [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
}


def _font(size, bold=False):
    for p in _FONT_CANDIDATES[bold]:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap(draw, text, font, max_w, max_lines):
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_w:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def _frame(draw):
    draw.ellipse([(880, -160), (1360, 320)], fill="#111b2e")
    draw.ellipse([(-160, 420), (260, 840)], fill="#10182a")
    # skyline silhouette along the bottom
    x, heights = 0, [70, 120, 90, 160, 110, 200, 130, 85, 150, 105, 175, 95, 140, 115, 80, 165, 100, 125]
    for i, h in enumerate(heights):
        w = 54 + (i * 17) % 30
        draw.rectangle([(x, H - h), (x + w, H)], fill="#0f1626")
        x += w + 6
        if x > W:
            break
    for i, col in enumerate(["#5d9bff", "#ffcc00", "#f7768e", "#73daca"]):
        draw.rectangle([(i * W // 4, 0), ((i + 1) * W // 4, 7)], fill=col)


def _footer(draw, site_label):
    f = _font(20, bold=True)
    x = 70
    for text, col in (("NYC FUN EVENTS", "#f8fafc"), ("  ·  ", "#475569"), (site_label, ACCENT)):
        draw.text((x, 568), text, fill=col, font=f)
        x += draw.textlength(text, font=f)


def _pill(draw, xy, text, fg, bg, outline, font):
    x, y = xy
    tw = draw.textlength(text, font=font)
    draw.rounded_rectangle([(x, y), (x + tw + 28, y + 38)], radius=10, fill=bg, outline=outline, width=1)
    draw.text((x + 14, y + 7), text, fill=fg, font=font)
    return x + tw + 28


def render_main_card(path, count_label, picks, site_label):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _frame(d)
    f_pill = _font(19, bold=True)
    x = _pill(d, (70, 56), "● LIVE · UPDATED TWICE DAILY", "#34d399", "#06261f", "#10b981", f_pill)
    _pill(d, (x + 14, 56), f"{count_label} EVENTS", GOLD, "#1c1708", "#806600", f_pill)
    d.text((70, 120), "NYC Fun Events", fill="#ffffff", font=_font(78, bold=True))
    sub = "Concerts, DJ nights, comedy, theater, run clubs, hikes & free things to do in all five boroughs."
    y = 216
    for line in _wrap(d, sub, _font(27), 1060, 2):
        d.text((70, y), line, fill=MUTED, font=_font(27))
        y += 38
    # real upcoming picks
    y = 318
    f_t, f_m = _font(25, bold=True), _font(19)
    for e in picks[:4]:
        col = CAT_COLORS.get(e.get("category"), ACCENT)
        d.rounded_rectangle([(70, y), (1130, y + 50)], radius=10, fill="#121a2b", outline="#1e293b", width=1)
        d.rounded_rectangle([(70, y), (77, y + 50)], radius=3, fill=col)
        t = e["_time"]
        when = f"{t.strftime('%a')} {t.strftime('%-I:%M%p').lower()}"
        d.text((94, y + 12), when, fill=col, font=f_m)
        title = _wrap(d, _clean_og_title(e.get("name") or ""), f_t, 560, 1)
        d.text((250, y + 10), title[0] if title else "", fill="#f8fafc", font=f_t)
        venue = _wrap(d, _clean_og_venue(e.get("venue") or ""), f_m, 270, 1)
        if venue:
            d.text((1110 - d.textlength(venue[0], font=f_m), y + 13), venue[0], fill="#64748b", font=f_m)
        y += 58
    _footer(d, site_label)
    img.save(path, "JPEG", quality=88, optimize=True)


def render_hub_card(path, badge, title, subtitle, count_label, site_label):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _frame(d)
    f_pill = _font(20, bold=True)
    x = _pill(d, (70, 70), f"● {badge}", "#34d399", "#06261f", "#10b981", f_pill)
    if count_label:
        _pill(d, (x + 14, 70), f"{count_label} LISTINGS", MUTED, "#1e293b", "#334155", f_pill)
    y = 150
    f_title = _font(64, bold=True)
    for line in _wrap(d, title, f_title, 1060, 2):
        d.text((70, y), line, fill="#ffffff", font=f_title)
        y += 80
    y += 18
    f_sub = _font(28)
    for line in _wrap(d, subtitle, f_sub, 1060, 3):
        d.text((70, y), line, fill=MUTED, font=f_sub)
        y += 40
    _footer(d, site_label)
    img.save(path, "JPEG", quality=88, optimize=True)


_OG_SHOWCASE_CATS = ("music", "comedy", "theater", "outdoors", "art", "books", "dance", "clubbing", "markets")
_OG_SKIP_CATS = {"services", "dance class", "family", "deals", "cruises", "experiences", "other", "volunteering"}
_OG_EMOJI_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f\u200d]+")
_OG_FILLER_RE = re.compile(r"\b(?:speed\s*dating|singles\s*(?:mixer|party|stroll|mingle)|open\s*mic)\b", re.I)
_OG_PINNED_BY_DATE = {
    "2026-11-28": ("tyla", "neo-futurists", "nutcracker", "green-wood after hours"),
}


def _strip_og_emojis(text):
    return re.sub(r"\s+", " ", _OG_EMOJI_RE.sub("", text or "")).strip()


def _clean_og_venue(venue):
    return _strip_og_emojis(re.sub(r"\s*\(.*$", "", (venue or "").strip()).strip())


def _clean_og_title(name):
    # Strip trailing "| Day, Month Nth @Time" boilerplate from Eventbrite/comedy titles and emojis
    cleaned = re.sub(r"\s*\|\s*(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b.*$", "", (name or "").strip(), flags=re.I)
    return _strip_og_emojis(cleaned)


def select_og_picks(events, count=4, highlights=None):
    """Pick up to `count` varied, prime-time NYC events across distinct categories for og-image.jpg."""
    from template import _event_city, _get_event_highlight, _load_highlights
    from venues_geo import resolve_event_geo

    hl = _load_highlights() if highlights is None else highlights

    deduped = []
    seen = set()
    for e in events or []:
        name = (e.get("name") or "").strip()
        key = name.lower()
        if not name or key in seen or e.get("_time_unknown") or e.get("_venue_unknown"):
            continue
        t = e.get("_time")
        if not t:
            continue
        seen.add(key)
        deduped.append(e)

    prime = []
    for e in deduped:
        cat = (e.get("category") or "").lower()
        if cat in _OG_SKIP_CATS:
            continue
        if _OG_FILLER_RE.search(e.get("name") or ""):
            continue
        t = e["_time"]
        if not (11 <= t.hour <= 22):
            continue
        venue = _clean_og_venue(e.get("venue") or "")
        if not venue or re.match(r"^\d+\s+", venue):
            continue
        url = (e.get("url") or "").lower()
        if "google.com/search" in url or "allevents." in url:
            continue
        city = _event_city(e.get("venue") or "", e.get("_source_venue"), geo=resolve_event_geo(e), event=e)
        if city in ("other", "citywide"):
            continue
        prime.append(e)

    def _hl_rank(e):
        t = e.get("_time")
        pinned = _OG_PINNED_BY_DATE.get(t.date().isoformat() if t else "")
        if pinned:
            low = (e.get("name") or "").lower()
            if any(p in low for p in pinned):
                return -1
        h = _get_event_highlight(e, hl)
        if not h:
            return 2
        return 0 if h.get("spotlight") else 1

    # Sort prime candidates so curated highlights, corroborated events, and evening prime-time shows lead
    prime.sort(key=lambda e: (
        _hl_rank(e),
        -(len(e.get("_alt_sources") or [])),
        0 if 17 <= e["_time"].hour <= 21 else 1,
        e["_time"],
    ))

    picks = []
    used_cats = set()
    for cat in _OG_SHOWCASE_CATS:
        for e in prime:
            if (e.get("category") or "").lower() == cat and e not in picks:
                picks.append(e)
                used_cats.add(cat)
                break
        if len(picks) >= count:
            break

    for pool in (prime, deduped):
        for e in pool:
            if len(picks) >= count:
                break
            if e not in picks:
                picks.append(e)
    picks = picks[:count]
    picks.sort(key=lambda e: e["_time"])
    return picks


def write_og_images(base_dir, dated, total_events, site_url):
    """Render og-image.jpg and one og-<hub>.jpg per landing page. Returns paths written."""
    if not HAS_PIL:
        print("Pillow not installed; skipping OpenGraph images")
        return []
    from export_feeds import feed_events
    from seo import HUBS, _rounded_count, hub_events

    site_label = site_url.split("://", 1)[-1].rstrip("/")
    out = []
    main = os.path.join(base_dir, "og-image.jpg")
    # Prefer upcoming Saturday's events (within the next 4 days) for the main preview card.
    candidates = feed_events(dated, days=4, limit=10000)
    sat_candidates = [e for e in candidates if e.get("_time") and e["_time"].weekday() == 5]
    picks = select_og_picks(sat_candidates, count=4) if len(sat_candidates) >= 4 else []
    if len(picks) < 4:
        picks = select_og_picks(feed_events(dated, days=3, limit=500), count=4)
    render_main_card(main, _rounded_count(total_events), picks, site_label)
    out.append(main)
    for slug, hub in HUBS.items():
        n = len(hub_events(hub, dated))
        path = os.path.join(base_dir, f"og-{slug}.jpg")
        render_hub_card(path, hub["badge"], hub["title"], hub["subtitle"], _rounded_count(n) if n else "", site_label)
        out.append(path)
    return out
