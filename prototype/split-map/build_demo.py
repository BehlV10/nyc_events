"""Turn the built page into one self-contained demo page with a drawn map (claude.ai pages can't load street-map tiles).
    python prototype/split-map/build_demo.py <after.html> <out.html>
"""
import base64
import io
import json
import os
import re
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src, out = sys.argv[1], sys.argv[2]
h = open(src, encoding="utf-8").read()


def swap(a, b, n=1):
    global h
    assert h.count(a) == n, (h.count(a), a[:90])
    h = h.replace(a, b)


# ---- the drawn map: neighborhoods, parks and subway stops from the repo's own files ----
PARKS = {"Alley Pond Park", "Baisley Park", "Bronx Park", "Canarsie Park & Pier", "Central Park", "Claremont Park", "Crotona Park", "Cunningham Park",
         "Flushing Meadows-Corona Park", "Forest Park", "Freshkills Park", "Great Kills Park", "Jacob Riis Park-Fort Tilden-Breezy Point Tip", "Kissena Park",
         "Marine Park", "Pelham Bay Park", "Prospect Park", "Shirley Chisholm State Park", "Soundview Park", "Spring Creek Park", "Van Cortlandt Park"}
hoods, names = [], []
r4 = lambda ring: [[round(x, 4), round(y, 4)] for x, y in ring]  # noqa: E731
for name, d in json.load(open(f"{ROOT}/nyc_neighborhoods.json"))["neighborhoods"].items():
    park = name in PARKS or "Cemeter" in name
    hoods.append({"type": "Feature", "properties": {"park": int(park)}, "geometry": {"type": "MultiPolygon", "coordinates": [[r4(r) for r in poly] for poly in d["polygons"]]}})
    ring = max((p[0] for p in d["polygons"]), key=len)
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    names.append({"type": "Feature", "properties": {"n": name}, "geometry": {"type": "Point", "coordinates": [round((min(xs) + max(xs)) / 2, 4), round((min(ys) + max(ys)) / 2, 4)]}})
stops = [{"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [round(s[4], 4), round(s[3], 4)]}} for s in json.load(open(f"{ROOT}/nyc_subway.json"))]
nj = [[-74.5, 41.1], [-73.89, 41.0], [-73.93, 40.9], [-73.965, 40.83], [-74.0, 40.785], [-74.015, 40.76], [-74.03, 40.735], [-74.035, 40.715], [-74.05, 40.69], [-74.08, 40.665],
      [-74.14, 40.645], [-74.18, 40.645], [-74.2, 40.63], [-74.21, 40.59], [-74.25, 40.55], [-74.26, 40.5], [-74.5, 40.5], [-74.5, 41.1]]
geo = {"nj": {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [nj]}},
       "hoods": {"type": "FeatureCollection", "features": hoods}, "names": {"type": "FeatureCollection", "features": names}, "stops": {"type": "FeatureCollection", "features": stops}}

DEMO_JS = """
    const DEMO_GEO = %s;
    function demoStyle() {
      const light = glStyleUrl() === GL_STYLE_LIGHT, c = light ? { water: '#c9dae6', land: '#f5f4f0', line: '#d9d6cd', park: '#d3e6cb', stop: '#a8a497' } : { water: '#0d1822', land: '#1b202b', line: '#2c3341', park: '#1b3327', stop: '#4c5568' };
      const sources = {};
      Object.keys(DEMO_GEO).forEach(k => { sources[k] = { type: 'geojson', data: DEMO_GEO[k] }; });
      return { version: 8, sources, layers: [
        { id: 'bg', type: 'background', paint: { 'background-color': c.water } },
        { id: 'nj', type: 'fill', source: 'nj', paint: { 'fill-color': c.land } },
        { id: 'hoods', type: 'fill', source: 'hoods', paint: { 'fill-color': ['case', ['==', ['get', 'park'], 1], c.park, c.land] } },
        { id: 'lines', type: 'line', source: 'hoods', paint: { 'line-color': c.line, 'line-width': 1.2 } },
        { id: 'stops', type: 'circle', source: 'stops', minzoom: 11.5, paint: { 'circle-color': c.stop, 'circle-radius': 2.5 } },
        { id: 'names', type: 'symbol', source: 'names', minzoom: 11.2, layout: { 'icon-image': ['concat', light ? 'l:' : 'd:', ['get', 'n']], 'icon-padding': 6 } },
      ] };
    }
    // No font files here either, so every label is a small picture drawn on the spot.
    function demoMap(map) {
      const add = map.addLayer.bind(map), text = {
        'venue-cluster-count': { 'icon-image': ['concat', 'b:', ['to-string', ['get', 'total']]], 'icon-allow-overlap': true },
        'venue-dot-count': { 'icon-image': ['concat', 's:', ['to-string', ['get', 'count']]], 'icon-allow-overlap': true, 'icon-ignore-placement': true },
        'venue-labels': { 'icon-image': ['concat', 'p:', ['get', 'name'], '  ', ['to-string', ['get', 'count']]], 'icon-anchor': 'bottom', 'icon-offset': [0, -11] },
        'sm-hot-name': { 'icon-image': ['concat', 'p:', ['get', 'name']], 'icon-anchor': 'bottom', 'icon-offset': [0, -23], 'icon-allow-overlap': true },
      };
      map.addLayer = (l, before) => {
        if (text[l.id]) { const vis = l.layout.visibility; l = { ...l, layout: { ...text[l.id], ...(vis ? { visibility: vis } : {}) }, paint: {} }; }
        return add(l, before);
      };
      map.on('styleimagemissing', e => {
        const kind = e.id[0], s = e.id.slice(2), pill = kind === 'p', r = 2, g = document.createElement('canvas').getContext('2d');
        if (e.id[1] !== ':' || !s) return;
        const font = { b: '700 13px', s: '700 10.5px', p: '600 12px', l: '600 11px', d: '600 11px' }[kind] + ' system-ui, sans-serif';
        g.font = font;
        const w = Math.ceil(g.measureText(s).width) + (pill ? 18 : 4), hh = pill ? 24 : 16;
        g.canvas.width = w * r; g.canvas.height = hh * r; g.scale(r, r); g.font = font; g.textAlign = 'center'; g.textBaseline = 'middle';
        if (pill) { g.beginPath(); g.roundRect(1, 1, w - 2, hh - 2, 11); g.fillStyle = 'rgba(20,24,36,.95)'; g.fill(); g.lineWidth = 1.5; g.strokeStyle = '#5d9bff'; g.stroke(); }
        g.fillStyle = { b: '#0c0e14', s: '#0c0e14', p: '#eef1f8', l: '#77746a', d: '#8a93a6' }[kind];
        g.fillText(s, w / 2, hh / 2 + .5);
        if (!map.hasImage(e.id)) map.addImage(e.id, g.getImageData(0, 0, w * r, hh * r), { pixelRatio: r });
      });
      return map;
    }
""" % json.dumps(geo, separators=(",", ":"))

swap("    function glNamesOn() {", DEMO_JS + "\n    function glNamesOn() {")
swap("glMap = new maplibregl.Map({", "glMap = demoMap(new maplibregl.Map({")
swap("style: glStyleUrl(),", "style: demoStyle(),")
h = re.sub(r"(attributionControl: )\{ compact: true \},\s*\}\);", r"\1false }));", h, count=1)
swap("const base = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';", "return Promise.reject(new Error('no street map in the demo'));\n      const base = '';")
swap("      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);", "      window.demoLink = hash;")
# Nothing here signs up, submits, counts or calls home.
h = re.sub(r"s\.src = 'https://js\.hsforms\.net[^']*'", "s.src = 'data:,'", h)
h = re.sub(r"https://nyc-events-submissions[a-z.\-]*workers\.dev", "about:blank", h)
h = re.sub(r"<script[^>]*application/ld\+json[^>]*>.*?</script>", "", h, flags=re.S)
h = re.sub(r"<(link|meta)\b[^>]*(canonical|og:|twitter:|manifest|alternate|robots|icon)[^>]*>\n?", "", h)
h = re.sub(r"<script[^>]*src=[^>]*></script>", "", h)
# One small banner picture inside the file; other links go to the live site.
im = Image.open(f"{ROOT}/banner.jpg").convert("RGB")
im.thumbnail((1500, 1500))
buf = io.BytesIO()
im.save(buf, "WEBP", quality=62)
pic = "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()
h = re.sub(r"url\('(?:banner|static/)[^']*'\)", "var(--demo-pic)", h)
h = re.sub(r'(<a\b[^>]*?\bhref=")(?!https?:|#|mailto:|tel:|data:|about:)/?([^"]*)"', r'\1https://nycfunevents.com/\2"', h)
h = re.sub(r"<title>.*?</title>", """<title>Split map prototype</title>
<meta name="claude:search" content="A working prototype of an events homepage with a list and a map side by side. Moving or zooming the map changes the list, and pointing at a listing lights its pin. On a phone the list slides up over the map. Uses a sample of real listings for one evening.">""", h, count=1, flags=re.S)
CLOCK = """<script>{ const R = Date, off = R.parse('2026-12-26T17:30:00-05:00') - R.now();
  Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } }; }</script>
"""
h = h.replace("<style>", CLOCK + "<style>\n  :root { --demo-pic:url('" + pic + "'); }\n"
              "  .demo-note { padding:9px 20px; background:#ffd866; color:#1b1605; font-size:14px; line-height:1.4; } .demo-note { scroll-margin-top:52px; } @media (max-width:860px) { .demo-note { scroll-margin-top:0; padding:9px 14px; } }\n"
              "  #btn-open-submit-modal, .newsletter, #newsletter { display:none !important; }\n", 1)
swap('  <div class="layout">', '  <div class="demo-note" id="demo-note"><b>Prototype</b> with real listings for Saturday, Dec 26, 5 PM on. This map is a simple drawing; the site keeps its street map.</div>\n  <div class="layout">')
i = h.rindex("    apply(false);\n  </script>")
h = h[:i] + "    apply(false);\n    if (currentView !== 'map') switchView('map');\n    document.getElementById('demo-note').scrollIntoView();\n  </script>" + h[i + len("    apply(false);\n  </script>"):]
open(out, "w", encoding="utf-8").write(h)
print(f"{out}: {len(h.encode()):,} bytes")
print("outside addresses the page could still load:", sorted(set(re.findall(r"(?:src|url\()=?[\"'(]*(https?://[^\"')]+)", h)))[:12])
