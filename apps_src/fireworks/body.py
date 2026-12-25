"""ROG AZOTH II night fireworks: shells rising and bursting over a silhouette.

Peonies, rings, golden willows and double bursts bloom over one of three views: a harbour bridge with its
reflection, a hillside where people sit watching, or a city with a tall tower.
Keys (chords only, normal typing is untouched):
  INS+Right next view   INS+Left previous view   INS+Esc quit
Everything is drawn on the PC; no network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}          # chord-only codes: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("HARBOUR", "HILLSIDE", "CITY")
PACES = {"calm": 2.2, "normal": 1.25, "festive": 0.75}      # seconds between shells
RISE, LIFE = 1.1, 3.4
COLOURS = (((255, 70, 110), (255, 190, 200)), ((80, 220, 255), (210, 250, 255)), ((120, 255, 130), (240, 255, 190)),
           ((200, 120, 255), (255, 190, 255)), ((255, 150, 40), (255, 236, 150)), ((255, 220, 90), (255, 255, 225)),
           ((90, 130, 255), (255, 120, 190)))
KINDS = ("peony", "ring", "willow", "double", "peony", "double")


def shell(n, gap):
    """Everything about shell number n: when it goes up, where it bursts, how and in which colours."""
    return {"at": n * gap + viz_rand(n, 1) * min(0.6, gap * 0.5), "x": 40 + (n * 37 + int(viz_rand(n, 2) * 23)) % 81,
            "y": 15 + int(viz_rand(n, 3) * 20), "kind": KINDS[int(viz_rand(n, 4) * len(KINDS))],
            "colour": COLOURS[int(viz_rand(n, 5) * len(COLOURS))], "size": 0.8 + 0.4 * viz_rand(n, 6)}


def active(t, gap):
    """The shells in the air at time t: (number, shell, seconds since its burst; negative while it rises)."""
    out = []
    for n in range(int((t - RISE - LIFE - 1) / gap), int((t + 1) / gap) + 1):
        s = shell(n, gap)
        age = t - s["at"] - RISE
        if -RISE <= age < LIFE:
            out.append((n, s, age))
    return out


def _spark(cv, x, y, colour, a, big=False):
    xi, yi = int(x), int(y)
    if X0 <= xi <= X1:
        cv.blend(xi, yi, colour, a)
        if big:
            cv.blend(xi + 1 if xi < X1 else xi, yi, colour, a * 0.8)
            cv.blend(xi, yi + 1, colour, a * 0.8)
            cv.blend(xi + 1 if xi < X1 else xi, yi + 1, colour, a * 0.55)


def _burst(cv, n, s, age):
    cx, cy, kind, size = s["x"], s["y"], s["kind"], s["size"]
    main, light = s["colour"]
    if kind == "willow":
        main, light = (255, 180, 60), (255, 240, 180)
    k, gravity = (1.5, 6.5) if kind == "willow" else (2.3, 3.2)
    fade = max(0.0, 1.0 - (age / LIFE) ** 2)
    glow = (1 - math.exp(-k * age)) / k                           # a faint haze as wide as the burst, fading with it
    cv.dot(cx, cy, 4 + glow * 34 * size, main, 0.13 * fade * max(0.0, 1 - age / 2.6))
    if age < 0.7:                                                 # and the bright heart where it opened
        cv.dot(cx, cy, 3 + 5 * age, light, 0.6 * (1 - age / 0.7))
    if kind == "ring":
        groups = ((30, 50.0, main, 0.0),)
    elif kind == "double":
        groups = ((28, 54.0, main, 0.0), (14, 27.0, light, 0.2))
    elif kind == "willow":
        groups = ((26, 36.0, main, 0.0), (10, 20.0, light, 0.1))
    else:
        groups = ((38, 52.0, main, 0.0), (14, 30.0, light, 0.3))
    trail = ((0.0, 1.0), (0.04, 0.85), (0.08, 0.7), (0.13, 0.55), (0.19, 0.42), (0.26, 0.3), (0.34, 0.2))
    if kind == "willow":
        trail = ((0.0, 1.0), (0.07, 0.8), (0.15, 0.7), (0.24, 0.6), (0.35, 0.5), (0.48, 0.4), (0.63, 0.3), (0.8, 0.22),
                 (1.0, 0.15))
    tilt = 0.45 + 0.5 * viz_rand(n, 8)
    for count, speed, colour, turn in groups:
        for i in range(count):
            a = 2 * math.pi * (i + turn) / count
            v = speed * size
            if kind != "ring":
                v *= 0.72 + 0.28 * viz_rand(n * 97 + i, 9)
                a += (viz_rand(n * 89 + i, 10) - 0.5) * 0.25
            dx, dy = math.cos(a) * v, math.sin(a) * v * (tilt if kind == "ring" else 1.0)
            if age > 2.0 and viz_rand(i + int(age * 7) * 31, n) < 0.35:
                continue                                          # dying sparks crackle out
            for back, alpha in trail:
                old = age - back
                if old < 0:
                    break
                reach = (1 - math.exp(-k * old)) / k
                col = light if back == 0.0 and age < 1.2 else colour
                _spark(cv, cx + dx * reach, cy + dy * reach + gravity * old * old, col, alpha * fade,
                       back == 0.0 and age < 2.1 or back == 0.04 and age < 1.3)


def _rocket(cv, n, s, age, ground):
    """The shell on its way up: a wobbling trail of sparks."""
    f = 1.0 + age / RISE                                          # 0 at launch, 1 at the burst
    if f < 0:
        return
    for k in range(9):
        g = f - k * 0.035
        if g < 0:
            break
        y = ground + (s["y"] - ground) * (1 - (1 - g) ** 2)
        x = s["x"] + math.sin(g * 11 + n) * 1.2
        _spark(cv, x, y, (255, 214, 140) if k else (255, 255, 235), 1.0 - k / 9.5, k == 0)


def _sky(cv, t, shells):
    viz_vgrad(cv, ((3, 4, 20), (12, 14, 48), (38, 28, 72)), 0, 66)
    viz_stars(cv, t, 26, area=(X0, 0, VIZ_W, 44))
    tint, best = (120, 110, 190), 0.0
    for n, s, age in shells:                                      # the sky catches the colour of the freshest burst
        power = (1 - age / LIFE) if age >= 0 else 0.0
        if power > best:
            tint, best = s["colour"][0], power
    viz_shade(cv, 1.0 + 0.18 * best, range(0, 66))
    return viz_mix((90, 90, 140), tint, best)


def _fire(cv, shells, ground):
    for n, s, age in shells:
        if age < 0:
            _rocket(cv, n, s, age, ground)
        else:
            _burst(cv, n, s, age)


def _harbour(cv, t, shells, lit):
    _fire(cv, shells, 60)
    for x in range(X0 + 1, X1, 4):                                # the far shore and its lights
        tall = 2 + int(viz_rand(x, 21) * 6)
        cv.rect(x - 1, 62 - tall, 4, tall, (10, 10, 24))
        if viz_rand(x, 22) < 0.6:
            cv.pset(x, 61 - int(viz_rand(x, 23) * (tall - 1)), (255, 206, 120))
    ink = (6, 6, 14)
    for x0, x1, x2, y0, y2 in ((X0, 33, 46, 52, 37), (46, 80, 114, 37, 37), (114, 127, X1, 37, 52)):
        pts = []
        for i in range(17):
            u = i / 16.0
            x = x0 + (x2 - x0) * u
            if x0 == 46:
                y = y0 + 17 * (1 - (2 * u - 1) ** 2)
            else:
                y = y0 + (y2 - y0) * (u * u if y2 < y0 else 1 - (1 - u) * (1 - u))
            pts.append((x, y))
            if i % 2 == 0:
                cv.rect(int(x), int(y), 1, max(0, 58 - int(y)), viz_mix(ink, lit, 0.22))
        cv.polyline(pts, 1.4, viz_mix(ink, lit, 0.35))
        for i in range(1, 16, 2):
            x, y = pts[i]
            cv.pset(int(x), int(y), (255, 232, 170))
    for x in (45, 112):
        cv.rect(x, 34, 3, 29, ink)
        cv.rect(x + (2 if x < 80 else 0), 34, 1, 29, viz_mix(ink, lit, 0.5))
        cv.pset(x + 1, 33, (255, 80, 70))
    cv.rect(X0, 58, VIZ_W, 4, ink)
    cv.rect(X0, 58, VIZ_W, 1, viz_mix(ink, lit, 0.55))
    car = int(X0 + (t * 9) % VIZ_W)
    cv.rect(car, 56, 3, 2, (255, 240, 200))
    table = bytes(min(255, int(v * 0.8)) for v in range(256))     # the water mirrors everything, in ripples
    n = VIZ_W * 3
    for y in range(63, H):
        d = y - 63
        sy = 61 - int(d * 2.1)
        if sy < 0:
            break
        row = cv.px[(sy * W + X0) * 3:(sy * W + X0) * 3 + n].translate(table)
        dx = int(round(math.sin(d * 2.1 + t * 2.4) * (0.6 + d * 0.13))) * 3
        row = row[dx:] + row[:dx]
        if d % 4 == 3:
            row = row.translate(table).translate(table)
        j = (y * W + X0) * 3
        cv.px[j:j + n] = bytes(max(a, b) for a, b in zip(row, bytes((34, 14, 6)) * VIZ_W))
    cv.rect(X0, 62, VIZ_W, 1, (4, 4, 10))


def _person(cv, x, y, lit, sway=0):
    """Somebody sitting on the grass, seen from behind, with the light of the sky on head and shoulders."""
    ink = (3, 4, 8)
    cv.rrect(x - 6, y - 9, 13, 12, 5, viz_mix(ink, lit, 0.75))
    cv.rrect(x - 6, y - 8, 13, 12, 5, ink)
    cv.dot(x + 0.5 + sway, y - 13, 4.6, viz_mix(ink, lit, 0.75))
    cv.dot(x + 0.5 + sway, y - 12.2, 4.4, ink)


def _hillside(cv, t, shells, lit):
    _fire(cv, shells, 64)
    for base, amp, width, seed, col in ((58, 14, 23.0, 31, (16, 18, 42)), (67, 9, 17.0, 33, (7, 12, 24))):
        for x in range(X0, X1 + 1):
            top = base - amp * viz_noise(x / width, seed)
            y = int(top)
            cv.blend(x, y, col, 1 - (top - y))
            cv.rect(x, y + 1, 1, H - y - 1, col)
    for x in range(X0 + 3, X1, 5):                                # the village down in the valley
        if viz_rand(x, 35) < 0.7:
            cv.pset(x + int(viz_rand(x, 36) * 4), 61 + int(viz_rand(x, 37) * 9), (255, 196, 100))
    for px, tall in ((27, 34), (36, 22), (133, 40), (123, 24)):
        foot = 78
        for k in range(4):
            y = foot - tall + k * tall // 5
            w = 3 + k * 2 * tall / 34.0
            viz_poly(cv, [(px, y), (px + w, y + tall * 0.34), (px - w, y + tall * 0.34)], (2, 6, 10))
        cv.rect(px - 1, foot - 8, 3, 8, (2, 6, 10))
    cv.polyline([(X0, 80), (50, 74), (90, 72), (X1, 78)], 1.0, viz_mix((4, 10, 12), lit, 0.5))
    viz_poly(cv, [(X0, 80), (50, 74), (90, 72), (X1 + 1, 78), (X1 + 1, H), (X0, H)], (4, 9, 11))
    viz_poly(cv, [(56, 78), (100, 77), (108, H), (50, H)], viz_mix((60, 20, 30), lit, 0.2))        # the blanket
    for x in range(62, 104, 9):
        cv.polyline([(x, 78), (x + 2, H)], 1.0, (110, 50, 60), 0.6)
    _person(cv, 68, 79, lit, (0, 0, 0, 1)[int(t) % 4])
    _person(cv, 82, 80, lit, -1 if int(t / 3) % 2 else 0)
    cv.dot(96, 76, 7, (255, 170, 60), 0.28)                       # a paper lantern
    cv.rrect(93, 72, 7, 9, 3, (255, 196, 110))
    cv.rect(94, 71, 5, 1, (90, 40, 20))
    cv.rect(94, 81, 5, 1, (90, 40, 20))


def _city(cv, t, shells, lit):
    _fire(cv, shells, 66)
    for x0, pitch, lo, hi, body, share, seed in ((X0 - 3, 14, 48, 64, (16, 18, 46), 0.12, 51),
                                                  (X0 - 6, 19, 60, 76, (6, 7, 18), 0.24, 53)):
        for i in range(10):
            x = x0 + i * pitch
            top = lo + int(viz_rand(i, seed) * (hi - lo))
            a, b = max(X0, x), min(X1 + 1, x + pitch - 2)
            if b <= a:
                continue
            cv.rect(a, top, b - a, H - top, body)
            cv.rect(a, top, b - a, 1, viz_mix(body, lit, 0.5))
            for wy in range(top + 3, H - 2, 4):
                for wx in range(x + 2, x + pitch - 4, 4):
                    r = viz_rand(wx * 57 + wy, seed + (int(t / 9 + wx) % 5 == 0))
                    if r < share and X0 <= wx < X1:
                        cv.rect(wx, wy, 2, 2, (255, 214, 120) if r * 40 % 2 < 1.4 else (140, 210, 255))
    ink = (5, 6, 15)                                              # the tower
    viz_poly(cv, [(102, H), (108, 34), (112, 34), (118, H)], ink)
    viz_poly(cv, [(103, 40), (117, 40), (114, 46), (106, 46)], ink)
    cv.rect(105, 42, 11, 2, viz_mix((255, 190, 90), lit, 0.35))
    cv.rect(109, 18, 2, 18, ink)
    cv.rect(108, 30, 4, 3, ink)
    cv.polyline([(102.5, H), (108, 34), (109.5, 19)], 1.0, lit, 0.55)
    for y in range(52, H, 7):
        cv.pset(110, y, (255, 222, 150))
    cv.dot(110, 18, 1.4, (255, 70, 60) if int(t) % 2 else (150, 40, 36))


def render(s):
    cv = Canvas()
    t, view = s["t"], s["view"]
    shells = active(t, PACES[s["pace"]])
    lit = _sky(cv, t, shells)
    (_harbour, _hillside, _city)[view](cv, t, shells, lit)
    if s["cap"]:
        name = VIEWS[view]
        w = text_width(name) + 12
        cv.rrect(CX - w // 2, 2, w, 11, 5, BLACK, 0.82)
        ctext(cv, name, 4, 1, (255, 226, 170))
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        st = load_settings({"view": 0}) if persist else {"view": 0}
        self.view = st["view"] % len(VIEWS)
        self.cap_until = now() + 5
        self.pace, self.opt_at = "normal", 0.0
        self._options()

    def _options(self):
        if self.persist:
            v = load_options({"pace": "normal"})["pace"]
            self.pace = v if v in PACES else "normal"

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        step = {"F13": 1, "F14": -1}.get(key)
        if step is None:
            return
        self.view = (self.view + step) % len(VIEWS)
        self.cap_until = self.now() + 4
        if self.persist:
            save_settings({"view": self.view})

    def snapshot(self):
        now = self.now()
        if now >= self.opt_at:
            self.opt_at = now + 3
            self._options()
        return {"t": int(now) % 86400, "view": self.view, "pace": self.pace, "cap": now < self.cap_until}


def _snap(view, t, cap=False, pace="normal"):
    return {"t": t, "view": view, "pace": pace, "cap": cap}


def previews():
    return [("1_harbour.png", _snap(0, 342)), ("2_hillside.png", _snap(1, 318)), ("3_city.png", _snap(2, 219))]


def demo():
    frames = []
    for view, start in enumerate((341, 317, 218)):               # a colourful moment for each view
        for i in range(8):
            frames.append(_snap(view, start + i * 0.5, cap=i < 2, pace="festive" if view == 2 else "normal"))
    return frames


def sim():
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, got, want)

    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    for pace, gap in PACES.items():
        seen = [len(active(t, gap)) for t in range(0, 200)]
        check("sky never empty " + pace, min(seen) >= 1, True)
        check("sky never crowded " + pace, max(seen) <= (LIFE + RISE) / gap + 2, True)
    check("same shell every time", shell(7, 1.25), shell(7, 1.25))
    check("bursts inside", all(X0 < shell(n, 1.25)["x"] < X1 for n in range(500)), True)
    clock = [100.0]
    a = App(now=lambda: clock[0], persist=False)
    check("start", (a.view, a.pace, a.snapshot()["cap"]), (0, "normal", True))
    a.on_key("F14")
    check("previous", a.view, 2)
    a.on_key("F13")
    a.on_key("F9")
    check("next", a.view, 0)
    clock[0] += 7.5
    s = a.snapshot()
    check("snapshot", (s["t"], s["cap"]), (107, False))
    slow = 0.0
    for view in range(3):
        for t in (0, 3.5, 12, 40, 86399):
            for pace in PACES:
                t0 = time.perf_counter()
                cv = render(_snap(view, t, t == 12, pace))
                slow = max(slow, time.perf_counter() - t0)
                black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                            not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
                check("safe area %d %s" % (view, t), black, True)
    check("render time", slow < 0.5, True)
    print("fireworks sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
