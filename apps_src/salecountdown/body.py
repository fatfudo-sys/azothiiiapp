"""ROG AZOTH II Sale Countdown -- days until the big shopping days.

Built in: 618, 11.11, 12.12 and the Lunar New Year goods fair; plus your own dates from the store page.
TAG: a swinging price tag with the days left over a parcel conveyor. COUPONS: the next three as ticket stubs.
YEAR: a ring of the year with every date on it. On the day itself the tag turns gold and confetti falls.
No shop, platform or logo is named or drawn; nothing is fetched.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / INS+LEFT next / previous event   INS+ENTER back to the nearest   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
The goods-fair date differs from shop to shop: the built-in one is an estimate (21 days before Lunar New Year's Day)
and is marked EST; a date of your own can be set instead.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+ENTER": "F16", "INS+1": "F13", "INS+2": "F14",
            "INS+3": "F15", "INS+BACKSPACE": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("TAG", "COUPONS", "YEAR")
DEFAULTS = {"s618": True, "s1111": True, "s1212": True, "nianhuo": True, "nianhuo_date": "", "dates": []}
# Lunar New Year's Day (month, day). Public calendar facts; used only for the estimated goods-fair date.
LNY = {2026: (2, 17), 2027: (2, 6), 2028: (1, 26), 2029: (2, 13), 2030: (2, 3), 2031: (1, 23), 2032: (2, 11),
       2033: (1, 31), 2034: (2, 19), 2035: (2, 8), 2036: (1, 28)}
NH_LEAD = 21                                          # days before New Year's Day taken as the fair's start
TINTS = {"618": (255, 140, 20), "11.11": (232, 44, 62), "12.12": (150, 70, 225), "NH": (210, 30, 30),
         "USER": (16, 150, 140)}
EPOCH = datetime.datetime(2000, 1, 1)

def next_yearly(today, month, day):
    for y in (today.year, today.year + 1, today.year + 2, today.year + 3, today.year + 4, today.year + 5):
        try:
            d = datetime.date(y, month, day)
        except ValueError:                            # 29 February outside a leap year
            continue
        if d >= today:
            return d
    return None

def digits(s, most):
    """1 to `most` plain digits, so that int() and date() cannot overflow on a typed value."""
    return 0 < len(s) <= most and s.isascii() and s.isdigit()

def parse_md(text):
    """"MM-DD" or "MM/DD" -> (month, day) or None."""
    parts = text.strip().replace("/", "-").split("-")
    if len(parts) != 2 or not all(digits(p, 2) for p in parts):
        return None
    m, d = int(parts[0]), int(parts[1])
    try:
        datetime.date(2028, m, d)
    except ValueError:
        return None
    return m, d

def parse_user(line, today):
    """"YYYY-MM-DD name" (once) or "MM-DD name" (every year) -> (date, name) or None (bad or already past)."""
    head, _, name = line.strip().replace("\u3000", " ").partition(" ")
    bits = head.replace("/", "-").split("-")
    try:
        if len(bits) == 3 and all(digits(b, 4) for b in bits):
            d = datetime.date(int(bits[0]), int(bits[1]), int(bits[2]))
            d = d if d >= today else None
        else:
            md = parse_md(head)
            d = next_yearly(today, *md) if md else None
    except ValueError:
        return None
    return (d, name.strip()[:24] or "MY DAY") if d else None

def events(today, o):
    """Upcoming events, nearest first: {name, date, tint, est}."""
    out = []
    for flag, name, m, d in (("s618", "618", 6, 18), ("s1111", "11.11", 11, 11), ("s1212", "12.12", 12, 12)):
        if o.get(flag):
            out.append({"name": name, "date": next_yearly(today, m, d), "tint": name, "est": False})
    if o.get("nianhuo"):
        md, date, est = parse_md(str(o.get("nianhuo_date", ""))), None, False
        if md:
            date = next_yearly(today, *md)
        else:
            for y in range(today.year, today.year + 3):
                if y in LNY:
                    d = datetime.date(y, *LNY[y]) - datetime.timedelta(days=NH_LEAD)
                    if d >= today:
                        date, est = d, True
                        break
        if date:
            out.append({"name": "\u5e74\u8ca8\u7bc0", "date": date, "tint": "NH", "est": est})
    for line in list(o.get("dates") or [])[:12]:
        got = parse_user(str(line), today)
        if got:
            out.append({"name": got[1], "date": got[0], "tint": "USER", "est": False})
    out.sort(key=lambda e: e["date"])
    return out

# ---------------------------------------------------------------- names in Chinese (Windows fonts)
def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 192, 24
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
    def raster(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                     # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = max(0, min(sz.cx, self.WB)), max(0, min(sz.cy, self.HB))
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                             # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, ["".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h)]

class Names:
    """Turns a name into something drawable: ["S", TEXT] for the kit typeface, ["R", w, rows] for a Windows raster."""
    def __init__(self):
        self.gdi, self.ready, self.cache = None, False, {}
    def item(self, s, width):
        if all(ch in GLYPHS for ch in s.upper()):
            return ["S", s.upper()]
        key = (s, width)
        if key not in self.cache:
            if not self.ready:
                self.ready = True
                try:
                    self.gdi = GdiText()
                except Exception:                     # not Windows: Latin fallback
                    self.gdi = None
            got = None
            if self.gdi:
                try:
                    cut = s
                    w, rows = self.gdi.raster(cut, 12)
                    while w > width and len(cut) > 1:
                        cut = cut[:-1]
                        w, rows = self.gdi.raster(cut + "\u2026", 12)
                    got = ["R", w, rows]
                except Exception:
                    got = None
            if got is None:
                latin = "".join(ch for ch in s.upper() if ch in GLYPHS).strip()
                latin = latin or ("NY FAIR" if s == "\u5e74\u8ca8\u7bc0" else "MY DAY")
                got = ["S", latin]
            if len(self.cache) > 60:
                self.cache.clear()
            self.cache[key] = got
        return self.cache[key]

class App:
    def __init__(self, now=datetime.datetime.now, persist=True, opts=None):
        self.now, self.persist, self.fixed = now, persist, opts
        saved = load_settings({"view": 0}) if persist else {"view": 0}
        self.view = saved["view"] % len(VIEWS)
        self.sel, self.opts, self.read_at, self.hint_until = 0, dict(DEFAULTS), 0.0, 0.0
        self.names = Names()
        self.seen = None
        self._options(True)
    def start(self):
        self.hint_until = time.monotonic() + 5
    def stop(self):
        pass
    def _options(self, force=False):
        if self.fixed is not None:
            self.opts = dict(DEFAULTS, **self.fixed)
        elif self.persist and (force or time.monotonic() - self.read_at > 5):
            self.opts, self.read_at = load_options(DEFAULTS), time.monotonic()
    def on_key(self, key):
        n = max(1, len(events(self.now().date(), self.opts)))
        if key == "F13":
            self.view = (self.view + 1) % len(VIEWS)
            if self.persist:
                save_settings({"view": self.view})
        elif key == "F14":
            self.sel = (self.sel + 1) % n
        elif key == "F15":
            self.sel = (self.sel - 1) % n
        elif key == "F16":
            self.sel = 0
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        now = self.now().replace(microsecond=0)
        today = now.date()
        ev = events(today, self.opts)
        if self.seen is not None and self.seen != today:
            self.sel = 0                              # a new day: back to the nearest event
        self.seen = today
        self.sel = self.sel % len(ev) if ev else 0
        items = []
        for e in ev:
            d = e["date"]
            left = datetime.datetime(d.year, d.month, d.day) - now
            secs = max(0, int(left.total_seconds()))
            room = {"TAG": 80, "COUPONS": 68, "YEAR": 40}[VIEWS[self.view]]     # a Chinese name is cut to fit
            items.append({"name": self.names.item(e["name"], room), "tint": e["tint"], "est": e["est"],
                          "md": "%d/%d" % (d.month, d.day), "doy": d.timetuple().tm_yday,
                          "days": secs // 86400, "today": d == today,
                          "hms": "%02d:%02d:%02d" % (secs % 86400 // 3600, secs % 3600 // 60, secs % 60)})
        return {"view": VIEWS[self.view], "items": items, "sel": self.sel, "year": today.year,
                "doy": today.timetuple().tm_yday, "t": int((now - EPOCH).total_seconds()),
                "hint": time.monotonic() < self.hint_until}

# ---------------------------------------------------------------- drawing
def draw_name(cv, it, x, y, size, color, weight=0.17, centre=False, width=90):
    """A name (kit capitals `size` px tall, or a Windows raster about the same height); returns its width."""
    if it[0] == "R":
        w, rows = it[1], it[2]
        x = x - w // 2 if centre else x
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row):
                if ch != "0" and X0 <= x + dx <= X1:
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)
        return w
    s, size = it[1], fit_size(it[1], width, (size, size - 2, 7), weight)
    if smooth_width(s, size, weight) > width:
        while len(s) > 1 and smooth_width(s + "..", size, weight) > width:
            s = s[:-1]
        s = s.rstrip() + ".."
    w = smooth_width(s, size, weight)
    draw_smooth(cv, s, x - w / 2.0 if centre else x, y, size, color, weight)
    return w

def turned(px, py, ang, pivot=(80, -2)):
    c, s = math.cos(ang), math.sin(ang)
    return pivot[0] + px * c - py * s, pivot[1] + px * s + py * c

def tag_text(cv, s, cy, size, color, ang, weight=0.16):
    """Text centred on the tag, turned with it (the typeface is strokes, so the strokes are turned)."""
    w = smooth_width(s, size, weight)
    for pts in _viz_strokes(s, -w / 2.0, cy, size, weight):
        cv.polyline([turned(x, y, ang) for x, y in pts], max(1.0, size * weight), color)

def draw_parcels(cv, t):
    cv.rect(X0, 76, VIZ_W, 10, (44, 44, 50))
    cv.rect(X0, 76, VIZ_W, 1, (110, 110, 120))
    for i in range(8):                                # rollers that turn
        x = X0 + 7 + i * 15
        cv.dot(x, 81.5, 3.6, (84, 84, 94))
        a = t * 1.1 + i
        cv.polyline([(x - 2.6 * math.cos(a), 81.5 - 2.6 * math.sin(a)),
                     (x + 2.6 * math.cos(a), 81.5 + 2.6 * math.sin(a))], 1.0, (20, 20, 24))
    for i in range(4):
        x = X0 - 18 + (t * 7 + i * 37) % 148
        h = 11 if i % 2 == 0 else 8
        cv.rect(x, 76 - h, 15, h, (176, 122, 66) if i % 2 else (204, 148, 84))
        cv.rect(x + 6, 76 - h, 3, h, (240, 214, 160))
        cv.rect(x, 76 - h, 15, 1, (232, 184, 120))

def render_tag(cv, s, it):
    t, ang = s["t"], 0.055 * math.sin(s["t"] * 1.9)
    fill = (240, 180, 20) if it["today"] else TINTS[it["tint"]]
    ink = (60, 20, 0) if it["today"] else LABEL
    soft = viz_mix(fill, ink, 0.75)
    cv.polyline([turned(0, 0, ang), turned(-7, 11, ang), turned(0, 15, ang), turned(7, 11, ang), turned(0, 0, ang)],
                1.0, (190, 170, 130))
    shape = ((-47, 20), (-16, 9), (16, 9), (47, 20), (47, 66), (-47, 66))
    viz_poly(cv, [turned(x, y, ang) for x, y in shape], fill)
    cv.polyline([turned(x, y, ang) for x, y in ((-43, 23), (-15, 13))], 1.0, soft, 0.6)
    cv.polyline([turned(x, y, ang) for x, y in ((15, 13), (43, 23))], 1.0, soft, 0.6)
    hx, hy = turned(0, 15, ang)
    cv.dot(hx, hy, 2.6, BLACK)
    nx, ny = turned(0, 22, ang)
    draw_name(cv, it["name"], int(round(nx)), int(round(ny)), 10, ink, centre=True, width=80)
    if it["today"]:
        tag_text(cv, "TODAY!", 38, 19, ink, ang, 0.19)
        viz_confetti(cv, t, 30)
    elif it["days"] == 0:
        tag_text(cv, it["hms"], 37, 17, ink, ang, 0.18)
        tag_text(cv, "TO GO", 57, 7, soft, ang)
    else:
        n = str(it["days"])
        tag_text(cv, n, 35, fit_size(n, 86, (22, 19, 16), 0.19), ink, ang, 0.19)
        tag_text(cv, ("DAY " if it["days"] == 1 else "DAYS ") + it["hms"], 59, 6, soft, ang)
    draw_parcels(cv, t)
    if not it["today"]:
        draw_text(cv, "NEXT" if s["sel"] == 0 else "#%d" % (s["sel"] + 1), 23, 3, 1, GRAY1)
        rtext(cv, it["md"], 137, 3, 1, LABEL2)
        if it["est"]:
            rtext(cv, "EST", 137, 12, 1, SYS_YELLOW)
    viz_clip(cv)

def count_text(it):
    """The figure and its unit for the small views; on the eve the hours and minutes rather than "0 DAYS"."""
    if it["days"] == 0:
        return it["hms"][:5], "TO GO"
    return str(it["days"]), "DAY" if it["days"] == 1 else "DAYS"

def render_coupons(cv, s):
    items, sel, t = s["items"], s["sel"], s["t"]
    start = min(sel, max(0, len(items) - 3))
    # the stubs close up while the key hint shows, so that it covers none of them
    pitch, high, top, low = (25, 24, 0, 15) if s["hint"] else (28, 26, 2, 17)
    for row, it in enumerate(items[start:start + 3]):
        y, tint, on = top + row * pitch, TINTS[it["tint"]], start + row == sel
        body = tint if on else viz_mix(BLACK, tint, 0.45)
        cv.rrect(23, y, 115, high, 4, body)
        for yy in range(y + 2, y + high - 1, 4):      # the perforation and its two bitten notches
            cv.rect(98, yy, 1, 2, viz_mix(body, BLACK, 0.55))
        cv.dot(98.5, y, 3.2, BLACK)
        cv.dot(98.5, y + high, 3.2, BLACK)
        if on:                                        # a glint that slides over the chosen coupon
            gx = 26 + (t * 17) % 90
            viz_poly(cv, [(gx + 6, y), (gx + 13, y), (gx + 5, y + high), (gx - 2, y + high)], LABEL, 0.16)
        draw_name(cv, it["name"], 27, y + (3 if s["hint"] else 4), 10, LABEL, width=68)
        draw_text(cv, it["md"] + (" EST" if it["est"] else ""), 27, y + low, 1, viz_mix(body, LABEL, 0.82))
        if it["today"]:
            csmooth(cv, "NOW", y + 8, 10, LABEL, 0.19, 118)
        else:
            n, unit = count_text(it)
            sizes = (11, 9, 7, 6) if s["hint"] else (13, 11, 9, 7, 6)          # lower stubs, smaller figures
            csmooth(cv, n, y + (2 if s["hint"] else 3), fit_size(n, 34, sizes, 0.18), LABEL, 0.18, 118)
            csmooth(cv, unit, y + low + 1, 6, viz_mix(body, LABEL, 0.82), 0.17, 118)

def render_year(cv, s, it):
    cx, cy, r, t = 59, 43, 30, s["t"]
    ydays = 366 if s["year"] % 4 == 0 else 365
    def ang(doy):
        return math.radians(-90 + 360.0 * (doy - 1) / ydays)
    for m in range(12):
        cv.ring(cx, cy, r, 5.0, (70, 70, 80) if m % 2 else (46, 46, 54), 1 / 12.0 - 0.006, -90 + 30 * m)
    start = -90 + 360.0 * (s["doy"] - 1) / ydays
    tint = TINTS[it["tint"]]
    cv.ring(cx, cy, r + 6, 1.8, tint, ((it["doy"] - s["doy"]) % ydays) / float(ydays), start)
    for i, e in enumerate(s["items"]):
        a, big = ang(e["doy"]), i == s["sel"]
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if big:
            cv.dot(x, y, 6.0 if t % 2 else 5.0, TINTS[e["tint"]], 0.4)
        cv.dot(x, y, 3.8 if big else 2.8, viz_mix(TINTS[e["tint"]], LABEL, 0.2))
    a = ang(s["doy"])
    cv.polyline([(cx + 14 * math.cos(a), cy + 14 * math.sin(a)), (cx + (r - 3) * math.cos(a), cy + (r - 3) * math.sin(a))],
                1.8, LABEL)
    cv.dot(cx, cy, 13, BLACK)
    csmooth(cv, str(s["year"]), cy - 3, 7, LABEL2, 0.16, cx)
    bright = viz_mix(tint, LABEL, 0.3)
    draw_name(cv, it["name"], 118, 10, 9, bright, centre=True, width=40)
    if it["today"]:
        csmooth(cv, "NOW!", 33, 14, SYS_YELLOW, 0.19, 118)
    else:
        n, unit = count_text(it)
        csmooth(cv, n, 29, fit_size(n, 40, (22, 18, 15, 12, 10, 8), 0.19), LABEL, 0.19, 118)
        csmooth(cv, unit, 55, 7, GRAY1, 0.17, 118)
    ctext(cv, it["md"] + (" EST" if it["est"] else ""), 65, 1, LABEL2, 118)          # above the key hint

def render(s):
    cv = Canvas()
    if not s["items"]:
        csmooth(cv, "NO DATES", 30, 14, LABEL, 0.17)
        csmooth(cv, "TURN ONE ON IN THE STORE", 52, 7, GRAY1)
        return cv
    it = s["items"][s["sel"]]
    if s["view"] == "TAG":
        render_tag(cv, s, it)
    elif s["view"] == "COUPONS":
        render_coupons(cv, s)
    else:
        render_year(cv, s, it)
    if s["hint"]:
        cv.rrect(22, 74, 117, 12, 4, (10, 10, 12))
        footer(cv, "%s VIEW  %s NEXT" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS)))
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
SAMPLE = {"dates": ["12-24 GIFTS"]}

def _at(app, when, view="TAG", sel=0):
    app.now = lambda: when
    app.view, app.sel, app.seen = VIEWS.index(view), sel, when.date()
    return app.snapshot()

def previews():
    a = App(persist=False, opts=SAMPLE)
    D = datetime.datetime
    return [("1_tag.png", _at(a, D(2026, 10, 3, 20, 15, 8))),
            ("2_coupons.png", _at(a, D(2026, 11, 2, 9, 30, 2), "COUPONS")),
            ("3_year.png", _at(a, D(2026, 9, 14, 12, 0, 1), "YEAR", 2))]

def demo():
    a, D = App(persist=False, opts=SAMPLE), datetime.datetime
    frames = [_at(a, D(2026, 11, 3, 20, 0, i)) for i in range(5)]
    frames += [_at(a, D(2026, 11, 3, 20, 0, 5 + i), "COUPONS", i // 2) for i in range(4)]
    frames += [_at(a, D(2026, 11, 3, 20, 0, 9 + i), "YEAR", i // 2) for i in range(4)]
    frames += [_at(a, D(2026, 11, 10, 23, 59, 56) + datetime.timedelta(seconds=i)) for i in range(9)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    D, Date = datetime.datetime, datetime.date
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E, 0x7F], False))
    ev = events(Date(2026, 10, 1), dict(DEFAULTS))
    check("order", [(e["name"], e["date"]) for e in ev],
          [("11.11", Date(2026, 11, 11)), ("12.12", Date(2026, 12, 12)), ("\u5e74\u8ca8\u7bc0", Date(2027, 1, 16)),
           ("618", Date(2027, 6, 18))])
    check("estimate is marked", [e["est"] for e in ev], [False, False, True, False])
    check("own fair date", [(e["date"], e["est"]) for e in events(Date(2026, 10, 1), dict(DEFAULTS, nianhuo_date="01/05"))
                            if e["tint"] == "NH"], [(Date(2027, 1, 5), False)])
    check("day itself counts", events(Date(2026, 11, 11), dict(DEFAULTS))[0]["name"], "11.11")
    check("day after rolls over", events(Date(2026, 11, 12), dict(DEFAULTS))[-1]["date"], Date(2027, 11, 11))
    check("yearly user date", parse_user("12-24 X", Date(2026, 12, 25)), (Date(2027, 12, 24), "X"))
    check("one-off past", parse_user("2026-01-01 X", Date(2026, 6, 1)), None)
    check("leap day", parse_user("02-29 L", Date(2026, 3, 1)), (Date(2028, 2, 29), "L"))
    for bad in ("", "13-01 X", "02-30 X", "hello", "2026-13-01 A", "99999999999999999999-01-01 A",
                "99999999999999999999-01 A", "\u00b2-01 A"):
        check("bad line " + bad, parse_user(bad, Date(2026, 1, 1)), None)
    for bad in ("\u00b2-1", "99999999999999999999-1", "x"):
        check("bad fair date " + bad, [e["est"] for e in events(Date(2026, 10, 1), dict(DEFAULTS, nianhuo_date=bad))
                                       if e["tint"] == "NH"], [True])
    eve = {"days": 0, "hms": "11:59:59"}
    check("eve is not 0 days", count_text(eve), ("11:59", "TO GO"))
    check("one day", count_text({"days": 1, "hms": "00:00:00"}), ("1", "DAY"))
    far = App(persist=False, opts={"dates": ["9999-12-31 FAR"]})
    for view in VIEWS:
        render(_at(far, D(2026, 1, 1), view, 4))
    off = {"s618": False, "s1111": False, "s1212": False, "nianhuo": False, "dates": []}
    e = App(persist=False, opts=off)
    render(_at(e, D(2026, 1, 1)))
    e.on_key("F14")
    check("empty stays put", e.sel, 0)
    a = App(persist=False, opts={})
    s = _at(a, D(2026, 11, 9, 12, 0, 0))
    check("days left", (s["items"][0]["days"], s["items"][0]["hms"], s["items"][0]["today"]), (1, "12:00:00", False))
    s = _at(a, D(2026, 11, 10, 23, 59, 59))
    check("last second", (s["items"][0]["days"], s["items"][0]["hms"]), (0, "00:00:01"))
    render(s)
    s = _at(a, D(2026, 11, 11, 0, 0, 1))
    check("today", s["items"][0]["today"], True)
    render(s)
    a.on_key("F14"); check("next event", a.sel, 1)
    a.on_key("F15"); a.on_key("F15"); check("wraps back", a.sel, 3)
    a.on_key("F16"); check("nearest", a.sel, 0)
    a.on_key("F13"); check("next view", a.view, 1)
    for view in VIEWS:
        for when in (D(2026, 11, 11, 8), D(2026, 6, 1, 8), D(2027, 1, 16, 8)):
            for sel in range(4):
                cv = render(dict(_at(a, when, view, sel), hint=sel == 1))
                side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                           for k in range(3))
                check("side strips black " + view, side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("salecountdown sim:", "ok" if ok else "FAILED")
    return ok
