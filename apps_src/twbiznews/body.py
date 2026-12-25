"""ROG AZOTH II Taiwan business news (Traditional Chinese) with a TAIEX strip.

Taiwan economy and business headlines, one at a time, up to four lines, with the news source in colour, the place in
the list and how long ago it was published below. A strip on top shows the TAIEX (weighted index) and its change since
the previous close: red = up, green = down (the Taiwan convention). The next headline comes every 8 seconds.
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI), as in the news app.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  INS next headline   INS+RIGHT / INS+LEFT next / previous   INS+ENTER or INS+SPACE pause / resume
  spare keys: F9 next   F10 previous   F11 pause / resume   F12 quit
Headlines: Google News Taiwan, business section and a search for 台股 (news.google.com RSS, no key), and the CNA
(Central News Agency) finance RSS when switched on; every 10, 15 or 30 minutes. Repeated stories are shown once.
TAIEX: the TWSE public quote feed (mis.twse.com.tw), Yahoo Finance when TWSE does not answer; every 60 s while the
market is open, every 10 minutes when it is shut. Headlines and data only, not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, calendar, datetime, email.utils, ssl, unicodedata, xml.etree.ElementTree
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next, INS+RIGHT / LEFT = next / previous, INS+ENTER / SPACE = pause
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11",
            "INS+BACKSPACE": None}
GN = "https://news.google.com/rss/%s&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
# option key -> (url, source name when the feed has none, Google style "headline - source" titles)
FEEDS = {"google": (GN % "headlines/section/topic/BUSINESS?", "", True),
         "stocks": (GN % "search?q=%E5%8F%B0%E8%82%A1+when:1d", "", True),               # 台股, last day
         "cna": ("https://feeds.feedburner.com/rsscna/finance", "中央社", False)}
OPTS = {"google": True, "stocks": True, "cna": False, "every": 15}
EVERY_CHOICES = (10, 15, 30)
QUOTE_TWSE = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_t00.tw&json=1&delay=0"
QUOTE_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=1d&range=1d"
QUOTE_OPEN_S, QUOTE_SHUT_S = 60, 600
ROTATE_S, MAX_ITEMS, OPTS_S = 8, 20, 5
ACCENT = SYS_TEAL
UP, DOWN = SYS_RED, SYS_GREEN                  # Taiwan: red up, green down
TITLE_PX, SOURCE_PX = 13, 12                   # font heights in pixels, as in the news app
PITCH, TEXT_W, MAX_LINES = 14, R - L + 1, 4
BOX_TOP, BOX_BOT, SOURCE_Y = 12, 70, 71
ELLIPSIS = chr(0x2026)

# ---------------------------------------------------------------- fetching and parsing
def get_url(url, timeout=15, limit=3_000_000, accept="application/rss+xml, application/xml, text/xml"):
    # TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under VERIFY_X509_STRICT.
    # Keep full chain + hostname verification, just drop that one strictness flag (as the stock app does).
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data

def pub_time(s):
    """RSS pubDate (RFC 822) or Atom date (ISO 8601) -> seconds since 1970, or None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    try:
        t = s.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(t).timestamp() if "T" in t else None
    except (ValueError, OverflowError):
        return None

def _local(tag):
    return tag.rsplit("}", 1)[-1]

def parse(feed, src_name="", google=True, limit=40):
    """RSS (or Atom) -> [(headline, source, published or None)]. Google News writes "headline - source" in the
    title; <source> wins when present. Feeds without a source get `src_name`."""
    root = xml.etree.ElementTree.fromstring(feed)
    items = []
    for it in root.iter():
        if _local(it.tag) not in ("item", "entry"):
            continue
        f = {}
        for ch in it:
            f.setdefault(_local(ch.tag), " ".join("".join(ch.itertext()).split()))
        t, src = f.get("title", ""), f.get("source", "") if google else ""
        if google and " - " in t:
            t, s2 = t.rsplit(" - ", 1)
            src = src or s2.strip()
        t = t.strip()
        if t:
            items.append((t, src or src_name, pub_time(f.get("pubDate") or f.get("published") or f.get("updated"))))
        if len(items) >= limit:
            break
    if not items:
        raise ValueError("no headlines")
    return items

def norm(t):
    """A headline reduced to letters and digits, for spotting the same story in two feeds."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", t).casefold() if ch.isalnum())

def merge(lists, limit=MAX_ITEMS):
    """Several feeds -> one list, newest first (undated last, in feed order), each story once."""
    seen, out = set(), []
    for items in lists:
        for t, s, ts in items:
            k = norm(t)
            if k and k not in seen:
                seen.add(k); out.append((t, s, ts))
    out.sort(key=lambda x: -(x[2] or 0.0))                     # stable: undated keep their order
    return out[:limit]

def ago(now, ts):
    """How long ago, for the screen: NOW, 12M, 5H, 3D; '' when unknown."""
    if ts is None:
        return ""
    m = int(max(0, now - ts) // 60)
    return "NOW" if m < 1 else "%dM" % m if m < 60 else "%dH" % (m // 60) if m < 48 * 60 else "%dD" % (m // 1440)

def market_open(t):
    """Is the Taiwan stock market in its regular session (Mon-Fri 9:00-13:30 Taipei time, holidays not known)?"""
    g = time.gmtime(t + 8 * 3600)
    return g.tm_wday < 5 and 9 * 60 <= g.tm_hour * 60 + g.tm_min < 13 * 60 + 30

def _num(s):
    try:
        v = float(s)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None

def parse_twse(j, last_trade):
    """TWSE getStockInfo JSON -> dict(price, prev, time, src). `last_trade` keeps the last traded price, because z is
    '-' in a tick without a trade."""
    m = j["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        last_trade["z"] = z
    price = last_trade.get("z") or _num(m.get("o")) or _num(m.get("y"))
    if not price:
        raise ValueError("no price")
    return dict(price=price, prev=_num(m.get("y")) or price, time=str(m.get("t", ""))[:5], src="TWSE")

def parse_yahoo(j):
    """Yahoo chart JSON (range=1d) -> the same dict, from its header."""
    m = j["chart"]["result"][0].get("meta") or {}
    price = _num(m.get("regularMarketPrice"))
    if not price:
        raise ValueError("no price")
    t = m.get("regularMarketTime")
    return dict(price=price, prev=_num(m.get("previousClose") or m.get("chartPreviousClose")) or price,
                time=time.strftime("%H:%M", time.gmtime(t + 8 * 3600)) if isinstance(t, int) else "", src="YAHOO")

def fetch_quote(get, last_trade):
    """TWSE first; Yahoo when TWSE fails. Raises only when both fail."""
    try:
        return parse_twse(json.loads(get(QUOTE_TWSE, 10, 1_000_000, "application/json").decode("utf-8")), last_trade)
    except Exception:
        return parse_yahoo(json.loads(get(QUOTE_YAHOO, 15, 1_000_000, "application/json").decode("utf-8")))

def quote_view(q, old):
    """Quote -> what the strip draws: index value, change in points and percent, direction (+1 / -1 / 0)."""
    if not q:
        return None
    d = q["price"] - q["prev"]
    sign = 1 if d > 0.005 else -1 if d < -0.005 else 0
    arrow = {1: "▲", -1: "▼", 0: ""}[sign]
    return dict(price="{:,.0f}".format(q["price"]), chg=arrow + "{:,.0f}".format(abs(d)),
                pct="%.2f%%" % (abs(d) / q["prev"] * 100 if q["prev"] else 0.0), dir=sign, old=old)

class Ticker:
    """Background thread for the TAIEX: every 60 s while the market is open, every 10 minutes when shut, slower
    after errors. step() does one round and says how long to wait, so the checks can drive it."""
    def __init__(self, fetch, clock=time.time):
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.data, self.at, self.err, self.next_at, self.fails = None, 0.0, "", 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def step(self):
        now = self.clock()
        if now < self.next_at:
            return min(5.0, self.next_at - now)
        try:
            d = self.fetch()
            with self.lock:
                self.data, self.at, self.err, self.fails = d, now, "", 0
            self.next_at = now + (QUOTE_OPEN_S if market_open(now) else QUOTE_SHUT_S)
        except Exception as e:
            with self.lock:
                self.err, self.fails = type(e).__name__, self.fails + 1
            self.next_at = now + min(QUOTE_SHUT_S, 30 * self.fails)
        return 1.0
    def _run(self):
        while True:
            try:
                pause = self.step()
            except Exception:
                pause = 30
            time.sleep(pause)
    def get(self):
        with self.lock:
            return self.data, self.at, self.err

# ---------------------------------------------------------------- Chinese text (as in the news app)
def wrap(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels, character by character (Chinese has no spaces),
    but not inside a Latin word.
    More than `maxlines`: the last line ends with an ellipsis."""
    lines, cur = [], ""
    latin = lambda c: ord(c) < 0x2E80 and not c.isspace()
    for ch in text:
        if cur and measure(cur + ch) > width:
            cut = cur.rfind(" ")
            if cut > 0 and latin(ch) and latin(cur[-1]):       # a Latin word stays whole when it can
                lines.append(cur[:cut].rstrip())
                cur = cur[cut + 1:] + ch
            else:
                lines.append(cur.rstrip())
                cur = "" if ch == " " else ch
            if len(lines) == maxlines:
                break
        else:
            cur += ch
    else:
        if cur.strip():
            lines.append(cur.rstrip())
        return lines
    last = lines[-1]
    while last and measure(last + ELLIPSIS) > width:
        last = last[:-1]
    lines[-1] = last + ELLIPSIS
    return lines

def clip(measure, text, width):
    while text and measure(text) > width:
        text = text[:-1]
    return text

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the ASCII fallback."""
    WB, HB = 256, 24                                           # the drawing surface
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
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
                                                                 ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.face, self.fonts = gdi32, face, {}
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
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: ASCII fallback
        return None

# characters the kit typeface lacks, for the fallback without GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

# ---------------------------------------------------------------- the app
def clean_opts(o):
    o = dict(o)
    if o.get("every") not in EVERY_CHOICES:
        o["every"] = OPTS["every"]
    return o

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, clock_text=None, get=get_url, options=None,
                 persist=True):
        self.now, self.mono, self.persist, self.get = now, mono, persist, get
        self.fixed_opts = options                               # the checks pass options; otherwise the store's
        self.opts = clean_opts(options if options is not None else load_options(OPTS) if persist else OPTS)
        self.opts_at = mono()
        self.text, self.text_ready = text, text is not None
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.poller = Poller(self.fetch_news, self.opts["every"] * 60, 60)
        self.last_trade = {}
        self.ticker = Ticker(lambda: fetch_quote(self.get, self.last_trade), now)
        self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
        self.shown, self.ver, self.n = "", -1, 0
        self.cache = {}
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
        self.ticker.start()
    def stop(self): pass
    def fetch_news(self):
        """Every switched-on feed; a feed that fails is left out, as long as one answers."""
        lists, err = [], None
        for key in ("google", "stocks", "cna"):
            if self.opts.get(key):
                url, name, google = FEEDS[key]
                try:
                    lists.append(parse(self.get(url), name, google))
                except Exception as e:
                    err = e
        if not lists:
            raise err or ValueError("no source")
        return merge(lists)
    def reload_opts(self):
        """Pick up changes made on the store page (every few seconds); new sources are fetched at once."""
        m = self.mono()
        if self.fixed_opts is not None or not self.persist or m - self.opts_at < OPTS_S:
            return False
        self.opts_at = m
        o = clean_opts(load_options(OPTS))
        if o == self.opts:
            return False
        self.opts = o
        self.poller.every = o["every"] * 60
        self.poller.poke()
        return True
    def on_key(self, key):
        n = self.n or 1                                        # how many headlines the last snapshot had
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":
            self.paused = not self.paused
        m = self.mono()
        self.next_at = m + ROTATE_S                            # the headline just chosen stays for a full turn
        self.hint_until = m + 5
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def layout(self, title, src, src_w):
        """(headline lines, source) as rasters, or (None, None) when there is no way to draw Chinese."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None, None
        key = ("layout", title, src, src_w)
        if key not in self.cache:
            try:
                lines = wrap(lambda s: self.text.width(s, TITLE_PX), title, TEXT_W, MAX_LINES)
                src_line = clip(lambda s: self.text.width(s, SOURCE_PX), src, src_w)
                self.cache[key] = (tuple(self._raster(ln, TITLE_PX) for ln in lines),
                                   self._raster(src_line, SOURCE_PX) if src_line else None)
            except Exception:
                self.text = None                               # GDI failed: fall back for good
                return None, None
        return self.cache[key]
    def view(self, data, at, err, ver=0, quote=(None, 0.0, "")):
        """The snapshot for the given news and quote state (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        hint = m < self.hint_until
        q, qat, _ = quote
        strip = quote_view(q, now - qat > 3 * (QUOTE_OPEN_S if market_open(now) else QUOTE_SHUT_S))
        if not data:
            return dict(wait=True, err=err, hint=hint, quote=strip)
        n = self.n = len(data)
        if ver != self.ver:                                    # a new list: stay on the headline shown if still there
            self.ver = ver
            titles = [t for t, _, _ in data]
            self.idx = titles.index(self.shown) if self.shown in titles else 0
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        title, src, ts = data[self.idx]
        self.shown = title
        old = now - at > 3 * self.opts["every"] * 60
        info = "%d/%d %s" % (self.idx + 1, n, "OLD" if old else ago(now, ts))
        lines, src_r = self.layout(title, src, TEXT_W - smooth_width(info.strip(), 7) - 5)
        return dict(wait=False, err=bool(err), hint=hint, info=info.strip(), paused=self.paused, old=old, quote=strip,
                    lines=lines, src=src_r, ascii=ascii_only(title) if lines is None else "",
                    ascii_src=ascii_only(src) if lines is None else "")
    def snapshot(self):
        self.reload_opts()
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver, self.ticker.get())

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT = "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def draw_strip(cv, q):
    """The TAIEX line on top: name, value, change (points and percent when they fit)."""
    draw_smooth(cv, "TAIEX", L, 3, 7, ACCENT, 0.17)
    x = L + smooth_width("TAIEX", 7, 0.17) + 5
    if q is None:
        draw_smooth(cv, "--", x, 2, 8, GRAY2)
        return
    col = UP if q["dir"] > 0 else DOWN if q["dir"] < 0 else LABEL2
    draw_smooth(cv, q["price"], x, 2, 8, LABEL2 if q["old"] else LABEL)
    room = R - (x + smooth_width(q["price"], 8) + 5)
    for s in (q["chg"] + " " + q["pct"], q["chg"], q["pct"]):
        if smooth_width(s, 8, 0.14) <= room:
            rsmooth(cv, s, R, 2, 8, col, 0.14)
            break

def render(s):
    cv = Canvas()
    draw_strip(cv, s["quote"])
    if s["wait"]:
        csmooth(cv, "BUSINESS", 20, 12, ACCENT, 0.17)
        csmooth(cv, "NEWS", 38, 12, LABEL)
        note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
        csmooth(cv, note, 58, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "NEWS.GOOGLE.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    if s["lines"] is not None:
        lines = s["lines"]
        y = BOX_TOP + max(0, (BOX_BOT - BOX_TOP - len(lines) * PITCH) // 2)
        for r in lines:
            blit(cv, r, L, y, LABEL)
            y += PITCH
    else:                                                      # no Chinese font: what the kit typeface can show
        text = s["ascii"] or "CHINESE TEXT NEEDS WINDOWS"
        for i, ln in enumerate(wrap(lambda t: smooth_width(t, 8), text, TEXT_W, 5)):
            draw_smooth(cv, ln.replace(ELLIPSIS, "..."), L, 16 + i * 11, 8, LABEL)
    if s["hint"]:
        footer(cv, HINT)
        return cv
    if s["paused"]:
        rsmooth(cv, "PAUSED", R, 77, 7, SYS_ORANGE)
    else:
        rsmooth(cv, s["info"], R, 77, 7, SYS_ORANGE if s["old"] or s["err"] else LABEL2)
    if s["src"] is not None:
        blit(cv, s["src"], L, SOURCE_Y, SYS_YELLOW)
    elif s["ascii_src"]:
        draw_smooth(cv, s["ascii_src"][:12], L, 77, 7, SYS_YELLOW)
    return cv

# ---------------------------------------------------------------- sample data (no network) and checks
# the shape of a real Google News answer (trimmed), plus items that test the parser; all headlines are samples
SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><generator>NFE/5.0</generator><title>財經 - Google 新聞</title>
<language>zh-TW</language><lastBuildDate>Wed, 02 Dec 2026 06:05:00 GMT</lastBuildDate>
<item><title>範例標題：外銷訂單連續三個月成長 電子零組件需求回溫 - 範例新聞</title>
<link>https://news.google.com/rss/articles/b1?oc=5</link><guid isPermaLink="false">b1</guid>
<pubDate>Wed, 02 Dec 2026 05:47:00 GMT</pubDate><description>&lt;ol&gt;&lt;li&gt;...&lt;/li&gt;&lt;/ol&gt;</description>
<source url="https://example.com">範例新聞</source></item>
<item><title>範例標題：AI 伺服器出貨暢旺 供應鏈營收創新高 法人看好明年成長動能延續 多檔個股目標價獲調升 - 範例新聞</title>
<pubDate>Wed, 02 Dec 2026 03:50:00 GMT</pubDate><source url="https://example.com">範例新聞</source></item>
<item><title>範例標題：央行利率決議維持不變 - 範例新聞</title><pubDate>Tue, 01 Dec 2026 23:05:00 GMT</pubDate></item>
<item><title>   </title></item>
<item><title>A - B - C</title><pubDate>not a date</pubDate></item>
<item><title>沒有來源也沒有時間的標題</title></item>
</channel></rss>"""
# the same story from the 台股 search, and a CNA-style feed (no source in the title, a " - " that is not one)
SAMPLE_STOCKS = """<rss version="2.0"><channel><title>台股 - Google 新聞</title>
<item><title>範例標題：外銷訂單連續三個月成長　電子零組件需求回溫 - 範例新聞</title>
<pubDate>Wed, 02 Dec 2026 05:47:00 GMT</pubDate></item>
<item><title>範例標題：台股午盤小漲 - 另一家範例</title><pubDate>Wed, 02 Dec 2026 04:30:00 +0000</pubDate></item>
</channel></rss>"""
SAMPLE_CNA = """<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>中央社 財經</title>
<item><title><![CDATA[範例：新台幣 - 美元匯率收盤]]></title><pubDate>Wed, 02 Dec 2026 13:40:00 +0800</pubDate></item>
</channel></rss>"""
SAMPLE_ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><title>x</title>
<entry><title>範例 Atom 標題</title><updated>2026-12-02T05:00:00Z</updated></entry></feed>"""
SAMPLE_TWSE = """{"msgArray":[{"tv":"-","z":"23455.12","t":"11:02:05","n":"發行量加權股價指數","y":"23310.50",
"o":"23320.00","h":"23480.40","l":"23300.10","ex":"tse","c":"t00","d":"20261202"}],"rtcode":"0000"}"""
SAMPLE_YAHOO = """{"chart":{"result":[{"meta":{"currency":"TWD","symbol":"^TWII","regularMarketPrice":23101.5,
"chartPreviousClose":23310.5,"regularMarketTime":1796189595,"gmtoffset":28800},"timestamp":[1796175000],
"indicators":{"quote":[{"close":[23101.5]}]}}],"error":null}}"""
SAMPLE_NOW = 1796191500.0                                     # 2026-12-02 06:05 GMT = 14:05 Taipei, when the sample was built

# glyphs of the sample headlines (WenQuanYi Zen Hei, 13 and 12 px, anti-aliased), so that the previews can show
# Chinese without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
)

class FakeClock:
    def __init__(self, wall=SAMPLE_NOW):
        self.t, self.w0 = 1000.0, wall - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t

def glyph_text():
    raw = "".join(CJK_GLYPHS)
    return GlyphText(json.loads(zlib.decompress(base64.b64decode(raw)).decode("utf-8")) if raw else {})

def _app(text="glyphs", get=None, options=None):
    c = FakeClock()
    if text == "glyphs":
        text = glyph_text()
    a = App(now=c.wall, mono=c.mono, text=text, clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            get=get or (lambda *a, **k: (_ for _ in ()).throw(OSError("no network in checks"))),
            options=dict(OPTS) if options is None else options, persist=False)
    a.hint_until = 0
    return a, c

class BoxText:
    """For the checks: every character a full box, 13 px wide (Chinese) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def previews():
    data = merge([parse(SAMPLE), parse(SAMPLE_STOCKS)])
    up = parse_twse(json.loads(SAMPLE_TWSE), {})
    down = parse_yahoo(json.loads(SAMPLE_YAHOO))
    a, c = _app()
    one = a.view(data, c.wall() - 60, "", 1, (up, c.wall() - 20, ""))
    c.t += 2 * ROTATE_S
    a.view(data, c.wall() - 60, "", 1)
    a.on_key("F11"); a.hint_until = 0
    two = a.view(data, c.wall() - 60, "", 1, (down, c.wall() - 20, ""))          # the long one, paused
    a.on_key("F11"); a.on_key("F9")
    three = a.view(data, c.wall() - 60, "", 1, (up, c.wall() - 20, ""))          # just browsed: the key hint shows
    return [("1_headline.png", one), ("2_long_paused.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t0 = SAMPLE_NOW
    g = parse(SAMPLE)
    check("headlines, sources split off the title", [(t, s) for t, s, _ in g],
          [("範例標題：外銷訂單連續三個月成長 電子零組件需求回溫", "範例新聞"),
           ("範例標題：AI 伺服器出貨暢旺 供應鏈營收創新高 法人看好明年成長動能延續 多檔個股目標價獲調升", "範例新聞"),
           ("範例標題：央行利率決議維持不變", "範例新聞"), ("A - B", "C"), ("沒有來源也沒有時間的標題", "")])
    check("dates", [x[2] for x in g], [t0 - 18 * 60, t0 - 135 * 60, t0 - 7 * 3600, None, None])
    check("limit", len(parse(SAMPLE.encode("utf-8"), limit=2)), 2)
    cna = parse(SAMPLE_CNA, "中央社", False)
    check("CNA: no split, own source, +0800 date", cna, [("範例：新台幣 - 美元匯率收盤", "中央社", t0 - 25 * 60)])
    check("Atom entries", parse(SAMPLE_ATOM, "X"), [("範例 Atom 標題", "X", t0 - 65 * 60)])
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>", "<rss><channel><item>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    st = parse(SAMPLE_STOCKS)
    m = merge([g, st, cna])
    check("merge: the story in both feeds once (full-width space too), newest first",
          [t[:7] for t, _, _ in m], ["範例標題：外銷", "範例：新台幣 ", "範例標題：台股", "範例標題：AI", "範例標題：央行",
                                     "A - B", "沒有來源也沒有"])
    check("merge limit", len(merge([g, st], 3)), 3)
    check("norm", norm("ＡＩ 伺服器，出貨！"), "ai伺服器出貨")
    check("ago", [ago(t0, x) for x in (None, t0 + 30, t0 - 59, t0 - 60, t0 - 3599, t0 - 3600, t0 - 47 * 3600,
                                       t0 - 49 * 3600)], ["", "NOW", "NOW", "1M", "59M", "1H", "47H", "2D"])
    bw = lambda s: BoxText().width(s, 13)
    check("wrap: Chinese breaks anywhere", wrap(bw, "一二三四五六七八九十", 4 * 13, 4), ["一二三四", "五六七八", "九十"])
    check("wrap: too long ends with an ellipsis", wrap(bw, "一" * 40, 4 * 13, 2), ["一" * 4, "一" * 3 + ELLIPSIS])
    check("wrap: Latin words stay whole", wrap(bw, "AB CDE FG", 35, 4), ["AB", "CDE", "FG"])
    check("wrap: a word too long for a line is cut", wrap(bw, "ABCDEFGHIJ", 35, 4), ["ABCDE", "FGHIJ"])
    check("wrap: mixed", wrap(bw, "華碩 ROG ALLY", 60, 4), ["華碩 ROG", "ALLY"])
    check("wrap: empty", wrap(bw, "", 50, 4), [])
    # quotes and colours
    lt = {}
    q = parse_twse(json.loads(SAMPLE_TWSE), lt)
    check("TWSE quote", (q["price"], q["prev"], q["time"], q["src"]), (23455.12, 23310.5, "11:02", "TWSE"))
    nt = json.loads(SAMPLE_TWSE); nt["msgArray"][0]["z"] = "-"
    check("TWSE tick without a trade keeps the last price", parse_twse(nt, lt)["price"], 23455.12)
    check("TWSE first tick without a trade: the open", parse_twse(nt, {})["price"], 23320.0)
    y = parse_yahoo(json.loads(SAMPLE_YAHOO))
    check("Yahoo quote", (y["price"], y["prev"], y["time"], y["src"]), (23101.5, 23310.5, "13:33", "YAHOO"))
    v = quote_view(q, False)
    check("up = red, arrow and percent", (v["price"], v["chg"], v["pct"], v["dir"]), ("23,455", "▲145", "0.62%", 1))
    v = quote_view(y, True)
    check("down = green", (v["chg"], v["pct"], v["dir"], v["old"]), ("▼209", "0.90%", -1, True))
    check("flat", quote_view(dict(price=100.0, prev=100.0), False)["dir"], 0)
    check("no quote", quote_view(None, False), None)
    for bad in ('{"msgArray":[]}', '{"msgArray":[{"z":"-","y":"-","o":"-"}]}', '{}'):
        try:
            parse_twse(json.loads(bad), {}); check("bad TWSE refused " + bad, "accepted", "error")
        except Exception:
            pass
    urls = []
    def fake_get(url, *a):
        urls.append(url)
        if "twse" in url:
            raise OSError("blocked")
        return SAMPLE_YAHOO.encode("utf-8")
    check("TWSE down: Yahoo", fetch_quote(fake_get, {})["src"], "YAHOO")
    check("both tried", urls, [QUOTE_TWSE, QUOTE_YAHOO])
    # market hours and polling
    mon = calendar.timegm((2026, 11, 30, 0, 0, 0)) - 8 * 3600          # Monday 00:00 Taipei
    check("market hours", [market_open(mon + h * 3600) for h in (8.9, 9, 13.49, 13.5, 24 * 5 + 10)],
          [False, True, True, False, False])
    clk = [mon + 10 * 3600]
    calls = []
    def qf():
        calls.append(clk[0])
        if len(calls) == 3:
            raise OSError("down")
        return q
    tk = Ticker(qf, lambda: clk[0])
    tk.step()
    check("ticker: first fetch, 60 s while open", (len(calls), tk.next_at - clk[0]), (1, 60))
    clk[0] += 30; tk.step()
    check("ticker: not yet", len(calls), 1)
    clk[0] += 30; tk.step(); clk[0] += 60; tk.step()
    check("ticker: error kept, data kept", (len(calls), tk.get()[0] is q, tk.get()[2], tk.next_at - clk[0]),
          (3, True, "OSError", 30))
    clk[0] = mon + 14 * 3600; tk.step()
    check("ticker: 10 minutes when shut", (len(calls), tk.get()[2], tk.next_at - clk[0]), (4, "", 600))
    # options and fetching
    got = []
    def feeds(url, *a):
        got.append(url)
        if "feedburner" in url:
            raise OSError("down")
        return (SAMPLE_STOCKS if "search" in url else SAMPLE).encode("utf-8")
    a, c = _app(BoxText(), feeds, dict(OPTS, cna=True))
    check("all feeds asked, a failing one left out", (len(a.fetch_news()), len(got)), (6, 3))
    a.opts = dict(OPTS, google=False, stocks=False, cna=True)
    try:
        a.fetch_news(); check("only failing feeds: error", "ok", "error")
    except OSError:
        pass
    a.opts = dict(OPTS, google=False, stocks=False)
    try:
        a.fetch_news(); check("no feed: error", "ok", "error")
    except ValueError:
        pass
    check("options cleaned", (clean_opts(dict(OPTS, every=7))["every"], clean_opts(dict(OPTS, every=30))["every"]),
          (15, 30))
    # rotation and keys
    data = merge([g, st])
    a, c = _app(BoxText())
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], v["quote"]), (True, "URLError", None))
    v = a.view(data, c.wall(), "", 1, (q, c.wall(), ""))
    check("first headline", (v["info"], v["old"], v["paused"], len(v["lines"]), v["src"][0], v["quote"]["dir"]),
          ("1/6 18M", False, False, 4, 48, 1))
    check("lines fit the width", all(r[0] <= TEXT_W for r in v["lines"]), True)
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, c.wall(), "", 1)["info"][:3], "1/6")
    c.t += 1
    check("then the next", a.view(data, c.wall(), "", 1)["info"], "2/6 1H")
    c.t += ROTATE_S * 5
    check("round the end", a.view(data, c.wall(), "", 1)["info"][:3], "1/6")
    a.on_key("F10")
    check("previous wraps", a.view(data, c.wall(), "", 1)["info"], "6/6")
    a.on_key("F9"); a.on_key("F9")
    check("next", a.view(data, c.wall(), "", 1)["info"][:3], "2/6")
    a.on_key("F11"); c.t += ROTATE_S * 5
    check("paused", (a.view(data, c.wall(), "", 1)["info"][:3], a.paused), ("2/6", True))
    a.on_key("F11"); c.t += ROTATE_S
    check("resumed", a.view(data, c.wall(), "", 1)["info"][:3], "3/6")
    check("a new list keeps the headline on screen", a.view([("新", "", None)] + data, c.wall(), "", 2)["info"][:3], "4/7")
    c.t += 3 * 15 * 60 + 1
    v = a.view(data, c.wall() - 3 * 15 * 60 - 1, "URLError", 3, (q, c.wall() - 3 * QUOTE_SHUT_S - 1, ""))
    check("old data is flagged", (v["old"], v["err"], v["info"][-3:], v["quote"]["old"]), (True, True, "OLD", True))
    b, c = _app(None)
    b.text_ready = True                                        # as if GDI were missing
    v2 = b.view(data, c.wall(), "", 1)
    check("without a Chinese font: ASCII fallback", (v2["lines"], v2["src"]), (None, None))
    check("fallback keeps Latin text", b.view([("ABC 新聞 123", "CNA 中央社", None)], c.wall(), "", 2)["ascii"], "ABC 123")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
    d, c = _app(Broken())
    check("a failing GDI falls back", (d.view(data, c.wall(), "", 1)["lines"], d.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    g2, c = _app()
    r = g2.view(data, c.wall(), "", 1)
    check("glyph rasters", (len(r["lines"]), len(r["lines"][0][1]), all(len(x) == r["lines"][0][0] for x in r["lines"][0][1])),
          (4, 17, True))
    check("footers fit", [smooth_width(t, 7) <= TEXT_W for t in (HINT, "NEWS.GOOGLE.COM")], [True, True])
    check("hint", HINT, "INS NEXT  INS+< BACK")
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11", "INS+1": "F9",
           "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    big = dict(price=123456.0, prev=100000.0)
    for _, sn in previews() + [("", v), ("", v2), ("", dict(v, hint=True)), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v2, ascii="A" * 200, ascii_src="SOURCE")), ("", dict(v, paused=True)),
                               ("", dict(v, quote=quote_view(big, False))), ("", dict(v, quote=None)),
                               ("", a.view(None, 0.0, "", 0, (big, 0.0, "")))]:
        render(sn)
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("twbiznews sim:", "ok" if ok else "FAILED")
    return ok

