"""ROG AZOTH II Anniversary -- countdowns and days-since in your support colour.

HEART: a beating heart that fills up towards the next milestone, with the day number inside.
LIVE: rows of penlights swaying in your colour under a neon day number.
LIST: every date you set, with days to go or days since.
On a yearly anniversary (and, if wanted, every 100 days) heart confetti falls.
Dates and names are typed on the store page; nothing is sent anywhere.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next scene   INS+RIGHT / INS+LEFT next / previous date   INS+ENTER next colour   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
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
SCENES = ("HEART", "LIVE", "LIST")
COLORS = {"red": (255, 56, 60), "orange": (255, 140, 0), "yellow": (255, 205, 0), "green": (40, 205, 90),
          "mint": (70, 225, 200), "aqua": (50, 185, 255), "blue": (45, 105, 255), "purple": (170, 80, 235),
          "pink": (255, 70, 150), "white": (225, 225, 240)}
ORDER = tuple(COLORS)
DEFAULTS = {"entries": [], "color": "pink", "day1": True, "hundred": True, "beep": False}
EPOCH = datetime.datetime(2000, 1, 1)

def in_year(d, year):
    """The same month and day in another year (29 February falls on the 28th)."""
    try:
        return d.replace(year=year)
    except ValueError:
        return datetime.date(year, 2, 28)

def parse_entry(line):
    """"YYYY-MM-DD name" -> (date, name) or None."""
    head, _, name = str(line).strip().replace("\u3000", " ").partition(" ")
    bits = head.replace("/", "-").replace(".", "-").split("-")
    if len(bits) != 3 or not all(0 < len(b) <= 4 and b.isascii() and b.isdigit() for b in bits) or len(bits[0]) != 4:
        return None
    try:
        d = datetime.date(int(bits[0]), int(bits[1]), int(bits[2]))
    except ValueError:
        return None
    return d, name.strip()[:24] or "MY DAY"

def ordinal(n):
    return "%d%s" % (n, "TH" if 10 <= n % 100 <= 20 else {1: "ST", 2: "ND", 3: "RD"}.get(n % 10, "TH"))

def measure(d, today, day1=True, hundred=True):
    """What to show for one date: the big number, its label, the next milestone and how far along it is."""
    if d > today:                                     # a countdown
        n = (d - today).days
        return {"past": False, "n": n, "unit": "DAYS TO GO" if n != 1 else "DAY TO GO", "party": "",
                "next": "ON %d/%d/%d" % (d.year, d.month, d.day), "frac": max(0.04, 1 - min(n, 100) / 100.0)}
    since = (today - d).days
    n = since + 1 if day1 else since
    years = today.year - d.year
    if in_year(d, today.year) > today:
        years -= 1
    party = ""
    if years >= 1 and in_year(d, d.year + years) == today:
        party = ordinal(years) + " ANNIVERSARY!"
    elif hundred and n > 0 and n % 100 == 0:
        party = "DAY %d!" % n
    elif since == 0:
        party = "TODAY!"
    prev_y, next_y = in_year(d, d.year + years), in_year(d, d.year + years + 1)
    goals = [((next_y - today).days, prev_y, next_y, ordinal(years + 1) + " YEAR")]
    if hundred:
        k = n // 100 + 1
        day_of = lambda v: d + datetime.timedelta(days=v - (1 if day1 else 0))
        goals.append(((day_of(k * 100) - today).days, day_of((k - 1) * 100) if k > 1 else d, day_of(k * 100),
                      "DAY %d" % (k * 100)))
    left, a, b, what = min(goals)
    frac = (today - a).days / float(max(1, (b - a).days))
    return {"past": True, "n": n, "unit": "DAYS" if n != 1 else "DAY", "party": party,
            "next": "%s IN %d" % (what, left), "frac": 1.0 if party else max(0.06, min(1.0, frac))}

def parse_entries(lines):
    return [e for e in (parse_entry(x) for x in list(lines or [])[:12]) if e]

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
                latin = latin or "MY DAY"
                got = ["S", latin]
            if len(self.cache) > 60:
                self.cache.clear()
            self.cache[key] = got
        return self.cache[key]

class App:
    def __init__(self, now=datetime.datetime.now, persist=True, opts=None):
        self.now, self.persist, self.fixed = now, persist, opts
        saved = load_settings({"scene": 0, "color": "", "base": ""}) if persist else {"scene": 0, "color": "", "base": ""}
        self.scene = saved["scene"] % len(SCENES)
        self.picked = saved["color"] if saved["color"] in COLORS else ""
        self.base = saved["base"]                     # the store colour when the key picked another one
        self.sel, self.opts, self.read_at, self.hint_until = 0, dict(DEFAULTS), 0.0, 0.0
        self.seen, self.rang = None, None             # (day, dates) last looked at; the day the chime played
        self.names = Names()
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
    def color(self):
        if self.picked and self.base == self.opts["color"]:
            return self.picked                        # a key choice lasts until the store setting changes
        return self.opts["color"] if self.opts["color"] in COLORS else "pink"
    def _save(self):
        if self.persist:
            save_settings({"scene": self.scene, "color": self.picked, "base": self.base})
    def on_key(self, key):
        n = max(1, len(parse_entries(self.opts["entries"])))
        if key == "F13":
            self.scene = (self.scene + 1) % len(SCENES)
            self._save()
        elif key == "F14":
            self.sel = (self.sel + 1) % n
        elif key == "F15":
            self.sel = (self.sel - 1) % n
        elif key == "F16":
            self.picked = ORDER[(ORDER.index(self.color()) + 1) % len(ORDER)]
            self.base = self.opts["color"]
            self._save()
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        now = self.now().replace(microsecond=0)
        today = now.date()
        items = []
        room = 54 if SCENES[self.scene] == "LIST" else 100        # a Chinese name is cut to the room it gets
        for d, name in parse_entries(self.opts["entries"]):
            m = measure(d, today, self.opts["day1"], self.opts["hundred"])
            m["name"] = self.names.item(name, room)
            m["date"] = "%d/%d/%d" % (d.year, d.month, d.day)
            items.append(m)
        self.sel = self.sel % len(items) if items else 0
        party = next((i for i, m in enumerate(items) if m["party"]), None)
        key = (today, repr(self.opts["entries"]))
        if key != self.seen:                          # a new day or new dates: bring up the one being celebrated
            self.seen = key
            if party is not None and not items[self.sel]["party"]:
                self.sel = party
        if self.opts["beep"] and party is not None and self.rang != today:
            self.rang = today
            beep((784, 140), (988, 140), (1319, 260))
        return {"scene": SCENES[self.scene], "items": items, "sel": self.sel, "color": self.color(),
                "t": int((now - EPOCH).total_seconds()), "hint": time.monotonic() < self.hint_until}

# ---------------------------------------------------------------- drawing
def draw_name(cv, it, y, size, color, weight=0.17, width=110, x=CX, centre=True):
    if it[0] == "R":
        w, rows = it[1], it[2]
        x = x - w // 2 if centre else x
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row):
                if ch != "0" and X0 <= x + dx <= X1 and dx < width:
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)
        return
    s = it[1]
    size = fit_size(s, width, (size, size - 1, 7), weight)
    if smooth_width(s, size, weight) > width:
        while len(s) > 1 and smooth_width(s + "..", size, weight) > width:
            s = s[:-1]
        s = s.rstrip() + ".."
    draw_smooth(cv, s, x - smooth_width(s, size, weight) / 2.0 if centre else x, y, size, color, weight)

def heart_points(cx, cy, k, n=56):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        pts.append((cx + k * x, cy - k * y))
    return pts

def outlined(cv, s, y, size, color, cx=CX, weight=0.19, edge=(30, 8, 20)):
    """Text with a dark rim so that it reads on any support colour."""
    w = smooth_width(s, size, weight)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (-1, -1)):
        draw_smooth(cv, s, cx - w / 2.0 + dx, y + dy, size, edge, weight)
    draw_smooth(cv, s, cx - w / 2.0, y, size, color, weight)

def small_heart(cv, x, y, k, color, a=1.0):
    viz_poly(cv, heart_points(x, y, k, 24), color, a)

def render_heart(cv, s, it):
    t, col = s["t"], COLORS[s["color"]]
    viz_vgrad(cv, ((0, 0, 0), viz_mix(BLACK, col, 0.16)))
    for i in range(8):                                # little hearts rising at both sides
        side = i % 2
        x = (30 if side else 130) + 7 * math.sin(t * 0.8 + i * 2.3)
        y = 86 - (t * (4 + i % 3) + i * 23) % 96
        small_heart(cv, x, y, 0.22 + 0.04 * (i % 3), col, 0.35 + 0.1 * (i % 4))
    k = 2.06 if t % 2 else 1.96                       # the heartbeat
    cy = 42
    outer = heart_points(CX, cy, k)
    top, bot = min(p[1] for p in outer), max(p[1] for p in outer)
    level = bot - (bot - top) * it["frac"]
    viz_poly(cv, outer, viz_mix(BLACK, col, 0.30))
    viz_poly(cv, [(x, max(y, level + 1.2 * math.sin(x / 6.0 + t * 1.7))) for x, y in outer], col)
    cv.polyline(outer + outer[:1], 1.6, viz_mix(col, LABEL, 0.45))
    cv.dot(CX - 22, cy - 15, 3.0, LABEL, 0.55)
    n = str(it["n"])
    size = fit_size(n, 50, (25, 21, 17, 13), 0.19)
    outlined(cv, n, 30 + (25 - size) // 2, size, LABEL)
    outlined(cv, it["unit"] if it["past"] else "TO GO", 58, 7, LABEL)
    viz_clip(cv)
    draw_name(cv, it["name"], 3, 9, LABEL, width=112)
    if it["party"]:
        viz_confetti(cv, t, 24, colors=(col, LABEL, SYS_YELLOW, viz_mix(col, LABEL, 0.5)))
        outlined(cv, it["party"], 76, 8, SYS_YELLOW)
    else:
        csmooth(cv, it["next"], 77, 7, LABEL2, 0.16)

def penlight(cv, x, base, length, angle, color, fat):
    tx, ty = x + length * math.sin(angle), base - length * math.cos(angle)
    hx, hy = x + 3.5 * math.sin(angle), base - 3.5 * math.cos(angle)
    cv.polyline([(x, base), (hx, hy)], fat * 0.7, (80, 80, 90))
    cv.polyline([(hx, hy), (tx, ty)], fat * 2.1, color, 0.22)
    cv.polyline([(hx, hy), (tx, ty)], fat, viz_mix(color, LABEL, 0.25))

def render_live(cv, s, it):
    t, col = s["t"], COLORS[s["color"]]
    viz_vgrad(cv, (viz_mix(BLACK, col, 0.05), viz_mix(BLACK, col, 0.22)))
    for i, sx in enumerate((40, 120)):                # two stage lights sweeping
        sway = 30 * math.sin(t * 0.7 + i * 2.6)
        viz_poly(cv, [(sx - 2, 0), (sx + 2, 0), (sx + sway + 14, 66), (sx + sway - 14, 66)], col, 0.13)
    draw_name(cv, it["name"], 3, 9, LABEL, width=108)
    n = str(it["n"])
    size = fit_size(n, 100, (27, 23, 19), 0.11)
    viz_neon_text(cv, n, 18, size, col, glow=4.0, weight=0.12)
    csmooth(cv, it["party"] or it["unit"], 50, 8, SYS_YELLOW if it["party"] else viz_mix(col, LABEL, 0.6), 0.17)
    for row, (base, length, step, fat) in enumerate(((73, 9, 11, 1.8), (80, 11, 13, 2.3), (90, 14, 17, 3.0))):
        x = X0 + 4 + row * 3
        while x < X1 - 2:
            wob = viz_rand(int(x), row) * 0.35
            a = 0.55 * math.sin(t * 2.1 + row * 0.5 + wob * 3)
            shade = viz_mix(BLACK, col, 0.6 + 0.2 * row)
            penlight(cv, x, base + int(3 * wob), length, a, shade, fat)
            cv.dot(x + 1, base + 3 + int(3 * wob), 3.4 + row, (10, 8, 14))        # the crowd's heads
            x += step
    viz_clip(cv)
    if it["party"]:
        viz_confetti(cv, t, 20, colors=(col, LABEL, SYS_YELLOW))

def render_list(cv, s):
    items, sel, col = s["items"], s["sel"], COLORS[s["color"]]
    start = min(max(0, sel - 1), max(0, len(items) - 4))
    for row, it in enumerate(items[start:start + 4]):
        y, on = 3 + row * 21, start + row == sel
        cv.rrect(23, y, 115, 19, 6, viz_mix(BLACK, col, 0.42) if on else (24, 22, 30))
        cv.rrect(23, y, 4, 19, 2, col if on else viz_mix(BLACK, col, 0.55))
        small_heart(cv, 36, y + 8.5, 0.36 if on and s["t"] % 2 else 0.31, col if on else viz_mix(BLACK, col, 0.7))
        draw_name(cv, it["name"], y + 6, 8, LABEL, width=54, x=45, centre=False)
        v = "%s%d" % ("" if it["past"] else "-", it["n"])
        size = fit_size(v, 34, (11, 9, 7), 0.18)
        rsmooth(cv, v, 134, y + 4 + (11 - size) // 2, size, SYS_YELLOW if it["party"] else viz_mix(col, LABEL, 0.55), 0.18)

def render(s):
    cv = Canvas()
    col = COLORS[s["color"]]
    if not s["items"]:
        k = 1.5 if s["t"] % 2 else 1.4
        viz_poly(cv, heart_points(CX, 30, k), col)
        csmooth(cv, "ADD YOUR DATES", 61, 9, LABEL, 0.17)
        csmooth(cv, "ON THE STORE PAGE", 75, 7, GRAY1)
        return cv
    it = s["items"][s["sel"]]
    if s["scene"] == "HEART":
        render_heart(cv, s, it)
    elif s["scene"] == "LIVE":
        render_live(cv, s, it)
    else:
        render_list(cv, s)
    if s["hint"]:
        cv.rrect(22, 74, 117, 12, 4, (10, 10, 12))
        footer(cv, "%s SCENE  %s NEXT" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS)))
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (invented dates)
SAMPLE = {"entries": ["2025-04-12 FIRST LIVE", "2027-03-20 NEXT TOUR", "2023-12-25 WE MET"], "color": "pink"}

def _at(app, when, scene="HEART", sel=0, color="pink"):
    app.now = lambda: when
    app.scene, app.sel, app.picked, app.base = SCENES.index(scene), sel, color, app.opts["color"]
    return app.snapshot()

def previews():
    a, D = App(persist=False, opts=SAMPLE), datetime.datetime
    return [("1_heart.png", _at(a, D(2026, 10, 3, 20, 0, 1))),
            ("2_live.png", _at(a, D(2026, 10, 3, 20, 0, 2), "LIVE", 1, "aqua")),
            ("3_list.png", _at(a, D(2026, 10, 3, 20, 0, 3), "LIST", 0, "purple"))]

def demo():
    a, D = App(persist=False, opts=SAMPLE), datetime.datetime
    base = D(2026, 10, 3, 20, 0, 0)
    step = lambda i: base + datetime.timedelta(seconds=i)
    frames = [_at(a, step(i)) for i in range(5)]
    frames += [_at(a, step(5 + i), "LIVE", 0, "pink") for i in range(3)]
    frames += [_at(a, step(8 + i), "LIVE", 0, "aqua") for i in range(2)]
    frames += [_at(a, step(10 + i), "LIVE", 0, "yellow") for i in range(2)]
    frames += [_at(a, step(12 + i), "LIST", i // 1 % 3, "purple") for i in range(3)]
    frames += [_at(a, D(2027, 3, 20, 9, 0, i), "HEART", 1, "aqua") for i in range(3)]
    frames += [_at(a, D(2027, 4, 12, 9, 0, i), "HEART", 0, "pink") for i in range(3)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    D, Date = datetime.datetime, datetime.date
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E, 0x7F], False))
    check("entry", parse_entry("2024/03/05 A B"), (Date(2024, 3, 5), "A B"))
    for bad in ("", "03-05 x", "2024-13-01 x", "abc", "2024-02-30", "2024-99999999999999999999-01 x", "2024-\u00b2-01 x"):
        check("bad " + bad, parse_entry(bad), None)
    m = measure(Date(2026, 1, 1), Date(2026, 1, 1))
    check("day one", (m["n"], m["unit"], m["party"]), (1, "DAY", "TODAY!"))
    m = measure(Date(2026, 1, 1), Date(2026, 4, 10))
    check("day 100", (m["n"], m["party"], m["frac"]), (100, "DAY 100!", 1.0))
    m = measure(Date(2025, 4, 12), Date(2026, 4, 12))
    check("first year", (m["n"], m["party"]), (366, "1ST ANNIVERSARY!"))
    m = measure(Date(2025, 4, 12), Date(2026, 4, 1))
    check("next goal", m["next"], "1ST YEAR IN 11")
    check("day1 off", measure(Date(2026, 1, 1), Date(2026, 1, 2), False)["n"], 1)
    check("leap anniversary", measure(Date(2024, 2, 29), Date(2025, 2, 28))["party"], "1ST ANNIVERSARY!")
    m = measure(Date(2026, 2, 1), Date(2026, 1, 1))
    check("countdown", (m["past"], m["n"]), (False, 31))
    check("ordinals", [ordinal(i) for i in (1, 2, 3, 4, 11, 12, 13, 21)],
          ["1ST", "2ND", "3RD", "4TH", "11TH", "12TH", "13TH", "21ST"])
    p = App(now=lambda: D(2026, 12, 25, 9), persist=False, opts=SAMPLE)
    s = p.snapshot()
    check("opens on the date being celebrated", (s["sel"], s["items"][s["sel"]]["party"]), (2, "3RD ANNIVERSARY!"))
    p.on_key("F14"); check("keys still move away from it", p.snapshot()["sel"], 0)
    a = App(now=lambda: D(2026, 10, 3, 20), persist=False, opts=dict(SAMPLE, color="green"))
    check("store colour", a.color(), "green")
    a.on_key("F16"); check("next colour", a.color(), "mint")
    a.fixed = dict(SAMPLE, color="red"); a.snapshot(); check("store change wins", a.color(), "red")
    a.on_key("F14"); check("next entry", a.sel, 1)
    a.on_key("F15"); a.on_key("F15"); check("wraps", a.sel, 2)
    a.on_key("F13"); check("scene", a.scene, 1)
    e = App(persist=False, opts={})
    render(e.snapshot()); e.on_key("F14"); check("empty", e.sel, 0)
    long = App(persist=False, opts={"entries": ["1990-01-01 AN EXTREMELY LONG NAME HERE"] * 6})
    for scene in SCENES:
        for color in ORDER:
            for app, sel in ((a, 0), (a, 1), (long, 5)):
                cv = render(dict(_at(app, D(2026, 12, 25, 8, 0, 1), scene, sel, color), hint=color == "white"))
                side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                           for k in range(3))
                check("side strips black %s %s" % (scene, color), side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("anniversary sim:", "ok" if ok else "FAILED")
    return ok
