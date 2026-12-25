"""ROG AZOTH II Zen Garden (枯山水).

A dry garden seen from above: raked sand, a few mossy stones with ripples round them, and a wooden rake that
slowly crosses the garden and leaves a new pattern behind it. Three gardens: daylight, moonlight and autumn.
Keys (only these are taken, normal typing is untouched):
  INS+RIGHT next garden   INS+LEFT previous garden   INS+ESC quit (F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # F13 / F14 exist on no real key: they only name the INS chords
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
IN_X0, IN_X1, IN_Y0, IN_Y1 = X0 + 3, X1 - 2, 3, H - 3          # the sand inside the wooden frame
REST, SWEEP = 12, 96                                           # seconds: before / during the raking
CYCLE = REST * 2 + SWEEP
PATTERNS = 5
PERIOD = 6.0                                                   # pixels from one furrow to the next
# sand from furrow to crest; stone shadow to light; stones as (x, y, rx, ry)
GARDENS = (
    {"name": "DAY", "sand": ((150, 130, 100), (206, 190, 158), (248, 238, 210)),
     "stone": ((44, 44, 46), (104, 100, 96), (182, 174, 160)), "moss": (92, 128, 52),
     "stones": ((53, 30, 12, 10), (69, 41, 5, 4), (111, 56, 11, 9), (125, 44, 4, 3))},
    {"name": "MOON", "sand": ((14, 26, 54), (44, 66, 106), (120, 150, 190)),
     "stone": ((5, 8, 18), (28, 36, 58), (130, 148, 184)), "moss": (24, 74, 70),
     "stones": ((104, 29, 14, 11), (47, 61, 9, 7), (61, 68, 4, 3))},
    {"name": "AUTUMN", "sand": ((128, 90, 58), (190, 146, 96), (238, 204, 146)),
     "stone": ((36, 30, 30), (90, 76, 70), (170, 150, 130)), "moss": (128, 112, 36),
     "stones": ((78, 45, 15, 12), (118, 22, 7, 6), (40, 22, 5, 4))},
)

def furrow(n, x, y):
    """Pattern n at a pixel: (distance across the furrows, its gradient x, y)."""
    if n == 0:                                                  # straight lines
        return y, 0.0, 1.0
    if n == 1:                                                  # waves
        k = math.cos(x / 10.0)
        return y + 4.5 * math.sin(x / 10.0), 0.45 * k, 1.0
    if n == 2:                                                  # diagonal
        return (x + y) * 0.7071, 0.7071, 0.7071
    if n == 3:                                                  # great arcs from below the garden
        dx, dy = x - CX, y - 112.0
        r = math.hypot(dx, dy)
        return r, dx / r, dy / r
    k = math.cos(y / 8.0)                                       # flowing columns
    return x + 3.5 * math.sin(y / 8.0), 1.0, 0.44 * k

def rings(stones, x, y):
    """Near a stone the sand is raked round it: (distance, gradient) or None."""
    best = None
    for cx, cy, rx, ry in stones:
        dx, dy = (x - cx) / float(rx), (y - cy) / float(ry)
        e = math.hypot(dx, dy)
        d = (e - 1.0) * min(rx, ry)
        if d < 2.0 * PERIOD + 1 and (best is None or d < best[0]):
            n = e or 1.0
            best = (d, dx / n, dy / n)
    return best

_SAND = {}
def sand(garden, pattern):
    """The raked sand of a garden in one pattern as canvas bytes (computed once, a few kept)."""
    key = (garden, pattern)
    if key not in _SAND:
        if len(_SAND) >= 8:
            _SAND.clear()
        g, cv = GARDENS[garden], Canvas()
        ramp = [viz_ramp(g["sand"], i / 63.0) for i in range(64)]
        for y in range(IN_Y0, IN_Y1):
            for x in range(IN_X0, IN_X1):
                hit = rings(g["stones"], x + 0.5, y + 0.5)
                p, gx, gy = hit if hit else furrow(pattern, x + 0.5, y + 0.5)
                a = p * 2 * math.pi / PERIOD
                lit = 0.50 + 0.34 * math.cos(a) * -(gx * 0.55 + gy * 0.83) + 0.24 * math.sin(a)
                lit += (viz_rand(x + y * W, 17) - 0.5) * 0.16
                c = ramp[max(0, min(63, int(lit * 63)))]
                i = (y * W + x) * 3
                cv.px[i], cv.px[i + 1], cv.px[i + 2] = c[2], c[1], c[0]
        _SAND[key] = bytes(cv.px)
    return _SAND[key]

def grain(x, y, seed):
    """Smooth noise over the plane in [0, 1): the patches of light and moss on a stone."""
    ix, iy = int(math.floor(x)), int(math.floor(y))
    fx, fy = x - ix, y - iy
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = viz_rand(ix + iy * 57, seed), viz_rand(ix + 1 + iy * 57, seed)
    c, d = viz_rand(ix + (iy + 1) * 57, seed), viz_rand(ix + 1 + (iy + 1) * 57, seed)
    return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy

_STONES = {}
def stones(garden):
    """The pixels of a garden's stones and their shadows as (x, y, colour, opacity)."""
    if garden in _STONES:
        return _STONES[garden]
    g, out = GARDENS[garden], []
    for n, (cx, cy, rx, ry) in enumerate(g["stones"]):
        for shadow in (True, False):
            off = 3 if shadow else 0
            for y in range(int(cy - ry - 2), int(cy + ry + 6)):
                for x in range(int(cx - rx - 2), int(cx + rx + 6)):
                    dx, dy = x + 0.5 - cx - off, y + 0.5 - cy - off
                    turn = math.atan2(dy, dx)
                    rough = 1.0 + 0.26 * (viz_noise((turn + 3.2) * 2.1, n * 5 + 2) - 0.5)
                    e = math.hypot(dx / rx, dy / ry) / rough
                    cov = max(0.0, min(1.0, (1.0 - e) * min(rx, ry) + 0.5))
                    if cov <= 0 or not (IN_X0 <= x < IN_X1 and IN_Y0 <= y < IN_Y1):
                        continue
                    if shadow:
                        out.append((x, y, (0, 0, 0), 0.34 * cov))
                        continue
                    light = -(dx / rx * 0.55 + dy / ry * 0.83)
                    facet = grain(x / 3.6, y / 3.6, n + 40) - 0.5
                    col = viz_ramp(g["stone"], 0.45 + 0.55 * light + 0.45 * facet + (viz_rand(x * 7 + y, 3) - 0.5) * 0.15)
                    if grain(x / 2.6, y / 2.6, n + 9) - max(0.0, light) * 0.25 + max(0.0, dy / ry) * 0.25 > 0.70:
                        col = viz_mix(col, g["moss"], 0.68)
                    out.append((x, y, col, cov))
    _STONES[garden] = out
    return out

def raking(t):
    """At second t: (old pattern, new pattern, share raked 0..1, rake moving right?)."""
    n, ph = divmod(int(t), CYCLE)
    f = max(0.0, min(1.0, (ph - REST) / float(SWEEP)))
    return n % PATTERNS, (n + 1) % PATTERNS, f, n % 2 == 0

def rake(cv, x, right):
    """The wooden rake at column x; its handle leads off ahead of it."""
    d = 1 if right else -1
    cv.polyline([(x + 3 * d, 47), (x + 36 * d, 92)], 4.2, (0, 0, 0), 0.25)
    cv.rrect(x - 1 + 3, 9, 5, 72, 2, (0, 0, 0), 0.28)
    for y in range(11, 76, 6):                                  # teeth in the sand, trailing
        cv.rrect(x - 5 if right else x + 2, y + 1, 4, 3, 1, (0, 0, 0), 0.30)
        cv.rrect(x - 5 if right else x + 2, y, 4, 3, 1, (112, 72, 36))
    cv.rrect(x - 2, 6, 5, 73, 2, (150, 98, 50))
    cv.rect(x - 1, 8, 1, 69, (205, 156, 96))
    cv.polyline([(x + d, 44), (x + 34 * d, 90)], 3.0, (168, 114, 60))
    cv.polyline([(x + d, 43.3), (x + 34 * d, 89.3)], 1.0, (222, 178, 118))

LEAF = ((0, -5), (1.4, -1.8), (4.6, -3), (3.2, 0.4), (5, 1.6), (1.4, 2), (0, 4), (-1.4, 2), (-5, 1.6), (-3.2, 0.4),
        (-4.6, -3), (-1.4, -1.8))

def leaf(cv, x, y, turn, color, size=1.0):
    c, s = math.cos(turn) * size, math.sin(turn) * size
    pts = [(x + px * c - py * s, y + px * s + py * c) for px, py in LEAF]
    viz_poly(cv, [(px + 1.5, py + 2) for px, py in pts], (0, 0, 0), 0.28)
    viz_poly(cv, pts, color)
    cv.polyline([(x, y), (x - 4.5 * s, y + 4.5 * c)], 1.0, viz_mix(color, (60, 20, 10), 0.5))

def life(cv, garden, t):
    """What moves in each garden: a petal, fireflies or falling leaves."""
    if garden == 0:
        x = IN_X0 + (20 + t * 1.6) % (IN_X1 - IN_X0 + 8) - 4
        y = 16 + 9 * math.sin(t / 9.0) + 3 * math.sin(t / 2.3)
        for dx, dy, r in ((0, 0, 2.2), (2, 0.8, 1.6)):
            cv.dot(x + dx + 2, y + dy + 4, r, (0, 0, 0), 0.22)
            cv.dot(x + dx, y + dy, r, (242, 150, 170))
    elif garden == 1:
        for i in range(5):
            x = 30 + viz_noise(t * 0.09 + i * 5.3, 4 + i) * 100
            y = 10 + viz_noise(t * 0.08 + i * 7.9, 14 + i) * 66
            glow = 0.55 + 0.45 * math.sin(t * 0.9 + i * 2.4)
            cv.dot(x, y, 4.0, (190, 255, 120), 0.20 * glow)
            cv.dot(x, y, 1.2, (228, 255, 170), 0.35 + 0.65 * glow)
    else:
        for i, (x, y, a, col) in enumerate(((36, 64, 0.5, (204, 58, 30)), (50, 70, 2.2, (232, 120, 28)),
                                            (100, 62, -0.7, (178, 40, 30)), (128, 70, 1.4, (232, 160, 40)),
                                            (64, 14, -1.9, (204, 58, 30)), (103, 14, 0.9, (226, 100, 30)))):
            leaf(cv, x, y, a, col)
        k = t % 40                                              # one more leaf settles every 40 s
        n = t // 40
        sx = 40 + viz_rand(n, 8) * 80
        fall = min(1.0, k / 22.0)
        leaf(cv, sx + 9 * math.sin(k * 0.55) * (1 - fall), 6 + fall * (24 + viz_rand(n, 9) * 44),
             k * 0.5 if fall < 1 else 11.0, (222, 70, 34), 1.0 + 0.5 * (1 - fall))

def wood(cv):
    """The frame round the garden."""
    for x, y, w, h in ((X0, 0, VIZ_W, 3), (X0, H - 3, VIZ_W, 3), (X0, 0, 3, H), (X1 - 2, 0, 3, H)):
        cv.rect(x, y, w, h, (74, 46, 28))
    cv.rect(X0, 0, VIZ_W, 1, (132, 90, 56))
    cv.rect(X0 + 2, 2, VIZ_W - 4, 1, (36, 22, 14))
    cv.rect(X0, H - 1, VIZ_W, 1, (40, 26, 16))
    for k in range(18):                                         # grain
        x = X0 + int(viz_rand(k, 91) * (VIZ_W - 14))
        cv.rect(x, 1 if k % 2 else H - 2, 4 + int(viz_rand(k, 92) * 9), 1, (98, 62, 38))

class App:
    def __init__(self, now=time.monotonic, persist=True):
        self.now, self.persist = now, persist
        saved = load_settings({"garden": 0}) if persist else {"garden": 0}
        self.garden = saved["garden"] % len(GARDENS)
        self.t0 = now()
        self.hint_until = self.t0 + 4

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key in ("F13", "F14"):
            self.garden = (self.garden + (1 if key == "F13" else -1)) % len(GARDENS)
            self.hint_until = self.now() + 3
            if self.persist:
                save_settings({"garden": self.garden})

    def snapshot(self):
        now = self.now()
        return {"garden": self.garden, "t": int(now - self.t0), "hint": now < self.hint_until}

def render(s):
    cv, garden, t = Canvas(), s["garden"], s["t"]
    old, new, f, right = raking(t)
    a = sand(garden, old)
    if f <= 0:
        cv.px[:] = a
    else:
        b = sand(garden, new)
        span = IN_X1 - IN_X0
        cut = IN_X0 + int(span * f) if right else IN_X1 - int(span * f)
        cv.px[:] = a if f < 1 else b
        if f < 1:
            for y in range(IN_Y0, IN_Y1):
                i, j = y * W * 3, (y * W + cut) * 3
                if right:
                    cv.px[i:j] = b[i:j]
                else:
                    cv.px[j:i + W * 3] = b[j:i + W * 3]
    for x, y, col, alpha in stones(garden):
        cv.blend(x, y, col, alpha)
    if 0 < f < 1:
        rake(cv, cut, right)                                    # seen from above, the rake passes over the stones
    life(cv, garden, t)
    viz_clip(cv)
    wood(cv)
    if s["hint"]:
        text = GARDENS[garden]["name"] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 68, w, 11, 5, (20, 16, 14), 0.85)
        csmooth(cv, text, 70, 7, (244, 236, 218))
    return cv

def previews():
    return [("1_day.png", {"garden": 0, "t": REST + 44, "hint": False}),
            ("2_moon.png", {"garden": 1, "t": CYCLE + 6, "hint": False}),
            ("3_autumn.png", {"garden": 2, "t": 3 * CYCLE + REST + 62, "hint": False})]

def demo():
    frames = [{"garden": 0, "t": REST + i * 9, "hint": False} for i in range(10)]
    frames += [{"garden": 1, "t": CYCLE + REST + 30 + i * 7, "hint": i == 0} for i in range(5)]
    frames += [{"garden": 2, "t": 2 * CYCLE + REST + 30 + i * 7, "hint": i == 0} for i in range(5)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("zengarden sim:", name, "got", got, "want", want)
    clock = [50.0]
    a = App(now=lambda: clock[0], persist=False)
    check("chord keys only", sorted(KEYS), [0x7C, 0x7D])
    check("F12 left alone", QUIT_KEY, False)
    check("start", a.snapshot(), {"garden": 0, "t": 0, "hint": True})
    clock[0] += 5
    a.on_key("F14")
    check("previous wraps", (a.garden, a.snapshot()["hint"]), (2, True))
    a.on_key("F13")
    check("next", a.garden, 0)
    check("rest", raking(5), (0, 1, 0.0, True))
    check("half way", raking(REST + SWEEP // 2), (0, 1, 0.5, True))
    check("done", raking(REST + SWEEP)[2], 1.0)
    check("next round goes back", raking(CYCLE), (1, 2, 0.0, False))
    check("patterns wrap", raking((PATTERNS - 1) * CYCLE)[:2], (PATTERNS - 1, 0))
    for garden in range(len(GARDENS)):
        for t in (0, REST + 1, REST + SWEEP - 1, REST + SWEEP, CYCLE + REST + 40):
            cv = render({"garden": garden, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (garden, t), max(side), 0)
    a0 = render({"garden": 0, "t": REST + 30, "hint": False}).px
    a1 = render({"garden": 0, "t": REST + 40, "hint": False}).px
    check("the rake moves", a0 != a1, True)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("zengarden sim: %s" % ("ok" if ok else "FAILED"))
    return ok
