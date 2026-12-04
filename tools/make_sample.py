#!/usr/bin/env python3
"""Builds made-up feeds for every show and runs the updater on them, so the
site can be previewed (and the updater tested) without touching the network."""
import datetime as dt, email.utils, json, math, os, struct, subprocess, sys, wave
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FX = os.path.join(ROOT, "tools", "fixtures")
os.makedirs(FX, exist_ok=True)
now = dt.datetime.now(dt.timezone.utc)

# a one-minute test tone so the player has something to play
tone = os.path.join(ROOT, "site", "assets", "sample-tone.wav")
with wave.open(tone, "wb") as w:
    w.setnchannels(1); w.setsampwidth(1); w.setframerate(8000)
    w.writeframes(bytes(int(128 + 40 * math.sin(2 * math.pi * (330 + 110 * (i // 120000)) * i / 8000)) for i in range(8000 * 60)))

TOPICS = ["AI vs. encryption", "The FAA outage", "Nvidia on the Hill", "Iran war funding", "The AR-15 case",
          "El Nino winter", "Shadow fleet tanker", "Rubik's Cube robot"]
cfg = json.load(open(os.path.join(ROOT, "site", "data", "shows.json"), encoding="utf-8"))
for n, show in enumerate(cfg["shows"]):
    items = ""
    for e in range(4):
        d = now - dt.timedelta(days=e * 7 + (n % 6), hours=n)
        chap = ""
        if n % 3 != 2 and e < 2:                      # two thirds of shows publish chapters
            picks = [TOPICS[(n + e + k * 3) % len(TOPICS)] for k in range(3)]
            cj = {"version": "1.2.0", "chapters": [{"startTime": 0, "title": "Intro"}] +
                  [{"startTime": 15 * (k + 1), "title": "[sample] " + t} for k, t in enumerate(picks)]}
            cp = os.path.join(FX, "%s-%d.chapters.json" % (show["id"], e))
            json.dump(cj, open(cp, "w"))
            chap = '<podcast:chapters url="%s" type="application/json+chapters"/>' % cp
        tr = ""
        if n % 3 == 2 and e < 2:                      # the rest publish a transcript instead
            said = [TOPICS[(n + e + k * 2) % len(TOPICS)] for k in range(2)]
            lines = ["WEBVTT", ""]
            for c in range(12):
                topic = said[0] if c < 6 else said[1]
                lines += ["00:00:%02d.000 --> 00:00:%02d.000" % (c * 5, c * 5 + 5),
                          "<v Host>So here is the thing about %s, and why %s matters this week." % (topic, topic), ""]
            tp = os.path.join(FX, "%s-%d.vtt" % (show["id"], e))
            open(tp, "w").write("\n".join(lines))
            tr = '<podcast:transcript url="%s" type="text/vtt"/>' % tp
        chap += tr
        items += """<item><title>[sample episode %d] %s</title><pubDate>%s</pubDate>
<enclosure url="assets/sample-tone.wav?show=%s" type="audio/wav" length="480044"/><itunes:duration>1:00</itunes:duration>
<link>https://example.com/%s/%d</link><description><![CDATA[<p>Made-up episode for the preview. <a href="https://example.com/story-%d">A story</a></p>]]></description>%s</item>
""" % (300 - e, show["name"].replace("&", "&amp;"), email.utils.format_datetime(d), show["id"], show["id"], e, (n + e) % 5, chap)
    live = ""
    if n == 0:
        st = now + dt.timedelta(days=2)
        live = '<podcast:liveItem status="pending" start="%s" end="%s"><title>[sample] Special live episode</title><link>https://example.com/live</link></podcast:liveItem>' % (
            st.isoformat(), (st + dt.timedelta(hours=2)).isoformat())
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:podcast="https://podcastindex.org/namespace/1.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>%s</title><link>https://example.com/%s</link>
<podcast:funding url="https://example.com/%s/donate">Support the show</podcast:funding>%s
%s</channel></rss>""" % (show["name"].replace("&", "&amp;"), show["id"], show["id"], live, items)
    fp = os.path.join(FX, show["id"] + ".xml")
    open(fp, "w", encoding="utf-8").write(xml)
    show["feed"] = fp
sp = os.path.join(FX, "shows.sample.json")
json.dump(cfg, open(sp, "w", encoding="utf-8"))
sys.exit(subprocess.call([sys.executable, os.path.join(ROOT, "tools", "update.py"), "--shows", sp, "--no-lookup", "--no-stream", "--sample"]))
