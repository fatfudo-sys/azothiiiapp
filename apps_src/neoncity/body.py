"""ROG AZOTH II neon city: a rainy night in neon.

Three animated night scenes: a street of neon signs that slowly scrolls past with parallax towers, a rooftop with a
big billboard and a cat, and a narrow lantern-lit alley. Rain falls and the wet ground mirrors the lights.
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
SCENES = ("NEON STREET", "ROOFTOP", "LANTERN ALLEY")
RAIN = {"off": 0, "drizzle": 22, "rain": 46, "storm": 80}
PINK, CYAN_N, ORANGE_N, LIME, GOLD = (255, 46, 150), (40, 230, 255), (255, 128, 30), (90, 255, 140), (255, 206, 60)


def _reflect(cv, ground, t, keep=0.55, tint=(14, 10, 30)):
    """Wet ground: every row below `ground` is the mirror of a row above it, shaken sideways and dimmed."""
    table = bytes(int(v * keep) for v in range(256))
    n = (X1 - X0 + 1) * 3
    base = bytes((tint[2], tint[1], tint[0])) * (X1 - X0 + 1)
    for y in range(ground, H):
        d = y - ground
        sy = ground - 1 - int(d * 1.35)
        if sy < 0:
            break
        i = (sy * W + X0) * 3
        row = cv.px[i:i + n].translate(table)
        dx = int(round(math.sin(d * 1.9 + t * 2.3) * (0.4 + d * 0.11))) * 3
        if dx:
            row = row[dx:] + row[:dx]
        if d % 4 == 3:                                            # broken lines of the ripples
            row = bytearray((a + b) >> 1 for a, b in zip(row, base))
        j = (y * W + X0) * 3
        cv.px[j:j + n] = bytes(max(a, b) for a, b in zip(row, base))


def _towers(cv, scroll, pitch, lo, hi, base, body, lit, seed, density):
    """A row of towers with lit windows, endless: tower i starts at i * pitch - scroll."""
    for i in range(int((X0 + scroll) // pitch) - 1, int((X1 + scroll) // pitch) + 2):
        x = int(i * pitch - scroll)
        w = pitch - 2 - int(viz_rand(i, seed) * (pitch // 3))
        top = hi - int(viz_rand(i, seed + 1) * (hi - lo))
        x0, x1 = max(X0, x), min(X1 + 1, x + w)
        if x1 <= x0:
            continue
        cv.rect(x0, top, x1 - x0, base - top, body)
        if viz_rand(i, seed + 2) > 0.6:                           # an antenna
            if X0 <= x + w // 2 <= X1:
                cv.rect(x + w // 2, top - 6, 1, 6, body)
        for wy in range(top + 3, base - 2, 4):
            for wx in range(x + 2, x + w - 2, 3):
                r = viz_rand((i * 97 + wx - x) * 131 + wy, seed + 3)
                if r < density and X0 <= wx <= X1:
                    cv.pset(wx, wy, lit[int(r * 1000) % len(lit)])
                    cv.pset(wx, wy + 1, viz_mix(body, lit[int(r * 1000) % len(lit)], 0.6))


def _walker(cv, x, y, color, umbrella, step):
    """A small person under an umbrella, feet at y."""
    if not X0 - 10 <= x <= X1 + 10:
        return
    ink = (4, 3, 10)
    cv.dot(x + 0.5, y - 9, 9, umbrella, 0.16)                     # the light under the umbrella
    cv.rrect(x - 2, y - 11, 5, 8, 2, ink)
    cv.dot(x + 0.5, y - 13, 2.2, ink)
    cv.polyline([(x, y - 4), (x - 1 - step, y)], 1.4, ink)
    cv.polyline([(x + 1, y - 4), (x + 2 + step, y)], 1.4, ink)
    cv.polyline([(x + 1, y - 9), (x + 2, y - 16)], 1.0, ink)
    viz_poly(cv, [(x - 8, y - 15), (x - 4, y - 19), (x + 1, y - 20.5), (x + 7, y - 19), (x + 11, y - 15)], umbrella)
    cv.polyline([(x - 6, y - 17), (x + 1, y - 20), (x + 9, y - 17)], 1.0, LABEL, 0.45)


# ---- scene 0: the street, scrolling ---------------------------------------------------------------------------
SIGNS = (("BAR", PINK, "h"), ("HOTEL", CYAN_N, "v"), ("RAMEN", ORANGE_N, "bowl"), ("24H", LIME, "box"),
         ("CAFE", GOLD, "h"))


def _sign(cv, kind, word, color, x, on):
    """One neon sign on a building that starts at x."""
    if kind == "v":
        viz_neon_frame(cv, x + 12, 8, 17, 54, PINK, 4, 3.0, on)
        for i, ch in enumerate(word):
            viz_neon_text(cv, ch, 11 + i * 10, 8, color, x + 17, 3.0, on, 0.15)
    elif kind == "bowl":
        viz_neon_path(cv, [_arc(x + 22, 26, 11, 9, 0, 180, 10) + [(x + 33, 26), (x + 11, 26)],
                           [(x + 17, 22), (x + 15, 19), (x + 18, 15)], [(x + 24, 22), (x + 22, 19), (x + 25, 15)]],
                      LABEL, 1.4, 3.0, on)
        viz_neon_text(cv, word, 42, 10, color, x + 1, 4.0, on, 0.13)
    elif kind == "box":
        viz_neon_frame(cv, x + 5, 24, 35, 23, color, 6, 3.5, on)
        viz_neon_text(cv, word, 30, 11, LABEL, x + 11, 3.0, on, 0.13)
    else:
        viz_neon_text(cv, word, 24, 14, color, x + 6 if word == "BAR" else x + 4, 4.5, on, 0.13)
        viz_neon_path(cv, [[(x + 6, 43), (x + 34, 43)], [(x + 28, 39), (x + 34, 43), (x + 28, 47)]],
                      CYAN_N if word == "BAR" else PINK, 1.4, 3.0, on)


def _street(cv, t, rain):
    viz_vgrad(cv, ((12, 8, 40), (60, 20, 92), (170, 48, 124)), 0, 66)
    _towers(cv, t * 1.0, 17, 14, 40, 66, (44, 28, 90), ((170, 140, 240), (120, 200, 250)), 11, 0.28)
    _towers(cv, t * 2.0, 25, 30, 50, 66, (24, 16, 54), ((255, 196, 110), (130, 220, 255)), 23, 0.24)
    scroll, pitch = t * 5.0, 50
    for i in range(int((X0 + scroll) // pitch) - 1, int((X1 + scroll) // pitch) + 1):
        x = int(i * pitch - scroll)
        word, color, kind = SIGNS[i % len(SIGNS)]
        top = 4 if kind == "v" else 14 + int(viz_rand(i, 5) * 5)
        x0, x1 = max(X0, x + 2), min(X1 + 1, x + 46)
        if x1 > x0:
            cv.rect(x0, top, x1 - x0, 66 - top, (12, 8, 24))
            cv.rect(x0, top, x1 - x0, 1, viz_mix((12, 8, 24), color, 0.5))
        door = max(X0, x + 14), min(X1 + 1, x + 34)
        if door[1] > door[0] and kind != "v":                     # a lit shop front with a striped awning
            cv.rect(door[0], 54, door[1] - door[0], 12, viz_mix(BLACK, color, 0.34))
            for k in range(x + 12, x + 36, 4):
                if X0 <= k <= X1 - 1:
                    cv.rect(k, 52, 2, 3, viz_mix(color, BLACK, 0.3))
        if X0 - 50 < x < X1:
            _sign(cv, kind, word, color, x, (int(t) + i * 5) % 17 != 0)
    cv.rect(X0, 65, VIZ_W, 1, (90, 60, 130))
    _reflect(cv, 66, t, 0.55)
    wx = X0 - 12 + (t * 6.0 + 62) % (VIZ_W + 24)                 # walks against the scroll, so the motion shows
    _walker(cv, int(wx), 77, (255, 60, 90), (232, 44, 92), int(t) % 2 * 2)
    car = (t * 31.0) % 260 - 60                                   # now and then a car's lamps go by
    if X0 - 6 < car < X1 + 6:
        for dx, c, a in ((0, (255, 240, 200), 1.0), (-7, (255, 240, 200), 0.5), (-14, (255, 240, 200), 0.2)):
            cv.dot(car + dx, 82, 1.8, c, a)


# ---- scene 1: rooftop ------------------------------------------------------------------------------------------
def _rooftop(cv, t, rain):
    viz_vgrad(cv, ((2, 10, 26), (8, 38, 62), (30, 92, 102)), 0, 70)
    cv.dot(118, 26, 17, (190, 240, 220), 0.10)
    cv.dot(118, 26, 11, (214, 244, 226))
    for dx, dy, r in ((-4, -2, 2.4), (3, 4, 1.8), (2, -5, 1.2)):
        cv.dot(118 + dx, 26 + dy, r, (176, 214, 200))
    _towers(cv, t * 0.3, 11, 34, 52, 70, (12, 52, 68), ((120, 210, 200), (255, 196, 90)), 31, 0.18)
    _towers(cv, t * 0.6, 19, 46, 60, 70, (6, 28, 42), ((255, 186, 80), (255, 226, 150)), 41, 0.24)
    bx = X1 + 30 - (t * 2.5) % (VIZ_W + 70)                       # a blimp with a light strip
    viz_poly(cv, _arc(bx, 9, 13, 5, 0, 360, 16), (60, 92, 108))
    viz_poly(cv, [(bx + 9, 9), (bx + 17, 3), (bx + 15, 9), (bx + 17, 15)], (60, 92, 108))
    for k in range(4):
        if X0 <= bx - 6 + k * 4 <= X1:
            cv.pset(int(bx - 6 + k * 4), 10, (255, 214, 110) if (k + int(t)) % 4 else LABEL)
    for x in (34, 78):                                            # the billboard's legs and frame
        cv.rect(x, 40, 3, 30, (20, 14, 10))
    cv.polyline([(35, 68), (79, 46)], 1.0, (40, 28, 18))
    cv.rrect(26, 12, 64, 36, 4, (10, 6, 6))
    viz_neon_frame(cv, 26, 12, 64, 36, ORANGE_N, 5, 3.5)
    step = int(t) % 3                                             # the steaming cup on the billboard
    viz_neon_path(cv, [[(33, 26), (35, 38), (39, 42), (47, 42), (51, 38), (53, 26), (33, 26)],
                       _arc(53, 32, 6, 5, -80, 80, 6)], GOLD, 1.6, 3.5)
    for k in range(3):
        x, rise = 37 + k * 6, (step + k) % 3
        viz_neon_path(cv, [[(x, 23 - rise), (x - 2, 20 - rise), (x + 1, 17 - rise)]], (255, 244, 220), 1.2, 2.0)
    viz_neon_text(cv, "HOT", 18, 9, CYAN_N, 64, 3.5, True, 0.15)
    viz_neon_text(cv, "24H", 32, 9, PINK, 64, 3.5, (int(t) % 11) != 0, 0.15)
    cv.rect(X0, 68, VIZ_W, 18, (8, 8, 14))
    cv.rect(X0, 68, VIZ_W, 2, (70, 110, 120))
    for x in range(X0 + 2, X1, 13):
        cv.rect(x, 73, 9, 1, (22, 30, 40))
        cv.rect(x + 6, 80, 9, 1, (22, 30, 40))
    cv.rect(98, 58, 22, 10, (16, 22, 30))                         # air conditioner unit
    cv.ring(104, 63, 3.2, 1.0, (60, 80, 92))
    cv.rect(110, 61, 8, 1, (60, 80, 92))
    cv.rect(110, 64, 8, 1, (60, 80, 92))
    ink, edge = (2, 2, 4), (120, 190, 190)                        # a cat on the ledge, tail swinging
    swing = (-5, -1, 3, -1)[int(t) % 4]
    cv.polyline([(132, 66), (137, 70), (136 + swing * 0.3, 76), (133 + swing, 80)], 2.6, ink)
    cv.polyline([(132, 66), (137, 70), (136 + swing * 0.3, 76), (133 + swing, 80)], 0.8, edge, 0.5)
    cv.dot(128, 62, 6.4, ink)
    cv.rrect(122, 61, 13, 8, 3, ink)
    cv.dot(126, 52, 4.8, ink)
    viz_poly(cv, [(121.5, 51), (122, 44), (126, 48)], ink)
    viz_poly(cv, [(126, 48), (130.5, 44), (130.5, 51)], ink)
    cv.ring(126, 52, 4.8, 0.9, edge, 0.42, 150)
    if int(t) % 7 != 3:
        cv.rect(123, 51, 2, 1, (255, 222, 80))
        cv.rect(127, 51, 2, 1, (255, 222, 80))


# ---- scene 2: the alley ----------------------------------------------------------------------------------------
def _alley(cv, t, rain):
    vx, vy = 80, 40
    viz_vgrad(cv, ((20, 4, 18), (60, 14, 34), (150, 50, 46)), 0, 62)
    cv.dot(vx, vy + 4, 26, (255, 150, 90), 0.16)
    cv.dot(vx, vy + 6, 15, (255, 186, 120), 0.22)
    for i, (x, w, top) in enumerate(((66, 9, 26), (74, 12, 32), (85, 9, 22), (92, 6, 34))):
        cv.rect(x, top, w, vy + 12 - top, (64, 20, 36))
        for k in range(top + 3, vy + 8, 5):
            cv.rect(x + 2 + (k + i) % 3, k, 2, 2, (255, 190, 100))
    viz_poly(cv, [(X0, 0), (58, 0), (66, 22), (66, 52), (X0, 82)], (26, 8, 22))
    viz_poly(cv, [(X1 + 1, 0), (103, 0), (95, 22), (95, 52), (X1 + 1, 82)], (20, 8, 20))
    for side, edge in ((1, 58), (-1, 103)):
        for k in range(3):                                        # floor ledges running towards the far end
            y0 = 8 + k * 24
            cv.polyline([(X0 if side > 0 else X1, y0 - 4 + k * 8), (66 if side > 0 else 95, 24 + k * 9)], 1.0,
                        (70, 28, 50))
    viz_poly(cv, [(X0, 82), (66, 52), (95, 52), (X1 + 1, 82), (X1 + 1, H), (X0, H)], (56, 22, 38))
    for x in (30, 58, 102, 130):                                  # paving that runs to the far end
        cv.polyline([(x, H), (vx + (x - vx) * 0.28, 52)], 1.0, (100, 42, 52))
    for y in (55, 60, 68):
        cv.rect(X0 + max(0, 66 - y), y, VIZ_W - 2 * max(0, 66 - y), 1, (84, 34, 48))
    for i, (x0, x1, y0, y1) in enumerate(((44, 50, 28, 38), (53, 57, 32, 39), (44, 50, 49, 56), (110, 116, 33, 43),
                                          (121, 130, 31, 45))):   # lit windows in the walls, seen slant
        c = ((255, 180, 92), (255, 210, 130), (130, 206, 220))[i % 3]
        k = 3 if x0 < vx else -3
        viz_poly(cv, [(x0, y0), (x1, y0 + max(0, k)), (x1, y1 - max(0, -k) // 2), (x0, y1)], viz_mix(BLACK, c, 0.72))
        cv.rect((x0 + x1) // 2, y0 + 1, 1, y1 - y0 - 1, (30, 10, 22))
    cv.rect(X0 + 3, 4, 17, 46, (8, 4, 12))
    viz_neon_frame(cv, X0 + 3, 4, 17, 46, PINK, 4, 3.5)
    for i, ch in enumerate("SAKE"):
        viz_neon_text(cv, ch, 8 + i * 10, 8, LABEL, 29 if ch != "E" else 30, 2.5, True, 0.15)
    cv.rect(108, 8, 29, 15, (8, 4, 12))
    viz_neon_frame(cv, 108, 8, 29, 15, CYAN_N, 4, 3.0)
    viz_neon_text(cv, "OPEN", 12, 7, CYAN_N, 111, 2.5, (int(t) % 13) != 0, 0.16)
    viz_neon_path(cv, [[(58, 16), (58, 34)], [(62, 20), (62, 32)]], GOLD, 1.2, 3.0)
    viz_neon_path(cv, [[(100, 28), (100, 42)]], LIME, 1.2, 3.0)
    cv.rect(X0 + 6, 50, 26, 22, (92, 38, 26))                     # the noodle stall with its cloth
    for k in range(3):
        cv.rect(X0 + 7 + k * 9, 50, 7, 9 + (int(t) + k) % 2, (178, 36, 46))
    cv.rect(X0 + 8, 62, 22, 9, (255, 190, 100))
    cv.dot(X0 + 19, 66, 3.4, (40, 16, 14))
    cv.rrect(X0 + 14, 68, 11, 6, 2, (40, 16, 14))
    for k in range(3):
        y = 46 - (int(t) + k * 4) % 12                      # rises 1 px a second
        cv.dot(X0 + 14 + k * 5 + math.sin(t + k * 2) * 2, y, 2.0, (230, 220, 230), 0.22)
    cv.polyline([(58, 0), (78, 9), (103, 2)], 1.0, (10, 4, 8))    # strings of lanterns
    for i, (x, y, r) in enumerate(((112, 36, 6.4), (103, 40, 4.4), (97, 43, 3.0), (68, 10, 3.6), (88, 9, 3.0))):
        sway = math.sin(t * 1.7 + i) * r * 0.22
        cv.polyline([(x, y - r - 4), (x + sway, y - r)], 1.0, (90, 40, 30))
        cv.dot(x + sway, y, r * 1.9, (255, 80, 40), 0.20)
        viz_poly(cv, _arc(x + sway, y, r * 0.85, r, 0, 360, 14), (238, 52, 40))
        cv.rect(int(x + sway - r * 0.5), int(y - r), int(r) + 1, 1, GOLD)
        cv.rect(int(x + sway - r * 0.5), int(y + r - 1), int(r) + 1, 1, GOLD)
        cv.dot(x + sway - r * 0.2, y - r * 0.2, r * 0.35, (255, 200, 120), 0.8)
    _reflect(cv, 73, t, 0.7, (20, 8, 20))
    walk = int(t) % 2
    _walker(cv, 80 + int(math.sin(t * 0.21) * 7), 62, (10, 4, 10), (70, 196, 220), walk)


def render(s):
    cv = Canvas()
    t, scene = s["t"], s["scene"]
    (_street, _rooftop, _alley)[scene](cv, t, s["rain"])
    n = RAIN[s["rain"]]
    if n:
        viz_rain(cv, t + 0.3, n, (150, 190, 255), 1 + scene, splash=False)
        for i in range(n // 7):                                   # splashes on the ground
            k = int(t * 2) * 13 + i
            x, y = X0 + 3 + int(viz_rand(k, 7) * (VIZ_W - 6)), 70 + int(viz_rand(k, 8) * 14)
            for dx, dy in ((-2, 0), (-1, -1), (1, -1), (2, 0)):
                if X0 <= x + dx <= X1:
                    cv.blend(x + dx, y + dy, (190, 210, 255), 0.55)
    if s["cap"]:
        name = SCENES[scene]
        w = text_width(name) + 10
        cv.rrect(CX - w // 2, 73, w, 11, 5, BLACK, 0.82)
        ctext(cv, name, 75, 1, LABEL)
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        st = load_settings({"scene": 0}) if persist else {"scene": 0}
        self.scene = st["scene"] % len(SCENES)
        self.cap_until = now() + 5
        self.rain, self.opt_at = "rain", 0.0
        self._options()

    def _options(self):
        if self.persist:
            v = load_options({"rain": "rain"})["rain"]
            self.rain = v if v in RAIN else "rain"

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
        return {"t": int(now) % 86400, "scene": self.scene, "rain": self.rain, "cap": now < self.cap_until}


def _snap(scene, t, cap=False, rain="rain"):
    return {"t": t, "scene": scene, "rain": rain, "cap": cap}


def previews():
    return [("1_street.png", _snap(0, 9)), ("2_rooftop.png", _snap(1, 16)), ("3_alley.png", _snap(2, 4))]


def demo():
    frames = []
    for i in range(24):
        scene = i // 8
        frames.append(_snap(scene, 6 + i * 1.0, cap=i % 8 < 2))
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
    clock = [1000.0]
    a = App(now=lambda: clock[0], persist=False)
    check("start", (a.scene, a.snapshot()["cap"]), (0, True))
    a.on_key("F13")
    check("next", a.scene, 1)
    a.on_key("F14")
    a.on_key("F14")
    check("wrap", a.scene, 2)
    a.on_key("F9")
    check("other key ignored", a.scene, 2)
    clock[0] += 10
    check("caption hides", a.snapshot()["cap"], False)
    check("whole seconds", a.snapshot()["t"], 1010)
    slow = 0.0
    for scene in range(3):
        for t in (0, 3, 11, 26, 86399):
            for rain in RAIN:
                t0 = time.perf_counter()
                cv = render(_snap(scene, t, t == 3, rain))
                slow = max(slow, time.perf_counter() - t0)
                black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                            not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
                check("safe area %d %d" % (scene, t), black, True)
    check("render time", slow < 0.5, True)
    print("neoncity sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
