"""ROG AZOTH II Hourglass.

Sand runs through a real-looking glass. It either shows the current clock hour (empty when the next hour starts, then
the glass turns over by itself) or counts a chosen time of 1 to 60 minutes, with the time left beside it.
Keys (only these are taken, normal typing is untouched):
  INS tap next length (this hour, 1, 3, 5, 10, 15, 25, 45, 60 min; a chosen time starts at once)
  INS+ENTER pause / go on   INS+BACKSPACE turn the glass over and start again
  INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
No network. Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}     # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": "F14", "INS+BACKSPACE": "F15", "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

LENGTHS = (0, 1, 3, 5, 10, 15, 25, 45, 60)         # minutes; 0 = the clock hour
FLIP_S = 2.0
OPT_EVERY = 3.0
DEFAULTS = {"start": 0, "sand": "gold", "sound": False}
SANDS = {"gold": (236, 178, 74), "coral": (240, 112, 92), "mint": (96, 214, 172), "snow": (222, 228, 240)}

# ---------------------------------------------------------------- the glass
GX, NECK = 52, 43                                  # the middle of the glass; the wooden ends reach GX +- 31
REACH = 34                                         # rows from the neck to either end
SIDE = 23                                          # widest half width

def half_width(d):
    """Inner half width of a bulb d rows from the neck."""
    w = 1.4 + 20.8 * math.sin(min(1.0, d / 26.0) * math.pi / 2) ** 1.5
    if d > 28:
        w -= ((d - 28) / 6.0) ** 2 * 5.0
    return w

WIDTHS = [half_width(k + 0.5) for k in range(REACH)]
COLUMNS = []                                       # (x offset, first and one past last row from the neck)
for _x in range(-SIDE, SIDE):
    _rows = [k for k in range(REACH) if WIDTHS[k] >= abs(_x + 0.5)]
    if _rows:
        COLUMNS.append((_x, _rows[0], _rows[-1] + 1))
ROOM = sum(b - a for _, a, b in COLUMNS)           # pixels in one bulb
SAND = ROOM * 0.66                                 # how many of them the sand takes

def top_heights(left):
    """For the upper bulb: the sand's height above the neck in every column, `left` (0..1) of the sand still there.
    A funnel sinks in the middle while it runs."""
    funnel = 7.0 * min(1.0, left * 4, (1.0 - left) * 6 + 0.25)
    def column(level, x, a, b):
        s = level - max(0.0, funnel - abs(x + 0.5) * 0.7)
        return max(0.0, min(b, s) - a)
    lo, hi = 0.0, REACH + 8.0
    for _ in range(16):
        mid = (lo + hi) / 2
        if sum(column(mid, *c) for c in COLUMNS) < left * SAND:
            lo = mid
        else:
            hi = mid
    return {x: (a, a + column(lo, x, a, b)) for x, a, b in COLUMNS} if left > 0 else {}

def pile_heights(share):
    """For the lower bulb: the pile's height above the floor in every column, `share` (0..1) of the sand fallen.
    Returns {x: (floor, surface)} in rows above the lowest row."""
    def column(peak, x, a, b):
        return max(0.0, min(b - a, peak - abs(x + 0.5) * 0.5 - (REACH - b)))
    lo, hi = 0.0, 60.0
    for _ in range(16):
        mid = (lo + hi) / 2
        if sum(column(mid, *c) for c in COLUMNS) < share * SAND:
            lo = mid
        else:
            hi = mid
    return {x: (REACH - b, REACH - b + column(lo, x, a, b)) for x, a, b in COLUMNS} if share > 0 else {}

def grain(x, y, sand):
    k = 0.84 + 0.3 * viz_rand(x * 131 + y, 9)
    return (min(255, int(sand[0] * k)), min(255, int(sand[1] * k)), min(255, int(sand[2] * k)))

def draw_glass(cv, left, t, sand, flowing):
    """The whole hourglass: wooden ends and posts, the glass, the sand with `left` (0..1) still above."""
    wood, light = (136, 82, 44), (190, 128, 76)
    for x in (GX - 28, GX + 26):
        cv.rect(x, 9, 3, 68, (96, 56, 30))
        cv.rect(x, 9, 1, 68, light)
    for k in range(REACH):                                                     # the glass itself, a faint tint
        w = int(WIDTHS[k] + 1.0)
        for y in (NECK - 1 - k, NECK + k):
            cv.rect(GX - w, y, 2 * w, 1, (52, 48, 76))
    fill = [(x, NECK - 1 - k, NECK - 1 - k) for x, (a, b) in top_heights(left).items() for k in range(a, int(b + 0.5))]
    pile = pile_heights(1.0 - left)
    floor = NECK + REACH - 1
    fill += [(x, floor - e, 0) for x, (a, b) in pile.items() for e in range(a, int(b + 0.5))]
    for x, y, _ in fill:
        cv.pset(GX + x, y, grain(GX + x, y, sand))
    if flowing and 0 < left < 1:
        peak = floor - int(pile.get(0, (0, 0))[1] + 0.5)
        phase = int(t * 7)
        for y in range(NECK - 2, peak + 1):
            if (y - phase) % 6:
                cv.pset(GX - 1, y, sand)
            if (y - phase) % 6 > 2:
                cv.pset(GX, y, grain(GX, y, sand))
        for i in range(7):                                                     # grains bouncing off the tip
            dx = int((viz_rand(i, phase) - 0.5) * 12)
            dy = int(viz_rand(i + 20, phase) * 3)
            cv.pset(GX + dx, min(floor, peak - dy + abs(dx) // 2), sand)
    for side in (-1, 1):
        for up in (-1, 1):
            pts = [(GX + side * (WIDTHS[k] + 1.6), (NECK - 0.5 - k if up < 0 else NECK + 0.5 + k)) for k in range(REACH)]
            cv.polyline(pts, 1.3, (170, 196, 236), 0.75)
    for k in range(12, 27):                                                    # reflections
        for y in (NECK - 1 - k, NECK + k):
            cv.blend(GX - int(WIDTHS[k]) + 2, y, (255, 255, 255), 0.38)
    for y in (2, NECK + REACH):
        cv.rrect(GX - 31, y, 62, 7, 3, wood)
        cv.rect(GX - 29, y + 1, 58, 1, light)
        cv.rect(GX - 29, y + 5, 58, 1, (96, 56, 30))

def background(cv):
    for y in range(H):
        cv.rect(X0, y, X1 - X0 + 1, 1, viz_ramp(((14, 12, 34), (34, 20, 48), (62, 32, 46)), y / (H - 1.0)))

def turned(cv, sand, angle):
    """The glass (all sand at the bottom) turned by `angle` radians about its middle. On the way it moves to the
    middle of the screen and shrinks a little, so that the corners stay in sight."""
    g = Canvas()
    draw_glass(g, 0.0, 0.0, sand, False)
    lift = abs(math.sin(angle))
    scale = 1.0 - 0.34 * lift
    c, s = math.cos(angle) / scale, math.sin(angle) / scale
    px = GX + (CX - GX) * lift
    src, dst = g.px, cv.px
    for y in range(H):
        dy = y + 0.5 - NECK
        for x in range(max(X0, int(px) - 46), min(X1, int(px) + 46) + 1):
            dx = x + 0.5 - px
            u, v = int(GX + c * dx + s * dy), int(NECK - s * dx + c * dy)
            if GX - 32 <= u < GX + 32 and 0 <= v < H:
                j = (v * W + u) * 3
                if src[j] or src[j + 1] or src[j + 2]:
                    o = (y * W + x) * 3
                    dst[o:o + 3] = src[j:j + 3]

def render(s):
    cv = Canvas()
    background(cv)
    sand = SANDS[s["sand"]]
    if s["flip"] is not None:
        turned(cv, sand, math.pi * s["flip"])
    else:
        draw_glass(cv, s["left"], s["t"], sand, s["running"])
        cx = 110
        csmooth(cv, s["title"], 10, 7, (196, 186, 224), 0.16, cx)
        big = s["big"]
        size = fit_size(big, 54, (28, 24, 20, 16, 13), 0.16)
        csmooth(cv, big, 34 - size // 2 + 6, size, sand if s["state"] != "PAUSED" else GRAY1, 0.16, cx)
        csmooth(cv, s["state"], 57, 8, LABEL, 0.17, cx)
        csmooth(cv, s["foot"], 71, 7, (150, 140, 180), 0.15, cx)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- the app
def options(d):
    o = dict(DEFAULTS)
    if d.get("start") in LENGTHS:
        o["start"] = int(d["start"])
    if d.get("sand") in SANDS:
        o["sand"] = d["sand"]
    if isinstance(d.get("sound"), bool):
        o["sound"] = d["sound"]
    return o

def time_left(seconds):
    """(big text, unit line) for a number of seconds that are left."""
    seconds = max(0, int(math.ceil(seconds - 1e-6)))
    if seconds >= 600:
        return "%d" % int(math.ceil(seconds / 60.0)), "MIN LEFT"
    return "%d:%02d" % divmod(seconds, 60), "LEFT"

class App:
    def __init__(self, clock=datetime.datetime.now, mono=time.monotonic, persist=True, opts=None, sound=beep):
        self.clock, self.mono, self.persist, self.sound = clock, mono, persist, sound
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        saved = load_settings({"len": -1, "from": -1}) if persist else {"len": -1, "from": -1}
        keep = saved["from"] == self.opt["start"] and saved["len"] in LENGTHS
        self.length = saved["len"] if keep else self.opt["start"]
        self.next_opt = mono() + OPT_EVERY
        self.flip_from = -100.0
        self.hour = None
        self.end = mono() + self.length * 60
        self.held = None                                   # seconds left while paused
        self.rang = False
    def start(self): pass
    def stop(self): pass
    def begin(self):
        """Turn the glass over and, for a chosen time, let it run once the turn is over."""
        now = self.mono()
        self.flip_from, self.held, self.rang = now, None, False
        self.end = now + FLIP_S + self.length * 60
    def on_key(self, key):
        if key == "F13":
            self.length = LENGTHS[(LENGTHS.index(self.length) + 1) % len(LENGTHS)]
            self.begin()
            if self.persist:
                save_settings({"len": self.length, "from": self.opt["start"]})
        elif key == "F14" and self.length:
            now = self.mono()
            if self.held is None:
                if self.end > now:
                    self.held = min(self.length * 60.0, self.end - now)
            else:
                self.end, self.held = now + self.held, None
        elif key == "F15" and self.length:
            self.begin()
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            new = options(load_options(DEFAULTS))
            if new["start"] != self.opt["start"]:
                self.length = new["start"]
                self.begin()
            self.opt, self.next_opt = new, now + OPT_EVERY
        t = self.clock()
        if self.length == 0:
            if self.hour is not None and t.hour != self.hour:
                self.flip_from = now                       # a new hour: the glass turns over by itself
            self.hour = t.hour
            seconds = 3600 - t.minute * 60 - t.second
            left, running = seconds / 3600.0, True
            big, state = time_left(seconds)
            title, foot = "THIS HOUR", "TO %02d:00" % ((t.hour + 1) % 24)
        else:
            self.hour = None
            seconds = self.held if self.held is not None else min(self.length * 60.0, max(0.0, self.end - now))
            seconds = math.ceil(seconds - 1e-6)
            left, running = seconds / (self.length * 60.0), self.held is None and seconds > 0
            big, state = time_left(seconds)
            title, foot = "%d MIN" % self.length, "%02d:%02d" % (t.hour, t.minute)
            if self.held is not None:
                state = "PAUSED"
            elif seconds <= 0:
                big, state = "0:00", "TIME UP"
                if not self.rang:
                    self.rang = True
                    if self.opt["sound"]:
                        self.sound((880, 160), (1175, 160), (1568, 300))
        flip = None
        if now - self.flip_from < FLIP_S:
            flip = int((now - self.flip_from) * 2) / (2 * FLIP_S)
        if flip is not None:
            return dict(flip=flip, sand=self.opt["sand"])
        return dict(flip=None, left=round(left, 3), t=int(now) if running else 0, running=running,
                    sand=self.opt["sand"], title=title, big=big, state=state, foot=foot)

def sample(left, title, big, state, foot, sand="gold", t=3, running=True):
    return dict(flip=None, left=left, t=t, running=running, sand=sand, title=title, big=big, state=state, foot=foot)

def previews():
    return [("1_hour.png", sample(0.62, "THIS HOUR", "37", "MIN LEFT", "TO 15:00")),
            ("2_timer.png", sample(0.18, "5 MIN", "0:54", "LEFT", "14:23", "coral", 6)),
            ("3_turn.png", dict(flip=0.375, sand="mint"))]

def demo():
    start = datetime.datetime(2026, 12, 25, 14, 23, 0)
    t = [1000.0]
    a = App(clock=lambda: start + datetime.timedelta(seconds=t[0] - 1000), mono=lambda: t[0], persist=False, opts={})
    frames = []
    for _ in range(3):
        frames.append(a.snapshot())
        t[0] += 1.0
    a.on_key("F13")                                        # one minute: the glass turns over
    for _ in range(4):
        frames.append(a.snapshot())
        t[0] += 0.5
    for i in range(14):
        frames.append(a.snapshot())
        t[0] += 4.0 if i < 12 else 8.0
    frames.append(a.snapshot())
    t[0] += 1.0
    frames.append(a.snapshot())
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("keys are chord only", all(0x7C <= k <= 0x7F for k in KEYS), True)
    check("F12 is left alone", QUIT_KEY, False)
    def amount(h):
        return sum(b - a for a, b in h.values())
    for share in (0.05, 0.3, 0.5, 0.9, 1.0):
        check("sand above adds up %s" % share, abs(amount(top_heights(share)) - share * SAND) < 6, True)
        check("sand below adds up %s" % share, abs(amount(pile_heights(share)) - share * SAND) < 6, True)
    check("empty", (top_heights(0), pile_heights(0)), ({}, {}))
    check("time left", [time_left(x) for x in (3600, 600, 599, 61, 0.2, -3)],
          [("60", "MIN LEFT"), ("10", "MIN LEFT"), ("9:59", "LEFT"), ("1:01", "LEFT"), ("0:01", "LEFT"), ("0:00", "LEFT")])
    now, t, rung = [datetime.datetime(2026, 12, 25, 14, 30)], [50.0], []
    a = App(clock=lambda: now[0], mono=lambda: t[0], persist=False, opts={"sound": True}, sound=lambda *n: rung.append(n))
    s = a.snapshot()
    check("hour mode", (s["left"], s["big"], s["foot"]), (0.5, "30", "TO 15:00"))
    now[0] = datetime.datetime(2026, 12, 25, 15, 0)
    check("turns on the hour", a.snapshot()["flip"], 0.0)
    t[0] += 3.0
    check("and runs again", a.snapshot()["left"], 1.0)
    a.on_key("F14")
    check("no pause on the hour", a.held, None)
    a.on_key("F13")
    check("one minute, turning", a.snapshot()["flip"], 0.0)
    t[0] += FLIP_S
    check("full glass", (a.snapshot()["left"], a.snapshot()["big"]), (1.0, "1:00"))
    t[0] += 15
    check("a quarter gone", (a.snapshot()["left"], a.snapshot()["big"]), (0.75, "0:45"))
    a.on_key("F14")
    t[0] += 30
    s = a.snapshot()
    check("paused", (s["big"], s["state"], s["running"]), ("0:45", "PAUSED", False))
    a.on_key("F14")
    t[0] += 50
    s = a.snapshot()
    check("time up", (s["left"], s["state"]), (0.0, "TIME UP"))
    a.snapshot()
    check("rings once", len(rung), 1)
    a.on_key("F14")
    check("pause after the end does nothing", a.held, None)
    a.on_key("F15")
    check("again", a.snapshot()["flip"], 0.0)
    for _ in range(len(LENGTHS) - 1):
        a.on_key("F13")
    check("lengths wrap to the hour", a.length, 0)
    check("bad options", options({"start": 7, "sand": "x", "sound": 1}), DEFAULTS)
    black = bytes(3)
    bare = Canvas()
    draw_glass(bare, 0.5, 0.0, SANDS["gold"], True)        # before any clipping: the whole frame is on the screen
    check("the glass fits the safe area",
          any(any(bare.px[(y * W + x) * 3:(y * W + x) * 3 + 3]) for y in range(H) for x in range(X0)), False)
    frames = [f for _, f in previews()] + demo() + [dict(flip=k / 8.0, sand="gold") for k in range(8)]
    for snap in frames:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    t0 = time.perf_counter()
    for f in frames:
        render(f)
    check("renders quickly", (time.perf_counter() - t0) / len(frames) < 0.08, True)
    print("hourglass sim:", "ok" if ok else "FAIL")
    return ok
