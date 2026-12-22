// PROTOTYPE. "Make a night of it": chains a night's events into a first stop, a main one and a late one, each a short
// walk from the last with time to get there. Plain functions on one night's file (night_plan.py payload), so the event
// panel, the event pages and the /plan/ page can share it, and so it can be tested in Node. No drawing here.
//
// Times are minutes after midnight on the night's date (1:30 AM is 1530).
(function (root) {
  const SETTLE = 5;          // coat, tab, out of the door
  const SHORTEST = 75;       // how long you give a place you can leave when you like
  const WORTH_IT = 60;       // walking in late is fine if this much is left
  const MAX_WAIT = 90;       // more dead time than this isn't one night any more
  const GOOD = 25;           // don't suggest something weaker than this just to fill the list
  const TIGHT = 15;          // a guessed end this close to the next start could miss it

  // What a kind of event is like after 9:30 PM, and before 7:30 PM
  const LATE = { dj: 10, jazz: 12, music: 8, jam: 10, party: 6, karaoke: 6, drag: 6, comedy: 4, social: 4, openmic: 0, trivia: -10, film: -6,
    theater: -6, art: -8, food: -8, games: -14, market: -20, meet: -20, books: -20, classical: 0 };
  const EARLY = { comedy: 4, theater: 2, art: 6, books: 6, food: 6, trivia: 2, jazz: 4, music: 2, film: 2, classical: 6, market: 4, social: 2, openmic: -2,
    games: -6, meet: -8, dj: -10, party: -8, karaoke: -6, jam: 0, drag: 0 };
  const FAMILY = { dj: 'dance', party: 'dance', social: 'dance', music: 'band', jazz: 'band', jam: 'band', classical: 'band', openmic: 'mic', karaoke: 'mic', comedy: 'mic' };

  function read(data) {
    const v = data.venues, k = data.kinds;
    return { night: data.night, events: data.events.map((e, i) => {
      const p = v[e[1]], kind = k[e[5]];
      return { id: i, name: e[0], venue: p[0], lat: p[1], lng: p[2], hood: p[3], side: p[4], start: e[2], end: e[3], guess: !!e[4],
        kind: kind[0], label: kind[1], open: !!kind[2], price: e[6], rank: e[7], slug: e[8], url: e[9] };
    }) };
  }

  // Same sum as event_pages._walk_min: streets run about a quarter longer than the straight line, at 3 mph.
  // Infinity across the water, except where Brooklyn and Queens meet on land; Greenpoint to Long Island City is over the
  // Pulaski Bridge, about twice the straight line.
  const creek = (a, b) => /^Greenpoint/.test(a.hood) && /^Long Island City/.test(b.hood);
  function walk(a, b) {
    if (a.side !== b.side) return Infinity;
    const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos((a.lat + b.lat) / 2 * r), y = (b.lat - a.lat) * r;
    return Math.max(1, Math.round(Math.hypot(x, y) * 3959 * 1.25 * 20 * (creek(a, b) || creek(b, a) ? 2 : 1)));
  }
  const norm = s => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const sameThing = (a, b) => a.id === b.id || norm(a.venue) === norm(b.venue) || norm(a.name) === norm(b.name) || (a.lat === b.lat && a.lng === b.lng);

  // From stop a (reached at `at`) to event b. null when it doesn't work, otherwise when you leave, how long you walk,
  // when you arrive, when you sit down, and the free time in between.
  function hop(a, at, b, maxWalk) {
    if (sameThing(a, b)) return null;
    const w = walk(a, b);
    if (w > maxWalk) return null;
    const free = a.open ? Math.min(a.end, at + SHORTEST) : a.end;      // the earliest you'd leave
    const arrive = free + SETTLE + w;
    if (arrive > b.start) {                                           // it has started
      if (!b.open || b.end - arrive < WORTH_IT) return null;
      const at2 = Math.ceil(arrive / 5) * 5;                           // "about 10:45", not 10:43
      return { leave: free, walk: w, arrive, at: at2, wait: 0, joined: true, tight: false };
    }
    // Where you can stay on, you stay until it's time to go
    const leave = a.open ? Math.max(free, Math.min(a.end, b.start - w - SETTLE)) : free;
    const wait = b.start - (leave + SETTLE + w);
    if (wait > MAX_WAIT) return null;
    return { leave, walk: w, arrive: leave + SETTLE + w, at: b.start, wait, joined: false, tight: !a.open && !b.open && a.guess && wait < TIGHT };
  }

  const mealtime = (from, wait) => wait >= 40 && from >= 17.5 * 60 && from <= 21.5 * 60;
  function hopScore(h, a, b) {
    let s = -0.9 * h.walk;
    if (h.joined) s -= a.open || b.guess ? 5 : 2;                      // on the listing's time beats walking in halfway
    if (h.at > 23.25 * 60) s -= (h.at - 23.25 * 60) * 0.2;            // most people want the last stop before midnight
    if (h.tight) s -= 12;
    else if (!h.joined && !a.open && !b.open && h.wait < 10) s -= 5;
    if (h.wait > 45) s -= (h.wait - 45) * (mealtime(h.leave, h.wait) ? 0.15 : 0.4);
    if (a.kind === b.kind) s -= 18;
    else if (FAMILY[a.kind] && FAMILY[a.kind] === FAMILY[b.kind]) s -= 8;
    return s;
  }
  function stopScore(e, at) {
    return e.rank + (at >= 21.5 * 60 ? LATE[e.kind] || 0 : at < 19.5 * 60 ? EARLY[e.kind] || 0 : 0) + (e.guess ? 0 : 3);
  }

  // The best few, no more than `perKind` alike and one per venue
  function spread(list, n, perKind) {
    const kinds = {}, venues = {}, out = [];
    for (const x of list) {
      const v = norm(x.event.venue);
      if (venues[v] || (kinds[x.event.kind] || 0) >= perKind) continue;
      venues[v] = 1; kinds[x.event.kind] = (kinds[x.event.kind] || 0) + 1;
      out.push(x);
      if (out.length === n) break;
    }
    return out;
  }

  const best = (list, opt, floor = GOOD) => spread(list.filter(x => x.score >= floor).sort((x, y) => y.score - x.score || x.event.id - y.event.id), opt.n || 5, opt.perKind || 2);

  // What's on after `a`: [{event, hop, score}], best first
  function after(night, a, at, opt) {
    opt = opt || {};
    const skip = opt.skip || [], list = [];
    for (const e of night.events) {
      if (skip.some(x => sameThing(x, e))) continue;
      const h = hop(a, at, e, opt.walk || 10);
      if (h) list.push({ event: e, hop: h, score: stopScore(e, h.at) + hopScore(h, a, e) });
    }
    return best(list, opt);
  }
  // What fits before `b`, ending in time for it
  function before(night, b, opt) {
    opt = opt || {};
    const skip = opt.skip || [], list = [], from = opt.from || 16 * 60;
    for (const e of night.events) {
      if (e.start < from || e.start >= b.start || skip.some(x => sameThing(x, e))) continue;
      const h = hop(e, e.start, b, opt.walk || 10);
      if (h && !h.joined) list.push({ event: e, hop: h, score: stopScore(e, e.start) + hopScore(h, e, b) });
    }
    return best(list, opt);
  }

  // Times and walks for a list of events in order; null if any step doesn't work
  function chain(events, opt) {
    opt = opt || {};
    const stops = [];
    let at = Math.max(events[0].start, events[0].open ? opt.start || 0 : 0);
    stops.push({ event: events[0], at });
    for (let i = 1; i < events.length; i++) {
      const h = hop(events[i - 1], at, events[i], opt.walk || 10);
      if (!h) return null;
      stops[i - 1].leave = h.leave;
      stops.push({ event: events[i], at: at = h.at, hop: h });
    }
    return stops;
  }

  // Other events for stop i that still fit the stops on either side
  function swaps(night, events, i, opt) {
    opt = opt || {};
    const list = [], have = events.filter((_, j) => j !== i);
    for (const e of night.events) {
      if (e.id === events[i].id || have.some(x => sameThing(x, e))) continue;
      if (i === 0 && !opensAt(e, opt)) continue;
      const next = events.slice(); next[i] = e;
      const c = chain(next, opt);
      if (!c) continue;
      const me = c[i], after1 = c[i + 1];
      list.push({ event: e, hop: me.hop, at: me.at, score: stopScore(e, me.at) + (me.hop ? hopScore(me.hop, events[i - 1], e) : 0) + (after1 ? hopScore(after1.hop, e, events[i + 1]) : 0) });
    }
    return best(list, opt, 0);   // they asked for something else: show what there is
  }

  function opensAt(e, opt) {   // a first stop: in the neighborhood, starting around the time asked for (or already open)
    if (opt.hood && e.hood !== opt.hood) return false;
    const s = opt.start;
    return s == null || (e.start >= s - 15 && e.start <= s + 75) || (e.open && e.start < s && e.end - s >= 90);
  }

  // A night from a neighborhood and a start time: the best chain of three, or of two when three don't fit.
  // {stops, short} or null when nothing starts there.
  function plan(night, opt) {
    const o = Object.assign({ walk: 10, start: 18 * 60, stops: 3 }, opt), home = e => (e.hood === o.hood ? 6 : 0);
    const firsts = night.events.filter(e => opensAt(e, o)).map(e => {
      const at = Math.max(e.start, e.open ? o.start : 0);
      return { events: [e], at, score: stopScore(e, at) };
    }).sort((a, b) => b.score - a.score).slice(0, 40);
    if (!firsts.length) return null;
    const step = (list, wide, okay) => list.flatMap(c => {
      const last = c.events[c.events.length - 1];
      return after(night, last, c.at, { walk: o.walk, skip: c.events, n: wide, perKind: 4 }).filter(x => okay(x.hop.at))
        .map(x => ({ events: c.events.concat(x.event), at: x.hop.at, score: c.score + x.score + home(x.event) }));
    }).sort((a, b) => b.score - a.score);
    const twos = step(firsts, 14, () => true);
    // The last stop is a late one: from 9 PM, or as late as a night that starts late can make it
    const threes = o.stops > 2 ? step(twos.slice(0, 150), 10, at => at >= Math.max(21 * 60, o.start + 150)) : [];
    const top = threes[0] || twos[0] || firsts[0];
    return { events: top.events, stops: chain(top.events, o), short: top.events.length < o.stops };
  }

  function clock(m) {
    const h = Math.floor(m / 60) % 24, n = Math.round(m) % 60;
    return (h % 12 || 12) + (n ? ':' + String(n).padStart(2, '0') : '') + (h < 12 ? ' AM' : ' PM');
  }

  root.NightPlan = { read, walk, hop, after, before, chain, swaps, plan, clock, mealtime, sameThing };
})(typeof module !== 'undefined' && module.exports ? module.exports : window);
