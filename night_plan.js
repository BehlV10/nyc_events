// The list behind "Make a night of it", published as /night/night.js and loaded when somebody uses the button.
// night_plan.py has already chosen what fits after each event; this fetches that night's file and draws it.
//   nightAfter(el, {root, slug, epoch, newTab})   root: the site's front page   epoch: when the event starts
(function () {
  var TZ = 'America/New_York', SHOW = 5, SETTLE = 5, files = {};
  var CSS = '.np{margin:4px 0 18px;padding:14px 16px 4px;border:1px solid var(--border);border-radius:12px;font-size:15px;line-height:1.45;text-align:left}'
    + '.np p{margin:0;font-size:14px;color:var(--muted)}.np .np-h{margin:10px 0 2px;font-size:14px;font-weight:700;color:var(--fg)}'
    + '.np ul{list-style:none;margin:0;padding:0}.np li+li{border-top:1px solid var(--border)}'
    + '.np a{display:grid;grid-template-columns:72px minmax(0,1fr);gap:10px;padding:10px 0;color:var(--fg);text-decoration:none}'
    + '.np time{font-weight:700;white-space:nowrap;font-variant-numeric:tabular-nums}.np b,.np small{display:block;overflow-wrap:anywhere}'
    + '.np small{font-size:13px;color:var(--muted)}.np a:hover b{color:var(--accent);text-decoration:underline}'
    + '.np .np-none{padding-bottom:10px}';
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  // The night an event belongs to, in New York: a start before 5 AM is still the evening before
  function nightOf(epoch) { return new Date((epoch - 5 * 3600) * 1000).toLocaleDateString('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }); }
  function clock(epoch) { return new Date(epoch * 1000).toLocaleTimeString('en-US', { timeZone: TZ, hour: 'numeric', minute: '2-digit' }).replace(':00', '').replace(/\u202f/g, ' '); }
  function span(m) { return m < 60 ? m + ' min' : Math.floor(m / 60) + ' hr' + (m % 60 ? ' ' + m % 60 + ' min' : ''); }

  // What to draw: {ends, rows: [{at, when, name, about, note, slug}]}, or null when the event isn't in the file.
  // now: seconds since 1970. An event that has started by then is left out, wherever the visitor's clock is set.
  function choose(data, slug, epoch, now) {
    var start = Math.round((epoch - data.midnight) / 60);
    var a = (data.after[slug] || []).filter(function (x) { return x[0] === start; })[0];
    if (!a) return null;
    var end = a[1], guess = a[2], open = a[3], t = function (m) { return data.midnight + m * 60; };
    var ends = (open ? 'Leave when you like. ' : '') + (guess ? 'Ends around ' + clock(t(end)) + ". That's our guess: the listing doesn't say." : 'Ends at ' + clock(t(end)) + '.');
    var rows = a[4].filter(function (s) { return t(data.events[s[0]][2]) > now; }).slice(0, SHOW).map(function (s) {
      var e = data.events[s[0]], bits = [s[1] + ' min walk'], wait = Math.round((e[2] - end - SETTLE - s[1]) / 5) * 5;
      if (open && e[2] - SETTLE - s[1] <= end) bits.push('leave by ' + clock(t(e[2] - SETTLE - s[1])));
      else if (wait > 0) bits.push(span(wait) + ' to spare');
      if (s[2]) bits.push('tight if it runs over');
      return { at: t(e[2]), when: clock(t(e[2])), name: e[0], about: [e[3], e[1], e[4]].filter(Boolean).join(' · '), note: bits.join(' · '), slug: e[5] };
    }).sort(function (x, y) { return x.at - y.at; });
    return { ends: ends, rows: rows };
  }

  function draw(el, got, o) {
    var ends = got ? '<p>' + esc(got.ends) + '</p>' : '';
    el.innerHTML = '<div class="np">' + ends + (got && got.rows.length ? '<p class="np-h">Starts after, within a 10-minute walk</p><ul>' + got.rows.map(function (r) {
      return '<li><a href="' + esc(new URL('e/' + r.slug + '/', o.root).href) + '"' + (o.newTab ? ' target="_blank" rel="noopener"' : '') + '><time datetime="' + new Date(r.at * 1000).toISOString() + '">'
        + esc(r.when) + '</time><span><b>' + esc(r.name) + '</b><small>' + esc(r.about) + '</small><small>' + esc(r.note) + '</small></span></a></li>';
    }).join('') + '</ul>' : '<p class="np-h np-none">Nothing else we list starts nearby after this one.</p>') + '</div>';
  }
  function nightAfter(el, o) {
    if (!document.getElementById('np-css')) {
      var style = document.createElement('style');
      style.id = 'np-css'; style.textContent = CSS;
      document.head.appendChild(style);
    }
    var url = new URL('night/' + nightOf(o.epoch) + '.json', o.root).href;
    el.innerHTML = '<div class="np"><p class="np-none">Looking nearby…</p></div>';
    files[url] = files[url] || fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
    return files[url].then(function (data) { draw(el, choose(data, o.slug, o.epoch, Date.now() / 1000), o); }, function () {
      delete files[url];
      el.innerHTML = '<div class="np"><p class="np-none">This didn’t load. Close it and try again.</p></div>';
    });
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = { choose: choose, nightOf: nightOf, clock: clock };
  else window.nightAfter = nightAfter;
})();
