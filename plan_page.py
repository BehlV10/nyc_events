"""/plan/: put an evening together around a restaurant. "Nearby events" on /michelin/ opens it as /plan/#at=<code>.

- write() makes the page and one small file per restaurant, /plan/<code>.json: the place and what's on within a short walk
  over the next seven days. One file each, so a visitor loads one place's events and nobody gets the whole list in a download.
- The plan (events, restaurants and the visitor's own stops) is kept in this browser only, under nyc_plan. My Schedule
  (hub_theme.SITE_JS) is a different thing: everything starred, over weeks.
- "Share" puts the plan in the link itself (#p=...), so nothing is sent to us. A shared link is written by whoever sent it:
  its text goes in through textContent, and it can only link to our own event and restaurant pages.
"""
import json
import os

SLUG = "plan"
DAYS, PER_DAY, HOURS = 7, 8, (11, 23)

CSS = """
.pl { max-width:760px; margin:0 auto; padding:22px 16px 48px; } .pl [hidden] { display:none !important; }
.pl h1 { margin:0 0 4px; font-size:32px; line-height:1.1; text-wrap:balance; } .pl h2 { margin:30px 0 8px; font-size:21px; text-wrap:balance; } .pl h3 { margin:16px 0 2px; font-size:14px; color:var(--muted); }
.pl p { margin:0 0 10px; color:var(--muted); } .pl p a { color:var(--accent); } .pl #pl-said { margin-top:10px; }
.pl button, .pl .pl-btn { display:inline-flex; align-items:center; justify-content:center; box-sizing:border-box; min-height:44px; padding:0 16px; border:1px solid var(--border); border-radius:999px; background:none; color:var(--fg); font:inherit; font-size:14px; font-weight:600; text-decoration:none; cursor:pointer; }
.pl button:hover, .pl .pl-btn:hover { border-color:var(--accent); } .pl button[aria-pressed="true"] { border-color:var(--accent); color:var(--accent); }
.pl button.pl-main { border-color:#0b7a45; background:#0b7a45; color:#fff; }
.pl ul { list-style:none; margin:0; padding:0; } .pl li { display:grid; grid-template-columns:82px minmax(0,1fr) auto; gap:4px 12px; align-items:center; padding:11px 0; border-top:1px solid var(--border); } .pl h3 + ul li:first-child { border-top:0; }
.pl time { font-weight:700; font-size:15px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.pl li b { display:block; line-height:1.3; overflow-wrap:anywhere; } .pl li b a { color:var(--fg); text-decoration:none; } .pl li b a:hover { text-decoration:underline; } .pl small { display:block; font-size:13px; color:var(--muted); overflow-wrap:anywhere; }
.pl small a { display:inline-block; padding:4px 0; margin-right:14px; color:var(--accent); } .pl button.pl-x { width:44px; padding:0; border:0; font-size:18px; color:var(--muted); }
.pl input { box-sizing:border-box; min-height:44px; padding:0 12px; border:1px solid var(--border); border-radius:10px; background:var(--card); color:var(--fg); font:inherit; font-size:16px; }
.pl li input[type="time"] { width:82px; padding:0 2px; font-size:16px; font-weight:700; } .pl li input[type="time"]::-webkit-calendar-picker-indicator { display:none; }
.pl-row { display:flex; flex-wrap:wrap; gap:8px; margin:12px 0; } .pl-row input[type="text"] { flex:1 1 200px; min-width:0; }
.pl-days { display:flex; gap:8px; overflow-x:auto; scrollbar-width:none; margin:0 -16px 6px; padding:0 16px; } .pl-days button { flex:none; }
.pl-box { margin-top:18px; padding:16px; border:1px solid var(--border); border-radius:14px; background:var(--card); } .pl-box h2 { margin-top:0; } .pl-box .pl-row { margin-bottom:0; }
"""

BODY = """<div class="pl" id="pl">
  <h1 id="pl-title">Make a plan</h1>
  <p id="pl-sub">Add dinner, a show and your own stops, then send it to your friends.</p>
  <noscript><p>This page needs JavaScript to keep your plan.</p></noscript>
  <section class="pl-box" id="pl-plan" aria-labelledby="pl-h" hidden>
    <h2 id="pl-h">Your plan</h2>
    <div id="pl-stops"></div>
    <div class="pl-row"><button type="button" class="pl-main" id="pl-share">Share plan</button><button type="button" id="pl-cal">Add to calendar</button><button type="button" id="pl-clear">Start over</button><button type="button" class="pl-main" id="pl-keep" hidden>Add to my plan</button><a class="pl-btn" id="pl-own" href="./" hidden>Make my own</a></div>
  </section>
  <p id="pl-said" role="status"></p>
  <section id="pl-add">
    <h2 id="pl-near">What’s on nearby</h2>
    <div class="pl-days" id="pl-days" role="group" aria-label="Day"></div>
    <ul id="pl-list"></ul>
    <p id="pl-note"></p>
    <p><a href="../michelin/" id="pl-pick">Pick a restaurant</a></p>
    <h2>Add your own stop</h2>
    <form class="pl-row" id="pl-form"><input type="text" id="pl-what" maxlength="80" required aria-label="What or where" placeholder="Drinks at a friend’s place"><input type="time" id="pl-when" value="21:00" required aria-label="Time"><button type="submit">Add</button></form>
  </section>
</div>"""

JS = r"""<script>
(function(){
var TZ='America/New_York', KEY='nyc_plan', $=function(id){return document.getElementById(id);}, box=$('pl'); if(!box) return;
var place=null, code='', shared=null, day='', CODE=/^[a-z0-9]{4}$/, LINK=/^(e\/[\w-]+\/|michelin\/#eat-[\w-]+)$/;
function fmt(t,o){o.timeZone=TZ; return new Intl.DateTimeFormat('en-US',o).format(new Date(t*1000)).replace(/\u202f/g,' ');}
function dayOf(t){return new Intl.DateTimeFormat('en-CA',{timeZone:TZ,year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(t*1000));}
function clock(t){return fmt(t,{hour:'numeric',minute:'2-digit'}).replace(':00','');}
function hhmm(t){return fmt(t,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});}
function at(d,hm){   // a day and a New York clock time, as seconds
  var want=Date.parse(d+'T'+hm+':00Z')/1000, t=want;
  for(var i=0;i<2;i++) t+=want-Date.parse(dayOf(t)+'T'+hhmm(t)+':00Z')/1000;
  return t;
}
function label(d,i){return i===0?'Today':new Date(d+'T12:00:00Z').toLocaleDateString('en-US',{weekday:'short',month:'short',day:'numeric',timeZone:'UTC'});}
function https(u){return typeof u==='string'&&/^https:\/\//.test(u)?u:'';}
// A stop: {k: 'e' event, 'r' restaurant or 'x' your own, n: name, w: where, t: seconds, u: its page here, b: booking page}
function clean(list){
  return (Array.isArray(list)?list:[]).filter(function(s){return s&&s.n&&isFinite(s.t)&&s.t>Date.now()/1000-86400&&s.t<4e9;}).slice(0,40).map(function(s){
    return {k:s.k==='e'||s.k==='r'?s.k:'x',n:String(s.n).slice(0,200),w:String(s.w||'').slice(0,160),t:Math.floor(+s.t),u:LINK.test(s.u)?s.u:'',b:https(s.b)};
  }).sort(function(a,b){return a.t-b.t;});
}
function read(){try{return clean(JSON.parse(localStorage.getItem(KEY)));}catch(e){return [];}}
function keep(list){try{localStorage.setItem(KEY,JSON.stringify(clean(list)));}catch(e){say('This browser won’t save your plan. Share it to keep a copy.');}}
function same(a,b){return a.k===b.k&&a.n===b.n&&(a.k==='r'?dayOf(a.t)===dayOf(b.t):a.t===b.t);}
function has(s){return read().some(function(x){return same(x,s);});}
function add(s){if(!has(s)) keep(read().concat([s]));}
function drop(s){keep(read().filter(function(x){return !same(x,s);}));}
function say(t){$('pl-said').textContent=t;}
function el(tag,text,cls){var n=document.createElement(tag); if(text) n.textContent=text; if(cls) n.className=cls; return n;}
function link(text,href,out){var a=el('a',text); a.href=href; if(out){a.target='_blank'; a.rel='noopener';} return a;}
function button(text,name,fn){var b=el('button',text); b.type='button'; b.setAttribute('aria-label',name); b.addEventListener('click',fn); return b;}
function row(when,name,href,lines){
  var li=el('li'), mid=el('div'), b=el('b'); li.appendChild(when);
  if(href) b.appendChild(link(name,href)); else b.textContent=name;
  mid.appendChild(b); lines.forEach(function(x){if(x) mid.appendChild(typeof x==='string'?el('small',x):x);}); li.appendChild(mid); return li;
}
function drawPlan(){
  var list=shared||read(), out=$('pl-stops'), last='', ul; out.textContent='';
  $('pl-plan').hidden=!list.length;
  list.forEach(function(s){
    var d=dayOf(s.t); if(d!==last){last=d; out.appendChild(el('h3',fmt(s.t,{weekday:'long',month:'long',day:'numeric'}))); ul=el('ul'); out.appendChild(ul);}
    var when=el('time',clock(s.t)), more=el('small');
    if(!shared&&s.k!=='e'){   // an event starts when it starts; the rest is yours to move
      when=el('input'); when.type='time'; when.value=hhmm(s.t); when.setAttribute('aria-label','Time for '+s.n);
      when.addEventListener('change',function(){if(!when.value) return; var all=read(); all.forEach(function(x){if(same(x,s)) x.t=at(d,when.value);}); keep(all); drawPlan();});
    }
    if(s.w) more.appendChild(link('Directions','https://www.google.com/maps/search/?api=1&query='+encodeURIComponent((s.k==='r'?s.n+', ':'')+s.w+', New York'),true));
    if(!shared&&s.b) more.appendChild(link('Reserve',s.b,true));
    var li=row(when,s.n,s.u?'../'+s.u:'',[s.w,more.firstChild?more:null]);
    if(!shared) li.appendChild((function(){var x=button('×','Remove '+s.n,function(){drop(s); draw();}); x.className='pl-x'; return x;})());
    ul.appendChild(li);
  });
}
function adder(s){
  var on=has(s), b=button(on?'Added':'Add',(on?'Remove ':'Add ')+s.n,function(){var name=b.getAttribute('aria-label'); if(has(s)) drop(s); else add(s); draw();
    [].some.call(box.querySelectorAll('#pl-list button'),function(x){if(x.getAttribute('aria-label').replace(/^\w+ /,'')===name.replace(/^\w+ /,'')){x.focus({preventScroll:true}); return true;}});});
  b.setAttribute('aria-pressed',on?'true':'false'); return b;
}
function drawNear(){
  var now=Date.now()/1000, days=[], today=dayOf(now), bar=$('pl-days'), list=$('pl-list'); bar.textContent=list.textContent='';
  for(var i=0;i<7;i++) days.push(new Date(Date.parse(today+'T12:00:00Z')+i*864e5).toISOString().slice(0,10));
  if(days.indexOf(day)<0) day=today;
  days.forEach(function(d,i){var b=button(label(d,i),label(d,i),function(){day=d; drawNear(); bar.children[i].focus();}); b.setAttribute('aria-pressed',d===day?'true':'false'); bar.appendChild(b);});
  $('pl-near').textContent=place?'Near '+place.p[0]:'What’s on nearby';
  $('pl-pick').textContent=place?'Pick another restaurant':'Pick a restaurant';
  if(!place){$('pl-note').textContent=code?'This didn’t load. Try again, or pick another restaurant.':'Pick a restaurant and tap “Nearby events” to see what’s on around it.'; return;}
  var p=place.p, t=at(day,'19:00'); if(t<now) t=Math.ceil((now+1800)/1800)*1800;
  if(dayOf(t)===day){
    var eat={k:'r',n:p[0],w:p[1],t:t,u:p[2],b:p[3]}, mine=read().filter(function(x){return same(x,eat);})[0], r=row(el('time',clock(mine?mine.t:t)),p[0],'../'+p[2],['Eat here · '+p[1]]);
    r.appendChild(adder(eat)); list.appendChild(r);
  }
  var rows=place.e.filter(function(e){return e[4]===day&&e[3]>now;});
  rows.forEach(function(e){
    var li=row(el('time',clock(e[3])),e[1],'../e/'+e[0]+'/',[[e[2],e[5]+' min walk',e[6]].filter(Boolean).join(' · ')]);
    li.appendChild(adder({k:'e',n:e[1],w:e[2],t:e[3],u:'e/'+e[0]+'/'})); list.appendChild(li);
  });
  $('pl-note').textContent=rows.length?'':'Nothing else we list is a short walk away that day. Try another day.';
}
function draw(){drawPlan(); if(!shared) drawNear();}
function pack(list){var s='', b=new TextEncoder().encode(JSON.stringify(list.map(function(x){return [x.k,x.n,x.w,x.t,x.u];}))); b.forEach(function(c){s+=String.fromCharCode(c);}); return btoa(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}
function unpack(h){var s=atob(h.replace(/-/g,'+').replace(/_/g,'/')); return clean(JSON.parse(new TextDecoder().decode(Uint8Array.from(s,function(c){return c.charCodeAt(0);}))).map(function(a){return {k:a[0],n:a[1],w:a[2],t:a[3],u:a[4]};}));}
$('pl-share').addEventListener('click',function(){
  var url=location.origin+location.pathname+'#p='+pack(read());
  if(navigator.share) navigator.share({title:'Our plan',url:url}).catch(function(){});
  else if(navigator.clipboard) navigator.clipboard.writeText(url).then(function(){say('Link copied. Anyone you send it to can see this plan.');},function(){prompt('Copy this link',url);});
  else prompt('Copy this link',url);
});
$('pl-clear').addEventListener('click',function(){if(confirm('Remove every stop from your plan?')){keep([]); draw();}});
$('pl-keep').addEventListener('click',function(){shared.forEach(add); location.hash='';});
$('pl-own').addEventListener('click',function(ev){ev.preventDefault(); location.hash='';});
$('pl-cal').addEventListener('click',function(){
  function utc(t){return new Date(t*1000).toISOString().replace(/[-:]/g,'').replace(/\.\d+Z/,'Z');}
  function txt(s){return s.replace(/[\\;,]/g,'\\$&').replace(/\s+/g,' ');}
  var out=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//NYC Fun Events//Plan//EN'];
  (shared||read()).forEach(function(s){out.push('BEGIN:VEVENT','UID:'+s.t+'-'+s.n.replace(/\W+/g,'').slice(0,40)+'@nycfunevents.com','DTSTAMP:'+utc(Date.now()/1000),'DTSTART:'+utc(s.t),'DTEND:'+utc(s.t+(s.k==='e'?7200:5400)),'SUMMARY:'+txt(s.n),'LOCATION:'+txt(s.w),'END:VEVENT');});
  var a=link('',URL.createObjectURL(new Blob([out.concat('END:VCALENDAR','').join('\r\n')],{type:'text/calendar'}))); a.download='plan.ics'; document.body.appendChild(a); a.click(); a.remove();
});
$('pl-form').addEventListener('submit',function(ev){ev.preventDefault(); var n=$('pl-what').value.trim(); if(!n) return;
  var t=at(day,$('pl-when').value); add({k:'x',n:n,w:'',t:t}); $('pl-what').value=''; say('Added '+n+', '+fmt(t,{weekday:'long'})+' at '+clock(t)+'.'); draw();});
function open(){
  var h=location.hash, m=/^#at=(\w+)$/.exec(h); shared=null; place=null; code=''; say('');
  if(h.indexOf('#p=')===0){try{shared=unpack(h.slice(3));}catch(e){shared=[];} if(!shared.length){shared=null; say('This plan is over, or its link was cut off.');}}
  ['pl-share','pl-clear'].forEach(function(id){$(id).hidden=!!shared;}); ['pl-keep','pl-own'].forEach(function(id){$(id).hidden=!shared;});
  $('pl-add').hidden=!!shared; $('pl-h').textContent=shared?'The plan':'Your plan';
  $('pl-sub').textContent=shared?'Add it to your calendar, or make it yours and change it.':'Add dinner, a show and your own stops, then send it to your friends.';
  $('pl-title').textContent=shared?'You’re invited to a plan':'Make a plan';
  if(m&&CODE.test(m[1])){
    code=m[1]; var was=code;
    fetch(code+'.json').then(function(r){if(!r.ok) throw 0; return r.json();}).then(function(d){if(code===was){place=d; var now=Date.now()/1000, next=d.e.filter(function(e){return e[3]>now;})[0]; if(next) day=next[4]; draw();}}).catch(function(){if(code===was) draw();});
    drawPlan(); $('pl-note').textContent='Looking nearby…';
  } else draw();
}
addEventListener('hashchange',open); addEventListener('storage',function(){draw();}); open();
})();
</script>"""


def files(pages, now=None, data=None):
    """{code: {"p": [name, where, its card here, booking page], "e": [[slug, name, venue, start, date, minutes on foot, price]]}}"""
    import michelin
    from event_pages import _price_line, _walk_min

    out = {}
    for r, rows in michelin.close_events(pages, now, data, lambda i, d: i < DAYS, HOURS, PER_DAY):
        found = [[slug, name, venue, int(e["_time"].timestamp()), e["_time"].date().isoformat(), _walk_min(mi), _price_line(e)[:24]]
                 for mi, venue, name, slug, e in rows]
        out[michelin.code(r)] = {"p": [r["name"], r["addr"], f"{michelin.SLUG}/#{michelin.place_id(r)}", r.get("book") or ""],
                                 "e": sorted(found, key=lambda x: x[3])}
    return out


def render(site_url):
    import seo
    import venue_pages

    meta = seo.build_seo_meta_tags(
        title=f"Make a plan | {seo.SITE_NAME}", description="Put a night out together: dinner, a show nearby and your own stops, in one link for your friends.",
        path=f"{SLUG}/", site_url=site_url, noindex=True)
    page = venue_pages._shell(meta, [], BODY, "", "../")
    return page.replace("</style>", CSS + "</style>", 1).replace("</body>", JS + "\n</body>", 1)


def write(base_dir, site_url, pages, now=None):
    folder = os.path.join(base_dir, SLUG)
    os.makedirs(folder, exist_ok=True)
    found = files(pages, now)
    for old in os.listdir(folder):   # a restaurant that left the list
        if old.endswith(".json") and old[:-5] not in found:
            os.remove(os.path.join(folder, old))
    for name, text in [("index.html", render(site_url))] + [(f"{c}.json", json.dumps(d, ensure_ascii=False, separators=(",", ":"))) for c, d in found.items()]:
        with open(os.path.join(folder, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
    return os.path.join(folder, "index.html")
