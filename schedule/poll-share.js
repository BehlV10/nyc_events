// "Let friends vote" in the My Schedule share window (PROTOTYPE, friend_polls.py). Ticking it makes a poll from the
// same events the normal link carries and swaps that link for the poll's short one. Unticking puts the long link back.
(function () {
  var link = document.getElementById('schedule-share-link'), open = document.getElementById('schedule-share-open'),
    name = document.getElementById('schedule-share-name'), copy = document.getElementById('schedule-share-copy');
  if (!link || !window.NYCPoll) return;
  var ring = NYCPoll.keyring(localStorage), long = '';
  var row = document.createElement('label'), box = document.createElement('input'), words = document.createElement('span'), more = document.createElement('small');
  row.className = 'poll-toggle';
  row.htmlFor = box.id = 'schedule-share-poll';
  box.type = 'checkbox';
  words.textContent = 'Let friends vote on these';
  more.setAttribute('role', 'status');
  row.append(box, words, more);
  name.after(row);
  var css = document.createElement('style');
  css.textContent = '.poll-toggle{display:grid;grid-template-columns:auto minmax(0,1fr);gap:2px 10px;align-items:center;margin-top:10px;font-weight:700;cursor:pointer}' +
    '.schedule-share-card .poll-toggle input{width:20px;height:20px;margin:0;accent-color:var(--accent)}.poll-toggle small{grid-column:2;font-size:13px;font-weight:400;color:var(--muted)}';
  document.head.append(css);
  var IDLE = 'They tap a thumbs up on what they\u2019d go to, no account needed.';
  more.textContent = IDLE;

  function events() {
    var keys = JSON.parse(localStorage.getItem('nyc_starred_events') || '[]'), all = JSON.parse(localStorage.getItem('nyc_schedule_events') || '{}');
    return keys.map(function (k) { return all[k]; }).filter(function (r) { return Array.isArray(r) && r[1] > Date.now() / 1000 - 86400; })
      .sort(function (a, b) { return a[1] - b[1]; });
  }
  function show(url) { link.value = url; open.href = url; }
  function reset() { box.checked = false; box.disabled = false; name.disabled = false; more.textContent = IDLE; }

  box.addEventListener('change', async function () {
    if (!box.checked) { show(long); reset(); return; }
    long = link.value;
    var list = { n: name.value.trim(), e: events() }, sig = JSON.stringify(list), known = ring.all();
    var id = Object.keys(known).find(function (k) { return known[k].sig === sig; });   // the same list opens the same poll
    box.disabled = copy.disabled = name.disabled = true;
    try {
      if (!id) {
        more.textContent = 'Making your poll\u2026';
        var r = await fetch('/api/poll', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(list) });
        if (!r.ok) throw new Error();
        var made = await r.json();
        id = made.id;
        ring.set(id, { owner: made.key, sig: sig, ends: made.ends });
        if (list.n && !ring.name()) ring.name(list.n);
      }
      show(location.origin + '/p/' + id);
      more.textContent = 'Anyone with this link can see the list, vote and see first names. It\u2019s deleted a day after the last event.' +
        (list.e.length > 25 ? ' Polls hold 25 events, so the later ones were left out.' : '');
    } catch (e) {
      reset();
      more.textContent = 'That didn\u2019t work just now, so here\u2019s the normal link.';
    }
    box.disabled = copy.disabled = false;
  });
  document.getElementById('schedule-share').addEventListener('click', reset);   // the page refills the long link itself
})();
