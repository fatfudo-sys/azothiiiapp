"""ROG AZOTH II Ink Mountains (水墨山水).

A Chinese ink-wash landscape on grainy paper: tall misty peaks, a leaning pine on a rock, still water with
reflections and a little boat that slowly poles across. Three scenes: dawn, moonlit night and first snow.
Keys (only these are taken, normal typing is untouched):
  INS+RIGHT next scene   INS+LEFT previous scene   INS+ESC quit (F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # F13 / F14 exist on no real key: they only name the INS chords
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
WATER = 60                                          # the waterline
# paper tone, far ink, near ink, ridge strength
SCENES = (
    {"name": "DAWN", "paper": (234, 224, 200), "far": (112, 122, 128), "ink": (38, 40, 44), "k": 1.0},
    {"name": "MOON", "paper": (34, 50, 88), "far": (18, 28, 56), "ink": (4, 8, 20), "k": 1.0},
    {"name": "SNOW", "paper": (212, 218, 226), "far": (104, 118, 140), "ink": (40, 50, 68), "k": 0.95},
)
# peaks as (centre x, height, half width, shape exponent)
FAR = ((27, 27, 11, 2.0), (50, 35, 8, 2.6), (104, 31, 9, 2.4), (118, 20, 13, 2.0), (137, 34, 9, 2.6))
MAIN = ((80, 49, 10, 2.4), (69, 33, 8, 2.8), (92, 28, 9, 2.2), (133, 19, 12, 2.0), (102, 13, 10, 1.8))

def ridge(peaks, x, seed):
    """Height of a mountain range at column x: the tallest of its peaks plus a rough edge."""
    h = 0.0
    for cx, top, w, p in peaks:
        h = max(h, top * math.exp(-(abs(x - cx) / float(w)) ** p))
    return h + (viz_noise(x / 3.3, seed) - 0.5) * 3.2 * min(1.0, h / 8.0)

def range_wash(cv, peaks, ink, strength, fade, seed, snow=None, rim=None):
    """One range in ink wash: dense at the ridge, dissolving into mist towards its foot."""
    for x in range(X0, X1 + 1):
        h = ridge(peaks, x, seed)
        if h < 1.5:
            continue
        top = WATER - h
        y0 = int(top)
        cap = int(2 + 8 * viz_noise(x / 2.4, seed + 5) * viz_noise(x / 9.0, seed + 6) + h / 14.0) if snow and h > 14 else 0
        cv.blend(x, y0, ink, strength * (1 - (top - y0)))
        for y in range(y0 + 1, WATER):
            f = (y - top) / fade
            a = strength * max(0.10, 1.0 - f) ** 1.25 if f < 1 else strength * 0.06
            a *= 0.84 + 0.30 * viz_rand(x * 131 + y, seed)
            if y - y0 <= 1:
                a = min(1.0, strength * 1.08)
            elif viz_noise(x / 2.0 + y / 9.0, seed + 2) > 0.66:          # downward texture strokes
                a *= 1.25
            cv.blend(x, y, ink, min(1.0, a))
            if 1 < y - y0 <= cap:
                cv.blend(x, y, snow, 0.92)
    if rim:                                                       # moonlight along the ridge, as one unbroken line
        line = []
        for x in range(X0, X1 + 1):
            h = ridge(peaks, x, seed)
            if h >= 3:
                line.append((x + 0.5, WATER - h + 0.5))
            if (h < 3 or x == X1) and line:
                cv.polyline(line, 1.0, rim, 0.45)
                line = []

_BG = {}
def backdrop(scene):
    """Paper, sky, both ranges and their reflection: everything that does not move (computed once per scene)."""
    if scene in _BG:
        return _BG[scene]
    sc, cv = SCENES[scene], Canvas()
    viz_paper(cv, sc["paper"], 4)
    if scene == 0:
        dawn_glow(cv, (222, 120, 80), 0.0, 0.34, 8, 46)
        cv.dot(112, 17, 9.5, (196, 58, 40), 0.93)
    elif scene == 1:
        for r, a in ((20, 0.06), (16, 0.08), (13, 0.12)):
            cv.dot(111, 18, r, (190, 205, 235), a)
        cv.dot(111, 18, 10, (244, 238, 214))
        for x, y, r in ((108, 15, 2.4), (114, 21, 1.8), (113, 13, 1.2)):
            cv.dot(x, y, r, (206, 200, 186), 0.7)
    else:
        cv.dot(112, 17, 8.0, (250, 250, 252), 0.9)
    snow = (244, 246, 250) if scene == 2 else None
    rim = (150, 178, 224) if scene == 1 else None
    range_wash(cv, FAR, sc["far"], 0.66 * sc["k"], 30, 11, snow, rim)
    range_wash(cv, MAIN, sc["ink"], 0.96 * sc["k"], 37, 23, snow, rim)
    for y in range(WATER + 1, H):                        # reflection: the sky and peaks, mirrored, fading, broken
        src = 2 * WATER - y
        a = max(0.0, 0.55 - (y - WATER) * 0.020)
        if y % 4 == 3:
            a *= 0.35
        if a <= 0 or src < 0:
            continue
        shift = (0, 1, 0, -1)[y % 4]
        for x in range(X0 + 1, X1):
            i, j = (y * W + x) * 3, (src * W + x + shift) * 3
            for c in (0, 1, 2):
                cv.px[i + c] += int((cv.px[j + c] - cv.px[i + c]) * a)
    _BG[scene] = bytes(cv.px)
    return _BG[scene]

def dawn_glow(cv, color, a0, a1, y0, y1):
    """A wash of colour whose strength grows from a0 at y0 to a1 at y1 (the dawn glow)."""
    for y in range(y0, y1):
        a = a0 + (a1 - a0) * (y - y0) / float(y1 - y0)
        for x in range(X0, X1 + 1):
            cv.blend(x, y, color, a)

def mist(cv, t, color):
    """Two bands of fog drifting against each other."""
    for y0, half, speed, seed, k in ((47, 6, 1.3, 31, 0.72), (59, 4, -0.9, 41, 0.80)):
        for x in range(X0, X1 + 1):
            n = viz_noise((x + t * speed) / 21.0, seed)
            a = k * max(0.0, n * 1.7 - 0.45)
            if a <= 0:
                continue
            for y in range(y0 - half, y0 + half + 1):
                f = 1 - ((y - y0) / (half + 0.5)) ** 2
                cv.blend(x, y, color, min(0.92, a * f))

def pine(cv, scene):
    """The rock and leaning pine in the foreground."""
    sc = SCENES[scene]
    ink = sc["ink"]
    rock = [(21, 55), (27, 57), (31, 63), (37, 66), (41, 73), (47, 76), (56, 86), (21, 86)]
    viz_poly(cv, rock, ink, 0.93)
    for k in range(14):
        x, y = 23 + int(viz_rand(k, 71) * 20), 66 + int(viz_rand(k, 72) * 18)
        cv.polyline([(x, y), (x + 2, y + 4)], 1.2, sc["paper"], 0.30)
    if scene == 2:
        cv.polyline([(21, 55.5), (27, 57.5), (31, 63), (37, 66.5), (41, 73), (47, 76.5)], 2.2, (246, 248, 252))
    cv.polyline([(27, 60), (29, 49), (35, 41), (33, 33), (36, 23)], 2.8, ink)
    cv.polyline([(34, 40), (43, 35), (55, 33)], 1.8, ink)
    cv.polyline([(34, 33), (27, 28), (23, 28)], 1.4, ink)
    cv.polyline([(33, 45), (41, 46), (47, 49)], 1.3, ink)
    for n, (cx, cy, w) in enumerate(((37, 20, 12), (53, 30, 11), (43, 37, 8), (25, 25, 8), (47, 47, 8))):
        pts = [(cx + w * math.cos(a * math.pi / 8), cy + (4.2 if math.sin(a * math.pi / 8) < 0 else 1.6)
                * math.sin(a * math.pi / 8)) for a in range(16)]
        viz_poly(cv, pts, ink, 0.88)
        for k in range(int(w)):
            x = cx - w + 2 * k + 1
            cv.polyline([(x, cy), (x + (x - cx) * 0.18, cy + 2.4 + viz_rand(k, n) * 1.6)], 1.0, ink, 0.8)
        if scene == 2:
            cv.polyline([(cx - w * 0.7, cy - 2.6), (cx, cy - 4.4), (cx + w * 0.7, cy - 2.6)], 1.8, (248, 250, 254))

BOAT_LO, BOAT_HI = 58, 108                          # the boat poles to and fro on the open water, clear of the rock

def boat_at(t):
    """Where the boat is at second t: (x, d) with d = 1 while it moves left and -1 on the way back."""
    span = BOAT_HI - BOAT_LO
    v = (t * 1.1 + 18) % (2 * span)
    return (BOAT_HI - v, 1) if v < span else (BOAT_LO + v - span, -1)

def boat(cv, t, scene):
    bx, d = boat_at(t)
    by = 72 + (1 if int(t) % 6 >= 3 else 0)
    ink = (2, 4, 10) if scene == 1 else (24, 24, 30)

    def pts(*offs):
        return [(bx + d * dx, by + dy) for dx, dy in offs]
    lx = bx - d * 10
    if scene == 1:                                          # the lantern and its light on the water
        for r, a in ((9, 0.10), (6, 0.16), (3.5, 0.3)):
            cv.dot(lx, by - 6, r, (255, 160, 60), a)
        for i, y in enumerate(range(by + 4, H, 3)):
            w = 4 - i * 0.5 + (int(t) + i) % 2
            cv.polyline([(lx - w / 2.0, y), (lx + w / 2.0, y)], 1.3, (255, 176, 80), 0.75 - i * 0.14)
    viz_poly(cv, pts((-12, -2), (14, -3), (8, 3), (-7, 3)), ink)
    viz_poly(cv, pts((-7, -2), (-6, -6), (-3, -8), (1, -8), (3, -6), (4, -2)), ink, 0.86)            # reed awning
    viz_poly(cv, pts((5, -3), (6, -9), (9, -9), (10, -3)), ink)
    viz_poly(cv, pts((3, -9), (7.5, -13), (12, -9)), ink)                                            # conical hat
    cv.polyline(pts((9, -7), (17, 5)), 1.0, ink)
    if scene == 2:
        cv.polyline(pts((-6, -6.5), (-3, -8.4), (1, -8.4), (3, -6.5)), 1.4, (248, 250, 254))
    if scene == 1:
        cv.dot(lx, by - 6, 1.8, (255, 214, 130))
        cv.polyline([(lx, by - 4), (lx, by - 1)], 1.0, ink)
    for i, (dx, w) in enumerate(((-2, 20), (3, 12), (0, 6))):                             # its shadow on the water
        cv.polyline(pts((dx - w / 2.0, 6 + i * 3), (dx + w / 2.0, 6 + i * 3)), 1.0, ink, 0.45 - i * 0.12)

def seal(cv, x, y, size=12):
    """A red chop with the character for mountain cut into it."""
    cv.rrect(x, y, size, size, 2, (176, 42, 30))
    cut = (246, 232, 208)
    cv.rect(x + 5, y + 2, 2, 8, cut)
    cv.rect(x + 2, y + 5, 2, 5, cut)
    cv.rect(x + 8, y + 5, 2, 5, cut)
    cv.rect(x + 2, y + 8, 8, 2, cut)

class App:
    def __init__(self, now=time.monotonic, persist=True):
        self.now, self.persist = now, persist
        saved = load_settings({"scene": 0}) if persist else {"scene": 0}
        self.scene = saved["scene"] % len(SCENES)
        self.t0 = now()
        self.hint_until = self.t0 + 4

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key in ("F13", "F14"):
            self.scene = (self.scene + (1 if key == "F13" else -1)) % len(SCENES)
            self.hint_until = self.now() + 3
            if self.persist:
                save_settings({"scene": self.scene})

    def snapshot(self):
        now = self.now()
        return {"scene": self.scene, "t": int(now - self.t0), "hint": now < self.hint_until}

def render(s):
    cv, scene, t = Canvas(), s["scene"], s["t"]
    sc = SCENES[scene]
    cv.px[:] = backdrop(scene)
    mist(cv, t, sc["paper"])
    if scene == 1:                                          # moonlight broken on the water
        for i, y in enumerate(range(WATER + 3, H - 1, 3)):
            w = 3 + viz_noise(t * 0.7 + i * 3.1, 8) * 11
            x = 111 + (viz_noise(t * 0.5 + i * 1.7, 9) - 0.5) * 7
            cv.polyline([(x - w / 2, y), (x + w / 2, y)], 1.2, (222, 222, 210), 0.75 - i * 0.07)
    elif scene == 0:
        for i, y in enumerate(range(WATER + 3, H - 6, 4)):
            w = 3 + viz_noise(t * 0.6 + i * 3.1, 8) * 8
            x = 112 + (viz_noise(t * 0.4 + i * 1.7, 9) - 0.5) * 6
            cv.polyline([(x - w / 2, y), (x + w / 2, y)], 1.0, (196, 70, 46), 0.55 - i * 0.08)
    for i in range(9):                                      # ripples
        x = 46 + (viz_rand(i, 61) * 82 + t * (0.6 + viz_rand(i, 62))) % 86
        y = WATER + 4 + int(viz_rand(i, 63) * 21)
        cv.polyline([(x, y), (x + 4 + viz_rand(i, 64) * 6, y)], 1.0, sc["far"] if scene != 1 else (110, 135, 180), 0.55)
    boat(cv, t, scene)
    pine(cv, scene)
    if scene == 0:
        for i in range(3):
            x = 56 + (t * 2.2 + i * 8 + viz_rand(i, 3) * 5) % 62
            y = 9 + (i * 5) % 9
            up = 2 if (t + i) % 2 else 0
            cv.polyline([(x, y + up - 1), (x + 3, y + 2), (x + 6, y + up - 1)], 1.1, (48, 42, 40))
    elif scene == 1:
        for i in range(14):
            x, y = 24 + int(viz_rand(i, 5) * 74), 2 + int(viz_rand(i, 6) * 20)
            if ridge(MAIN, x, 23) < WATER - y - 2 and ridge(FAR, x, 11) < WATER - y - 2 and not (25 <= x <= 50 and y > 13):
                cv.blend(x, y, (236, 238, 255), 0.45 + 0.4 * viz_noise(t * 0.4 + i, 7))
    else:
        for i in range(52):
            y = (viz_rand(i, 2) * 90 + t * (2.5 + 3 * viz_rand(i, 3))) % 90 - 2
            x = X0 + (viz_rand(i, 4) * VIZ_W + 3 * math.sin(t * 0.5 + i)) % VIZ_W
            r = 0.7 + viz_rand(i, 5) * 0.9
            cv.dot(x + 0.5, y + 0.7, r, (112, 126, 150), 0.5)
            cv.dot(x, y, r, (255, 255, 255))
    viz_clip(cv)
    seal(cv, 124, 71)
    if s["hint"]:
        text = sc["name"] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 2, w, 11, 5, (20, 20, 24), 0.82)
        csmooth(cv, text, 4, 7, (244, 236, 218))
    return cv

def previews():
    return [("1_dawn.png", {"scene": 0, "t": 4, "hint": False}),
            ("2_moon.png", {"scene": 1, "t": 31, "hint": False}),
            ("3_snow.png", {"scene": 2, "t": 79, "hint": False})]

def demo():
    frames = []
    for scene in range(3):
        for i in range(6):
            frames.append({"scene": scene, "t": scene * 34 + i * 5, "hint": i == 0 and scene > 0})
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("inkmountain sim:", name, "got", got, "want", want)
    clock = [100.0]
    a = App(now=lambda: clock[0], persist=False)
    check("chord keys only", sorted(KEYS), [0x7C, 0x7D])
    check("F12 left alone", QUIT_KEY, False)
    check("start", a.snapshot(), {"scene": 0, "t": 0, "hint": True})
    clock[0] += 9.7
    check("later", a.snapshot(), {"scene": 0, "t": 9, "hint": False})
    a.on_key("F13")
    check("next", (a.scene, a.snapshot()["hint"]), (1, True))
    a.on_key("F14"); a.on_key("F14")
    check("wraps", a.scene, 2)
    a.on_key("F9")
    check("other keys ignored", a.scene, 2)
    for scene in range(3):
        for t in (0, 3, 57, 100000):
            cv = render({"scene": scene, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (scene, t), max(side), 0)
    xs = [boat_at(t) for t in range(400)]
    check("boat stays on open water", all(BOAT_LO <= x <= BOAT_HI for x, _ in xs), True)
    check("boat turns round", sorted(set(d for _, d in xs)), [-1, 1])
    check("three previews", len(previews()), 3)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("inkmountain sim: %s" % ("ok" if ok else "FAILED"))
    return ok
