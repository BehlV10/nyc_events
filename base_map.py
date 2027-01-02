"""One quiet map background for the site's maps, and the same few calls whichever way it is drawn.

The background is OpenFreeMap (OpenStreetMap's data, no key, no limit on views) in soft colors of our own, drawn by MapLibre,
which needs WebGL. OpenFreeMap promises no uptime, so there is a backup: when a browser has no WebGL, or the
script, the style or the first tiles don't arrive, the same pins go on a Leaflet map with OpenStreetMap's own tiles.
?mapengine=leaflet in the address shows the backup on purpose.

Only /dance-parties/ uses it so far (dance_hub.py). Another page needs script(), CSS, and:

  baseMap(el, { lat, lng, zoom, plain }, function (map) { ... }, function () { ... })

The first function runs when there is a map to put pins on, and again if the backup has to take over: put the pins on
the map it is handed. The second runs when no map could load at all. plain: straight to the backup's look. Zooms are
Leaflet's numbers on both.

  map.pins([{ lat, lng, el, title, top, click }])   replaces every pin; el is the page's own element, drawn centered
  map.project(lat, lng), map.zoom()                 pixels at this zoom, for grouping pins that would overlap
  map.view(lat, lng, zoom), map.fitZoom(points)     fitZoom: the zoom that shows all the points
  map.popup(lat, lng, html), map.closePopup(), map.resize()
  map.above(lat, lng, h)                            moves the map if something h tall at its bottom covers the spot
  map.point(lat, lng, name), map.point()            names a spot, or shows which way it is when it's off the map
  map.on('click' | 'zoomed', fn)                    click: fn(lat, lng)
"""

MAPLIBRE = "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl"   # the version the main page and Exhibitions load
LEAFLET = "https://unpkg.com/leaflet@1.9.4/dist/leaflet"
TILES = "https://tiles.openfreemap.org"

# For pages where a computer shows the map right away. Phones open theirs with a button, so they load nothing early.
HEAD = (f'<link rel="preconnect" href="{TILES}" crossorigin media="(min-width:901px)">\n'
        f'<link rel="preload" as="script" href="{MAPLIBRE}.js" crossorigin media="(min-width:901px)">')

CSS = """
.base-map { position:relative; overflow:hidden; background:#1e222a; }
[data-theme="light"] .base-map { background:#f4f2ed; }
html:not([data-theme="light"]) .base-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg) brightness(.95); }
.bm-pin { border:0; padding:0; margin:0; background:none; font:inherit; cursor:pointer; }
.bm-name { position:absolute; z-index:500; left:0; top:0; max-width:min(240px,80%); box-sizing:border-box; padding:5px 9px; border-radius:8px; background:var(--fg); color:var(--bg); font:700 13px/1.3 system-ui,sans-serif; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; pointer-events:none; }
.bm-name[hidden] { display:none; }
.bm-name i { display:inline-block; margin-left:7px; font-style:normal; }
.base-map.maplibregl-map { font-family:inherit; }
.base-map .maplibregl-ctrl-attrib { font-size:12px; line-height:1.5; }
.base-map .maplibregl-popup { z-index:6; }
.base-map .maplibregl-popup-content { padding:12px 14px; border-radius:12px; background:var(--card); color:var(--fg); box-shadow:0 6px 24px rgba(0,0,0,.35); }
.base-map .maplibregl-popup-close-button { width:30px; height:30px; color:var(--muted); font-size:20px; line-height:1; }
.base-map .maplibregl-popup-anchor-top .maplibregl-popup-tip, .base-map .maplibregl-popup-anchor-top-left .maplibregl-popup-tip, .base-map .maplibregl-popup-anchor-top-right .maplibregl-popup-tip { border-bottom-color:var(--card); }
.base-map .maplibregl-popup-anchor-bottom .maplibregl-popup-tip, .base-map .maplibregl-popup-anchor-bottom-left .maplibregl-popup-tip, .base-map .maplibregl-popup-anchor-bottom-right .maplibregl-popup-tip { border-top-color:var(--card); }
.base-map .maplibregl-popup-anchor-left .maplibregl-popup-tip { border-right-color:var(--card); }
.base-map .maplibregl-popup-anchor-right .maplibregl-popup-tip { border-left-color:var(--card); }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-group { background:var(--card); }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-group button + button { border-top-color:rgba(255,255,255,.16); }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-group .maplibregl-ctrl-icon { filter:invert(1); }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-attrib { background:rgba(20,22,28,.85); color:#b9bdc7; }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-attrib a { color:#d5d8df; }
html:not([data-theme="light"]) .base-map .maplibregl-ctrl-attrib-button { filter:invert(.85); }
"""

JS = r"""(function () {
  var GL = '__MAPLIBRE__', LEAF = '__LEAFLET__', TILES = '__TILES__', WAIT = 12000;
  var loads = {};
  function add(tag, set) { return new Promise(function (ok, no) { var e = Object.assign(document.createElement(tag), set); e.onload = ok; e.onerror = no; document.head.appendChild(e); }); }
  function load(at) {   // the script and its styles, once a page
    if (!loads[at]) {
      loads[at] = Promise.all([add('link', { rel: 'stylesheet', href: at + '.css', crossOrigin: 'anonymous' }), add('script', { src: at + '.js', crossOrigin: 'anonymous' })]);
      loads[at].catch(function () { loads[at] = null; });
    }
    return loads[at];
  }
  function webgl() {
    try { var c = document.createElement('canvas'); return !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl'))); } catch (e) { return false; }
  }
  function light() { return document.documentElement.getAttribute('data-theme') === 'light'; }
  // OpenFreeMap's two plain styles are gray all over. These colors bring back what helps people find their way, blue water
  // and green parks, and keep the streets quiet so the pins stand out. What only drivers, pilots and ferries need comes off.
  // Matched by layer name, so a layer that gets renamed keeps its own look.
  var DAY = { land: '#f4f2ed', green: '#cbe5c0', water: '#b5d9ec', road: '#ffffff', major: '#ffffff', motorway: '#ffffff', casing: '#dedad1', line: '#dcd8cf', building: '#eae7e0', name: '#555c69', street: '#6f747e', sea: '#40799a', halo: '#fbfaf7' };
  var NIGHT = { land: '#1e222a', green: '#25443a', water: '#123650', road: '#2f3540', major: '#3b4351', motorway: '#4b5567', casing: '#1e222a', line: '#3f4756', building: '#262b34', name: '#b4bac7', street: '#8b93a3', sea: '#7fa6c6', halo: '#15181e' };
  function tidy(style) {
    var C = light() ? DAY : NIGHT, is = function (l, re) { return re.test(l.id); };
    var layers = style.layers.filter(function (l) { return !is(l, /shield|^airport$|^highway_name_motorway$|^waterway_line_label$/); });
    layers.forEach(function (l) {
      var p = l.paint = l.paint || {};
      if (l.type === 'background') p['background-color'] = C.land;
      else if (l.type === 'fill') {
        p['fill-color'] = is(l, /^water/) ? C.water : is(l, /park|wood/) ? C.green : is(l, /^building/) ? C.building : C.land;
        if (is(l, /park|wood/)) p['fill-opacity'] = 1;
        if (p['fill-outline-color']) p['fill-outline-color'] = C.line;
      } else if (l.type === 'line') p['line-color'] = is(l, /^waterway/) ? C.water : is(l, /casing/) ? C.casing : is(l, /motorway/) ? C.motorway : is(l, /major/) ? C.major : is(l, /boundary|rail|aeroway/) ? C.line : C.road;
      else if (l.type === 'symbol') {
        p['text-color'] = is(l, /^water/) ? C.sea : is(l, /^highway/) ? C.street : C.name;
        p['text-halo-color'] = is(l, /^water/) ? C.water : C.halo; p['text-halo-width'] = 1.2;
        if (is(l, /^highway/) && l.filter) l.filter = ['all', l.filter, ['!=', ['get', 'class'], 'ferry']];
      }
    });
    var at = layers.findIndex(function (l) { return l.id === 'water'; });
    if (at >= 0) {   // neither style draws city parks
      var green = function (id, from, classes) { return { id: id, type: 'fill', source: layers[at].source, 'source-layer': from, filter: ['in', ['get', 'class'], ['literal', classes]], paint: { 'fill-color': C.green } }; };
      layers.splice(at, 0, green('bm-parks', 'landcover', ['grass', 'wood']), green('bm-cemeteries', 'landuse', ['cemetery']));
    }
    style.layers = layers;
    return style;
  }
  function dress(map) { map.setStyle(TILES + '/styles/' + (light() ? 'positron' : 'dark'), { diff: false, transformStyle: function (was, now) { return tidy(now); } }); }
  function project(lat, lng, z) {   // Web Mercator pixels, as Leaflet counts them
    var size = 256 * Math.pow(2, z), s = Math.sin(lat * Math.PI / 180);
    return { x: (lng / 360 + 0.5) * size, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * size };
  }

  function under(el, p, h) { var room = el.clientHeight - h; return p.y > room - 24 ? p.y - Math.max(70, room / 2) : 0; }   // how far up a spot has to go to clear something h tall at the bottom

  // The label that names a spot. Off the map, it sits at the edge with an arrow that points the way.
  function namer(el, px) {
    var tag = document.createElement('div'), at = null;
    tag.className = 'bm-name'; tag.hidden = true; el.appendChild(tag);
    function place() {
      tag.hidden = !at;
      if (!at) return;
      var p = px(at[0], at[1]), w = el.clientWidth, h = el.clientHeight, off = p.x < 0 || p.y < 0 || p.x > w || p.y > h;
      tag.textContent = at[2];
      if (off) {
        var i = document.createElement('i'); i.textContent = '➜';
        i.style.transform = 'rotate(' + Math.round(Math.atan2(p.y - h / 2, p.x - w / 2) * 180 / Math.PI) + 'deg)';
        tag.appendChild(i);
      }
      var tw = tag.offsetWidth, th = tag.offsetHeight, y = off ? p.y - th / 2 : p.y - th - 22;
      if (!off && y < 6) y = p.y + 22;
      tag.style.transform = 'translate(' + Math.round(Math.max(6, Math.min(w - tw - 6, p.x - tw / 2))) + 'px,' + Math.round(Math.max(6, Math.min(h - th - 6, y))) + 'px)';
    }
    return { set: function (lat, lng, name) { at = name ? [lat, lng, name] : null; place(); }, place: place, drop: function () { tag.remove(); } };
  }

  function leafletMap(el, o) {
    var map = L.map(el, { scrollWheelZoom: false }).setView([o.lat, o.lng], o.zoom), layer = L.layerGroup().addTo(map);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(map);
    var name = namer(el, function (a, b) { return map.latLngToContainerPoint([a, b]); });
    map.on('move', name.place);
    return {
      kind: 'leaflet',
      zoom: function () { return map.getZoom(); },
      project: function (a, b) { return project(a, b, map.getZoom()); },
      view: function (a, b, z) { map.setView([a, b], z); },
      fitZoom: function (pts) { return map.getBoundsZoom(L.latLngBounds(pts), false, L.point(60, 60)); },
      pins: function (list) {
        layer.clearLayers();
        list.forEach(function (p) {
          var m = L.marker([p.lat, p.lng], { title: p.title || '', interactive: !!p.click, keyboard: !!p.click, zIndexOffset: p.top ? 1000 : 0, icon: L.divIcon({ className: 'bm-pin', html: p.el, iconSize: [p.size, p.size] }) }).addTo(layer);
          if (p.click) m.on('click', p.click);
        });
      },
      popup: function (a, b, html) { L.popup({ maxWidth: 270 }).setLatLng([a, b]).setContent(html).openOn(map); },
      closePopup: function () { map.closePopup(); },
      above: function (a, b, h) { var d = under(el, map.latLngToContainerPoint([a, b]), h); if (d) map.panBy([0, d]); },
      resize: function () { map.invalidateSize(); },
      point: name.set,
      on: function (what, fn) { if (what === 'click') map.on('click', function (ev) { fn(ev.latlng.lat, ev.latlng.lng); }); else map.on('zoomend', fn); }
    };
  }

  function glMap(el, o, broke) {
    var map = new maplibregl.Map({ container: el, center: [o.lng, o.lat], zoom: o.zoom - 1, minZoom: 8, maxZoom: 18, scrollZoom: false, dragRotate: false, pitchWithRotate: false, touchPitch: false, attributionControl: { customAttribution: [] } });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-left');
    var name = namer(el, function (a, b) { return map.project([b, a]); }), pins = [], popup = null, styled = false, good = false, bad = 0;
    map.on('move', name.place);
    // Good once the street tiles start to arrive. Until then a style that fails, or tiles that do, bring in the backup; a tile missed later doesn't.
    map.on('style.load', function () { styled = true; });
    map.on('sourcedata', function (e) { if (e.tile && e.tile.state === 'loaded' && e.source && e.source.type === 'vector') good = true; });
    map.on('error', function () { if (!good && (!styled || ++bad > 2)) broke(); });
    var was = light(), look = new MutationObserver(function () { if (light() !== was) { was = light(); dress(map); } });
    look.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    dress(map);
    return {
      kind: 'gl',
      good: function () { return good; },
      center: function () { var c = map.getCenter(); return [c.lat, c.lng]; },
      drop: function () { look.disconnect(); name.drop(); try { map.remove(); } catch (e) {} },
      zoom: function () { return map.getZoom() + 1; },
      project: function (a, b) { return project(a, b, map.getZoom() + 1); },
      view: function (a, b, z) { map.easeTo({ center: [b, a], zoom: z - 1, duration: 500 }); },
      fitZoom: function (pts) {
        var b = new maplibregl.LngLatBounds(); pts.forEach(function (p) { b.extend([p[1], p[0]]); });
        var c = map.cameraForBounds(b, { padding: 50, maxZoom: 17 });
        return c ? c.zoom + 1 : map.getZoom() + 1;
      },
      pins: function (list) {
        pins.forEach(function (m) { m.remove(); });
        pins = list.map(function (p) {
          var b = document.createElement(p.click ? 'button' : 'div');
          b.className = 'bm-pin'; b.style.width = b.style.height = p.size + 'px';
          if (p.click) { b.type = 'button'; b.addEventListener('click', function (ev) { ev.stopPropagation(); p.click(); }); } else b.style.pointerEvents = 'none';
          b.appendChild(p.el);
          var m = new maplibregl.Marker({ element: b }).setLngLat([p.lng, p.lat]).addTo(map);
          if (p.title) { b.title = p.title; b.setAttribute('aria-label', p.title); }
          if (p.top) b.style.zIndex = 4;
          return m;
        });
      },
      popup: function (a, b, html) {
        if (popup) popup.remove();
        popup = new maplibregl.Popup({ maxWidth: '290px', offset: 16, focusAfterOpen: false }).setLngLat([b, a]).setHTML(html).addTo(map);
      },
      closePopup: function () { if (popup) popup.remove(); popup = null; },
      above: function (a, b, h) { var d = under(el, map.project([b, a]), h); if (d) map.panBy([0, d]); },
      resize: function () { map.resize(); },
      point: name.set,
      on: function (what, fn) { if (what === 'click') map.on('click', function (ev) { fn(ev.lngLat.lat, ev.lngLat.lng); }); else map.on('zoomend', fn); }
    };
  }

  window.baseMap = function (el, o, ready, failed) {
    var gl = null, over = false;
    el.classList.add('base-map');
    function backup() {
      if (over) return;
      over = true;
      if (gl) { var c = gl.center(); o = { lat: c[0], lng: c[1], zoom: Math.round(gl.zoom()) }; gl.drop(); gl = null; }
      el.innerHTML = ''; el.classList.remove('maplibregl-map');
      if (window.L && L.map) return ready(leafletMap(el, o));
      load(LEAF).then(function () { ready(leafletMap(el, o)); }, failed);
    }
    function check() {   // nothing after a while: a page in the background gets more time, since it isn't drawing
      if (over || (gl && gl.good())) return;
      if (document.hidden) return setTimeout(check, WAIT / 2);
      backup();
    }
    if (o.plain || /[?&#]mapengine=leaflet\b/.test(location.href) || !webgl()) return backup();
    setTimeout(check, WAIT);
    load(GL).then(function () {
      if (over) return;
      try { gl = glMap(el, o, backup); } catch (e) { return backup(); }
      ready(gl);
    }, backup);
  };
})();
"""


def script():
    return JS.replace("__MAPLIBRE__", MAPLIBRE).replace("__LEAFLET__", LEAFLET).replace("__TILES__", TILES)
