"""ROG AZOTH II live news ticker (Traditional Chinese).

Taiwan headlines from Google News, one at a time, up to four lines, with the news source below and the place in the
list and the time of the last update on top. The next headline comes every 8 seconds; 15 headlines are kept.
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI) and blended into the frame, because
the kit's own typeface only has Latin capitals and digits.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  INS next headline   INS+RIGHT / INS+LEFT next / previous   INS+ENTER or INS+SPACE pause / resume
  spare keys: F9 next   F10 previous   F11 pause / resume   F12 quit
Headlines: the Google News Taiwan RSS feed (news.google.com, zh-TW, no key), fetched every 5 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, unicodedata, xml.etree.ElementTree
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next, INS+RIGHT / LEFT = next / previous, INS+ENTER / SPACE = pause
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11",
            "INS+BACKSPACE": None}
FEED = "https://news.google.com/rss?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
ROTATE_S, POLL_S, MAX_ITEMS = 8, 300, 15
ACCENT = SYS_CYAN
TITLE_PX, SOURCE_PX = 13, 12                   # font heights in pixels, as in the first version
PITCH, TEXT_W, MAX_LINES = 14, R - L + 1, 4
BOX_TOP, BOX_BOT, SOURCE_Y = 12, 70, 71
ELLIPSIS = chr(0x2026)

def fetch_feed():
    req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0",
                                                "Accept": "application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("response too large")
    return data

def parse(feed, limit=MAX_ITEMS):
    """RSS -> [(headline, source)]. Google News writes "headline - source" in the title; <source> wins when present."""
    root = xml.etree.ElementTree.fromstring(feed)
    items = []
    for it in root.iter("item"):
        t = " ".join((it.findtext("title") or "").split())
        src = " ".join((it.findtext("source") or "").split())
        if " - " in t:
            t, s2 = t.rsplit(" - ", 1)
            src = src or s2
        if t:
            items.append((t, src))
        if len(items) >= limit:
            break
    if not items:
        raise ValueError("no headlines")
    return items

def wrap(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels, character by character (Chinese has no spaces).
    More than `maxlines`: the last line ends with an ellipsis."""
    lines, cur = [], ""
    for ch in text:
        if cur and measure(cur + ch) > width:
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

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, clock_text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist          # nothing is saved: the app has no settings
        self.text, self.text_ready = text, text is not None
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.poller = Poller(lambda: parse(fetch_feed()), POLL_S, 60)
        self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
        self.shown, self.ver, self.n = "", -1, 0
        self.cache = {}
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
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
    def layout(self, title, src):
        """(headline lines, source) as rasters, or as ASCII text when there is no way to draw Chinese."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None, None
        key = ("layout", title, src)
        if key not in self.cache:
            try:
                lines = wrap(lambda s: self.text.width(s, TITLE_PX), title, TEXT_W, MAX_LINES)
                src_line = clip(lambda s: self.text.width(s, SOURCE_PX), src, TEXT_W)
                self.cache[key] = (tuple(self._raster(ln, TITLE_PX) for ln in lines),
                                   self._raster(src_line, SOURCE_PX) if src_line else None)
            except Exception:
                self.text = None                               # GDI failed: fall back for good
                return None, None
        return self.cache[key]
    def view(self, data, at, err, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        hint = m < self.hint_until
        if not data:
            return dict(wait=True, err=err, hint=hint)
        n = self.n = len(data)
        if ver != self.ver:                                    # a new list: stay on the headline shown if still there
            self.ver = ver
            titles = [t for t, _ in data]
            self.idx = titles.index(self.shown) if self.shown in titles else 0
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        title, src = data[self.idx]
        self.shown = title
        lines, src_r = self.layout(title, src)
        return dict(wait=False, err=bool(err), hint=hint, i=self.idx + 1, n=n, paused=self.paused,
                    at=self.clock_text(at), old=now - at > 3 * POLL_S, lines=lines, src=src_r,
                    ascii=ascii_only(title) if lines is None else "", ascii_src=ascii_only(src) if lines is None else "")
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver)

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT = "INS NEXT  INS+< BACK"

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "NEWS", 10, 12, ACCENT, 0.17)
        csmooth(cv, "TAIWAN", 32, 12, LABEL)
        note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "NEWS.GOOGLE.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "NEWS", ACCENT, "%d/%d  %s" % (s["i"], s["n"], "OLD" if s["old"] else s["at"]),
           SYS_ORANGE if warn else LABEL2)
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
    elif s["paused"]:
        footer(cv, "PAUSED", SYS_ORANGE)
    elif s["src"] is not None:
        blit(cv, s["src"], L, SOURCE_Y, SYS_YELLOW)
    elif s["ascii_src"]:
        footer(cv, s["ascii_src"][:20], SYS_YELLOW)
    return cv

# the shape of a real Google News answer (trimmed), plus items that test the parser
SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><generator>NFE/5.0</generator><title>Google 新聞</title><link>https://news.google.com/?hl=zh-TW&amp;gl=TW</link>
<language>zh-TW</language><lastBuildDate>Wed, 02 Dec 2026 06:05:00 GMT</lastBuildDate>
<item><title>東北季風增強 北部明起轉涼有雨 氣象署提醒民眾外出注意保暖 - 範例新聞</title>
<link>https://news.google.com/rss/articles/a1?oc=5</link><guid isPermaLink="false">a1</guid>
<pubDate>Wed, 02 Dec 2026 05:40:00 GMT</pubDate><description>&lt;ol&gt;&lt;li&gt;...&lt;/li&gt;&lt;/ol&gt;</description>
<source url="https://example.com">範例新聞</source></item>
<item><title>捷運新路線今起試營運 首週免費搭乘 通勤族嘗鮮 - 範例新聞</title><pubDate>Wed, 02 Dec 2026 05:00:00 GMT</pubDate></item>
<item><title>颱風外圍環流影響 東半部及恆春半島留意豪雨 山區慎防落石坍方 民眾避免前往海邊及山區活動 各地災情持續更新中 - 範例新聞</title>
<source url="https://example.com">範例新聞</source></item>
<item><title>   </title></item>
<item><title>A - B - C</title></item>
<item><title>沒有來源的標題</title></item>
</channel></rss>"""
SAMPLE_NOW = 1796191500.0                                     # 2026-12-02 06:05 GMT, when the sample was built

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

def _app(text="glyphs"):
    c = FakeClock()
    if text == "glyphs":
        text = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    a = App(now=c.wall, mono=c.mono, text=text, clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            persist=False)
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
    data = parse(SAMPLE)
    a, c = _app()
    one = a.view(data, c.wall() - 60, "", 1)
    c.t += 2 * ROTATE_S
    a.view(data, c.wall() - 60, "", 1)
    a.on_key("F11"); a.hint_until = 0
    two = a.view(data, c.wall() - 60, "", 1)                   # the long one, paused
    a.on_key("F11"); a.on_key("F10")
    three = a.view(data, c.wall() - 60, "", 1)                 # just browsed back: the key hint shows
    return [("1_headline.png", one), ("2_long_paused.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    data = parse(SAMPLE)
    check("headlines, sources split off the title as the first version did", data,
          [("東北季風增強 北部明起轉涼有雨 氣象署提醒民眾外出注意保暖", "範例新聞"),
           ("捷運新路線今起試營運 首週免費搭乘 通勤族嘗鮮", "範例新聞"),
           ("颱風外圍環流影響 東半部及恆春半島留意豪雨 山區慎防落石坍方 民眾避免前往海邊及山區活動 各地災情持續更新中", "範例新聞"),
           ("A - B", "C"), ("沒有來源的標題", "")])
    check("limit", len(parse(SAMPLE.encode("utf-8"), 2)), 2)
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    bw = lambda s: BoxText().width(s, 13)
    check("wrap: Chinese breaks anywhere", wrap(bw, "一二三四五六七八九十", 4 * 13, 4), ["一二三四", "五六七八", "九十"])
    check("wrap: too long ends with an ellipsis", wrap(bw, "一" * 40, 4 * 13, 2), ["一" * 4, "一" * 3 + ELLIPSIS])
    check("wrap: a space at a break is dropped", wrap(bw, "一二 三四", 2 * 13, 4), ["一二", "三四"])
    check("wrap: empty", wrap(bw, "", 50, 4), [])
    check("clip", clip(bw, "一二三四", 30), "一二")
    a, c = _app(BoxText())
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"]), (True, "URLError"))
    v = a.view(data, c.wall(), "", 1)
    check("first headline", (v["i"], v["n"], v["at"], v["old"], v["paused"], len(v["lines"]), v["src"][0]),
          (1, 5, "14:05", False, False, 4, 48))
    check("lines fit the width", all(r[0] <= TEXT_W for r in v["lines"]), True)
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, c.wall(), "", 1)["i"], 1)
    c.t += 1
    check("then the next", a.view(data, c.wall(), "", 1)["i"], 2)
    c.t += ROTATE_S * 4
    check("round the end", a.view(data, c.wall(), "", 1)["i"], 1)
    a.on_key("F10")
    check("previous wraps", a.view(data, c.wall(), "", 1)["i"], 5)
    a.on_key("F9"); a.on_key("F9")
    check("next", a.view(data, c.wall(), "", 1)["i"], 2)
    a.on_key("F11"); c.t += ROTATE_S * 5
    check("paused", (a.view(data, c.wall(), "", 1)["i"], a.paused), (2, True))
    a.on_key("F11"); c.t += ROTATE_S
    check("resumed", a.view(data, c.wall(), "", 1)["i"], 3)
    check("a new list keeps the headline on screen", a.view([("新", "")] + data, c.wall(), "", 2)["i"], 4)
    c.t += 3 * POLL_S + 1
    v = a.view(data, c.wall() - 3 * POLL_S - 1, "URLError", 3)
    check("old data is flagged", (v["old"], v["err"]), (True, True))
    b, c = _app(None)
    b.text_ready = True                                        # as if GDI were missing
    v2 = b.view(data, c.wall(), "", 1)
    check("without a Chinese font: ASCII fallback", (v2["lines"], v2["ascii"], v2["src"]), (None, "", None))
    check("fallback keeps Latin text", b.view([("ABC 新聞 123", "CNA 中央社")], c.wall(), "", 2)["ascii"], "ABC 123")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
    d, c = _app(Broken())
    check("a failing GDI falls back", (d.view(data, c.wall(), "", 1)["lines"], d.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    g, c = _app()
    r = g.view(data, c.wall(), "", 1)
    check("glyph rasters", (len(r["lines"]), len(r["lines"][0][1]), all(len(x) == r["lines"][0][0] for x in r["lines"][0][1])),
          (4, 17, True))
    check("footers fit", [smooth_width(t, 7) <= TEXT_W for t in (HINT, "NEWS.GOOGLE.COM")], [True, True])
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11", "INS+1": "F9",
           "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", v), ("", v2), ("", dict(v, hint=True)), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v2, ascii="A" * 200, ascii_src="SOURCE"))]:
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
    print("news sim:", "ok" if ok else "FAILED")
    return ok
