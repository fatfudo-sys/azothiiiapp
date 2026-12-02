"""ROG AZOTH II moon phase.

The moon as it looks today: a disc with its lit part, the name of the phase, how much of the disc is lit, and
the days until the next full moon and the next new moon. Worked out on the PC from the average length of a
lunar month, so it needs no network; the moment of a phase can be off by up to about half a day.
Keys (only these are swallowed, normal typing is untouched):
  F9 northern / southern hemisphere view (mirrors the lit side)
  F10 look one day ahead (hold to go faster; the view returns to today after two minutes)
  F11 back to today   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, math
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79,)
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+UP": "F9"}
SYNODIC = 29.530588853                                   # average days from one new moon to the next
EPOCH = datetime.datetime(2000, 1, 6, 18, 14)            # a new moon (UTC)
NAMES = ("NEW MOON", "WAXING CRESCENT", "FIRST QUARTER", "WAXING GIBBOUS",
         "FULL MOON", "WANING GIBBOUS", "LAST QUARTER", "WANING CRESCENT")
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
MAX_AHEAD, AHEAD_S = 99, 120                             # days one can look ahead; seconds until today comes back

def phase(utc):
    """Where the moon is in its cycle at a naive UTC time: 0 new, 0.25 first quarter, 0.5 full, 0.75 last quarter."""
    return (utc - EPOCH).total_seconds() / 86400.0 / SYNODIC % 1.0

def illumination(p):
    """The lit fraction of the disc, 0..1."""
    return (1.0 - math.cos(2.0 * math.pi * p)) / 2.0

def name_index(p):
    """Eight equal parts of the cycle, the four main phases in the middle of theirs."""
    return int(p * 8.0 + 0.5) % 8

def days_until(p, target, local):
    """Calendar days from the local day of `local` to the day the moon is next at `target`; 0 all through the
    day it happens, also once the moment itself has passed."""
    ahead = (target - p) % 1.0 * SYNODIC
    for d in (ahead - SYNODIC, ahead):                   # the last time it happened, then the next time
        n = ((local + datetime.timedelta(days=d)).date() - local.date()).days
        if n >= 0:
            return n
    return 0

def lit(p, dx, dy, r, south=False):
    """Is the point (dx, dy) of a moon disc of radius r lit at phase p? Seen from the north a waxing moon is lit
    on the right; from the south everything is mirrored."""
    edge = math.sqrt(max(0.0, r * r + r - dy * dy)) * math.cos(2.0 * math.pi * p)     # where the shadow line is
    if south:
        dx = -dx
    return dx >= edge if p < 0.5 else dx <= -edge

def real_clock():
    return datetime.datetime.now(), datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

class App:
    def __init__(self, clock=real_clock, persist=True, mono=time.monotonic):
        self.clock, self.persist, self.mono = clock, persist, mono    # clock() -> (local time, UTC time)
        d = {"south": False}
        self.s = load_settings(d) if persist else d
        self.ahead, self.ahead_until = 0, 0.0
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        now = self.mono()
        if key == "F9":
            self.s["south"] = not self.s["south"]
            if self.persist:
                save_settings(self.s)
        elif key == "F10":
            self.ahead = min(MAX_AHEAD, self.ahead + 1)
        elif key == "F11":
            self.ahead = 0
        self.ahead_until = now + AHEAD_S
        self.hint_until = now + 5
    def snapshot(self):
        now = self.mono()
        if self.ahead and now >= self.ahead_until:
            self.ahead = 0                               # a page left on another day would mislead at a glance
        local, utc = self.clock()
        step = datetime.timedelta(days=self.ahead)
        local, utc = local + step, utc + step
        p = phase(utc)
        return dict(p=int(round(p * 100)) % 100, lit=int(round(illumination(p) * 100)), name=name_index(p),
                    full=days_until(p, 0.5, local), new=days_until(p, 0.0, local), wd=local.weekday(),
                    day=local.day, month=local.month, ahead=self.ahead, south=self.s["south"],
                    hint=now < self.hint_until)

ACCENT, MOON, SHADE, MARE = SYS_PURPLE, (236, 230, 204), GRAY5, (188, 184, 166)
SPOTS = ((-8, -7, 5), (5, -11, 3), (8, 1, 4), (-3, 8, 4), (-12, 4, 2), (9, 12, 2))     # dark patches: dx, dy, radius
SUB = (-0.375, -0.125, 0.125, 0.375)                     # where a pixel is sampled across the shadow line

def draw_moon(cv, cx, cy, r, p, south):
    """A smooth disc: the dark side first, then the lit part pixel by pixel, soft at the rim and at the shadow line."""
    cv.dot(cx + 0.5, cy + 0.5, r + 0.5, SHADE)
    turn = -1 if south else 1                            # from the south the whole disc is seen upside down
    for dy in range(-r - 1, r + 2):
        for dx in range(-r - 1, r + 2):
            rim = min(1.0, r + 1.0 - math.sqrt(dx * dx + dy * dy))
            if rim <= 0:
                continue
            share = sum(lit(p, dx + o, dy, r, south) for o in SUB) / float(len(SUB))
            if share <= 0:
                continue
            dark = max(0.0, min(1.0, max(q + 0.5 - math.sqrt((dx * turn - a) ** 2 + (dy * turn - b) ** 2)
                                         for a, b, q in SPOTS)))
            cv.blend(cx + dx, cy + dy, tuple(int(m + (d - m) * dark) for m, d in zip(MOON, MARE)), rim * share)

def in_days(n):
    return "TODAY" if n == 0 else "1 DAY" if n == 1 else "%d DAYS" % n

def render(s):
    cv = Canvas()
    away = s["ahead"] > 0
    tint = SYS_ORANGE if away else ACCENT                # another day than today is marked in orange
    date = "%s %02d %s" % (WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1])
    ahead = "+" + in_days(s["ahead"])
    if smooth_width(date, 8, 0.17) + smooth_width(ahead, 8, 0.14) > R - L - 5:
        ahead = "+%dD" % s["ahead"]                      # two digits: the short form leaves room for the date
    header(cv, date, tint, ahead if away else "TODAY", tint if away else LABEL2)
    draw_moon(cv, L + 21, 33, 20, s["p"] / 100.0, s["south"])
    draw_smooth(cv, "S" if s["south"] else "N", L, 47, 7, GRAY2, 0.15)
    x = L + 48
    for i, word in enumerate(NAMES[s["name"]].split()):
        draw_smooth(cv, word, x, 13 + i * 10, fit_size(word, R - x + 1, (8, 7)), LABEL2, 0.15)
    num = str(s["lit"])
    draw_smooth(cv, num, x, 35, 18, LABEL, 0.16)
    draw_smooth(cv, "%", x + smooth_width(num, 18, 0.16) + 3, 44, 9, LABEL2, 0.16)
    for i, (label, n) in enumerate((("FULL MOON", s["full"]), ("NEW MOON", s["new"]))):
        draw_smooth(cv, label, L, 57 + i * 10, 7, LABEL2, 0.15)
        rsmooth(cv, in_days(n), R, 57 + i * 10, 7, LABEL if n else ACCENT, 0.17)
    if s["hint"]:
        day, now, side = (ins_label(k, INS_KEYS) for k in ("F10", "F11", "F9"))
        options = ("%s NEXT DAY  %s NOW" % (day, now), "%s DAY>  %s NOW" % (day, now)) if away else \
                  ("%s NEXT DAY  %s N/S" % (day, side), "%s DAY>  %s N/S" % (day, side))
        footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
    else:
        footer(cv, ("SOUTHERN" if s["south"] else "NORTHERN") + " HEMISPHERE", GRAY2)
    return cv

class FakeTime:
    """A clock for previews and checks: local time, UTC time and the monotonic seconds move together."""
    def __init__(self, utc, offset_hours=0):
        self.utc, self.off, self.m = utc, datetime.timedelta(hours=offset_hours), 1000.0
    def clock(self): return self.utc + self.off, self.utc
    def mono(self): return self.m
    def go(self, secs):
        self.utc += datetime.timedelta(seconds=secs); self.m += secs

def _app(utc, offset_hours=0):
    t = FakeTime(utc, offset_hours)
    return App(t.clock, persist=False, mono=t.mono), t

def previews():
    D = datetime.datetime
    a, t = _app(D(2026, 12, 19, 12, 30), 8)
    t.go(60)
    one = a.snapshot()                                   # waxing gibbous, a few days before full
    b, t = _app(D(2026, 12, 24, 2, 0), 8)
    t.go(60)
    two = b.snapshot()                                   # the day of the full moon
    c, t = _app(D(2026, 12, 2, 6, 32), 8)
    c.on_key("F9")
    for _ in range(3):
        c.on_key("F10")
    three = c.snapshot()                                 # southern view, three days ahead, with the key hint
    return [("1_gibbous.png", one), ("2_full.png", two), ("3_ahead_south.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def near(a, b):                                      # distance between two points of the cycle, in days
        return abs((a - b + 0.5) % 1.0 - 0.5) * SYNODIC
    check("the reference new moon", (phase(EPOCH), illumination(0.0), name_index(0.0)), (0.0, 0.0, 0))
    # published moments (UTC): the average month must land within about a day of each
    for name, when, want, idx in (("new moon 2024-01-11", D(2024, 1, 11, 11, 57), 0.0, 0),
                                  ("full moon 2024-01-25", D(2024, 1, 25, 17, 54), 0.5, 4),
                                  ("full moon 2025-03-14", D(2025, 3, 14, 6, 55), 0.5, 4)):
        p = phase(when)
        check(name + ": within a day", near(p, want) < 1.0, True)
        check(name + ": name", NAMES[name_index(p)], NAMES[idx])
        pct = illumination(p) * 100
        check(name + ": lit", pct < 2.0 if want == 0.0 else pct > 98.0, True)
    check("lit fraction at the four main phases", [round(illumination(x), 6) for x in (0.0, 0.25, 0.5, 0.75)],
          [0.0, 0.5, 1.0, 0.5])
    check("half way between new and first quarter", round(illumination(0.125), 3), 0.146)
    # names: eight equal parts, each main phase in the middle of its part
    check("name boundaries", [name_index(x) for x in (0.0, 0.0624, 0.0626, 0.1874, 0.1876, 0.25, 0.3126, 0.4374,
                                                      0.4376, 0.5, 0.5624, 0.5626, 0.6876, 0.75, 0.8126, 0.9374,
                                                      0.9376, 0.9999)],
          [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 5, 6, 6, 7, 7, 0, 0])
    check("a week after new: waxing, about half", (NAMES[name_index(phase(EPOCH + datetime.timedelta(days=7.4)))],
                                                   round(illumination(phase(EPOCH + datetime.timedelta(days=7.4))), 1)),
          ("FIRST QUARTER", 0.5))
    # the lit side: right when waxing (north), left when waning; the southern view is the mirror image
    check("waxing crescent, north", (lit(0.1, 19, 0, 20), lit(0.1, -19, 0, 20), lit(0.1, 0, 0, 20)), (True, False, False))
    check("waxing crescent, south", (lit(0.1, 19, 0, 20, True), lit(0.1, -19, 0, 20, True)), (False, True))
    check("waning crescent, north", (lit(0.9, 19, 0, 20), lit(0.9, -19, 0, 20)), (False, True))
    check("first quarter: the right half", [lit(0.25, x, 0, 20) for x in (-10, -1, 1, 10)], [False, False, True, True])
    check("waning gibbous: only the right edge is dark", [lit(0.6, x, 0, 20) for x in (-19, 0, 15, 19)],
          [True, True, True, False])
    cells = [(x, y) for x in range(-20, 21) for y in range(-20, 21) if x * x + y * y <= 420]
    check("new: nothing lit, full: everything", (sum(lit(0.0, x, y, 20) for x, y in cells),
                                                 sum(lit(0.5, x, y, 20) for x, y in cells)), (0, len(cells)))
    for p in (0.07, 0.2, 0.33, 0.5, 0.61, 0.8, 0.96):
        share = sum(lit(p, x, y, 20) for x, y in cells) / float(len(cells))
        check("drawn share matches the lit fraction at %.2f" % p, abs(share - illumination(p)) < 0.03, True)
        check("mirror image at %.2f" % p, all(lit(p, x, y, 20) == lit(p, -x, y, 20, True) for x, y in cells), True)
    # days until: by calendar day, and "today" for the whole day of the event
    noon = D(2026, 6, 10, 12, 0)
    check("full in half a day is tomorrow", days_until(0.5 - 0.5 / SYNODIC, 0.5, noon), 1)
    check("full in six hours is today", days_until(0.5 - 0.25 / SYNODIC, 0.5, noon), 0)
    check("full six hours ago is still today", days_until(0.5 + 0.25 / SYNODIC, 0.5, noon), 0)
    check("full yesterday: the next one", days_until(0.5 + 0.75 / SYNODIC, 0.5, noon), 29)
    check("new moon from the first quarter", days_until(0.25, 0.0, noon), 22)
    # the app: 2024-01-25 around the full moon, local time = UTC + 8
    a, t = _app(D(2024, 1, 25, 4, 0), 8)
    s = a.snapshot()
    check("around the full moon", (NAMES[s["name"]], s["lit"] >= 99, s["full"] <= 1, 13 <= s["new"] <= 16, s["ahead"]),
          ("FULL MOON", True, True, True, 0))
    check("date shown is local", (WDAYS[s["wd"]], s["day"], s["month"]), ("THU", 25, 1))
    t.go(9)
    check("hint after start, then gone", (s["hint"], a.snapshot()["hint"]), (True, False))
    t.go(1800)
    check("half an hour later the picture is the same", a.snapshot(), dict(s, hint=False))
    a.on_key("F10"); a.on_key("F10")
    s2 = a.snapshot()
    check("two days ahead", (s2["ahead"], s2["day"], s2["hint"], (s2["p"] - s["p"]) % 100 in (6, 7)), (2, 27, True, True))
    for _ in range(MAX_AHEAD + 5):
        a.on_key("F10")
    check("look-ahead stops at its limit", a.snapshot()["ahead"], MAX_AHEAD)
    a.on_key("F11")
    check("F11 is today again", a.snapshot()["ahead"], 0)
    a.on_key("F10"); t.go(AHEAD_S - 1)
    left = a.snapshot()["ahead"]
    t.go(1)
    check("a forgotten look-ahead returns to today", (left, a.snapshot()["ahead"]), (1, 0))
    a.on_key("F9"); a.on_key("F11")
    check("F9 mirrors, F11 leaves the view alone", a.snapshot()["south"], True)
    a.on_key("F9")
    check("and back", a.snapshot()["south"], False)
    b, t = _app(D(2024, 1, 11, 12, 0))
    s = b.snapshot()
    check("around the new moon", (NAMES[s["name"]], s["lit"] <= 1, s["new"] <= 1, 13 <= s["full"] <= 16),
          ("NEW MOON", True, True, True))
    check("in_days", [in_days(n) for n in (0, 1, 2, 29)], ["TODAY", "1 DAY", "2 DAYS", "29 DAYS"])
    shots = [x[1] for x in previews()] + [s, s2, App(persist=False).snapshot()]
    for p in range(0, 100, 7):
        shots.append(dict(s, p=p, lit=int(round(illumination(p / 100.0) * 100)), name=name_index(p / 100.0),
                          south=p % 2 == 0, ahead=p, hint=p % 3 == 0))
    for sn in shots:
        render(sn)
    print("moonphase sim:", "ok" if ok else "FAILED")
    return ok
