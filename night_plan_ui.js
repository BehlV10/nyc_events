// PROTOTYPE. Draws a night as a timeline (night_plan.js works it out). One component for both ways in:
//   nightPlan(el, night, { events: [event] })               from an event: it stays first, the list shows what's on after it
//   nightPlan(el, night, { hood, start, walk })             from a neighborhood: starts with a whole night, every stop can be swapped
(function () {
  const P = window.NightPlan, c = P.clock;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, x => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[x]);
  const mins = m => m < 60 ? `${m} min` : `${Math.floor(m / 60)} hr${m % 60 ? ` ${m % 60} min` : ''}`;
  const safe = u => /^https?:\/\//i.test(u) ? u : '';
  const day = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' });

  function ends(e, at) {
    if (e.open) return (at > e.start ? `Started at ${c(e.start)}, walk in any time. ` : 'Stay as long as you like. ') + (e.guess ? '' : `On until ${c(e.end)}.`);
    return e.guess ? `Ends around ${c(e.end)}. That's our guess: the listing doesn't say.` : `Ends at ${c(e.end)}.`;
  }
  function leg(h, from) {
    const bits = [`${h.walk} min walk`], wait = Math.round(h.wait / 5) * 5;
    if (wait) bits.push(P.mealtime(h.leave, h.wait) ? `${mins(wait)} free, time to eat` : `${mins(wait)} to spare`);
    if (h.tight) bits.push('tight if it runs over');
    return bits.join(' · ') + (from.open && !h.joined ? ` · leave by ${c(h.leave)}` : '');
  }
  const place = e => [e.venue, e.price].filter(Boolean).map(esc).join(' · ');

  window.nightPlan = function (el, night, opt) {
    const o = Object.assign({ walk: 10 }, opt), anchored = !!(o.events && o.events.length);
    let events = [], swapping = -1, before = false, undo = null;   // undo: the stops before the last Remove
    const start = () => {
      swapping = -1; before = false; undo = null;
      if (anchored) events = o.events.slice();
      else { const p = P.plan(night, o); events = p ? p.events : []; }
    };
    const stopsNow = () => events.length ? P.chain(events, o) : [];

    const pickRow = (x, act, i, note) => `<li><button type="button" data-np="${act}" data-id="${x.event.id}" data-i="${i}">
      <span class="np-t">${esc(c(x.at == null ? x.hop.at : x.at))}</span>
      <span><b>${esc(x.event.name)}</b><small>${esc(x.event.label)} · ${place(x.event)}</small><small>${esc(note)}</small></span></button></li>`;

    function draw() {
      const stops = stopsNow();
      if (!stops.length) {
        el.innerHTML = `<div class="np"><p class="np-empty">Nothing we list in ${esc(o.hood)} fits a night starting then. Try another start time or a neighborhood next to it.</p></div>`;
        return;
      }
      const last = stops[stops.length - 1], html = [];
      if (anchored) {
        const b = before ? P.before(night, events[0], { walk: o.walk, skip: events, n: 4 }) : null;
        if (!before && events[0].start >= 18 * 60) html.push('<li class="np-add"><button type="button" class="np-btn" data-np="before">Add something before</button></li>');
        else if (b) html.push(`<li class="np-more"><h4>Before it</h4>${b.length ? `<ul class="np-picks">${b.map(x => pickRow(x, 'prepend', 0, `Then ${leg(x.hop, x.event)}`)).join('')}</ul>` : '<p class="np-empty">Nothing nearby ends in time.</p>'}</li>`);
      }
      stops.forEach((s, i) => {
        const e = s.event, own = anchored && o.events[0].id === e.id;
        if (own && stops.length === 1) {   // its name is already at the top of the panel
          html.push(`<li class="np-end">${esc(ends(e, s.at))}</li>`);
          return;
        }
        if (s.hop) html.push(`<li class="np-leg">${esc(leg(s.hop, events[i - 1]))}</li>`);
        html.push(`<li class="np-stop"><span class="np-t">${esc(c(s.at))}</span><div>
          <h4>${safe(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.name)}</a>` : esc(e.name)}</h4>
          <p>${esc(e.label)} · ${place(e)}</p><p class="np-end">${esc(ends(e, s.at))}</p>
          ${own ? '' : `<div class="np-acts">${swaps(i, 1).length ? `<button type="button" class="np-btn" data-np="swap" data-i="${i}" aria-expanded="${swapping === i}">Swap</button>` : ''}
            <button type="button" class="np-btn" data-np="remove" data-i="${i}">Remove</button></div>`}
          ${swapping === i ? swapHTML(i) : ''}</div></li>`);
      });
      const more = P.after(night, last.event, last.at, { walk: o.walk, skip: events, n: 5 }).sort((a, b) => a.hop.at - b.hop.at);   // the best five, by time
      if (events.length < 4 && swapping < 0) {
        const wider = [15, 20].find(w => w > o.walk && P.after(night, last.event, last.at, { walk: w, skip: events, n: 1 }).length);
        if (more.length && (anchored || events.length < 3)) html.push(`<li class="np-more"><h4>${events.length > 1 ? 'After that' : 'After it'}, within a ${o.walk}-minute walk</h4><ul class="np-picks">${more.map(x => pickRow(x, 'append', 0,
          leg(x.hop, last.event) + (x.hop.joined ? `, on since ${c(x.event.start)}` : ''))).join('')}</ul></li>`);
        else if (!more.length) html.push(`<li class="np-more"><p class="np-empty">${events.length > 1 ? 'Nothing later' : 'Nothing else'} we list fits within a ${o.walk}-minute walk.${wider ? ` <button type="button" class="np-btn" data-np="wider" data-w="${wider}">Look ${wider} minutes away</button>` : ''}</p></li>`);
      }
      const pts = events.map(e => `${e.lat},${e.lng}`);
      const maps = 'https://www.google.com/maps/dir/?api=1&travelmode=walking&origin=' + encodeURIComponent(pts[0]) + '&destination=' + encodeURIComponent(pts[pts.length - 1])
        + (pts.length > 2 ? '&waypoints=' + encodeURIComponent(pts.slice(1, -1).join('|')) : '');
      el.innerHTML = `<div class="np"><ol>${html.join('')}</ol>${undo ? '<p class="np-undo">Removed. <button type="button" class="np-btn" data-np="undo">Undo</button></p>' : ''}
        ${events.length > 1 ? `<div class="np-foot"><button type="button" class="np-btn np-main" data-np="copy">Copy the plan</button><a class="np-btn" href="${esc(maps)}" target="_blank" rel="noopener">Walking directions</a></div>
        <p class="np-check">Check each listing before you go. Nothing is booked, and some of these need tickets.</p>` : ''}</div>`;
    }
    const swaps = (i, n) => P.swaps(night, events, i, Object.assign({}, o, { n }));
    const swapHTML = i => `<ul class="np-picks">${swaps(i, 5).sort((a, b) => a.at - b.at).map(x => pickRow(x, 'put', i, x.hop ? leg(x.hop, events[i - 1]) : ends(x.event, x.at))).join('')}</ul>`;
    function text() {
      return [day(night.night)].concat(stopsNow().map(s => `${c(s.at)}  ${s.event.name}, ${s.event.venue}${s.event.price ? ` (${s.event.price})` : ''}${s.hop ? `, ${s.hop.walk} min walk` : ''}\n${s.event.url}`)).join('\n');
    }
    async function copy(btn) {
      const t = text();
      try { await navigator.clipboard.writeText(t); btn.textContent = 'Copied'; } catch (_) {
        const box = document.createElement('textarea');   // no clipboard here: show it to copy by hand
        box.value = t; box.rows = 6; box.readOnly = true; box.className = 'np-text'; box.setAttribute('aria-label', 'The plan as text');
        btn.closest('.np-foot').after(box); box.select();
      }
      setTimeout(() => { if (btn.isConnected) btn.textContent = 'Copy the plan'; }, 1800);
    }
    el.addEventListener('click', ev => {
      const b = ev.target.closest('[data-np]');
      if (!b || !el.contains(b)) return;
      const act = b.dataset.np, i = +b.dataset.i, e = night.events[+b.dataset.id];
      if (act === 'copy') { copy(b); return; }
      const was = events.slice(), undoTo = undo;
      if (act !== 'swap') undo = null;
      if (act === 'append') events.push(e);
      else if (act === 'prepend') { events.unshift(e); before = false; }
      else if (act === 'put') { events[i] = e; swapping = -1; }
      else if (act === 'swap') swapping = swapping === i ? -1 : i;
      else if (act === 'before') before = true;
      else if (act === 'wider') { o.walk = +b.dataset.w; if (o.onWalk) o.onWalk(o.walk); }
      else if (act === 'undo') events = undoTo;
      else if (act === 'remove') {
        events.splice(i, 1); swapping = -1;
        if (!P.chain(events, o)) events.length = i;   // what came after doesn't connect any more
        undo = was;
      }
      if (!events.length) start();
      draw();
      const to = act === 'append' ? el.querySelectorAll('.np-stop')[events.length - 1] : null;
      if (to) to.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth' });
    });
    start(); draw();
    return { set(next) { Object.assign(o, next); start(); draw(); }, events: () => events.slice() };
  };
})();
