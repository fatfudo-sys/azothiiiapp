"""ROG AZOTH II Lucky 8 Ball.

Think of a yes-or-no question and tap INS: the black ball shakes, then a blue triangle floats up in its window
with an answer: some yes, some no, some "not now". Twenty original answers in Chinese and twenty in English
(option "lang": zh, en, or both taking turns). The last five answers are kept in a small history.
Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI); without it the English answer is shown.
Keys (only these are swallowed, normal typing is untouched):
  INS shake the ball   INS+RIGHT history on / off
  spare keys: F9 shake   F10 history   F12 quit
Nothing is saved. Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, random
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": None}
OPTS = {"lang": "zh"}
SHAKE_S, RISE_S, STEP_S = 1.6, 0.8, 0.4
KEEP = 5
ACCENT = SYS_BLUE
TRI = (24, 92, 230)                            # the triangle's blue
WINDOW = (6, 10, 34)
BX, BY, BR, WR = CX, 39, 36.5, 25.5            # ball centre and radius, window radius
ANSWER_PX = 12
TEXT_W = 44                                    # pixels an answer line may take inside the window

# original answers: (Chinese, English, +1 yes / 0 not sure / -1 no); the two languages say the same thing
ANSWERS = (
    ("放手去做", "GO FOR IT", 1), ("星星說好", "THE STARS SAY YES", 1), ("綠燈全開", "ALL LIGHTS GREEN", 1),
    ("十拿九穩", "SAFE BET", 1), ("好運站你這邊", "LUCK IS ON YOUR SIDE", 1), ("答案是肯定的", "THE ANSWER IS YES", 1),
    ("儘管衝吧", "FULL SPEED AHEAD", 1), ("一帆風順", "SMOOTH SAILING", 1),
    ("霧太濃看不清", "TOO MISTY TO SEE", 0), ("吃完飯再問我", "ASK ME AFTER LUNCH", 0), ("一半一半", "HALF AND HALF", 0),
    ("時機未到", "NOT THE RIGHT TIME", 0), ("球在打瞌睡", "THE BALL IS NAPPING", 0), ("交給時間", "TIME WILL TELL", 0),
    ("這次先不要", "NOT THIS TIME", -1), ("放下吧", "LET IT GO", -1), ("星星搖頭了", "THE STARS SAY NO", -1),
    ("換條路走", "TRY ANOTHER ROAD", -1), ("機會渺茫", "SLIM CHANCE", -1), ("不行喔", "NOPE", -1),
)
KIND_COLOR = {1: SYS_GREEN, 0: SYS_YELLOW, -1: SYS_RED}

def clean_lang(o):
    v = o.get("lang") if isinstance(o, dict) else None
    return v if v in ("zh", "en", "both") else "zh"

def zh_lines(text):
    """A Chinese answer in one line, or two nearly equal ones when it is longer than three characters."""
    if len(text) <= 3:
        return [text]
    half = (len(text) + 1) // 2
    return [text[:half], text[half:]]

def en_lines(text, width=TEXT_W, size=7):
    lines, cur = [], ""
    for word in text.split():
        if cur and smooth_width(cur + " " + word, size, 0.17) > width:
            lines.append(cur); cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        lines.append(cur)
    return lines

# ---------------------------------------------------------------- Chinese text (Windows GDI, or a glyph table)
def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with its English answers."""
    WB, HB = 256, 32                                           # the drawing surface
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
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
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
    except Exception:                                          # not Windows, or GDI refused: English answers
        return None

def blit(cv, r, x, y, color, a=1.0):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    x = int(x)
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, a * int(ch, 16) / 15.0)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, rng=None, mono=time.monotonic, text=None, options=None, persist=True):
        self.rng, self.mono, self.persist = rng or random.Random(), mono, persist      # nothing is ever saved
        self.fixed_opts = options
        self.lang = clean_lang(options if options is not None else load_options(OPTS) if persist else OPTS)
        self.next_opts = mono() + 5
        self.answer = None                     # (index, language) of the answer on show
        self.hist = []                         # the last answers, newest first
        self.turn = 0                          # for lang "both": which language is next
        self.history = False
        self.shake_from = -1e9
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def busy(self):
        return self.mono() < self.shake_from + SHAKE_S + RISE_S
    def shake(self):
        last = self.answer[0] if self.answer else -1
        i = self.rng.randrange(len(ANSWERS) - (1 if last >= 0 else 0))
        if 0 <= last <= i:
            i += 1                             # never the same answer twice in a row
        lang = self.lang
        if lang == "both":
            lang = ("zh", "en")[self.turn % 2]
            self.turn += 1
        self.answer = (i, lang)
        self.hist = [self.answer] + self.hist[:KEEP - 1]
        self.shake_from, self.history = self.mono(), False
        return i
    def on_key(self, key):
        if key == "F9" and not self.busy():
            self.shake()
        elif key == "F10" and not self.busy():
            self.history = not self.history
        self.hint_until = self.mono() + 5
    def ras(self, s, px):
        """The raster of Chinese text, or None when it cannot be drawn here."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 100:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:
                self.text = None                               # GDI failed: English from now on
                return None
        return self.cache[key]
    def face(self, i, lang):
        """("zh", rasters) or ("en", lines) for answer i; Chinese falls back to English where it cannot be drawn."""
        if lang == "zh":
            rs = tuple(self.ras(ln, ANSWER_PX) for ln in zh_lines(ANSWERS[i][0]))
            if all(r is not None for r in rs):
                return "zh", rs
        return "en", tuple(en_lines(ANSWERS[i][1]))
    def snapshot(self):
        m = self.mono()
        if self.fixed_opts is None and self.persist and m >= self.next_opts:
            self.next_opts = m + 5
            self.lang = clean_lang(self.fixed_opts or load_options(OPTS))
        hint = m < self.hint_until
        t = m - self.shake_from
        if t < SHAKE_S:
            return dict(mode="shake", step=int(t / STEP_S + 1e-6))
        if self.history:
            rows = []
            for i, lang in self.hist:
                r = self.ras(ANSWERS[i][0], ANSWER_PX) if lang == "zh" else None
                rows.append((ANSWERS[i][2], r, ANSWERS[i][1] if r is None else ""))
            return dict(mode="history", rows=tuple(rows), hint=hint)
        if self.answer is None:
            return dict(mode="idle", hint=hint)
        i, lang = self.answer
        kind, face = self.face(i, lang)
        step = int((t - SHAKE_S) / STEP_S + 1e-6) if t < SHAKE_S + RISE_S else -1
        step = step if step < int(RISE_S / STEP_S + 1e-6) else -1          # -1: settled
        return dict(mode="answer", step=step, kind=kind, face=face, sign=ANSWERS[i][2], hint=hint and step < 0)

# ---------------------------------------------------------------- drawing
def ball(cv, cx, cy, r):
    """A glossy black ball: dark body, a soft light from the upper left, a faint rim so it shows on black."""
    lx, ly = cx - r * 0.42, cy - r * 0.48
    for y in range(int(cy - r - 1), int(cy + r + 2)):
        for x in range(int(cx - r - 1), int(cx + r + 2)):
            px, py = x + 0.5, y + 0.5
            d = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5
            cov = _cov(r - d)
            if cov <= 0:
                continue
            h = max(0.0, 1.0 - ((px - lx) ** 2 + (py - ly) ** 2) ** 0.5 / (r * 1.05))
            rim = max(0.0, d / r - 0.88) / 0.12
            v = 12 + int(58 * h * h) + int(26 * rim)
            cv.blend(x, y, (v, v, v + 6), cov)
    cv.dot(lx + 1, ly + 1, r * 0.13, LABEL, 0.55)            # the shine

def triangle(cv, cx, cy, size, color, a=1.0, clip=None):
    """A filled triangle pointing down (an upturned die face), anti-aliased by 4 x 4 samples per pixel;
    `clip` (x, y, radius) keeps it inside a circle."""
    pts = [(cx - size * 0.866, cy - size * 0.5), (cx + size * 0.866, cy - size * 0.5), (cx, cy + size)]
    def inside(x, y):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
            if (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0) < 0:
                return False
        return clip is None or (x - clip[0]) ** 2 + (y - clip[1]) ** 2 <= clip[2] ** 2
    for y in range(int(cy - size * 0.5) - 1, int(cy + size) + 2):
        for x in range(int(cx - size * 0.87) - 1, int(cx + size * 0.87) + 2):
            n = sum(inside(x + (i + 0.5) / 4.0, y + (j + 0.5) / 4.0) for i in range(4) for j in range(4))
            if n:
                cv.blend(x, y, color, a * n / 16.0)

def window(cv, cx, cy):
    cv.dot(cx, cy, WR, WINDOW)
    cv.ring(cx, cy, WR - 0.5, 1.5, (40, 44, 70))

def eight(cv, cx, cy):
    cv.dot(cx, cy, 15.5, (236, 236, 240))
    csmooth(cv, "8", int(cy) - 9, 18, (10, 10, 14), 0.2, cx)

def answer_text(cv, kind, face, cy, a=1.0):
    if kind == "zh":
        h = len(face) * 13
        y = int(cy - h / 2.0) - 1
        for r in face:
            blit(cv, r, BX - r[0] // 2, y, LABEL, a)
            y += 13
    else:
        h = len(face) * 10 - 3
        y = int(cy - h / 2.0)
        for ln in face:
            w = smooth_width(ln, 7, 0.17)
            draw_smooth(cv, ln, BX - w / 2.0, y, 7, LABEL if a >= 1 else tuple(int(v * a) for v in LABEL), 0.17)
            y += 10

def render(s):
    cv = Canvas()
    mode = s["mode"]
    if mode == "history":
        header(cv, "HISTORY", ACCENT, "LAST %d" % KEEP)
        if not s["rows"]:
            csmooth(cv, "NO ANSWERS YET", 36, 8, LABEL2)
        for k, (sign, r, en) in enumerate(s["rows"]):
            y = 14 + k * 12
            cv.dot(L + 3, y + 5, 2.5, KIND_COLOR[sign], 1.0 if k == 0 else 0.6)
            col = LABEL if k == 0 else LABEL2
            if r is not None:
                blit(cv, r, L + 10, y - 2, col)
            else:
                draw_smooth(cv, en, L + 10, y + 1, fit_size(en, R - L - 9, (8, 7)), col)
        footer(cv, "%s SHAKE  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
        return cv
    if mode == "shake":
        dx = (-5, 5, -4, 4, -2, 2)[s["step"] % 6]
        dy = (1, -1, 0, 1, -1, 0)[s["step"] % 6]
        ball(cv, BX + dx, BY + dy, BR)
        window(cv, BX + dx, BY + dy)
        for k in range(4):                                     # bubbles in the dark liquid
            ang = (s["step"] * 97 + k * 83) % 360
            cv.dot(BX + dx + 13 * math.cos(math.radians(ang)), BY + dy + 13 * math.sin(math.radians(ang)), 1.6,
                   (60, 80, 150), 0.7)
        footer(cv, "SHAKING", GRAY2)
        return cv
    ball(cv, BX, BY, BR)
    if mode == "idle":
        eight(cv, BX, BY)
        footer(cv, "%s ASK" % ins_label("F9", INS_KEYS) if s["hint"] else "THINK OF A QUESTION",
               GRAY1 if s["hint"] else GRAY2)
        return cv
    window(cv, BX, BY)
    step = s["step"]
    a, off = ((0.35, 7), (0.7, 3))[step] if 0 <= step < 2 else (1.0, 0)
    triangle(cv, BX, BY + 3 + off, 36, TRI, a, clip=(BX, BY, WR - 1.5))
    answer_text(cv, s["kind"], s["face"], BY - 2 + off, a)
    if s["hint"]:
        footer(cv, "%s ASK  %s LAST 5" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    elif step < 0:
        cv.dot(CX, 80, 2.2, KIND_COLOR[s["sign"]], 0.8)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the preview text (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64. Made by a script from previews().
CJK_GLYPHS = (
    "eNq1lk2KHjcQhu/yrWdRKv37KsYLVZX6EsbgZJFFfnYmkJ0TMBhyAW98m5jEt0hJ6lZ3T2DS84HFMMwzrb9X9VZJr28Gby9e3/769Pb24qXBh5c3OLTbwzfE"
    "UGVt1X3ThZ7CV68eVPwvd4n3rE2q/irzK/ljZ7ecxsoCdkcK1UjckDJUMFQ6WkmgCFCoL9QmrX3CuVA97+oRxuviP7+/LN4A4AGrAdnREvi0Izlg0rZ0DAuE"
    "DAFi6JGXCrIOVoxG/woo6Nex0n7E6Pwr+qy/wnrKYriPZbN+NTCn6geBS74o/suv7+6zPSLC0sI/5LFu6Yj6D9k7dyxSiXBDBsI8vyIzlZo6ShBL3ooJA4F9"
    "KrRQN4LaB7MbcseukAORzhyfb/svHz7fmfNFA2VbWwOCYLz30uMTeCENHOSynhQhw77jEHw+IGHyiZq8LqCi2mL/6qjbeqpVQx1QV0hmYimtq6/xovhPP1wV"
    "rwtgi/eKmtKSUh1IvLCVuYkFlugfYzkj+xNaOqDbxwosxXFD3NZttUWg4MCebInrmn3Pifzff/52Uby6sFWdPLPLHdGEbHaMWVsAp24srYZFMGX/ahYT+DCW"
    "Qomg5XOtnYEqwjBKXwg54sTM0Y6DkX2TLd/kjmr/z+8/X7Z9OCElPW9tuWPJx85JxZhj55yd2pWJ/Vr/Dk72fMJkKpx8/jQu/0VX0zXxX98+HXkzMfRp53XF"
    "3mmd0dAO8egfj82t2I+cz7Q8ziAfWptYuF+aG8oqaMN+rw7XRI79LhtXQ/JaE6Tqw4HviPzX7366avszinV6yy+b34x10rHXZKe6XIw1xn5dGRTIzcoZNz25"
    "da47anW3ZSI6J85t4j31ajiSIlIrcLRZzIEr48Fk7hD//Y/PqfZhYquri3B7kXRfaDj0/FudbWqNbrCkEEd8nJfAXOuWI8DJk0NytKI+ADK1qrEiBGl9J7by"
    "zwMjJ31DIKUZ+dJfW+WeyL+/Wu1VbTlFvlXoFpHQ0UXdndlyryPP999AaGXv9DUfENEO5Edo/WEqQ+0YjAPfbRLble9YL/8ZeducAeaS+D8+3nnP9yeNxvNw"
    "EbqEPL0aq7NtqwNdSwmcGIJa3U70HbexPDqvOd/mELCGscvzWVMicgmUFVGTJTqjD0rJvfRsW0T3v+LfvPkXZHLUbw=="
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except Exception:
        return GlyphText({})

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class BoxText:
    """For the checks: every character a full box, px wide (Chinese) or px / 2 (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

DONE = SHAKE_S + RISE_S + 0.01                 # for the checks: just after an answer has settled

def _app(text=None, lang="zh", seed=8):
    c = FakeClock()
    return App(random.Random(seed), c, text=text, options={"lang": lang}, persist=False), c

def previews(text=None):
    text = text or preview_text()
    a, c = _app(text)
    one = a.snapshot()
    a.rng = random.Random(3)
    a.on_key("F9"); c.t += DONE
    a.hint_until = 0
    two = a.snapshot()
    a.lang = "both"
    for _ in range(4):
        a.on_key("F9"); c.t += DONE
    a.on_key("F10"); a.hint_until = 0
    return [("1_ask.png", one), ("2_answer.png", two), ("3_history.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- the answers
    check("twenty answers", len(ANSWERS), 20)
    check("a mix: yes / not sure / no", [sum(1 for a in ANSWERS if a[2] == k) for k in (1, 0, -1)], [8, 6, 6])
    check("no answer twice", (len({a[0] for a in ANSWERS}), len({a[1] for a in ANSWERS})), (20, 20))
    check("Chinese answers: at most eight characters", [a[0] for a in ANSWERS if len(a[0]) > 8], [])
    drawable = set(GLYPHS) - {"▲", "▼"}
    check("English answers: drawable, three lines at most",
          [a[1] for a in ANSWERS if not set(a[1]) <= drawable or len(en_lines(a[1])) > 3
           or any(smooth_width(ln, 7, 0.17) > TEXT_W + 4 for ln in en_lines(a[1]))], [])
    check("Chinese answers fit the window", [a[0] for a in ANSWERS
                                             if max(len(ln) for ln in zh_lines(a[0])) * ANSWER_PX > TEXT_W + 4], [])
    check("history lines fit", [a[1] for a in ANSWERS if smooth_width(a[1], 7) > R - L - 9], [])
    check("split", (zh_lines("不行喔"), zh_lines("放手去做"), zh_lines("球在打瞌睡"), zh_lines("好運站你這邊")),
          (["不行喔"], ["放手", "去做"], ["球在打", "瞌睡"], ["好運站", "你這邊"]))
    # -- shaking, rising, answering
    a, c = _app(BoxText())
    check("start", (a.snapshot()["mode"], a.snapshot()["hint"]), ("idle", True))
    a.on_key("F9")
    first = a.answer
    check("shaking", (a.snapshot()["mode"], a.snapshot()["step"]), ("shake", 0))
    c.t += STEP_S
    check("the shake moves on", a.snapshot()["step"], 1)
    a.on_key("F9"); a.on_key("F10")
    check("keys wait while it shakes", (a.answer, a.history, len(a.hist)), (first, False, 1))
    c.t = 1000.0 + SHAKE_S
    s = a.snapshot()
    check("the triangle rises", (s["mode"], s["step"]), ("answer", 0))
    c.t += STEP_S
    check("and comes closer", a.snapshot()["step"], 1)
    c.t += STEP_S
    s = a.snapshot()
    check("then stays", (s["step"], s["kind"], len(s["face"]), s["sign"]), (-1, "zh", len(zh_lines(ANSWERS[first[0]][0])),
                                                                            ANSWERS[first[0]][2]))
    # -- every answer comes up, never twice in a row, the history keeps five
    b, c = _app(BoxText(), seed=11)
    seen, prev, repeats = set(), None, 0
    for _ in range(600):
        b.on_key("F9"); c.t += DONE
        i = b.answer[0]
        seen.add(i); repeats += i == prev; prev = i
    check("every answer turns up", seen, set(range(20)))
    check("never the same twice in a row", repeats, 0)
    check("history: newest first, five kept", (len(b.hist), b.hist[0], b.answer), (5, b.answer, b.hist[0]))
    b.on_key("F10")
    s = b.snapshot()
    check("history view", (s["mode"], len(s["rows"]), s["rows"][0][0]), ("history", 5, ANSWERS[b.answer[0]][2]))
    b.on_key("F10")
    check("and back", b.snapshot()["mode"], "answer")
    b.on_key("F10"); b.on_key("F9")
    check("a new shake leaves the history", (b.history, b.snapshot()["mode"]), (False, "shake"))
    e, c = _app(BoxText())
    e.on_key("F10")
    check("empty history", e.snapshot()["rows"], ())
    # -- languages
    d, c = _app(BoxText(), lang="both")
    langs = []
    for _ in range(4):
        d.on_key("F9"); c.t += DONE
        langs.append(d.snapshot()["kind"])
    check("both: the languages take turns", langs, ["zh", "en", "zh", "en"])
    d.on_key("F10")
    check("history keeps each answer's language", [r[1] is None for r in d.snapshot()["rows"]], [True, False, True, False])
    f, c = _app(BoxText(), lang="en")
    f.on_key("F9"); c.t += DONE
    s = f.snapshot()
    check("English", (s["kind"], s["face"]), ("en", tuple(en_lines(ANSWERS[f.answer[0]][1]))))
    g, c = _app(None)
    g.text_ready = True                                        # as if GDI were missing
    g.on_key("F9"); c.t += DONE
    check("no Chinese font: the same answer in English", (g.snapshot()["kind"], g.snapshot()["face"]),
          ("en", tuple(en_lines(ANSWERS[g.answer[0]][1]))))
    class Broken:
        def raster(self, s, px): raise OSError("gdi")
    h, c = _app(Broken())
    h.on_key("F9"); c.t += DONE
    check("failing GDI: English", (h.snapshot()["kind"], h.text), ("en", None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("options", [clean_lang(o) for o in ({"lang": "en"}, {"lang": "both"}, {"lang": "de"}, {}, None)],
          ["en", "both", "zh", "zh", "zh"])
    check("footers fit", [smooth_width(t, 7) <= R - L + 1 for t in ("INS ASK  INS+> LAST 5", "INS SHAKE  INS+> BACK",
                                                                   "THINK OF A QUESTION")], [True] * 3)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+1": "F9", "INS+2": "F10",
                                                    "INS+ESC": "QUIT"})
    check("the ball stays in the safe area", (BX - BR >= X0, BX + BR <= X1 + 1, BY - BR >= 0, BY + BR <= 76),
          (True, True, True, True))
    n = App(persist=False)
    n.on_key("F9")
    check("without arguments", 0 <= n.answer[0] < 20, True)
    # -- every screen
    for lang in ("zh", "en"):
        for i in range(20):
            k, c = _app(BoxText(), lang=lang)
            k.answer = (i, lang)
            k.shake_from = c.t - SHAKE_S - RISE_S
            for st in (0, 1):
                render(dict(k.snapshot(), step=st))
            render(k.snapshot())
            k.hint_until = c.t + 1
            render(k.snapshot())
    for st in range(5):
        render(dict(mode="shake", step=st))
    for _, sn in previews():
        render(sn)
    render(dict(mode="history", rows=(), hint=False))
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
    print("luckyball sim:", "ok" if ok else "FAILED")
    return ok
