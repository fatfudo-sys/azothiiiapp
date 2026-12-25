"""ROG AZOTH II Orrery -- where the planets are around the Sun today.

ALL: a brass orrery seen from above (north of the ecliptic), the eight planets at today's true angles on evenly
spaced rings (distances not to scale). INNER: Mercury to Mars with their real elliptical orbits to scale and a
line from Earth to the chosen planet. Corners: its distance from the Sun and from Earth, in astronomical units.
Time-lapse sends the planets forward ten days a second, leaving trails.
Computed on this PC from JPL's approximate Keplerian elements (1800-2050, E. M. Standish); nothing is fetched.
Longitude 0 (the March equinox direction) points right; planets move anticlockwise. "Earth" is the Earth-Moon
barycentre.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS all / inner   INS+RIGHT / INS+LEFT choose a planet   INS+ENTER time-lapse / back to today   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = (0x7D, 0x7E)
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+ENTER": "F16", "INS+1": "F13", "INS+2": "F14",
            "INS+3": "F15", "INS+BACKSPACE": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("ALL", "INNER")
DEFAULTS = {"tour": True}
STEP = 10                                             # time-lapse: days per second
LAST = 2556057600                                     # 2050-12-31: the orbital elements are only good up to here
TOUR = 8                                              # seconds a planet stays chosen during the tour
NAMES = ("MERCURY", "VENUS", "EARTH", "MARS", "JUPITER", "SATURN", "URANUS", "NEPTUNE")
TINTS = ((182, 170, 160), (244, 200, 116), (70, 150, 255), (238, 96, 58), (218, 170, 126), (236, 208, 132),
         (130, 222, 230), (92, 112, 250))
SIZES = (1.6, 2.1, 2.3, 1.9, 3.3, 2.7, 2.5, 2.5)
# a (AU), e, I, L, longitude of perihelion, longitude of the node (degrees) at J2000, then their change per century
ELEMENTS = (
    (0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593,
     0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081),
    (0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255,
     0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418),
    (1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0,
     0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0.0),
    (1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891,
     0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343),
    (5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909,
     -0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106),
    (9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448,
     -0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794),
    (19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.95427630, 74.01692503,
     -0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589),
    (30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574,
     0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664),
)
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
CX0, CY0 = 82, 43
BRASS = (196, 156, 82)

def julian(epoch):
    return 2440587.5 + epoch / 86400.0

def position(i, jd):
    """Heliocentric ecliptic (x, y, z) in AU of planet i (J2000 frame)."""
    el = ELEMENTS[i]
    T = (jd - 2451545.0) / 36525.0
    a, e, inc, L, peri, node = (el[k] + el[k + 6] * T for k in range(6))
    M = math.radians((L - peri + 180.0) % 360.0 - 180.0)
    E = M + e * math.sin(M)
    for _ in range(8):                                # Newton's method; the orbits are nearly round
        d = (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
        E -= d
        if abs(d) < 1e-9:
            break
    xp, yp = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    w, O, I = math.radians(peri - node), math.radians(node), math.radians(inc)
    cw, sw, cO, sO, cI, sI = math.cos(w), math.sin(w), math.cos(O), math.sin(O), math.cos(I), math.sin(I)
    return ((cw * cO - sw * sO * cI) * xp + (-sw * cO - cw * sO * cI) * yp,
            (cw * sO + sw * cO * cI) * xp + (-sw * sO + cw * cO * cI) * yp,
            sw * sI * xp + cw * sI * yp)

def longitude(i, jd):
    x, y, _ = position(i, jd)
    return math.degrees(math.atan2(y, x)) % 360.0

def dist(p, q=(0.0, 0.0, 0.0)):
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(p, q)))

class App:
    def __init__(self, now=time.time, persist=True, opts=None, tz=None):
        self.now, self.persist, self.fixed, self.tz = now, persist, opts, tz
        saved = load_settings({"view": 0, "sel": 2}) if persist else {"view": 0, "sel": 2}
        self.view, self.sel = saved["view"] % len(VIEWS), saved["sel"] % len(NAMES)
        self.opts, self.read_at, self.hint_until = dict(DEFAULTS), 0.0, 0.0
        self.lapse, self.chose = None, None           # time-lapse start; when a key last chose a planet
        self._options(True)
    def start(self):
        self.hint_until = time.monotonic() + 5
    def stop(self):
        pass
    def _options(self, force=False):
        if self.fixed is not None:
            self.opts = dict(DEFAULTS, **self.fixed)
        elif self.persist and (force or time.monotonic() - self.read_at > 5):
            self.opts, self.read_at = load_options(DEFAULTS), time.monotonic()
    def _count(self):
        return 4 if VIEWS[self.view] == "INNER" else len(NAMES)
    def on_key(self, key):
        now = self.now()
        if key == "F13":
            self.view = (self.view + 1) % len(VIEWS)
        elif key in ("F14", "F15"):
            n = self._count()
            self.sel = (self.sel % n + (1 if key == "F14" else -1)) % n
            self.chose = now
        elif key == "F16":
            self.lapse = None if self.lapse is not None else int(now)
        if self.persist:
            save_settings({"view": self.view, "sel": self.sel})
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        now = self.now()
        t = int(now)
        ahead = (t - self.lapse) * STEP if self.lapse is not None else 0
        if ahead and self.lapse + ahead * 86400 > LAST:           # past the elements' range: start over from today
            self.lapse, ahead = t, 0
        # during the time-lapse the sky is at a whole day; otherwise it is refreshed once an hour (it barely moves)
        epoch = (t - t % 3600 if self.lapse is None else self.lapse - self.lapse % 3600) + ahead * 86400
        if self.opts["tour"] and (self.chose is None or now - self.chose > 60):
            self.sel = (t // TOUR) % self._count()
        sel = self.sel % self._count()
        tz = self.tz if self.tz is not None else time.localtime(t).tm_gmtoff
        day = time.gmtime(epoch + tz)
        return {"view": VIEWS[self.view], "sel": sel, "jd": julian(epoch), "date": "%d %s" % (day[2], MONTHS[day[1] - 1]),
                "year": day[0], "ahead": ahead, "lapse": self.lapse is not None, "t": t,
                "hint": time.monotonic() < self.hint_until}

# ---------------------------------------------------------------- drawing
def ring_at(i):
    return 8.0 + i * 3.95

def spot(angle, r):
    return CX0 + r * math.cos(math.radians(angle)), CY0 - r * math.sin(math.radians(angle))

def sun(cv, t):
    cv.dot(CX0, CY0, 6.0 if t % 2 else 5.2, (255, 170, 40), 0.3)
    cv.dot(CX0, CY0, 3.8, (255, 205, 70))
    cv.dot(CX0 - 1, CY0 - 1, 1.6, (255, 244, 200))

def planet(cv, i, x, y, k, chosen, t):
    r, col = SIZES[i] * k, TINTS[i]
    if chosen:
        cv.ring(x, y, r + (3.2 if t % 2 else 2.2), 1.2, LABEL)
    cv.dot(x, y, r, viz_mix(col, BLACK, 0.12))
    cv.dot(x - r * 0.3, y - r * 0.3, r * 0.5, viz_mix(col, LABEL, 0.55))
    if i == 5:                                        # Saturn keeps its ring
        cv.polyline([(x - r - 2.2, y + 1.3), (x + r + 2.2, y - 1.3)], 1.0, (255, 232, 170))

def readouts(cv, s):
    sel, jd = s["sel"], s["jd"]
    p, earth = position(sel, jd), position(2, jd)
    draw_text(cv, NAMES[sel], 23, 2, 1, viz_mix(TINTS[sel], LABEL, 0.2))
    rtext(cv, s["date"], 137, 2, 1, (240, 220, 170))
    rtext(cv, str(s["year"]), 137, 11, 1, BRASS)
    au = lambda v: "%.2f" % v if v < 9.995 else "%.1f" % v
    low = 66 if s["hint"] else 77                     # the distances step up while the key hint shows
    draw_text(cv, "SUN", 23, low - 9, 1, BRASS)
    draw_text(cv, au(dist(p)) + "AU", 23, low, 1, LABEL)
    if sel == 2:
        rtext(cv, "YOU ARE", 137, low - 9, 1, BRASS)
        rtext(cv, "HERE", 137, low, 1, LABEL)
    else:
        rtext(cv, "EARTH", 137, low - 9, 1, BRASS)
        rtext(cv, au(dist(p, earth)) + "AU", 137, low, 1, LABEL)
    if s["lapse"]:
        draw_text(cv, "+%dD" % s["ahead"], 23, 11, 1, (120, 220, 255))

def render_all(cv, s):
    jd, t = s["jd"], s["t"]
    cv.dot(CX0, CY0, 39.5, (24, 17, 10))
    cv.ring(CX0, CY0, 39.0, 1.6, viz_mix(BRASS, BLACK, 0.25))
    for k in range(12):                               # the scale on the rim, longer at the March equinox
        a = k * 30
        cv.polyline([spot(a, 37 if k else 35), spot(a, 39)], 1.0, BRASS, 0.9)
    for i in range(8):
        cv.ring(CX0, CY0, ring_at(i), 0.8, viz_mix(BRASS, BLACK, 0.68 if i != s["sel"] else 0.15))
    angles = [longitude(i, jd) for i in range(8)]
    sel = s["sel"]
    cv.polyline([(CX0, CY0), spot(angles[sel], ring_at(sel))], 1.4, viz_mix(BRASS, LABEL, 0.2))
    if s["lapse"]:                                    # where each one has been in the last weeks
        for i in range(8):
            back = [longitude(i, jd - d) for d in range(0, 81, 4)]
            pts = [spot(a, ring_at(i)) for a in back]
            for k in range(len(pts) - 1):
                cv.polyline(pts[k:k + 2], 1.6, TINTS[i], 0.75 * (1 - k / 20.0))
    sun(cv, t)
    for i in range(8):
        x, y = spot(angles[i], ring_at(i))
        planet(cv, i, x, y, 1.0, i == sel, t)

def render_inner(cv, s):
    jd, t, sel = s["jd"], s["t"], s["sel"]
    scale = 23.6                                      # pixels per AU
    def xy(p):
        return CX0 + p[0] * scale, CY0 - p[1] * scale
    for i in range(4):
        period = 365.25 * ELEMENTS[i][0] ** 1.5
        orbit = [xy(position(i, jd + period * k / 48.0)) for k in range(49)]
        cv.polyline(orbit, 1.0, viz_mix(TINTS[i], BLACK, 0.45 if i == sel else 0.68))
    pts = [xy(position(i, jd)) for i in range(4)]
    if sel != 2:                                      # the sight line from Earth
        (ax, ay), (bx, by) = pts[2], pts[sel]
        n = max(1, int(math.hypot(bx - ax, by - ay) / 5))
        for k in range(n):
            cv.polyline([(ax + (bx - ax) * k / n, ay + (by - ay) * k / n),
                         (ax + (bx - ax) * (k + 0.55) / n, ay + (by - ay) * (k + 0.55) / n)], 1.0, LABEL2)
    if s["lapse"]:
        for i in range(4):
            trail = [xy(position(i, jd - d)) for d in range(0, 49, 4)]
            for k in range(len(trail) - 1):
                cv.polyline(trail[k:k + 2], 1.8, TINTS[i], 0.8 * (1 - k / 12.0))
    sun(cv, t)
    for i, (x, y) in enumerate(pts):
        planet(cv, i, x, y, 1.45, i == sel, t)

def render(s):
    cv = Canvas()
    if s["view"] == "ALL":
        render_all(cv, s)
    else:
        render_inner(cv, s)
    viz_clip(cv)
    readouts(cv, s)
    if s["hint"]:
        cv.rrect(22, 74, 117, 12, 4, (10, 8, 4))
        footer(cv, "%s VIEW  %s NEXT" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS)), (220, 190, 130))
    return cv

# ---------------------------------------------------------------- sample screens (fixed dates, computed)
T0 = 1798200000                                       # 2026-12-25 12:00 UTC

def _at(app, view, sel, t, lapse=None):
    app.view, app.sel, app.chose, app.lapse = VIEWS.index(view), sel, t, lapse
    app.now = lambda: t
    return app.snapshot()

def previews():
    a = App(persist=False, opts={"tour": False}, tz=0)
    return [("1_all.png", _at(a, "ALL", 4, T0 + 1)), ("2_inner.png", _at(a, "INNER", 3, T0 + 40 * 86400 + 1)),
            ("3_lapse.png", _at(a, "ALL", 1, T0 + 23, T0))]

def demo():
    a = App(persist=False, opts={"tour": False}, tz=0)
    frames = [_at(a, "ALL", i // 2, T0 + i) for i in range(10)]
    frames += [_at(a, "ALL", 2, T0 + i * 3, T0) for i in range(1, 9)]
    frames += [_at(a, "INNER", 3, T0 + i * 4, T0) for i in range(1, 11)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E, 0x7F], False))
    def noon(y, m, d):
        import calendar
        return julian(calendar.timegm((y, m, d, 12, 0, 0)))
    gap = lambda a, b: abs((a - b + 180) % 360 - 180)
    check("J2000", julian(946728000), 2451545.0)
    # published facts used as checks: at the March equinox the Earth is seen from the Sun at longitude 180; at an
    # opposition a planet and the Earth share one longitude
    check("equinox", gap(longitude(2, noon(2026, 3, 20)), 180) < 1.0, True)
    check("late December", gap(longitude(2, noon(2026, 12, 25)), 93.6) < 1.0, True)
    check("Jupiter opposition 2027", gap(longitude(4, noon(2027, 2, 11)), longitude(2, noon(2027, 2, 11))) < 2.0, True)
    check("Mars opposition 2027", gap(longitude(3, noon(2027, 2, 19)), longitude(2, noon(2027, 2, 19))) < 2.0, True)
    check("Saturn opposition 2026", gap(longitude(5, noon(2026, 10, 4)), longitude(2, noon(2026, 10, 4))) < 2.0, True)
    for i in range(8):
        r = dist(position(i, noon(2026, 12, 25)))
        a, e = ELEMENTS[i][0], ELEMENTS[i][1]
        check("distance in orbit " + NAMES[i], a * (1 - e) - 0.01 < r < a * (1 + e) + 0.01, True)
    a = App(persist=False, opts={"tour": True}, tz=0)
    a.now = lambda: T0
    s = a.snapshot()
    check("date", (s["date"], s["year"]), ("25 DEC", 2026))
    check("tour moves", _sel(a, T0 + TOUR) != s["sel"], True)
    a.now = lambda: T0
    a.on_key("F14"); chosen = a.sel
    check("a key pauses the tour", _sel(a, T0 + 30), chosen)
    check("tour comes back", _sel(a, T0 + 61 + TOUR), (T0 + 61 + TOUR) // TOUR % 8)
    a.now = lambda: T0 + 100
    a.on_key("F16"); a.now = lambda: T0 + 103
    check("time-lapse", (a.snapshot()["ahead"], a.snapshot()["lapse"]), (30, True))
    a.on_key("F16"); check("back to today", a.snapshot()["ahead"], 0)
    a.on_key("F16"); a.now = lambda: T0 + 1000
    check("time-lapse stays inside 1800-2050", a.snapshot()["year"] <= 2050, True)
    a.on_key("F16")
    a.on_key("F13"); a.sel = 7
    check("inner keeps to four", a.snapshot()["sel"] < 4, True)
    a.on_key("F15")
    check("inner wraps", a.sel < 4, True)
    for view in VIEWS:
        for sel in range(4 if view == "INNER" else 8):
            for lapse in (None, T0 - 40):
                cv = render(dict(_at(a, view, sel, T0 + sel, lapse), hint=sel == 1))
                side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                           for k in range(3))
                check("side strips black %s %d" % (view, sel), side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("planets sim:", "ok" if ok else "FAILED")
    return ok

def _sel(app, t):
    app.now = lambda: t
    return app.snapshot()["sel"]
