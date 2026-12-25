"""ROG AZOTH II Campfire (營火).

A crackling campfire under the stars: layered flames, rising embers, drifting smoke and warm light on whatever is
near. Three camps: a pine forest with someone toasting a marshmallow, a moonlit beach, and snow under an aurora.
Keys (only these are taken, normal typing is untouched):
  INS+RIGHT next camp   INS+LEFT previous camp   INS+ESC quit (F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # F13 / F14 exist on no real key: they only name the INS chords
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
CAMPS = ("FOREST", "BEACH", "AURORA")
FIRE_X = (84, 78, 72)                               # where the fire burns in each camp
BASE = 73                                           # the foot of the flames

def pine(cv, x, foot, h, color):
    """A pine as three stacked skirts."""
    w = h * 0.30
    for k in range(3):
        top = foot - h + k * h * 0.22
        bot = foot - h * 0.52 + k * h * 0.25
        half = w * (0.62 + 0.24 * k)
        viz_poly(cv, [(x, top), (x + half, bot), (x - half, bot)], color)
    cv.rect(int(x) - 1, int(foot - h * 0.12), 2, int(h * 0.12) + 1, color)

def forest(cv, t):
    viz_vgrad(cv, ((3, 5, 20), (10, 18, 48), (30, 40, 72)), 0, 68)
    for k in range(110):                                    # the Milky Way
        u = viz_rand(k, 31)
        x = X0 + u * VIZ_W
        y = 34 - u * 36 + (viz_rand(k, 32) - 0.5) * 17 * (0.4 + viz_rand(k, 33))
        if y >= 0:
            cv.dot(x, y, 3.4, (120, 130, 186), 0.045)
            cv.blend(int(x), int(y), (210, 214, 240), 0.12 + 0.36 * viz_rand(k, 34))
    viz_stars(cv, t * 0.6, 46, area=(X0, 0, VIZ_W, 46), shooting=True)
    for i in range(16):                                     # far treeline
        pine(cv, X0 + 4 + i * 8, 67, 13 + viz_rand(i, 41) * 10, (10, 24, 36))
    for x, h in ((23, 58), (33, 40), (135, 62), (123, 46), (112, 28)):
        pine(cv, x, 70, h, (3, 11, 16))
    viz_vgrad(cv, ((34, 24, 16), (12, 9, 8)), 66, 20)

def beach(cv, t):
    viz_vgrad(cv, ((8, 8, 36), (32, 26, 70), (120, 70, 96)), 0, 51)
    viz_stars(cv, t * 0.6, 50, area=(X0, 0, VIZ_W, 38), shooting=True)
    for r, a in ((15, 0.07), (11, 0.12)):
        cv.dot(46, 20, r, (220, 220, 255), a)
    cv.dot(46, 20, 8, (248, 240, 212))
    cv.dot(49.5, 18, 7.2, (28, 24, 64))                     # crescent
    viz_vgrad(cv, ((40, 40, 92), (8, 20, 48)), 51, 16)
    for i in range(5):                                      # moonlight on the sea
        y = 53 + i * 3
        w = 4 + viz_noise(t * 0.6 + i * 2.7, 3) * 12
        x = 46 + (viz_noise(t * 0.45 + i * 1.9, 4) - 0.5) * 8
        cv.polyline([(x - w / 2, y), (x + w / 2, y)], 1.2, (236, 226, 200), 0.8 - i * 0.12)
    surf = 65.5 + 1.6 * math.sin(t * 0.8)
    viz_vgrad(cv, ((96, 66, 54), (30, 20, 20)), 67, 19)
    pts = [(x, surf + 1.3 * math.sin(x / 7.0 + t * 0.9)) for x in range(X0, X1 + 2, 4)]
    cv.polyline(pts, 1.6, (190, 196, 232), 0.75)
    cv.polyline([(131, 70), (129, 52), (125, 38), (119, 28)], 3.0, (6, 6, 16))     # the palm
    for a, b in (((106, 26), (112, 20)), ((108, 37), (111, 27)), ((119, 14), (114, 18)), ((133, 15), (126, 18)),
                 ((139, 28), (131, 22)), ((133, 39), (130, 28))):
        cv.polyline([(119, 27), b, a], 2.4, (6, 6, 16))
        cv.polyline([(119, 29), (b[0], b[1] + 3), a], 1.2, (6, 6, 16))

def aurora(cv, t):
    viz_vgrad(cv, ((2, 6, 22), (8, 20, 44), (20, 40, 62)), 0, 68)
    viz_stars(cv, t * 0.6, 40, area=(X0, 0, VIZ_W, 40))
    for color, top, seed, tall, speed in (((60, 255, 150), 12, 5, 26, 0.28), ((150, 100, 255), 5, 9, 20, -0.2)):
        for x in range(X0, X1 + 1):
            y0 = top + 9 * math.sin(x / 23.0 + t * speed * 0.8 + seed) + 7 * viz_noise((x + t * 3 * speed) / 17.0, seed)
            k = 0.25 + 0.75 * viz_noise((x + t * 5 * speed) / 5.0, seed + 1)
            end = int(y0 + tall)
            for y in range(max(0, int(y0)), min(52, end)):
                f = (y - y0) / tall
                cv.blend(x, y, color, k * (f ** 2 if f > 0 else 0) * 0.82)
            cv.blend(x, end, color, k * 0.35)
    peak = [(21, 66), (21, 50), (37, 37), (50, 52), (64, 44), (80, 62), (98, 46), (112, 36), (128, 52), (139, 46), (139, 66)]
    viz_poly(cv, peak, (30, 46, 80))
    cv.polyline(peak[1:-1], 1.0, (112, 138, 178), 0.8)
    for cx, cy in ((37, 37), (112, 36), (64, 44)):
        viz_poly(cv, [(cx, cy), (cx + 9, cy + 10), (cx + 4, cy + 8), (cx, cy + 11), (cx - 4, cy + 7), (cx - 9, cy + 9)],
                 (150, 172, 204))
    for x, h in ((24, 30), (33, 20), (137, 24)):
        pine(cv, x, 68, h, (4, 16, 24))
    viz_vgrad(cv, ((112, 134, 172), (36, 48, 76)), 66, 20)
    viz_poly(cv, [(96, 74), (114, 48), (136, 74)], (176, 84, 40))          # the tent, lit from inside
    viz_poly(cv, [(114, 48), (136, 74), (126, 74)], (112, 50, 34))
    viz_poly(cv, [(107, 74), (114, 59), (120, 74)], (255, 196, 96))
    cv.polyline([(96, 74), (114, 48), (136, 74)], 1.2, (240, 150, 80))
    for i in range(22):                                                    # a few flakes
        y = (viz_rand(i, 2) * 86 + t * (2 + 2 * viz_rand(i, 3))) % 86
        cv.blend(X0 + int(viz_rand(i, 4) * VIZ_W + 2 * math.sin(t * 0.4 + i)) % VIZ_W, int(y), (235, 244, 255), 0.7)

_GLOW = {}
def glow(cv, fx, k):
    """Warm light round the fire, added to what is there; k flickers gently."""
    if fx not in _GLOW:
        cells = []
        for y in range(H):
            for x in range(X0, X1 + 1):
                d = math.hypot((x - fx) / 1.0, (y - (BASE - 7)) * (1.15 if y < BASE else 2.3))
                if d < 52:
                    cells.append(((y * W + x) * 3, (1 - d / 52.0) ** 2))
        _GLOW[fx] = cells
    px = cv.px
    for i, w in _GLOW[fx]:
        w *= k
        px[i] = min(255, px[i] + int(16 * w))
        px[i + 1] = min(255, px[i + 1] + int(62 * w))
        px[i + 2] = min(255, px[i + 2] + int(120 * w))

def tongue(cv, t, x, foot, half, tall, seed, color, a=1.0):
    """One flame: a leaf shape whose height and tip wander with the time."""
    h = tall * (0.66 + 0.62 * viz_noise(t * 0.83 + seed * 7.7, seed))
    sway = (viz_noise(t * 0.91 + seed * 3.1, seed + 20) - 0.5) * half * 2.4
    left, right = [], []
    for k in range(10):
        f = k / 9.0
        w = half * (1 - f) ** 0.9 * (0.75 + 0.9 * math.sin(math.pi * min(1.0, f * 1.35)) * (1 - f))
        cx = x + sway * f * f + 2.3 * math.sin(f * 5.5 - t * 2.2 + seed) * f * (1 - f * 0.3)
        y = foot - h * f
        left.append((cx - w, y))
        right.append((cx + w, y))
    viz_poly(cv, left + right[::-1], color, a)

def log(cv, x0, y0, x1, y1):
    cv.polyline([(x0, y0), (x1, y1)], 6.2, (62, 32, 16))
    cv.polyline([(x0, y0 - 1.8), (x1, y1 - 1.8)], 1.4, (150, 76, 30))
    for x, y in ((x0, y0), (x1, y1)):
        cv.dot(x, y, 3.1, (196, 134, 78))
        cv.ring(x, y, 1.6, 0.9, (120, 70, 38))

def fire(cv, t, fx):
    for i in range(6):                                      # smoke
        age = (t * 0.6 + i * 2.0) % 12.0 / 12.0
        x = fx + 9 * math.sin(age * 4 + i) * age + age * 10
        cv.dot(x, BASE - 30 - age * 42, 2.5 + age * 5, (150, 140, 150), 0.14 * (1 - age))
    for dx, half, tall, seed in ((-9, 6, 24, 1), (9, 6, 23, 2), (-3, 8, 37, 3), (4, 7, 31, 4)):
        tongue(cv, t, fx + dx, BASE - 1, half, tall, seed, (222, 54, 14), 0.92)
    for dx, half, tall, seed in ((-7, 4.5, 17, 5), (6, 4.5, 18, 6), (0, 7, 29, 7)):
        tongue(cv, t, fx + dx, BASE, half, tall, seed, (255, 130, 20))
    for dx, half, tall, seed in ((-3, 4, 17, 8), (3, 3.6, 15, 9)):
        tongue(cv, t, fx + dx, BASE, half, tall, seed, (255, 204, 52))
    tongue(cv, t, fx, BASE + 1, 3.2, 10, 10, (255, 246, 196))
    log(cv, fx - 14, BASE + 4, fx + 11, BASE - 3)
    log(cv, fx + 14, BASE + 4, fx - 11, BASE - 3)
    for k in range(9):                                      # the ring of stones, lit on the inner side
        x = fx - 20 + k * 5
        y = BASE + 6 + 2.2 * math.sin(math.pi * k / 8.0)
        cv.dot(x, y, 3.0, (60, 54, 58))
        cv.dot(x + (fx - x) * 0.05, y - 1.0, 1.8, (196, 104, 56), 0.75)
    viz_embers(cv, t, 24, area=(fx - 20, 4, 40, BASE - 8), fire=False)

def camper(cv, t, fx):
    """Someone on a log, toasting a marshmallow."""
    dark, rim = (40, 24, 30), (244, 132, 52)
    log(cv, 36, 76, 53, 76)
    viz_poly(cv, [(39, 73), (40, 61), (44, 58), (49, 60), (52, 67), (51, 74)], dark)
    cv.polyline([(46, 72), (57, 66), (60, 77)], 4.4, dark)
    cv.dot(47, 53, 4.6, dark)
    viz_poly(cv, [(42.5, 52), (43.5, 48), (48, 46.5), (51.5, 49), (52, 52)], (150, 36, 46))        # beanie
    cv.dot(46.5, 46.5, 1.6, (226, 210, 196))
    cv.polyline([(47, 61), (53, 66), (57, 63)], 2.6, dark)
    tip = (fx - 17, 56 + (1 if t % 8 >= 4 else 0))
    cv.polyline([(55, 65), tip], 1.0, (170, 120, 70))
    cv.rrect(int(tip[0]) - 2, int(tip[1]) - 2, 5, 4, 2, (255, 236, 208))
    cv.polyline([(51.3, 54), (50.5, 57)], 1.1, rim, 0.9)
    cv.polyline([(49, 60), (52, 66.5), (51.5, 72)], 1.1, rim, 0.85)
    cv.polyline([(48, 69), (57, 64), (61.5, 75)], 1.0, rim, 0.7)
    cv.polyline([(38.5, 72), (39.5, 61), (43, 58)], 1.0, (96, 112, 160), 0.8)        # cool night light on the back

class App:
    def __init__(self, now=time.monotonic, persist=True):
        self.now, self.persist = now, persist
        saved = load_settings({"camp": 0}) if persist else {"camp": 0}
        self.camp = saved["camp"] % len(CAMPS)
        self.t0 = now()
        self.hint_until = self.t0 + 4

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key in ("F13", "F14"):
            self.camp = (self.camp + (1 if key == "F13" else -1)) % len(CAMPS)
            self.hint_until = self.now() + 3
            if self.persist:
                save_settings({"camp": self.camp})

    def snapshot(self):
        now = self.now()
        return {"camp": self.camp, "t": int(now - self.t0), "hint": now < self.hint_until}

def render(s):
    cv, camp, t = Canvas(), s["camp"], s["t"]
    fx = FIRE_X[camp]
    (forest, beach, aurora)[camp](cv, t)
    glow(cv, fx, 0.9 + 0.16 * viz_noise(t * 0.9, 12))
    if camp == 0:
        camper(cv, t, fx)
    fire(cv, t, fx)
    viz_clip(cv)
    if s["hint"]:
        text = CAMPS[camp] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 2, w, 11, 5, (10, 8, 12), 0.85)
        csmooth(cv, text, 4, 7, (255, 226, 190))
    return cv

def previews():
    return [("1_forest.png", {"camp": 0, "t": 1, "hint": False}),
            ("2_beach.png", {"camp": 1, "t": 8, "hint": False}),
            ("3_aurora.png", {"camp": 2, "t": 14, "hint": False})]

def demo():
    frames = []
    for camp in range(3):
        for i in range(6):
            frames.append({"camp": camp, "t": camp * 6 + i, "hint": i == 0 and camp > 0})
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("campfire sim:", name, "got", got, "want", want)
    clock = [10.0]
    a = App(now=lambda: clock[0], persist=False)
    check("chord keys only", sorted(KEYS), [0x7C, 0x7D])
    check("F12 left alone", QUIT_KEY, False)
    check("start", a.snapshot(), {"camp": 0, "t": 0, "hint": True})
    clock[0] += 6.5
    check("later", a.snapshot(), {"camp": 0, "t": 6, "hint": False})
    a.on_key("F13")
    check("next", (a.camp, a.snapshot()["hint"]), (1, True))
    a.on_key("F14"); a.on_key("F14")
    check("wraps", a.camp, 2)
    for camp in range(3):
        for t in (0, 1, 500, 100000):
            cv = render({"camp": camp, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (camp, t), max(side), 0)
        a0, a1 = (render({"camp": camp, "t": t, "hint": False}).px for t in (3, 4))
        check("the fire moves %d" % camp, a0 != a1, True)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("campfire sim: %s" % ("ok" if ok else "FAILED"))
    return ok
