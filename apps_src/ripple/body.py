"""ROG AZOTH II Typing Ripples.

A small pond at night. Each burst of typing lets a drop fall somewhere: rings spread over the water, bend the moon and
the carp underneath and cross each other. When nobody types the pond goes still and the carp swim on.
Keys: typing is not swallowed; the app only counts that a key went down (never which one) and keeps no record.
  INS+> next scene (moon, dawn, jade, ink)   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: the chosen scene, nothing about typing. No network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": None, "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None, "INS+RIGHT": "F13"}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS chord, which is not typing."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1

STEP = 0.5                       # the pond moves in half seconds, about one frame each
LIFE = 7.0                       # a ring has died away after this many seconds
SPEED = 13.0                     # pixels a second
WAVE = 9.0                       # wavelength in pixels
SQUASH = 0.62                    # the water is seen at a slant: rings are ellipses
MAX_DROPS = 6
AMBIENT = 11                     # seconds between the drops of a light drizzle (option)
SWIM = 0.5                       # the carp clock runs at half speed: about 5 pixels a second
AWAY = 180                       # seconds without typing after which the pond gets quieter
OPT_EVERY = 3.0
DEFAULTS = {"scene": "moon", "carp": True, "drizzle": True}
# name -> (water far, water near, moon, ring light, carp, carp patch)
SCENES = {
    "moon": ((5, 12, 34), (8, 52, 74), (244, 236, 190), (150, 210, 255), (238, 108, 44), (240, 236, 226)),
    "dawn": ((88, 44, 82), (32, 40, 78), (255, 196, 140), (255, 190, 170), (232, 232, 224), (224, 62, 50)),
    "jade": ((3, 34, 30), (16, 84, 62), (214, 244, 214), (150, 255, 210), (246, 178, 46), (30, 30, 34)),
    "ink": ((166, 168, 162), (116, 124, 124), (246, 246, 238), (255, 255, 255), (34, 34, 38), (204, 66, 48)),
}
ORDER = ("moon", "dawn", "jade", "ink")
MOON = (112.0, 17.0, 9.0)
PADS = ((34.0, 68.0, 10.0), (128.0, 73.0, 8.0), (44.0, 79.0, 6.0))

_bases = {}

def base(scene):
    """The still water of a scene as canvas bytes: a gradient, the moon's halo and its broken reflection."""
    b = _bases.get(scene)
    if b is None:
        far, near, moon = SCENES[scene][:3]
        cv = Canvas()
        for y in range(H):
            cv.rect(X0, y, X1 - X0 + 1, 1, viz_mix(far, near, (y / (H - 1.0)) ** 0.8))
        mx, my, r = MOON
        for y in range(0, 44):
            for x in range(int(mx) - 26, X1 + 1):
                d = math.hypot(x + 0.5 - mx, (y + 0.5 - my) * 1.15)
                if d < 26:
                    cv.blend(x, y, moon, 0.20 * (1 - d / 26.0) ** 2)
        cv.dot(mx, my, r, moon)
        for k in range(9):                                 # streaks of the reflection below
            y = int(my + r + 4 + k * 5)
            half = 8.0 - k * 0.7 + 3 * viz_rand(k, 4)
            cv.rrect(int(mx - half + 3 * viz_rand(k, 5) - 1.5), y, int(half * 2), 1, 0.5, moon, 0.5 - k * 0.045)
        for k in range(26):                                # faint swell lines so that still water is still water
            x, y = X0 + 3 + int(viz_rand(k, 1) * 108), 6 + int(viz_rand(k, 2) * 78)
            cv.rect(x, y, 4 + int(viz_rand(k, 3) * 8), 1, viz_mix(viz_mix(far, near, y / 85.0), moon, 0.13))
        viz_clip(cv)
        b = _bases[scene] = bytes(cv.px)
    return b

def carp_at(i, t):
    """(x, y, heading) of carp i at time t: a slow looping path inside the pond."""
    a, b, ph = ((0.19, 0.31, 0.0), (0.14, 0.23, 2.4))[i]
    def pos(u):
        return (78 + 42 * math.sin(a * u + ph), 46 + 24 * math.sin(b * u + ph * 1.7))
    x, y = pos(t)
    x2, y2 = pos(t + 0.6)
    return x, y, math.atan2(y2 - y, x2 - x)

def draw_carp(cv, i, t, body, patch):
    x, y, h = carp_at(i, t)
    c, s = math.cos(h), math.sin(h)
    wag = math.sin(t * 3.4 + i * 2) * 2.2
    def at(along, side):
        return (x + c * along - s * side, y + s * along + c * side)
    viz_poly(cv, [at(-6, 0), at(-13, -4 + wag), at(-11, wag * 0.8), at(-13, 4 + wag)], body, 0.75)
    cv.polyline([at(-6, wag * 0.4), at(-2, 0)], 3.6, body, 0.9)
    cv.polyline([at(-2, 0), at(5, 0)], 6.0, body, 0.9)
    cv.dot(*at(1.0, -0.8), 2.2, patch, 0.9)
    cv.dot(*at(6.0, 0), 2.0, body, 0.9)
    cv.polyline([at(1, -3), at(-2, -6)], 1.6, body, 0.55)
    cv.polyline([at(1, 3), at(-2, 6)], 1.6, body, 0.55)

def draw_pad(cv, x, y, r, scene, lift):
    """A lily pad: a flat ellipse with a notch, riding on the water."""
    green = (58, 118, 70) if scene != "ink" else (64, 72, 70)
    rim = viz_mix(green, (255, 255, 255), 0.22)
    y += lift
    ry = r * SQUASH
    for yy in range(max(0, int(y - ry)), min(H, int(y + ry) + 2)):
        for xx in range(max(X0, int(x - r)), min(X1, int(x + r) + 1) + 1):
            dx, dy = (xx + 0.5 - x) / r, (yy + 0.5 - y) / ry
            d = dx * dx + dy * dy
            if d <= 1.0 and not (dy < 0 and abs(dx) < -dy * 0.45):
                cv.blend(xx, yy, rim if d > 0.72 and dy < 0.1 else green, 0.96)
    if r >= 10:                                            # a small flower on the largest one
        for k in range(5):
            a = k * 1.2566
            cv.dot(x - 2 + 2.6 * math.cos(a), y - 1 + 1.6 * math.sin(a), 1.7, (255, 170, 190))
        cv.dot(x - 2, y - 1, 1.3, (255, 224, 90))

def heights(drops):
    """{pixel index: water height} of all rings. Only the pixels inside each ring's band are visited."""
    out = {}
    k = 2 * math.pi / WAVE
    for x, y, age, power in drops:
        front = 2.0 + SPEED * age
        amp = power * max(0.0, 1.0 - age / LIFE) ** 1.3 * 18.0 / (18.0 + front * 0.45)
        if amp < 0.02:
            continue
        outer, inner = front + 3.0, max(0.0, front - 13.0)
        band = outer - (front - 13.0)
        for yy in range(max(1, int(y - outer * SQUASH)), min(H - 1, int(y + outer * SQUASH) + 1)):
            dy = (yy + 0.5 - y) / SQUASH
            wo = outer * outer - dy * dy
            if wo <= 0:
                continue
            wo = wo ** 0.5
            wi = (inner * inner - dy * dy) ** 0.5 if inner > abs(dy) else 0.0
            row = yy * W
            for lo, hi in (((x - wo, x + wo),) if wi < 1 else ((x - wo, x - wi), (x + wi, x + wo))):
                for xx in range(max(X0, int(lo)), min(X1, int(hi)) + 1):
                    dx = xx + 0.5 - x
                    u = (dx * dx + dy * dy) ** 0.5 - front
                    if -13.0 < u < 3.0:
                        env = (3.0 - u) / 3.0 if u > 0 else 1.0 + u / 13.0
                        i = row + xx
                        out[i] = out.get(i, 0.0) + amp * env * math.cos(u * k)
    return out

def bend(cv, field, light):
    """Refract and light the picture along the slopes of the water."""
    src, dst, get = bytes(cv.px), cv.px, field.get
    lr, lg, lb = light
    row = W
    for i in field:
        x = i % row
        if not X0 <= x <= X1:
            continue
        gx = get(i + 1, 0.0) - get(i - 1, 0.0)
        gy = get(i + row, 0.0) - get(i - row, 0.0)
        ox, oy = int(gx * 6.0), int(gy * 5.0)
        sx, sy = x + ox, i // row + oy
        sx = X0 if sx < X0 else X1 if sx > X1 else sx
        sy = 0 if sy < 0 else H - 1 if sy > H - 1 else sy
        j, o = (sy * row + sx) * 3, i * 3
        b, g, r = src[j], src[j + 1], src[j + 2]
        s = -(gy * 0.95 + gx * 0.45)                       # the side that faces up and left catches the moon
        if s > 0:
            s = s if s < 0.85 else 0.85
            b, g, r = b + int((lb - b) * s), g + int((lg - g) * s), r + int((lr - r) * s)
        else:
            d = 1.0 + (s * 0.6 if s > -0.8 else -0.48)
            b, g, r = int(b * d), int(g * d), int(r * d)
        dst[o], dst[o + 1], dst[o + 2] = b, g, r

def render(s):
    cv = Canvas()
    scene = s["scene"]
    _, _, moon, light, body, patch = SCENES[scene]
    cv.px[:] = base(scene)
    t = s["t"]
    if s["carp"]:
        for i in range(2):
            draw_carp(cv, i, t, body, patch)
    field = heights(s["drops"])
    bend(cv, field, light)
    for x, y, age, power in s["drops"]:
        if age < 0.75:                                     # the drop itself and its splash
            cv.dot(x, y - 1, 1.2 + power, (255, 255, 255))
            for k in (-1, 1):
                cv.dot(x + k * (3 + age * 8), y - 3 + age * 3, 0.9, light)
    for x, y, r in PADS:
        lift = field.get(int(y) * W + int(x), 0.0) * 2.2
        draw_pad(cv, x, y + 0.6 * math.sin(t * 0.7 + x), r, scene, lift)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- the app
def options(d):
    o = dict(DEFAULTS)
    if d.get("scene") in SCENES:
        o["scene"] = d["scene"]
    for k in ("carp", "drizzle"):
        if isinstance(d.get(k), bool):
            o[k] = d[k]
    return o

def drop_at(n, born, power):
    """The n-th drop: where it lands comes from its number, not from anything that was typed."""
    x = 32 + viz_rand(n, 11) * 96
    y = 14 + viz_rand(n, 12) * 58
    return (round(x, 1), round(y, 1), born, power)

class App:
    def __init__(self, mono=time.monotonic, counter=lambda: COUNT[0], persist=True, opts=None):
        self.mono, self.counter, self.persist = mono, counter, persist
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        saved = load_settings({"scene": "", "from": ""}) if persist else {"scene": "", "from": ""}
        # the scene picked with the keys holds until another one is chosen on the store page
        keep = saved["from"] == self.opt["scene"] and saved["scene"] in SCENES
        self.scene = saved["scene"] if keep else self.opt["scene"]
        self.next_opt = mono() + OPT_EVERY
        self.seen = counter()
        self.drops, self.n = [], 0
        self.step = None
        self.swim, self.moved = 0.0, None                  # the carp's own clock, and when it last moved on
        self.last_typed = mono()
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key != "F13":
            return
        self.scene = ORDER[(ORDER.index(self.scene) + 1) % len(ORDER)]
        if self.persist:
            save_settings({"scene": self.scene, "from": self.opt["scene"]})
    def add(self, born, power):
        self.n += 1
        self.drops = (self.drops + [drop_at(self.n, born, power)])[-MAX_DROPS:]
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            new = options(load_options(DEFAULTS))
            if new["scene"] != self.opt["scene"]:
                self.scene = new["scene"]
            self.opt, self.next_opt = new, now + OPT_EVERY
        step = int(now / STEP)
        away = now - self.last_typed > AWAY
        if step != self.step:
            fresh, before = self.step is None, self.step
            self.step = step
            count = self.counter()
            typed, self.seen = count - self.seen, count
            if typed > 0:
                self.last_typed = now
                self.add(step * STEP, round(min(1.6, 0.7 + typed * 0.18), 2))
            elif not fresh and self.opt["drizzle"] and now - self.last_typed > 4:
                period = int(AMBIENT / STEP * (3 if away else 1))                       # rarer when away
                if step // period != before // period:     # crossed, even if sending a frame skipped that very step
                    self.add(step * STEP, 0.55)
        t = self.step * STEP
        self.drops = [d for d in self.drops if t - d[2] < LIFE]
        # still water changes once a second, much later every 4 s. The carp never go back and never leap: however long
        # the wait, one update is at most one second of swimming.
        every = STEP if self.drops else 4 if now - self.last_typed > AWAY else 1
        if self.moved is None:
            self.moved = t
        elif int(t / every) != int(self.moved / every):
            self.swim += SWIM * min(1.0, t - self.moved)
            self.moved = t
        return dict(t=round(self.swim, 2), scene=self.scene, carp=self.opt["carp"],
                    drops=tuple((x, y, round(t - born, 2), p) for x, y, born, p in self.drops))

def sample(scene, t, drops):
    return dict(t=t, scene=scene, carp=True, drops=tuple(drops))

def previews():
    return [("1_typing.png", sample("moon", 3.0, ((60, 36, 1.6, 1.5), (96, 56, 0.9, 1.2), (44, 58, 2.8, 1.0)))),
            ("2_dawn.png", sample("dawn", 94.0, ((84, 46, 2.4, 1.6),))),
            ("3_ink.png", sample("ink", 112.0, ((52, 30, 2.0, 1.4), (106, 52, 1.2, 1.6))))]

def demo():
    t, typed = [0.0], [0]
    a = App(mono=lambda: t[0], counter=lambda: typed[0], persist=False, opts={"drizzle": False})
    a.n = 40
    bursts = {2: 4, 5: 9, 8: 3, 10: 7, 18: 8, 21: 5}
    frames = []
    for i in range(28):
        t[0] = i * STEP
        typed[0] += bursts.get(i, 0)
        if i == 16:
            a.on_key("F13")
        frames.append(a.snapshot())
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
    before = COUNT[0]
    watch_key(0x41); watch_key(0x20); watch_key(0x7C)
    check("counts presses, not chords", COUNT[0] - before, 2)
    COUNT[0] = before
    t, typed = [100.0], [0]
    a = App(mono=lambda: t[0], counter=lambda: typed[0], persist=False, opts={"drizzle": False})
    s0 = a.snapshot()
    check("starts still", s0["drops"], ())
    t[0], typed[0] = 101.0, 3
    s1 = a.snapshot()
    check("a burst drops once", len(s1["drops"]), 1)
    check("same moment, same picture", a.snapshot(), s1)
    t[0], typed[0] = 101.5, 40
    s2 = a.snapshot()
    check("more typing, another ring", (len(s2["drops"]), s2["drops"][0][2]), (2, 0.5))
    check("power is capped", s2["drops"][1][3], 1.6)
    for i in range(20):
        t[0], typed[0] = 102.0 + i * 0.5, typed[0] + 1
        a.snapshot()
    check("not too many rings", len(a.drops), MAX_DROPS)
    t[0] = 130.0
    check("rings die away", a.snapshot()["drops"], ())
    t[0] = 131.0
    q = a.snapshot()
    t[0] = 131.6
    check("still water changes once a second", a.snapshot(), q)
    t[0] = 400.0
    q = a.snapshot()
    t[0] = 403.5
    check("long idle moves less", a.snapshot(), q)
    t[0] = 404.0
    check("and slowly", round(a.snapshot()["t"] - q["t"], 2), SWIM)
    c = App(mono=lambda: t[0], counter=lambda: 0, persist=False, opts={"drizzle": True})
    swum = []
    for i in range(9000):                                  # 450 s with drizzle, through the change to the quiet pond
        t[0] = 1000.0 + i * 0.05
        swum.append(c.snapshot()["t"])
    moves = [n - m for m, n in zip(swum, swum[1:])]
    check("carp never go back or leap", (min(moves) >= 0, max(moves) <= SWIM + 0.01), (True, True))
    t[0] = 500.0
    b = App(mono=lambda: t[0], counter=lambda: 0, persist=False, opts={"drizzle": True})
    got = 0
    for i in range(100):
        t[0] = 500.0 + i * 0.5
        got = max(got, len(b.snapshot()["drops"]))
    check("drizzle", got >= 1, True)
    check("scene chord", (a.scene, a.on_key("F13"), a.scene), ("moon", None, "dawn"))
    for _ in range(3):
        a.on_key("F13")
    check("scenes wrap", a.scene, "moon")
    check("bad options", options({"scene": "lava", "carp": 1, "drizzle": "y"}), DEFAULTS)
    black = bytes(3)
    for _, snap in previews() + [("", f) for f in demo()]:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    worst = sample("moon", 9.0, [(40 + i * 15, 25 + i * 8, 1.0 + i, 1.6) for i in range(MAX_DROPS)])
    render(worst)
    t0 = time.perf_counter()
    for _ in range(5):
        render(worst)
    check("renders quickly with six rings", (time.perf_counter() - t0) / 5 < 0.09, True)
    print("ripple sim:", "ok" if ok else "FAIL")
    return ok
