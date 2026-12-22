"""One self-contained demo page out of the built homepage, with a bar at the bottom to switch between the versions.
    python prototype/standouts-strip/build_demo.py <after.html> <pr508.html> <pics folder> <out.html>"""
import base64
import io
import json
import os
import re
import sys
from html import escape

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src, pr508, pics, out = sys.argv[1:]
h = open(src, encoding="utf-8").read()


def swap(a, b, n=1):
    global h
    assert h.count(a) == n, (h.count(a), a[:90])
    h = h.replace(a, b)


# The homepage picks from #508, exactly as that branch draws them
other = open(pr508, encoding="utf-8").read()
block = other[other.index('<main id="main" tabindex="-1">') + len('<main id="main" tabindex="-1">'):other.index('<div class="home-search"')]
assert "pk-wrap" in block
block = re.sub(r"<script>.*?</script>", "", block, flags=re.S)
swap('      <section class="so" data-top="strip"', block + '      <section class="so" data-top="strip"')
got = json.load(open(os.path.join(pics, "pics.json")))
for url, name in got.items():
    if name:
        data = "data:image/webp;base64," + base64.b64encode(open(os.path.join(pics, name), "rb").read()).decode()
        h = h.replace(f'<img src="{escape(url)}"', f'<img src="{data}"')
# Nothing here signs up, submits, counts, reads the location or calls home.
h = re.sub(r"s\.src = 'https://js\.hsforms\.net[^']*'", "s.src = 'data:,'", h)
h = re.sub(r"https://nyc-events-submissions[a-z.\-]*workers\.dev", "about:blank", h)
h = re.sub(r"<script[^>]*application/ld\+json[^>]*>.*?</script>", "", h, flags=re.S)
h = re.sub(r"<(link|meta)\b[^>]*(canonical|og:|twitter:|manifest|alternate|robots|icon)[^>]*>\n?", "", h)
h = re.sub(r"<script[^>]*src=[^>]*></script>", "", h)
swap("      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);", "")
im = Image.open(f"{ROOT}/banner.jpg").convert("RGB")
im.thumbnail((1500, 1500))
buf = io.BytesIO()
im.save(buf, "WEBP", quality=62)
pic = "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()
h = re.sub(r"url\('(?:banner|static/)[^']*'\)", "var(--demo-pic)", h)
h = re.sub(r'(<a\b[^>]*?\bhref=")(?!https?:|#|mailto:|tel:|data:|about:)/?([^"]*)"', r'\1https://nycfunevents.com/\2"', h)
h = re.sub(r"<title>.*?</title>", """<title>Homepage top prototype</title>
<meta name="claude:search" content="A prototype of an events homepage that compares ways to open it: today's page, a row of text picks, a sideways strip of photo cards, a fixed grid of photo cards, and one-tap choices such as date night or late night. A bar at the bottom switches between them, and a checkbox lists things on once before weekly ones. Uses real listings for one Tuesday evening.">""", h, count=1, flags=re.S)
CLOCK = """<script>{ const R = Date, off = R.parse('2026-12-22T17:00:00-05:00') - R.now();
  Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } }; }</script>
"""
h = h.replace("<style>", CLOCK + "<style>\n  :root { --demo-pic:url('" + pic + "'); }\n" + """
  #demo-bar { position:fixed; left:0; right:0; bottom:0; z-index:9000; display:flex; align-items:center; justify-content:center; flex-wrap:wrap; gap:8px 14px; padding:9px 14px calc(9px + env(safe-area-inset-bottom, 0px)); background:#ffd866; color:#1b1605; font-size:14px; box-shadow:0 -6px 24px rgba(0,0,0,.35); }
  #demo-bar .set { display:flex; gap:6px; } #demo-bar button { min-height:44px; padding:0 14px; border:1px solid #1b1605; border-radius:10px; background:transparent; color:#1b1605; font:inherit; font-weight:600; cursor:pointer; }
  #demo-bar button[aria-pressed=true] { background:#1b1605; color:#ffd866; } #demo-bar label { display:flex; align-items:center; gap:8px; min-height:44px; font-weight:600; cursor:pointer; } #demo-bar input { width:20px; height:20px; accent-color:#1b1605; }
  body { padding-bottom:70px; } #btn-open-submit-modal, .newsletter, #newsletter, #btn-view-map, #btn-near-me, #btn-drop-pin, #btn-share-filter, .venue-map-jump { display:none !important; }
  @media (max-width:860px) { body { padding-bottom:120px; } #demo-bar b { display:none; } #demo-bar { gap:2px 10px; padding:8px 8px calc(6px + env(safe-area-inset-bottom, 0px)); } #demo-bar .set { width:100%; gap:5px; } #demo-bar button { flex:1 1 0; padding:0 2px; font-size:13px; } #demo-bar label { min-height:38px; } }
""", 1)
BAR = """<div id="demo-bar" role="group" aria-label="Prototype versions"><b>Prototype, Tue Dec 22 at 5 PM</b><div class="set">
  <button type="button" data-v="">Now</button><button type="button" data-v="picks">Text picks</button><button type="button" data-v="strip">Photo strip</button><button type="button" data-v="grid">Photo grid</button><button type="button" data-v="chips">One-tap</button></div>
  <label><input type="checkbox" id="demo-once"> One-offs before weekly events</label></div>
"""
i = h.rindex("</body>")
h = h[:i] + BAR + h[i:]
swap("      soTop(soArgs.get('top') || '');", "")
i = h.rindex("    apply(false);\n  </script>")
h = h[:i] + """    apply(false);
    addEventListener('DOMContentLoaded', () => {
      const buttons = document.querySelectorAll('#demo-bar button'), show = v => { soTop(v); buttons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v))); };
      buttons.forEach(b => b.addEventListener('click', () => { show(b.dataset.v); scrollTo(0, 0); }));
      document.getElementById('demo-once').addEventListener('change', e => { soOnce(e.target.checked); apply(false); const d = document.querySelector('.day:not(.out-of-week) h2'); scrollTo(0, d.getBoundingClientRect().top + scrollY - (innerWidth > 860 ? 62 : 8)); });
      show('chips');
    });
  </script>""" + h[i + len("    apply(false);\n  </script>"):]
open(out, "w", encoding="utf-8").write(h)
print(f"{out}: {len(h.encode()):,} bytes")
print("outside addresses the page could still load:", sorted(set(re.findall(r"(?:src|url\()=?[\"'(]*(https?://[^\"')]+)", h)))[:12])
