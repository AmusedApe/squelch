// Squelch feedback box.
//
//   POST /feedback   anyone on squelch.guide: leave a note (JSON: kind, message, contact, page)
//   GET  /health     says the program is up
//   GET  /requests   the request line: how many hands each of today's headlines has, and the most requested (?span=day|week|month)
//   POST /request    raise or lower a hand for one headline (JSON: id, device, off)
//
// Notes are written to a private database and can't be read back through this program at all.
// A request names a headline only by its id. The headline's words always come from the site's own published list,
// never from the visitor, so nobody can put text of their own on the page through this.

const SITES = ["https://squelch.guide", "https://www.squelch.guide", "https://amusedape.github.io"];
const KINDS = ["add-show", "listed-show", "broken", "idea", "other"];
const PER_DAY = 5;          // notes one sender may leave in a day
const ALL_DAY = 400;        // notes accepted from everyone in a day, so a flood can't fill the database

const json = (body, status = 200, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra } });

function cors(request) {
  const origin = request.headers.get("origin") || "";
  const ok = SITES.includes(origin) || /^http:\/\/localhost(:\d+)?$/.test(origin);
  return ok ? { "access-control-allow-origin": origin, "vary": "origin", "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "content-type", "access-control-max-age": "86400" } : {};
}

const line = (v, max) => String(v || "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);
const text = (v, max) => String(v || "").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0009\u000b-\u001f\u007f]/g, " ").replace(/\n{3,}/g, "\n\n").trim().slice(0, max);

async function sha(s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const HEADLINES = "https://squelch.guide/data/headlines.json";
const HANDS_DAY = 60;       // hands one sender may raise in a day
const HANDS_ALL = 5000;     // hands accepted from everyone in a day
const SPANS = { day: 1, week: 7, month: 30 };
let listed = { at: 0, map: new Map() };

async function headlines() {            // today's headlines as the site published them, re-read every two minutes
  if (Date.now() - listed.at < 120000 && listed.map.size) return listed.map;
  try {
    const r = await fetch(HEADLINES, { cf: { cacheTtl: 120 } });
    const a = await r.json(), map = new Map();
    for (const x of Array.isArray(a) ? a : []) if (x && /^[a-z0-9]{3,16}$/.test(x.id || "") && x.t && /^https?:\/\//.test(x.u || "")) map.set(x.id, x);
    if (map.size) listed = { at: Date.now(), map };
  } catch (e) {}
  return listed.map;
}

async function requestLine(request, env, url, c) {
  if (url.pathname === "/requests" && request.method === "GET") {
    const days = SPANS[url.searchParams.get("span")] || 7, since = new Date(Date.now() - days * 864e5).toISOString();
    const ids = [...(await headlines()).keys()].slice(0, 40), counts = {};
    if (ids.length) {
      const rows = await env.DB.prepare("SELECT id, COUNT(*) AS n FROM requests WHERE id IN (" + ids.map((_, i) => "?" + (i + 1)).join(",") + ") GROUP BY id").bind(...ids).all();
      for (const r of rows.results || []) counts[r.id] = r.n;
    }
    const top = await env.DB.prepare("SELECT r.id AS id, s.title AS t, s.url AS u, s.source AS s, COUNT(*) AS n FROM requests r JOIN stories s ON s.id = r.id WHERE r.at >= ?1 GROUP BY r.id ORDER BY n DESC, MAX(r.at) DESC LIMIT 10").bind(since).all();
    return json({ counts, top: top.results || [] }, 200, { ...c, "cache-control": "public, max-age=15" });
  }
  if (url.pathname === "/request" && request.method === "POST") {
    if (!c["access-control-allow-origin"]) return json({ error: "forbidden" }, 403);
    let b;
    try { b = await request.json(); } catch (e) { return json({ error: "bad request" }, 400, c); }
    const id = String((b && b.id) || ""), device = String((b && b.device) || "");
    if (!/^[a-z0-9]{3,16}$/.test(id) || !/^[a-z0-9]{16,40}$/.test(device)) return json({ error: "bad request" }, 400, c);
    const count = async () => ((await env.DB.prepare("SELECT COUNT(*) AS n FROM requests WHERE id = ?1").bind(id).first()) || { n: 0 }).n;
    if (b.off) {
      await env.DB.prepare("DELETE FROM requests WHERE id = ?1 AND device = ?2").bind(id, device).run();
      return json({ ok: true, n: await count() }, 200, c);
    }
    // Only a headline the site is showing can be requested, or one already requested in the last week: a story that has
    // hands stays open for a week after it leaves the list, so interest has time to build.
    let story = (await headlines()).get(id);
    if (!story) {
      const kept = await env.DB.prepare("SELECT id FROM stories WHERE id = ?1 AND first >= ?2").bind(id, new Date(Date.now() - 7 * 864e5).toISOString()).first();
      if (!kept) return json({ error: "not listed" }, 404, c);
    }
    const now = new Date().toISOString(), day = now.slice(0, 10);
    const who = (await sha(day + ":squelch:" + (request.headers.get("cf-connecting-ip") || ""))).slice(0, 24);
    const mine = await env.DB.prepare("SELECT COUNT(*) AS n FROM requests WHERE who = ?1 AND at >= ?2").bind(who, day).first();
    if (mine && mine.n >= HANDS_DAY) return json({ error: "limit" }, 429, c);
    const all = await env.DB.prepare("SELECT COUNT(*) AS n FROM requests WHERE at >= ?1").bind(day).first();
    if (all && all.n >= HANDS_ALL) return json({ error: "busy" }, 429, c);
    if (story) await env.DB.prepare("INSERT OR IGNORE INTO stories (id, title, url, source, first) VALUES (?1, ?2, ?3, ?4, ?5)").bind(id, line(story.t, 200), line(story.u, 500), line(story.s, 40), now).run();
    await env.DB.prepare("INSERT OR IGNORE INTO requests (id, device, who, at) VALUES (?1, ?2, ?3, ?4)").bind(id, device, who, now).run();
    return json({ ok: true, n: await count() }, 200, c);
  }
  return null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url), c = cors(request);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: c });
    if (url.pathname === "/health") return json({ ok: true }, 200, c);
    if (url.pathname === "/requests" || url.pathname === "/request") {
      try { const r = await requestLine(request, env, url, c); if (r) return r; } catch (e) { return json({ error: "unavailable" }, 503, c); }
    }
    if (url.pathname !== "/feedback" || request.method !== "POST") return json({ error: "not found" }, 404, c);
    if (!c["access-control-allow-origin"]) return json({ error: "forbidden" }, 403);

    let b;
    try { b = await request.json(); } catch (e) { return json({ error: "bad request" }, 400, c); }
    if (!b || typeof b !== "object") return json({ error: "bad request" }, 400, c);
    if (line(b.website, 200)) return json({ ok: true }, 200, c);          // a field people never see: only a robot fills it in

    const message = text(b.message, 2000);
    if (message.length < 5) return json({ error: "short" }, 400, c);
    const kind = KINDS.includes(b.kind) ? b.kind : "other";
    const now = new Date().toISOString(), day = now.slice(0, 10);
    // Who sent it, as a scrambled code that changes every day: enough to stop one sender flooding, no use for anything else.
    const who = (await sha(day + ":squelch:" + (request.headers.get("cf-connecting-ip") || ""))).slice(0, 24);

    const mine = await env.DB.prepare("SELECT COUNT(*) AS n FROM feedback WHERE who = ?1 AND at >= ?2").bind(who, day).first();
    if (mine && mine.n >= PER_DAY) return json({ error: "limit" }, 429, c);
    const all = await env.DB.prepare("SELECT COUNT(*) AS n FROM feedback WHERE at >= ?1").bind(day).first();
    if (all && all.n >= ALL_DAY) return json({ error: "busy" }, 429, c);

    await env.DB.prepare("INSERT INTO feedback (at, kind, message, contact, page, who) VALUES (?1, ?2, ?3, ?4, ?5, ?6)")
      .bind(now, kind, message, line(b.contact, 120), line(b.page, 120), who).run();
    return json({ ok: true }, 200, c);
  },
};
