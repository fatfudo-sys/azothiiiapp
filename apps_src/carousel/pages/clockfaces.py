"""ROG AZOTH II clock faces.

One clock with four faces. FLIP: big digits on flip-clock cards. BINARY: each digit of the hours, minutes and
seconds as a column of dots worth 8, 4, 2 and 1 from the top. ANALOG: a dial with hour and minute hands and the
date beside it. BARS: how far the day, the hour and the minute have got. BINARY and BARS move every second,
FLIP and ANALOG every minute.
Keys (only these are swallowed, normal typing is untouched):
  F9 next face   F10 12 / 24 hour   F11 colour theme   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, math
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+H": "F10", "INS+C": "F11"}      # H: 12/24 hour, C: colour
FACES = ("FLIP", "BINARY", "ANALOG", "BARS")
TICKING = (False, True, False, True)                     # faces that show seconds
WDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
# colour themes: (digits, hands, lit dots and bars; the second colour for AM/PM, weekday and the hour hand)
THEMES = ((LABEL, SYS_PINK), (SYS_ORANGE, LABEL), (SYS_CYAN, LABEL), (SYS_GREEN, SYS_YELLOW), (SYS_PINK, LABEL))

def clock_hour(h, h24):
    """The hour to show and its AM/PM mark ("" on a 24 hour clock)."""
    return (h, "") if h24 else (h % 12 or 12, "AM" if h < 12 else "PM")

def bcd(n):
    """A number 0..99 as its two decimal digits, each as four bits worth 8, 4, 2, 1."""
    return tuple(tuple(d >> k & 1 for k in (3, 2, 1, 0)) for d in divmod(n, 10))

def hand_angles(h, m):
    """Degrees clockwise from 12 o'clock: (hour hand, minute hand). The hour hand creeps on with the minutes."""
    return (h % 12) * 30 + m * 0.5, m * 6.0

def hand_tip(cx, cy, deg, length):
    a = math.radians(deg)
    return cx + int(round(length * math.sin(a))), cy - int(round(length * math.cos(a)))

def fractions(h, m, s):
    """How much of the day, of the hour and of the minute is over, each 0..1."""
    return (h * 3600 + m * 60 + s) / 86400.0, (m * 60 + s) / 3600.0, s / 60.0

class App:
    def __init__(self, clock=datetime.datetime.now, persist=True, mono=time.monotonic):
        self.clock, self.persist, self.mono = clock, persist, mono
        d = {"face": 0, "h24": True, "theme": 0}
        self.s = load_settings(d) if persist else d
        self.s["face"] %= len(FACES)
        self.s["theme"] %= len(THEMES)
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["face"] = (self.s["face"] + 1) % len(FACES)
        elif key == "F10":
            self.s["h24"] = not self.s["h24"]
        elif key == "F11":
            self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
        self.hint_until = self.mono() + 5
        if self.persist:
            save_settings(self.s)
    def snapshot(self):
        t = self.clock()
        face = self.s["face"]
        return dict(face=face, h24=self.s["h24"], theme=self.s["theme"], h=t.hour, m=t.minute,
                    s=t.second if TICKING[face] else 0,          # a face without seconds changes once a minute
                    wd=t.weekday(), day=t.day, month=t.month, year=t.year, hint=self.mono() < self.hint_until)

def title_colour(main, mark):
    """The colour of the top line: the theme's colour, never plain white."""
    return mark if mark != LABEL else main

def top_line(cv, s, title, colour, right=""):
    """The page's top line; while the key hint shows, the first two keys stand there and the third at the bottom."""
    if s["hint"]:
        draw_smooth(cv, ins_label("F9", INS_KEYS) + " FACE", L, 2, 7, LABEL2, 0.15)     # small: INS+1 is wider than F9
        rsmooth(cv, ins_label("F10", INS_KEYS) + " 12/24", R, 2, 7, LABEL2, 0.15)
        footer(cv, ins_label("F11", INS_KEYS) + " COLOUR")
    else:
        header(cv, title, colour, right, colour)

def date_line(s):
    return "%s %02d %s" % (WDAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1])

def long_date(s):
    return "%d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"])

def draw_flip(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    digits = ("%02d" if s["h24"] else "%2d") % hour + "%02d" % s["m"]
    top_line(cv, s, WDAYS[s["wd"]], title_colour(main, mark), ampm)
    y, h = 14, 58
    for i, ch in enumerate(digits):
        x = X0 + i * 29 + (5 if i > 1 else 0)
        cv.rrect(x, y, 27, h, 6, GRAY5)                  # the upper leaf a little lighter than the lower one
        cv.rrect(x, y + h // 2, 27, h // 2, 6, GRAY6)
        cv.rect(x, y + h // 2, 27, 6, GRAY6)
        if ch != " ":
            csmooth(cv, ch, y + 13, 32, main, 0.16, x + 14)
        cv.rect(x, y + h // 2 - 1, 27, 1, BLACK)         # the fold across the middle of the card
    for dy in (20, 38):
        cv.dot(80.5, y + dy, 1.8, GRAY1)
    if not s["hint"]:
        footer(cv, long_date(s), LABEL2)

def draw_binary(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    top_line(cv, s, date_line(s), title_colour(main, mark), ampm or "24H")
    for r, weight in enumerate("8421"):
        draw_smooth(cv, weight, L, 15 + r * 12, 7, GRAY2, 0.15)
    for g, (n, label) in enumerate(((hour, "HR"), (s["m"], "MIN"), (s["s"], "SEC"))):
        for d, bits in enumerate(bcd(n)):
            cx = 44.5 + g * 37 + d * 14
            most = 9 if d else (2 if g == 0 else 5)      # the largest digit this column ever shows
            for r, bit in enumerate(bits):
                if (8, 4, 2, 1)[r] <= most:
                    cv.dot(cx, 18.5 + r * 12, 4.5, main if bit else GRAY5)
            csmooth(cv, str(divmod(n, 10)[d]), 63, 8, LABEL, 0.16, cx)
        if not s["hint"]:
            csmooth(cv, label, 77, 7, GRAY1, 0.15, 51.5 + g * 37)

def spoke(cx, cy, deg, r0, r1):
    """The two ends of a line pointing away from the centre, deg clockwise from 12 o'clock."""
    a = math.radians(deg)
    return [(cx + r0 * math.sin(a), cy - r0 * math.cos(a)), (cx + r1 * math.sin(a), cy - r1 * math.cos(a))]

def draw_analog(cv, s, main, mark):
    cx, cy, r = 59, 43, 36
    cv.ring(cx + 0.5, cy + 0.5, r - 0.5, 1.5, GRAY5)
    for k in range(12):
        big = k % 3 == 0
        cv.polyline(spoke(cx + 0.5, cy + 0.5, k * 30, r - (9 if big else 6), r - 4), 1.6 if big else 1.2,
                    LABEL if big else GRAY2)
    ha, ma = hand_angles(s["h"], s["m"])
    hx, hy = hand_tip(cx, cy, ha, 19)
    cv.polyline([(cx + 0.5, cy + 0.5), (hx + 0.5, hy + 0.5)], 3.6, mark)
    mx, my = hand_tip(cx, cy, ma, 29)
    cv.polyline([(cx + 0.5, cy + 0.5), (mx + 0.5, my + 0.5)], 2.4, main)
    cv.dot(cx + 0.5, cy + 0.5, 3.2, main)
    cv.dot(cx + 0.5, cy + 0.5, 1.2, BLACK)
    mid = 119                                            # the column beside the dial
    if s["hint"]:
        for i, (key, what) in enumerate((("F9", "FACE"), ("F10", "12/24H"), ("F11", "COLOUR"))):
            csmooth(cv, ins_label(key, INS_KEYS), 6 + i * 27, 7, LABEL2, 0.15, mid)
            csmooth(cv, what, 16 + i * 27, 7, LABEL, 0.15, mid)
        return
    hour, ampm = clock_hour(s["h"], s["h24"])
    csmooth(cv, WDAYS[s["wd"]][:3], 5, 8, title_colour(main, mark), 0.17, mid)
    csmooth(cv, "%02d" % s["day"], 19, 20, LABEL, 0.16, mid)
    csmooth(cv, MONTHS[s["month"] - 1], 44, 8, LABEL2, 0.15, mid)
    csmooth(cv, ("%02d:%02d" if s["h24"] else "%d:%02d") % (hour, s["m"]), 61, 9, main, 0.16, mid)
    csmooth(cv, ampm, 74, 7, title_colour(main, mark), 0.17, mid)

def draw_bars(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    top_line(cv, s, WDAYS[s["wd"]], title_colour(main, mark), ampm)
    csmooth(cv, ("%02d" if s["h24"] else "%d") % hour + ":%02d:%02d" % (s["m"], s["s"]), 14, 16, LABEL, 0.16)
    for i, (label, f) in enumerate(zip(("DAY", "HOUR", "MIN"), fractions(s["h"], s["m"], s["s"]))):
        y = 37 + i * 13
        draw_smooth(cv, label, L, y, 7, LABEL2, 0.15)
        bar(cv, L + 28, y + 1, 58, 5, f, main)
        rsmooth(cv, "%d%%" % int(f * 100), R, y, 7, LABEL, 0.16)
    if not s["hint"]:
        footer(cv, long_date(s), LABEL2)

def render(s):
    cv = Canvas()
    main, mark = THEMES[s["theme"]]
    (draw_flip, draw_binary, draw_analog, draw_bars)[s["face"]](cv, s, main, mark)
    return cv

class FakeTime:
    def __init__(self, t): self.t, self.m = t, 1000.0
    def clock(self): return self.t
    def mono(self): return self.m

def _app(t, **settings):
    f = FakeTime(t)
    a = App(f.clock, persist=False, mono=f.mono)
    a.s.update(settings)
    f.m += 60                                            # past the key hint
    return a, f

def previews():
    D = datetime.datetime
    one = _app(D(2026, 12, 2, 14, 32, 7))[0].snapshot()
    two = _app(D(2026, 12, 2, 10, 8, 0), face=2, h24=False, theme=2)[0].snapshot()
    three = _app(D(2026, 12, 2, 21, 47, 36), face=1, theme=1)[0].snapshot()
    return [("1_flip.png", one), ("2_analog.png", two), ("3_binary.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # binary: each decimal digit on its own, 8-4-2-1
    check("bcd 0", bcd(0), ((0, 0, 0, 0), (0, 0, 0, 0)))
    check("bcd 59", bcd(59), ((0, 1, 0, 1), (1, 0, 0, 1)))
    check("bcd 23", bcd(23), ((0, 0, 1, 0), (0, 0, 1, 1)))
    check("bcd 8, 10, 47", [bcd(8), bcd(10), bcd(47)], [((0, 0, 0, 0), (1, 0, 0, 0)), ((0, 0, 0, 1), (0, 0, 0, 0)),
                                                        ((0, 1, 0, 0), (0, 1, 1, 1))])
    check("bcd reads back", [sum(b * w for b, w in zip(t, (8, 4, 2, 1))) * 10 + sum(b * w for b, w in zip(o, (8, 4, 2, 1)))
                             for t, o in map(bcd, range(100))], list(range(100)))
    # analog: angles clockwise from 12, and where the hands point (the screen's y grows downwards)
    check("hands at 3:00", hand_angles(3, 0), (90, 0.0))
    check("hands at 6:30", hand_angles(6, 30), (195.0, 180.0))
    check("hands at 12:00 and 0:00", (hand_angles(12, 0), hand_angles(0, 0)), ((0, 0.0), (0, 0.0)))
    check("afternoon is the same dial", (hand_angles(15, 0), hand_angles(18, 30), hand_angles(23, 59)),
          ((90, 0.0), (195.0, 180.0), (359.5, 354.0)))
    check("tips at 3:00: hour right, minute up", (hand_tip(60, 40, 90, 20), hand_tip(60, 40, 0.0, 30)), ((80, 40), (60, 10)))
    check("tips at 6:30: minute down, hour down and a little left",
          (hand_tip(60, 40, 180.0, 30), hand_tip(60, 40, 195.0, 20)), ((60, 70), (55, 59)))
    check("tip at 9", hand_tip(60, 40, 270, 20), (40, 40))
    # 12 hour clock
    check("00:xx is 12 AM", clock_hour(0, False), (12, "AM"))
    check("12:xx is 12 PM", clock_hour(12, False), (12, "PM"))
    check("the rest", [clock_hour(h, False) for h in (1, 11, 13, 23)], [(1, "AM"), (11, "AM"), (1, "PM"), (11, "PM")])
    check("24 hour clock", [clock_hour(h, True) for h in (0, 12, 23)], [(0, ""), (12, ""), (23, "")])
    # bars
    check("bars at midnight", fractions(0, 0, 0), (0.0, 0.0, 0.0))
    check("bars at noon", fractions(12, 0, 0), (0.5, 0.0, 0.0))
    check("bars at 18:30:30", [round(x, 4) for x in fractions(18, 30, 30)], [0.7712, 0.5083, 0.5])
    last = fractions(23, 59, 59)
    check("bars never reach the end", ([int(x * 100) for x in last], all(x < 1.0 for x in last)), ([99, 99, 98], True))
    # the app
    a, f = _app(D(2026, 12, 2, 0, 5, 7))
    s = a.snapshot()
    check("flip face: no seconds", (FACES[s["face"]], s["h"], s["m"], s["s"], s["hint"]), ("FLIP", 0, 5, 0, False))
    f.t = D(2026, 12, 2, 0, 5, 59)
    check("flip face: nothing changes within the minute", a.snapshot(), s)
    f.t = D(2026, 12, 2, 0, 6, 0)
    check("flip face: the next minute", a.snapshot()["m"], 6)
    a.on_key("F9")
    s1 = a.snapshot()
    f.t = D(2026, 12, 2, 0, 6, 1)
    s2 = a.snapshot()
    check("binary face ticks", (FACES[s1["face"]], s1["s"], s2["s"], s1["hint"]), ("BINARY", 0, 1, True))
    a.on_key("F9")
    f.t = D(2026, 12, 2, 0, 6, 30)
    s3 = a.snapshot()
    check("analog face: no seconds", (FACES[s3["face"]], s3["s"]), ("ANALOG", 0))
    a.on_key("F9")
    s4 = a.snapshot()
    check("bars face ticks", (FACES[s4["face"]], s4["s"]), ("BARS", 30))
    a.on_key("F9")
    check("after the last face comes the first", a.snapshot()["face"], 0)
    a.on_key("F10")
    check("F10: 12 hour", (a.snapshot()["h24"], clock_hour(a.snapshot()["h"], a.snapshot()["h24"])), (False, (12, "AM")))
    a.on_key("F10")
    check("F10 again: 24 hour", a.snapshot()["h24"], True)
    seen = []
    for _ in range(len(THEMES)):
        a.on_key("F11"); seen.append(a.snapshot()["theme"])
    check("F11 goes round the themes", seen, list(range(1, len(THEMES))) + [0])
    f.m += 4.9
    still = a.snapshot()["hint"]
    f.m += 0.2
    check("hint for five seconds after a key", (still, a.snapshot()["hint"]), (True, False))
    shots = [x[1] for x in previews()] + [s, s1, s2, s3, s4, App(persist=False).snapshot()]
    for h, m, sec in ((0, 0, 0), (9, 5, 3), (12, 34, 56), (18, 30, 30), (23, 59, 59)):
        for face in range(len(FACES)):                   # every face, both clocks, with and without the hint
            for h24 in (True, False):
                shots.append(dict(s, face=face, h24=h24, theme=(h + face) % len(THEMES), h=h, m=m, s=sec,
                                  hint=(h + face + h24) % 2 == 0))
    for sn in shots:
        render(sn)
    print("clockfaces sim:", "ok" if ok else "FAILED")
    return ok
