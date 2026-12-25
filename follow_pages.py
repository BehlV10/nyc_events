"""PROTOTYPE: follow venues and neighborhoods without an account, and /my-venues/, what's coming up at them.

The list lives in the visitor's browser (localStorage 'nyc_following'), next to My Schedule. We never get the list, though the
page asks for one events file per followed place, so the host's request logs show which files were opened:
    {"v": 1, "p": {"v:bell-house": {"n": "The Bell House", "ll": "40.67370,-73.99140", "t": 1766400000}, "a:bushwick": {...}}}
Keys are "v:" + the venue page's slug or "a:" + the neighborhood page's slug. n is the name when it was followed.
Venues the visitor doesn't want are kept the same way under "h". They're left out of the followed neighborhoods on /my-venues/
and nowhere else. A place is followed or hidden, never both: the last button pressed wins.

What gets written:
    my-venues/index.html     the page (one static file; its script reads the list and fetches the places on it)
    my-venues/follow.js      the follow buttons, the "My venues" pill and the list itself, on every NYC page
    my-venues/places.json    every venue and neighborhood with a page, for the search box and for venues that moved
    venues/<slug>/next.json  that venue's next events, as neighborhood_pages.week.json rows
Neighborhoods use the week.json they already have.

A venue's address on the site comes from its name (venue_pages.venue_slug), so a new name is a new address. When a followed
venue has no next.json, the page looks it up in places.json, in this order (settle() in PAGE_JS):
    1. "moved", kept by hand in venue_moves.json: {"old-slug": "new-slug"}
    2. "quiet": a venue we still know that has nothing listed. It stays on the list and says so.
    3. a venue at the same spot (40 meters) whose name shares a real word: switched, and the page says so
    4. otherwise it stays on the list as quiet, with whatever else is at that address offered beside it

Moving to another phone or computer: a link that holds only the place names (/my-venues/#add=v.bell-house,a.bushwick). The other
browser shows them and asks before adding. Hidden venues ride along as &hide=v.some-bar. The same link, bookmarked, brings the list back if a browser clears it.
"""

import json
import os
from datetime import timedelta
from html import escape

SLUG = "my-venues"
MAX_ROWS = 60        # of a venue's events in next.json, or all of the next FULL_DAYS if that's more; its own page has the rest
FULL_DAYS = 14
SUGGESTED = 8        # busy venues offered on an empty page
_HERE = os.path.dirname(os.path.abspath(__file__))


def button(kind, slug, name, ll="", long=False):
    """A follow button. follow.js fills in its state; without the script it stays hidden."""
    text = f"♡ Follow {name}" if long else "♡ Follow"
    return (f'<button type="button" class="fol" data-fol="{kind}:{escape(slug)}" data-name="{escape(name)}"'
            f'{f" data-ll={chr(34)}{escape(ll)}{chr(34)}" if ll else ""}{" data-long" if long else ""} aria-pressed="false" hidden>'
            f'{escape(text)}</button>')


def pin_text(v):
    return f'{float(v["lat"]):.5f},{float(v["lng"]):.5f}' if v.get("lat") and v.get("lng") else ""


# On every page: the button, the pill and the message at the bottom
CSS = """
  .fol { display:inline-flex; align-items:center; min-height:40px; padding:0 16px; border:1px solid var(--accent); border-radius:999px; background:none;
    color:var(--accent); font:inherit; font-size:14px; font-weight:700; cursor:pointer; white-space:nowrap; max-width:100%; overflow:hidden; text-overflow:ellipsis; }
  .fol[hidden] { display:none; }
  .fol:hover { background:color-mix(in srgb, var(--accent) 14%, transparent); }
  .fol[aria-pressed="true"] { background:color-mix(in srgb, var(--accent) 18%, transparent); color:var(--fg); }
  .fol:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .ev-panel .fol { margin:8px 0 0; }
  .fol-hide { min-height:40px; padding:0 12px; border:0; background:none; color:var(--muted); font:inherit; font-size:14px; font-weight:600; cursor:pointer; white-space:nowrap; }
  .fol-hide:hover { color:var(--fg); text-decoration:underline; text-underline-offset:3px; }
  .fol-hide:focus-visible { outline:2px solid var(--accent); outline-offset:2px; border-radius:8px; }
  .hood-hero > .fol { margin:14px 0 6px; }
  .my-venues-pill { position:fixed; left:16px; bottom:calc(16px + env(safe-area-inset-bottom, 0px)); z-index:900; background:var(--card); color:var(--fg);
    border:1px solid var(--accent); font-weight:700; font-size:14px; padding:11px 16px; border-radius:999px; text-decoration:none; box-shadow:0 6px 20px rgba(0,0,0,.35); }
  .my-venues-pill[hidden] { display:none; }
  .schedule-bar .my-venues-link { display:inline-flex; align-items:center; padding:0 10px; font-size:13px; font-weight:700; color:var(--fg); text-decoration:none; white-space:nowrap; }
  .fol-toast { position:fixed; left:50%; transform:translateX(-50%); bottom:calc(76px + env(safe-area-inset-bottom, 0px)); z-index:10050; width:max-content; max-width:calc(100vw - 32px);
    box-sizing:border-box; display:flex; align-items:center; gap:14px; padding:12px 16px; border-radius:12px; background:var(--fg); color:var(--bg); font-size:14px; line-height:1.4; box-shadow:0 8px 28px rgba(0,0,0,.4); }
  .fol-toast a, .fol-toast button { color:inherit; background:none; border:0; padding:8px 0; font:inherit; font-weight:700; text-decoration:underline; text-underline-offset:3px; cursor:pointer; white-space:nowrap; }
"""

FOLLOW_JS = r"""// follow_pages.py: the places this browser follows. Kept in localStorage only.
(function () {
  if (window.nycFollow) return;
  var KEY = 'nyc_following', me = document.currentScript, HOME = me && me.src ? new URL('.', me.src).href : '/my-venues/';
  var memory = null;   // used when the browser refuses to save (some private windows)
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function saved() {
    if (memory) return memory;
    var d = null; try { d = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
    function part(k) { return d && d[k] && typeof d[k] === 'object' ? d[k] : {}; }
    return { p: part('p'), h: part('h') };
  }
  function read() { return saved().p; }
  function write(p, quiet, h) {
    h = h || saved().h;
    try { localStorage.setItem(KEY, JSON.stringify({ v: 1, p: p, h: h })); memory = null; } catch (e) { memory = { p: p, h: h }; }
    if (quiet) return !memory;
    paint(document); bar();
    document.dispatchEvent(new CustomEvent('follow-change'));
    return !memory;
  }
  var api = window.nycFollow = {
    home: HOME,
    all: read,
    has: function (k) { return has(read(), k); },
    hidden: function () { return saved().h; },
    // Hide a venue, which also stops following it. Returns what to put back for Undo.
    hide: function (k, name, ll) { var d = saved(), was = { p: d.p[k], h: d.h[k] }; delete d.p[k]; d.h[k] = { n: String(name).slice(0, 120), t: Math.floor(Date.now() / 1000) }; if (ll) d.h[k].ll = ll; write(d.p, false, d.h); return was; },
    unhide: function (k, was) { var d = saved(), rec = d.h[k]; delete d.h[k]; if (was && was.p) d.p[k] = was.p; write(d.p, false, d.h); return rec; },
    putHidden: function (recs) { var d = saved(); Object.keys(recs).forEach(function (k) { if (!has(d.p, k)) d.h[k] = recs[k]; }); return write(d.p, false, d.h); },
    add: function (k, name, ll) { var d = saved(), p = d.p; delete d.h[k]; p[k] = { n: String(name).slice(0, 120), t: Math.floor(Date.now() / 1000) }; if (ll) p[k].ll = ll; return write(p, false, d.h); },
    remove: function (k) { var p = read(), r = p[k]; delete p[k]; write(p); return r; },
    put: function (recs) { var d = saved(); Object.keys(recs).forEach(function (k) { d.p[k] = recs[k]; delete d.h[k]; }); return write(d.p, false, d.h); },
    // The site's own name and pin for a place that was followed from a listing
    fix: function (k, name, ll) { var p = read(), r = p[k]; if (r && (r.n !== name || (ll && r.ll !== ll))) { r.n = name; if (ll) r.ll = ll; write(p, true); } },
    // A venue that has a new address on the site keeps its place in the list
    rename: function (from, to, name, ll) {
      var p = read(), out = {};
      Object.keys(p).forEach(function (k) { if (k !== from) { if (!out[k]) out[k] = p[k]; } else if (!p[to]) out[to] = { n: name, t: p[k].t, ll: ll || p[k].ll }; });
      return write(out);
    },
    toast: toast
  };

  function paint(root) {
    var p = read();
    [].forEach.call(root.querySelectorAll('.fol[data-fol]'), function (b) {
      var on = Object.prototype.hasOwnProperty.call(p, b.getAttribute('data-fol')), name = b.getAttribute('data-name');
      var text = (on ? '\u2665 Following' : '\u2661 Follow') + (b.hasAttribute('data-long') ? ' ' + name : '');
      b.hidden = false; b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.setAttribute('aria-label', 'Follow ' + name);
      if (b.textContent !== text) b.textContent = text;
    });
  }

  var pill = null, inBar = null, onPage = location.href.indexOf(HOME) === 0;
  function bar() {
    var n = Object.keys(read()).length, sched = document.getElementById('schedule-bar'), shown = !!sched && sched.style.display !== 'none';
    if (onPage) return;
    if (sched && !inBar) {   // the home page's My Schedule bar sits in the middle of the bottom, so the link joins it there
      inBar = document.createElement('a'); inBar.className = 'my-venues-link'; inBar.href = HOME;
      sched.insertBefore(inBar, sched.lastElementChild);
      if (window.MutationObserver) new MutationObserver(bar).observe(sched, { attributes: true, attributeFilter: ['style'] });
    }
    if (inBar) { inBar.hidden = !n; inBar.style.display = n ? '' : 'none'; inBar.textContent = '\u2665 My venues (' + n + ')'; }
    if (!pill && n) { pill = document.createElement('a'); pill.className = 'my-venues-pill'; pill.href = HOME; document.body.appendChild(pill); }
    if (pill) { pill.hidden = !n || shown; pill.textContent = '\u2665 My venues (' + n + ')'; }
  }

  var note = null, timer = 0;
  function toast(text, action, run) {   // action: a link's words when run is an address, else a button's
    if (note) note.remove();
    note = document.createElement('div'); note.className = 'fol-toast'; note.setAttribute('role', 'status');
    var s = document.createElement('span'); s.textContent = text; note.appendChild(s);
    if (action) {
      var a = document.createElement(typeof run === 'string' ? 'a' : 'button');
      a.textContent = action;
      if (typeof run === 'string') a.href = run; else { a.type = 'button'; a.addEventListener('click', function () { note.remove(); run(); }); }
      note.appendChild(a);
    }
    var open = document.querySelector('dialog[open]');   // the details panel is on top of everything else on the page
    (open || document.body).appendChild(note);
    clearTimeout(timer); timer = setTimeout(function () { note.remove(); }, 6000);
  }

  document.addEventListener('click', function (ev) {
    var x = ev.target.closest && ev.target.closest('.fol-hide[data-hide]');
    if (x) {
      ev.preventDefault();
      var key = x.getAttribute('data-hide'), label = x.getAttribute('data-name'), box = x.closest('dialog[open]');
      if (box) box.close();   // the listing it was opened from is about to go
      if (has(api.hidden(), key)) { api.unhide(key); toast(label + ' is showing again.'); return; }
      var was = api.hide(key, label, x.getAttribute('data-ll') || '');
      toast('Hiding ' + label + (was.p ? ', and no longer following it.' : '.'), 'Undo', function () { api.unhide(key, was); });
      return;
    }
    var b = ev.target.closest && ev.target.closest('.fol[data-fol]');
    if (!b) return;
    ev.preventDefault();
    var k = b.getAttribute('data-fol'), name = b.getAttribute('data-name');
    if (api.has(k)) {
      var rec = api.remove(k);
      toast('Stopped following ' + name + '.', 'Undo', function () { var back = {}; back[k] = rec; api.put(back); });
    } else if (api.add(k, name, b.getAttribute('data-ll') || '')) {
      if (onPage) toast('Following ' + name + '.'); else toast('Following ' + name + '.', 'My venues', HOME);
    } else toast('Following ' + name + ' until you close this window. This browser isn\u2019t letting the site save anything.');
  });

  // Only on My venues: hiding changes nothing on the other pages, so they don't offer it
  function hideButton(k, name, ll) {
    var on = has(api.hidden(), k), b = document.createElement('button');
    b.type = 'button'; b.className = 'fol-hide'; b.setAttribute('data-hide', k); b.setAttribute('data-name', name); if (ll) b.setAttribute('data-ll', ll);
    b.textContent = on ? 'Show again' : 'Hide this place'; b.setAttribute('aria-label', (on ? 'Show ' : 'Hide ') + name + (on ? ' again' : ''));
    return b;
  }
  api.hideButton = hideButton;

  // The details panel (event_panel.py) names the venue with a link to its page: offer to follow it there too
  function inPanel(box) {
    var where = box.querySelector('.ev-where'), a = where && where.querySelector('a[href*="venues/"]');
    if (!a || box.querySelector('.fol')) return;
    var m = /(?:^|\/)venues\/([a-z0-9-]+)\/$/.exec(a.getAttribute('href')); if (!m) return;
    var b = document.createElement('button');
    b.type = 'button'; b.className = 'fol'; b.setAttribute('data-long', '');
    b.setAttribute('data-fol', 'v:' + m[1]); b.setAttribute('data-name', a.textContent.trim());
    where.insertAdjacentElement('afterend', b); paint(box);
    if (onPage) b.insertAdjacentElement('afterend', hideButton('v:' + m[1], b.getAttribute('data-name'), ''));
  }
  document.addEventListener('ev-open', function () { var box = document.querySelector('dialog.ev-panel[open]'); if (box) inPanel(box); });

  paint(document); bar();
  document.dispatchEvent(new CustomEvent('follow-ready'));   // neighborhood_v2.py's "Follow all" waits for it
  window.addEventListener('storage', function (e) { if (!e.key || e.key === KEY) { paint(document); bar(); document.dispatchEvent(new CustomEvent('follow-change')); } });
})();
"""


def script_tag(prefix):
    """No ?v= on it: it's on every page, and a new version would mean uploading all of them again."""
    return f'<script defer src="{prefix}{SLUG}/follow.js"></script>'


# --- the page -------------------------------------------------------------------------------------------------

PAGE_CSS = """
  main { max-width:1040px; }
  [hidden] { display:none !important; }
  .mv-hero { padding:28px 0 4px; }
  .mv-hero h1 { margin:0; font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400; font-size:clamp(38px,6.5vw,60px); line-height:1.04; letter-spacing:-.01em; }
  .mv-sub { color:var(--muted); font-size:16px; margin:10px 0 0; max-width:640px; }
  .mv-row { display:flex; flex-wrap:wrap; gap:8px; margin:14px 0 0; }
  .mv-row .chip span { font-variant-numeric:tabular-nums; }
  .chip[aria-pressed="true"] { background:var(--fg); color:var(--bg); border-color:var(--fg); }
  .mv-when { margin-top:18px; }
  .mv-note, .mv-card { border:1px solid var(--border); border-radius:14px; background:var(--card); padding:16px 18px; margin:18px 0 0; }
  .mv-note p, .mv-card p { margin:0; } .mv-card h2 { font-size:19px; margin:0 0 6px; }
  .mv-note p + p, .mv-card p + p { margin-top:8px; }
  .mv-card .mv-muted, .mv-muted { color:var(--muted); font-size:14px; }
  .mv-acts { display:flex; flex-wrap:wrap; gap:10px; margin:14px 0 0; }
  .mv-btn { display:inline-flex; align-items:center; min-height:44px; padding:0 18px; border:1px solid var(--border); border-radius:999px; background:none; color:var(--fg); font:inherit; font-size:15px; font-weight:700; cursor:pointer; text-decoration:none; }
  .mv-btn:hover { border-color:var(--accent); }
  .mv-btn.main { background:var(--accent); border-color:var(--accent); color:#0c0e14; } [data-theme="light"] .mv-btn.main { color:#fff; }
  .mv-link { display:block; width:100%; box-sizing:border-box; margin:14px 0 0; padding:11px 12px; border:1px solid var(--border); border-radius:10px; background:var(--bg); color:var(--fg); font-family:inherit; font-size:16px; }
  .mv-more { margin:0; padding:10px 0; border-top:1px solid var(--border); font-size:14px; }
  .mv-more button, .mv-more a { color:var(--accent); background:none; border:0; padding:10px 0; font:inherit; font-weight:600; cursor:pointer; text-decoration:none; }
  .mv-later { display:flex; justify-content:center; margin:26px 0 0; }
  .mv-manage { margin:44px 0 0; }
  .mv-manage > h2 { font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400; font-size:28px; margin:0; }
  .mv-places { list-style:none; margin:14px 0 0; padding:0; }
  .mv-places li { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 14px; align-items:center; padding:12px 0; border-top:1px solid var(--border); }
  .mv-places b a { color:var(--fg); text-decoration:none; } .mv-places b a:hover { text-decoration:underline; }
  .mv-places small { display:block; color:var(--muted); font-size:13.5px; margin-top:2px; }
  .mv-places small a { color:var(--accent); }
  .mv-btns { display:flex; flex-wrap:wrap; justify-content:flex-end; gap:0 4px; }
  .mv-left { color:var(--muted); font-size:14px; margin:14px 0 0; }
  .mv-find { font:inherit; font-size:16px; min-height:46px; padding:0 16px; border-radius:999px; width:min(440px,100%); box-sizing:border-box; border:1px solid var(--border); background:var(--card); color:var(--fg); margin:12px 0 0; }
  .mv-foot { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:18px; margin:32px 0 0; } .mv-foot .mv-card { margin:0; }
  @media (max-width:760px) { .mv-foot { grid-template-columns:minmax(0,1fr); } .chip { min-height:40px; } .mv-chips { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; } .mv-chips .chip { flex:0 0 auto; } }
"""

PAGE_JS = r"""<script>
(function(){
var root=document.getElementById('mv'), F=window.nycFollow; if(!root||!F) return;
var base='../', list=document.getElementById('mv-list'), DAYS=10, PER_VENUE=3, PER_AREA=5;
var data={}, state={}, when='all', only='', days=DAYS, opened={}, places=null, notes=[];
__ROW_JS__
__INFO_JS__
function $(id){return document.getElementById(id);}
function el(tag,cls,text){var n=document.createElement(tag); if(cls) n.className=cls; if(text) n.textContent=text; return n;}
function plural(n,w){return n.toLocaleString('en-US')+' '+w+(n===1?'':'s');}
function hrefOf(k){return base+(k.charAt(0)==='a'?'neighborhoods/':'venues/')+k.slice(2)+'/';}
function loadPlaces(){
  if(!places) places=fetch('places.json').then(function(r){if(!r.ok) throw 0; return r.json();}).catch(function(){places=null; return null;});
  return places;
}
// One place's events. state[k]: 'ok', 'quiet' (nothing listed) or 'failed' (couldn't be fetched)
function load(k){
  var area=k.charAt(0)==='a';
  return fetch(hrefOf(k)+(area?'week.json':'next.json')).then(function(r){
    if(r.status===404) return null; if(!r.ok) throw 0; return r.json();
  }).then(function(d){
    if(!d){state[k]='quiet'; data[k]={rows:[],n:0}; return area?null:k;}
    data[k]=area?{rows:d,n:d.length}:{rows:d.rows,n:d.n,name:d.name,ll:d.ll}; state[k]=data[k].rows.length?'ok':'quiet'; if(d.name) F.fix(k,d.name,d.ll); return null;
  }).catch(function(){state[k]='failed'; data[k]={rows:[],n:0}; return null;});
}

// A followed venue with nothing at its address: moved to a new name, or just quiet? (the four steps in follow_pages.py)
var COMMON=/^(the|a|an|and|at|of|in|on|bar|pub|club|cafe|lounge|hall|house|room|theater|theatre|music|comedy|park|center|centre|new|york|nyc|ny|city|brooklyn|queens|bronx|manhattan|east|west|north|south|street|st|avenue|ave)$/;
function words(s){return (String(s).normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019]/g,'').match(/[a-z0-9]+/g)||[]).filter(function(w){return !COMMON.test(w);});}
function meters(a,b){a=String(a||'').split(',').map(Number); b=String(b||'').split(',').map(Number); if(!a[0]||!b[0]) return 1e9;
  var r=Math.PI/180, x=(b[1]-a[1])*r*Math.cos((a[0]+b[0])/2*r), y=(b[0]-a[0])*r; return Math.hypot(x,y)*6371000;}
function settle(k,rec,P){   // -> {to, name, ll} when it moved, {near:[...]} when it didn't
  var slug=k.slice(2), i, by={};
  P.v.forEach(function(v){by[v[0]]=v;});
  var to=P.moved[slug]; for(i=0;i<5&&P.moved[to];i++) to=P.moved[to];
  if(to) return by[to]?{to:to,name:by[to][1],ll:by[to][4]}:{near:[]};
  if(P.quiet.indexOf(slug)>=0) return {near:[]};
  var here=P.v.filter(function(v){return meters(v[4],rec.ll)<40;}), mine=words(rec.n);
  var same=here.filter(function(v){return words(v[1]).some(function(w){return mine.indexOf(w)>=0;});});
  if(same.length===1) return {to:same[0][0],name:same[0][1],ll:same[0][4]};
  return {near:here.slice(0,2)};
}
var near={}, busy=0;
function start(){
  var fresh=Object.keys(F.all()).filter(function(k){return !state[k]||state[k]==='failed';});
  if(!fresh.length){draw(); return Promise.resolve();}
  busy++; fresh.forEach(function(k){state[k]='loading';}); draw();
  return Promise.all(fresh.map(load)).then(function(lost){
    lost=lost.filter(Boolean); if(!lost.length) return;
    return loadPlaces().then(function(P){
      if(!P) return;
      var again=[];
      lost.forEach(function(k){
        var rec=F.all()[k]; if(!rec) return;
        var s=settle(k,rec,P); near[k]=s.near||[];
        if(s.to&&('v:'+s.to)!==k){
          var old=rec.n, had=F.has('v:'+s.to); delete data[k]; delete state[k]; if(!state['v:'+s.to]){state['v:'+s.to]='loading'; again.push(load('v:'+s.to));} F.rename(k,'v:'+s.to,s.name,s.ll);
          notes.push(had?old+' is now part of '+s.name+', which you already follow.':old+' is now listed as '+s.name+'. You still follow it.');
        }
      });
      return Promise.all(again);
    });
  }).then(function(){busy--; draw();});
}

// Hidden venues. A renamed one is followed to its new address, like the ones on the list.
function hid(r){var m=/^venues\/([a-z0-9-]+)\/$/.exec(r.vh||''); return !!m&&Object.prototype.hasOwnProperty.call(F.hidden(),'v:'+m[1]);}
function settleHidden(){
  var H=F.hidden(); if(!Object.keys(H).length) return;
  loadPlaces().then(function(P){
    if(!P) return; var known={}; P.v.forEach(function(v){known['v:'+v[0]]=1;});
    Object.keys(H).forEach(function(k){
      if(known[k]) return; var s=settle(k,H[k],P); if(!s.to||F.has('v:'+s.to)) return;
      var one={}; one['v:'+s.to]={n:s.name,t:H[k].t,ll:s.ll}; F.unhide(k); F.putHidden(one);
    });
  });
}
function inWhen(d,t,we){return d>=t&&(when==='all'||(when==='today'&&d===t)||(when==='weekend'&&we[d])||(when==='week'&&d<addDays(t,7)));}
function addDays(d,n){var x=new Date(d+'T12:00:00Z'); x.setUTCDate(x.getUTCDate()+n); return iso(x);}
function over(r,now){return r.x?r.x<now:r.e&&r.w?r.e+10800<now:false;}
// Rows by day, each once, under the first place that has it. Venues before neighborhoods, so a followed venue keeps its own events.
function collect(){
  var F0=F.all(), keys=Object.keys(F0).filter(function(k){return !only||k===only;}).sort(function(a,b){return (a.charAt(0)==='a')-(b.charAt(0)==='a');});
  var t=today(), we=weekend(), now=Date.now()/1000, seen={}, by={}, n=0, left=0;
  keys.forEach(function(k){(data[k]?data[k].rows:[]).forEach(function(r){
    if(seen[r.id]||over(r,now)||!inWhen(r.d,t,we)) return;
    seen[r.id]=1; if(hid(r)){left++; return;}
    n++; var day=by[r.d]||(by[r.d]={}); (day[k]||(day[k]=[])).push(r);});});
  return {by:by,n:n,left:left,names:F0};
}
function draw(){
  var P=F.all(), keys=Object.keys(P), got=collect(), dates=Object.keys(got.by).sort(), html='';
  if(only&&!P[only]){only=''; return draw();}
  $('mv-empty').hidden=!!keys.length||!!importing; $('mv-main').hidden=!keys.length; $('mv-foot').hidden=!!importing;
  dates.slice(0,days).forEach(function(d){
    var dt=new Date(d+'T12:00:00Z'), rows=[], more=[];
    Object.keys(got.by[d]).forEach(function(k){
      var rs=got.by[d][k], area=k.charAt(0)==='a', cap=area?PER_AREA:PER_VENUE, id=d+k;
      if(!only&&!opened[id]&&rs.length>cap+1){
        var keep=area?rs.slice().sort(function(a,b){return (b.q||0)-(a.q||0);}).slice(0,cap):rs.slice(0,cap);
        more.push([id,rs.length-cap,P[k].n]); rs=keep;
      }
      rs.forEach(function(r){rows.push([r,area&&!only?P[k].n:'']);});
    });
    rows.sort(function(a,b){return a[0].t<b[0].t?-1:a[0].t>b[0].t?1:0;});
    html+='<section class="day" data-day="'+esc(d)+'"><h2>'+dt.toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})+'<span>'+dt.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'})+'</span></h2><ul class="evs">'
      +rows.map(function(x){return row(x[0],x[1]);}).join('')+'</ul>'
      +(more.length?'<p class="mv-more">'+more.map(function(m){return '<button type="button" data-open="'+esc(m[0])+'">'+m[1]+' more '+(m[0].charAt(10)==='a'?'in ':'at ')+esc(m[2])+'</button>';}).join(' · ')+'</p>':'')+'</section>';
  });
  list.innerHTML=html;
  $('mv-later').hidden=dates.length<=days;
  $('mv-left').hidden=!got.left; $('mv-left').textContent=plural(got.left,'event')+' at places you hid '+(got.left===1?'is':'are')+' left out.';
  hiddenList();
  var span={all:'coming up',today:'today',weekend:'this weekend',week:'in the next 7 days'}[when];
  var vs=keys.filter(function(k){return k.charAt(0)==='v';}).length, as=keys.length-vs;
  $('mv-sub').textContent=!keys.length?'':busy&&!got.n?'Loading what\u2019s coming up\u2026':!got.n?'':plural(got.n,'event')+' '+span+(only?' '+(only.charAt(0)==='a'?'in ':'at ')+P[only].n:' at '+[vs?plural(vs,'venue'):'',as?plural(as,'neighborhood'):''].filter(Boolean).join(' and ')+' you follow')+'.';
  $('mv-none').hidden=!!got.n||!keys.length||!!busy; list.setAttribute('aria-busy',busy?'true':'false');
  $('mv-none').textContent=when==='all'?'Nothing is listed at '+(only?P[only].n:'the places you follow')+' right now. New dates show up here as soon as they\u2019re announced.':'Nothing '+span+' at '+(only?P[only].n:'the places you follow')+'. Try a longer stretch.';
  var chips='<button type="button" class="chip" data-only="" aria-pressed="'+(!only)+'">All places</button>'+keys.filter(function(k){return state[k]==='ok';}).map(function(k){
    return '<button type="button" class="chip" data-only="'+esc(k)+'" aria-pressed="'+(k===only)+'">'+esc(P[k].n)+'</button>';}).join('');
  $('mv-chips').innerHTML=keys.length>1?chips:'';
  document.querySelectorAll('[data-when]').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-when')===when);});
  manage(P,keys);
  var box=$('mv-note'); box.hidden=!notes.length; box.textContent=''; notes.forEach(function(t){box.appendChild(el('p','',t));});
  $('mv-link').value=link();
}
function manage(P,keys){
  var ul=$('mv-places'), now=Date.now()/1000; ul.textContent='';
  keys.forEach(function(k){
    var li=el('li'), b=el('b'), a=el('a','',P[k].n), left=el('div'), s=el('small'), rows=(data[k]?data[k].rows:[]).filter(function(r){return !over(r,now)&&r.d>=today()&&!hid(r);});
    if(state[k]==='quiet'&&k.charAt(0)==='v') b.textContent=P[k].n; else {a.href=hrefOf(k); b.appendChild(a);}
    if(state[k]==='loading') s.textContent='Loading\u2026';
    else if(state[k]==='failed') s.textContent='Couldn\u2019t load this one. Reload the page to try again.';
    else if(!rows.length) s.textContent='Nothing listed right now. It stays on your list, and new dates show up here.';
    else {var r=rows[0]; s.textContent='Next: '+r.n+', '+[dayWord(r.d,r.e),r.w?r.w.replace(':00','')+' '+r.m:''].filter(Boolean).join(' ')+' · '+(data[k].n-data[k].rows.filter(hid).length).toLocaleString('en-US')+(k.charAt(0)==='a'?' this week':' coming up');}
    (near[k]||[]).forEach(function(v){ s.appendChild(document.createTextNode(' Now at this address: ')); var n=el('a','',v[1]); n.href=base+'venues/'+v[0]+'/'; s.appendChild(n); });
    left.appendChild(b); left.appendChild(s); li.appendChild(left); li.appendChild(fol(k,P[k].n,P[k].ll)); ul.appendChild(li);
  });
}
function hiddenList(){
  var H=F.hidden(), keys=Object.keys(H), ul=$('mv-hidden'); $('mv-hidden-box').hidden=!keys.length; ul.textContent='';
  keys.forEach(function(k){var li=el('li'), b=el('b'), a=el('a','',H[k].n); a.href=hrefOf(k); b.appendChild(a); li.appendChild(b); li.appendChild(F.hideButton(k,H[k].n)); ul.appendChild(li);});
}
function fol(k,name,ll){var b=el('button','fol'); b.type='button'; b.setAttribute('data-fol',k); b.setAttribute('data-name',name); if(ll) b.setAttribute('data-ll',ll);
  var on=F.has(k); b.setAttribute('aria-pressed',on); b.setAttribute('aria-label','Follow '+name); b.textContent=on?'\u2665 Following':'\u2661 Follow'; return b;}

document.addEventListener('click',function(ev){
  var b=ev.target.closest&&ev.target.closest('button'); if(!b||!root.contains(b)) return;
  if(b.hasAttribute('data-when')){when=b.getAttribute('data-when'); days=DAYS; draw();}
  else if(b.hasAttribute('data-only')){only=b.getAttribute('data-only'); days=DAYS; draw();}
  else if(b.hasAttribute('data-open')){opened[b.getAttribute('data-open')]=1; draw();}
  else if(b.id==='mv-later-btn'){days+=DAYS; draw();}
});
document.addEventListener('follow-change',function(){start(); search();});

// Search every venue and neighborhood
var find=$('mv-find'), hits=$('mv-hits');
function plain(s){return String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g)||[];}
function search(){
  var q=plain(find.value); if(!q.length){hits.textContent=''; return;}
  loadPlaces().then(function(P){
    hits.textContent='';
    if(!P){hits.appendChild(el('li','mv-muted','The list of places couldn\u2019t load. Try again in a moment.')); return;}
    var all=P.a.map(function(a){return ['a:'+a[0],a[1],'Neighborhood in '+a[2],a[3],''];}).concat(P.v.map(function(v){return ['v:'+v[0],v[1],v[2],v[3],v[4]];}));
    var ok=all.filter(function(x){var t=' '+plain(x[1]).join(' '); return q.every(function(w){return t.indexOf(' '+w)>=0;});}).sort(function(a,b){return b[3]-a[3];}).slice(0,6);
    if(!ok.length) hits.appendChild(el('li','mv-muted','No venue or neighborhood by that name has events listed.'));
    ok.forEach(function(x){var li=el('li'), d=el('div'), b=el('b'), a=el('a','',x[1]); a.href=hrefOf(x[0]); b.appendChild(a); d.appendChild(b);
      d.appendChild(el('small','',[x[2],plural(x[3],'event')].filter(Boolean).join(' · '))); li.appendChild(d);
      var bs=el('div','mv-btns'); if(x[0].charAt(0)==='v'&&!F.has(x[0])) bs.appendChild(F.hideButton(x[0],x[1],x[4])); bs.appendChild(fol(x[0],x[1],x[4])); li.appendChild(bs); hits.appendChild(li);});
  });
}
find.addEventListener('focus',loadPlaces); find.addEventListener('input',search);

// Another phone or computer
function link(){function keys(o){return Object.keys(o).map(function(k){return k.replace(':','.');}).join(',');}
  var h=keys(F.hidden()); return new URL('#add='+keys(F.all())+(h?'&hide='+h:''),location.href).href;}
$('mv-copy').addEventListener('click',function(){
  var b=this, box=$('mv-link'), done=function(){b.textContent='Copied'; setTimeout(function(){b.textContent='Copy link';},1600);};
  box.select(); if(navigator.clipboard) navigator.clipboard.writeText(box.value).then(done,function(){document.execCommand('copy'); done();}); else {document.execCommand('copy'); done();}
});
if(navigator.share){$('mv-send').hidden=false; $('mv-send').addEventListener('click',function(){navigator.share({title:'My venues',url:link()}).catch(function(){});});}

// #add=v.bell-house,a.bushwick: anyone can write one of these, so only plain page names are read, the names shown come from
// our own list, and nothing is added until the button is pressed.
var importing=null;
function readLink(){
  var m=/^#add=([^&]*)(?:&hide=([^&]*))?$/.exec(location.hash); importing=null; $('mv-import').hidden=true; if(!m) return;
  function parse(t,ok){var raw=''; try{raw=decodeURIComponent(t||'');}catch(e){} var ks=raw.split(',').filter(function(x){return ok.test(x);}).slice(0,200).map(function(x){return x.replace('.',':');}); return ks.filter(function(k,i){return ks.indexOf(k)===i;});}
  var keys=parse(m[1],/^[va]\.[a-z0-9-]{1,90}$/), hide=parse(m[2],/^v\.[a-z0-9-]{1,90}$/).filter(function(k){return keys.indexOf(k)<0;}); if(!keys.length&&!hide.length) return;
  importing=keys;
  loadPlaces().then(function(P){
    if(importing!==keys) return;
    var name={}, ll={}; if(P){P.v.forEach(function(v){name['v:'+v[0]]=v[1]; ll['v:'+v[0]]=v[4];}); P.a.forEach(function(a){name['a:'+a[0]]=a[1];});}
    var nameOf=function(k){return name[k]||k.slice(2).replace(/-/g,' ').replace(/\b[a-z]/g,function(c){return c.toUpperCase();});};
    var fresh=keys.filter(function(k){return !F.has(k);}), have=keys.length-fresh.length, H=F.hidden();
    var drop=hide.filter(function(k){return !H[k]&&!F.has(k);});   // a place followed here stays followed
    if(!fresh.length&&!drop.length){finish(); draw(); F.toast(keys.length?'You already follow '+(keys.length===1?'that place':'all '+keys.length+' of those places')+' here.':'Those places are already on your list.'); return;}
    $('mv-import-title').textContent=fresh.length?'Follow '+(fresh.length===1?'this place':'these '+fresh.length+' places')+' on this device?':'Hide '+(drop.length===1?'this place':'these '+drop.length+' places')+' on this device?';
    $('mv-import-list').textContent=[fresh.length?fresh.map(nameOf).join(', ')+'.':'',have?'You already follow '+have+' more on this link.':'',drop.length?(fresh.length?'It also hides ':'')+drop.map(nameOf).join(', ')+'.':''].filter(Boolean).join(' ');
    $('mv-import-yes').textContent=fresh.length?(fresh.length===1?'Follow it':'Follow them'):(drop.length===1?'Hide it':'Hide them'); $('mv-import').hidden=false; draw();
    $('mv-import-yes').onclick=function(){
      finish(); var now=Math.floor(Date.now()/1000);
      function recs(ks){var o={}; ks.forEach(function(k){o[k]={n:nameOf(k),t:now}; if(ll[k]) o[k].ll=ll[k];}); return o;}
      if(drop.length) F.putHidden(recs(drop)); if(fresh.length) F.put(recs(fresh));
      F.toast([fresh.length?'Following '+plural(fresh.length,'place'):'',drop.length?(fresh.length?'hiding ':'Hiding ')+drop.length:''].filter(Boolean).join(', ')+'.');
    };
    $('mv-import-no').onclick=function(){finish(); draw();};
  });
}
function finish(){importing=null; $('mv-import').hidden=true; history.replaceState(null,'',location.pathname+location.search);}
window.addEventListener('hashchange',readLink);

if(window.eventPanel) eventPanel({card:'#mv-list .ev', root:function(){return new URL(base,location.href);},
  link:function(li){return li.querySelector('h3 a');}, opens:function(li,x){return !!x.closest('h3 a, .ev-img');}, ready:function(){return true;},
  key:function(li){return li.getAttribute('data-id');}, sameDay:function(d){return list.querySelectorAll('.day[data-day="'+d+'"] .ev');},
  at:function(li){var i=info(li); return {epoch:i.epoch,lat:i.lat,lng:i.lng};}, info:info, dayWord:dayWord,
  saved:function(li){return star(li).getAttribute('aria-pressed')==='true';}, save:function(li){star(li).click();}});
readLink(); start(); settleHidden();
})();
</script>"""


def render_page(venues, site_url=None):
    import event_panel
    import neighborhood_pages as NP
    import seo
    import venue_pages

    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"My Venues · {seo.SITE_NAME}", path=f"{SLUG}/", site_url=site_url, noindex=True,
        description="Everything coming up at the venues and neighborhoods you follow. No account needed.")
    busy = sorted((v for v in venues.values() if not venue_pages.is_thin_venue(v)), key=lambda v: (-len(v["events"]), v["slug"]))
    seen, picks = set(), []
    for v in busy:  # one of each kind of place first, so the suggestions aren't eight comedy clubs
        kind = venue_pages._main_kind(v)[0]
        if kind not in seen and len(picks) < SUGGESTED:
            seen.add(kind)
            picks.append(v)
    suggest = "".join(
        f'<li><div><b><a href="../venues/{v["slug"]}/">{escape(v["name"])}</a></b><small>'
        f'{escape(" · ".join(x for x in (venue_pages.venue_kind(v), v["neighborhood"]) if x))}</small></div>'
        f'{button("v", v["slug"], v["name"], pin_text(v))}</li>' for v in picks)
    chips = "".join(f'<button type="button" class="chip" data-when="{k}" aria-pressed="{str(k == "all").lower()}">{label}</button>'
                    for k, label in (("all", "Everything"), ("today", "Today"), ("weekend", "Weekend"), ("week", "7 days")))
    main_html = f"""  <div id="mv">
  <div class="mv-hero"><h1>My venues</h1><p class="mv-sub" id="mv-sub" aria-live="polite"></p></div>
  <section class="mv-card" id="mv-import" hidden><h2 id="mv-import-title"></h2><p id="mv-import-list"></p>
    <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-import-yes">Follow them</button><button type="button" class="mv-btn" id="mv-import-no">Not now</button></div></section>
  <div class="mv-note" id="mv-note" role="status" hidden></div>
  <section class="mv-card" id="mv-empty" hidden><h2>Follow a place to start your list</h2>
    <p>Press ♡ Follow on any venue or neighborhood, or search below. Everything coming up there shows on this page. There's no account to make.</p>
    <ul class="mv-places">{suggest}</ul></section>
  <div id="mv-main" hidden>
    <div class="mv-row mv-when" role="group" aria-label="When">{chips}</div>
    <div class="mv-row mv-chips" id="mv-chips" role="group" aria-label="Which place"></div>
    <p class="v-empty" id="mv-none" hidden></p>
    <div id="mv-list"></div>
    <p class="mv-left" id="mv-left" hidden></p>
    <div class="mv-later" id="mv-later" hidden><button type="button" class="mv-btn" id="mv-later-btn">Show later dates</button></div>
    <section class="mv-manage"><h2>Places you follow</h2><ul class="mv-places" id="mv-places"></ul></section>
  </div>
  <section class="mv-manage" id="mv-hidden-box" hidden><h2>Places you hid</h2><p class="mv-left">Left out of the neighborhoods on this page. The rest of the site still lists them.</p><ul class="mv-places" id="mv-hidden"></ul></section>
  <div class="mv-foot" id="mv-foot">
    <section class="mv-card"><h2>Follow or hide a place</h2><p class="mv-muted">Search every venue and neighborhood with events listed. You can hide a venue here too.</p>
      <input type="search" class="mv-find" id="mv-find" placeholder="Venue or neighborhood" aria-label="Find a venue or neighborhood" autocomplete="off">
      <ul class="mv-places" id="mv-hits" aria-live="polite"></ul></section>
    <section class="mv-card"><h2>Use your list on another device</h2>
      <p class="mv-muted">Your list is saved in this browser and nowhere else. Open this link on your other phone or computer to follow the same places there. Bookmark it too: some browsers, Safari included, clear a site's saved data when you haven't visited for a while.</p>
      <input class="mv-link" id="mv-link" readonly aria-label="Link with your list">
      <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-copy">Copy link</button><button type="button" class="mv-btn" id="mv-send" hidden>Send</button></div></section>
  </div>
  <noscript><p class="v-empty">Your list is kept in your browser, so this page needs JavaScript.</p></noscript>
  </div>
<script src="../neighborhoods/panel.js?v={NP._version(event_panel.script())}"></script>
<script src="follow.js"></script>
{PAGE_JS.replace("__ROW_JS__", NP.ROW_JS).replace("__INFO_JS__", NP.INFO_JS)}"""
    page = NP._shell(meta, [], main_html, "", "../")
    return page.replace("</style>", PAGE_CSS + "</style>", 1)


# --- the files ------------------------------------------------------------------------------------------------

def load_moves(path=os.path.join(_HERE, "venue_moves.json")):
    """{old slug: new slug} for venues whose name changed, kept by hand. Bad or missing file: no moves."""
    try:
        with open(path, encoding="utf-8") as f:
            return {str(a): str(b) for a, b in json.load(f).items() if a != b}
    except (OSError, ValueError, AttributeError):
        return {}


def known_slugs():
    """The page slug of every venue with a hand-checked pin, listed today or not."""
    import venue_pages
    import venues_geo as G

    pins = list(G.VENUE_COORDINATES.values()) + [p for _n, p in G.VENUE_RULES] + list(G.VENUE_PINS.values())
    return {venue_pages.venue_slug(p[4]) for p in pins} - {""}


def places(venues, hoods):
    import neighborhood_pages as NP
    import venue_pages

    vs = [[v["slug"], v["name"], " · ".join(x for x in (venue_pages.venue_kind(v), v["neighborhood"]) if x), len(v["events"]), pin_text(v)]
          for v in sorted(venues.values(), key=lambda v: v["slug"])]
    areas = [[s, NP.area_info(s)["name"], NP._borough_label(s), NP.event_count(hoods[s])]
             for s in sorted(hoods) if NP.area_info(s) and NP._listed(s, hoods)]
    return {"v": vs, "a": areas, "quiet": sorted(known_slugs() - set(venues)), "moved": load_moves()}


def next_events(v):
    """A venue's next.json: its next events (MAX_ROWS, FULL_DAYS) as week.json rows."""
    import neighborhood_pages as NP

    events = v["events"]
    if len(events) > MAX_ROWS:
        soon = events[0]["_time"] + timedelta(days=FULL_DAYS)
        events = events[:max(MAX_ROWS, sum(1 for e in events if e["_time"] < soon))]
    for e in events:  # the neighborhood pages tag only this week's events with their event page
        if not e.get("_event_page") and e.get("_page_slug"):
            e["_event_page"] = (e["_page_slug"], bool(e.get("image") or e.get("page_image")))
    return {"name": v["name"], "ll": pin_text(v), "n": len(v["events"]), "rows": [NP._event_json(e) for e in events]}


def write_follow_pages(base_dir, venues, hoods, site_url=None):
    """After the venue and neighborhood pages, so event pages and ranks are known. Returns the files written."""
    def dump(path, data):
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        written.append(path)

    written, d = [], os.path.join(base_dir, SLUG)
    os.makedirs(d, exist_ok=True)
    dump(os.path.join(d, "index.html"), render_page(venues, site_url))
    dump(os.path.join(d, "follow.js"), FOLLOW_JS)
    dump(os.path.join(d, "places.json"), places(venues, hoods))
    for slug, v in venues.items():
        folder = os.path.join(base_dir, "venues", slug)
        if os.path.isdir(folder):
            dump(os.path.join(folder, "next.json"), next_events(v))
    return written
