"""The picks on a phone's home screen: /widget/ (how to set it up) and what the widgets read.

    picks/feed.xml       tonight's picks, then the weekend's, best to read first: for RSS widgets (Android)
    picks/widget.json    the same picks for the iPhone script
    widget/nyc-picks.js  the iPhone script, run by the free Scriptable app
    widget/index.html    the set-up page for both

A website can't add a home screen widget itself, so both ways use an app that can. The choice of events is picks.py's.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape

import picks
from scrapers import EASTERN

SLUG = "widget"
SCRIPT_NAME = "nyc-picks.js"
SCRIPTABLE_URL = "https://apps.apple.com/us/app/scriptable/id1405459188"
ANDROID_APP = "Your News"
ANDROID_URL = "https://play.google.com/store/apps/details?id=com.your_news"


def choose(dated, now=None):
    """(tonight's picks, the weekend's), as on /picks/."""
    now = now or datetime.now(EASTERN)
    return picks.tonight(dated, now), picks.weekend(dated, now)


def _link(e, site_url):
    from seo import page_url

    href, external = picks._href(e, "")
    return href if external else page_url(href, site_url)


def _record(e, site_url):
    from template import over_at
    from venue_pages import display_venue

    return {"n": e["name"].strip(), "v": display_venue(e.get("venue") or e.get("_source_venue") or ""), "t": picks._when(e, False),
            "d": e["_time"].strftime("%a"), "s": int(e["_time"].timestamp()), "o": int(over_at(e).timestamp()),
            "p": picks._price(e), "u": _link(e, site_url)}


def widget_json(tonight, weekend, site_url):
    from seo import page_url

    return {"v": 1, "page": page_url(f"{picks.SLUG}/", site_url), "tonight": [_record(e, site_url) for e in tonight],
            "weekend": [_record(e, site_url) for e in weekend]}


def build_feed(tonight, weekend, site_url, now=None):
    """RSS, in reading order. Readers sort by date, newest first, so each item is dated a minute before the one above it
    (the event's own time is in the title: a date in the future gets hidden or sorted backwards)."""
    from export_feeds import _event_uid
    from seo import SITE_NAME, page_url

    now = (now or datetime.now(EASTERN)).astimezone(timezone.utc)
    items, seen = [], set()
    for e in [*tonight, *weekend]:
        uid = _event_uid(e)
        if uid in seen:
            continue
        seen.add(uid)
        r = _record(e, site_url)
        about = " · ".join(x for x in (r["v"], r["p"], picks._CAT_LABELS.get((e.get("category") or "").lower(), "")) if x)
        image = str(e.get("image") or "")
        media = f'\n      <media:content url="{escape(image)}" medium="image" />' if image.startswith("https://") else ""
        items.append(f"""    <item>
      <title>{escape(f"{r['d']} {r['t']}: {r['n']}")}</title>
      <link>{escape(r['u'])}</link>
      <guid isPermaLink="false">pick-{uid}</guid>
      <pubDate>{format_datetime(now - timedelta(minutes=len(items)))}</pubDate>
      <description>{escape(about)}</description>{media}
    </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>{escape(f"Tonight and this weekend · {SITE_NAME}")}</title>
    <link>{page_url(f"{picks.SLUG}/", site_url)}</link>
    <description>A short list of the best things to do in New York City tonight and this weekend.</description>
    <language>en-us</language>
    <ttl>60</ttl>
    <lastBuildDate>{format_datetime(now)}</lastBuildDate>
    <atom:link href="{page_url(f"{picks.SLUG}/feed.xml", site_url)}" rel="self" type="application/rss+xml" />
{chr(10).join(items)}
  </channel>
</rss>
"""


# Runs in the Scriptable app. Small has 3 events, medium 3 with places, large 7. Only medium and large can open a single event:
# iOS gives a small widget one link. `weekend` as the widget's Parameter shows the weekend instead of tonight.
SCRIPT = r"""// NYC Fun Events: tonight's and the weekend's picks on your iPhone. Set-up: __PAGE__
const DATA = "__DATA__";
const HOME = "__PICKS__";
const family = config.widgetFamily || "large";
const onlyWeekend = String(args.widgetParameter || "").trim().toLowerCase() === "weekend";
const INK = Color.dynamic(new Color("#1d2129"), new Color("#ffffff"));
const SOFT = Color.dynamic(new Color("#5b6270"), new Color("#a3a9b8"));
const ACCENT = Color.dynamic(new Color("#2563eb"), new Color("#7db0ff"));

// The last list is kept, so the widget still works without a signal
async function load() {
  const files = FileManager.local();
  const saved = files.joinPath(files.cacheDirectory(), "nyc-picks.json");
  try {
    const request = new Request(DATA);
    request.timeoutInterval = 15;
    const data = await request.loadJSON();
    if (!data || !Array.isArray(data.tonight)) throw new Error("unexpected reply");
    files.writeString(saved, JSON.stringify(data));
    return data;
  } catch (e) {
    return files.fileExists(saved) ? JSON.parse(files.readString(saved)) : null;
  }
}

function text(stack, words, font, color, lines) {
  const t = stack.addText(words);
  t.font = font;
  t.textColor = color;
  t.lineLimit = lines || 1;
  return t;
}

function build(data) {
  const widget = new ListWidget();
  widget.backgroundColor = Color.dynamic(new Color("#ffffff"), new Color("#12151c"));
  widget.url = HOME;
  widget.setPadding(14, 14, 12, 14);
  widget.refreshAfterDate = new Date(Date.now() + 30 * 60 * 1000);
  const now = Date.now() / 1000;
  const left = list => ((data && list) || []).filter(e => e.o > now);
  const tonight = onlyWeekend ? [] : left(data && data.tonight);
  const weekend = left(data && data.weekend).filter(e => !tonight.some(t => t.u === e.u && t.s === e.s));
  const small = family === "small";
  const rows = tonight.map(e => [e, e.t]).concat(weekend.map(e => [e, e.d + " " + e.t])).slice(0, family === "large" || family === "extraLarge" ? 7 : 3);
  text(widget, tonight.length ? "Tonight in NYC" : "This weekend in NYC", Font.boldSystemFont(small ? 13 : 15), INK);
  widget.addSpacer(small ? 6 : 8);
  if (!rows.length) text(widget, data ? "New picks are on the way. Tap to see everything on." : "Can't reach nycfunevents.com right now.", Font.systemFont(13), SOFT, 3);
  rows.forEach(([e, when], i) => {
    if (i) widget.addSpacer(small ? 5 : 7);
    const row = widget.addStack();
    row.layoutVertically();
    if (!small) row.url = e.u;
    const first = e.s <= now ? "On now" : when;
    if (small) {
      text(row, first, Font.semiboldSystemFont(10), ACCENT);
      text(row, e.n, Font.semiboldSystemFont(12), INK);
      return;
    }
    text(row, e.n, Font.semiboldSystemFont(13), INK);
    const line = row.addStack();
    text(line, first, Font.semiboldSystemFont(11), ACCENT);
    text(line, "  " + [e.v, e.p].filter(Boolean).join(" · "), Font.systemFont(11), SOFT);
  });
  widget.addSpacer();
  return widget;
}

const widget = build(await load());
if (config.runsInWidget) Script.setWidget(widget);
else await widget.presentLarge();
Script.complete();
"""


def script(site_url):
    from seo import page_url

    return (SCRIPT.replace("__PAGE__", page_url(f"{SLUG}/", site_url)).replace("__DATA__", page_url(f"{picks.SLUG}/widget.json", site_url))
            .replace("__PICKS__", page_url(f"{picks.SLUG}/", site_url)))


CSS = """
.pw { max-width:760px; }
.pw a { color:var(--accent); }
.pw h1 { font-size:clamp(24px, 5vw, 34px); line-height:1.2; margin:8px 0 6px; }
.pw-intro { color:var(--muted); margin:0 0 20px; }
.pw-shot { max-width:360px; margin:0 0 28px; }
.pw-shot figcaption { color:var(--muted); font-size:13px; margin:8px 0 0; }
.pw-card { padding:16px 18px; border-radius:22px; background:var(--card); border:1px solid var(--border); }
.pw-card b { display:block; font-size:16px; margin:0 0 10px; }
.pw-card ul { list-style:none; margin:0; padding:0; display:grid; grid-template-columns:minmax(0, 1fr); gap:9px; }
.pw .pw-card a { display:block; color:var(--fg); text-decoration:none; }
.pw-card a span { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.pw-card .n { font-weight:600; font-size:14px; } .pw-card .m { font-size:12px; color:var(--muted); } .pw-card em { font-style:normal; font-weight:600; color:var(--accent); }
.pw-how { display:flex; flex-direction:column; }
.pw-how section { margin:0 0 30px; } .pw-how h2 { font-size:21px; margin:0 0 6px; } .pw-how h3 { font-size:16px; margin:16px 0 4px; }
.pw-how ol { padding-left:22px; margin:8px 0; } .pw-how li { margin:0 0 9px; line-height:1.5; } .pw-how p { line-height:1.5; margin:6px 0; }
.pw.android #android { order:-1; }
.pw-copy { font:inherit; font-size:15px; font-weight:600; min-height:44px; padding:0 18px; border-radius:999px; border:0; background:var(--accent); color:#fff; cursor:pointer; margin:6px 0; }
[data-theme="dark"] .pw-copy, :root:not([data-theme="light"]) .pw-copy { color:#0c0e14; }
.pw-copy[hidden] { display:none; }
.pw code { word-break:break-all; font-size:14px; }
.pw-note { color:var(--muted); font-size:14px; }
"""

JS = """<script>(function () {
  if (/android/i.test(navigator.userAgent)) document.querySelector('.pw').classList.add('android');
  // Somebody with a saved list (follow_pages.py) gets its address here
  try {
    var view = JSON.parse(localStorage.getItem('nyc_list') || '{}').v, mine = document.getElementById('pw-mine');
    if (/^[0-9A-Za-z]{12}$/.test(view)) { mine.setAttribute('data-text', new URL('../api/list/' + view + '.xml', location.href).href); mine.hidden = false; document.getElementById('pw-mine-how').hidden = true; }
  } catch (e) {}
  document.querySelectorAll('.pw-copy').forEach(function (b) {
    var label = b.textContent, text = b.getAttribute('data-text') || '', src = b.getAttribute('data-src');
    // Fetched ahead: iPhones only allow copying straight from the tap
    if (src) fetch(src).then(function (r) { return r.ok ? r.text() : ''; }).then(function (t) { text = t; }).catch(function () {});
    function say(s) { b.textContent = s; setTimeout(function () { b.textContent = label; }, 2500); }
    b.addEventListener('click', function () {
      if (!text || !navigator.clipboard) { if (src) location.href = src; return; }
      navigator.clipboard.writeText(text).then(function () { say('Copied'); }, function () { if (src) location.href = src; else say('Copy it from the text here'); });
    });
  });
})();</script>"""


def _preview(tonight, weekend, site_url):
    shown = [(e, False) for e in tonight] or [(e, True) for e in weekend]
    if not shown:
        return ""
    rows = []
    for e, with_day in shown[:5]:
        r = _record(e, site_url)
        rows.append(f'<li><a href="{escape(r["u"])}"><span class="n">{escape(r["n"])}</span><span class="m"><em>{escape(picks._when(e, with_day))}</em> '
                    f'{escape(" · ".join(x for x in (r["v"], r["p"]) if x))}</span></a></li>')
    return (f'<figure class="pw-shot"><div class="pw-card"><b>{"Tonight" if tonight else "This weekend"} in NYC</b><ul>{"".join(rows)}</ul></div>'
            f'<figcaption>What it shows right now. The look depends on your phone and the size you pick.</figcaption></figure>')


def render_page(tonight, weekend, site_url):
    import hub_theme
    import seo

    prefix, feed = "../", seo.page_url(f"{picks.SLUG}/feed.xml", site_url)
    title = "NYC events on your phone's home screen"
    desc = "A free widget with tonight's and this weekend's best NYC events, for iPhone and Android. Set-up takes about three minutes."
    meta = seo.build_seo_meta_tags(title=f"{title} · {seo.SITE_NAME}", description=desc, path=f"{SLUG}/", site_url=site_url,
                                   feed_path=f"{picks.SLUG}/feed.xml", feed_title=f"Tonight and this weekend · {seo.SITE_NAME}")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{CSS}</style>
</head>
<body>
<header>
  <a href="{prefix}" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(None, prefix)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main class="pw">
<h1>{escape(title)}</h1>
<p class="pw-intro">A short list of <a href="../{picks.SLUG}/">tonight's and this weekend's picks</a>, a swipe away. It's free, needs no account, and
gets new events at least twice a day.</p>
{_preview(tonight, weekend, site_url)}
<div class="pw-how">
<section id="iphone">
<h2>iPhone</h2>
<p>This uses <a href="{SCRIPTABLE_URL}" target="_blank" rel="noopener">Scriptable</a>, a free app that turns small scripts into widgets.</p>
<ol>
<li>Install <a href="{SCRIPTABLE_URL}" target="_blank" rel="noopener">Scriptable</a> from the App Store.</li>
<li>Copy our script:<br><button type="button" class="pw-copy" data-src="{SCRIPT_NAME}">Copy the script</button>
<a href="{SCRIPT_NAME}">or read it first</a></li>
<li>Open Scriptable, tap <b>+</b>, and paste. Tap the title at the top and name it <b>NYC picks</b>. Press play to try it, then close it.</li>
<li>Swipe right from your first home screen to the page of widgets. Touch and hold an empty spot, then add a widget: search for <b>Scriptable</b> and pick the large size.</li>
<li>Touch and hold the new widget, tap <b>Edit Widget</b>, and choose <b>NYC picks</b> as the Script.</li>
</ol>
<p class="pw-note">Tapping an event opens it on the medium and large sizes; the small one opens the full list. To see only the weekend, type <b>weekend</b> in the widget's Parameter box.</p>
</section>
<section id="android">
<h2>Android</h2>
<p>Any RSS app with a widget works. <a href="{ANDROID_URL}" target="_blank" rel="noopener">{ANDROID_APP}</a> is a free one that needs no account.</p>
<ol>
<li>Install <a href="{ANDROID_URL}" target="_blank" rel="noopener">{ANDROID_APP}</a> from Google Play.</li>
<li>Copy a feed's address and add it in the app as an RSS feed.<br>
<b>Your own feed</b> has what's coming up at the places you follow. <span id="pw-mine-how">Follow some on <a href="../feed/">My Feed</a>, then copy its address under "Save or share your list".</span>
<button type="button" class="pw-copy" id="pw-mine" hidden>Copy my feed's address</button><br>
<b>Our picks</b> are tonight's and the weekend's best:<br><button type="button" class="pw-copy" data-text="{escape(feed)}">Copy the feed address</button><br><code>{escape(feed)}</code></li>
<li>Touch and hold an empty spot on your home screen, tap <b>Widgets</b>, find {ANDROID_APP}, and drag its widget to a page. Stretch it to fill the page.</li>
</ol>
<h3>Can it replace the Google page on the left?</h3>
<p>Not directly: Google chooses what's on that page. On many phones you can turn it off in the home screen's settings. Some, such as Samsung's, then let you
drag the widget's page to the far left, so it opens with the same swipe.</p>
</section>
<section id="other">
<h2>Other ways</h2>
<p>The <a href="../{picks.SLUG}/feed.xml">picks feed</a> works in any RSS reader. You can also get the weekend picks <a href="../newsletter/">by email</a>.</p>
<p class="pw-note">Scriptable and {ANDROID_APP} are made by other people. We aren't connected to them, and their own privacy policies apply.</p>
</section>
</div>
</main>
<footer>{seo.site_footer_links(prefix)}</footer>
{hub_theme.THEME_TOGGLE_JS}
{JS}
</body>
</html>"""


def write(base_dir, dated, site_url=None, now=None):
    """Write the page, the script and the two lists. After the event pages, so picks link to them. Returns the paths."""
    import seo

    site_url = site_url or seo.get_site_url()
    tonight, weekend = choose(dated, now)
    out = []
    for folder, name, content in (
            (picks.SLUG, "feed.xml", build_feed(tonight, weekend, site_url, now)),
            (picks.SLUG, "widget.json", json.dumps(widget_json(tonight, weekend, site_url), ensure_ascii=False, separators=(",", ":"))),
            (SLUG, SCRIPT_NAME, script(site_url)),
            (SLUG, "index.html", render_page(tonight, weekend, site_url))):
        os.makedirs(os.path.join(base_dir, folder), exist_ok=True)
        path = os.path.join(base_dir, folder, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        out.append(path)
    return out
