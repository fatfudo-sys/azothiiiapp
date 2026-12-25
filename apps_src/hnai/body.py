"""ROG AZOTH II AI Wire.

A tiny newspaper of what Hacker News is reading about AI: one headline a page, with its points, comments, age and the
site it links to. Pages turn by themselves; a contents page lists the top five.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next story   INS+LEFT previous   INS+ENTER contents / story   INS+BACKSPACE fetch now   INS+ESC quit
  (F12 is not taken)
Data: the public Hacker News Search API (hn.algolia.com), filtered here by AI keywords. No key or account. The app
never opens a browser or a link.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, unicodedata, urllib.parse
# uses: net
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ("F13", "F14")
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": "F16"}
API = "https://hn.algolia.com/api/v1/search_by_date"
LOOK_BACK_S = 48 * 3600
KEEP = 15
# acronyms are matched as written ("AI" but not "ai" inside a word); names and phrases in any case
ACRONYMS = ("AI", "A.I.", "LLM", "LLMs", "AGI", "RAG", "GPT", "GPUs", "GLM")
PHRASES = ("openai", "anthropic", "claude", "chatgpt", "gemini", "deepmind", "deepseek", "mistral", "llama", "qwen",
           "copilot", "hugging face", "ollama", "gguf", "language model", "language models", "machine learning",
           "deep learning", "neural net", "neural network", "neural networks", "diffusion model",
           "artificial intelligence", "ai agent", "ai agents", "coding agent", "coding agents", "agentic",
           "inference", "transformer model", "fine-tuning", "chatbot", "chatbots", "frontier model", "frontier models",
           "frontier lab", "frontier labs", "prompt injection", "kimi", "grok", "opus 4", "opus 5")
THEMES = {"paper": {"page": (190, 180, 154), "ink": (24, 18, 12), "soft": (96, 82, 62), "mark": (168, 56, 20),
                    "rule": (60, 48, 34)},
          "night": {"page": (16, 13, 10), "ink": (232, 220, 194), "soft": (150, 134, 108), "mark": (255, 138, 36),
                    "rule": (112, 96, 74)}}

# ---------------------------------------------------------------- the news
def plain(s, n=140):
    """A headline reduced to what the screen fonts can show."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s)
    for a, b in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", "'"), ("\u201d", "'"), ('"', "'"), ("\u2013", "-"),
                 ("\u2014", "-"), ("\u00d7", "X"), ("\u2192", "->"), ("[", "("), ("]", ")"), (";", ","), ("|", "-"),
                 ("@", " AT "), ("~", "-")):
        s = s.replace(a, b)
    s = s.upper()
    return " ".join("".join(c if c in FONT or c == " " else "" for c in s).split())[:n]

def matcher(extra=()):
    """A test "is this headline about AI (or one of the user's words)?"."""
    more = [w.strip() for w in extra if isinstance(w, str) and 1 < len(w.strip()) <= 40]
    edge = r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])"
    exact = re.compile(edge % "|".join(re.escape(w) for w in ACRONYMS))
    loose = re.compile(edge % "|".join(re.escape(w) for w in list(PHRASES) + more), re.I)
    return lambda title: bool(exact.search(title) or loose.search(title))

def site_of(url):
    try:
        host = urllib.parse.urlsplit(url if isinstance(url, str) else "").hostname or ""
    except ValueError:
        host = ""
    return plain(host[4:] if host.startswith("www.") else host, 40) or "NEWS.YCOMBINATOR.COM"

def count_of(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e7 else 0

def parse(j, now, about, min_points=None):
    """A search answer -> the matching stories, the liveliest first (points, fading with age)."""
    hits = j.get("hits") if isinstance(j, dict) else None
    if not isinstance(hits, list):
        raise ValueError("unexpected answer")
    out, seen = [], set()
    for h in hits:
        if not isinstance(h, dict) or not isinstance(h.get("title"), str) or not about(h["title"]):
            continue
        title, at = plain(h["title"]), time_of(h.get("created_at_i"), now)
        if not title or title in seen or min_points is not None and count_of(h.get("points")) < min_points:
            continue
        seen.add(title)
        out.append({"title": title, "points": count_of(h.get("points")), "comments": count_of(h.get("num_comments")),
                    "at": at, "site": site_of(h.get("url"))})
    out.sort(key=lambda s: -s["points"] / (max(0.0, now - s["at"]) / 3600.0 + 2.0) ** 1.2)
    return out[:KEEP]

def time_of(v, now):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e11 else now

def search_url(now, min_points):
    """min_points None leaves the score filter out (the search service has refused it at times)."""
    keep = "created_at_i>%d" % (now - LOOK_BACK_S)
    q = {"tags": "story", "numericFilters": keep if min_points is None else keep + ",points>=%d" % min_points,
         "hitsPerPage": 1000, "attributesToRetrieve": "title,url,points,num_comments,created_at_i",
         "attributesToHighlight": "[]"}         # an empty value is ignored and every hit comes back twice over
    return API + "?" + urllib.parse.urlencode(q)

def age_text(s):
    s = max(0, int(s))
    return "%dM" % max(1, s // 60) if s < 3600 else "%dH" % (s // 3600) if s < 86400 else "%dD" % (s // 86400)

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"words": [], "min_points": 30, "every": 20, "flip": 20, "theme": "night"}     # dark: easy on OLED

def clamp_options(o):
    out = dict(OPTION_DEFAULTS, **(o or {}))
    for key, allowed in (("min_points", (10, 30, 100)), ("every", (10, 20, 60)), ("flip", (0, 12, 20, 40)),
                         ("theme", ("paper", "night"))):
        if out[key] not in allowed:
            out[key] = OPTION_DEFAULTS[key]
    return out

class App:
    def __init__(self, now=time.time, fetch=None, options=None, persist=True):
        self.now, self.persist = now, persist
        self.opts = clamp_options(options)
        self.fetch = fetch or (lambda url: http_json(url, 20, 3_000_000))
        self.poller = Poller(self._fetch, self.opts["every"] * 60)
        self.view, self.index, self.since = "story", 0, now()
        self.turned, self.before, self.read_at = -1e9, 0, 0.0

    def _reload(self):
        """Settings changed on the store page: other keywords or points are fetched for at once."""
        if not self.persist:
            return
        old, self.opts = self.opts, clamp_options(load_options(OPTION_DEFAULTS))
        self.poller.every = self.opts["every"] * 60
        if (old["words"], old["min_points"]) != (self.opts["words"], self.opts["min_points"]):
            self.poller.poke()

    def _fetch(self):
        now, low = self.now(), self.opts["min_points"]
        try:
            answer = self.fetch(search_url(now, low))
        except OSError as e:
            if getattr(e, "code", None) != 400:
                raise
            answer = self.fetch(search_url(now, None))          # score filter refused: parse() filters here anyway
        return parse(answer, now, matcher(self.opts["words"]), low)

    def start(self):
        self._reload()
        self.poller.start()

    def stop(self):
        pass

    def _turn(self, step, now):
        n = len(self.poller.get()[0] or [])
        if n > 1:
            self.before, self.index = self.index % n, (self.index + step) % n
            self.turned = now
        self.since = now

    def on_key(self, key):
        now = self.now()
        if key == "F16":
            self.poller.poke()
        elif key == "F15":
            self.view, self.since = "index" if self.view == "story" else "story", now
        elif key in ("F13", "F14"):
            if self.view == "index":
                self.view, self.since = "story", now
            else:
                self._turn(1 if key == "F13" else -1, now)

    def _page(self, stories, i, now):
        s = stories[i]
        return {"title": s["title"], "points": s["points"], "comments": s["comments"], "age": age_text(now - s["at"]),
                "site": s["site"], "fresh": now - s["at"] < 2 * 3600, "no": i + 1, "of": len(stories)}

    def snapshot(self):
        now = self.now()
        if now - self.read_at >= 5:
            self.read_at = now
            self._reload()
        stories, at, err, _ = self.poller.get()
        theme = self.opts["theme"]
        if not stories:
            state = "none" if stories is not None else "error" if err else "wait"
            return {"state": state, "err": plain(err), "view": self.view, "theme": theme,
                    "t": int(now) if state == "wait" else 0}
        flip = self.opts["flip"]
        if flip and self.view == "story" and now - self.since >= flip:
            self._turn(1, now)
        i = self.index % len(stories)
        turning = self.view == "story" and now - self.turned < 0.9
        page = self._page(stories, i, now)
        page["turn"] = min(100, int(int(now - self.since) * 100 / flip)) if flip and len(stories) > 1 else 0
        return {"state": "ok", "view": self.view, "theme": theme, "old": bool(err) or now - at > self.opts["every"] * 150,
                "page": page,
                "prev": self._page(stories, self.before % len(stories), now) if turning else None,
                "list": [{"title": s["title"], "points": s["points"]} for s in stories[:5]]}

# ---------------------------------------------------------------- drawing
def paper(cv, c):
    cv.rect(X0, 0, X1 - X0 + 1, H, c["page"])

def masthead(cv, c, title, right, right_color=None):
    draw_smooth(cv, title, L, 2, 10, c["ink"], 0.21)
    rsmooth(cv, right, R, 4, 7, right_color or c["soft"], 0.17)
    cv.rect(L, 14, R - L + 1, 2, c["rule"])
    cv.rect(L, 17, R - L + 1, 1, c["rule"])

def big_lines(title, width, size, weight):
    """The headline broken into lines of the large typeface, or None when a word alone is too wide."""
    lines, cur = [], ""
    for word in title.split():
        if smooth_width(word, size, weight) > width:
            return None
        both = (cur + " " + word).strip()
        if smooth_width(both, size, weight) <= width:
            cur = both
        else:
            lines.append(cur)
            cur = word
    return lines + [cur]

def draw_headline(cv, c, title):
    for size, most, gap in ((12, 3, 15), (10, 4, 12)):          # short headlines get the large type
        lines = big_lines(title, R - L, size, 0.18)
        if lines and len(lines) <= most:
            top = 20 + (44 - (len(lines) - 1) * gap - size) // 2
            for i, line in enumerate(lines):
                draw_smooth(cv, line, L, top + i * gap, size, c["ink"], 0.18)
            return
    lines = wrap_text(title, 19)
    if len(lines) > 5:
        lines = lines[:4] + [lines[4][:17] + ".."]
    top = 20 + (44 - (len(lines) - 1) * 9 - 7) // 2
    for i, line in enumerate(lines):
        draw_text(cv, line, L, top + i * 9, 1, c["ink"])

def story_page(cv, c, p, old):
    paper(cv, c)
    right = "OLD" if old else "NEW" if p["fresh"] else "%d/%d" % (p["no"], p["of"])
    masthead(cv, c, "AI WIRE", right, c["mark"] if old or p["fresh"] else None)
    draw_headline(cv, c, p["title"])
    cv.rect(L, 67, R - L + 1, 1, c["rule"])
    if p.get("turn"):
        cv.rect(L, 66, max(1, int((R - L + 1) * p["turn"] / 100.0)), 3, c["mark"])
    x = L
    draw_smooth(cv, "\u25b2", x, 70, 8, c["mark"], 0.19)
    x += 7
    draw_smooth(cv, str(p["points"]), x, 70, 7, c["mark"], 0.2)
    rsmooth(cv, p["age"], R, 70, 7, c["soft"], 0.18)
    talk = str(p["comments"])
    end = R - smooth_width(p["age"], 7, 0.18) - 7
    rsmooth(cv, talk, end, 70, 7, c["ink"], 0.18)
    bx = end - smooth_width(talk, 7, 0.18) - 11
    cv.rrect(bx, 70, 9, 6, 2, c["ink"])                          # a speech bubble: the comments
    cv.polyline([(bx + 2.5, 75), (bx + 2, 77)], 1.4, c["ink"])
    site = p["site"]
    while len(site) > 3 and smooth_width(site, 6, 0.17) > R - L:
        site = site[:-1]
    draw_smooth(cv, site, L, 79, 6, c["soft"], 0.17)

def index_page(cv, c, s):
    paper(cv, c)
    masthead(cv, c, "CONTENTS", "HN - AI")
    for i, item in enumerate(s["list"]):
        y = 21 + i * 13
        points = str(min(9999, item["points"]))
        rtext(cv, points, 46, y, 1, c["mark"])
        title = item["title"]
        draw_text(cv, title if len(title) <= 14 else title[:13].rstrip() + ".", 52, y, 1, c["ink"])
        if i < 4:
            dotted_rule(cv, L, y + 9, R, c["soft"])

def dotted_rule(cv, x0, y, x1, color):
    for x in range(x0, x1 + 1, 3):
        cv.pset(x, y, color)

def notice(cv, c, s):
    paper(cv, c)
    masthead(cv, c, "AI WIRE", "HN")
    word, sub = {"wait": ("PRINTING", "FETCHING STORIES"), "error": ("NO DELIVERY", s["err"] or "NO ANSWER"),
                 "none": ("QUIET DAY", "NO AI HEADLINES")}[s["state"]]
    csmooth(cv, word, 27, 12, c["ink"], 0.2)
    while sub and smooth_width(sub, 7, 0.17) > R - L:
        sub = sub[:-1]
    csmooth(cv, sub, 44, 7, c["mark"], 0.17)
    for i in range(4):                                            # columns of type still being set
        width = 114 if s["state"] != "wait" else max(8, min(114, (s["t"] % 6) * 38 - i * 20))
        cv.rrect(L, 57 + i * 7, min(width, (114, 96, 108, 70)[i]), 2, 1, c["soft"], 0.55)

def render(s):
    cv = Canvas()
    c = THEMES[s["theme"]]
    if s["state"] != "ok":
        notice(cv, c, s)
        return cv
    if s["view"] == "index":
        index_page(cv, c, s)
        return cv
    story_page(cv, c, s["page"], s["old"])
    if s["prev"]:                                                # half way through turning: the new page slides over
        under, over = Canvas(), cv
        story_page(under, c, s["prev"], s["old"])
        dx = 56
        width = X1 + 1 - X0 - dx
        for y in range(H):
            a, b = (y * W + X0 + dx) * 3, (y * W + X0) * 3
            under.px[a:a + width * 3] = over.px[b:b + width * 3]
        for k, shade in enumerate((0.55, 0.68, 0.8, 0.9)):
            shade_column(under, X0 + dx - 1 - k, shade)
        return under
    return cv

def shade_column(cv, x, k):
    for y in range(H):
        i = (y * W + x) * 3
        cv.px[i:i + 3] = bytes(int(v * k) for v in cv.px[i:i + 3])

# ---------------------------------------------------------------- samples, previews, demo, checks
T0 = 1_800_000_000.0
SAMPLES = (   # invented headlines
    ("Running a small LLM on an old laptop", 412, 188, 5400, "https://example.com/laptop"),
    ("Show HN: A tiny AI agent that tidies your notes", 236, 74, 10800, "https://www.example.org/notes"),
    ("What we learned from a year of building evals for machine learning systems at a small company", 158, 52, 25200,
     "https://blog.example.net/evals"),
    ("New open language model fits in 8 GB", 301, 143, 30000, "https://models.example.com/x"),
    ("Why is inference getting cheaper?", 97, 61, 50000, ""),
    ("A visual guide to neural networks", 88, 19, 70000, "https://example.edu/guide"),
    ("Gardening by moonlight", 500, 90, 600, "https://example.com/garden"),
)

def sample_answer(samples=SAMPLES):
    return {"hits": [{"title": t, "points": p, "num_comments": c, "created_at_i": T0 - a, "url": u}
                     for t, p, c, a, u in samples]}

def sample_app(answer=None, **options):
    clock = [T0]
    a = App(now=lambda: clock[0], fetch=lambda url: sample_answer() if answer is None else answer, options=options,
            persist=False)

    def refresh():
        with a.poller.lock:
            try:
                a.poller.data, a.poller.at, a.poller.err = a._fetch(), clock[0], ""
            except Exception as e:
                a.poller.err = type(e).__name__
    return a, clock, refresh

def previews():
    a, clock, refresh = sample_app()
    refresh()
    one = a.snapshot()
    a.on_key("F15")
    contents = a.snapshot()
    b, clock, refresh = sample_app(theme="paper")
    refresh()
    b.index = 2
    paper_look = b.snapshot()
    return [("1_story.png", one), ("2_contents.png", contents), ("3_paper.png", paper_look)]

def demo():
    a, clock, refresh = sample_app(flip=12)
    frames = []
    for i in range(3):
        clock[0] = T0 + i
        frames.append(a.snapshot())
    refresh()
    for i in range(3, 28):
        clock[0] = T0 + i * 1.0
        if i in (7, 11, 22):
            a.on_key("F13")
        if i in (16, 20):
            a.on_key("F15")
        frames.append(a.snapshot())
        if i in (7, 11, 22):
            clock[0] += 1.0
            frames.append(a.snapshot())
    return frames[:32]

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("hnai sim FAIL %s: got %r want %r" % (name, got, want))
    about = matcher()
    yes = ["An AI for chess", "LLMs at work", "Claude writes a poem", "New deep learning book", "GPT-5 notes"]
    no = ["Maintain your aim", "The said rain", "A rag and bone man", "Said Thai air", "Electrical transformer fire"]
    check("about AI", [about(t) for t in yes], [True] * 5)
    check("not about AI", [about(t) for t in no], [False] * 5)
    check("own words", matcher(["Rust", ""])("Writing RUST today"), True)
    check("plain", plain('Caf\u00e9 \u201cAI\u201d [PDF]; a|b \U0001f600'), "CAFE 'AI' (PDF), A-B")
    check("site", [site_of(u) for u in ("https://www.example.org/a?b=1", "", None, "http://[bad")],
          ["EXAMPLE.ORG"] + ["NEWS.YCOMBINATOR.COM"] * 3)
    check("ages", [age_text(s) for s in (5, 3000, 7300, 200000)], ["1M", "50M", "2H", "2D"])
    stories = parse(sample_answer(), T0, about)
    check("filtered and ranked", (len(stories), stories[0]["points"], any("GARDEN" in s["title"] for s in stories)),
          (6, 412, False))
    for bad in ([], {"hits": 3}, None):
        try:
            parse(bad, T0, about)
            check("rejects %r" % (bad,), "accepted", "ValueError")
        except ValueError:
            pass
    odd = {"hits": [None, {"title": 5}, {"title": "AI", "points": "x", "num_comments": -1, "created_at_i": "y"}]}
    check("odd entries", parse(odd, T0, about)[0]["points"], 0)
    asked = []

    def no_score_filter(url):
        asked.append(url)
        if "points%3E" in url:
            e = OSError("Bad Request")
            e.code = 400
            raise e
        return sample_answer()
    fall = App(now=lambda: T0, fetch=no_score_filter, options={"min_points": 100}, persist=False)
    check("refused filter: ask without it, filter here", (sorted(s["points"] for s in fall._fetch()), len(asked)),
          ([158, 236, 301, 412], 2))
    url = search_url(T0, 30)
    check("url", url.startswith(API + "?tags=story&numericFilters=created_at_i%3E"), True)
    check("options", clamp_options({"flip": 7, "theme": "neon"})["flip"], 20)

    a, clock, refresh = sample_app()
    check("waiting", a.snapshot()["state"], "wait")
    refresh()
    check("first page", a.snapshot()["page"]["no"], 1)
    a.on_key("F13")
    s = a.snapshot()
    check("turning", (s["page"]["no"], s["prev"]["no"]), (2, 1))
    clock[0] += 2
    check("turned", a.snapshot()["prev"], None)
    a.on_key("F14")
    a.on_key("F14")
    check("wraps", a.snapshot()["page"]["no"], 6)
    clock[0] += 21
    check("turns by itself", a.snapshot()["page"]["no"], 1)
    a.on_key("F15")
    check("contents", (a.snapshot()["view"], len(a.snapshot()["list"])), ("index", 5))
    a.on_key("F13")
    check("back to the story", a.snapshot()["view"], "story")
    none, _, again = sample_app({"hits": []})
    again()
    check("quiet", none.snapshot()["state"], "none")
    bad, _, again = sample_app({"nope": 1})
    again()
    check("error", bad.snapshot()["state"], "error")
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    # the shape the service really answers in: counts beside the hits, an id per hit, null (or no) url on text posts
    real = {"hits": [{"created_at_i": int(T0) - 7300, "num_comments": 25, "objectID": "1", "points": 46,
                      "title": "Ask HN: Which LLM do you run at home?", "url": None},
                     {"created_at_i": int(T0) - 600, "num_comments": 0, "objectID": "2", "points": 41,
                      "title": "A note on prompt injection [pdf]"}],
            "hitsPerPage": 1000, "nbHits": 2, "nbPages": 1, "page": 0}
    check("real shape", [(s["site"], s["points"], s["comments"], s["title"]) for s in parse(real, T0, about, 30)],
          [("NEWS.YCOMBINATOR.COM", 41, 0, "A NOTE ON PROMPT INJECTION (PDF)"),
           ("NEWS.YCOMBINATOR.COM", 46, 25, "ASK HN: WHICH LLM DO YOU RUN AT HOME?")])
    check("the lowest score itself counts", (len(parse(real, T0, about, 41)), "points%3E%3D30" in search_url(T0, 30)),
          (2, True))
    check("model names", [about(t) for t in ("GLM-9 weights released", "Kimi Flash", "Opus 5.6 is terse",
                                             "Are we talking like chatbots?", "Opus 1.6 audio codec released")],
          [True] * 4 + [False])
    check("no highlighted copies asked for", "attributesToHighlight=%5B%5D" in search_url(T0, 30), True)
    long_title = "X" * 140
    w, _, again = sample_app({"hits": [{"title": "AI " + long_title, "points": 9999999, "created_at_i": T0}]},
                             theme="paper")
    again()
    snaps = [w.snapshot(), none.snapshot(), bad.snapshot()] + [p[1] for p in previews()] + demo()
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("hnai sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
