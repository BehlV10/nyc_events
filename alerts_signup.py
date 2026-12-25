"""NYC Fun Events custom & per-post email alerts signup page (/alerts/).

One lightweight page that adapts to URL parameters so every Reddit post, neighborhood page, or
category guide can link to its own pre-scoped 1-field signup:
  /alerts/?preset=astoria
  /alerts/?preset=prospect-heights
  /alerts/?preset=comedy
  /alerts/?preset=free
  /alerts/?area=williamsburg+greenpoint&cat=music,comedy&cadence=weekend
"""
import json
import os
from html import escape

PAGE_SLUG = "alerts"
PAGE_TITLE = "Custom NYC Event Alerts by Neighborhood & Interest"
PAGE_DESCRIPTION = (
    "Pick your NYC neighborhoods, boroughs, and favorite event types (concerts, comedy, art, free stuff) "
    "and get one tailored weekly email — no spam, edit or unsubscribe in one click."
)

# Set ALERTS_WORKER_URL in the build environment once alerts-worker is deployed.
DEFAULT_WORKER_URL = os.environ.get("ALERTS_WORKER_URL", "").strip()

POPULAR_AREAS = [
    # Hand-drawn roundup neighborhoods + most-requested NYC areas
    ("astoria", "Astoria", "Queens"),
    ("east-village", "East Village", "Manhattan"),
    ("prospect-heights", "Prospect Heights", "Brooklyn"),
    ("crown-heights", "Crown Heights", "Brooklyn"),
    ("williamsburg", "Williamsburg", "Brooklyn"),
    ("bushwick", "Bushwick", "Brooklyn"),
    ("greenpoint", "Greenpoint", "Brooklyn"),
    ("park-slope", "Park Slope", "Brooklyn"),
    ("bed-stuy", "Bed-Stuy", "Brooklyn"),
    ("fort-greene", "Fort Greene", "Brooklyn"),
    ("lower-east-side", "Lower East Side", "Manhattan"),
    ("west-village", "West Village", "Manhattan"),
    ("chelsea", "Chelsea", "Manhattan"),
    ("hells-kitchen", "Hell's Kitchen", "Manhattan"),
    ("harlem", "Harlem", "Manhattan"),
    ("upper-west-side", "Upper West Side", "Manhattan"),
    ("upper-east-side", "Upper East Side", "Manhattan"),
    ("long-island-city", "Long Island City", "Queens"),
    ("ridgewood", "Ridgewood", "Queens"),
    ("sunnyside", "Sunnyside", "Queens"),
]

BOROUGHS = [
    ("manhattan", "Manhattan"),
    ("brooklyn", "Brooklyn"),
    ("queens", "Queens"),
    ("bronx", "The Bronx"),
    ("staten-island", "Staten Island"),
]

CATEGORIES = [
    ("music", "🎸 Live Music"),
    ("comedy", "😂 Comedy"),
    ("clubbing", "🪩 DJ & Nightlife"),
    ("theater", "🎭 Theater"),
    ("art", "🎨 Art & Galleries"),
    ("film", "🎬 Film"),
    ("dance", "💃 Social Dancing"),
    ("food", "🍷 Food & Drink"),
    ("markets", "🛍️ Markets & Pop-Ups"),
    ("outdoors", "🌳 Outdoors"),
    ("books", "📚 Books & Talks"),
    ("gaming", "🎲 Trivia & Games"),
    ("family", "🧸 Kids & Family"),
]

# Short preset keys for Reddit post footers: /alerts/?preset=<key>
PRESETS = {
    "astoria": {"title": "Astoria", "areas": ["astoria"]},
    "prospect-heights": {"title": "Prospect Heights", "areas": ["prospect-heights"]},
    "crown-heights": {"title": "Crown Heights", "areas": ["crown-heights"]},
    "east-village": {"title": "East Village", "areas": ["east-village"]},
    "williamsburg": {"title": "Williamsburg", "areas": ["williamsburg"]},
    "bushwick": {"title": "Bushwick", "areas": ["bushwick"]},
    "greenpoint": {"title": "Greenpoint", "areas": ["greenpoint"]},
    "park-slope": {"title": "Park Slope", "areas": ["park-slope"]},
    "les": {"title": "Lower East Side", "areas": ["lower-east-side"]},
    "brooklyn": {"title": "Brooklyn", "areas": ["brooklyn"]},
    "queens": {"title": "Queens", "areas": ["queens"]},
    "manhattan": {"title": "Manhattan", "areas": ["manhattan"]},
    "bronx": {"title": "The Bronx", "areas": ["bronx"]},
    "staten-island": {"title": "Staten Island", "areas": ["staten-island"]},
    "comedy": {"title": "NYC Comedy", "cats": ["comedy"]},
    "live-music": {"title": "NYC Live Music", "cats": ["music"]},
    "dj-nightlife": {"title": "NYC DJ & Nightlife", "cats": ["clubbing"]},
    "theater": {"title": "NYC Theater", "cats": ["theater"]},
    "arts": {"title": "NYC Art & Galleries", "cats": ["art"]},
    "film": {"title": "NYC Film", "cats": ["film"]},
    "markets": {"title": "NYC Markets & Pop-Ups", "cats": ["markets"]},
    "outdoors": {"title": "NYC Outdoors", "cats": ["outdoors"]},
    "free": {"title": "Free NYC Events", "free_only": True},
}

PAGE_CSS = """
  .al-page { max-width:680px; margin:0 auto; }
  .al-head { text-align:center; margin-bottom:20px; }
  .al-badge { display:inline-block; font-size:12px; font-weight:700; letter-spacing:.06em; text-transform:uppercase;
              color:var(--accent); background:rgba(93,155,255,.14); padding:4px 12px; border-radius:999px; margin-bottom:10px; }
  .al-head h1 { font-size:clamp(26px, 5vw, 36px); line-height:1.15; margin:0 0 8px; }
  .al-lede { color:var(--muted); font-size:15px; margin:0 auto; max-width:520px; }
  .al-card { background:var(--card); border:1px solid var(--border); border-radius:18px; padding:22px; }
  .al-summary { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin:0 0 14px; font-size:13px; color:var(--muted); }
  .al-summary .al-pill { background:rgba(93,155,255,.16); color:var(--fg); border:1px solid rgba(93,155,255,.35);
                         padding:3px 10px; border-radius:999px; font-weight:600; font-size:12px; }
  .al-email-row { display:flex; gap:8px; flex-wrap:wrap; }
  .al-email-row input[type=email] { flex:1 1 240px; min-height:46px; padding:0 14px; border-radius:10px;
                                    border:1px solid var(--border); background:var(--bg); color:var(--fg); font:inherit; font-size:15px; }
  .al-email-row button { min-height:46px; padding:0 22px; border:0; border-radius:10px; background:var(--accent);
                         color:#0c0e14; font:inherit; font-weight:700; font-size:15px; cursor:pointer; white-space:nowrap; }
  [data-theme="light"] .al-email-row button { color:#fff; }
  .al-email-row button:disabled { opacity:.6; cursor:default; }
  .al-status { margin-top:12px; padding:11px 14px; border-radius:10px; font-size:14px; line-height:1.45; }
  .al-status[hidden] { display:none; }
  .al-status.ok { background:rgba(74,222,128,.14); border:1px solid rgba(74,222,128,.35); color:var(--fg); }
  .al-status.err { background:rgba(248,113,113,.14); border:1px solid rgba(248,113,113,.35); color:var(--fg); }
  .al-status a { color:var(--accent); font-weight:600; }
  .al-details { margin-top:18px; border-top:1px solid var(--border); padding-top:14px; }
  .al-details > summary { cursor:pointer; font-weight:700; font-size:14px; color:var(--fg); list-style:none; display:flex; align-items:center; justify-content:space-between; }
  .al-details > summary::-webkit-details-marker { display:none; }
  .al-details > summary::after { content:"▾"; color:var(--muted); }
  .al-details[open] > summary::after { content:"▴"; }
  .al-sec { margin-top:16px; }
  .al-sec h3 { margin:0 0 8px; font-size:13px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); }
  .al-chips { display:flex; flex-wrap:wrap; gap:6px; }
  .al-chip { display:inline-flex; align-items:center; gap:5px; padding:6px 11px; border-radius:999px;
             border:1px solid var(--border); background:var(--bg); color:var(--fg); font:inherit; font-size:13px;
             font-weight:500; cursor:pointer; user-select:none; }
  .al-chip[aria-pressed="true"] { background:var(--accent); border-color:var(--accent); color:#0c0e14; font-weight:700; }
  [data-theme="light"] .al-chip[aria-pressed="true"] { color:#fff; }
  .al-custom-area { margin-top:8px; width:100%; padding:8px 12px; border-radius:8px; border:1px solid var(--border);
                    background:var(--bg); color:var(--fg); font:inherit; font-size:13px; }
  .al-row { display:flex; flex-wrap:wrap; gap:10px 18px; align-items:center; margin-top:8px; }
  .al-radio { display:inline-flex; align-items:center; gap:6px; font-size:14px; cursor:pointer; }
  .al-fine { text-align:center; color:var(--muted); font-size:12px; margin-top:16px; }
  .al-fine a { color:var(--accent); }
"""


def alerts_page_main(worker_url=None):
    """The <main> contents of /alerts/."""
    endpoint = (worker_url if worker_url is not None else DEFAULT_WORKER_URL).rstrip("/")
    borough_btns = "".join(
        f'<button type="button" class="al-chip" data-area="{escape(slug)}" aria-pressed="false">{escape(name)}</button>'
        for slug, name in BOROUGHS
    )
    hood_btns = "".join(
        f'<button type="button" class="al-chip" data-area="{escape(slug)}" aria-pressed="false">{escape(name)}</button>'
        for slug, name, _boro in POPULAR_AREAS
    )
    cat_btns = "".join(
        f'<button type="button" class="al-chip" data-cat="{escape(slug)}" aria-pressed="false">{escape(label)}</button>'
        for slug, label in CATEGORIES
    )
    config_json = json.dumps({
        "workerUrl": endpoint,
        "presets": PRESETS,
        "areaNames": dict(BOROUGHS + [(s, n) for s, n, _ in POPULAR_AREAS]),
        "catNames": {s: lbl.split(" ", 1)[-1] for s, lbl in CATEGORIES},
    })
    return f"""<div class="al-page">
  <div class="al-head">
    <span class="al-badge">Personalized NYC Alerts</span>
    <h1 id="al-title">Build your own NYC events email</h1>
    <p class="al-lede" id="al-lede">Pick your neighborhoods or favorite event types and get one crisp weekly email — no noise from the rest of the city.</p>
  </div>
  <form class="al-card" id="al-form" novalidate>
    <div class="al-summary" id="al-summary" aria-live="polite"></div>
    <div class="al-email-row">
      <input type="email" id="al-email" name="email" placeholder="you@example.com" autocomplete="email" required aria-label="Email address">
      <button type="submit" id="al-submit">Subscribe free</button>
    </div>
    <div class="al-status" id="al-status" role="status" hidden></div>

    <details class="al-details" id="al-details" open>
      <summary>Customize neighborhoods, categories &amp; cadence</summary>

      <div class="al-sec">
        <h3>Boroughs</h3>
        <div class="al-chips">{borough_btns}</div>
      </div>

      <div class="al-sec">
        <h3>Popular neighborhoods</h3>
        <div class="al-chips">{hood_btns}</div>
        <input type="text" id="al-extra-areas" class="al-custom-area" placeholder="Any other NYC neighborhood slugs (comma-separated, e.g. gowanus, inwood, jackson-heights)">
      </div>

      <div class="al-sec">
        <h3>Categories <span style="font-weight:400;text-transform:none;">(optional — leave blank for all)</span></h3>
        <div class="al-chips">{cat_btns}</div>
        <div class="al-row">
          <label class="al-radio"><input type="checkbox" id="al-free"> Free events only</label>
        </div>
      </div>

      <div class="al-sec">
        <h3>When should we email you?</h3>
        <div class="al-row">
          <label class="al-radio"><input type="radio" name="cadence" value="weekend" checked> Weekend picks (Thu morning)</label>
          <label class="al-radio"><input type="radio" name="cadence" value="weekday"> Weekday picks (Mon morning)</label>
          <label class="al-radio"><input type="radio" name="cadence" value="weekly"> Next 7 days (Thu morning)</label>
        </div>
      </div>
    </details>
  </form>
  <p class="al-fine">One email per cadence. Edit neighborhoods or unsubscribe in one click. Prefer the hand-curated citywide roundup? <a href="../newsletter/">Join the main weekly email</a>.</p>
</div>
<script>
(function () {{
  const CFG = {config_json};
  const form = document.getElementById('al-form');
  const titleEl = document.getElementById('al-title');
  const ledeEl = document.getElementById('al-lede');
  const summaryEl = document.getElementById('al-summary');
  const statusEl = document.getElementById('al-status');
  const detailsEl = document.getElementById('al-details');
  const extraEl = document.getElementById('al-extra-areas');
  const freeEl = document.getElementById('al-free');
  const submitBtn = document.getElementById('al-submit');

  const normSlug = s => String(s || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const titleCase = s => s.replace(/-/g, ' ').replace(/\\b\\w/g, c => c.toUpperCase());

  const state = {{ areas: new Set(), cats: new Set(), extraAreas: [] }};

  function setPressed(sel, attr, set) {{
    form.querySelectorAll(sel).forEach(b => b.setAttribute('aria-pressed', set.has(b.getAttribute(attr)) ? 'true' : 'false'));
  }}

  function allAreas() {{
    const extra = extraEl.value.split(/[,+]/).map(normSlug).filter(Boolean);
    return Array.from(new Set([...state.areas, ...extra]));
  }}

  function renderSummary() {{
    const areas = allAreas();
    const cats = Array.from(state.cats);
    const cad = (form.querySelector('input[name="cadence"]:checked') || {{ value: 'weekend' }}).value;
    const pills = [];
    areas.forEach(a => pills.push(CFG.areaNames[a] || titleCase(a)));
    cats.forEach(c => pills.push(CFG.catNames[c] || titleCase(c)));
    if (freeEl.checked) pills.push('Free only');
    pills.push(cad === 'weekday' ? 'Mon–Thu' : cad === 'weekly' ? 'Next 7 days' : 'Weekend');
    summaryEl.innerHTML = '<span>Sending:</span> ' + pills.map(p => `<span class="al-pill">${{p.replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c])}}</span>`).join('');
  }}

  // Apply URL preset or query params (?preset=astoria, ?area=williamsburg+greenpoint&cat=comedy&free=1&cadence=weekday)
  const q = new URLSearchParams(location.search);
  let scopedTitle = '';
  const presetKey = normSlug(q.get('preset'));
  if (presetKey && CFG.presets[presetKey]) {{
    const p = CFG.presets[presetKey];
    scopedTitle = p.title || '';
    (p.areas || []).forEach(a => state.areas.add(a));
    (p.cats || []).forEach(c => state.cats.add(c));
    if (p.free_only) freeEl.checked = true;
  }}
  const qAreas = (q.get('area') || q.get('areas') || '').split(/[,+ ]+/).map(normSlug).filter(Boolean);
  const qCats = (q.get('cat') || q.get('cats') || '').split(/[,+ ]+/).map(normSlug).filter(Boolean);
  const knownAreas = new Set(Array.from(form.querySelectorAll('[data-area]')).map(b => b.getAttribute('data-area')));
  const extraInit = [];
  qAreas.forEach(a => {{ if (knownAreas.has(a)) state.areas.add(a); else extraInit.push(a); }});
  if (extraInit.length) extraEl.value = extraInit.join(', ');
  qCats.forEach(c => state.cats.add(c));
  if (q.get('free') === '1' || q.get('free') === 'true') freeEl.checked = true;
  const qCad = normSlug(q.get('cadence'));
  if (['weekend', 'weekday', 'weekly'].includes(qCad)) {{
    const r = form.querySelector(`input[name="cadence"][value="${{qCad}}"]`);
    if (r) r.checked = true;
  }}

  const preScoped = Boolean(scopedTitle || qAreas.length || qCats.length || freeEl.checked);
  if (preScoped) {{
    if (!scopedTitle) {{
      const aNames = allAreas().map(a => CFG.areaNames[a] || titleCase(a));
      const cNames = Array.from(state.cats).map(c => CFG.catNames[c] || titleCase(c));
      if (aNames.length) scopedTitle = aNames.join(' & ') + (cNames.length === 1 ? ' ' + cNames[0] : '');
      else if (freeEl.checked && !cNames.length) scopedTitle = 'Free NYC Events';
      else if (cNames.length) scopedTitle = 'NYC ' + cNames.join(' & ');
    }}
    if (scopedTitle) {{
      titleEl.textContent = `Get the weekly ${{scopedTitle}} email`;
      ledeEl.textContent = `Top upcoming picks for ${{scopedTitle}}, delivered automatically. One click to customize or unsubscribe.`;
    }}
    detailsEl.open = false; // keep 1-field signup front and center for post links
  }}

  setPressed('[data-area]', 'data-area', state.areas);
  setPressed('[data-cat]', 'data-cat', state.cats);
  renderSummary();

  form.addEventListener('click', e => {{
    const btn = e.target.closest('.al-chip');
    if (!btn) return;
    const area = btn.getAttribute('data-area');
    const cat = btn.getAttribute('data-cat');
    if (area) {{
      if (state.areas.has(area)) state.areas.delete(area); else state.areas.add(area);
      setPressed('[data-area]', 'data-area', state.areas);
    }} else if (cat) {{
      if (state.cats.has(cat)) state.cats.delete(cat); else state.cats.add(cat);
      setPressed('[data-cat]', 'data-cat', state.cats);
    }}
    renderSummary();
  }});
  extraEl.addEventListener('input', renderSummary);
  freeEl.addEventListener('change', renderSummary);
  form.querySelectorAll('input[name="cadence"]').forEach(r => r.addEventListener('change', renderSummary));

  function showStatus(msg, ok) {{
    statusEl.className = 'al-status ' + (ok ? 'ok' : 'err');
    statusEl.innerHTML = msg;
    statusEl.hidden = false;
  }}

  form.addEventListener('submit', async e => {{
    e.preventDefault();
    const email = document.getElementById('al-email').value.trim();
    const neighborhoods = allAreas();
    const categories = Array.from(state.cats);
    const cadence = (form.querySelector('input[name="cadence"]:checked') || {{ value: 'weekend' }}).value;
    const free_only = freeEl.checked;

    if (!/^[^\\s@]+@[^\\s@]+\\.[^\\s@]{2,}$/.test(email)) {{
      showStatus('Please enter a valid email address.', false);
      return;
    }}
    if (!neighborhoods.length && !categories.length && !free_only) {{
      detailsEl.open = true;
      showStatus('Pick at least one neighborhood, borough, category, or Free only.', false);
      return;
    }}
    if (!CFG.workerUrl) {{
      showStatus('Alerts signups are being wired up right now — check back shortly or <a href="../newsletter/">join the main weekly email</a>.', false);
      return;
    }}
    submitBtn.disabled = true;
    submitBtn.textContent = 'Saving...';
    try {{
      const r = await fetch(CFG.workerUrl + '/subscribe', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ email, neighborhoods, categories, cadence, free_only }}),
      }});
      const data = await r.json().catch(() => ({{}}));
      if (!r.ok) {{
        showStatus(data.error || 'Could not save your alert preferences. Please try again.', false);
      }} else {{
        const msg = String(data.message || 'Check your email to finish.').replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c]);
        showStatus(msg, true);
      }}
    }} catch (_) {{
      showStatus('Network error — please try again in a moment.', false);
    }} finally {{
      submitBtn.disabled = false;
      submitBtn.textContent = 'Subscribe free';
    }}
  }});
}})();
</script>"""
