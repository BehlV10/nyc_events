"""/michelin/: the city's Bib Gourmands (Michelin's good-value picks) and their other locations, on a map, closest first.

Not linked from the site, left out of the sitemap and marked noindex, until it's wanted there. Michelin-starred places and
famous spots are one tap away. The list is michelin.json, kept by hand; nothing is fetched when the site is built.
- "bib": "year" is the latest guide a place is known to be in. 2026 is from news coverage (Resy, Eater, PIX11), which names 42
  of the 78. 2025 is everyone else on the list of December 2, 2026 in github.com/ngshiheng/michelin-my-maps, the last before
  the new guide: when its CSV has the 2026 guide, use it for every place. Only facts are kept from it (name, food, address,
  award), no text or photos. It's gathered from guide.michelin.com, whose terms forbid copying; the site's owner chose to use it.
  "branches" are the same restaurant's other addresses in the city, which don't hold the award themselves.
- "past": had a Bib Gourmand in "year" (Resy, Gothamist, Time Out, QNS) and had lost it by December 2026, still open as far as
  we can tell. Ones that closed are left out. Places that lose it in a new guide move here from "bib".
- "starred": Wikipedia's "List of Michelin-starred restaurants in New York City" (CC BY-SA), the five boroughs only.
- "famous": restaurants whose own Wikipedia article had at least "min_readers" readers (not bots) in "readers_month", from
  dumps.wikimedia.org/other/pageview_complete/monthly. Google and Yelp review counts can't be stored under their terms.
Addresses are checked against the city's restaurant inspections (data.cityofnewyork.us, 43nn-pn8j) or OpenStreetMap.
A new guide comes out once a year (the 2026 one on December 14, 2026): update "guide", "checked" and the lists.
"""
import json
import os
from datetime import date
from html import escape
import near_words
from urllib.parse import quote_plus

SLUG = "michelin"
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "michelin.json")
BOROUGHS = (("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("queens", "Queens"), ("bronx", "The Bronx"), ("staten_island", "Staten Island"))
_STARS = {3: "Three stars", 2: "Two stars", 1: "One star"}

CSS = """
body.ch-michelin { --r-bib:#0b7a45; --r-bib-t:#5fd39a; --r-past:#9a5200; --r-past-t:#f0b26a; --r-starred:#c8193c; --r-famous:#1b3fae; --r-starred-t:#ff8098; --r-famous-t:#7ab5ff; }
html[data-theme="light"] body.ch-michelin { --r-bib-t:#08683a; --r-past-t:#854600; --r-starred-t:#b01533; --r-famous-t:#175eb3; }
.ch-michelin .ch-hero { background:radial-gradient(ellipse 70% 90% at 50% 0%, rgba(11,122,69,.34) 0%, rgba(11,122,69,.10) 50%, #0c0e14 100%); }
.ch-michelin .dp-map { height:480px; margin:4px 0 0; }
.ch-michelin .ch-qk[data-dk="kind"] { display:inline-flex; align-items:center; gap:7px; }
.ch-michelin .ch-qk[data-dk="kind"]::before { content:""; width:11px; height:11px; border-radius:50%; background:var(--k); border:1.5px solid #fff; }
.ch-michelin .ch-qk[data-v="bib"] { --k:var(--r-bib); } .ch-michelin .ch-qk[data-v="past"] { --k:var(--r-past); } .ch-michelin .ch-qk[data-v="starred"] { --k:var(--r-starred); } .ch-michelin .ch-qk[data-v="famous"] { --k:var(--r-famous); }
.ch-michelin .ch-qk[data-dk="kind"][aria-pressed="true"] { background:var(--k); border-color:var(--k); }
html:not([data-theme="light"]) .ch-michelin #dp-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg) brightness(.95); }
.r-chips { display:flex; flex-wrap:wrap; gap:0 22px; } .r-chips .dp-chips { flex:0 0 auto; }
.r-pin { box-sizing:border-box; display:grid; place-items:center; border-radius:50%; border:2px solid #fff; background:var(--k); color:#fff; font:700 12px/1 Inter,system-ui,sans-serif; box-shadow:0 1px 4px rgba(0,0,0,.45); }
.r-pin.bib { --k:var(--r-bib); } .r-pin.branch { background:#fff; color:var(--r-bib); border-color:var(--r-bib); }
.r-pin.past { --k:var(--r-past); }
.r-pin.starred { --k:var(--r-starred); } .r-pin.famous { --k:var(--r-famous); }
.r-you { box-sizing:border-box; border-radius:50%; border:3px solid #fff; background:#111; box-shadow:0 0 0 5px rgba(17,17,17,.28); }
.r-list { list-style:none; margin:0; padding:0; display:grid; gap:10px; grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); }
.r-list li { display:flex; flex-direction:column; gap:3px; padding:12px 14px; background:var(--c-surface); color:var(--c-fg); border:1px solid var(--c-border); border-left:4px solid var(--k); border-radius:12px; }
.r-list li.bib { --k:var(--r-bib); --t:var(--r-bib-t); } .r-list li.branch { border-left-style:dashed; }
.r-list li.past { --k:var(--r-past); --t:var(--r-past-t); }
.r-list li.starred { --k:var(--r-starred); --t:var(--r-starred-t); } .r-list li.famous { --k:var(--r-famous); --t:var(--r-famous-t); }
.r-list .r-top { display:flex; justify-content:space-between; gap:10px; font-size:12.5px; font-weight:700; color:var(--t); }
.r-list .r-mi { color:var(--c-fg); white-space:nowrap; }
.r-list h3 { margin:0; font-size:16.5px; line-height:1.25; }
.r-list p { margin:0; font-size:13.5px; color:var(--c-muted); }
.r-do { display:flex; flex-wrap:wrap; gap:0 18px; margin-top:2px; }
.r-do a, .r-do button, .r-pop a { display:inline-flex; align-items:center; min-height:36px; padding:0; border:0; background:none; color:var(--c-fg); font:inherit; font-size:13.5px; font-weight:600; text-decoration:underline; text-underline-offset:3px; cursor:pointer; }
.r-pop a { color:#175eb3; } .r-pop b { display:block; font-size:15px; }
.r-src { margin:28px 0 0; color:var(--c-muted); font-size:13.5px; line-height:1.55; max-width:78ch; } .r-src a { color:inherit; }
@media (max-width:760px) { .ch-michelin .dp-map { height:380px; }
  /* one row to swipe, so the map isn't pushed off the screen */
  .r-chips { flex-wrap:nowrap; gap:18px; overflow-x:auto; scrollbar-width:none; margin-right:-14px; } .r-chips .dp-chips { overflow:visible; margin-right:0; padding-right:0; } .r-chips .dp-chips:last-child { padding-right:14px; }
  .ch-michelin .ch-hero-inner { padding-bottom:18px; } .r-list { grid-template-columns:minmax(0,1fr); } .r-do a, .r-do button { min-height:44px; } }
"""

JS = near_words.add_to(r"""<script>
(function(){
var root=document.getElementById('r-lists'), q=document.getElementById('r-find'), note=document.getElementById('dp-note'), here=document.getElementById('dp-near'), box=document.getElementById('dp-map');
var items=[].slice.call(root.querySelectorAll('li')), secs=[].slice.call(root.querySelectorAll('.dp-sec')), pick={stars:'',city:''}, kinds={bib:true,past:true}, near=null, map=null, pins=null, you=null;
var nearSec=document.createElement('section'); nearSec.className='dp-sec'; nearSec.hidden=true; nearSec.innerHTML='<h2>Closest to you</h2><ul class="r-list"></ul>'; root.insertBefore(nearSec,root.firstChild);
function plain(s){return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f'’.]/g,'');}
items.forEach(function(li){li._home=li.parentNode; li._t=plain(li.querySelector('h3').textContent+' '+li.querySelector('p').textContent+' '+li.querySelector('.r-top').textContent); li._ll=li.getAttribute('data-ll').split(',').map(Number);});
function far(mi){return mi<.1?Math.max(50,Math.round(mi*5280/50)*50)+' ft':mi.toFixed(mi<10?1:0)+' mi';}
function apply(fit){
  var words=plain(q.value).split(/\s+/).filter(Boolean), n=0;
  var any=Object.keys(kinds).some(function(k){return kinds[k];});   // none on: every kind
  items.forEach(function(li){
    var kind=li.getAttribute('data-kind');
    li._ok=words.every(function(w,i){return li._t.indexOf(w)>=0||nearWord(li._w=li._w||flatWords(li._t),w,i,words);})&&(!any||kinds[kind])&&(!pick.stars||kind!=='starred'||li.getAttribute('data-stars')===pick.stars)&&(!pick.city||li.getAttribute('data-city')===pick.city);
    li.hidden=!li._ok; if(li._ok) n++; li.querySelector('.r-mi').textContent=near?far(li._mi)+' away':'';});
  var order=near?items.slice().sort(function(a,b){return a._mi-b._mi;}):items;
  order.forEach(function(li){(near?nearSec.lastChild:li._home).appendChild(li);});
  nearSec.hidden=!near||!n; secs.forEach(function(s){s.hidden=!!near||![].some.call(s.querySelectorAll('li'),function(li){return li._ok;});});
  note.textContent=!n?'No restaurant matches. Try fewer letters or turn off a button.':words.length||!kinds.bib||!kinds.past||kinds.starred||kinds.famous||pick.city||near?n+(n===1?' restaurant':' restaurants')+(near?', closest first':''):'';
  draw(fit);
}
// The map is there from the start. Pins say B or their number of stars, so the kinds don't rely on color.
function start(){
  if(!window.L){box.hidden=true; return;}
  map=L.map(box,{scrollWheelZoom:false}).setView([40.735,-73.98],13);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
  pins=L.layerGroup().addTo(map);
  var at={};   // several in one building (Per Se and Masa): their pins stand side by side
  items.forEach(function(li){
    var spot=li._ll.map(function(x){return x.toFixed(4);}).join(), n=at[spot]=(at[spot]||0)+1, kind=li.getAttribute('data-kind'), branch=li.classList.contains('branch'), s=kind==='bib'||kind==='past'?'B':li.getAttribute('data-stars'), w=kind==='famous'?18:24, d=document.createElement('div'), go=li.querySelector('a').cloneNode(true), b=document.createElement('b'), l1=document.createElement('div'), l2=document.createElement('div');
    d.className='r-pop'; b.textContent=li.querySelector('h3').textContent; l1.textContent=li.querySelector('.r-top span').textContent; l2.textContent=[].map.call(li.querySelectorAll('p'),function(x){return x.textContent;}).join('. '); [b,l1,l2,go].forEach(function(x){d.appendChild(x);});
    li._pin=L.marker(li._ll,{icon:L.divIcon({className:'',html:'<div class="r-pin '+kind+(branch?' branch':'')+'" style="width:'+w+'px;height:'+w+'px">'+s+'</div>',iconSize:[w,w],iconAnchor:[w/2-(n-1)*20,w/2],popupAnchor:[(n-1)*20,-w/2]}),title:b.textContent,alt:b.textContent+', '+l1.textContent,zIndexOffset:kind==='famous'?0:kind==='past'?300:branch?400:500}).bindPopup(d,{maxWidth:230,autoPanPaddingTopLeft:[56,12],autoPanPaddingBottomRight:[12,12]});
  });
}
function draw(fit){
  if(!map) return;
  pins.clearLayers(); var pts=[]; items.forEach(function(li){if(li._ok){pins.addLayer(li._pin); pts.push(li._ll);}});
  if(you){you.remove(); you=null;}
  if(near) you=L.marker(near,{icon:L.divIcon({className:'',html:'<div class="r-you" style="width:20px;height:20px"></div>',iconSize:[20,20],iconAnchor:[10,10]}),zIndexOffset:1000,alt:'You',title:'You'}).bindPopup('You').addTo(map);
  if(!fit||!pts.length) return;
  if(near){var c=items.filter(function(li){return li._ok;}).sort(function(a,b){return a._mi-b._mi;}).slice(0,6).map(function(li){return li._ll;}); map.fitBounds(c.concat([near]),{padding:[40,40],maxZoom:16});}
  else map.fitBounds(pts,{padding:[30,30],maxZoom:15});
}
q.addEventListener('input',function(){apply(true);});
document.querySelectorAll('.dp-chips .ch-qk').forEach(function(b){b.addEventListener('click',function(){
  var k=b.getAttribute('data-dk'), v=b.getAttribute('data-v'); if(k==='kind') kinds[v]=!kinds[v]; else pick[k]=pick[k]===v?'':v;
  if(k==='stars'&&pick.stars) kinds={starred:true}; if(!kinds.starred) pick.stars='';
  document.querySelectorAll('.dp-chips .ch-qk').forEach(function(x){var xk=x.getAttribute('data-dk'), xv=x.getAttribute('data-v'); x.setAttribute('aria-pressed',(xk==='kind'?kinds[xv]:pick[xk]===xv)?'true':'false');});
  apply(true);});});
root.addEventListener('click',function(ev){
  var b=ev.target.closest('button[data-show]'); if(!b||!map) return; var li=b.closest('li');
  map.setView(li._ll,16); li._pin.openPopup(); box.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});});
here.addEventListener('click',function(){
  if(near){near=null; here.setAttribute('aria-pressed','false'); apply(true); return;}
  if(!navigator.geolocation){note.textContent='This browser can\'t share a location.'; return;}
  note.textContent='Finding you…';
  navigator.geolocation.getCurrentPosition(function(p){   // worked out here; the location never leaves the page
    var la=p.coords.latitude, lo=p.coords.longitude, best=1e9;
    items.forEach(function(li){var y=(li._ll[0]-la)*69, x=(li._ll[1]-lo)*52.4; li._mi=Math.sqrt(x*x+y*y); best=Math.min(best,li._mi);});
    if(best>12){note.textContent='You look to be outside the five boroughs.'; return;}
    near=[la,lo]; here.setAttribute('aria-pressed','true'); apply(true);
  },function(){note.textContent='No location. Type a neighborhood in the box instead.';},{maximumAge:600000,timeout:10000});
});
start(); apply(false);
})();
</script>""")


def load(path=FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _top(r, guide, kind):
    if kind == "past":
        return f"Had a Bib Gourmand in {r['year']}"
    if r.get("stars"):
        return f"{r['stars']} Michelin star{'' if r['stars'] == 1 else 's'}"
    if r.get("of"):
        return "Another location"
    if r.get("year"):
        return f"Bib Gourmand {r['year']}" if r["year"] == guide else f"Bib Gourmand in the {r['year']} guide"
    return "Famous spot"


def with_branches(bib):
    """Every Bib Gourmand followed by its other locations, each a place of its own with "of": where the award is."""
    out = []
    for r in bib:
        out.append(r)
        out += [{**r, **b, "of": f"{r['addr']}, {r['area']}"} for b in r.get("branches", ())]
    return out


def maps_url(r):
    """A Google Maps search for the place: directions, hours and today's reviews."""
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{r['name']}, {r['addr']}, New York")


def _item(r, guide, kind):
    line = " · ".join(x for x in (r.get("food"), r["area"], r["addr"]) if x)
    award = f'<p>The Bib Gourmand is for the one at {escape(r["of"])}.</p>' if r.get("of") else ""
    return (f'<li class="{kind}{" branch" if r.get("of") else ""}" data-kind="{kind}" data-stars="{r.get("stars") or ""}" data-city="{r["boro"]}" data-ll="{r["ll"][0]:.5f},{r["ll"][1]:.5f}">'
            f'<div class="r-top"><span>{_top(r, guide, kind)}</span><span class="r-mi"></span></div><h3>{escape(r["name"])}</h3><p>{escape(line)}</p>{award}'
            f'<div class="r-do"><button type="button" data-show aria-label="Show {escape(r["name"])}, {escape(r["addr"])}, on the map">Show on map</button>'
            f'<a href="{escape(maps_url(r))}" target="_blank" rel="noopener" aria-label="{escape(r["name"])}, {escape(r["addr"])}, on Google Maps">Reviews and directions ↗</a></div></li>')


def body_html(data):
    guide = data["guide"]
    bib, past, starred, famous = with_branches(data["bib"]), data["past"], data["starred"], data["famous"]
    current, branches = sum(r["year"] == guide for r in data["bib"]), len(bib) - len(data["bib"])
    groups = [("bib", f"Bib Gourmand in {guide}", [r for r in bib if r["year"] == guide]), ("bib", f"Bib Gourmand in {guide - 1}", [r for r in bib if r["year"] != guide]),
              ("past", "Past Bib Gourmands", past)]
    groups += [("starred", _STARS[n], [r for r in starred if r["stars"] == n]) for n in (3, 2, 1)] + [("famous", "Famous spots", famous)]
    sections = "".join(f'<section class="dp-sec"><h2>{label} <span>{len(rs)} place{"" if len(rs) == 1 else "s"}</span></h2>'
                       f'<ul class="r-list">{"".join(_item(r, guide, kind) for r in sorted(rs, key=lambda r: r["name"].lower().removeprefix("the ")))}</ul></section>'
                       for kind, label, rs in groups if rs)
    used = {r["boro"] for r in bib + past + starred + famous}

    def chips(key, pairs, label):
        return (f'<div class="dp-chips" role="group" aria-label="{label}">' + "".join(
            f'<button type="button" class="ch-qk" data-dk="{key}" data-v="{k}" aria-pressed="{str(k in ("bib", "past")).lower()}">{escape(lbl)}</button>' for k, lbl in pairs) + "</div>")

    kinds = chips("kind", [("bib", "Bib Gourmand"), ("past", "Past Bib Gourmand"), ("starred", "Michelin stars"), ("famous", "Famous spots")], "Kind")
    month = date.fromisoformat(data["readers_month"] + "-01")
    return f"""<section class="ch-hero"><div class="ch-hero-inner">
  <div class="ch-hero-top"><h1>Bib Gourmands Near You in NYC</h1><p class="ch-sub">Michelin's picks for good food at a good price, past and present, with their other locations in the city. Tap Near me to see what's closest.</p>
  <div class="ch-stats"><span><strong>{current}</strong> in the {guide} guide</span><span><strong>{len(data["bib"]) - current}</strong> from the {guide - 1} guide</span><span><strong>{branches}</strong> other locations</span></div></div>
</div></section>
<div class="dp-wrap">
  <div class="dp-bar">
    <input class="v-find" id="r-find" type="search" placeholder="Name, food or neighborhood" aria-label="Find a restaurant">
    <button type="button" class="ch-qk" id="dp-near" aria-pressed="false">Near me</button>
  </div>
  <div class="r-chips">{kinds}
  {chips("stars", [("3", "3 stars"), ("2", "2 stars"), ("1", "1 star")], "Michelin stars")}
  {chips("city", [b for b in BOROUGHS if b[0] in used], "Borough")}</div>
  <p class="dp-note" id="dp-note" role="status"></p>
  <div class="dp-map" id="dp-map" role="region" aria-label="Map of the restaurants"></div>
  <div id="r-lists">{sections}</div>
  <p class="r-src"><b>Bib Gourmand</b> places marked {guide} are in the newest guide, by news reports. The others were on the {guide - 1} list, by way of <a href="https://github.com/ngshiheng/michelin-my-maps">michelin-my-maps</a>; most still have the award, but a few lost it in {guide}. An outlined B is another location of the same restaurant, which doesn't hold the award itself. <b>Past Bib Gourmands</b> had the award in the year shown and have since lost it.
  <b>Stars</b> are from the {guide} guide, by way of Wikipedia's <a href="https://en.wikipedia.org/wiki/List_of_Michelin-starred_restaurants_in_New_York_City">list of starred restaurants</a> (<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA</a>). <b>Famous spots</b> are restaurants whose own Wikipedia page had {data["min_readers"]:,} or more readers in {month:%B %Y}.
  Checked {date.fromisoformat(data["checked"]):%B %-d, %Y}. We aren't connected with Michelin. Places close and move, so check before a special trip.</p>
</div>
{JS}"""


def render(site_url=None, data=None):
    import seo
    import venue_pages

    site_url = site_url or seo.get_site_url()
    data = data or load()
    title = "Bib Gourmands Near You in NYC, on a Map"
    meta = seo.build_seo_meta_tags(title, "Michelin Bib Gourmand restaurants in New York City and their other locations on one map, closest to you first.",
                                   f"{SLUG}/", site_url=site_url, noindex=True)
    page = venue_pages._shell(meta, [venue_pages._crumbs(site_url, ("Bib Gourmands", f"{SLUG}/"))], body_html(data), "", "../", directory=SLUG)
    return page.replace("</style>\n</head>", CSS + "</style>\n</head>", 1)
