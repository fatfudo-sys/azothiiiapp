"""ROG AZOTH II Fish Tank.

A small aquarium: gravel, plants, a stream of bubbles and one to six fish that swim to and fro, a step every
second, and turn at the glass. Feed them and they gather round the sinking pellets for a few seconds.
Where every fish is depends only on the time and on this tank's own number, so nothing runs in the background.
Keys (only these are swallowed, normal typing is untouched):
  F9 feed   F10 one more fish (after six: one again)   F11 light on / night   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
MAX_FISH, FEED_S = 6, 12
# where fish may be: inside the glass, below the lid (y 0..8, where the key hints go) and above the gravel
XMIN, XMAX, YMIN, YMAX = X0 + 2, X1 - 1, 12, 76

# fish facing right: B body, b belly, T tail and fins, S stripe, e eye
SHAPES = (
    ("....BBBB...", "T..BBBBBB..", "TT.BBBBBeB.", "TTTBBBBBBBB", "TT.bbbbbbb.", "T..bbbbbb..", "....bbbb..."),
    ("T...BBBBBB..", "TT.BBBBBBeB.", "TTTSSSSSSSSB", "TT.bbbbbbbb.", "T...bbbbbb.."),
    ("....T....", "...TT....", "..TBB....", "T.BBBB...", "TTBBBBeB.", "TTBSBSBBB", "TTBBBBBB.", "T.bbbb...", "..Tbb....",
     "...TT....", "....T...."),
    ("...BBB..", "T.BBBBB.", "TTBBBeBB", "TTBBBBBB", "TTbbbbbB", "T.bbbbb.", "...bbb.."),
)
# colours: body, belly, tail, stripe
COATS = (((255, 170, 40), (255, 214, 120), (255, 110, 30), (255, 240, 200)),
         ((70, 160, 255), (160, 214, 255), (36, 96, 224), (255, 236, 110)),
         ((240, 220, 90), (255, 244, 170), (70, 70, 80), (60, 60, 70)),
         ((240, 84, 96), (255, 160, 150), (190, 44, 70), (255, 220, 220)),
         ((120, 220, 140), (200, 248, 190), (50, 160, 100), (255, 255, 255)),
         ((190, 130, 250), (228, 196, 255), (128, 76, 210), (255, 200, 120)))

def mix(*values):
    """A small hash of whole numbers, the same on every PC: it stands in for a random source."""
    x = 2166136261
    for v in values:
        x = ((x ^ (v & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
        x ^= x >> 15
    return (x * 2246822519 & 0xFFFFFFFF) >> 7

def bounce(v, span):
    """v folded into 0..span, there and back: (position, direction)."""
    v %= 2 * span
    return (v, 1) if v < span else (2 * span - v, -1)

def food_spot(seed, feed_t):
    """Where the pellets of a feeding fall in: the x of the middle of the group."""
    return 46 + mix(seed, feed_t, 9) % 68

def pellets_at(t, seed, feed_t):
    """The pellets still sinking at second t: they drop in one after another and are eaten after a few seconds."""
    if feed_t is None or not 0 <= t - feed_t < FEED_S:
        return []
    out, fx = [], food_spot(seed, feed_t)
    for j, (dx, delay) in enumerate(((-9, 0), (-3, 1), (2, 0), (7, 2), (11, 1))):
        age = t - feed_t - delay
        if 0 <= age <= 4 + j % 3:
            out.append((fx + dx, 11 + 4 * age))
    return out

def fish_at(i, t, seed, feed_t=None):
    """Fish number i at whole second t: (x, y, direction, shape, coat), x and y being the top left corner.
    Its normal path is a pure function of the time; during a feeding it is pulled towards the pellets and let go again."""
    kind = (i + mix(seed, 3)) % len(SHAPES)
    w, h = len(SHAPES[kind][0]), len(SHAPES[kind])
    span = XMAX - w - XMIN
    speed = 2 + mix(seed, i, 1) % 3 + (1 if kind == 1 else 0)
    x, d = bounce(mix(seed, i, 2) % (2 * span) + t * speed, span)
    x += XMIN
    lanes = YMAX - YMIN - 14
    lane = YMIN + ((i * 5 + mix(seed, 4)) % MAX_FISH) * lanes // (MAX_FISH - 1)
    amp = 3 + mix(seed, i, 5) % 4
    y = lane + bounce(t + mix(seed, i, 6) % 64, amp * 2)[0] // 2
    if feed_t is not None and 0 <= t - feed_t < FEED_S:
        dt = t - feed_t
        k = min(dt, 3, FEED_S - dt) / 3.0                      # pulled in for 3 s, held, let go over the last 3 s
        fx = food_spot(seed, feed_t)
        tx = fx + (i * 13) % 31 - 15 - w // 2
        ty = 14 + 3 * min(dt, 6) + (i * 7) % 13 - 6
        x, y = int(round(x + (tx - x) * k)), int(round(y + (ty - y) * k))
        if dt < FEED_S - 3 and abs(fx - x - w // 2) > 2:
            d = 1 if fx > x + w // 2 else -1                   # looking at the food
    return max(XMIN, min(XMAX - w, x)), max(YMIN, min(YMAX - h, y)), d, kind, i % len(COATS)

class App:
    def __init__(self, clock=time.time, seed=None, persist=True):
        self.clock, self.persist = clock, persist
        d = {"fish": 3, "light": True, "seed": 0}
        self.s = load_settings(d) if persist else d
        self.s["fish"] = max(1, min(MAX_FISH, self.s["fish"]))
        if seed is None:                                       # every tank gets its own number once, and keeps it
            if self.s["seed"] <= 0:
                self.s["seed"] = int(clock()) % 99991 + 1
                self._save()
            seed = self.s["seed"]
        self.seed, self.feed_at = seed, None
        self.hint_until = int(clock()) + 8
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        t = int(self.clock())
        if key == "F9":
            if self.feed_at is None or t - self.feed_at >= FEED_S:
                self.feed_at = t                               # one feeding at a time
        elif key == "F10":
            self.s["fish"] = self.s["fish"] % MAX_FISH + 1
        elif key == "F11":
            self.s["light"] = not self.s["light"]
        self.hint_until = t + 5
        if key in ("F10", "F11"):
            self._save()
    def snapshot(self):
        t = int(self.clock())                                  # everything follows the whole second: one picture a second
        if self.feed_at is not None and not 0 <= t - self.feed_at < FEED_S:
            self.feed_at = None
        return dict(t=t, fish=[fish_at(i, t, self.seed, self.feed_at) for i in range(self.s["fish"])],
                    pellets=pellets_at(t, self.seed, self.feed_at), feeding=self.feed_at is not None,
                    light=self.s["light"], hint=t < self.hint_until)

# ---- the picture
SAND = ((150, 122, 84), (118, 94, 62), (182, 152, 104), (92, 74, 52))
GRAVEL = [(x, y, mix(x, y) % 4) for x in range(X0 + 1, X1) for y in range(77, H) if y > 77 or mix(x // 2, 5) % 3]
WEED = ((28, 5, 44), (33, 0, 56), (38, 3, 34), (125, 2, 40), (130, 5, 26))        # x, phase, height of each strand
FERN = ("....g....", "g...g...g", ".g..G..g.", ".g.gGg.g.", "..ggGgg..", "g..gGg..g", ".g.gGg.g.", ".ggGGGgg.", "..gGGGg..",
        "...gGg...")
CORAL = ("r...r..r.", "r.r.r.r..", ".rRr.rR.r", ".rRRrRRr.", "..rRRRr..", "...rRr...")
ROCK = ("....kkkk......", "..kkKKKKkk....", ".kKKKKKKKKkk..", "kKKKkkKKKKKKk.", "kKKkkkkKKKKKKk", "kKKKkkKKKKKKKk")
PLANT_INK = {"g": (30, 140, 70), "G": (70, 196, 100), "r": (200, 60, 96), "R": (250, 120, 130), "k": (70, 76, 92),
             "K": (104, 112, 130)}

def night(c):
    return (c[0] * 3 // 10, c[1] * 7 // 20, c[2] // 2)

def render(s):
    cv = Canvas()
    t, lit = s["t"], s["light"]
    tone = (lambda c: c) if lit else night
    top, deep = ((8, 46, 92), (2, 14, 40)) if lit else ((2, 12, 30), (0, 3, 10))
    for y in range(9, 77):                                     # water, darker towards the bottom
        f = (y - 9) / 67.0
        cv.rect(X0 + 1, y, X1 - X0 - 1, 1, tuple(int(top[i] + (deep[i] - top[i]) * f) for i in range(3)))
    for x in range(X0 + 1, X1):                                # ripples on the surface
        if (x + t) % 7 < 3:
            cv.pset(x, 9, tone((90, 160, 220)))
    ink = {k: tone(v) for k, v in PLANT_INK.items()}
    cv.sprite(ROCK, 84, 66, ink, 2)
    for x, phase, height in WEED:                              # seaweed swaying slowly
        for k in range(height):
            dx = (0, 1, 1, 0, -1, -1)[(k // 4 + phase + t // 2) % 6] if k > 3 else 0
            cv.rect(x + dx, 77 - k, 2, 1, ink["G" if k % 8 < 2 else "g"])
    cv.sprite(FERN, 58, 58, ink, 2)
    cv.sprite(CORAL, 104, 66, ink, 2)
    for k in range(5):                                         # bubbles rise from behind the rock
        rise = (t * 5 + k * 14) % 70
        bx, by = 80 + (0, 1, 0, -1)[(t + k) % 4], 74 - rise
        if by > 10:
            cv.pset(bx, by, tone((150, 210, 255)))
            if rise > 24:
                cv.pset(bx + 1, by, tone((150, 210, 255))); cv.pset(bx, by - 1, tone((220, 240, 255)))
    for x, y, d, kind, coat in s["fish"]:
        body, belly, tail, stripe = COATS[coat]
        fink = {"B": tone(body), "b": tone(belly), "T": tone(tail), "S": tone(stripe), "e": (10, 10, 20)}
        rows = SHAPES[kind]
        cv.sprite(rows if d > 0 else [r[::-1] for r in rows], x, y, fink)
    for x, y in s["pellets"]:
        cv.rect(x, y, 2, 2, tone((230, 170, 90)))
    for x, y, c in GRAVEL:
        cv.pset(x, y, tone(SAND[c]))
    cv.rect(X0, 9, 1, H - 9, tone((70, 100, 130))); cv.rect(X1, 9, 1, H - 9, tone((70, 100, 130)))       # the glass
    if s["hint"]:
        cv.rect(X0, 77, X1 - X0 + 1, H - 77, BLACK)
        draw_text(cv, "F9 FEED F10 +1 FISH", L, 1, 1, GRAY)
        draw_text(cv, "F11 NIGHT" if lit else "F11 LIGHT", L, 78, 1, GRAY)
        rtext(cv, "%d FISH" % len(s["fish"]), R, 78, 1, AMBER if s["feeding"] else CYAN)
    else:                                                      # the lid with its lamp
        cv.rect(X0, 0, X1 - X0 + 1, 6, (34, 38, 48))
        cv.rect(X0 + 8, 6, X1 - X0 - 15, 2, (255, 240, 190) if lit else (30, 34, 52))
    return cv

class FakeClock:
    def __init__(self, t=1796221920.0): self.t = t
    def __call__(self): return self.t

def previews():
    c = FakeClock(); a = App(c, seed=7, persist=False)
    a.s["fish"] = 4; c.t += 60
    one = a.snapshot()
    c = FakeClock(); a = App(c, seed=21, persist=False)
    a.s["fish"] = 6; c.t += 100
    a.on_key("F9"); c.t += 4
    two = a.snapshot()
    c = FakeClock(); a = App(c, seed=5, persist=False)
    a.s.update(fish=3, light=False); c.t += 200
    three = a.snapshot()
    return [("1_tank.png", one), ("2_feeding.png", two), ("3_night.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def size(kind):
        return len(SHAPES[kind][0]), len(SHAPES[kind])
    def inside(f):
        w, h = size(f[3])
        return XMIN <= f[0] and f[0] + w <= XMAX and YMIN <= f[1] and f[1] + h <= YMAX
    check("sprites are rectangles", [k for k, rows in enumerate(SHAPES) if len({len(r) for r in rows}) != 1], [])
    check("the fish zone is clear of the lid text and of the gravel", (YMIN > 8, YMAX <= 77, XMIN > X0, XMAX <= X1),
          (True, True, True, True))
    out = [(seed, i, t) for seed in (1, 7, 99990) for i in range(MAX_FISH) for t in range(1796000000, 1796000000 + 3000)
           if not inside(fish_at(i, t, seed))]
    check("fish stay inside the tank for a long run", out[:3], [])
    out = []
    for seed in (3, 8):
        for feed in range(5000, 9000, 37):
            for t in range(feed, feed + FEED_S + 2):
                out += [(seed, i, t) for i in range(MAX_FISH) if not inside(fish_at(i, t, seed, feed))]
                out += [(seed, t, p) for p in pellets_at(t, seed, feed) if not (XMIN <= p[0] < XMAX - 1 and 9 < p[1] < YMAX)]
    check("also while they are fed, and so do the pellets", out[:3], [])
    f = [fish_at(0, t, 7) for t in range(1000, 1200)]
    steps = {abs(b[0] - a[0]) for a, b in zip(f, f[1:]) if a[2] == b[2]}
    check("a step each second, always the same size", (len(steps), 2 <= min(steps) <= 5), (1, True))
    turns = [(a[0], b[0]) for a, b in zip(f, f[1:]) if a[2] != b[2]]
    w = size(f[0][3])[0]
    check("it turns at the glass", (len(turns) >= 2, all(min(a, b) <= XMIN + 5 or max(a, b) >= XMAX - w - 5 for a, b in turns)),
          (True, True))
    check("it reaches both ends", (min(p[0] for p in f) <= XMIN + 4, max(p[0] for p in f) >= XMAX - w - 4), (True, True))
    check("all six swim at their own height", len({fish_at(i, 0, 7)[1] // 9 for i in range(MAX_FISH)}) >= 5, True)
    check("the same time and tank give the same fish", [fish_at(i, 123456, 42) for i in range(6)],
          [fish_at(i, 123456, 42) for i in range(6)])
    check("another tank is different",
          [fish_at(i, 123456, 42) for i in range(6)] != [fish_at(i, 123456, 43) for i in range(6)], True)
    check("the hash is the same everywhere", (mix(1), mix(7, 3), mix(42, 5, 1)), (7410499, 3332208, 25590474))
    c = FakeClock(); a = App(c, seed=7, persist=False)
    b = App(FakeClock(), seed=7, persist=False)
    first = a.snapshot()
    check("two apps, same clock and tank: the same picture", first, b.snapshot())
    check("starts with three fish, the light on and the key hint", (len(first["fish"]), first["light"], first["hint"]),
          (3, True, True))
    changes, last = 0, first
    for _ in range(300):                                       # 30 seconds in steps of a tenth, with a feeding in between
        c.t += 0.1
        if _ == 95:
            a.on_key("F9"); last = a.snapshot()
        s = a.snapshot()
        changes += s != last
        last = s
    check("the picture changes at most once a second", changes <= 30, True)
    c.t = float(int(c.t)) + 0.05
    s0 = a.snapshot(); c.t += 0.9
    check("and never within a second", a.snapshot(), s0)
    c.t = 5000.0
    a.on_key("F9")
    s = a.snapshot()
    check("feeding starts", (s["feeding"], len(s["pellets"]) > 0, s["hint"]), (True, True, True))
    fx = food_spot(7, 5000)
    def spread(snap):
        return max(abs(f[0] + size(f[3])[0] // 2 - fx) for f in snap["fish"])
    a.s["fish"] = 6
    far = spread(dict(fish=[fish_at(i, 5004, 7) for i in range(6)]))
    c.t = 5004.0
    near = a.snapshot()
    check("the fish gather at the pellets", (spread(near) <= 16, far > 30), (True, True))
    check("and look at them", [f for f in near["fish"] if abs(fx - f[0] - size(f[3])[0] // 2) > 2
                                and (f[2] > 0) != (fx > f[0] + size(f[3])[0] // 2)], [])
    a.on_key("F9")
    check("a second helping has to wait", a.feed_at, 5000)
    c.t = 5000.0 + FEED_S - 1
    check("still feeding", a.snapshot()["feeding"], True)
    c.t += 1
    s = a.snapshot()
    check("feeding ends", (s["feeding"], s["pellets"], a.feed_at), (False, [], None))
    check("and everyone is back on course", s["fish"], [fish_at(i, int(c.t), 7) for i in range(6)])
    jumps = [abs(fish_at(i, t + 1, 7, 5000)[0] - fish_at(i, t, 7, 5000)[0]) for i in range(6) for t in range(4990, 5020)]
    check("no fish leaps across the tank", max(jumps) <= 45, True)
    a.on_key("F9")
    check("then they can be fed again", a.feed_at, int(c.t))
    counts = []
    for _ in range(MAX_FISH + 1):
        a.on_key("F10"); counts.append(len(a.snapshot()["fish"]))
    check("F10 adds a fish and wraps from six to one", counts, [1, 2, 3, 4, 5, 6, 1])
    a.on_key("F11")
    check("F11 night", a.snapshot()["light"], False)
    a.on_key("F11")
    check("F11 light", a.snapshot()["light"], True)
    c.t += 6
    check("the hint goes away", a.snapshot()["hint"], False)
    check("a tank without a number takes one from the clock", App(FakeClock(1234.0), persist=False).seed, 1235)
    for _, sn in previews() + [("", first), ("", near), ("", dict(near, light=False, hint=True)), ("", a.snapshot())]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("fishtank sim:", "ok" if ok else "FAILED")
    return ok
