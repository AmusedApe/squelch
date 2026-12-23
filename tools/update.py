#!/usr/bin/env python3
"""Squelch updater.

Reads site/data/shows.json, fetches every show's podcast feed and writes:
  site/data/feed-data.js    the data the page reads
  site/data/feed-data.json  the same data as plain JSON
  site/data/report.json     what worked and what needs checking
  site/squelch.ics          a calendar of the weekly live slots

Uses only Python's standard library. Run:  python3 tools/update.py
"""
import time
import posixpath
import argparse, collections, concurrent.futures as cf, datetime as dt, email.utils, html, json, os, re, sys
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import topics as crosstalk
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NS = {
    "itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
    "podcast": "https://podcastindex.org/namespace/1.0",
    "content": "http://purl.org/rss/1.0/modules/content/",
}
UA = "SquelchGuide/1.0 (+https://squelch.guide)"
EPISODES_PER_SHOW = 5
BACK_EPISODES = 40            # older episodes that get a page but are not shown on the home page
BACK = {}                     # show id -> those older episodes, filled as feeds are read
CHAPTER_EPISODES = 4          # fetch chapter files for this many recent episodes
TOPIC_WINDOW_DAYS = 14
TRANSCRIPT_EPISODES = 2       # fetch transcripts for this many recent episodes
WINDOW = 45                   # seconds of transcript grouped into one searchable block
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
NOW = dt.datetime.now(dt.timezone.utc)


def fetch(url, timeout=25):
    if os.path.exists(url):                      # local file (used by the tests)
        with open(url, "rb") as f:
            return f.read()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    for attempt in (1, 2):                       # one retry, so a brief hiccup doesn't drop a show
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)


def fetch_json(url):
    return json.loads(fetch(url).decode("utf-8", "replace"))


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def text(el, path):
    f = el.find(path, NS) if el is not None else None
    return (f.text or "").strip() if f is not None and f.text else ""


def strip_html(s):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_date(s):
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        return None


def parse_iso(s):
    try:
        d = dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        return None


def seconds(v):
    """'1:02:03', '62:03' or '3723' -> seconds."""
    try:
        parts = [float(p) for p in str(v).strip().split(":")]
    except ValueError:
        return None
    total = 0
    for p in parts:
        total = total * 60 + p
    return int(total)


# ---------- finding a feed ----------
def resolve_feed(show, use_itunes=True):
    """Returns (feed_url, how, extra) where how is given/apple_id/name_search/none."""
    if show.get("feed"):
        return show["feed"], "given", {}
    if not use_itunes:
        return None, "none", {}
    try:
        if show.get("apple_id"):
            r = fetch_json("https://itunes.apple.com/lookup?entity=podcast&id=" + str(show["apple_id"]))
            for res in r.get("results", []):
                if res.get("feedUrl"):
                    return res["feedUrl"], "apple_id", res
        q = urllib.parse.quote(show["name"])
        r = fetch_json("https://itunes.apple.com/search?media=podcast&limit=8&term=" + q)
        want = norm(show["name"])
        results = [x for x in r.get("results", []) if x.get("feedUrl")]
        exact = [x for x in results if norm(x.get("collectionName")) == want]
        close = [x for x in results if want in norm(x.get("collectionName")) or norm(x.get("collectionName")) in want]
        pick = (exact or close or [None])[0]
        if pick:
            return pick["feedUrl"], "name_search", pick
    except Exception as e:
        return None, "lookup_failed: %s" % e, {}
    return None, "none", {}


# ---------- transcripts Squelch made itself (see transcribe.py) ----------
MADE_DIR = os.path.join(ROOT, "transcripts")
try:
    MADE = json.load(open(os.path.join(MADE_DIR, "index.json"), encoding="utf-8"))
except Exception:
    MADE = {}


def made_transcript(audio_url):
    import hashlib
    key = hashlib.sha1(audio_url.split("?")[0].encode("utf-8")).hexdigest()[:16]
    entry = MADE.get(key)
    if not entry:
        return []
    try:
        data = json.load(open(os.path.join(MADE_DIR, entry["file"]), encoding="utf-8"))
        return [(float(t), txt) for t, txt in data.get("segments", [])]
    except Exception:
        return []


def newest_first(items):
    """A feed's episodes by release date, newest first. Some feeds list them in another order."""
    floor = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    return sorted(items, key=lambda it: parse_date(text(it, "pubDate")) or floor, reverse=True)


# ---------- reading a feed ----------
def parse_chapters(url):
    try:
        data = fetch_json(url)
        out = []
        for c in data.get("chapters", []):
            if c.get("toc") is False:
                continue
            t = (c.get("title") or "").strip()
            st = c.get("startTime")
            if t and st is not None:
                out.append({"t": int(float(st)), "title": t[:140]})
        out.sort(key=lambda c: c["t"])
        return out
    except Exception:
        return []


TIME_RE = re.compile(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")


def parse_transcript(url, mime=""):
    """Returns [(seconds, text)] from a JSON, VTT or SRT transcript; [] if unreadable."""
    try:
        raw = fetch(url, timeout=40)[:6_000_000].decode("utf-8", "replace")
    except Exception:
        return []
    cues = []
    if "json" in mime or raw.lstrip().startswith("{"):
        try:
            for seg in json.loads(raw).get("segments", []):
                body = (seg.get("body") or "").strip()
                if body:
                    cues.append((float(seg.get("startTime", 0)), body))
            return cues
        except Exception:
            return []
    t, buf = None, []
    for line in raw.replace("\r", "").split("\n") + [""]:
        if "-->" in line:
            m = TIME_RE.search(line)
            if m:
                if t is not None and buf:
                    cues.append((t, " ".join(buf)))
                t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                buf = []
        elif not line.strip():
            if t is not None and buf:
                cues.append((t, " ".join(buf)))
                t, buf = None, []
        elif t is not None:
            txt = re.sub(r"<[^>]+>", "", line).strip()
            if txt and not txt.isdigit():
                buf.append(txt)
    return cues


def windows(cues):
    """Group transcript cues into blocks of about WINDOW seconds: [{"t", "text"}]."""
    out, start, buf = [], None, []
    for t, txt in cues:
        if start is None:
            start = t
        if t - start >= WINDOW and buf:
            out.append({"t": int(start), "text": " ".join(buf)})
            start, buf = t, []
        buf.append(txt)
    if buf:
        out.append({"t": int(start or 0), "text": " ".join(buf)})
    return out


def sentence_stops(cues, every=300):
    """A sentence start roughly every five minutes, for the dial to land on."""
    stops, mark, prev = [], every, ""
    for t, txt in cues:
        if t >= mark and (not prev or prev.rstrip()[-1:] in ".?!"):
            stops.append(int(t))
            mark = t + every
        prev = txt
    return stops[:60]


def notes_timestamps(desc_html):
    """Lines like '00:05:06 - Two racehorses...' in the show notes -> chapters."""
    txt = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", desc_html or "", flags=re.I)
    txt = html.unescape(re.sub(r"<[^>]+>", " ", txt))
    parts = re.split(r"(?<!\d)((?:\d{1,2}:)?\d{1,2}:\d{2})(?!\d)\s*[–—\-:|]?\s*", txt)
    out = []
    for i in range(1, len(parts) - 1, 2):
        m = TIME_RE.fullmatch(parts[i])
        title = re.split(r"\n", parts[i + 1].strip())[0].strip(" -\u2013\u2014|()[]:")
        if m and 3 <= len(title) <= 200:
            out.append({"t": int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)), "title": title[:140]})
    ok = len(out) >= 3 and all(out[i]["t"] <= out[i + 1]["t"] for i in range(len(out) - 1))
    return out if ok else []


def parse_live(channel):
    items = []
    for li in channel.findall("podcast:liveItem", NS):
        url = ""
        enc = li.find("enclosure")
        if enc is not None:
            url = enc.get("url", "")
        if not url:
            src = li.find("podcast:alternateEnclosure/podcast:source", NS)
            if src is not None:
                url = src.get("uri", "")
        link = text(li, "link")
        cl = li.find("podcast:contentLink", NS)
        if not link and cl is not None:
            link = cl.get("href", "")
        start, end = parse_iso(li.get("start")), parse_iso(li.get("end"))
        items.append({
            "status": (li.get("status") or "").lower(),
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
            "title": text(li, "title")[:160],
            "stream": url, "link": link,
        })
    return items


def parse_feed(xml_bytes, deep=True):
    root = ET.fromstring(xml_bytes)
    ch = root.find("channel")
    if ch is None:
        raise ValueError("not a podcast feed")
    img = ch.find("itunes:image", NS)
    image = img.get("href", "") if img is not None else text(ch, "image/url")
    funding = [{"url": f.get("url", ""), "text": (f.text or "").strip()}
               for f in ch.findall("podcast:funding", NS) if f.get("url")]
    about = " ".join(strip_html(text(ch, "description") or text(ch, "itunes:summary")).split())
    info = {"title": text(ch, "title"), "link": text(ch, "link"), "image": image, "about": about[:600],
            "funding": funding, "live": parse_live(ch), "episodes": [], "dates": [], "back": []}
    for n, it in enumerate(newest_first(ch.findall("item"))):
        d = parse_date(text(it, "pubDate"))
        if d:
            info["dates"].append(d)
        if n >= EPISODES_PER_SHOW:
            if n < BACK_EPISODES:                        # older episodes still get a page of their own; nothing extra is fetched
                enc = it.find("enclosure")
                dh = text(it, "content:encoded") or text(it, "description")
                if enc is not None and enc.get("url") and text(it, "title"):
                    info["back"].append({"title": text(it, "title")[:200], "date": d.isoformat() if d else "", "audio": enc.get("url", ""),
                                         "duration": seconds(text(it, "itunes:duration")) if text(it, "itunes:duration") else None,
                                         "link": text(it, "link"), "summary": strip_html(dh)[:600], "chapters": notes_timestamps(dh)})
            continue
        enc = it.find("enclosure")
        eimg = it.find("itunes:image", NS)
        desc_html = text(it, "content:encoded") or text(it, "description")
        links = []
        for href in re.findall(r'href=["\'](https?://[^"\']+)["\']', desc_html):
            if href not in links:
                links.append(href)
        ep = {
            "title": text(it, "title")[:200],
            "date": d.isoformat() if d else None,
            "audio": enc.get("url", "") if enc is not None else "",
            "type": enc.get("type", "") if enc is not None else "",
            "duration": seconds(text(it, "itunes:duration")) if text(it, "itunes:duration") else None,
            "image": eimg.get("href", "") if eimg is not None else "",
            "link": text(it, "link"),
            "summary": strip_html(desc_html)[:280],
            "_notes": strip_html(desc_html)[:20000],
            "_windows": [],
            "stops": [],
            "chapter_source": "",
            "links": links[:40],
            "chapters": [],
            "soundbites": [],
        }
        for sb in it.findall("podcast:soundbite", NS):
            try:
                ep["soundbites"].append({"t": int(float(sb.get("startTime"))),
                                         "len": int(float(sb.get("duration"))),
                                         "title": (sb.text or "").strip()[:140]})
            except (TypeError, ValueError):
                pass
        chap = it.find("podcast:chapters", NS)
        if deep and chap is not None and chap.get("url") and n < CHAPTER_EPISODES:
            ep["chapters"] = parse_chapters(chap.get("url"))
            ep["chapter_source"] = "chapters" if ep["chapters"] else ""
        if not ep["chapters"]:
            ep["chapters"] = notes_timestamps(desc_html)
            ep["chapter_source"] = "notes" if ep["chapters"] else ""
        if deep and n < TRANSCRIPT_EPISODES:
            # A transcript Squelch made from the audio itself wins: its timings match what plays.
            # (Some shows' published transcripts run on a different clock from their audio.)
            cues = made_transcript(ep["audio"]) if ep["audio"] else []
            if len(cues) > 20:
                ep["_windows"] = windows(cues)
                ep["stops"] = sentence_stops(cues)
                ep["_cues"] = cues
                ep["made_transcript"] = True
            trs = [] if ep["_windows"] else [(t.get("type", ""), t.get("url", "")) for t in it.findall("podcast:transcript", NS) if t.get("url")]
            order = lambda x: 0 if "json" in x[0] else 1 if "vtt" in x[0] else 2 if ("srt" in x[0] or "subrip" in x[0]) else 9
            for mime, turl in sorted(trs, key=order):
                if order((mime, turl)) == 9:
                    continue
                cues = parse_transcript(turl, mime)
                if len(cues) > 20:
                    ep["_windows"] = windows(cues)
                    ep["stops"] = sentence_stops(cues)
                    ep["_cues"] = cues
                    break
            if not ep["_windows"] and ep["audio"]:
                cues = made_transcript(ep["audio"])
                if len(cues) > 20:
                    ep["_windows"] = windows(cues)
                    ep["stops"] = sentence_stops(cues)
                    ep["_cues"] = cues
                    ep["made_transcript"] = True
        info["episodes"].append(ep)
    return info


def cadence(dates):
    """Usual release day and days since the last episode, from recent publish dates."""
    if not dates:
        return None
    dates = sorted(dates, reverse=True)[:10]
    et = ZoneInfo("America/New_York")
    counts = collections.Counter(DAYS[d.astimezone(et).weekday()] for d in dates)
    day, hits = counts.most_common(1)[0]
    gaps = [(dates[i] - dates[i + 1]).total_seconds() / 86400 for i in range(len(dates) - 1)]
    gaps.sort()
    median = gaps[len(gaps) // 2] if gaps else None
    return {"usual_day": day if hits >= max(2, len(dates) // 2) else None,
            "every_days": round(median, 1) if median else None,
            "last": dates[0].isoformat(),
            "days_since": round((NOW - dates[0]).total_seconds() / 86400, 1)}


# ---------- the text Crosstalk searches ----------
def build_corpus(shows):
    out = {"generated": NOW.isoformat(), "shows": []}
    for s in shows:
        eps = s.get("episodes", [])
        out["shows"].append({
            "id": s["id"], "name": s["name"],
            "older_notes": [e.get("_notes", "") for e in eps[TRANSCRIPT_EPISODES:]],
            "episodes": [{"title": e["title"], "date": e["date"], "audio": e["audio"], "duration": e["duration"],
                          "notes": e.get("_notes", ""), "chapters": e["chapters"],
                          "chapter_source": e.get("chapter_source", ""), "windows": e.get("_windows", [])}
                         for e in eps[:TRANSCRIPT_EPISODES]],
        })
    return out


# ---------- search, share pages, history ----------
def build_search(corpus, shows):
    """Everything said or titled, with its time, for the page's search box."""
    ids = [s["id"] for s in shows]
    rows = []
    for cs in corpus["shows"]:
        if cs["id"] not in ids:
            continue
        si = ids.index(cs["id"])
        for ei, ep in enumerate(cs["episodes"]):
            if not ep.get("audio"):
                continue
            notes = (ep.get("title", "") + ". " + ep.get("notes", "")).strip()[:3000]
            if len(notes) > 3:
                rows.append([si, ei, 0, notes, 2])            # every show is searchable by its title and notes
            for c in ep.get("chapters", []):
                rows.append([si, ei, c["t"], c["title"], 1])
            for w in ep.get("windows", []):
                rows.append([si, ei, w["t"], w["text"], 0])
    return {"generated": NOW.isoformat(), "rows": rows}


SHARE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{title} | Squelch</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{title} | Squelch">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{base}/assets/hero.jpg">
<meta property="og:url" content="{base}/t/{slug}/">
<meta name="twitter:card" content="summary_large_image">
<meta name="robots" content="noindex,follow">
<link rel="canonical" href="{base}/topic/{slug}/">
<meta http-equiv="refresh" content="0; url=../../#topic-{slug}">
</head><body><p><a href="../../#topic-{slug}">{title} on Squelch</a></p></body></html>
"""


def write_share_pages(out, site, topics, shows):
    """One tiny page per topic so a shared link shows a proper preview card, then forwards to the topic."""
    names = {s["id"]: s["name"] for s in shows}
    base = (site.get("url") or "").rstrip("/")
    for t in topics:
        who = [names.get(x["show"], x["show"]) for x in t["segments"]]
        desc = "Hear how %s each took it on." % (", ".join(who[:-1]) + " and " + who[-1] if len(who) > 1 else who[0])
        d = os.path.join(out, "t", t["slug"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(SHARE_PAGE.format(title=html.escape(t["label"] + ": same story, different shows"),
                                      desc=html.escape(desc), base=base, slug=t["slug"]))


# ---------- clip pages: a shared clip gets a card with the show's artwork ----------
CLIP_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Squelch</title>
<meta name="robots" content="noindex,follow">
<meta name="description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Squelch">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{alt}">
<meta property="og:url" content="{base}/c/{show}/{key}/">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{image}">
<style>body{{background:#0A0A0A;color:#F5F5F0;font:18px system-ui,sans-serif;padding:40px 20px}}a{{color:#DFEF17}}</style>
<script>
(function () {{
  var q = new URLSearchParams(location.search), a = parseInt(q.get("a"), 10), b = parseInt(q.get("b"), 10);
  var show = {show_js}, key = {key_js}, audio = {audio_js}, home = "../../../";
  var code = "";
  try {{ code = btoa(encodeURI(audio)).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, ""); }} catch (e) {{}}
  location.replace(a >= 0 && b > a ? home + "#clip=" + [show, a, b, key, code].join("~") : home + "#show-" + show);
}})();
</script>
</head><body><p>Opening the clip. <a href="../../../#show-{show}">{name} on Squelch</a></p></body></html>
"""


def write_words(out, ep):
    """The words of an episode with their times, as a small file the clip tool reads to show what a clip says."""
    cues = ep.pop("_cues", None)
    if not cues or not ep.get("audio"):
        return
    rows = [[round(float(c[0]), 1), " ".join(str(c[1]).split())] for c in cues if str(c[1]).strip()]
    d = os.path.join(out, "data", "words")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, clip_key(ep["audio"]) + ".json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))
    ep["words"] = True


def clip_key(url):
    """The short code the page's script makes for an episode from its audio address. Must match hashOf() in app.js."""
    h = 5381
    for ch in (url or "").split("?")[0]:
        h = ((h << 5) + h + ord(ch)) & 0xFFFFFFFF
    digits, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        h, r = divmod(h, 36)
        out = digits[r] + out
        if not h:
            return out


PAGE_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">{robots}
<meta property="og:type" content="website">
<meta property="og:site_name" content="Squelch">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{card}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{card}">
<link rel="icon" type="image/svg+xml" href="{up}assets/eye.svg">
<link rel="manifest" href="{up}manifest.webmanifest">
<meta name="theme-color" content="#0A0A0A">
<link rel="apple-touch-icon" href="{up}assets/apple-touch-icon.png">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Squelch">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<link rel="alternate" type="application/rss+xml" title="{feedtitle}" href="{feed}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700&family=Space+Grotesk:wght@500;700&display=swap">
<link rel="stylesheet" href="{up}assets/style.css">
<script type="application/ld+json">{ld}</script>
{counter}
</head><body class="showpage">
<header class="sp-top"><div class="wrap"><a class="sp-logo" href="{up}"><img src="{up}assets/eye.svg" alt="" width="28" height="28">squelch</a><a class="lab" href="{up}#shows">all shows ›</a></div></header>
"""

SHOW_PAGE = PAGE_HEAD + """<main class="wrap" data-show="{sid}">
  <section class="sp-head">
    {art}
    <div>
      <span class="num">show</span>
      <h1>{name}</h1>
      {about}
      <p class="sp-answer">{answer}</p>
      <div class="acts">{buttons}</div>
    </div>
  </section>
  {live}
  {covered}
  <section class="sp-eps">
    <h2>Latest episodes.</h2>
    {episodes}
  </section>
  {related}
  <p class="sp-more"><a class="btn" href="../../">Explore every show on Squelch ›</a></p>
  <details class="sp-badge"><summary>Make this show? Add a “listed on Squelch” badge to your site</summary>
    <p><img src="../../assets/listed-on-squelch.svg" alt="Listed on Squelch" width="180" height="44"></p>
    <p class="lab">copy this into your site:</p>
    <pre>{badge}</pre>
  </details>
</main>
<footer class="sp-foot"><div class="wrap"><p class="fine">Squelch is an independent guide and is not affiliated with {name}. The show's name, artwork and audio belong to the people who make it, and audio plays from the show's own feed. <a href="../../#feedback">Something wrong on this page?</a></p></div></footer>
</body></html>
"""

EP_PAGE = PAGE_HEAD + """<main class="wrap" data-show="{sid}" data-ep="{eptitle}" data-audio="{audio}">
  <p class="sp-crumb lab"><a href="../../../#shows">shows</a> › <a href="../">{name}</a></p>
  <section class="sp-head sp-ephead">
    {art}
    <div>
      <span class="num">episode · {when}{length}</span>
      <h1>{eptitle}</h1>
      <p class="sp-answer">{answer}</p>
      <p class="sp-playrow"><button class="btn y" type="button" data-t="0">► play episode</button></p>
      <noscript><audio id="a" controls preload="none" src="{audio}"></audio></noscript>
      <div class="acts">{buttons}</div>
    </div>
  </section>
  {chapters}
  {said}
  {summary}
  <p class="sp-more"><a class="btn" href="../">More from {name} ›</a></p>
</main>
<footer class="sp-foot"><div class="wrap"><p class="fine">Squelch is an independent guide and is not affiliated with {name}. The episode's title, notes and audio belong to the people who make the show, and audio plays from the show's own host. <a href="../../../#feedback">Something wrong on this page?</a></p></div></footer>
</body></html>
"""

TOPIC_PAGE = PAGE_HEAD + """<main class="wrap">
  <p class="sp-crumb lab"><a href="../../">squelch</a> › <a href="../">topics</a></p>
  <section class="sp-topic">
    <span class="num">topic · {span}</span>
    <h1>{label}</h1>
    <p class="sp-answer">{answer}</p>
    <div class="acts">{buttons}</div>
  </section>
  <section class="sp-live"><h2>What each show said.</h2><ul class="sp-said sp-takes">{takes}</ul></section>
  {more}
  <p class="sp-more"><a class="btn" href="../../">Explore every show on Squelch ›</a></p>
</main>
<footer class="sp-foot"><div class="wrap"><p class="fine">Squelch is an independent guide and is not affiliated with the shows listed. Titles, words and audio belong to the people who make each show, and audio plays from the show's own host. <a href="../../#feedback">Something wrong on this page?</a></p></div></footer>
</body></html>
"""

TOPICS_KEPT, TAKES_KEPT = 400, 40


def topic_index(out, site, topics, ep_path, names, offline=False, ignore=()):
    """Every story that gets a page of its own. A topic keeps its page, and the takes it gathered, after it stops
    trending, by reading the list this site published last time."""
    base = (site.get("url") or "").rstrip("/")
    known = {}
    if base and not offline:
        try:
            for t in json.loads(fetch(base + "/data/topic-pages.json")):
                if isinstance(t, dict) and t.get("slug") and t.get("label"):
                    known[t["slug"]] = t
        except Exception as e:
            print("  (no earlier list of topic pages: %s)" % e)
    struck = {str(x).strip().lower() for x in ignore}
    known = {k: v for k, v in known.items() if v["label"].strip().lower() not in struck}
    had = set(known)
    for t in topics or []:
        if not t.get("slug"):
            continue
        rec = known.setdefault(t["slug"], {"slug": t["slug"], "label": t["label"], "takes": []})
        rec["label"] = t["label"]
        seen = {(x["s"], x["k"]) for x in rec["takes"]}
        for g in t.get("segments", []):
            k = clip_key(g.get("audio", ""))
            if g.get("show") not in names or (g["show"], k) in seen:
                continue
            seen.add((g["show"], k))
            rec["takes"].append({"s": g["show"], "k": k, "e": g.get("episode", ""), "d": g.get("date", ""), "t": int(g.get("t") or 0),
                                 "q": " ".join((g.get("quote") or "").split())[:240], "src": g.get("src") or ""})
    out_list = []
    for rec in known.values():
        rec["takes"] = sorted((x for x in rec["takes"] if x["s"] in names), key=lambda x: x.get("d", ""), reverse=True)[:TAKES_KEPT]
        if rec["takes"]:
            out_list.append(rec)
    out_list.sort(key=lambda r: r["takes"][0].get("d", ""), reverse=True)
    out_list = out_list[:TOPICS_KEPT]
    return out_list, [r["slug"] for r in out_list if r["slug"] not in had]


DAYNAMES = {"mon": "Mondays", "tue": "Tuesdays", "wed": "Wednesdays", "thu": "Thursdays", "fri": "Fridays", "sat": "Saturdays", "sun": "Sundays"}
TZNAMES = {"America/New_York": "US Eastern", "America/Chicago": "US Central", "America/Denver": "US Mountain", "America/Los_Angeles": "US Pacific"}
EPS_KEPT = 40                 # episode pages kept per show after the episode leaves the feed


def safe_link(u):
    u = (u or "").strip()
    return u if re.match(r"https?://", u, re.I) else ""


def nice_date(iso):
    try:
        return dt.datetime.fromisoformat(iso).strftime("%-d %B %Y")
    except Exception:
        return ""


def nice_len(sec):
    try:
        m = int(float(sec)) // 60
    except Exception:
        return ""
    return ("%d hr %d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m) if m else ""


def stamp(t):
    t = int(t or 0)
    return "%d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60) if t >= 3600 else "%d:%02d" % (t // 60, t % 60)


def slots_of(s):
    out = []
    for x in s.get("schedule") or []:
        if x.get("day") in DAYNAMES and x.get("time"):
            hh, mm = (x["time"].split(":") + ["00"])[:2]
            h12 = "%d:%s %s" % ((int(hh) % 12) or 12, mm, "am" if int(hh) < 12 else "pm")
            out.append((x.get("label") or "", DAYNAMES[x["day"]], h12, TZNAMES.get(x.get("tz"), x.get("tz") or "")))
    return out


def tidy_end(text):
    """Feed summaries arrive cut off mid-word. End them on a whole word with an ellipsis."""
    if len(text) < 270 or text[-1] in ".!?”\"":
        return text
    return text.rsplit(" ", 1)[0].rstrip(".,;:-– ") + "…"


def page_slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60].strip("-")


def episode_index(out, site, shows, topics, offline=False):
    """Every episode that gets a page: the ones in the feeds now, plus earlier ones this site already published,
    so a page does not vanish when its episode leaves the feed. Returns (entries, addresses that are new)."""
    base = (site.get("url") or "").rstrip("/")
    known = {}
    if base and not offline:
        try:
            for e in json.loads(fetch(base + "/data/episodes.json")):
                if isinstance(e, dict) and e.get("s") and e.get("k") and e.get("p"):
                    known[(e["s"], e["k"])] = e
        except Exception as e:
            print("  (no earlier list of episode pages: %s)" % e)
    had = set(known)
    said = {}
    for t in topics or []:
        for g in t.get("segments", []):
            said.setdefault((g.get("show"), clip_key(g.get("audio", ""))), []).append(
                [t["label"], t.get("slug", ""), int(g.get("t") or 0), " ".join((g.get("quote") or "").split())[:240], g.get("src") or ""])
    for s in shows:
        for ep in s.get("episodes", []):
            if not (ep.get("audio") and ep.get("title")):
                continue
            k = clip_key(ep["audio"])
            old = known.get((s["id"], k), {})
            known[(s["id"], k)] = {
                "s": s["id"], "k": k, "p": old.get("p") or ((page_slug(ep["title"]) + "-" if page_slug(ep["title"]) else "") + k),
                "t": ep["title"], "d": ep.get("date", ""), "u": ep["audio"], "n": ep.get("duration") or "",
                "l": safe_link(ep.get("link")), "sum": tidy_end(" ".join((ep.get("summary") or "").split())[:600]),
                "ch": [[int(c.get("t") or 0), c.get("title", "")[:140]] for c in (ep.get("chapters") or []) if c.get("title")][:40],
                "q": (said.get((s["id"], k)) or old.get("q") or [])[:8]}
    for s in shows:                                      # older episodes straight from the feed
        for ep in BACK.get(s["id"], []):
            k = clip_key(ep["audio"])
            if (s["id"], k) in known:
                continue
            known[(s["id"], k)] = {
                "s": s["id"], "k": k, "p": (page_slug(ep["title"]) + "-" if page_slug(ep["title"]) else "") + k,
                "t": ep["title"], "d": ep.get("date") or "", "u": ep["audio"], "n": ep.get("duration") or "",
                "l": safe_link(ep.get("link")), "sum": tidy_end(" ".join((ep.get("summary") or "").split())[:600]),
                "ch": [[int(c.get("t") or 0), c.get("title", "")[:140]] for c in (ep.get("chapters") or []) if c.get("title")][:40], "q": []}
    ids = {s["id"] for s in shows}
    entries = []
    for sid in ids:
        mine = sorted((e for e in known.values() if e["s"] == sid), key=lambda e: e.get("d", ""), reverse=True)
        entries += mine[:EPS_KEPT]
    entries.sort(key=lambda e: e.get("d", ""), reverse=True)
    fresh = [e for e in entries if (e["s"], e["k"]) not in had]
    return entries, fresh


SUPPORT_PAGE = PAGE_HEAD + """<main class="wrap">
  <section class="sp-topic">
    <span class="num">support</span>
    <h1>Pay the people who make it.</h1>
    <div class="sp-note">
      <p>Every show here runs on its listeners. No ads, no sponsors, no network behind them. If a show gave you something this week, give something back to the people who made it.</p>
      <p>The links below go straight to each show. Squelch takes nothing from them.</p>
      <p class="sp-sig">Scaramanga</p>
    </div>
  </section>
  {squelch}
  <section class="sp-live"><h2>Support a show.</h2><ul class="sp-give">{rows}</ul></section>
  <p class="sp-more"><a class="btn" href="../">Back to Squelch ›</a></p>
</main>
<footer class="sp-foot"><div class="wrap"><p class="fine">Squelch is an independent guide and is not affiliated with the shows listed. Each link goes to that show's own support page, and anything you give there goes to the show, not to Squelch. <a href="../#feedback">Something wrong on this page?</a></p></div></footer>
</body></html>
"""


def write_support_page(out, site, shows):
    """One page with every show's own support link, a note from the person who runs the site, and, once a link is
    set in shows.json (site.donate_url), a way to support the site itself."""
    base = (site.get("url") or "").rstrip("/")
    E = html.escape
    rows = []
    for s in sorted(shows, key=lambda x: x["name"].lower()):
        link = safe_link(s.get("support")) or next((safe_link(f.get("url")) for f in s.get("funding") or [] if safe_link(f.get("url"))), "")
        site_link = safe_link(s.get("website"))
        if not (link or site_link):
            continue
        rows.append('<li><a class="sp-gname" href="../show/%s/">%s</a><a class="btn" href="%s" rel="noopener">%s ›</a></li>' % (
            E(s["id"]), E(s["name"]), E(link or site_link), "support this show" if link else "find out how on its site"))
    give = safe_link(site.get("donate_url"))
    squelch = ('<section class="sp-live sp-own"><h2>Support Squelch.</h2><p class="sp-answer">I built Squelch because the best shows I know were hard to find. '
               'It is free, with no ads, and it will stay that way. If it sent you somewhere good and you want to help keep it running, you can do that here. '
               'Entirely voluntary.</p><div class="acts"><a class="btn y" href="%s" rel="noopener">donate to Squelch ›</a></div></section>' % E(give)) if give else ""
    counter = ('<script data-goatcounter="https://%s.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>' % E(site["counter"])) if re.match(r"^[a-z0-9-]+$", site.get("counter") or "") else ""
    os.makedirs(os.path.join(out, "support"), exist_ok=True)
    with open(os.path.join(out, "support", "index.html"), "w", encoding="utf-8") as f:
        f.write(in_shell(out, SUPPORT_PAGE.format(robots="", title="Support the shows | Squelch", url=E(base + "/support/"), up="../", card=E(base + "/assets/hero.jpg"),
                                    desc="Every show on Squelch runs on its listeners. Find each show's own support link here.",
                                    feed=E(base + "/crosstalk.xml"), feedtitle="Squelch Crosstalk", counter=counter,
                                    ld=json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": "Support the shows", "url": base + "/support/"}),
                                    squelch=squelch, rows="".join(rows)), "support/"))
    return len(rows)


def read_headlines(cfg):
    """Today's headlines for the home page: the newest items from a short list of news feeds named in shows.json
    (headlines.sources). Title, link, outlet and time only; the story itself stays on the outlet's site. A feed that
    fails is skipped, so one outlet having a bad day never empties the list."""
    sources = [x for x in (cfg.get("headlines") or {}).get("sources", []) if x.get("name") and safe_link(x.get("feed"))]
    if not sources:
        return []
    order = [c.get("id") for c in (cfg.get("headlines") or {}).get("categories", []) if c.get("id")] or ["top"]
    def span(cat):                          # the front section is a day deep; the slower sections reach back three days
        return dt.timedelta(hours=24 if cat == "top" else 72)
    # Lines that are adverts in a headline's clothes (betting tips, promo codes, fantasy advice, where-to-watch listings) are left out.
    skipcfg = (cfg.get("headlines") or {}).get("skip") or {}
    skiprx = {}
    def unwanted(title, cat):
        if cat not in skiprx:
            pats = [p for p in list(skipcfg.get("*") or []) + list(skipcfg.get(cat) or []) if isinstance(p, str) and p]
            try:
                skiprx[cat] = re.compile("|".join("(?:%s)" % p for p in pats), re.I) if pats else None
            except re.error:
                skiprx[cat] = None
        return bool(skiprx[cat] and skiprx[cat].search(title or ""))
    def one(src):
        out, cat = [], src.get("cat") or "top"
        try:
            root = ET.fromstring(fetch(src["feed"], timeout=15))
        except Exception as e:
            print("  headlines: could not read %s (%s)" % (src["name"], str(e)[:70]))
            return out
        for it in root.iter():
            if it.tag.split("}")[-1] not in ("item", "entry"):
                continue
            got = {}
            for ch in it:
                k = ch.tag.split("}")[-1]
                if k == "link" and not got.get("link"):
                    got["link"] = (ch.text or "").strip() or ch.get("href") or ""
                elif k in ("title", "pubDate", "date", "updated", "published") and not got.get(k):
                    got[k] = " ".join((ch.text or "").split())
                elif k in ("description", "summary") and not got.get("blurb"):
                    got["blurb"] = " ".join("".join(ch.itertext()).split())
            when = parse_date(got.get("pubDate", "")) or parse_iso(got.get("date") or got.get("updated") or got.get("published") or "")
            title = html.unescape(re.sub(r"<[^>]+>", "", got.get("title", ""))).strip()
            if title and not unwanted(title, cat) and safe_link(got.get("link")) and when and dt.timedelta(0) <= NOW - when <= span(cat):
                row = {"t": title[:200], "u": got["link"], "s": src["name"], "d": when.isoformat(), "c": cat}
                # The outlet's own short summary from its feed, shown on request beside a link to the story. Never the article.
                blurb = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(got.get("blurb", "")))).split())
                blurb = re.sub(r"\s*(Continue reading|Read more|Read full article|The post .* appeared first on .*)\W*$", "", blurb, flags=re.I).strip()
                if len(blurb) > 300:
                    blurb = blurb[:300].rsplit(" ", 1)[0].rstrip(",;:. ") + "…"
                if len(blurb) >= 40 and blurb.lower()[:60] != title.lower()[:60]:
                    row["b"] = blurb
                out.append(row)
        out.sort(key=lambda x: x["d"], reverse=True)
        print("  headlines: %s / %s, %d recent" % (cat, src["name"], len(out)))
        return out[:14]
    with cf.ThreadPoolExecutor(6) as ex:
        items = [x for part in ex.map(one, sources) for x in part]
    # Stories this site already listed keep their line and their id, so requests made against a story stay with it.
    base = (cfg.get("site", {}).get("url") or "").rstrip("/")
    kept = []
    names = set(x["name"] for x in sources)          # a story from an outlet that has since been dropped goes with it
    if base:
        try:
            for x in json.loads(fetch(base + "/data/headlines.json", timeout=15)):
                when = parse_iso(x.get("d") or "")
                if x.get("id") and x.get("t") and x.get("s") in names and not unwanted(x["t"], x.get("c") or "top") and safe_link(x.get("u")) and when and NOW - when <= span(x.get("c") or "top"):
                    kept.append({"id": x["id"], "t": x["t"], "u": x["u"], "s": x.get("s", ""), "d": x["d"], "c": x.get("c") or "top", "also": list(x.get("also") or []), **({"b": x["b"][:320]} if x.get("b") else {})})
        except Exception as e:
            print("  headlines: no earlier list (%s)" % str(e)[:60])
    blurbs = {x["u"]: x["b"] for x in items if x.get("b")}
    for x in kept:
        if not x.get("b") and blurbs.get(x["u"]):
            x["b"] = blurbs[x["u"]]
    out = []
    for cat in order:                       # each section is merged and trimmed on its own
        out += merge_headlines([x for x in items if x["c"] == cat], [x for x in kept if x["c"] == cat])[:32 if cat == "top" else 16]
    return out


HL_STOP = set("""a an the and or but of in on at to for from by with as is are was were be been has have had will would could should may might can
it its his her their he she they we you i this that these those who what when where why how not no after before over under amid into out up off about against
says say said tells told new more most first latest live update updates report reports reported news video watch amid than then now just also still
court courts supreme case cases president presidents government governments police minister ministers state states house white city country people
year years week weeks day days man woman men women official officials leader leaders chief talks deal plan plans bill law vote votes election war attack attacks""".split())


def story_words(title):
    """The words that say what a headline is about, cut to their first five letters so 'Colombian' and 'Colombia',
    'targeted' and 'target' count as the same word."""
    return {w[:5] for w in re.findall(r"[a-z0-9]+", title.lower().replace("'s", "")) if w not in HL_STOP and len(w) > 2}


def merge_headlines(items, kept=()):
    """Newest first, one line per story. Two outlets reporting the same event become one line that names both:
    headlines are the same story when at least three, and half, of the shorter one's telling words appear in the other.
    The first report of a story is the line that stays; later ones only add their outlet's name to it."""
    out = [dict(x, _w=story_words(x["t"]), also=list(x.get("also") or [])) for x in kept]
    have = {x["u"] for x in out}
    for x in sorted(items, key=lambda x: x["d"]):
        if x["u"] in have:
            continue
        w = story_words(x["t"])
        for kept in out:
            both = w & kept["_w"]
            if len(both) >= 3 and len(both) >= 0.5 * min(len(w), len(kept["_w"])):
                if x["s"] != kept["s"] and x["s"] not in kept["also"]:
                    kept["also"].append(x["s"])
                break
        else:
            out.append(dict(x, _w=w, also=[], id=clip_key(x["u"])))
    for x in out:
        del x["_w"]
        if not x["also"]:
            del x["also"]
    out.sort(key=lambda x: x["d"], reverse=True)
    return out


def write_home_extras(out, site, shows, tpages):
    """Things for search engines and AI assistants on the home page: real links to every show and current story
    inside the page (the script replaces them with the full cards), a description of the site in markup, and llms.txt."""
    base = (site.get("url") or "").rstrip("/")
    E = html.escape
    path = os.path.join(out, "index.html")
    if os.path.exists(path):
        h = open(path, encoding="utf-8").read()
        cards = "".join('<a href="show/%s/">%s</a> ' % (E(s["id"]), E(s["name"])) for s in sorted(shows, key=lambda s: re.sub(r"^(the|a|an)\s+", "", (s.get("name") or "").lower())))
        h = re.sub(r'<div class="cards" id="cards">.*?</div>', lambda m: '<div class="cards" id="cards">%s</div>' % cards, h, count=1, flags=re.S)
        tl = "".join('<a href="topic/%s/">%s</a> ' % (E(t["slug"]), E(t["label"])) for t in tpages[:30])
        h = re.sub(r'<div class="tlist" id="tlist">.*?</div>', lambda m: '<div class="tlist" id="tlist">%s</div>' % tl, h, count=1, flags=re.S)
        ld = {"@context": "https://schema.org", "@graph": [
            {"@type": "WebSite", "@id": base + "/#site", "url": base + "/", "name": site.get("name", "Squelch"),
             "description": "A free guide to independent, ad-free, listener-funded podcasts on news, media, politics and tech."},
            {"@type": "ItemList", "name": "Podcasts on Squelch", "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": s["name"], "url": "%s/show/%s/" % (base, s["id"])} for i, s in enumerate(shows)]}]}
        block = '<!--seo--><link rel="canonical" href="%s/"><meta property="og:url" content="%s/"><meta property="og:type" content="website"><meta property="og:site_name" content="Squelch"><meta name="twitter:card" content="summary_large_image"><script type="application/ld+json">%s</script><!--/seo-->' % (
            base, base, json.dumps(ld, ensure_ascii=False).replace("</", "<\\/"))
        h = re.sub(r"<!--seo-->.*?<!--/seo-->\n?", "", h, flags=re.S)
        h = h.replace("</head>", block + "\n</head>", 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(h)
    lines = ["# Squelch", "", "> A free guide to independent, ad-free, listener-funded podcasts on news, media, politics, tech, money and culture. "
             "Squelch lists each show's episodes, chapters and live times, and tracks which stories several shows covered. Audio plays from each show's own feed.",
             "", "Each show's own website is the official source for that show. Squelch is not affiliated with the shows.", "", "## Shows", ""]
    for s in shows:
        about = " ".join((s.get("about") or "").split())[:160]
        lines.append("- [%s](%s/show/%s/)%s" % (s["name"], base, s["id"], ": " + about if about else ""))
    lines += ["", "## Stories the shows covered", ""]
    for t in tpages[:40]:
        lines.append("- [%s](%s/topic/%s/)" % (t["label"], base, t["slug"]))
    lines += ["", "## More", "", "- [All topics](%s/topic/)" % base, "- [Sitemap](%s/sitemap.xml)" % base, "- [New topics as a feed](%s/crosstalk.xml)" % base, ""]
    with open(os.path.join(out, "llms.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


_SHELL = {}
def in_shell(out, page, rel):
    """Puts a show or episode page inside the home page's frame (its header, player and clip tools), with the rest of
    the home page put away, so an episode played here uses the same player as everywhere else on the site."""
    if "t" not in _SHELL:
        try:
            _SHELL["t"] = open(os.path.join(out, "index.html"), encoding="utf-8").read()
        except Exception:
            _SHELL["t"] = ""
    shell = _SHELL["t"]
    mh, mm, mf = re.search(r"<head>(.*?)</head>", page, re.S), re.search(r"<main class=\"wrap\"([^>]*)>(.*?)</main>", page, re.S), re.search(r"<footer class=\"sp-foot\">(.*?)</footer>", page, re.S)
    if not (shell and mh and mm and "<main id=\"top\">" in shell and "<body>" in shell):
        return page
    up = "../" * rel.strip("/").count("/") + "../"
    def fix(m):
        u = m.group(2)
        if u.startswith("#"):
            return '%s="%s%s"' % (m.group(1), rel, u)
        if not u or re.match(r"^(?:[a-z][a-z0-9+.-]*:|//)", u, re.I):
            return m.group(0)
        path, sep, frag = u.partition("#")
        q = posixpath.normpath(posixpath.join(rel, path))
        if q.startswith(".."):
            return m.group(0)
        q = "./" if q == "." else q + ("/" if path.endswith("/") or path in ("..", ".") else "")
        return '%s="%s%s%s"' % (m.group(1), q, sep, frag)
    reroot = lambda t: re.sub(r'\b(href|src)="([^"]*)"', fix, t)
    head = mh.group(1).replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<base href="%s">' % up, 1)
    head = re.sub(r'(<link rel="(?:icon|manifest|apple-touch-icon|stylesheet)"[^>]*href=")%s' % re.escape(up), r"\1", head)
    body = '<section class="sp-in"%s><div class="wrap">%s</div>%s</section>' % (mm.group(1), reroot(mm.group(2)), ('<div class="sp-foot">%s</div>' % reroot(mf.group(1))) if mf else "")
    res = re.sub(r"<head>.*?</head>", lambda m: "<head>" + head + "</head>", shell, count=1, flags=re.S)
    res = res.replace("<body>", '<body class="showpage inshell">', 1).replace('<a class="skip" href="#crosstalk">', '<a class="skip" href="%s#showpg">' % rel, 1)
    return res.replace('<main id="top">', '<main id="top">\n' + body.replace('<section class="sp-in"', '<section class="sp-in" id="showpg"', 1), 1)


def write_show_pages(out, site, shows, topics=(), offline=False, ignore=()):
    """A page for every show and one for every episode, with real text on them, so they can be linked to and
    found by search engines and AI assistants. Everything links back to the show's own site."""
    base = (site.get("url") or "").rstrip("/")
    E = html.escape
    J = lambda o: json.dumps(o, ensure_ascii=False).replace("</", "<\\/")
    counter = ('<script data-goatcounter="https://%s.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>' % E(site["counter"])) if re.match(r"^[a-z0-9-]+$", site.get("counter") or "") else ""
    entries, fresh = episode_index(out, site, shows, topics, offline)
    by_show = {}
    for e in entries:
        by_show.setdefault(e["s"], []).append(e)
    names = {s["id"]: s["name"] for s in shows}
    # which shows got into the same stories
    covered, near = {}, {}
    for t in topics or []:
        ins = []
        for g in t.get("segments", []):
            if g.get("show") in names and g["show"] not in ins:
                ins.append(g["show"])
        for a in ins:
            covered.setdefault(a, []).append(t)
            for b in ins:
                if a != b:
                    near.setdefault(a, {})[b] = near.get(a, {}).get(b, 0) + 1
    done, urls, indexable = [], [], set()
    for s in shows:
        eps = by_show.get(s["id"]) or []
        if not eps:
            continue
        sid, name = s["id"], s["name"]
        url = "%s/show/%s/" % (base, sid)
        about = " ".join((s.get("about") or "").split())
        card = "%s/cards/%s.jpg" % (base, sid) if os.path.exists(os.path.join(out, "cards", sid + ".jpg")) else base + "/assets/hero.jpg"
        desc = (about or "%s on Squelch: latest episodes, live times and how to support the show." % name)[:200]
        cad = s.get("cadence") or {}
        slots = slots_of(s)
        support = safe_link(s.get("support")) or next((safe_link(f.get("url")) for f in s.get("funding") or [] if safe_link(f.get("url"))), "")
        web = safe_link(s.get("website"))
        # plain sentences that answer "what is this show, when is it on, where do I hear it"
        ans = ["%s is an independent, ad-free podcast paid for by its listeners, not by sponsors." % name]
        if cad.get("usual_day") in DAYNAMES:
            every = cad.get("every_days") or 0
            ans.append("New episodes usually come out on %s%s." % (DAYNAMES[cad["usual_day"]], ", about once a week" if 6 <= every <= 8 else (", about every %d days" % round(every) if every >= 2 else "")))
        if slots:
            ans.append("It goes out live on %s." % " and ".join("%s at %s %s" % (x[1], x[2], x[3]) for x in slots[:3]))
        ans.append("The latest episode, “%s”, came out on %s." % (eps[0]["t"], nice_date(eps[0]["d"])) if nice_date(eps[0]["d"]) else "The latest episode is “%s”." % eps[0]["t"])
        ans.append("It is free to hear on this page, on the show's own site and in any podcast app.")
        btns = []
        if support:
            btns.append('<a class="btn" href="%s" rel="noopener">support this show</a>' % E(support))
        if web:
            btns.append('<a class="btn" href="%s" rel="noopener">official site</a>' % E(web))
        btns.insert(0, '<button class="btn y" type="button" data-latest>► play latest episode</button>')
        if safe_link(s.get("apple")):
            btns.append('<a class="btn" href="%s" rel="noopener">apple podcasts</a>' % E(safe_link(s["apple"])))
        if safe_link(s.get("feed")):
            btns.append('<a class="btn" href="%s" rel="noopener">rss for any app</a>' % E(safe_link(s["feed"])))
        live = ('<section class="sp-live"><h2>Live.</h2><ul>%s</ul><p class="lab"><a href="../../#schedule">see it in your own time zone ›</a></p></section>' %
                "".join("<li><b>%s%s</b> %s, %s</li>" % (E(x[0] + ": " if x[0] else ""), x[1], x[2], E(x[3])) for x in slots)) if slots else ""
        cov = covered.get(sid) or []
        cov_html = ('<section class="sp-live"><h2>Covered recently.</h2><p class="sp-chips">%s</p><p class="lab">stories %s got into that other shows covered too.</p></section>' % (
            "".join('<a class="chip" href="../../topic/%s/">%s</a>' % (E(t.get("slug", "")), E(t["label"])) for t in cov[:10]), E(name))) if cov else ""
        like = sorted((near.get(sid) or {}).items(), key=lambda kv: -kv[1])[:5]
        rel_html = ('<section class="sp-live"><h2>Shows like this.</h2><p class="sp-chips">%s</p><p class="lab">shows that got into the same stories lately.</p></section>' %
                    "".join('<a class="chip" href="../%s/">%s</a>' % (E(b), E(names[b])) for b, _ in like)) if like else ""
        rows = []
        for e in eps[:10]:
            chs = [c[1] for c in e.get("ch") or []][:10]
            summ = e.get("sum") or ""
            rows.append('<article class="sp-ep"><button class="playbtn" type="button" data-audio="%s" data-ep="%s" aria-label="Play %s"></button><div><span class="lab">%s%s</span><h3><a href="%s/">%s</a></h3>%s%s</div></article>' % (
                E(e["u"]), E(e["t"]), E(e["t"]), E(nice_date(e["d"])), E(" · " + nice_len(e["n"]) if nice_len(e["n"]) else ""), E(e["p"]), E(e["t"]),
                ("<p>%s</p>" % E(summ if len(summ) <= 160 else summ[:160].rsplit(" ", 1)[0].rstrip(".,;:-– ") + "…")) if summ else "",
                ('<p class="sp-ch"><span class="lab">in this episode</span> %s</p>' % " · ".join(E(c) for c in chs)) if chs else ""))
        if len(eps) > 10:
            rows.append('<p class="sp-older lab">earlier: %s</p>' % " · ".join('<a href="%s/">%s</a>' % (E(e["p"]), E(e["t"])) for e in eps[10:]))
        series = {"@type": "PodcastSeries", "@id": url + "#show", "name": name, "url": url}
        if about:
            series["description"] = about
        if safe_link(s.get("image")):
            series["image"] = s["image"]
        if safe_link(s.get("feed")):
            series["webFeed"] = s["feed"]
        same = [x for x in (web, safe_link(s.get("apple"))) if x]
        if same:
            series["sameAs"] = same
        crumbs = {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Squelch", "item": base + "/"},
            {"@type": "ListItem", "position": 2, "name": name, "item": url}]}
        eplist = {"@type": "ItemList", "name": "Latest episodes of " + name, "itemListElement": [
            {"@type": "ListItem", "position": n + 1, "url": "%s%s/" % (url, e["p"]), "name": e["t"]} for n, e in enumerate(eps[:10])]}
        d = os.path.join(out, "show", sid)
        os.makedirs(d, exist_ok=True)
        art = ('<img class="sp-art" src="%s" alt="%s artwork" width="240" height="240" loading="lazy" referrerpolicy="no-referrer">' % (E(safe_link(s["image"])), E(name))) if safe_link(s.get("image")) else ""
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(in_shell(out, SHOW_PAGE.format(robots="", sid=E(sid),
                title=E("%s podcast: episodes, live times and how to support it | Squelch" % name), name=E(name), url=E(url), up="../../", card=E(card), desc=E(desc),
                feed=E(safe_link(s.get("feed")) or base + "/crosstalk.xml"), feedtitle=E(name), counter=counter,
                ld=J({"@context": "https://schema.org", "@graph": [series, crumbs, eplist]}),
                art=art, about=("<p class=\"sp-about\">%s</p>" % E(about)) if about else "", answer=E(" ".join(ans)),
                buttons="".join(btns), live=live, covered=cov_html, related=rel_html, episodes="".join(rows),
                badge=E('<a href="%s"><img src="%s/assets/listed-on-squelch.svg" alt="Listed on Squelch" width="180" height="44"></a>' % (url, base))), "show/%s/" % sid))
        done.append(sid)
        urls.append((url, eps[0].get("d", "")))
        # a page for each episode
        for e in eps:
            eurl = "%s%s/" % (url, e["p"])
            when, length = nice_date(e["d"]), nice_len(e["n"])
            chs, said = e.get("ch") or [], e.get("q") or []
            a2 = ["“%s” is an episode of %s, an independent, ad-free podcast%s." % (e["t"], name, (", released on " + when) if when else "")]
            if length:
                a2.append("It runs %s." % length)
            if said:
                a2.append("It gets into %s." % ", ".join(dict.fromkeys(q[0] for q in said)))
            edesc = " ".join(a2)[:200]                           # our own words; the show's notes stay a short, credited excerpt
            notes = e.get("sum") or ""
            short = notes if len(notes) <= 240 else notes[:240].rsplit(" ", 1)[0].rstrip(".,;:-– ") + "…"
            full = e.get("l") or web
            eb = ['<a class="btn y" href="%s" rel="noopener">support this show</a>' % E(support)] if support else []
            if e.get("l") or web:
                eb.append('<a class="btn%s" href="%s" rel="noopener">%s</a>' % ("" if support else " y", E(e.get("l") or web), "episode on the show's site" if e.get("l") else "official site"))
            ch_html = ('<section class="sp-live"><h2>In this episode.</h2><ol class="sp-chl">%s</ol></section>' % "".join(
                '<li><button type="button" data-t="%d" aria-label="Play from %s">%s</button><span>%s</span></li>' % (c[0], stamp(c[0]), stamp(c[0]), E(c[1])) for c in chs)) if chs else ""
            said_html = ('<section class="sp-live"><h2>Talked about.</h2><ul class="sp-said">%s</ul></section>' % "".join(
                '<li><button type="button" data-t="%d" aria-label="Play from %s">%s</button><div><b>%s</b>%s<a class="lab" href="../../../topic/%s/">what other shows said ›</a></div></li>' % (
                    max(0, q[2] - 3), stamp(q[2]), stamp(q[2]), E(q[0]),
                    ("<q>%s</q>" % E(q[3])) if q[3] and (len(q) < 5 or q[4] == "spoken") else (("<span>%s</span>" % E(q[3])) if q[3] else ""), E(q[1])) for q in said)) if said else ""
            epld = {"@type": "PodcastEpisode", "@id": eurl + "#episode", "name": e["t"], "url": eurl,
                    "partOfSeries": {"@type": "PodcastSeries", "@id": url + "#show", "name": name, "url": url},
                    "associatedMedia": {"@type": "AudioObject", "contentUrl": e["u"]}}
            if e.get("d"):
                epld["datePublished"] = e["d"]
            epld["description"] = " ".join(a2)
            try:
                sec = int(float(e.get("n") or 0))
                if sec:
                    epld["timeRequired"] = "PT%dM" % max(1, sec // 60)
            except Exception:
                pass
            if e.get("l"):
                epld["sameAs"] = e["l"]
            if chs:
                epld["hasPart"] = [{"@type": "Clip", "name": c[1], "startOffset": c[0], "url": eurl} for c in chs[:25]]
            ecr = {"@type": "BreadcrumbList", "itemListElement": crumbs["itemListElement"] + [{"@type": "ListItem", "position": 3, "name": e["t"], "item": eurl}]}
            # Search engines are only pointed at an episode page that carries something of its own: chapters you can
            # play from, or what was said about a story. A page with just the show's notes stays up for visitors and
            # links, but is kept out of search results and the sitemap, so the site never looks like a pile of copies.
            worth = len(chs) >= 3 or bool(said)
            ed = os.path.join(d, e["p"])
            os.makedirs(ed, exist_ok=True)
            with open(os.path.join(ed, "index.html"), "w", encoding="utf-8") as f:
                f.write(in_shell(out, EP_PAGE.format(sid=E(sid), robots="" if worth else '\n<meta name="robots" content="noindex,follow">',
                    title=E(("%s | %s" % (e["t"], name))[:110]), name=E(name), url=E(eurl), up="../../../", card=E(card), desc=E(edesc),
                    feed=E(safe_link(s.get("feed")) or base + "/crosstalk.xml"), feedtitle=E(name), counter=counter,
                    ld=J({"@context": "https://schema.org", "@graph": [epld, ecr]}),
                    art=art.replace('width="240" height="240"', 'width="160" height="160"'), when=E(when), length=E(" · " + length if length else ""),
                    eptitle=E(e["t"]), answer=E(" ".join(a2)), audio=E(e["u"]), buttons="".join(eb),
                    summary=('<section class="sp-live"><h2>From the show\'s notes.</h2><blockquote class="sp-sum">%s</blockquote>%s</section>' % (
                        E(short), ('<p class="lab"><a href="%s" rel="noopener">read the full notes on the show\'s site ›</a></p>' % E(full)) if full else "")) if short else "",
                    chapters=ch_html, said=said_html), "show/%s/%s/" % (sid, e["p"])))
            if worth:
                urls.append((eurl, e.get("d", "")))
                indexable.add((e["s"], e["k"]))
    # a page for each story, kept after it stops trending
    ep_path = {(e["s"], e["k"]): e["p"] for e in entries}
    now_on = {t.get("slug") for t in topics or []}
    tpages, tfresh = topic_index(out, site, topics, ep_path, {x: names[x] for x in done}, offline, ignore)
    for n, rec in enumerate(tpages):
        turl = "%s/topic/%s/" % (base, rec["slug"])
        takes = rec["takes"]
        who = list(dict.fromkeys(names[x["s"]] for x in takes))
        newest, oldest = nice_date(takes[0]["d"]), nice_date(takes[-1]["d"])
        listed = ", ".join(who[:-1]) + " and " + who[-1] if len(who) > 1 else who[0]
        ans = "%d independent, ad-free podcast%s on Squelch got into %s%s: %s. Each take below opens the episode at the moment it comes up." % (
            len(who), "" if len(who) == 1 else "s", rec["label"], (", most recently on " + newest) if newest else "", listed)
        rows = []
        for x in takes:
            pth = ep_path.get((x["s"], x["k"]))
            href = "../../show/%s/%s" % (E(x["s"]), (E(pth) + "/#t=%d" % max(0, x["t"] - 3)) if pth else "")
            rows.append('<li><a class="sp-at" href="%s" aria-label="Open at %s">%s</a><div><b><a href="../../show/%s/">%s</a></b>%s<span class="lab">%s%s</span></div></li>' % (
                href, stamp(x["t"]), stamp(x["t"]), E(x["s"]), E(names[x["s"]]),
                ("<q>%s</q>" % E(x["q"])) if x["q"] and x["src"] == "spoken" else (("<span>%s</span>" % E(x["q"])) if x["q"] else ""),
                E(x["e"]), E(" · " + nice_date(x["d"]) if nice_date(x["d"]) else "")))
        others = [r for r in tpages[:60] if r["slug"] != rec["slug"] and set(y["s"] for y in r["takes"]) & set(y["s"] for y in takes)][:10]
        more = ('<section class="sp-live"><h2>Other stories.</h2><p class="sp-chips">%s</p></section>' %
                "".join('<a class="chip" href="../%s/">%s</a>' % (E(r["slug"]), E(r["label"])) for r in others)) if others else ""
        tb = ('<a class="btn y" href="../../#topic-%s">► hear them back to back on Squelch</a>' % E(rec["slug"])) if rec["slug"] in now_on else '<a class="btn y" href="../../#crosstalk">► what shows are saying this week</a>'
        tld = {"@context": "https://schema.org", "@graph": [
            {"@type": "CollectionPage", "@id": turl, "url": turl, "name": "%s: what independent podcasts said" % rec["label"], "description": ans,
             "mainEntity": {"@type": "ItemList", "itemListElement": [
                 {"@type": "ListItem", "position": i + 1, "name": "%s: %s" % (names[x["s"]], x["e"]),
                  "url": "%s/show/%s/%s" % (base, x["s"], (ep_path[(x["s"], x["k"])] + "/") if (x["s"], x["k"]) in ep_path else "")} for i, x in enumerate(takes[:20])]}},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Squelch", "item": base + "/"},
                {"@type": "ListItem", "position": 2, "name": "Topics", "item": base + "/topic/"},
                {"@type": "ListItem", "position": 3, "name": rec["label"], "item": turl}]}]}
        td = os.path.join(out, "topic", rec["slug"])
        os.makedirs(td, exist_ok=True)
        with open(os.path.join(td, "index.html"), "w", encoding="utf-8") as f:
            f.write(in_shell(out, TOPIC_PAGE.format(robots="",
                title=E("%s: what independent podcasts are saying | Squelch" % rec["label"]), url=E(turl), up="../../", card=E(base + "/assets/hero.jpg"),
                desc=E(ans[:200]), feed=E(base + "/crosstalk.xml"), feedtitle="Squelch Crosstalk", counter=counter, ld=J(tld),
                span=E(newest if newest == oldest or not oldest else "%s to %s" % (oldest, newest)), label=E(rec["label"]), answer=E(ans), buttons=tb,
                takes="".join(rows), more=more), "topic/%s/" % rec["slug"]))
        urls.append((turl, takes[0].get("d", "")))
    # the list of all topics
    os.makedirs(os.path.join(out, "topic"), exist_ok=True)
    with open(os.path.join(out, "topic", "index.html"), "w", encoding="utf-8") as f:
        f.write(in_shell(out, TOPIC_PAGE.format(robots="",
            title="Topics: what independent podcasts are talking about | Squelch", url=E(base + "/topic/"), up="../", card=E(base + "/assets/hero.jpg"),
            desc="Every story the independent, ad-free podcasts on Squelch have got into, with what each show said.", feed=E(base + "/crosstalk.xml"),
            feedtitle="Squelch Crosstalk", counter=counter, ld=J({"@context": "https://schema.org", "@type": "CollectionPage", "name": "Topics on Squelch", "url": base + "/topic/"}),
            span="newest first", label="Topics", answer="Every story the independent, ad-free podcasts on Squelch have got into. Open one to see which shows covered it and what they said.",
            buttons='<a class="btn y" href="../#crosstalk">► what shows are saying this week</a>',
            takes="".join('<li><span class="lab">%s</span><div><b><a href="%s/">%s</a></b><span class="lab">%s</span></div></li>' % (
                E(nice_date(r["takes"][0]["d"])[:-5]), E(r["slug"]), E(r["label"]), E(", ".join(dict.fromkeys(names[y["s"]] for y in r["takes"]))[:160])) for r in tpages),
            more="").replace('href="../../', 'href="../').replace('href="../">topics', 'href="./">topics').replace("What each show said.", "All topics."), "topic/"))
    if tpages:
        urls.append((base + "/topic/", tpages[0]["takes"][0].get("d", "")))
    urls.append((base + "/support/", ""))
    with open(os.path.join(out, "data", "topic-pages.json"), "w", encoding="utf-8") as f:
        json.dump(tpages, f, ensure_ascii=False, separators=(",", ":"))
    topic_new = ["%s/topic/%s/" % (base, x) for x in tfresh]
    with open(os.path.join(out, "data", "episodes.json"), "w", encoding="utf-8") as f:
        json.dump([e for e in entries if e["s"] in done], f, ensure_ascii=False, separators=(",", ":"))
    # addresses that are new this run, for telling search engines (see the workflow)
    new_urls = []
    for e in fresh:
        if e["s"] in done and (e["s"], e["k"]) in indexable:
            new_urls += ["%s/show/%s/%s/" % (base, e["s"], e["p"]), "%s/show/%s/" % (base, e["s"])]
    with open(os.path.join(out, "data", "new-pages.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(set(new_urls + topic_new))[:60], f)        # new episodes and stories only, never a bulk batch
    # published issues of the Sunday Signal (hand-made pages kept in the site folder)
    sig = os.path.join(out, "sunday-signal")
    if os.path.isdir(sig):
        for n in sorted(os.listdir(sig)):
            f = os.path.join(sig, n, "index.html")
            if os.path.isfile(f) and "noindex" not in open(f, encoding="utf-8").read(4000):
                urls.append(("%s/sunday-signal/%s/" % (base, n), ""))
    # a list of every page, for search engines
    if base:
        with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
                    "  <url><loc>%s/</loc><lastmod>%s</lastmod></url>\n" % (html.escape(base), NOW.strftime("%Y-%m-%d")) +
                    "".join("  <url><loc>%s</loc>%s</url>\n" % (html.escape(u), "<lastmod>%s</lastmod>" % d[:10] if d else "") for u, d in urls) + "</urlset>\n")
        with open(os.path.join(out, "robots.txt"), "w", encoding="utf-8") as f:
            f.write("User-agent: *\nAllow: /\nSitemap: %s/sitemap.xml\n" % base)
    write_home_extras(out, site, [x for x in shows if x["id"] in done], tpages)
    write_support_page(out, site, [x for x in shows if x["id"] in done])
    return len(done), len(urls) - len(done)


def write_clip_pages(out, site, shows, offline=False):
    """One small page per episode. A clip link points at it (with the start and end on the end of the address), so
    X and other apps show the show's own card; the page then opens the clip. Pages for episodes that have left a
    show's feed are kept, by reading the list this site published last time."""
    base = (site.get("url") or "").rstrip("/")
    known = {}
    if base and not offline:
        try:                                               # what was published last time
            for e in json.loads(fetch(base + "/data/clips.json")):
                if isinstance(e, dict) and e.get("s") and e.get("k") and e.get("u"):
                    known[(e["s"], e["k"])] = e
        except Exception as e:
            print("  (no earlier list of clip pages: %s)" % e)
    names = {s["id"]: s["name"] for s in shows}
    for s in shows:
        for ep in s.get("episodes", []):
            if ep.get("audio"):
                known[(s["id"], clip_key(ep["audio"]))] = {"s": s["id"], "k": clip_key(ep["audio"]), "t": ep.get("title", ""),
                                                           "d": ep.get("date", ""), "u": ep["audio"]}
    entries = sorted((e for e in known.values() if e["s"] in names), key=lambda e: e.get("d", ""), reverse=True)[:4000]
    for e in entries:
        name, sid = names[e["s"]], e["s"]
        card = "%s/cards/%s.jpg" % (base, sid) if os.path.exists(os.path.join(out, "cards", sid + ".jpg")) else base + "/assets/hero.jpg"
        if os.path.exists(os.path.join(out, "cards", "%s-%s.jpg" % (sid, e["k"]))):      # the episode's own artwork, when a card was drawn from it
            card = "%s/cards/%s-%s.jpg" % (base, sid, e["k"])
        d = os.path.join(out, "c", sid, e["k"])
        os.makedirs(d, exist_ok=True)
        title = "Clip · %s: %s" % (name, e["t"]) if e.get("t") else "Clip · %s" % name
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(CLIP_PAGE.format(
                title=html.escape(title[:140]), name=html.escape(name), show=sid, key=e["k"], base=base, image=card,
                desc=html.escape("Hear this moment from %s on Squelch, then what the other shows said." % name),
                alt=html.escape("A clip from %s" % name),
                show_js=json.dumps(sid), key_js=json.dumps(e["k"]), audio_js=json.dumps(e["u"]).replace("</", "<\\/")))
    with open(os.path.join(out, "data", "clips.json"), "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, separators=(",", ":"))
    return len(entries)


def update_archive(path, topics):
    """Keeps a short record of each week's topics. The file is carried between runs by the workflow."""
    try:
        weeks = json.load(open(path, encoding="utf-8"))
    except Exception:
        weeks = []
    y, w, _ = NOW.isocalendar()
    wk = "%d-W%02d" % (y, w)
    monday = (NOW - dt.timedelta(days=NOW.weekday())).date().isoformat()
    cur = next((x for x in weeks if x["week"] == wk), None)
    if cur is None:
        cur = {"week": wk, "from": monday, "topics": []}
        weeks.append(cur)
    seen = {t["label"]: t for t in cur["topics"]}
    weeks.sort(key=lambda x: x["week"])
    at = weeks.index(cur)
    before = {t["label"]: t for t in weeks[at - 1]["topics"]} if at > 0 else {}
    for t in cur["topics"]:                              # records from before first-seen times were kept
        t.setdefault("first", cur["from"] + "T00:00:00+00:00")
    for t in topics:
        old = seen.get(t["label"])
        if old:
            old["count"] = max(old["count"], t["count"])
        else:                                            # a story carried over from last week keeps its first-seen time
            first = before.get(t["label"], {}).get("first") or NOW.isoformat()
            cur["topics"].append({"label": t["label"], "count": t["count"], "first": first})
    for t in topics:                                     # when it first showed up, and for how many weeks running
        t["first"] = next(x["first"] for x in cur["topics"] if x["label"] == t["label"])
        run = 0
        for w in reversed(weeks[:at + 1]):
            if not any(x["label"] == t["label"] for x in w["topics"]):
                break
            run += 1
        t["weeks"] = run
    cur["topics"].sort(key=lambda t: -t["count"])
    cur["topics"] = cur["topics"][:20]
    weeks = sorted(weeks, key=lambda x: x["week"])[-26:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(weeks, f, ensure_ascii=False)
    return weeks


# ---------- crosstalk as a feed ----------
def build_feed(site, topics, shows):
    """An RSS feed with one entry per Crosstalk topic, dated from when the topic first appeared."""
    from email.utils import format_datetime
    names = {s["id"]: s["name"] for s in shows}
    base = (site.get("url") or "").rstrip("/")
    x = lambda v: html.escape(str(v), quote=False)
    items = []
    for t in sorted(topics, key=lambda t: t.get("first", ""), reverse=True):
        who = []
        for g in t["segments"]:
            n = names.get(g["show"], g["show"])
            if n not in who:
                who.append(n)
        lines = ["%d shows got into this: %s." % (len(who), ", ".join(who))]
        for g in t["segments"]:
            if g.get("quote"):
                lines.append("%s: \u201c%s\u201d" % (names.get(g["show"], g["show"]), g["quote"]))
        first = parse_iso(t.get("first", "")) or NOW
        link = "%s/t/%s/" % (base, t["slug"])
        items.append("<item><title>%s: same story, %d shows</title><link>%s</link><guid isPermaLink=\"false\">%s#%s</guid>"
                     "<pubDate>%s</pubDate><description>%s</description></item>" % (
                         x(t["label"]), len(who), x(link), x(link), x(t.get("first", "")[:10]),
                         format_datetime(first), x("<p>" + "</p><p>".join(html.escape(l) for l in lines) + "</p>")))
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<rss version=\"2.0\"><channel><title>Squelch Crosstalk</title>"
            "<link>%s/</link><description>Same story, different shows: the topics more than one independent show got into.</description>"
            "<language>en</language><lastBuildDate>%s</lastBuildDate>\n%s\n</channel></rss>\n" % (
                x(base), format_datetime(NOW), "\n".join(items)))


# ---------- calendar ----------
def build_ics(shows, site):
    byday = dict(zip(DAYS, ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]))
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Squelch//Guide//EN", "CALSCALE:GREGORIAN",
         "X-WR-CALNAME:Squelch live shows", "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
         "BEGIN:VTIMEZONE", "TZID:America/New_York",
         "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "TZNAME:EDT",
         "DTSTART:19700308T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
         "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "TZNAME:EST",
         "DTSTART:19701101T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
         "END:VTIMEZONE"]
    stamp = NOW.strftime("%Y%m%dT%H%M%SZ")
    for s in shows:
        for i, slot in enumerate(s.get("schedule", [])):
            if slot.get("tz", "America/New_York") != "America/New_York":
                continue
            tz = ZoneInfo("America/New_York")
            today = NOW.astimezone(tz)
            add = (DAYS.index(slot["day"]) - today.weekday()) % 7
            hh, mm = [int(x) for x in slot["time"].split(":")]
            start = (today + dt.timedelta(days=add)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            end = start + dt.timedelta(hours=float(slot.get("hours", 2)))
            name = s["name"] + (" - " + slot["label"] if slot.get("label") else "")
            url = site.get("url", "") + "/show/" + s["id"] + "/"
            L += ["BEGIN:VEVENT", "UID:%s-%d@squelch.guide" % (s["id"], i), "DTSTAMP:" + stamp,
                  "DTSTART;TZID=America/New_York:" + start.strftime("%Y%m%dT%H%M%S"),
                  "DTEND;TZID=America/New_York:" + end.strftime("%Y%m%dT%H%M%S"),
                  "RRULE:FREQ=WEEKLY;BYDAY=" + byday[slot["day"]],
                  "SUMMARY:" + name.replace(",", "\\,") + " (live)",
                  "DESCRIPTION:Listen live: " + url, "URL:" + url, "END:VEVENT"]
    L.append("END:VCALENDAR")
    return "\r\n".join(L) + "\r\n"


def now_playing(site):
    url = site.get("stream_status")
    if not url:
        return None
    try:
        src = fetch_json(url).get("icestats", {}).get("source")
        if isinstance(src, dict):
            src = [src]
        for s in src or []:
            if "/radio" in (s.get("listenurl") or "") or len(src) == 1:
                return {"title": (s.get("title") or s.get("yp_currently_playing") or "").strip(),
                        "checked": NOW.isoformat()}
    except Exception:
        return None
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shows", default=os.path.join(ROOT, "site", "data", "shows.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "site"))
    ap.add_argument("--no-lookup", action="store_true", help="do not ask Apple for missing feed addresses")
    ap.add_argument("--no-stream", action="store_true", help="do not ask the stream what is playing")
    ap.add_argument("--offline", metavar="DIR", help="rebuild from DIR/feed-data.json and DIR/corpus.json; fetch nothing")
    ap.add_argument("--sample", action="store_true", help="mark the output as sample data (used for the preview)")
    a = ap.parse_args()

    cfg = json.load(open(a.shows, encoding="utf-8"))
    site, out_shows, report = cfg.get("site", {}), [], []
    offline_corpus = None
    last_good = {}
    try:                                                     # what the last run published, to fall back on
        with open(os.path.join(ROOT, "tools", "cache", "last-feed-data.json"), encoding="utf-8") as f:
            last_good = {x["id"]: x for x in json.load(f).get("shows", [])}
    except Exception:
        pass
    if a.offline:
        prev = json.load(open(os.path.join(a.offline, "feed-data.json"), encoding="utf-8"))
        offline_corpus = json.load(open(os.path.join(a.offline, "corpus.json"), encoding="utf-8"))
        out_shows = prev["shows"]
        report = [{"id": x["id"], "name": x["name"], "ok": True} for x in out_shows]
    else:
        for show in cfg["shows"]:
            rec = {k: show.get(k) for k in ("id", "name", "website", "support", "note", "live_page")}
            rec["schedule"] = show.get("schedule", [])
            rec["apple"] = ("https://podcasts.apple.com/podcast/id" + str(show["apple_id"])) if show.get("apple_id") else ""
            rec.update({"feed": "", "image": "", "episodes": [], "live": [], "cadence": None, "funding": []})
            line = {"id": show["id"], "name": show["name"], "ok": False}
            feed, how, extra = resolve_feed(show, use_itunes=not a.no_lookup)
            line["feed_found_by"] = how
            if extra:
                rec["apple"] = rec["apple"] or extra.get("collectionViewUrl", "")
                rec["image"] = extra.get("artworkUrl600", "")
                line["matched_title"] = extra.get("collectionName")
            if how == "name_search" or (show.get("verify") and how != "given"):
                line["check"] = "matched by name: confirm this is the right show"
            if feed:
                rec["feed"] = feed
                try:
                    info = parse_feed(fetch(feed))
                    rec["image"] = info["image"] or rec["image"]
                    rec["website"] = rec["website"] or info["link"]
                    rec["funding"] = info["funding"]
                    rec["about"] = info.get("about", "")
                    rec["support"] = rec["support"] or (info["funding"][0]["url"] if info["funding"] else "")
                    rec["episodes"], rec["live"] = info["episodes"], info["live"]
                    BACK[rec["id"]] = info.get("back") or []
                    rec["cadence"] = cadence(info["dates"])
                    line.update(ok=True, episodes=len(info["episodes"]), feed_title=info["title"],
                                chapters=sum(1 for e in info["episodes"] if e["chapters"]),
                                transcripts=sum(1 for e in info["episodes"] if e.get("_windows")),
                                live_items=len(info["live"]))
                except Exception as e:
                    line["error"] = "could not read feed: %s" % e
                    old = last_good.get(show["id"])
                    if old and old.get("episodes"):          # a feed having a bad moment must not take its show off the site
                        for k in ("image", "website", "support", "funding", "about", "episodes", "live", "cadence", "feed", "apple"):
                            if old.get(k):
                                rec[k] = old[k]
                        rec["stale"] = True
                        line["kept"] = "showing what was read last time"
            else:
                line["error"] = "no feed address found"
            out_shows.append(rec)
            report.append(line)
            print(("ok   " if line["ok"] else "HIDE ") + show["name"] + ("  [" + line.get("error", line.get("check", "")) + "]"
                  if line.get("error") or line.get("check") else ""))

    # A show only appears on the site once its feed has been read; the rest wait in the report.
    for line, rec in zip(report, out_shows):
        line["on_site"] = bool(rec["episodes"])
    out_shows = [rec for rec in out_shows if rec["episodes"]]
    corpus = offline_corpus or build_corpus(out_shows)
    cache = os.path.join(ROOT, "tools", "cache")
    os.makedirs(cache, exist_ok=True)
    with open(os.path.join(cache, "corpus.json"), "w", encoding="utf-8") as f:
        json.dump(corpus, f, ensure_ascii=False)
    for s in out_shows:                                  # working text stays out of the published data
        for e in s["episodes"]:
            e.pop("_notes", None); e.pop("_windows", None)
            write_words(a.out, e)
    when = corpus.get("generated") if a.offline else NOW.isoformat()
    topic_list, outliers = crosstalk.build_topics(corpus, now_iso=when, window_days=TOPIC_WINDOW_DAYS, extras=True,
                                                  ignore=cfg.get("crosstalk", {}).get("ignore", []),
                                                  same=cfg.get("crosstalk", {}).get("same", []))
    by_id = {c["id"]: c for c in corpus["shows"]}
    for s in out_shows:                                  # what each feed offers, for the hosts' checklist
        eps = by_id.get(s["id"], {}).get("episodes", [])
        s["has"] = {"chapters": any(e.get("chapter_source") == "chapters" for e in eps),
                    "timestamps": any(e.get("chapter_source") == "notes" for e in eps),
                    "transcript": any(e.get("windows") for e in eps),
                    "made": any(e.get("made_transcript") for e in s.get("episodes", [])),
                    "live": bool(s.get("live")), "support": bool(s.get("support"))}
    os.makedirs(os.path.join(a.out, "data"), exist_ok=True)
    with open(os.path.join(a.out, "data", "search.json"), "w", encoding="utf-8") as f:
        json.dump(build_search(corpus, out_shows), f, ensure_ascii=False, separators=(",", ":"))
    write_share_pages(a.out, site, topic_list, out_shows)
    n_clip_pages = write_clip_pages(a.out, site, out_shows, offline=bool(a.offline))
    n_show_pages, n_ep_pages = write_show_pages(a.out, site, out_shows, topic_list, offline=bool(a.offline), ignore=cfg.get("crosstalk", {}).get("ignore", []))
    print("  show pages: %d, episode and topic pages: %d" % (n_show_pages, n_ep_pages))
    archive = update_archive(os.path.join(a.out, "data", "archive.json"), topic_list)
    data = {"generated": when if a.offline else NOW.isoformat(), "site": site, "shows": out_shows,
            "topics": topic_list, "outliers": outliers, "archive": archive,
            "now_playing": None if a.no_stream else now_playing(site), "sample": bool(a.sample),
            "headlines": [] if a.offline else read_headlines(cfg),
            "headline_cats": [{"id": c["id"], "name": c.get("name") or c["id"]} for c in (cfg.get("headlines") or {}).get("categories", []) if c.get("id")]}
    os.makedirs(os.path.join(a.out, "data"), exist_ok=True)
    with open(os.path.join(a.out, "data", "headlines.json"), "w", encoding="utf-8") as f:      # what the request line checks a story against
        json.dump(data.get("headlines") or [], f, ensure_ascii=False, separators=(",", ":"))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(a.out, "data", "feed-data.json"), "w", encoding="utf-8") as f:
        f.write(blob)
    with open(os.path.join(a.out, "data", "feed-data.js"), "w", encoding="utf-8") as f:
        f.write("window.SQUELCH_DATA=" + blob.replace("</", "<\\/") + ";\n")
    with open(os.path.join(a.out, "data", "report.json"), "w", encoding="utf-8") as f:
        json.dump({"generated": NOW.isoformat(), "shows": report}, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "crosstalk.xml"), "w", encoding="utf-8") as f:
        f.write(build_feed(site, topic_list, out_shows))
    with open(os.path.join(a.out, "squelch.ics"), "w", encoding="utf-8", newline="") as f:
        f.write(build_ics(out_shows, site))
    good = sum(1 for r in report if r["ok"])
    print("\n%d of %d shows read and shown; the rest are left off the site. %d topics. Report: site/data/report.json" % (good, len(report), len(data["topics"])))
    if good == 0:
        sys.exit("No feeds could be read; leaving exit code 1 so a scheduled run does not publish an empty site.")


if __name__ == "__main__":
    main()
