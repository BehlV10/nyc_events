"""/michelin/: NYC's Michelin Bib Gourmands, Michelin-starred restaurants, past Bibs and stars, and iconic spots on an interactive map.

Linked from the More menu and included in the sitemap. The list is michelin.json, enriched offline via
scripts/enrich_michelin.py; nothing is fetched when the site is built.
- "bib": "year" is the latest guide a place is known to be in. For 2026 that's the list of 76 in the five boroughs at
  aroundtheglass.com/world/michelin-star-restaurants-new-york (December 20, 2026), which has all 42 that Resy, Eater and PIX11
  named. Michelin counts 78 for New York, which may include Westchester. Names, food and addresses are from
  github.com/ngshiheng/michelin-my-maps, whose last list (December 2, 2026) is from before the new guide: check against its
  next one. Only facts are kept from it, no text or photos. It's gathered from guide.michelin.com, whose terms forbid
  copying; the site's owner chose to use it.
  "branches" are the same restaurant's other addresses in the city, which don't hold the award themselves.
- "past": had a Bib Gourmand in the guides in "years" (2021 on; "year" is the last) and had lost it by December 2026. The
  years are from the monthly snapshots in michelin-my-maps' git history. Places that lose it in a new guide move here from "bib".
- "past_starred": the same for stars, with the years from the Wikipedia list below. "stars" is what they had.
  Both keep only places that look open: Michelin still listed them on December 2, 2026, or the city inspected them under
  the same name in 2026. A famous spot that once had an award is here, not in "famous", and keeps its "readers".
- "starred": Wikipedia's "List of Michelin-starred restaurants in New York City" (CC BY-SA), the five boroughs only.
- "famous": restaurants whose own Wikipedia article had at least "min_readers" readers (not bots) in "readers_month", from
  dumps.wikimedia.org/other/pageview_complete/monthly. Google and Yelp review counts can't be stored under their terms,
  so every card and map pin links straight to Google Maps for live ratings, reviews, photos, and directions.
- "book": the booking page for that address, kept by hand (December 31, 2026) from the restaurants' own websites, Resy's guide to
  the 2026 awards (blog.resy.com/2026/12/nyc-michelin-2026) and the booking sites. A branch has its own. A place without one has no
  Reserve button; its Google Maps link is the main one. Resy, OpenTable and Tock block scripts, so check these by hand when a place changes its booking site.
- "blurb", "good" and "price" are kept by hand. The blurb is our own line on what to order. "good" is who it suits (_GOOD), our
  judgment. "price" is 1 to 4: Michelin's $ to $$$$, or our estimate for "famous". Danji has none.
- near.json (write_near) is what's on within a short walk of each place in the evening, for the cards and map pins. event_pages.py
  shows the reverse, "Eat nearby", from eat_near.
- "Been" and "Want to go" are kept in the browser (localStorage 'nyc_michelin') by code(r), which must stay the same for a place, so
  renaming one drops it from people's lists. A shared link holds the codes after the #, which browsers don't send.
- Enriched open data: NYC DOHMH restaurant inspection grades (data.cityofnewyork.us, 43nn-pn8j) with phone numbers,
  websites and founding years (Wikidata, a few websites from OpenStreetMap), MTA nearest subway stations
  (nyc_subway.json), and NYC 2020 Neighborhood Tabulation Area polygons (nyc_neighborhoods.json).
A new guide comes out once a year (the 2026 one on December 14, 2026): update "guide", "checked" and the lists.
"""
import hashlib
import json
import math
import os
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache
from html import escape
from urllib.parse import quote, quote_plus, urlparse

import near_words

SLUG = "michelin"
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "michelin.json")
_HOODS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nyc_neighborhoods.json")
BOROUGHS = (("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("queens", "Queens"), ("bronx", "The Bronx"), ("staten_island", "Staten Island"))
_STARS = {3: "Three stars", 2: "Two stars", 1: "One star"}

_GOOD = {"date": "a date", "group": "a group", "solo": "eating alone", "quick": "a quick bite", "veg": "vegetarians"}
NEAR_MILES = 0.5   # an event this close to a restaurant is "a short walk"

_CUISINE_BUCKETS = (
    ("american", "American", r"\b(american|diner|burger|barbecue|hot dog|tavern|bar)\b"),
    ("chinese", "Chinese", r"\b(chinese|cantonese|sichuan|shanghai|dim sum|dry pot|taiwanese|dumpling)\b"),
    ("contemporary", "Contemporary", r"\bcontemporary\b"),
    ("french", "French", r"\b(french|alsatian)\b"),
    ("indian", "Indian & South Asian", r"\b(indian|sri lankan)\b"),
    ("italian", "Italian & Pizza", r"\b(italian|sicilian|pizza)\b"),
    ("japanese", "Japanese", r"\b(japanese|sushi|ramen|soba|omakase|tempura|hand roll)\b"),
    ("jewish", "Jewish & Deli", r"\b(jewish|deli|appetizing|bagel)\b"),
    ("korean", "Korean", r"\bkorean\b"),
    ("mediterranean", "Mediterranean & Middle Eastern", r"\b(mediterranean|lebanese|israeli|palestinian|middle eastern|yemeni|greek|georgian)\b"),
    ("mexican", "Mexican & Latin", r"\b(mexican|tacos|tex-mex|peruvian|spanish|portuguese)\b"),
    ("seafood", "Seafood", r"\bseafood\b"),
    ("steakhouse", "Steakhouse", r"\bsteakhouse\b"),
    ("thai", "Thai & Southeast Asian", r"\b(thai|vietnamese|burmese|cambodian|malaysian)\b"),
    ("veg", "Vegetarian & Vegan", r"\b(vegetarian|vegan)\b"),
)

CSS = """
body.ch-michelin { --r-bib:#0b7a45; --r-bib-t:#5fd39a; --r-past:#9a5200; --r-past-t:#f0b26a; --r-paststar:#7b3fa0; --r-paststar-t:#d3a4f0; --r-starred:#c8193c; --r-famous:#1b3fae; --r-starred-t:#ff8098; --r-famous-t:#7ab5ff; --r-area-stroke:#5fd39a; }
html[data-theme="light"] body.ch-michelin { --r-bib-t:#08683a; --r-past-t:#854600; --r-paststar-t:#6a2f8c; --r-starred-t:#b01533; --r-famous-t:#175eb3; --r-area-stroke:#0b7a45; }
.ch-michelin .dp-map-shell { position:relative; margin:0; }
.ch-michelin .dp-map { height:480px; margin:0; }
.ch-michelin .r-split { margin-top:10px; }
.ch-michelin .r-map-pane { margin-bottom:8px; }
.ch-michelin .r-area-hud { position:absolute; top:12px; right:12px; z-index:450; display:flex; align-items:center; flex-wrap:wrap; gap:8px; max-width:calc(100% - 70px);
  padding:8px 12px; border-radius:10px; background:rgba(15,18,26,.92); color:#fff; border:1px solid rgba(255,255,255,.16);
  font-size:13px; box-shadow:0 6px 20px rgba(0,0,0,.35); }
html[data-theme="light"] .ch-michelin .r-area-hud { background:rgba(255,255,255,.95); color:#111; border-color:rgba(0,0,0,.14); box-shadow:0 6px 20px rgba(0,0,0,.12); }
.ch-michelin .r-area-hud[hidden] { display:none; }
.ch-michelin .r-area-hud b { font-size:13.5px; }
.ch-michelin .r-area-hud .r-hud-cnt { opacity:.8; font-size:12.5px; }
.ch-michelin .r-area-hud a, .ch-michelin .r-area-hud button { font:inherit; font-size:12.5px; font-weight:600; border:0; background:none; padding:2px 6px; border-radius:6px; cursor:pointer; color:var(--r-bib-t); text-decoration:none; }
.ch-michelin .r-area-hud button.r-hud-x { color:inherit; opacity:.75; padding:2px 5px; }
.ch-michelin .r-area-hud a:hover, .ch-michelin .r-area-hud button:hover { background:rgba(128,128,128,.18); }
.ch-michelin .r-map-legend { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px 16px; margin:8px 0 4px; font-size:12.5px; color:var(--c-muted); }
.ch-michelin .r-map-legend-items { display:flex; flex-wrap:wrap; align-items:center; gap:6px 14px; }
.ch-michelin .r-leg { display:inline-flex; align-items:center; gap:5px; }
.ch-michelin .r-leg i { display:inline-grid; place-items:center; width:16px; height:16px; border-radius:50%; font:700 10px/1 Inter,system-ui,sans-serif; font-style:normal; color:#fff; border:1.5px solid #fff; }
.ch-michelin .r-leg i.bib { background:var(--r-bib); }
.ch-michelin .r-leg i.branch { background:#fff; color:var(--r-bib); border-color:var(--r-bib); }
.ch-michelin .r-leg i.past { background:var(--r-past); }
.ch-michelin .r-leg i.starred { background:var(--r-starred); }
.ch-michelin .r-leg i.paststar { background:var(--r-paststar); }
.ch-michelin .r-leg i.famous { background:var(--r-famous); }
.ch-michelin .ch-qk[data-dk="kind"] { display:inline-flex; align-items:center; gap:7px; }
.ch-michelin .ch-qk[data-dk="kind"]::before { content:""; width:11px; height:11px; border-radius:50%; background:var(--k); border:1.5px solid #fff; }
.ch-michelin .ch-qk[data-v="bib"] { --k:var(--r-bib); } .ch-michelin .ch-qk[data-v="past"] { --k:var(--r-past); } .ch-michelin .ch-qk[data-v="starred"] { --k:var(--r-starred); } .ch-michelin .ch-qk[data-v="paststar"] { --k:var(--r-paststar); } .ch-michelin .ch-qk[data-v="famous"] { --k:var(--r-famous); }
.ch-michelin .ch-qk[data-dk="kind"][aria-pressed="true"] { background:var(--k); border-color:var(--k); color:#fff; }
html:not([data-theme="light"]) .ch-michelin #dp-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg) brightness(.95); }
.r-selects { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.r-sel { min-height:40px; padding:6px 10px; border-radius:10px; border:1px solid var(--c-border); background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:13.5px; cursor:pointer; max-width:100%; }
.r-chips { display:flex; flex-wrap:wrap; gap:0 20px; } .r-chips .dp-chips { flex:0 0 auto; }
.r-pin { box-sizing:border-box; display:grid; place-items:center; border-radius:50%; border:2px solid #fff; background:var(--k); color:#fff; font:700 11.5px/1 Inter,system-ui,sans-serif; box-shadow:0 2px 6px rgba(0,0,0,.45); transition:transform .12s ease, box-shadow .12s ease; }
.r-pin:hover, .r-pin.r-pin-hi { transform:scale(1.32); box-shadow:0 0 0 4px rgba(255,255,255,.45), 0 4px 12px rgba(0,0,0,.6); }
.r-pin.bib { --k:var(--r-bib); } .r-pin.branch { background:#fff; color:var(--r-bib); border-color:var(--r-bib); }
.r-pin.past { --k:var(--r-past); } .r-pin.paststar { --k:var(--r-paststar); }
.r-pin.starred { --k:var(--r-starred); } .r-pin.famous { --k:var(--r-famous); }
.r-you { box-sizing:border-box; border-radius:50%; border:3px solid #fff; background:#111; box-shadow:0 0 0 5px rgba(17,17,17,.28); }
.r-area-tip { font:600 12px/1.25 Inter,system-ui,sans-serif; padding:4px 8px; border-radius:6px; border:1px solid rgba(0,0,0,.15); box-shadow:0 2px 8px rgba(0,0,0,.2); }
.r-list { list-style:none; margin:0; padding:0; display:grid; gap:12px; grid-template-columns:repeat(auto-fill, minmax(300px, 1fr)); }
.r-list li { display:flex; flex-direction:column; gap:5px; padding:14px 16px; background:var(--c-surface); color:var(--c-fg); border:1px solid var(--c-border); border-radius:14px; transition:transform .14s ease, border-color .14s ease, box-shadow .14s ease; }
.r-list li:hover { border-color:var(--k); }
.r-list li.bib { --k:var(--r-bib); --t:var(--r-bib-t); }
.r-list li.past { --k:var(--r-past); --t:var(--r-past-t); }
.r-list li.paststar { --k:var(--r-paststar); --t:var(--r-paststar-t); }
.r-list li.starred { --k:var(--r-starred); --t:var(--r-starred-t); } .r-list li.famous { --k:var(--r-famous); --t:var(--r-famous-t); }
.r-list .r-top { display:flex; justify-content:space-between; align-items:center; gap:8px; font-size:12.5px; font-weight:700; color:var(--t); }
.r-top-right { display:inline-flex; align-items:center; gap:6px; flex-shrink:0; }
.r-grade { display:inline-flex; align-items:center; justify-content:center; padding:1px 6px; border-radius:5px; font-size:12px; font-weight:800; letter-spacing:.02em; border:1px solid currentColor; }
.r-grade-A { color:#22c55e; background:rgba(34,197,94,.12); }
.r-grade-B { color:#38bdf8; background:rgba(56,189,248,.12); }
.r-grade-C { color:#f59e0b; background:rgba(245,158,11,.12); }
html[data-theme="light"] .r-grade-A { color:#15803d; background:rgba(21,128,61,.10); }
html[data-theme="light"] .r-grade-B { color:#0369a1; background:rgba(3,105,161,.10); }
html[data-theme="light"] .r-grade-C { color:#b45309; background:rgba(180,83,9,.10); }
.r-list .r-mi { color:var(--c-fg); white-space:nowrap; font-size:12px; }
.r-list h3 { margin:0; font-size:17px; line-height:1.25; }
.r-list p { margin:0; font-size:13.5px; color:var(--c-muted); line-height:1.4; }
.r-list p.r-blurb { color:var(--c-fg); opacity:.88; font-size:13px; line-height:1.45; margin-top:2px; }
.r-sub { display:flex; align-items:center; flex-wrap:wrap; gap:4px 6px; font-size:12.5px; color:var(--c-muted); margin-top:2px; }
.r-mta { display:inline-grid; place-items:center; width:18px; height:18px; border-radius:50%; font:700 12px/1 Inter,system-ui,sans-serif; flex-shrink:0; }
.r-details { font-size:12.5px; color:var(--c-muted); display:flex; flex-wrap:wrap; gap:4px 12px; }
.r-do { display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; margin-top:auto; padding-top:7px; border-top:1px solid var(--c-border); }
.r-do a, .r-do button { display:inline-flex; align-items:center; gap:4px; min-height:34px; padding:0; border:0; background:none; color:var(--c-fg); font:inherit; font-size:13px; font-weight:600; text-decoration:underline; text-underline-offset:3px; cursor:pointer; }
.r-do a.r-res { padding:5px 14px; min-height:36px; border-radius:8px; text-decoration:none; background:rgba(11,122,69,.16); color:var(--r-bib-t); border:1px solid rgba(95,211,154,.30); }
html[data-theme="light"] .r-do a.r-res { background:rgba(11,122,69,.09); color:#08683a; border-color:rgba(11,122,69,.26); }
.r-do a.r-res:hover { background:rgba(11,122,69,.26); }
.r-good b { color:var(--c-fg); }
.r-mark { display:inline-flex; gap:2px; }
.r-mark button { display:inline-grid; place-items:center; width:36px; height:36px; padding:0; border:0; border-radius:50%; background:none; color:var(--c-muted); font-size:20px; line-height:1; cursor:pointer; }
.r-mark button:hover { background:var(--c-border); }
.r-mark button[aria-pressed="true"] { color:var(--gold,#ffd866); } html[data-theme="light"] .r-mark button[aria-pressed="true"] { color:#92400e; }
.r-list .r-top .r-mark { margin:-8px -8px -8px 0; }
.r-more { flex:1 1 0; min-width:56px; font-size:13px; } .r-more[open] { flex-basis:100%; order:9; }
.r-more summary { display:inline-flex; align-items:center; min-height:34px; cursor:pointer; color:var(--c-muted); font-weight:600; list-style:none; } .r-more summary::-webkit-details-marker { display:none; }
.r-more summary::after { content:"▾"; margin-left:4px; } .r-more[open] summary::after { content:"▴"; }
.r-more div { display:flex; flex-wrap:wrap; align-items:center; gap:2px 16px; }
.r-fold { display:grid; grid-template-columns:minmax(0,1fr); gap:10px; margin-top:10px; } .r-fold[hidden] { display:none; } .r-fold .r-chips { flex-wrap:wrap; align-items:center; }
.r-mine button { display:inline-flex; align-items:center; gap:6px; min-height:36px; padding:0 13px; border:1px solid var(--c-border); border-radius:999px; background:none; color:var(--c-fg); font:inherit; font-size:13px; font-weight:600; cursor:pointer; }
.r-mine button[aria-pressed="true"] { border-color:var(--gold,#ffd866); color:var(--gold,#ffd866); } html[data-theme="light"] .r-mine button[aria-pressed="true"] { border-color:#92400e; color:#92400e; }
.r-mine a { display:inline-flex; align-items:center; min-height:42px; color:var(--c-fg); font-size:13px; font-weight:600; }
.r-mine { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin:10px 0; } .r-mine p { margin:0 6px 0 0; font-size:13.5px; color:var(--c-muted); } .r-mine [hidden] { display:none; }
.r-ev { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:2px 12px; align-items:center; margin-top:8px; font-size:13px; } .r-ev b { grid-column:1/-1; font-size:12.5px; color:var(--c-muted); }
.r-ev p, .r-list .r-ev p { margin:0; color:var(--c-fg); font-size:13px; line-height:1.35; overflow-wrap:anywhere; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
.r-ev a { display:inline-flex; align-items:center; min-height:34px; padding:0 12px; border:1px solid var(--c-border); border-radius:999px; color:var(--c-fg); font-weight:600; text-decoration:none; white-space:nowrap; } .r-ev a:hover { border-color:var(--c-accent); }
.r-ev small { display:block; font-size:12px; color:var(--c-muted); }
.r-pop .r-ev b, .r-pop .r-ev small { color:#444; } .r-pop .r-ev b { font-size:12.5px; margin:0; } .r-pop .r-ev p { margin:0; color:#1d2129; font-size:12.5px; } .r-pop .r-ev a { border-color:#b9bfcc; color:#175eb3; text-decoration:none; }
.r-pop .r-mark button { color:#555; } .r-pop .r-mark button[aria-pressed="true"], html[data-theme="light"] .r-pop .r-mark button[aria-pressed="true"] { color:#92400e; }
.r-pop .r-pop-links { align-items:center; }
.r-pop .r-pop-k { display:flex; align-items:center; justify-content:space-between; margin:-8px 4px -4px 0; }
.r-pop a.r-pop-res { padding:7px 12px; border-radius:8px; background:#0b7a45; color:#fff; text-decoration:none; }
.r-pin.r-want { box-shadow:0 0 0 3px #ffd866; } .r-pin.r-been { opacity:.6; }
.r-list li:target { outline:2px solid var(--k); outline-offset:2px; }
.r-pop { font-size:13px; line-height:1.4; color:#111; }
.r-pop b { display:block; font-size:15px; margin-bottom:2px; }
.r-pop .r-pop-k { font-size:12px; font-weight:700; color:#0b7a45; margin-bottom:3px; }
.r-pop .r-pop-meta { color:#444; font-size:12.5px; margin:3px 0; }
.r-pop .r-pop-sub { display:flex; align-items:center; flex-wrap:wrap; gap:4px; margin:4px 0; font-size:12px; color:#333; }
.r-pop .r-pop-blurb { font-size:12px; color:#333; margin:4px 0; }
.r-pop .r-pop-links { display:flex; flex-wrap:wrap; gap:8px; margin-top:6px; padding-top:5px; border-top:1px solid #e5e7eb; }
.r-pop a { color:#175eb3; font-weight:600; text-decoration:underline; text-underline-offset:2px; }
.r-src { margin:28px 0 0; color:var(--c-muted); font-size:13.5px; line-height:1.55; max-width:82ch; } .r-src a { color:inherit; }
@media (min-width:1080px) {
  .ch-michelin .dp-wrap { max-width:1440px; }
  .ch-michelin .r-split { display:grid; grid-template-columns:minmax(0,1fr) minmax(420px,46%); gap:22px; align-items:start; }
  .ch-michelin #r-lists { order:1; min-width:0; }
  .ch-michelin #r-lists > .dp-sec:first-of-type h2, .ch-michelin #r-lists > .dp-sec:not([hidden]) ~ .dp-sec:first-of-type h2 { margin-top:4px; }
  .ch-michelin .r-map-pane { order:2; position:sticky; top:72px; margin-bottom:0; }
  .ch-michelin .dp-map { height:calc(100vh - 150px); min-height:480px; max-height:760px; }
  .r-list { grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); }
}
@media (prefers-reduced-motion:reduce) { .r-list li, .r-list li:hover, .r-pin, .r-pin:hover, .r-pin.r-pin-hi { transition:none; transform:none; } }
@media (max-width:760px) {
  .ch-michelin .dp-map { height:380px; }
  .r-open .r-area-hud { display:none; }   /* a pin's box needs the room */
  .ch-michelin .r-area-hud { top:8px; right:8px; left:52px; max-width:none; padding:6px 10px; font-size:12px; }
  /* one row to swipe, so the map isn't pushed off the screen */
  .r-chips { flex-wrap:nowrap; gap:18px; overflow-x:auto; scrollbar-width:none; margin-right:-14px; }
  .r-chips .dp-chips { overflow:visible; margin-right:0; padding-right:0; }
  .r-chips .dp-chips:last-child { padding-right:14px; }
  .ch-michelin .r-selects { display:grid; grid-template-columns:1fr 1fr; }
  .r-fold .r-chips { overflow:visible; margin-right:0; gap:10px; } .ch-michelin .r-fold .r-chips .dp-chips { flex-wrap:wrap; max-width:100%; margin:0; padding:0; }
  .r-sel { width:100%; max-width:none; min-width:0; min-height:44px; font-size:16px; }   /* under 16px, iPhones zoom the page in on a tap */
  .ch-michelin .ch-hero-inner { padding-bottom:18px; }
  .r-list { grid-template-columns:minmax(0,1fr); }
  .r-do a, .r-do button, .r-more summary, .r-mine button { min-height:42px; }
  .r-mark button { width:42px; height:42px; }
  .r-ev a { min-height:42px; }
  .r-do a.r-res { min-height:42px; }
}
"""

JS = near_words.add_to(r"""<script>
(function(){
var root=document.getElementById('r-lists'), q=document.getElementById('r-find'), note=document.getElementById('dp-note'), here=document.getElementById('dp-near'), box=document.getElementById('dp-map');
var foodSel=document.getElementById('r-food'), areaSel=document.getElementById('r-area'), lineSel=document.getElementById('r-line'), sortSel=document.getElementById('r-sort'), areasBtn=document.getElementById('r-areas-btn');
var hud=document.getElementById('r-area-hud'), fold=document.getElementById('r-fold'), foldBtn=document.getElementById('r-filters');
var areaDataEl=document.getElementById('r-areas-data'), AREAS=areaDataEl?JSON.parse(areaDataEl.textContent):{};
var items=[].slice.call(root.querySelectorAll('li')), secs=[].slice.call(root.querySelectorAll('.dp-sec')), pick={stars:'',city:'',food:'',area:'',line:'',price:'',good:'',list:''}, kinds={bib:true,past:true}, near=null, map=null, pins=null, you=null, areasLayer=null, showAreas=true, activeArea='', areaPolys={}, hiLi=null;
var KIND_COLOR={bib:'#0b7a45',past:'#9a5200',starred:'#c8193c',paststar:'#7b3fa0',famous:'#1b3fae'};
var nearSec=document.createElement('section'); nearSec.className='dp-sec'; nearSec.hidden=true; nearSec.innerHTML='<h2>Closest to you</h2><ul class="r-list"></ul>'; root.insertBefore(nearSec,root.firstChild);
var flatSec=document.createElement('section'); flatSec.className='dp-sec'; flatSec.hidden=true; flatSec.innerHTML='<h2>Matching restaurants</h2><ul class="r-list"></ul>'; root.insertBefore(flatSec,nearSec.nextSibling);
var KEY='nyc_michelin', mine=read(), shared=null, evs=null;
var priceSel=document.getElementById('r-price'), goodSel=document.getElementById('r-good'), panel=document.getElementById('r-mine'), shareBtn=document.getElementById('r-share'), addBtn=document.getElementById('r-add'), allBtn=document.getElementById('r-all');
function read(){var d=null; try{d=JSON.parse(localStorage.getItem(KEY));}catch(e){} d=d||{}; return {been:d.been||{},want:d.want||{}};}
function keep(){try{localStorage.setItem(KEY,JSON.stringify(mine));}catch(e){}}
function markRow(li){
  var row=document.createElement('div'); row.className='r-mark';
  [['want','Want to go','☆','★'],['been','Been','✓','✓']].forEach(function(m){
    var b=document.createElement('button'); b.type='button'; b.textContent=m[2]; b.title=m[1]; b._off=m[2]; b._on=m[3]; b.setAttribute('data-mark',m[0]); b.setAttribute('aria-label',m[1]+': '+li._name); b.setAttribute('aria-pressed','false');
    b.addEventListener('click',function(){   // on the button: Leaflet keeps clicks in a pin's box from the page
      mine=read(); var c=li._code; if(mine[m[0]][c]) delete mine[m[0]][c]; else {mine[m[0]][c]=1; if(m[0]==='been') delete mine.want[c];}
      keep(); if(pick.list&&!shared) apply(false); else marks();
    });
    row.appendChild(b); li._marks.push(b);
  });
  return row;
}
function size(o){return items.filter(function(li){return o[li._code];}).length;}
function marks(){
  var v=shared||mine, nb=size(v.been), nw=size(v.want);
  items.forEach(function(li){
    li._marks.forEach(function(b){var on=!!mine[b.getAttribute('data-mark')][li._code]; b.setAttribute('aria-pressed',on?'true':'false'); b.textContent=on?b._on:b._off;});
    var el=li._pin&&li._pin.getElement&&li._pin.getElement(), dot=el&&el.querySelector('.r-pin');
    if(dot){var been=!!mine.been[li._code]; dot.classList.toggle('r-want',!!mine.want[li._code]); dot.classList.toggle('r-been',been); dot.textContent=been?'✓':li._sign;}
  });
  function of(kind,label){var all=items.filter(function(li){return li.getAttribute('data-kind')===kind&&!li.classList.contains('branch');}); return all.filter(function(li){return v.been[li._code];}).length+' of '+all.length+' '+label;}
  var score=of('bib','Bib Gourmands')+' and '+of('starred','starred restaurants');
  panel.querySelector('p').textContent=shared?'A shared list: been to '+score+'.':nb?'You’ve been to '+score+'.':nw?'Your list. Tap ✓ once you’ve been.':'Tap ☆ to save a place, ✓ if you’ve been.';
  panel.querySelectorAll('[data-list]').forEach(function(b){var k=b.getAttribute('data-list'), n=k==='been'?nb:nw; b.hidden=!n&&pick.list!==k; b.querySelector('span').textContent=n; b.setAttribute('aria-pressed',pick.list===k?'true':'false');});
  shareBtn.hidden=!!shared||!(nb+nw); addBtn.hidden=allBtn.hidden=!shared;
}
function plain(s){return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f'’.]/g,'');}
items.forEach(function(li,idx){
  li._idx=idx; li._home=li.parentNode;
  li._name=li.querySelector('h3').textContent;
  li._area=li.getAttribute('data-area')||'';
  li._areaLabel=li.getAttribute('data-area-label')||li._area;
  li._lines=(li.getAttribute('data-lines')||'').split(' ').filter(Boolean);
  li._t=plain(li.textContent+' '+li._area);
  li._ll=li.getAttribute('data-ll').split(',').map(Number);
  li._code=li.getAttribute('data-code'); li._marks=[]; li.querySelector('.r-top-right').appendChild(markRow(li));   // after _t, so a search doesn't find the buttons' words
});
function far(mi){return mi<.1?Math.max(50,Math.round(mi*5280/50)*50)+' ft':mi.toFixed(mi<10?1:0)+' mi';}
function areaCount(nta){
  var c=0; items.forEach(function(li){if(li._ok&&li._area===nta) c++;}); return c;
}
function updateHud(nta, color){
  if(!hud) return;
  if(!nta||!AREAS[nta]){hud.hidden=true; return;}
  var info=AREAS[nta], c=areaCount(nta), filtered=pick.area===nta;
  hud.innerHTML='';
  var dot=document.createElement('span'); dot.style.cssText='width:10px;height:10px;border-radius:50%;flex-shrink:0;background:'+(color||'#0b7a45');
  var nameEl=document.createElement('b'); nameEl.textContent=info.label||nta;
  var cntEl=document.createElement('span'); cntEl.className='r-hud-cnt'; cntEl.textContent=c+(c===1?' spot':' spots');
  var fBtn=document.createElement('button'); fBtn.type='button'; fBtn.textContent=filtered?'Show all areas':'Filter area';
  fBtn.addEventListener('click',function(){ setAreaFilter(filtered?'':nta); });
  hud.appendChild(dot); hud.appendChild(nameEl); hud.appendChild(cntEl); hud.appendChild(fBtn);
  if(info.slug){
    var ev=document.createElement('a'); ev.href='../neighborhoods/'+info.slug+'/'; ev.textContent='Events nearby';
    hud.appendChild(ev);
  }
  var xBtn=document.createElement('button'); xBtn.type='button'; xBtn.className='r-hud-x'; xBtn.setAttribute('aria-label','Dismiss area badge'); xBtn.textContent='✕';
  xBtn.addEventListener('click',function(){ activeArea=''; if(pick.area) setAreaFilter(''); else {hud.hidden=true; styleAreas();} });
  hud.appendChild(xBtn);
  hud.hidden=false;
}
function setAreaFilter(nta){
  pick.area=nta||'';
  if(areaSel) areaSel.value=pick.area;
  activeArea=pick.area;
  apply(true);
}
function styleAreas(){
  if(!areasLayer) return;
  var isLight=document.documentElement.getAttribute('data-theme')==='light';
  var baseStroke=isLight?'#0b7a45':'#5fd39a';
  Object.keys(areaPolys).forEach(function(nta){
    var p=areaPolys[nta], c=areaCount(nta), on=showAreas&&(c>0||nta===activeArea||nta===pick.area);
    if(!on){ if(areasLayer.hasLayer(p.layer)) areasLayer.removeLayer(p.layer); return; }
    if(!areasLayer.hasLayer(p.layer)) areasLayer.addLayer(p.layer);
    var hi=nta===activeArea||nta===pick.area;
    var stroke=hi?(p.hiColor||baseStroke):baseStroke;
    p.layer.setStyle({
      color:stroke,
      weight:hi?3:1.8,
      opacity:hi?1:.72,
      dashArray:hi?null:'6 4',
      fillColor:stroke,
      fillOpacity:hi?.24:.07
    });
    if(hi&&p.layer.bringToFront) p.layer.bringToFront();
    var info=AREAS[nta];
    p.layer.setTooltipContent((info.label||nta)+' · '+c+(c===1?' spot':' spots'));
  });
}
function highlightArea(nta, color){
  activeArea=nta||'';
  if(nta&&areaPolys[nta]) areaPolys[nta].hiColor=color||'';
  styleAreas();
  updateHud(activeArea, color);
}
function setPinHi(li, on){
  if(!li||!li._pin) return;
  var el=li._pin.getElement&&li._pin.getElement();
  if(!el) return;
  var dot=el.querySelector('.r-pin');
  if(dot) dot.classList.toggle('r-pin-hi', !!on);
  li._pin.setZIndexOffset(on?1200:li._baseZ);
}
function apply(fit){
  var words=plain(q.value).split(/\s+/).filter(Boolean), n=0;
  var any=Object.keys(kinds).some(function(k){return kinds[k];});   // none on: every kind
  var sortBy=sortSel?sortSel.value:'default';
  items.forEach(function(li){
    var kind=li.getAttribute('data-kind');
    var foods=(li.getAttribute('data-foods')||'').split(' ');
    li._ok=words.every(function(w,i){return li._t.indexOf(w)>=0||nearWord(li._w=li._w||flatWords(li._t),w,i,words);})
      &&(pick.list?!!(shared||mine)[pick.list==='any'?(shared.been[li._code]?'been':'want'):pick.list][li._code]:!any||kinds[kind]||(kinds.famous&&li.hasAttribute('data-famous')))   // a list shows every kind
      &&(!pick.price||pick.price.indexOf(li.getAttribute('data-price')||'x')>=0)
      &&(!pick.good||(' '+li.getAttribute('data-good')+' ').indexOf(' '+pick.good+' ')>=0)
      &&(!pick.stars||pick.list||kind!=='starred'||li.getAttribute('data-stars')===pick.stars)
      &&(!pick.city||li.getAttribute('data-city')===pick.city)
      &&(!pick.food||foods.indexOf(pick.food)>=0)
      &&(!pick.area||li._area===pick.area)
      &&(!pick.line||li._lines.indexOf(pick.line)>=0);
    li.hidden=!li._ok; if(li._ok) n++;
    li.querySelector('.r-mi').textContent=near?far(li._mi)+' away':'';
  });
  var useFlat=!near&&sortBy!=='default';
  var order=near?items.slice().sort(function(a,b){return a._mi-b._mi;})
    :sortBy==='az'?items.slice().sort(function(a,b){return a._name.toLowerCase().replace(/^the /,'').localeCompare(b._name.toLowerCase().replace(/^the /,''));})
    :sortBy==='area'?items.slice().sort(function(a,b){return a._areaLabel.localeCompare(b._areaLabel)||a._name.localeCompare(b._name);})
    :items;
  order.forEach(function(li){(near?nearSec.lastChild:useFlat?flatSec.lastChild:li._home).appendChild(li);});
  nearSec.hidden=!near||!n;
  flatSec.hidden=!useFlat||!n;
  if(useFlat) flatSec.firstChild.innerHTML=(sortBy==='az'?'A–Z':'By neighborhood')+' <span>'+n+(n===1?' place':' places')+'</span>';
  secs.forEach(function(s){s.hidden=!!near||useFlat||![].some.call(s.querySelectorAll('li'),function(li){return li._ok;});});
  var filtered=words.length||!kinds.bib||!kinds.past||kinds.starred||kinds.paststar||kinds.famous||pick.city||pick.food||pick.area||pick.line||pick.price||pick.good||pick.list||near;
  note.textContent=!n?'No restaurant matches. Try clearing a filter or fewer letters.':filtered?n+(n===1?' restaurant':' restaurants')+(pick.area&&AREAS[pick.area]?' in '+(AREAS[pick.area].label||pick.area):'')+(pick.line?' near the '+pick.line+' train':'')+(near?', closest first':''):'';
  var used=['stars','city','food','area','line','price','good'].filter(function(k){return pick[k];}).length+(sortBy==='default'?0:1);
  foldBtn.textContent=used?'Filters ('+used+')':'Filters';
  draw(fit);
  if(pick.area) updateHud(pick.area); else if(activeArea) updateHud(activeArea);
  marks();
}
// The map is there from the start. Pins say B or their number of stars, so the kinds don't rely on color.
function start(){
  if(!window.L){box.hidden=true; return;}
  map=L.map(box,{scrollWheelZoom:false}).setView([40.735,-73.98],12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
  areasLayer=L.layerGroup().addTo(map);
  Object.keys(AREAS).forEach(function(nta){
    var info=AREAS[nta];
    var poly=L.polygon(info.polys,{color:'#5fd39a',weight:1.8,opacity:.72,dashArray:'6 4',fillColor:'#5fd39a',fillOpacity:.07});
    poly.bindTooltip(info.label||nta,{sticky:true,direction:'top',className:'r-area-tip'});
    poly.on('click',function(){ setAreaFilter(pick.area===nta?'':nta); });
    areaPolys[nta]={layer:poly,hiColor:''};
  });
  pins=L.layerGroup().addTo(map);
  map.on('popupopen popupclose',function(e){box.parentNode.classList.toggle('r-open',e.type==='popupopen');});
  var at={};   // several in one building (Per Se and Masa): their pins stand side by side
  items.forEach(function(li){
    var spot=li._ll.map(function(x){return x.toFixed(4);}).join(), n=at[spot]=(at[spot]||0)+1, kind=li.getAttribute('data-kind'), branch=li.classList.contains('branch'), s=kind==='bib'||kind==='past'?'B':li.getAttribute('data-stars'), w=kind==='famous'?18:24;
    var d=document.createElement('div'); d.className='r-pop';
    var kEl=document.createElement('div'); kEl.className='r-pop-k'; kEl.style.color=KIND_COLOR[kind]||'#0b7a45';
    var topTxt=li.querySelector('.r-top span').textContent;
    var gr=li.querySelector('.r-grade');
    kEl.textContent=topTxt+(gr?' · '+gr.textContent:'');
    var b=document.createElement('b'); b.textContent=li._name;
    var l2=document.createElement('div'); l2.className='r-pop-meta'; l2.textContent=li.querySelector('p').textContent;
    d.appendChild(kEl); d.appendChild(b); d.appendChild(l2);
    var sub=li.querySelector('.r-sub');
    if(sub){var sCopy=sub.cloneNode(true); sCopy.className='r-pop-sub'; d.appendChild(sCopy);}
    var bl=li.querySelector('.r-blurb');
    if(bl){var bCopy=document.createElement('div'); bCopy.className='r-pop-blurb'; bCopy.textContent=bl.textContent; d.appendChild(bCopy);}
    var links=document.createElement('div'); links.className='r-pop-links';
    var rs=li.querySelector('a.r-res'); if(rs){var r2=rs.cloneNode(true); r2.className='r-pop-res'; links.appendChild(r2);}
    var g2=li.querySelector('a.r-gmaps').cloneNode(true); g2.className=''; links.appendChild(g2);
    var gd=li.querySelector('.r-good'); if(gd){var gCopy=document.createElement('div'); gCopy.className='r-pop-meta'; gCopy.textContent=gd.textContent; d.appendChild(gCopy);}
    kEl.appendChild(markRow(li)); d.appendChild(links); li._pop=d; li._sign=s||'';
    li._baseZ=kind==='famous'?0:kind==='past'||kind==='paststar'?300:branch?400:500;
    var pin=L.marker(li._ll,{icon:L.divIcon({className:'',html:'<div class="r-pin '+kind+(branch?' branch':'')+'" style="width:'+w+'px;height:'+w+'px">'+s+'</div>',iconSize:[w,w],iconAnchor:[w/2-(n-1)*20,w/2],popupAnchor:[(n-1)*20,-w/2]}),title:li._name+' ('+li._areaLabel+')',alt:li._name+', '+topTxt,zIndexOffset:li._baseZ}).bindPopup(d,{maxWidth:270,maxHeight:Math.max(200,box.clientHeight-(box.clientHeight<420?110:170)),autoPanPaddingTopLeft:[box.clientHeight<420?46:56,box.clientHeight<420?8:64],autoPanPaddingBottomRight:[12,12]});
    pin.on('mouseover click popupopen',function(){ highlightArea(li._area, KIND_COLOR[kind]); });
    li._pin=pin;
  });
  var resizeTimer=null;
  window.addEventListener('resize',function(){ clearTimeout(resizeTimer); resizeTimer=setTimeout(function(){ if(map) map.invalidateSize(); },160); });
}
function openPin(li){   // the pin near the bottom, so its box fits above it
  map.setView(map.unproject(map.project(li._ll,15).subtract([0,box.clientHeight/2-44]),15),15,{animate:false}); li._pin.openPopup();
}
function draw(fit){
  if(!map) return;
  pins.clearLayers(); var pts=[]; items.forEach(function(li){if(li._ok){pins.addLayer(li._pin); pts.push(li._ll);}});
  styleAreas();
  if(you){you.remove(); you=null;}
  if(near) you=L.marker(near,{icon:L.divIcon({className:'',html:'<div class="r-you" style="width:20px;height:20px"></div>',iconSize:[20,20],iconAnchor:[10,10]}),zIndexOffset:1000,alt:'You',title:'You'}).bindPopup('You').addTo(map);
  if(!fit) return;
  if(pick.area&&areaPolys[pick.area]){map.fitBounds(areaPolys[pick.area].layer.getBounds(),{padding:[32,32],maxZoom:15}); return;}
  if(!pts.length) return;
  if(near){var c=items.filter(function(li){return li._ok;}).sort(function(a,b){return a._mi-b._mi;}).slice(0,6).map(function(li){return li._ll;}); map.fitBounds(c.concat([near]),{padding:[40,40],maxZoom:16});}
  else map.fitBounds(pts,{padding:[30,30],maxZoom:15});
}
q.addEventListener('input',function(){apply(true);});
if(foodSel) foodSel.addEventListener('change',function(){pick.food=foodSel.value; apply(true);});
if(areaSel) areaSel.addEventListener('change',function(){setAreaFilter(areaSel.value);});
if(lineSel) lineSel.addEventListener('change',function(){pick.line=lineSel.value; apply(true);});
if(sortSel) sortSel.addEventListener('change',function(){apply(false);});
if(areasBtn) areasBtn.addEventListener('click',function(){showAreas=!showAreas; areasBtn.setAttribute('aria-pressed',showAreas?'true':'false'); styleAreas();});
foldBtn.addEventListener('click',function(){fold.hidden=!fold.hidden; foldBtn.setAttribute('aria-expanded',fold.hidden?'false':'true');});
document.querySelectorAll('.dp-chips .ch-qk').forEach(function(b){b.addEventListener('click',function(){
  var k=b.getAttribute('data-dk'), v=b.getAttribute('data-v'); if(k==='kind') kinds[v]=!kinds[v]; else pick[k]=pick[k]===v?'':v;
  if(k==='stars'&&pick.stars) kinds={starred:true}; if(!kinds.starred) pick.stars='';
  syncChips(); apply(true);});});
function syncChips(){document.querySelectorAll('.dp-chips .ch-qk').forEach(function(x){var xk=x.getAttribute('data-dk'), xv=x.getAttribute('data-v'); x.setAttribute('aria-pressed',(xk==='kind'?kinds[xv]:pick[xk]===xv)?'true':'false');});}
if(priceSel) priceSel.addEventListener('change',function(){pick.price=priceSel.value; apply(true);});
if(goodSel) goodSel.addEventListener('change',function(){pick.good=goodSel.value; apply(true);});
panel.querySelectorAll('[data-list]').forEach(function(b){b.addEventListener('click',function(){var k=b.getAttribute('data-list'); pick.list=pick.list===k?(shared?'any':''):k; apply(true);});});
window.addEventListener('storage',function(e){if(e.key===KEY){mine=read(); apply(false);}});
shareBtn.addEventListener('click',function(){
  function codes(k){return items.filter(function(li){return mine[k][li._code];}).map(function(li){return li._code;}).join('');}
  var url=location.origin+location.pathname+'#been='+codes('been')+'&want='+codes('want'), text=size(mine.been)?panel.querySelector('p').textContent.replace('You’ve','I’ve'):'Where I want to eat in NYC';
  function said(t){shareBtn.textContent=t; setTimeout(function(){shareBtn.textContent='Share your list';},2500);}
  if(navigator.share) navigator.share({title:'My NYC restaurant list',text:text,url:url}).catch(function(){});
  else if(navigator.clipboard) navigator.clipboard.writeText(url).then(function(){said('Link copied');},function(){prompt('Copy this link',url);});
  else prompt('Copy this link',url);
});
addBtn.addEventListener('click',function(){mine=read(); ['been','want'].forEach(function(k){Object.keys(shared[k]).forEach(function(c){mine[k][c]=1;});}); Object.keys(mine.been).forEach(function(c){delete mine.want[c];}); keep(); leave();});
allBtn.addEventListener('click',leave);
function leave(){shared=null; pick.list=''; history.replaceState(null,'',location.pathname+location.search); apply(true);}
// #been=…&want=… is someone's list; #eat-… is one place, linked from an event's page
function fromHash(){
  var m=/^#been=([a-z0-9]*)&want=([a-z0-9]*)$/.exec(location.hash);
  if(m){shared={been:{},want:{}}; ['been','want'].forEach(function(k,i){(m[i+1].match(/.{4}/g)||[]).forEach(function(c){shared[k][c]=1;});}); pick.list='any'; apply(true); return;}
  var li=items.filter(function(x){return '#'+x.id===location.hash;})[0]; if(!li) return;
  kinds[li.getAttribute('data-kind')]=true; syncChips(); apply(false);
  if(map){openPin(li);}
  li.scrollIntoView({block:'center'});
}
// near.json: the evening's events within a short walk of each place. Tonight's that haven't started, or the next day's.
function showEvents(){
  var today=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date()), now=Date.now()/1000;
  items.forEach(function(li){
    var rows=(evs.r[li._code]||[]).map(function(x){return {e:evs.e[x[0]],walk:x[1]};}).filter(function(x){return x.e[3]>now;});
    if(!rows.length) return;
    var day=rows[0].e[5]; rows=rows.filter(function(x){return x.e[5]===day;}).slice(0,1).sort(function(a,b){return a.e[3]-b.e[3];});
    [li,li._pop].forEach(function(at){
      if(!at) return;
      var box=document.createElement('div'); box.className='r-ev';
      var h=document.createElement('b'); h.textContent=(day===today?'Tonight':new Date(day+'T12:00:00Z').toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'}))+' nearby'; box.appendChild(h);
      rows.forEach(function(x){
        var a=document.createElement('a'), p=document.createElement('p'), sm=document.createElement('small'); p.textContent=x.e[4]+' · '+x.e[1];
        sm.textContent=x.e[2]+' · '+x.walk+' min walk'; p.appendChild(sm); box.appendChild(p);
        a.href='../plan/#at='+li._code; a.textContent='Nearby events'; a.setAttribute('aria-label','Nearby events: make a plan around '+li.querySelector('h3').textContent); box.appendChild(a);   // plan_page.py
      });
      at.insertBefore(box,at===li?li.querySelector('.r-do'):null);   // last on a pin, so its buttons show without scrolling
    });
    if(li._pin&&li._pin.isPopupOpen()) li._pin.getPopup().update();
  });
}
root.addEventListener('click',function(ev){
  var b=ev.target.closest('button[data-show]'); if(!b||!map) return; var li=b.closest('li');
  highlightArea(li._area, KIND_COLOR[li.getAttribute('data-kind')]);
  openPin(li);
  if(!matchMedia('(min-width:1080px)').matches) box.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
});
root.addEventListener('mouseover',function(ev){
  if(!map||!matchMedia('(min-width:1080px)').matches) return;
  var li=ev.target.closest('#r-lists li');
  if(li===hiLi) return;
  if(hiLi) setPinHi(hiLi,false);
  hiLi=li;
  if(li&&li._ok){ setPinHi(li,true); highlightArea(li._area, KIND_COLOR[li.getAttribute('data-kind')]); }
});
root.addEventListener('mouseleave',function(){
  if(hiLi){ setPinHi(hiLi,false); hiLi=null; }
});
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
function planned(){var n=0; try{n=JSON.parse(localStorage.getItem('nyc_plan')).filter(function(s){return s.t>Date.now()/1000-86400;}).length;}catch(e){} var a=document.getElementById('r-plan'); a.hidden=!n; a.textContent='Your plan ('+n+')';}
planned(); window.addEventListener('pageshow',planned);
start(); apply(false); fromHash(); window.addEventListener('hashchange',fromHash);
if(window.fetch) fetch('near.json').then(function(r){return r.ok?r.json():null;}).then(function(d){if(d){evs=d; showEvents();}}).catch(function(){});
})();
</script>""")


def load(path=FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _years(years):
    """[2021, 2022, 2024] is "2021–2022, 2024"."""
    runs = []
    for y in sorted(years):
        if runs and y == runs[-1][1] + 1:
            runs[-1][1] = y
        else:
            runs.append([y, y])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


def _top(r, guide, kind):
    if kind == "past":
        return f"Had a Bib Gourmand, {_years(r['years'])}"
    if kind == "paststar":
        return f"Had {r['stars']} star{'' if r['stars'] == 1 else 's'}, {_years(r['years'])}"
    if r.get("stars"):
        return f"{'★' * r['stars']} {r['stars']} Michelin star{'' if r['stars'] == 1 else 's'}"
    if r.get("of"):
        return "Another location"
    if r.get("year"):
        return f"Bib Gourmand {r['year']}" if r["year"] == guide else f"Bib Gourmand in the {r['year']} guide"
    return "Famous NYC spot"


def with_branches(bib):
    """Every Bib Gourmand followed by its other locations, each a place of its own with "of": where the award is."""
    out = []
    for r in bib:
        out.append(r)
        base = {k: v for k, v in r.items() if k not in ("branches", "book", "grade", "grade_date", "phone")}
        out += [{**base, **b, "of": f"{r['addr']}, {r['area']}"} for b in r.get("branches", ())]
    return out


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’.]", "", unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode())).strip("-")


def place_id(r):
    """The card's id on the page: "eat-semma", and "eat-tonchin-109-n-3rd-street" for another location."""
    return "eat-" + _slug(f"{r['name']} {r['addr']}" if r.get("of") else r["name"])


def code(r):
    """Four letters or digits for the place in people's lists and shared links."""
    n, out = int(hashlib.sha1(place_id(r).encode()).hexdigest(), 16), ""
    for _ in range(4):
        n, d = divmod(n, 36)
        out += "0123456789abcdefghijklmnopqrstuvwxyz"[d]
    return out


def every_place(data):
    return with_branches(data["bib"]) + data["past"] + data["starred"] + data["past_starred"] + data["famous"]


@lru_cache(maxsize=1)
def _awarded():
    data = load()
    return tuple(data["bib"] + data["starred"])


def eat_near(pin, miles, limit=4):
    """[(place, miles)] the closest Bib Gourmands and starred restaurants, at most half of them starred when there are Bibs."""
    from event_pages import _miles

    near = sorted(((r, _miles(pin, r["ll"])) for r in _awarded()), key=lambda x: (x[1], x[0]["name"]))
    near = [x for x in near if x[1] <= miles]
    bibs, stars = [x for x in near if not x[0].get("stars")], [x for x in near if x[0].get("stars")]
    n = max(limit // 2, limit - len(bibs))
    return sorted(bibs[:limit - min(n, len(stars))] + stars[:n], key=lambda x: (x[1], x[0]["name"]))


def eat_near_html(pin, miles, prefix="../../"):
    """"Eat nearby" for an event's page, or "" when nothing is close."""
    from event_pages import _walk_min

    rows = []
    for r, mi in eat_near(pin, miles):
        award = f"{r['stars']} Michelin star{'' if r['stars'] == 1 else 's'}" if r.get("stars") else "Bib Gourmand"
        bits = [award, r["food"], "$" * r.get("price", 0), f"{_walk_min(mi)} min walk"]
        book = (f'<a class="act" href="{escape(r["book"])}" target="_blank" rel="noopener" aria-label="Reserve: {escape(r["name"])}">Reserve</a>' if r.get("book") else "")
        rows.append(f'<li><a href="{prefix}{SLUG}/#{place_id(r)}"><div><b>{escape(r["name"])}</b><span>{escape(" · ".join(b for b in bits if b))}</span></div></a>{book}</li>')
    return f'<h2>Eat nearby</h2><ul class="rows eat">{"".join(rows)}</ul>' if rows else ""


def close_events(pages, now=None, data=None, wanted=None, hours=(17, 22), per_day=4):
    """(place, [(miles, venue, name, page slug, event)]) for every restaurant: what starts a short walk away in the next seven
    days, day by day, strongest first, one per venue and day. wanted(i, date): which days; today is 0."""
    from event_pages import _miles, _pin, _timed
    from scrapers import EASTERN
    from venue_pages import display_venue

    now = now or datetime.now(EASTERN)
    by_day = {d: [] for i, d in enumerate(now.date() + timedelta(days=n) for n in range(7)) if not wanted or wanted(i, d)}
    for slug, p in pages.items():
        for e in p["events"]:
            t = e["_time"]
            venue = display_venue(e.get("venue") or e.get("_source_venue") or "")
            if t.date() not in by_day or t <= now or not _timed(e) or not hours[0] <= t.hour <= hours[1] or not venue:
                continue
            if e.get("category") in ("family", "kids", "tech") or e.get("venue_unknown") or e.get("_venue_unknown"):
                continue
            pin = _pin(e)
            if pin:
                by_day[t.date()].append((pin, e.get("_rank", 50), venue, slug, e))
    for r in every_place(data or load()):
        rows = []
        for day in by_day.values():
            close = [(_miles(r["ll"], x[0]), x) for x in day]
            close = sorted(((mi, x) for mi, x in close if mi <= NEAR_MILES), key=lambda c: (-c[1][1] + 20 * c[0], c[1][3]))
            seen = set()
            for mi, (_pin_, _rank, venue, slug, e) in close:
                name = (e.get("name") or "").strip()
                if venue.lower() in seen or name.lower() in seen:
                    continue
                seen |= {venue.lower(), name.lower()}
                rows.append((mi, venue, name, slug, e))
                if len(seen) >= 2 * per_day:
                    break
        yield r, rows


def near_events(pages, now=None, data=None, per_day=4):
    """{"e": [[page slug, name, venue, start, "8 PM", date]], "r": {code: [[index in e, minutes on foot]]}}: the evening's events a
    short walk from each place, for today, tomorrow and Friday to Sunday. What a card shows; /plan/ has the rest (plan_page.py)."""
    from event_pages import _clock, _walk_min

    events, index, out = [], {}, {}
    for r, close in close_events(pages, now, data, lambda i, d: i < 2 or d.weekday() >= 4, per_day=per_day):
        rows = []
        for mi, venue, name, slug, e in close:
            key = (slug, e["_time"])
            if key not in index:
                index[key] = len(events)
                events.append([slug, name, venue, int(e["_time"].timestamp()), _clock(e["_time"]), e["_time"].date().isoformat()])
            rows.append([index[key], _walk_min(mi)])
        if rows:
            out[code(r)] = rows
    return {"e": events, "r": out}


def write_near(base_dir, pages, now=None):
    path = os.path.join(base_dir, SLUG, "near.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        json.dump(near_events(pages, now), f, ensure_ascii=False, separators=(",", ":"))
    return path


def maps_url(r):
    """A Google Maps search for the place: live star rating, reviews, photos, hours and directions."""
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{r['name']}, {r['addr']}, New York")


def _cuisine_keys(food):
    f = (food or "").lower()
    keys = [k for k, _lbl, rx in _CUISINE_BUCKETS if re.search(rx, f)]
    return keys or ["other"]


def _rdp(pts, eps=0.00025):
    """Ramer-Douglas-Peucker simplification for compact Leaflet neighborhood polygons."""
    if len(pts) <= 4:
        return pts
    x1, y1 = pts[0]
    x2, y2 = pts[-1]
    dx, dy = x2 - x1, y2 - y1
    denom = math.hypot(dx, dy)
    best_i, best_d = 0, -1.0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = math.hypot(px - x1, py - y1) if denom == 0 else abs(dy * px - dx * py + x2 * y1 - y2 * x1) / denom
        if d > best_d:
            best_d, best_i = d, i
    if best_d > eps:
        left = _rdp(pts[:best_i + 1], eps)
        right = _rdp(pts[best_i:], eps)
        return left[:-1] + right
    return [pts[0], pts[-1]]


@lru_cache(maxsize=1)
def _nta_raw():
    try:
        with open(_HOODS_FILE, encoding="utf-8") as f:
            return json.load(f).get("neighborhoods", {})
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _hood_slug_map():
    import neighborhood_pages
    city = neighborhood_pages.city_areas()
    by_name = {v["name"]: k for k, v in city.items()}
    for k, v in neighborhood_pages.NEIGHBORHOODS.items():
        by_name[v["short"]] = k
        by_name[v["name"]] = k
    return by_name


def _area_shapes(places):
    """Build {nta_name: {label, slug, polys}} for every NYC neighborhood that contains a listed restaurant."""
    import nyc_geo
    raw = _nta_raw()
    slugs = _hood_slug_map()
    # Pick the most common human area label per NTA (e.g. "Lower East Side" instead of raw NTA name when cleaner)
    labels_by_nta = {}
    for r in places:
        nta = nyc_geo.neighborhood_at(*r["ll"])
        if nta:
            labels_by_nta.setdefault(nta, Counter())[r["area"]] += 1
    out = {}
    for nta, counts in sorted(labels_by_nta.items()):
        entry = raw.get(nta)
        if not entry:
            continue
        polys = []
        for poly in entry["polygons"]:
            ring = _rdp([(p[1], p[0]) for p in poly[0]])
            if len(ring) >= 3:
                polys.append([[round(lat, 4), round(lng, 4)] for lat, lng in ring])
        if not polys:
            continue
        # If multiple distinct neighborhoods share an NTA (e.g. Carroll Gardens-Cobble Hill-Gowanus-Red Hook), keep the NTA name;
        # otherwise use the cleaner common name.
        label = nta if len(counts) > 1 and "-" in nta else counts.most_common(1)[0][0]
        out[nta] = {"label": label, "slug": slugs.get(nta, ""), "polys": polys}
    return out


_LINE_ORDER = "1234567ACEBDFMGLJZNQRW"


_BOOKERS = (("resy.com", "Resy"), ("opentable.com", "OpenTable"), ("exploretock.com", "Tock"), ("sevenrooms.com", "SevenRooms"), ("yelp.com", "Yelp"))


def _reserve_label(r):
    host = urlparse(r["book"]).hostname or ""
    return next((f"Reserve on {name} ↗" for d, name in _BOOKERS if host == d or host.endswith("." + d)), "Reserve ↗")


def _subway_info(ll):
    """Return (html_snippet, list_of_nearby_routes) from the nearest MTA station complexes."""
    import event_pages
    import neighborhood_themes
    near = event_pages.subway_near(tuple(ll), limit=2)
    if not near:
        return "", []
    station, routes, mins = near[0]
    all_routes = []
    for _st, rts, _m in near:
        for rt in rts:
            if rt not in all_routes:
                all_routes.append(rt)
    bullets = "".join(
        f'<span class="r-mta" style="background:{neighborhood_themes.MTA_BULLET_COLORS.get(rt, ("#555", "#fff"))[0]};'
        f'color:{neighborhood_themes.MTA_BULLET_COLORS.get(rt, ("#555", "#fff"))[1]}">{escape(rt)}</span>'
        for rt in routes[:5]
    )
    return f'<div class="r-sub">{bullets}<span>{escape(station)} · {mins} min walk</span></div>', all_routes


def _item(r, guide, kind, nta, hood_slug, sub_html, lines):
    line = " · ".join(x for x in (r.get("food"), r["area"], r["addr"]) if x)
    award = f'<p>The Bib Gourmand is for the one at {escape(r["of"])}.</p>' if r.get("of") else ""
    grade = r.get("grade")
    grade_title = f'NYC Health Inspection Grade {grade}' + (f' ({r["grade_date"]})' if r.get("grade_date") else '')
    grade_html = f'<span class="r-grade r-grade-{escape(grade)}" title="{escape(grade_title)}">Grade {escape(grade)}</span>' if grade in ("A", "B", "C") else ""
    blurb_html = f'<p class="r-blurb">{escape(r["blurb"])}</p>' if r.get("blurb") else ""
    details_parts = []
    good = [_GOOD[g] for g in r.get("good", ())]
    if r.get("price") or good:
        price = f'<b>{"$" * r["price"]}</b>' if r.get("price") else ""
        details_parts.append(f'<span class="r-good">{" · ".join(x for x in (price, "Good for " + ", ".join(good) if good else "") if x)}</span>')
    if r.get("founded"):
        details_parts.append(f'<span>Est. {r["founded"]}</span>')
    tel = re.sub(r"[^\d+]", "", r.get("phone") or "")
    phone_html = f'<a href="tel:{tel}">{escape(r["phone"])}</a>' if tel else ""
    details_html = f'<div class="r-details">{"".join(details_parts)}</div>' if details_parts else ""
    res_u = r.get("book")
    res_html = (f'<a class="r-res" href="{escape(res_u)}" target="_blank" rel="noopener" aria-label="{_reserve_label(r).removesuffix(" ↗")}: {escape(r["name"])}">{_reserve_label(r)}</a>'
                if res_u else "")
    web_html = f'<a class="r-web" href="{escape(r["website"])}" target="_blank" rel="noopener">Website ↗</a>' if r.get("website") else ""
    wiki_html = (f'<a href="https://en.wikipedia.org/wiki/{quote(r["wiki"].replace(" ", "_"), safe="")}" target="_blank" rel="noopener">Wikipedia ↗</a>'
                 if r.get("wiki") else "")
    hood_html = f'<a class="r-hood-lk" href="../neighborhoods/{escape(hood_slug)}/">Events in {escape(r["area"])}</a>' if hood_slug else ""
    foods = " ".join(_cuisine_keys(r.get("food")))
    return (f'<li class="{kind}{" branch" if r.get("of") else ""}" data-kind="{kind}"{" data-famous" if r.get("readers") else ""} data-stars="{r.get("stars") or ""}" id="{place_id(r)}" data-code="{code(r)}" data-price="{r.get("price", "")}" data-good="{" ".join(r.get("good", ()))}" '
            f'data-city="{r["boro"]}" data-foods="{foods}" data-area="{escape(nta or "")}" data-area-label="{escape(r["area"])}" '
            f'data-lines="{escape(" ".join(lines))}" data-ll="{r["ll"][0]:.5f},{r["ll"][1]:.5f}">'
            f'<div class="r-top"><span>{_top(r, guide, kind)}</span><span class="r-top-right"><span class="r-mi"></span></span></div>'
            f'<h3>{escape(r["name"])}</h3><p>{escape(line)}</p>{award}{sub_html}{blurb_html}{details_html}'
            f'<div class="r-do">{res_html}'
            f'<a class="r-gmaps" href="{escape(maps_url(r))}" target="_blank" rel="noopener" aria-label="{escape(r["name"])}, {escape(r["addr"])}, on Google Maps">Reviews ↗</a>'
            f'<details class="r-more"><summary>More</summary><div>'
            f'<button type="button" data-show aria-label="Show {escape(r["name"])}, {escape(r["addr"])}, on the map">Show on map</button>'
            f'{web_html}{phone_html}{wiki_html}{hood_html}{grade_html}</div></details></div></li>')


def body_html(data):
    import guide_hubs
    import nyc_geo

    guide = data["guide"]
    bib, past, starred, past_starred, famous = with_branches(data["bib"]), data["past"], data["starred"], data["past_starred"], data["famous"]
    all_places = bib + past + starred + past_starred + famous
    areas = _area_shapes(all_places)
    slugs = _hood_slug_map()

    # Precompute subway info once per coordinate so both cards and the subway-line dropdown share it
    sub_cache = {tuple(r["ll"]): _subway_info(r["ll"]) for r in all_places}
    line_counts = Counter(rt for r in all_places for rt in sub_cache[tuple(r["ll"])][1])

    current, branches = sum(r["year"] == guide for r in data["bib"]), len(bib) - len(data["bib"])
    groups = [("bib", f"Bib Gourmand in {guide}", [r for r in bib if r["year"] == guide]), ("bib", f"Bib Gourmand in {guide - 1}", [r for r in bib if r["year"] != guide]),
              ("past", "Past Bib Gourmands", past)]
    groups += [("starred", _STARS[n], [r for r in starred if r["stars"] == n]) for n in (3, 2, 1)] + [("paststar", "Past Michelin stars", past_starred), ("famous", "Famous NYC spots", famous)]

    def render_item(r, kind):
        nta = nyc_geo.neighborhood_at(*r["ll"])
        sub_html, lines = sub_cache[tuple(r["ll"])]
        return _item(r, guide, kind, nta, slugs.get(nta, ""), sub_html, lines)

    sections = "".join(f'<section class="dp-sec"><h2>{label} <span>{len(rs)} place{"" if len(rs) == 1 else "s"}</span></h2>'
                       f'<ul class="r-list">{"".join(render_item(r, kind) for r in sorted(rs, key=lambda r: r["name"].lower().removeprefix("the ")))}</ul></section>'
                       for kind, label, rs in groups if rs)
    used = {r["boro"] for r in all_places}

    # Build cuisine, neighborhood, and subway line dropdown options
    food_counts = Counter(k for r in all_places for k in _cuisine_keys(r.get("food")))
    food_opts = '<option value="">All cuisines</option>' + "".join(
        f'<option value="{k}">{escape(lbl)} ({food_counts[k]})</option>'
        for k, lbl, _rx in _CUISINE_BUCKETS if food_counts[k]
    )
    nta_counts = Counter(nyc_geo.neighborhood_at(*r["ll"]) for r in all_places)
    area_opts = '<option value="">All areas</option>' + "".join(
        f'<option value="{escape(nta)}">{escape(info["label"])} ({nta_counts[nta]})</option>'
        for nta, info in sorted(areas.items(), key=lambda kv: kv[1]["label"].lower())
    )
    ordered_lines = sorted(line_counts, key=lambda rt: (_LINE_ORDER.index(rt) if rt in _LINE_ORDER else 99, rt))
    line_opts = '<option value="">All subway lines</option>' + "".join(
        f'<option value="{escape(rt)}">{escape(rt)} train ({line_counts[rt]})</option>'
        for rt in ordered_lines
    )
    def chips(key, pairs, label):
        return (f'<div class="dp-chips" role="group" aria-label="{label}">' + "".join(
            f'<button type="button" class="ch-qk" data-dk="{key}" data-v="{k}" aria-pressed="{str(k in ("bib", "past")).lower()}">{escape(lbl)}</button>' for k, lbl in pairs) + "</div>")

    kinds = chips("kind", [("bib", "Bib Gourmand"), ("past", "Past Bib Gourmand"), ("starred", "Michelin stars"), ("paststar", "Past stars"), ("famous", "Famous spots")], "Kind")
    month = date.fromisoformat(data["readers_month"] + "-01")
    areas_json = json.dumps(areas, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f"""<section class="ch-hero"><div class="ch-hero-inner">
  <div class="ch-hero-top"><h1>Michelin &amp; Iconic NYC Eats</h1><p class="ch-sub">Bib Gourmands, starred restaurants and famous spots, with what’s on near each one tonight.</p></div>
</div></section>
<div class="dp-wrap">
  <div class="dp-bar">
    <input class="v-find" id="r-find" type="search" placeholder="Name, cuisine, neighborhood, subway…" aria-label="Find a restaurant">
    <button type="button" class="ch-qk" id="dp-near" aria-pressed="false">Near me</button>
    <button type="button" class="ch-qk" id="r-filters" aria-expanded="false" aria-controls="r-fold">Filters</button>
  </div>
  <div class="r-chips">{kinds}</div>
  <div class="r-fold" id="r-fold" hidden>
    <div class="r-selects">
      <select class="r-sel" id="r-food" aria-label="Filter by cuisine">{food_opts}</select>
      <select class="r-sel" id="r-area" aria-label="Filter by neighborhood">{area_opts}</select>
      <select class="r-sel" id="r-line" aria-label="Filter by subway line">{line_opts}</select>
      <select class="r-sel" id="r-price" aria-label="Filter by price">
        <option value="">Any price</option><option value="1">$</option><option value="12">$ and $$</option><option value="3">$$$</option><option value="4">$$$$</option>
      </select>
      <select class="r-sel" id="r-good" aria-label="Filter by what it's good for"><option value="">Good for…</option>{"".join(f'<option value="{k}">Good for {v}</option>' for k, v in _GOOD.items())}</select>
      <select class="r-sel" id="r-sort" aria-label="Sort restaurants">
        <option value="default">Sort: By award</option>
        <option value="az">Sort: A–Z</option>
        <option value="area">Sort: Neighborhood</option>
      </select>
    </div>
    <div class="r-chips">{chips("stars", [("3", "3 stars"), ("2", "2 stars"), ("1", "1 star")], "Michelin stars")}
    {chips("city", [b for b in BOROUGHS if b[0] in used], "Borough")}
    <button type="button" class="ch-qk" id="r-areas-btn" aria-pressed="true">Neighborhood outlines</button></div>
  </div>
  <div class="r-mine" id="r-mine"><p role="status"></p>
    <button type="button" data-list="want" hidden>Want to go <span></span></button><button type="button" data-list="been" hidden>Been <span></span></button>
    <button type="button" id="r-share" hidden>Share your list</button><button type="button" id="r-add" hidden>Add these to my list</button><button type="button" id="r-all" hidden>Show every place</button><a href="../plan/" id="r-plan" hidden>Your plan</a></div>
  <p class="dp-note" id="dp-note" role="status"></p>
  <div class="r-split">
    <div class="r-map-pane">
      <div class="dp-map-shell">
        <div class="dp-map" id="dp-map" role="region" aria-label="Map of the restaurants and NYC neighborhoods"></div>
        <div class="r-area-hud" id="r-area-hud" hidden></div>
      </div>
      <div class="r-map-legend">
        <div class="r-map-legend-items">
          <span class="r-leg"><i class="bib">B</i> Bib Gourmand</span>
          <span class="r-leg"><i class="branch">B</i> Other location</span>
          <span class="r-leg"><i class="past">B</i> Past Bib</span>
          <span class="r-leg"><i class="starred">1</i> Michelin stars</span>
          <span class="r-leg"><i class="paststar">1</i> Past star</span>
          <span class="r-leg"><i class="famous"></i> Iconic spot</span>
        </div>
        <span>Click any neighborhood outline on the map to filter that area.</span>
      </div>
    </div>
    <div id="r-lists">{sections}</div>
  </div>
  <p class="r-src"><b>Bib Gourmands</b> are from the {guide} guide, by way of <a href="https://www.aroundtheglass.com/world/michelin-star-restaurants-new-york">Around the Glass</a> and news reports, with details and past years from <a href="https://github.com/ngshiheng/michelin-my-maps">michelin-my-maps</a>. An outlined B is another location of the same restaurant, which doesn't hold the award itself. <b>Past Bib Gourmands</b> had the award in the guides shown, from 2021 on, and have since lost it. We leave out ones that look closed.
  <b>Stars</b> are from the {guide} guide, by way of Wikipedia's <a href="https://en.wikipedia.org/wiki/List_of_Michelin-starred_restaurants_in_New_York_City">list of starred restaurants</a> (<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA</a>). <b>Past stars</b> are from the same list: places that had one in the guides shown, from 2021 on, but not in {guide}. <b>Famous spots</b> are restaurants whose own Wikipedia page had {data["min_readers"]:,} or more readers in {month:%B %Y}.
  <b>Health grades</b> are from NYC DOHMH restaurant inspections (<a href="https://data.cityofnewyork.us/Health/DOHMH-New-York-City-Restaurant-Inspection-Results/43nn-pn8j">NYC Open Data</a>), <b>neighborhood outlines</b> from NYC Dept. of City Planning, <b>subways</b> from MTA Open Data, and websites from Wikidata and <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.
  The descriptions and "good for" notes are ours. <b>Prices</b> run from $ to $$$$ as Michelin gives them, with our own estimate for famous spots. Menus change, so a dish we name may be gone.
  Checked {date.fromisoformat(data["checked"]):%B %-d, %Y}. We aren't connected with Michelin. Places close and move, so check before a special trip.</p>
  {guide_hubs.related_html(SLUG, "../")}
</div>
<script type="application/json" id="r-areas-data">{areas_json}</script>
{JS}"""


def render(site_url=None, data=None):
    import seo
    import venue_pages

    site_url = site_url or seo.get_site_url()
    data = data or load()
    title = "Michelin Bib Gourmands, Starred & Iconic NYC Restaurants on a Map"
    meta = seo.build_seo_meta_tags(
        title,
        "Explore NYC's Michelin Bib Gourmands, Michelin-starred restaurants, and iconic spots on an interactive neighborhood map with nearest subways, NYC health grades, and Google Maps reviews.",
        f"{SLUG}/",
        site_url=site_url,
    )
    page = venue_pages._shell(meta, [venue_pages._crumbs(site_url, ("Michelin & Iconic Eats", f"{SLUG}/"))], body_html(data), "", "../", directory=SLUG)
    return page.replace("</style>\n</head>", CSS + "</style>\n</head>", 1)
