"""Weekly email sign-up box (HubSpot form) shown in page footers.

The box is a plain link to HubSpot's hosted sign-up page, so it works with no
JavaScript. With JS, clicking it loads the HubSpot form inline instead. The
HubSpot script is only fetched on that click, so visitors who never click the
box never load any third-party code.
"""

HUBSPOT_PORTAL_ID = "21877722"
HUBSPOT_FORM_ID = "65446c3d-95c0-4913-9394-b90c4af4a6af"
HUBSPOT_REGION = "na1"
SIGNUP_URL = "https://d0wyi.share.hsforms.com/2ZURsPZXASROTlLkMSvSmrw"
EMBED_SCRIPT_URL = f"https://js.hsforms.net/forms/embed/{HUBSPOT_PORTAL_ID}.js"

_CSS = """
.nl-signup { max-width:560px; margin:0 auto 18px; padding:16px 18px; border:1px solid var(--border, #333);
             border-radius:14px; background:var(--card, transparent); text-align:center; }
.nl-signup h2 { font-size:17px; margin:0 0 4px; color:var(--fg, inherit); }
.nl-signup p { margin:0 0 12px; font-size:13px; color:var(--muted, #999); }
.nl-signup-btn { display:inline-block; padding:9px 18px; border-radius:999px; background:var(--accent, #f5a623);
                 color:#111 !important; font-weight:600; font-size:14px; text-decoration:none !important; }
.nl-signup-btn:hover { filter:brightness(1.08); }
.nl-signup-form { text-align:left; margin-top:10px; background:#fff; border-radius:10px; padding:8px; }
"""

_JS = """
(function () {
  var btn = document.getElementById('nl-signup-btn');
  if (!btn) return;
  btn.addEventListener('click', function (ev) {
    var box = document.getElementById('nl-signup-form');
    if (!box) return;
    ev.preventDefault();
    if (box.getAttribute('data-loaded')) return;
    box.setAttribute('data-loaded', '1');
    box.hidden = false;
    btn.hidden = true;
    var frame = document.createElement('div');
    frame.className = 'hs-form-frame';
    frame.setAttribute('data-region', box.getAttribute('data-region'));
    frame.setAttribute('data-form-id', box.getAttribute('data-form-id'));
    frame.setAttribute('data-portal-id', box.getAttribute('data-portal-id'));
    box.appendChild(frame);
    var s = document.createElement('script');
    s.src = box.getAttribute('data-src');
    s.defer = true;
    s.onerror = function () { window.location.href = btn.href; };
    document.body.appendChild(s);
  });
})();
"""


def newsletter_signup_html():
    """Footer sign-up box: CSS, markup, and click-to-load script in one string."""
    return f"""<style>{_CSS}</style>
<section class="nl-signup" aria-labelledby="nl-signup-title">
  <h2 id="nl-signup-title">📬 Get NYC's best events in your inbox every week</h2>
  <p>Concerts, comedy, markets and free things to do, once a week. Unsubscribe anytime.</p>
  <a class="nl-signup-btn" id="nl-signup-btn" href="{SIGNUP_URL}" target="_blank" rel="noopener">Get the weekly email</a>
  <div class="nl-signup-form" id="nl-signup-form" hidden data-region="{HUBSPOT_REGION}"
       data-form-id="{HUBSPOT_FORM_ID}" data-portal-id="{HUBSPOT_PORTAL_ID}" data-src="{EMBED_SCRIPT_URL}"></div>
</section>
<script>{_JS}</script>"""
