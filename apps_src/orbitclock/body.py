"""ROG AZOTH II Orbit Clock.

The time as a tiny solar system: an inner planet goes round once in twelve hours (hours), a ringed planet once an hour
(minutes) and a comet once a minute (seconds). Twelve o'clock is at the top, and each orbit is lit from there to its
body, so it reads like a clock face. Three views: a tilted system, a flat map with large digits and concentric rings.
Keys (only these are taken, normal typing is untouched):
  INS+> next view   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
The time comes from this PC's clock. It is a picture, not an astronomy model. No network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": None, "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None, "INS+RIGHT": "F13"}

VIEWS = ("tilt", "map", "rings")
OPT_EVERY = 3.0
DEFAULTS = {"view": "tilt", "h24": True, "seconds": True}
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
HOUR_INK, MIN_INK, SEC_INK = (255, 146, 60), (80, 184, 255), (240, 244, 255)

def turns(h, m, s):
    """How far round each body is, 0..1 clockwise from the top: (hour, minute, second)."""
    return ((h % 12) * 3600 + m * 60 + s) / 43200.0, (m * 60 + s) / 3600.0, s / 60.0

def place(cx, cy, rx, ry, turn):
    """(x, y, depth) on an orbit; depth is -1 at the far (top) side and 1 at the near (bottom) side."""
    a = 2 * math.pi * turn - math.pi / 2
    return cx + rx * math.cos(a), cy + ry * math.sin(a), math.sin(a)

def arc_points(cx, cy, rx, ry, a, b, n=None):
    n = n or max(2, int((b - a) * 72) + 1)
    return [place(cx, cy, rx, ry, a + (b - a) * i / n)[:2] for i in range(n + 1)]

def dim(c, k):
    return (int(c[0] * k), int(c[1] * k), int(c[2] * k))

def stars(cv, t):
    for i in range(46):
        x, y = X0 + int(viz_rand(i, 21) * 119), int(viz_rand(i, 22) * 86)
        k = 0.28 + 0.34 * viz_rand(i, 23) + 0.16 * math.sin(t * 0.5 + i * 2.1)
        cv.pset(x, y, dim((210, 220, 255), k))

def sun(cv, x, y, r, t):
    for k, a in ((2.3, 0.10), (1.75, 0.20), (1.35, 0.42)):
        cv.dot(x, y, r * k + 0.25 * math.sin(t * 0.8), (255, 150, 30), a)
    cv.dot(x, y, r, (255, 190, 60))
    cv.dot(x - r * 0.2, y - r * 0.2, r * 0.66, (255, 222, 120))
    cv.dot(x - r * 0.3, y - r * 0.3, r * 0.3, (255, 246, 205))

def planet(cv, x, y, r, ink):
    """A round body lit from the upper left, with two darker bands."""
    cv.dot(x, y, r + 1.0, (0, 0, 0), 0.7)
    cv.dot(x, y, r, dim(ink, 0.55))
    cv.dot(x - r * 0.16, y - r * 0.16, r * 0.82, ink)
    cv.polyline([(x - r * 0.75, y + r * 0.22), (x + r * 0.5, y - r * 0.08)], 1.0, dim(ink, 0.66), 0.8)
    cv.dot(x - r * 0.38, y - r * 0.4, r * 0.24, viz_mix(ink, (255, 255, 255), 0.75))

def ringed(cv, x, y, r, ink):
    """The minute planet: the far half of its ring, the planet, the near half over it."""
    def ring(a, b):
        pts = []
        for i in range(13):
            u = a + (b - a) * i / 12.0
            px, py = 1.95 * r * math.cos(u), 0.62 * r * math.sin(u)
            pts.append((x + px * 0.94 + py * 0.34, y - px * 0.34 + py * 0.94))
        cv.polyline(pts, 1.25, (206, 224, 255))
    ring(math.pi, 2 * math.pi)
    planet(cv, x, y, r, ink)
    ring(0, math.pi)

def comet(cv, cx, cy, rx, ry, turn, size):
    for i in range(14, 0, -1):
        x, y, _ = place(cx, cy, rx, ry, turn - i * 0.011)
        cv.dot(x, y, size * (1 - i / 18.0), (150, 200, 255), 0.75 * (1 - i / 15.0))
    x, y, _ = place(cx, cy, rx, ry, turn)
    cv.dot(x, y, size + 1.2, (150, 200, 255), 0.35)
    cv.dot(x, y, size, SEC_INK)

def orbit(cv, cx, cy, rx, ry, turn, ink):
    cv.polyline(arc_points(cx, cy, rx, ry, 0.0, 1.0, 64), 1.0, (90, 100, 150), 0.55)
    if turn > 0.004:
        cv.polyline(arc_points(cx, cy, rx, ry, 0.0, turn), 1.4, ink, 0.62)

def twelve_marks(cv, cx, cy, rx, ry):
    for k in range(12):
        x, y, _ = place(cx, cy, rx, ry, k / 12.0)
        cv.dot(x, y, 1.6 if k == 0 else 1.0 if k % 3 == 0 else 0.7, (255, 255, 255) if k == 0 else (140, 150, 200))

def digits(s):
    hour = s["h"] if s["h24"] else (s["h"] % 12 or 12)
    return ("%02d" % hour if s["h24"] else "%d" % hour), "%02d" % s["m"]

def draw_tilt(cv, s, th, tm, ts, t):
    cx, cy = 80.0, 47.0
    orbits = ((22.0, 12.5, th, HOUR_INK), (38.0, 22.0, tm, MIN_INK), (55.0, 33.0, ts, SEC_INK))
    for rx, ry, turn, ink in orbits:
        if ink != SEC_INK or s["seconds"]:
            orbit(cv, cx, cy, rx, ry, turn, ink)
    twelve_marks(cv, cx, cy, 55.0, 33.0)
    bodies = []
    for i, (rx, ry, turn, ink) in enumerate(orbits):
        x, y, depth = place(cx, cy, rx, ry, turn)
        bodies.append((depth, i, x, y))
    def body(depth, i, x, y):
        k = 1.0 + 0.22 * depth                             # nearer is larger
        if i == 0:
            planet(cv, x, y, 4.6 * k, HOUR_INK)
        elif i == 1:
            ringed(cv, x, y, 4.0 * k, MIN_INK)
        elif s["seconds"]:
            comet(cv, cx, cy, 55.0, 33.0, ts, 2.1 * k)
    for b in sorted(bodies):
        if b[0] < 0:
            body(*b)
    sun(cv, cx, cy, 6.0, t)
    for b in sorted(bodies):
        if b[0] >= 0:
            body(*b)
    hh, mm = digits(s)
    draw_smooth(cv, hh, L, 2, 9, HOUR_INK, 0.18)
    w = smooth_width(hh, 9, 0.18)
    draw_smooth(cv, ":", L + w + 2, 2, 9, LABEL2, 0.18)
    draw_smooth(cv, mm, L + w + 6, 2, 9, MIN_INK, 0.18)
    rsmooth(cv, s["day"], R, 2, 7, (170, 178, 220), 0.15)

def draw_map(cv, s, th, tm, ts, t):
    cx, cy = 63.0, 43.0
    for r, turn, ink in ((16.0, th, HOUR_INK), (27.0, tm, MIN_INK), (38.0, ts, SEC_INK)):
        if ink != SEC_INK or s["seconds"]:
            orbit(cv, cx, cy, r, r, turn, ink)
    twelve_marks(cv, cx, cy, 38.0, 38.0)
    sun(cv, cx, cy, 4.6, t)
    x, y, _ = place(cx, cy, 16.0, 16.0, th)
    planet(cv, x, y, 4.6, HOUR_INK)
    x, y, _ = place(cx, cy, 27.0, 27.0, tm)
    ringed(cv, x, y, 3.8, MIN_INK)
    if s["seconds"]:
        comet(cv, cx, cy, 38.0, 38.0, ts, 2.3)
    hh, mm = digits(s)
    csmooth(cv, hh, 17, 21, HOUR_INK, 0.17, 121)
    csmooth(cv, mm, 43, 21, MIN_INK, 0.17, 121)
    csmooth(cv, s["day"], 72, 7, (170, 178, 220), 0.15, 121)

def draw_rings(cv, s, th, tm, ts, t):
    cx, cy = 80.0, 43.0
    for r, w, turn, ink in ((39.0, 3.0, ts, (190, 204, 240)), (32.0, 6.0, tm, MIN_INK), (23.0, 6.0, th, HOUR_INK)):
        if r == 39.0 and not s["seconds"]:
            continue
        cv.ring(cx, cy, r, w, dim(ink, 0.22))
        cv.ring(cx, cy, r, w, ink, turn)
        x, y, _ = place(cx, cy, r, r, turn)
        cv.dot(x, y, w / 2.0 + 1.6, (0, 0, 0), 0.8)
        cv.dot(x, y, w / 2.0 + 0.8, ink)
        cv.dot(x - 0.8, y - 0.8, w / 6.0 + 0.3, (255, 255, 255))
    hh, mm = digits(s)
    csmooth(cv, hh, 31, 11, HOUR_INK, 0.19, cx)
    csmooth(cv, mm, 45, 11, MIN_INK, 0.19, cx)
    draw_smooth(cv, s["day"][:3], L, 2, 7, (170, 178, 220), 0.15)
    rsmooth(cv, s["day"][4:], R, 2, 7, (170, 178, 220), 0.15)

DRAW = {"tilt": draw_tilt, "map": draw_map, "rings": draw_rings}

def render(s):
    cv = Canvas()
    for y in range(H):
        cv.rect(X0, y, X1 - X0 + 1, 1, viz_ramp(((4, 4, 16), (12, 9, 34), (6, 4, 18)), y / (H - 1.0)))
    t = s["s"] if s["seconds"] else 0
    stars(cv, t)
    DRAW[s["view"]](cv, s, *turns(s["h"], s["m"], s["s"]), t)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- the app
def options(d):
    o = dict(DEFAULTS)
    if d.get("view") in VIEWS:
        o["view"] = d["view"]
    for k in ("h24", "seconds"):
        if isinstance(d.get(k), bool):
            o[k] = d[k]
    return o

class App:
    def __init__(self, clock=datetime.datetime.now, mono=time.monotonic, persist=True, opts=None):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        saved = load_settings({"view": "", "from": ""}) if persist else {"view": "", "from": ""}
        keep = saved["from"] == self.opt["view"] and saved["view"] in VIEWS
        self.view = saved["view"] if keep else self.opt["view"]
        self.next_opt = mono() + OPT_EVERY
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key != "F13":
            return
        self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
        if self.persist:
            save_settings({"view": self.view, "from": self.opt["view"]})
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            new = options(load_options(DEFAULTS))
            if new["view"] != self.opt["view"]:
                self.view = new["view"]
            self.opt, self.next_opt = new, now + OPT_EVERY
        t = self.clock()
        secs = self.opt["seconds"]
        return dict(view=self.view, h=t.hour, m=t.minute, s=t.second if secs else 0, h24=self.opt["h24"],
                    seconds=secs, day="%s %d" % (WDAYS[t.weekday()], t.day))

def sample(view, h, m, s):
    return dict(view=view, h=h, m=m, s=s, h24=True, seconds=True, day="FRI 25")

def previews():
    return [("1_system.png", sample("tilt", 10, 9, 22)),
            ("2_map.png", sample("map", 14, 38, 47)),
            ("3_rings.png", sample("rings", 19, 45, 34))]

def demo():
    start = datetime.datetime(2026, 12, 25, 10, 37, 36)
    t = [0.0]
    a = App(clock=lambda: start + datetime.timedelta(seconds=t[0]), mono=lambda: t[0], persist=False, opts={})
    frames = []
    for i in range(28):
        if i in (12, 20):
            a.on_key("F13")
        frames.append(a.snapshot())
        t[0] += 3.0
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
    check("noon is at the top", turns(12, 0, 0), (0.0, 0.0, 0.0))
    check("three o'clock", turns(15, 0, 0)[0], 0.25)
    check("half past", turns(1, 30, 0)[:2], (0.125, 0.5))
    x, y, depth = place(80, 47, 20, 10, 0.0)
    check("top is far", (round(x), round(y), depth), (80, 37, -1.0))
    x, y, depth = place(80, 47, 20, 10, 0.25)
    check("a quarter is to the right", (round(x), round(y)), (100, 47))
    now, t = [datetime.datetime(2026, 12, 25, 22, 5, 30)], [0.0]
    a = App(clock=lambda: now[0], mono=lambda: t[0], persist=False, opts={})
    s = a.snapshot()
    check("snapshot", (s["view"], s["h"], s["m"], s["s"], s["day"]), ("tilt", 22, 5, 30, "FRI 25"))
    check("24 hour digits", digits(s), ("22", "05"))
    check("12 hour digits", digits(dict(s, h24=False)), ("10", "05"))
    seen = [a.view]
    for _ in range(3):
        a.on_key("F13")
        seen.append(a.view)
    check("views", seen, ["tilt", "map", "rings", "tilt"])
    b = App(clock=lambda: now[0], mono=lambda: t[0], persist=False, opts={"seconds": False, "view": "rings"})
    one = b.snapshot()
    now[0] += datetime.timedelta(seconds=7)
    check("without seconds it holds still for a minute", b.snapshot(), one)
    check("bad options", options({"view": "x", "h24": 0, "seconds": "no"}), DEFAULTS)
    black = bytes(3)
    frames = [f for _, f in previews()] + demo()
    frames += [dict(sample(v, h, m, s), seconds=sec) for v in VIEWS for h, m, s in ((0, 0, 0), (23, 59, 59), (6, 30, 30))
               for sec in (True, False)]
    for snap in frames:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    t0 = time.perf_counter()
    for f in frames:
        render(f)
    check("renders quickly", (time.perf_counter() - t0) / len(frames) < 0.08, True)
    print("orbitclock sim:", "ok" if ok else "FAIL")
    return ok
