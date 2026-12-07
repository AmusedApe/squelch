#!/usr/bin/env python3
"""Checks shows being considered for Squelch against facts their feeds can prove, and writes a report.

For each candidate in candidates/candidates.json it finds the feed, reads it, and reports:
  - is it still publishing (when the last episode came out, how often, how many lately)
  - does it take listener support in the feed (value-for-value or a funding link)
  - does it publish chapters or transcripts (what makes a show useful in Trending topics and Deep cuts)
  - signs of advertising (ad-insertion hosting, sponsor wording in recent notes)
It decides nothing about taste or subject. That stays a human call.

Run:  python3 tools/vet.py            (writes candidates/report.md)
"""
import datetime as dt, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update as U

HERE = os.path.join(U.ROOT, "candidates")
AD_HOSTS = ("megaphone.fm", "art19.com", "acast.com", "omny.fm", "omnycontent.com", "simplecastaudio.com", "libsyn.com/ads",
            "pdst.fm", "podsights", "claritaspod", "arttrk.com", "podscribe", "adswizz", "spotify.com/ads", "audioboom.com",
            "podtrac.com/pts/redirect", "tritondigital", "wondery", "iheart")
AD_WORDS = re.compile(r"\b(sponsored by|our sponsors?|promo code|use code|brought to you by|advertis\w+|go to \S+\.com/\w+)\b", re.I)


def active(days_since, every, n30, n120):
    """Still publishing? A weekly show can miss a couple of weeks; a monthly one gets longer. Nobody gets more than 75 days."""
    if days_since is None:
        return "no episodes"
    allowed = min(75, max(30, 2.5 * (every or 14)))
    if days_since <= allowed and n120 >= 3:
        return "active"
    if days_since <= 120:
        return "slowing"
    return "dormant"


def check(c):
    out = {"name": c["name"]}
    feed, how, extra = U.resolve_feed(c)
    if not feed:
        out["problem"] = "no feed found (%s)" % how
        return out
    out["feed"], out["found_by"] = feed, how
    try:
        root = U.ET.fromstring(U.fetch(feed))
        ch = root.find("channel")
    except Exception as e:
        out["problem"] = "feed could not be read: %s" % e
        return out
    out["title"] = U.text(ch, "title")
    out["about"] = U.strip_html(U.text(ch, "description"))[:220]
    items = U.newest_first(ch.findall("item"))
    dates = [d for d in (U.parse_date(U.text(i, "pubDate")) for i in items) if d]
    cad = U.cadence(dates) or {}
    out["episodes"] = len(items)
    out["last"] = (cad.get("last") or "")[:10]
    out["days_since"] = cad.get("days_since")
    out["every_days"] = cad.get("every_days")
    out["last_30"] = sum(1 for d in dates if (U.NOW - d).days <= 30)
    out["last_120"] = sum(1 for d in dates if (U.NOW - d).days <= 120)
    out["status"] = active(out["days_since"], out["every_days"], out["last_30"], out["last_120"])
    out["value_tag"] = ch.find("podcast:value", U.NS) is not None or any(i.find("podcast:value", U.NS) is not None for i in items[:3])
    fund = [f.get("url") for f in ch.findall("podcast:funding", U.NS) if f.get("url")]
    out["funding_link"] = fund[0] if fund else ""
    recent = items[:5]
    out["chapters"] = any(i.find("podcast:chapters", U.NS) is not None for i in recent)
    out["transcripts"] = any(i.find("podcast:transcript", U.NS) is not None for i in recent)
    audio = [(i.find("enclosure").get("url", "") if i.find("enclosure") is not None else "") for i in recent]
    hosts = sorted({h for a in audio for h in AD_HOSTS if h in a.lower()})
    notes = " ".join(U.strip_html(U.text(i, "content:encoded") or U.text(i, "description")) for i in recent)
    words = sorted({m.group(1).lower() for m in AD_WORDS.finditer(notes)})[:4]
    out["ad_signs"] = (["hosting that can insert ads: " + ", ".join(hosts)] if hosts else []) + (["notes say: " + ", ".join(words)] if words else [])
    out["latest_title"] = U.text(items[0], "title") if items else ""
    return out


def main():
    cfg = json.load(open(os.path.join(HERE, "candidates.json"), encoding="utf-8"))
    on_site = {U.norm(s["name"]) for s in json.load(open(os.path.join(U.ROOT, "site", "data", "shows.json"), encoding="utf-8"))["shows"]}
    rows = [check(c) for c in cfg["candidates"] if U.norm(c["name"]) not in on_site]
    order = {"active": 0, "slowing": 1, "dormant": 2}
    rows.sort(key=lambda r: (order.get(r.get("status"), 3), r.get("days_since") or 9999))
    yes = lambda b: "yes" if b else "no"
    lines = ["# Candidate shows", "",
             "Checked %s. This report covers only what a feed can prove. Whether a show belongs on Squelch is your call." % U.NOW.strftime("%-d %B %Y"), "",
             "A show counts as **active** when its last episode is recent for how often it publishes (never more than 75 days ago) and it has put out at least three episodes in the last four months.", "",
             "| Show | Status | Last episode | Usual gap | Last 30 days | Listener support in feed | Chapters | Transcripts | Signs of ads |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r.get("problem"):
            lines.append("| %s | %s | | | | | | | |" % (r["name"], r["problem"]))
            continue
        support = "V4V tag" if r["value_tag"] else ("funding link" if r["funding_link"] else "none found")
        lines.append("| %s | **%s** | %s (%s days ago) | %s | %d | %s | %s | %s | %s |" % (
            r["title"] or r["name"], r["status"], r["last"], round(r["days_since"]) if r["days_since"] is not None else "?",
            ("%s days" % r["every_days"]) if r["every_days"] else "?", r["last_30"], support, yes(r["chapters"]), yes(r["transcripts"]),
            "; ".join(r["ad_signs"]) or "none found"))
    lines += ["", "## Details", ""]
    for r in rows:
        if r.get("problem"):
            continue
        lines += ["### %s" % (r["title"] or r["name"]), "",
                  "- Asked for as: %s (feed found by %s)" % (r["name"], r["found_by"].replace("_", " ")),
                  "- Feed: %s" % r["feed"], "- In its own words: %s" % (r["about"] or "(no description)"),
                  "- Latest episode: %s" % r["latest_title"], ""]
    with open(os.path.join(HERE, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    # The same test on the shows already on Squelch, so one going quiet is noticed.
    shows = [x for x in json.load(open(os.path.join(U.ROOT, "site", "data", "shows.json"), encoding="utf-8"))["shows"] if x.get("feed") or x.get("apple_id")]
    mine = [check(x) for x in shows]
    mine.sort(key=lambda r: -(r.get("days_since") or 9999))
    out = ["# Shows on Squelch", "", "Checked %s. Quietest first." % U.NOW.strftime("%-d %B %Y"), "",
           "| Show | Status | Last episode | Usual gap | Last 30 days | Chapters | Transcripts | Signs of ads |", "|---|---|---|---|---|---|---|---|"]
    for r in mine:
        if r.get("problem"):
            out.append("| %s | %s | | | | | | |" % (r["name"], r["problem"])); continue
        out.append("| %s | **%s** | %s (%s days ago) | %s | %d | %s | %s | %s |" % (r["name"], r["status"], r["last"], round(r["days_since"]) if r["days_since"] is not None else "?",
                   ("%s days" % r["every_days"]) if r["every_days"] else "?", r["last_30"], yes(r["chapters"]), yes(r["transcripts"]), "; ".join(r["ad_signs"]) or "none found"))
    with open(os.path.join(HERE, "site-health.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(lines[:len(rows) + 9]))


if __name__ == "__main__":
    main()
