"""Prototype only. build.py sample <events.json> <out.json>: Dec 22-24 of a crawl. build.py page <sample.json> <dir>: the page."""
import json, os, shutil, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.argv[1] == "sample":
    d = json.load(open(sys.argv[2]))
    for v in d["venues"]:
        v["events"] = [e for e in (v.get("events") or []) if "2026-12-22" <= str(e.get("date") or "")[:10] <= "2026-12-24"]
    json.dump(d, open(sys.argv[3], "w"))
else:
    src, out = map(os.path.abspath, sys.argv[2:4])
    sys.path.insert(0, ROOT); os.chdir(ROOT)
    import template
    data = json.load(open(src))
    template.fetch_nyc_weather = lambda: data.get("weather") or {"temp": 39, "icon": "☀️", "label": "Clear"}
    template.fetch_luckyseat_nyc = lambda: data.get("luckyseat") or []
    html, files = template.render_page(data, split_deferred=True)
    os.makedirs(out + "/static/fonts", exist_ok=True)
    open(out + "/index.html", "w").write(html)
    for n, x in files: open(f"{out}/{n}", "w").write(x)
    shutil.copy("banner.jpg", out); shutil.copy("static/fonts/barlow-condensed-700.woff2", out + "/static/fonts")
    print(os.environ.get("CLEAN_LAYOUT") or "today", f"{len(html.encode()):,} bytes, cards on the page:", html.count('<li class="event'))
