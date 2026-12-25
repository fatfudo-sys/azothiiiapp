"""ROG AZOTH II synthwave road: an endless retro drive under a striped sun.

Three scenes on a perspective road: a sunset drive past palm trees with a car in front, a midnight city with street
lamps rushing overhead, and a wireframe valley with a turning crystal. The road, the grid and the roadside move.
Keys (chords only, normal typing is untouched):
  INS+Right next scene   INS+Left previous scene   INS+Esc quit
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
SCENES = ("SUNSET DRIVE", "MIDNIGHT CITY", "WIRE VALLEY")
SPEEDS = {"slow": 0.55, "cruise": 1.0, "fast": 1.45}
# Things that repeat along the road: (distance moved per second at cruise, spacing). A frame is one second, so a move
# of half a spacing or more is seen as standing still or driving backwards; sim() keeps every speed below that.
CROSS, DASH, PALM, POLE = (0.31, 1.1), (0.27, 1.0), (0.5, 2.0), (0.45, 1.75)
HZ = 44                                     # the horizon row
DEEP = H - HZ


def _curve(t):
    return 17.0 * math.sin(t * 0.11) * (0.6 + 0.4 * math.sin(t * 0.047))


def _centre(d, bend):
    """Screen x of the middle of the road at nearness d (0 = horizon, 1 = bottom row)."""
    return CX + bend * (1.0 - d) * (1.0 - d)


def _span(cv, x0, x1, y, color):
    a, b = max(X0, int(x0 + 0.5)), min(X1 + 1, int(x1 + 0.5))
    if b > a:
        cv.rect(a, y, b - a, 1, color)


def _sun(cv, cx, cy, r, cols, t, floor=HZ):
    """The striped disc: gaps drift down and widen towards the bottom."""
    for y in range(max(0, cy - r), min(floor, cy + r + 1)):
        d = y - cy + 0.5
        if abs(d) >= r:
            continue
        low = d + r * 0.2
        if low > 0 and (low - t * 1.6) % 6.0 < 1.0 + 2.2 * low / (r * 1.2):
            continue
        half = (r * r - d * d) ** 0.5
        col = viz_ramp(cols, (d + r) / (2.0 * r))
        _span(cv, cx - half, cx + half, y, col)
        for x, f in ((cx - half, 0.5), (cx + half, 0.5)):
            if X0 <= x - 0.5 <= X1:
                cv.blend(int(x - 0.5 if x < cx else x + 0.5), y, col, f)


def _road(cv, t, bend, ground, grid, asphalt, edge, dash):
    """The floor: a scrolling neon grid with the road on it. asphalt=None leaves the grid alone."""
    for y in range(HZ, H):
        d = (y - HZ + 0.5) / DEEP
        cv.rect(X0, y, VIZ_W, 1, viz_mix(ground[0], ground[1], d))
    for y in range(HZ + 2, H):
        d = (y - HZ + 0.5) / DEEP
        step = 34.0 * d
        cx = _centre(d, bend)
        if step >= 3:
            for k in range(-int((cx - X0) / step) - 1, int((X1 - cx) / step) + 2):
                x = int(cx + k * step)
                if X0 <= x <= X1:
                    cv.blend(x, y, grid, 0.25 + 0.6 * d)
    for k in range(5):                                            # the cross lines come towards us, fading far away
        z = 1.0 + (k * CROSS[1] - t * CROSS[0]) % (5 * CROSS[1])
        y = HZ + int(DEEP / z)
        if y < H:
            cv.rect(X0, y, VIZ_W, 1, viz_mix(viz_mix(ground[0], ground[1], 1.0 / z), grid, 1.35 / z - 0.05))
    if asphalt is None:
        return
    for y in range(HZ, H):
        d = (y - HZ + 0.5) / DEEP
        z = 1.0 / d
        cx, half = _centre(d, bend), 3.0 + 45.0 * d
        _span(cv, cx - half, cx + half, y, asphalt)
        w = 1.0 + 2.2 * d
        _span(cv, cx - half - w, cx - half, y, edge)
        _span(cv, cx + half, cx + half + w, y, edge)
        if z < 7 and (z * 0.9 + t * DASH[0]) % DASH[1] < 0.5:
            _span(cv, cx - 0.4 - 1.6 * d, cx + 0.4 + 1.6 * d, y, dash)
    cv.rect(X0, HZ, VIZ_W, 1, viz_mix(grid, LABEL, 0.5))


def _palm(cv, x, y, h, side):
    ink = (12, 2, 20)
    lean = -side * h * 0.16
    top = (x + lean, y - h)
    cv.polyline([(x, y), (x + lean * 0.3, y - h * 0.55), top], max(1.0, h * 0.085), ink)
    for dx, dy, mx, my in ((-0.44, 0.10, -0.24, -0.16), (0.44, 0.10, 0.24, -0.16), (-0.36, -0.16, -0.17, -0.24),
                           (0.36, -0.16, 0.17, -0.24), (-0.14, 0.24, -0.20, -0.02), (0.14, 0.24, 0.20, -0.02)):
        cv.polyline([top, (top[0] + mx * h, top[1] + my * h), (top[0] + dx * h, top[1] + dy * h)],
                    max(1.0, h * 0.07), ink)


def _car(cv, x, body, trim):
    """A low sports car seen from behind."""
    cv.rrect(x - 19, 76, 8, 10, 2, (4, 2, 8))
    cv.rrect(x + 11, 76, 8, 10, 2, (4, 2, 8))
    viz_poly(cv, [(x - 10, 62), (x + 10, 62), (x + 15, 71), (x - 15, 71)], body)
    viz_poly(cv, [(x - 8, 64), (x + 8, 64), (x + 12, 70), (x - 12, 70)], (18, 8, 36))
    cv.polyline([(x - 9, 62.5), (x + 9, 62.5)], 1.0, trim)
    cv.line(x - 6, 69, x - 2, 65, viz_mix((18, 8, 36), trim, 0.6))
    cv.rrect(x - 19, 70, 38, 11, 3, body)
    cv.rect(x - 18, 70, 36, 1, trim)
    cv.rrect(x - 16, 73, 32, 4, 2, (24, 6, 30))
    for sx in (-15, 8):
        cv.dot(x + sx + 3.5, 75, 5, (255, 40, 60), 0.28)
        cv.rect(x + sx, 74, 7, 2, (255, 60, 70))
    cv.rect(x - 4, 74, 8, 2, (220, 220, 235))


def _sunset(cv, t):
    viz_vgrad(cv, ((16, 4, 48), (76, 10, 92), (188, 30, 108), (255, 122, 62)), 0, HZ)
    viz_stars(cv, t, 14, area=(X0, 0, VIZ_W, 16))
    bend = _curve(t)
    _sun(cv, CX, 30, 25, ((255, 242, 120), (255, 150, 50), (255, 40, 130)), t)
    viz_poly(cv, [(X0, HZ), (X0, 34), (33, 29), (45, 37), (52, 33), (64, HZ)], (46, 8, 66))
    viz_poly(cv, [(96, HZ), (108, 34), (114, 38), (127, 27), (X1 + 1, 35), (X1 + 1, HZ)], (46, 8, 66))
    _road(cv, t, bend, ((30, 4, 52), (54, 6, 66)), (255, 48, 190), (16, 8, 30), (80, 230, 255), (255, 214, 80))
    palms = []
    for k in range(4):
        for side in (-1, 1):
            z = 1.0 + (k * PALM[1] + (0.9 if side > 0 else 0.0) - t * PALM[0]) % (4 * PALM[1])
            palms.append((1.0 / z, side))
    for d, side in sorted(palms):
        x = _centre(d, bend) + side * (10 + 52 * d)
        if X0 - 20 < x < X1 + 20 and d > 0.14:
            _palm(cv, x, HZ + DEEP * d, 8 + 52 * d, side)
    _car(cv, int(CX - bend * 0.22 + math.sin(t * 0.9) * 3), (146, 24, 108), (255, 150, 220))


def _midnight(cv, t):
    viz_vgrad(cv, ((2, 3, 18), (6, 14, 52), (22, 50, 112)), 0, HZ)
    viz_stars(cv, t, 30, area=(X0, 0, VIZ_W, 28))
    bend = _curve(t + 40)
    _sun(cv, 106, 20, 15, ((214, 255, 255), (80, 190, 255), (110, 80, 230)), t * 0.6)
    for i in range(19):                                           # the skyline slides a little with the bends
        x = int(X0 - 8 + i * 7 - bend * 0.35)
        tall = 5 + int(viz_rand(i, 71) * 17) + (6 if i in (5, 6, 13) else 0)
        a, b = max(X0, x), min(X1 + 1, x + 6)
        if b <= a:
            continue
        cv.rect(a, HZ - tall, b - a, tall, (5, 8, 28))
        for wy in range(HZ - tall + 2, HZ - 1, 3):
            for wx in (x + 1, x + 4):
                if viz_rand(i * 50 + wy, wx - x) < 0.34 and X0 <= wx <= X1:
                    cv.pset(wx, wy, (255, 205, 110) if (i + wy) % 3 else (110, 220, 255))
    _road(cv, t, bend, ((3, 6, 24), (6, 10, 34)), (40, 90, 220), (8, 9, 18), (0, 226, 255), (245, 245, 255))
    poles = []
    for k in range(4):
        poles.append(1.0 / (1.0 + (k * POLE[1] - t * POLE[0]) % (4 * POLE[1])))
    for d in sorted(poles):
        cx, y = _centre(d, bend), HZ + DEEP * d
        top = y - 62 * d
        for side in (-1, 1):
            x = cx + side * (7 + 52 * d)
            lx = cx + side * (2 + 26 * d)
            if X0 - 4 < x < X1 + 4:
                cv.polyline([(x, y), (x, top), (lx, top - 3 * d)], max(1.0, 2.6 * d), (60, 74, 128))
            if X0 <= lx <= X1:
                cv.dot(lx, top - 2 * d, 1.5 + 6 * d, (255, 176, 66), 0.3)
                cv.dot(lx, top - 2 * d, 0.6 + 2.2 * d, (255, 228, 160))
    x = int(CX - bend * 0.22 + math.sin(t * 0.8) * 3)
    _car(cv, x, (24, 70, 130), (120, 240, 255))


def _valley(cv, t):
    viz_vgrad(cv, ((40, 30, 104), (150, 74, 160), (255, 140, 170), (255, 222, 190)), 0, HZ)
    _sun(cv, 80, 33, 17, ((255, 252, 205), (255, 208, 130), (255, 96, 160)), t)
    for side in (-1, 1):                                          # two wireframe ranges closing the valley
        base = X0 if side < 0 else X1 + 1
        peaks = [(0, 22), (13, 10), (23, 24), (33, 19), (46, HZ)]
        pts = [(base - side * px, py) for px, py in peaks]
        viz_poly(cv, [(base, HZ)] + pts, (20, 12, 56))
        line = (96, 240, 228)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            cv.polyline([(x0, y0), (x1, y1)], 1.0, line)
        for k, (px, py) in enumerate(peaks[:-1]):
            x = base - side * px
            foot = base - side * (px * 0.6 + 4)
            cv.line(int(x), py, int(max(X0, min(X1, foot))), HZ - 1, (70, 100, 160))
            next_x, next_y = pts[k + 1]
            cv.line(int(max(X0, min(X1, x))), (py + HZ) // 2, int(next_x), (next_y + HZ) // 2, (70, 100, 160))
    _road(cv, t, 0.0, ((22, 8, 52), (10, 6, 34)), (80, 240, 224), None, None, None)
    cv.rect(X0, HZ, VIZ_W, 1, (210, 255, 245))
    cx, cy = 80, 21 + math.sin(t * 0.7) * 3                       # a turning crystal
    a = t * 0.45
    ring = [(cx + 16 * math.cos(a + i * math.pi / 2), cy + 4.5 * math.sin(a + i * math.pi / 2)) for i in range(4)]
    top, bot = (cx, cy - 17), (cx, cy + 15)
    order = sorted(range(4), key=lambda i: ring[i][1])
    for i in order[1:]:
        p, q = ring[i], ring[(i + 1) % 4]
        viz_poly(cv, [top, p, q], (90, 40, 150), 0.34)
        viz_poly(cv, [bot, p, q], (40, 20, 110), 0.34)
    for i, p in enumerate(ring):
        c = (255, 255, 255) if p[1] >= cy else (180, 170, 255)
        for q in (top, bot, ring[(i + 1) % 4]):
            cv.polyline([p, q], 1.1, c)
    for x in (cx - 8, cx, cx + 8):                                # its shadow on the floor
        cv.rrect(int(x - 6), 62, 12, 2, 1, (80, 240, 224), 0.22)


def render(s):
    cv = Canvas()
    t = s["t"] * SPEEDS[s["speed"]]
    (_sunset, _midnight, _valley)[s["scene"]](cv, t)
    if s["cap"]:
        name = SCENES[s["scene"]]
        w = text_width(name) + 12
        cv.rrect(CX - w // 2, 3, w, 11, 5, BLACK, 0.8)
        ctext(cv, name, 5, 1, LABEL)
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        st = load_settings({"scene": 0}) if persist else {"scene": 0}
        self.scene = st["scene"] % len(SCENES)
        self.cap_until = now() + 5
        self.speed, self.opt_at = "cruise", 0.0
        self._options()

    def _options(self):
        if self.persist:
            v = load_options({"speed": "cruise"})["speed"]
            self.speed = v if v in SPEEDS else "cruise"

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        step = {"F13": 1, "F14": -1}.get(key)
        if step is None:
            return
        self.scene = (self.scene + step) % len(SCENES)
        self.cap_until = self.now() + 4
        if self.persist:
            save_settings({"scene": self.scene})

    def snapshot(self):
        now = self.now()
        if now >= self.opt_at:
            self.opt_at = now + 3
            self._options()
        return {"t": int(now) % 86400, "scene": self.scene, "speed": self.speed, "cap": now < self.cap_until}


def _snap(scene, t, cap=False, speed="cruise"):
    return {"t": t, "scene": scene, "speed": speed, "cap": cap}


def previews():
    return [("1_sunset.png", _snap(0, 6)), ("2_midnight.png", _snap(1, 12)), ("3_valley.png", _snap(2, 3))]


def demo():
    return [_snap(i // 8, 4 + i, cap=i % 8 < 2) for i in range(24)]


def sim():
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, got, want)

    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    clock = [500.0]
    a = App(now=lambda: clock[0], persist=False)
    check("start", (a.scene, a.speed, a.snapshot()["cap"]), (0, "cruise", True))
    a.on_key("F13")
    check("next", a.scene, 1)
    a.on_key("F14")
    a.on_key("F14")
    check("wrap", a.scene, 2)
    clock[0] += 9.5
    s = a.snapshot()
    check("snapshot", (s["t"], s["cap"]), (509, False))
    check("motion reads forwards", [v / gap * max(SPEEDS.values()) < 0.45 for v, gap in (CROSS, DASH, PALM, POLE)],
          [True] * 4)
    slow = 0.0
    for scene in range(3):
        for t in (0, 5, 29, 71, 86399):
            for speed in SPEEDS:
                t0 = time.perf_counter()
                cv = render(_snap(scene, t, t == 5, speed))
                slow = max(slow, time.perf_counter() - t0)
                black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                            not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
                check("safe area %d %d" % (scene, t), black, True)
    check("render time", slow < 0.5, True)
    print("synthwave sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
