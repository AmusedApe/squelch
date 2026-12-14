#!/usr/bin/env python3
"""Makes the picture X and other apps show when someone shares a clip: a 1200x630 card built from artwork.
Each show gets one from its own artwork (site/cards/<show id>.jpg). Each recent episode that has artwork of its own
gets one too (site/cards/<show id>-<episode key>.jpg); a clip from an episode without one uses the show's card.

Needs:  pip install pillow
Run:    python3 tools/cards.py feed-data.json            (the data file the updater writes)
        python3 tools/cards.py feed-data.json --only unrelenting
        python3 tools/cards.py feed-data.json --new-only         (only draw what is missing; what the hourly run does)
"""
import argparse, io, json, os, sys, urllib.request
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
W, H = 1200, 630
EPISODES = 5            # how many of a show's newest episodes get a card of their own
K, WHT, Y, G = (10, 10, 10), (245, 245, 240), (223, 239, 23), (180, 180, 174)
font = lambda name, size: ImageFont.truetype(os.path.join(HERE, "fonts", name), size)


def fetch_art(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (squelch.guide card maker)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        data = r.read(40_000_000)
    return Image.open(io.BytesIO(data)).convert("RGB")


def initials_art(name):
    """A stand-in when a show has no artwork we can load."""
    im = Image.new("RGB", (H, H), (20, 20, 20))
    d = ImageDraw.Draw(im)
    letters = "".join(w[0] for w in name.split()[:3]).upper() or "?"
    f = font("SpaceGrotesk-Bold.ttf", 220)
    box = d.textbbox((0, 0), letters, font=f)
    d.text(((H - box[2] + box[0]) / 2 - box[0], (H - box[3] + box[1]) / 2 - box[1]), letters, font=f, fill=WHT)
    return im


def wrap(d, text, f, width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if d.textlength(trial, font=f) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    return lines + ([cur] if cur else [])


def spaced(d, xy, text, f, fill, gap):
    """Text with wider letter spacing, as on the site's small labels."""
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += d.textlength(ch, font=f) + gap
    return x


def make_card(art, show_name):
    im = Image.new("RGB", (W, H), K)
    im.paste(ImageOps.fit(art, (H, H), Image.LANCZOS, centering=(0.5, 0.5)), (0, 0))
    d = ImageDraw.Draw(im)

    # a play button on the artwork: this is something to listen to
    cx, cy, r = H - 96, H - 96, 58                     # bottom right of the artwork, clear of faces and logos
    d.ellipse((cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6), fill=K)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=Y)
    d.polygon([(cx - 18, cy - 28), (cx - 18, cy + 28), (cx + 31, cy)], fill=K)

    x0, pad = H, 48
    left, right = x0 + pad, W - pad
    d.line((x0, 0, x0, H), fill=Y, width=4)

    # top: the label
    spaced(d, (left, 52), "CLIP", font("JetBrainsMono-Bold.ttf", 30), Y, 6)

    # middle: the show's name, as large as fits in four lines
    for size in (92, 80, 70, 62, 54, 48, 42):
        f = font("SpaceGrotesk-Bold.ttf", size)
        lines = wrap(d, show_name, f, right - left)
        if len(lines) <= 4 and all(d.textlength(l, font=f) <= right - left for l in lines) and len(lines) * size * 1.02 <= 300:
            break
    y = 118
    for l in lines:
        d.text((left, y), l, font=f, fill=WHT)
        y += int(size * 1.02)
    spaced(d, (left, y + 30), "hear the moment", font("JetBrainsMono-Regular.ttf", 24), G, 2)

    # bottom: who it's from
    by = H - 52 - 54
    e = 44                                              # the eye mark
    d.ellipse((left, by + 4, left + e, by + 4 + e), fill=Y)
    d.pieslice((left, by + 4, left + e, by + 4 + e), 64, 116, fill=K)
    d.ellipse((left + e / 2 - 6, by + 4 + e / 2 - 6, left + e / 2 + 6, by + 4 + e / 2 + 6), fill=K)
    d.text((left + e + 14, by - 4), "squelch", font=font("SpaceGrotesk-Bold.ttf", 46), fill=WHT)
    tag, tf = "squelch.guide", font("JetBrainsMono-Bold.ttf", 22)
    tw = d.textlength(tag, font=tf)
    d.rectangle((right - tw - 24, by + 8, right, by + 46), fill=Y)
    d.text((right - tw - 12, by + 13), tag, font=tf, fill=K)
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", help="feed-data.json from the updater")
    ap.add_argument("--out", default=os.path.join(ROOT, "site", "cards"))
    ap.add_argument("--only", default="")
    ap.add_argument("--new-only", action="store_true", help="leave cards that already exist alone")
    a = ap.parse_args()
    sys.path.insert(0, HERE)
    from update import clip_key
    os.makedirs(a.out, exist_ok=True)
    shows = json.load(open(a.data, encoding="utf-8"))["shows"]
    only = [x for x in a.only.split(",") if x]
    made, wanted = 0, set()
    for s in shows:
        if only and s["id"] not in only:
            continue
        # recent episodes with artwork of their own
        for ep in (s.get("episodes") or [])[:EPISODES]:
            img = ep.get("image")
            if not img or img == s.get("image") or not ep.get("audio"):
                continue
            name = "%s-%s.jpg" % (s["id"], clip_key(ep["audio"])); wanted.add(name)
            if os.path.exists(os.path.join(a.out, name)):
                continue
            try:
                make_card(fetch_art(img), s["name"]).save(os.path.join(a.out, name), quality=82, optimize=True, progressive=True)
                made += 1
                print("card  %s: %s" % (s["name"], (ep.get("title") or "")[:60]))
            except Exception as e:
                wanted.discard(name)
                print("no episode artwork for %s: %s (%s)" % (s["name"], (ep.get("title") or "")[:50], e))
        if a.new_only and os.path.exists(os.path.join(a.out, s["id"] + ".jpg")):
            continue
        try:
            art = fetch_art(s["image"]) if s.get("image") else initials_art(s["name"])
        except Exception as e:
            print("no artwork for %-28s (%s): using initials" % (s["name"], e))
            art = initials_art(s["name"])
        make_card(art, s["name"]).save(os.path.join(a.out, s["id"] + ".jpg"), quality=88, optimize=True, progressive=True)
        made += 1
        print("card  %s" % s["name"])
    if not only:                                         # episode cards for episodes that have dropped off the recent list
        ids = {s["id"] + ".jpg" for s in shows}
        for f in sorted(os.listdir(a.out)):
            if f.endswith(".jpg") and f not in ids and f not in wanted:
                os.remove(os.path.join(a.out, f)); print("gone  %s" % f)
    print("%d card(s) drawn in %s" % (made, a.out))


if __name__ == "__main__":
    main()
