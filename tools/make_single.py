#!/usr/bin/env python3
"""Packs the site into one HTML file you can drag into a browser."""
import base64, json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "site")
def rd(p, mode="r"):
    with open(os.path.join(S, p), mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()
def uri(p, mime):
    return "data:%s;base64,%s" % (mime, base64.b64encode(rd(p, "rb")).decode())
h = rd("index.html")
eye = uri("assets/eye.svg", "image/svg+xml")
h = h.replace('<link rel="stylesheet" href="assets/style.css">', "<style>\n" + rd("assets/style.css") + "</style>")
h = h.replace('href="assets/eye.svg"', 'href="%s"' % eye).replace('src="assets/eye.svg"', 'src="%s"' % eye)
h = h.replace('src="assets/hero.jpg"', 'src="%s"' % uri("assets/hero.jpg", "image/jpeg"))
h = re.sub(r'<link rel="alternate"[^>]*>\n', "", h)
h = h.replace('href="squelch.ics"', 'href="%s" download="squelch.ics"' % uri("squelch.ics", "text/calendar"))
inline = {}
if os.path.exists(os.path.join(S, "assets", "sample-tone.wav")):
    inline["assets/sample-tone.wav"] = uri("assets/sample-tone.wav", "audio/wav")
js = lambda t: t.replace("</", "<\\/")
h = h.replace('<script src="data/feed-data.js"></script>',
              "<script>window.SQUELCH_INLINE=" + json.dumps(inline) + ";\n" + js(rd("data/feed-data.js")) + "</script>")
h = h.replace('<script src="assets/app.js"></script>', "<script>\n" + js(rd("assets/app.js")) + "</script>")
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "Squelch.html")
open(out, "w", encoding="utf-8").write(h)
print(out, os.path.getsize(out))
