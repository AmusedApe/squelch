#!/usr/bin/env python3
"""Which news sites do the listed shows link to in their notes?

Reads each show's feed (about four months back), pulls every link out of the episode notes, and counts the sites
linked to: by how many shows, in how many episodes. Writes candidates/sources.md for a person to review.

A link is not an endorsement: hosts often cite a source to argue with it or laugh at it. The count says what the
shows talk about, not what they trust. The lean column is a rough guide (AllSides' published ratings where one is
known), for review, not a verdict.
"""
import collections, concurrent.futures as cf, datetime as dt, html, json, os, re, sys
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update as U

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAYS, MAX_EPS = 120, 40
TWO_PART = {"co.uk", "com.au", "co.nz", "org.uk", "gov.uk", "co.jp", "com.br", "co.za", "ac.uk", "gc.ca", "gov.au", "co.il", "com.mx"}

# Not news: the plumbing of podcasting, shops, shorteners and social profile links.
SKIP = re.compile(r"(podcastindex|apple\.com|spotify|podhome|buzzsprout|libsyn|anchor\.fm|rss\.com|podbean|captivate|transistor|simplecast|megaphone|"
                  r"patreon|paypal|buymeacoffee|ko-fi|getalby|fountain\.fm|strike\.me|venmo|cash\.app|stripe|donorbox|value4value|podverse|truefans|"
                  r"amazon\.|amzn\.|ebay|etsy|teespring|bandcamp|soundcloud|discord|t\.me|telegram|linktr\.ee|mailchi|substack\.com/subscribe|"
                  r"noagendasocial|mastodon|podcasting20|w3\.org|schema\.org|gravatar|wp\.com|cloudfront|googleusercontent|gstatic|"
                  r"creativecommons|archive\.org/download|op3\.dev|podtrac|chtbl|voidzero|squelch\.guide|icecast|shoutcast)", re.I)
SOCIAL = {"x.com": "social", "twitter.com": "social", "facebook.com": "social", "instagram.com": "social", "tiktok.com": "social", "reddit.com": "social",
          "threads.net": "social", "bsky.app": "social", "truthsocial.com": "social", "gab.com": "social",
          "youtube.com": "video", "youtu.be": "video", "rumble.com": "video", "bitchute.com": "video", "odysee.com": "video", "vimeo.com": "video",
          "bit.ly": "short link", "t.co": "short link", "tinyurl.com": "short link", "ow.ly": "short link", "buff.ly": "short link", "archive.ph": "archive", "archive.is": "archive", "archive.org": "archive"}

# site -> (kind, lean). Lean follows AllSides' published ratings where one is known; blank means not rated here.
KNOWN = {
 "reuters.com": ("wire", "Center"), "apnews.com": ("wire", "Lean Left"), "upi.com": ("wire", "Center"), "afp.com": ("wire", "Center"),
 "bbc.com": ("mainstream, UK", "Center"), "bbc.co.uk": ("mainstream, UK", "Center"), "theguardian.com": ("mainstream, UK", "Left"), "telegraph.co.uk": ("mainstream, UK", "Lean Right"),
 "dailymail.co.uk": ("tabloid, UK", "Right"), "independent.co.uk": ("mainstream, UK", "Lean Left"), "thetimes.co.uk": ("mainstream, UK", "Center"), "ft.com": ("business", "Center"),
 "nytimes.com": ("mainstream", "Lean Left"), "washingtonpost.com": ("mainstream", "Lean Left"), "wsj.com": ("mainstream", "Center"), "usatoday.com": ("mainstream", "Lean Left"),
 "cnn.com": ("mainstream", "Lean Left"), "nbcnews.com": ("mainstream", "Lean Left"), "abcnews.go.com": ("mainstream", "Lean Left"), "go.com": ("mainstream", "Lean Left"), "cbsnews.com": ("mainstream", "Lean Left"),
 "msnbc.com": ("mainstream", "Left"), "ms.now": ("mainstream", "Left"), "foxnews.com": ("mainstream", "Right"), "foxbusiness.com": ("mainstream", "Lean Right"), "npr.org": ("mainstream", "Lean Left"), "pbs.org": ("mainstream", "Lean Left"),
 "politico.com": ("mainstream", "Lean Left"), "thehill.com": ("mainstream", "Center"), "axios.com": ("mainstream", "Lean Left"), "bloomberg.com": ("business", "Lean Left"), "cnbc.com": ("business", "Center"),
 "forbes.com": ("business", "Center"), "businessinsider.com": ("business", "Lean Left"), "fortune.com": ("business", "Center"), "marketwatch.com": ("business", "Center"), "newsweek.com": ("mainstream", "Center"),
 "time.com": ("mainstream", "Lean Left"), "theatlantic.com": ("magazine", "Left"), "newyorker.com": ("magazine", "Left"), "vox.com": ("magazine", "Left"), "slate.com": ("magazine", "Left"),
 "huffpost.com": ("mainstream", "Left"), "thedailybeast.com": ("mainstream", "Left"), "motherjones.com": ("magazine", "Left"), "jacobin.com": ("magazine", "Left"), "thenation.com": ("magazine", "Left"),
 "rollingstone.com": ("magazine", "Left"), "vanityfair.com": ("magazine", "Left"), "salon.com": ("magazine", "Left"), "rawstory.com": ("partisan", "Left"), "commondreams.org": ("partisan", "Left"),
 "nypost.com": ("tabloid", "Lean Right"), "washingtonexaminer.com": ("partisan", "Lean Right"), "washingtontimes.com": ("partisan", "Lean Right"), "nationalreview.com": ("magazine", "Right"),
 "dailywire.com": ("partisan", "Right"), "breitbart.com": ("partisan", "Right"), "thefederalist.com": ("partisan", "Right"), "dailycaller.com": ("partisan", "Right"), "theblaze.com": ("partisan", "Right"),
 "newsmax.com": ("partisan", "Right"), "oann.com": ("partisan", "Right"), "townhall.com": ("partisan", "Right"), "thegatewaypundit.com": ("partisan", "Right"), "infowars.com": ("partisan", "Right"),
 "theepochtimes.com": ("partisan", "Lean Right"), "justthenews.com": ("independent", "Lean Right"), "zerohedge.com": ("independent", "Lean Right"), "thefp.com": ("independent", "Lean Right"),
 "reason.com": ("independent", "Center"), "racket.news": ("independent", ""), "public.news": ("independent", ""), "unherd.com": ("independent", "Lean Right"), "spiked-online.com": ("independent", "Lean Right"),
 "theintercept.com": ("independent", "Left"), "dropsitenews.com": ("independent", ""), "thegrayzone.com": ("independent", "Left"), "consortiumnews.com": ("independent", "Left"), "mintpressnews.com": ("independent", "Left"),
 "propublica.org": ("independent", "Lean Left"), "semafor.com": ("mainstream", "Lean Left"), "straightarrownews.com": ("independent", "Center"), "newsnationnow.com": ("mainstream", "Center"), "allsides.com": ("independent", "Center"),
 "citizenfreepress.com": ("link list", "Right"), "drudgereport.com": ("link list", "Lean Right"), "memeorandum.com": ("link list", ""), "realclearpolitics.com": ("link list", "Lean Right"),
 "aljazeera.com": ("mainstream, abroad", "Lean Left"), "rt.com": ("state media, Russia", ""), "sputnikglobe.com": ("state media, Russia", ""), "dw.com": ("state-funded, Germany", "Center"), "france24.com": ("state-funded, France", "Center"),
 "cbc.ca": ("state-funded, Canada", "Lean Left"), "globalnews.ca": ("mainstream, abroad", ""), "abc.net.au": ("state-funded, Australia", ""), "scmp.com": ("mainstream, abroad", "Center"), "timesofisrael.com": ("mainstream, abroad", "Center"),
 "jpost.com": ("mainstream, abroad", "Lean Right"), "middleeasteye.net": ("mainstream, abroad", ""), "politico.eu": ("mainstream, abroad", "Lean Left"), "euronews.com": ("mainstream, abroad", "Center"), "nhk.or.jp": ("state-funded, Japan", ""),
 "techdirt.com": ("tech", ""), "reclaimthenet.org": ("tech", ""), "arstechnica.com": ("tech", "Lean Left"), "theverge.com": ("tech", "Lean Left"), "wired.com": ("tech", "Lean Left"), "techcrunch.com": ("tech", "Center"),
 "theregister.com": ("tech", ""), "404media.co": ("tech", ""), "engadget.com": ("tech", ""), "gizmodo.com": ("tech", "Lean Left"), "futurism.com": ("tech", ""), "ycombinator.com": ("tech", ""), "torrentfreak.com": ("tech", ""),
 "coindesk.com": ("money", ""), "cointelegraph.com": ("money", ""), "bitcoinmagazine.com": ("money", ""), "wolfstreet.com": ("money", ""),
 "tmz.com": ("tabloid", ""), "pagesix.com": ("tabloid", ""), "variety.com": ("trade", "Lean Left"), "deadline.com": ("trade", ""), "hollywoodreporter.com": ("trade", "Lean Left"),
 "theonion.com": ("satire", ""), "babylonbee.com": ("satire", "Right"),
 "wikipedia.org": ("reference", ""), "nih.gov": ("primary source", ""), "cdc.gov": ("primary source", ""), "whitehouse.gov": ("primary source", ""), "congress.gov": ("primary source", ""),
 "justice.gov": ("primary source", ""), "supremecourt.gov": ("primary source", ""), "courtlistener.com": ("primary source", ""), "federalregister.gov": ("primary source", ""), "c-span.org": ("primary source", "Center"),
 "nature.com": ("journal", ""), "sciencedirect.com": ("journal", ""), "thelancet.com": ("journal", ""), "ssrn.com": ("journal", ""), "arxiv.org": ("journal", ""),
}


def site_of(url):
    m = re.match(r"https?://([^/\s\"'<>?#]+)", url, re.I)
    if not m:
        return ""
    host = m.group(1).lower().split("@")[-1].split(":")[0].strip(".")
    host = re.sub(r"^(www\d?|m|mobile|amp|edition|news|uk|us)\.", "", host)
    parts = host.split(".")
    if len(parts) < 2 or not re.match(r"^[a-z0-9.-]+$", host):
        return ""
    if host in KNOWN or host in SOCIAL:
        return host
    tail = ".".join(parts[-2:])
    return ".".join(parts[-3:]) if tail in TWO_PART and len(parts) >= 3 else tail


def links_of(show):
    """(show id, {site: episodes it was linked in}, total links, episodes read) for one show."""
    out, total, eps = collections.Counter(), 0, 0
    try:
        root = ET.fromstring(U.fetch(show["feed"]))
    except Exception as e:
        return show["id"], out, 0, 0, str(e)[:80]
    own = {site_of(u) for u in (show.get("website") or "", show.get("feed") or "", show.get("support") or "") if u}
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAYS)
    for it in root.iter("item"):
        if eps >= MAX_EPS:
            break
        d = U.parse_date(U.text(it, "pubDate")) if hasattr(U, "parse_date") else None
        if d and d < cutoff:
            continue
        eps += 1
        body = " ".join(x for x in (U.text(it, "content:encoded"), U.text(it, "description"), U.text(it, "itunes:summary")) if x)
        seen = set()
        for u in re.findall(r"https?://[^\s\"'<>)\]]+", html.unescape(body)):
            if SKIP.search(u):
                continue
            s = site_of(u)
            if not s or s in own:
                continue
            total += 1
            seen.add(s)
        for s in seen:
            out[s] += 1
    return show["id"], out, total, eps, ""


def main():
    data = json.load(open(sys.argv[1]))                 # the site's own latest data: the shows that are on the site, with their feeds
    shows = [s for s in data["shows"] if s.get("feed")]
    with cf.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(links_of, shows))
    names = {s["id"]: s["name"] for s in shows}
    by_site = collections.defaultdict(dict)
    for sid, counts, total, eps, err in res:
        for site, n in counts.items():
            by_site[site][sid] = n
    rows = sorted(by_site.items(), key=lambda kv: (-len(kv[1]), -sum(kv[1].values()), kv[0]))
    L = ["# Sites the shows link to", "",
         "Read from each listed show's episode notes, about the last %d days. Built %s." % (DAYS, dt.datetime.now(dt.timezone.utc).strftime("%-d %b %Y")), "",
         "**A link is not an endorsement.** Hosts often cite a source to argue with it or to laugh at it. This shows what the shows talk about, not what they trust.",
         "Lean is a rough guide for review (AllSides' ratings where one is known). Blank means not rated here.", "",
         "## Shows read", "", "| Show | Episodes read | Links to outside sites |", "|---|---|---|"]
    for sid, counts, total, eps, err in sorted(res, key=lambda r: -r[2]):
        L.append("| %s | %d | %s |" % (names[sid], eps, ("could not read: " + err) if err else total))
    def table(title, pick, limit):
        L.extend(["", "## " + title, "", "| Site | Kind | Lean | Shows | Episodes | Which shows |", "|---|---|---|---|---|---|"])
        n = 0
        for site, shows_ in rows:
            kind, lean = KNOWN.get(site, (SOCIAL.get(site, ""), ""))
            if not pick(site, kind):
                continue
            L.append("| %s | %s | %s | %d | %d | %s |" % (site, kind, lean, len(shows_), sum(shows_.values()),
                                                         ", ".join("%s (%d)" % (names[k], v) for k, v in sorted(shows_.items(), key=lambda kv: -kv[1])[:6])))
            n += 1
            if n >= limit:
                break
        if not n:
            L.append("| none found | | | | | |")
    table("News and commentary sites", lambda s, k: s not in SOCIAL and k not in ("reference", "primary source", "journal"), 90)
    table("Primary sources, journals and reference", lambda s, k: k in ("reference", "primary source", "journal") or s.endswith(".gov") or s.endswith(".edu"), 30)
    table("Social, video, archives and short links", lambda s, k: s in SOCIAL, 30)
    os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
    with open(os.path.join(ROOT, "candidates", "sources.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("sites found:", len(rows), "| shows with links:", sum(1 for r in res if r[2]))


if __name__ == "__main__":
    main()
