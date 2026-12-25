"""ROG AZOTH II Kaleidoscope (萬花筒).

Mirrored colour that never repeats quite the same way: gems tumbling in a brass eyepiece, a stained-glass star
that fills the screen, or square mosaic tiles. The colour family drifts slowly from one set to the next.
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
VIEWS = ("EYEPIECE", "GLASS", "MOSAIC")
SW, SH = 80, 48                                      # the source wedge that the mirrors multiply
OUT = SW * SH                                        # a cell outside the wedge: the dark round the eyepiece
TILE = 30
EYE_R = 40.5
# six glass colours per set; the sets follow one another
SETS = (
    ((236, 30, 86), (255, 150, 0), (255, 224, 40), (0, 200, 150), (30, 120, 255), (150, 60, 230)),
    ((0, 214, 230), (20, 92, 220), (120, 240, 190), (240, 250, 255), (96, 60, 200), (255, 96, 160)),
    ((200, 24, 30), (255, 110, 20), (255, 196, 30), (120, 160, 20), (14, 116, 96), (130, 30, 90)),
)
HOLD, FADE = 48, 12                                  # seconds a colour set stays, then how long it takes to change

def colours(t):
    """The six colours at second t, sliding into the next set for the last FADE seconds."""
    n, ph = divmod(int(t), HOLD + FADE)
    a, b = SETS[n % len(SETS)], SETS[(n + 1) % len(SETS)]
    f = max(0.0, (ph - HOLD) / float(FADE))
    return [viz_mix(x, y, f) for x, y in zip(a, b)]

# the palette: 0 background, 1..6 glass, 7..42 one glass seen through another, then shades of each glass and the lead
def pair(a, b):
    return 7 + (a - 1) * 6 + (b - 1)

DARK, LIGHT, LEAD = 43, 49, 55                       # DARK+i, LIGHT+i for i 0..5

def palette(t, view):
    """(blue, green, red) translate tables for the source's colour numbers at second t."""
    six = colours(t)
    back = ((12, 8, 24), (20, 16, 22), (10, 8, 18))[view]
    out = [back] + six
    for a in six:
        for b in six:
            out.append(viz_mix(viz_mix(a, b, 0.76), (255, 255, 255), 0.12))     # the upper glass wins
    out += [viz_mix(c, (0, 0, 0), 0.34) for c in six]
    out += [viz_mix(c, (255, 255, 255), 0.45) for c in six]
    out.append((16, 12, 18))
    out += [back] * (256 - len(out))
    return tuple(bytes(c[k] for c in out) for k in (2, 1, 0))

def mirrored(view, x, y):
    """Where in the source a screen pixel looks: the mirrors of each view, as a cell number."""
    dx, dy = x + 0.5 - CX, y + 0.5 - H / 2.0
    if view == 2:                                           # square tiles, mirrored across the diagonal too
        u = abs((dx + TILE) % (2 * TILE) - TILE)
        v = abs((dy + TILE) % (2 * TILE) - TILE)
        if v > u:
            u, v = v, u
    else:
        r, th = math.hypot(dx, dy), math.atan2(dy, dx)
        if view == 0 and r > EYE_R:
            return OUT
        step = 2 * math.pi / (6 if view == 0 else 8)
        a = (th + math.pi / 2) % step
        if a > step / 2:
            a = step - a
        u, v = r * math.cos(a), r * math.sin(a)
    return min(SH - 1, int(v)) * SW + min(SW - 1, int(u))

_LUT = {}
def lut(view):
    """(source cell of every safe-area pixel row by row, the cells in use), computed once."""
    if view not in _LUT:
        cells = [mirrored(view, x, y) for y in range(H) for x in range(X0, X1 + 1)]
        _LUT[view] = (cells, sorted(set(cells) - {OUT}))
    return _LUT[view]

def fill(src, pts, color):
    """A glass polygon laid into the source: what lies under it shows through."""
    n = len(pts)
    for y in range(max(0, int(min(p[1] for p in pts))), min(SH, int(max(p[1] for p in pts)) + 1)):
        cy, xs = y + 0.5, []
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
            if ay <= cy < by or by <= cy < ay:
                xs.append(ax + (cy - ay) * (bx - ax) / (by - ay))
        xs.sort()
        for xa, xb in zip(xs[::2], xs[1::2]):
            for x in range(max(0, int(xa + 0.5)), min(SW, int(xb + 0.5))):
                i = y * SW + x
                old = src[i]
                if 1 <= color <= 6 and old:
                    top = old if old <= 6 else (old - 7) % 6 + 1 if old < DARK else 0
                    src[i] = pair(top, color) if top and top != color else color
                else:
                    src[i] = color

def shard(cx, cy, size, turn, sides, stretch=1.0):
    pts = []
    for k in range(sides):
        a = turn + 2 * math.pi * k / sides
        x, y = size * stretch * math.cos(a), size * math.sin(a)
        c, s = math.cos(turn * 0.5), math.sin(turn * 0.5)
        pts.append((cx + x * c - y * s, cy + x * s + y * c))
    return pts

def gems(t):
    """The eyepiece's chamber: loose shards of glass turning and sliding over each other."""
    src = bytearray(SW * SH)
    for i in range(17):
        r = 6 + 35 * ((viz_rand(i, 1) + 0.012 * t * (0.5 + viz_rand(i, 2)) * (1 if i % 2 else -1)) % 1.0)
        a = 0.26 + 0.34 * math.sin(t * (0.05 + 0.06 * viz_rand(i, 3)) + i * 1.9)
        x, y = r * math.cos(a), r * math.sin(a)
        size = 3.0 + 5.5 * viz_rand(i, 4)
        turn = t * (0.10 + 0.22 * viz_rand(i, 5)) * (1 if i % 3 else -1) + i
        color = 1 + i % 6
        sides = (3, 4, 3, 12)[i % 4]
        fill(src, shard(x, y, size, turn, sides, 1.5 if i % 4 == 1 else 1.0), color)
        if i % 3 == 0:                                       # a bright facet
            fill(src, shard(x - 0.7, y - 0.7, size * 0.42, turn, sides), LIGHT + color - 1)
    for i in range(7):                                       # tiny beads
        r = 6 + 33 * viz_noise(t * 0.06 + i * 4.1, 21)
        a = 0.52 * viz_noise(t * 0.08 + i * 2.3, 22)
        fill(src, shard(r * math.cos(a), r * math.sin(a), 1.7, 0, 8), LIGHT + (i + 2) % 6)
    return src

def glass(t):
    """The window: panes around wandering centres with dark lead between them."""
    src = bytearray(SW * SH)
    seeds = []
    for i in range(11):
        r = 2 + 72 * ((i + 0.5) / 11.0) + 7 * math.sin(t * (0.07 + 0.01 * i) + i * 2.0)
        a = 0.196 + 0.21 * math.sin(t * (0.09 + 0.013 * (i % 4)) + i * 2.7)
        seeds.append((r * math.cos(a), r * math.sin(a), 1 + (i * 5) % 6))
    for cell in lut(1)[1]:
        y, x = divmod(cell, SW)
        first = second = 1e9
        near = other = seeds[0]
        for seed in seeds:
            d = (x + 0.5 - seed[0]) ** 2 + (y + 0.5 - seed[1]) ** 2
            if d < first:
                first, second, near, other = d, first, seed, near
            elif d < second:
                second, other = d, seed
        d1, color = math.sqrt(first), near[2]
        apart = math.hypot(near[0] - other[0], near[1] - other[1]) or 1.0
        if (second - first) / (2 * apart) < 0.85:            # the distance to the line between two panes
            src[cell] = LEAD
        else:
            src[cell] = LIGHT + color - 1 if d1 < 2.6 else color if d1 < 7.5 else DARK + color - 1
    return src

def mosaic(t):
    """The tile: coloured bands round a wandering point, with a star and beads laid over them."""
    src = bytearray(SW * SH)
    px = 15 + 13 * math.sin(t * 0.061)
    py = 7 + 7 * math.sin(t * 0.087 + 1.0)
    qx = 20 + 9 * math.sin(t * 0.11 + 2.0)
    qy = 8 + 8 * math.sin(t * 0.073)
    size = 5.5 + 2.5 * math.sin(t * 0.23)
    for cell in lut(2)[1]:
        y, x = divmod(cell, SW)
        d = math.hypot(x + 0.5 - px, y + 0.5 - py)
        band = int((d - t * 1.3) // 4.5)
        color = 1 + band % 6
        if (d - t * 1.3) % 4.5 < 1.0:
            color = LEAD
        diamond = abs(x + 0.5 - qx) + abs(y + 0.5 - qy)
        if diamond < size:
            color = LIGHT + (band + 3) % 6 if diamond < size - 2.0 else LEAD
        corner = math.hypot(x + 0.5 - TILE, y + 0.5 - TILE)
        if corner < 13.0:
            color = LEAD if corner > 11.3 or 6.0 < corner < 7.3 else DARK + (int(t // 7) + (corner < 6.0) * 2) % 6
        middle = x + y * 1.7
        if middle < 6.0 + 2.0 * math.sin(t * 0.31):
            color = LIGHT + int(t // 5) % 6
        src[cell] = color
    return src

_CACHE = {}
def picture(cv, view, t):
    """Lay the source behind the mirrors and paint the safe area from it."""
    key = (view, t)
    if key not in _CACHE:
        _CACHE.clear()
        src = (gems, glass, mosaic)[view](t)
        src.append(0)                                        # the OUT cell
        _CACHE[key] = bytes(map(src.__getitem__, lut(view)[0]))
    idx = _CACHE[key]
    blue, green, red = (idx.translate(tb) for tb in palette(t, view))
    for y in range(H):
        a, i = y * VIZ_W, (y * W + X0) * 3
        for k, plane in enumerate((blue, green, red)):
            cv.px[i + k:i + VIZ_W * 3:3] = plane[a:a + VIZ_W]

def eyepiece(cv):
    """The brass tube round the round view, with its screws."""
    cy = H / 2.0
    cv.ring(CX, cy, EYE_R + 1.2, 3.0, (176, 128, 52))
    cv.ring(CX, cy, EYE_R + 2.2, 0.9, (255, 218, 130))
    cv.ring(CX, cy, EYE_R - 0.2, 0.9, (92, 62, 26))
    cv.ring(CX, cy, EYE_R + 1.2, 3.0, (255, 236, 176), frac=0.14, start=200)
    for x, y in ((28, 9), (132, 9), (28, 77), (132, 77)):
        cv.dot(x, y, 3.2, (150, 108, 44))
        cv.dot(x - 0.6, y - 0.6, 1.6, (240, 204, 120))
        cv.polyline([(x - 1.8, y + 1.2), (x + 1.8, y - 1.2)], 0.9, (80, 54, 22))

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
    cv, view = Canvas(), s["view"]
    picture(cv, view, s["t"])
    if view == 0:
        eyepiece(cv)
    if s["hint"]:
        text = VIEWS[view] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 74, w, 11, 5, (10, 8, 14), 0.88)
        csmooth(cv, text, 76, 7, (248, 240, 255))
    return cv

def previews():
    return [("1_eyepiece.png", {"view": 0, "t": 7, "hint": False}),
            ("2_glass.png", {"view": 1, "t": 75, "hint": False}),
            ("3_mosaic.png", {"view": 2, "t": 137, "hint": False})]

def demo():
    frames = [{"view": 0, "t": 7 + i * 2, "hint": False} for i in range(10)]
    frames += [{"view": 1, "t": 70 + i * 2, "hint": i == 0} for i in range(8)]
    frames += [{"view": 2, "t": 130 + i * 2, "hint": i == 0} for i in range(8)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("kaleido sim:", name, "got", got, "want", want)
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
    check("colour set held", colours(0), [viz_mix(c, c, 0) for c in SETS[0]])
    check("next colour set", colours(HOLD + FADE), [viz_mix(c, c, 0) for c in SETS[1]])
    check("left mirrors right", [mirrored(v, 60, 20) for v in range(3)], [mirrored(v, 99, 20) for v in range(3)])
    check("outside the eyepiece", mirrored(0, 22, 2), OUT)
    for view in range(3):
        for t in (0, HOLD + 5, 100000):
            cv = render({"view": view, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (view, t), max(side), 0)
            check("frame size kept", len(cv.px), W * H * 3)
        a0, a1 = (render({"view": view, "t": t, "hint": False}).px for t in (3, 4))
        check("the pattern moves %d" % view, a0 != a1, True)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("kaleido sim: %s" % ("ok" if ok else "FAILED"))
    return ok
