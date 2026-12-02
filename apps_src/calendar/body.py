"""ROG AZOTH II month calendar.

The current month as a grid with today highlighted, the ISO week number, and how far the year has come.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched; hold the chord to flip quickly):
  INS or INS+RIGHT next month   INS+LEFT previous month   INS+ENTER back to today (on the current month: week starts
  Monday / Sunday)   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 previous month   F10 next month   F11 back to today   F12 quit
After a minute without a key it returns to the current month by itself.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F9", "INS+ENTER": "F11", "INS+BACKSPACE": None}
MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
          "NOVEMBER", "DECEMBER")
COL = 17                       # 7 columns x 17 px = the 119 px safe area

class App:
    def __init__(self, today=datetime.date.today, persist=True):
        self.today, self.persist = today, persist
        self.s = load_settings({"monday": True}) if persist else {"monday": True}
        t = today()
        self.y, self.m = t.year, t.month
        self.back_at = 0.0
        self.hint_until = time.monotonic() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        t = self.today()
        if key == "F9":
            self.y, self.m = (self.y, self.m - 1) if self.m > 1 else (self.y - 1, 12)
        elif key == "F10":
            self.y, self.m = (self.y, self.m + 1) if self.m < 12 else (self.y + 1, 1)
        elif key == "F11":
            if (self.y, self.m) == (t.year, t.month):
                self.s["monday"] = not self.s["monday"]
                if self.persist:
                    save_settings(self.s)
            self.y, self.m = t.year, t.month
        self.y = max(1900, min(2999, self.y))
        self.back_at = time.monotonic() + 60
        self.hint_until = time.monotonic() + 4
    def snapshot(self):
        t = self.today()
        cur = (self.y, self.m) == (t.year, t.month)
        if not cur and time.monotonic() > self.back_at:
            self.y, self.m, cur = t.year, t.month, True
        weeks = calendar.Calendar(0 if self.s["monday"] else 6).monthdayscalendar(self.y, self.m)
        return dict(y=self.y, m=self.m, weeks=weeks, today=t.day if cur else 0, monday=self.s["monday"],
                    week=t.isocalendar()[1], doy=t.timetuple().tm_yday, ydays=366 if calendar.isleap(t.year) else 365,
                    hint=time.monotonic() < self.hint_until)

ACCENT = SYS_RED
WEEKEND = tuple((v * 2 + 255) // 3 for v in ACCENT)             # the accent, softened: Saturdays and Sundays
HINT = "INS+< >  INS+3 TODAY"
TOP, ROW = 22, 10                                              # first row of day numbers, row height

def _centred(cv, txt, x, y, size, color, weight=0.15):
    """Text centred in the 17 px column that starts at x; returns where it was drawn."""
    tx = x + (COL + 1 - smooth_width(txt, size, weight)) // 2
    draw_smooth(cv, txt, tx, y, size, color, weight)
    return tx

def render(s):
    cv = Canvas()
    six = len(s["weeks"]) > 5                                  # a six-row month fills the screen: no caption line
    month, year = MONTHS[s["m"] - 1], str(s["y"])
    week = "W%02d" % s["week"] if s["today"] else ""
    header(cv, month, ACCENT, week)
    mw = smooth_width(month, 8, 0.17)
    size = fit_size(year, R - L - mw - 4 - (smooth_width(week, 8, 0.14) + 5 if week else 0), (8, 7), 0.14)
    draw_smooth(cv, year, L + mw + 5, 10 - size, size, LABEL2, 0.14)
    weekend = (5, 6) if s["monday"] else (0, 6)
    if s["hint"] and six:                                      # nowhere else to put it: the initials give way
        csmooth(cv, HINT, 12, 7, GRAY1, 0.15)
    else:
        for i, ch in enumerate("MTWTFSS" if s["monday"] else "SMTWTFS"):
            _centred(cv, ch, X0 + i * COL, 12, 7, WEEKEND if i in weekend else GRAY1, 0.15)
    for r, week_days in enumerate(s["weeks"]):
        y = TOP + r * ROW
        for i, d in enumerate(week_days):
            if not d:
                continue
            x, txt = X0 + i * COL, str(d)
            if d == s["today"]:                                # a filled pill with the number in black
                w = smooth_width(txt, 8, 0.17)
                tx = x + (COL + 1 - w) // 2
                c, k = tx + (w - 0.7) / 2.0, 0.0 if d < 10 else 2.5     # middle of the ink; half the straight part
                cv.polyline([(c - k, y + 4), (c + k, y + 4)], 11, ACCENT)
                draw_smooth(cv, txt, tx, y, 8, BLACK, 0.17)
            else:
                _centred(cv, txt, x, y, 8, WEEKEND if i in weekend else LABEL)
    # how far the year has come: a thin capsule, with a line of text under it when the month leaves room
    frac = s["doy"] / s["ydays"]
    bar(cv, L, 83 if six else 73, R - L + 1, 2, frac, ACCENT, GRAY5)
    if not six:
        if s["hint"]:
            footer(cv, HINT)
        else:
            draw_smooth(cv, "DAY %d/%d" % (s["doy"], s["ydays"]), L, 77, 7, LABEL2, 0.15)
            rsmooth(cv, "%d%%" % int(frac * 100), R, 77, 7, LABEL2, 0.15)
    return cv

def previews():
    a = App(lambda: datetime.date(2026, 12, 2), persist=False)
    a.hint_until = 0
    one = a.snapshot()
    a.y, a.m, a.back_at = 2026, 8, time.monotonic() + 999          # a six-row month, browsing
    two = a.snapshot()
    b = App(lambda: datetime.date(2027, 2, 14), persist=False)
    b.hint_until = 0
    b.s["monday"] = False
    three = b.snapshot()
    return [("1_month.png", one), ("2_six_rows.png", two), ("3_sunday_start.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    a = App(lambda: datetime.date(2026, 12, 2), persist=False)
    s = a.snapshot()
    check("december 2026 starts on a Tuesday", s["weeks"][0], [0, 1, 2, 3, 4, 5, 6])
    check("today", (s["today"], s["week"], s["doy"], s["ydays"]), (2, 49, 336, 365))
    a.on_key("F10")
    check("next month rolls the year", (a.y, a.m), (2027, 1))
    check("no today mark while browsing", a.snapshot()["today"], 0)
    a.on_key("F9"); a.on_key("F9")
    check("previous month", (a.y, a.m), (2026, 11))
    a.on_key("F11")
    check("F11 returns to today", (a.y, a.m, a.s["monday"]), (2026, 12, True))
    a.on_key("F11")
    check("F11 on the current month flips the week start", a.s["monday"], False)
    check("sunday start", a.snapshot()["weeks"][0], [0, 0, 1, 2, 3, 4, 5])
    a.on_key("F9"); a.back_at = 0
    check("returns by itself", a.snapshot()["today"], 2)
    b = App(lambda: datetime.date(2028, 2, 29), persist=False)
    check("leap year", (b.snapshot()["ydays"], b.snapshot()["today"]), (366, 29))
    check("six rows", len(calendar.Calendar(0).monthdayscalendar(2026, 8)), 6)
    for _, sn in previews():
        render(sn)
    print("calendar sim:", "ok" if ok else "FAILED")
    return ok
