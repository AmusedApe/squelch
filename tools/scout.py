#!/usr/bin/env python3
"""Finds shows worth a look for Squelch, from the Podcast Index's public list of every podcast.

Narrows by what the list itself says (English, news/politics/commentary, published in the last 30 days, a real back
catalogue, not on ad-network hosting), then reads the most popular of those feeds and keeps the ones that carry a
value-for-value tag, are still active and show no signs of advertising. Writes candidates/scout.md.
It finds candidates. It does not judge them.

Run:  python3 tools/scout.py /path/to/podcastindex_feeds.db
"""
import concurrent.futures as cf, json, os, sqlite3, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update as U
import vet as V

WANT = ("news", "politics", "government", "commentary", "daily", "society", "culture", "technology", "history", "documentary")
CORE = ("news", "politics", "government", "commentary", "technology", "business", "society", "culture", "documentary")
READ = 12000         # how many feeds to open
KEEP = 80            # how many to list


def main(db):
    con = sqlite3.connect(db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(podcasts)")]
    print("columns:", ", ".join(cols))
    cats = [c for c in cols if c.startswith("category")]
    since = int(time.time()) - 30 * 86400
    q = "SELECT url, title, popularityScore, episodeCount, %s FROM podcasts WHERE dead=0 AND (lower(language) IN ('en', 'en-us', 'en_us')) " \
        "AND newestItemPubdate > ? AND episodeCount >= 20 ORDER BY popularityScore DESC, episodeCount DESC" % ", ".join(cats)
    rows = []
    for r in con.execute(q, (since,)):
        url, title, pop, n = r[0], r[1], r[2], r[3]
        cs = [(c or "").lower() for c in r[4:]]
        if not any(c in CORE for c in cs):
            continue
        if any(h in (url or "").lower() for h in V.AD_HOSTS + ("megaphone", "art19", "simplecast", "iheart", "spreaker", "anchor.fm", "audioboom", "npr.org", "nytimes", "foxnews", "cnn.com", "bbc")):
            continue
        rows.append({"name": title, "feed": url, "pop": pop, "cats": [c for c in cs if c]})
    print("on the list after narrowing:", len(rows))
    rows = rows[:READ]
    on_site = {U.norm(s["name"]) for s in json.load(open(os.path.join(U.ROOT, "site", "data", "shows.json"), encoding="utf-8"))["shows"]}

    def one(c):
        try:
            r = V.check(c)
        except Exception as e:
            return None
        r["pop"], r["cats"] = c["pop"], c["cats"]
        return r
    with cf.ThreadPoolExecutor(48) as ex:
        got = [r for r in ex.map(one, rows) if r and not r.get("problem")]
    print("feeds read:", len(got))
    v4v = [r for r in got if r["value_tag"]]
    print("with a value-for-value tag:", len(v4v))
    cfg = json.load(open(os.path.join(V.HERE, "candidates.json"), encoding="utf-8"))
    passed = {U.norm(x.split(" (")[0]) for x in cfg.get("passed_on", [])}
    seen = lambda r: U.norm(r["title"] or r["name"]) in on_site or U.norm(r["title"] or r["name"]) in passed
    good = [r for r in v4v if r["status"] == "active" and not r["ad_signs"] and not seen(r)]
    good.sort(key=lambda r: (-(r["pop"] or 0), r["days_since"] or 99))
    lines = ["# Scouting report", "",
             "Made %s from the Podcast Index's public list. %d US-English shows (news, politics, tech, money, culture) that published in the last 30 days were opened; %d carry a value-for-value tag; %d of those are active and show no signs of ads." % (
                 U.NOW.strftime("%-d %B %Y"), len(got), len(v4v), len(good)), "",
             "| Show | Last episode | Usual gap | Episodes | Chapters | Transcripts | Categories |", "|---|---|---|---|---|---|---|"]
    for r in good[:KEEP]:
        lines.append("| %s | %s | %s days | %d | %s | %s | %s |" % ((r["title"] or r["name"]).replace("|", "/"), r["last"], r["every_days"], r["episodes"],
                     "yes" if r["chapters"] else "no", "yes" if r["transcripts"] else "no", ", ".join(r["cats"][:4])))
    lines += ["", "## Details", ""]
    for r in good[:KEEP]:
        lines += ["### %s" % (r["title"] or r["name"]), "", "- Feed: %s" % r["feed"], "- In its own words: %s" % (r["about"] or "(none)"),
                  "- Latest: %s" % r["latest_title"], "- Funding link: %s" % (r["funding_link"] or "none"), ""]
    os.makedirs(V.HERE, exist_ok=True)
    open(os.path.join(V.HERE, "scout.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines[:4]))


if __name__ == "__main__":
    main(sys.argv[1])
