"""ROG AZOTH II Metro Map Clock.

Your day drawn as a made-up loop line: every station is a time of day (wake, lunch, home...) and a little train shows
where you are now. A second view is a station sign with the next stop. The line is fictional and not any real railway.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS switch between the map and the station sign    INS+Esc quit
Data: none. The stations and their times are set on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, re
QUIT_KEY = False
KEYS = {0x7C: "F13"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULT_STATIONS = ["07:00 起床 WAKE UP", "09:00 開工 START WORK", "12:00 午餐 LUNCH", "15:30 下午茶 TEA TIME",
                    "18:00 下班 HOME TIME", "19:30 晚餐 DINNER", "23:00 晚安 GOOD NIGHT"]
DEFAULTS = {"stations": DEFAULT_STATIONS, "line": "日常線", "color": "orange", "view": "auto"}
LINE_COLORS = {"orange": (240, 130, 20), "teal": (0, 165, 160), "violet": (140, 92, 230), "green": (60, 170, 70),
               "rose": (228, 70, 120)}
MAX_STATIONS = 12
AUTO_SWAP = 15                                                 # seconds each view stays in "auto"
HOLD = 45                                                      # seconds a view picked with INS stays
ARRIVED = 3                                                    # minutes a station shows as "now stopping here"

def parse_station(text):
    """"HH:MM name [ENGLISH]" -> (minutes, name, english), or None."""
    m = re.match(r"^\s*(\d{1,2})[:：.](\d{2})\s+(.+)$", text if isinstance(text, str) else "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    words = m.group(3).split()
    cut = len(words)
    while cut and all(ord(c) < 128 for c in words[cut - 1]):
        cut -= 1
    name, english = " ".join(words[:cut]), " ".join(words[cut:])
    english = " ".join("".join(c for c in english.upper() if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -&'").split())[:16]
    return int(m.group(1)) * 60 + int(m.group(2)), name[:8] if name else english, english   # English only: kept whole

def stations_from(lines):
    """Sorted by time, one per minute, at most MAX_STATIONS; fewer than two usable lines give the default line."""
    found = {}
    for text in lines if isinstance(lines, list) else []:
        st = parse_station(text)
        if st and st[0] not in found and st[1]:
            found[st[0]] = st
        if len(found) == MAX_STATIONS:
            break
    if len(found) < 2:
        return stations_from(DEFAULT_STATIONS)
    return [list(found[k]) for k in sorted(found)]

def where(stations, minute):
    """(index of the station behind the train, share of the way to the next one, minutes left to the next)."""
    n = len(stations)
    i = max([k for k in range(n) if stations[k][0] <= minute], default=n - 1)
    gap = (stations[(i + 1) % n][0] - stations[i][0]) % 1440 or 1440
    gone = (minute - stations[i][0]) % 1440
    return i, gone / float(gap), gap - gone

def eta_text(left):
    return "%dH %02dM" % divmod(left, 60) if left >= 60 else "%d MIN" % left

class App:
    def __init__(self, now=datetime.datetime.now, clock=time.monotonic, persist=True):
        self.now, self.clock, self.persist = now, clock, persist
        self.opt, self.read_at = dict(DEFAULTS), None
        self.forced, self.forced_until = "", 0.0
        self.born = clock()
        self._options()
    def start(self):
        self.born = self.clock()
    def stop(self):
        pass
    def _options(self):
        if self.read_at is not None and self.clock() - self.read_at < 3.0:
            return
        self.read_at = self.clock()
        self.opt = load_options(DEFAULTS) if self.persist else dict(DEFAULTS)
        self.stations = stations_from(self.opt["stations"])
    def view(self):
        if self.forced and self.clock() < self.forced_until:
            return self.forced
        if self.opt["view"] in ("map", "sign"):
            return self.opt["view"]
        return "map" if int((self.clock() - self.born) // AUTO_SWAP) % 2 == 0 else "sign"
    def on_key(self, key):
        if key == "F13":
            self.forced = "sign" if self.view() == "map" else "map"
            self.forced_until = self.clock() + HOLD
    def snapshot(self):
        self._options()
        n = self.now()
        return {"view": self.view(), "hhmm": n.strftime("%H:%M"), "minute": n.hour * 60 + n.minute, "t": n.second,
                "stations": self.stations, "line": str(self.opt["line"])[:6],
                "color": self.opt["color"] if self.opt["color"] in LINE_COLORS else "orange"}

CJK_GLYPHS = (
    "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"
    "+Q+W4ybS"
)

# ---------------------------------------------------------------- Chinese text: Windows GDI, baked glyphs elsewhere
def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 256, 48
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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
                              ("GdiFlush", wt.BOOL, []),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn)
            f.restype, f.argtypes = res, args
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
    def raster(self, s, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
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
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        if not all(ch in g for ch in s):
            return None                                        # not baked: the caller shows its Latin fallback
        h = max((len(g[ch][1]) for ch in s), default=px)
        rows = [""] * h
        for ch in s:
            adv, rr = g[ch]
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return sum(g[ch][0] for ch in s), tuple(rows)

class Zh:
    """Chinese text on the canvas. The provider is made on first use; any failure means "cannot draw" (None)."""
    def __init__(self):
        self.text, self.cache = None, {}
    def provider(self):
        if self.text is None:
            try:
                self.text = GdiText()
            except Exception:                                  # not Windows, or GDI refused
                blob = "".join(CJK_GLYPHS)
                self.text = GlyphText(json.loads(zlib.decompress(base64.b64decode(blob)).decode("utf-8")) if blob else {})
        return self.text
    def raster(self, s, px):
        """(width, rows of coverage) cut to the rows that hold ink, or None."""
        key = (s, px)
        if key not in self.cache:
            try:
                got = self.provider().raster(s, px)
            except Exception:
                got = None
            if got is not None:
                w, rows = got
                used = [i for i, r in enumerate(rows) if r.strip("0")]
                got = (w, rows[used[0]:used[-1] + 1]) if used else (w, ())
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[key] = got
        return self.cache[key]

ZH = Zh()

def zh_fit(s, max_w, sizes):
    """(raster, px) at the first of `sizes` that fits max_w, the last one cut short if none does; (None, 0) if undrawable."""
    for px in sizes:
        got = ZH.raster(s, px)
        if got is None:
            return None, 0
        if got[0] <= max_w:
            return got, px
    while len(s) > 1:
        s = s[:-1]
        got = ZH.raster(s, sizes[-1])
        if got is None or got[0] <= max_w:
            break
    return got, sizes[-1]

def zh(cv, s, x, cy, sizes, color, align="c", max_w=116):
    """Draw s with its ink centred vertically on cy; x is the centre ("c"), left ("l") or right ("r") end.
    Returns the width, or None when Chinese cannot be drawn here (the caller then draws a Latin fallback)."""
    got, _ = zh_fit(s, max_w, sizes)
    if got is None:
        return None
    w, rows = got
    x0 = int(x - w / 2.0 + 0.5) if align == "c" else x - w if align == "r" else x
    y0 = int(cy - len(rows) / 2.0 + 0.5)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x0 + dx <= X1:
                cv.blend(x0 + dx, y0 + dy, color, int(ch, 16) / 15.0)
    return w

# ---------------------------------------------------------------- drawing
NIGHT_BG, CARD, DARK = (12, 16, 26), (226, 228, 224), (28, 30, 36)
LOOP = (29, 9, 102, 68, 19)                                    # x, y, width, height, corner radius of the loop line

def loop_point(s):
    """The point at share s (0..1) of the rounded rectangle, clockwise from the left end of its top edge."""
    x, y, w, h, r = LOOP
    sw, sh, arc = w - 2 * r, h - 2 * r, math.pi * r / 2
    parts = (("l", x + r, y, 1, 0, sw), ("a", x + w - r, y + r, -90, 0, arc), ("l", x + w, y + r, 0, 1, sh),
             ("a", x + w - r, y + h - r, 0, 0, arc), ("l", x + w - r, y + h, -1, 0, sw),
             ("a", x + r, y + h - r, 90, 0, arc), ("l", x, y + h - r, 0, -1, sh), ("a", x + r, y + r, 180, 0, arc))
    left = (s % 1.0) * (2 * sw + 2 * sh + 4 * arc)
    for kind, px, py, dx, dy, length in parts:
        if left <= length:
            if kind == "l":
                return px + dx * left, py + dy * left
            a = math.radians(dx + 90.0 * left / length)
            return px + r * math.cos(a), py + r * math.sin(a)
        left -= length
    return x + r, y

def loop_path(a, b):
    steps = max(1, int((b - a) * 120))
    return [loop_point(a + (b - a) * k / steps) for k in range(steps + 1)]

def station_name(cv, st, number, x, cy, sizes, color, max_w, align="c", fallback=8):
    """The station's name in Chinese where it can be drawn, else its English name (or its number)."""
    if zh(cv, st[1], x, cy, sizes, color, align, max_w) is not None:
        return
    text = st[2] or "STOP %d" % (number + 1)
    size = fit_size(text, max_w, (fallback, 7), 0.17)
    while len(text) > 1 and smooth_width(text, size, 0.17) > max_w:
        text = text[:-1]
    y = int(cy - size / 2.0 + 0.5)
    if align == "c":
        csmooth(cv, text, y, size, color, 0.17, x)
    elif align == "r":
        rsmooth(cv, text, x, y, size, color, 0.17)
    else:
        draw_smooth(cv, text, x, y, size, color, 0.17)

def render_map(cv, s):
    cv.rect(X0, 0, X1 - X0 + 1, H, NIGHT_BG)
    st, col = s["stations"], LINE_COLORS[s["color"]]
    n = len(st)
    i, frac, left = where(st, s["minute"])
    train = (i + frac) / n
    cv.polyline(loop_path(0, 1), 4.0, tuple(int(b + (c - b) * 0.30) for b, c in zip(NIGHT_BG, col)))
    cv.polyline(loop_path(0, train), 4.0, col)                 # the part of the day already travelled
    nxt = (i + 1) % n
    for k in range(n):
        x, y = loop_point(k / float(n))
        done = k <= i
        if k == nxt and s["t"] % 2 == 0:
            cv.dot(x, y, 6.5, col, 0.45)
        cv.dot(x, y, 4.0, LABEL if done else col)
        cv.dot(x, y, 2.3, col if done else NIGHT_BG)
    x, y = loop_point(train)
    cv.rrect(int(x) - 5, int(y) - 5, 11, 11, 4, LABEL)         # the train
    cv.rrect(int(x) - 3, int(y) - 3, 7, 4, 1, DARK)
    cv.dot(x - 2.0, y + 3.2, 1.2, col)
    cv.dot(x + 2.6, y + 3.2, 1.2, col)
    csmooth(cv, s["hhmm"], 17, 16, LABEL, 0.17)
    here = (s["minute"] - st[i][0]) % 1440 < ARRIVED
    word, show = ("本站", i) if here else ("下一站", nxt)
    if zh(cv, word, CX, 41, (11,), col) is None:
        csmooth(cv, "NOW AT" if here else "NEXT", 37, 7, col, 0.17)
    station_name(cv, st[show], show, CX, 55, (15, 13, 11), LABEL, 88, fallback=9)
    if not here:
        eta = eta_text(left)
        csmooth(cv, eta, 64, 7, LABEL2, 0.16)

def render_sign(cv, s):
    st, col = s["stations"], LINE_COLORS[s["color"]]
    n = len(st)
    i, frac, left = where(st, s["minute"])
    nxt = (i + 1) % n
    here = (s["minute"] - st[i][0]) % 1440 < ARRIVED
    show = i if here else nxt
    cv.rrect(X0, 0, X1 - X0 + 1, H, 7, CARD)
    cv.rrect(X0, 0, X1 - X0 + 1, 20, 7, col)
    cv.rect(X0, 10, X1 - X0 + 1, 10, col)
    cv.dot(31, 10, 8.0, LABEL)
    csmooth(cv, "%02d" % (show + 1), 6, 8, DARK, 0.19, 31)
    if zh(cv, s["line"], 42, 10, (12, 11, 10, 9), LABEL, "l", 58) is None:
        draw_smooth(cv, "DAY LINE", 42, 6, 8, LABEL, 0.17)
    rsmooth(cv, s["hhmm"], 135, 5, 10, LABEL, 0.17)
    word = "到站了" if here else "下一站"
    if zh(cv, word, 26, 27, (11,), col, "l") is None:
        draw_smooth(cv, "NOW AT" if here else "NEXT", 26, 24, 7, col, 0.19)
    if not here:
        eta = eta_text(left)
        rsmooth(cv, eta, 134, 24, 8, DARK, 0.17)
    station_name(cv, st[show], show, CX, 45, (22, 20, 17, 15, 13), DARK, 108, fallback=14)
    if st[show][2] and st[show][2] != st[show][1]:
        size = fit_size(st[show][2], 106, (8, 7), 0.17)
        csmooth(cv, st[show][2], 59, size, (96, 98, 104), 0.17)
    # the strip below: from the last stop to the next one, with the way ahead running as arrows
    y, a, b = 75, 32, 128
    cv.rrect(a, y - 2, b - a, 5, 2, (182, 184, 180))
    x = a + (b - a) * min(1.0, max(0.0, frac))
    cv.rrect(a, y - 2, max(5, int(x - a)), 5, 2, col)
    for k in range(int(x) + 9, b - 6, 9):
        if (k // 9 - s["t"]) % 3 == 0:
            cv.polyline([(k - 2, y - 4), (k + 2, y), (k - 2, y + 4)], 1.8, col)
    for px, done in ((a, True), (b, False)):
        cv.dot(px, y, 5.0, col)
        cv.dot(px, y, 2.6, col if done else CARD)
    cv.rrect(int(x) - 7, y - 6, 15, 11, 4, DARK)
    cv.rrect(int(x) - 5, y - 4, 5, 4, 1, (130, 210, 255))
    cv.rrect(int(x) + 1, y - 4, 5, 4, 1, (130, 210, 255))
    for wx in (x - 3.5, x + 4.5):
        cv.dot(wx, y + 6.0, 1.6, DARK)

def render(s):
    cv = Canvas()
    (render_map if s["view"] == "map" else render_sign)(cv, s)
    return cv

def sample(hh, mm, view, t=0, color="orange"):
    return {"view": view, "hhmm": "%02d:%02d" % (hh, mm), "minute": hh * 60 + mm, "t": t,
            "stations": stations_from(DEFAULT_STATIONS), "line": "日常線", "color": color}

def previews():
    return [("1_map.png", sample(10, 40, "map")), ("2_sign.png", sample(17, 37, "sign", 1)),
            ("3_night.png", sample(2, 15, "map", 1, "violet"))]

def demo():
    """The train runs through a day on the map, then the sign announces dinner."""
    out = [sample(h, m, "map", i) for i, (h, m) in enumerate(((7, 1), (8, 0), (9, 1), (10, 30), (11, 55), (12, 1),
                                                              (14, 0), (16, 45)))]
    out += [sample(h, m, "sign", i) for i, (h, m) in enumerate(((17, 20), (17, 40), (17, 55), (18, 0), (18, 30),
                                                               (19, 0), (19, 20), (19, 30)))]
    return out

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("parse", parse_station("7:05 起床 wake up"), (425, "起床", "WAKE UP"))
    check("english only", parse_station("12:00 LUNCH"), (720, "LUNCH", "LUNCH"))
    check("long english only", parse_station("12:00 lunch break"), (720, "LUNCH BREAK", "LUNCH BREAK"))
    check("bad", [parse_station(x) for x in ("25:00 X", "noon", "", None, "12:00")], [None] * 5)
    check("sorted, unique", [s[0] for s in stations_from(["12:00 b", "08:00 a", "12:00 c", "junk"])], [480, 720])
    check("too few", len(stations_from(["12:00 only"])), len(DEFAULT_STATIONS))
    check("not a list", len(stations_from("x")), len(DEFAULT_STATIONS))
    check("capped", len(stations_from(["%02d:00 s" % h for h in range(20)])), MAX_STATIONS)
    st = stations_from(["08:00 a", "12:00 b", "20:00 c"])
    check("between", where(st, 600), (0, 0.5, 120))
    check("at a station", where(st, 720), (1, 0.0, 480))
    check("eta", [eta_text(5), eta_text(60), eta_text(285)], ["5 MIN", "1H 00M", "4H 45M"])
    check("over night", where(st, 120), (2, 0.5, 360))
    check("before the first", where(st, 479)[0], 2)
    now, clock = [datetime.datetime(2026, 1, 5, 10, 40, 0)], [100.0]
    a = App(now=lambda: now[0], clock=lambda: clock[0], persist=False)
    check("map first", a.snapshot()["view"], "map")
    clock[0] += AUTO_SWAP
    check("auto swaps", a.snapshot()["view"], "sign")
    a.on_key("F13")
    check("INS", a.snapshot()["view"], "map")
    clock[0] += HOLD + 1
    a.on_key("F9")
    check("back to auto", a.forced_until < clock[0], True)
    for x, y in (loop_point(k / 40.0) for k in range(41)):
        check("loop inside", 28 <= x <= 132 and 8 <= y <= 78, True)
    saved, ZH.text = ZH.text, GlyphText({})
    for text in (ZH, None):
        for minute in (0, 1, 419, 420, 422, 700, 1080, 1380, 1439):
            for view in ("map", "sign"):
                px = render(dict(sample(minute // 60, minute % 60, view, minute), stations=st)).px
                check("inside", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1) for k in range(3)),
                      False)
        ZH.text = saved
        ZH.cache.clear()
    check("keys", KEYS, {0x7C: "F13"})
    check("quit key", QUIT_KEY, False)
    print("metroclock sim:", "ok" if ok else "FAILED")
    return ok
