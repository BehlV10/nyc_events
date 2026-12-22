"""PROTOTYPE: the homepage's split list and map.

The site already opens a map beside the list on wide screens, with a hovered card lighting its pin. This adds
the missing half: the map is the area filter. Moving or zooming it shows only what's inside the frame, picking a
borough flies there, and the list says how many events are in view and how many have no spot on the map.
Under 1100px the map stays put near the top and the list slides up over it as you scroll, like a maps app; tapping a
pin narrows the list to that place.

template.py's apply() calls smBegin / smInFrame / smEnd, and the map code calls smReady once the map exists.
"""

BAR_HTML = """
      <div id="sm-bar" class="sm-bar" hidden>
        <div class="sm-count" aria-live="polite"><strong id="sm-here"></strong> <span id="sm-rest"></span></div>
        <div class="sm-acts">
          <button type="button" id="sm-place" class="sm-btn on" hidden></button>
          <button type="button" id="sm-filters" class="sm-btn sm-small">Filters</button>
          <button type="button" id="sm-none" class="sm-btn" aria-pressed="false" hidden></button>
          <button type="button" id="sm-all" class="sm-btn">Whole city</button>
        </div>
      </div>
      <button type="button" id="sm-tomap" class="sm-tomap" hidden>Map</button>"""

FOLLOW_HTML = """
            <label class="sm-follow"><input type="checkbox" id="sm-follow" checked> Update the list as I move the map</label>"""

HERE_HTML = """
        <button type="button" id="sm-search" class="sm-search" hidden>Show events in this area</button>"""

CSS = r"""
  /* ---- split_map.py ---- */
  .sm-bar, .sm-follow, .sm-tomap, .sm-search { display:none; }
  body.map-open:not(.searching) .sm-bar:not([hidden]) { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px 14px; padding:2px 4px; }
  .sm-count { font-size:14px; color:var(--muted); } .sm-count strong { color:var(--fg); font-size:17px; margin-right:4px; }
  .sm-acts { display:flex; flex-wrap:wrap; gap:6px; }
  .sm-btn { font:inherit; font-size:13px; font-weight:600; min-height:36px; padding:0 13px; color:var(--fg); background:var(--card); border:1px solid var(--border); border-radius:999px; cursor:pointer; }
  .sm-btn:hover { border-color:var(--accent); } .sm-btn[hidden] { display:none; }
  .sm-btn.on, .sm-btn[aria-pressed="true"] { background:var(--accent); border-color:var(--accent); color:#0c0e14; }
  body.map-open .map-header-title, body.map-open #map-selected-venue, body.map-open .ongoing { display:none !important; }
  body.map-open #map-view-wrapper { position:sticky; }
  body.map-open main { overflow-anchor:none; }   /* the count bar appearing must not push the page down */
  body.map-open .sm-search:not([hidden]) { display:block; position:absolute; top:62px; left:50%; transform:translateX(-50%); z-index:5; min-height:40px; padding:0 18px; border:0; border-radius:999px; background:var(--accent); color:#0c0e14; font:inherit; font-size:14px; font-weight:700; cursor:pointer; box-shadow:0 6px 20px rgba(0,0,0,.45); }
  @media (min-width:1100px) {
    .sm-small { display:none; }
    /* Search, filters and the count stay in view, so the map keeps one size while the list scrolls */
    body.map-open main { row-gap:0; }
    body.map-open main > .home-search { position:sticky; top:var(--sm-nav, 0px); z-index:22; background:var(--bg); padding:10px 0 8px; }
    body.map-open main > .home-bar { position:sticky; top:calc(var(--sm-nav, 0px) + var(--sm-search, 62px)); z-index:21; background:var(--bg); padding:0 0 8px; }
    body.map-open.map-open main > .sm-bar:not([hidden]) { position:sticky; top:var(--sm-top, 160px); z-index:20; background:var(--bg); padding:4px 4px 10px; min-height:50px; }
    body.map-open main > .tag-row:not([hidden]) { padding-bottom:10px; }
    body.map-open .day { margin-bottom:14px; } body.map-open .day h2 { position:static; }
    body.map-open .day h2.stuck > :not(.h2-now):not(.h2-filter) { display:revert; } body.map-open .day h2.stuck .h2-now { display:none; }
    body.map-open .layout { max-width:1800px; grid-template-columns:minmax(0,1fr); }
    body.map-open aside.filters { display:none; }
    body.map-open.sm-filters .layout { grid-template-columns:240px minmax(0,1fr); }
    body.map-open.sm-filters aside.filters { display:flex; }
    body.map-open .home-bar .quick-row > #mobile-filter-toggle { display:inline-flex; align-items:center; gap:4px; }
    body.map-open.sm-filters #mobile-filter-toggle { background:var(--accent); color:#0c0e14; }
    body.map-open main { grid-template-columns:minmax(0,1fr) minmax(0,1.1fr); column-gap:18px; }
    body.map-open .sm-follow { display:inline-flex; align-items:center; gap:7px; font-size:13px; font-weight:600; color:var(--fg); cursor:pointer; margin-right:auto; }
    body.map-open .sm-follow input { width:16px; height:16px; accent-color:var(--accent); }
    body.map-open .map-header-actions { display:flex; align-items:center; gap:8px; width:100%; }
    body.map-open #map-view-wrapper { top:var(--sm-top, 160px); padding:10px; gap:8px; }
    body.map-open #map-view-wrapper .leaflet-map { height:calc(100vh - var(--sm-top, 160px) - 72px); min-height:320px; }
    .event.pin-hot { background:color-mix(in srgb, var(--accent) 14%, var(--card)); }
  }
  @media (min-width:1360px) {
    /* Room for dates and filters on one row */
    body.map-open:not(.sm-filters) .home-bar { flex-direction:row; flex-wrap:wrap; align-items:center; gap:8px 14px; }
    body.map-open:not(.sm-filters) .home-bar .quick-row { flex:1 1 auto; }
    body.map-open:not(.sm-filters) .home-bar > :not(.week-nav):not(.quick-row) { flex-basis:100%; }
  }
  @media (max-width:1099.98px) {
    /* The map holds still; everything after it is a sheet that scrolls up over it */
    body.map-open #map-view-wrapper { top:0; z-index:0; width:100vw; margin-left:calc(50% - 50vw); padding:0; gap:0; border:0; border-radius:0; }
    body.map-open #map-view-wrapper .leaflet-map { height:58vh; height:58svh; border:0; border-radius:0; }
    body.map-open .map-header { display:none; }
    body.map-open .layout { overflow:visible; }
    body.map-open main > .sm-bar ~ * { position:relative; z-index:2; margin-top:0; box-shadow:0 0 0 24px var(--bg); clip-path:inset(0 -24px -24px -24px); }
    body.map-open:not(.searching) .sm-bar:not([hidden]) { position:relative; z-index:3; margin:-26px calc(50% - 50vw) 0; padding:20px 14px 8px; background:var(--bg); border-radius:18px 18px 0 0; box-shadow:0 24px 0 var(--bg), 0 -8px 24px rgba(0,0,0,.3); }
    .sm-count { flex-basis:100%; } .sm-acts { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; } .sm-btn { flex:none; }
    .sm-bar::before { content:""; position:absolute; top:8px; left:50%; width:40px; height:4px; margin-left:-20px; border-radius:4px; background:var(--muted); opacity:.55; }
    .sm-btn { min-height:44px; }
    body.map-open .day { border:0; border-radius:0; background:var(--bg); padding:0 6px 12px; } body.map-open .day h2 { background:var(--bg); }
    body.map-open main > .sm-tomap:not([hidden]) { display:flex; align-items:center; position:fixed; z-index:900; left:50%; bottom:calc(18px + env(safe-area-inset-bottom, 0px)); transform:translateX(-50%); min-height:46px; padding:0 26px; border:0; border-radius:999px; background:var(--fg); color:var(--bg); font:inherit; font-size:15px; font-weight:700; box-shadow:0 8px 26px rgba(0,0,0,.5); clip-path:none; }
  }
"""

JS = r"""
    // ---- split_map.py: the map is the area filter ----
    const smEl = id => document.getElementById(id), smWide = matchMedia('(min-width: 1100px)');
    let smBox = null;          // what the map shows: { w, s, e, n }; null until the map is up
    let smPlace = null;        // one place picked by tapping its pin (small screens)
    let smNoSpot = false;      // also list events that have no spot on the map
    let smMoving = false;      // apply() is running because the map moved, so the pins are already right
    let smStart = null;        // "lat,lng,zoom" from a shared link
    let smWait = 0, smQuiet = 0;
    const smStat = { here: 0, away: 0, none: 0 };
    const smOn = () => currentView === 'map' && !starredOnly;
    const smCalm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
    const smKey = m => `${m.lat.toFixed(4)},${m.lng.toFixed(4)}`;

    const smName = v => v.name.replace(/\s*\([^)]*\)$/, '');
    function smBegin() { smStat.here = smStat.away = smStat.none = 0; return smOn() && !!smBox; }
    // Only cards that pass every other filter get here, so the counts add up to what the pins show.
    function smInFrame(li, m) {
      if (m.lat === undefined) { m.lat = parseFloat(li.dataset.lat); m.lng = parseFloat(li.dataset.lng); }
      if (isNaN(m.lat) || isNaN(m.lng)) { smStat[m.smAt = 'none']++; return smNoSpot && !smPlace; }
      const ok = smPlace ? smKey(m) === smPlace.key : m.lng >= smBox.w && m.lng <= smBox.e && m.lat >= smBox.s && m.lat <= smBox.n;
      smStat[m.smAt = ok ? 'here' : 'away']++;
      return ok;
    }
    function smEnd() {
      const bar = smEl('sm-bar');
      bar.hidden = !smOn() || !smBox;
      if (bar.hidden) return;
      const n = smStat.here, s = k => k === 1 ? '' : 's';
      smEl('sm-here').textContent = smPlace ? `${n} event${s(n)} at ${smPlace.name}` : n ? `${n} event${s(n)} on this map` : 'Nothing on this part of the map';
      smEl('sm-rest').textContent = !smPlace && smStat.away ? `${smStat.away} elsewhere` : '';
      if (!n && smStat.away) smEl('no-events-msg').style.display = 'none';
      const none = smEl('sm-none');
      none.hidden = !!smPlace || !smStat.none;
      none.setAttribute('aria-pressed', smNoSpot);
      none.textContent = smNoSpot ? `Hide ${smStat.none} with no map location` : `+ ${smStat.none} with no map location`;
      const place = smEl('sm-place');
      place.hidden = !smPlace; place.textContent = 'Back to the whole map ✕';
      smEl('sm-all').hidden = !!smPlace || !smStat.away;
    }

    function smBounds() {
      if (glMap) { const b = glMap.getBounds(); return { w: b.getWest(), s: b.getSouth(), e: b.getEast(), n: b.getNorth() }; }
      const b = leafletMap.getBounds(); return { w: b.getWest(), s: b.getSouth(), e: b.getEast(), n: b.getNorth() };
    }
    // Rerun the filters for a new frame. The list starts over from its top if you had scrolled into it.
    function smApply() {
      smMoving = true;
      try { apply(); } finally { smMoving = false; }
      const day = document.querySelector('main > .day:not(.out-of-week):not(.empty)'), gap = day && day.getBoundingClientRect().top - smEl('sm-bar').getBoundingClientRect().bottom;
      if (smWide.matches && day && gap < 0) window.scrollTo({ top: scrollY + gap, behavior: 'instant' });
      if (glPopup && glPopup.isOpen() && smBox) { const p = glPopup.getLngLat(); if (p.lng < smBox.w || p.lng > smBox.e || p.lat < smBox.s || p.lat > smBox.n) glPopup.remove(); }
    }
    function smUse() {
      const b = smBounds();
      if (!(b.e > b.w && b.n > b.s)) return;      // the map has no size yet
      smBox = b; smEl('sm-search').hidden = true;
      smApply();
    }
    function smMoved() {
      if (currentView !== 'map') return;
      clearTimeout(smWait);
      smWait = setTimeout(() => {
        if (smPlace && Date.now() > smQuiet) smPlace = null;    // moving on from a picked place
        if (smEl('sm-follow').checked || !smWide.matches || !smBox) smUse();
        else smEl('sm-search').hidden = false;
      }, 120);
    }
    // Frame a set of points, leaving out the farthest few so one stray pin doesn't zoom the map out.
    function smFit(pts, animate) {
      if (!pts.length || !(glMap || leafletMap)) return;
      const cut = k => { const v = pts.map(p => p[k]).sort((a, b) => a - b), d = v.length > 20 ? Math.floor(v.length * .06) : 0; return [v[d], v[v.length - 1 - d]]; };
      const [s, n] = cut(0), [w, e] = cut(1), go = !!animate && !smCalm();
      if (glMap) glMap.fitBounds([[w, s], [e, n]], { padding: 34, maxZoom: 14, animate: go, duration: 700 });
      else leafletMap.fitBounds([[s, w], [n, e]], { padding: [34, 34], maxZoom: 15, animate: go });
    }
    const smPins = city => Array.from(document.querySelectorAll('.day:not(.out-of-week) .cities .event[data-lat]'))
      .filter(li => (!city || li.dataset.city === city) && li._meta && (!li._meta.hidden || li._meta.offMap)).map(li => [+li.dataset.lat, +li.dataset.lng]);

    // The map exists (called again if the vector map gives way to Leaflet).
    function smReady() {
      const map = glMap || leafletMap;
      if (!map || map._sm) return;
      map._sm = true;
      map.on('moveend', smMoved);
      if (smStart) { mapSetView(smStart[0], smStart[1], smStart[2]); smStart = null; }
      if (glMap) {
        glMap.on('click', ev => {
          if (smWide.matches || pinPlacing) return;
          // A fingertip covers more than a dot: take the nearest pin within 18px.
          const r = 18, p = ev.point, hits = glMap.queryRenderedFeatures([[p.x - r, p.y - r], [p.x + r, p.y + r]], { layers: ['venue-dots', 'venue-clusters'] });
          if (!hits.length) { smPick(null); return; }
          const far = f => { const q = glMap.project(f.geometry.coordinates); return Math.hypot(q.x - p.x, q.y - p.y); };
          const f = hits.sort((a, b) => far(a) - far(b))[0];
          if (f.properties.i !== undefined) smPick(mapVenues[f.properties.i]);
        });
        glMap.on('mousemove', 'venue-dots', ev => { const v = mapVenues[ev.features[0].properties.i]; if (smWide.matches && v && v !== smReady.last) { smReady.last = v; uxHotCards(smKey(v)); smHot(v); } });
        glMap.on('mouseleave', 'venue-dots', () => { if (!smWide.matches) return; smReady.last = null; uxHotCards(null); smHot(null); });
      }
      smMoved();
    }
    // The lit pin has its own layer, so it shows even while its place is folded into a cluster.
    function smHot(v) {
      if (!glMap || !glMap.isStyleLoaded || !glMap.getSource('venues')) return;
      const data = { type: 'FeatureCollection', features: v ? [{ type: 'Feature', geometry: { type: 'Point', coordinates: [v.lng, v.lat] }, properties: { name: smName(v) } }] : [] };
      const src = glMap.getSource('sm-hot');
      if (src) { src.setData(data); return; }
      const accent = (getComputedStyle(document.documentElement).getPropertyValue('--accent') || '').trim() || '#5d9bff';
      glMap.addSource('sm-hot', { type: 'geojson', data });
      glMap.addLayer({ id: 'sm-hot-ring', type: 'circle', source: 'sm-hot', paint: { 'circle-color': accent, 'circle-opacity': .3, 'circle-stroke-color': '#fff', 'circle-stroke-width': 3, 'circle-radius': 19 } });
      glMap.addLayer({ id: 'sm-hot-dot', type: 'circle', source: 'sm-hot', paint: { 'circle-color': '#fff', 'circle-stroke-color': accent, 'circle-stroke-width': 4, 'circle-radius': 7 } });
      glMap.addLayer({ id: 'sm-hot-name', type: 'symbol', source: 'sm-hot',
        layout: { 'text-field': ['get', 'name'], 'text-size': 13, 'text-max-width': 30, 'text-font': ['Montserrat Medium', 'Open Sans Semibold', 'Noto Sans Regular'], 'text-anchor': 'bottom', 'text-offset': [0, -1.9],
                  'icon-image': 'venue-pill', 'icon-text-fit': 'both', 'icon-text-fit-padding': [4, 9, 4, 9], 'text-allow-overlap': true, 'icon-allow-overlap': true },
        paint: { 'text-color': '#eef1f8' } });
    }
    // Tapping a pin on a phone: the list below becomes that place's events.
    function smPick(v) {
      if (!v && !smPlace) return;
      smPlace = v ? { key: smKey(v), name: smName(v) } : null;
      smQuiet = Date.now() + 900;
      smHot(v);
      document.querySelectorAll('.venue-marker').forEach(p => p.classList.toggle('pin-hot', !!v && p.dataset.key === smKey(v)));
      smApply();
    }
    // A clicked pin's cards may be folded behind "Show 30 more": unfold that category so the list can jump to them.
    function smUnfold(key) {
      document.querySelectorAll('.day:not(.out-of-week) .cities .event.over:not(.hidden)').forEach(li => {
        const b = li.closest('.bucket');
        if (b && !b._open && li._meta && li._meta.lat !== undefined && smKey(li._meta) === key) { b._open = true; uxLimitBucket(b, b._shown); }
      });
    }
    // How much of the screen the menu, search box and filter rows take: the map gets the rest.
    const smNav = () => { const n = smEl('home-nav'); return n && getComputedStyle(n).position === 'sticky' ? n.offsetHeight : 0; };
    function smSizes() {
      if (currentView !== 'map' || !smWide.matches) return;
      const st = document.body.style, nav = smNav(), search = document.querySelector('main > .home-search').offsetHeight, bar = document.querySelector('.home-bar');
      const rows = document.querySelector('.home-bar .quick-row').getBoundingClientRect().bottom - bar.getBoundingClientRect().top;   // not the panels that open under them
      st.setProperty('--sm-nav', nav + 'px'); st.setProperty('--sm-search', search + 'px'); st.setProperty('--sm-top', Math.round(nav + search + rows + 8) + 'px');
      mapResize();
    }
    addEventListener('resize', smSizes);
    function smOpened(on) {
      if (!on) { smBox = null; smPlace = null; document.body.classList.remove('sm-filters'); smEl('sm-tomap').hidden = true; return; }
      smSizes();
      // Bring the map to the top of the screen, where it has the most room.
      const at = smWide.matches ? document.querySelector('.home-search') : smEl('map-view-wrapper');
      if (document.readyState === 'complete') window.scrollTo({ top: at.getBoundingClientRect().top + scrollY - (smWide.matches ? smNav() : 0), behavior: smCalm() ? 'auto' : 'smooth' });
    }
    function smToMap() {
      const w = smEl('map-view-wrapper'), was = w.style.position;
      w.style.position = 'relative';                 // where it sits when it isn't stuck
      const top = w.getBoundingClientRect().top + scrollY;
      w.style.position = was;
      window.scrollTo({ top, behavior: smCalm() ? 'auto' : 'smooth' });
    }
    smEl('sm-tomap').addEventListener('click', smToMap);
    addEventListener('scroll', () => {
      if (currentView === 'map' && !smWide.matches) smEl('sm-tomap').hidden = smEl('sm-bar').hidden || smEl('sm-bar').getBoundingClientRect().bottom > 40;
    }, { passive: true });
    smEl('sm-search').addEventListener('click', smUse);
    smEl('sm-follow').addEventListener('change', e => { if (e.target.checked) smUse(); });
    smEl('sm-place').addEventListener('click', () => smPick(null));
    smEl('sm-filters').addEventListener('click', () => mobileToggle.click());
    smEl('sm-none').addEventListener('click', () => { smNoSpot = !smNoSpot; smApply(); });
    smEl('sm-all').addEventListener('click', () => { smPlace = null; smFit(smPins(), true); });
    // With the map open an area button moves the map instead of filtering by borough.
    smEl('location-chips').addEventListener('click', e => {
      const chip = e.target.closest('.loc-chip');
      if (!chip || !smOn() || !smBox) return;
      e.stopPropagation(); e.preventDefault();
      smPlace = null;
      smFit(smPins(chip.dataset.city === 'all' ? null : chip.dataset.city), true);
    }, true);
    // On a computer the left column gives its room to the map; Filters brings it back.
    mobileToggle.addEventListener('click', e => {
      if (!smWide.matches || currentView !== 'map') return;
      e.stopImmediatePropagation();
      document.body.classList.toggle('sm-filters');
      smSizes();
    }, true);
"""
