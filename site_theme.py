"""Light/dark mode for the sub pages (guides and /newsletter/).

The main calendar has its own theme picker (classic, light, indie, anime, holidays). The sub
pages get a simpler ☀️/🌙 button at the top right of the header. Both read and write the same
localStorage key, so a pick on one page carries over to the others:

- 'light' means light; any other saved theme (classic, indie, anime, a holiday) means dark.
- Nothing saved: follow the device's light/dark setting, live (e.g. when it flips at sunset).

THEME_HEAD_JS goes early in <head> so the page paints in the right mode with no flash. THEME_CSS goes
after the page's own CSS, so its [data-theme="light"] variables win over the :root defaults.
"""

THEME_KEY = "nyc_events_theme"
THEME_MANUAL_KEY = "nyc_events_theme_manual"

THEME_HEAD_JS = """<script>
(function () {
  function deviceMode() {
    try { return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'; }
    catch (e) { return 'dark'; }
  }
  function savedMode() {
    try { var t = localStorage.getItem('%(key)s'); return t ? (t === 'light' ? 'light' : 'dark') : null; }
    catch (e) { return null; }
  }
  var preview = new URLSearchParams(location.search).get('theme');
  var mode = preview === 'light' ? 'light' : preview === 'dark' ? 'dark' : (savedMode() || deviceMode());
  document.documentElement.setAttribute('data-theme', mode);
  window.__siteTheme = { deviceMode: deviceMode, savedMode: savedMode };
})();
</script>""" % {"key": THEME_KEY}

THEME_TOGGLE_HTML = (
    '<button type="button" class="site-theme-toggle" id="site-theme-toggle" '
    'aria-label="Switch to light mode" title="Switch to light mode">'
    '<span class="stt-icon stt-sun" aria-hidden="true">☀️</span>'
    '<span class="stt-icon stt-moon" aria-hidden="true">🌙</span></button>'
)

THEME_TOGGLE_JS = """<script>
(function () {
  var btn = document.getElementById('site-theme-toggle');
  if (!btn) return;
  var root = document.documentElement;
  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function apply(mode) {
    root.setAttribute('data-theme', mode);
    var next = mode === 'light' ? 'dark' : 'light';
    btn.setAttribute('aria-label', 'Switch to ' + next + ' mode');
    btn.title = 'Switch to ' + next + ' mode';
  }
  apply(root.getAttribute('data-theme') === 'light' ? 'light' : 'dark');
  btn.addEventListener('click', function () {
    var mode = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    apply(mode);
    try {
      // Same keys as the main calendar's picker; 'classic' is its dark theme.
      localStorage.setItem('%(key)s', mode === 'light' ? 'light' : 'classic');
      localStorage.setItem('%(manual)s', today());
    } catch (e) {}
  });
  // Until the visitor picks, follow the device when it switches.
  try {
    var q = window.matchMedia('(prefers-color-scheme: light)');
    var follow = function () { if (!window.__siteTheme.savedMode()) apply(window.__siteTheme.deviceMode()); };
    if (q.addEventListener) q.addEventListener('change', follow); else if (q.addListener) q.addListener(follow);
  } catch (e) {}
})();
</script>""" % {"key": THEME_KEY, "manual": THEME_MANUAL_KEY}

# The button, plus light-mode colors for the shared sub-page shell (seo._HUB_CSS).
THEME_CSS = """
  header { position:relative; padding-right:64px !important; }
  .site-theme-toggle { position:absolute; top:10px; right:14px; z-index:20; width:38px; height:38px;
                       display:inline-flex; align-items:center; justify-content:center; padding:0; cursor:pointer;
                       border-radius:999px; border:1px solid var(--border, rgba(255,255,255,.12));
                       background:var(--card, #151822); font-size:18px; line-height:1;
                       box-shadow:0 2px 8px rgba(0,0,0,.18); transition:transform .15s ease, border-color .15s ease; }
  .site-theme-toggle:hover { transform:rotate(-12deg) scale(1.06); border-color:var(--accent, #5d9bff); }
  .site-theme-toggle:focus-visible { outline:2px solid var(--accent, #5d9bff); outline-offset:2px; }
  /* Show the mode you'd switch to */
  .site-theme-toggle .stt-moon { display:none; }
  [data-theme="light"] .site-theme-toggle .stt-sun { display:none; }
  [data-theme="light"] .site-theme-toggle .stt-moon { display:inline; }

  [data-theme="dark"] { color-scheme:dark; }
  [data-theme="light"] {
    color-scheme:light;
    --bg:#f5f6fa; --card:#ffffff; --card-hover:#f0f2f8; --fg:#161a24; --muted:#5b6475; --accent:#2563eb;
    --border:rgba(15,23,42,0.11); --green:#15803d; --gold:#b45309;
  }
  [data-theme="light"] header { box-shadow:0 1px 0 rgba(15,23,42,.04); }
  [data-theme="light"] .price { background:rgba(15,23,42,.06); }
  [data-theme="light"] .free { background:rgba(22,163,74,.10); }
  [data-theme="light"] .cta,
  [data-theme="light"] .hub-city-chip.active { color:#fff; }
  [data-theme="light"] .card:hover { box-shadow:0 2px 10px rgba(15,23,42,.06); }
  [data-theme="light"] .nl-signup-btn { color:#fff !important; }
  [data-theme="light"] .nl-signup { background:linear-gradient(135deg, rgba(37,99,235,.08), rgba(245,158,11,.08));
                                    border-color:rgba(37,99,235,.25); }
"""


