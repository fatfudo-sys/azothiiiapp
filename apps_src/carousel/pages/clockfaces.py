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
FACES = ("FLIP", "BINARY", "ANALOG", "BARS")
TICKING = (False, True, False, True)                     # faces that show seconds
WDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
# colour themes: (digits, hands, lit dots and bars; the second colour for AM/PM, weekday and the hour hand)
THEMES = ((WHITE, (255, 70, 96)), (AMBER, WHITE), (CYAN, WHITE), (GREEN, AMBER), ((255, 130, 190), WHITE))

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

CARD_TOP, CARD_LOW = (52, 52, 62), (40, 40, 48)
BAND_Y = 63                                              # the key hint covers the screen from here down

def hint_band(cv):
    cv.rect(X0, BAND_Y, X1 - X0 + 1, H - BAND_Y, BLACK)
    cv.rect(X0, BAND_Y, X1 - X0 + 1, 1, DIM)
    ctext(cv, "F9 FACE  F10 12/24H", BAND_Y + 4, 1, GRAY)
    ctext(cv, "F11 COLOUR", BAND_Y + 14, 1, GRAY)

def date_line(s):
    return "%s %02d %s" % (WDAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1])

def draw_flip(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    digits = ("%02d" if s["h24"] else "%2d") % hour + "%02d" % s["m"]
    date = "%02d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"])
    if ampm:
        draw_text(cv, date, L, 3, 1, GRAY)
        rtext(cv, ampm, R, 3, 1, mark)
    else:
        ctext(cv, date, 3, 1, GRAY)
    y = 14
    for i, ch in enumerate(digits):
        x = 24 + i * 27 + (7 if i > 1 else 0)
        cv.rect(x, y, 25, 22, CARD_TOP)
        cv.rect(x, y + 22, 25, 22, CARD_LOW)
        for px, py in ((x, y), (x + 24, y), (x, y + 43), (x + 24, y + 43)):
            cv.pset(px, py, BLACK)                       # rounded corners
        if ch != " ":
            draw_big(cv, ch, x + 4, y + 7, 6, main)
        cv.rect(x, y + 21, 25, 1, BLACK)                 # the fold across the middle of the card
    for dy in (13, 28):
        cv.rect(79, y + dy, 3, 3, GRAY)
    if s["hint"]:
        hint_band(cv)
    else:
        ctext(cv, WDAYS[s["wd"]], 66, 2, mark)

def draw_binary(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    draw_text(cv, date_line(s), L, 2, 1, GRAY)
    rtext(cv, ampm or "24H", R, 2, 1, mark if ampm else GRAY)
    for r, weight in enumerate("8421"):
        draw_text(cv, weight, L, 14 + r * 13, 1, GRAY)
    for g, (n, label) in enumerate(((hour, "HR"), (s["m"], "MIN"), (s["s"], "SEC"))):
        for d, bits in enumerate(bcd(n)):
            cx = 44 + g * 37 + d * 14
            most = 9 if d else (2 if g == 0 else 5)      # the largest digit this column ever shows
            for r, bit in enumerate(bits):
                if (8, 4, 2, 1)[r] <= most:
                    cv.disc(cx, 17 + r * 13, 4, main if bit else DIM)
            draw_text(cv, str(divmod(n, 10)[d]), cx - 2, 65, 1, WHITE)
        ctext(cv, label, 76, 1, GRAY, 51 + g * 37)
    if s["hint"]:
        hint_band(cv)

def draw_analog(cv, s, main, mark):
    cx, cy, r = 61, 43, 38
    for deg in range(360):
        cv.pset(*hand_tip(cx, cy, deg, r), DIM)
    for k in range(12):
        big = k % 3 == 0
        x0, y0 = hand_tip(cx, cy, k * 30, r - (8 if big else 5))
        x1, y1 = hand_tip(cx, cy, k * 30, r - 2)
        cv.line(x0, y0, x1, y1, WHITE if big else GRAY)
    ha, ma = hand_angles(s["h"], s["m"])
    mx, my = hand_tip(cx, cy, ma, 31)
    for ox, oy in ((0, 0), (1, 0), (0, 1)):
        cv.line(cx + ox, cy + oy, mx + ox, my + oy, main)
    hx, hy = hand_tip(cx, cy, ha, 20)
    for ox, oy in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)):
        cv.line(cx + ox, cy + oy, hx + ox, hy + oy, mark)
    cv.disc(cx, cy, 2, main)
    mid = 120                                            # the column beside the dial
    if s["hint"]:
        for i, (key, what) in enumerate((("F9", "FACE"), ("F10", "12/24"), ("F11", "COLOUR"))):
            draw_text(cv, key, 103, 8 + i * 26, 1, GRAY)
            draw_text(cv, what, 103, 17 + i * 26, 1, WHITE)
        return
    hour, ampm = clock_hour(s["h"], s["h24"])
    ctext(cv, WDAYS[s["wd"]][:3], 5, 2, mark, mid)
    day = "%02d" % s["day"]
    draw_big(cv, day, mid - big_width(day, 4) // 2, 24, 4, WHITE)
    ctext(cv, MONTHS[s["month"] - 1], 49, 2, GRAY, mid)
    ctext(cv, ("%02d:%02d" if s["h24"] else "%d:%02d") % (hour, s["m"]), 68, 1, main, mid)
    ctext(cv, ampm, 77, 1, mark, mid)

def draw_bars(cv, s, main, mark):
    hour, ampm = clock_hour(s["h"], s["h24"])
    t = ("%02d" if s["h24"] else "%d") % hour + ":%02d:%02d" % (s["m"], s["s"])
    w = big_width(t, 3)
    x = CX - (w + (15 if ampm else 0)) // 2
    draw_big(cv, t, x, 4, 3, WHITE)
    draw_text(cv, ampm, x + w + 4, 4, 1, mark)
    for i, (label, f) in enumerate(zip(("DAY", "HOUR", "MIN"), fractions(s["h"], s["m"], s["s"]))):
        y = 26 + i * 14
        draw_text(cv, label, L, y, 1, GRAY)
        cv.rect(50, y, 60, 7, DIM)
        cv.rect(50, y, int(60 * f), 7, main)
        rtext(cv, "%d%%" % int(f * 100), R, y, 1, WHITE)
    if s["hint"]:
        hint_band(cv)
    else:
        ctext(cv, "%s %d" % (date_line(s), s["year"]), 73, 1, GRAY)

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
