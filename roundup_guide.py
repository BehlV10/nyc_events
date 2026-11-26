"""Public curated guide pages rendered directly from the latest Reddit roundup .md files:

    /weekend-guide/   latest curated weekend roundup with full AI/hand-written descriptions
    /weekday-guide/   latest curated weekday roundup with full AI/hand-written descriptions

Supports both indented description lines (`* **[Title](url)** ...\\n  Description`) and inline
descriptions separated by ` — ` after the last ` · ` metadata separator.
"""
import glob
import json
import os
import re
from datetime import datetime
from html import escape

import hub_theme
from newsletter import newsletter_signup_html
from scrapers import EASTERN

ROOT = os.path.dirname(os.path.abspath(__file__))
REDDIT_DIR = os.path.join(ROOT, "reddit")

GUIDES = {
    "weekend-guide": {
        "patterns": ("weekend_post_*.md", "weekend-roundup-*.md"),
        "exclude": ("sold-out", "prompt"),
        "default_title": "NYC Weekend Events Guide",
        "eyebrow": "Curated Weekend Guide",
        "other_slug": "weekday-guide",
        "other_label": "Weekday Guide",
        "description": "Curated weekend guide to the best concerts, DJ nights, comedy, markets, film, hikes and free events across all five boroughs — with notes on why each pick is worth going to.",
    },
    "weekday-guide": {
        "patterns": ("weekday_post_*.md", "weekday-roundup-*.md"),
        "exclude": ("prompt", "sold-out"),
        "default_title": "NYC Weekday Events Guide",
        "eyebrow": "Curated Weekday Guide",
        "other_slug": "weekend-guide",
        "other_label": "Weekend Guide",
        "description": "Curated Monday–Friday guide to the best concerts, jazz, comedy, film, talks and free things to do across Manhattan, Brooklyn, Queens, the Bronx and Staten Island.",
    },
}

BOROUGH_KEYS = [
    ("manhattan", "Manhattan"),
    ("brooklyn", "Brooklyn"),
    ("queens", "Queens"),
    ("bronx", "The Bronx"),
    ("staten-island", "Staten Island"),
]

_REDDIT_ASK = re.compile(r"[^.!?]*\b(?:add anything|drop it|in the comments|comment|upvote)\b[^.!?]*[.!?]", re.I)
_REDDIT_BELOW = re.compile(r"[^.!?]*\bbelow\b[^.!?]*[.!?]", re.I)
_COMMENTS_PAREN = re.compile(r"\s*\([^)]*\bcomments?\b[^)]*\)", re.I)
_ITEM_RE = re.compile(
    r"^(?:\*\(([^)]+)\)\*\s+)?\*\*\[([^\]]+)\]\((https?://[^)\s]+)\)\*\*\s*(?:@\s*)?(.*)$"
)

GUIDE_CSS = """
  main { max-width: 860px; margin: 0 auto; padding: 28px 16px 60px; }
  .guide-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
    color: var(--accent, #5d9bff); margin: 0 0 6px; }
  main h1 { font-size: clamp(26px, 5vw, 36px); line-height: 1.15; margin: 0 0 10px; letter-spacing: -0.01em; }
  .guide-intro { color: var(--muted, #8e96a8); margin: 0 0 12px; max-width: 720px; font-size: 15px; line-height: 1.55; }
  .guide-intro strong { color: var(--fg, #eef1f8); }
  .guide-links { display: flex; gap: 10px; flex-wrap: wrap; margin: 14px 0 18px; }
  .guide-links a { display: inline-block; background: var(--card, #151822); border: 1px solid var(--border, rgba(255,255,255,.1));
    border-radius: 999px; padding: 6px 13px; font-size: 13px; font-weight: 600; color: var(--fg, #eef1f8); text-decoration: none; }
  .guide-links a:hover { border-color: var(--accent, #5d9bff); color: var(--accent, #5d9bff); }
  .controls { position: sticky; top: 0; z-index: 5; background: var(--bg, #0c0e14); padding: 12px 0 14px;
    border-bottom: 1px solid var(--border, rgba(255,255,255,.1)); margin-bottom: 8px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chip { background: var(--card, #151822); color: var(--fg, #eef1f8); border: 1px solid var(--border, rgba(255,255,255,.1));
    border-radius: 999px; padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
  .chip[aria-pressed="true"] { background: var(--accent, #5d9bff); border-color: var(--accent, #5d9bff); color: #fff; }
  .jump-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .jump-bar a { background: var(--card-2, #1c202e); color: var(--fg, #eef1f8); border: 1px solid var(--border, rgba(255,255,255,.1));
    border-radius: 999px; padding: 4px 11px; font-size: 12px; font-weight: 600; text-decoration: none; }
  .jump-bar a:hover { border-color: var(--accent, #5d9bff); color: var(--accent, #5d9bff); }
  .status { font-size: 13px; color: var(--muted, #8e96a8); margin-top: 10px; }
  section.day { margin-top: 26px; }
  section.day h2 { font-size: 19px; margin: 0 0 10px; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .day-count { font-size: 12px; font-weight: 500; color: var(--muted, #8e96a8); margin-left: auto; }
  .city-group h3 { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
    color: var(--muted, #8e96a8); margin: 14px 0 6px; }
  .city-group:first-of-type h3 { margin-top: 4px; }
  .picks { list-style: none; margin: 0; padding: 0; background: var(--card, #151822);
    border: 1px solid var(--border, rgba(255,255,255,.1)); border-radius: 12px; overflow: hidden; }
  .guide-pick { padding: 12px 15px; border-top: 1px solid var(--border, rgba(255,255,255,.1)); }
  .guide-pick:first-child { border-top: 0; }
  .guide-pick-head { font-weight: 650; font-size: 15px; overflow-wrap: anywhere; }
  .guide-pick-head a { color: var(--fg, #eef1f8); text-decoration: none; }
  .guide-pick-head a:hover { color: var(--accent, #5d9bff); text-decoration: underline; }
  .guide-tag { display: inline-block; margin-right: 6px; font-size: 11px; font-weight: 700; color: #f5c35b;
    background: rgba(245,195,91,0.12); border: 1px solid currentColor; border-radius: 999px; padding: 0 7px; vertical-align: 1px; }
  .guide-meta { font-size: 13px; color: var(--muted, #8e96a8); margin-top: 2px; overflow-wrap: anywhere; }
  .guide-desc { margin: 5px 0 0; font-size: 14px; color: var(--fg, #eef1f8); opacity: .92; line-height: 1.5; }
  .empty-range { margin-top: 26px; color: var(--muted, #8e96a8); }
  [hidden] { display: none !important; }
  @media (max-width: 520px) { .controls { position: static; } }
"""


def _inline_html(text):
    t = escape(text, quote=False)
    t = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}" target="_blank" rel="noopener">{m.group(1)}</a>',
        t,
    )
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def _clean_intro(line):
    s = line.strip()
    if not s:
        return ""
    if re.search(r"this is only a small slice|get the free weekly email|setup a newsletter", s, re.I):
        return ""
    s = _COMMENTS_PAREN.sub("", s)
    s = _REDDIT_ASK.sub("", s)
    s = _REDDIT_BELOW.sub("", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _split_meta_and_desc(rest):
    last_dot = rest.rfind(" · ")
    search_from = last_dot + 3 if last_dot != -1 else 0
    dash = rest.find(" — ", search_from)
    if dash != -1:
        return rest[:dash].strip(), rest[dash + 3:].strip()
    return rest.strip(), ""


def _borough_slug(heading_text):
    low = heading_text.lower()
    if "staten" in low:
        return "staten-island"
    if "bronx" in low:
        return "bronx"
    if "queens" in low:
        return "queens"
    if "brooklyn" in low:
        return "brooklyn"
    if "manhattan" in low:
        return "manhattan"
    return "all"


def _slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def find_latest_post(slug, reddit_dir=REDDIT_DIR):
    cfg = GUIDES[slug]
    candidates = []
    for pat in cfg["patterns"]:
        for path in glob.glob(os.path.join(reddit_dir, pat)):
            name = os.path.basename(path).lower()
            if any(ex in name for ex in cfg["exclude"]):
                continue
            candidates.append(path)
    if not candidates:
        return None
    candidates.sort(key=lambda p: (os.path.getmtime(p), os.path.basename(p)), reverse=True)
    return candidates[0]


def parse_roundup_md(md_text):
    m = re.match(r"\s*<!--\s*Title:\s*(.*?)\s*-->\s*", md_text, re.S)
    title = m.group(1).strip() if m else ""
    body = md_text[m.end():] if m else md_text

    intro = []
    sections = []
    cur_sec = None
    cur_grp = None
    last_item = None

    for raw in body.splitlines():
        line = raw.rstrip()
        if raw.startswith("  ") and last_item is not None and line.strip():
            last_item["desc"] = (last_item["desc"] + " " + line.strip()).strip()
            continue
        stripped = line.strip()
        if not stripped or stripped == "---":
            last_item = None
            continue
        if stripped.startswith("## "):
            sec_title = stripped[3:].strip()
            cur_sec = {"id": _slugify(sec_title), "title": sec_title, "groups": []}
            sections.append(cur_sec)
            cur_grp = None
            last_item = None
            continue
        if stripped.startswith("### "):
            grp_title = stripped[4:].strip()
            if cur_sec is None:
                continue
            if "more on " in grp_title.lower():
                cur_grp = None
                last_item = None
                continue
            cur_grp = {"borough": _borough_slug(grp_title), "label": grp_title, "items": []}
            cur_sec["groups"].append(cur_grp)
            last_item = None
            continue
        if stripped.startswith(("* ", "- ")) and cur_sec is not None:
            content = stripped[2:].strip()
            im = _ITEM_RE.match(content)
            if im:
                tag, ev_title, url, rest = im.groups()
                meta, desc = _split_meta_and_desc(rest)
                item = {
                    "tag": (tag or "").strip(),
                    "title": ev_title.strip(),
                    "url": url.strip(),
                    "meta": meta,
                    "desc": desc,
                }
            else:
                item = {"tag": "", "title": content, "url": "", "meta": "", "desc": ""}
            if cur_grp is None:
                cur_grp = {"borough": "all", "label": "", "items": []}
                cur_sec["groups"].append(cur_grp)
            cur_grp["items"].append(item)
            last_item = item
            continue
        if cur_sec is None:
            cleaned = _clean_intro(stripped)
            if cleaned:
                intro.append(cleaned)
        last_item = None

    sections = [s for s in sections if any(g["items"] for g in s["groups"])]
    return {"title": title, "intro": intro, "sections": sections}


def _render_item(item, borough):
    tag = f'<span class="guide-tag">{escape(item["tag"])}</span>' if item["tag"] else ""
    title_html = _inline_html(item["title"])
    head = (
        f'<a href="{escape(item["url"])}" target="_blank" rel="noopener">{title_html}</a>'
        if item["url"] else title_html
    )
    meta = f'<div class="guide-meta">{_inline_html(item["meta"])}</div>' if item["meta"] else ""
    desc = f'<p class="guide-desc">{_inline_html(item["desc"])}</p>' if item["desc"] else ""
    return (
        f'<li class="guide-pick" data-borough="{escape(borough)}">'
        f'<div class="guide-pick-head">{tag}{head}</div>{meta}{desc}</li>'
    )


def render_guide_page(slug, md_path, site_url=None):
    import seo

    cfg = GUIDES[slug]
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    with open(md_path, encoding="utf-8") as f:
        parsed = parse_roundup_md(f.read())

    page_title = parsed["title"] or cfg["default_title"]
    h1_title = re.sub(r"\s+·\s+[^·]*$", "", page_title)
    meta = seo.build_seo_meta_tags(
        title=f"{page_title} · {seo.SITE_NAME}",
        description=cfg["description"],
        path=f"{slug}/",
        site_url=site_url,
    )

    total_items = sum(len(g["items"]) for s in parsed["sections"] for g in s["groups"])
    jump_links = "".join(
        f'<a href="#{escape(s["id"])}">{escape(s["title"])}</a>' for s in parsed["sections"]
    )
    borough_chips = (
        '<button class="chip" data-borough="all" aria-pressed="true">All boroughs</button>'
        + "".join(
            f'<button class="chip" data-borough="{b}" aria-pressed="false">{lbl}</button>'
            for b, lbl in BOROUGH_KEYS
        )
    )

    sections_html = []
    for sec in parsed["sections"]:
        groups_html = []
        sec_count = sum(len(g["items"]) for g in sec["groups"])
        for grp in sec["groups"]:
            if not grp["items"]:
                continue
            items_html = "".join(_render_item(it, grp["borough"]) for it in grp["items"])
            heading = f'<h3>{escape(grp["label"])}</h3>' if grp["label"] else ""
            groups_html.append(
                f'<div class="city-group" data-borough="{escape(grp["borough"])}">{heading}'
                f'<ul class="picks">{items_html}</ul></div>'
            )
        sections_html.append(
            f'<section class="day" id="{escape(sec["id"])}">'
            f'<h2><span>{escape(sec["title"])}</span>'
            f'<span class="day-count">{sec_count} picks</span></h2>'
            f'{"".join(groups_html)}</section>'
        )

    intro_html = "".join(f'<p class="guide-intro">{_inline_html(p)}</p>' for p in parsed["intro"])
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": page_title,
        "description": cfg["description"],
        "url": f"{site_url}/{slug}/",
        "isPartOf": {"@type": "WebSite", "name": seo.SITE_NAME, "url": f"{site_url}/"},
    }
    ld_json = json.dumps(ld).replace("</", "<\\/")
    built = datetime.now(EASTERN).strftime("%b %-d, %-I:%M %p")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
<script type="application/ld+json">{ld_json}</script>
{hub_theme.THEME_HEAD_JS}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{GUIDE_CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(None)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  <p class="guide-eyebrow">{escape(cfg["eyebrow"])}</p>
  <h1>{escape(h1_title)}</h1>
  {intro_html}
  <div class="guide-links">
    <a href="../{cfg["other_slug"]}/">{escape(cfg["other_label"])} →</a>
    <a href="../nyc-event-highlights/">Next 2 Weeks Highlights ✨</a>
    <a href="../">Full Live Calendar</a>
  </div>
  <div class="controls" role="region" aria-label="Filter guide">
    <div class="chips" id="borough-chips">{borough_chips}</div>
    <div class="jump-bar">{jump_links}</div>
    <div class="status" id="status" aria-live="polite">{total_items} curated picks</div>
  </div>
  {"".join(sections_html)}
  <p class="empty-range" id="empty" hidden>No picks for this borough in this guide.</p>
</main>
{newsletter_signup_html("../")}
<footer><a href="../">{seo.SITE_NAME}</a> · updated {escape(built)} from {escape(os.path.basename(md_path))} ·
  <a href="../feed.xml">RSS</a> · <a href="../events.ics">Subscribe (iCal)</a></footer>
<script>
(function () {{
  var borough = 'all';
  var sections = [].slice.call(document.querySelectorAll('section.day'));
  var status = document.getElementById('status'), empty = document.getElementById('empty');
  function apply() {{
    var shown = 0;
    sections.forEach(function (sec) {{
      var n = 0;
      sec.querySelectorAll('.guide-pick').forEach(function (li) {{
        var ok = borough === 'all' || li.dataset.borough === 'all' || li.dataset.borough === borough;
        li.hidden = !ok;
        if (ok) n++;
      }});
      sec.querySelectorAll('.city-group').forEach(function (g) {{
        g.hidden = !g.querySelector('.guide-pick:not([hidden])');
      }});
      var dc = sec.querySelector('.day-count');
      if (dc) dc.textContent = n + ' pick' + (n === 1 ? '' : 's');
      sec.hidden = n === 0;
      shown += n;
    }});
    empty.hidden = shown > 0;
    status.textContent = shown + ' curated pick' + (shown === 1 ? '' : 's');
  }}
  document.getElementById('borough-chips').addEventListener('click', function (ev) {{
    var b = ev.target.closest('button[data-borough]'); if (!b) return;
    borough = b.dataset.borough;
    document.querySelectorAll('#borough-chips button').forEach(function (x) {{
      x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
    }});
    apply();
  }});
}})();
</script>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def roundup_guide_paths(reddit_dir=REDDIT_DIR, base_dir=None):
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    paths = []
    for slug in GUIDES:
        if find_latest_post(slug, reddit_dir) or os.path.exists(os.path.join(base, slug, "index.html")):
            paths.append(f"{slug}/")
    paths.append("highlights/")
    return paths


def write_highlights_redirect(base_dir, site_url=None):
    import seo
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    idx_path = os.path.join(base_dir, "index.html")
    d = os.path.join(base_dir, "highlights")
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            html = f.read()
        inject = '<base href="../">\n<script>window.__DEFAULT_HIGHLIGHTS__=true;</script>\n'
        html = html.replace("<head>\n", f"<head>\n{inject}", 1)
        if '<base href="../">' not in html:
            html = html.replace("<head>", f"<head>\n{inject}", 1)
        html = re.sub(
            r'<link rel="canonical" href="[^"]*">',
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">',
            html,
            count=1,
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote highlights/index.html (in-place highlights calendar): {len(html):,} bytes")
        return out_path
    url = site_url + "/#picks=1&t=all"
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<title>NYC Event Highlights · NYC Fun Events</title>'
        f'<link rel="canonical" href="{escape(url)}">'
        '<meta http-equiv="refresh" content="0; url=../#picks=1&amp;t=all">'
        '<script>location.replace("../#picks=1&t=all")</script>'
        '</head><body><a href="../#picks=1&amp;t=all">View all NYC highlights →</a></body></html>\n'
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote highlights/index.html: {len(html):,} bytes")
    return out_path


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None):
    rdir = reddit_dir or os.path.join(base_dir, "reddit")
    written = [write_highlights_redirect(base_dir, site_url)]
    for slug in GUIDES:
        md_path = find_latest_post(slug, rdir)
        if not md_path:
            continue
        html = render_guide_page(slug, md_path, site_url)
        out_dir = os.path.join(base_dir, slug)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "index.html")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote {slug}/index.html from {os.path.basename(md_path)}: {len(html):,} bytes")
        written.append(out_path)
    return written


if __name__ == "__main__":
    write_roundup_guides(ROOT)
