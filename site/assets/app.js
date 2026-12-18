/* Squelch — page logic. Reads window.SQUELCH_DATA (written by tools/update.py). */
(function () {
  "use strict";
  var D = window.SQUELCH_DATA;
  var $ = function (id) { return document.getElementById(id); };
  if (!D || !D.shows) {
    $("tlist").innerHTML = '<p class="lab">no data yet: run the updater (see the readme)</p>';
    return;
  }
  var SITE = D.site || {};
  // ---------- visitor counting (off until shows.json has a "counter" name) ----------
  // No cookies and nothing that identifies a person: page views plus a handful of named actions.
  var counter = /^[a-z0-9-]{2,40}$/.test(SITE.counter || "") ? SITE.counter : "";
  if (counter && location.protocol.indexOf("http") === 0 && location.hostname !== "localhost") {
    var gc = document.createElement("script");
    gc.async = true; gc.src = "https://gc.zgo.at/count.js";
    gc.setAttribute("data-goatcounter", "https://" + counter + ".goatcounter.com/count");
    document.head.appendChild(gc);
  }
  function track(what, detail) {
    try {
      if (counter && window.goatcounter && window.goatcounter.count)
        window.goatcounter.count({ path: "do/" + what + (detail ? "/" + detail : ""), title: what, event: true });
    } catch (e) {}
  }
  // Features still being tried out. Switch on with ?test=on, off with ?test=off (remembered in this browser).
  var TEST = false, QS = null;
  try {
    QS = new URLSearchParams(location.search);
    if (QS.get("test") === "on") localStorage.setItem("squelch.test", "1");
    if (QS.get("test") === "off") localStorage.removeItem("squelch.test");
    TEST = localStorage.getItem("squelch.test") === "1";
  } catch (e) {}
  var DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
  var PAUSE = '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24"><path d="M5 4h5v16H5zM14 4h5v16h-5z"/></svg>';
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
  function shortDate(iso) {          // "28 nov", with the year only when it isn't this one
    var d = new Date(iso);
    if (!iso || isNaN(d)) return "";
    var out = d.getDate() + " " + ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"][d.getMonth()];
    return d.getFullYear() === new Date().getFullYear() ? out : out + " " + d.getFullYear();
  }
  function dot(iso) { var x = shortDate(iso); return x ? " · " + x : ""; }
  function initials(name) {
    return name.replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).slice(0, 2).map(function (w) { return w.charAt(0); }).join("").toUpperCase();
  }

  // ---------- followed shows: kept in this browser only ----------
  var follow = {}, mineOnly = false;
  // following a show was removed from the page; nothing is followed, so the "mine" filters stay hidden
  function saveFollow() { try { localStorage.setItem("squelch.follow", JSON.stringify(follow)); } catch (e) {} }
  function anyFollowed() { return Object.keys(follow).some(function (k) { return follow[k]; }); }
  function shown(s) { return !mineOnly || follow[s.id]; }

  // ---------- when this browser was last here ----------
  var prev = null;
  try {
    var sp = sessionStorage.getItem("squelch.prev");
    if (sp === null) { sp = localStorage.getItem("squelch.last") || ""; sessionStorage.setItem("squelch.prev", sp); }
    prev = +sp || null;
    localStorage.setItem("squelch.last", String(Date.now()));
    if (QS && +QS.get("since") > 0) prev = Date.now() - (+QS.get("since")) * 864e5;      // ?since=3 pretends the last visit was 3 days ago
  } catch (e) {}
  function isNew(iso) { return !!(TEST && prev && iso && Date.parse(iso) > prev); }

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
      if (li.status === "live") {                            // the feed says live: believe it until its stated end, plus a little
        var ls0 = isNaN(st) ? now : st;
        events.push({ show: s, start: ls0, end: (isNaN(en) ? ls0 + 2 * 36e5 : en) + 10 * 6e4, label: li.title, kind: "feedlive", item: li });
      }
      else if (li.status === "pending" && !isNaN(st) && st > now && st < now + 14 * 864e5)
        events.push({ show: s, start: st, end: isNaN(en) ? st + 72e5 : en, label: li.title, kind: "announced", item: li });
    });
  });
  // One line per broadcast: when a show's feed announces the same session as its usual slot, keep the feed's
  // times (the show's own word) with the slot's short label, and drop the duplicate.
  events = events.filter(function (e) {
    if (e.kind !== "live") return true;
    var twin = events.filter(function (f) { return f !== e && f.kind !== "live" && f.show === e.show && Math.abs(f.start - e.start) < 3 * 36e5; })[0];
    if (twin) twin.slotLabel = e.label;
    return !twin;
  });
  events = events.filter(function (e, i) {                  // and the feed listing one session twice
    return !events.some(function (f, j) { return j < i && f.show === e.show && f.kind !== "live" && e.kind !== "live" && Math.abs(f.start - e.start) < 3 * 36e5; });
  });
  events.sort(function (a, b) { return a.start - b.start; });
  // Is this broadcast on right now? Shows don't run to a fixed length, so this is a best reading:
  // inside its time window, and the show hasn't already published an episode since it began.
  function isOn(e) {
    if (!(e.start <= now && now < e.end)) return false;
    var ep = (e.show.episodes || [])[0];
    return !(ep && Date.parse(ep.date) > e.start + 20 * 6e4);
  }
  var liveNow = events.filter(function (e) { return e.kind === "feedlive" && isOn(e); })[0] || events.filter(isOn)[0];

  // ---------- player ----------
  // A "tour" is anything that moves on by itself: the dial, or playing every take on a topic.
  var aud = $("aud"), player = $("player"), tour = null, locked = false;
  var nowMeta = null, curBtn = null, pendingBtn = null;
  var mySeek = false, prevSpot = null, advancing = false;
  function seekTo(t) { mySeek = true; try { aud.currentTime = t; } catch (e) { mySeek = false; } }   // a jump the page makes, not the listener
  // Move on to the next stop of a tour, remembering where the listener was so they can go back.
  function advance() {
    if (!tour) return;
    if (tour.kind !== "clip" && nowMeta && !nowMeta.live) prevSpot = { meta: nowMeta, t: aud.currentTime };
    advancing = true;
    try { tour.next(); } finally { advancing = false; }
    drawPlayer();
  }
  // The round button that started what's playing turns into a pause button.
  function syncCur(playing) {
    if (!curBtn) return;
    var on = playing === true || (!aud.paused && !aud.ended);
    curBtn.classList.add("cur");
    curBtn.innerHTML = on ? PAUSE : PLAY;
    if (!curBtn.hasAttribute("data-label")) curBtn.setAttribute("data-label", curBtn.getAttribute("aria-label") || "Play");
    curBtn.setAttribute("aria-label", on ? "Pause" : curBtn.getAttribute("data-label"));
  }
  function setCur(b) {
    if (curBtn && curBtn !== b) {
      curBtn.innerHTML = PLAY; curBtn.classList.remove("cur");
      if (curBtn.hasAttribute("data-label")) curBtn.setAttribute("aria-label", curBtn.getAttribute("data-label"));
    }
    curBtn = b || null;
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest(".playbtn") : null;
    if (b && b === curBtn && aud.getAttribute("src") && !player.hidden) {     // second press: pause, third: carry on
      ev.stopImmediatePropagation(); ev.preventDefault();
      if (aud.paused) { var pr = aud.play(); if (pr && pr.catch) pr.catch(function () {}); } else aud.pause();
      return;
    }
    pendingBtn = b;
    setTimeout(function () { pendingBtn = null; }, 0);
  }, true);
  function setLocked(v) {
    locked = v;
    $("keep").setAttribute("aria-pressed", v ? "true" : "false");
    $("keep").textContent = v ? "✓ staying on this episode" : "► keep listening";
    drawPlayer();
  }
  function setTour(t) {
    tour = t;
    if (!t || t.kind !== "dial") $("rig").classList.remove("playing-dial");
    if (!t) setLocked(false); else drawPlayer();
  }
  function play(meta) {
    var url = safeUrl(meta.audio);
    if (!url) return;
    nowMeta = meta;
    if (!meta.dial) dialIdle();                           // something else is playing now: the dial's display mustn't claim it
    if (!advancing) prevSpot = null;
    setCur(meta.btn || pendingBtn);
    syncCur(true);
    $("pclip").hidden = !(meta.show && !meta.live);
    if (!$("clipper").hidden && (!clip || clip.u !== meta.audio)) closeClipper();
    var inline = window.SQUELCH_INLINE && window.SQUELCH_INLINE[url.split("?")[0]];   // single-file build carries its own audio
    aud.src = inline || (url + (meta.t ? "#t=" + Math.floor(meta.t) : ""));
    $("ptitle").textContent = meta.title;
    if ("mediaSession" in navigator && window.MediaMetadata) {            // what a locked phone or a car screen shows
      try {
        navigator.mediaSession.metadata = new MediaMetadata({ title: meta.sub || meta.title, artist: meta.title, album: "Squelch",
          artwork: [{ src: safeUrl(meta.image) || new URL("assets/icon-512.png", document.baseURI).href, sizes: "512x512" }] });
      } catch (e) {}
    }
    $("psub").textContent = meta.sub || "";
    player.hidden = false;
    document.body.classList.add("playing");
    drawPlayer();
    if (meta.t) aud.addEventListener("loadedmetadata", function seek() {   // some servers ignore #t=
      aud.removeEventListener("loadedmetadata", seek);
      if (Math.abs(aud.currentTime - meta.t) > 2) { try { aud.currentTime = meta.t; } catch (e) {} }
    });
    var p = aud.play();
    if (p && p.catch) p.catch(function (err) {            // the browser refused to start by itself (not: we paused or moved on)
      if (nowMeta === meta && aud.paused && !(err && err.name === "AbortError")) $("psub").textContent = "press play to start · " + (meta.sub || "");
      syncCur();
    });
    if ("mediaSession" in navigator && window.MediaMetadata) {          // lock-screen and headphone controls
      try {
        var art = safeUrl(meta.image);
        navigator.mediaSession.metadata = new MediaMetadata({ title: meta.sub || meta.title, artist: meta.title, album: "Squelch",
          artwork: /^https?:/.test(art) ? [{ src: art, sizes: "512x512" }] : [] });
        navigator.mediaSession.setActionHandler("nexttrack", tour ? advance : null);
        navigator.mediaSession.setActionHandler("seekbackward", function () { aud.currentTime = Math.max(0, aud.currentTime - 15); });
        navigator.mediaSession.setActionHandler("seekforward", function () { aud.currentTime += 30; });
      } catch (e) {}
    }
  }
  $("pclose").addEventListener("click", function () {
    aud.pause(); aud.removeAttribute("src"); aud.load();
    player.hidden = true; document.body.classList.remove("playing");
    setTour(null); setCur(null); closeClipper(); nowMeta = null; prevSpot = null;
  });
  function goBack() {                                                // back to the show it moved on from, and stay there
    var p = prevSpot;
    if (!p) return;
    track("go-back");
    var dial = tour && tour.kind === "dial" ? tour : null;           // stay on the dial, so "next show" is still there
    if (!dial) setTour(null);
    var m = {}; for (var k in p.meta) m[k] = p.meta[k];
    m.t = Math.max(0, p.t - 3); m.t0 = null; m.btn = null;
    play(m);
    if (dial) { setLocked(true); if (m.dial) dialFace(m.dial, "back where you were · " + clock(m.t)); }
  }
  // ---- the player's own controls. Two faces: a set of takes that moves on by itself, or one whole episode. ----
  var pSig = "", scrub = null;
  function takeMode() { return !!tour && !locked; }
  function drawPlayer() {
    var tm = takeMode(), k = tour ? tour.kind : "", word = k === "dial" ? "show" : (tour && tour.word) || "take";
    player.classList.toggle("takes", tm);
    $("pprev").hidden = !(tm && ((k === "takes" && tour.pos > 0) || (k === "dial" && prevSpot)));
    $("pnext").hidden = !(tm && k !== "clip");
    $("prw").hidden = tm; $("pff").hidden = tm;
    $("pprev").setAttribute("aria-label", "Previous " + word); $("pnext").setAttribute("aria-label", "Next " + word);
    $("pstay").hidden = !tm;
    $("pmore").hidden = !(tour && locked && k !== "clip");
    $("pmore").textContent = "next " + word + " ›";
    var n = tm ? (k === "takes" ? tour.n : 1) : 0, pos = tm && k === "takes" ? tour.pos : 0, sig = tm ? k + n + "/" + pos : "full", h = "", i;
    if (sig !== pSig) {
      pSig = sig;
      if (tm) for (i = 0; i < n; i++) h += k === "takes" && i !== pos
        ? '<button class="sg' + (i < pos ? " d" : "") + '" type="button" data-i="' + i + '" aria-label="Go to ' + (tour.word || "take") + ' ' + (i + 1) + ' of ' + n + '"><i></i></button>'
        : '<span class="sg c"><i></i></span>';
      else h = '<div class="pfull" id="pfull" role="slider" tabindex="0" aria-label="Position in the episode" aria-valuemin="0"><i id="pfill"></i><b id="pknob"></b></div>';
      $("psegs").innerHTML = h;
    }
    tickPlayer(); syncPlay();
  }
  function tickPlayer() {
    if (player.hidden) return;
    var t = aud.currentTime || 0;
    if (takeMode()) {
      var s0 = nowMeta ? (nowMeta.t0 != null ? nowMeta.t0 : nowMeta.t || 0) : 0, e = tour.end, on = t >= s0 - 2, len = e ? e - s0 : 0;
      var el = on ? Math.max(0, t - s0) : 0, left = e ? (on ? Math.max(0, e - t) : len) : 0, k = tour.kind;
      var cur = $("psegs").querySelector(".sg.c i"); if (cur) cur.style.width = (len > 0 ? Math.min(100, el / len * 100) : 0).toFixed(2) + "%";
      $("pnow").textContent = clock(el);
      $("pcount").textContent = !e ? "" : (k === "clip" ? "clip ends in " : k === "dial" ? "next show in " : tour.pos + 1 >= tour.n ? "last " + (tour.word || "take") + " · ends in " : "next " + (tour.word || "take") + " in ") + clock(left);
    } else {
      var d = aud.duration, ok = isFinite(d) && d > 0, at = scrub != null ? scrub : t, pc = ok ? Math.min(100, at / d * 100).toFixed(2) + "%" : "0%", f = $("pfull");
      if (!f) return;
      $("pfill").style.width = pc; $("pknob").style.left = pc;
      f.setAttribute("aria-valuemax", ok ? Math.floor(d) : 0); f.setAttribute("aria-valuenow", Math.floor(at)); f.setAttribute("aria-valuetext", clock(at));
      $("pnow").textContent = clock(at);
      $("pcount").textContent = ok ? "−" + clock(d - at) : "";
    }
  }
  function syncPlay() {
    var on = !aud.paused && !aud.ended;
    $("pplay").innerHTML = on ? PAUSE : PLAY; $("pplay").setAttribute("aria-label", on ? "Pause" : "Play");
  }
  $("pplay").addEventListener("click", function () {
    if (aud.paused) { var pr = aud.play(); if (pr && pr.catch) pr.catch(function () {}); } else aud.pause();
  });
  $("pnext").addEventListener("click", function () { track("next"); if (tour && tour.kind === "dial") tuneSound(); advance(); });
  $("pprev").addEventListener("click", function () { if (tour && tour.back) { track("prev"); tour.back(); } else goBack(); });
  $("pstay").addEventListener("click", function () {
    track("keep-listening", tour ? tour.kind : "");
    if (tour && tour.kind === "takes" && nowMeta && nowMeta.ep) $("psub").textContent = nowMeta.ep;   // it's the episode now, not a take
    setLocked(true);
  });
  $("pmore").addEventListener("click", function () { setLocked(false); advance(); });
  $("prw").addEventListener("click", function () { aud.currentTime = Math.max(0, aud.currentTime - 15); });
  $("pff").addEventListener("click", function () { var d = aud.duration; aud.currentTime = isFinite(d) && d > 0 ? Math.min(d - 1, aud.currentTime + 15) : aud.currentTime + 15; });
  (function () {                                                     // tap a bar to jump to that take; drag the long bar to move through an episode
    var box = $("psegs");
    function at(x) { var r = $("pfull").getBoundingClientRect(); return Math.min(1, Math.max(0, (x - r.left) / r.width)) * aud.duration; }
    box.addEventListener("click", function (ev) {
      var b = ev.target.closest ? ev.target.closest("button.sg") : null;
      if (b && tour && tour.go) { track("take-jump"); tour.go(+b.getAttribute("data-i")); }
    });
    box.addEventListener("pointerdown", function (ev) {
      var f = ev.target.closest ? ev.target.closest(".pfull") : null;
      if (!f || !(isFinite(aud.duration) && aud.duration > 0)) return;
      ev.preventDefault(); try { f.setPointerCapture(ev.pointerId); } catch (e) {}
      f.classList.add("on"); scrub = at(ev.clientX); tickPlayer();
    });
    box.addEventListener("pointermove", function (ev) { if (scrub != null) { scrub = at(ev.clientX); tickPlayer(); } });
    function drop() { if (scrub == null) return; var t = scrub; scrub = null; var f = $("pfull"); if (f) f.classList.remove("on"); try { aud.currentTime = t; } catch (e) {} tickPlayer(); }
    box.addEventListener("pointerup", drop); box.addEventListener("pointercancel", drop);
    box.addEventListener("keydown", function (ev) {
      if (!(ev.target.closest && ev.target.closest(".pfull"))) return;
      var by = { ArrowLeft: -15, ArrowDown: -15, ArrowRight: 15, ArrowUp: 15, PageDown: -60, PageUp: 60 }[ev.key]; if (!by) return;
      ev.preventDefault(); aud.currentTime = Math.max(0, aud.currentTime + by);
    });
  })();
  aud.addEventListener("timeupdate", function () {
    tickPlayer();
    if (tour && !locked && tour.end && aud.currentTime >= tour.end) advance();
  });
  ["durationchange", "loadedmetadata", "seeked"].forEach(function (n) { aud.addEventListener(n, tickPlayer); });
  ["play", "pause", "playing", "ended", "emptied"].forEach(function (n) { aud.addEventListener(n, syncPlay); });
  var bufT = 0;
  aud.addEventListener("waiting", function () {                      // slow connection: say so, instead of looking stuck
    $("pplay").classList.add("wait");
    clearTimeout(bufT); bufT = setTimeout(function () { if (!aud.paused && aud.readyState < 3) $("pnow").textContent = "buffering…"; }, 900);
  });
  ["playing", "pause", "canplay"].forEach(function (n) { aud.addEventListener(n, function () { clearTimeout(bufT); $("pplay").classList.remove("wait"); if (n !== "pause") tickPlayer(); }); });
  aud.addEventListener("ended", function () { if (tour && !locked) advance(); });
  // Moving the timeline by hand means "I want this one": stop the countdown instead of jumping to the next show.
  aud.addEventListener("seeking", function () {
    if (mySeek || !tour || !nowMeta || Math.abs(aud.currentTime - (nowMeta.t || 0)) < 3) return;   // not the page's own jump to the start point
    if (tour.kind === "clip") return setTour(null);
    if (!locked) { setLocked(true); track("stay-by-seek"); }
  });
  aud.addEventListener("seeked", function () { mySeek = false; });
  aud.addEventListener("pause", function () { $("rig").classList.remove("playing-dial"); syncCur(); });
  aud.addEventListener("playing", function () {
    if (tour && tour.kind === "dial") $("rig").classList.add("playing-dial");
    syncCur();
  });
  aud.addEventListener("ended", function () { syncCur(); });

  // ---------- the stream ----------
  var streamPage = safeUrl(SITE.stream_page);
  if (streamPage) $("streamlink").href = streamPage;

  // ---------- new episodes (and whoever is live right now) ----------
  var rows = "";
  if (liveNow) {
    // Send listeners to where the show streams: the stream's own page, or the show's site. Squelch doesn't carry the stream.
    // Where to hear it: the show's own live page if we know one; its own site if its feed names a stream of its own;
    // otherwise the Voidzero stream page, where most of these shows go out.
    var own = liveNow.item && liveNow.item.stream && !/voidzero/i.test(liveNow.item.stream);
    var lto = safeUrl(liveNow.show.live_page) || (own ? safeUrl(liveNow.show.website) : "") || safeUrl(SITE.stream_page) || safeUrl(liveNow.show.website);
    // Only a show whose own feed says it is live gets "listen live". A usual time slot is a promise, not a fact,
    // and the stream plays repeats between live shows, so those say "scheduled" instead.
    var sure = liveNow.kind === "feedlive";
    rows += '<li class="now' + (sure ? "" : " maybe") + '"><time>now</time><span>' + esc(liveNow.show.name) +
      (lto ? ' <a class="linkbtn" href="' + esc(lto) + '" target="_blank" rel="noopener">' + (sure ? "listen live ›" : "tune in ›") + '</a>' : "") + '</span></li>';
  }
  var fresh = [];
  D.shows.forEach(function (sh) { var e = (sh.episodes || [])[0]; if (e && e.audio && e.date) fresh.push({ sh: sh, ep: e }); });
  fresh.sort(function (x, y) { return x.ep.date < y.ep.date ? 1 : -1; });
  fresh = fresh.slice(0, liveNow ? 3 : 4);
  rows += fresh.map(function (f, i) {
    return '<li><button class="playbtn sm" type="button" data-n="' + i + '" aria-label="Play ' + esc(f.sh.name) + ": " + esc(f.ep.title) + '">' + PLAY + '</button>' +
      '<span><b>' + esc(f.sh.name) + '</b><i>' + esc(f.ep.title) + '</i><time datetime="' + esc(f.ep.date) + '">' + esc(ago(f.ep.date)) + '</time></span></li>';
  }).join("");
  $("nextlist").innerHTML = rows;
  $("nextlist").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest(".playbtn[data-n]") : null, f = b && fresh[+b.getAttribute("data-n")];
    if (!f) return;
    track("hero-new", f.sh.id);
    setTour(null); play({ audio: f.ep.audio, t: 0, title: f.sh.name, sub: f.ep.title, image: f.ep.image || f.sh.image, show: f.sh.id, ep: f.ep.title, btn: b });
  });


  // ---------- schedule ----------
  function renderSchedule() {
    var html = "", start = new Date(); start.setHours(0, 0, 0, 0);
    for (var i = 0; i < 7; i++) {
      var d0 = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i).getTime();
      var d1 = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i + 1).getTime();
      var rows = events.filter(function (e) { return shown(e.show) && ((e.start >= d0 && e.start < d1) || (i === 0 && e.start < d0 && e.end > now)); });
      var day = new Date(d0);
      html += '<div class="day' + (i === 0 ? " today" : "") + '"><h3>' + DAYS[day.getDay()] + '<small>' + (i === 0 ? "today · " : "") +
        day.toLocaleDateString([], { month: "short", day: "numeric" }) + '</small></h3><div>';
      if (!rows.length) html += '<div class="empty">' + (mineOnly ? "none of your shows" : "nothing listed") + '</div>';
      rows.forEach(function (e) {
        var on = isOn(e);
        var note = e.kind === "live" ? e.label : (e.slotLabel || "");        // a feed's own title is usually the show name again
        html += '<div class="slot' + (on ? " on" : "") + '"><time datetime="' + new Date(e.start).toISOString() + '">' + hhmm(new Date(e.start)) + '</time>' +
          '<a href="show/' + esc(e.show.id) + '/\">' + esc(e.show.name) + (note ? '<small>' + esc(note) + '</small>' : "") + '</a>' +
          (on ? '<span class="tag now' + (e.kind === "feedlive" ? "" : " maybe") + '">' + (e.kind === "feedlive" ? "live now" : "scheduled now") + '</span>' : "") + '</div>';
      });
      html += '</div></div>';
    }
    $("sched").innerHTML = html;
  }
  renderSchedule();
  (function () {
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
      return '<li><a href="show/' + esc(s.id) + '/\">' + esc(s.name) + '<span>' + esc(bits.join(" · ")) + '</span></a></li>';
    }).join("") || '<li class="lab">every show has a slot</li>';
  })();

  // ---------- the dial ----------
  var pool = D.shows.filter(function (s) { return (s.episodes || []).some(function (e) { return safeUrl(e.audio); }); });
  var turn = 0, cur = -1, HOP = 150, SKIP = /^(intro|outro|open|close|credits|donations?|end of show|pre-?show|start)\b/i;
  var deck = [], heard = {};
  try { heard = JSON.parse(localStorage.getItem("squelch.heard") || "{}") || {}; } catch (e) { heard = {}; }
  (function () { var old = Date.now() - 14 * 864e5; Object.keys(heard).forEach(function (k) { if (!(heard[k] > old)) delete heard[k]; }); })();
  function saveHeard() {
    var ks = Object.keys(heard);
    if (ks.length > 800) ks.sort(function (x, y) { return heard[x] - heard[y]; }).slice(0, ks.length - 800).forEach(function (k) { delete heard[k]; });
    try { localStorage.setItem("squelch.heard", JSON.stringify(heard)); } catch (e) {}
  }
  function dialFace(f, where) {                       // what the dial's display says: always the show that is playing
    var s = f.s, ep = f.ep;
    $("needle").style.left = (6 + f.n * (88 / Math.max(1, pool.length - 1))) + "%";
    $("freq").textContent = "ch " + ("0" + (f.n + 1)).slice(-2) + " / " + ("0" + pool.length).slice(-2);
    $("dshow").textContent = s.name;
    $("dep").textContent = ep.title + dot(ep.date);
    $("dch").textContent = where || f.where;
    var L = [];
    if (safeUrl(s.website)) L.push('<a href="' + esc(safeUrl(s.website)) + '">show website</a>');
    if (safeUrl(s.apple)) L.push('<a href="' + esc(safeUrl(s.apple)) + '">apple podcasts</a>');
    if (safeUrl(s.support)) L.push('<a href="' + esc(safeUrl(s.support)) + '">support this show</a>');
    L.push('<a href="show/' + esc(s.id) + '/\">more</a>');
    $("dlinks").innerHTML = L.join("");
    cur = f.n;
  }
  function dialIdle() {
    if (cur < 0) return;
    cur = -1;
    $("dshow").textContent = "Ready when you are"; $("dep").textContent = "Turn the dial to start."; $("dch").textContent = ""; $("dlinks").innerHTML = "";
    $("freq").textContent = "ch -- / " + ("0" + pool.length).slice(-2);
  }
  function spin() {
    if (!pool.length) { $("dshow").textContent = "No episodes yet"; $("dep").textContent = "Run the updater to load the shows."; return; }
    // Deal the shows like a shuffled deck, so every show comes round before any repeats, and remember what has been
    // played on this device for two weeks so the same moment doesn't keep coming back.
    var mine = pool.filter(shown), use = mine.length ? mine : pool;
    deck = deck.filter(function (x) { return use.indexOf(x) >= 0; });
    if (!deck.length) {
      deck = use.slice();
      for (var i = deck.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), tmp = deck[i]; deck[i] = deck[j]; deck[j] = tmp; }
      if (deck.length > 1 && pool.indexOf(deck[deck.length - 1]) === cur) deck.unshift(deck.pop());
    }
    var s = deck.pop();
    var n = cur = pool.indexOf(s);
    var eps = s.episodes.filter(function (e) { return safeUrl(e.audio); });
    var opts = [];                               // every place this show could be dropped into: its two newest episodes only
    eps.slice(0, 2).forEach(function (e, age) {
      var ch = e.chapters || [], good = ch.filter(function (c) { return !SKIP.test(c.title); });
      if (ch.length > 1) (good.length ? good : ch).forEach(function (c) { opts.push({ ep: e, age: age, c: c, key: hashOf(e.audio) + ":c" + ch.indexOf(c) }); });
      else if ((e.stops || []).length) e.stops.forEach(function (t) { opts.push({ ep: e, age: age, t: t, key: hashOf(e.audio) + ":t" + Math.floor(t / 240) }); });
      else if (e.duration > 600) for (var q = 0; q < 8; q++) { var t = Math.floor(e.duration * (0.1 + (q + Math.random()) * 0.0875)); opts.push({ ep: e, age: age, t: t, key: hashOf(e.audio) + ":t" + Math.floor(t / 240) }); }
      else opts.push({ ep: e, age: age, start: true, key: hashOf(e.audio) + ":0" });
    });
    var fresh = opts.filter(function (o) { return !heard[o.key]; }), pick;
    var newest = fresh.filter(function (o) { return o.age === 0; });      // the latest episode first; the one before only once it is used up
    if (newest.length) fresh = newest;
    if (fresh.length) pick = fresh[Math.floor(Math.random() * fresh.length)];
    else { opts.sort(function (x, y) { return (heard[x.key] || 0) - (heard[y.key] || 0); }); pick = opts[Math.floor(Math.random() * Math.min(3, opts.length))]; }
    heard[pick.key] = Date.now(); saveHeard();
    var ep = pick.ep, ch = ep.chapters || [], c = pick.c || null;
    var idx = c ? ch.indexOf(c) : -1, from = 0, end = null, where;
    if (c) {                                   // a named segment
      from = c.t; end = ch[idx + 1] ? ch[idx + 1].t : c.t + HOP;
      where = "segment: " + c.title + " · from " + clock(c.t);
    } else if (pick.t != null) {               // the start of a sentence from the transcript, or somewhere in the middle like a real dial
      from = pick.t; end = from + HOP;
      where = "dropped in at " + clock(from);
    } else { where = "from the start of the latest episode"; }
    setLocked(false);
    setTour({ kind: "dial", end: end, next: spin });
    turn += 140 + Math.random() * 260;
    $("knob").style.transform = "rotate(" + turn + "deg)";
    var face = { n: n, s: s, ep: ep, where: where };
    dialFace(face);
    play({ audio: ep.audio, t: from, title: s.name, sub: ep.title, image: ep.image || s.image, show: s.id, ep: ep.title, dial: face });
  }
  // The sound of the dial: a short tune-in, played only when a listener turns it by hand.
  var tuneCtx = null, tuneBuf = null, tuneRaw = null, tuneAsked = null, tuneOff = 0;
  function tuneFetch() {                               // fetch the file ahead of time, so the first turn isn't silent
    if (!tuneAsked) tuneAsked = fetch("assets/tune.wav").then(function (r) { return r.ok ? r.arrayBuffer() : null; }).then(function (b) { tuneRaw = b; }).catch(function () { tuneAsked = false; });
    return tuneAsked;
  }
  setTimeout(tuneFetch, 2500);
  function tuneSound() {
    try {
      var AC = window.AudioContext || window.webkitAudioContext; if (!AC) return;
      if (!tuneCtx) tuneCtx = new AC();
      clearTimeout(tuneOff);
      var go = function () {
        if (!tuneBuf) return;
        var src = tuneCtx.createBufferSource(), g = tuneCtx.createGain();
        src.buffer = tuneBuf; g.gain.value = 0.8; src.connect(g); g.connect(tuneCtx.destination); src.start();
        // let go of the phone's sound output once it has played, so it can't get in the way of the show
        tuneOff = setTimeout(function () { try { tuneCtx.suspend(); } catch (e) {} }, 1500);
      };
      var ready = function () {
        if (tuneBuf) return go();
        if (!tuneRaw) { var t0 = Date.now(); tuneFetch().then(function () { if (tuneRaw && Date.now() - t0 < 1200) ready(); }); return; }   // too late is worse than silent
        var raw = tuneRaw; tuneRaw = null;
        tuneCtx.decodeAudioData(raw, function (buf) { tuneBuf = buf; go(); }, function () {});
      };
      // a phone can leave the sound output asleep or interrupted: wake it first, then play
      var pr = tuneCtx.state !== "running" ? tuneCtx.resume() : null;
      if (pr && pr.then) pr.then(ready, ready); else ready();
    } catch (e) {}
  }
  $("knob").addEventListener("click", function () { track("dial"); tuneSound(); spin(); });
  // the hero's dial button: starts the dial and takes you to it
  $("herospin").addEventListener("click", function () { track("hero-dial"); $("dial").scrollIntoView(); tuneSound(); spin(); });
  $("spin").addEventListener("click", function () { track("dial"); tuneSound(); spin(); });
  $("keep").addEventListener("click", function () { setLocked(!locked); });
  if (pool.length) $("freq").textContent = "ch -- / " + ("0" + pool.length).slice(-2);

  // ---------- crosstalk ----------
  var byId = {}; D.shows.forEach(function (s) { byId[s.id] = s; });
  var topics = D.topics || [];
  function playTake(tp, k, touring, at) {
    var g = tp.segments[k], sh = byId[g.show] || { name: g.show };
    var timed = tp.segments.filter(function (x) { return x.timed; });
    var btnOf = topics[current] === tp ? document.querySelector('#segs .playbtn[data-k="' + k + '"]') : null;
    if (touring) {
      var pos = timed.indexOf(g);
      var go = function (i, from) { playTake(tp, tp.segments.indexOf(timed[i]), true, from); };
      setTour({ kind: "takes", end: g.end || g.t + 150, pos: pos, n: timed.length, go: go, next: function () {
        if (pos + 1 >= timed.length) { setTour(null); $("psub").textContent = "that was every take on " + tp.label; return; }
        go(pos + 1);
      }, back: function () {                    // the take before: from where they left it if they were part-way, else from its start
        var pg = timed[pos - 1], p = prevSpot; if (!pg) return;
        var from = p && p.meta.audio === pg.audio && p.t > pg.t + 5 ? p.t - 3 : 0, over = from && from >= (pg.end || pg.t + 150) - 6;
        go(pos - 1, from);
        if (over) setLocked(true);
      } });
      play({ audio: g.audio, t: at || g.t, t0: g.t, title: sh.name, sub: tp.label + " · take " + (pos + 1) + " of " + timed.length, image: sh.image, show: g.show, ep: g.episode, topic: tp.label, btn: btnOf });
    } else {
      setTour(null);
      play({ audio: g.audio, t: g.t, title: sh.name, sub: tp.label + " · " + g.episode, image: sh.image, show: g.show, ep: g.episode, topic: tp.label, btn: btnOf });
    }
    Array.prototype.forEach.call(document.querySelectorAll("#segs .seg"), function (el) { el.classList.toggle("on", !!btnOf && el.contains(btnOf)); });
  }
  var current = -1;
  function shareUrl(tp) {
    var base = (safeUrl(SITE.url) || "").replace(/\/$/, "");
    return base ? base + "/t/" + tp.slug + "/" : location.href.split("#")[0] + "#topic-" + tp.slug;
  }
  function takeRow(g, k, small) {
    var s = byId[g.show] || { name: g.show };
    var WHERE = { chapter: "from ", spoken: "comes up at ", notes: "in the show notes · plays from the start" };
    return '<div class="seg' + (small ? " small" : "") + '"><button class="playbtn" type="button" data-k="' + k + '" aria-label="Play the ' + esc(s.name) + ' take">' + PLAY + '</button>' +
      '<div><b><a href="show/' + esc(g.show) + '/\">' + esc(s.name) + '</a></b>' + (g.quote ? '<q>' + esc(g.quote) + '</q>' : "") +
      '<small>' + esc(WHERE[g.src] + (g.timed ? clock(g.t) : "")) + ' · ' + esc(g.episode) + dot(g.date) + '</small></div></div>';
  }
  function showTopic(i, quiet) {
    var tp = topics[i];
    if (!quiet && tp) track("topic", tp.slug);
    current = i;
    var timed = [], rest = [];
    tp.segments.forEach(function (g, k) { (g.timed ? timed : rest).push(takeRow(g, k, !g.timed)); });
    Array.prototype.forEach.call(document.querySelectorAll("#tlist button"), function (b, j) { b.setAttribute("aria-pressed", j === i ? "true" : "false"); });
    $("segs").innerHTML = '<a class="lab backtop" href="#tlist">‹ all topics</a><span class="lab">' + timed.length + (timed.length === 1 ? " take" : " takes") + ' on</span><h3>' + esc(tp.label) + '</h3>' +
      '<div class="acts tools">' + (timed.length > 1 ? '<button class="btn y" type="button" id="playall">► play all takes</button>' : "") +
      '<button class="btn" type="button" id="copylink">copy link</button></div>' +
      '<p class="lab hint" id="hint">' + (timed.length > 1 ? "about two minutes each, back to back. the player counts down to the next one: press “stay here” or move the timeline to hear one out." : "") + '</p>' +
      timed.join("") +
      (rest.length ? '<h4 class="lab also">also mentioned by · no exact moment, plays from the start</h4>' + rest.join("") : "");
    Array.prototype.forEach.call(document.querySelectorAll("#segs .playbtn"), function (b) {
      b.addEventListener("click", function () { track("take", tp.slug); playTake(tp, +b.getAttribute("data-k"), false); });
    });
    var pa = $("playall");
    if (pa) pa.addEventListener("click", function () {
      track("play-all", tp.slug);
      setLocked(false);
      playTake(tp, tp.segments.indexOf(tp.segments.filter(function (x) { return x.timed; })[0]), true);
    });
    $("copylink").addEventListener("click", function () {
      track("copy-link", tp.slug);
      var url = shareUrl(tp), done = function (ok) { $("hint").textContent = ok ? "link copied: " + url : "copy this link: " + url; };
      try { navigator.clipboard.writeText(url).then(function () { done(true); }, function () { done(false); }); } catch (e) { done(false); }
    });
    if (!quiet) { try { history.replaceState(null, "", "#topic-" + tp.slug); } catch (e) {} }
  }
  if (topics.length) {
    $("tlist").innerHTML = topics.map(function (tp, i) {
      return '<button type="button" aria-pressed="false" data-i="' + i + '"><span class="n">' + ("0" + (i + 1)).slice(-2) + '</span><span>' + esc(tp.label) + (isNew(tp.first) ? ' <i class="tag now">new</i>' : (TEST && tp.weeks > 1 ? ' <i class="tag">week ' + tp.weeks + '</i>' : "")) + '</span><span class="c">' + tp.count + ' shows' + (tp.newest ? '<small>' + esc(ago(tp.newest)) + '</small>' : "") + '</span></button>';
    }).join("");
    Array.prototype.forEach.call(document.querySelectorAll("#tlist button"), function (b) { b.addEventListener("click", function () {
      showTopic(+b.getAttribute("data-i"));
      var box = $("segs"), top = box.getBoundingClientRect().top;      // on a phone the takes sit below the list: go to them
      if (top > window.innerHeight * 0.5 || top < 0) {
        var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        box.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
      }
    }); });
    showTopic(0, true);
    // The hero's one button: play the top story's takes back to back, and say which story that is.
    $("herotrend").addEventListener("click", function () {
      track("hero-trending", topics[0].slug);
      $("crosstalk").scrollIntoView();
      showTopic(0, true);
      var pa = $("playall");
      if (pa) pa.click();
    });
  } else {
    $("tlist").innerHTML = '<p class="empty">no shared topics found in the last two weeks.</p>';
    $("segs").innerHTML = '<span class="lab">how this works</span><h3>Waiting for overlap</h3><p class="lab">a topic appears here when two or more shows talk about the same person, place or thing.</p>';
  }

  // ---------- only on one show ----------
  var lone = D.outliers || [], CUTS = 6;
  for (var li = lone.length - 1; li > 0; li--) {                 // a different order each visit
    var lj = Math.floor(Math.random() * (li + 1)), lt = lone[li]; lone[li] = lone[lj]; lone[lj] = lt;
  }
  var cutQueue = [];
  function dealCuts() {
    // Six at a time, spread across the shows that have any, working through every cut before any repeats.
    var nShows = {}; lone.forEach(function (o) { nShows[o.show] = 1; });
    var cap = Math.max(2, Math.ceil(CUTS / Math.max(1, Object.keys(nShows).length)));
    var want = Math.min(CUTS, lone.length), set = [], per = {};
    for (var pass = 0; pass < 2 && set.length < want; pass++) {
      if (!cutQueue.length || pass) cutQueue = cutQueue.concat(lone.filter(function (o) { return cutQueue.indexOf(o) < 0 && set.indexOf(o) < 0; }));
      cutQueue = cutQueue.filter(function (o) {
        if (set.length >= want || (per[o.show] || 0) >= cap) return true;       // stays in the queue for the next set
        per[o.show] = (per[o.show] || 0) + 1; set.push(o); return false;
      });
    }
    $("cutcount").textContent = lone.length > CUTS ? "showing " + set.length + " of " + lone.length : "";
    $("only").innerHTML = set.map(function (o) {
      var s = byId[o.show] || { name: o.show };
      return '<li><button class="playbtn" type="button" data-k="' + lone.indexOf(o) + '" aria-label="Play this ' + esc(s.name) + ' segment">' + PLAY + '</button><div><b>' + esc(o.quote) + '</b>' +
        '<small><a href="show/' + esc(o.show) + '/\">' + esc(s.name) + '</a> · from ' + clock(o.t) + dot(o.date) + '</small></div></li>';
    }).join("");
  }
  if (lone.length) {
    $("deepcuts").hidden = false;
    $("recut").hidden = lone.length <= CUTS;
    dealCuts();
    $("recut").addEventListener("click", function () { track("deep-cuts-again"); dealCuts(); });
    $("only").addEventListener("click", function (ev) {
      var b = ev.target.closest ? ev.target.closest(".playbtn") : null;
      if (!b) return;
      var o = lone[+b.getAttribute("data-k")], s = byId[o.show] || { name: o.show };
      track("deep-cut", o.show);
      setTour(null); play({ audio: o.audio, t: o.t, title: s.name, sub: o.quote, image: s.image, show: o.show, ep: o.episode || "", btn: b });
    });
  }

  // ---------- a page of picked moments (the Sunday Signal): its rows play in the usual player, one after another ----------
  function signalPage() {
    var list = document.getElementById("siglist");
    if (!list) return;
    var rows = Array.prototype.slice.call(list.querySelectorAll("li[data-audio]"));
    rows.forEach(function (r) { r.querySelector(".playbtn").innerHTML = PLAY; });
    function go(i, from) {
      var r = rows[i]; if (!r) return;
      var id = r.getAttribute("data-show"), sh = byId[id] || { name: id }, a = +r.getAttribute("data-a"), b = +r.getAttribute("data-b");
      setLocked(false);
      setTour({ kind: "takes", end: b, pos: i, n: rows.length, go: go,
        next: function () { if (i + 1 >= rows.length) { setTour(null); return; } go(i + 1); },
        back: function () { if (i > 0) go(i - 1); } });
      play({ audio: r.getAttribute("data-audio"), t: from || a, t0: a, title: sh.name, sub: r.querySelector("h2").textContent + " · " + (i + 1) + " of " + rows.length,
        image: sh.image, show: id, ep: r.getAttribute("data-ep") || "", btn: r.querySelector(".playbtn") });
      rows.forEach(function (x, k) { x.classList.toggle("on", k === i); });
    }
    list.addEventListener("click", function (ev) {
      var b = ev.target.closest ? ev.target.closest(".playbtn") : null; if (!b) return;
      track("signal", b.closest("li").getAttribute("data-show")); go(rows.indexOf(b.closest("li")));
    });
    var all = document.getElementById("sigall");
    if (all) all.addEventListener("click", function () { track("signal-all"); go(0); });
  }
  signalPage();

  // ---------- a show's own page and an episode's own page: they play in the usual player, so clips can be made there ----------
  function showPage() {
    var box = document.getElementById("showpg");
    if (!box || !box.getAttribute("data-show")) return;
    var id = box.getAttribute("data-show"), sh = byId[id] || { name: id }, epAudio = box.getAttribute("data-audio");
    function imgOf(u) { var e = (sh.episodes || []).filter(function (x) { return x.audio === u; })[0]; return (e && e.image) || sh.image; }
    function go(audio, title, t, btn) {
      setTour(null);
      play({ audio: audio, t: t || 0, title: sh.name, sub: title, image: imgOf(audio), show: id, ep: title, btn: btn });
    }
    [].forEach.call(box.querySelectorAll(".playbtn"), function (b) { b.innerHTML = PLAY; });
    box.addEventListener("click", function (ev) {
      var b = ev.target.closest ? ev.target.closest("[data-t],.playbtn[data-audio],[data-latest]") : null; if (!b) return;
      if (b.hasAttribute("data-latest")) b = box.querySelector(".playbtn[data-audio]");
      if (!b) return;
      if (b.hasAttribute("data-t")) { if (epAudio) { track("page-play", id); go(epAudio, box.getAttribute("data-ep") || "", +b.getAttribute("data-t")); } }
      else { track("page-play", id); go(b.getAttribute("data-audio"), b.getAttribute("data-ep") || "", 0, b); }
    });
    var m = /^#t=(\d+)$/.exec(location.hash);                 // a link to a moment in the episode
    if (m && epAudio) go(epAudio, box.getAttribute("data-ep") || "", +m[1]);
  }
  showPage();

  // ---------- the installed app: lock-screen buttons, the no-connection page, and the way to add it ----------
  (function () {
    if ("mediaSession" in navigator) {
      var ms = navigator.mediaSession, on = function (name, fn) { try { ms.setActionHandler(name, fn); } catch (e) {} };
      on("play", function () { var p = aud.play(); if (p && p.catch) p.catch(function () {}); });
      on("pause", function () { aud.pause(); });
      on("seekbackward", function (d) { aud.currentTime = Math.max(0, aud.currentTime - ((d && d.seekOffset) || 15)); });
      on("seekforward", function (d) { aud.currentTime = aud.currentTime + ((d && d.seekOffset) || 30); });
      on("nexttrack", function () { if (!$("pnext").hidden) $("pnext").click(); });
      on("previoustrack", function () { if (!$("pprev").hidden) $("pprev").click(); });
    }
    if ("serviceWorker" in navigator && /^https:/.test(location.protocol)) {
      window.addEventListener("load", function () { navigator.serviceWorker.register(new URL("sw.js", document.baseURI).href).catch(function () {}); });
    }
    var installed = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) || window.navigator.standalone === true;
    var btns = document.querySelectorAll("[data-getapp]"), dlg = document.getElementById("getapp"), ask = null;
    if (installed || !btns.length || !dlg) return;
    var ua = navigator.userAgent || "", ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1), phone = ios || /Android/.test(ua);
    function show() { Array.prototype.forEach.call(btns, function (b) { b.hidden = false; }); }
    window.addEventListener("beforeinstallprompt", function (ev) { ev.preventDefault(); ask = ev; show(); });
    window.addEventListener("appinstalled", function () { Array.prototype.forEach.call(btns, function (b) { b.hidden = true; }); track("app-installed"); });
    if (phone) show();                                   // iPhones never offer it themselves, so the way in is always shown there
    Array.prototype.forEach.call(btns, function (b) {
      b.addEventListener("click", function () {
        track("get-app");
        if (ask) { ask.prompt(); ask = null; return; }
        $("getappb").textContent = ios ? "Tap the share button in your browser, then Add to Home Screen."
          : /Android/.test(ua) ? "Open your browser's menu and choose Install app or Add to Home screen."
          : "Look for the install button in your browser's address bar.";
        if (dlg.showModal) dlg.showModal();
      });
    });
    $("getappx").addEventListener("click", function () { dlg.close(); });
    dlg.addEventListener("click", function (ev) { if (ev.target === dlg) dlg.close(); });
  })();

  // ---------- phone menu ----------
  (function () {
    var b = document.getElementById("navtoggle"), top = document.querySelector(".top"); if (!b || !top) return;
    function set(open) { top.classList.toggle("open", open); b.setAttribute("aria-expanded", open); b.setAttribute("aria-label", open ? "Close menu" : "Menu"); }
    b.addEventListener("click", function () { set(!top.classList.contains("open")); });
    top.querySelector("nav").addEventListener("click", function (ev) { if (ev.target.closest && ev.target.closest("a, .navapp")) set(false); });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") set(false); });
    document.addEventListener("click", function (ev) { if (top.classList.contains("open") && !top.contains(ev.target)) set(false); });
  })();

  // ---------- search everything said ----------
  var index = null, loading = false;
  function runSearch(q) {
    track("search");
    var words = q.toLowerCase().split(/\s+/).filter(function (w) { return w.length > 1; });
    if (!words.length) return;
    var hits = [], perShow = {};
    index.rows.forEach(function (r) {
      var low = r[3].toLowerCase();
      if (!words.every(function (w) { return low.indexOf(w) >= 0; })) return;
      perShow[r[0]] = (perShow[r[0]] || 0) + 1;
      if (perShow[r[0]] <= 4) hits.push(r);
    });
    hits.sort(function (x, y) { return (x[4] === 2) - (y[4] === 2); });      // exact moments first, notes last
    current = -1;
    Array.prototype.forEach.call(document.querySelectorAll("#tlist button"), function (b) { b.setAttribute("aria-pressed", "false"); });
    var shows = Object.keys(perShow).length;
    $("segs").innerHTML = '<a class="lab backtop" href="#tlist">‹ all topics</a><span class="lab">search · ' + shows + (shows === 1 ? " show" : " shows") + '</span><h3>“' + esc(q) + '”</h3>' +
      (hits.length ? hits.slice(0, 40).map(function (r, k) {
        var s = D.shows[r[0]], ep = s.episodes[r[1]] || {}, txt = r[3], at = txt.toLowerCase().indexOf(words[0]);
        var cut = txt.length > 190 ? (at > 80 ? "…" : "") + txt.slice(Math.max(0, at - 80), Math.max(0, at - 80) + 190) + "…" : txt;
        return '<div class="seg"><button class="playbtn" type="button" data-k="' + k + '" aria-label="Play from here">' + PLAY + '</button><div><b>' + esc(s.name) + '</b><q>' + esc(cut) + '</q><small>' +
          (r[4] === 2 ? "in the show notes · plays from the start" : (r[4] ? "segment from " : "said at ") + clock(r[2])) + ' · ' + esc(ep.title || "") + dot(ep.date) + '</small></div></div>';
      }).join("") : '<p class="lab">nothing found.</p>') +
      '<p class="lab hint">' + D.shows.filter(function (x) { return x.has && x.has.transcript; }).length + ' of ' + D.shows.length +
      ' shows publish a transcript, so every word they said is searched. the rest are searched by episode title, segments and show notes.</p>';
    Array.prototype.forEach.call(document.querySelectorAll("#segs .playbtn"), function (b) {
      b.addEventListener("click", function () {
        var r = hits[+b.getAttribute("data-k")], s = D.shows[r[0]], ep = s.episodes[r[1]];
        if (!ep) return;
        setTour(null); play({ audio: ep.audio, t: Math.max(0, r[2] - 3), title: s.name, sub: ep.title, image: ep.image || s.image, show: s.id, ep: ep.title });
      });
    });
    var box = $("segs"), top = box.getBoundingClientRect().top;
    if (top > window.innerHeight * 0.5 || top < 0) box.scrollIntoView({ block: "start" });
  }
  $("searchform").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var q = $("q").value.trim();
    if (!q) return;
    if (index) return runSearch(q);
    if (loading) return;
    loading = true;
    $("segs").innerHTML = '<span class="lab">search</span><h3>Loading what was said…</h3>';
    var got = function (j) { index = j; loading = false; runSearch(q); };
    if (window.SQUELCH_SEARCH) return got(window.SQUELCH_SEARCH);
    fetch("data/search.json").then(function (r) { return r.json(); }).then(got).catch(function () {
      loading = false;
      $("segs").innerHTML = '<span class="lab">search</span><h3>Search isn\'t available here</h3><p class="lab">it works on the live site. this copy can\'t load the search file.</p>';
    });
  });

  // ---------- show cards ----------
  function slotsOf(s) {
    return events.filter(function (e) { return e.show === s && e.kind === "live"; }).map(function (e) {
      var d = new Date(e.start); return DAYS[d.getDay()] + " " + hhmm(d);
    });
  }
  function linksOf(s) {
    var L = [];
    if (safeUrl(s.website)) L.push('<a href="' + esc(safeUrl(s.website)) + '">website</a>');
    if (safeUrl(s.live_page)) L.push('<a href="' + esc(safeUrl(s.live_page)) + '">live stream</a>');
    if (safeUrl(s.apple)) L.push('<a href="' + esc(safeUrl(s.apple)) + '">apple podcasts</a>');
    if ((s.episodes || []).length) L.push('<a href="show/' + esc(s.id) + '/">show page</a>');
    if (/^https?:/.test(s.feed || "")) L.push('<a href="' + esc(s.feed) + '">rss</a>');
    if (safeUrl(s.support)) L.push('<a href="' + esc(safeUrl(s.support)) + '">support</a>');
    return L.join("");
  }
  function artOf(s) {
    var img = safeUrl(s.image);
    return img ? '<img class="art" loading="lazy" alt="" src="' + esc(img) + '">' : '<div class="art" aria-hidden="true">' + esc(initials(s.name)) + '</div>';
  }
  function renderCards() {                            // slim: the show's own page carries the rest
    function az(s) { return String(s.name || "").toLowerCase().replace(/^(the|a|an)\s+/, ""); }      // alphabetical, a leading "The" set aside
    var order = D.shows.map(function (s, i) { return i; }).sort(function (x, y) { return az(D.shows[x]).localeCompare(az(D.shows[y])); });
    $("cards").innerHTML = order.map(function (i) {
      var s = D.shows[i], ep = (s.episodes || [])[0], page = 'show/' + esc(s.id) + '/';
      return '<article class="card" id="card-' + esc(s.id) + '"><div class="chead">' + artOf(s) +
        '<div><h3><a href="' + page + '">' + esc(s.name) + '</a></h3><span class="when">' +
        (ep ? (isNew(ep.date) ? '<i class="tag now">new</i> ' : "") + "updated " + esc(ago(ep.date)) : "not loaded yet") + '</span><a class="cpage" href="' + page + '">show page ›</a></div>' +
        (ep && safeUrl(ep.audio) ? '<button class="playbtn" type="button" data-s="' + i + '" aria-label="Play the latest ' + esc(s.name) + ' episode">' + PLAY + '</button>' : "") + '</div>' +
        '</article>';
    }).join("");
  }
  renderCards();
  function refreshMine() {
    var any = anyFollowed();
    if (!any) mineOnly = false;
    Array.prototype.forEach.call(document.querySelectorAll(".mine[type=button]"), function (b) {
      b.hidden = !any; b.setAttribute("aria-pressed", mineOnly ? "true" : "false");
    });
    renderSchedule();
  }
  Array.prototype.forEach.call(document.querySelectorAll(".mine[type=button]"), function (b) {
    b.addEventListener("click", function () { mineOnly = !mineOnly; refreshMine(); });
  });
  refreshMine();

  document.addEventListener("click", function (ev) {
    var pb = ev.target.closest ? ev.target.closest("#cards .playbtn") : null;
    if (pb) {
      var sh = D.shows[+pb.getAttribute("data-s")], ep = sh.episodes[0];
      setTour(null); play({ audio: ep.audio, t: 0, title: sh.name, sub: ep.title, image: ep.image || sh.image, show: sh.id, ep: ep.title });
      return;
    }
    var a = ev.target.closest ? ev.target.closest('a[href^="show/"]') : null;
    if (a) track("show", a.getAttribute("href").split("/")[1]);
  });

  // artwork that fails to load falls back to the show's initials
  document.addEventListener("error", function (ev) {
    var im = ev.target;
    if (im && im.tagName === "IMG" && im.classList.contains("art")) {
      var d = document.createElement("div");
      d.className = "art"; d.setAttribute("aria-hidden", "true");
      var card = im.closest(".card, .shead, .lbcard"), h = card && card.querySelector("h3, h2");
      d.textContent = h ? initials(h.textContent) : "";
      im.replaceWith(d);
    }
  }, true);

  // ---------- the yellow band at the very top ----------
  var band = $("band"), bandClip = null;
  function fitBand() { document.querySelector("header.top").style.top = (band.hidden ? 0 : band.offsetHeight) + "px"; }
  function showBand(html) {
    band.innerHTML = '<div class="wrap">' + html + '<button class="bx" type="button" data-b="x" aria-label="Dismiss">✕</button></div>';
    band.hidden = false; fitBand();
  }
  window.addEventListener("resize", fitBand);
  band.addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("[data-b]") : null;
    if (!b) return;
    if (b.getAttribute("data-b") === "x") { band.hidden = true; bandClip = null; fitBand(); }

  });

  // ---------- clips: a stretch of an episode, shared as a link ----------
  // Nothing is copied. A clip is the show, a start and an end; it plays from the show's own file.
  var MAXCLIP = 300, clip = null, clips = [];
  try { clips = JSON.parse(localStorage.getItem("squelch.clips") || "[]") || []; } catch (e) { clips = []; }
  function saveClips() { try { localStorage.setItem("squelch.clips", JSON.stringify(clips)); } catch (e) {} }
  function hashOf(u) {
    u = String(u || "").split("?")[0];
    for (var h = 5381, i = 0; i < u.length; i++) h = ((h << 5) + h + u.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }
  function b64(u) { try { return btoa(encodeURI(u)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); } catch (e) { return ""; } }
  function unb64(x) { try { return decodeURI(atob(String(x).replace(/-/g, "+").replace(/_/g, "/"))); } catch (e) { return ""; } }
  function hostOf(u) { try { return new URL(u).hostname; } catch (e) { return ""; } }
  function clipLink(c) {
    var base = (safeUrl(SITE.url) || location.href.split(/[?#]/)[0]).replace(/\/$/, "");
    var s = byId[c.s], key = hashOf(c.u);
    // An episode the site lists has its own small page, so the link shows that show's card when shared.
    var listed = s && (s.episodes || []).some(function (e) { return e.audio && hashOf(e.audio) === key; });
    if (listed && /^[a-z0-9-]+$/.test(c.s)) return base + "/c/" + c.s + "/" + key + "/?a=" + Math.round(c.a) + "&b=" + Math.round(c.b);
    return base + "/#clip=" + [c.s, Math.round(c.a), Math.round(c.b), key, b64(c.u)].join("~");
  }
  function readClip(str) {
    var p = String(str).split("~"), s = byId[p[0]], a = +p[1], b = +p[2];
    if (!s || !(a >= 0) || !(b > a) || b - a > MAXCLIP + 5) return null;
    var eps = s.episodes || [];
    var ep = eps.filter(function (e) { return e.audio && hashOf(e.audio) === p[3]; })[0];
    var u = ep ? ep.audio : unb64(p[4] || "");
    if (!ep) {                         // an episode that has dropped off the list: only from where this show keeps its audio
      var hosts = eps.map(function (e) { return hostOf(e.audio || ""); });
      if (!/^https:\/\//i.test(u) || !hostOf(u) || hosts.indexOf(hostOf(u)) < 0) return null;
    }
    return { s: s.id, a: a, b: b, u: u, ep: ep ? ep.title : "an earlier episode", date: ep ? ep.date : "", image: ep ? ep.image : "" };
  }
  function playClip(c, btn) {
    var s = byId[c.s] || { name: c.s };
    setLocked(false);
    setTour({ kind: "clip", end: c.b, next: function () {
      aud.pause(); setTour(null); $("psub").textContent = "end of clip · press play to keep listening";
      if (lbClip === c) { lbState = "ended"; syncLb(); }
    } });
    play({ audio: c.u, t: c.a, title: s.name, sub: "clip · " + clock(c.b - c.a) + " · " + c.ep, image: s.image, show: c.s, ep: c.ep, btn: btn });
  }
  // A shared clip opens in its own card over the page, with the show's artwork.
  var lb = $("lb"), lbClip = null, lbState = "idle", lbMode = "got", lbUrl = "";
  function syncLb() {
    if (!lbClip || lb.hidden) return;
    var c = lbClip, len = c.b - c.a, at = lbState === "idle" ? 0 : lbState === "ended" ? len : Math.min(len, Math.max(0, aud.currentTime - c.a));
    $("lbfill").style.width = (100 * at / len) + "%";
    $("lbnow").textContent = clock(at);
    $("lbplay").textContent = lbState === "idle" ? "► play clip" : lbState === "ended" ? "↻ play it again" : aud.paused ? "► carry on" : "❚❚ pause";
    if (lbMode === "made") $("lbplay").textContent = lbState === "idle" ? "► Listen to your clip" : lbState === "ended" ? "↻ Listen again" : aud.paused ? "► Carry on" : "❚❚ Pause";
    if ($("lbkeep")) $("lbkeep").textContent = lbState === "ended" ? "keep listening from here ›" : "hear the whole episode from here ›";
  }
  // The window shown to the person who just made a clip: check it, then share it.
  function openMade(c) {
    var s = byId[c.s] || { name: c.s }, url = clipLink(c);
    var ep = (s.episodes || []).filter(function (e) { return e.audio && hashOf(e.audio) === hashOf(c.u); })[0] || {};
    var img = safeUrl(ep.image) || safeUrl(s.image);
    var canShare = typeof navigator.share === "function";
    lbClip = { s: c.s, a: c.a, b: c.b, u: c.u, ep: c.ep || ep.title || "", date: ep.date || "", image: ep.image || "" };
    lbState = "idle"; lbMode = "made"; lbUrl = url;
    var big = function (act, label, cls) { return '<button class="btn ' + (cls || "") + '" type="button" data-l="' + act + '">' + label + '</button>'; };
    lb.innerHTML = '<div class="lbcard made" role="dialog" aria-modal="true" aria-labelledby="lbshow">' +
      '<button class="pclose lbx" type="button" data-l="x" aria-label="Close and go back to the site">✕</button>' +
      '<div class="lbart">' + (img ? '<img class="art" alt="" src="' + esc(img) + '">' : '<div class="art" aria-hidden="true">' + esc(initials(s.name)) + '</div>') + '</div>' +
      '<span class="lab lbk">your clip is ready · ' + clock(c.b - c.a) + '</span><h2 id="lbshow">' + esc(s.name) + '</h2>' +
      '<p class="lbep">' + esc(lbClip.ep) + dot(lbClip.date) + ' · from ' + clock(c.a) + ' to ' + clock(c.b) + '</p>' +
      '<div class="lbbar" aria-hidden="true"><i id="lbfill"></i></div><div class="lbtime"><span id="lbnow">0:00</span><span>' + clock(c.b - c.a) + '</span></div>' +
      '<button class="btn" type="button" data-l="play" id="lbplay">► Listen to your clip</button>' +
      (canShare ? big("share", "Share…", "y")
        : '<a class="btn y" target="_blank" rel="noopener" data-l="xpost" href="https://x.com/intent/post?text=' + encodeURIComponent("Listen to this, from " + s.name + ":") + '&url=' + encodeURIComponent(url) + '">Post on X</a>' +
          '<a class="btn" data-l="mailto" href="mailto:?subject=' + encodeURIComponent("A clip from " + s.name) + '&body=' + encodeURIComponent("Listen to this, from " + s.name + (lbClip.ep ? " (" + lbClip.ep + ")" : "") + ":\n\n" + url + "\n") + '">Send by email</a>') +
      big("copy", "Copy the link") +
      big("save", "Save to my clips") + big("edit", "✎ Edit clip") +
      '<p class="lbsay" id="lbsay" role="status" aria-live="polite"></p></div>';
    lb.hidden = false; document.body.classList.add("lb-open");
    syncLb(); track("clip-made", c.s);
    try { $("lbplay").focus(); } catch (e) {}
  }
  function closeLb() {
    if (lb.hidden) return;
    lb.hidden = true; lbClip = null; document.body.classList.remove("lb-open");
    try { history.replaceState(null, "", location.pathname + location.search); } catch (e) {}
  }
  function openClipLink(str) {
    var c = readClip(str), s = c && byId[c.s];
    lbClip = c; lbState = "idle"; lbMode = "got";
    if (!c) {
      lb.innerHTML = '<div class="lbcard" role="dialog" aria-modal="true" aria-label="Clip"><span class="lab lbk">clip</span><h2>This clip can no longer be played.</h2>' +
        '<p class="lbep">Its episode has left the show\'s feed.</p><button class="btn y" type="button" data-l="x" id="lbplay">look around squelch ›</button></div>';
    } else {
      var img = safeUrl(c.image) || safeUrl(s.image);
      lb.innerHTML = '<div class="lbcard" role="dialog" aria-modal="true" aria-labelledby="lbshow">' +
        '<button class="pclose lbx" type="button" data-l="x" aria-label="Close">✕</button>' +
        '<div class="lbart">' + (img ? '<img class="art" alt="" src="' + esc(img) + '">' : '<div class="art" aria-hidden="true">' + esc(initials(s.name)) + '</div>') + '</div>' +
        '<span class="lab lbk">clip · ' + clock(c.b - c.a) + '</span><h2 id="lbshow">' + esc(s.name) + '</h2>' +
        '<p class="lbep">' + esc(c.ep) + dot(c.date) + ' · from ' + clock(c.a) + '</p>' +
        '<div class="lbbar" aria-hidden="true"><i id="lbfill"></i></div><div class="lbtime"><span id="lbnow">0:00</span><span>' + clock(c.b - c.a) + '</span></div>' +
        '<button class="btn y" type="button" data-l="play" id="lbplay">► play clip</button>' +
        '<button class="btn sm" type="button" data-l="keep" id="lbkeep">hear the whole episode from here ›</button>' +
        '<button class="btn sm" type="button" data-l="show">more from ' + esc(s.name) + ' ›</button>' +
        '<p class="lab lbfoot">shared from squelch: same story, different shows. <button class="linkbtn" type="button" data-l="x">look around ›</button></p></div>';
    }
    lb.hidden = false; document.body.classList.add("lb-open");
    syncLb();
    try { $("lbplay").focus(); } catch (e) {}
  }
  lb.addEventListener("click", function (ev) {
    if (ev.target === lb) return closeLb();                       // the dark area around the card
    var b = ev.target.closest ? ev.target.closest("[data-l]") : null, c = lbClip;
    if (!b) return;
    var what = b.getAttribute("data-l");
    if (what === "x" || !c) return closeLb();
    if (what === "play") {
      if (lbState === "playing") { if (aud.paused) { var pr = aud.play(); if (pr && pr.catch) pr.catch(function () {}); } else aud.pause(); }
      else { track("clip-play", c.s); lbState = "playing"; playClip(c); }
      return syncLb();
    }
    if (what === "keep") {                                          // carry on with the episode in the normal player
      var s = byId[c.s] || { name: c.s };
      track("clip-keep", c.s);
      if (lbState === "idle") { setTour(null); play({ audio: c.u, t: c.a, title: s.name, sub: c.ep, image: c.image || s.image, show: c.s, ep: c.ep }); }
      else { setTour(null); var p2 = aud.play(); if (p2 && p2.catch) p2.catch(function () {}); $("psub").textContent = c.ep; }
      return closeLb();
    }
    if (what === "show") { closeLb(); track("show", c.s); location.href = "show/" + encodeURIComponent(c.s) + "/"; return; }

    // the rest belong to the "your clip is ready" window
    var s2 = byId[c.s] || { name: c.s }, say = function (t) { if ($("lbsay")) $("lbsay").textContent = t; };
    if (what === "share") {
      track("clip-share", c.s);
      try { navigator.share({ title: "A clip from " + s2.name, text: "Listen to this, from " + s2.name + ":", url: lbUrl }).catch(function () {}); } catch (e) { say("Sharing isn't available here. Copy the link instead."); }
    }
    if (what === "xpost") { track("clip-x", c.s); say("X is opening in a new tab with your link filled in."); }
    if (what === "mailto") { track("clip-mail", c.s); say("Your email is opening with the link filled in."); }
    if (what === "copy") {
      track("clip-link", c.s);
      var ok = function () { say("Link copied. Paste it into a post, a message or an email."); b.textContent = "✓ Link copied"; };
      var no = function () { say("Couldn't copy it for you. Here is the link: " + lbUrl); };
      try { navigator.clipboard.writeText(lbUrl).then(ok, no); } catch (e) { no(); }
    }
    if (what === "save") {
      if (!clips.some(function (k) { return k.u === c.u && k.a === c.a && k.b === c.b; })) {
        clips.unshift({ s: c.s, u: c.u, ep: c.ep, a: c.a, b: c.b, made: Date.now(), n: clipName(c) });
        clips = clips.slice(0, 500); saveClips(); renderClips();
      }
      track("clip-save", c.s); b.textContent = "✓ Saved to my clips";
      say("Saved on this device. Find it under “my clips” in the menu.");
    }
    if (what === "edit") {                                          // back to the trimming tool, with the clip as it was
      if (!aud.paused) aud.pause();
      setTour(null); closeLb();
      $("clipper").hidden = false; clipBtn(true); if (clip) drawClipper();
    }
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closeLb(); });
  ["timeupdate", "playing", "pause"].forEach(function (n) { aud.addEventListener(n, syncLb); });
  function clipBtn(on) { var b = $("pclip"); b.setAttribute("aria-pressed", on ? "true" : "false"); b.textContent = on ? "\u2715 cancel clip" : "clip this"; }
  function closeClipper() { $("clipper").hidden = true; clip = null; clipBtn(false); }
  // ---- the trimming strip: a ruler of the episode around the clip, with a handle to drag at each end ----
  var view = null, drag = null, keyT = 0, clipUsed = false;
  function clipDur() { var d = aud.duration; return (isFinite(d) && d > 0) ? Math.floor(d) : Math.max(clip.b + 900, 14400); }
  function fitView() {                                 // show the clip with room either side
    var len = clip.b - clip.a, pad = Math.max(45, Math.round(len * 0.6)), a = clip.a - pad, b = clip.b + pad, d = clipDur();
    if (a < 0) { b -= a; a = 0; }
    if (b > d) { a = Math.max(0, a - (b - d)); b = d; }
    view = { a: a, b: b };
  }
  function setEdge(side, t) {                          // move one end (or "m": the whole clip), inside the rules. Returns a note if a limit was hit.
    var d = clipDur(), len = clip.b - clip.a, note = "";
    t = Math.round(t);
    if (side === "a") { if (t < clip.b - MAXCLIP) note = "clips top out at five minutes."; clip.a = Math.min(clip.b - 3, Math.max(0, clip.b - MAXCLIP, t)); }
    else if (side === "b") { if (t > clip.a + MAXCLIP) note = "clips top out at five minutes."; clip.b = Math.max(clip.a + 3, Math.min(d, clip.a + MAXCLIP, t)); }
    else { clip.a = Math.min(Math.max(0, d - len), Math.max(0, t)); clip.b = clip.a + len; }
    return note;
  }
  function audition(side) {                            // let the edge that just moved be heard
    setLocked(false);
    setTour({ kind: "clip", end: clip.b, next: function () { aud.pause(); setTour(null); } });
    seekTo(side === "b" ? Math.max(clip.a, clip.b - 3) : clip.a);
    var pr = aud.play(); if (pr && pr.catch) pr.catch(function () {});
    clipUsed = true; return "";
  }
  function paintClip(msg) {
    if (!clip || !view || !$("clstrip")) return;
    var span = view.b - view.a, pc = function (t) { return ((t - view.a) / span * 100).toFixed(3) + "%"; };
    var steps = [5, 10, 15, 30, 60, 120, 300, 600], step = 600, k, t, h = "";
    for (k = 0; k < steps.length; k++) if (span / steps[k] <= 13) { step = steps[k]; break; }
    for (t = Math.ceil(view.a / step) * step; t <= view.b; t += step) h += '<i class="tk' + ((t / step) % 2 ? "" : " mj") + '" style="left:' + pc(t) + '">' + ((t / step) % 2 ? "" : "<s>" + clock(t) + "</s>") + '</i>';
    $("clticks").innerHTML = h;
    $("clband").style.left = pc(clip.a); $("clband").style.width = ((clip.b - clip.a) / span * 100).toFixed(3) + "%";
    $("clha").style.left = pc(clip.a); $("clhb").style.left = pc(clip.b);
    $("clha").setAttribute("aria-valuenow", clip.a); $("clha").setAttribute("aria-valuetext", clock(clip.a));
    $("clhb").setAttribute("aria-valuenow", clip.b); $("clhb").setAttribute("aria-valuetext", clock(clip.b));
    $("clta").textContent = clock(clip.a); $("cltb").textContent = clock(clip.b); $("cllen").textContent = clock(clip.b - clip.a) + " long";
    if (msg !== undefined) $("clmsg").textContent = msg || (clipUsed ? "" : "Drag the yellow handles to set where your clip starts and ends.");
    paintWords();
    paintHead();
  }
  // ---- what the clip says: its opening and closing words, from the episode's transcript when there is one ----
  var wordsBy = {}, wordsKey = "";
  function loadWords() {
    if (!clip) return;
    var u = clip.u, key = hashOf(u), s = byId[clip.s] || {};
    var ep = (s.episodes || []).filter(function (e) { return e.audio === u; })[0];
    if (!ep || !ep.words || wordsBy[key] !== undefined) return paintWords();
    wordsBy[key] = null;
    fetch("data/words/" + key + ".json").then(function (r) { return r.ok ? r.json() : null; }).then(function (rows) {
      if (!rows || !rows.length) return;
      var out = [], i, j, w, t0, t1;
      for (i = 0; i < rows.length; i++) {              // spread each line's words evenly across the time it covers
        w = String(rows[i][1]).split(/\s+/).filter(Boolean); t0 = +rows[i][0]; t1 = i + 1 < rows.length ? +rows[i + 1][0] : t0 + 6;
        if (t1 - t0 > 15) t1 = t0 + 15;
        for (j = 0; j < w.length; j++) out.push([t0 + (t1 - t0) * j / w.length, w[j]]);
      }
      wordsBy[key] = out; wordsKey = ""; paintWords();
    }).catch(function () {});
  }
  function clipText(c, n) {                            // the clip's opening and closing words, as plain text ("" if no transcript)
    var ws = wordsBy[hashOf(c.u)]; if (!ws) return "";
    var lo = 0, hi = ws.length, m, i, got = [];
    while (lo < hi) { m = (lo + hi) >> 1; if (ws[m][0] < c.a) lo = m + 1; else hi = m; }
    for (i = lo; i < ws.length && ws[i][0] < c.b; i++) got.push(ws[i][1]);
    return !got.length ? "" : got.length <= n * 2 + 2 ? got.join(" ") : got.slice(0, n).join(" ") + " \u2026 " + got.slice(-n).join(" ");
  }
  function paintWords() {
    var el = $("clwords"); if (!el || !clip) return;
    var key = clip.a + "~" + clip.b;
    if (!wordsBy[hashOf(clip.u)]) { el.hidden = true; return; }
    if (key === wordsKey && !el.hidden) return;
    wordsKey = key;
    var txt = clipText(clip, window.innerWidth < 600 ? 9 : 15);
    if (!txt) { el.hidden = true; return; }
    el.hidden = false;
    el.innerHTML = "\u201C" + esc(txt).replace(" \u2026 ", " <i>\u2026</i> ") + "\u201D";
  }
  function paintHead() {
    var ph = $("clph"); if (!ph || !view || !clip) return;
    var t = aud.currentTime || 0, on = t >= view.a && t <= view.b && nowMeta && nowMeta.audio === clip.u;
    ph.hidden = !on; if (on) ph.style.left = ((t - view.a) / (view.b - view.a) * 100).toFixed(3) + "%";
  }
  aud.addEventListener("timeupdate", function () { if (clip && !$("clipper").hidden) paintHead(); });
  function drawClipper(msg) {
    var cell = function (k, name) {
      var nb = function (d, lab, say) { return '<button class="btn sm nb" type="button" data-c="' + k + d + '" aria-label="Move the ' + name + ' one second ' + say + '">' + lab + '</button>'; };
      return '<div class="clcell">' + nb("-1", "−1", "earlier") + '<b><small>' + name + 's</small><span id="clt' + k + '"></span></b>' + nb("+1", "+1", "later") + '</div>';
    };
    var grip = function (k, name) { return '<button class="clh clh' + k + '" id="clh' + k + '" type="button" data-h="' + k + '" role="slider" aria-label="Clip ' + name + '. Drag, or use the arrow keys." aria-valuemin="0"><i></i></button>'; };
    $("clipper").innerHTML = '<div class="cl clhead"><span class="lab">clip from ' + esc((byId[clip.s] || {}).name || "") + ' · <span id="cllen"></span></span>' +
      '<button class="pclose" type="button" data-c="x" aria-label="Close the clip tool">✕</button></div>' +
      '<div class="clread">' + cell("a", "start") + cell("b", "end") + '</div>' +
      '<div class="clstrip" id="clstrip"><div class="clticks" id="clticks" aria-hidden="true"></div><div class="clband" id="clband" data-h="m" title="Drag to slide the whole clip"></div>' +
      '<div class="clph" id="clph" aria-hidden="true" hidden></div>' + grip("a", "start") + grip("b", "end") + '</div>' +
      '<p class="clwords" id="clwords" hidden></p>' +
      '<div class="cl clgo"><button class="btn sm" type="button" data-c="p">► preview</button><button class="btn sm y" type="button" data-c="m">make clip ›</button></div>' +
      '<p class="lab" id="clmsg" aria-live="polite"></p>';
    fitView(); paintClip(msg || "");
  }
  (function () {                                       // dragging: a handle moves one end, the yellow band slides the whole clip
    var box = $("clipper"), lastX = 0, raf = 0;
    function timeAt(x) { var r = $("clstrip").getBoundingClientRect(); return view.a + (x - r.left) / r.width * (view.b - view.a); }
    function loop() {
      if (!drag) return;
      var r = $("clstrip").getBoundingClientRect(), span = view.b - view.a, sh = 0;
      if (lastX < r.left + 26 && view.a > 0) sh = -Math.min(view.a, span * 0.012);                 // near an edge: the ruler rolls along
      else if (lastX > r.right - 26 && view.b < clipDur()) sh = Math.min(clipDur() - view.b, span * 0.012);
      if (sh) { view.a += sh; view.b += sh; }
      drag.note = setEdge(drag.side, timeAt(lastX) - drag.off) || drag.note;
      clipUsed = true; paintClip(drag.note || "");
      raf = requestAnimationFrame(loop);
    }
    box.addEventListener("pointerdown", function (ev) {
      var h = ev.target.closest ? ev.target.closest("[data-h]") : null;
      if (!h || !clip || (ev.button !== undefined && ev.button > 0)) return;
      ev.preventDefault();
      var side = h.getAttribute("data-h");
      lastX = ev.clientX;
      drag = { side: side, id: ev.pointerId, off: timeAt(ev.clientX) - (side === "b" ? clip.b : clip.a), note: "", el: h };
      try { h.setPointerCapture(ev.pointerId); } catch (e) {}
      if (!aud.paused) aud.pause();
      $("clstrip").classList.add("drag"); h.classList.add("on");
      cancelAnimationFrame(raf); raf = requestAnimationFrame(loop);
    });
    box.addEventListener("pointermove", function (ev) { if (drag && ev.pointerId === drag.id) lastX = ev.clientX; });
    function drop(ev) {
      if (!drag || (ev && ev.pointerId !== drag.id)) return;
      var side = drag.side, el = drag.el; cancelAnimationFrame(raf); drag = null;
      el.classList.remove("on"); if ($("clstrip")) $("clstrip").classList.remove("drag");
      if (!clip) return;
      fitView(); paintClip(audition(side === "b" ? "b" : "a")); track("clip-drag", side);
    }
    box.addEventListener("pointerup", drop); box.addEventListener("pointercancel", drop);
    box.addEventListener("keydown", function (ev) {
      var h = ev.target.closest ? ev.target.closest(".clh") : null; if (!h || !clip) return;
      var by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -5, PageUp: 5 }[ev.key]; if (!by) return;
      ev.preventDefault();
      var side = h.getAttribute("data-h"), note = setEdge(side, clip[side] + by * (ev.shiftKey ? 5 : 1));
      fitView(); paintClip(note || "");
      clearTimeout(keyT); keyT = setTimeout(function () { if (clip) paintClip(audition(side)); }, 600);
    });
  })();
  function openClipper() {
    if (!nowMeta || !nowMeta.show) return;
    var t = Math.floor(aud.currentTime || nowMeta.t || 0);
    clip = { s: nowMeta.show, u: nowMeta.audio, ep: nowMeta.ep || "", a: Math.max(0, t - 5), b: Math.max(0, t - 5) + 60, topic: nowMeta.topic || "" };
    $("clipper").hidden = false; clipBtn(true);
    drawClipper(); track("clip-tool");
  }
  $("pclip").addEventListener("click", function () { if (!$("clipper").hidden) closeClipper(); else openClipper(); });
  $("clipper").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("[data-c]") : null;
    if (!b || !clip) return;
    var c = b.getAttribute("data-c"), side = c.charAt(0), nowT = Math.floor(aud.currentTime || 0), msg = "";
    if (c === "x") return closeClipper();
    var step = /^[ab][+-]\d$/.test(c) ? +c.slice(1) : 0;
    if (step) msg = setEdge(side, clip[side] + step);
    if (step) { var heard = audition(side); msg = msg || heard; }
    if (c === "p") audition("a");
    if (c === "m") {                                   // done trimming: show the finished clip and the ways to share it
      if (!aud.paused) aud.pause();
      setTour(null);
      $("clipper").hidden = true; clipBtn(false);
      return openMade(clip);
    }
    fitView(); paintClip(msg);
  });
  var clipShown = 8, clipArmed = -1, clipEdit = -1;
  // A name for a clip nobody has named: the segment it falls in, else the topic it was heard under, else the show and the time.
  function clipName(c) {
    if (c.n) return c.n;
    var s = byId[c.s] || { name: c.s }, ep = (s.episodes || []).filter(function (e) { return e.audio === c.u; })[0], ch = "";
    ((ep && ep.chapters) || []).forEach(function (x) { if (x.t <= c.a + 2 && x.title && !SKIP.test(x.title)) ch = x.title; });
    return (ch || c.topic || s.name + " at " + clock(c.a)).slice(0, 80);
  }
  function renderClips() {
    var n = clips.length, q = ($("clipq").value || "").toLowerCase().trim(), only = $("clipshow").value, names = {}, order = [];
    clips.forEach(function (c) { if (!names[c.s]) { names[c.s] = (byId[c.s] || {}).name || c.s; order.push(c.s); } });
    $("navclips").textContent = n ? n : "";
    $("clipempty").hidden = !!n; $("clipnote").hidden = !n;
    $("clipfind").hidden = n < 5; $("clipshow").hidden = order.length < 2;
    if (only && !names[only]) only = "";
    $("clipshow").innerHTML = '<option value="">all shows</option>' + order.sort(function (x, y) { return names[x] < names[y] ? -1 : 1; }).map(function (id) {
      return '<option value="' + esc(id) + '"' + (id === only ? " selected" : "") + '>' + esc(names[id]) + '</option>'; }).join("");
    var hits = [];
    clips.forEach(function (c, j) {
      if (only && c.s !== only) return;
      if (q && (clipName(c) + " " + (names[c.s] || "") + " " + (c.ep || "")).toLowerCase().indexOf(q) < 0) return;
      hits.push(j);
    });
    $("clipcount").textContent = !n ? "" : (q || only) ? hits.length + " of " + n + (n === 1 ? " clip" : " clips")
      : n + (n === 1 ? " clip" : " clips") + (order.length > 1 ? " from " + order.length + " shows" : "");
    var canShare = typeof navigator.share === "function";
    $("cliplist").innerHTML = hits.slice(0, clipShown).map(function (j) {
      var c = clips[j], s = byId[c.s] || { name: c.s }, when = c.made ? new Date(c.made).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
      var nm = clipName(c), editing = clipEdit === j;
      return '<div class="seg"><button class="playbtn" type="button" data-j="' + j + '" aria-label="Play the clip ' + esc(nm) + '">' + PLAY + '</button><div>' +
        (editing ? '<span class="clren"><input class="clname" id="clname" type="text" maxlength="80" value="' + esc(nm) + '" aria-label="Name for this clip">' +
            '<button class="btn sm" type="button" data-rensave="' + j + '">save</button><button class="linkbtn" type="button" data-rencancel="1">cancel</button></span>'
          : '<b>' + esc(nm) + '</b>') +
        '<small>' + esc(s.name) + ' · ' + clock(c.b - c.a) + ' · ' + esc(c.ep) + (when ? ' · saved ' + when : '') + '</small>' +
        (editing ? '' : '<span class="clacts">' + (canShare ? '<button class="linkbtn" type="button" data-share="' + j + '">share</button>' : '') +
        '<button class="linkbtn" type="button" data-copy="' + j + '">copy link</button>' +
        '<button class="linkbtn" type="button" data-ren="' + j + '">rename</button>' +
        '<button class="linkbtn" type="button" data-del="' + j + '">' + (clipArmed === j ? "tap again to remove" : "remove") + '</button></span>') + '</div></div>';
    }).join("") || (n ? '<p class="clipnone">No clips match that. Try a show name or a word from the episode title.</p>' : "");
    var left = hits.length - clipShown;
    $("clipmore").hidden = left <= 0; if (left > 0) $("clipmore").textContent = "show " + Math.min(8, left) + " more";
  }
  $("cliplist").addEventListener("click", function (ev) {
    var t = ev.target.closest ? ev.target.closest("button") : null;
    if (!t) return;
    if (t.hasAttribute("data-j")) { var c = clips[+t.getAttribute("data-j")]; if (c) playClip(c, t); }
    else if (t.hasAttribute("data-ren")) { clipEdit = +t.getAttribute("data-ren"); clipArmed = -1; renderClips(); var f = $("clname"); if (f) { f.focus(); f.select(); } }
    else if (t.hasAttribute("data-rensave")) renameClip(+t.getAttribute("data-rensave"));
    else if (t.hasAttribute("data-rencancel")) { clipEdit = -1; renderClips(); }
    else if (t.hasAttribute("data-del")) {                       // two taps, so a slip of the thumb doesn't lose a clip
      var d = +t.getAttribute("data-del");
      if (clipArmed === d) { clips.splice(d, 1); clipArmed = -1; saveClips(); track("clip-remove"); } else clipArmed = d;
      renderClips();
    }
    else if (t.hasAttribute("data-share")) {
      var sc = clips[+t.getAttribute("data-share")], sn = (byId[sc.s] || {}).name || sc.s;
      try { navigator.share({ title: "A clip from " + sn, text: "Listen to this, from " + sn + ":", url: clipLink(sc) }).catch(function () {}); } catch (e) {}
      track("clip-share", sc.s);
    }
    else if (t.hasAttribute("data-copy")) {
      var url = clipLink(clips[+t.getAttribute("data-copy")]);
      var done = function (ok) { t.textContent = ok ? "copied" : "copy failed"; setTimeout(function () { t.textContent = "copy link"; }, 1600); };
      try { navigator.clipboard.writeText(url).then(function () { done(true); }, function () { done(false); }); } catch (e) { done(false); }
    }
  });
  function renameClip(j) {
    var f = $("clname"), v = f ? f.value.replace(/\s+/g, " ").trim().slice(0, 80) : "";
    if (clips[j] && v) { clips[j].n = v; saveClips(); track("clip-rename"); }
    clipEdit = -1; renderClips();
  }
  $("cliplist").addEventListener("keydown", function (ev) {
    if (!ev.target || ev.target.id !== "clname") return;
    if (ev.key === "Enter") { ev.preventDefault(); renameClip(clipEdit); }
    else if (ev.key === "Escape") { clipEdit = -1; renderClips(); }
  });
  $("clipq").addEventListener("input", function () { clipShown = 8; clipArmed = -1; clipEdit = -1; renderClips(); });
  $("clipshow").addEventListener("change", function () { clipShown = 8; clipArmed = -1; renderClips(); });
  $("clipmore").addEventListener("click", function () { clipShown += 8; renderClips(); });
  $("clipstart").addEventListener("click", function () { var b = $("herotrend"); if (b) b.click(); track("clip-start"); });
  renderClips();
  // ---- feedback box: only shown once the address that receives notes is set ----
  (function () {
    var to = safeUrl(SITE.feedback_url); if (!to || !$("feedback")) return;
    $("feedback").hidden = false;
    $("tellme").innerHTML = '<a href="#feedback">tell me</a>';
    var busy = false, say = function (t) { $("fbsay").textContent = t; };
    $("fbform").addEventListener("submit", function (ev) {
      ev.preventDefault(); if (busy) return;
      var msg = $("fbmsg").value.trim(), k = document.querySelector('input[name="fbkind"]:checked');
      if (msg.length < 5) { say("Write a few words first."); $("fbmsg").focus(); return; }
      busy = true; $("fbsend").disabled = true; say("sending…");
      fetch(to, { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ kind: k ? k.value : "other", message: msg, contact: $("fbwho").value.trim(), website: $("fbtrap").value, page: location.hash || "" }) })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok && j.ok, status: r.status }; }); })
        .then(function (r) {
          busy = false; $("fbsend").disabled = false;
          if (r.ok) { track("feedback", k ? k.value : "other"); $("fbmsg").value = ""; say(""); $("fbform").hidden = true; $("fbdone").hidden = false; return; }
          say(r.status === 429 ? "That's the limit for today. Try again tomorrow." : "That didn't send. Your note is still here, so try again in a minute.");
        })
        .catch(function () { busy = false; $("fbsend").disabled = false; say("That didn't send. Check your connection and try again."); });
    });
    $("fbmsg").addEventListener("input", function () { if ($("fbsay").textContent) say(""); });
    $("fbagain").addEventListener("click", function () { $("fbdone").hidden = true; $("fbform").hidden = false; $("fbmsg").focus(); });
  })();

  // ---------- links that open a topic, a show or a clip ----------
  function route() {
    var h = (location.hash || "").slice(1);
    if (h.indexOf("clip=") === 0) return openClipLink(h.slice(5));
    if (h.indexOf("topic-") === 0) {
      for (var i = 0; i < topics.length; i++) if (topics[i].slug === h.slice(6)) {
        showTopic(i, true);
        $("crosstalk").scrollIntoView({ block: "start" });
        return;
      }
    } else if (h.indexOf("show-") === 0 && byId[h.slice(5)]) location.replace("show/" + encodeURIComponent(h.slice(5)) + "/");   // old links to the panel
    else if (h.indexOf("card-") === 0 && $(h)) $(h).scrollIntoView({ block: "center" });      // back from a show page
  }
  window.addEventListener("hashchange", route);
  route();

  // ---------- moving between pages while something is playing: the page is swapped in place, so the audio carries on ----------
  (function () {
    if (!window.fetch || !window.DOMParser || !window.history || !history.pushState) return;
    var main = $("top"), root = location.origin + "/", here = location.pathname, busy = null;
    var OURS = /^\/(?:|support\/|topic\/(?:[^\/]+\/)?|show\/[^\/]+\/(?:[^\/]+\/)?|sunday-signal\/\d+\/)$/;
    function own(m) { return [].filter.call(m.children, function (n) { return n.tagName === "STYLE" || n.id === "signal" || n.id === "showpg"; }); }
    function copyHead(doc, sel) {
      var a = document.head.querySelector(sel), b = doc.head.querySelector(sel);
      if (a && b) { if (a.tagName === "LINK") a.setAttribute("href", b.href || b.getAttribute("href")); else a.setAttribute("content", b.getAttribute("content") || ""); }
      else if (a && !b && a.name === "robots") a.remove();
      else if (!a && b) document.head.appendChild(document.importNode(b, true));
    }
    function go(url, push) {
      var mine = busy = {};
      fetch(url, { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(function (t) {
        if (mine !== busy) return;
        var doc = new DOMParser().parseFromString(t, "text/html"), nm = doc.getElementById("top");
        if (!nm || !doc.getElementById("player")) throw 0;
        var b0 = doc.querySelector("base"); if (b0) b0.remove();          // read the new page's addresses against the site, not against where we are
        var nb = doc.createElement("base"); nb.href = root; doc.head.insertBefore(nb, doc.head.firstChild);
        own(main).forEach(function (n) { n.parentNode.removeChild(n); });
        var first = main.firstChild;
        own(nm).forEach(function (n) { main.insertBefore(document.importNode(n, true), first); });
        var base = document.querySelector("base") || document.head.insertBefore(document.createElement("base"), document.head.firstChild);
        base.setAttribute("href", root);
        if (push) history.pushState({ sq: 1 }, "", url);
        here = location.pathname;
        var keep = ["playing", "lb-open"].filter(function (c) { return document.body.classList.contains(c); });
        document.body.className = doc.body.className; keep.forEach(function (c) { document.body.classList.add(c); });
        document.title = doc.title;
        ["link[rel=canonical]", "meta[name=description]", "meta[name=robots]"].forEach(function (q) { copyHead(doc, q); });
        [].forEach.call(main.querySelectorAll("#signal script, #showpg script"), function (old) {       // a page's own games and the like
          if (old.type && !/javascript|module/.test(old.type)) return;
          var sc = document.createElement("script"); sc.text = old.text; old.parentNode.replaceChild(sc, old);
        });
        signalPage(); showPage();
        var h = location.hash.slice(1), el = h && document.getElementById(h);
        if (el) el.scrollIntoView({ block: "start" }); else { window.scrollTo(0, 0); if (h) route(); }
        try { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path: location.pathname }); } catch (e) {}
      }).catch(function () { if (mine === busy) location.href = url; });
    }
    document.addEventListener("click", function (ev) {
      if (ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      var a = ev.target.closest ? ev.target.closest("a[href]") : null;
      if (!a || a.target || a.hasAttribute("download") || a.origin !== location.origin || !OURS.test(a.pathname)) return;
      if (a.pathname === location.pathname) return;          // a spot on this page
      if (player.hidden) return;                             // nothing is playing: an ordinary page load does
      ev.preventDefault(); go(a.href, true);
    });
    window.addEventListener("popstate", function () { if (location.pathname !== here) go(location.href, false); });
  })();

  // ---------- new since your last visit (test) ----------
  if (TEST && prev && band.hidden) {
    var nt = topics.filter(function (t) { return isNew(t.first); });
    var ns = D.shows.filter(function (s) { return (s.episodes || []).some(function (e) { return isNew(e.date); }); });
    ns.sort(function (a, b) { return (follow[b.id] ? 1 : 0) - (follow[a.id] ? 1 : 0); });
    if (nt.length || ns.length) {
      var hrs = (Date.now() - prev) / 36e5;
      var when = hrs < 1 ? "under an hour ago" : hrs < 24 ? Math.round(hrs) + (Math.round(hrs) === 1 ? " hour ago" : " hours ago") : hrs < 48 ? "yesterday" : Math.floor(hrs / 24) + " days ago";
      var few = window.matchMedia && window.matchMedia("(max-width:820px)").matches;
      var some = function (arr, n, f, more) { return arr.slice(0, n).map(f).join("") + (arr.length > n ? '<a class="bchip more" href="' + more + '">+' + (arr.length - n) + ' more</a>' : ""); };
      showBand('<span class="blab">new since your last visit · ' + when + '</span><div class="bitems">' +
        (nt.length ? '<span class="bgrp"><span class="bsub">topics</span>' + some(nt, few ? 2 : 4, function (t) { return '<a class="bchip" href="#topic-' + esc(t.slug) + '">' + esc(t.label) + '</a>'; }, "#crosstalk") + '</span>' : "") +
        (ns.length ? '<span class="bgrp"><span class="bsub">episodes</span>' + some(ns, few ? 2 : 5, function (s) { return '<a class="bchip" href="show/' + esc(s.id) + '/\">' + (follow[s.id] ? "★ " : "") + esc(s.name) + '</a>'; }, "#shows") + '</span>' : "") +
        '</div>');
      track("since-band");
    }
  }

  // ---------- the feed: explain it and offer the address, instead of opening a page of code ----------
  (function () {
    var base = (safeUrl(SITE.url) || location.href.split(/[?#]/)[0].replace(/[^/]*$/, "")).replace(/\/$/, "");
    $("feedurl").value = base + "/crosstalk.xml";
    $("feedbtn").addEventListener("click", function () {
      var open = $("feedbox").hidden;
      $("feedbox").hidden = !open; $("feedbtn").setAttribute("aria-expanded", open ? "true" : "false");
      if (open) track("feed-open");
    });
    $("feedurl").addEventListener("focus", function () { this.select(); });
    var shut = function () { $("feedbox").hidden = true; $("feedbtn").setAttribute("aria-expanded", "false"); };
    $("feedclose").addEventListener("click", shut);
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") shut(); });
    document.addEventListener("click", function (ev) {
      if (!$("feedbox").hidden && !$("feedbox").contains(ev.target) && !$("feedbtn").contains(ev.target)) shut();
    });
    $("feedcopy").addEventListener("click", function () {
      var b = this, done = function (ok) { b.textContent = ok ? "copied" : "select and copy it"; if (!ok) $("feedurl").select(); setTimeout(function () { b.textContent = "copy address"; }, 2000); };
      track("feed-copy");
      try { navigator.clipboard.writeText($("feedurl").value).then(function () { done(true); }, function () { done(false); }); } catch (e) { done(false); }
    });
  })();

  // ---------- open mic: record a voice note and send it for review ----------
  // Shown only when shows.json names the program that receives notes. Nothing is published from here:
  // every note waits on a private review page.
  (function () {
    var to = safeUrl(SITE.notes_url);
    if (!to) return;
    $("openmic").hidden = false;
    var LIMIT = 90, rec = null, stream = null, chunks = [], blob = null, began = 0, tick = null, took = 0;
    var show = function (which) { ["idle", "live", "form"].forEach(function (k) { $("mic-" + k).hidden = k !== which; }); };
    var say = function (t) { $("mic-msg").textContent = t || ""; };
    function stopTracks() { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
    function finish() {
      clearInterval(tick); stopTracks();
      took = Math.min(LIMIT, Math.round((Date.now() - began) / 1000));
      blob = new Blob(chunks, { type: (rec && rec.mimeType) || "audio/webm" });
      if (blob.size < 2000 || took < 2) { show("idle"); return say("That was too short to keep. Try again."); }
      $("mic-play").src = URL.createObjectURL(blob);
      show("form"); say("");
    }
    $("mic-rec").addEventListener("click", function () {
      if (!navigator.mediaDevices || !window.MediaRecorder) return say("This browser can't record here. Try Safari or Chrome on your phone.");
      say("");
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (s) {
        stream = s; chunks = [];
        var type = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].filter(function (t) { return MediaRecorder.isTypeSupported(t); })[0];
        rec = new MediaRecorder(s, type ? { mimeType: type, audioBitsPerSecond: 64000 } : undefined);
        rec.addEventListener("dataavailable", function (e) { if (e.data && e.data.size) chunks.push(e.data); });
        rec.addEventListener("stop", finish);
        if (!aud.paused) aud.pause();                          // don't record the player over the voice
        rec.start(); began = Date.now(); show("live"); track("mic-record");
        $("mic-time").textContent = clock(LIMIT);
        tick = setInterval(function () {
          var left = LIMIT - (Date.now() - began) / 1000;
          $("mic-time").textContent = clock(Math.max(0, Math.ceil(left)));
          if (left <= 0 && rec.state === "recording") rec.stop();
        }, 250);
      }).catch(function () { say("The microphone is blocked. Allow it for this site in your browser, then try again."); });
    });
    $("mic-stop").addEventListener("click", function () { if (rec && rec.state === "recording") rec.stop(); });
    $("mic-redo").addEventListener("click", function () { blob = null; $("mic-play").removeAttribute("src"); show("idle"); say(""); });
    $("mic-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!blob) return;
      var f = new FormData();
      f.append("audio", blob, "note." + (/mp4/.test(blob.type) ? "m4a" : "webm"));
      f.append("name", $("mic-name").value); f.append("handle", $("mic-handle").value); f.append("about", $("mic-about").value);
      f.append("seconds", String(took)); f.append("consent", $("mic-ok").checked ? "yes" : "no");
      $("mic-send").disabled = true; say("sending…");
      fetch(to.replace(/\/$/, "") + "/note", { method: "POST", body: f }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || !d.ok) throw new Error(d.error || "It didn't go through. Try again in a minute."); });
      }).then(function () {
        track("mic-sent"); blob = null; $("mic-form").reset(); $("mic-play").removeAttribute("src"); show("idle");
        say("Got it. Thank you. If it makes the cut you'll hear it in a listeners' edition.");
      }).catch(function (e) { say(e.message); }).then(function () { $("mic-send").disabled = false; });
    });
  })();

  // ---------- odds and ends ----------
  if ($("nshows")) $("nshows").textContent = D.shows.length;
  if (D.sample) $("samplenote").hidden = false;
  // ---------- today's headlines: sections to scan, a short version on a tap, and a bookmark that stays on this device ----------
  (function () {
    var ALL = (D.headlines || []).filter(function (x) { return x && x.t && safeUrl(x.u) && x.d; });
    function inCat(c) { return ALL.filter(function (x) { return (x.c || "top") === c; }); }
    var front = inCat("top"), newest = front.length ? (Date.now() - new Date(front[0].d).getTime()) / 36e5 : 99;
    if (front.length < 3 || newest > 8) { $("navnews").hidden = true; return; }      // nothing recent: say nothing
    var CATS = (D.headline_cats && D.headline_cats.length ? D.headline_cats : [{ id: "top", name: "Top stories" }]).filter(function (c) { return c.id === "top" || inCat(c.id).length >= 3; });
    var PER = 8, page = 0, cat = "top", saved = [], shown = null;
    try { var was = localStorage.getItem("squelch.hlcat"); if (CATS.some(function (c) { return c.id === was; })) cat = was; } catch (e) {}
    try { saved = (JSON.parse(localStorage.getItem("squelch.saved") || "[]") || []).filter(function (x) { return x && x.t && safeUrl(x.u); }); } catch (e) { saved = []; }
    var MARK = '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>';
    function since(iso) { var m = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 6e4)); return m < 60 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " hr ago" : Math.round(m / 1440) + " days ago"; }
    function isSaved(u) { return saved.some(function (x) { return x.u === u; }); }
    function find(u) { return ALL.concat(saved).filter(function (x) { return x.u === u; })[0]; }
    function toggle(u) {
      var x = find(u); if (!x) return;
      if (isSaved(u)) saved = saved.filter(function (y) { return y.u !== u; });
      else saved.unshift({ t: x.t, u: x.u, s: x.s, d: x.d, b: x.b || "", also: x.also || [] });
      saved = saved.slice(0, 100);
      try { localStorage.setItem("squelch.saved", JSON.stringify(saved)); } catch (e) {}
      track("headline-save", isSaved(u) ? "on" : "off");
      drawCats(); draw(); if (shown === u) face(x);
    }
    function rows() { return cat === "saved" ? saved : inCat(cat); }
    function draw() {
      var R = rows(), pages = Math.max(1, Math.ceil(R.length / PER));
      if (page >= pages) page = pages - 1;
      $("hl").innerHTML = R.slice(page * PER, page * PER + PER).map(function (x) {
        var on = isSaved(x.u), meta = esc([x.s].concat(x.also || []).join(" + ").toLowerCase()) + ' · ' + since(x.d);
        return '<div class="hlrow"><div><a href="' + esc(safeUrl(x.u)) + '" rel="noopener" target="_blank" data-open="' + esc(x.u) + '">' + esc(x.t) + (x.b ? '' : ' <span aria-hidden="true">↗</span>') + '</a><span class="hlmeta">' + meta + '</span></div>' +
          '<button class="hlsave" type="button" data-save="' + esc(x.u) + '" aria-pressed="' + on + '" aria-label="' + (on ? "Saved. Tap to remove" : "Save this story") + '">' + MARK + '</button></div>';
      }).join("");
      $("hlnone").hidden = R.length > 0;
      $("hlnone").textContent = cat === "saved" ? "Nothing saved yet. Tap the bookmark on a story to keep it here." : "Nothing new here right now.";
      $("hlpager").hidden = pages < 2;
      $("hlpage").textContent = "page " + (page + 1) + " of " + pages;
      $("hlnewer").disabled = page === 0; $("hlolder").disabled = page >= pages - 1;
    }
    function drawCats() {
      $("hlcats").innerHTML = CATS.concat([{ id: "saved", name: "Saved" + (saved.length ? " (" + saved.length + ")" : "") }]).map(function (c) {
        return '<button type="button" data-cat="' + esc(c.id) + '" aria-pressed="' + (c.id === cat) + '"' + (c.id === "saved" ? ' class="hlsavedcat"' : '') + '>' + esc(c.name) + '</button>';
      }).join("");
    }
    function face(x) {                                   // the card: the outlet's own short summary, and the way to the story
      $("briefs").textContent = [x.s].concat(x.also || []).join(" + ").toLowerCase() + " · " + since(x.d);
      $("brieft").textContent = x.t; $("briefb").textContent = x.b;
      $("briefgo").href = safeUrl(x.u); $("briefgo").textContent = "read full story ›";
      var on = isSaved(x.u); $("briefsave").textContent = on ? "saved ✓" : "save for later ›"; $("briefsave").setAttribute("aria-pressed", on);
      var L = deck(), i = at(L);
      $("briefpos").textContent = i < 0 ? "" : (i + 1) + " of " + L.length;
      $("briefprev").disabled = i <= 0; $("briefnext").disabled = i < 0 || i >= L.length - 1;
    }
    var walk = null;                                     // the stories the card steps through: the section as it was when the card opened
    function deck() { return walk || []; }
    function at(L) { for (var i = 0; i < L.length; i++) if (L[i].u === shown) return i; return -1; }
    function step(by) {
      var L = deck(), i = at(L) + by;
      if (i < 0 || i >= L.length) return;
      shown = L[i].u; face(L[i]); $("brief").scrollTop = 0;
      var n = rows().map(function (r) { return r.u; }).indexOf(shown);          // keep the list behind the card on the same story's page
      if (n >= 0 && Math.floor(n / PER) !== page) { page = Math.floor(n / PER); draw(); }
      track("headline-brief", L[i].s);
    }
    $("briefprev").addEventListener("click", function () { step(-1); });
    $("briefnext").addEventListener("click", function () { step(1); });
    $("brief").addEventListener("keydown", function (ev) { if (ev.key === "ArrowRight") { ev.preventDefault(); step(1); } else if (ev.key === "ArrowLeft") { ev.preventDefault(); step(-1); } });
    var sx = null, sy = 0, wheel = 0, wheelAt = 0;      // a sideways swipe on the card does the same: a finger on a phone, two fingers on a trackpad
    $("brief").addEventListener("pointerdown", function (ev) { if (ev.pointerType === "mouse") return; sx = ev.clientX; sy = ev.clientY; });
    $("brief").addEventListener("pointercancel", function () { sx = null; });
    $("brief").addEventListener("pointerup", function (ev) {
      if (sx == null) return;
      var dx = ev.clientX - sx, dy = ev.clientY - sy; sx = null;
      if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.2) step(dx < 0 ? 1 : -1);
    });
    $("brief").addEventListener("wheel", function (ev) {
      if (Math.abs(ev.deltaX) <= Math.abs(ev.deltaY)) return;
      ev.preventDefault();
      var now = Date.now(); if (now - wheelAt < 600) return;                  // one story per swipe, however long the glide
      wheel += ev.deltaX;
      if (Math.abs(wheel) > 60) { step(wheel > 0 ? 1 : -1); wheel = 0; wheelAt = now; }
    }, { passive: false });
    $("briefx").addEventListener("click", function () { $("brief").close(); });
    $("brief").addEventListener("click", function (ev) { if (ev.target === $("brief")) $("brief").close(); });   // a tap outside the card closes it
    $("brief").addEventListener("close", function () { shown = null; walk = null; });
    $("briefsave").addEventListener("click", function () { if (shown) toggle(shown); });
    $("headlines").addEventListener("click", function (ev) {
      var t = ev.target.closest ? ev.target : null; if (!t) return;
      var sv = t.closest("[data-save]"), cb = t.closest("[data-cat]"), a = t.closest("[data-open]");
      if (sv) toggle(sv.getAttribute("data-save"));
      else if (cb) { cat = cb.getAttribute("data-cat"); page = 0; try { if (cat !== "saved") localStorage.setItem("squelch.hlcat", cat); } catch (e) {} drawCats(); draw(); track("headline-section", cat); }
      else if (a) {
        var x = find(a.getAttribute("data-open"));
        if (x && x.b && $("brief").showModal && !ev.metaKey && !ev.ctrlKey && !ev.shiftKey) { ev.preventDefault(); shown = x.u; walk = rows().filter(function (r) { return r.b; }); face(x); $("brief").showModal(); track("headline-brief", x.s); }
        else if (x) track("headline", x.s);              // no summary to show: the link opens the story itself
      }
    });
    $("briefgo").addEventListener("click", function () { var x = shown && find(shown); if (x) track("headline", x.s); });
    $("hlnewer").addEventListener("click", function () { if (page > 0) { page--; draw(); $("headlines").scrollIntoView(); } });
    $("hlolder").addEventListener("click", function () { page++; draw(); $("headlines").scrollIntoView(); });
    if (D.generated) $("hlfresh").textContent = "updated " + since(D.generated) + " · refreshes every half hour";
    drawCats(); draw();
    $("headlines").hidden = false;
  })();
  if ($("deepcuts") && !$("deepcuts").hidden) $("navcuts").hidden = false;

  if (D.generated) $("updated").textContent = "Listings updated " + new Date(D.generated).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) + ".";
  if (/^https?:/.test(location.protocol)) $("cal").href = "webcal://" + location.host + location.pathname.replace(/[^/]*$/, "") + "squelch.ics";
})();
