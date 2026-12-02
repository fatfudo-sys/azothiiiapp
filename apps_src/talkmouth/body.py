"""ROG AZOTH II Talking Mouth -- a face that mouths what you type.

Each letter you type becomes a mouth shape: A, E, I open, O and U round, M B P pressed lips, F V teeth on the lip,
L T D N the tongue, S Z the teeth, W a small round pucker, space a rest and . ? Enter a short pause. The shapes are
played back at a speaking pace (about three a second, faster when it falls behind; at most 16 wait, the oldest
are dropped), so a word is mouthed shortly after you type it. Three faces: smiley, robot and cat. After 30 s
without typing the mouth closes and the face breathes gently.
PRIVACY: typing is never taken: the hook only hands each key code to the app. Letters live in memory only, for the
mouth queue and the current word, and are never saved or written anywhere. The SUBTITLE (off by default) shows the
last few finished words, never a half-typed one; a password-like word (10+ characters without a space mixing
letters, digits, symbols or Shift) is not mouthed and shows as three dots, and so does any finished word of 6+
characters that mixes letters with digits or symbols. The subtitle is cleared after 30 s without typing.
The only thing saved is the chosen face and whether the subtitle is on.
Keys: hold INS (only INS chords and F9-F10 are swallowed, normal typing is untouched):
  INS next face   INS+ENTER subtitle on / off   INS+ESC quit
  Spare keys: F9 next face   F10 subtitle   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, random
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10"}
EVENTS = queue.SimpleQueue()                   # key codes from the hook, read by the main loop
OWN = set(KEYS)

def watch_key(vk):
    """Called by the keyboard hook for every key press: only hands the code on. Never blocks, never swallows."""
    if vk not in OWN:
        EVENTS.put(vk)

FACES = ("SMILEY", "ROBOT", "CAT")
LETTER_S, FAST_S, REST_S, PAUSE_S = 0.32, 0.2, 0.3, 0.7   # seconds per shape; FAST_S when the queue is long
BACKLOG = 8                    # more waiting than this: speak faster
QUEUE_CAP = 16                 # at most this many shapes wait; the oldest are dropped
IDLE_S = 30.0
SECRET_LEN = 10                # a word this long with mixed classes is treated as a password
MIXED_LEN = 6                  # a finished word this long that mixes letters with digits / symbols is not shown
SUB_CHARS = 16                 # subtitle length
DOTS_S = 3.0                   # the dots stay this long after a password-like word ends
HINT_S = 4.0

# ---------------------------------------------------------------- keys -> characters -> mouth shapes
VK_CHAR = {0x20: " ", 0x09: " ", 0x0D: "\n", 0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
           0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'", 0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6E: ".",
           0x6F: "/"}
VK_CHAR.update({0x41 + i: chr(65 + i) for i in range(26)})
VK_CHAR.update({0x30 + i: str(i) for i in range(10)})
VK_CHAR.update({0x60 + i: str(i) for i in range(10)})
SHIFTS = (0x10, 0xA0, 0xA1)
BKSP = 0x08
SEPARATORS = (" ", "\n")

VISEME = {}
for _chars, _v in (("AH", "a"), ("EKGXJ", "e"), ("IY", "i"), ("O", "o"), ("UQ", "u"), ("W", "w"), ("R", "w"),
                   ("MBP", "mbp"), ("FV", "fv"), ("LTDN", "tongue"), ("SZC", "teeth"),
                   ("0", "teeth"), ("1", "w"), ("2", "tongue"), ("3", "tongue"), ("4", "fv"), ("5", "fv"),
                   ("6", "teeth"), ("7", "teeth"), ("8", "e"), ("9", "tongue"),
                   (" ;,-'=`[]\\*+", "rest"), (".!?/\n", "pause")):
    for _c in _chars:
        VISEME[_c] = _v

def classes_of(ch):
    """Letter, digit or symbol; ' and - count as letters (DON'T, WELL-KNOWN are ordinary words)."""
    return "letter" if ch.isalpha() or ch in "'-" else "digit" if ch.isdigit() else "symbol"

class App:
    def __init__(self, events=None, mono=time.monotonic, rng=None, persist=True):
        self.events = EVENTS if events is None else events
        self.mono, self.rng, self.persist = mono, rng or random.Random(), persist
        d = {"face": 0, "subtitle": False}                # the only things ever saved
        self.s = load_settings(d) if persist else dict(d)
        self.s["face"] %= len(FACES)
        now = mono()
        self.q = collections.deque()                       # (shape, seconds, word number)
        self.shape, self.until = "rest", now
        self.word, self.wid, self.classes, self.shift = "", 0, set(), False
        self.secret, self.dots_until = False, -1e9
        self.words = collections.deque(maxlen=8)          # finished words for the subtitle (None = hidden)
        self.last_key = now - IDLE_S
        self.next_blink, self.blink_until = now + self.rng.uniform(3, 6), -1e9
        self.hint_until, self.note = now + 8, ""
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["face"] = (self.s["face"] + 1) % len(FACES)
            self.note = FACES[self.s["face"]]
        elif key == "F10":
            self.s["subtitle"] = not self.s["subtitle"]
            self.note = "SUBTITLE " + ("ON" if self.s["subtitle"] else "OFF")
        if self.persist:
            save_settings(self.s)
        self.hint_until = self.mono() + HINT_S
    # ---- typing
    def _queue(self, shape, secs):
        if len(self.q) >= QUEUE_CAP:
            self.q.popleft()
        self.q.append((shape, secs, self.wid))
    def _end_word(self, now):
        w = self.word
        if w:
            cls = set(classes_of(c) for c in w)
            mixed = "letter" in cls and len(cls) > 1
            hidden = self.secret or (len(w) >= MIXED_LEN and mixed)
            self.words.append(None if hidden else w)
            if self.secret:
                self.dots_until = now + DOTS_S
        self.word, self.classes, self.secret, self.shift = "", set(), False, False
        self.wid += 1
    def press(self, vk, now):
        """One key press seen by the hook. Letters are kept only in memory, for the queue and the current word."""
        self.last_key = now
        if vk in SHIFTS:
            self.shift = True
            return
        if vk == BKSP:
            if self.word:
                self.word = self.word[:-1]
                if self.q and self.q[-1][2] == self.wid and not self.secret:
                    self.q.pop()
            return
        ch = VK_CHAR.get(vk)
        if ch is None:
            return
        if ch in SEPARATORS:
            self._end_word(now)
            self._queue(VISEME[ch], PAUSE_S if VISEME[ch] == "pause" else REST_S)
            return
        if self.shift and self.word:
            self.classes.add("upper")
        self.shift = False
        self.classes.add(classes_of(ch))
        self.word = (self.word + ch)[-40:]
        if not self.secret and len(self.word) >= SECRET_LEN and len(self.classes) >= 2:
            self.secret = True                              # looks like a password: stop mouthing it at once
            self.q = collections.deque(i for i in self.q if i[2] != self.wid)
            if self.shape != "rest":
                self.shape = "mbp"
        if self.secret:
            return
        v = VISEME[ch]
        self._queue(v, PAUSE_S if v == "pause" else REST_S if v == "rest" else LETTER_S)
    def update(self, now):
        while True:
            try:
                self.press(self.events.get_nowait(), now)
            except queue.Empty:
                break
        if now >= self.until:
            if self.q:
                shape, secs, _ = self.q.popleft()
                if len(self.q) > BACKLOG and secs == LETTER_S:
                    secs = FAST_S
                self.shape, self.until = shape, now + secs
            else:
                self.shape = "mbp" if self.secret else "rest"
        if now - self.last_key >= IDLE_S and not self.q:
            self.words.clear()                              # nothing typed lingers on screen
            if self.word:
                self._end_word(now)
                self.words.clear()
        if now >= self.next_blink:
            self.blink_until, self.next_blink = now + 0.6, now + self.rng.uniform(3.0, 6.0)
    def subtitle(self):
        """The finished words, newest last, as tokens: a string, or None for a hidden word (drawn as dots)."""
        out, n = [], 0
        for w in reversed(self.words):
            if n >= SUB_CHARS:
                break
            if w is not None and n + len(w) > SUB_CHARS:
                w = w[len(w) - (SUB_CHARS - n):]
            out.append(w)
            n += 4 if w is None else len(w) + 1
        return list(reversed(out))
    def snapshot(self):
        now = self.mono()
        self.update(now)
        idle = now - self.last_key >= IDLE_S and not self.q
        eyes = "sleepy" if idle else "blink" if now < self.blink_until else "open"
        hint = now < self.hint_until
        dots = self.secret or now < self.dots_until
        return dict(face=self.s["face"], shape="rest" if idle else self.shape, eyes=eyes,
                    dy=int(now / 2) % 2 if idle else 0, idle=idle, dots=dots,
                    sub=self.subtitle() if self.s["subtitle"] and not dots else [], subtitle=self.s["subtitle"],
                    hint=(1 + int(now / 2.5) % 2) if hint else 0, note=self.note if hint else "")

# ---------------------------------------------------------------- drawing
def _sd_ellipse(px, py, cx, cy, rx, ry):
    dx, dy = (px - cx) / rx, (py - cy) / ry
    g = 2.0 * ((dx / rx) ** 2 + (dy / ry) ** 2) ** 0.5
    return (dx * dx + dy * dy - 1.0) / max(g, 1e-6)

def blob(cv, cx, cy, rx, ry, col, clip=None):
    """A smooth filled ellipse, optionally clipped to another ellipse (cx, cy, rx, ry)."""
    for y in range(int(cy - ry - 1), int(cy + ry + 2)):
        for x in range(max(X0, int(cx - rx - 1)), min(X1 + 1, int(cx + rx + 2))):
            px, py = x + 0.5, y + 0.5
            a = _cov(-_sd_ellipse(px, py, cx, cy, rx, ry))
            if a > 0 and clip:
                a = min(a, _cov(-_sd_ellipse(px, py, *clip)))
            if a > 0:
                cv.blend(x, y, col, a)

# the mouth shapes: half width, half height of the opening, teeth (top, bottom), tongue, lip thickness
SHAPES = {
    "a": (13, 9, (3, 0), "low", 2.0), "e": (15, 6, (3, 2), "", 2.0), "i": (15, 4, (2, 2), "", 2.0),
    "o": (8, 8, (0, 0), "", 3.0), "u": (6, 5.5, (0, 0), "", 3.4), "w": (4.5, 4, (0, 0), "", 3.6),
    "tongue": (11, 6, (2, 0), "up", 2.0), "teeth": (14, 3.5, (2, 2), "", 2.0), "fv": (13, 4.5, (3, 0), "", 2.0),
}
PALETTES = (
    dict(ring=SYS_YELLOW, lip=(255, 120, 90), inside=(70, 16, 28), teeth=(240, 240, 240), tongue=(255, 105, 130),
         eye=LABEL),
    dict(ring=GRAY1, lip=SYS_CYAN, inside=(6, 20, 28), teeth=(150, 220, 240), tongue=(40, 120, 150), eye=SYS_CYAN),
    dict(ring=SYS_ORANGE, lip=(255, 140, 160), inside=(70, 16, 28), teeth=(240, 240, 240), tongue=(255, 105, 130),
         eye=SYS_GREEN),
)

def draw_mouth(cv, shape, cx, cy, pal):
    lip = pal["lip"]
    if shape in ("rest", "pause"):
        cv.polyline(_arc(cx, cy - 3, 13, 4, 20, 160, 10), 2.4, lip)
        return
    if shape == "mbp":                                       # lips pressed together, a little rolled in
        cv.polyline([(cx - 13, cy), (cx + 13, cy)], 3.2, lip)
        cv.polyline([(cx - 9, cy - 2.5), (cx + 9, cy - 2.5)], 1.2, lip, 0.5)
        cv.polyline([(cx - 9, cy + 2.5), (cx + 9, cy + 2.5)], 1.2, lip, 0.5)
        return
    rx, ry, (tt, tb), tongue, lt = SHAPES[shape]
    rx, ry = rx * 1.15, ry * 1.15
    blob(cv, cx, cy, rx + lt, ry + lt, lip)
    blob(cv, cx, cy, rx, ry, pal["inside"])
    inner = (cx, cy, rx, ry)
    if tongue == "low":
        blob(cv, cx, cy + ry * 0.75, rx * 0.6, ry * 0.5, pal["tongue"], inner)
    elif tongue == "up":
        blob(cv, cx, cy + ry * 0.5, rx * 0.65, ry * 0.75, pal["tongue"], inner)
        blob(cv, cx, cy - ry * 0.25, 3.0, 3.2, pal["tongue"], inner)       # the tip, up behind the teeth
    if tt:
        blob(cv, cx, cy - ry - 2 + tt, rx * 0.85, tt + 1.5, pal["teeth"], inner)
    if tb:
        blob(cv, cx, cy + ry + 2 - tb, rx * 0.8, tb + 1.5, pal["teeth"], inner)
    if shape == "fv":                                         # the lower lip tucked up under the top teeth
        cv.polyline([(cx - rx + 2, cy + 1.5), (cx, cy + 2.5), (cx + rx - 2, cy + 1.5)], 3.0, lip)

def draw_eyes(cv, s, cx, cy, pal, face):
    for side in (-1, 1):
        ex = cx + side * 13
        if s["eyes"] == "open":
            if face == 1:
                cv.rrect(ex - 4, cy - 4, 8, 8, 2, pal["eye"])
            elif face == 2:
                blob(cv, ex, cy, 4.5, 5.5, pal["eye"])
                blob(cv, ex, cy, 1.3, 4.5, BLACK)
            else:
                cv.dot(ex, cy, 4.2, pal["eye"])
                cv.dot(ex - 1.3, cy - 1.5, 1.3, BLACK)
        elif s["eyes"] == "blink":
            cv.polyline([(ex - 5, cy + 1), (ex + 5, cy + 1)], 2.0, pal["eye"])
        else:                                                 # sleepy: soft closed curves
            cv.polyline(_arc(ex, cy, 5, 2.5, 15, 165, 8), 2.0, pal["eye"])

def draw_face(cv, s):
    face, pal = s["face"], PALETTES[s["face"]]
    cx, cy = CX, 39 + s["dy"]
    if face == 1:                                            # robot: a rounded box with an antenna
        cv.rframe(48, cy - 31, 64, 62, 10, pal["ring"], 2.0)
        cv.polyline([(cx, cy - 31), (cx, cy - 34)], 2.0, pal["ring"])
        cv.dot(cx, cy - 35, 2.2, pal["lip"])
        cv.rrect(57, cy + 3, 46, 26, 7, GRAY6)
        cv.dot(51, cy + 1, 1.5, GRAY2); cv.dot(108, cy + 1, 1.5, GRAY2)
    else:
        cv.ring(cx, cy, 32, 2.5, pal["ring"])
        if face == 2:                                        # cat: ears, nose and whiskers
            for side in (-1, 1):
                cv.polyline([(cx + side * 17, cy - 27), (cx + side * 25, cy - 38), (cx + side * 29, cy - 19)],
                            2.5, pal["ring"])
                for dy, tilt in ((6, -3), (10, 1)):
                    cv.polyline([(cx + side * 24, cy + dy), (cx + side * 42, cy + dy + tilt)], 1.2, GRAY1)
            cv.polyline([(cx - 3, cy - 1), (cx + 3, cy - 1), (cx, cy + 2), (cx - 3, cy - 1)], 1.6, pal["lip"])
    draw_eyes(cv, s, cx, cy - 9, pal, face)
    draw_mouth(cv, s["shape"], cx, cy + 15, pal)

def draw_dots(cv, y):
    for i in (-1, 0, 1):
        cv.dot(CX + i * 7, y, 1.8, LABEL2)

def draw_subtitle(cv, tokens, y):
    """The finished words, centred; a hidden word as three dots."""
    widths = [smooth_width(t, 7, 0.15) if t is not None else 14 for t in tokens]
    gap = 4
    total = sum(widths) + gap * max(0, len(tokens) - 1)
    x = CX - total / 2.0
    for t, w in zip(tokens, widths):
        if t is None:
            for i in range(3):
                cv.dot(x + 2 + i * 5, y + 5, 1.3, LABEL2)
        else:
            draw_smooth(cv, t, x, y, 7, LABEL, 0.15)
        x += w + gap

def render(s):
    cv = Canvas()
    draw_face(cv, s)
    if s["hint"]:
        text = s["note"] if s["note"] else ("INS NEXT FACE", "INS+ENTER SUBTITLE")[s["hint"] - 1]
        footer(cv, text, LABEL if s["note"] else GRAY1)
    elif s["dots"]:
        draw_dots(cv, 80)
    elif s["sub"]:
        draw_subtitle(cv, s["sub"], 77)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class Feed:
    """A stand-in for the hook's queue."""
    def __init__(self): self.q = []
    def put(self, vk): self.q.append(vk)
    def get_nowait(self):
        if not self.q:
            raise queue.Empty
        return self.q.pop(0)

def typed(f, text):
    for ch in text:
        if ch == "\b":
            f.put(BKSP)
        elif ch == "^":
            f.put(0x10)
        else:
            f.put(next(vk for vk, c in VK_CHAR.items() if c == ch))

def previews():
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(2), persist=False)
    a.next_blink = 1e9
    typed(f, "HELLO "); c.t += 0.1; a.snapshot()
    one = a.snapshot()                                      # the H: wide open
    b = App(f, c, random.Random(2), persist=False)
    b.next_blink, b.s["face"], b.s["subtitle"] = 1e9, 2, True
    typed(f, "NICE TO SEE YOU "); c.t += 0.1; b.snapshot()
    while b.q:
        c.t += 0.35; b.snapshot()
    typed(f, "WOW"); c.t += 0.1; b.snapshot(); c.t += 0.35; b.snapshot(); c.t += 0.35
    b.hint_until = 0
    two = b.snapshot()                                      # O, with the subtitle
    d = App(f, c, random.Random(2), persist=False)
    d.s["face"], d.next_blink = 1, 1e9
    typed(f, "MAP"); c.t += 0.1; d.snapshot(); c.t += 0.4
    d.hint_until = 0
    three = d.snapshot()                                    # the A of MAP on the robot
    return [("1_smiley.png", one), ("2_cat.png", two), ("3_robot.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the table: every letter, digit, space and punctuation key has a shape
    every = [chr(65 + i) for i in range(26)] + [str(i) for i in range(10)] + list(" ;,-'=`[]\\*+.!?/\n")
    check("table complete", [ch for ch in every if VISEME.get(ch) not in
                             ("a", "e", "i", "o", "u", "w", "mbp", "fv", "tongue", "teeth", "rest", "pause")], [])
    check("every key has a shape", [hex(v) for v, ch in VK_CHAR.items() if ch not in VISEME], [])
    check("groups", [VISEME[c] for c in "AEIOUMBPFVLTDNSZW "],
          ["a", "e", "i", "o", "u", "mbp", "mbp", "mbp", "fv", "fv", "tongue", "tongue", "tongue", "tongue",
           "teeth", "teeth", "w", "rest"])
    check("open shapes drawable", sorted(set(VISEME.values()) - {"rest", "pause", "mbp"} - set(SHAPES)), [])
    # pacing: letters play in order, one after another
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(1), persist=False)
    a.next_blink = 1e9
    def run(secs):
        end = c.t + secs
        while c.t < end - 1e-9:
            c.t = min(end, c.t + 0.05); a.snapshot()
        return a.snapshot()
    typed(f, "MOO "); c.t += 0.01
    s = a.snapshot()
    check("first letter at once", s["shape"], "mbp")
    check("holds for a beat", run(0.25)["shape"], "mbp")
    check("next letter", run(0.1)["shape"], "o")
    check("back to rest", (run(1.5)["shape"], len(a.q)), ("rest", 0))
    typed(f, "A. "); run(0.01)
    check("pause after a full stop", run(LETTER_S + 0.05)["shape"], "pause")
    check("a pause lasts longer", run(REST_S)["shape"], "pause")
    run(2)
    # queue cap and catching up
    typed(f, "ABCDEFGHIJKLMNOPQRSTUVWXY"); c.t += 0.01
    a.snapshot()
    check("queue cap", len(a.q), QUEUE_CAP - 1)
    check("oldest dropped", a.shape, VISEME["J"])
    check("speaks faster when behind", round(a.until - c.t, 2), FAST_S)
    run(8)
    check("caught up", (len(a.q), a.shape), (0, "rest"))
    # backspace takes back a letter not yet spoken
    typed(f, " "); run(1)
    typed(f, "BAD\b"); c.t += 0.01; a.snapshot()
    check("backspace", ([i[0] for i in a.q], a.word), (["a"], "BA"))
    # subtitle: off by default, finished words only
    check("subtitle off", a.snapshot()["sub"], [])
    a.on_key("F10")
    check("subtitle on", a.s["subtitle"], True)
    a.words.clear()
    typed(f, "D DAY "); c.t += 0.01
    check("finished words", a.snapshot()["sub"], ["BAD", "DAY"])
    typed(f, "HALF"); c.t += 0.01
    check("a half-typed word is not shown", a.snapshot()["sub"], ["BAD", "DAY"])
    typed(f, " "); run(5)
    typed(f, "SUPERCALIFRAG "); c.t += 0.01
    check("subtitle keeps the last letters", a.snapshot()["sub"], ["LF", "SUPERCALIFRAG"])
    # password-like bursts
    run(10)
    typed(f, "ABCDE12345"); c.t += 0.01; s = a.snapshot()
    check("password: dots", (s["dots"], s["sub"]), (True, []))
    check("password: nothing mouthed", ([i for i in a.q if i[2] == a.wid], s["shape"]), ([], "mbp"))
    typed(f, "XYZ"); c.t += 0.01; a.snapshot()
    check("password: no more queued", len(a.q), 0)
    typed(f, "\n"); c.t += 0.5; s = a.snapshot()
    check("dots stay a moment", (s["dots"], list(a.words)[-1]), (True, None))
    c.t += DOTS_S; s = a.snapshot()
    check("then the subtitle hides the word", (s["dots"], s["sub"][-1]), (False, None))
    typed(f, "^PASSWORDXYZ "); c.t += 0.01
    check("capital first letter alone is not mixed", a.snapshot()["sub"][-1], "PASSWORDXYZ")
    typed(f, "PASS^WORDXYZ"); c.t += 0.01; a.snapshot()
    check("shift inside a long word", a.secret, True)
    typed(f, " AB12CD "); c.t += 0.01; s = a.snapshot()
    check("short mixed word mouthed", a.secret, False)
    c.t += DOTS_S + 0.1
    check("but a 6+ mixed finished word is hidden", a.snapshot()["sub"][-1], None)
    typed(f, "R2D2 "); c.t += 0.01
    check("short code names are fine", a.snapshot()["sub"][-1], "R2D2")
    typed(f, "NINE12345 "); c.t += 0.01
    check("9 mixed: mouthed but not shown", (a.secret, a.snapshot()["sub"][-1]), (False, None))
    # idle: closed mouth, breathing, subtitle cleared
    s = run(IDLE_S + 10)
    check("idle", (s["idle"], s["shape"], s["eyes"], s["sub"]), (True, "rest", "sleepy", []))
    c.t += 2
    check("breathing", a.snapshot()["dy"] != s["dy"], True)
    typed(f, "HI"); c.t += 0.01; s = a.snapshot()
    check("wakes", (s["idle"], s["shape"]), (False, "a"))
    # faces
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    check("faces wrap", a.s["face"], 0)
    a.on_key("F10")
    check("subtitle toggles", (a.s["subtitle"], a.snapshot()["note"]), (False, "SUBTITLE OFF"))
    check("own keys are not watched", (watch_key(0x78), EVENTS.qsize()), (None, 0))
    for face in range(len(FACES)):
        for shape in set(VISEME.values()):
            for eyes in ("open", "blink", "sleepy"):
                render(dict(face=face, shape=shape, eyes=eyes, dy=1, idle=False, dots=False,
                            sub=["HELLO", None, "WORLD"], subtitle=True, hint=False, note=""))
    for _, sn in previews():
        render(sn)
    print("talkmouth sim:", "ok" if ok else "FAILED")
    return ok
