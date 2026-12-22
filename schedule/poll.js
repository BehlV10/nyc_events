// The voting view of a shared My Schedule (PROTOTYPE, see poll-worker/README.md). schedule/index.html loads it for
// links like /p/<id> and hands over its own helpers, so days, times and calendar links match the normal page.
//
// This browser keeps, per poll, a random voter key (so a vote can be changed and isn't counted twice) and, for the
// person who made the poll, the owner key. There are no accounts and no cookies.
(function () {
  var KEY = 'nyc_polls', NAME = 'nyc_poll_name';
  var SAY = {
    closed: 'Voting has closed, so that one didn\u2019t count.', full: 'This poll already has 30 voters, which is the limit.',
    removed: 'The person who made this list took you off the poll.', slow: 'That was a lot of taps. Try again in a minute.',
    other: 'That didn\u2019t save. Check your signal and tap again.'
  };
  var THUMB = 'M7 10v11H3V10zM9 21h8.5a2.5 2.5 0 0 0 2.4-1.9l1.5-6A2.5 2.5 0 0 0 19 10h-5l.8-4.2A2.3 2.3 0 0 0 12.5 3L9 10z';

  function random() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (b) { return b.toString(16).padStart(2, '0'); }).join('');
  }

  // What this browser knows about its polls: {id: {voter, owner, sig, ends}}. Old ones go when their poll does.
  function keyring(store) {
    function all() {
      var polls = {};
      try { polls = JSON.parse(store.getItem(KEY)) || {}; } catch (e) {}
      Object.keys(polls).forEach(function (id) { if (!(polls[id].ends * 1000 > Date.now())) delete polls[id]; });
      return polls;
    }
    return {
      all: all,
      get: function (id) { return all()[id] || {}; },
      set: function (id, values) {
        var polls = all();
        polls[id] = Object.assign(polls[id] || {}, values);
        try { store.setItem(KEY, JSON.stringify(polls)); } catch (e) {}
      },
      drop: function (id) {
        var polls = all();
        delete polls[id];
        try { store.setItem(KEY, JSON.stringify(polls)); } catch (e) {}
      },
      name: function (value) {
        try { if (value !== undefined) store.setItem(NAME, value); return store.getItem(NAME) || ''; } catch (e) { return value || ''; }
      }
    };
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function button(cls, text, press) {
    var b = el('button', cls, text);
    b.type = 'button';
    b.addEventListener('click', press);
    return b;
  }
  function thumb() {
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    path.setAttribute('d', THUMB);
    svg.appendChild(path);
    return svg;
  }
  function names(list) {
    return list.length < 2 ? list.join('') : list.slice(0, -1).join(', ') + ' and ' + list[list.length - 1];
  }

  // o: {id, root, tools, link, store, fetch, title(text), sub(text), every (ms, 0 for never)}
  function mount(o) {
    var ring = keyring(o.store), T = o.tools, poll = null, rows = {}, picks = new Set(), dirty = false, timer = 0, lastTouch = Date.now(), dead = false;
    var top = el('section', 'poll-top'), days = el('section', 'days'), note = el('p', 'poll-note'), alertBox = el('p', 'poll-alert');
    alertBox.setAttribute('role', 'status');
    days.setAttribute('aria-label', 'Events to vote on');
    o.root.replaceChildren(top, alertBox, days, note);

    async function call(method, path, body) {
      var mine = ring.get(o.id), headers = {};
      if (mine.voter) headers['X-Voter'] = mine.voter;
      if (mine.owner) headers['X-Owner'] = mine.owner;
      if (body) headers['Content-Type'] = 'application/json';
      var r = await o.fetch('/api/poll/' + o.id + path, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined });
      var data = await r.json();
      if (!r.ok) throw new Error(data.error || 'other');
      return data;
    }

    function ended() {
      dead = true;
      ring.drop(o.id);
      o.title('This poll has ended');
      o.sub('Polls are deleted a day after their last event, or sooner if the person who made one deletes it.');
      o.root.replaceChildren();
    }

    function failed(error) {
      if (error.message === 'gone') return ended();
      alertBox.textContent = SAY[error.message] || SAY.other;
      dirty = false;
      if (SAY[error.message]) refresh();
      else if (poll) { picks = myPicks(); draw(); }
    }

    function myPicks() {
      var me = poll.voters.find(function (v) { return v.i === poll.me; });
      return new Set(me ? me.picks : []);
    }

    // Everyone's picks, with this browser's latest taps already counted.
    function fans(i) {
      return people(poll.voters.filter(function (v) { return v.i === poll.me ? picks.has(i) : v.picks.indexOf(i) !== -1; }));
    }
    function people(list) {   // "You" comes first
      return (list.some(function (v) { return v.i === poll.me; }) ? ['You'] : [])
        .concat(list.filter(function (v) { return v.i !== poll.me; }).map(function (v) { return v.name; }));
    }

    function take(data) {
      poll = data;
      if (!dirty) picks = myPicks();
      if (!Object.keys(rows).length) build();
      draw();
    }

    async function refresh() {
      if (dead) return;
      try { var data = await call('GET', ''); if (!dirty) take(data); } catch (e) { if (e.message === 'gone') ended(); }
    }

    function build() {
      var events = T.clean({ e: poll.e }), groups = T.groupDays(events);
      if (!events.length) return ended();
      o.title(T.headingFor(poll.n, events, groups));
      o.sub(T.span(events, groups));
      groups.forEach(function (day) {
        var box = el('article', 'day'), list = el('ol');
        box.appendChild(el('h2', '', day.label));
        day.events.forEach(function (ev) {
          var item = T.eventItem(ev), row = { ev: ev, item: item }, b = button('thumb', '', function () { tap(ev.i); });
          row.count = el('span');
          b.append(thumb(), row.count);
          row.button = b;
          row.fans = el('div', 'fans');
          row.cal = item.querySelector('.cal');
          var words = el('div', 'words');
          words.append.apply(words, Array.from(item.childNodes));
          words.insertBefore(row.fans, row.cal);
          item.classList.add('vote');
          item.append(words, b);
          rows[ev.i] = row;
          list.appendChild(item);
        });
        box.appendChild(list);
        days.appendChild(box);
      });
    }

    function draw() {
      var most = 0, ids = Object.keys(rows).map(Number);
      ids.forEach(function (i) { most = Math.max(most, fans(i).length); });
      ids.forEach(function (i) {
        var row = rows[i], who = fans(i), on = picks.has(i);
        row.button.setAttribute('aria-pressed', on ? 'true' : 'false');
        row.button.setAttribute('aria-label', (on ? 'Take back your vote for ' : 'Vote for ') + row.ev.title + ', ' + who.length + (who.length === 1 ? ' vote' : ' votes'));
        row.button.disabled = poll.closed;
        row.count.textContent = who.length;
        row.fans.textContent = names(who);
        row.item.classList.toggle('lead', most > 1 && who.length === most);
        row.cal.hidden = !(on || poll.closed);
      });
      drawTop(ids);
      note.textContent = 'Anyone with this link can see the list and the first names on it. It\u2019s all deleted on ' +
        T.fmt(poll.ends, { weekday: 'long', month: 'short', day: 'numeric' }) + '.';
    }

    function drawTop(ids) {
      var n = poll.voters.length, held = top.contains(document.activeElement) && document.activeElement.dataset.a;
      top.replaceChildren();
      top.className = 'poll-top' + (poll.owner || poll.closed ? ' panel' : '');
      var who = people(poll.voters);
      if (!poll.owner && !poll.closed) {
        top.appendChild(el('p', 'ask', 'Tap a thumbs up on what you\u2019d go to.'));
        top.appendChild(el('p', 'who', n ? names(who) + (n === 1 && who[0] !== 'You' ? ' has voted.' : ' have voted.') : 'No votes yet, so yours is the first.'));
        if (poll.me) top.appendChild(act('Take my votes off', 'leave', 'quiet', async function () {
          dirty = false; picks = new Set();
          take(await call('DELETE', '/vote'));
        }));
        return;
      }
      top.appendChild(el('h2', '', poll.closed ? 'Voting is closed' : n ? n + (n === 1 ? ' person has voted' : ' people have voted') : 'No votes yet'));
      var ranked = ids.map(function (i) { return { row: rows[i], who: fans(i) }; }).filter(function (r) { return r.who.length; })
        .sort(function (a, b) { return b.who.length - a.who.length || a.row.ev.epoch - b.row.ev.epoch; }).slice(0, 3);
      if (ranked.length) {
        var board = el('ol', 'board');
        ranked.forEach(function (r) {
          var li = el('li'), bar = el('span', 'bar'), ev = r.row.ev;
          bar.style.width = Math.round(100 * r.who.length / n) + '%';
          li.append(bar, el('b', '', ev.title), el('span', 'score', r.who.length + ' of ' + n),
            el('span', 'when', T.fmt(ev.epoch, { weekday: 'short' }) + (ev.untimed ? '' : ' ' + T.timeLabel(ev.epoch)) + (ev.venue ? ' \u00b7 ' + ev.venue : '')));
          board.appendChild(li);
        });
        top.appendChild(board);
      } else if (poll.owner && !poll.closed) {
        top.appendChild(el('p', 'who', 'Send the link to your group. Votes show up here as friends tap.'));
      }
      if (poll.owner) {
        var bar = el('div', 'actions');
        if (!poll.closed) bar.appendChild(act('Copy link', 'copy', 'btn primary', async function (b) {
          await navigator.clipboard.writeText(o.link);
          b.textContent = 'Copied';
        }));
        bar.appendChild(act(poll.closed ? 'Open voting again' : 'Close voting', 'close', 'btn', async function () {
          await call('POST', '/close', { closed: !poll.closed });
          await refresh();
        }));
        bar.appendChild(act('Delete poll', 'delete', 'btn', async function (b) {
          if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = 'Delete it for everyone?'; return; }
          await call('DELETE', '');
          ended();
        }));
        top.appendChild(bar);
        var others = poll.voters.filter(function (v) { return v.i !== poll.me; });
        if (others.length) {
          var known = el('p', 'people', 'Someone you don\u2019t know? Take them off: ');
          others.forEach(function (v) {
            known.appendChild(act(v.name + ' \u00d7', 'drop' + v.i, 'chip', async function () { await call('DELETE', '/voters/' + v.i); await refresh(); }));
            known.lastChild.setAttribute('aria-label', 'Remove ' + v.name + ' and their votes');
          });
          top.appendChild(known);
        }
      }
      if (held) { var again = top.querySelector('[data-a="' + held + '"]'); if (again) again.focus(); }
    }

    function act(text, key, cls, press) {
      var b = button(cls, text, async function () {
        alertBox.textContent = '';
        lastTouch = Date.now();
        try { await press(b); } catch (e) { failed(e); }
      });
      b.dataset.a = key;
      return b;
    }

    function tap(i) {
      lastTouch = Date.now();
      alertBox.textContent = '';
      if (!poll.me && !ring.name()) return askName(i);
      if (picks.has(i)) picks.delete(i); else picks.add(i);
      if (!poll.me) {   // the first tap: join at once, so the name shows and a second tap isn't a second person
        poll.me = -1;
        poll.voters.push({ i: -1, name: ring.name(), picks: [] });
      }
      dirty = true;
      draw();
      clearTimeout(timer);
      timer = setTimeout(save, 700);   // several quick taps go as one request
    }

    async function save() {
      if (!ring.get(o.id).voter) ring.set(o.id, { voter: random(), ends: poll.ends });
      var sent = Array.from(picks);
      try {
        var data = await call('PUT', '/vote', { name: ring.name(), picks: sent });
        if (sent.length === picks.size && sent.every(function (i) { return picks.has(i); })) dirty = false;
        data.owner = poll.owner;   // the vote's answer doesn't check the owner key
        take(data);
      } catch (e) { failed(e); }
    }

    function askName(i) {
      var old = days.querySelector('.name-form');
      if (old) old.remove();
      var form = el('form', 'name-form'), label = el('label', '', 'Your first name, so your friends know who voted'), input = el('input'), go = el('button', 'btn primary', 'Vote');
      input.maxLength = 24; input.autocomplete = 'given-name'; input.required = true;
      input.id = 'poll-name-' + o.id;
      label.htmlFor = input.id;
      go.type = 'submit';
      form.append(label, input, go);
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var value = input.value.trim();
        if (!value) return input.focus();
        ring.name(value);
        form.remove();
        tap(i);
        rows[i].button.focus();
      });
      rows[i].item.appendChild(form);
      input.focus();
    }

    // Fresh votes while someone is looking: every 20 seconds, and it stops 10 minutes after the last tap.
    if (o.every) {
      setInterval(function () { if (!document.hidden && !dirty && Date.now() - lastTouch < 600000) refresh(); }, o.every);
      document.addEventListener('visibilitychange', function () { if (!document.hidden) { lastTouch = Date.now(); refresh(); } });
    }
    return { ready: call('GET', '').then(take, failed), refresh: refresh };
  }

  window.NYCPoll = { mount: mount, keyring: keyring };
})();
