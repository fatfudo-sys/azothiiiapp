"""ROG AZOTH II Stand-up Timer.

A round table on the keyboard screen: one seat for each person, a ring in the middle that drains as the speaker's time
box runs out, and who is next. INS passes the turn. When a box is over the ring turns red and counts up; after the last
speaker a chart shows how long everyone took. Names are optional (Chinese names are drawn with a Windows font).
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS start / next speaker   INS+SPACE pause   INS+BACKSPACE previous speaker   INS+DOWN end and clear
  INS+ESC quit. Ctrl+Alt+Q or the store's stop button quit too.
Nothing is sent anywhere; names are only read from the store page's settings.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}   # chord-only names: no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+SPACE": "F14", "INS+ENTER": "F14", "INS+BACKSPACE": "F15", "INS+DOWN": "F16"}
DEFAULTS = {"names": [], "people": 5, "box": 90, "beep": True}
BOXES = (30, 60, 90, 120, 180)
MAX_PEOPLE = 10
WARN_S = 15
HINT_S = 8

# ---------------------------------------------------------------- names (kit typeface for Latin, Windows GDI for the rest)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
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

def label(gdi, s, max_w, size, fallback):
    """A name ready to draw, at most max_w pixels wide: ["T", text, size] for the kit typeface, ["R", width, rows]
    for a GDI raster; `fallback` (Latin) where the name cannot be drawn at all."""
    if needs_font(s):
        if gdi:
            try:
                px, cut = size + 3, s
                while cut and gdi.width(cut, px) > max_w:
                    cut = cut[:-1]
                w, rows = gdi.raster(cut, px)
                return ["R", w, rows]
            except Exception:
                pass
        s = ""
    text = ascii_only(s) or fallback
    for z in (size, size - 1, size - 2):
        if z >= 7 and smooth_width(text, z, 0.17) <= max_w:
            return ["T", text, z]
    while text and smooth_width(text, 7, 0.17) > max_w:
        text = text[:-1]
    return ["T", text, 7]

def draw_label(cv, item, x, y, color, centre=False):
    """Draw a label() with its capitals' top near y; centre=True centres it on x."""
    y = int(round(y))
    if item[0] == "T":
        w = smooth_width(item[1], item[2], 0.17)
        draw_smooth(cv, item[1], x - w / 2.0 if centre else x, y, item[2], color, 0.17)
        return
    w, rows = item[1], item[2]
    left = int(x - w / 2.0) if centre else int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:max(0, X1 + 1 - left)]):
            if ch != "0":
                cv.blend(left + dx, y - 2 + dy, color, int(ch, 16) / 15.0)

# ---------------------------------------------------------------- the meeting
def team(opt):
    """(names, "" for an unnamed seat) from the store options."""
    names = opt.get("names")
    names = [" ".join(str(n).split())[:24] for n in names if str(n).strip()] if isinstance(names, list) else []
    if names:
        return names[:MAX_PEOPLE]
    n = opt.get("people")
    if not isinstance(n, (int, float)) or isinstance(n, bool) or n != n:      # n != n: a NaN in the file
        n = DEFAULTS["people"]
    return [""] * int(max(2, min(MAX_PEOPLE, n)))

def initial(name, i):
    """The mark on a seat: first letter of a Latin name, the last character of a Chinese one (the given name)."""
    if not name:
        return str(i + 1)
    if needs_font(name):
        return name.strip()[-1]
    return ascii_only(name)[:1] or str(i + 1)

def clock(sec):
    sec = int(abs(sec))
    return "%d:%02d" % (sec // 60, sec % 60)

class App:
    def __init__(self, now=time.monotonic, options=None, persist=True, sound=beep):
        self.now, self.persist, self.fixed, self.sound = now, persist, options, sound
        self.opt = dict(DEFAULTS, **(options or {}))
        self.gdi, self.labels = None, {}
        self.read_at, self.hint_until = -1e9, self.now() + HINT_S
        self.reset()

    def reset(self):
        self.names = team(self.opt)
        self.box = self.opt["box"] if self.opt["box"] in BOXES else DEFAULTS["box"]
        self.state, self.cur, self.used = "ready", 0, [0.0] * len(self.names)
        self.since, self.paused, self.rang = 0.0, False, False

    def start(self):
        self.gdi = windows_text()
        self.reload()

    def stop(self):
        pass

    def reload(self):
        """Options are picked up between meetings only, so that a running one is never re-seated."""
        if self.persist and self.fixed is None and self.state == "ready":
            o = load_options(DEFAULTS)
            if o != self.opt:
                self.opt, self.labels = o, {}
                self.reset()

    def bank(self):
        """Add the running stretch to the speaker's time."""
        now = self.now()
        if self.state == "talk" and not self.paused:
            self.used[self.cur] += now - self.since
        self.since = now

    def on_key(self, key):
        self.hint_until = self.now() + 4
        if key == "F16":
            self.reset()
        elif self.state == "ready":
            if key == "F13":
                self.state, self.since, self.rang = "talk", self.now(), False
        elif self.state == "done":
            if key == "F13":
                self.reset()
            elif key == "F15":
                self.state, self.since, self.paused = "talk", self.now(), True
        elif key == "F14":
            self.bank()
            self.paused = not self.paused
        elif key in ("F13", "F15"):
            self.bank()
            step = 1 if key == "F13" else -1
            if self.cur + step >= len(self.names):
                self.state = "done"
            elif self.cur + step >= 0:
                self.cur += step
                self.rang = self.used[self.cur] >= self.box
            else:
                return                                 # nobody before the first speaker: a pause stays a pause
            self.paused = False

    def name_item(self, i, max_w, size):
        key = (i, max_w, size)
        if key not in self.labels:
            self.labels[key] = label(self.gdi, self.names[i], max_w, size, "NO. %d" % (i + 1))
        return self.labels[key]

    def seat_item(self, i):
        key = ("seat", i)
        if key not in self.labels:
            mark = initial(self.names[i], i)
            self.labels[key] = label(self.gdi, mark, 13, 8, str(i + 1))
        return self.labels[key]

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.read_at = now
            self.reload()
        n = len(self.names)
        used = list(self.used)
        if self.state == "talk" and not self.paused:
            used[self.cur] += now - self.since
        s = {"state": self.state, "n": n, "box": self.box, "seats": [self.seat_item(i) for i in range(n)],
             "hint": now < self.hint_until}
        if self.state == "ready":
            s["t"] = int(now)
        elif self.state == "done":
            s.update(used=[int(u) for u in used], total=int(sum(used)))
        else:
            spent = int(used[self.cur])
            left = self.box - spent
            if left <= 0 and not self.rang and not self.paused:
                self.rang = True
                if self.opt["beep"]:
                    self.sound((880, 160), (660, 220))
            s.update(cur=self.cur, left=left, paused=self.paused, t=int(now),
                     done=[used[i] > 0 and i < self.cur for i in range(n)],
                     name=self.name_item(self.cur, 45, 11),
                     next=self.name_item(self.cur + 1, 45, 8) if self.cur + 1 < n else None)
        return s

# ---------------------------------------------------------------- drawing
TX, TY, RING = 56, 43, 26                             # the table's centre and the circle the seats sit on
WOOD, WOOD_HI, FELT = (92, 58, 36), (132, 86, 52), (22, 30, 38)
GO, SOON, OVER = (72, 220, 140), (255, 170, 40), (255, 72, 64)

def seat_at(i, n):
    a = math.radians(-90 + i * 360.0 / n)
    return TX + RING * math.cos(a), TY + RING * math.sin(a)

def table(cv):
    cv.dot(TX, TY + 1.5, 20.5, (40, 24, 16))
    cv.dot(TX, TY, 20.5, WOOD)
    cv.ring(TX, TY, 19.5, 1.4, WOOD_HI)
    cv.dot(TX, TY, 16.5, FELT)

def seats(cv, s, accent=GO):
    n, cur, t = s["n"], s.get("cur", -1), s.get("t", 0)
    big = 7.2 if n <= 8 else 6.2
    for i in range(n):
        x, y = seat_at(i, n)
        if i == cur:
            if not s["paused"]:
                cv.dot(x, y, big + 3.5 + (t % 2) * 1.5, accent, 0.28)
            cv.dot(x, y, big + 1.8, accent)
            draw_label(cv, s["seats"][i], x, y - 4, (8, 16, 12), True)
        elif s["state"] == "talk" and s["done"][i]:
            cv.dot(x, y, big, (34, 78, 60))
            cv.polyline([(x - 3, y), (x - 1, y + 2.5), (x + 3.5, y - 2.5)], 1.8, (150, 240, 190))
        else:
            cv.dot(x, y, big, (64, 68, 82))
            draw_label(cv, s["seats"][i], x, y - 4, LABEL, True)

def render_ready(cv, s):
    table(cv)
    seats(cv, dict(s, paused=True))
    for k in range(3):                                # a light running round the table's edge
        a = (s["t"] * 70 + k * 120) % 360
        cv.ring(TX, TY, 19.5, 2.2, GO, 0.09, a - 90)
    csmooth(cv, "GO?", 38, 10, LABEL, 0.17, TX)
    draw_smooth(cv, "STAND", 93, 12, 9, GO, 0.18)
    draw_smooth(cv, "UP", 93, 24, 9, GO, 0.18)
    draw_smooth(cv, "%d SEATS" % s["n"], 93, 43, 7, LABEL, 0.16)
    draw_smooth(cv, clock(s["box"]) + " EACH", 93, 54, 7, LABEL2, 0.16)
    cv.rrect(93, 66, 44, 13, 6, GO)
    csmooth(cv, "INS", 69, 7, (6, 20, 12), 0.19, 115)

def render_talk(cv, s):
    left, box = s["left"], s["box"]
    colour = OVER if left <= 0 else SOON if left <= min(WARN_S, box // 3) else GO
    table(cv)
    if left > 0:
        cv.ring(TX, TY, 17.5, 3.6, (44, 50, 60))
        cv.ring(TX, TY, 17.5, 3.6, colour, left / float(box))
    else:
        cv.ring(TX, TY, 17.5, 3.6, colour if s["t"] % 2 else (150, 30, 30))
    text = clock(left) if left > 0 else "+" + clock(left)
    size = fit_size(text, 29, (11, 10, 9, 8), 0.17)
    csmooth(cv, text, TY - size // 2, size, LABEL if left > 0 else OVER, 0.17, TX)
    seats(cv, s, colour)
    draw_smooth(cv, "PAUSED" if s["paused"] else "OVER" if left <= 0 else "NOW", 93, 6, 7,
                SOON if s["paused"] else colour, 0.18)
    draw_label(cv, s["name"], 93, 17, LABEL)
    cv.rrect(93, 37, 44, 1, 0, GRAY4)
    draw_smooth(cv, "NEXT", 93, 43, 7, LABEL2, 0.16)
    if s["next"]:
        draw_label(cv, s["next"], 93, 54, (190, 200, 220))
    else:
        draw_smooth(cv, "WRAP UP", 93, 54, 7, (190, 200, 220), 0.16)
    if s["hint"]:
        draw_smooth(cv, "INS NEXT", 93, 71, 7, GRAY1, 0.16)
    else:
        rsmooth(cv, "%d/%d" % (s["cur"] + 1, s["n"]), 136, 68, 10, LABEL2, 0.16)

def render_done(cv, s):
    used, box, n = s["used"], s["box"], s["n"]
    draw_smooth(cv, "DONE", L, 3, 10, GO, 0.19)
    rsmooth(cv, clock(s["total"]), R, 3, 10, LABEL, 0.17)
    top, base = 20, 69
    peak = float(max([box] + used))
    step = min(16, 115 // n)
    x0 = CX - step * n // 2
    for i, u in enumerate(used):
        h = max(2, int((base - top) * u / peak))
        cv.rrect(x0 + i * step + 1, base - h, step - 3, h, 3, SOON if u > box else GO)
        draw_label(cv, s["seats"][i], x0 + i * step + step // 2, 74, LABEL, True)
    y = int(base - (base - top) * box / peak)
    for x in range(L, R, 6):
        cv.rect(x, y, 3, 1, LABEL)

def render(s):
    cv = Canvas()
    {"ready": render_ready, "talk": render_talk, "done": render_done}[s["state"]](cv, s)
    cv.rect(0, 0, X0, H, BLACK)                        # the side strips stay black
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
SAMPLE = ["Amy", "Ben", "Chloe", "Dan", "Eve", "Finn"]

def sample_app(now, **opt):
    o = dict({"names": SAMPLE, "box": 60, "beep": False}, **opt)
    return App(now=lambda: now[0], options=o, persist=False, sound=lambda *a: None)

def run(a, now, seconds):
    now[0] += seconds
    a.snapshot()

def previews():
    now = [100.0]
    a = sample_app(now)
    a.on_key("F13")
    for sec in (41, 72):
        run(a, now, sec)
        a.on_key("F13")
    run(a, now, 22)
    a.hint_until = 0
    talk = a.snapshot()
    run(a, now, 45)
    over = a.snapshot()
    for sec in (3, 52, 38, 66):
        run(a, now, sec)
        a.on_key("F13")
    return [("1_speaker.png", talk), ("2_over.png", over), ("3_summary.png", a.snapshot())]

def demo():
    now = [100.0]
    a = sample_app(now)
    frames = [a.snapshot(), dict(a.snapshot(), t=101)]
    a.on_key("F13")
    a.hint_until = 0
    steps = ((0, 0, 0), (14, 0, 0), (16, 0, 0), (8, 1, 0), (20, 0, 0), (26, 0, 0), (16, 0, 0), (1, 0, 0),   # Amy, Ben (over)
             (2, 1, 19), (25, 1, 33), (31, 1, 27), (47, 1, 24), (38, 1, 0), (1, 0, 0), (1, 0, 0))         # the rest, the chart
    for before, press, after in steps:
        now[0] += before
        if press:
            a.on_key("F13")
            a.hint_until = 0
            now[0] += after
        frames.append(a.snapshot())
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("standup sim: %s: got %r, want %r" % (name, got, want))
    check("odd head count", (len(team({"people": float("nan")})), len(team({"people": float("inf")}))), (5, 10))
    first = sample_app([0.0])
    first.on_key("F13"); first.on_key("F14"); first.on_key("F15")
    check("previous on the first keeps the pause", (first.cur, first.paused), (0, True))
    check("names", team({"names": [" Amy  Lee ", "", "Ben"]}), ["Amy Lee", "Ben"])
    check("unnamed", len(team({"names": [], "people": 4})), 4)
    check("people clamped", (len(team({"people": 0})), len(team({"people": 99}))), (2, 10))
    check("ten names at most", len(team({"names": ["a"] * 30})), 10)
    check("initials", (initial("amy", 0), initial("", 2), initial("\u738b\u5c0f\u660e", 0)), ("A", "3", "\u660e"))
    check("clock", (clock(95), clock(-7)), ("1:35", "0:07"))
    now, rang = [0.0], []
    a = App(now=lambda: now[0], options={"names": ["A", "\u5c0f\u660e", "C"], "box": 30, "beep": True}, persist=False,
            sound=lambda *x: rang.append(x))
    shots = [a.snapshot()]
    a.on_key("F14")
    check("pause before start ignored", a.state, "ready")
    a.on_key("F13")
    now[0] = 10.2
    check("left", a.snapshot()["left"], 20)
    a.on_key("F14"); now[0] = 50.0
    shots.append(a.snapshot())
    check("paused", (shots[-1]["left"], shots[-1]["paused"]), (20, True))
    a.on_key("F14"); now[0] = 75.0
    shots.append(a.snapshot())
    a.snapshot()
    check("overtime, one beep", (shots[-1]["left"], len(rang)), (-5, 1))
    a.on_key("F13")
    shots.append(a.snapshot())
    check("second, name falls back", (a.cur, shots[-1]["name"][:2]), (1, ["T", "NO. 2"]))
    check("first is done", shots[-1]["done"], [True, False, False])
    a.on_key("F15")
    check("back keeps the time", (a.cur, a.snapshot()["left"]), (0, -5))
    a.on_key("F13"); now[0] = 80.0; a.on_key("F13"); now[0] = 92.0; a.on_key("F13")
    shots.append(a.snapshot())
    check("summary", (shots[-1]["state"], shots[-1]["used"], shots[-1]["total"]), ("done", [35, 5, 12], 52))
    a.on_key("F13")
    check("clears", (a.state, a.used), ("ready", [0.0] * 3))
    a.on_key("F13"); a.on_key("F15")
    check("no speaker before the first", a.cur, 0)
    a.on_key("F16")
    check("end", a.state, "ready")
    ten = sample_app([0.0], names=[], people=10, box=999)
    check("bad box", ten.box, 90)
    shots.append(ten.snapshot()); ten.on_key("F13"); shots.append(ten.snapshot())
    for _ in range(10):
        ten.on_key("F13")
    shots.append(ten.snapshot())
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("standup sim: ok")
    return ok
