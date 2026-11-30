// Share and vote pages. Everything a shared list needs is in the link after
// "#"; a vote is read from and sent to Supabase through three functions
// (see supabase/setup.sql in the app repo).
(function () {
  var root = document.getElementById('sv');
  var C = window.SV || {};
  var kind = root.getAttribute('data-kind');

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function flag(iso) {
    iso = String(iso || '').toUpperCase();
    if (!/^[A-Z]{2}$/.test(iso)) return '🌏';
    return String.fromCodePoint(0x1f1e6 + iso.charCodeAt(0) - 65, 0x1f1e6 + iso.charCodeAt(1) - 65);
  }
  function hours(h) {
    var m = Math.round(Number(h) * 60);
    if (!m) return '';
    return Math.floor(m / 60) ? Math.floor(m / 60) + 'h ' + (m % 60) + 'm' : (m % 60) + 'm';
  }
  function store(key, value) {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, value);
    } catch (e) {}
    return null;
  }
  function cta() {
    return '<div class="sv-cta"><b>Find your own getaways</b><p>' + esc(C.name) +
      ' shows where you can fly by budget, flight time and passport.</p>' +
      '<a class="sv-go" href="index.html">Get ' + esc(C.name) + '</a></div>';
  }
  function msg(text) {
    root.innerHTML = '<p class="sv-msg">' + esc(text) + '</p>' + cta();
  }

  // ------------------------------------------------------------ shared list
  function showShare() {
    var data;
    try {
      var b64 = location.hash.slice(1).replace(/-/g, '+').replace(/_/g, '/');
      while (b64.length % 4) b64 += '=';
      var bytes = Uint8Array.from(atob(b64), function (c) { return c.charCodeAt(0); });
      data = JSON.parse(new TextDecoder().decode(bytes));
    } catch (e) {
      return msg('This link looks broken. Ask your friend to share it again.');
    }
    var places = (data.p || []).slice(0, 10);
    var html = '<p class="eyebrow">Shared from ' + esc(C.name) + '</p>' +
      '<h1>' + (places.length === 1 ? esc(places[0][0]) : places.length + ' getaways') + '</h1>' +
      '<p class="sub">Flying from ' + esc(data.f) + '</p>';
    places.forEach(function (p) {
      var slug = (C.guides || {})[String(p[0]).toLowerCase() + '|' + String(p[1]).toLowerCase()];
      html += '<div class="sv-card"><span class="sv-flag">' + flag(p[2]) + '</span><div class="sv-main">' +
        '<div class="sv-name">' + esc(p[0]) + '</div><div class="sv-det">' + esc(p[1]) +
        (hours(p[3]) ? ' · ✈ ' + hours(p[3]) : '') + '</div>' +
        (slug ? '<a class="sv-guide" href="guides/' + esc(slug) + '.html">Read the guide →</a>' : '') +
        '</div>' + (p[4] ? '<span class="sv-price">' + esc(p[4]) + '</span>' : '') + '</div>';
    });
    if (places.some(function (p) { return p[4]; })) {
      html += '<p class="sv-note">Prices are return-flight estimates seen recently. The real price is on the booking site.</p>';
    }
    root.innerHTML = html + cta();
  }

  // ------------------------------------------------------------ group vote
  var id = location.hash.slice(1);
  var voter = store('gw_voter');
  if (!voter) {
    var a = new Uint8Array(15);
    crypto.getRandomValues(a);
    voter = Array.from(a, function (n) { return (n % 36).toString(36); }).join('');
    store('gw_voter', voter);
  }
  var poll = null, picked = null, busy = false, error = '';

  function rpc(fn, args) {
    return fetch(C.supabaseUrl + '/rest/v1/rpc/' + fn, {
      method: 'POST',
      headers: { apikey: C.supabaseKey, Authorization: 'Bearer ' + C.supabaseKey, 'Content-Type': 'application/json' },
      body: JSON.stringify(args),
    }).then(function (r) {
      if (!r.ok) throw new Error('server ' + r.status);
      return r.json();
    });
  }
  function load() {
    return rpc('get_poll', { p_id: id, p_voter: voter }).then(function (p) {
      if (!p) return msg('This vote has been deleted.');
      poll = p;
      render();
    }, function () {
      if (!poll) msg("Couldn't load the vote. Check your connection and refresh the page.");
    });
  }
  function render() {
    var votes = poll.votes || [];
    var mine = (votes.filter(function (v) { return v.mine; })[0] || {}).place || null;
    var choice = picked || mine;
    var count = function (pid) { return votes.filter(function (v) { return v.place === pid; }).length; };
    var most = Math.max.apply(null, [0].concat(poll.places.map(function (p) { return count(p.id); })));
    var tops = poll.places.filter(function (p) { return most && count(p.id) === most; });
    var leader = tops.length === 1 ? tops[0].id : null;
    var html = '<p class="eyebrow">' + esc(poll.title) + '</p><h1>Where should we go?</h1>' +
      '<p class="sub">' + (votes.length ? votes.length + (votes.length === 1 ? ' vote' : ' votes') + ' so far' : 'No votes yet. Be the first.') +
      (poll.origin ? ' · flying from ' + esc(poll.origin) : '') + '</p>';
    poll.places.forEach(function (p) {
      var n = count(p.id);
      var who = votes.filter(function (v) { return v.place === p.id; }).map(function (v) { return v.name; }).join(', ');
      var det = [hours(p.hours) && '✈ ' + hours(p.hours), p.price].filter(Boolean).join(' · ');
      html += '<button type="button" class="sv-card' + (p.id === choice ? ' picked' : '') + (p.id === leader ? ' lead' : '') +
        '" data-id="' + esc(p.id) + '" aria-pressed="' + (p.id === choice) + '"><span class="sv-flag">' + flag(p.iso) + '</span>' +
        '<span class="sv-main"><span class="sv-name" style="display:block">' + esc(p.name) + (p.id === leader ? ' 🏆' : '') + '</span>' +
        (det ? '<span class="sv-det">' + esc(det) + '</span>' : '') +
        '<span class="sv-bar" style="display:block"><i style="width:' + (most ? Math.round(n * 100 / most) : 0) + '%"></i></span>' +
        (who ? '<span class="sv-who" style="display:block">' + esc(who) + '</span>' : '') +
        '</span><span class="sv-count">' + n + '</span></button>';
    });
    var name = store('gw_name') || '';
    var place = poll.places.filter(function (p) { return p.id === choice; })[0];
    var changed = choice && choice !== mine;
    html += '<label for="sv-name">Your name</label><input id="sv-name" maxlength="30" autocomplete="given-name" placeholder="So your friends know who voted" value="' + esc(name) + '">' +
      '<button type="button" class="sv-go' + (place && !changed ? ' done' : '') + '" id="sv-vote"' + (changed && !busy ? '' : ' disabled') + '>' +
      (busy ? 'Sending…' : place ? (changed ? 'Vote for ' + esc(place.name) : 'You voted for ' + esc(place.name)) : 'Tap a place to vote') + '</button>' +
      '<p class="sv-note">' + (error ? esc(error) : mine ? 'You can change your vote any time. Votes update by themselves.' : 'No app or sign-up needed.') + '</p>';
    root.innerHTML = html + cta();
    var input = document.getElementById('sv-name');
    input.addEventListener('input', function () { store('gw_name', input.value.trim()); });
    Array.prototype.forEach.call(root.querySelectorAll('button.sv-card'), function (b) {
      b.addEventListener('click', function () {
        store('gw_name', input.value.trim());
        picked = b.getAttribute('data-id');
        error = '';
        render();
      });
    });
    document.getElementById('sv-vote').addEventListener('click', function () {
      var n = input.value.trim();
      if (!n) {
        error = 'Type your name first.';
        input.focus();
        return render();
      }
      store('gw_name', n);
      busy = true;
      render();
      rpc('cast_vote', { p_id: id, p_voter: voter, p_name: n, p_place: choice }).then(function (p) {
        busy = false;
        picked = null;
        error = '';
        if (p) poll = p;
        render();
      }, function () {
        busy = false;
        error = "Couldn't send your vote. Check your connection and try again.";
        render();
      });
    });
  }
  function showVote() {
    if (!C.supabaseUrl || !C.supabaseKey) return msg("Voting isn't open yet. Please check back soon.");
    if (!id) return msg('This link is missing the vote. Ask your friend to share it again.');
    root.innerHTML = '<p class="sv-msg">Loading the vote…</p>';
    load();
    // Pick up friends' votes every 15 seconds, unless you are typing.
    setInterval(function () {
      if (!busy && document.activeElement && document.activeElement.id !== 'sv-name') load();
    }, 15000);
  }

  if (kind === 'share') showShare(); else showVote();
})();
