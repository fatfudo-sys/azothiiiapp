"""ROG AZOTH II ASUS news and disclosures (Traditional Chinese, English optional) with the ASUS (2357) quote.

Three tabs: NEWS (headlines about ASUS / ROG, one at a time, up to four lines, source in colour, place in the list and
how long ago), FILINGS (ASUS material information announcements published by TWSE) and STOCK (2357 price, change since
the previous close, day high / low; red = up, green = down, the Taiwan convention). Headlines advance every 8 seconds.
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI), as in the news app.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  INS next item   INS+RIGHT next tab   INS+LEFT previous item   INS+ENTER or INS+SPACE pause / resume
  spare keys: F9 next item   F10 next tab   F11 pause / resume   F8 previous item   F12 quit
Headlines: Google News RSS search for 華碩 OR ASUS OR ROG (zh-TW), plus ASUS OR "Republic of Gamers" in English when
switched on (news.google.com, no key); every 10, 15 or 30 minutes; the same story is shown once.
Filings: the TWSE OpenAPI list of the day's material information of listed companies (openapi.twse.com.tw,
t187ap04_L, no key), filtered to 2357; the ones seen are kept. Quote: the TWSE public quote feed (mis.twse.com.tw),
Yahoo Finance when TWSE does not answer; every 60 s while the market is open, every 10 minutes when it is shut.
Headlines and data only, not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, calendar, datetime, email.utils, ssl, unicodedata, urllib.parse, xml.etree.ElementTree
# uses: net
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x77, 0x78)
# hold INS (see the kit README): tap = next item, INS+RIGHT = next tab, INS+LEFT = previous item, INS+ENTER = pause
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F8", "INS+DOWN": "F9", "INS+UP": "F8", "INS+ENTER": "F11",
            "INS+SPACE": "F11", "INS+BACKSPACE": None}
CODE, YAHOO_SYM = "2357", "2357.TW"
NEWS_ZH = ("https://news.google.com/rss/search?q=%s&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
           % urllib.parse.quote_plus("華碩 OR ASUS OR ROG when:7d"))
NEWS_EN = ("https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en"
           % urllib.parse.quote_plus('ASUS OR "Republic of Gamers" when:7d'))
FILINGS_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"
QUOTE_TWSE = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_%s.tw&json=1&delay=0" % CODE
QUOTE_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=1d&range=1d" % YAHOO_SYM
OPTS = {"lang": "zh", "filings": True, "every": 15}
EVERY_CHOICES, LANGS = (10, 15, 30), ("zh", "zh+en")
FILING_SRC, KEEP_FILINGS = "重大訊息", 10
QUOTE_OPEN_S, QUOTE_SHUT_S = 60, 600
ROTATE_S, MAX_ITEMS, OPTS_S = 8, 20, 5
ACCENT = SYS_BLUE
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

def roc_time(d, t):
    """TWSE dates are in the ROC calendar: '1151202' + '143005' (Taipei time) -> seconds since 1970, or None."""
    d = "".join(ch for ch in str(d or "") if ch.isdigit())
    t = "".join(ch for ch in str(t or "") if ch.isdigit()).zfill(6)[:6]
    try:
        y, mo, dd, hh, mi, ss = int(d[:-4]) + 1911, int(d[-4:-2]), int(d[-2:]), int(t[:2]), int(t[2:4]), int(t[4:])
        datetime.datetime(y, mo, dd, hh, mi, ss)                            # refuses impossible dates
    except ValueError:
        return None
    return float(calendar.timegm((y, mo, dd, hh, mi, ss)) - 8 * 3600)

def parse_filings(raw, code=CODE):
    """TWSE OpenAPI t187ap04_L (a JSON list of the day's announcements, all companies) -> [(subject, source, time)]
    of one company. Key names are stripped (the subject key has come with a trailing space). An empty day is []."""
    rows = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if not isinstance(rows, list):
        raise ValueError("not a list")
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        r = {str(k).strip(): " ".join(str(v).split()) for k, v in row.items()}
        if r.get("公司代號") != code:
            continue
        subj = r.get("主旨", "")
        if subj:
            out.append((subj, FILING_SRC, roc_time(r.get("發言日期"), r.get("發言時間"))))
    return out

def norm(t):
    """A headline reduced to letters and digits, for spotting the same story in two feeds."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", t).casefold() if ch.isalnum())

def merge(lists, limit=MAX_ITEMS):
    """Several lists -> one, newest first (undated last, in their order), each story once."""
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
    """TWSE getStockInfo JSON -> dict(price, prev, high, low, time, src). `last_trade` keeps the last traded price,
    because z is '-' in a tick without a trade."""
    m = j["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        last_trade["z"] = z
    price = last_trade.get("z") or _num(m.get("o")) or _num(m.get("y"))
    if not price:
        raise ValueError("no price")
    return dict(price=price, prev=_num(m.get("y")) or price, high=_num(m.get("h")), low=_num(m.get("l")),
                time=str(m.get("t", ""))[:5], src="TWSE")

def parse_yahoo(j):
    """Yahoo chart JSON (range=1d) -> the same dict, from its header."""
    m = j["chart"]["result"][0].get("meta") or {}
    price = _num(m.get("regularMarketPrice"))
    if not price:
        raise ValueError("no price")
    t = m.get("regularMarketTime")
    return dict(price=price, prev=_num(m.get("previousClose") or m.get("chartPreviousClose")) or price,
                high=_num(m.get("regularMarketDayHigh")), low=_num(m.get("regularMarketDayLow")),
                time=time.strftime("%H:%M", time.gmtime(t + 8 * 3600)) if isinstance(t, int) else "", src="YAHOO")

def fetch_quote(get, last_trade):
    """TWSE first; Yahoo when TWSE fails. Raises only when both fail."""
    try:
        return parse_twse(json.loads(get(QUOTE_TWSE, 10, 1_000_000, "application/json").decode("utf-8")), last_trade)
    except Exception:
        return parse_yahoo(json.loads(get(QUOTE_YAHOO, 15, 1_000_000, "application/json").decode("utf-8")))

def fmt_price(p, ref=None):
    """Prices as TWSE ticks them: two decimals below 100, one above (a change follows its price: `ref`)."""
    return "--" if p is None else "%.2f" % p if (p if ref is None else ref) < 100 else "%.1f" % p

def quote_view(q, old):
    """Quote -> what the screen draws: price, change, percent, direction (+1 / -1 / 0), high / low."""
    if not q:
        return None
    d = q["price"] - q["prev"]
    sign = 1 if d > 0.005 else -1 if d < -0.005 else 0
    arrow = {1: "▲", -1: "▼", 0: ""}[sign]
    return dict(price=fmt_price(q["price"]), chg=arrow + fmt_price(abs(d), q["price"]) if sign else "0",
                pct="%.2f%%" % (abs(d) / q["prev"] * 100 if q["prev"] else 0.0), dir=sign, old=old,
                high=fmt_price(q.get("high")), low=fmt_price(q.get("low")), time=q.get("time", ""), src=q.get("src", ""))

class Ticker:
    """Background thread for the quote: every 60 s while the market is open, every 10 minutes when shut, slower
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
    if o.get("lang") not in LANGS:
        o["lang"] = OPTS["lang"]
    return o

def clean_filings(v):
    """Saved filings -> [(subject, source, time)], dropping anything malformed."""
    out = []
    for x in v if isinstance(v, list) else []:
        if (isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and isinstance(x[1], str)
                and (x[2] is None or isinstance(x[2], (int, float)))):
            out.append((x[0], x[1], x[2]))
    return out[:KEEP_FILINGS]

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, get=get_url, options=None, saved=None,
                 persist=True):
        self.now, self.mono, self.persist, self.get = now, mono, persist, get
        self.fixed_opts = options                               # the checks pass options; otherwise the store's
        self.opts = clean_opts(options if options is not None else load_options(OPTS) if persist else OPTS)
        self.opts_at = mono()
        d = {"tab": "NEWS", "filings": []}
        s = saved if saved is not None else load_settings(d) if persist else d
        self.tab = s.get("tab") if s.get("tab") in ("NEWS", "FILINGS", "STOCK") else "NEWS"
        self.filings = clean_filings(s.get("filings"))          # announcements seen, newest first (the feed is one day)
        self.text, self.text_ready = text, text is not None
        self.news = Poller(self.fetch_news, self.opts["every"] * 60, 60)
        self.disc = Poller(lambda: parse_filings(self.get(FILINGS_URL, 20, 5_000_000, "application/json")),
                           self.opts["every"] * 60, 120)
        self.disc_ver, self.started, self.disc_on = 0, False, False
        self.last_trade = {}
        self.ticker = Ticker(lambda: fetch_quote(self.get, self.last_trade), now)
        self.idx, self.shown, self.ver = {}, {}, {}
        self.next_at, self.paused, self.n = mono() + ROTATE_S, False, 0
        self.cache = {}
        self.hint_until = mono() + 8
        if self.tab not in self.tabs():
            self.tab = "NEWS"
    def start(self):
        self.started = True
        self.news.start()
        self.ticker.start()
        if self.opts["filings"]:
            self.disc.start()
            self.disc_on = True
    def stop(self): pass
    def tabs(self):
        return ["NEWS", "FILINGS", "STOCK"] if self.opts["filings"] else ["NEWS", "STOCK"]
    def fetch_news(self):
        """Chinese search, plus English when chosen; a feed that fails is left out, as long as one answers."""
        lists, err = [], None
        for url, on in ((NEWS_ZH, True), (NEWS_EN, self.opts["lang"] == "zh+en")):
            if on:
                try:
                    lists.append(parse(self.get(url)))
                except Exception as e:
                    err = e
        if not lists:
            raise err or ValueError("no source")
        return merge(lists)
    def save(self):
        if self.persist:
            save_settings({"tab": self.tab, "filings": [list(x) for x in self.filings]})
    def reload_opts(self):
        """Pick up changes made on the store page (every few seconds)."""
        m = self.mono()
        if self.fixed_opts is not None or not self.persist or m - self.opts_at < OPTS_S:
            return False
        self.opts_at = m
        o = clean_opts(load_options(OPTS))
        if o == self.opts:
            return False
        self.set_opts(o)
        return True
    def set_opts(self, o):
        old, self.opts = self.opts, o
        self.news.every = self.disc.every = o["every"] * 60
        if o["lang"] != old["lang"]:
            self.news.poke()
        if o["filings"] and self.started and not self.disc_on:
            self.disc.start(); self.disc_on = True                  # switched on while running
        if self.tab not in self.tabs():
            self.tab = "NEWS"
    def take_filings(self, items):
        """Fold a new answer into the kept announcements; save when something new came."""
        new = merge([items, self.filings], KEEP_FILINGS)
        if new != self.filings:
            self.filings = new
            self.save()
    def on_key(self, key):
        tabs = self.tabs()
        n = self.n
        if key == "F10" or (key == "F9" and n == 0):           # nothing to step through here: next tab
            self.tab = tabs[(tabs.index(self.tab) + 1) % len(tabs)]
            self.save()
        elif key in ("F9", "F8") and n:
            self.idx[self.tab] = (self.idx.get(self.tab, 0) + (1 if key == "F9" else -1)) % n
        elif key == "F11":
            self.paused = not self.paused
        m = self.mono()
        self.next_at = m + ROTATE_S                            # the item just chosen stays for a full turn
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
    def view(self, news=(None, 0.0, "", 0), disc=(None, 0.0, "", 0), quote=(None, 0.0, "")):
        """The snapshot for the given poller states (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        tab, hint = self.tab, m < self.hint_until
        q, qat, qerr = quote
        qv = quote_view(q, now - qat > 3 * (QUOTE_OPEN_S if market_open(now) else QUOTE_SHUT_S))
        base = dict(tab=tab, hint=hint, quote=qv, paused=self.paused)
        if disc[0] is not None and disc[3] != self.disc_ver:
            self.disc_ver = disc[3]
            self.take_filings(disc[0])
        if tab == "STOCK":
            self.n = 0
            return dict(base, kind="stock", err=qerr, open=market_open(now))
        if tab == "NEWS":
            data, at, err, ver = news
        else:
            data, at, err, ver = self.filings, disc[1], disc[2], disc[3]
            if not data and disc[1]:                           # answered, but nothing from ASUS today
                self.n = 0
                return dict(base, kind="empty", err="")
        if not data:
            self.n = 0
            return dict(base, kind="wait", err=err)
        n = self.n = len(data)
        if ver != self.ver.get(tab):                           # a new list: stay on the item shown if still there
            self.ver[tab] = ver
            titles = [t for t, _, _ in data]
            self.idx[tab] = titles.index(self.shown[tab]) if self.shown.get(tab) in titles else 0
        i = self.idx.get(tab, 0)
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            i += steps; self.next_at += steps * ROTATE_S
        i = self.idx[tab] = i % n
        title, src, ts = data[i]
        self.shown[tab] = title
        old = bool(at) and now - at > 3 * self.opts["every"] * 60
        info = ("%d/%d %s" % (i + 1, n, "OLD" if old else ago(now, ts))).strip()
        lines, src_r = self.layout(title, src, TEXT_W - smooth_width(info, 7) - 5)
        return dict(base, kind="item", err=bool(err), info=info, old=old, lines=lines, src=src_r,
                    ascii=ascii_only(title) if lines is None else "", ascii_src=ascii_only(src) if lines is None else "")
    def snapshot(self):
        self.reload_opts()
        return self.view(self.news.get(), self.disc.get(), self.ticker.get())

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT = "%s NEXT  %s TAB" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
TITLES = {"NEWS": "NEWS", "FILINGS": "FILINGS", "STOCK": "ASUS 2357"}

def quote_color(q):
    return UP if q["dir"] > 0 else DOWN if q["dir"] < 0 else LABEL2

def render(s):
    cv = Canvas()
    q, kind = s["quote"], s["kind"]
    if kind == "stock":
        right = "" if q is None else "OLD" if q["old"] else q["time"]
        header(cv, TITLES["STOCK"], ACCENT, right, SYS_ORANGE if q and q["old"] else LABEL2)
        if q is None:
            csmooth(cv, "2357", 24, 16, GRAY2, 0.17)
            note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
            csmooth(cv, note, 50, 7, SYS_ORANGE if s["err"] else LABEL2)
        else:
            col = quote_color(q)
            csmooth(cv, q["price"], 16, fit_size(q["price"], X1 - X0 - 8, (22, 20, 18, 16)), LABEL, 0.17)
            csmooth(cv, "%s  %s" % (q["chg"], q["pct"]) if q["dir"] else "UNCHANGED", 44, 10, col, 0.16)
            if q["high"] != "--" and q["low"] != "--":
                csmooth(cv, "H %s  L %s" % (q["high"], q["low"]), 61, 7, LABEL2)
        footer(cv, HINT if s["hint"] else "%s  %s" % (q["src"] if q else "TWSE", "OPEN" if s["open"] else "CLOSED"),
               GRAY1 if s["hint"] else GRAY2)
        return cv
    if q is None:
        header(cv, TITLES[s["tab"]], ACCENT)
    else:
        room = R - L - smooth_width(TITLES[s["tab"]], 8, 0.17) - 6
        for mini in ("%s %s" % (q["price"], q["chg"][:1] + q["pct"] if q["dir"] else ""), q["price"]):
            if smooth_width(mini.strip(), 8, 0.14) <= room:
                break
        header(cv, TITLES[s["tab"]], ACCENT, mini.strip(), LABEL2 if q["old"] else quote_color(q))
    if kind in ("wait", "empty"):
        if kind == "empty":
            csmooth(cv, "NO ASUS FILINGS", 26, 8, LABEL2)
            csmooth(cv, "TODAY SO FAR", 40, 8, LABEL2)
        else:
            csmooth(cv, "ASUS" if s["tab"] == "NEWS" else "TWSE", 22, 12, GRAY2, 0.17)
            note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
            csmooth(cv, note, 44, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "NEWS.GOOGLE.COM" if s["tab"] == "NEWS" else "OPENAPI.TWSE.COM.TW",
               GRAY1 if s["hint"] else GRAY2)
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
    src_col = SYS_ORANGE if s["tab"] == "FILINGS" else SYS_YELLOW
    if s["src"] is not None:
        blit(cv, s["src"], L, SOURCE_Y, src_col)
    elif s["ascii_src"]:
        draw_smooth(cv, s["ascii_src"][:12], L, 77, 7, src_col)
    elif s["tab"] == "FILINGS":
        draw_smooth(cv, "TWSE", L, 77, 7, src_col)
    return cv

# ---------------------------------------------------------------- sample data (no network) and checks
# the shape of real Google News answers (trimmed), plus items that test the parser; all headlines are samples
SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><generator>NFE/5.0</generator><title>"華碩 OR ASUS OR ROG when:7d" - Google 新聞</title>
<language>zh-TW</language><lastBuildDate>Wed, 02 Dec 2026 06:05:00 GMT</lastBuildDate>
<item><title>範例標題：ROG 新款電競筆電亮相 搭載新一代顯示晶片 - 範例新聞</title>
<link>https://news.google.com/rss/articles/c1?oc=5</link><guid isPermaLink="false">c1</guid>
<pubDate>Wed, 02 Dec 2026 04:55:00 GMT</pubDate><description>&lt;ol&gt;&lt;li&gt;...&lt;/li&gt;&lt;/ol&gt;</description>
<source url="https://example.com">範例新聞</source></item>
<item><title>範例標題：華碩舉辦年度新品發表會 - 範例新聞</title><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>   </title></item>
<item><title>Sample: ASUS shows a new ROG handheld - Sample News</title><pubDate>Wed, 02 Dec 2026 02:00:00 GMT</pubDate></item>
</channel></rss>"""
SAMPLE_EN = """<rss version="2.0"><channel><title>"ASUS" - Google News</title>
<item><title>Sample: ASUS shows a new ROG handheld - Sample News</title><pubDate>Wed, 02 Dec 2026 02:00:00 GMT</pubDate>
<source url="https://example.com">Sample News</source></item>
<item><title>Sample: Republic of Gamers opens a pop-up store - Sample Wire</title>
<pubDate>Wed, 02 Dec 2026 05:30:00 GMT</pubDate></item>
</channel></rss>"""
# the shape of the TWSE OpenAPI answer: all companies of the day, ROC dates, a key with a trailing space
SAMPLE_FILINGS = """[{"出表日期":"1151202","發言日期":"1151202","發言時間":"133005","公司代號":"2357","公司名稱":"華碩",
"主旨 ":"範例：本公司代子公司公告取得機器設備","符合條款":"第20款","事實發生日":"1151202","說明":"範例"},
{"出表日期":"1151202","發言日期":"1151202","發言時間":"93000","公司代號":"2357","公司名稱":"華碩",
"主旨 ":"範例：本公司受邀參加法人說明會","符合條款":"第12款","事實發生日":"1151202","說明":"範例"},
{"出表日期":"1151202","發言日期":"1151202","發言時間":"150000","公司代號":"23570","公司名稱":"範例",
"主旨 ":"別家公司","符合條款":"","事實發生日":"","說明":""},
{"出表日期":"1151202","發言日期":"1151202","發言時間":"160000","公司代號":"2357","公司名稱":"華碩",
"主旨 ":"   ","符合條款":"","事實發生日":"","說明":""}, "not a row"]"""
SAMPLE_TWSE = """{"msgArray":[{"tv":"12","z":"812.0000","t":"10:41:15","n":"華碩","y":"807.0000","o":"808.0000",
"h":"819.0000","l":"805.0000","a":"813.0000_","b":"812.0000_","ex":"tse","c":"2357","d":"20261202"}],"rtcode":"0000"}"""
SAMPLE_YAHOO = """{"chart":{"result":[{"meta":{"currency":"TWD","symbol":"2357.TW","regularMarketPrice":806.0,
"chartPreviousClose":807.0,"regularMarketTime":1796189413,"regularMarketDayHigh":819.0,"regularMarketDayLow":795.0,
"gmtoffset":28800},"timestamp":[1796175000],"indicators":{"quote":[{"close":[806.0]}]}}],"error":null}}"""
SAMPLE_NOW = 1796191500.0                                     # 2026-12-02 06:05 GMT = 14:05 Taipei, when the sample was built

# glyphs of the sample headlines (WenQuanYi Zen Hei, 13 and 12 px, anti-aliased), so that the previews can show
# Chinese without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNrFXdmvNblR/1fQPPA0QHu3gxBCrA9sYhEPIULeGhD7vkQjJWHJAiFBgYQhgZCQhElIMiBQBEmUPwYxk5kn/gWqymW3+8xduvt+Mznfd+91Hfv0savLtfxc"
    "dr/zOaGee9s7n/u25972dv38259b4PXc82/xn3e84/nnfv456IHlHoyqewpylSsVRBW1VUX498innlTAPn47dDGMLs7Vj5VNKVlxeZWLLVwuarGZy7akLFtZ"
    "lQwthMNy1UuJi7E4Whi0Wn0S+H6xy5LWQO1FLDWblA73Z5lG9fybcetl4RvV3nTtbsk7b/13PJsOFGDTNdn7zreAAw924LugA24TrO0WPVQKmksi9/eC5pLo"
    "QrV4wyV8q5XwrSY2uV+P3qJS7t/h7P09wD4v0Gc/TYZJrh4oWhBURUWdxaKqpO/U2NGAxVVAURdm3LLIld5d+rutraO2uohFtivwBDvWh2kQ4tIgFrv2Ysi9"
    "GLwc7y6XiqnUtRR7ehDyyiBErCXw98LsjG3uJKhVdbQ1Q7JEMV20iuOLqdIFyRY5NHMt8Dp/J9SlQQSY9KLJLfQqpKY994MIoXd3HbMChh9v2sqqxhV0LjWI"
    "84PQ18RpyUNJuNCLKg/VkWUver9wUZWlF0OF11oNX2zSOFPx+CDMhUHIFe+6Xsa8Xd5QtJkFB4qgefy4gq7dNvCdsHAnegMLl3UXBmEv3QmdcVKQBKA0JFIz"
    "eVOEqwwFSBpE1IssjqyypVGQUTajaGBOwCi6dir2/CDclUFEvBOrHlM4blN4tE12KJ86rgCy1YtFjyIp5GZA1jMiPQbhrwxCpdondgWWOtJDAvvSpGWJ2VhW"
    "SQLUZmq6H4QGrIJnVwnlia7gUAukrjBKEKcHES6Jkwej1CxyCtgZNTrmUh/P4qmPMQmQvrXZFOiiKeNigaQwwiBMpZ6LVGuS5+/E2067Oaw/ZHk2bs53vwUd"
    "eNDT/J6L+vnBIqooeKnrDc7dxu896yyqVJpWExBLLCFCSfsxO0jEciupXCRP+650Z0ell5DlB51U7vP3nXZw5eiBS91sZwj32pRPS3DNPliYNuw9gdrD+SHQ"
    "iYnoRlmc+AanWkI7L9ZTff7+S8Jiuh2E0nBwySx4N+b8rXVctneXPNqSCVHDwa1ZnxeWH7gYspJBj3LrqG2sb52OYSvrspXVevf7IbzxOnC3kjwRQs+j+sGT"
    "4tTcE7sx/d4SuRvH2hV/Spx+6BS+gdcfX3lPAfv6WJtT+MYPX8Y30GH2HbtAv8dtsizNLOK9WzBP6va+XJfhapmVPTC8ztpnVS1bMHJOWH7k8hTYPOhjZfK8"
    "Ln32/Kh+9JQ4PasCi+Uxcfox6KIQM+f343iUkmueoiMILQV6sZ0KICzOd0pB06QGZ6sQaeNzcNZulM5JTPegpvmOwFVv78kpCgf+45clLo25ALw2WxkCo1Fe"
    "ot/KospRXmzayuALb2W1Too5rNck7ieegH6i7Wqzupm0ydKFZcJ9luEhy3r7/q69qXgdMYNK10b1k1dMSRSdmz4NHtdeIg+L2gVxwJScgPy4zz91NUJPmw1v"
    "IRX3fNm6PoxzHG1dHD1F96W3TZuhNBcAn5++FBfmWtkvhLhQZDMERjaZKtmIAQ7VdQuTZKIBK70NuGyADzi+NV4AfH7mhBZeCuJ7A/N7JoUDWvhnLwnLpIcu"
    "FcUmWATNNY8R7kLpqOMpPv/cU00JIh5twqIXiBJtVxCFjEEZKteIETqrHLkU0DiqSUayMsFbtjk0LjoHsUVscIOqEFfY2IPTlZR0D1ZSRCDFP9GUvP1AyIym"
    "YoqVL/8p5o6Q+R0HOuBqk0f5pD/9Kjcd+IUzU+xNK7QQ/p4pFq8s39yWaA1PdS/YU0QuyRBSCWE9il+rRXtOUwwc5LQySpr1ueg2nbZ7d5XAsnNoB9Mnu80e"
    "3FhFBO5yb5coEPPQaX/O7uWniQJwuBAuig5U7d6FGS7H/M6SehuR6gTdPKZtyxVRkOu+hB21VArIrrV3jG/7tizW30P1yu2wu+acKNRnIb6IWrbbCT5Eu8Wo"
    "SfttH9OnhYF8Fxbvt7WoU31ej0CJoXaYFf6A7bWnFOLDWOYvnpXF0B2R2GZsLU3yMAOA5jUUSODsWhIJXOWPI+rF4OZaS+4oErHYA1vzPbL4S89qivO6jsdc"
    "BZ7OG9IjD5SO39dfhj6r1udWc/Nblqm8Hv1999Xw+37lyWG0jT2q7JkpimNXz6pRL4ThkSsd+sfrYZXyq4+xZL3y+36W/NpTfa0HQ/piSpHwo/pSoCtuyFXz"
    "0XbSc5q67mv9+jPQg7LCfOGxuWm+yDdpvvzGM9LdtenuGIbuFnMexmZvWhYGtXNdd7tzff7NZ8JnW7LoMrTh0RvqvPG0v2eX4PnOzJHwo2E49vm3ngmfI7hp"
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

def _no_net(*a, **k):
    raise OSError("no network in checks")

def _app(text="glyphs", get=None, options=None, saved=None):
    c = FakeClock()
    if text == "glyphs":
        text = glyph_text()
    a = App(now=c.wall, mono=c.mono, text=text, get=get or _no_net, options=dict(OPTS) if options is None else options,
            saved={"tab": "NEWS", "filings": []} if saved is None else saved, persist=False)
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
    news = (merge([parse(SAMPLE)]), SAMPLE_NOW - 60, "", 1)
    disc = (parse_filings(SAMPLE_FILINGS), SAMPLE_NOW - 60, "", 1)
    up = parse_twse(json.loads(SAMPLE_TWSE), {})
    a, c = _app()
    one = a.view(news, disc, (up, c.wall() - 20, ""))
    a.on_key("F10"); a.hint_until = 0
    two = a.view(news, disc, (up, c.wall() - 20, ""))
    a.on_key("F10")
    three = a.view(news, disc, (up, c.wall() - 20, ""))       # just switched: the key hint shows
    return [("1_news.png", one), ("2_filings.png", two), ("3_stock.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t0 = SAMPLE_NOW
    g = parse(SAMPLE)
    check("headlines, sources split off the title", [(t, s) for t, s, _ in g],
          [("範例標題：ROG 新款電競筆電亮相 搭載新一代顯示晶片", "範例新聞"), ("範例標題：華碩舉辦年度新品發表會", "範例新聞"),
           ("Sample: ASUS shows a new ROG handheld", "Sample News")])
    check("dates", [x[2] for x in g], [t0 - 70 * 60, t0 - 20 * 3600 - 5 * 60, t0 - 4 * 3600 - 5 * 60])
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    en = parse(SAMPLE_EN)
    m = merge([g, en])
    check("merge: the English story in both feeds once, newest first", [t[:14] for t, _, _ in m],
          ["Sample: Republ", "範例標題：ROG 新款電競筆", "Sample: ASUS s", "範例標題：華碩舉辦年度新品發"])
    check("urls", ("%E8%8F%AF%E7%A2%A9+OR+ASUS+OR+ROG+when%3A7d" in NEWS_ZH, "hl=en-US" in NEWS_EN,
                   "%22Republic+of+Gamers%22" in NEWS_EN), (True, True, True))
    # filings
    f = parse_filings(SAMPLE_FILINGS.encode("utf-8"))
    check("filings: only 2357, stripped keys, ROC dates", f,
          [("範例：本公司代子公司公告取得機器設備", FILING_SRC, t0 - 35 * 60 + 5), ("範例：本公司受邀參加法人說明會", FILING_SRC, t0 - 4 * 3600 - 35 * 60)])
    check("filings: a quiet day", parse_filings("[]"), [])
    for bad in ('{"error": 1}', "<html>", ""):
        try:
            parse_filings(bad); check("bad filings refused " + bad, "accepted", "error")
        except Exception:
            pass
    check("roc_time", [roc_time("1151202", "143005"), roc_time("115/12/02", "14:30:05"), roc_time("1151302", "0"),
                       roc_time("", ""), roc_time("abc", None)],
          [t0 + 1505, t0 + 1505, None, None, None])
    check("saved filings cleaned", clean_filings([["a", "b", 1.0], ["x"], "y", ["c", "d", None], ["e", 1, 2]]),
          [("a", "b", 1.0), ("c", "d", None)])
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
    check("TWSE quote", (q["price"], q["prev"], q["high"], q["low"], q["time"]), (812.0, 807.0, 819.0, 805.0, "10:41"))
    nt = json.loads(SAMPLE_TWSE); nt["msgArray"][0]["z"] = "-"
    check("TWSE tick without a trade keeps the last price", parse_twse(nt, lt)["price"], 812.0)
    y = parse_yahoo(json.loads(SAMPLE_YAHOO))
    check("Yahoo quote", (y["price"], y["prev"], y["high"], y["low"], y["time"], y["src"]),
          (806.0, 807.0, 819.0, 795.0, "13:30", "YAHOO"))
    v = quote_view(q, False)
    check("up = red", (v["price"], v["chg"], v["pct"], v["dir"], v["high"]), ("812.0", "▲5.0", "0.62%", 1, "819.0"))
    v = quote_view(y, True)
    check("down = green", (v["chg"], v["pct"], v["dir"], v["old"]), ("▼1.0", "0.12%", -1, True))
    check("flat, small prices", (quote_view(dict(price=50.5, prev=50.5), False)["chg"], fmt_price(50.5), fmt_price(None)),
          ("0", "50.50", "--"))
    check("quote colours", [quote_color(dict(dir=d)) for d in (1, -1, 0)], [UP, DOWN, LABEL2])
    urls = []
    def fake_get(url, *a):
        urls.append(url)
        if "twse" in url:
            raise OSError("blocked")
        return SAMPLE_YAHOO.encode("utf-8")
    check("TWSE down: Yahoo", (fetch_quote(fake_get, {})["src"], urls), ("YAHOO", [QUOTE_TWSE, QUOTE_YAHOO]))
    mon = calendar.timegm((2026, 11, 30, 0, 0, 0)) - 8 * 3600          # Monday 00:00 Taipei
    check("market hours", [market_open(mon + h * 3600) for h in (8.9, 9, 13.49, 13.5, 24 * 5 + 10)],
          [False, True, True, False, False])
    clk, calls = [mon + 10 * 3600], []
    def qf():
        calls.append(clk[0])
        if len(calls) == 2:
            raise OSError("down")
        return q
    tk = Ticker(qf, lambda: clk[0])
    tk.step(); clk[0] += 59; tk.step()
    check("ticker: 60 s while open", len(calls), 1)
    clk[0] += 1; tk.step()
    check("ticker: error keeps the data", (len(calls), tk.get()[0] is q, tk.get()[2], tk.next_at - clk[0]),
          (2, True, "OSError", 30))
    clk[0] = mon + 20 * 3600; tk.step()
    check("ticker: 10 minutes when shut", (len(calls), tk.get()[2], tk.next_at - clk[0]), (3, "", 600))
    # options
    asked = []
    def feeds(url, *a):
        asked.append(url)
        return (SAMPLE_EN if "en-US" in url else SAMPLE).encode("utf-8")
    a, c = _app(BoxText(), feeds)
    check("Chinese only", (len(a.fetch_news()), asked), (3, [NEWS_ZH]))
    a.set_opts(dict(OPTS, lang="zh+en")); asked.clear()
    check("with English", (len(a.fetch_news()), asked), (4, [NEWS_ZH, NEWS_EN]))
    check("options cleaned", clean_opts({"lang": "fr", "filings": False, "every": 7}),
          {"lang": "zh", "filings": False, "every": 15})
    check("tabs", (a.tabs(), _app(options=dict(OPTS, filings=False))[0].tabs()),
          (["NEWS", "FILINGS", "STOCK"], ["NEWS", "STOCK"]))
    # tabs, rotation and keys
    news = (merge([g, en]), t0, "", 1)
    disc = (f, t0, "", 1)
    a, ca = _app(BoxText())
    c = ca
    v = a.view(quote=(q, c.wall(), ""))
    check("nothing yet", (v["kind"], v["err"], v["quote"]["dir"]), ("wait", "", 1))
    v = a.view((None, 0.0, "URLError", 1))
    check("news error", (v["kind"], v["err"]), ("wait", "URLError"))
    v = a.view(news, disc)
    check("first headline", (v["kind"], v["tab"], v["info"], len(v["lines"]), v["src"][0]), ("item", "NEWS", "1/4 35M", 3, 70))
    check("lines fit the width", all(r[0] <= TEXT_W for r in v["lines"]), True)
    c.t += ROTATE_S
    check("rotates", a.view(news, disc)["info"][:3], "2/4")
    a.on_key("F8"); a.on_key("F8")
    check("previous wraps", a.view(news, disc)["info"][:3], "4/4")
    a.on_key("F10")
    v = a.view(news, disc)
    check("filings tab", (v["tab"], v["info"], a.filings[0][0][:6]), ("FILINGS", "1/2 35M", "範例：本公司"))
    a.on_key("F9")
    check("next filing", a.view(news, disc)["info"], "2/2 4H")
    a.on_key("F11"); c.t += ROTATE_S * 3
    check("paused", (a.view(news, disc)["info"][:3], a.view(news, disc)["paused"]), ("2/2", True))
    a.on_key("F11")
    a.on_key("F10")
    v = a.view(news, disc, (q, c.wall(), ""))
    check("stock tab", (v["kind"], v["quote"]["price"], v["open"]), ("stock", "812.0", False))
    a.on_key("F9")
    check("INS on the stock tab: next tab", a.tab, "NEWS")
    a.on_key("F10"); a.on_key("F10"); a.on_key("F10")
    check("news position kept per tab", a.view(news, disc)["info"][:3], "4/4")
    later = [("範例：新公告", FILING_SRC, t0 + 3600)]
    a.view(news, (later, t0 + 3600, "", 2))
    check("filings kept across answers, newest first", [x[0][:5] for x in a.filings], ["範例：新公", "範例：本公", "範例：本公"])
    b, c = _app(BoxText(), saved={"tab": "FILINGS", "filings": []})
    check("a quiet day", b.view(news, ([], t0, "", 1))["kind"], "empty")
    check("before the first answer", b.view(news, (None, 0.0, "", 0))["kind"], "wait")
    check("a saved tab that is off", _app(options=dict(OPTS, filings=False), saved={"tab": "FILINGS"})[0].tab, "NEWS")
    b.set_opts(dict(OPTS, filings=False))
    check("filings switched off moves to news", b.tab, "NEWS")
    ca.t += 3 * 15 * 60 + 1
    v = a.view((news[0], ca.wall() - 3 * 15 * 60 - 1, "URLError", 1), disc, (q, ca.wall() - 3 * QUOTE_SHUT_S - 1, ""))
    check("old data is flagged", (v["old"], v["err"], v["info"][-3:], v["quote"]["old"]), (True, True, "OLD", True))
    d, c = _app(None)
    d.text_ready = True                                        # as if GDI were missing
    v2 = d.view(news, disc)
    check("without a Chinese font: ASCII fallback", (v2["lines"], v2["src"], v2["ascii"][:4]), (None, None, "SAMP"))
    class Broken:
        def width(self, s, px): raise OSError("gdi")
    e, c = _app(Broken())
    check("a failing GDI falls back", (e.view(news, disc)["lines"], e.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    gg, c = _app()
    r = gg.view(news, disc)
    check("glyph rasters", (len(r["lines"][0][1]), all(len(x) == r["lines"][0][0] for x in r["lines"][0][1])), (17, True))
    check("footers fit", [smooth_width(t, 7) <= TEXT_W for t in (HINT, "OPENAPI.TWSE.COM.TW", "YAHOO  CLOSED")],
          [True, True, True])
    check("hint", HINT, "INS NEXT  INS+> TAB")
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F8", "INS+DOWN": "F9", "INS+UP": "F8", "INS+ENTER": "F11",
           "INS+SPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    sv = a.view(news, disc, (q, c.wall(), ""))
    a.tab = "STOCK"
    st = a.view(news, disc, (q, c.wall(), ""))
    for _, sn in previews() + [("", v), ("", v2), ("", dict(v, hint=True)), ("", dict(v, paused=True)), ("", sv),
                               ("", dict(v2, ascii="A" * 200, ascii_src="SOURCE", tab="FILINGS")),
                               ("", b.view(news, ([], t0, "", 1))), ("", dict(st, quote=None, err="URLError")),
                               ("", dict(st, quote=quote_view(dict(price=12345.5, prev=12000.0), True))),
                               ("", dict(st, quote=quote_view(dict(price=800.0, prev=800.0), False), hint=True)),
                               ("", dict(sv, quote=None))]:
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
    print("asusnews sim:", "ok" if ok else "FAILED")
    return ok
