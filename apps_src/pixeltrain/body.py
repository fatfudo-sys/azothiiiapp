"""ROG AZOTH II train window: a slow journey seen from a window seat.

Outside, layered scenery rolls past at different speeds along three lines: a spring valley, a coast at sunset and a
snowy night. Now and then the train runs through a tunnel or meets another train. Inside, a curtain, a bottle of tea
and a lunch box sway with the car.
Keys (chords only, normal typing is untouched):
  INS+Right next line   INS+Left previous line   INS+Esc quit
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
ROUTES = ("SPRING VALLEY", "SUNSET COAST", "SNOW NIGHT")
PERIODS = {"off": 0, "3": 180, "5": 300, "10": 600}
WX, WY, WW, WH = 30, 6, 101, 60             # the window's glass
TUNNEL, MEET = 53, 37                       # seconds between tunnels and between passing trains
# Things that repeat outside: (pixels per second, spacing in pixels). A frame is one second, so a thing that moves half
# its spacing or more is seen as standing still or running backwards; sim() keeps all of them below that.
PACE = {"poles": (36, 96), "bushes": (30, 72), "cherries": (17, 45), "firs": (15, 37), "lamps": (28, 72),
        "rail": (25, 60)}
FIELDS = ((10, 27), (11, 30), (12, 33), (13, 36))          # the same for the four rows of the rice fields


def event(t):
    """What is special outside at second t: "tunnel", "meet" (another train) or ""."""
    if t % TUNNEL >= TUNNEL - 4:
        return "tunnel"
    if t % MEET >= MEET - 3:
        return "meet"
    return ""


def _column(cv, x, top, color):
    """One column of land from `top` (may be a fraction) to the bottom of the window."""
    y = int(top)
    if y < WY + WH:
        cv.blend(x, y, color, 1 - (top - y))
        cv.rect(x, y + 1, 1, WY + WH - y - 1, color)


def _layer(cv, offset, base, amp, width, seed, color, cap=None, snowline=0):
    """A rolling ridge; cap paints the parts above row `snowline` (snow on the peaks)."""
    for x in range(WX, WX + WW):
        p = x + offset
        v = 0.75 * viz_noise(p / width, seed) + 0.25 * viz_noise(p / (width / 3.3), seed + 1)
        top = base - amp * v
        _column(cv, x, top, color)
        if cap and top < snowline:
            edge = snowline - viz_noise(p / 2.5, seed + 5) * 4
            if edge > top:
                cv.rect(x, int(top) + 1, 1, int(edge - top), cap)


def _things(offset, pitch, seed, chance=1.0):
    """(screen x, number) of the things spaced every `pitch` pixels along the line that are near the window."""
    for i in range(int((WX + offset) // pitch) - 1, int((WX + WW + offset) // pitch) + 2):
        if viz_rand(i, seed) <= chance:
            yield int(i * pitch + viz_rand(i, seed + 1) * pitch * 0.5 - offset), i


def _poles(cv, t, color):
    """Telegraph poles flashing by, with their sagging wires."""
    speed, pitch = PACE["poles"]
    offset = t * speed
    xs = [int(i * pitch - offset) for i in range(int(offset // pitch), int((offset + WX + WW) // pitch) + 2)]
    xs = [xs[0] - pitch] + xs
    for a, b in zip(xs, xs[1:]):
        for wy, sag in ((13, 7), (18, 8)):
            pts = [(a + (b - a) * k / 8.0, wy + sag * (1 - (k / 4.0 - 1) ** 2)) for k in range(9)]
            cv.polyline(pts, 0.9, color, 0.75)
    for x in xs:
        if WX - 6 < x < WX + WW + 6:
            cv.rect(x - 1, 10, 3, WY + WH - 10, color)
            cv.rect(x - 6, 13, 13, 1, color)
            cv.rect(x - 5, 18, 11, 1, color)


def _cloud(cv, x, y, color):
    for dx, dy, r in ((0, 0, 3.5), (5, -2, 4.5), (10, 0, 3.5), (5, 1, 3.5)):
        cv.dot(x + dx, y + dy, r, color)


def _valley(cv, t):
    viz_vgrad(cv, ((74, 158, 242), (168, 214, 255), (232, 244, 255)), WY, 45, WX, WW)
    for k in range(3):
        _cloud(cv, (k * 53 - t * 1.0) % (WW + 40) + WX - 20, 13 + (k * 7) % 12, (255, 255, 255))
    mx = (112 - t * 0.6) % 185 - 12                              # wraps only while it is wholly outside the window
    viz_poly(cv, [(mx - 40, 46), (mx - 8, 17), (mx + 8, 17), (mx + 40, 46)], (96, 120, 186))
    viz_poly(cv, [(mx - 15, 23.5), (mx - 8, 17), (mx + 8, 17), (mx + 15, 23.5), (mx + 9, 22), (mx + 5, 27),
                  (mx, 22), (mx - 6, 26), (mx - 9, 22)], (248, 250, 255))
    _layer(cv, t * 4.0, 49, 13, 26.0, 3, (92, 150, 130))
    _layer(cv, t * 9.0, 52, 8, 19.0, 7, (68, 160, 84))
    cv.rect(WX, 49, WW, WY + WH - 49, (150, 208, 90))             # the rice fields: rows that slide past
    for i, (y, h) in enumerate(((51, 1), (54, 1), (58, 2), (63, 2))):
        cv.rect(WX, y, WW, h, (100, 170, 70))
        speed, pitch = FIELDS[i]
        for x, _ in _things(t * speed, pitch, 20 + i):
            if WX <= x < WX + WW - 4:
                cv.rect(x, y - 1, 2 + i, 1, (196, 232, 250))
    for x, i in _things(t * PACE["cherries"][0], PACE["cherries"][1], 11, 0.85):    # cherry trees
        y = 52 + i % 3
        cv.rect(x, y - 8, 2, 9, (104, 66, 56))
        for dx, dy, r, c in ((1, -13, 6, (255, 168, 196)), (-4, -10, 4.5, (246, 140, 176)),
                             (6, -10, 4.5, (255, 186, 210)), (1, -16, 3.5, (255, 204, 222))):
            cv.dot(x + dx, y + dy, r, c)
    for x, i in _things(t * PACE["bushes"][0], PACE["bushes"][1], 31):    # bushes right by the track
        cv.dot(x, WY + WH, 6 + i % 3, (50, 120, 56))
        cv.dot(x + 5, WY + WH + 1, 5, (68, 142, 62))
    _poles(cv, t, (84, 72, 70))


def _coast(cv, t):
    viz_vgrad(cv, ((66, 50, 124), (204, 82, 122), (255, 150, 80), (255, 208, 120)), WY, 33, WX, WW)
    cv.dot(96, 36, 15, (255, 180, 100), 0.35)
    cv.dot(96, 36, 10, (255, 232, 140))
    for k in range(3):
        x = (k * 47 - t * 1.0) % (WW + 40) + WX - 20
        for dy, dx, w in ((0, 0, 22), (2, 6, 24)):
            cv.rrect(int(x) + dx, 14 + k * 6 % 14 + dy, w, 3, 1, (150, 60, 130), 0.75)
    viz_vgrad(cv, ((244, 138, 100), (120, 74, 140), (36, 56, 112)), 37, WY + WH - 37, WX, WW)
    for i in range(34):                                           # the sun's road on the water, and glints
        y = 38 + int(viz_rand(i, 41) * 18)
        spread = 5 + (y - 37) * 0.7
        x = int(96 + (viz_rand(i + int(t) * 40, 42) - 0.5) * spread * 2)
        if WX <= x < WX + WW - 4:
            cv.rect(x, y, 2 + i % 3, 1, (255, 220, 130))
    ix = (150 - t * 2.2) % (WW + 90) + WX - 45                    # an island with a lighthouse
    viz_poly(cv, [(ix - 24, 39), (ix - 10, 33), (ix + 2, 35), (ix + 12, 30), (ix + 28, 39)], (76, 44, 92))
    cv.rect(int(ix + 11), 20, 4, 11, (250, 240, 230))
    cv.rect(int(ix + 11), 24, 4, 2, (210, 70, 70))
    cv.rect(int(ix + 10), 18, 6, 3, (60, 30, 60))
    if int(t) % 4 < 2:
        cv.dot(ix + 13, 19, 4.5, (255, 248, 180), 0.45)
    cv.dot(ix + 13, 19, 1.2, (255, 255, 210))
    bx = (t * 3.0 + 20) % (WW + 30) + WX - 15                     # a sailing boat
    viz_poly(cv, [(bx, 38), (bx, 47), (bx - 7, 47)], (255, 236, 214))
    viz_poly(cv, [(bx + 2, 41), (bx + 7, 47), (bx + 2, 47)], (255, 200, 190))
    viz_poly(cv, [(bx - 9, 49), (bx + 10, 49), (bx + 6, 52), (bx - 6, 52)], (50, 28, 60))
    _layer(cv, t * 7.0, 62, 7, 17.0, 9, (58, 30, 56))
    for x, i in _things(t * 21.0, 67, 51, 0.7):                   # pines on the shore
        for k in range(3):
            viz_poly(cv, [(x, 42 + k * 5), (x + 5 + k * 2, 51 + k * 5), (x - 5 - k * 2, 51 + k * 5)], (34, 20, 44))
        cv.rect(x - 1, 60, 3, 6, (34, 20, 44))
    cv.rect(WX, 58, WW, 1, (30, 16, 34))                          # the railing along the sea wall
    for x, _ in _things(t * PACE["rail"][0], PACE["rail"][1], 61):
        if WX <= x < WX + WW - 1:
            cv.rect(x, 58, 2, 8, (30, 16, 34))
    _poles(cv, t, (40, 22, 42))


def _snow(cv, t):
    viz_vgrad(cv, ((6, 10, 40), (20, 36, 94), (62, 92, 156)), WY, 45, WX, WW)
    viz_stars(cv, t, 24, area=(WX, WY, WW, 22))
    cv.dot(52, 18, 10, (220, 230, 255), 0.15)
    cv.dot(52, 18, 6.5, (242, 244, 232))
    _layer(cv, t * 1.5, 47, 30, 31.0, 13, (50, 70, 128), (196, 210, 244), 32)
    _layer(cv, t * 5.0, 52, 13, 22.0, 17, (138, 160, 212))
    _layer(cv, t * 11.0, 60, 8, 27.0, 19, (206, 220, 248))
    for x, i in _things(t * 11.0, 43, 71, 0.75):                  # houses with their lights on
        y = 51 + i % 4
        cv.rect(x - 7, y - 7, 15, 9, (62, 40, 48))
        viz_poly(cv, [(x - 10, y - 6), (x + 0.5, y - 14), (x + 11, y - 6)], (240, 246, 255))
        for dx in (-4, 2):
            cv.rect(x + dx, y - 4, 4, 4, (255, 206, 96))
            cv.rect(x + dx + 1, y - 4, 1, 4, (150, 100, 50))
        cv.dot(x, y - 1, 11, (255, 190, 90), 0.12)
        cv.rect(x + 5, y - 14, 2, 4, (62, 40, 48))
    for x, i in _things(t * PACE["firs"][0], PACE["firs"][1], 81, 0.85):    # snowy firs
        y = 59 + i % 5
        for k in range(3):
            viz_poly(cv, [(x, y - 17 + k * 5), (x + 4 + k, y - 9 + k * 5), (x - 4 - k, y - 9 + k * 5)], (20, 48, 66))
            cv.rect(x - 1, y - 16 + k * 5, 3, 1, (228, 238, 255))
    for i in range(46):                                           # falling snow, blown backwards
        x = WX + (viz_rand(i, 91) * WW - t * (9 + 8 * viz_rand(i, 92))) % WW
        y = WY + (viz_rand(i, 93) * WH + t * (6 + 9 * viz_rand(i, 94))) % WH
        if i % 4 == 0:
            cv.dot(x, y, 1.2, (255, 255, 255), 0.9)
        else:
            cv.blend(int(x), int(y), (240, 246, 255), 0.75)
    _poles(cv, t, (22, 22, 40))


def _tunnel(cv, t):
    cv.rect(WX, WY, WW, WH, (10, 8, 10))
    for x, _ in _things(t * PACE["lamps"][0], PACE["lamps"][1], 5):
        for k in range(12):                                       # each lamp leaves a smear
            if WX <= x + k * 2 < WX + WW - 1:
                cv.rect(x + k * 2, 17, 2, 3, viz_mix((255, 186, 80), (10, 8, 10), k / 12.0))
    for y in (34, 52):
        cv.rect(WX, y, WW, 1, (34, 28, 30))
    cv.dot(62, 30, 8, (90, 70, 60), 0.14)                         # the car's lamp mirrored in the dark glass
    cv.rrect(52, 27, 22, 4, 2, (150, 130, 110), 0.35)


def _passing(cv, t):
    """Another train rushes by, filling most of the window."""
    cv.rect(WX, 17, WW, 47, (212, 216, 224))
    cv.rect(WX, 17, WW, 3, (130, 138, 156))
    cv.rect(WX, 49, WW, 5, (50, 140, 100))
    cv.rect(WX, 64, WW, 2, (40, 40, 48))
    for x, i in _things(t * 53.0, 22, 3):
        cv.rrect(x, 25, 17, 18, 3, (38, 50, 80))
        if viz_rand(i, 4) < 0.5:
            cv.rrect(x + 2, 27, 13, 14, 2, (255, 224, 160))
            cv.dot(x + 6 + i % 5, 35, 2.6, (90, 70, 80))
            cv.rrect(x + 3 + i % 5, 37, 7, 4, 2, (90, 70, 80))
    for k in range(9):                                            # speed streaks
        x = WX + int(viz_rand(k + int(t) * 9, 8) * (WW - 24))
        cv.rect(x, 21 + k * 5, 22, 1, (248, 250, 255))


def _cabin(cv, t, dim, moving):
    """Everything inside: wall, window frame, blind, curtain, the little table and the seat tops."""
    wall, trim = (58, 92, 90), (196, 168, 122)
    cv.rect(X0, 0, VIZ_W, WY, wall)
    cv.rect(X0, WY + WH, VIZ_W, H - WY - WH, wall)
    cv.rect(X0, WY, WX - X0, WH, wall)
    cv.rect(WX + WW, WY, X1 + 1 - WX - WW, WH, wall)
    for y in range(WY, WY + 7):                                   # rounded glass corners
        d = WY + 7 - y - 0.5
        cut = int(7 - max(0.0, 49 - d * d) ** 0.5 + 0.5)
        if cut > 0:
            for yy in (y, 2 * WY + WH - 1 - y):
                cv.rect(WX, yy, cut, 1, wall)
                cv.rect(WX + WW - cut, yy, cut, 1, wall)
    cv.rframe(WX - 3, WY - 3, WW + 6, WH + 6, 10, trim, 3.0)
    cv.rframe(WX - 1, WY - 1, WW + 2, WH + 2, 8, (40, 36, 34), 1.2)
    cv.rect(WX + 2, WY, WW - 4, 3, (224, 204, 160))               # the blind, rolled up
    cv.rect(WX + 2, WY + 3, WW - 4, 1, (150, 128, 96))
    cv.rect(80, WY + 4, 1, 3 + (int(t) % 2 if moving else 0), (150, 128, 96))
    cv.dot(80.5, WY + 8 + (int(t) % 2 if moving else 0), 1.6, (224, 204, 160))
    swing = (0, 1, 0, -1)[int(t) % 4] if moving else 0            # curtain on the left, tied back
    viz_poly(cv, [(21, 0), (41, 0), (38, 14), (31 + swing, 37), (36 + swing, 66), (21, 68)], (186, 66, 62))
    for x0, x1 in ((25, 24), (31, 27), (36, 29)):
        cv.polyline([(x0, 2), (x1, 34), (x1 + 2 + swing, 64)], 1.2, (138, 40, 46))
    cv.rrect(21, 35, 12 + swing, 5, 2, (236, 190, 90))
    cv.rect(X0, 68, VIZ_W, 3, (232, 204, 150))                    # the little table
    cv.rect(X0, 71, VIZ_W, 3, (150, 108, 70))
    j = int(t) % 2 if moving else 0
    cv.rrect(104, 53 + j, 10, 18 - j, 3, (176, 214, 170))         # a bottle of tea
    cv.rect(105, 60, 8, 8, (240, 240, 232))
    cv.rect(107, 62, 4, 4, (60, 130, 70))
    cv.rect(106, 50 + j, 6, 4, (60, 130, 70))
    cv.rect(105, 55 + j, 1, 4, (232, 250, 232))
    cv.rrect(46, 62, 25, 9, 2, (60, 34, 34))                      # a lunch box, open
    cv.rect(48, 63, 12, 6, (246, 244, 232))
    for dx, dy in ((50, 64), (53, 66), (56, 64), (58, 67), (51, 67)):     # sesame on the rice
        cv.pset(dx, dy, (60, 50, 44))
    cv.rect(54, 63, 2, 1, (90, 160, 80))
    for dx, dy, c in ((61, 63, (240, 190, 70)), (65, 63, (240, 190, 70)), (61, 66, (90, 160, 80)),
                      (65, 66, (230, 120, 80))):
        cv.rect(dx, dy, 3, 3, c)
    viz_poly(cv, [(82, 70), (88, 60 + j), (94, 70)], (248, 248, 240))      # a rice ball
    cv.rect(85, 66, 6, 4, (30, 50, 40))
    for x in (24, 112):                                           # the seats' tops in front
        cv.rrect(x, 76, 30, 16, 7, (40, 60, 108))
        cv.rrect(x + 5, 77, 20, 6, 2, (232, 232, 226))
    if dim:                                                       # night or tunnel: the car is darker than by day
        viz_shade(cv, 0.6, range(0, WY - 1))
        viz_shade(cv, 0.68, range(WY + WH + 2, H))


def render(s):
    cv = Canvas()
    t, route, what = s["t"], s["route"], s["event"]
    if what == "tunnel":
        _tunnel(cv, t)
    else:
        (_valley, _coast, _snow)[route](cv, t)
        if what == "meet":
            _passing(cv, t)
    for k in range(13):                                           # a reflection across the glass
        for dx in (0, 1, 2, 9):
            cv.blend(116 - k + dx, 9 + k * 2, LABEL, 0.10)
            cv.blend(116 - k + dx, 10 + k * 2, LABEL, 0.10)
    _cabin(cv, t, what == "tunnel" or route == 2, True)
    if s["cap"]:
        name = ROUTES[route]
        w = text_width(name) + 12
        cv.rrect(CX - w // 2, 74, w, 11, 4, BLACK, 0.82)
        ctext(cv, name, 76, 1, (255, 232, 190))
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        st = load_settings({"route": 0}) if persist else {"route": 0}
        self.route = st["route"] % len(ROUTES)
        self.since = now()
        self.cap_until = now() + 5
        self.change, self.scenery_events, self.opt_at = "5", True, 0.0
        self._options()

    def _options(self):
        if self.persist:
            o = load_options({"change": "5", "events": True})
            self.change = o["change"] if o["change"] in PERIODS else "5"
            self.scenery_events = o["events"]

    def current(self):
        """The line on screen: the chosen one, moved on by the automatic change."""
        period = PERIODS[self.change]
        moved = int((self.now() - self.since) // period) if period else 0
        return (self.route + moved) % len(ROUTES)

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        step = {"F13": 1, "F14": -1}.get(key)
        if step is None:
            return
        self.route = (self.current() + step) % len(ROUTES)
        self.since = self.now()
        self.cap_until = self.now() + 4
        if self.persist:
            save_settings({"route": self.route})

    def snapshot(self):
        now = self.now()
        if now >= self.opt_at:
            self.opt_at = now + 3
            self._options()
        t = int(now) % 86400
        return {"t": t, "route": self.current(), "event": event(t) if self.scenery_events else "",
                "cap": now < self.cap_until}


def _snap(route, t, cap=False, what=None):
    return {"t": t, "route": route, "event": event(t) if what is None else what, "cap": cap}


def previews():
    return [("1_valley.png", _snap(0, 2, what="")), ("2_coast.png", _snap(1, 13, what="")),
            ("3_snow.png", _snap(2, 9, what=""))]


def demo():
    frames = [_snap(0, 1 + i, cap=i < 2) for i in range(8)]
    frames += [_snap(0, TUNNEL - 3 + i, what="tunnel") for i in range(3)]
    frames += [_snap(1, 8 + i, cap=i < 2, what="") for i in range(6)]
    frames += [_snap(1, 35 + i, what="meet") for i in range(2)]
    frames += [_snap(2, 3 + i, cap=i < 2, what="") for i in range(7)]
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
    check("events", [event(t) for t in (0, TUNNEL - 5, TUNNEL - 4, TUNNEL - 1, TUNNEL, MEET - 3, MEET)],
          ["", "", "tunnel", "tunnel", "", "meet", ""])
    clock = [1000.0]
    a = App(now=lambda: clock[0], persist=False)
    check("start", (a.current(), a.change, a.snapshot()["cap"]), (0, "5", True))
    clock[0] += 301
    check("auto change", a.current(), 1)
    a.on_key("F13")
    check("next from what is shown", (a.route, a.current()), (2, 2))
    a.on_key("F14")
    a.on_key("F14")
    a.on_key("F14")
    check("wrap", a.current(), 2)
    a.change = "off"
    clock[0] += 5000
    check("no auto change", a.current(), 2)
    a.scenery_events = False
    clock[0] = TUNNEL * 1000 - 2.0
    check("events off", a.snapshot()["event"], "")
    check("motion reads onwards", [v / gap < 0.45 for v, gap in list(PACE.values()) + list(FIELDS)], [True] * 10)
    slow = 0.0
    for route in range(3):
        for t, what in ((0, ""), (7, ""), (33, ""), (50, "tunnel"), (35, "meet"), (86399, "")):
            t0 = time.perf_counter()
            cv = render(_snap(route, t, t == 7, what))
            slow = max(slow, time.perf_counter() - t0)
            black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                        not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
            check("safe area %d %d" % (route, t), black, True)
    check("render time", slow < 0.5, True)
    print("pixeltrain sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
