"""ROG AZOTH II Spin the Wheel.

A wheel of names you type in (who goes first, what to eat, which chore is mine). INS spins it; it slows down and stops
with the pointer on one of them, and the name is shown large. Every name has the same chance. With no names set up it
holds the numbers 1 to 8. It can also leave each picked name out until everyone had a turn.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS spin   INS+SPACE spin   INS+BACKSPACE put everyone back   INS+ESC quit   (F12 is not taken)
Data: only the names from the settings page. No network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random, unicodedata
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+SPACE": "F13", "INS+BACKSPACE": "F14"}
SPIN_S = 4.5
TURNS = 4
PARTY_S = 4.0                    # confetti after a pick
MAX_NAMES = 30
WCX, WCY = 80, 99               # the wheel's centre is far below the middle: only its upper dome is on the screen
R_OUT, R_IN = 77.0, 40.0
R_TEXT = 60.0
NIGHT = (22, 12, 44)
COLOURS = ((255, 82, 92), (255, 196, 40), (64, 200, 110), (40, 138, 232), (156, 92, 224), (255, 134, 50),
           (30, 196, 196), (244, 92, 176))

# ---------------------------------------------------------------- names (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper().replace("[", "(").replace("]", ")")
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 256, 28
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
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz
    def width(self, s, px):
        return self._size(s, px).cx
    def raster(self, s, px):
        sz = self._size(s, px)
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

class Names:
    """Turns a name into something render() can draw: ("K", latin) for the kit typeface or ("R", width, rows)."""
    def __init__(self, gdi=None):
        self.gdi, self.cache = gdi, {}
    def item(self, s, max_w, px, fallback):
        key = (s, max_w, px, fallback)
        out = self.cache.get(key)
        if out is None:
            if len(self.cache) > 200:
                self.cache.clear()
            out = None
            if self.gdi is not None and needs_font(s):
                try:
                    cut = s
                    while len(cut) > 1 and self.gdi.width(cut + ("" if cut == s else ".."), px) > max_w:
                        cut = cut[:-1]
                    out = ("R",) + self.gdi.raster(cut if cut == s else cut + "..", px)
                except Exception:
                    out = None
            if out is None:
                out = ("K", ascii_only(s) or fallback)
            self.cache[key] = out
        return out

def trim(s, max_w, size, weight=0.15):
    if smooth_width(s, size, weight) <= max_w:
        return s
    while s and smooth_width(s + "..", size, weight) > max_w:
        s = s[:-1]
    return s.rstrip() + ".."

def draw_item(cv, item, x, y, size, color, max_w, centre=None, weight=0.15):
    """A name from Names.item() with its capitals' top at y; centre = x of the middle instead of a left edge."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = int(centre - min(w, max_w) / 2) if centre is not None else x
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row[:max_w]):
                if ch != "0" and X0 <= x + dx <= X1:
                    cv.blend(x + dx, y - 2 + dy, color, int(ch, 16) / 15.0)
    else:
        s = trim(item[1], max_w, size, weight)
        if centre is not None:
            csmooth(cv, s, y, size, color, weight, centre)
        else:
            draw_smooth(cv, s, x, y, size, color, weight)

def clean_names(v):
    out = []
    for n in v if isinstance(v, list) else []:
        if isinstance(n, str):
            n = " ".join("".join(c if c >= " " else " " for c in n).split())[:40]
            if n:
                out.append(n)
    return out[:MAX_NAMES]

def colour_of(i, n):
    """The colour of segment i of n; the last one never matches its neighbour, the first."""
    k = i % len(COLOURS)
    if n > 1 and i == n - 1 and k == 0:
        k = 3
    return COLOURS[k]

def under_pointer(rot, n):
    """Which segment the pointer at the top is on, with the wheel turned `rot` degrees clockwise."""
    return int((-rot % 360.0) / (360.0 / n)) % n

def landing(rot0, winner, n, within, turns=TURNS):
    """The rotation at which the wheel stops on `winner`, `within` (0..1) of the way across its segment."""
    target = -(winner + within) * 360.0 / n
    return rot0 + (target - rot0) % 360.0 + 360.0 * turns

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"names": [], "title": "", "remove": False, "beep": True}

class App:
    def __init__(self, now=time.monotonic, rng=None, options=None, text=None, persist=True):
        self.now, self.persist = now, persist
        self.rng = rng or random.SystemRandom()
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.names = Names(text)
        self.removed = []
        if persist:
            self.removed = [x for x in load_settings({"removed": []})["removed"] if isinstance(x, str)]
        self.spin, self.winner, self.rot = None, None, 8.0
        self.read_at = 0.0

    def start(self):
        if self.names.gdi is None:
            self.names.gdi = windows_text()
        if self.persist:
            self.opts = load_options(OPTION_DEFAULTS)

    def stop(self):
        pass

    def everyone(self):
        return clean_names(self.opts["names"]) or [str(i) for i in range(1, 9)]

    def wheel(self):
        """The names on the wheel now. A spinning or just stopped wheel keeps the set it was spun with."""
        if self.spin is not None:
            return self.spin["names"]
        left = list(self.everyone())
        if self.opts["remove"]:
            for n in self.removed:
                if n in left:
                    left.remove(n)
        return left or self.everyone()

    def _still_out(self, picked):
        """Those of `picked` that are still on the list (a name typed twice can be out twice)."""
        pool, out = self.everyone(), []
        for n in picked:
            if n in pool:
                pool.remove(n)
                out.append(n)
        return out

    def _save(self):
        if self.persist:
            save_settings({"removed": self.removed})

    def on_key(self, key):
        now = self.now()
        if key == "F14":
            self.removed, self.spin, self.winner = [], None, None
            self._save()
            return
        if key != "F13" or self.spin is not None and self.winner is None:
            return                                              # already turning
        if self.winner is not None and self.opts["remove"]:     # the last pick leaves the wheel now
            self.removed = self._still_out(self.removed + [self.winner])     # names since deleted do not count
            if len(self.removed) >= len(self.everyone()):
                self.removed = []
            self._save()
        self.spin, self.winner = None, None
        names = self.wheel()
        pick = self.rng.randrange(len(names))
        end = landing(self.rot, pick, len(names), 0.15 + 0.7 * self.rng.random())
        self.spin = {"at": now, "from": self.rot, "to": end, "pick": pick, "names": names}

    def _turn(self, now):
        sp = self.spin
        if sp is None:
            return 1.0
        p = min(1.0, int((now - sp["at"]) * 4) / 4.0 / SPIN_S)        # quarter seconds: enough for this screen
        if self.winner is None:
            self.rot = sp["from"] + (sp["to"] - sp["from"]) * (1.0 - (1.0 - p) ** 3)
            if p >= 1.0:
                self.winner, self.rot = sp["names"][sp["pick"]], sp["to"] % 360.0
                if self.opts["beep"]:
                    beep((784, 90), (988, 90), (1319, 200))
        return p

    def snapshot(self):
        now = self.now()
        if self.persist and now - self.read_at >= 2:
            self.read_at, old, self.opts = now, self.opts, load_options(OPTION_DEFAULTS)
            if self.winner is not None and (old["names"], old["remove"]) != (self.opts["names"], self.opts["remove"]):
                self.spin, self.winner = None, None             # the list was edited: show the new one
        self._turn(now)
        names = self.wheel()
        n = len(names)
        state = "idle" if self.spin is None else "won" if self.winner is not None else "spin"
        at = under_pointer(self.rot, n)
        party = state == "won" and now - self.spin["at"] < SPIN_S + PARTY_S
        title = self.opts["title"].strip() if isinstance(self.opts["title"], str) else ""
        return {"state": state, "rot": round(self.rot % 360.0, 1), "count": n, "at": at, "party": party,
                "labels": [self.names.item(x[:2] if x.isdigit() else x[:1], 12, 11, str(i + 1))
                           for i, x in enumerate(names)],
                "name": self.names.item(names[at], 88, 15, "NAME %d" % (at + 1)),
                "title": self.names.item(title, 88, 11, "SPIN THE WHEEL") if title else ("K", "SPIN THE WHEEL"),
                "numbers": not clean_names(self.opts["names"]), "remove": bool(self.opts["remove"]),
                "t": int(now * 2) if state == "spin" or party else int(now)}

# ---------------------------------------------------------------- drawing
_pixels = []

def dome_pixels():
    """(byte offset, x, y, clockwise angle from the top, distance, edge coverage) of every pixel of the ring, worked
    out once: a frame then only picks colours."""
    if not _pixels:
        for y in range(H):
            for x in range(X0, X1 + 1):
                dx, dy = x + 0.5 - WCX, y + 0.5 - WCY
                d = math.hypot(dx, dy)
                cover = min(_cov(R_OUT - d), _cov(d - R_IN))
                if cover > 0:
                    _pixels.append(((y * W + x) * 3, x, y, math.degrees(math.atan2(dx, -dy)) % 360.0, d, cover))
    return _pixels

def draw_wheel(cv, rot, n, at, dim):
    seg = 360.0 / n
    px = cv.px
    cols = []
    for i in range(n):
        c = colour_of(i, n)
        if dim and i != at:
            c = tuple(v * 2 // 5 for v in c)
        cols.append((c[2], c[1], c[0]))
    bg = (NIGHT[2], NIGHT[1], NIGHT[0])
    for off, _, _, a, d, cover in dome_pixels():
        pos = ((a - rot) % 360.0) / seg
        i = int(pos)
        f = pos - i
        b, g, r = cols[i % n]
        edge = min(f, 1.0 - f) * seg * 0.01745 * d            # pixels to the nearest boundary
        if n > 1 and edge < 1.0:
            k = 1.0 - edge
            b, g, r = int(b + (255 - b) * k), int(g + (255 - g) * k), int(r + (255 - r) * k)
        if d > R_OUT - 3.5:                                    # the darker outer rim
            b, g, r = b // 2, g // 2, r // 2
        if cover < 1:
            b, g, r = (int(bg[0] + (b - bg[0]) * cover), int(bg[1] + (g - bg[1]) * cover),
                       int(bg[2] + (r - bg[2]) * cover))
        px[off], px[off + 1], px[off + 2] = b, g, r

def on_wheel(deg, r):
    a = math.radians(deg)
    return WCX + r * math.sin(a), WCY - r * math.cos(a)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, NIGHT)
    n, rot, t, state = s["count"], s["rot"], s["t"], s["state"]
    won = state == "won"
    draw_wheel(cv, rot, n, s["at"], won)
    seg = 360.0 / n
    for i in range(n):
        x, y = on_wheel(rot + (i + 0.5) * seg, R_TEXT)
        item = s["labels"][i]
        size = 10 if n <= 12 else 7 if n > 20 and item[0] == "K" and len(item[1]) > 1 else 8      # "28" beside "29"
        width = item[1] if item[0] == "R" else smooth_width(item[1], size, 0.19)
        if X0 + width / 2.0 + 1 <= x <= X1 - width / 2.0 - 1 and y < 57:
            col = colour_of(i, n)
            ink = (28, 16, 40) if col[0] * 3 + col[1] * 6 + col[2] > 1500 else LABEL
            if won and i != s["at"]:
                ink = GRAY1
            draw_item(cv, item, 0, int(y - size / 2.0), size, ink, 14, int(x + 0.5), 0.19)
    for k in range(24):                                          # the bulbs on the rim
        x, y = on_wheel(rot + k * 15, R_OUT - 1.8)
        if X0 + 2 <= x <= X1 - 2 and y < H - 2:
            lit = (k + t) % 2 == 0
            cv.dot(x, y, 1.5, (255, 246, 196) if lit else (150, 112, 60))
    cv.dot(WCX, WCY, R_IN - 1, (40, 24, 72))                     # the hub
    viz_clip(cv)
    # the pointer
    viz_poly(cv, [(72.5, 11), (87.5, 11), (80, 28)], (20, 8, 32))
    viz_poly(cv, [(74.5, 12), (85.5, 12), (80, 25)], (255, 236, 160) if won else LABEL)
    cv.dot(80, 13, 2.2, SYS_RED)
    # the reading window
    rim = colour_of(s["at"], n) if won else (120, 92, 170)
    cv.rrect(26, 56, 108, 27, 8, rim)
    cv.rrect(28, 58, 104, 23, 6, (255, 250, 235) if won else (20, 10, 36))
    name, ink = s["name"], (30, 14, 46) if won else LABEL
    if state == "idle":                                          # nothing picked yet: say how to, do not show a name
        csmooth(cv, "PRESS INS", 64, 12, LABEL, 0.18)
    elif name[0] == "R":
        draw_item(cv, name, 0, 63, 14, ink, 98, CX)
    else:
        size = fit_size(name[1], 98, (16, 14, 12, 10), 0.18)
        draw_item(cv, name, 0, 70 - size // 2, size, ink, 98, CX, 0.18)
    if won:
        if s["party"]:
            viz_confetti(cv, t * 0.5, 22, 5, (X0, 0, VIZ_W, 52))
        cv.rrect(X0 + 2, 1, 54, 11, 5, (20, 8, 32), 0.8)
        draw_smooth(cv, "PICKED!", L + 3, 3, 7, SYS_YELLOW, 0.19)
    elif state == "spin":
        draw_smooth(cv, "SPINNING", L, 3, 7, SYS_YELLOW if t % 2 else (255, 236, 160), 0.19)
    else:
        draw_item(cv, s["title"], L, 2, 8, (255, 214, 120), 114, None, 0.17)
    if state != "idle":                                          # at rest the title has the whole line
        label = "%d LEFT" % (n - won) if s["remove"] else "%d NAMES" % n      # the pick itself is no longer left
        width = smooth_width(label, 7, 0.16)
        cv.rrect(X1 - width - 6, 1, width + 6, 11, 5, (20, 8, 32), 0.8)
        rsmooth(cv, label, X1 - 3, 3, 7, LABEL2, 0.16)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
SAMPLE = ["Alex", "Bo", "Casey", "Dana", "Eli", "Fran", "Gale"]

class Fixed:
    """A stand-in random source for the pictures: always the same picks."""
    def __init__(self, picks):
        self.picks, self.i = picks, 0
    def randrange(self, n):
        self.i += 1
        return self.picks[(self.i - 1) % len(self.picks)] % n
    def random(self):
        return 0.5

def sample_app(picks=(2, 5), **options):
    clock = [100.0]
    a = App(now=lambda: clock[0], rng=Fixed(picks), options=dict({"names": SAMPLE, "beep": False}, **options),
            persist=False)
    return a, clock

def previews():
    a, clock = sample_app()
    idle = a.snapshot()
    a.on_key("F13")
    clock[0] += 1.25
    spinning = a.snapshot()
    clock[0] += 5
    won = a.snapshot()
    return [("1_ready.png", idle), ("2_spin.png", spinning), ("3_picked.png", won)]

def demo():
    a, clock = sample_app((2, 5), title="Who goes first?")
    frames = []
    for i in range(28):
        clock[0] = 100.0 + i * 0.5
        if i in (2, 17):
            a.on_key("F13")
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("spinwheel sim FAIL %s: got %r want %r" % (name, got, want))
    for n in (2, 3, 7, 8, 9, 30):
        for w in range(n):
            for within in (0.15, 0.5, 0.85):
                end = landing(33.3, w, n, within)
                check("lands on winner %d/%d" % (w, n), (under_pointer(end, n), end - 33.3 >= 360 * TURNS), (w, True))
        check("neighbours differ %d" % n, all(colour_of(i, n) != colour_of((i + 1) % n, n) for i in range(n)), True)
    check("names cleaned", clean_names([" a  b ", "", 3, "x\ny"]), ["a b", "x y"])
    check("name cap", len(clean_names(["n"] * 99)), MAX_NAMES)
    bare, _ = sample_app(names=[])
    check("numbers without names", (bare.everyone()[0], len(bare.everyone()), bare.snapshot()["numbers"]), ("1", 8, True))

    a, clock = sample_app((2, 5))
    check("idle", a.snapshot()["state"], "idle")
    a.on_key("F13")
    check("spinning", a.snapshot()["state"], "spin")
    a.on_key("F13")
    check("a second press is ignored", a.spin["pick"], 2)
    clock[0] += SPIN_S + 0.1
    s = a.snapshot()
    check("stops on the pick", (s["state"], s["at"], s["name"], s["party"]), ("won", 2, ("K", "CASEY"), True))
    clock[0] += PARTY_S + 1
    check("party ends", a.snapshot()["party"], False)
    a.on_key("F14")
    check("reset", a.snapshot()["state"], "idle")

    r, clock = sample_app((0,), remove=True, names=["A", "B", "C"])
    seen = []
    for i in range(3):
        r.on_key("F13")
        clock[0] += SPIN_S + 0.1
        r.snapshot()
        seen.append(r.winner)
    check("everyone once", sorted(seen), ["A", "B", "C"])
    check("two were taken off", len(r.removed), 2)
    r.on_key("F13")
    check("then all come back", len(r.wheel()), 3)
    stale, clock = sample_app((0,), remove=True, names=["A", "B", "C"])
    stale.removed = ["gone", "also gone"]
    for i in range(2):
        stale.on_key("F13")
        clock[0] += SPIN_S + 0.1
        stale.snapshot()
    check("deleted names do not end the round early", (stale.removed, stale.winner), (["A"], "B"))
    one, clock = sample_app((0,), names=["Solo"])
    one.on_key("F13")
    clock[0] += 9
    check("one name", one.snapshot()["name"], ("K", "SOLO"))
    fair = App(rng=random.Random(5), options={"names": ["a", "b", "c", "d"], "beep": False}, persist=False,
               now=lambda: 0.0)
    counts = [0] * 4
    for _ in range(2000):
        fair.spin, fair.winner = None, None
        fair.on_key("F13")
        counts[fair.spin["pick"]] += 1
    check("even chances", all(420 < c < 580 for c in counts), True)
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    many, _ = sample_app(names=["%02d name" % i for i in range(30)])
    zh, _ = sample_app(names=["王小明", "陳小華"])
    check("latin fallback", zh.snapshot()["name"][1].startswith("NAME "), True)
    snaps = [bare.snapshot(), many.snapshot(), zh.snapshot(), one.snapshot()] + [p[1] for p in previews()] + demo()
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    t0 = time.perf_counter()
    for i in range(5):
        render(snaps[-1])
    check("fast enough", (time.perf_counter() - t0) / 5 < 0.1, True)
    print("spinwheel sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
