#!/usr/bin/env python3
"""Makes transcripts for shows that don't publish one.

For each show in shows.json it looks at the newest episode. If the feed has no
transcript for it and none has been made before, it downloads the audio, runs
speech-to-text and saves the words with their times into the transcripts
folder. The updater (update.py) then uses those like any published transcript.

Needs:  pip install faster-whisper
Run:    python3 tools/transcribe.py --out transcripts
"""
import argparse, datetime as dt, hashlib, json, os, re, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update as U

MAX_AGE_DAYS = 14          # older episodes no longer feed Crosstalk
MAX_HOURS = 4.5            # skip anything longer than this
MAX_BYTES = 600_000_000


def audio_key(url):
    return hashlib.sha1(url.split("?")[0].encode("utf-8")).hexdigest()[:16]


def download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": U.UA, "Accept": "*/*"})
    got = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_BYTES:
                raise ValueError("audio file is larger than %d MB" % (MAX_BYTES // 1_000_000))
            f.write(chunk)
    return got


def load_audio(path):
    """Decode any audio file to the 16 kHz mono samples the recogniser wants, using ffmpeg."""
    import subprocess
    import numpy as np
    raw = path + ".raw"
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", path, "-ac", "1", "-ar", "16000",
                        "-f", "s16le", raw], check=True)
        return np.fromfile(raw, dtype=np.int16).astype(np.float32) / 32768.0
    finally:
        try: os.remove(raw)
        except OSError: pass


def name_hints(title, notes):
    """Capitalised names from the title and notes, to help the recogniser spell them."""
    seen, out = set(), []
    for m in re.finditer(r"\b[A-Z][A-Za-z0-9'’\-]+(?:\s+[A-Z][A-Za-z0-9'’\-]+){0,3}", (title + ". " + notes)[:4000]):
        w = m.group(0)
        if len(w) > 3 and w.lower() not in seen:
            seen.add(w.lower()); out.append(w)
        if len(out) >= 40:
            break
    # A plain sentence, not a list of Capitalised Terms: the recogniser copies the style it is shown.
    return ("In this episode the hosts talk about " + ", ".join(out) + ".") if out else ""


def jobs_from_feeds(cfg, done, only=None):
    jobs, cutoff = [], U.NOW - dt.timedelta(days=MAX_AGE_DAYS)
    for show in cfg["shows"]:
        if show.get("transcribe") is False or (only and show["id"] not in only):
            continue
        feed, how, _ = U.resolve_feed(show)
        if not feed:
            print("skip  %-28s no feed" % show["name"]); continue
        try:
            root = U.ET.fromstring(U.fetch(feed))
            item = U.newest_first(root.find("channel").findall("item"))[0]
            enc = item.find("enclosure")
            audio = enc.get("url", "") if enc is not None else ""
            title = U.text(item, "title")
            date = U.parse_date(U.text(item, "pubDate"))
            dur = U.seconds(U.text(item, "itunes:duration")) if U.text(item, "itunes:duration") else None
            notes = U.strip_html(U.text(item, "content:encoded") or U.text(item, "description"))
            has_tr = any(t.get("url") for t in item.findall("podcast:transcript", U.NS))
        except Exception as e:
            print("skip  %-28s could not read feed: %s" % (show["name"], e)); continue
        why = None
        if has_tr and not show.get("own_transcript"): why = "publishes its own transcript"
        elif not audio: why = "no audio in feed"
        elif audio_key(audio) in done: why = "already transcribed"
        elif not date or date < cutoff: why = "latest episode is older than %d days" % MAX_AGE_DAYS
        elif dur and dur > MAX_HOURS * 3600: why = "episode longer than %.1f hours" % MAX_HOURS
        if why:
            print("skip  %-28s %s" % (show["name"], why)); continue
        jobs.append({"show": show["id"], "name": show["name"], "audio": audio, "title": title,
                     "date": date.isoformat(), "duration": dur or 0, "hints": name_hints(title, notes)})
    jobs.sort(key=lambda j: j["duration"] or 10 ** 9)          # shortest first, so something lands early
    return jobs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shows", default=os.path.join(U.ROOT, "site", "data", "shows.json"))
    ap.add_argument("--out", default=os.path.join(U.ROOT, "transcripts"))
    ap.add_argument("--model", default="small.en")
    ap.add_argument("--max-episodes", type=int, default=20)
    ap.add_argument("--budget-minutes", type=float, default=300, help="do not start another episode after this long")
    ap.add_argument("--only", default="", help="comma-separated show ids")
    ap.add_argument("--after-each", default="", help="shell command to run after each transcript is saved")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    index_path = os.path.join(a.out, "index.json")
    try:
        index = json.load(open(index_path, encoding="utf-8"))
    except Exception:
        index = {}
    cfg = json.load(open(a.shows, encoding="utf-8"))
    jobs = jobs_from_feeds(cfg, index, only=[x for x in a.only.split(",") if x])[:a.max_episodes]
    print("\n%d episode(s) to transcribe: %s\n" % (len(jobs), ", ".join(j["name"] for j in jobs)))
    if not jobs:
        return

    from faster_whisper import WhisperModel
    t0 = time.time()
    model = WhisperModel(a.model, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 2)
    print("model %s loaded in %.0fs on %d cores" % (a.model, time.time() - t0, os.cpu_count() or 0))

    for j in jobs:
        if (time.time() - t0) / 60 > a.budget_minutes:
            print("time budget reached; the rest wait for the next run"); break
        started = time.time()
        tmp = tempfile.NamedTemporaryFile(suffix=".audio", delete=False).name
        try:
            size = download(j["audio"], tmp)
            samples = load_audio(tmp)
            kw = dict(language="en", beam_size=1, vad_filter=True, condition_on_previous_text=False)
            try:
                segs, info = model.transcribe(samples, hotwords=j["hints"] or None, **kw)
            except TypeError:                                  # older library without hotwords
                segs, info = model.transcribe(samples, initial_prompt=j["hints"] or None, **kw)
            rows = [[round(s.start, 1), s.text.strip()] for s in segs if s.text.strip()]
            took, length = time.time() - started, float(getattr(info, "duration", 0) or j["duration"] or 0)
            key = audio_key(j["audio"])
            os.makedirs(os.path.join(a.out, j["show"]), exist_ok=True)
            rel = "%s/%s.json" % (j["show"], key)
            with open(os.path.join(a.out, rel), "w", encoding="utf-8") as f:
                json.dump({"show": j["show"], "title": j["title"], "date": j["date"], "audio": j["audio"],
                           "model": a.model, "made": dt.datetime.now(dt.timezone.utc).isoformat(), "segments": rows},
                          f, ensure_ascii=False, separators=(",", ":"))
            index[key] = {"file": rel, "show": j["show"], "title": j["title"], "date": j["date"]}
            with open(index_path, "w", encoding="utf-8") as f:
                json.dump(index, f, ensure_ascii=False, indent=0)
            print("done  %-28s %5.0f min of audio in %4.1f min (%.1fx real time), %d lines, %d MB | %s" % (
                j["name"], length / 60, took / 60, (length / took) if took else 0, len(rows), size // 1_000_000,
                " ".join(r[1] for r in rows[40:43])[:160]))
            if a.after_each:
                os.system(a.after_each)
        except Exception as e:
            print("FAIL  %-28s %s" % (j["name"], e))
        finally:
            try: os.remove(tmp)
            except OSError: pass
        sys.stdout.flush()


if __name__ == "__main__":
    main()
