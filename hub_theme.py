"""Light and dark mode for the guide pages (hubs) and /newsletter/.

The main calendar stores the visitor's theme in localStorage['nyc_events_theme'] ('light', 'classic'
or a fun/holiday theme) and otherwise follows the device. Guide pages read the same value and pick
light or dark: 'light' is light, any other stored theme is dark, nothing stored means the device's
setting. The ☀️/🌙 button in the header flips it and saves it, so the main calendar follows too.

The theme lands on <html data-theme="light|dark"> before the page paints. Each page style
(plain, kids, camps, markets, EDM, film, newsletter) carries overrides for the mode it wasn't
designed in, all scoped to [data-theme=...].
"""

THEME_HEAD_JS = """<script>
(function () {
  var t = null;
  try { t = localStorage.getItem('nyc_events_theme'); } catch (e) {}
  var light = t ? t === 'light' : !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.setAttribute('data-theme', light ? 'light' : 'dark');
})();
</script>"""

THEME_TOGGLE_HTML = ('<button type="button" class="hub-theme-toggle" id="hub-theme-toggle" '
                     'aria-label="Switch between light and dark mode" title="Light / dark mode">'
                     '<span class="sun">☀️</span><span class="moon">🌙</span></button>')

THEME_TOGGLE_JS = """<script>
(function () {
  var b = document.getElementById('hub-theme-toggle');
  if (!b) return;
  b.addEventListener('click', function () {
    var next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', next);
    try {
      var d = new Date(), pad = function (n) { return (n < 10 ? '0' : '') + n; };
      localStorage.setItem('nyc_events_theme', next === 'light' ? 'light' : 'classic');
      localStorage.setItem('nyc_events_theme_manual', d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()));
    } catch (e) {}
    document.dispatchEvent(new CustomEvent('hub-theme-change', { detail: next }));
  });
})();
</script>"""

# Shared shell (header, cards, chips, footer) in light mode. The dark palette is the default in _HUB_CSS.
BASE_CSS = """
  [data-theme="dark"] { color-scheme: dark; }
  [data-theme="light"] { color-scheme: light; --bg:#f5f6fa; --card:#ffffff; --card-hover:#f0f2f8; --fg:#161a24;
    --muted:#5b6475; --accent:#2563eb; --border:rgba(15,23,42,0.12); --green:#15803d; --gold:#b45309; }
  [data-theme="light"] .price { background:rgba(15,23,42,.06); }
  [data-theme="light"] .free { background:rgba(22,163,74,.10); }
  [data-theme="light"] .cta, [data-theme="light"] .hub-city-chip.active { color:#ffffff; }
  [data-theme="light"] .card { box-shadow:0 1px 2px rgba(15,23,42,.05); }
  .hub-theme-toggle { margin-left:4px; width:34px; height:34px; border-radius:999px; border:1px solid var(--border);
    background:var(--card); cursor:pointer; font-size:16px; line-height:1; display:inline-flex; align-items:center;
    justify-content:center; padding:0; }
  .hub-theme-toggle:hover { border-color:var(--accent); }
  .hub-theme-toggle .sun { display:none; }
  [data-theme="dark"] .hub-theme-toggle .sun { display:inline; }
  [data-theme="dark"] .hub-theme-toggle .moon { display:none; }
"""
