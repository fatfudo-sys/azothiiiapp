"""ROG AZOTH II Abacus Clock.

The time set on a wooden abacus: two rods each for hours, minutes and seconds. Beads pushed to the middle bar count;
the digits under the rods can be hidden once you can read the beads.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS digits / date / nothing under the rods    INS+> Chinese 2+5 abacus / Japanese 1+4 soroban    INS+Esc quit
Data: none, only the PC's clock.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
QUIT_KEY = False
KEYS = {0x7C: "F13", 0x7D: "F14"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None}
FOOTS = ("digits", "date", "none")
KINDS = ("suanpan", "soroban")
RODS = (35, 51, 72, 88, 109, 125)                              # hour, minute and second pairs
# kind -> (upper beads, lower beads, bead height, top of the upper deck, top of the beam, bottom of the lower deck)
SHAPE = {"suanpan": (2, 5, 7, 5, 26, 72), "soroban": (1, 4, 9, 5, 23, 72)}
BEAM = 3

def beads(digit, kind):
    """Where the beads of one rod sit: (list of tops of the upper beads, list of tops of the lower beads),
    and which of them count (are pushed to the beam)."""
    up, low, h, top, beam, bottom = SHAPE[kind]
    five, ones = digit // 5, digit % 5
    ups = [(beam - h * (up - i), True) if i >= up - five else (top + h * i, False) for i in range(up)]
    lows = [(beam + BEAM + h * i, True) if i < ones else (bottom - h * (low - i), False) for i in range(low)]
    return ups, lows

class App:
    def __init__(self, now=datetime.datetime.now, persist=True):
        self.now, self.persist = now, persist
        defaults = {"foot": "digits", "kind": "suanpan"}
        saved = load_settings(defaults) if persist else defaults
        self.foot = saved["foot"] if saved["foot"] in FOOTS else "digits"
        self.kind = saved["kind"] if saved["kind"] in KINDS else "suanpan"
    def start(self):
        pass
    def stop(self):
        pass
    def on_key(self, key):
        if key == "F13":
            self.foot = FOOTS[(FOOTS.index(self.foot) + 1) % len(FOOTS)]
        elif key == "F14":
            self.kind = KINDS[1 - KINDS.index(self.kind)]
        else:
            return
        if self.persist:
            save_settings({"foot": self.foot, "kind": self.kind})
    def snapshot(self):
        n = self.now()
        return {"hms": n.strftime("%H%M%S"), "date": "%d/%d" % (n.month, n.day),
                "wd": ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")[n.weekday()], "foot": self.foot, "kind": self.kind}

# ---------------------------------------------------------------- drawing
WOOD, WOOD_HI, WOOD_LO, INSIDE = (128, 70, 30), (178, 108, 50), (78, 40, 18), (30, 18, 10)
ON, ON_HI = (255, 160, 36), (255, 222, 130)
OFF, OFF_HI = (104, 52, 30), (146, 82, 48)
ROD, CREAM = (148, 132, 108), (240, 222, 180)

def draw_bead(cv, x, y, h, on, kind):
    col, hi = (ON, ON_HI) if on else (OFF, OFF_HI)
    if kind == "suanpan":                                      # fat rounded discs
        cv.rrect(x - 7, y, 14, h - 1, 3.0, col)
        cv.rect(x - 4, y + 1, 8, 1, hi)
    else:                                                      # sharp two-sided cones
        half = (h - 1) / 2.0
        for dy in range(h - 1):
            w = int(round(4 + 11 * (1 - abs(dy + 0.5 - half) / half)))
            cv.rect(x - w // 2, y + dy, w, 1, hi if dy < 2 else col)

def render(s):
    cv = Canvas()
    kind = s["kind"]
    up, low, h, top, beam, bottom = SHAPE[kind]
    cv.rrect(22, 0, 117, 76, 5, WOOD)
    cv.rect(25, 1, 111, 1, WOOD_HI)
    cv.rect(25, 74, 111, 1, WOOD_LO)
    cv.rrect(26, 4, 109, 69, 2, INSIDE)
    for x in RODS:
        cv.rect(x - 1, 4, 2, 69, ROD)
    for x, ch in zip(RODS, s["hms"]):
        ups, lows = beads(int(ch), kind)
        for y, on in ups + lows:
            draw_bead(cv, x, y, h, on, kind)
    cv.rect(26, beam, 109, BEAM, WOOD_HI)
    cv.rect(26, beam + BEAM - 1, 109, 1, WOOD_LO)
    for x in (61, 98):                                         # the marks that part hours, minutes, seconds
        cv.dot(x + 0.5, beam + 1.5, 1.8, CREAM)
    if s["foot"] == "digits":
        for x, ch in zip(RODS, s["hms"]):
            csmooth(cv, ch, 78, 8, CREAM, 0.18, x)
        for x in (61, 98):
            csmooth(cv, ":", 78, 8, LABEL3, 0.18, x + 1)
    elif s["foot"] == "date":
        csmooth(cv, "%s  %s" % (s["date"], s["wd"]), 78, 8, CREAM, 0.17, 80)
    return cv

def sample(hms, foot="digits", kind="suanpan"):
    return {"hms": hms, "date": "3/14", "wd": "SAT", "foot": foot, "kind": kind}

def previews():
    return [("1_digits.png", sample("103724")), ("2_beads.png", sample("185907", foot="none")),
            ("3_soroban.png", sample("074652", foot="date", kind="soroban"))]

def demo():
    """The seconds tick over to the new hour, then the digits are put away and the soroban comes out."""
    out = [sample("09595%d" % i) for i in range(5, 10)] + [sample("10000%d" % i) for i in range(5)]
    out += [sample("100005", foot="none"), sample("100006", foot="none")]
    return out + [sample("10000%d" % i, kind="soroban") for i in (6, 7, 8, 9)]

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    for kind in KINDS:
        up, low, h, top, beam, bottom = SHAPE[kind]
        for d in range(10):
            ups, lows = beads(d, kind)
            check("%s %d reads back" % (kind, d), 5 * sum(on for _, on in ups) + sum(on for _, on in lows), d)
            ys = [y for y, _ in ups]
            check("upper beads apart", all(b - a >= h for a, b in zip(ys, ys[1:])), True)
            ys = [y for y, _ in lows]
            check("lower beads apart", all(b - a >= h for a, b in zip(ys, ys[1:])), True)
            check("inside the frame", top <= ups[0][0] and ups[-1][0] + h <= beam and ys[0] >= beam + BEAM
                  and ys[-1] + h <= bottom + 1, True)
    a = App(now=lambda: datetime.datetime(2026, 3, 14, 9, 5, 7), persist=False)
    s = a.snapshot()
    check("time", (s["hms"], s["date"], s["wd"]), ("090507", "3/14", "SAT"))
    check("same second, same picture", a.snapshot(), s)
    for want in ("date", "none", "digits"):
        a.on_key("F13")
        check("foot", a.snapshot()["foot"], want)
    a.on_key("F14")
    check("soroban", a.snapshot()["kind"], "soroban")
    a.on_key("F14")
    check("suanpan", a.snapshot()["kind"], "suanpan")
    for s in [p[1] for p in previews()] + demo():
        px = render(s).px
        check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                          for k in range(3)), False)
    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    print("abacus sim:", "ok" if ok else "FAILED")
    return ok
