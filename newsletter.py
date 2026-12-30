"""NYC Fun Events Weekly email: the /newsletter/ sign-up page and the footer box that links to it.

The sign-up page embeds the HubSpot form. The footer box on every other page opens the same form in place when
its button is pressed, so HubSpot's script never loads for someone who didn't ask for the form.
If the script can't load (blocked or offline), the page shows a link to HubSpot's
hosted copy of the same form.
"""


HUBSPOT_PORTAL_ID = "21877722"
HUBSPOT_FORM_ID = "65446c3d-95c0-4913-9394-b90c4af4a6af"        # dark-styled (the default)
# Keep the two forms identical apart from styling (fields, Weekday/Weekend subscription checkboxes, automation):
# edit the dark one, then re-clone it and restyle it light.
HUBSPOT_FORM_ID_LIGHT = "b5b02fc1-ae9c-4942-a0fd-daf2d7ec7c4b"  # light-styled clone (same fields, subscriptions, automation)
HUBSPOT_REGION = "na1"
HOSTED_FORM_URL = "https://d0wyi.share.hsforms.com/2ZURsPZXASROTlLkMSvSmrw"
EMBED_SCRIPT_URL = f"https://js.hsforms.net/forms/embed/{HUBSPOT_PORTAL_ID}.js"

PAGE_SLUG = "newsletter"
PAGE_TITLE = "Get the NYC Fun Events Weekly email"
PAGE_DESCRIPTION = ("A free weekly email with the best things to do in New York City: concerts, comedy, "
                    "markets, free events and more. Pick weekdays, weekends or both, and unsubscribe anytime.")

# --- Footer box (every page) ---

_BOX_CSS = """
.nl-signup { box-sizing:border-box; width:min(600px, calc(100% - 32px)); margin:0 auto 22px; padding:18px 20px; border-radius:12px; text-align:center;
             background:var(--card, #151822); border:1px solid var(--border, rgba(255,255,255,.08)); }
.nl-signup h2 { font-size:18px; margin:0 0 4px; color:var(--fg, #eef1f8); }
.nl-signup p { margin:0 0 12px; font-size:15px; color:var(--muted, #8e96a8); }
.nl-signup-btn { display:inline-block; padding:11px 20px; border-radius:10px; background:var(--accent, #5d9bff);
                 color:#0c0e14 !important; font-weight:700; font-size:15px; text-decoration:none !important; }
.nl-signup-btn[hidden] { display:none; }
.nl-inline { text-align:left; min-height:180px; }
.nl-inline[hidden] { display:none; }
.nl-signup-btn:hover { text-decoration:underline !important; text-underline-offset:3px; }
"""


_BOX_JS = """(function () {
  var box = document.currentScript.previousElementSibling, btn = box.querySelector('.nl-signup-btn'), slot = box.querySelector('.nl-inline');
  btn.addEventListener('click', function (ev) {
    if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    ev.preventDefault();
    var light = document.documentElement.getAttribute('data-theme') === 'light', page = btn.href;
    slot.hidden = false; btn.hidden = true;
    slot.innerHTML = '<div class="hs-form-frame" data-region="%s" data-portal-id="%s" data-form-id="' + (light ? '%s' : '%s') + '"></div>';
    var back = function () { if (!slot.querySelector('iframe')) location.href = page; };   // blocked: the page has a plain link
    var s = document.createElement('script');
    s.src = '%s'; s.onerror = back; document.head.appendChild(s);
    setTimeout(back, 8000);
  });
})();""" % (HUBSPOT_REGION, HUBSPOT_PORTAL_ID, HUBSPOT_FORM_ID_LIGHT, HUBSPOT_FORM_ID, EMBED_SCRIPT_URL)


def newsletter_signup_html(prefix=""):
    """Footer box linking to the sign-up page. `prefix` is the path back to the site root ("" or "../")."""
    return f"""<style>{_BOX_CSS}</style>
<section class="nl-signup" aria-labelledby="nl-signup-title">
  <h2 id="nl-signup-title">Never miss a good weekend again</h2>
  <p>The best of NYC in your inbox every week: shows, markets, free stuff and hidden gems.</p>
  <a class="nl-signup-btn" href="{prefix}{PAGE_SLUG}/">Get the weekly email</a>
  <div class="nl-inline" hidden></div>
</section>
<script>{_BOX_JS}</script>"""


# --- Sign-up page (/newsletter/) ---

PAGE_CSS = """
  /* One job, so one centered column: what arrives, then the box. The small print waits under it. */
  .nl-page { max-width:640px; margin:0 auto; padding-top:10px; text-align:center; }
  .nl-stamp { font-size:56px; line-height:1; margin:0 0 8px; }
  main .nl-page h1 { font-size:clamp(40px,6vw,60px); line-height:1; margin:0 0 12px; text-wrap:balance; }
  .nl-lede { font-size:18px; line-height:1.45; margin:0 auto 18px; text-wrap:balance; }
  .nl-card { background:var(--card); color:var(--fg); border:1px solid var(--border); border-radius:12px; padding:0 0 6px; margin:0 0 20px; overflow:hidden; }
  .nl-in { font-size:16px; margin:0 0 10px; }
  .nl-fallback { font-size:15px; padding:6px 0 14px; margin:0; }
  .nl-fallback a { color:var(--accent); font-weight:700; }
  .nl-fine { color:var(--muted); font-size:14px; margin:0 0 10px; }
  .nl-fine a { color:var(--accent); font-weight:600; }
  @media (max-width:640px) { .nl-page { padding-top:0; } .nl-lede { font-size:17px; } }
"""


def newsletter_page_main():
    """The <main> contents of /newsletter/."""
    return f"""<div class="nl-page">
  <div class="nl-stamp" aria-hidden="true">🗽</div>
  <h1>Your week in NYC, sorted</h1>
  <p class="nl-lede">The best things to do in New York City every week, picked from 20,000+ events so you
  don't have to dig. Choose weekdays, weekends or both.</p>
  <section class="nl-card" aria-label="Sign up for the weekly email">
    <div class="hs-form-frame" data-region="{HUBSPOT_REGION}" data-form-id="{HUBSPOT_FORM_ID}"
         data-portal-id="{HUBSPOT_PORTAL_ID}"></div>
    <script>
      // HubSpot styles each form in HubSpot itself, so light mode embeds the light-styled copy.
      if (document.documentElement.getAttribute('data-theme') === 'light')
        document.querySelector('.hs-form-frame').setAttribute('data-form-id', '{HUBSPOT_FORM_ID_LIGHT}');
      // The form is drawn once; after a light/dark switch, reload to draw the matching one.
      document.addEventListener('hub-theme-change', function () {{ location.reload(); }});
    </script>
    <p class="nl-fallback" id="nl-fallback" hidden>The form didn't load.
      <a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here instead</a></p>
    <noscript><p class="nl-fallback"><a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here</a></p></noscript>
  </section>
  <p class="nl-in">Concerts and DJ nights, comedy, markets and pop-ups, and plenty that's free.</p>
  <p class="nl-fine">Want alerts for just your neighborhood or favorite category? <a href="../alerts/">Build a custom neighborhood alert</a></p>
  <p class="nl-fine">We only use your email to send NYC Fun Events Weekly. No spam, no selling your info.</p>
</div>
<script src="{EMBED_SCRIPT_URL}" defer onerror="document.getElementById('nl-fallback').hidden=false"></script>
<script>
  // If the HubSpot form hasn't rendered after 8s (e.g. a blocker ate it), show the fallback link.
  setTimeout(function () {{
    var f = document.querySelector('.hs-form-frame');
    if (f && !f.querySelector('iframe')) document.getElementById('nl-fallback').hidden = false;
  }}, 8000);
</script>"""
