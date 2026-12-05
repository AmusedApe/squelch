// Squelch voice notes.
//
//   POST /note            anyone: send a recording (form fields: audio, name, handle, about, seconds, consent)
//   GET  /review          the review page (asks for the password)
//   GET  /api/notes       reviewer: list every note
//   GET  /api/audio/<id>  reviewer: the recording itself
//   POST /api/notes/<id>  reviewer: set status ("new" | "approved" | "rejected") and running order
//   DELETE /api/notes/<id> reviewer: delete a note for good
//
// Nothing here is public: recordings are only ever sent back to someone holding the review password.

import REVIEW_PAGE from "./review.html";

const SITES = ["https://squelch.guide", "https://www.squelch.guide", "https://amusedape.github.io"];
const MAX_BYTES = 4 * 1024 * 1024;       // a 90-second note is well under 2 MB
const MAX_SECONDS = 95;
const PER_DAY = 6;                       // notes one sender may leave in a day

const json = (body, status = 200, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra } });

function cors(request) {
  const origin = request.headers.get("origin") || "";
  const ok = SITES.includes(origin) || /^http:\/\/localhost(:\d+)?$/.test(origin);
  return ok ? { "access-control-allow-origin": origin, "vary": "origin", "access-control-allow-methods": "POST, OPTIONS", "access-control-max-age": "86400" } : {};
}

const clean = (v, max) => String(v || "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);

async function sha(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function allowed(request, env) {
  if (!env.REVIEW_PASSWORD) return false;
  const given = (request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  const [a, b] = await Promise.all([sha("squelch:" + given), sha("squelch:" + env.REVIEW_PASSWORD)]);   // same length, no early exit
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function transcribe(env, id, bytes) {
  // A rough transcript so notes can be skimmed before listening. Best effort: a note is kept even if this fails.
  try {
    if (!env.AI) return;
    const out = await env.AI.run("@cf/openai/whisper", { audio: [...new Uint8Array(bytes)] });
    const meta = await env.NOTES.get("m:" + id, "json");
    if (meta && out && out.text) {
      meta.text = clean(out.text, 4000);
      await env.NOTES.put("m:" + id, JSON.stringify(meta));
    }
  } catch (e) { /* no transcript this time */ }
}

async function receive(request, env, ctx) {
  const headers = cors(request);
  let form;
  try { form = await request.formData(); } catch (e) { return json({ ok: false, error: "That didn't arrive as a recording." }, 400, headers); }
  const audio = form.get("audio");
  if (!audio || typeof audio === "string") return json({ ok: false, error: "No recording was attached." }, 400, headers);
  if (form.get("consent") !== "yes") return json({ ok: false, error: "Please tick the box to agree before sending." }, 400, headers);
  const type = (audio.type || "").split(";")[0].toLowerCase();
  if (!/^audio\/(webm|mp4|ogg|mpeg|wav|x-m4a|aac)$/.test(type)) return json({ ok: false, error: "That file isn't a sound recording." }, 400, headers);
  if (audio.size < 2000) return json({ ok: false, error: "That recording is empty." }, 400, headers);
  if (audio.size > MAX_BYTES) return json({ ok: false, error: "That recording is too long." }, 413, headers);
  const name = clean(form.get("name"), 40);
  if (!name) return json({ ok: false, error: "Please add a name or call sign." }, 400, headers);

  const day = new Date().toISOString().slice(0, 10);
  const who = (await sha(day + ":" + (request.headers.get("cf-connecting-ip") || "unknown"))).slice(0, 24);   // not the address itself
  const count = parseInt((await env.NOTES.get("r:" + day + ":" + who)) || "0", 10);
  if (count >= PER_DAY) return json({ ok: false, error: "That's the limit for today. Try again tomorrow." }, 429, headers);
  await env.NOTES.put("r:" + day + ":" + who, String(count + 1), { expirationTtl: 2 * 86400 });

  const id = Date.now().toString(36) + "-" + crypto.randomUUID().slice(0, 8);
  const bytes = await audio.arrayBuffer();
  const meta = {
    id, name, handle: clean(form.get("handle"), 40).replace(/^@+/, ""), about: clean(form.get("about"), 120),
    seconds: Math.max(0, Math.min(MAX_SECONDS, Math.round(Number(form.get("seconds")) || 0))),
    type, size: bytes.byteLength, at: new Date().toISOString(), status: "new", order: 0, text: "",
  };
  await env.NOTES.put("a:" + id, bytes);
  await env.NOTES.put("m:" + id, JSON.stringify(meta));
  ctx.waitUntil(transcribe(env, id, bytes));
  return json({ ok: true }, 200, headers);
}

async function listNotes(env) {
  const notes = [];
  let cursor;
  do {
    const page = await env.NOTES.list({ prefix: "m:", cursor });
    const got = await Promise.all(page.keys.map((k) => env.NOTES.get(k.name, "json")));
    notes.push(...got.filter(Boolean));
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor);
  notes.sort((a, b) => (a.at < b.at ? 1 : -1));
  return notes;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(request) });
    if (path === "/note" && request.method === "POST") return receive(request, env, ctx);
    if (path === "/" ) return json({ ok: true, what: "Squelch voice notes" });
    if (path === "/review" && request.method === "GET") {
      return new Response(REVIEW_PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex", "referrer-policy": "no-referrer" } });
    }

    if (path.startsWith("/api/")) {
      if (!(await allowed(request, env))) return json({ ok: false, error: "Wrong password." }, 401);
      if (path === "/api/notes" && request.method === "GET") return json({ ok: true, notes: await listNotes(env) });
      const m = path.match(/^\/api\/(notes|audio)\/([a-z0-9-]{6,40})$/);
      if (m && m[1] === "audio" && request.method === "GET") {
        const [meta, bytes] = await Promise.all([env.NOTES.get("m:" + m[2], "json"), env.NOTES.get("a:" + m[2], "arrayBuffer")]);
        if (!meta || !bytes) return json({ ok: false, error: "Not found." }, 404);
        return new Response(bytes, { headers: { "content-type": meta.type || "application/octet-stream", "cache-control": "no-store" } });
      }
      if (m && m[1] === "notes" && request.method === "POST") {
        const meta = await env.NOTES.get("m:" + m[2], "json");
        if (!meta) return json({ ok: false, error: "Not found." }, 404);
        let body = {};
        try { body = await request.json(); } catch (e) {}
        if (["new", "approved", "rejected"].includes(body.status)) meta.status = body.status;
        if (Number.isFinite(body.order)) meta.order = Math.round(body.order);
        await env.NOTES.put("m:" + m[2], JSON.stringify(meta));
        return json({ ok: true, note: meta });
      }
      if (m && m[1] === "notes" && request.method === "DELETE") {
        await Promise.all([env.NOTES.delete("m:" + m[2]), env.NOTES.delete("a:" + m[2])]);
        return json({ ok: true });
      }
    }
    return json({ ok: false, error: "Not found." }, 404);
  },
};
