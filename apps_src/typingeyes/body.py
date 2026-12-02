"""ROG AZOTH II Watching Eyes -- a pair of big cartoon eyes that look toward where you are typing.

Every key press turns the pupils toward that key's place on a standard ANSI / 75 % layout (left keys: look left,
the function row: look up, the space bar: look down; the number pad sits far right). They glide there over a frame or
two, blink now and then and drift back to you after a few quiet seconds. Fast typing makes them widen, a burst of
Backspace makes them squint, Enter makes them glance down to the right. After 40 s without typing they grow sleepy,
at 60 s they close; the next key wakes them with a surprised look. Four styles (round, cat, robot, sleepy) and six
colours, saved.
PRIVACY: typing is never taken and never recorded. The hook only hands each key code to the app, which turns it into
a direction and a few counters in memory (keys in the last two seconds, recent Backspaces); no key, letter or text is
kept, shown or written anywhere. The only thing saved is the chosen style and colour.
Keys: hold INS (only INS chords and F9-F11 are swallowed, normal typing is untouched):
  INS next eye style   INS+RIGHT next colour   INS+LEFT previous colour   INS+ESC quit
  Spare keys: F9 next style   F10 next colour   F11 previous colour   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": None, "INS+BACKSPACE": None}
EVENTS = queue.SimpleQueue()                   # key codes from the hook, read by the main loop; nothing else kept
OWN = set(KEYS)

def watch_key(vk):
    """Called by the keyboard hook for every key press: only hands the code on. Never blocks, never swallows."""
    if vk not in OWN:
        EVENTS.put(vk)

STYLES = ("ROUND", "CAT", "ROBOT", "SLEEPY")
COLOURS = (("BLUE", SYS_BLUE), ("GREEN", SYS_GREEN), ("AMBER", SYS_ORANGE), ("PURPLE", SYS_PURPLE),
           ("PINK", SYS_PINK), ("TEAL", SYS_TEAL))
SLEEPY_S, SLEEP_S = 40.0, 60.0     # idle seconds until the lids droop / the eyes close
SURPRISE_S = 2.5                   # surprised look after waking up
CENTRE_S = 5.0                     # quiet this long: look back at the person
GLANCE_S = 1.6                     # Enter: the down-right glance lasts this long
FAST_KEYS, FAST_WINDOW = 9, 2.0    # this many keys in the window = fast typing (about 50 words a minute)
BKSP_KEYS, BKSP_WINDOW, SQUINT_S = 3, 1.5, 2.5
BLINK_S = 0.6                      # long enough to be seen at ~1.8 frames a second
MOVE_S = 0.9                       # the pupils travel to a new key over two frames
HINT_S = 4.0

# ---------------------------------------------------------------- where each key sits (key units: x across, y rows)
def _layout():
    pos = {0x1B: (0.5, 0)}
    for i in range(12):                                            # F1-F12 in blocks of four
        pos[0x70 + i] = (1.75 + i + (i // 4) * 0.25, 0)
    pos.update({0x2C: (14.5, 0), 0x2E: (15.5, 0), 0x13: (14.5, 0), 0x91: (14.5, 0)})
    row1 = [0xC0, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x30, 0xBD, 0xBB]
    for i, vk in enumerate(row1):
        pos[vk] = (0.5 + i, 1)
    pos.update({0x08: (14.0, 1), 0x24: (15.5, 1)})
    pos[0x09] = (0.75, 2)
    for i, vk in enumerate([0x51, 0x57, 0x45, 0x52, 0x54, 0x59, 0x55, 0x49, 0x4F, 0x50, 0xDB, 0xDD]):
        pos[vk] = (2.0 + i, 2)
    pos.update({0xDC: (14.25, 2), 0x21: (15.5, 2)})
    pos[0x14] = (0.875, 3)
    for i, vk in enumerate([0x41, 0x53, 0x44, 0x46, 0x47, 0x48, 0x4A, 0x4B, 0x4C, 0xBA, 0xDE]):
        pos[vk] = (2.25 + i, 3)
    pos.update({0x0D: (13.875, 3), 0x22: (15.5, 3), 0x23: (15.5, 3)})
    pos.update({0x10: (1.125, 4), 0xA0: (1.125, 4), 0xA1: (13.1, 4), 0x26: (14.5, 4)})
    for i, vk in enumerate([0x5A, 0x58, 0x43, 0x56, 0x42, 0x4E, 0x4D, 0xBC, 0xBE, 0xBF]):
        pos[vk] = (2.75 + i, 4)
    pos.update({0x11: (0.625, 5), 0xA2: (0.625, 5), 0x5B: (1.875, 5), 0x12: (3.125, 5), 0xA4: (3.125, 5),
                0x20: (6.875, 5), 0xA5: (10.5, 5), 0x5C: (11.5, 5), 0x5D: (11.5, 5), 0xA3: (12.5, 5),
                0x25: (13.5, 5), 0x28: (14.5, 5), 0x27: (15.5, 5)})
    # the number pad is not on a 75 % board: it sits to the right of it, so the eyes look hard right
    pos.update({0x90: (16.5, 1), 0x6F: (17.5, 1), 0x6A: (18.5, 1), 0x6D: (19.5, 1), 0x6B: (19.5, 2.5),
                0x67: (16.5, 2), 0x68: (17.5, 2), 0x69: (18.5, 2), 0x64: (16.5, 3), 0x65: (17.5, 3), 0x66: (18.5, 3),
                0x61: (16.5, 4), 0x62: (17.5, 4), 0x63: (18.5, 4), 0x60: (17.0, 5), 0x6E: (18.5, 5), 0x6C: (19.5, 4.5)})
    return pos
KEY_POS = _layout()
MID_X, HALF_X, MID_Y, HALF_Y = 7.75, 7.75, 2.5, 2.5

def direction(vk):
    """(dx, dy) in -1..1 toward the key: -1 far left / top row, +1 far right / bottom row. None for unknown keys."""
    p = KEY_POS.get(vk)
    if p is None:
        return None
    return (max(-1.0, min(1.0, (p[0] - MID_X) / HALF_X)), max(-1.0, min(1.0, (p[1] - MID_Y) / HALF_Y)))

def ease(k):
    """0..1 -> 0..1, quick start, soft landing."""
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) * (1 - k)

class App:
    def __init__(self, events=None, mono=time.monotonic, rng=None, persist=True):
        self.events = EVENTS if events is None else events
        self.mono, self.rng, self.persist = mono, rng or random.Random(), persist
        d = {"style": 0, "colour": 0}
        self.s = load_settings(d) if persist else dict(d)
        self.s["style"] %= len(STYLES)
        self.s["colour"] %= len(COLOURS)
        now = mono()
        self.last_key, self.woke_at, self.asleep = now, -1e9, False
        self.recent, self.bksp = [], []                     # times only: how fast, how many Backspaces
        self.squint_until, self.glance_until = -1e9, -1e9
        self.gaze_from = self.gaze_to = (0.0, 0.0)
        self.move_at = -1e9
        self.next_blink, self.blink_until = now + self.rng.uniform(3, 7), -1e9
        self.hint_until, self.note = now + 8, ""
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["style"] = (self.s["style"] + 1) % len(STYLES)
            self.note = STYLES[self.s["style"]]
        elif key in ("F10", "F11"):
            self.s["colour"] = (self.s["colour"] + (1 if key == "F10" else -1)) % len(COLOURS)
            self.note = COLOURS[self.s["colour"]][0]
        if self.persist:
            save_settings(self.s)
        self.hint_until = self.mono() + HINT_S
    def gaze(self, now):
        k = ease((now - self.move_at) / MOVE_S)
        k = 1.0 if k > 0.97 else round(k * 2) / 2.0             # two steps: halfway, there
        return tuple(a + (b - a) * k for a, b in zip(self.gaze_from, self.gaze_to))
    def look(self, target, now):
        if target != self.gaze_to:
            self.gaze_from, self.gaze_to, self.move_at = self.gaze(now), target, now
    def press(self, vk, now):
        """One key press seen by the hook: only its direction and the time are used."""
        if self.asleep or now - self.last_key >= SLEEP_S:
            self.asleep, self.woke_at = False, now
        self.last_key = now
        self.recent = [t for t in self.recent if now - t < FAST_WINDOW] + [now]
        if vk == 0x08:
            self.bksp = [t for t in self.bksp if now - t < BKSP_WINDOW] + [now]
            if len(self.bksp) >= BKSP_KEYS:
                self.squint_until = now + SQUINT_S
        if vk == 0x0D:
            self.glance_until = now + GLANCE_S
            self.look((0.95, 0.95), now)
            return
        d = direction(vk)
        if d is not None:
            self.look(d, now)
    def update(self, now):
        while True:
            try:
                self.press(self.events.get_nowait(), now)
            except queue.Empty:
                break
        idle = now - self.last_key
        if idle >= SLEEP_S:
            self.asleep = True
        if idle >= CENTRE_S and now >= self.glance_until:
            self.look((0.0, 0.0), now)
        if now >= self.next_blink:
            self.blink_until = now + BLINK_S
            self.next_blink = now + self.rng.uniform(3.0, 7.0)
    def mood(self, now):
        idle = now - self.last_key
        if self.asleep:
            return "asleep"
        if now - self.woke_at < SURPRISE_S:
            return "surprised"
        if now < self.blink_until:
            return "blink"
        if now < self.squint_until:
            return "squint"
        if len([t for t in self.recent if now - t < FAST_WINDOW]) >= FAST_KEYS:
            return "wide"
        if idle >= SLEEPY_S:
            return "drowsy"
        return "normal"
    def snapshot(self):
        now = self.mono()
        self.update(now)
        m = self.mood(now)
        gx, gy = self.gaze(now)
        drowse = 0
        if m == "drowsy":
            drowse = min(5, 1 + int((now - self.last_key - SLEEPY_S) / (SLEEP_S - SLEEPY_S) * 5))
        hint = now < self.hint_until
        return dict(style=self.s["style"], colour=self.s["colour"], mood=m, gx=int(round(gx * 10)),
                    gy=int(round(gy * 10)), drowse=drowse, zz=int(now / 1.5) % 3 if m == "asleep" else 0,
                    hint=hint, note=self.note if hint else "")

# ---------------------------------------------------------------- drawing
def _sd_ellipse(px, py, cx, cy, rx, ry):
    """Approximate signed distance to an ellipse (negative inside)."""
    dx, dy = (px - cx) / rx, (py - cy) / ry
    f = dx * dx + dy * dy
    g = 2.0 * ((dx / rx) ** 2 + (dy / ry) ** 2) ** 0.5
    return (f - 1.0) / max(g, 1e-6)

def _sd_rrect(px, py, cx, cy, hw, hh, r):
    qx, qy = abs(px - cx) - hw + r, abs(py - cy) - hh + r
    return (max(qx, 0.0) ** 2 + max(qy, 0.0) ** 2) ** 0.5 + min(max(qx, qy), 0.0) - r

class Eye:
    """One eye's outline and lids, as a coverage function: what is drawn inside it is clipped to the open part."""
    def __init__(self, cx, cy, rx, ry, top, bot, slope, square):
        self.cx, self.cy, self.rx, self.ry, self.square = cx, cy, rx, ry, square
        self.top, self.bot, self.slope = top, bot, slope           # lid lines: y at the eye's centre column
    def shape(self, x, y):
        if self.square:
            return _sd_rrect(x, y, self.cx, self.cy, self.rx, self.ry, 8)
        return _sd_ellipse(x, y, self.cx, self.cy, self.rx, self.ry)
    def cover(self, x, y):
        lid = min(y - (self.top + self.slope * (x - self.cx)), self.bot - y)
        return min(_cov(-self.shape(x, y)), _cov(lid))
    def box(self):
        return (int(self.cx - self.rx - 1), int(self.cy - self.ry - 1), int(self.cx + self.rx + 2),
                int(self.cy + self.ry + 2))

def fill(cv, eye, col, sd):
    """Paint col where the signed-distance function sd is inside, clipped to the open eye."""
    x0, y0, x1, y1 = eye.box()
    for y in range(max(0, y0), min(H, y1)):
        for x in range(max(X0, x0), min(X1 + 1, x1)):
            px, py = x + 0.5, y + 0.5
            a = eye.cover(px, py)
            if a > 0:
                a = min(a, _cov(-sd(px, py)))
                if a > 0:
                    cv.blend(x, y, col, a)

def draw_eye(cv, s, cx, side):
    style, col = s["style"], COLOURS[s["colour"]][1]
    m = s["mood"]
    cy, rx, ry = 42, 20, 26
    if style == 2:
        rx, ry = 20, 22
    if m in ("wide", "surprised"):
        rx, ry = rx + 1, ry + (3 if m == "surprised" else 2)
    gx, gy = s["gx"] / 10.0, s["gy"] / 10.0
    n = (gx * gx + gy * gy) ** 0.5
    if n > 1:                                                     # corners: stay inside the round eye
        gx, gy = gx / n, gy / n
    if m in ("asleep", "blink"):                                   # a closed eye: one soft curve
        bend = 5 if m == "asleep" else 2
        if style == 2:
            cv.rframe(int(cx - rx), int(cy - ry), int(2 * rx), int(2 * ry), 8, tuple(v // 3 for v in col), 1.5)
        cv.polyline(_arc(cx, cy + 2, rx - 2, bend, 10, 170, 12), 2.2, col if style == 2 else LABEL)
        if m == "blink" and style != 2:
            cv.polyline(_arc(cx, cy + 2, rx - 2, bend, 10, 170, 12), 1.0, GRAY2)
        return
    top_open, bot_open, slope = 1.0, 1.0, 0.0
    if style == 3:
        top_open, slope = 0.55, -0.12 * side
    if m == "squint":
        top_open, bot_open, slope = 0.6, 0.66, 0.18 * side
    elif m == "drowsy":
        top_open = min(top_open, 1.0 - 0.11 * s["drowse"])
        slope = -0.1 * side
    elif m == "surprised":
        top_open, slope = 1.0, 0.0
    elif m == "wide" and style == 3:
        top_open = 0.8
    top = cy - ry * (2 * top_open - 1)
    bot = cy + ry * (2 * bot_open - 1)
    eye = Eye(cx, cy, rx, ry, top, bot, slope, style == 2)
    # whites (or the cat's coloured iris, or the robot's dark screen)
    white = (236, 236, 240) if style in (0, 3) else tuple(int(v * 0.8) for v in col) if style == 1 else GRAY6
    fill(cv, eye, white, eye.shape)
    mx, my = rx - 9, ry - 11
    if style == 2:
        mx, my = rx - 8, ry - 8
    elif style == 1:
        my = ry - 14                                              # the long slit needs more room up and down
    px, py = cx + gx * mx, cy + gy * my
    lo, hi = top + 4 + slope * (px - cx), bot - 4
    if (top > cy - ry + 1 or bot < cy + ry - 1) and lo < hi:     # lids lowered: keep the pupil in the opening
        py = min(max(py, lo), hi)
    small = m in ("wide", "surprised")
    if style == 1:                                                # cat: a slit pupil, round when surprised
        prx, pry = (5.0, 7.0) if m == "surprised" else (2.6, 13.0)
        fill(cv, eye, BLACK, lambda x, y: _sd_ellipse(x, y, px, py, prx, pry))
        fill(cv, eye, (255, 255, 255), lambda x, y: (((x - px - 3) ** 2 + (y - py + 6) ** 2) ** 0.5 - 1.6))
    elif style == 2:                                              # robot: a square light
        half = 4 if small else 6
        fill(cv, eye, col, lambda x, y: _sd_rrect(x, y, px, py, half, half, 2))
        fill(cv, eye, (255, 255, 255), lambda x, y: _sd_rrect(x, y, px - half / 2.0, py - half / 2.0, 1.2, 1.2, 0.6))
    else:                                                         # round and sleepy: iris, pupil, sparkle
        ir = 7.0 if small else 9.0
        fill(cv, eye, col, lambda x, y: ((x - px) ** 2 + (y - py) ** 2) ** 0.5 - ir)
        fill(cv, eye, BLACK, lambda x, y: ((x - px) ** 2 + (y - py) ** 2) ** 0.5 - ir * 0.5)
        fill(cv, eye, (255, 255, 255), lambda x, y: ((x - px + 3) ** 2 + (y - py + 3) ** 2) ** 0.5 - 2.0)
    if style == 2:
        cv.rframe(int(cx - rx), int(cy - ry), int(2 * rx), int(2 * ry), 8, col, 1.5)
    # the lid edge, so a half-open eye reads as a lid and not as a cut-off eye
    if top > cy - ry + 1:
        pts = [(x, top + slope * (x - cx)) for x in (cx - rx + 2, cx, cx + rx - 2)]
        pts = [(x, y) for x, y in pts if eye.shape(x, y + 1) < 0]
        if len(pts) > 1:
            cv.polyline(pts, 2.0, col if style == 2 else (190, 190, 196))
    if m in ("surprised", "wide", "squint"):
        by = cy - ry - 5 if m != "squint" else top - 9
        lift = 4 if m == "surprised" else 2
        tilt = 3 * side if m == "squint" else 0
        cv.polyline([(cx - 11, by + tilt), (cx, by - lift), (cx + 11, by - tilt)], 2.2, LABEL2)

def render(s):
    cv = Canvas()
    draw_eye(cv, s, 55, -1)
    draw_eye(cv, s, 105, 1)
    if s["mood"] == "asleep":
        col = COLOURS[s["colour"]][1]
        for i in range(s["zz"] + 1):
            draw_smooth(cv, "Z", 114 + i * 7, 9 - i * 3, 7 + i, col, 0.17)
    if s["hint"]:
        text = s["note"] if s["note"] else "INS STYLE  INS+> COLOR"
        footer(cv, text, LABEL if s["note"] else GRAY1)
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

def previews():
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(1), persist=False)
    a.next_blink = 1e9
    f.put(0x51); c.t += 0.2; a.snapshot(); c.t += 2
    one = a.snapshot()
    b = App(f, c, random.Random(1), persist=False)
    b.next_blink, b.hint_until = 1e9, 0
    b.s.update(style=1, colour=1)
    f.put(0x27); c.t += 0.1; b.snapshot(); c.t += 1.5
    two = b.snapshot()
    d = App(f, c, random.Random(1), persist=False)
    d.next_blink, d.hint_until = 1e9, 0
    d.s.update(style=2, colour=5)
    c.t += 61
    three = d.snapshot()
    return [("1_round.png", one), ("2_cat.png", two), ("3_asleep.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # every key that types or moves has a place
    need = list(range(0x41, 0x5B)) + list(range(0x30, 0x3A)) + list(range(0x60, 0x70)) + \
        [0xBA, 0xBB, 0xBC, 0xBD, 0xBE, 0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE, 0x25, 0x26, 0x27, 0x28, 0x20, 0x0D, 0x08,
         0x09, 0x1B, 0x14, 0x10, 0x11, 0x12] + list(range(0x70, 0x7C))
    check("every key mapped", [hex(v) for v in need if direction(v) is None], [])
    for v in need:
        dx, dy = direction(v)
        if not (-1 <= dx <= 1 and -1 <= dy <= 1):
            check("in range " + hex(v), (dx, dy), "within -1..1")
    check("Q left, P right", (direction(0x51)[0] < -0.6, direction(0x50)[0] > 0.3), (True, True))
    check("rows", (direction(0x1B)[1], direction(0x31)[1], direction(0x41)[1], direction(0x20)[1]), (-1.0, -0.6, 0.2, 1.0))
    check("space in the middle", abs(direction(0x20)[0]) < 0.15, True)
    check("arrows down right", direction(0x28)[0] > 0.8 and direction(0x28)[1] == 1.0, True)
    check("up arrow above down", direction(0x26)[1] < direction(0x28)[1], True)
    check("number pad far right", all(direction(v)[0] == 1.0 for v in range(0x60, 0x70)), True)
    check("F1 left of F12", direction(0x70)[0] < direction(0x7B)[0], True)
    check("unknown key", direction(0xFF), None)
    # gaze glides in two steps and settles
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(3), persist=False)
    a.next_blink = 1e9
    f.put(0x41); s0 = a.snapshot()
    check("starts at the centre", (s0["gx"], s0["gy"]), (0, 0))
    c.t += 0.35; s1 = a.snapshot()
    c.t += 0.7; s2 = a.snapshot()
    dx, dy = direction(0x41)
    want = (int(round(dx * 10)), int(round(dy * 10)))
    check("halfway after one frame", (s1["gx"], s1["gy"]), (int(round(dx * 5)), int(round(dy * 5))))
    check("arrives", (s2["gx"], s2["gy"]), want)
    c.t += 3; check("stays while typing pauses briefly", (a.snapshot()["gx"], a.snapshot()["gy"]), want)
    c.t += 2.5; a.snapshot(); c.t += 1; s = a.snapshot()
    check("looks back at you", (s["gx"], s["gy"], s["mood"]), (0, 0, "normal"))
    # Enter glance, Backspace squint, fast typing
    f.put(0x0D); c.t += 0.1; a.snapshot(); c.t += 1; s = a.snapshot()
    check("enter: down right", (s["gx"], s["gy"]), (10, 10))
    for _ in range(3):
        f.put(0x08)
    c.t += 0.1; s = a.snapshot()
    check("backspace burst squints", s["mood"], "squint")
    c.t += 3; a.snapshot()
    f.put(0x08); c.t += 0.5; a.snapshot(); f.put(0x08); c.t += 0.5; s = a.snapshot()
    check("two backspaces do not", s["mood"], "normal")
    c.t += 3
    for i in range(10):
        f.put(0x41 + i); c.t += 0.15; s = a.snapshot()
    check("fast typing widens", s["mood"], "wide")
    c.t += 2.5
    check("slow again", a.snapshot()["mood"], "normal")
    # blink now and then
    a.next_blink = c.t + 0.1; c.t += 0.2
    check("blink", a.snapshot()["mood"], "blink")
    c.t += BLINK_S
    s = a.snapshot()
    check("blink ends", s["mood"], "normal")
    check("next blink in 3-7 s", 3 <= a.next_blink - c.t + BLINK_S <= 7.1, True)
    # idle, sleep, wake
    a.next_blink = 1e9
    c.t = a.last_key + SLEEPY_S + 1; s = a.snapshot()
    check("sleepy", (s["mood"], s["drowse"]), ("drowsy", 1))
    c.t += 12; s = a.snapshot()
    check("sleepier", s["drowse"], 4)
    c.t = a.last_key + SLEEP_S; s = a.snapshot()
    check("asleep after 60 s", s["mood"], "asleep")
    c.t += 600
    check("stays asleep", a.snapshot()["mood"], "asleep")
    f.put(0x4A); c.t += 0.1; s = a.snapshot()
    check("wakes surprised", s["mood"], "surprised")
    c.t += SURPRISE_S; s = a.snapshot()
    check("then normal", s["mood"], "normal")
    # styles and colours
    a.on_key("F9"); a.on_key("F9")
    check("style", (a.s["style"], a.snapshot()["note"]), (2, "ROBOT"))
    a.on_key("F11")
    check("colour back wraps", a.s["colour"], len(COLOURS) - 1)
    a.on_key("F10")
    check("colour next wraps", a.s["colour"], 0)
    check("own keys are not watched", (watch_key(0x78), EVENTS.qsize()), (None, 0))
    # every style in every mood renders
    for st in range(len(STYLES)):
        for m in ("normal", "wide", "squint", "drowsy", "surprised", "blink", "asleep"):
            for gx, gy in ((0, 0), (-10, -10), (10, 10), (10, -10), (-10, 10)):
                render(dict(style=st, colour=st, mood=m, gx=gx, gy=gy, drowse=5, zz=2, hint=True, note=""))
    for _, sn in previews():
        render(sn)
    print("typingeyes sim:", "ok" if ok else "FAILED")
    return ok
