"""ROG AZOTH II Anime Today.

The anime episodes that air today, with the local air time and a countdown to the next one. A list of today's shows
(when today's are all over, tomorrow's first ones are added) or one show in large print. Titles in the original
language, romaji, English or Chinese; an optional list of followed titles filters everything.
Entries AniList marks as adult are always left out; Bangumi's calendar has no reliable rating field (only entries flagged
nsfw can be dropped). Chinese and Japanese titles are drawn with a Windows font (GDI).
Keys: hold INS (only INS chords are used, no ordinary key is ever taken):
  INS or INS+RIGHT next show   INS+LEFT previous   INS+ENTER list / big view   INS+ESC quit
  F8-F12 are not used and stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: AniList (graphql.anilist.co, public, no key) for the broadcast schedule; Bangumi (api.bgm.tv/calendar, public,
no key) for Chinese titles, or on its own as a list without air times. Each is asked at most every 30 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, calendar, html, re, unicodedata, urllib.error
# uses: net
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}     # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": None,
            "INS+UP": None, "INS+DOWN": None, "INS+1": None, "INS+2": None, "INS+3": None}
OPTIONS = {"source": "anilist", "title": "chinese", "traditional": True, "follow": [], "hide_ecchi": True, "view": "list"}
SOURCES = ("anilist", "bangumi")
TITLES = ("native", "romaji", "english", "chinese")
VIEWS = ("list", "big")
AL_URL, BGM_URL = "https://graphql.anilist.co", "https://api.bgm.tv/calendar"
UA = "azoth-animetoday/1.0.1 (ROG AZOTH II keyboard screen app)"      # names the app, nothing about the user
AL_QUERY = ("query($from:Int,$to:Int,$page:Int){Page(page:$page,perPage:50){pageInfo{hasNextPage}"
            "airingSchedules(airingAt_greater:$from,airingAt_lesser:$to,sort:TIME){id episode airingAt "
            "media{id isAdult countryOfOrigin genres title{romaji english native} synonyms}}}}")
REFRESH_S = {"anilist": 1800, "bangumi": 6 * 3600}      # never more often than every 30 minutes
SPACING_S, RETRY_S, RETRY_MAX_S = 60, 300, 1800         # between two tries; after a failure (doubling)
MAX_PAGES, PAGE_GAP_S = 10, 2.5                         # 2.5 s between pages stays under 30 requests a minute
DAYS_PLAIN, DAYS_FOLLOW = 2, 8                          # days of schedule asked for (a week when following titles)
ROWS, LATER, AUTO_S, OLD_S = 4, 6, 120, {"anilist": 2 * 3600, "bangumi": 24 * 3600}
MAX_FOLLOW, MAX_TITLE = 50, 120
LCMAP_SIMPLIFIED, LCMAP_TRADITIONAL = 0x02000000, 0x04000000
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
ACCENT = SYS_PINK

# ---------------------------------------------------------------- network and parsing
def request_json(url, body=None, timeout=20, limit=4_000_000):
    """GET, or POST when a body is given; https only, answer size limited."""
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("response too large")
    return json.loads(raw.decode("utf-8"))

def text_of(v):
    return " ".join(v.split())[:MAX_TITLE] if isinstance(v, str) else ""

def whole(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e11 else None

def parse_anilist(j):
    """One page of AniList's answer -> (entries, is there a next page). An entry is kept only when AniList says in so
    many words that it is not adult."""
    try:
        page = j["data"]["Page"]
        rows = page["airingSchedules"]
        more = bool((page.get("pageInfo") or {}).get("hasNextPage"))
    except (KeyError, TypeError, AttributeError):
        raise ValueError("unexpected answer")
    if not isinstance(rows, list):
        raise ValueError("unexpected answer")
    out = []
    for r in rows:
        m = r.get("media") if isinstance(r, dict) else None
        if not isinstance(m, dict) or m.get("isAdult") is not False:
            continue
        genres = m.get("genres") if isinstance(m.get("genres"), list) else []
        t, ep, sid = whole(r.get("airingAt")), whole(r.get("episode")), whole(r.get("id"))
        if t is None or sid is None or "Hentai" in genres:
            continue
        title = m.get("title") if isinstance(m.get("title"), dict) else {}
        syn = m.get("synonyms") if isinstance(m.get("synonyms"), list) else []
        e = dict(id=sid, t=t, ep=ep or 0, ecchi="Ecchi" in genres, syn=[text_of(x) for x in syn[:8] if text_of(x)],
                 mid=whole(m.get("id")) or 0, zh=m.get("countryOfOrigin") == "CN",
                 **{k: text_of(title.get(k)) for k in ("native", "romaji", "english")})
        if e["native"] or e["romaji"] or e["english"]:
            out.append(e)
    return out, more

def parse_bangumi(j):
    """Bangumi's weekly calendar -> entries with the weekday (1 = Monday). No air times and no episode numbers there."""
    if not isinstance(j, list):
        raise ValueError("unexpected answer")
    out = []
    for day in j:
        if not isinstance(day, dict):
            continue
        wd = whole((day.get("weekday") or {}).get("id")) if isinstance(day.get("weekday"), dict) else None
        for it in day.get("items") if isinstance(day.get("items"), list) else []:
            if wd not in range(1, 8) or not isinstance(it, dict) or it.get("nsfw"):
                continue
            col = it.get("collection") if isinstance(it.get("collection"), dict) else {}
            native, cn = (text_of(html.unescape(x)) if isinstance(x, str) else "" for x in (it.get("name"), it.get("name_cn")))
            e = dict(id=whole(it.get("id")) or 0, wd=wd, native=native, cn=cn,          # names come with "&amp;" and the like
                     doing=whole(col.get("doing")) or 0)
            if e["native"] or e["cn"]:
                out.append(e)
    if not out:
        raise ValueError("empty calendar")
    return out

def err_word(e):
    if isinstance(e, urllib.error.HTTPError):
        return "BUSY" if e.code == 429 else "HTTP %d" % e.code
    if isinstance(e, (OSError, urllib.error.URLError)):
        return "OFFLINE"
    return "BAD DATA" if isinstance(e, (ValueError, KeyError, TypeError, AttributeError)) else "ERROR"

def retry_after(e):
    try:
        return max(0, min(3600, int(e.headers.get("Retry-After", 0))))
    except (AttributeError, TypeError, ValueError):
        return 0

# ---------------------------------------------------------------- the feed: polite, keeps the last good answer
class Feed:
    def __init__(self, fetch=None, sleep=time.sleep, clock=time.time):
        self.fetch, self.sleep, self.clock = fetch or request_json, sleep, clock
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.cache, self.err, self.fails, self.tried, self.retry_at = {}, {}, {}, {}, {}
        self.want, self.ver, self.data_ver, self.stopping = {}, 0, 0, False
    def setup(self, want):
        """want: {"anilist": (start of today, days)} and / or {"bangumi": None}."""
        with self.lock:
            changed, self.want = want != self.want, dict(want)
        if changed:
            self.wake.set()
    def due(self, src, w, now):
        if now < self.retry_at.get(src, 0) or 0 <= now - self.tried.get(src, -1e12) < SPACING_S:
            return False
        c = self.cache.get(src)
        if c is None or not 0 <= now - c["at"] + 300 < REFRESH_S[src] + 300:
            return True
        if src == "anilist":                                  # the kept schedule must still cover today
            day, days = w
            return not (c["from"] <= day and c["to"] >= day + 86400 and c["days"] >= days)
        return False
    def get_anilist(self, day, days):
        to, items, page = day + days * 86400, [], 1
        while True:
            body = {"query": AL_QUERY, "variables": {"from": day - 1, "to": to, "page": page}}
            got, more = parse_anilist(self.fetch(AL_URL, body))
            items += got
            if not more or page >= MAX_PAGES:
                return {"from": day, "to": to, "days": days, "items": items}
            page += 1
            if not self.stopping:
                self.sleep(PAGE_GAP_S)
            if self.stopping:                                  # quitting: an error, so half a list is never kept
                raise InterruptedError("stopping")
    def step(self, now):
        """At most one source is fetched; returns its name, or None when nothing is due."""
        with self.lock:
            job = next(((s, w) for s, w in self.want.items() if self.due(s, w, now)), None)
            if job is None:
                return None
            self.tried[job[0]] = now
        src, w = job
        try:
            c = self.get_anilist(*w) if src == "anilist" else {"items": parse_bangumi(self.fetch(BGM_URL))}
            with self.lock:
                self.cache[src] = dict(c, at=now)
                self.err.pop(src, None); self.fails.pop(src, None); self.retry_at.pop(src, None)
                self.ver += 1; self.data_ver += 1
        except Exception as e:
            with self.lock:
                n = self.fails[src] = self.fails.get(src, 0) + 1
                wait = min(RETRY_S * 2 ** min(n - 1, 6), RETRY_MAX_S)
                self.retry_at[src] = now + max(wait, retry_after(e))
                self.err[src] = err_word(e)
                self.ver += 1
        return src
    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
    def _run(self):
        while True:
            self.wake.clear()
            if self.stopping:                                  # looked at after clear(), so a stop() is never slept through
                break
            try:
                self.step(self.clock())
            except Exception:
                pass
            self.wake.wait(5)
    def get(self):
        with self.lock:
            return dict(self.cache), dict(self.err), self.ver

def clean_cache(v):
    """The saved answers, keeping only what has the expected shape."""
    out = {}
    need = {"anilist": {"id": int, "t": int, "ep": int, "ecchi": bool, "syn": list, "native": str, "romaji": str,
                        "english": str},
            "bangumi": {"id": int, "wd": int, "native": str, "cn": str, "doing": int}}
    for src, shape in need.items():
        c = v.get(src) if isinstance(v, dict) else None
        if not isinstance(c, dict) or not isinstance(c.get("items"), list) or not isinstance(c.get("at"), (int, float)):
            continue
        if src == "anilist" and not all(isinstance(c.get(k), int) for k in ("from", "to", "days")):
            continue
        items = [e for e in c["items"] if isinstance(e, dict) and all(type(e.get(k)) is t for k, t in shape.items())]
        out[src] = dict(c, items=items)
    return out

# ---------------------------------------------------------------- titles, following, time
QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": "", "\u201d": "", "\u2013": "-", "\u2014": "-",
                        "\u00d7": "X", "\uff01": "!", "\uff1f": "?", "\uff1a": ":"})
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s or "").casefold() if c.isalnum())

# "2nd Season", "Season 2", "第2期" and "第2季" name the same thing: AniList and Bangumi do not always agree on the form
SEASON = re.compile(r"(\d+)\s*(?:st|nd|rd|th)\s+season|(?:season|シーズン)\s*(\d+)|第\s*(\d+)\s*(?:期|季|シーズン|シリーズ)", re.I)

def match_key(s):
    """A title reduced for finding it in the other source."""
    s = unicodedata.normalize("NFKC", s or "")
    return norm(SEASON.sub(lambda m: " s%s " % next(g for g in m.groups() if g), s))

def one_per_drop(entries):
    """A whole season put out at once is one row ("EP 1-7"), not seven."""
    out, seen = [], {}
    for e in sorted(entries, key=lambda e: (e["t"], e["ep"], e["id"])):
        first = seen.get((e.get("mid"), e["t"])) if e.get("mid") else None
        if first is None:
            seen[(e.get("mid"), e["t"])] = e
            out.append(e)
        elif e["ep"] > first["ep"]:
            first["ep_to"] = e["ep"]
    return out

def episodes(e):
    if not e.get("ep"):
        return ""
    return "EP %d-%d" % (e["ep"], e["ep_to"]) if e.get("ep_to") else "EP %d" % e["ep"]

def ascii_only(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(QUOTES)).upper()
    return " ".join("".join(c for c in s if c in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def follow_lines(v):
    out = [x.strip() for x in v if isinstance(x, str) and len(norm(x)) >= 2 and not x.strip().startswith("#")] \
        if isinstance(v, list) else []
    return out[:MAX_FOLLOW]

def followed(entry, needles):
    names = [entry.get(k, "") for k in ("native", "romaji", "english", "cn", "shown_cn")] + entry.get("syn", [])
    hay = [norm(n) for n in names if n]
    return any(n in h for n in needles for h in hay)

ORDER = {"native": ("native", "romaji", "english", "shown_cn"), "romaji": ("romaji", "english", "native", "shown_cn"),
         "english": ("english", "romaji", "native", "shown_cn"), "chinese": ("shown_cn", "native", "romaji", "english")}

def day_start(now, k, localtime, mktime):
    """The time stamp of local midnight, k days from today."""
    t = localtime(now)
    return int(mktime((t[0], t[1], t[2] + k, 0, 0, 0, 0, 0, -1)))

def countdown(secs):
    """'45M', '2H 05M', '3D 4H' until an air time."""
    m = max(1, int(-(-secs // 60)))
    if m < 60:
        return "%dM" % m
    return "%dH %02dM" % divmod(m, 60) if m < 1440 else "%dD %dH" % (m // 1440, m % 1440 // 60)

def aired(secs):
    m = int(secs // 60)
    return "ON NOW" if m < 1 else "AIRED %s AGO" % ("%dM" % m if m < 60 else "%dH" % (m // 60))

def win_chinese(s, flag):
    """Simplified <-> traditional characters with Windows' own table (character by character); unchanged elsewhere."""
    try:
        f = ctypes.windll.kernel32.LCMapStringW
        f.restype = ctypes.c_int
        f.argtypes = [wt.DWORD, wt.DWORD, wt.LPCWSTR, ctypes.c_int, wt.LPWSTR, ctypes.c_int]
        buf = ctypes.create_unicode_buffer(len(s) * 2 + 4)
        return buf.value if f(0x0804, flag, s, -1, buf, len(buf)) > 0 and buf.value else s
    except Exception:
        return s

# ---------------------------------------------------------------- text: Latin in the kit typeface, others through GDI
def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 for c in s):
        return "Malgun Gothic"
    return "Meiryo" if any(0x3041 <= ord(c) <= 0x30FA for c in s) else "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: characters beyond U+FFFF take two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) into a bitmap in memory, read back as rows of coverage
    digits 0-f. No window is opened. Built only when needed; any failure leaves the app with the kit typeface."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)]),
                              ("GdiFlush", wt.BOOL, [])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.fonts = gdi32, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def _size(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx, sz.cy
    def width(self, s, px):
        return self._size(s, px)[0]
    def raster(self, s, px):
        cx, cy = self._size(s, px)
        w, h = min(cx, self.WB), min(cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish drawing before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[c][0] if c in g else px // 2 for c in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for c in s:
            adv, rr = g.get(c, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def trim(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_fit(measure, s, width, maxlines, words):
    """Lines of at most `width` pixels, broken at spaces (`words`) or between any characters; the last ends in '..'."""
    lines, cur = [], ""
    for part in (s.split(" ") if words else list(s)):
        cand = (cur + " " + part) if words and cur else cur + part
        if cur and measure(cand) > width:
            lines.append(cur.rstrip())
            cur = part.lstrip()
        else:
            cur = cand
    lines.append(cur.rstrip())
    lines = [x for x in lines if x]
    if len(lines) > maxlines:
        lines, rest = lines[:maxlines], True
    else:
        rest = False
    for i, ln in enumerate(lines):
        cut = rest and i == len(lines) - 1
        if cut or measure(ln) > width:
            while ln and measure(ln + "..") > width:
                ln = ln[:-1]
            lines[i] = ln.rstrip() + ".."
    return lines

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, localtime=time.localtime, mktime=time.mktime, fetch=None,
                 options=None, text=None, convert=None):
        self.persist, self.now, self.localtime, self.mktime = persist, now, localtime, mktime
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.convert = convert or (win_chinese if persist else (lambda s, flag: s))
        d = {"view": "", "view_seen": "", "cache": {}}
        self.s = load_settings(d) if persist else d
        self.feed = Feed(fetch, clock=now)
        self.feed.cache = clean_cache(self.s["cache"])
        self.saved_ver = 0
        self.text, self.text_ready, self.rasters, self.memo = text, text is not None, {}, (None, [])
        self.opt, self.opt_at, self.hint_until = dict(OPTIONS), -1e12, now() + 8
        self.sel_id, self.sel_until = None, 0.0
        self.scroll = (None, 0.0)                              # (the selected row's id, since when it is selected)
        self.reload(now())
    def reload(self, now):
        """The store page's settings, every few seconds. Anything not on offer falls back to the default."""
        self.opt_at = now
        o = self.options()
        o = o if isinstance(o, dict) else {}
        pick = lambda k, ok: o.get(k) if o.get(k) in ok else OPTIONS[k]
        flag = lambda k: o.get(k) if isinstance(o.get(k), bool) else OPTIONS[k]
        self.opt = dict(source=pick("source", SOURCES), title=pick("title", TITLES), view=pick("view", VIEWS),
                        traditional=flag("traditional"), hide_ecchi=flag("hide_ecchi"),
                        follow=follow_lines(o.get("follow")))
        if self.s["view_seen"] != self.opt["view"] or self.s["view"] not in VIEWS:
            self.s["view_seen"] = self.s["view"] = self.opt["view"]
        self.want(now)
    def want(self, now):
        day = day_start(now, 0, self.localtime, self.mktime)
        w = {}
        if self.opt["source"] == "anilist":
            w["anilist"] = (day, DAYS_FOLLOW if self.opt["follow"] else DAYS_PLAIN)
        if (self.opt["source"] == "bangumi" or self.opt["title"] == "chinese"
                or any(needs_font(x) for x in self.opt["follow"])):   # Chinese names to follow come only from Bangumi
            w["bangumi"] = None
        self.feed.setup(w)
    def start(self):
        self.feed.start()
    def stop(self):
        self.feed.stopping = True
        self.feed.wake.set()
        t = getattr(self.feed, "thread", None)
        if t:
            t.join(5)                  # exiting while it is still inside OpenSSL can crash the interpreter
    def save(self):
        if self.persist:
            self.s["cache"] = self.feed.get()[0]
            save_settings(self.s)
    def entries(self, cache, ver):
        """The chosen source's entries with their Chinese title, filtered and sorted; rebuilt only when needed."""
        o = self.opt
        key = (ver, o["source"], o["traditional"], o["hide_ecchi"], tuple(o["follow"]))
        if self.memo[0] == key:
            return self.memo[1]
        show_cn = (lambda s: self.convert(s, LCMAP_TRADITIONAL) if s and o["traditional"] else s)
        out = []
        if o["source"] == "anilist":
            names = {match_key(e["native"]): e["cn"] for e in cache.get("bangumi", {}).get("items", []) if e["cn"]}
            names.pop("", None)
            for e in cache.get("anilist", {}).get("items", []):
                if not (o["hide_ecchi"] and e["ecchi"]):
                    cn = names.get(match_key(e["native"]), "") or names.get(match_key(e["romaji"]), "")
                    if not cn and e.get("zh") and needs_font(e["native"]):     # a Chinese show: its own name is Chinese
                        cn = e["native"]
                    out.append(dict(e, cn=cn))
            out = one_per_drop(out)
        else:
            out = [dict(e, romaji="", english="") for e in cache.get("bangumi", {}).get("items", [])]
        for e in out:
            e["shown_cn"] = show_cn(e["cn"])
        if o["follow"]:
            needles = {norm(x) for line in o["follow"]
                       for x in (line, self.convert(line, LCMAP_SIMPLIFIED), self.convert(line, LCMAP_TRADITIONAL))}
            needles.discard("")
            out = [e for e in out if followed(e, needles)]
        out.sort(key=(lambda e: (e["t"], e["romaji"], e["id"])) if o["source"] == "anilist" else
                 (lambda e: (e["wd"], -e["doing"])))
        self.memo = (key, out)
        return out
    def day_list(self, now):
        """(what today's list shows, the cache, the errors). None instead of a list: no usable data yet."""
        cache, err, ver = self.feed.get()
        src = self.opt["source"]
        c = cache.get(src)
        d0 = day_start(now, 0, self.localtime, self.mktime)
        if c is None or (src == "anilist" and c["to"] <= d0):
            return None, cache, err
        all_ = self.entries(cache, ver)
        if src == "bangumi":
            wd = self.localtime(now)[6] + 1
            return [e for e in all_ if e["wd"] == wd], cache, err
        d1 = day_start(now, 1, self.localtime, self.mktime)
        day = [e for e in all_ if d0 <= e["t"] < d1]
        if not any(e["t"] > now for e in day):
            day += [e for e in all_ if e["t"] >= d1][:LATER]
        return day, cache, err
    def index(self, items, now):
        """The selected row: the one chosen with the keys, else (and after a while again) the next to air."""
        if now < self.sel_until:
            for i, e in enumerate(items):
                if e["id"] == self.sel_id:
                    return i
        if self.opt["source"] == "bangumi":
            return 0
        return next((i for i, e in enumerate(items) if e["t"] > now), max(0, len(items) - 1))
    def on_key(self, key):
        now = self.now()
        self.hint_until = now + 5
        if key in ("F13", "F14"):
            items = self.day_list(now)[0]
            if items:
                i = (self.index(items, now) + (1 if key == "F13" else -1)) % len(items)
                self.sel_id, self.sel_until = items[i]["id"], now + AUTO_S
        elif key == "F15":
            self.s["view"] = VIEWS[(VIEWS.index(self.s["view"]) + 1) % len(VIEWS)]
            self.save()
    # ------------------------------------------------------------ text items
    def title_of(self, e, gdi):
        """The title to show in the chosen language; without a Windows font, the first one in Latin letters."""
        for k in ORDER[self.opt["title"]]:
            if e.get(k) and (gdi or not needs_font(e[k])):
                return e[k]
        for k in ("romaji", "english", "native", "shown_cn"):
            if e.get(k) and not needs_font(e[k]) and ascii_only(e[k]):
                return e[k]
        return "TITLE #%d" % e["id"]
    def gdi(self, e):
        if not self.text_ready and any(needs_font(e.get(k, "")) for k in ORDER[self.opt["title"]]):
            self.text, self.text_ready = windows_text(), True
        return self.text
    def raster(self, s, px):
        key = (s, px)
        if key not in self.rasters:
            if len(self.rasters) > 200:
                self.rasters.clear()
            self.rasters[key] = self.text.raster(s, px)
        return self.rasters[key]
    def items_for(self, e, width, maxlines):
        """The title as drawable items: ("R", width, rows, px) through the Windows font, else ("S", text, size).
        With maxlines 1 and width 0 nothing is cut (the list scrolls the selected row)."""
        px, size = (11, 7) if maxlines == 1 else (12, 8)
        s = self.title_of(e, self.gdi(e) is not None)
        if needs_font(s) and self.text is not None:
            try:
                measure = lambda t: self.text.width(t, px)
                if maxlines == 1:
                    while len(s) > 1 and measure(s) > 250:
                        s = s[:-1]
                    lines = [s] if not width or measure(s) <= width else wrap_fit(measure, s, width, 1, False)
                elif measure(s) <= width:
                    lines = [s]
                else:                                          # two lines: broken at a space when that fits, not "... / X"
                    cuts = [(s[:i], s[i + 1:]) for i, c in enumerate(s) if c == " "]
                    cuts = [c for c in cuts if measure(c[0]) <= width and measure(c[1]) <= width]
                    lines = list(min(cuts, key=lambda c: max(map(measure, c)))) if cuts else \
                        wrap_fit(measure, s, width, maxlines, False)
                return [("R",) + self.raster(ln, px) + (px,) for ln in lines]
            except Exception:
                self.text = None                               # GDI failed: the kit typeface from now on
                return self.items_for(e, width, maxlines)
        a = ascii_only(s) or "TITLE #%d" % e["id"]
        if maxlines == 1:
            return [("S", a[:80], size)]
        lines = wrap_fit(lambda t: smooth_width(t, size), a, width, maxlines, True)
        if lines and lines[-1].endswith(".."):                 # does not fit: one size smaller
            size = 7
            lines = wrap_fit(lambda t: smooth_width(t, size), a, width, maxlines, True)
        return [("S", ln, size) for ln in lines]
    # ------------------------------------------------------------ the picture
    def when(self, e, now, d1):
        """(short column text, long text for the line below) of one row."""
        lt = self.localtime(e["t"])
        hm, wd = "%02d:%02d" % (lt[3], lt[4]), WEEKDAYS[lt[6]]
        ep = episodes(e) + " - " if e["ep"] else ""
        if e["t"] >= d1:
            return wd, "%s%s %s" % (ep, wd, hm)
        return hm, ep + ("IN " + countdown(e["t"] - now) if e["t"] > now else aired(now - e["t"]))
    def snapshot(self):
        now = self.now()
        if now - self.opt_at >= 5 or now < self.opt_at:
            self.reload(now)
        else:
            self.want(now)
        if self.persist and self.feed.data_ver != self.saved_ver:
            self.saved_ver = self.feed.data_ver
            self.save()
        items, cache, err = self.day_list(now)
        src = self.opt["source"]
        lt = self.localtime(now)
        date = "%s %d/%d" % (WEEKDAYS[lt[6]], lt[1], lt[2])
        hint = now < self.hint_until
        base = dict(date=date, hint=hint, phase=int(now) // 3 % 2 if hint else 0, src=src)
        if items is None:
            word = err.get(src, "")
            return dict(base, mode="nodata" if word else "loading", err=word)
        old = now - cache[src]["at"] > OLD_S[src]
        note = ""
        if old and err.get(src):
            note = "OLD DATA - " + err[src]
        elif src == "anilist" and self.opt["title"] == "chinese" and "bangumi" not in cache and err.get("bangumi"):
            note = "NO CHINESE: " + err["bangumi"]
        base.update(old=old, note=note)
        if not items:
            return dict(base, mode="empty", following=bool(self.opt["follow"]))
        sel = self.index(items, now)
        d1 = day_start(now, 1, self.localtime, self.mktime)
        e = items[sel]
        if self.s["view"] == "big":
            big = dict(base, mode="big", pos=sel + 1, n=len(items), title=self.items_for(e, R - L + 1, 2))
            if src == "bangumi":
                return dict(big, ep="", at="", main="AIRS TODAY", soon=False)
            lt = self.localtime(e["t"])
            at = "%02d:%02d" % (lt[3], lt[4])
            if e["t"] >= d1:
                at = "%s %s" % (WEEKDAYS[lt[6]], at)
            soon = e["t"] > now
            return dict(big, ep=episodes(e), at=at, soon=soon,
                        main="IN " + countdown(e["t"] - now) if soon else aired(now - e["t"]))
        top = max(0, min(sel - 1, len(items) - ROWS))
        nxt = next((i for i, x in enumerate(items) if x.get("t", 0) > now), -1) if src == "anilist" else -1
        rows, info = [], ""
        for i in range(top, min(top + ROWS, len(items))):
            x = items[i]
            col, long = self.when(x, now, d1) if src == "anilist" else ("", "")
            state = "next" if i == nxt else "past" if src == "anilist" and x["t"] <= now else "soon"
            off = 0
            room = R - (L + (30 if col else 9)) + 1
            title = self.items_for(x, 0 if i == sel else room, 1)[0]
            if i == sel:
                info = long
                if self.scroll[0] != x["id"] or now < self.scroll[1]:
                    self.scroll = (x["id"], now)
                over = item_width(title) - room
                if over > 0:                                   # starts at the beginning, rests 2 s, then scrolls
                    off = max(0, int(now - self.scroll[1]) - 2) * 8 % (item_width(title) + 24)
            rows.append((col, title, state, i == sel, off))
        return dict(base, mode="list", pos=sel + 1, n=len(items), rows=rows, info=info)

# ---------------------------------------------------------------- drawing
def item_width(it):
    return it[1] if it[0] == "R" else smooth_width(it[1], it[2])

def draw_item(cv, it, x, y, color, lo=X0, hi=X1):
    """A text item with its left edge at x, only columns lo..hi painted. Raster glyphs sit lower in their box."""
    if it[0] == "R":
        for dy, row in enumerate(it[2]):
            for dx, ch in enumerate(row):
                if ch != "0" and lo <= x + dx <= hi:
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)
        return
    tmp = Canvas()
    draw_smooth(tmp, it[1], x, y, it[2], color)
    for yy in range(max(0, y - 2), min(H, y + it[2] + 4)):
        i, j = (yy * W + lo) * 3, (yy * W + hi + 1) * 3
        for k in range(i, j, 3):
            if any(tmp.px[k:k + 3]):
                cv.px[k:k + 3] = tmp.px[k:k + 3]

def centred(cv, it, y, color):
    if it[0] == "R":
        draw_item(cv, it, max(L, int(CX - it[1] / 2)), y, color)
    else:
        csmooth(cv, it[1], y, it[2], color)

def hint_text(phase):
    if phase:
        return "%s VIEW" % ins_label("F15", INS_KEYS)
    return "%s NEXT  %s PREV" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS))

def footer_fit(cv, s, color):
    size = fit_size(s, R - L + 1, (7,))
    footer(cv, trim(s, R - L + 1, size), color)

def render(s):
    cv = Canvas()
    mode = s["mode"]
    header(cv, "ANIME", ACCENT, "OLD" if s.get("old") else s["date"], SYS_ORANGE if s.get("old") else LABEL2)
    if mode in ("loading", "nodata", "empty"):
        cv.ring(CX, 30, 13, 1.6, GRAY4)
        cv.polyline([(CX, 23), (CX, 30), (CX + 6, 33)], 1.6, SYS_ORANGE if mode == "nodata" else GRAY1)
        if mode == "loading":
            big, small = "LOADING", ("BANGUMI" if s["src"] == "bangumi" else "ANILIST")
        elif mode == "nodata":
            big, small = "NO DATA", "%s - RETRYING" % s["err"]
        elif s["following"]:
            big, small = "NONE OF YOURS", "CHECK FOLLOW LIST"
        else:
            big, small = "NOTHING TODAY", "NO EPISODES LISTED"
        csmooth(cv, big, 50, fit_size(big, R - L + 1, (10, 9, 8), 0.17), LABEL, 0.17)
        csmooth(cv, trim(small, R - L + 1, 7), 65, 7, GRAY1)
        if s["hint"]:
            footer(cv, hint_text(s["phase"]))
        return cv
    if mode == "big":
        y = 14 if len(s["title"]) > 1 else 21                # one line sits midway above the episode row
        for it in s["title"]:
            centred(cv, it, y, LABEL)
            y += 13
        if s["ep"]:
            draw_smooth(cv, s["ep"], L, 41, 8, LABEL2, 0.16)
        if s["at"]:
            rsmooth(cv, s["at"], R, 41, 8, ACCENT, 0.16)
        size = fit_size(s["main"], R - L + 1, (18, 16, 14, 12, 10, 9), 0.17)
        col = SYS_GREEN if s["soon"] else LABEL if s["main"] == "AIRS TODAY" else LABEL2
        csmooth(cv, s["main"], 53 + (18 - size) // 2, size, col, 0.17)
        if s["hint"]:
            footer(cv, hint_text(s["phase"]))
        elif s["note"]:
            footer_fit(cv, s["note"], SYS_ORANGE)
        else:
            footer_fit(cv, "%d/%d - %s" % (s["pos"], s["n"], "BANGUMI" if s["src"] == "bangumi" else "ANILIST"), GRAY2)
        return cv
    for i, (col, title, state, sel, off) in enumerate(s["rows"]):
        y = 13 + i * 15
        if sel:
            cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, 15, 4, GRAY5)
        ink = GRAY2 if state == "past" and not sel else LABEL
        x = L + 30 if col else L + 9
        if col:
            draw_smooth(cv, col, L, y + 3, 7, ACCENT if state == "next" else GRAY2 if state == "past" else LABEL2, 0.16)
        else:
            cv.dot(L + 3, y + 6, 2.2, ACCENT)
        if off:
            span = item_width(title) + 24
            for sx in (x - off, x - off + span):
                draw_item(cv, title, sx, y + 3, ink, x, R)
        elif title[0] == "S":
            draw_smooth(cv, trim(title[1], R - x + 1, title[2]), x, y + 3, title[2], ink)
        else:
            draw_item(cv, title, x, y + 3, ink, x, R)
    if s["hint"]:
        footer(cv, hint_text(s["phase"]))
    elif s["note"]:
        footer_fit(cv, s["note"], SYS_ORANGE)
    elif s["info"]:
        footer_fit(cv, s["info"], LABEL2)
    else:
        foot = "%d/%d - BANGUMI, NO TIMES" % (s["pos"], s["n"]) if s["src"] == "bangumi" else ""
        if smooth_width(foot, 7) > R - L + 1:
            foot = "%d/%d - NO AIR TIMES" % (s["pos"], s["n"])
        footer_fit(cv, foot, GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the made-up Chinese sample titles (WenQuanYi Zen Hei, 11 and 12 px), so that the previews can show Chinese
# without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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")

T0 = 1798200000                                 # a fixed Friday, 2026-12-25 12:00 UTC, for samples and checks

def sample_entry(i, mins, ep, native, romaji, english="", ecchi=False, syn=()):
    return dict(id=i, t=T0 + mins * 60, ep=ep, ecchi=ecchi, syn=list(syn), native=native, romaji=romaji, english=english)

def sample_cache():
    """Made-up shows: nothing here is a real title or a real schedule."""
    al = [sample_entry(1, -150, 11, "星降る学園", "Hoshifuru Gakuen", "Starfall Academy"),
          sample_entry(2, 45, 5, "月あかりベーカリー", "Tsukiakari Bakery", "Moonlit Bakery"),
          sample_entry(3, 125, 12, "雲の郵便屋", "Kumo no Yuubinya", "Cloud Courier"),
          sample_entry(4, 330, 3, "深海図書館", "Shinkai Toshokan", "Deep Sea Library"),
          sample_entry(5, 1500, 8, "からくり庭園", "Karakuri Teien", "Clockwork Garden")]
    names = (("星降る学園", "星降學園"), ("月あかりベーカリー", "月光麵包店"), ("雲の郵便屋", "雲端郵差"),
             ("深海図書館", "深海圖書館"), ("からくり庭園", "機巧庭院"), ("風車町の午後", "風車小鎮的午後"))
    bgm = [dict(id=100 + i, wd=5, native=n, cn=c, doing=90 - i) for i, (n, c) in enumerate(names)]
    return {"anilist": dict(items=al, at=T0 - 300, days=2, **{"from": T0 - 43200, "to": T0 - 43200 + 2 * 86400}),
            "bangumi": dict(items=bgm, at=T0 - 300)}

def sample_app(opts=None, at=T0, cache=None, text=None):
    clock = [float(at)]
    o = dict(OPTIONS, **(opts or {}))
    def fetch(url, body=None):
        raise OSError("no network in checks")
    a = App(persist=False, now=lambda: clock[0], localtime=time.gmtime, mktime=calendar.timegm, fetch=fetch,
            options=lambda: o, text=text)
    a.feed.cache = sample_cache() if cache is None else cache
    a.feed.ver += 1
    a.hint_until = 0.0
    return a, clock

def previews():
    glyphs = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    a, _ = sample_app(text=glyphs)
    one = a.snapshot()
    b, _ = sample_app({"view": "big"}, text=glyphs)
    two = b.snapshot()
    c, _ = sample_app({"source": "bangumi"}, text=glyphs)
    c.hint_until = T0 + 5
    three = c.snapshot()
    return [("1_list.png", one), ("2_big.png", two), ("3_bangumi.png", three)]

class BoxText:
    """For the checks: every character a full box as wide as the font is high."""
    def width(self, s, px):
        return sum(px if ord(c) > 0x2E7F else 7 for c in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def al_json(rows, more=False):
    return {"data": {"Page": {"pageInfo": {"hasNextPage": more}, "airingSchedules": rows}}}

def al_row(i, t, adult=False, genres=(), **title):
    return {"id": i, "episode": 2, "airingAt": t,
            "media": {"id": i, "isAdult": adult, "genres": list(genres), "synonyms": ["Alt %d" % i],
                      "title": dict({"romaji": "Show %d" % i, "english": None, "native": "番組%d" % i}, **title)}}

def outside(cv):
    """Pixels painted outside the safe area."""
    return sum(1 for y in range(H) for x in range(W) if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # never in the way of typing
    check("chord-only keys", all(0x7C <= k <= 0x7F for k in KEYS), True)
    check("F12 left alone", QUIT_KEY, False)
    check("chords point at keys", [v for v in INS_KEYS.values() if v and v not in KEYS.values()], [])
    check("key table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14",
                                                   "INS+ENTER": "F15", "INS+ESC": "QUIT"})
    # parsing
    got, more = parse_anilist(al_json([al_row(1, T0), al_row(2, T0, adult=True), al_row(3, T0, adult=None),
                                       al_row(4, T0, genres=["Hentai"]), al_row(5, T0, genres=["Ecchi"]),
                                       {"id": 6, "airingAt": T0}, None, al_row(7, "x")], True))
    check("only entries marked not adult", ([e["id"] for e in got], more), ([1, 5], True))
    check("fields", (got[0]["native"], got[0]["english"], got[0]["ep"], got[0]["syn"], got[1]["ecchi"]),
          ("番組1", "", 2, ["Alt 1"], True))
    for bad in (None, [], {"data": None}, {"errors": [1]}, {"data": {"Page": {"airingSchedules": 3}}}):
        try:
            parse_anilist(bad); check("bad answer refused", bad, "ValueError")
        except ValueError:
            pass
    cal = [{"weekday": {"id": 5}, "items": [{"id": 9, "name": "深海図書館", "name_cn": "深海图书馆", "collection": {"doing": 7}},
                                            {"id": 10, "name": "x", "nsfw": True}, {"id": 11}, 3]},
           {"weekday": None, "items": [{"name": "y"}]}, "junk"]
    check("calendar", parse_bangumi(cal), [dict(id=9, wd=5, native="深海図書館", cn="深海图书馆", doing=7)])
    for bad in ({}, [], "x"):
        try:
            parse_bangumi(bad); check("bad calendar refused", bad, "ValueError")
        except ValueError:
            pass
    # shapes seen in the live answers: Bangumi escapes "&" in names; AniList tells the country and lists a season that
    # comes out all at once as one entry per episode; the two write season numbers differently
    cal = [{"weekday": {"en": "Fri", "cn": "星期五", "ja": "金耀日", "id": 5}, "items": [
        {"id": 1, "type": 2, "name": "Tom &amp; Jerry", "name_cn": "猫&amp;鼠", "summary": "", "air_weekday": 5},
        {"id": 2, "type": 2, "name": "黒い風車 2nd Season", "name_cn": "黑色风车 第二季", "collection": {"doing": 3}}]}]
    got = parse_bangumi(cal)
    check("escaped names", (got[0]["native"], got[0]["cn"]), ("Tom & Jerry", "猫&鼠"))
    check("season forms", [match_key(x) for x in ("黒い風車 第2期", "Show 3rd Season", "Show シーズン3")],
          [match_key("黒い風車 2nd Season"), "shows3", "shows3"])
    drop = [dict(al_row(20 + n, T0 + 600, native="紙の輪"), episode=n) for n in (3, 1, 2)]
    for r in drop:
        r["media"].update(id=900, countryOfOrigin="JP")
    home = al_row(30, T0 + 900, native="长风渡口")
    home["media"]["countryOfOrigin"] = "CN"
    old = al_row(31, T0 + 1200, native="黒い風車 第2期")
    c = dict(sample_cache(), bangumi={"items": got, "at": T0})
    c["anilist"]["items"] = parse_anilist(al_json(drop + [home, old]))[0]
    a, _ = sample_app(cache=clean_cache(c), text=BoxText())
    a.convert, a.feed.ver = (lambda t, flag: t.replace("长风", "長風") if flag == LCMAP_TRADITIONAL else t), a.feed.ver + 1
    items = a.day_list(T0)[0]
    check("one row for a season put out at once", [(e["id"], episodes(e)) for e in items],
          [(21, "EP 1-3"), (30, "EP 2"), (31, "EP 2")])
    check("Chinese names", [a.title_of(e, True) for e in items], ["紙の輪", "長風渡口", "黑色风车 第二季"])
    a.s["view"] = "big"
    check("episode range shown", (a.snapshot()["ep"], a.snapshot()["main"]), ("EP 1-3", "IN 10M"))
    two = a.items_for(dict(id=1, shown_cn="一二三四五六 七八九十一"), R - L + 1, 2)
    check("two lines break at the space", [it[1] for it in two], [72, 60])
    c["anilist"]["items"] = parse_anilist(al_json([al_row(1, T0 + 600, native="长" * 30), al_row(2, T0 + 900, native="风" * 30)]))[0]
    a, _ = sample_app({"title": "native"}, cache=c, text=BoxText())
    a.feed.ver += 1
    widths = [r[1][1] for r in a.snapshot()["rows"]]
    check("only the selected row is left long to scroll", (widths[0] > 200, widths[1] <= R - L - 29), (True, True))
    # the feed: at most every 30 minutes, pages, failures keep the old data and back off
    asked, answers, slept = [], [], []
    def fetch(url, body=None):
        asked.append((url, body))
        r = answers.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    f = Feed(fetch, slept.append)
    day = T0 - 43200
    f.setup({"anilist": (day, 2)})
    answers += [al_json([al_row(1, T0)], True), al_json([al_row(2, T0 + 60)])]
    check("first fetch, two pages", (f.step(T0), len(asked), slept, len(f.cache["anilist"]["items"])),
          ("anilist", 2, [PAGE_GAP_S], 2))
    check("query window", asked[0][1]["variables"], {"from": day - 1, "to": day + 2 * 86400, "page": 1})
    check("not again for 30 minutes", [f.step(T0 + s) for s in (1, 61, 1799)], [None] * 3)
    answers += [urllib.error.HTTPError(AL_URL, 429, "x", {"Retry-After": "900"}, None)]
    check("due after 30 minutes", f.step(T0 + 1800), "anilist")
    check("429 keeps data, waits", (f.err["anilist"], len(f.cache["anilist"]["items"]), f.step(T0 + 2699)), ("BUSY", 2, None))
    answers += [OSError("x"), ValueError("x"), al_json([])]
    check("retry after the pause", (f.step(T0 + 2700), f.err["anilist"], f.step(T0 + 2701)), ("anilist", "OFFLINE", None))
    check("doubling", (f.step(T0 + 3299), f.step(T0 + 3300), f.err["anilist"]), (None, "anilist", "BAD DATA"))
    check("then recovers", (f.step(T0 + 3300 + 1200), f.err), ("anilist", {}))
    f.setup({"anilist": (day + 86400, 2)})
    check("past midnight the kept days still do", f.step(T0 + 4600), None)
    f.setup({"anilist": (day, 8)})
    answers += [al_json([])]
    check("a longer window is fetched", f.step(T0 + 4700), "anilist")
    check("saved cache is checked", clean_cache({"anilist": {"items": [1, {"id": "x"}], "at": 1, "from": 0, "to": 1, "days": 1},
                                                 "bangumi": {"items": 3, "at": 1}, "junk": 1}),
          {"anilist": {"items": [], "at": 1, "from": 0, "to": 1, "days": 1}})
    # time
    check("countdown", [countdown(s) for s in (1, 60, 61, 3599, 3600, 7500, 90000)],
          ["1M", "1M", "2M", "1H 00M", "1H 00M", "2H 05M", "1D 1H"])
    check("aired", [aired(s) for s in (0, 59, 60, 3600, 7300)],
          ["ON NOW", "ON NOW", "AIRED 1M AGO", "AIRED 1H AGO", "AIRED 2H AGO"])
    check("midnight across a month", day_start(calendar.timegm((2026, 12, 31, 9, 0, 0)), 1, time.gmtime, calendar.timegm),
          calendar.timegm((2027, 1, 1, 0, 0, 0)))
    # the list and the keys
    a, clock = sample_app({"title": "romaji"})
    s = a.snapshot()
    check("list opens on the next show", (s["mode"], s["pos"], s["n"], s["info"]), ("list", 2, 4, "EP 5 - IN 45M"))
    check("rows", [(r[0], r[2], r[3]) for r in s["rows"]],
          [("09:30", "past", False), ("12:45", "next", True), ("14:05", "soon", False), ("17:30", "soon", False)])
    a.on_key("F13"); check("INS steps on", a.snapshot()["pos"], 3)
    a.on_key("F14"); a.on_key("F14"); a.on_key("F14"); check("back and round", a.snapshot()["pos"], 4)
    clock[0] += AUTO_S + 1
    check("returns to the next show by itself", a.snapshot()["pos"], 2)
    a.on_key("F15")
    s = a.snapshot()
    check("big view", (s["mode"], s["ep"], s["at"], s["main"], s["title"]),
          ("big", "EP 5", "12:45", "IN 43M", [("S", "TSUKIAKARI BAKERY", 8)]))
    a.on_key("F15"); check("and back", a.snapshot()["mode"], "list")
    clock[0] = T0 + 6 * 3600
    s = a.snapshot()
    check("today is over: tomorrow is added", (s["n"], s["info"], s["rows"][-1][0]), (5, "EP 8 - SAT 13:00", "SAT"))
    # a long title in the selected row scrolls from its start after a pause
    a, clock = sample_app({"title": "romaji"})
    a.feed.cache["anilist"]["items"][1]["romaji"] = "A VERY LONG ROMANISED TITLE " * 3
    a.feed.ver += 1
    offs = []
    for _ in range(4):
        offs.append(a.snapshot()["rows"][1][4])
        clock[0] += 1
    check("scroll", offs, [0, 0, 0, 8])
    # following
    a, _ = sample_app({"follow": ["cloud courier", "x", "# note", 5]})
    check("follow by the English title", [r[1] for r in a.snapshot()["rows"]], [("S", "KUMO NO YUUBINYA", 7)])
    a, _ = sample_app({"follow": ["深海圖書館"]}, text=BoxText())
    check("follow by the Chinese title", (a.snapshot()["n"], a.snapshot()["rows"][0][0]), (1, "17:30"))
    a, _ = sample_app({"follow": ["nothing like it"]})
    s = a.snapshot()
    check("follows nothing today", (s["mode"], s["following"]), ("empty", True))
    swap = lambda t, flag: t.replace("书", "書") if flag == LCMAP_TRADITIONAL else t.replace("書", "书")
    c = sample_cache()
    c["bangumi"]["items"] = [dict(id=1, wd=5, native="深海図書館", cn="深海图书馆", doing=1)]
    a, _ = sample_app({"follow": ["圖書"], "source": "bangumi"}, cache=c, text=BoxText())
    a.convert = lambda t, flag: t.replace("图书馆", "圖書館") if flag == LCMAP_TRADITIONAL else t.replace("圖書", "图书")
    check("simplified names, traditional follow line", a.snapshot()["n"], 1)
    check("conversion without Windows", win_chinese("书", LCMAP_TRADITIONAL) in ("书", "書"), True)
    # ecchi can be shown, adult never
    c = sample_cache()
    c["anilist"]["items"][1]["ecchi"] = True
    check("ecchi hidden by default", sample_app(cache=c)[0].snapshot()["n"], 3)
    check("ecchi shown when asked", sample_app({"hide_ecchi": False}, cache=c)[0].snapshot()["n"], 4)
    # titles
    e = dict(id=7, native="番組", romaji="Bangumi", english="Program's \u2019X\u2019", shown_cn="節目")
    for lang, want in zip(TITLES, ("番組", "Bangumi", "Program's \u2019X\u2019", "節目")):
        a, _ = sample_app({"title": lang})
        check("title " + lang, a.title_of(e, True), want)
    a, _ = sample_app({"title": "chinese"})
    check("no Windows font: Latin", a.title_of(e, False), "Bangumi")
    check("nothing Latin", a.title_of(dict(id=7, native="番組", shown_cn="節目"), False), "TITLE #7")
    check("curly quotes drawn", ascii_only("Journey\u2019s End"), "JOURNEY'S END")
    a, _ = sample_app({"title": "native"}, text=BoxText())
    check("CJK through the font", a.snapshot()["rows"][0][1][0], "R")
    class Broken(BoxText):
        def raster(self, s, px): raise OSError("gdi")
    a, _ = sample_app({"title": "native"}, text=Broken())
    check("a failing font falls back", (a.snapshot()["rows"][0][1], a.text), (("S", "HOSHIFURU GAKUEN", 7), None))
    # options that make no sense
    a, _ = sample_app({"source": "x", "title": 5, "view": None, "traditional": "yes", "hide_ecchi": 0, "follow": "abc"})
    check("clamped", a.opt, {k: OPTIONS[k] for k in a.opt})
    check("what is asked for", a.feed.want, {"anilist": (T0 - 43200, 2), "bangumi": None})
    a, _ = sample_app({"title": "romaji", "follow": ["sea"]})
    check("romaji needs no Bangumi; following asks a week", a.feed.want, {"anilist": (T0 - 43200, 8)})
    a, _ = sample_app({"source": "bangumi"})
    check("Bangumi only", (a.feed.want, a.snapshot()["n"]), ({"bangumi": None}, 6))
    # a Chinese follow line works whatever the title language: it makes Bangumi, the source of Chinese names, be asked
    def serve(url, body=None):
        if url == AL_URL:
            return al_json([al_row(1, T0 + 60, native="雲の郵便屋")])
        return [{"weekday": {"id": 5}, "items": [{"id": 9, "name": "雲の郵便屋", "name_cn": "雲端郵差"}]}]
    for lang in ("native", "romaji", "english"):
        a, _ = sample_app({"title": lang, "follow": ["雲端郵差"]}, cache={}, text=BoxText())
        a.feed.fetch = serve
        a.feed.step(T0); a.feed.step(T0)
        s = a.snapshot()
        check("Chinese follow line, title " + lang, (sorted(a.feed.want), s["mode"], s.get("n")),
              (["anilist", "bangumi"], "list", 1))
    # quitting waits for the feed thread, and asks for no further page
    a, _ = sample_app(cache={})
    inside, calls = threading.Event(), []
    def slow(url, body=None):
        calls.append(url)
        inside.set()
        time.sleep(0.2)
        return al_json([al_row(1, T0)], True)
    a.feed.fetch = slow
    a.start()
    inside.wait(5)
    a.stop()
    t = getattr(a.feed, "thread", None)
    check("stop waits for the feed thread", (t is not None and not t.is_alive(), len(calls), "anilist" in a.feed.cache),
          (True, 1, False))
    # GDI, with a stand-in that counts UTF-16 units and, like a batching GDI, draws only when flushed
    class FakeGdi:
        def __init__(self, buf):
            self.buf, self.counts, self.batch = buf, [], 0
        def CreateFontW(self, *a): return 1
        def SelectObject(self, *a): return 1
        def GetTextExtentPoint32W(self, dc, s, n, size):
            self.counts.append(n)
            size._obj.cx, size._obj.cy = n * 4, 2
        def TextOutW(self, dc, x, y, s, n):
            self.counts.append(n)
            self.batch = n * 4
        def GdiFlush(self):
            for x in range(self.batch):
                self.buf[x * 4 + 1] = 255
    g = GdiText.__new__(GdiText)
    g.buf = (ctypes.c_ubyte * (GdiText.WB * GdiText.HB * 4))()
    g.bits, g.dc, g.fonts, g.g = ctypes.c_void_p(ctypes.addressof(g.buf)), 0, {}, FakeGdi(g.buf)
    w, rows = g.raster("\U00020BB7\u91ce\U0001F600", 11)          # three characters, five UTF-16 units
    check("UTF-16 length passed to GDI", (g.g.counts, w), ([5, 5], 20))
    check("flushed before the bits are read", rows[0], "f" * 20)
    # the promise about adult entries names the source it holds for (app.json is there in the source tree only)
    meta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.json")
    if os.path.exists(meta):
        with open(meta, encoding="utf-8") as fh:
            m = json.load(fh)
        texts = [m["intro"]] + [o["help"] for o in m["options"] if o["key"] == "hide_ecchi"]
        claims = [t[lang] for t in texts for lang in ("zh", "en")]
        check("adult wording is qualified", [c[:30] for c in claims if not ("AniList" in c and "Bangumi" in c)], [])
    # every state draws inside the safe area
    states = [p for _, p in previews()]
    a, clock = sample_app(cache={})
    states.append(a.snapshot())
    a.feed.err["anilist"], a.feed.ver = "OFFLINE", a.feed.ver + 1
    states.append(a.snapshot())
    check("waiting and failed", [states[-2]["mode"], states[-1]["mode"]], ["loading", "nodata"])
    a, clock = sample_app()
    clock[0] += 3 * 3600
    a.feed.err["anilist"] = "OFFLINE"
    s = a.snapshot()
    check("old data says so", (s["old"], s["note"]), (True, "OLD DATA - OFFLINE"))
    states.append(s)
    clock[0] += 9 * 86400
    check("a schedule that ran out is not shown", a.snapshot()["mode"], "nodata")
    c = sample_cache()
    c["anilist"]["items"] = []
    states.append(sample_app(cache=c)[0].snapshot())
    states.append(sample_app({"follow": ["nothing like it"]})[0].snapshot())
    for opts in ({}, {"view": "big"}, {"source": "bangumi", "view": "big"}, {"title": "native"}):
        a, clock = sample_app(opts, text=BoxText())
        for e in a.feed.cache["anilist"]["items"]:
            e["native"], e["romaji"] = e["native"] * 6, "A VERY LONG ROMANISED TITLE " * 3
        a.feed.ver += 1
        a.hint_until = clock[0] + 9
        for _ in range(2):
            states.append(a.snapshot())
            clock[0] += 3
        a.hint_until = 0
        states.append(a.snapshot())
    check("nothing outside the safe area", [(i, st["mode"]) for i, st in enumerate(states) if outside(render(st))], [])
    print("animetoday sim: ok" if ok else "animetoday sim: FAILED")
    return ok
