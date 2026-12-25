"""ROG AZOTH II pixel cafe: a little coffee shop in pixel art that follows the time of day.

Morning light, a busy noon, an orange evening and a closed night with a sleeping cat. The window, the lamps, the
barista, the guest and the cat change with the hour; steam rises and people walk past outside.
Keys (chords only, normal typing is untouched):
  INS+Right next time of day (AUTO, MORNING, NOON, EVENING, NIGHT)   INS+Left previous   INS+Esc quit
Everything is drawn on the PC; no network. AUTO reads the PC clock.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}          # chord-only codes: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
MODES = ("auto", "morning", "noon", "evening", "night")
TINT = {"morning": (1.0, 0.97, 0.92), "noon": (1.06, 1.06, 1.06), "evening": (1.0, 0.82, 0.72),
        "night": (0.50, 0.48, 0.70)}
SKY = {"morning": ((150, 196, 240), (255, 222, 188)), "noon": ((64, 150, 240), (176, 222, 255)),
       "evening": ((76, 46, 120), (255, 132, 70)), "night": ((6, 8, 30), (28, 34, 84))}
INK = (34, 20, 22)


def phase_of(hour):
    """The part of the day an hour (0..23) belongs to."""
    if 6 <= hour < 11:
        return "morning"
    if 11 <= hour < 17:
        return "noon"
    if 17 <= hour < 20:
        return "evening"
    return "night"


PERSON = ("...oooo...", "..ohhhho..", ".ohhhhhho.", ".ohsssshho", ".osksskso.", ".osssssso.", "..ossmso..",
          "...ooooo..")
CAT_SIT = ("o.....o...", "oco..oco..", "occooocco.", "ocecccecc.", "occcpcccc.", ".occcccco.", "..occccco.",
           "..occwcco.", "..ocwwwco.", "..ocwwwco.", "..ooooooo.")
CAT_SLEEP = ("...o...o......", "..oco.oco.....", "..ocooocooooo.", ".occcccccccccoo", "occzcccczcccccco",
             "occccpccccccccco", ".ooccccccccccco.", "...ooooooooooo..")
CAT_INK = {"o": INK, "c": (232, 150, 62), "w": (255, 236, 210), "e": (40, 90, 40), "p": (255, 130, 140),
           "z": INK}


def _person(cv, x, y, shirt, hair, skin=(244, 190, 148), blink=False):
    """Head (8 rows) and shoulders of somebody, top left at (x, y)."""
    ink = {"o": INK, "h": hair, "s": skin, "k": INK if not blink else (170, 110, 90), "m": (190, 80, 80)}
    cv.sprite(PERSON, x, y, ink)
    cv.rect(x + 1, y + 8, 9, 1, shirt)
    cv.rect(x, y + 9, 11, 10, shirt)
    cv.rect(x - 1, y + 11, 1, 8, INK)
    cv.rect(x + 11, y + 11, 1, 8, INK)


def _window(cv, ph, t):
    x, y, w, h = 27, 8, 46, 38
    cv.rect(x - 3, y - 3, w + 6, h + 7, INK)
    cv.rect(x - 2, y - 2, w + 4, h + 4, (126, 76, 44))
    viz_vgrad(cv, SKY[ph], y, h, x, w)
    if ph == "night":
        for i in range(14):
            sx, sy = x + int(viz_rand(i, 3) * w), y + int(viz_rand(i, 4) * 16)
            cv.pset(sx, sy, (255, 255, 255) if (i + int(t)) % 5 else (120, 140, 190))
        cv.dot(x + 36, y + 8, 4.5, (240, 240, 214))
        cv.dot(x + 38, y + 7, 3.8, (14, 18, 50))
    elif ph == "evening":
        cv.dot(x + 30, y + 24, 9, (255, 190, 90), 0.4)
        cv.dot(x + 30, y + 25, 6, (255, 214, 120))
    else:
        cv.dot(x + (10 if ph == "morning" else 34), y + (13 if ph == "morning" else 7), 4.5, (255, 244, 170))
        for k in range(2):                                        # clouds drifting
            cx = (k * 29 + t * 1.3) % (w + 20) - 10
            cy = y + 6 + k * 7
            for dx, dw, dy in ((0, 10, 2), (2, 6, 0), (5, 7, 3)):
                a, b = max(0, int(cx) + dx), min(w, int(cx) + dx + dw)
                if b > a:
                    cv.rect(x + a, cy + dy, b - a, 3, (250, 250, 255))
    far = {"morning": (150, 152, 186), "noon": (130, 160, 196), "evening": (96, 50, 100), "night": (18, 20, 46)}[ph]
    for i, (bx, bw, bh) in enumerate(((0, 9, 17), (9, 7, 12), (16, 11, 21), (27, 8, 13), (35, 11, 18))):
        cv.rect(x + bx, y + h - 8 - bh, bw, bh, far)
        for wy in range(y + h - 8 - bh + 2, y + h - 10, 4):
            for wx in range(x + bx + 1, x + bx + bw - 1, 3):
                lit = ph in ("night", "evening") and viz_rand(wx * 31 + wy, i) < 0.4
                cv.rect(wx, wy, 1, 2, (255, 210, 110) if lit else viz_mix(far, LABEL, 0.22))
    cv.rect(x, y + h - 8, w, 8, {"night": (26, 26, 40), "evening": (110, 70, 80)}.get(ph, (150, 140, 136)))
    cv.rect(x + 5, y + 20, 2, 12, (90, 56, 40))                  # a tree on the pavement
    leaf = {"night": (20, 60, 52), "evening": (150, 86, 50)}.get(ph, (74, 160, 84))
    for dx, dy, r in ((6, 19, 5.5), (3, 22, 4), (10, 22, 3.5)):
        cv.dot(x + dx, y + dy, r, leaf)
    walkers = {"morning": 2, "noon": 3, "evening": 2, "night": 0}[ph]
    for k in range(walkers):                                      # people passing by
        d = -1 if k == 1 else 1
        px = int((k * 23 + d * t * (3.0 + k)) % (w + 12)) - 6
        col = ((200, 70, 70), (60, 90, 170), (70, 130, 80))[k]
        step = (int(t) + k) % 2
        for rx, ry, rw, rh, c in ((1, 26, 3, 3, (232, 178, 140)), (0, 29, 5, 6, col), (1 - step, 35, 2, 3, INK),
                                  (2 + step, 35, 2, 3, INK), (1, 25, 3, 1, INK)):
            a, b = max(0, px + rx), min(w, px + rx + rw)
            if b > a:
                cv.rect(x + a, y + ry, b - a, rh, c)
    cv.rect(x + w // 2, y, 1, h, (126, 76, 44))
    cv.rect(x, y + 13, w, 1, (126, 76, 44))
    cv.rect(x - 4, y + h + 2, w + 8, 4, INK)
    cv.rect(x - 3, y + h + 2, w + 6, 2, (176, 112, 62))


def _room(cv, ph, t):
    cv.rect(X0, 0, VIZ_W, 60, (170, 112, 88))                    # wall with a faint stripe, then wainscot
    for x in range(X0 + 2, X1, 9):
        cv.rect(x, 0, 3, 52, (178, 120, 94))
    cv.rect(X0, 52, VIZ_W, 34, (110, 66, 50))
    cv.rect(X0, 51, VIZ_W, 2, (206, 150, 104))
    for x in range(X0 + 6, X1, 12):
        cv.rect(x, 55, 1, 23, (88, 52, 42))
    cv.rect(X0, 78, VIZ_W, 8, (80, 50, 40))                      # floor boards
    for i, x in enumerate(range(X0 - 4, X1, 15)):
        cv.rect(x + (i % 2) * 6, 78, 1, 4, (56, 34, 28))
        cv.rect(x, 82, 1, 4, (56, 34, 28))
    cv.rect(X0, 82, VIZ_W, 1, (56, 34, 28))
    _window(cv, ph, t)
    # the menu board: a cup drawn in chalk and three lines with prices as dots
    cv.rect(80, 7, 25, 26, (196, 140, 80))
    cv.rect(82, 9, 21, 22, (28, 56, 48))
    chalk = (226, 236, 222)
    cv.rect(88, 14, 7, 5, chalk)
    cv.rect(95, 15, 2, 3, chalk)
    cv.rect(87, 19, 10, 1, chalk)
    for k in range(2):
        cv.pset(90 + k * 3, 12 - (int(t) + k) % 2 + 0, chalk)
    for i, n in enumerate((10, 8, 11)):
        cv.rect(84, 22 + i * 3, n, 1, viz_mix((28, 56, 48), chalk, 0.75))
        cv.rect(99, 22 + i * 3, 2, 1, (255, 214, 120))
    for sy in (18, 31):                                           # shelves with cups and jars
        cv.rect(110, sy, 30, 2, (92, 54, 34))
        cv.rect(113, sy + 2, 2, 2, (92, 54, 34))
        cv.rect(132, sy + 2, 2, 2, (92, 54, 34))
    for i, col in enumerate(((240, 240, 232), (86, 160, 190), (240, 190, 80), (220, 90, 80))):
        cv.rect(111 + i * 7, 13, 5, 5, col)
        cv.pset(116 + i * 7, 14, col)
        cv.pset(116 + i * 7, 15, col)
    for i, fill in enumerate(((110, 70, 40), (200, 160, 100), (90, 50, 30))):
        cv.rect(111 + i * 8, 23, 6, 8, (196, 222, 226))
        cv.rect(112 + i * 8, 26, 4, 5, fill)
        cv.rect(111 + i * 8, 22, 6, 1, (120, 80, 50))
    cv.rect(134, 26, 5, 5, (170, 90, 60))                        # a plant
    for dx, dy in ((0, -2), (2, -4), (4, -1), (1, -1), (5, -3)):
        cv.rect(133 + dx, 26 + dy, 2, 2, (80, 160, 90))


def _lamps(cv, ph):
    for x in (76, 122):
        cv.rect(x, 0, 1, 4 if x == 76 else 3, INK)
        y = 4 if x == 76 else 3
        viz_poly(cv, [(x - 2, y), (x + 3, y), (x + 6, y + 5), (x - 5, y + 5)], (214, 74, 60))
        cv.rect(x - 5, y + 4, 11, 1, (150, 46, 40))


def _counter(cv, ph, t):
    if ph != "night":                                             # the barista, behind the counter
        by = 33 + (int(t) % 2 if ph == "noon" else 0)
        _person(cv, 89, by, (246, 242, 230), (70, 40, 30), blink=int(t) % 5 == 4)
        cv.rect(91, by + 11, 7, 10, (46, 110, 90))
        cv.rect(92, by + 9, 1, 2, (46, 110, 90))
        cv.rect(96, by + 9, 1, 2, (46, 110, 90))
        if int(t / 2) % 2:                                        # reaches over to the machine
            cv.rect(99, by + 11, 8, 3, (246, 242, 230))
            cv.rect(107, by + 11, 2, 3, (244, 190, 148))
        else:                                                     # wipes a cup
            cv.rect(98, by + 13, 4, 3, (246, 242, 230))
            cv.rect(101, by + 12, 4, 5, (236, 236, 240))
            cv.rect(101 + int(t) % 2 * 2, by + 11, 2, 3, (244, 190, 148))
    cv.rect(110, 36, 27, 19, INK)                                 # espresso machine
    cv.rect(111, 37, 25, 17, (204, 62, 54))
    cv.rect(111, 37, 25, 3, (232, 232, 236))
    cv.rect(113, 42, 5, 3, (40, 26, 30))
    cv.pset(114, 43, (90, 255, 140) if ph != "night" else (255, 70, 60))
    cv.pset(116, 43, (255, 214, 90))
    cv.dot(131.5, 43.5, 2.4, (232, 232, 236))
    cv.line(131, 43, 132, 42, INK)
    cv.rect(119, 40, 9, 14, (70, 30, 32))
    cv.rect(122, 40, 3, 4, (200, 200, 208))
    if ph != "night":
        if int(t) % 3:
            cv.rect(123, 44, 1, 4, (120, 70, 36))
        cv.rect(120, 49, 6, 5, (240, 240, 232))
        cv.rect(126, 50, 1, 2, (240, 240, 232))
    cv.rect(72, 54, 68, 4, INK)                                   # the counter itself
    cv.rect(73, 54, 67, 3, (206, 140, 84))
    cv.rect(73, 54, 67, 1, (240, 182, 116))
    cv.rect(75, 57, 65, 23, (134, 78, 48))
    for x in range(78, 136, 16):
        cv.rect(x, 61, 13, 15, (112, 62, 40))
        cv.rect(x, 61, 13, 1, (162, 100, 62))
    cv.rect(75, 80, 65, 2, INK)
    if ph != "night":                                             # cake under a glass dome
        cv.rect(73, 52, 13, 2, (224, 224, 230))
        cv.rect(75, 48, 9, 4, (250, 214, 150))
        cv.rect(75, 48, 9, 1, (255, 244, 224))
        cv.rect(75, 50, 9, 1, (200, 90, 80))
        cv.pset(79, 47, (230, 50, 60))
        cv.polyline([(73, 52), (74, 46), (79, 43.5), (84, 46), (85, 52)], 1.0, (214, 236, 244), 0.8)


def _steam(cv, x, y, t, n=3, tall=10, seed=0):
    for k in range(n):
        age = ((t * tall / (3.0 * n) + k * tall / n + seed) % tall) / float(tall)     # a third of the gap a second
        sx = x + math.sin(t * 1.4 + k * 2 + seed) * (1 + 2 * age)
        a = 0.75 * (1 - age)
        for dx, dy in ((0, 0), (1, 0), (0, -1)):
            cv.blend(int(sx) + dx, int(y - age * tall) + dy, LABEL, a)


def _guest(cv, ph, t):
    """The table under the window: who sits there depends on the hour."""
    if ph == "night":
        cv.rect(43, 57, 3, 12, (70, 42, 30))                     # the chair put up on the table
        cv.rect(34, 68, 22, 3, (70, 42, 30))
        for x in (35, 53):
            cv.rect(x, 58, 2, 10, (150, 96, 58))
        cv.rect(34, 66, 22, 2, (150, 96, 58))
        cv.rect(36, 57, 18, 2, (150, 96, 58))
    cv.rect(33, 71, 30, 3, INK)                                  # table
    cv.rect(34, 71, 28, 2, (226, 170, 106))
    cv.rect(46, 74, 4, 9, INK)
    cv.rect(41, 83, 14, 2, INK)
    if ph == "night":
        return
    sip = int(t) % 6 in (3, 4)
    shirt, hair = {"morning": ((80, 116, 190), (200, 140, 60)), "noon": ((230, 176, 60), (36, 30, 40)),
                   "evening": ((150, 90, 160), (150, 60, 40))}[ph]
    cv.rect(23, 62, 3, 23, (100, 62, 40))                        # chair
    cv.rect(23, 76, 14, 3, (100, 62, 40))
    _person(cv, 27, 57 + (1 if sip else 0), shirt, hair, blink=int(t) % 7 == 2)
    cup_x, cup_y = (37, 62) if sip else (51, 66)
    if ph == "morning":                                           # a newspaper
        if not sip:
            cv.rect(38, 60, 12, 11, INK)
            cv.rect(39, 61, 10, 9, (236, 232, 220))
            for k in range(4):
                cv.rect(40, 63 + k * 2, 8, 1, (140, 136, 130))
            cv.rect(36, 68, 3, 3, (244, 190, 148))
            cup_x = 54
    elif ph == "noon":                                            # a laptop
        cv.rect(42, 62, 12, 9, INK)
        cv.rect(43, 63, 10, 7, (190, 196, 206))
        cv.dot(48, 66.5, 1.4, (250, 250, 255))
        cv.rect(38, 68, 4, 2, (244, 190, 148))
        cup_x = 37 if sip else 56
    else:                                                         # evening: a slice of cake
        viz_poly(cv, [(40, 71), (47, 66), (47, 71)], (250, 214, 150))
        cv.rect(43, 69, 4, 1, (200, 90, 80))
        cup_x = 37 if sip else 53
    if sip:
        cv.rect(34, 68, 5, 3, shirt)
    cv.rect(cup_x, cup_y, 6, 5, INK)
    cv.rect(cup_x + 1, cup_y + 1, 4, 3, (250, 248, 240))
    cv.pset(cup_x + 6, cup_y + 2, INK)
    _steam(cv, cup_x + 2, cup_y - 2, t, 3, 9, 1)


def _cat(cv, ph, t):
    if ph == "night":                                             # asleep on the counter
        cv.sprite(CAT_SLEEP, 84, 46 + (int(t / 2) % 2 == 0), CAT_INK)
        cv.rect(84, 53, 16, 1, INK)
        return
    if ph == "noon":                                              # sitting on the floor
        x, y = 65, 72
    else:                                                         # on the window sill
        x, y = 62, 37
    swing = (0, 1, 2, 1)[int(t) % 4]
    tail = [(x + 8, y + 10), (x + 11 + swing, y + 9), (x + 12 + swing, y + 5 - swing)]
    cv.polyline(tail, 3.2, INK)
    cv.polyline(tail, 1.4, CAT_INK["c"])
    cv.sprite(CAT_SIT, x, y, CAT_INK)
    if int(t) % 9 == 5:                                           # a blink
        cv.rect(x + 2, y + 3, 1, 1, INK)
        cv.rect(x + 6, y + 3, 1, 1, INK)


def _tint(cv, ph):
    r, g, b = TINT[ph]
    for c, k in ((0, b), (1, g), (2, r)):
        cv.px[c::3] = cv.px[c::3].translate(bytes(min(255, int(v * k)) for v in range(256)))


def render(s):
    cv = Canvas()
    t, ph = s["t"], s["phase"]
    _room(cv, ph, t)
    _lamps(cv, ph)
    _counter(cv, ph, t)
    _guest(cv, ph, t)
    if ph != "night":
        _cat(cv, ph, t)
    if ph in ("evening", "night"):
        _tint(cv, ph)
    else:
        _tint(cv, ph)
        viz_poly(cv, [(28, 50), (72, 50), (92, 86), (44, 86)] if ph == "morning" else
                 [(30, 50), (70, 50), (76, 86), (36, 86)], (255, 236, 180), 0.13)      # sun through the window
    if ph != "night":
        _steam(cv, 122, 47, t, 3, 14)
    if ph in ("evening", "night"):                                # the lamps are on
        for x, y in ((76, 9), (122, 8)):
            viz_poly(cv, [(x - 4, y), (x + 5, y), (x + 18, 54), (x - 17, 54)], (255, 196, 110),
                     0.13 if ph == "night" else 0.08)
            cv.dot(x + 0.5, y + 1, 6.5, (255, 214, 130), 0.34)
            cv.rect(x - 2, y, 5, 2, (255, 244, 200))
    if ph == "evening":
        viz_poly(cv, [(28, 46), (72, 46), (60, 86), (22, 86)], (255, 140, 60), 0.14)
    if ph == "night":
        cv.line(42, 19, 50, 13, (150, 120, 90))                   # the sign hung in the window
        cv.line(58, 19, 50, 13, (150, 120, 90))
        cv.rrect(30, 19, 41, 13, 2, (232, 214, 176))
        draw_text(cv, "CLOSED", 33, 22, 1, (168, 40, 40))
        cv.dot(92, 50, 13, (255, 196, 110), 0.16)                 # the cat keeps warm under the lamp
        _cat(cv, ph, t)
        a = int(t) % 3                                            # the cat dreams
        for k in range(a + 1):
            draw_text(cv, "Z", 101 + k * 6, 41 - k * 6, 1, (170, 190, 255))
    if s["cap"]:
        name = ("AUTO " + ph.upper()) if s["mode"] == "auto" else ph.upper()
        w = text_width(name) + 12
        cv.rrect(CX - w // 2, 73, w, 11, 4, BLACK, 0.82)
        ctext(cv, name, 75, 1, (255, 224, 170))
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, localtime=time.localtime, persist=True):
        self.now, self.localtime, self.persist = now, localtime, persist
        st = load_settings({"mode": "auto"}) if persist else {"mode": "auto"}
        self.mode = st["mode"] if st["mode"] in MODES else "auto"
        self.cap_until = now() + 5

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        step = {"F13": 1, "F14": -1}.get(key)
        if step is None:
            return
        self.mode = MODES[(MODES.index(self.mode) + step) % len(MODES)]
        self.cap_until = self.now() + 4
        if self.persist:
            save_settings({"mode": self.mode})

    def snapshot(self):
        now = self.now()
        ph = self.mode
        if ph == "auto":
            try:
                ph = phase_of(self.localtime(now).tm_hour)
            except (ValueError, OverflowError, OSError):
                ph = "noon"
        return {"t": int(now) % 86400, "mode": self.mode, "phase": ph, "cap": now < self.cap_until}


def _snap(ph, t, cap=False, mode=None):
    return {"t": t, "mode": mode or ph, "phase": ph, "cap": cap}


def previews():
    return [("1_morning.png", _snap("morning", 1)), ("2_evening.png", _snap("evening", 8)),
            ("3_night.png", _snap("night", 5))]


def demo():
    frames = []
    for i, ph in enumerate(("morning", "noon", "evening", "night")):
        for k in range(6):
            frames.append(_snap(ph, i * 6 + k, cap=k < 2))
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
    check("hours", [phase_of(h) for h in (5, 6, 10, 11, 16, 17, 19, 20, 0)],
          ["night", "morning", "morning", "noon", "noon", "evening", "evening", "night", "night"])
    clock, hour = [100.0], [8]

    class Local:
        def __init__(self, _):
            self.tm_hour = hour[0]

    a = App(now=lambda: clock[0], localtime=Local, persist=False)
    check("auto morning", (a.snapshot()["mode"], a.snapshot()["phase"]), ("auto", "morning"))
    hour[0] = 22
    check("auto night", a.snapshot()["phase"], "night")
    a.on_key("F13")
    check("forced", (a.mode, a.snapshot()["phase"]), ("morning", "morning"))
    a.on_key("F14")
    a.on_key("F14")
    check("wrap", a.mode, "night")
    a.on_key("F9")
    check("other key ignored", a.mode, "night")
    clock[0] += 9
    check("caption hides", a.snapshot()["cap"], False)

    def bad(_):
        raise OverflowError

    b = App(now=lambda: 0.0, localtime=bad, persist=False)
    check("bad clock", b.snapshot()["phase"], "noon")
    slow = 0.0
    for ph in TINT:
        for t in range(0, 14):
            t0 = time.perf_counter()
            cv = render(_snap(ph, t, t == 0))
            slow = max(slow, time.perf_counter() - t0)
            black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                        not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
            check("safe area %s %d" % (ph, t), black, True)
    check("render time", slow < 0.5, True)
    print("pixelcafe sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
