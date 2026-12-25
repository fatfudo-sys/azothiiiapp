"""ROG AZOTH II Deep-Sea Jellyfish (深海水母).

Glowing jellyfish pulsing through the dark, their tentacles trailing behind, among drifting marine snow.
Three views: a few drifting jellies, one giant up close, and a whole bloom of small ones.
Keys (only these are taken, normal typing is untouched):
  INS+RIGHT next view   INS+LEFT previous view   INS+ESC quit (F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # F13 / F14 exist on no real key: they only name the INS chords
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("DRIFT", "GIANT", "BLOOM")
CYAN_J, ROSE, VIOLET, AMBER_J, MINT = (60, 200, 255), (255, 82, 176), (160, 104, 255), (255, 150, 50), (80, 255, 190)

def add(cv, x, y, c, a):
    """Add light to a pixel of the safe area (overlapping jellies glow brighter instead of hiding each other)."""
    if X0 <= x <= X1 and 0 <= y < H and a > 0:
        i, p = (y * W + x) * 3, cv.px
        for k in (0, 1, 2):
            v = p[i + k] + int(c[2 - k] * a)
            p[i + k] = v if v < 255 else 255

def halo(cv, cx, cy, r, color, strength):
    for y in range(max(0, int(cy - r)), min(H, int(cy + r) + 1)):
        dy = (y + 0.5 - cy) ** 2
        for x in range(max(X0, int(cx - r)), min(X1, int(cx + r)) + 1):
            d = math.sqrt((x + 0.5 - cx) ** 2 + dy) / r
            if d < 1:
                add(cv, x, y, color, strength * (1 - d) * (1 - d))

def pulse(t, period, phase):
    """0 = bell relaxed and wide, 1 = squeezed."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * (t / period + phase))

def bell(cv, cx, cy, rx, ry, color, c):
    """The translucent umbrella: bright rim, faint middle, a scalloped lower edge; (cx, cy) is the rim line."""
    w, h = rx * (1 - 0.17 * c), ry * (1 + 0.16 * c)
    pale = viz_mix(color, (255, 255, 255), 0.55)
    for y in range(int(cy - h - 1), int(cy + h * 0.32 + 2)):
        ny = (y + 0.5 - cy) / h
        for x in range(int(cx - w - 1), int(cx + w + 2)):
            nx = (x + 0.5 - cx) / w
            if ny <= 0:
                r = math.hypot(nx, ny)
                cov = min(1.0, (1.0 - r) * min(w, h) + 0.5)
                if cov <= 0:
                    continue
                r2 = r * r
                add(cv, x, y, color, cov * (0.20 + 0.62 * r2 * r2 * r2))
                shine = 1.0 - ((nx + 0.36) ** 2 + (ny + 0.62) ** 2) * 9.0
                if shine > 0:
                    add(cv, x, y, pale, 0.55 * shine)
            else:
                lip = (0.09 + 0.17 * abs(math.cos(nx * math.pi * 3.0))) * (1 - 0.5 * c)
                if ny < lip and abs(nx) < 1.0 - ny * 0.4:
                    add(cv, x, y, color, 0.55 - ny * 1.2)
    return w, h

def jelly(cv, t, cx, cy, rx, ry, color, phase, period=5.0, length=2.2, strands=6, detail=True):
    c = pulse(t, period, phase)
    halo(cv, cx, cy - ry * 0.3, rx * 1.9, color, 0.17 + 0.07 * c)
    w = rx * (1 - 0.17 * c)
    for i in range(strands):                                # tentacles from the rim
        u = -1.0 + 2.0 * i / (strands - 1)
        x0, y0 = cx + u * w * 0.9, cy + 1
        long = ry * length * (0.75 + 0.45 * viz_rand(i, int(phase * 97) + 3))
        pts = [(x0, y0)]
        for k in range(1, 10):
            f = k / 9.0
            wave = math.sin(f * 6.5 - t * 1.25 + i * 1.7 + phase * 9) * (0.6 + f * rx * 0.16)
            pts.append((x0 - u * c * f * w * 0.35 + wave, y0 + long * f))
        cv.polyline(pts[:4], 1.0, color, 0.80)
        cv.polyline(pts[3:7], 1.0, color, 0.52)
        cv.polyline(pts[6:], 1.0, color, 0.26)
    if detail:                                              # frilly mouth arms
        arm = viz_mix(color, (255, 255, 255), 0.35)
        for j in (-1, 0, 1):
            pts = []
            for k in range(8):
                f = k / 7.0
                x = cx + j * w * 0.22 + math.sin(f * 8.0 - t * 1.1 + j * 2.0) * (0.8 + f * rx * 0.13)
                pts.append((x, cy - 1 + f * ry * length * (0.62 if j else 0.82)))
            cv.polyline(pts[:4], max(1.4, rx * 0.11), arm, 0.55)
            cv.polyline(pts[3:], max(1.0, rx * 0.07), arm, 0.34)
    w, h = bell(cv, cx, cy, rx, ry, color, c)
    pale = viz_mix(color, (255, 255, 255), 0.6)
    if detail:
        for u in (-0.72, -0.34, 0.34, 0.72):                # canals
            cv.polyline([(cx, cy - h * 0.88), (cx + u * w * 0.7, cy - h * 0.55), (cx + u * w, cy - 1)], 1.0, pale, 0.20)
        for dx, dy in ((-0.24, -0.42), (0.24, -0.42), (0.0, -0.62), (0.0, -0.24)):          # the clover of a moon jelly
            cv.ring(cx + dx * w, cy + dy * h, max(1.2, rx * 0.11), 1.1, pale, a=0.72)
    else:
        cv.dot(cx, cy - h * 0.45, rx * 0.26, pale, 0.75)

def wander(t, x0, y0, speed, phase, reach, tail=24):
    """A slow rise that wraps from the top back to below the screen: (x, rim y). `tail` is how far above the screen
    the rim gets first: more than the tentacles are long, so nothing vanishes while still in sight."""
    span = H + reach + tail
    y = (y0 - t * speed - 3.0 * math.sin(2 * math.pi * (t / 5.0 + phase)) + tail) % span - tail
    return x0 + 7 * math.sin(t * 0.055 + phase * 7), y

_BG = {}
def water(view):
    """Black-blue depth with faint shafts of light from far above."""
    if view not in _BG:
        cv = Canvas()
        top = ((8, 40, 78), (20, 14, 66), (4, 46, 66))[view]
        viz_vgrad(cv, (top, viz_mix(top, (0, 0, 8), 0.68), (0, 2, 9)))
        for k, (x, wid) in enumerate(((38, 8), (72, 13), (112, 7))):
            for y in range(0, 62):
                a = 0.11 * (1 - y / 62.0)
                mid = x + y * 0.32
                for px in range(int(mid - wid), int(mid + wid) + 1):
                    add(cv, px, y, (90, 180, 230), a * (1 - abs(px - mid) / (wid + 1.0)))
        _BG[view] = bytes(cv.px)
    return _BG[view]

def snow(cv, t):
    """Marine snow sinking and a few plankton that glow and fade."""
    for i in range(44):
        x = X0 + (viz_rand(i, 2) * VIZ_W + 2.5 * math.sin(t * 0.3 + i)) % VIZ_W
        y = (viz_rand(i, 3) * H + t * (0.5 + viz_rand(i, 4))) % H
        add(cv, int(x), int(y), (150, 180, 210), 0.14 + 0.34 * viz_rand(i, 5))
    for i in range(8):
        x = X0 + 4 + viz_rand(i, 12) * (VIZ_W - 8) + 3 * math.sin(t * 0.17 + i)
        y = 4 + viz_rand(i, 13) * (H - 8) + 2 * math.sin(t * 0.23 + i * 2)
        glow = max(0.0, math.sin(t * 0.55 + i * 2.3))
        cv.dot(x, y, 2.6, MINT, 0.20 * glow)
        cv.dot(x, y, 0.9, (200, 255, 230), 0.25 + 0.7 * glow)

# the three of DRIFT: x, y, bell half width and height, colour, phase, rise in px/s, tentacle length in bell heights
DRIFTERS = ((117, 70, 10, 9, VIOLET, 0.62, 1.3, 2.4), (40, 62, 12, 11, ROSE, 0.31, 1.0, 2.2),
            (78, 37, 21, 18, CYAN_J, 0.0, 0.7, 2.1))

def tail_of(ry, length):
    """The longest a tentacle can get (see jelly), and a little more."""
    return int(ry * length * 1.2) + 4

def drift(cv, t):
    for x0, y0, rx, ry, col, phase, speed, length in DRIFTERS:
        x, y = wander(t, x0, y0, speed, phase, ry * 3, tail_of(ry, length))
        jelly(cv, t, x, y, rx, ry, col, phase, 5.0 + phase * 2, length, 7 if rx > 15 else 5)

def giant(cv, t):
    c = pulse(t, 7.0, 0.1)
    x, y = 80 + 5 * math.sin(t * 0.05), 40 - 4 * c + 2 * math.sin(t * 0.09)
    jelly(cv, t, x, y, 40, 30, AMBER_J, 0.1, 7.0, 1.9, 11)
    for x0, y0, phase in ((31, 70, 0.4), (130, 24, 0.75)):   # two tiny ones give the size away
        x, y = wander(t, x0, y0, 1.1, phase, 16)
        jelly(cv, t, x, y, 5.5, 5, CYAN_J, phase, 4.0, 2.4, 3, False)

def bloom(cv, t):
    colors = (CYAN_J, ROSE, VIOLET, MINT, AMBER_J)
    for i in range(14):
        depth = i / 13.0                                    # far and small first
        rx = 4.0 + 5.5 * depth
        col = viz_mix((10, 30, 70), colors[i % 5], 0.50 + 0.50 * depth)
        x0 = X0 + 8 + ((i * 41 + 13) % 104)
        x, y = wander(t, x0, (i * 53 + 31) % 100, 0.6 + 1.2 * depth, viz_rand(i, 6), 30)
        jelly(cv, t, x, y, rx, rx * 0.9, col, viz_rand(i, 7), 3.6 + 2 * viz_rand(i, 8), 2.3, 3 if depth < 0.5 else 4, False)

class App:
    def __init__(self, now=time.monotonic, persist=True):
        self.now, self.persist = now, persist
        saved = load_settings({"view": 0}) if persist else {"view": 0}
        self.view = saved["view"] % len(VIEWS)
        self.t0 = now()
        self.hint_until = self.t0 + 4

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key in ("F13", "F14"):
            self.view = (self.view + (1 if key == "F13" else -1)) % len(VIEWS)
            self.hint_until = self.now() + 3
            if self.persist:
                save_settings({"view": self.view})

    def snapshot(self):
        now = self.now()
        return {"view": self.view, "t": int(now - self.t0), "hint": now < self.hint_until}

def render(s):
    cv, view, t = Canvas(), s["view"], s["t"]
    cv.px[:] = water(view)
    snow(cv, t)
    (drift, giant, bloom)[view](cv, t)
    viz_clip(cv)
    if s["hint"]:
        text = VIEWS[view] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 74, w, 11, 5, (0, 8, 20), 0.85)
        csmooth(cv, text, 76, 7, (190, 236, 255))
    return cv

def previews():
    return [("1_drift.png", {"view": 0, "t": 2, "hint": False}),
            ("2_giant.png", {"view": 1, "t": 4, "hint": False}),
            ("3_bloom.png", {"view": 2, "t": 9, "hint": False})]

def demo():
    frames = [{"view": 0, "t": i, "hint": False} for i in range(10)]
    frames += [{"view": 1, "t": i, "hint": i == 0} for i in range(8)]
    frames += [{"view": 2, "t": 9 + i, "hint": i == 0} for i in range(8)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("deepsea sim:", name, "got", got, "want", want)
    clock = [10.0]
    a = App(now=lambda: clock[0], persist=False)
    check("chord keys only", sorted(KEYS), [0x7C, 0x7D])
    check("F12 left alone", QUIT_KEY, False)
    check("start", a.snapshot(), {"view": 0, "t": 0, "hint": True})
    clock[0] += 6.5
    check("later", a.snapshot(), {"view": 0, "t": 6, "hint": False})
    a.on_key("F13")
    check("next", (a.view, a.snapshot()["hint"]), (1, True))
    a.on_key("F14"); a.on_key("F14")
    check("wraps", a.view, 2)
    check("pulse range", all(0.0 <= pulse(t, 5.0, 0.3) <= 1.0 for t in range(50)), True)
    ys = [wander(t, 80, 40, 1.0, 0.2, 40)[1] for t in range(600)]
    check("jellies come round again", (min(ys) >= -24.001, max(ys) <= H + 40), (True, True))
    for x0, y0, rx, ry, col, phase, speed, length in DRIFTERS:     # at the highest point nothing of one is left to see
        cv = Canvas()
        jelly(cv, 3, 80, -tail_of(ry, length), rx, ry, col, phase, 5.0, length, 7 if rx > 15 else 5)
        check("gone before it wraps %d" % rx, max(cv.px), 0)
    for view in range(3):
        for t in (0, 3, 100000):
            cv = render({"view": view, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (view, t), max(side), 0)
            check("frame size kept", len(cv.px), W * H * 3)
        a0, a1 = (render({"view": view, "t": t, "hint": False}).px for t in (3, 4))
        check("the jellies move %d" % view, a0 != a1, True)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("deepsea sim: %s" % ("ok" if ok else "FAILED"))
    return ok
