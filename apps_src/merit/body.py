"""ROG AZOTH II Merit Fish.

The pop-culture "electronic wooden fish": every key typed adds 1 merit, the little fish bounces under its mallet and a
"+1" floats up. Today's and the all-time merit are kept, and a short message appears at round numbers of the day. It
is a toy counter for fun, with no religious meaning.
Keys: typing is not swallowed, the app only counts that a key went down (never which one). The exception is INS, which
the app takes: the Insert key itself (so it no longer toggles overwrite mode), and letters, digits, arrows, ENTER, ESC,
SPACE, BACKSPACE, DEL and TAB pressed while it is held. Shift+Insert and Ctrl+Insert still reach other programs.
  INS tap the fish once by hand   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: the date and two numbers (and a backup copy of them). No network. The soft woodblock sound is an
option, off by default; it is synthesized here and played with winsound from memory on its own thread. Chinese text is
drawn with a Windows font (GDI); where that is not possible the screen is labelled in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, io, wave
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it
TAPPED = threading.Event()       # set on every press or tap, for the sound thread

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS tap, which on_key counts itself."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1
        TAPPED.set()

BEAT = 0.55                      # about one frame: how long each step of the animation lasts
BANNER_S = 6.0
HINT_S = 6.0
SAVE_EVERY = 5.0                 # the counts are written at most this often (and on exit)
OPT_EVERY = 3.0
DIM_AFTER = 180.0                # nothing typed this long: the picture is dimmed (kind to an OLED panel)
RATE = 22050
DEFAULTS = {"sound": False}
MILESTONES = ((100, "手指熱身完成", "WARMED UP"), (500, "今天很勤快", "BUSY DAY"), (1000, "功德破千", "1000 TODAY"),
              (3000, "打字小高手", "KEY MASTER"), (5000, "鍵盤敲得響", "ON A ROLL"), (10000, "今日破萬", "10000 TODAY"),
              (20000, "讓手休息一下", "REST YOUR HANDS"), (50000, "起來走一走", "TAKE A WALK"))

# ---------------------------------------------------------------- the sound
def knock_wav(level=0.35):
    """A soft hollow "tok" as a 16-bit mono WAV: a tone with two inharmonic partials that die away fast."""
    partials = ((520.0, 1.0, 30.0), (1435.0, 0.30, 55.0), (2810.0, 0.08, 90.0))
    n = int(0.14 * RATE)
    gain = 32767.0 * level / sum(a for _, a, _ in partials)
    frames = bytearray()
    for i in range(n):
        t = i / RATE
        v = sum(a * math.exp(-d * t) * math.sin(2 * math.pi * f * t) for f, a, d in partials)
        v *= min(1.0, t / 0.002) * min(1.0, (n - 1 - i) / (0.006 * RATE))
        frames += struct.pack("<h", int(round(v * gain)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return buf.getvalue()

class Knocker:
    """Plays the tok and returns when it is over (winsound cannot play from memory in the background, so this runs
    on the app's sound thread). Silent, and harmless, where winsound is missing; a knock that fails is just skipped."""
    def __init__(self):
        self.data, self.snd = None, None
    def knock(self):
        if self.snd is False:
            return
        try:
            if self.snd is None:
                import winsound
                self.snd, self.data = winsound, knock_wav()
            self.snd.PlaySound(self.data, self.snd.SND_MEMORY | self.snd.SND_NODEFAULT)
        except ImportError:
            self.snd = False
        except Exception:
            pass                                             # e.g. no audio device just now: the next knock tries again

# ---------------------------------------------------------------- the saved counts
def read_counts(path):
    """What `path` holds, or None when it is missing, cannot be read or is damaged."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and type(d.get("total")) is int else None

def load_counts(defaults, path=None):
    """Like load_settings, but falls back to the backup copy, so that a power cut does not reset the all-time total."""
    path = path or SAVE
    d = read_counts(path) or read_counts(path + ".bak") or {}
    return {k: d[k] if type(d.get(k)) is type(v) else v for k, v in defaults.items()}

def save_counts(d, path=None):
    """Write the counts and then the backup copy, each flushed to disk before it replaces the old one. True when the main
    file was written."""
    path = path or SAVE
    for p in (path, path + ".bak"):
        try:
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(p + ".tmp", p)
        except OSError:                                      # e.g. a virus scanner holds the file
            if p == path:
                return False
    return True

# ---------------------------------------------------------------- Chinese text (GDI)
def units(s):
    """The length GDI wants: UTF-16 units, so an emoji counts as two."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English labels."""
    WB, HB = 192, 32
    def __init__(self):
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
        """(width, rows) of the text, `px` pixels to the em."""
        if px not in self.fonts:                       # weight 400, DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                              # required before reading a DIB section's bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows, width = [""] * h, 0
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            width += adv
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return width, tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                  # not Windows, or GDI refused: English labels
        return None

class Words:
    """Turns a (Chinese, English) pair into something render() can draw: ("R", width, rows, px) from the Windows
    font, cut to the height of a Chinese character, or ("S", english, px) for the kit typeface."""
    def __init__(self, text=None):
        self.text, self.ready = text, text is not None
        self.cache, self.boxes = {}, {}
    def _box(self, px):
        if px not in self.boxes:
            rows = self.text.raster("功", px)[1]
            ink = [i for i, r in enumerate(rows) if r.strip("0")]
            self.boxes[px] = (ink[0], ink[-1] + 2) if ink else (0, px + 2)
        return self.boxes[px]
    def __call__(self, zh, en, px):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        if self.text is not None:
            try:
                if (zh, px) not in self.cache:
                    if len(self.cache) > 200:                # the numbers change all the time
                        self.cache.clear()
                    top, bottom = self._box(px)
                    w, rows = self.text.raster(zh, px)
                    self.cache[(zh, px)] = ("R", w, rows[top:bottom], px)
                return self.cache[(zh, px)]
            except Exception:
                self.text = None                             # GDI failed: English from now on
        return ("S", en, px)

# ---------------------------------------------------------------- the app
def grouped(n):
    """12,345 -- and from ten million on in units of 萬, so that the line stays short."""
    return "{:,}".format(n) if n < 10 ** 7 else "%d萬" % (n // 10000)

def milestone(before, after):
    """The highest milestone passed when today's count went from before to after, or None."""
    passed = [m for m in MILESTONES if before < m[0] <= after]
    return passed[-1] if passed else None

class App:
    def __init__(self, persist=True, count=lambda: COUNT[0], mono=time.monotonic, today=datetime.date.today,
                 options=None, load=None, save=None, text=None, knocker=None):
        """count() -> presses since the start; load/save: the counts file (save returns False when it could not write);
        options(defaults) -> the store page's settings; text: a GdiText-like object (None: made on Windows when needed)."""
        self.count, self.mono, self.today_date = count, mono, today
        self.load = load or (load_counts if persist else dict)
        self.save = save or (save_counts if persist else lambda d: None)
        self.get_options = options or (load_options if persist else dict)
        self.words = Words(text)
        self.knocker = knocker or Knocker()
        self.halt, self.thread = threading.Event(), None
        d = self.load({"day": "", "today": 0, "total": 0})
        self.day = d.get("day", "")
        self.total = max(0, d.get("total", 0))
        self.done = max(0, d.get("today", 0))
        self.seen = count()
        t = mono()
        self.floats, self.serial, self.banner, self.banner_until = [], 0, None, 0.0
        self.last_hit, self.hint_until, self.dirty, self.saved_at = t, t + HINT_S, False, t
        self.sound, self.next_opt = self.get_options(DEFAULTS).get("sound") is True, t + OPT_EVERY
        self.roll()
    def start(self):
        TAPPED.clear()
        self.halt.clear()
        self.thread = threading.Thread(target=self._sound_loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set(); TAPPED.set()
        if self.thread:
            self.thread.join(1.0)
        self.tick()                                          # whatever was typed since the last frame
        for _ in range(3):                                   # there is no later chance: retry a failed write
            self.write()
            if not self.dirty:
                break
            time.sleep(0.2)
    def _sound_loop(self):
        while not self.halt.is_set():
            if TAPPED.wait(0.5):
                TAPPED.clear()
                if self.sound and not self.halt.is_set():
                    self.knocker.knock()                     # presses during a tok make one more tok, not a queue
    def roll(self):
        day = self.today_date().isoformat()
        if day != self.day:
            # with nothing loaded and nothing typed there is nothing to save: a file that could not be read stays as it is
            self.dirty = self.dirty or self.total > 0
            self.day, self.done = day, 0
    def add(self, n):
        if n <= 0:
            return
        t = self.mono()
        passed = milestone(self.done, self.done + n)
        self.done, self.total, self.dirty, self.last_hit = self.done + n, self.total + n, True, t
        if passed:
            self.banner, self.banner_until = passed, t + BANNER_S
        if self.floats and t - self.floats[-1][0] < BEAT:
            self.floats[-1][1] += n
        else:
            self.serial += 1
            self.floats = self.floats[-1:] + [[t, n]]
    def tick(self):
        self.roll()
        now = self.count()
        n, self.seen = now - self.seen, now
        self.add(n)
    def write(self):
        if self.dirty:
            self.saved_at = self.mono()
            if self.save({"day": self.day, "today": self.done, "total": self.total}) is not False:
                self.dirty = False                           # else it is tried again after SAVE_EVERY
    def on_key(self, key):
        if key == "F13":
            self.tick()
            self.add(1)
            self.hint_until = self.mono() + HINT_S
            TAPPED.set()
    def snapshot(self):
        self.tick()
        t = self.mono()
        if t >= self.next_opt:
            self.next_opt = t + OPT_EVERY
            self.sound = self.get_options(DEFAULTS).get("sound") is True
        if self.dirty and t - self.saved_at >= SAVE_EVERY:
            self.write()
        w = self.words
        floats = []
        for at, n in self.floats:
            stage = int((t - at) / BEAT)
            if stage < 3:
                floats.append((stage, w("功德+%d" % n, "+%d" % n, 11)))
        hit = bool(floats) and floats[-1][0] == 0
        if t < self.banner_until:
            foot = ("banner", w(self.banner[1], self.banner[2], 11))
        elif t < self.hint_until:
            foot = ("hint", w("INS 手動敲一下", "INS  TAP THE FISH", 11))
        else:
            foot = ("total", w("累積 " + grouped(self.total), "TOTAL " + grouped(self.total).replace("萬", "0K"), 11))
        return dict(today=str(self.done), title=w("打字積功德", "MERIT FISH", 12), sub=w("今日", "TODAY", 11),
                    floats=floats, hit=self.serial % 2 + 1 if hit else 0, foot=foot,
                    dim=t - self.last_hit >= DIM_AFTER and t >= self.hint_until)

# ---------------------------------------------------------------- drawing
GOLD = (255, 204, 92)
WOOD, WOOD_HI, WOOD_LO, WOOD_DARK = (170, 96, 42), (214, 140, 72), (122, 64, 26), (48, 22, 8)
CUSHION, CUSHION_LO = (176, 40, 48), (112, 22, 32)

def ellipse(cv, cx, cy, rx, ry, c, a=1.0):
    """Smooth filled ellipse."""
    k = min(rx, ry)
    for yy in range(int(cy - ry - 1), int(cy + ry + 2)):
        for xx in range(int(cx - rx - 1), int(cx + rx + 2)):
            d = math.hypot((xx + 0.5 - cx) / rx, (yy + 0.5 - cy) / ry)
            cv.blend(xx, yy, c, a * _cov((1.0 - d) * k))

def draw_fish(cv, hit):
    """Our own wooden fish: a round hollow block with a loop handle of two curled tails, a long slit mouth ending in
    a round hole, an eye and a few scales, on a red cushion. hit 1 / 2: squashed by the mallet, a lot / a little."""
    squash = {0: 0, 1: 3, 2: 2}[hit]
    cx, rx, ry = 57, 29 + squash, 19 - squash
    base = 67                                                  # the bottom stays on the cushion
    cy = base - ry
    ellipse(cv, cx, 69.5, 35, 4.5, CUSHION_LO)
    ellipse(cv, cx, 67.5, 33, 3.5, CUSHION)
    top = cy - ry
    cv.ring(cx + 1, top + 1, 8, 4.5, WOOD_LO, 0.5, 180)        # the handle
    cv.dot(cx - 7, top + 1.5, 3.2, WOOD_LO)
    cv.dot(cx + 9, top + 1.5, 3.2, WOOD_LO)
    ellipse(cv, cx, cy, rx, ry, WOOD_LO)
    ellipse(cv, cx - 1, cy - 1.5, rx - 2, ry - 2.5, WOOD)
    ellipse(cv, cx - 10, cy - ry * 0.48, rx * 0.36, ry * 0.2, WOOD_HI, 0.85)
    mouth = cy + ry * 0.34
    cv.polyline([(cx - rx + 2, mouth - 2), (cx - rx * 0.45, mouth + 1), (cx + 7, mouth + 1.5)], 3.0, WOOD_DARK)
    cv.dot(cx + 10, mouth + 1.5, 3.8, WOOD_DARK)
    ex, ey = cx - rx * 0.52, cy - ry * 0.16
    cv.dot(ex, ey, 4.2, WOOD_HI)
    cv.dot(ex, ey, 2.3, WOOD_DARK)
    for sx, sy in ((cx + 5, cy - ry * 0.34), (cx + 15, cy - ry * 0.28), (cx + 11, cy + 0.02 * ry)):
        cv.polyline(_arc(sx, sy, 4.5, 3.5, 20, 160, 6), 1.3, WOOD_LO)

def draw_mallet(cv, hit):
    """It swings from a hand just right of the fish: lifted when quiet, down on the block on a hit."""
    hx, hy = {0: (85, 29), 1: (72, 34), 2: (73, 33)}[hit]
    cv.polyline([(hx, hy), (96, 46 if hit == 0 else 41)], 3.0, (196, 150, 96))
    cv.dot(hx, hy, 5.5, (150, 34, 40))
    cv.dot(hx - 1.5, hy - 1.5, 2.0, (214, 82, 82))
    if hit:                                                    # the knock
        for x0, y0, x1, y1 in ((72, 25, 72, 20), (65, 27, 61, 23), (79, 26, 83, 22)):
            cv.polyline([(x0, y0), (x1, y1)], 1.4, GOLD)

def blit(cv, rows, x, y, color, a=1.0):
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, a * int(ch, 16) / 15.0)

def put(cv, item, x, y, color, align="c", a=1.0):
    """A text item whose line starts at y; x is its left edge, centre or right edge (align l, c, r). Kept inside the
    safe area."""
    if item[0] == "R":
        width = item[1]
    else:
        size = fit_size(item[1], R - L + 1, (8, 7), 0.16)
        width = smooth_width(item[1], size, 0.16)
    x0 = int(x if align == "l" else x - width / 2.0 if align == "c" else x - width + 1)
    x0 = max(X0, min(x0, X1 + 1 - width))
    if item[0] == "R":
        blit(cv, item[2], x0, y, color, a)
    else:
        if a < 1:
            color = tuple(int(v * a) for v in color)
        draw_smooth(cv, item[1], x0, y + max(0, (item[2] - size) // 2), size, color, 0.16)

def render(s):
    cv = Canvas()
    put(cv, s["title"], L, 2, GOLD, "l")
    put(cv, s["sub"], R, 2, LABEL2, "r")
    draw_fish(cv, s["hit"])
    draw_mallet(cv, s["hit"])
    size = fit_size(s["today"], 46, (18, 16, 14, 12, 11, 9), 0.17)
    rsmooth(cv, s["today"], R, 17, size, LABEL, 0.17)
    for stage, item in s["floats"]:                            # rising and fading
        put(cv, item, 118, (58, 46, 35)[stage], GOLD, "c", (1.0, 0.75, 0.4)[stage])
    kind, item = s["foot"]
    if kind == "banner":
        cv.rrect(X0 + 2, 72, X1 - X0 - 3, 14, 7, GOLD)
        put(cv, item, CX, 73, BLACK)
    else:
        put(cv, item, CX, 74, GRAY1)
    if s["dim"]:
        cv.px = bytearray(v * 2 // 5 for v in cv.px)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample screens' Chinese (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese
# without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNq1WDuOHDcQvYoxqTeo4p+6iqCALLIvIShyZAGKHCi0EwcODCcCHBjwaWz5Gq7ip6d7rZnlGPYsdlBvm92sH9+r3rcXxMur"
    "t5evLq9e66fXFwC4PP0P32/ePF2+5j183wP2K6vWdtuyRBuRvb1uYQ/x7+m/yEFu375963/mANZyEIh8jy0CJCsWKQDVnl5l"
    "VT1beb9qE0C03Yv5lPUc4GKN9MyuT9MK92r0JUu1uuFD/qk1/7glOCOyR0Ew1CwzcyWLbB6WLqpbVhLc4kjjKY69I3osf3rN"
    "P5MzmWYlBLV7pcduvlQ1/+a6pzi95zUjInAcJT7mn1k9g2EbltqtjMNyDrqFGYbFrnAx1XjKtj9ve7D/7Jp/Upne49v1bz7H"
    "blULPu531Jk/7PmrCC6OLpl3LPvn1vxTmRu7WdxVfCJl3zSvOh9ywp41Nepr4u4p3zi6Uz9e37DkH7uX+/kowhulWWb2lS5z"
    "X1ucr64xDeev9ylpOTTtKWmesnX//vjtPXuIeHXxvOiI0hGFqq9IERJOpMjx7zi8rqgYGAahlcBRyAED1xuT2scc9lN03D3r"
    "AxLmvSKDt/08hPfn++/vhadPqAwUYmTCngixYMpbzoOhSl9ZvowU0ES6Bi1t1FAM7LCIQtkT6GFHmAMHWMNM590yHMP78M39"
    "6uGgX+djypQG2VmN5bTyBkrUWIQ//oWVDyKzGN7vv641p7XSLRMVpEyVGV1QlEvR9GsmqBA5oo1ib0AVkeS7MT+Bto5/tDCB"
    "IcUlp/EUrir3X1a6J4KcI0D0uSMr8wGNWhpYrd7njz+uhcex8GdSN82Evoj+7X3b6b5yugbL4f31w6e74dmOtDFymMfB1yFo"
    "uM4hQhaFr9GY5TpqHGe2SCClbLqdq6yKENo1kqKmwANYZ3AukUdWoY6EJUMdh8FDKhSYp8z0DBfD++nDInPKcR7h2VKLz8Im"
    "vZEyoLXFWgk2la2kFnpqp5RHjmCt7aNrLAn28Ud7JtKidR9Pkqj+jlCyVCrVNCurRcDGKMBC3GhWvRzep1+WwsPaXC6uo6Q1"
    "u+InMqYYM9FpJaBPVoUhE3JiS9CDrsAkwVuf140PNjllOzvq7CAYVmlsyo0QRWq0e6g533GelLxmDX1Q5yif3XCA6QynRlAu"
    "ma5QrP4SdFCJZ6Jx1QlZjDKNdBG3ldlKWKvBxBHKGHoQDi0B78qRBIXq5/j8YggHev35473g8QxZ1ScsND7diQJ7OprkGxL6"
    "IHSHXWM8OhHOeazzybrd2egnnGUZlqCrbjn4ri0rldeS1LDPN6S99xv/Nsbg6WZoeRsgE3rPhS+z8tkGFMrqw4MtENjH4mi8"
    "b7GItI9Ar6fkZDeOrkvyspnwKjrsTEq9a0R1ci5mSCA8UPnP3353M3h8pj1nWOQFKLOw2Eaz3OKjfgepuEIVr1D5LeAVVl+f"
    "LX4YtiGmvUHINqbVfiH4QdzLZ34fBE0ooXVno1bkYkLjN9XHRKbZRn6tmDJlpH5IGteqzUByzg3VSSW36bdrrIp8LzUG7/87"
    "IGiway4KVSTuqatYYzY8849/Z3iI0qCn43Yj+Hfv/gZTIuY2"
)

def preview_text():
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))

class Fake:
    """A fake timer, date and key counter."""
    def __init__(self, day=(2026, 9, 18)):
        self.t, self.n, self.day = 1000.0, 0, datetime.date(*day)
    def mono(self):
        return self.t
    def count(self):
        return self.n
    def date(self):
        return self.day

class FakeKnocker:
    def __init__(self): self.knocks = 0
    def knock(self): self.knocks += 1

def sample_app(f, text=None, saved=None, writes=None, options=None):
    def load(defaults):
        return dict(defaults, **(saved or {}))
    a = App(persist=False, count=f.count, mono=f.mono, today=f.date, load=load,
            save=(writes.append if writes is not None else None), options=options or (lambda d: dict(d)),
            text=text, knocker=FakeKnocker())
    return a

def preview_snapshots(text):
    def at(today, total):
        f = Fake()
        a = sample_app(f, text, {"day": "2026-09-18", "today": today, "total": total})
        a.hint_until = 0.0
        return f, a
    f, a = at(326, 48210)
    one = a.snapshot()
    f, a = at(741, 52003)
    f.n += 3
    two = a.snapshot()
    f, a = at(999, 60517)
    f.n += 1
    three = a.snapshot()
    return [("1_quiet.png", one), ("2_typing.png", two), ("3_milestone.png", three)]

def previews():
    return preview_snapshots(preview_text())

def glyph_needs():
    """(px, char) pairs that drawing the sample screens asks for."""
    class Spy:
        def __init__(self): self.need = set()
        def raster(self, s, px):
            self.need.update((px, ch) for ch in s)
            return 10, tuple("f" * 10 for _ in range(px + 2))
    spy = Spy()
    preview_snapshots(spy)
    return spy.need

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("keys are chord-only", sorted(KEYS), [0x7C])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ESC": "QUIT"})
    # the hook's part: a number goes up, nothing else is kept; the INS tap's own code is not a key press
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x0D, 0x10, 0x7B):
        watch_key(vk)
    for vk in (0x7C, 0x7D, 0x7E, 0x7F):
        watch_key(vk)
    check("five keys, five presses", COUNT[0] - before, 5)
    check("the sound thread is told", TAPPED.is_set(), True)
    # counting, saving
    f, writes = Fake(), []
    a = sample_app(f, saved={"day": "2026-09-18", "today": 10, "total": 500}, writes=writes)
    a.words.ready = True
    s = a.snapshot()
    check("carries on from the save", (s["today"], a.total, s["floats"], s["hit"]), ("10", 500, [], 0))
    f.n += 4; s = a.snapshot()
    check("four presses", (s["today"], a.total, s["floats"], s["hit"] > 0), ("14", 504, [(0, ("S", "+4", 11))], True))
    check("not written yet", writes, [])
    f.t += 0.2; f.n += 1; s = a.snapshot()
    check("presses within a beat share one float", s["floats"], [(0, ("S", "+5", 11))])
    f.t += BEAT; s = a.snapshot()
    check("it rises", ([x[0] for x in s["floats"]], s["hit"]), ([1], 0))
    first = a.serial
    f.n += 1; s = a.snapshot()
    check("a new one below the old", ([x[0] for x in s["floats"]], a.serial), ([1, 0], first + 1))
    f.t += 3 * BEAT + 0.01; s = a.snapshot()
    check("they go", s["floats"], [])
    f.t += SAVE_EVERY; a.snapshot()
    check("written once, numbers and date only", writes, [{"day": "2026-09-18", "today": 16, "total": 506}])
    f.t += SAVE_EVERY; a.snapshot()
    check("nothing new, not written again", len(writes), 1)
    a.on_key("F13")
    check("INS taps once", (a.done, a.total), (17, 507))
    f.n += 2; a.stop()
    check("stop writes the rest", writes[-1], {"day": "2026-09-18", "today": 19, "total": 509})
    # a new day
    f.day = datetime.date(2026, 9, 19); f.n += 1
    s = a.snapshot()
    check("today starts again, the total goes on", (s["today"], a.total), ("1", 510))
    b = sample_app(Fake((2026, 9, 20)), saved={"day": "2026-09-18", "today": 19, "total": 509})
    check("an old day in the save", (b.done, b.total), (0, 509))
    b = sample_app(Fake(), saved={"day": "2026-09-18", "today": -4, "total": -1})
    check("negative numbers in the save", (b.done, b.total), (0, 0))
    # the save file: a backup copy, a damaged or missing file, a failed write
    folder = tempfile.mkdtemp(prefix="azoth_sim_")
    path = os.path.join(folder, "counts.json")
    blank = {"day": "", "today": 0, "total": 0}
    saved = {"day": "2026-09-18", "today": 7, "total": 900}
    def damage(p, text=""):
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    def on_disk():
        out = {}
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                out[name] = f.read()
        return out
    def open_app(clock):
        return App(count=clock.count, mono=clock.mono, today=clock.date, load=lambda d: load_counts(d, path),
                   save=lambda d: save_counts(d, path), options=lambda d: dict(d), knocker=FakeKnocker())
    check("no file yet", load_counts(blank, path), blank)
    check("written, with a copy", (save_counts(saved, path), sorted(on_disk())), (True, ["counts.json", "counts.json.bak"]))
    check("read back", load_counts(blank, path), saved)
    for bad in ("", "{not json", "[1]", "{}"):
        damage(path, bad)
        check("main file %r: the copy is used" % bad, load_counts(blank, path), saved)
    os.remove(path)
    check("main file gone: the copy is used", load_counts(blank, path), saved)
    damage(path); damage(path + ".bak")
    before = on_disk()
    f = Fake((2026, 9, 21))
    a = open_app(f)
    f.t += SAVE_EVERY + 1; a.snapshot(); a.stop()
    check("nothing loaded, nothing typed: nothing written", (a.dirty, on_disk() == before), (False, True))
    os.remove(path); os.remove(path + ".bak")
    os.mkdir(path)                                           # a target that cannot be replaced
    check("a failed write is reported", save_counts(saved, path), False)
    a = open_app(f)
    f.n += 5; a.snapshot(); f.t += SAVE_EVERY; a.snapshot()
    check("and stays to be written", (a.dirty, a.total), (True, 5))
    os.rmdir(path)
    f.t += SAVE_EVERY; a.snapshot()
    check("then it is written", (a.dirty, load_counts(blank, path)["total"]), (False, 5))
    tries = []
    a = sample_app(Fake(), writes=None)
    a.save, a.dirty = lambda d: tries.append(1) or len(tries) > 1, True
    a.stop()
    check("stop retries a failed write", (len(tries), a.dirty), (2, False))
    for name in os.listdir(folder):
        os.remove(os.path.join(folder, name))
    os.rmdir(folder)
    # milestones
    check("milestone", [milestone(*p) and milestone(*p)[0] for p in ((99, 100), (100, 101), (90, 600), (0, 99))],
          [100, None, 500, None])
    f = Fake()
    a = sample_app(f, saved={"day": "2026-09-18", "today": 999, "total": 999})
    a.words.ready = True
    f.n += 1
    check("banner", a.snapshot()["foot"], ("banner", ("S", "1000 TODAY", 11)))
    f.t += BANNER_S + HINT_S
    check("then the total", a.snapshot()["foot"], ("total", ("S", "TOTAL 1,000", 11)))
    check("large totals are short", [grouped(n) for n in (0, 1234567, 123456789)], ["0", "1,234,567", "12345萬"])
    # dimming
    f.t += DIM_AFTER
    check("dimmed when idle", a.snapshot()["dim"], True)
    f.n += 1
    check("bright again", a.snapshot()["dim"], False)
    # sound: off unless chosen
    opts = {"sound": False}
    f = Fake()
    a = sample_app(f, options=lambda d: dict(opts))
    a.start()
    def tap_and_wait():
        a.on_key("F13")
        time.sleep(0.2)
        return a.knocker.knocks
    check("silent by default", (DEFAULTS["sound"], tap_and_wait()), (False, 0))
    opts["sound"] = True
    f.t += OPT_EVERY + 0.1; a.snapshot()
    check("sound switched on in the store", tap_and_wait(), 1)
    a.stop()
    check("thread ended", a.thread.is_alive(), False)
    with wave.open(io.BytesIO(knock_wav()), "rb") as w:
        n = w.getnframes()
        smp = struct.unpack("<%dh" % n, w.readframes(n))
        check("wav", (w.getnchannels(), w.getsampwidth(), w.getframerate(), n), (1, 2, RATE, int(0.14 * RATE)))
    check("soft and starts and ends quietly", (0 < max(map(abs, smp)) < 32767 * 0.36, smp[0], abs(smp[-1])), (True, 0, 0))
    class Winsound:                                          # the first knock fails, as without an audio device
        SND_MEMORY, SND_NODEFAULT, calls = 4, 2, 0
        def PlaySound(self, data, flags):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Failed to play sound")
    had, old = "winsound" in sys.modules, sys.modules.get("winsound")
    try:
        fw = sys.modules["winsound"] = Winsound()
        k = Knocker(); k.knock(); k.knock()
        check("one failed knock does not end the sound", fw.calls, 2)
        sys.modules["winsound"] = None                       # importing it now fails, as away from Windows
        k = Knocker(); k.knock(); k.knock()
        check("no winsound, no crash", k.snd, False)
    finally:
        if had: sys.modules["winsound"] = old
        else: sys.modules.pop("winsound", None)
    # screens inside the safe area, Chinese and English, with big numbers
    def outside(sn):
        cv = render(sn)
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    wrong = []
    for text in (preview_text(), None):
        for today, total in ((0, 0), (99, 10 ** 6), (10 ** 7, 10 ** 9)):
            f = Fake()
            a = sample_app(f, text, {"day": "2026-09-18", "today": today, "total": total})
            a.words.ready = True
            for step, n in enumerate((0, 1, 1, 100000, 0, 0, 0)):
                f.n += n; f.t += BEAT if step != 2 else 0.1
                if step == 5:
                    a.hint_until = a.banner_until = 0.0
                if step == 6:
                    f.t += DIM_AFTER
                if outside(a.snapshot()):
                    wrong.append((today, step))
    check("inside the safe area", wrong[:3], [])
    table = preview_text().t
    check("every character of the sample screens has a glyph",
          sorted(p for p in glyph_needs() if p[1] not in table.get(str(p[0]), {})), [])
    print("merit sim:", "ok" if ok else "FAILED")
    return ok
