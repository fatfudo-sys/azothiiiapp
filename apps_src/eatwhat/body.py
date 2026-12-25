"""ROG AZOTH II What to Eat.

For the daily "what shall we eat?": a conveyor-belt counter carrying your own list of dishes. INS sets the belt running
and the plate that stops under the frame is the answer; if it will not do, take it off for today and run it again.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS spin    INS+> not this one (leave it out for today and spin again)    INS+Esc quit
Data: none. The list of dishes is set on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, random
QUIT_KEY = False
KEYS = {0x7C: "F13", 0x7D: "F14"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULT_DISHES = ["滷肉飯", "牛肉麵", "便當", "火鍋", "義大利麵", "咖哩飯", "壽司", "水餃", "沙拉", "漢堡"]
DEFAULTS = {"dishes": DEFAULT_DISHES}
MAX_DISHES, MAX_LEN = 24, 8
SPIN_S, TRAVEL = 4.5, 18                                       # length of a run and the fewest plates that go past
PARTY_S = 6.0                                                  # how long a result flashes

def dishes_from(lines):
    out = []
    for x in lines if isinstance(lines, list) else []:
        x = " ".join(x.split())[:MAX_LEN] if isinstance(x, str) else ""
        if x and x not in out:
            out.append(x)
    return out[:MAX_DISHES] or list(DEFAULT_DISHES)

class App:
    def __init__(self, clock=time.monotonic, today=datetime.date.today, rng=None, persist=True):
        self.clock, self.today, self.persist = clock, today, persist
        self.rng = rng or random.Random()
        saved = load_settings({"last": "", "day": "", "off": []}) if persist else {"last": "", "day": "", "off": []}
        self.last, self.day = saved["last"][:MAX_LEN], saved["day"]
        self.off = [x for x in saved["off"] if isinstance(x, str)]
        self.opt_at, self.dishes = None, list(DEFAULT_DISHES)
        self.pos, self.spin, self.done_at = 0.0, None, None     # spin = (start time, from, to)
        self._options()
        if self.last in self.dishes:
            self.pos = float(self.dishes.index(self.last))
        else:
            self.last = ""
    def start(self):
        pass
    def stop(self):
        pass
    def _options(self):
        if self.persist and (self.opt_at is None or self.clock() - self.opt_at >= 3.0):
            self.opt_at = self.clock()
            dishes = dishes_from(load_options(DEFAULTS)["dishes"])
            if dishes != self.dishes and self.spin is None:
                self._use_list(dishes)
    def _use_list(self, dishes):
        self.dishes, self.done_at = dishes, None
        if self.last not in dishes:                            # a removed dish is no longer the answer on the board
            self.last = ""
        self.pos = float(dishes.index(self.last)) if self.last else 0.0
    def _new_day(self):
        day = self.today().isoformat()
        if day != self.day:
            self.day, self.off = day, []
    def _save(self):
        if self.persist:
            save_settings({"last": self.last, "day": self.day, "off": self.off})
    def current(self):
        return self.dishes[int(math.floor(self.pos + 0.5)) % len(self.dishes)]
    def roll(self):
        self._new_day()
        choices = [d for d in self.dishes if d not in self.off]
        if not choices:                                        # everything was turned down: start over
            self.off, choices = [], list(self.dishes)
        if len(choices) > 1 and self.last in choices:
            choices.remove(self.last)                          # never the same twice running
        pick = self.rng.choice(choices)
        start = float(int(math.floor(self.pos + 0.5)))
        goal = start + TRAVEL + (self.dishes.index(pick) - start - TRAVEL) % len(self.dishes)
        self.spin, self.done_at, self.last = (self.clock(), start, goal), None, pick
        self._save()
    def on_key(self, key):
        self._options()
        if self.spin is not None:
            return
        if key == "F13":
            self.roll()
        elif key == "F14" and self.done_at is not None and len(self.dishes) > 1:
            self._new_day()
            if self.last not in self.off:
                self.off.append(self.last)
            self.roll()
    def snapshot(self):
        self._options()
        self._new_day()                                        # yesterday's crossed-out plates come back by themselves
        t = self.clock()
        if self.spin is not None:
            began, a, b = self.spin
            u = (t - began) / SPIN_S
            if u >= 1:
                self.pos, self.spin, self.done_at = float(b % len(self.dishes)), None, t
            else:
                self.pos = a + (b - a) * (1 - (1 - max(0.0, u)) ** 3)
        state = "spin" if self.spin is not None else "done" if self.done_at is not None else "idle"
        party = state == "done" and t - self.done_at < PARTY_S
        off = [i for i, d in enumerate(self.dishes) if d in self.off]
        return {"state": state, "name": self.current() if state == "spin" or self.last else "",
                "number": int(math.floor(self.pos + 0.5)) % len(self.dishes), "dishes": list(self.dishes), "off": off,
                "pos": round(self.pos, 2), "blink": int(t - self.done_at) % 2 if party else 0, "party": party,
                "turn": int((t - self.done_at) // 3) % 2 if state == "done" else 0}

CJK_GLYPHS = (
    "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"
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
CURTAIN, CURTAIN_LO, WOODEN, GRAIN, PLAQUE = (30, 56, 118), (18, 36, 82), (130, 82, 42), (104, 62, 30), (246, 224, 176)
CREAM, INKY, TOMATO, BELT, SLAT = (252, 244, 224), (52, 26, 20), (200, 46, 36), (58, 60, 68), (92, 96, 106)
RIMS = ((224, 62, 48), (244, 180, 36), (40, 158, 96), (44, 118, 214), (170, 84, 176))
GAP = 41                                                       # pixels from one plate to the next

def latin(name, number):
    """What the kit typeface can show of a dish name, else its number in the list."""
    plain = "".join(c for c in name.upper() if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 &'-").strip()
    return plain or "DISH %d" % (number + 1)

def draw_plate(cv, x, name, number, off, chosen):
    rim = (96, 90, 90) if off else RIMS[number % len(RIMS)]
    cv.dot(x + 1.5, 39.5, 18.0, (0, 0, 0), 0.4)
    cv.dot(x, 38, 18.0, rim)
    cv.dot(x, 38, 14.0, (150, 144, 140) if off else CREAM)
    for i in range(8):                                         # little marks round the rim
        a = math.radians(i * 45 + 22)
        cv.dot(x + 16.0 * math.cos(a), 38 + 16.0 * math.sin(a), 1.1, CREAM, 0.8)
    if off:
        cv.polyline([(x - 7, 31), (x + 7, 45)], 3.0, (90, 84, 84))
        cv.polyline([(x + 7, 31), (x - 7, 45)], 3.0, (90, 84, 84))
    elif zh(cv, name[:1], int(math.floor(x + 0.5)), 38, (20,), TOMATO if chosen else INKY) is None:
        csmooth(cv, latin(name, number)[:1], 31, 15, TOMATO if chosen else INKY, 0.19, x)

def render(s):
    cv = Canvas()
    n, done, spin = len(s["dishes"]), s["state"] == "done", s["state"] == "spin"
    cv.rect(X0, 0, X1 - X0 + 1, H, WOODEN)
    for y in (64, 73, 82):
        cv.rect(X0, y, X1 - X0 + 1, 1, GRAIN)
    cv.rect(X0, 17, X1 - X0 + 1, 43, BELT)                     # the belt, its slats running with the plates
    for k in range(-1, 9):
        x = int(math.floor((k - s["pos"] * GAP / 16.0 % 1.0) * 16)) + X0
        if X0 <= x <= X1 - 1:
            cv.rect(x, 17, 2, 43, SLAT)
    first = int(math.floor(s["pos"])) - 2
    for k in range(first, first + 6):
        x = 80 + (k - s["pos"]) * GAP
        if -5 < x < 165:
            i = k % n
            draw_plate(cv, x, s["dishes"][i], i, i in s["off"], done and abs(k - s["pos"]) < 0.5)
    cv.rect(0, 17, X0, 43, BLACK)                              # plates slide out of sight at both ends
    cv.rect(X1 + 1, 17, W - X1 - 1, 43, BLACK)
    frame = (255, 214, 40) if done and s["blink"] == 0 else CREAM if not done else TOMATO
    cv.rframe(59, 17, 42, 43, 7, frame, 2.5)                   # the plate in the frame is the one
    cv.rect(X0, 0, X1 - X0 + 1, 17, CURTAIN)                   # a shop curtain with the words
    for x in (X0 + 9, X1 - 9):                                 # slits in the curtain, clear of the words
        cv.rect(x, 9, 1, 8, CURTAIN_LO)
    cv.rect(X0, 0, X1 - X0 + 1, 2, CURTAIN_LO)
    if done and s["turn"] and n > 1:
        word, plain, col = "INS＋→ 不要這個", "INS+> NOT THIS", CREAM
    elif done:
        word, plain, col = "就吃這個！", "LET'S EAT", (255, 220, 70)
    elif spin:
        word, plain, col = "轉轉轉…", "SPINNING", CREAM
    else:
        word, plain, col = "按 INS 開轉", "PRESS INS", CREAM
    if zh(cv, word, CX, 9, (12,), col) is None:
        csmooth(cv, plain, 5, 8, col, 0.18)
    cv.rrect(23, 61, 115, 24, 5, PLAQUE)                       # the wooden order board
    cv.dot(29, 73, 1.8, GRAIN)
    cv.dot(131, 73, 1.8, GRAIN)
    name = s["name"] or "今天吃什麼？"
    if zh(cv, name, CX, 73, (18, 15, 12), INKY, max_w=96) is None:
        plain = latin(s["name"], s["number"]) if s["name"] else "WHAT TO EAT?"
        size = fit_size(plain, 96, (13, 11, 9, 7), 0.18)
        csmooth(cv, plain, 73 - size // 2, size, INKY, 0.18)
    return cv

# ---------------------------------------------------------------- samples
def story(seed=3):
    """One lunch decision, half a second a frame: waiting, a spin, a result, "not this one", another result."""
    now = [0.0]
    app = App(clock=lambda: now[0], today=lambda: datetime.date(2026, 3, 14), rng=random.Random(seed), persist=False)
    frames = []
    def shoot(count):
        for _ in range(count):
            frames.append(app.snapshot())
            now[0] += 0.5
    shoot(2)
    app.on_key("F13")
    shoot(10)
    shoot(8)                                                   # long enough for the "not this one" hint
    app.on_key("F14")
    shoot(10)
    shoot(2)
    return frames

def previews():
    f = story()
    result = next(x for x in reversed(f) if x["state"] == "done" and x["blink"] == 0)
    return [("1_counter.png", f[0]), ("2_spin.png", f[5]), ("3_result.png", result)]

def demo():
    return story()

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("list cleaned", dishes_from([" a ", "a", "", 5, "b" * 20]), ["a", "b" * MAX_LEN])
    check("empty list", dishes_from([]), DEFAULT_DISHES)
    check("not a list", dishes_from("abc"), DEFAULT_DISHES)
    check("capped", len(dishes_from([str(i) for i in range(40)])), MAX_DISHES)
    now, day = [0.0], [datetime.date(2026, 3, 14)]
    def make(dishes, seed=1):
        a = App(clock=lambda: now[0], today=lambda: day[0], rng=random.Random(seed), persist=False)
        a.dishes = dishes
        return a
    for n in (1, 2, 3, 5, 10, 24):
        a = make(["d%d" % i for i in range(n)], n)
        seen, before = set(), ""
        for _ in range(12 * n + 20):
            a.on_key("F13")
            now[0] += 1.0
            check("spinning", a.snapshot()["state"], "spin")
            a.on_key("F13")                                    # ignored while it turns
            now[0] += SPIN_S
            s = a.snapshot()
            check("stops on the pick (%d)" % n, (s["state"], s["name"]), ("done", a.last))
            if n > 1:
                check("not twice running", a.last != before, True)
            before = a.last
            seen.add(a.last)
        check("all dishes come up", len(seen), n)
    a = make(["x", "y", "z"])
    a.last = "gone"
    a._use_list(["x", "y"])
    check("removed dish leaves the board", (a.last, a.snapshot()["name"]), ("", ""))
    a = make(["x", "y", "z"])
    a.on_key("F14")
    check("nothing to turn down yet", a.spin, None)
    a.on_key("F13")
    now[0] += SPIN_S
    a.snapshot()
    turned = []
    for _ in range(2):
        turned.append(a.last)
        a.on_key("F14")
        now[0] += SPIN_S
        s = a.snapshot()
        check("left out for today", a.last not in turned, True)
    check("plates crossed out", len(s["off"]), 2)
    a.on_key("F14")                                            # the last one too: the list starts over
    now[0] += SPIN_S
    check("starts over", (a.snapshot()["off"], a.last in ("x", "y", "z")), ([], True))
    a.on_key("F14")
    now[0] += SPIN_S
    a.snapshot()
    day[0] += datetime.timedelta(days=1)
    a.off = ["x"]
    check("new day, plates back without a key", a.snapshot()["off"], [])
    a.on_key("F13")
    check("new day, full list", a.off, [])
    now[0] += SPIN_S
    check("party", a.snapshot()["party"], True)
    now[0] += PARTY_S
    check("party over", (a.snapshot()["party"], a.snapshot()["blink"]), (False, 0))
    saved, ZH.text = ZH.text, GlyphText({})                    # no Chinese font: Latin fallbacks
    ZH.cache.clear()
    for s in [p[1] for p in previews()] + [a.snapshot()]:
        px = render(s).px
        check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                          for k in range(3)), False)
    ZH.text = saved
    ZH.cache.clear()
    t0 = time.perf_counter()
    for i in range(10):
        render(dict(previews()[0][1], pos=i * 0.3))
    check("frame under 100 ms", (time.perf_counter() - t0) / 10 < 0.1, True)
    check("demo repeats", story(), story())
    check("previews show three states", [p[1]["state"] for p in previews()], ["idle", "spin", "done"])
    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    print("eatwhat sim:", "ok" if ok else "FAILED")
    return ok
