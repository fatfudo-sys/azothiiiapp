"""ROG AZOTH II Lava Lamp (熔岩燈).

Warm blobs of wax that rise, stretch, merge and sink. Three views: a shelf with three lamps, one big lamp, and
the whole screen filled with the liquid.
Keys (only these are taken, normal typing is untouched):
  INS+RIGHT next view   INS+LEFT previous view   INS+ESC quit (F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: operator
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # F13 / F14 exist on no real key: they only name the INS chords
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("THREE LAMPS", "BIG LAMP", "LIQUID")
# liquid at the top and bottom of the glass, wax at the bottom (hot) and top (cool), the glowing heart of a blob
PALETTES = {
    "sunset": ((30, 6, 58), (150, 24, 84), (255, 148, 18), (255, 52, 92), (255, 226, 120)),
    "lagoon": ((2, 16, 52), (6, 82, 120), (190, 255, 70), (22, 214, 166), (240, 255, 190)),
    "berry":  ((6, 8, 40), (66, 24, 138), (255, 70, 196), (150, 96, 255), (255, 200, 244)),
    "magma":  ((34, 4, 8), (140, 26, 4), (255, 206, 40), (255, 98, 8), (255, 246, 180)),
    "reef":   ((3, 26, 58), (0, 108, 118), (255, 72, 84), (255, 160, 40), (255, 232, 160)),
}
# every view: lamps as (palette, centre x, glass top, glass bottom, top width, bottom width, blob size, seed)
LAMPS = (
    (("sunset", 41, 17, 66, 15, 29, 6.6, 3), ("lagoon", 80, 11, 66, 17, 31, 7.2, 11),
     ("berry", 119, 17, 66, 15, 29, 6.6, 23)),
    (("magma", 80, 11, 67, 27, 51, 11.0, 5),),
    (("reef", 80, 0, 85, 119, 119, 13.5, 8),),
)
LEVELS = 24                                          # steps of the field per 1.0

def blobs(t, cx, top, bot, wt, wb, size, seed, wide=False):
    """The wax at second t as (x, y, radius squared, sideways squash): a pool, a cap and the wandering drops."""
    tall = bot - top
    half = wb / 2.0
    out = [(cx, bot + size * 0.35, (size * 1.05) ** 2, max(0.18, size / half * 1.05)),
           (cx + math.sin(t * 0.07 + seed) * wt * 0.1, top - size * 0.25, (size * 0.62) ** 2, 0.55)]
    for i in range(7 if wide else 4):
        speed = 2 * math.pi / (30 + 26 * viz_rand(i, seed))
        phase = viz_rand(i, seed + 1) * 2 * math.pi
        v = 0.5 - 0.47 * math.cos(t * speed + phase)                       # 0 top, 1 bottom
        y = top + tall * (0.06 + 0.9 * v)
        here = wt / 2.0 + (wb - wt) / 2.0 * v
        swing = math.sin(t * speed * 0.63 + phase * 2)
        if wide:
            x = cx + (viz_rand(i, seed + 2) - 0.5) * wb * 0.84 + swing * 9
        else:
            x = cx + swing * here * 0.38
        r = size * (0.58 + 0.34 * viz_rand(i, seed + 3)) * (1 + 0.12 * math.sin(t * 0.21 + i))
        out.append((x, y, r * r, 1.0))
    return out

def table(palette, v):
    """For one row of the glass: the colour (canvas byte order) for every strength of the field."""
    top, low, hot, cool, core = PALETTES[palette]
    liquid = viz_mix(top, low, v ** 1.5)
    wax = viz_mix(cool, hot, v)
    out = []
    for q in range(4 * LEVELS):
        f = (q + 0.5) / LEVELS
        if f < 0.45:
            c = liquid
        elif f < 0.86:
            c = viz_mix(liquid, wax, (f - 0.45) * 0.62)                  # the glow round a blob
        elif f < 1.08:
            c = viz_mix(viz_mix(liquid, wax, 0.25), wax, (f - 0.86) / 0.18)
        else:
            c = viz_mix(wax, core, (f - 1.55) / 2.2)
        out.append(bytes((c[2], c[1], c[0])))
    return out

_TABLES = {}
def liquid(cv, lamp, t):
    """The inside of one lamp: the field of all blobs, row by row, turned into colour through a table."""
    pal, cx, top, bot, wt, wb, size, seed = lamp
    if lamp not in _TABLES:
        _TABLES[lamp] = [table(pal, (y - top) / float(bot - top)) for y in range(top, bot + 1)]
    wide = wb > 100
    drops = blobs(t, cx, top, bot, wt, wb, size, seed, wide)
    x0, x1 = max(X0, int(cx - wb / 2.0)), min(X1, int(cx + wb / 2.0))
    across = [[((x + 0.5 - bx) * sq) ** 2 + 0.6 for x in range(x0, x1 + 1)] for bx, _, _, sq in drops]
    last = 4 * LEVELS - 1
    for y in range(top, bot + 1):
        half = (wt + (wb - wt) * (y - top) / float(bot - top)) / 2.0
        a, b = max(x0, int(cx - half + 0.5)), min(x1, int(cx + half - 0.5))
        total = None
        for (bx, by, rr, sq), col in zip(drops, across):
            dy2 = (y + 0.5 - by) ** 2
            part = [rr / (d + dy2) for d in col[a - x0:b - x0 + 1]]
            total = part if total is None else list(map(operator.add, total, part))
        row = _TABLES[lamp][y - top]
        i = (y * W + a) * 3
        cv.px[i:i + 3 * len(total)] = b"".join([row[last] if f >= 3.9 else row[int(f * LEVELS)] for f in total])

def shine(cv, lamp):
    """Reflections on the glass."""
    pal, cx, top, bot, wt, wb = lamp[:6]
    n = bot - top
    for y in range(top + 1, bot):
        half = (wt + (wb - wt) * (y - top) / float(n)) / 2.0
        f = math.sin(math.pi * (y - top) / float(n))
        for off, a in ((2.0, 0.34), (3.0, 0.16)):
            cv.blend(int(cx - half + off), y, (255, 255, 255), a * f)
        cv.blend(int(cx + half - 2), y, (255, 255, 255), 0.12 * f)
        cv.blend(int(cx + half - 0.5), y, (0, 0, 0), 0.30)

def metal(cv, cx, y0, y1, w0, w1):
    """A turned metal part: a trapezoid shaded round like a cylinder."""
    for y in range(y0, y1):
        half = (w0 + (w1 - w0) * (y + 0.5 - y0) / float(y1 - y0)) / 2.0
        for x in range(max(X0, int(cx - half - 1)), min(X1, int(cx + half + 1)) + 1):
            u = (x + 0.5 - cx) / half
            cover = max(0.0, min(1.0, (1 - abs(u)) * half + 0.5))
            if cover > 0:
                light = 0.22 + 0.55 * max(0.0, math.cos((u + 0.35) * 1.5)) + (0.28 if -0.52 < u < -0.30 else 0.0)
                cv.blend(x, y, viz_mix((26, 24, 34), (232, 228, 238), light), cover)

_BG = {}
def backdrop(view):
    """The room, the glow each lamp throws and the metal parts (nothing that moves)."""
    if view in _BG:
        return _BG[view]
    cv = Canvas()
    if view < 2:
        lamps = LAMPS[view]
        for y in range(H):
            for x in range(X0, X1 + 1):
                c = [12.0, 9.0, 18.0]
                for pal, cx, top, bot, wt, wb, size, seed in lamps:
                    low, hot = PALETTES[pal][1], PALETTES[pal][2]
                    d = math.hypot((x - cx) / (wb * 1.05), (y - (top + bot) / 2.0 - 6) / ((bot - top) * 0.85))
                    if d < 1:
                        g = (1 - d) ** 2
                        for k in range(3):
                            c[k] += (low[k] * 0.55 + hot[k] * 0.22) * g
                cv.pset(x, y, tuple(min(255, int(v)) for v in c))
        cv.rect(X0, 81, VIZ_W, 5, (30, 18, 16))                              # the shelf
        cv.rect(X0, 81, VIZ_W, 1, (96, 62, 48))
        for pal, cx, top, bot, wt, wb, size, seed in lamps:
            cv.rrect(int(cx - wb * 0.62), 80, int(wb * 1.24), 3, 1, PALETTES[pal][2], 0.22)
            metal(cv, cx, top - 7, top, wt * 0.62, wt + 1)                   # cap
            waist = bot + 6
            metal(cv, cx, bot, waist, wb + 1, wb * 0.55)
            metal(cv, cx, waist, 82, wb * 0.55, wb * 0.95)
            cv.rect(int(cx - wb / 2.0), bot, wb, 1, (240, 236, 246))
    _BG[view] = bytes(cv.px)
    return _BG[view]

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
    cv, view, t = Canvas(), s["view"], s["t"] + 40          # start with the wax already on the move
    cv.px[:] = backdrop(view)
    for lamp in LAMPS[view]:
        liquid(cv, lamp, t)
        if view < 2:
            shine(cv, lamp)
    viz_clip(cv)
    if s["hint"]:
        text = VIEWS[view] + "  INS+< >"
        w = smooth_width(text, 7) + 10
        cv.rrect(CX - w // 2, 1, w, 10, 5, (10, 8, 14), 0.85)
        csmooth(cv, text, 3, 7, (240, 232, 250))
    return cv

def previews():
    return [("1_three.png", {"view": 0, "t": 4, "hint": False}),
            ("2_big.png", {"view": 1, "t": 11, "hint": False}),
            ("3_liquid.png", {"view": 2, "t": 19, "hint": False})]

def demo():
    frames = [{"view": 0, "t": i * 2, "hint": False} for i in range(8)]
    frames += [{"view": 1, "t": 6 + i * 2, "hint": i == 0} for i in range(8)]
    frames += [{"view": 2, "t": 12 + i * 2, "hint": i == 0} for i in range(8)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("lavalamp sim:", name, "got", got, "want", want)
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
    for view in range(3):
        for t in (0, 7, 100000):
            cv = render({"view": view, "t": t, "hint": True})
            side = [cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                    for c in range(3)]
            check("side strips black %d %d" % (view, t), max(side), 0)
            check("frame size kept", len(cv.px), W * H * 3)
        a0, a1 = (render({"view": view, "t": t, "hint": False}).px for t in (3, 5))
        check("the wax moves %d" % view, a0 != a1, True)
    lamp = LAMPS[1][0]
    inside = all(lamp[2] - lamp[6] <= y <= lamp[3] + lamp[6]
                 for t in range(0, 600, 7) for _, y, _, _ in blobs(t, *lamp[1:]))
    check("blobs stay in the lamp", inside, True)
    check("demo length", 8 <= len(demo()) <= 32, True)
    print("lavalamp sim: %s" % ("ok" if ok else "FAILED"))
    return ok
