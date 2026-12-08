"""Crosstalk: find the subjects more than one show talked about, and where.

Works on a plain "corpus" (see build_corpus in update.py) so it can be re-run
and tuned without fetching anything:

    python3 tools/topics.py tools/cache/corpus.json

Evidence, strongest first:
  chapter   a chapter title (from a chapters file or timestamps in the notes)
  spoken    the words said several times close together in a transcript
  notes     a mention in the written show notes (no timestamp)
"""
import collections, json, re, sys

SPAN = 240          # seconds: mentions this close together count as one discussion
TAKE_LEN = 150      # seconds a take plays for in "play all" when no chapter end is known
MAX_TOPICS = 12
MIN_TOPICS = 6            # below this, topics older than FRESH_DAYS fill the list
HALF_LIFE = 3.0           # days for a take to count half as much
FRESH_DAYS = 4            # nobody has touched it in four days: it is old news
STORY_HALF_LIFE = 4.0     # days since a story first came up for its "new story" lift to halve

COMMON = set("""
a about above across actually after again against ago all almost alone along already also although always am among an
and another any anybody anyone anything anyway are around as ask asked at away back bad be because become been before
began behind being believe best better between big bit both bring but buy by call called came can cannot can't case
certain change come coming could couldn't course day days did didn't different do does doesn't doing done don't down
during each early either else end enough even ever every everybody everyone everything exactly fact far feel few find
fine first five for found four from front full get gets getting give given gives go goes going gone good got great guess
guy guys had half hand happen happened happening hard has have haven't having he head hear heard hello help her here
he's hey high him himself his home hope how however i idea if i'll i'm in inside instead into is isn't it its it's
itself i've job just keep kind knew know known last late later least leave left less let let's life like line little
live long look looked looking looks lot love made make makes making man many matter may maybe me mean means men might
mind mine minute minutes moment money month months more morning most much must my myself name need never new next nice
night no nobody none nor not nothing now number of off often oh okay old on once one only onto or other others our out
outside over own part people person place play point pretty probably problem put question quite rather read real
really reason remember right room run said same saw say saying says second see seem seems seen set several she should
show shows side since six small so some somebody someone something sometimes soon sorry sort sound start started
still stop story stuff such sure take taken taking talk talked talking tell ten than thank thanks that that's the
their them themselves then there there's these they they're thing things think thinking third this those though
thought three through time times to today together told tomorrow tonight too took top toward tried true try trying
turn two under understand until up upon us use used using usually very wait want wanted wants was wasn't watch way we
week weeks well went were we're what whatever what's when where whether which while who whole who's whose why will
with within without woman women won't word words work working world would wouldn't wow yeah year years yes yesterday
yet you young your you're yourself
absolutely according anymore anything apparently basically beautiful becomes before beginning business completely
conversation couple course definitely different difficult especially everybody everyone everything example exactly
favorite finally forward friend friends general getting happens however important including information instead
interesting listen listening literally members message million billion thousand hundred percent number numbers
obviously perfect perhaps person personal please possible probably program question questions reason recently
remember second seconds seriously simply situation somebody someone something sometimes somewhere started straight
supposed themselves through together totally trying understand whatever without wonderful yourself already another
around always amazing awesome behind better between bigger called change changed check coming common country create
decided doesn't enough family father mother brother sister children husband little longer looking making matter
moment morning myself nobody nothing office online people places playing pretty public really saying school should
single social started street system talking thanks things thinking though thought through today toward turned wanted
watching weekend whether within working writing yellow
""".split())

# podcast boilerplate, calendar words, and first names that collide between shows
BOILER = set("""
podcast podcasts podcasting episode episodes show shows host hosts guest guests producer producers executive associate
donation donations donate donor donors boost boosts boostagram boostagrams sats satoshis value streaming stream
streams subscribe subscriber subscribers follow apple spotify amazon youtube rumble twitter instagram facebook tiktok
paypal patreon venmo bitcoin lightning fountain nostr podverse castamatic curiocaster mastodon telegram discord
website email emails voicemail voicemails feedback rss feed chapters transcript intro outro credits music song songs
jingle jingles segment clip clips break news update updates story stories listener listeners audience chat chatroom
troll trolls studio microphone audio video live livestream recorded recording grok chatgpt
caller callers calling callin hotline phones phone voicemailers dialin
ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy
eighty ninety hundred hundreds thousand thousands million millions billion billions trillion foreign
january february march april june july august september october november december monday tuesday wednesday thursday
friday saturday sunday thanksgiving christmas halloween easter holiday holidays birthday weekend
john adam dave mike michael larry darren jimmy gene nick scott mark paul james robert david chris steve brian kevin
matt eric tina mimi brennan andrew jerry andy joe jack bill bob tom tim dan sam ben
america american americans english united states
""".split())
# places, nationalities and catch-all words: where things happen, not what was discussed
VAGUE = set("""
alabama alaska arizona arkansas colorado connecticut delaware hawaii illinois indiana iowa kansas kentucky louisiana
maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada jersey oklahoma oregon
pennsylvania tennessee utah vermont virginia wisconsin wyoming
taiwan ukraine israel iran korea venezuela brazil australia italy spain poland turkey egypt syria christian christians
fuck fucking fucked shit bullshit damn goddamn hell crap ass la nyc dc uk usa switch
chinese british japanese russian german french mexican canadian european african asian indian israeli iranian
china britain japan russia germany france mexico canada europe africa asia india england london paris
york oxford florida texas california carolina georgia ohio idaho boise washington chicago boston dallas vegas
north south east west coast middle city county state states country countries national international federal
report reports hearing hearings government governments president congress senate house court police company
companies market markets illegal appreciate jesus christ turkey betrayal lawmaker lawmakers official officials happy merry general major doctor mister
""".split())
STOP = COMMON | BOILER | VAGUE
CONNECT = {"of", "the", "and", "de", "for", "on", "in", "vs", "v"}
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-]*[A-Za-z0-9]|[A-Za-z]")


def key(word):
    w = word.lower().replace("’", "'")
    w = re.sub(r"'s$", "", w).strip("'-")
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def candidates(text, title=False):
    """{key: (surface, kind)} where kind is 'phrase', 'name' or 'word'.
    title=True is for headings (chapter and episode titles), where capitals carry less meaning."""
    text = re.sub(r"\[[^\]]*\]", " ", text or "")
    out = {}
    letters = [c for c in text if c.isalpha()]
    shouty = len(letters) > 12 and sum(c.isupper() for c in letters) / len(letters) > 0.7
    toks = [(m.group(0), m.start()) for m in TOKEN.finditer(text)]
    longer = [w for w, _ in toks if len(w) > 3]
    if title and len(longer) >= 3 and sum(w[0].isupper() for w in longer) / len(longer) > 0.6:
        shouty = True                                   # Title Case Heading: capitals tell us nothing
    if not title and len(longer) >= 10 and sum(w[0].isupper() for w in longer) / len(longer) > 0.5:
        return {}                                       # A Stretch Of Speech Typed Like This: no telling names from words
    if shouty:
        words = [w for w, _ in toks]
        for w in words:
            if len(w) >= 5 and w.lower() not in STOP and key(w) not in STOP and not w.isdigit():
                out.setdefault(key(w), (w if not w.isupper() or len(w) <= 5 else w.capitalize(), "word"))
            elif w.isupper() and 2 <= len(w) <= 5 and w.lower() not in STOP and not text.isupper():
                out.setdefault(key(w), (w, "name"))
        for a, b in zip(words, words[1:]):
            if a.lower() not in STOP and b.lower() not in STOP and len(a) > 2 and len(b) > 2 and not (a + b).isdigit():
                fix = lambda w: w.capitalize() if (w.isupper() and len(w) > 5) or w.islower() else w
                out[key(a) + " " + key(b)] = (fix(a) + " " + fix(b), "phrase")
        return out
    i = 0
    while i < len(toks):
        w, pos = toks[i]
        before = text[:pos].rstrip()
        initial = (not before or before[-1] in ".?!:•■|–—\"“(") and not title
        if w[0].isupper():
            run, j = [w], i + 1
            while j < len(toks):
                nxt = toks[j][0]
                gap = text[toks[j - 1][1] + len(toks[j - 1][0]):toks[j][1]]
                if gap.strip(" ") not in ("", "'", "’"):
                    break
                if nxt[0].isupper():
                    run.append(nxt); j += 1
                elif nxt.lower() in CONNECT and j + 1 < len(toks) and toks[j + 1][0][0].isupper() and \
                        text[toks[j][1] + len(nxt):toks[j + 1][1]].strip(" ") == "":
                    run += [nxt, toks[j + 1][0]]; j += 2
                else:
                    break
            while run and (run[0].lower() in COMMON or run[0].lower() in CONNECT):
                run = run[1:]
            while run and (run[-1].lower() in COMMON or run[-1].lower() in CONNECT or
                           (len(run) > 2 and run[-2].lower() in CONNECT and key(run[-1]) in BOILER)):
                run = run[:-1]
            solid = [r for r in run if r.lower() not in STOP and r.lower() not in CONNECT and len(r) > 1]
            body = [r for r in run if r.lower() not in COMMON and r.lower() not in CONNECT and len(r) > 1]
            if len(run) >= 2 and len(body) >= 2 and len(solid) >= 1 and len(run) <= 5:
                out[" ".join(key(r) for r in run)] = (" ".join(run), "phrase")
            elif len(run) == 1 and len(solid) == 1:
                r = run[0]
                first = initial and r is w                         # still the sentence's first word
                if r.isupper() and 2 <= len(r) <= 6 and key(r) not in STOP:
                    out.setdefault(key(r), (r, "name"))            # acronyms: FAA, NSA, DARPA, AI
                elif len(r) >= 4 and not first and key(r) not in STOP:
                    out.setdefault(key(r), (r, "name"))
            i = max(j, i + 1)
            continue
        if len(w) >= 6 and w.islower() and w not in STOP and key(w) not in STOP:
            out.setdefault(key(w), (w, "word"))
        i += 1
    return out


def snippet(text, surface, width=170):
    m = re.search(re.escape(surface), text, flags=re.I)
    if not m or len(text) <= width:
        return text[:width].strip()
    a = max(0, m.start() - width // 2)
    cut = text[a:a + width]
    if a > 0:
        cut = "…" + cut.split(" ", 1)[-1]
    return cut.rsplit(" ", 1)[0].strip() + "…"


def spoken_start(text, surface, t0, dur, width=150):
    """Where in a block of transcript a name comes up: (seconds to start playing from, the words spoken from there).
    Backs up to the start of the sentence, so what is shown is what is heard first."""
    m = re.search(re.escape(surface), text, flags=re.I)
    pos = m.start() if m else 0
    a = max(text.rfind(". ", 0, pos), text.rfind("? ", 0, pos), text.rfind("! ", 0, pos))
    if a >= 0 and pos - a <= 200:
        a += 2
    else:                                               # no sentence break nearby: back up a few words
        a = max(0, pos - 90)
        if a:
            a = text.find(" ", a) + 1
    quote = text[a:a + width]
    if len(text) > a + width:
        quote = quote.rsplit(" ", 1)[0].strip() + "…"
    t = t0 + dur * a / max(1, len(text))                # the block's words are spread evenly over its length
    return max(0, int(t) - 3), quote.strip()


def passed_events(now):
    """Calendar days that stop being news once they are over: their topic keys, if the day was more than 3 days ago
    (and less than 60, so next year's run-up is not blocked)."""
    import datetime as dt
    y = now.year
    def nth(month, weekday, n):                         # the n-th given weekday of a month
        d = dt.date(y, month, 1)
        d += dt.timedelta(days=(weekday - d.weekday()) % 7)
        return d + dt.timedelta(weeks=n - 1)
    tg = nth(11, 3, 4)
    days = {"thanksgiving": tg, "black friday": tg + dt.timedelta(days=1), "cyber monday": tg + dt.timedelta(days=4),
            "macy day parade": tg, "macy parade": tg, "thanksgiving day parade": tg, "halloween": dt.date(y, 10, 31),
            "christmas": dt.date(y, 12, 25), "christmas eve": dt.date(y, 12, 24), "new year eve": dt.date(y, 12, 31),
            "valentine day": dt.date(y, 2, 14), "super bowl": nth(2, 6, 2), "fourth of july": dt.date(y, 7, 4),
            "independence day": dt.date(y, 7, 4), "labor day": nth(9, 0, 1), "election day": nth(11, 0, 1) + dt.timedelta(days=1)}
    return {k for k, d in days.items() if 3 < (now.date() - d).days < 60}


def slugify(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:48] or "topic"


def build_topics(corpus, now_iso=None, window_days=14, debug=False, ignore=(), same=(), extras=False):
    """ignore: labels never to show. same: lists of labels that are one topic, e.g. ["GTA", "Grand Theft Auto"]."""
    canon = lambda label: " ".join(key(w) for w in TOKEN.findall(label))
    ignored = {canon(x) for x in ignore}
    alias = {}
    for group in same:
        for other in group[1:]:
            alias[canon(other)] = canon(group[0])
    names = {canon(g[0]): g[0] for g in same if g}
    import datetime as dt
    now = dt.datetime.fromisoformat(now_iso) if now_iso else dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(days=window_days)
    takes = collections.defaultdict(dict)       # key -> show id -> take
    surfaces = collections.defaultdict(collections.Counter)
    kinds = {}
    said_in = collections.defaultdict(set)      # key -> shows where it was said at all
    regular = collections.defaultdict(set)      # (show, key) -> episodes with a chapter by that name
    spots = collections.defaultdict(set)        # (show, key) -> the chapters that name it
    spoken_shows = set()

    def around(text, title=False):
        """What else is being talked about right there: the other names and words in the same stretch."""
        out = set()
        for ck in candidates(text, title=title):
            out.add(ck)
            out.update(w for w in ck.split() if len(w) > 3 and w not in STOP)
        return out

    for show in corpus["shows"]:
        # anything repeated in a show's older notes is that show's own boilerplate
        older = collections.Counter()
        for notes in show.get("older_notes", []):
            for k in candidates(notes):
                older[k] += 1
        for ep in show.get("episodes", []):
            try:
                d = dt.datetime.fromisoformat(ep["date"])
            except Exception:
                continue
            if d < cutoff or not ep.get("audio"):
                continue
            base = {"show": show["id"], "episode": ep["title"], "audio": ep["audio"], "date": ep["date"]}

            def offer(k, take, rank):
                cur = takes[k].get(show["id"])
                if cur is None or rank > cur["_rank"] or (rank == cur["_rank"] and take["date"] > cur["date"]):
                    take["_rank"] = rank
                    takes[k][show["id"]] = take

            chapters = ep.get("chapters", [])
            for n, c in enumerate(chapters):
                for k, (surf, kind) in candidates(c["title"], title=True).items():
                    surfaces[k][surf] += 1; kinds.setdefault(k, kind); said_in[k].add(show["id"])
                    regular[(show["id"], k)].add(ep["audio"])
                    spots[(show["id"], k)].add((show["id"], ep["audio"], c["t"]))
                    if older[k]:
                        regular[(show["id"], k)].add("older notes")
                    end = chapters[n + 1]["t"] if n + 1 < len(chapters) else None
                    offer(k, dict(base, t=c["t"], end=end, timed=True, src="chapter", quote=c["title"], _ctx=around(c["title"], True)), 3)

            wins = ep.get("windows", [])
            if wins:
                spoken_shows.add(show["id"])
            hits = collections.defaultdict(list)
            for wi, w in enumerate(wins):
                dur = min(90, max(10, wins[wi + 1]["t"] - w["t"])) if wi + 1 < len(wins) else 45
                for k, (surf, kind) in candidates(w["text"]).items():
                    n = len(re.findall(r"(?<![A-Za-z])" + re.escape(surf) + r"(?![A-Za-z])", w["text"], flags=re.I)) or 1
                    hits[k].append((w["t"], n, surf, (w["text"], dur)))
                    surfaces[k][surf] += n; kinds.setdefault(k, kind)
            for k, lst in hits.items():
                said_in[k].add(show["id"])
                need = 2 if kinds[k] == "phrase" else 3
                best = None
                for i, (t0, _, _, _) in enumerate(lst):            # densest SPAN-second stretch
                    tot = sum(n for (t, n, _, _) in lst[i:] if t - t0 <= SPAN)
                    if best is None or tot > best[0]:
                        best = (tot, i)
                if best and best[0] >= need:
                    t0, _, surf, (txt, dur) = lst[best[1]]
                    at, said = spoken_start(txt, surf, t0, dur)
                    near = " ".join(x[3][0] for x in lst[best[1]:] if x[0] - t0 <= SPAN)
                    offer(k, dict(base, t=at, end=None, timed=True, src="spoken", quote=said, _ctx=around(near)), 2)

            for k, (surf, kind) in candidates(ep["title"], title=True).items():   # the episode title itself
                if older[k] < 2 and kind != "word":
                    surfaces[k][surf] += 1; kinds.setdefault(k, kind); said_in[k].add(show["id"])
                    offer(k, dict(base, t=0, end=None, timed=False, src="notes", quote=ep["title"], _ctx=around(ep["title"], True)), 1)
            for sent in re.split(r"(?<=[.?!])\s+|\s[■•⛧|]\s", ep.get("notes", "")):
                for k, (surf, kind) in candidates(sent).items():
                    if older[k] >= 2 or kind == "word":
                        continue                                   # boilerplate, or too weak without a timestamp
                    surfaces[k][surf] += 1; kinds.setdefault(k, kind); said_in[k].add(show["id"])
                    offer(k, dict(base, t=0, end=None, timed=False, src="notes", quote=snippet(sent, surf), _ctx=around(sent)), 1)

    n_shows = max(1, len({s["id"] for s in corpus["shows"] if s.get("episodes")}))
    over = {canon(x) for x in passed_events(now)}
    show_names = {canon(s.get("name") or "") for s in corpus["shows"]} | {canon(s["id"].replace("-", " ")) for s in corpus["shows"]}
    merged = collections.defaultdict(dict)       # fold aliases together, keeping each show's best take
    for k, by_show in takes.items():
        tgt = alias.get(k, k)
        if tgt != k:
            kinds.setdefault(tgt, kinds[k]); said_in[tgt] |= said_in[k]
        for sid, tk in by_show.items():
            cur = merged[tgt].get(sid)
            if cur is None or tk["_rank"] > cur["_rank"]:
                merged[tgt][sid] = tk
    topics = []
    for k, by_show in merged.items():
        if len(by_show) < 2 or k in ignored or (k in VAGUE):
            continue
        if len(by_show) < 3 and len(k.split()) < 2:
            continue                                               # one word and only two shows: too thin to call a story
        if k in over or " ".join(w for w in k.split() if w not in ("s", "day")) in over:
            continue                                               # a holiday or sale day that has come and gone
        if k in show_names:
            continue                                               # a show being named is not a topic
        kind = kinds[k]
        if len(k.split()) == 1:
            # One word can mean different things on different shows ("players" in a union dispute and in a video game).
            # Keep only the shows that are plainly on the same story: something else named in one show's stretch
            # also comes up in another's. Words said on most shows prove nothing.
            wide = max(3, 0.5 * n_shows)
            ctx = {sid: {c for c in (t.get("_ctx") or ()) if c != k and k not in c.split() and len(said_in.get(c, ())) <= wide}
                   for sid, t in by_show.items()}
            linked = {a for a in ctx for b in ctx if a != b and ctx[a] & ctx[b]}
            if kind == "word":                                     # usually written with a capital: it is a name after all
                caps = sum(n for surf, n in surfaces[k].items() if surf[:1].isupper())
                if caps >= 0.7 * max(1, sum(surfaces[k].values())):
                    kind = "name"
            titled = sum(1 for sid in linked if by_show[sid]["src"] == "chapter")
            if kind == "word" and not (len(linked) >= 5 or (len(linked) >= 3 and titled >= 2)):
                continue                                           # an everyday word needs many shows behind it, or hosts who put it in a chapter title
            if len(linked) < 2:
                continue
            by_show = {sid: t for sid, t in by_show.items() if sid in linked}
        elif len(by_show) == 2:
            # A name only two shows said: a story if both were on about the same thing, a coincidence if not
            # ("a caller from Los Angeles" and "a man from Los Angeles was arrested").
            wide = max(3, 0.5 * n_shows)
            parts = set(k.split())
            ca, cb = [{c for c in (t.get("_ctx") or ()) if c != k and not (set(c.split()) & parts) and len(said_in.get(c, ())) <= wide}
                      for t in by_show.values()]
            if not (ca & cb):
                continue
        timed = [t for t in by_show.values() if t["timed"]]
        if not timed:
            continue                                               # at least one take must start at the right moment
        if all(w in VAGUE or w in STOP for w in k.split()):
            continue                                               # "North Carolina", "Happy Thanksgiving"
        if kind != "phrase" and len(said_in[k]) > max(3, 0.5 * n_shows):
            continue                                               # said nearly everywhere: not a topic
        if kind == "word" and len(timed) < 2:
            continue
        weight = {"chapter": 1.0, "spoken": 0.9, "notes": 0.4}

        def fresh(t):                                              # a take counts for half as much every HALF_LIFE days
            try:
                age = (now - dt.datetime.fromisoformat(t["date"])).total_seconds() / 86400
            except Exception:
                age = window_days
            return 0.5 ** (max(0.0, age) / HALF_LIFE)
        score = sum(weight[t["src"]] * fresh(t) for t in by_show.values()) * {"phrase": 1.6, "name": 1.1, "word": 0.7}[kind]
        newest = max(t["date"] for t in by_show.values())
        try:                                                       # a story the shows only just picked up beats one
            began = (now - dt.datetime.fromisoformat(min(t["date"] for t in by_show.values()))).total_seconds() / 86400
        except Exception:                                          # they have been chewing on for two weeks
            began = window_days
        score *= 0.6 + 0.4 * 0.5 ** (max(0.0, began) / STORY_HALF_LIFE)
        segs = sorted(by_show.values(), key=lambda t: t["date"], reverse=True)          # newest take first...
        segs.sort(key=lambda t: not t["timed"])                                         # ...among those that can be played from the moment
        label = names.get(k) or (surfaces[k].most_common(1)[0][0] if surfaces[k] else k)
        label = re.sub(r"['\u2019]s$", "", label)
        if label.islower():
            label = label.capitalize()
        topics.append({"key": k, "label": label, "kind": kind, "count": len(by_show), "timed": len(timed),
                       "score": round(score, 2), "newest": newest, "segments": [{x: v for x, v in s.items() if not x.startswith("_")} for s in segs]})
    topics.sort(key=lambda t: (t["score"], t["timed"]), reverse=True)

    def same_moments(a, b):
        pa = {s["show"]: s for s in a["segments"]}
        both = [s for s in b["segments"] if s["show"] in pa]
        if len(both) < 2:
            return False
        def near(x, y):                     # two chapters are the same moment only if they are the same chapter
            if x["audio"] != y["audio"]:
                return False
            if x["src"] == "chapter" and y["src"] == "chapter":
                return x["t"] == y["t"]
            return abs(x["t"] - y["t"]) < SPAN
        close = sum(1 for s in both if near(s, pa[s["show"]]))
        return close >= 0.6 * min(len(a["segments"]), len(b["segments"]))

    # Trending first: topics somebody got into within the last FRESH_DAYS. Older ones only fill a thin list.
    def is_fresh(t):
        try:
            return (now - dt.datetime.fromisoformat(t["newest"])).days < FRESH_DAYS
        except Exception:
            return False
    picked = []
    for pool, limit in (([t for t in topics if is_fresh(t)], MAX_TOPICS), ([t for t in topics if not is_fresh(t)], MIN_TOPICS)):
        for t in pool:
            if len(picked) >= limit:
                break
            words = set(t["key"].split())
            if any(same_moments(p, t) or words <= set(p["key"].split()) or set(p["key"].split()) <= words for p in picked):
                continue
            picked.append(t)
    if debug:
        return picked, topics[:80]
    # "only here": a named subject one show gave a whole chapter to and nobody else mentioned
    taken = {(s["show"], s["audio"], s["t"]) for t in picked for s in t["segments"]}
    lone = []
    routine = set()                              # chapters whose title carries a name the show uses every episode
    for sk, eps in regular.items():
        if len(eps) > 1:
            routine |= spots[sk]
    # the names of everything other shows are covering: this week's topics (with their other spellings) and the runners-up
    covered = set()
    for t in topics[:40]:
        if t["count"] >= 3 or t in picked:
            covered.add(t["label"].lower())
            covered |= {x.lower() for g in same if g and canon(g[0]) == t["key"] for x in g}
    covered = [re.compile(r"(?<![a-z0-9])" + re.escape(x) + r"(?![a-z0-9])") for x in covered if len(x) > 2]
    for k, by_show in merged.items():
        if len(by_show) != 1 or len(said_in[k]) != 1 or kinds[k] not in ("phrase", "name") or k in ignored:
            continue
        if all(w in VAGUE or w in STOP for w in k.split()):
            continue
        tk = next(iter(by_show.values()))
        if tk["src"] != "chapter" or (tk["show"], tk["audio"], tk["t"]) in taken or tk["t"] < 60:
            continue
        if re.search(r"\b(donat\w*|listener calls?|voicemails?|boost\w*|sponsors?|credits|housekeeping|hosting|sign[- ]?off|feedback|intro|outro|wrap[- ]?up|dad.s corner)\b", tk["quote"], flags=re.I):
            continue                                               # show business, not a story
        if any(rx.search(tk["quote"].lower()) for rx in covered):
            continue                                               # its title also names something other shows covered
        if (tk["show"], tk["audio"], tk["t"]) in routine:
            continue                                               # a regular segment of that show, not a one-off
        lone.append(tk)
    lone.sort(key=lambda t: t["date"], reverse=True)
    outliers, seen_show, seen_spot = [], collections.Counter(), set()
    for tk in lone:
        spot = (tk["show"], tk["audio"], tk["t"])
        if spot in seen_spot or seen_show[tk["show"]] >= 12:
            continue
        seen_spot.add(spot); seen_show[tk["show"]] += 1
        o = {x: v for x, v in tk.items() if not x.startswith("_")}
        o["end"] = o["end"] or o["t"] + TAKE_LEN
        outliers.append(o)
        if len(outliers) == 60:                                    # the page shows six at a time and can deal another set
            break
    used = set()
    for t in picked:
        slug = slugify(t["label"])
        while slug in used:
            slug += "-2"
        used.add(slug); t["slug"] = slug
        for f in ("key", "kind", "score"):
            t.pop(f)
        for s in t["segments"]:
            if s["timed"] and not s["end"]:
                s["end"] = s["t"] + TAKE_LEN
    if extras:
        return picked, outliers
    return picked


if __name__ == "__main__":
    corpus = json.load(open(sys.argv[1], encoding="utf-8"))
    extra = json.load(open(sys.argv[2], encoding="utf-8")).get("crosstalk", {}) if len(sys.argv) > 2 else {}
    picked, ranked = build_topics(corpus, now_iso=corpus.get("generated"), debug=True,
                                  ignore=extra.get("ignore", []), same=extra.get("same", []))
    for t in ranked:
        mark = "*" if t in picked else " "
        print("%s %5.2f %-7s %-34s %s" % (mark, t["score"], t["kind"], t["label"][:34],
              ", ".join("%s:%s@%s" % (s["show"], s["src"][0], s["t"]) for s in t["segments"])))
