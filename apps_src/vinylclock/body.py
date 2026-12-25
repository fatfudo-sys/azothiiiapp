"""ROG AZOTH II Vinyl Clock.

A turntable seen from above: the record spins, and the tonearm creeps from the rim to the label over one hour, so the
needle shows the minutes at a glance. The time is also written beside the platter. Silent: it plays no sound.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS next record (four colours)    INS+Esc quit
Data: none, only the PC's clock.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
QUIT_KEY = False
KEYS = {0x7C: "F13"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
CX0, CY0, RADIUS = 62, 43, 38                                  # the record
PIVOT, ARM = (125, 15), 56.0                                   # where the tonearm turns, and its length
OUTER, INNER = 36.0, 18.0                                      # needle radius at minute 0 and at minute 60
SPEED = 47.0                                                   # degrees per second the label turns (slow reads better)
# name, plinth, plinth edge, vinyl, groove, label A, label B, arm metal, hour ink, minute ink
RECORDS = (
    ("walnut", (82, 46, 26), (128, 78, 44), (14, 14, 16), (38, 38, 44), (222, 62, 42), (244, 214, 150),
     (214, 216, 222), (250, 236, 210), (255, 150, 60)),
    ("ruby", (30, 30, 36), (64, 64, 74), (108, 8, 28), (158, 28, 48), (242, 236, 222), (30, 28, 32),
     (222, 196, 140), (246, 246, 246), (255, 92, 108)),
    ("ocean", (208, 198, 176), (240, 232, 214), (12, 54, 98), (28, 92, 142), (248, 176, 48), (236, 240, 244),
     (92, 94, 104), (36, 34, 40), (196, 90, 20)),
    ("mint", (30, 58, 54), (56, 96, 88), (150, 206, 186), (108, 172, 152), (236, 84, 124), (255, 236, 240),
     (232, 234, 238), (226, 250, 240), (255, 130, 164)),
)

def needle(minutes):
    """Where the needle rests after `minutes` (0..60) of the hour: on the record, ARM away from the pivot."""
    r = OUTER - (OUTER - INNER) * max(0.0, min(60.0, minutes)) / 60.0
    dx, dy = PIVOT[0] - CX0, PIVOT[1] - CY0
    d = math.hypot(dx, dy)
    a = (r * r - ARM * ARM + d * d) / (2 * d)
    h = math.sqrt(max(0.0, r * r - a * a))
    ux, uy = dx / d, dy / d
    return CX0 + a * ux - h * uy, CY0 + a * uy + h * ux

class App:
    def __init__(self, now=datetime.datetime.now, persist=True):
        self.now, self.persist = now, persist
        saved = load_settings({"record": 0}) if persist else {"record": 0}
        self.record = saved["record"] % len(RECORDS)
    def start(self):
        pass
    def stop(self):
        pass
    def on_key(self, key):
        if key == "F13":
            self.record = (self.record + 1) % len(RECORDS)
            if self.persist:
                save_settings({"record": self.record})
    def snapshot(self):
        n = self.now()
        return {"h": n.hour, "m": n.minute, "s": n.second, "record": self.record}

# ---------------------------------------------------------------- drawing
_bases = {}

def base(k):
    """Everything that does not move (plinth, platter, grooves, the light on the vinyl), computed once per record."""
    if k in _bases:
        return _bases[k]
    _, plinth, edge, vinyl, groove = RECORDS[k][:5]
    cv = Canvas()
    cv.rrect(X0, 0, X1 - X0 + 1, H, 7, edge)
    cv.rrect(X0 + 1, 1, X1 - X0 - 1, H - 2, 6, plinth)
    cv.dot(CX0 + 1, CY0 + 1.5, RADIUS + 2.0, (0, 0, 0), 0.35)
    cv.dot(CX0, CY0, RADIUS + 1.2, (150, 152, 160))            # the platter's rim
    for y in range(CY0 - RADIUS, CY0 + RADIUS + 1):
        for x in range(CX0 - RADIUS, CX0 + RADIUS + 1):
            dx, dy = x + 0.5 - CX0, y + 0.5 - CY0
            d = math.hypot(dx, dy)
            if d > RADIUS + 0.5:
                continue
            col = vinyl
            if 15.5 < d < RADIUS - 1.5 and int(d) % 3 == 0:
                col = tuple((a + b) // 2 for a, b in zip(vinyl, groove))
            if any(abs(d - (OUTER - (OUTER - INNER) * q / 4.0)) < 0.6 for q in (1, 2, 3)):
                col = tuple(min(255, int(c * 1.6) + 40) for c in groove)          # gaps at each quarter hour
            sheen = max(0.0, math.cos(2 * (math.atan2(dy, dx) + 0.75))) ** 6
            if d > 15.5 and sheen > 0.02:
                col = tuple(int(c + (255 - c) * 0.20 * sheen) for c in col)
            cv.blend(x, y, col, _cov(RADIUS - d))
    cv.dot(PIVOT[0], PIVOT[1], 10.0, (0, 0, 0), 0.3)
    cv.dot(PIVOT[0], PIVOT[1], 9.0, (120, 122, 132))
    cv.dot(PIVOT[0], PIVOT[1], 6.5, (64, 64, 74))
    _bases[k] = bytes(cv.px)
    return _bases[k]

def draw_label(cv, k, angle):
    a_col, b_col = RECORDS[k][5], RECORDS[k][6]
    for y in range(CY0 - 15, CY0 + 16):
        for x in range(CX0 - 15, CX0 + 16):
            dx, dy = x + 0.5 - CX0, y + 0.5 - CY0
            d = math.hypot(dx, dy)
            if d > 14.8:
                continue
            turn = (math.degrees(math.atan2(dy, dx)) - angle) % 360.0
            col = b_col if turn < 105 and d > 5.5 else a_col
            cv.blend(x, y, col, _cov(14.3 - d))
    for off, rr, size in ((235.0, 9.5, 2.6), (150.0, 11.0, 1.4)):          # printed marks that show the turning
        a = math.radians(angle + off)
        cv.dot(CX0 + rr * math.cos(a), CY0 + rr * math.sin(a), size, b_col)
    cv.dot(CX0, CY0, 2.2, (214, 216, 222))
    cv.dot(CX0, CY0, 1.0, (60, 60, 70))

def draw_arm(cv, k, minutes):
    metal = RECORDS[k][7]
    x, y = needle(minutes)
    px, py = PIVOT
    dx, dy = x - px, y - py
    d = math.hypot(dx, dy)
    ux, uy = dx / d, dy / d
    cv.polyline([(px + 1.5, py + 2.5), (x + 1.5, y + 2.5)], 2.6, (0, 0, 0), 0.35)          # its shadow
    cv.polyline([(px - ux * 9, py - uy * 9), (x - ux * 7, y - uy * 7)], 2.4, metal)
    cv.polyline([(px - ux * 8, py - uy * 8), (px - ux * 12, py - uy * 12)], 6.0, metal)    # counterweight
    cv.polyline([(x - ux * 7, y - uy * 7), (x + ux * 1, y + uy * 1)], 6.5, metal)          # the head
    cv.polyline([(x - ux * 5, y - uy * 5), (x - ux * 2, y - uy * 2)], 2.6, RECORDS[k][9])
    cv.dot(px, py, 3.0, metal)

def render(s):
    k = s["record"]
    cv = Canvas()
    cv.px[:] = base(k)
    draw_label(cv, k, s["s"] * SPEED % 360.0)
    draw_arm(cv, k, s["m"] + s["s"] / 60.0)
    hour, minute = RECORDS[k][8], RECORDS[k][9]
    csmooth(cv, "%02d" % s["h"], 41, 17, hour, 0.18, 121)
    csmooth(cv, "%02d" % s["m"], 63, 17, minute, 0.18, 121)
    return cv

def sample(h, m, s, record=0):
    return {"h": h, "m": m, "s": s, "record": record}

def previews():
    return [("1_walnut.png", sample(21, 8, 3)), ("2_ruby.png", sample(14, 37, 1, 1)), ("3_ocean.png", sample(9, 52, 6, 2))]

def demo():
    """An hour runs past: the needle moves inward, returns for the next hour, then the other records."""
    out = [sample(20, m, i) for i, m in enumerate((3, 12, 21, 30, 39, 48, 57))]
    out += [sample(21, 0, 7), sample(21, 0, 8)]
    out += [sample(21, 4 + i, 9 + i, 1) for i in range(3)]
    out += [sample(21, 24 + i, 12 + i, 2) for i in range(2)] + [sample(21, 41 + i, 14 + i, 3) for i in range(2)]
    return out

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    radii = []
    for m in range(0, 61):
        x, y = needle(m)
        radii.append(math.hypot(x - CX0, y - CY0))
        check("arm length", round(math.hypot(x - PIVOT[0], y - PIVOT[1]), 3), ARM)
        check("needle on the record, below the pivot line", radii[-1] <= RADIUS and y > CY0 - 5, True)
    check("starts at the rim", round(radii[0], 3), OUTER)
    check("ends by the label", round(radii[-1], 3), INNER)
    check("only inwards", all(a > b for a, b in zip(radii, radii[1:])), True)
    a = App(now=lambda: datetime.datetime(2026, 3, 14, 14, 37, 5), persist=False)
    check("time", a.snapshot(), sample(14, 37, 5))
    for want in (1, 2, 3, 0):
        a.on_key("F13")
        check("next record", a.snapshot()["record"], want)
    for s in [p[1] for p in previews()] + demo():
        px = render(s).px
        check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                          for k in range(3)), False)
    t0 = time.perf_counter()
    for i in range(10):
        render(sample(10, i, i))
    check("frame under 100 ms", (time.perf_counter() - t0) / 10 < 0.1, True)
    check("keys", KEYS, {0x7C: "F13"})
    check("quit key", QUIT_KEY, False)
    print("vinylclock sim:", "ok" if ok else "FAILED")
    return ok
