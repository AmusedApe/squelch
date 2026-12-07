// Squelch feedback box.
//
//   POST /feedback   anyone on squelch.guide: leave a note (JSON: kind, message, contact, page)
//   GET  /health     says the program is up
//
// Notes are written to a private database and can't be read back through this program at all.

const SITES = ["https://squelch.guide", "https://www.squelch.guide", "https://amusedape.github.io"];
const KINDS = ["add-show", "listed-show", "broken", "idea", "other"];
const PER_DAY = 5;          // notes one sender may leave in a day
const ALL_DAY = 400;        // notes accepted from everyone in a day, so a flood can't fill the database

const json = (body, status = 200, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra } });

function cors(request) {
  const origin = request.headers.get("origin") || "";
  const ok = SITES.includes(origin) || /^http:\/\/localhost(:\d+)?$/.test(origin);
  return ok ? { "access-control-allow-origin": origin, "vary": "origin", "access-control-allow-methods": "POST, OPTIONS", "access-control-allow-headers": "content-type", "access-control-max-age": "86400" } : {};
}

const line = (v, max) => String(v || "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);
const text = (v, max) => String(v || "").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0009\u000b-\u001f\u007f]/g, " ").replace(/\n{3,}/g, "\n\n").trim().slice(0, max);

async function sha(s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url), c = cors(request);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: c });
    if (url.pathname === "/health") return json({ ok: true }, 200, c);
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
