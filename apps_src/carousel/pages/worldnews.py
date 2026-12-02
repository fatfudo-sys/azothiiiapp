"""ROG AZOTH II World News.

World headlines from BBC News, one at a time, drawn as large as the headline allows, with its age and its place
in the list. The next headline comes every 15 seconds.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to browse quickly):
  F9 next headline   F10 previous headline   F11 pause / resume   F12 quit
Headlines: the BBC News World RSS feed (feeds.bbci.co.uk), fetched every 15 minutes. Headlines (C) BBC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: email.utils, unicodedata, xml.etree.ElementTree
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+SPACE": "F11",
            "INS+ENTER": "F11", "INS+BACKSPACE": None}                     # used when it runs on its own
FEED = "https://feeds.bbci.co.uk/news/world/rss.xml"
POLL_S, ROTATE_S, MAX_ITEMS = 900, 15, 20
ACCENT = SYS_RED
TYPE = (14, 12, 11, 10, 9, 8, 7)                         # sizes to try for a headline, largest first
BOX_W, BOX_TOP, BOX_H = R - L + 1, 14, 59                # where the headline goes

# characters the typeface lacks, turned into ones it has (everything else unknown is dropped)
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xA3): "GBP ",
        chr(0x20AC): "EUR ", "\n": " ", "\t": " ", "|": "/"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def wrap_px(text, width, size, weight=0.15, cut=False):
    """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
    lines, cur = [], ""
    for word in text.split():
        while smooth_width(word, size, weight) > width:
            if not cut:
                return None
            n = len(word) - 1
            while n > 1 and smooth_width(word[:n], size, weight) > width:
                n -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:n]); word = word[n:]
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def pitch_of(size):
    return size + max(2, int(size * 0.3 + 0.5))

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, lines, whole): the largest size at which the wrapped text fits the box. If none does, the smallest size
    with the text cut off and '...' at the end (whole is then False)."""
    for size in sizes:
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
            return size, lines, True
    size = sizes[-1]
    lines = wrap_px(text, width, size, weight, cut=True)
    rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
    if len(lines) <= rows:
        return size, lines, True
    lines = lines[:rows]
    last = lines[-1]
    while last and smooth_width(last + "...", size, weight) > width:
        last = last[:-1]
    lines[-1] = last.rstrip(" ,.:-") + "..."
    return size, lines, False

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fetch_feed():
    req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP,
                                                "Accept": "application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("response too large")
    return data

def parse(feed, limit=MAX_ITEMS):
    """RSS (bytes or text) -> [(headline, published as seconds since 1970 or 0)], in the feed's order."""
    root = xml.etree.ElementTree.fromstring(feed)
    out, seen = [], set()
    for item in root.iter("item"):
        title = clean(item.findtext("title"))
        if not title or title in seen:
            continue
        seen.add(title)
        ts = 0
        try:
            tup = email.utils.parsedate_tz(item.findtext("pubDate") or "")
            if tup:
                ts = int(email.utils.mktime_tz(tup))
        except (TypeError, ValueError, OverflowError):
            ts = 0
        out.append((title, ts))
        if len(out) >= limit:
            break
    if not out:
        raise ValueError("no headlines")
    return out

def age(secs):
    """How long ago, in the shortest form: 12M AGO, 3H AGO, 2D AGO."""
    if secs < 60:
        return "JUST NOW"
    if secs < 3600:
        return "%dM AGO" % (secs // 60)
    if secs < 86400:
        return "%dH AGO" % (secs // 3600)
    return "%dD AGO" % (secs // 86400)

class App:
    def __init__(self, now=time.time, mono=time.monotonic, persist=True):
        self.now, self.mono, self.persist = now, mono, persist       # nothing is saved: the page has no settings
        self.poller = Poller(lambda: parse(fetch_feed()), POLL_S, 120)
        self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
        self.shown, self.ver, self.n = "", -1, 0
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key):
        m = self.mono()
        n = self.n or 1                                  # how many headlines the last snapshot had
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":
            self.paused = not self.paused
        self.next_at = m + ROTATE_S                      # the headline just chosen stays for a full turn
        self.hint_until = m + 5
    def view(self, data, at, err, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        hint = m < self.hint_until
        if not data:
            return dict(wait=True, err=err, hint=hint)
        n = self.n = len(data)
        if ver != self.ver:                              # a new list: stay on the headline shown if it is still there
            self.ver = ver
            titles = [t for t, _ in data]
            self.idx = titles.index(self.shown) if self.shown in titles else 0
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        title, ts = data[self.idx]
        self.shown = title
        return dict(wait=False, err=bool(err), hint=hint, title=title, i=self.idx + 1, n=n, paused=self.paused,
                    age=age(max(0, int(now - ts)) // 60 * 60) if ts else "", old=now - at > 3 * POLL_S)
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver)

def hint():
    """The key hint, shortened until it fits the line (inside the carousel the chords are wider)."""
    a, b = ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)
    for h in ("%s NEXT  %s PAUSE" % (a, b), "%s NEXT %s PAUSE" % (a, b), "%s NEXT %s STOP" % (a, b), "%s NEXT" % a):
        if smooth_width(h, 7) <= R - L + 1:
            return h
    return a

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "BBC NEWS", 10, 12, ACCENT, 0.17)
        csmooth(cv, "WORLD", 32, 12, LABEL)
        note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, "FEEDS.BBCI.CO.UK", GRAY2)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "BBC NEWS", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["n"]), SYS_ORANGE if warn else LABEL2)
    size, lines, _ = fit_block(s["title"], BOX_W, BOX_H, TYPE)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        csmooth(cv, ln, y, size, LABEL, 0.15)
        y += pitch
    if s["hint"]:
        footer(cv, hint())
    else:
        foot = "  ".join(x for x in (s["age"], "PAUSED" if s["paused"] else "") if x)
        footer(cv, foot, SYS_ORANGE if s["paused"] else GRAY1)
    return cv

# the head of a real feed answer (trimmed), plus items that test the parser
SAMPLE = """<?xml version="1.0" encoding="UTF-8"?><rss xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:atom="http://www.w3.org/2005/Atom" version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title><![CDATA[BBC News]]></title><description><![CDATA[BBC News - World]]></description>
<link>https://www.bbc.co.uk/news/world</link><lastBuildDate>Wed, 02 Dec 2026 06:16:41 GMT</lastBuildDate><ttl>15</ttl>
<item><title><![CDATA[Storm brings record snowfall to northern Japan]]></title>
<description><![CDATA[More than two metres fell in a day.]]></description>
<link>https://www.bbc.co.uk/news/articles/a1</link><pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate>
<media:thumbnail width="240" height="133" url="https://ichef.bbci.co.uk/a.png"/></item>
<item><title><![CDATA[Leaders agree ‘historic’ ocean treaty after decade of talks – what happens next?]]></title>
<pubDate>Wed, 02 Dec 2026 03:10:00 GMT</pubDate></item>
<item><title>Café owner wins £2m prize &amp; gives it away</title><pubDate>Mon, 30 Nov 2026 09:00:00 +0100</pubDate></item>
<item><title><![CDATA[Storm brings record snowfall to northern Japan]]></title>
<pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate></item>
<item><title>   </title><pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate></item>
<item><description>no title at all</description></item>
<item><title>Comet visible to naked eye this week</title><pubDate>not a date</pubDate></item>
<item><title>Watch: Rare white whale filmed off Iceland</title></item>
</channel></rss>"""
SAMPLE_NOW = 1796192201.0                                # 2026-12-02 06:16:41 GMT, when the sample was built

class FakeClock:
    def __init__(self, wall=SAMPLE_NOW):
        self.t, self.w0 = 1000.0, wall - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t

def _app():
    c = FakeClock()
    a = App(now=c.wall, mono=c.mono, persist=False)
    a.hint_until = 0
    return a, c

def previews():
    data = parse(SAMPLE)
    a, c = _app()
    one = a.view(data, c.wall(), "", 1)
    c.t += ROTATE_S
    two = a.view(data, c.wall(), "", 1)
    a.on_key("F9"); a.on_key("F11"); a.hint_until = 0
    three = a.view(data, c.wall(), "", 1)
    return [("1_headline.png", one), ("2_long.png", two), ("3_paused.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    data = parse(SAMPLE)
    check("headlines in feed order, without repeats and empty ones", [t for t, _ in data],
          ["STORM BRINGS RECORD SNOWFALL TO NORTHERN JAPAN",
           "LEADERS AGREE 'HISTORIC' OCEAN TREATY AFTER DECADE OF TALKS - WHAT HAPPENS NEXT?",
           "CAFE OWNER WINS GBP 2M PRIZE & GIVES IT AWAY", "COMET VISIBLE TO NAKED EYE THIS WEEK",
           "WATCH: RARE WHITE WHALE FILMED OFF ICELAND"])
    check("dates, with a time zone, unreadable and missing", [ts for _, ts in data],
          [1796191481, 1796181000, 1796025600, 0, 0])
    check("bytes parse too, and the limit holds", [t for t, _ in parse(SAMPLE.encode("utf-8"), 2)], [t for t, _ in data[:2]])
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>", "<rss><channel><item>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    check("clean()", [clean(x) for x in ("Zürich — “quoted”; 50% [live]", None, 12, "日本 a\tb\nc", "a|b ~ c")],
          ["ZURICH - 'QUOTED', 50% (LIVE)", "", "", "A B C", "A/B C"])
    check("clip()", (clip("NO DATA: " + "X" * 40, 60, 7)[:10], smooth_width(clip("W" * 40, 60, 7), 7) <= 60, clip("", 9, 7),
                     smooth_width(hint(), 7) <= R - L + 1), ("NO DATA: X", True, "", True))
    check("age()", [age(x) for x in (0, 59, 60, 3599, 3600, 86399, 86400, 200000)],
          ["JUST NOW", "JUST NOW", "1M AGO", "59M AGO", "1H AGO", "23H AGO", "1D AGO", "2D AGO"])
    size, lines, whole = fit_block("SHORT ONE", BOX_W, BOX_H, TYPE)
    check("a short headline is large", (size, lines, whole), (14, ["SHORT ONE"], True))
    for text in [t for t, _ in data] + ["A" * 70, "WORD " * 60, "SUPERCALIFRAGILISTICEXPIALIDOCIOUS " * 3, "X"]:
        size, lines, whole = fit_block(text, BOX_W, BOX_H, TYPE)
        check("block fits the box: " + text[:16],
              (all(smooth_width(ln, size) <= BOX_W for ln in lines),
               len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
    check("too long: cut with dots", (fit_block("WORD " * 60, BOX_W, BOX_H, TYPE)[2],
                                      fit_block("WORD " * 60, BOX_W, BOX_H, TYPE)[1][-1][-3:]), (False, "..."))
    check("a long word needs cutting", (wrap_px("A" * 70, BOX_W, 7), len(wrap_px("A" * 70, BOX_W, 7, cut=True)) > 1),
          (None, True))
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"]), (True, "URLError"))
    v = a.view(data, c.wall(), "", 1)
    check("first headline", (v["i"], v["n"], v["age"], v["old"], v["paused"]), (1, 5, "12M AGO", False, False))
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, c.wall() - ROTATE_S, "", 1)["i"], 1)
    c.t += 1
    check("then the next", a.view(data, c.wall(), "", 1)["i"], 2)
    c.t += ROTATE_S * 4
    check("round the end, also after a long gap", a.view(data, c.wall(), "", 1)["i"], 1)
    a.on_key("F10")
    check("F10 goes back round the start", a.view(data, c.wall(), "", 1)["i"], 5)
    a.on_key("F9"); a.on_key("F9")
    c.t += ROTATE_S - 1
    v = a.view(data, c.wall(), "", 1)
    check("F9 goes on, and a chosen headline gets a full turn", (v["i"], v["hint"]), (2, False))
    a.on_key("F11"); c.t += ROTATE_S * 7
    v = a.view(data, c.wall(), "", 1)
    check("paused: it stays", (v["i"], v["paused"]), (2, True))
    a.on_key("F9")
    check("browsing works while paused", a.view(data, c.wall(), "", 1)["i"], 3)
    a.on_key("F11"); c.t += ROTATE_S
    v = a.view(data, c.wall(), "", 1)
    check("resumed", (v["i"], v["paused"]), (4, False))
    newer = [("FRESH STORY", 0)] + data
    check("a new list keeps the headline on screen", a.view(newer, c.wall(), "", 2)["i"], 5)
    check("unless it has gone", a.view(newer[:2], c.wall(), "", 3)["i"], 1)
    c.t += 3 * POLL_S + 1
    v = a.view(data, c.wall() - 3 * POLL_S - 1, "URLError", 4)
    check("old data is flagged", (v["old"], v["err"], v["wait"]), (True, True, False))
    b, c = _app()
    b.on_key("F9"); b.on_key("F10"); b.on_key("F11"); b.on_key("F5")
    v0 = b.view(None, 0.0, "")
    check("keys before any data do no harm", (b.idx, v0["wait"], v0["hint"]), (0, True, True))
    for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "")), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v, hint=True)), ("", dict(v, title="A" * 300, age=""))]:
        render(sn)
    print("worldnews sim:", "ok" if ok else "FAILED")
    return ok
