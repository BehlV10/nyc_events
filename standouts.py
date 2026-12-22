"""PROTOTYPE, not switched on: ways to open the homepage with something to do before the full list.

Every version sits in the page hidden; the address picks one, so they can be compared on the same listings:
  ?top=strip    a row of photo cards that scrolls sideways
  ?top=grid     the same photo cards in a fixed grid (four on a phone, with a button for the rest)
  ?top=chips    one-tap choices with no photos; a tap shows the best six and filters the list below
  ?once=1       in every category, things on once come before the weekly nights and long runs
The events in the strip and the grid are picks.tonight(), the same ones as /picks/ and the homepage picks (#508).

One-tap choices, and why two of the six suggested aren't here:
- Date night: a show, concert, comedy or a film starting 6 to 9:30 PM; no open mics, trivia, classes or kids' events.
- Under $20: free, or from under $20. A listing without a price is left out.
- Late night: starts at 10 PM or later.
- Closing soon: markets, exhibitions and shows whose own listing gives a last day in the next two weeks.
- Rainy day left out: in winter nearly every listing is indoors, so it returned the whole list.
- Just announced left out: a listing doesn't say when it was announced, and no build keeps the date it first saw one.
"""
import re
from datetime import date, timedelta
from html import escape

LIMIT = 8
CLOSING_DAYS = 14
_NOT_A_DATE = re.compile(
    r"(?i)\b(?:open mic|open decks?|jam|workshops?|class(?:es)?|lessons?|skills|decorating|trivia|bingo|karaoke|kids?|family|support group|meet-?ups?|"
    r"networking|auditions?|rehearsal|practice|singles|speed dating|dating game|book club|story ?time|homework|matinee|new joke|improv jam|"
    r"seminar|lecture|screening room|game night|board games?|sketch and character)\b")
_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_WEEKLY_WORDS = re.compile(rf"(?i)\b(?:{_DAY}s|every {_DAY}|weekly)\b")
_WEEKLY_TEXT = re.compile(rf"(?i)\b(?:every {_DAY}|every week|weekly|{_DAY}s (?:at|from))\b")
_DATE_GENRES = {"jazz_blues", "classical", "latin_global", "hiphop_rnb"}


def is_date_night(e):
    import template
    t = e.get("_time")
    if not t or e.get("_time_unknown") or not 18 * 60 <= t.hour * 60 + t.minute <= 21 * 60 + 30:
        return False
    if _NOT_A_DATE.search(e.get("name") or ""):
        return False
    cat = e.get("category")
    return cat in ("theater", "classical", "comedy", "film") or (cat == "music" and template.event_genre(e) in _DATE_GENRES)


def says_weekly(e):
    """Its own words say it comes round every week ("Nebula Tuesdays", "Every Tuesday 9:30pm"), even if a feed gives one date."""
    return bool(_WEEKLY_WORDS.search(e.get("name") or "") or _WEEKLY_TEXT.search((e.get("description") or "")[:400]))


def card_attrs(e, repeat):
    """Attributes for one listing: how strong a pick it is, whether it suits a date, and "w" / "r" for a weekly night or a long run."""
    repeat = repeat or ("w" if says_weekly(e) else "")
    out = f' data-rank="{e["_rank"]}"' if e.get("_rank") else ""
    out += ' data-dn="1"' if is_date_night(e) else ""
    return out + (f' data-rep="{repeat}"' if repeat else "")


def closing(ongoing, today):
    """Things already on whose listing gives a last day within CLOSING_DAYS, soonest first, as (last day, event)."""
    out, seen = [], set()
    for e in ongoing:
        try:
            last = date.fromisoformat(str(e.get("ends") or "")[:10])
        except ValueError:
            continue
        name = " ".join((e.get("name") or "").split())
        key = re.sub(r"[^a-z0-9]+", "", name.lower())
        if today <= last <= today + timedelta(days=CLOSING_DAYS) and e.get("category") != "family" and key not in seen:
            seen.add(key)
            out.append((last, e))
    return sorted(out, key=lambda x: (x[0], x[1].get("category") != "markets", x[1]["name"]))


def _place(e):
    from venue_pages import display_venue
    v = e.get("venue") or ""
    return "" if "The Skint" in v else display_venue(v)


def _photo_card(e, n, slug_of):
    import picks
    import template
    if slug_of:
        e["_page_slug"] = e.get("_page_slug") or slug_of(e)
    href, external = picks._href(e, "")
    color, icon = template.CATEGORY_STYLES.get(e.get("category") or "other", template.CATEGORY_STYLES["other"])
    label = picks._CAT_LABELS.get((e.get("category") or "").lower(), "")
    pic = e.get("image") if str(e.get("image") or "").startswith("http") else ""
    img = f'<img src="{escape(pic)}" alt="" loading="lazy" onerror="this.parentNode.classList.add(\'so-ph\');this.remove()">' if pic else ""
    price = picks._price(e)
    return (f'<li class="so-card" data-n="{n}" data-epoch="{int(e["_time"].timestamp())}"><a href="{escape(href)}"'
            f'{" target=_blank rel=noopener" if external else ""}><span class="so-media{"" if pic else " so-ph"}" style="--c:{color}">'
            f'<b class="so-icon" aria-hidden="true">{icon}</b>{img}'
            f'{f"<i class=so-price>{escape(price)}</i>" if price else ""}</span>'
            f'<span class="so-when">{escape(picks._when(e, False))}{f" · {escape(label)}" if label else ""}</span>'
            f'<span class="so-title">{escape(e["name"].strip())}</span><span class="so-venue">{escape(_place(e))}</span></a></li>')


def home_html(dated, ongoing, now, slug_of=None):
    import film_posters
    import picks
    best = [dict(e) for e in picks.tonight(dated, now, limit=LIMIT)]
    film_posters.fill([e for e in best if e.get("category") == "film"])
    cards = "".join(_photo_card(e, i, slug_of) for i, e in enumerate(best, 1))
    head = '<div class="so-head"><h2>Tonight\'s standouts</h2><a href="picks/">All picks →</a></div>'
    last = closing(ongoing, now.date())
    rows = "".join(
        f'<li><a href="{escape(e.get("url") or "")}" target="_blank" rel="noopener"><span class="so-r-when">{d.strftime("%a")}<br>{d.strftime("%b")} {d.day}</span>'
        f'<span><span class="so-r-title">{escape(e["name"].strip())}</span><span class="so-r-meta">{escape(" · ".join(x for x in (_place(e), (e.get("price") or "")[:24]) if x))}</span></span></a></li>'
        for d, e in last)
    chips = "".join(f'<button type="button" class="quick-btn so-chip" data-q="{k}" aria-pressed="false">{label}</button>' for k, label in
                    (("date", "Date night"), ("cheap", "Under $20"), ("late", "Late night"), ("closing", "Closing soon")))
    return f"""<style>{CSS}</style>
      <section class="so" data-top="strip" aria-label="Tonight's standouts" hidden>{head}<div class="so-row"><button type="button" class="so-arrow" data-d="-1" aria-label="Back">‹</button><ol class="so-strip">{cards}</ol><button type="button" class="so-arrow" data-d="1" aria-label="More">›</button></div></section>
      <section class="so" data-top="grid" aria-label="Tonight's standouts" hidden>{head}<ol class="so-grid">{cards}</ol><button type="button" class="so-rest">Show {max(0, len(best) - 4)} more</button></section>
      <section class="so" data-top="chips" aria-label="Quick choices" hidden><div class="so-chips" role="group" aria-label="What are you after?">{chips}</div>
        <div class="so-panel" id="so-panel" hidden><div class="so-head"><h2 id="so-panel-title"></h2><button type="button" class="so-x" id="so-x">Clear</button></div><ol class="so-rows" id="so-rows"></ol><button type="button" class="so-all" id="so-all"></button></div>
        <template id="so-closing" data-n="{len(last)}">{rows}</template></section>"""


CSS = """
  .so { min-width:0; } .so[hidden], .so-panel[hidden], .so-card[hidden] { display:none; }
  .so-head { display:flex; align-items:baseline; justify-content:space-between; gap:10px; margin:0 0 8px; }
  .so-head h2 { margin:0; font-size:18px; line-height:1.25; }
  .so-head a, .so-x { font:inherit; font-size:13px; color:var(--accent); background:none; border:0; padding:4px 0; text-decoration:none; white-space:nowrap; cursor:pointer; }
  .so ol { list-style:none; margin:0; padding:0; }
  .so-card a { display:flex; flex-direction:column; height:100%; color:var(--fg); text-decoration:none; background:var(--card); border:1px solid var(--border); border-radius:12px; overflow:hidden; }
  .so-card a:hover, .so-card a:focus-visible { border-color:var(--accent); }
  .so-media { position:relative; display:block; aspect-ratio:16/10; overflow:hidden; background:var(--border); }
  .so-media img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; object-position:50% 30%; }
  .so-icon { display:none; position:absolute; inset:0; place-items:center; font-size:34px; font-weight:400; }
  .so-ph { background:linear-gradient(135deg, color-mix(in srgb, var(--c) 78%, var(--card)), color-mix(in srgb, var(--c) 34%, var(--card))); }
  .so-ph .so-icon { display:grid; }
  .so-price { position:absolute; right:8px; bottom:8px; padding:2px 8px; border-radius:999px; background:rgba(10,12,18,.82); color:#fff; font-size:12px; font-style:normal; font-weight:700; }
  .so-when { padding:8px 10px 0; font-size:12px; font-weight:700; color:var(--accent); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .so-title { margin:2px 10px 0; font-size:14.5px; font-weight:600; line-height:1.3; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .so-venue { padding:2px 10px 9px; margin-top:auto; font-size:12px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .so-row { position:relative; }
  .so-strip { display:flex; gap:10px; overflow-x:auto; scroll-snap-type:x proximity; scrollbar-width:none; padding-bottom:2px; }
  .so-strip::-webkit-scrollbar { display:none; }
  .so-strip .so-card { flex:0 0 212px; scroll-snap-align:start; }
  .so-arrow { position:absolute; top:44px; z-index:2; width:40px; height:40px; border-radius:50%; border:1px solid var(--border); background:var(--card); color:var(--fg); font-size:22px; line-height:1; cursor:pointer; box-shadow:0 4px 14px rgba(0,0,0,.35); }
  .so-arrow[data-d="-1"] { left:-12px; } .so-arrow[data-d="1"] { right:-12px; } .so-arrow:disabled { display:none; }
  .so-grid { display:grid; gap:10px; grid-template-columns:repeat(4, minmax(0, 1fr)); }
  .so-rest { display:none; }
  .so-chips { display:flex; gap:8px; }
  .so-chips .so-chip { min-height:40px; padding:0 18px; font-size:14px; }
  .so-panel { margin-top:10px; padding:12px 14px; background:var(--card); border:1px solid var(--accent); border-radius:12px; }
  .so-rows { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:0 22px; }
  .so-rows a { display:grid; grid-template-columns:66px minmax(0, 1fr); gap:8px; padding:9px 0; color:var(--fg); text-decoration:none; border-top:1px solid var(--border); }
  .so-rows a:hover .so-r-title { color:var(--accent); }
  .so-r-when { font-size:13px; font-weight:700; color:var(--accent); line-height:1.4; }
  .so-r-title { font-size:14.5px; font-weight:600; line-height:1.35; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .so-r-meta { display:block; font-size:12.5px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .so-all { display:block; width:100%; min-height:44px; margin-top:6px; font:inherit; font-size:14px; font-weight:700; color:var(--accent); background:none; border:0; border-top:1px solid var(--border); cursor:pointer; }
  .so-every { list-style:none; margin:12px 0 4px; font-size:12px; font-weight:700; color:var(--muted); }
  body.searching .so, .pk-email[hidden] { display:none; }
  body.map-open main > .so { grid-column:1 / -1; }
  @media (max-width:860px) {
    .so { margin:0 2px; }
    .so-arrow { display:none; }
    .so-strip .so-card { flex-basis:168px; }
    .so-strip { margin-right:-8px; }
    .so-grid { grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; }
    .so-grid .so-media { aspect-ratio:16/9; }
    .so-grid:not(.open) .so-card:nth-child(n+5) { display:none; }
    .so-rest { display:block; width:100%; min-height:44px; margin-top:6px; font:inherit; font-size:14px; font-weight:600; color:var(--fg); background:var(--card); border:1px solid var(--border); border-radius:999px; }
    .so-chips { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; }
    .so-chips .so-chip { min-height:44px; padding:0 2px; font-size:12.5px; text-align:center; }
    .so-rows { grid-template-columns:minmax(0, 1fr); }
  }
"""


# Runs inside the page's own script, before its first apply(). soOk(li, m) is the one line apply() asks.
JS = r"""
    // ---- standouts.py (prototype) ----
    let soPick = '';
    const soArgs = new URLSearchParams(location.search);
    const soTests = {
      date: (li, m) => li.dataset.dn === '1',
      cheap: (li, m) => m.price !== null && m.price < 20,
      late: (li, m) => m.timeMins >= 1320 || (m.timeMins >= 0 && m.timeMins < 240),
    };
    const soOk = (li, m) => !soTests[soPick] || soTests[soPick](li, m);
    function soTop(name) {
      document.querySelectorAll('.so, .pk-wrap, .pk-email').forEach(s => { s.hidden = (s.dataset.top || 'picks') !== name; });
      if (name !== 'chips' && soPick) soChoose('');
      const now = Date.now() / 1000 - 3600;
      document.querySelectorAll('.so-card').forEach(c => { c.hidden = +c.dataset.epoch < now; });
      soArrows();
    }
    // Things on once first in every category, then the weekly nights and long runs under a line of their own.
    document.addEventListener('click', e => { if (e.target.closest && e.target.closest('.bucket-more')) soLines(); });
    const soIsOften = li => !!li.dataset.rep;
    function soOnce(on) {
      document.querySelectorAll('.day .cities .bucket').forEach(b => {
        const ul = b.querySelector('ul'), all = b._was || (b._was = Array.from(ul.querySelectorAll('.event')));
        ul.querySelectorAll('.so-every').forEach(x => x.remove());
        const often = on ? all.filter(soIsOften) : [], once = on ? all.filter(li => !soIsOften(li)) : all;
        ul.append(...once, ...often);
        b._events = null; b._once = on;
      });
      document.querySelectorAll('.day .city-section').forEach(s => { s._events = null; });
    }
    function soLines() {   // the line shows only between two visible groups
      document.querySelectorAll('.day .cities .bucket').forEach(b => {
        if (!b._once) return;
        b.querySelectorAll('.so-every').forEach(x => x.remove());
        const seen = Array.from(b.querySelectorAll('.event:not(.hidden):not(.over)')), i = seen.findIndex(soIsOften);
        if (i > 0) { const li = document.createElement('li'); li.className = 'so-every'; li.textContent = 'On every week or most nights'; seen[i].before(li); }
      });
    }
    const soNames = { date: 'Date night', cheap: 'Free or under $20', late: 'Starting at 10 PM or later', closing: 'Last chance: closing in the next two weeks' };
    function soChoose(q) {
      soPick = q;
      document.querySelectorAll('.so-chip').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.q === q)));
      apply();
      const panel = document.getElementById('so-panel'), rows = document.getElementById('so-rows'), all = document.getElementById('so-all');
      panel.hidden = !q;
      if (!q) return;
      document.getElementById('so-panel-title').textContent = soNames[q];
      rows.replaceChildren();
      const closing = document.getElementById('so-closing');
      if (q === 'closing') {
        rows.append(...Array.from(closing.content.cloneNode(true).children).slice(0, 6));
        const left = +closing.dataset.n - rows.children.length;
        all.textContent = `Show all ${closing.dataset.n}`; all.hidden = left <= 0;
        return;
      }
      const cards = soCards(), best = [], places = new Set(), names = new Set(), kinds = {};
      cards.filter(li => !uxStarted(li)).sort((a, b) => (+b.dataset.rank || 0) - (+a.dataset.rank || 0) || (+a.dataset.epoch || 0) - (+b.dataset.epoch || 0)).forEach(li => {
        const place = (li.querySelector('.venue-link')?.textContent || '').trim().toLowerCase(), name = uxWords(li.querySelector('.what > a').textContent).slice(0, 5).join(' '), kind = li.dataset.cat;
        if (best.length > 5 || (place && places.has(place)) || names.has(name) || (kinds[kind] || 0) >= 3) return;
        places.add(place); names.add(name); kinds[kind] = (kinds[kind] || 0) + 1; best.push(li);
      });
      best.sort((a, b) => (+a.dataset.epoch || 0) - (+b.dataset.epoch || 0)).forEach(li => {
        const a = li.querySelector('.what > a'), row = document.createElement('li'), link = document.createElement('a'), when = document.createElement('span'), box = document.createElement('span'), t = document.createElement('span'), m = document.createElement('span');
        link.href = a.href; link.target = '_blank'; link.rel = 'noopener';
        when.className = 'so-r-when'; when.textContent = li.querySelector('.when').firstChild.textContent.trim();
        t.className = 'so-r-title'; t.textContent = a.textContent.trim();
        m.className = 'so-r-meta'; m.textContent = [li.querySelector('.venue-link')?.textContent, li.querySelector('.price')?.textContent].filter(Boolean).join(' · ');
        box.append(t, m); link.append(when, box); row.append(link); rows.append(row);
      });
      if (!best.length) { const li = document.createElement('li'); li.textContent = 'Nothing left tonight. Try tomorrow.'; rows.append(li); }
      all.hidden = !cards.length; all.textContent = `See all ${cards.length} in the list below`;
    }
    const soCards = () => Array.from(document.querySelectorAll('main .day:not(.out-of-week) .cities .event:not(.hidden)')).filter(x => !x.closest('.empty'));
    const soStrip = document.querySelector('.so-strip');
    function soArrows() {
      if (!soStrip) return;
      document.querySelector('.so-arrow[data-d="-1"]').disabled = soStrip.scrollLeft < 8;
      document.querySelector('.so-arrow[data-d="1"]').disabled = soStrip.scrollLeft + soStrip.clientWidth > soStrip.scrollWidth - 8;
    }
    if (soStrip) {
      soStrip.addEventListener('scroll', soArrows, { passive: true }); addEventListener('resize', soArrows);
      document.querySelectorAll('.so-arrow').forEach(b => b.addEventListener('click', () => soStrip.scrollBy({ left: +b.dataset.d * soStrip.clientWidth * .8, behavior: uxCalm() ? 'auto' : 'smooth' })));
      document.querySelector('.so-rest').addEventListener('click', e => { document.querySelector('.so-grid').classList.add('open'); e.target.remove(); });
      document.querySelectorAll('.so-chip').forEach(b => b.addEventListener('click', () => soChoose(soPick === b.dataset.q ? '' : b.dataset.q)));
      document.getElementById('so-x').addEventListener('click', () => soChoose(''));
      document.getElementById('so-all').addEventListener('click', () => {
        if (soPick === 'closing') { document.getElementById('so-rows').replaceChildren(...document.getElementById('so-closing').content.cloneNode(true).children); document.getElementById('so-all').hidden = true; }
        else uxScrollTo(document.querySelector('.day:not(.out-of-week):not(.empty)'));
      });
      soTop(soArgs.get('top') || '');
      if (soArgs.get('once') === '1') soOnce(true);
    }
"""
