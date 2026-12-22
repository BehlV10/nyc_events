"""Prototype only. demo.py <sample.json> <out dir>: the three pages on a smaller sample, made to run inside a claude.ai page
(no outside requests, clock set to Tue Dec 22 2026, 5:30 PM in New York), plus index.html, which shows them side by side."""
import hashlib, io, json, os, re, shutil, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src, out = map(os.path.abspath, sys.argv[1:3])
sys.path.insert(0, ROOT); os.chdir(ROOT)
from PIL import Image
import base64
import template
FONT = "data:font/woff2;base64," + base64.b64encode(open("static/fonts/barlow-condensed-700.woff2", "rb").read()).decode()
NOW = 1797978600000
SITE = "https://nycfunevents.com/"
data = json.load(open(src))
template.fetch_nyc_weather = lambda: {"temp": 39, "icon": "☀️", "label": "Clear"}
template.fetch_luckyseat_nyc = lambda: (data.get("luckyseat") or [])[:6]
hl = template._load_highlights()
pick = lambda v, e: bool(template._get_event_highlight({**e, "venue": e.get("venue") or v.get("venue")}, hl))
venues = []
for v in data["venues"]:
    evs = [e for e in v.get("events") or [] if str(e.get("date"))[:10] in ("2026-12-22", "2026-12-23")]
    keep = int(hashlib.sha1((v.get("venue") or "").encode()).hexdigest(), 16) % 100 < 34
    evs = [e for e in evs if keep or pick(v, e)]
    if evs:
        venues.append({**v, "events": evs})
data = {**data, "venues": venues}
os.makedirs(out, exist_ok=True)
shim = """<script>{ const R = Date, off = %d - R.now(); window.Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } }; }</script>""" % NOW
end = """
    evDrawMap = el => { if (el) { el.style.cssText = 'height:auto;padding:14px;color:var(--muted);font-size:14px;border:1px dashed var(--border-hover)'; el.textContent = 'The map with a pin shows here on the site. This demo has no maps.'; } };
    { const say = t => { const n = document.createElement('div'); n.textContent = t; n.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:99999;background:var(--fg);color:var(--bg);padding:12px 18px;border-radius:12px;font-weight:600;font-size:14px;width:max-content;max-width:86vw'; document.body.append(n); setTimeout(() => n.remove(), 2600); };
      switchView = mode => { if (mode === 'map') say('Maps are left out of this demo. The button works as it does now.'); };
      document.getElementById('btn-near-me').addEventListener('click', e => { e.stopImmediatePropagation(); say('Near Me needs your location, so it is off in this demo.'); }, true);
      document.addEventListener('click', e => { if (e.target.closest('.banner-home, .home-nav-name')) e.preventDefault(); }, true); }
    addEventListener('message', e => { if (e.data && e.data.theme) setTheme(e.data.theme, false); });
    if (parent !== window) parent.postMessage({ ready: 1 }, '*');
"""
for name, layout in (("today", ""), ("ledger", "ledger"), ("hours", "hours")):
    os.environ["CLEAN_LAYOUT"] = layout
    h = template.render_page(json.loads(json.dumps(data)), split_deferred=False)
    h = re.sub(r"banner\.jpg\?v=\d+", "banner.jpg", h).replace("static/fonts/barlow-condensed-700.woff2", FONT)
    h = re.sub(r'<script type="application/ld\+json">.*?</script>', "", h, flags=re.S)
    h = re.sub(r'<link rel="(?:canonical|manifest|icon|apple-touch-icon|preconnect|alternate)[^>]*>|<meta property="og:[^>]*>|<meta name="twitter:[^>]*>', "", h)
    h = re.sub(r"<script[^>]*src=[^>]*></script>", "", h)
    h = re.sub(r'(<a\b[^>]*?href=")(?!https?:|#|mailto:|\$)/?([^"]*")', lambda m: m[1] + SITE + m[2], h)
    h = re.sub(r"<title>.*?</title>", f"<title>NYC Fun Events, {name}</title>", h, flags=re.S)
    h = h.replace("<head>", "<head>\n" + shim, 1)
    a = "    apply(false);\n  </script>"
    assert h.count(a) == 1
    h = h.replace(a, "    apply(false);" + end + "  </script>")
    open(f"{out}/{name}.html", "w").write(h)
    print(name, f"{len(h.encode()):,}", "cards", h.count('<li class="event'))
im = Image.open("banner.jpg").convert("RGB"); im.thumbnail((1500, 1500)); im.save(f"{out}/banner.jpg", quality=62, optimize=True)
shutil.copy("proto/demo.html", f"{out}/index.html")
page = open(f"{out}/index.html").read().replace("barlow.woff2", FONT)
m = json.load(open("proto/moves.json"))
for k, v in (("__COUNTS__", json.load(open("proto/counts.json"))), ("__MOVES__", m["moves"]), ("__PARTS__", m["parts"])):
    page = page.replace(k, json.dumps(v, ensure_ascii=False).replace("</", "<\\/"))
open(f"{out}/index.html", "w").write(page)
