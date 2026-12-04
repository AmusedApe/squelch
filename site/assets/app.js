/* Squelch — page logic. Reads window.SQUELCH_DATA (written by tools/update.py). */
(function () {
  "use strict";
  var D = window.SQUELCH_DATA;
  var $ = function (id) { return document.getElementById(id); };
  if (!D || !D.shows) {
    $("onair").innerHTML = '<span class="dot off">no data yet</span><h2>Run the updater</h2><p class="lab">see the readme</p>';
    return;
  }
  var SITE = D.site || {};
  var DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
  var PLAY = '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24"><path d="M6 4l14 8-14 8z"/></svg>';

  // ---------- small helpers ----------
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function safeUrl(u) {           // only web links, or files that ship with the site
    u = String(u || "").trim();
    if (/^https?:\/\//i.test(u)) return u;
    if (/^(assets|data)\//.test(u)) return u;
    return "";
  }
  function hhmm(d) { return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }); }
  function clock(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? h + ":" + ("0" + m).slice(-2) : m) + ":" + ("0" + s).slice(-2);
  }
  function ago(iso) {
    if (!iso) return "";
    var days = (Date.now() - new Date(iso).getTime()) / 864e5;
    if (days < 1) return "today";
    if (days < 2) return "yesterday";
    if (days < 14) return Math.floor(days) + " days ago";
    return Math.floor(days / 7) + " weeks ago";
  }
  function initials(name) {
    return name.replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).slice(0, 2).map(function (w) { return w.charAt(0); }).join("").toUpperCase();
  }

  // ---------- time zones ----------
  // Offset (ms) of a time zone from UTC at a given instant.
  function tzOffset(ms, tz) {
    var p = {};
    new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" })
      .formatToParts(new Date(ms)).forEach(function (x) { p[x.type] = +x.value; });
    return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(ms / 1000) * 1000;
  }
  // The next time a weekly slot happens (or the one in progress), as real instants.
  function occurrence(slot, now) {
    var tz = slot.tz || "America/New_York";
    var hm = slot.time.split(":"), len = (slot.hours || 2) * 36e5;
    var local = new Date(now + tzOffset(now, tz));           // "now" on that zone's wall clock
    var add = (DAYS.indexOf(slot.day) - local.getUTCDay() + 7) % 7;
    for (var k = -1; k < 2; k++) {
      var wall = Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate() + add + k * 7, +hm[0], +hm[1]);
      var start = wall - tzOffset(wall, tz);
      start = wall - tzOffset(start, tz);                    // second pass settles daylight-saving edges
      if (start + len > now) return { start: start, end: start + len };
    }
    return null;
  }

  // ---------- gather what's on ----------
  var now = Date.now(), events = [];
  D.shows.forEach(function (s) {
    (s.schedule || []).forEach(function (slot) {
      var o = occurrence(slot, now);
      if (o) events.push({ show: s, start: o.start, end: o.end, label: slot.label || "", kind: "live" });
    });
    (s.live || []).forEach(function (li) {                   // live items announced in the show's own feed
      var st = li.start ? Date.parse(li.start) : NaN, en = li.end ? Date.parse(li.end) : NaN;
      if (li.status === "live") events.push({ show: s, start: isNaN(st) ? now : st, end: isNaN(en) ? now + 36e5 : en, label: li.title, kind: "feedlive", item: li });
      else if (li.status === "pending" && !isNaN(st) && st > now && st < now + 14 * 864e5)
        events.push({ show: s, start: st, end: isNaN(en) ? st + 72e5 : en, label: li.title, kind: "announced", item: li });
    });
  });
  events.sort(function (a, b) { return a.start - b.start; });
  var liveNow = events.filter(function (e) { return e.kind === "feedlive"; })[0] ||
                events.filter(function (e) { return e.start <= now && now < e.end; })[0];

  // ---------- player ----------
  // A "tour" is anything that moves on by itself: the dial, or playing every take on a topic.
  var aud = $("aud"), player = $("player"), tour = null, locked = false;
  function setLocked(v) {
    locked = v;
    $("pstay").setAttribute("aria-pressed", v ? "true" : "false");
    $("pstay").textContent = v ? "✓ staying" : "stay here";
    $("keep").setAttribute("aria-pressed", v ? "true" : "false");
    $("keep").textContent = v ? "✓ staying on this episode" : "► keep listening";
  }
  function setTour(t) {
    tour = t;
    $("pnext").hidden = $("pstay").hidden = !t;
    if (!t || t.kind !== "dial") $("rig").classList.remove("playing-dial");
    if (!t) setLocked(false);
  }
  function play(meta) {
    var url = safeUrl(meta.audio);
    if (!url) return;
    var inline = window.SQUELCH_INLINE && window.SQUELCH_INLINE[url.split("?")[0]];   // single-file build carries its own audio
    aud.src = inline || (url + (meta.t ? "#t=" + Math.floor(meta.t) : ""));
    $("ptitle").textContent = meta.title;
    $("psub").textContent = meta.sub || "";
    player.hidden = false;
    document.body.classList.add("playing");
    if (meta.t) aud.addEventListener("loadedmetadata", function seek() {   // some servers ignore #t=
      aud.removeEventListener("loadedmetadata", seek);
      if (Math.abs(aud.currentTime - meta.t) > 2) { try { aud.currentTime = meta.t; } catch (e) {} }
    });
    var p = aud.play();
    if (p && p.catch) p.catch(function () { $("psub").textContent = "press play to start · " + (meta.sub || ""); });
  }
  $("pclose").addEventListener("click", function () {
    aud.pause(); aud.removeAttribute("src"); aud.load();
    player.hidden = true; document.body.classList.remove("playing");
    setTour(null);
  });
  $("pnext").addEventListener("click", function () { if (tour) tour.next(); });
  $("pstay").addEventListener("click", function () { setLocked(!locked); });
  aud.addEventListener("timeupdate", function () {
    if (tour && !locked && tour.end && aud.currentTime >= tour.end) tour.next();
  });
  aud.addEventListener("ended", function () { if (tour && !locked) tour.next(); });
  aud.addEventListener("pause", function () { $("rig").classList.remove("playing-dial"); });
  aud.addEventListener("playing", function () { if (tour && tour.kind === "dial") $("rig").classList.add("playing-dial"); });

  // ---------- on air ----------
  function renderOnAir(streamTitle) {
    var h, streamPage = safeUrl(SITE.stream_page) || "#";
    if (liveNow) {
      var s = liveNow.show, stream = liveNow.item && safeUrl(liveNow.item.stream);
      h = '<div class="row"><span class="dot">live now</span><span class="lab">' + (liveNow.kind === "feedlive" ? "the show says it's live" : "scheduled slot") + '</span></div>' +
        '<h2>' + esc(s.name) + '</h2><p class="lab">' + esc(liveNow.label || ("until about " + hhmm(new Date(liveNow.end)))) + '</p><div class="acts">' +
        (stream ? '<button class="btn y" type="button" id="livebtn">► listen live</button>' : '<a class="btn y" href="' + esc(streamPage) + '">► listen on voidzero</a>') +
        '<a class="btn" href="#show-' + esc(s.id) + '">about the show</a></div>';
    } else {
      h = '<div class="row"><span class="dot off">on the stream now</span><span class="lab">voidzero community radio</span></div>' +
        '<h2>' + esc(streamTitle || "Shows and music, around the clock") + '</h2><p class="lab">nothing scheduled live right now</p><div class="acts">' +
        '<a class="btn y" href="' + esc(streamPage) + '">► listen on voidzero</a><a class="btn" href="#crosstalk">hear the takes</a></div>';
    }
    $("onair").innerHTML = h;
    var b = $("livebtn");
    if (b) b.addEventListener("click", function () { setTour(null); play({ audio: liveNow.item.stream, title: liveNow.show.name, sub: "live" }); });
  }
  renderOnAir(D.now_playing && D.now_playing.title);
  if (!liveNow && SITE.stream_status && window.fetch) {      // try for a fresher "now playing"; fine if the stream doesn't allow it
    var ctl = window.AbortController ? new AbortController() : null;
    if (ctl) setTimeout(function () { ctl.abort(); }, 5000);
    fetch(SITE.stream_status, ctl ? { signal: ctl.signal } : {}).then(function (r) { return r.json(); }).then(function (j) {
      var src = j && j.icestats && j.icestats.source;
      if (!src) return;
      if (!Array.isArray(src)) src = [src];
      var pick = src.filter(function (x) { return /\/radio/.test(x.listenurl || ""); })[0] || src[0];
      if (pick && pick.title) renderOnAir(pick.title);
    }).catch(function () {});
  }

  // ---------- live next ----------
  var upcoming = events.filter(function (e) { return e.start > now; }).slice(0, 4);
  $("nextlist").innerHTML = upcoming.length ? upcoming.map(function (e) {
    var d = new Date(e.start);
    return '<li><time datetime="' + d.toISOString() + '">' + DAYS[d.getDay()] + " " + hhmm(d) + '</time><span>' + esc(e.show.name) + '</span></li>';
  }).join("") : '<li><span class="lab">no live slots listed yet</span></li>';

  // ---------- schedule ----------
  (function () {
    var html = "", start = new Date(); start.setHours(0, 0, 0, 0);
    for (var i = 0; i < 7; i++) {
      var d0 = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i).getTime();
      var d1 = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i + 1).getTime();
      var rows = events.filter(function (e) { return (e.start >= d0 && e.start < d1) || (i === 0 && e.start < d0 && e.end > now); });
      var day = new Date(d0);
      html += '<div class="day' + (i === 0 ? " today" : "") + '"><h3>' + DAYS[day.getDay()] + '<small>' + (i === 0 ? "today · " : "") +
        day.toLocaleDateString([], { month: "short", day: "numeric" }) + '</small></h3><div>';
      if (!rows.length) html += '<div class="empty">nothing listed</div>';
      rows.forEach(function (e) {
        var on = e.start <= now && now < e.end;
        html += '<div class="slot"><time datetime="' + new Date(e.start).toISOString() + '">' + hhmm(new Date(e.start)) + '</time>' +
          '<a href="#show-' + esc(e.show.id) + '">' + esc(e.show.name) + (e.label ? '<small>' + esc(e.label) + '</small>' : "") + '</a>' +
          '<span class="tag ' + (on ? "now" : "live") + '">' + (on ? "on now" : e.kind === "announced" ? "announced" : "live") + '</span></div>';
      });
      html += '</div></div>';
    }
    $("sched").innerHTML = html;
    try {
      $("tz").textContent = "times shown for " + Intl.DateTimeFormat().resolvedOptions().timeZone.replace(/_/g, " ").toLowerCase();
    } catch (e) {}
    var full = { sun: "Sundays", mon: "Mondays", tue: "Tuesdays", wed: "Wednesdays", thu: "Thursdays", fri: "Fridays", sat: "Saturdays" };
    var drift = D.shows.filter(function (s) { return !(s.schedule || []).length; });
    $("drift").innerHTML = drift.map(function (s) {
      var c = s.cadence, bits = [];
      if (c && c.usual_day) bits.push("usually " + full[c.usual_day]);
      else if (c && c.every_days) bits.push("about every " + Math.round(c.every_days) + " days");
      if (c && c.last) bits.push("last " + ago(c.last));
      if (!bits.length && s.note) bits.push(s.note.toLowerCase());
      return '<li><a href="#show-' + esc(s.id) + '">' + esc(s.name) + '<span>' + esc(bits.join(" · ")) + '</span></a></li>';
    }).join("") || '<li class="lab">every show has a slot</li>';
  })();

  // ---------- the dial ----------
  var pool = D.shows.filter(function (s) { return (s.episodes || []).some(function (e) { return safeUrl(e.audio); }); });
  var turn = 0, cur = -1, HOP = 150, SKIP = /^(intro|outro|open|close|credits|donations?|end of show|pre-?show|start)\b/i;
  function spin() {
    if (!pool.length) { $("dshow").textContent = "No episodes yet"; $("dep").textContent = "Run the updater to load the shows."; return; }
    var n; do { n = Math.floor(Math.random() * pool.length); } while (pool.length > 1 && n === cur);
    cur = n;
    var s = pool[n];
    var eps = s.episodes.filter(function (e) { return safeUrl(e.audio); });
    var withCh = eps.filter(function (e) { return (e.chapters || []).length > 1; });
    var ep = (withCh.length ? withCh : eps)[Math.floor(Math.random() * (withCh.length || Math.min(eps.length, 2)))];
    var ch = ep.chapters || [], good = ch.filter(function (c) { return !SKIP.test(c.title); });
    var c = (good.length ? good : ch)[Math.floor(Math.random() * (good.length || ch.length))] || null;
    var idx = c ? ch.indexOf(c) : -1, from = 0, end = null, where;
    if (c) {                                   // a named segment
      from = c.t; end = ch[idx + 1] ? ch[idx + 1].t : c.t + HOP;
      where = "segment: " + c.title + " · from " + clock(c.t);
    } else if ((ep.stops || []).length) {      // the start of a sentence, from the transcript
      from = ep.stops[Math.floor(Math.random() * ep.stops.length)]; end = from + HOP;
      where = "dropped in at " + clock(from);
    } else if (ep.duration > 600) {            // nothing to go on: land somewhere in the middle, like a real dial
      from = Math.floor(ep.duration * (0.1 + Math.random() * 0.7)); end = from + HOP;
      where = "dropped in at " + clock(from);
    } else { where = "from the start of the latest episode"; }
    setLocked(false);
    setTour({ kind: "dial", end: end, next: spin });
    turn += 140 + Math.random() * 260;
    $("knob").style.transform = "rotate(" + turn + "deg)";
    $("needle").style.left = (6 + n * (88 / Math.max(1, pool.length - 1))) + "%";
    $("freq").textContent = "ch " + ("0" + (n + 1)).slice(-2) + " / " + ("0" + pool.length).slice(-2);
    $("dshow").textContent = s.name;
    $("dep").textContent = ep.title;
    $("dch").textContent = where;
    var L = [];
    if (safeUrl(s.website)) L.push('<a href="' + esc(safeUrl(s.website)) + '">show website</a>');
    if (safeUrl(s.apple)) L.push('<a href="' + esc(safeUrl(s.apple)) + '">apple podcasts</a>');
    if (safeUrl(s.support)) L.push('<a href="' + esc(safeUrl(s.support)) + '">support this show</a>');
    L.push('<a href="#show-' + esc(s.id) + '">more</a>');
    $("dlinks").innerHTML = L.join("");
    play({ audio: ep.audio, t: from, title: s.name, sub: ep.title });
  }
  $("knob").addEventListener("click", spin);
  $("spin").addEventListener("click", spin);
  $("keep").addEventListener("click", function () { setLocked(!locked); });
  if (pool.length) $("freq").textContent = "ch -- / " + ("0" + pool.length).slice(-2);

  // ---------- crosstalk ----------
  var byId = {}; D.shows.forEach(function (s) { byId[s.id] = s; });
  var topics = D.topics || [];
  function playTake(tp, k, touring) {
    var g = tp.segments[k], sh = byId[g.show] || { name: g.show };
    var timed = tp.segments.filter(function (x) { return x.timed; });
    if (touring) {
      var pos = timed.indexOf(g);
      setTour({ kind: "takes", end: g.end || g.t + 150, next: function () {
        var nxt = timed[(pos + 1) % timed.length];
        if (pos + 1 >= timed.length) { setTour(null); $("psub").textContent = "that was every take on " + tp.label; return; }
        playTake(tp, tp.segments.indexOf(nxt), true);
      } });
      play({ audio: g.audio, t: g.t, title: sh.name, sub: tp.label + " · take " + (pos + 1) + " of " + timed.length });
    } else {
      setTour(null);
      play({ audio: g.audio, t: g.t, title: sh.name, sub: tp.label + " · " + g.episode });
    }
    Array.prototype.forEach.call(document.querySelectorAll("#segs .seg"), function (el, j) { el.classList.toggle("on", j === k); });
  }
  function showTopic(i) {
    var tp = topics[i], nTimed = tp.segments.filter(function (x) { return x.timed; }).length;
    Array.prototype.forEach.call(document.querySelectorAll("#tlist button"), function (b, j) { b.setAttribute("aria-pressed", j === i ? "true" : "false"); });
    var WHERE = { chapter: "from ", spoken: "comes up at ", notes: "in the show notes · plays from the start" };
    $("segs").innerHTML = '<a class="lab backtop" href="#tlist">‹ all topics</a><span class="lab">' + tp.count + ' shows on</span><h3>' + esc(tp.label) + '</h3>' +
      (nTimed > 1 ? '<button class="btn y" type="button" id="playall">► play all ' + nTimed + ' takes</button><p class="lab hint">about two minutes each, back to back. press “stay here” to hear one out.</p>' : "") +
      tp.segments.map(function (g, k) {
        var s = byId[g.show] || { name: g.show };
        return '<div class="seg"><button class="playbtn" type="button" data-k="' + k + '" aria-label="Play the ' + esc(s.name) + ' take">' + PLAY + '</button>' +
          '<div><b>' + esc(s.name) + '</b>' + (g.quote ? '<q>' + esc(g.quote) + '</q>' : "") +
          '<small>' + esc(WHERE[g.src] + (g.timed ? clock(g.t) : "")) + ' · ' + esc(g.episode) + '</small></div></div>';
      }).join("");
    Array.prototype.forEach.call(document.querySelectorAll("#segs .playbtn"), function (b) {
      b.addEventListener("click", function () { playTake(tp, +b.getAttribute("data-k"), false); });
    });
    var pa = $("playall");
    if (pa) pa.addEventListener("click", function () {
      setLocked(false);
      playTake(tp, tp.segments.indexOf(tp.segments.filter(function (x) { return x.timed; })[0]), true);
    });
  }
  if (topics.length) {
    $("tlist").innerHTML = topics.map(function (tp, i) {
      return '<button type="button" aria-pressed="false" data-i="' + i + '"><span class="n">' + ("0" + (i + 1)).slice(-2) + '</span><span>' + esc(tp.label) + '</span><span class="c">' + tp.count + ' shows</span></button>';
    }).join("");
    Array.prototype.forEach.call(document.querySelectorAll("#tlist button"), function (b) { b.addEventListener("click", function () {
      showTopic(+b.getAttribute("data-i"));
      var box = $("segs"), top = box.getBoundingClientRect().top;      // on a phone the takes sit below the list: go to them
      if (top > window.innerHeight * 0.5 || top < 0) {
        var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        box.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
      }
    }); });
    showTopic(0);
  } else {
    $("tlist").innerHTML = '<p class="empty">no shared topics found in the last two weeks.</p>';
    $("segs").innerHTML = '<span class="lab">how this works</span><h3>Waiting for overlap</h3><p class="lab">a topic appears here when two or more shows talk about the same person, place or thing.</p>';
  }

  // ---------- show cards ----------
  $("cards").innerHTML = D.shows.map(function (s, i) {
    var ep = (s.episodes || [])[0], img = safeUrl(s.image);
    var slots = events.filter(function (e) { return e.show === s && e.kind === "live"; }).map(function (e) {
      var d = new Date(e.start); return DAYS[d.getDay()] + " " + hhmm(d);
    });
    var L = [];
    if (safeUrl(s.website)) L.push('<a href="' + esc(safeUrl(s.website)) + '">website</a>');
    if (safeUrl(s.apple)) L.push('<a href="' + esc(safeUrl(s.apple)) + '">apple podcasts</a>');
    if (/^https?:/.test(s.feed || "")) L.push('<a href="' + esc(s.feed) + '">rss</a>');
    if (safeUrl(s.support)) L.push('<a href="' + esc(safeUrl(s.support)) + '">support</a>');
    return '<article class="card" id="show-' + esc(s.id) + '"><div class="chead">' +
      (img ? '<img class="art" loading="lazy" alt="" src="' + esc(img) + '">' : '<div class="art" aria-hidden="true">' + esc(initials(s.name)) + '</div>') +
      '<div><h3>' + esc(s.name) + '</h3><span class="when">' + esc(slots.length ? "live " + slots.join(" · ") : (s.note || "no fixed slot")) + '</span></div></div>' +
      (ep ? '<div class="row">' + (safeUrl(ep.audio) ? '<button class="playbtn" type="button" data-s="' + i + '" aria-label="Play the latest ' + esc(s.name) + ' episode">' + PLAY + '</button>' : "") +
        '<p class="latest">' + esc(ep.title) + '<small>' + esc(ago(ep.date)) + (ep.duration ? " · " + clock(ep.duration) : "") + '</small></p></div>'
        : '<p class="latest"><small>latest episode not loaded yet</small></p>') +
      '<div class="links">' + L.join("") + '</div></article>';
  }).join("");
  Array.prototype.forEach.call(document.querySelectorAll("#cards .playbtn"), function (b) {
    b.addEventListener("click", function () {
      var s = D.shows[+b.getAttribute("data-s")], ep = s.episodes[0];
      setTour(null);
      play({ audio: ep.audio, t: 0, title: s.name, sub: ep.title });
    });
  });

  // ---------- odds and ends ----------
  if (D.sample) $("samplenote").hidden = false;
  if (safeUrl(SITE.support_url)) { $("supportbtn").href = safeUrl(SITE.support_url); $("supportbtn").hidden = false; }
  if (D.generated) $("updated").textContent = "listings updated " + new Date(D.generated).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) + ".";
  if (/^https?:/.test(location.protocol)) $("cal").href = "webcal://" + location.host + location.pathname.replace(/[^/]*$/, "") + "squelch.ics";
})();
