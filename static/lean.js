// Prototype: draws event cards from compact data instead of downloading every card as HTML.
// lean_pages.py packs the cards; this file unpacks them. A card starts as an empty <li> that carries only what the
// filters read. Its contents are drawn the first time it is shown, or when other code looks inside it.
(function (root) {
  'use strict';
  var MAPS = 'https://www.google.com/maps/search/?api=1&amp;query=';
  var STAR = '<button type="button" class="star-btn" aria-label="Add to My Schedule">☆</button>';
  var PIN = ' <button type="button" class="venue-map-jump" aria-label="Show on map">📍</button>';
  var CAL = '<button type="button" class="cal-btn" aria-label="Add to calendar" title="Add to calendar" aria-haspopup="menu" aria-expanded="false">📅</button>';
  function unescapeText(t) { return t.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, '&'); }
  function quote(t) { return encodeURIComponent(t).replace(/[!'()*]/g, function (c) { return '%' + c.charCodeAt(0).toString(16).toUpperCase(); }).replace(/%2F/g, '/'); }
  function clock(m) { var h = Math.floor(m / 60), mm = m % 60; return (h % 12 || 12) + ':' + (mm < 10 ? '0' : '') + mm + (h < 12 ? ' AM' : ' PM'); }

  // {n, cols: {name: [dictionary or 0, values]}} -> function (i) giving card i as an object
  function reader(pack) {
    var names = Object.keys(pack.cols);
    return function (i) {
      var r = {};
      names.forEach(function (k) { var c = pack.cols[k], v = c[1][i]; r[k] = c[0] ? c[0][v] : v; });
      return r;
    };
  }
  var FLAGS = [[1, 'data-soldout="true"'], [2, 'data-highlight="true"'], [4, 'data-free="true"'], [8, 'data-lgbtq="true"']];
  function attrs(r) {
    if (r.raw) return r.raw[0];
    var a = ['class="' + r.cls + '" data-cat="' + r.cat + '" data-bucket="' + r.bucket + '"'];
    if (r.genre) a.push('data-genre="' + r.genre + '"');
    a.push('data-venue="' + r.src + '"');
    if (r.pres) a.push('data-presenter="' + (r.pres === 1 ? r.src : r.pres) + '"');
    a.push('data-city="' + r.city + '" data-subarea="' + r.sub + '" data-recur="' + (r.recur ? 'weekly' : 'once') + '"');
    FLAGS.forEach(function (f) { if (r.fl & f[0]) a.push(f[1]); });
    if (r.price !== 0) a.push('data-price="' + r.price + '"');
    if (r.show) a.push('data-show="' + r.show + '"');
    if (r.e) a.push('data-e="' + r.e + '"');
    if (r.fl & 16) a.push('data-pic="1"');
    if (r.fl & 32) a.push('data-sp="1"');
    if (r.t) a.push('data-epoch="' + r.t * 60 + '"');
    if (r.len) a.push('data-end-epoch="' + (r.t + r.len) * 60 + '"');
    a.push('data-time-mins="' + r.mins + '"');
    if (r.geo) a.push('data-lat="' + r.geo[0] + '" data-lng="' + r.geo[1] + '" data-venue-name="' + (r.geo[2] === 1 ? r.vn : r.geo[2]) + '" data-neighborhood="' + r.geo[3] + '"');
    return a.join(' ');
  }
  function inner(r) {
    if (r.raw) return r.raw[1];
    var venue = '';
    if (r.vn) venue = ' · ' + (r.vh.charAt(0) === '/'
      ? '<a class="venue-link" href="venues/' + r.vh.slice(1) + '/" title="Upcoming events at ' + r.vn + '">' + r.vn + '</a>'
      : '<a class="venue-link" href="' + MAPS + quote(unescapeText(r.vn) + r.vh) + '" target="_blank" rel="noopener">' + r.vn + '</a>');
    return '<div class="when">' + (r.when === 1 ? clock(r.mins) : r.when) + '</div><div class="what">' + STAR
      + (r.url ? '<a href="' + r.url + '" target="_blank" rel="noopener">' + r.title + '</a>' : r.title) + r.badges
      + '<div class="venue-tag"><span class="vt1">' + (r.ptag ? r.ptag + ' · ' : '') + r.pill + venue + '</span><span class="vt2">'
      + (r.geo ? PIN : '') + r.area + r.extra + (r.nocal ? '' : CAL) + '</span></div>'
      + (r.body.charAt(0) === '<' ? r.body : r.body ? '<div class="desc">' + r.body + '</div>' : '') + '</div>';
  }
  var api = { reader: reader, attrs: attrs, inner: inner };
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }

  // ---- In the page ----
  var packs = [];
  function record(li) { var at = li.getAttribute('data-l').split('.'); return packs[at[0]](+at[1]); }
  function fill(li) {
    if (!li.hasAttribute || !li.hasAttribute('data-l')) return li;
    var r = record(li);
    li.removeAttribute('data-l');
    Object.setPrototypeOf(li, HTMLLIElement.prototype);
    li.innerHTML = inner(r);
    api.drawn++;
    if (starredEvents() && isStarred(li)) mark(li);
    return li;
  }
  var starredEvents = function () { return false; }, isStarred = null, mark = null;
  // An empty card fills itself in when any code looks inside it.
  var Shell = Object.create(HTMLLIElement.prototype, {
    textContent: { get: function () { return fill(this).textContent; } },
    innerHTML: { get: function () { return fill(this).innerHTML; } },
    children: { get: function () { return fill(this).children; } }
  });
  ['querySelector', 'querySelectorAll', 'cloneNode'].forEach(function (k) {
    Shell[k] = function (a) { fill(this); return this[k](a); };
  });
  function arm(node) {
    node.querySelectorAll('li[data-l]').forEach(function (li) { if (Object.getPrototypeOf(li) !== Shell) Object.setPrototypeOf(li, Shell); });
    return node;
  }
  // A day file ({h: page skeleton, c: cards}) as HTML with empty cards in it
  function expand(text) {
    var d;
    if (!text) return '';
    try { d = JSON.parse(text); } catch (_) { return ''; }
    var read = reader(d.c), p = packs.push(read) - 1, i = 0;
    return d.h.replace(/\u0001(\d+);/g, function (_, n) {
      var out = '';
      for (n = +n; n > 0; n--, i++) out += '<li ' + attrs(read(i)) + ' data-l="' + p + '.' + i + '"></li>';
      return out;
    });
  }
  api.fill = fill; api.arm = arm; api.expand = expand; api.drawn = 0;
  api.stars = function (has, check, set) { starredEvents = has; isStarred = check; mark = set; };
  api.place = function (li) {
    if (li.hasAttribute('data-l')) { var r = record(li); if (!r.raw) return unescapeText(r.vn || ''); }
    var a = li.querySelector('.venue-link');
    return a ? a.textContent : '';
  };
  // Today's cards that aren't in the page as HTML join their lists, in order.
  var box = document.getElementById('lean-today');
  if (box) {
    var d = JSON.parse(box.textContent), read = reader(d.c), p = packs.push(read) - 1, i = 0;
    document.querySelectorAll('ul[data-mix]').forEach(function (ul) {
      var kept = Array.from(ul.children), k = 0, tmp = document.createElement('template'), html = '';
      ul.getAttribute('data-mix').split(' ').forEach(function (run) {
        var n = +run.slice(1);
        if (run.charAt(0) === 'k') { html += '<li data-kept="' + n + '"></li>'; return; }
        for (; n > 0; n--, i++) html += '<li ' + attrs(read(i)) + ' data-l="' + p + '.' + i + '"></li>';
      });
      tmp.innerHTML = html;
      tmp.content.querySelectorAll('li[data-kept]').forEach(function (hole) {
        var n = +hole.getAttribute('data-kept');
        hole.replaceWith.apply(hole, kept.slice(k, k += n));
      });
      ul.replaceChildren(tmp.content);
      ul.removeAttribute('data-mix');
    });
    box.remove();
    arm(document);
  }
  root.LEAN = api;
})(typeof window === 'object' ? window : this);
