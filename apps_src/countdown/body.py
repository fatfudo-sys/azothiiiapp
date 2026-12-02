"""ROG AZOTH II countdown to a date.

Shows how many days, hours and minutes are left until a date you set (three slots: for example New Year, a
trip, a deadline). In the last day it switches to hours:minutes, in the last hour to minutes:seconds; when the
moment arrives it beeps and flashes, then shows how long ago it was.
Keys (only these are swallowed, normal typing is untouched; hold F10/F11 to change a value quickly):
  F9 step through: view -> label -> year -> month -> day -> hour -> minute -> view
  F10 / F11 in view: next / previous countdown; while setting: value up / down   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79, 0x7A)
LABELS = ("EVENT", "NEW YEAR", "BIRTHDAY", "HOLIDAY", "TRIP", "DEADLINE", "LAUNCH", "EXAM", "WEDDING", "PARTY",
          "PAYDAY", "GAME DAY", "MOVE", "MEETING", "CONCERT", "WEEKEND", "RELEASE", "VISIT")
FIELDS = ("", "LABEL", "YEAR", "MONTH", "DAY", "HOUR", "MINUTE")
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
SLOTS = 3

def defaults(now):
    a, b = now + datetime.timedelta(days=30), now + datetime.timedelta(days=90)
    return [[1, now.year + 1, 1, 1, 0, 0], [0, a.year, a.month, a.day, 9, 0], [4, b.year, b.month, b.day, 9, 0]]

def valid(e):
    """An event is [label index, year, month, day, hour, minute] and must be a real date."""
    try:
        if len(e) != 6 or any(type(v) is not int for v in e) or not 0 <= e[0] < len(LABELS):
            return False
        datetime.datetime(*e[1:])
        return 1970 <= e[1] <= 2999
    except (TypeError, ValueError):
        return False

class App:
    def __init__(self, now=datetime.datetime.now, persist=True):
        self.now, self.persist = now, persist
        d = {"events": [], "sel": 0}
        s = load_settings(d) if persist else d
        evs = [list(e) for e in s["events"] if valid(e)]
        self.events = evs[:SLOTS] if len(evs) >= SLOTS else defaults(now())
        self.sel = s["sel"] % SLOTS
        self.cursor, self.edit_until = 0, 0.0
        self.hint_until = time.monotonic() + 8
        self.armed = [self._left(i) > 0 for i in range(SLOTS)]    # still ahead: beep when it arrives
    def start(self): pass
    def stop(self): pass
    def _left(self, i):
        return (datetime.datetime(*self.events[i][1:]) - self.now()).total_seconds()
    def on_key(self, key):
        step = 1 if key == "F10" else -1
        e = self.events[self.sel]
        if key == "F9":
            self.cursor = (self.cursor + 1) % len(FIELDS)
        elif self.cursor == 0:
            self.sel = (self.sel + step) % SLOTS
        else:
            c = self.cursor
            if c == 1: e[0] = (e[0] + step) % len(LABELS)
            elif c == 2: e[1] = max(1970, min(2999, e[1] + step))
            elif c == 3: e[2] = (e[2] - 1 + step) % 12 + 1
            elif c == 4: e[3] = (e[3] - 1 + step) % calendar.monthrange(e[1], e[2])[1] + 1
            elif c == 5: e[4] = (e[4] + step) % 24
            elif c == 6: e[5] = (e[5] // 5 * 5 + 5 * step) % 60
            e[3] = min(e[3], calendar.monthrange(e[1], e[2])[1])     # 31 January -> February keeps a real date
            self.armed[self.sel] = self._left(self.sel) > 0
        self.edit_until = time.monotonic() + 20
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings({"events": self.events, "sel": self.sel})
    def snapshot(self):
        if self.cursor and time.monotonic() > self.edit_until:
            self.cursor = 0                                    # stop setting after 20 s without a key
        e = self.events[self.sel]
        base = dict(label=LABELS[e[0]], pos=self.sel + 1, cursor=self.cursor)
        if self.cursor:
            return dict(base, y=e[1], mo=e[2], d=e[3], hh=e[4], mi=e[5])
        left = self._left(self.sel)
        if left <= 0 and self.armed[self.sel]:
            self.armed[self.sel] = False
            beep((1047, 200), (1319, 200), (1568, 200), (2093, 400))
        a = abs(left)
        days, rem = int(a // 86400), int(a % 86400)
        if days:
            big, unit, line = str(days), "DAY" if days == 1 else "DAYS", "%02dH %02dM" % (rem // 3600, rem % 3600 // 60)
        elif a >= 3600:
            big, unit, line = "%02d:%02d" % (rem // 3600, rem % 3600 // 60), "HOURS  MIN", ""
        else:
            big, unit, line = "%02d:%02d" % (rem // 60, rem % 60), "MIN  SEC", ""
        return dict(base, big=big, unit=unit + (" AGO" if left <= 0 else ""), line=line, past=left <= 0,
                    when="%02d %s %d %02d:%02d" % (e[3], MON[e[2] - 1], e[1], e[4], e[5]),
                    flash=-10 < left <= 0 and int(-left * 2) % 2 == 0, due=-30 < left <= 0,
                    hint=time.monotonic() < self.hint_until)

ACCENT = (255, 70, 96)

def attention(s):
    """Inside the carousel: come to the front for half a minute when the moment arrives."""
    return bool(s.get("due"))

def render(s):
    cv = Canvas()
    if s["cursor"]:                                            # setting a value
        c = s["cursor"]
        draw_text(cv, "SET " + FIELDS[c], L, 2, 1, AMBER)
        rtext(cv, "%d/%d" % (s["pos"], SLOTS), R, 2, 1, GRAY)
        ctext(cv, s["label"], 15, 2, AMBER if c == 1 else WHITE)
        year, mon, day = str(s["y"]), MON[s["mo"] - 1], "%02d" % s["d"]
        w = big_width(year, 3) + 6 + text_width(mon, 2) + 6 + big_width(day, 3)
        x = CX - w // 2
        draw_big(cv, year, x, 36, 3, AMBER if c == 2 else WHITE)
        xm = x + big_width(year, 3) + 6
        draw_text(cv, mon, xm, 36, 2, AMBER if c == 3 else WHITE)
        xd = xm + text_width(mon, 2) + 6
        draw_big(cv, day, xd, 36, 3, AMBER if c == 4 else WHITE)
        hh, mi = "%02d" % s["hh"], "%02d" % s["mi"]
        xt = CX - big_width(hh + ":" + mi, 3) // 2
        draw_big(cv, hh, xt, 57, 3, AMBER if c == 5 else WHITE)
        draw_big(cv, ":", xt + 24, 57, 3, GRAY)
        draw_big(cv, mi, xt + 30, 57, 3, AMBER if c == 6 else WHITE)
        ctext(cv, "F9 NEXT F10+ F11-", 77, 1, GRAY)
        return cv
    fg, sub, acc = WHITE, GRAY, ACCENT if not s["past"] else CYAN
    if s["flash"]:
        cv.rect(X0, 0, X1 - X0 + 1, H, ACCENT)
        fg = sub = acc = BLACK
    draw_text(cv, s["label"], L, 2, 1, acc)
    rtext(cv, "%d/%d" % (s["pos"], SLOTS), R, 2, 1, sub)
    sc = 6 if big_width(s["big"], 6) <= R - L else 5
    if s["line"]:
        draw_big(cv, s["big"], CX - big_width(s["big"], sc) // 2, 12, sc, fg)
        ctext(cv, s["unit"], 46, 1, acc)
        ctext(cv, s["line"], 57, 2, fg)
    else:
        draw_big(cv, s["big"], CX - big_width(s["big"], sc) // 2, 18, sc, fg)
        ctext(cv, s["unit"], 54, 1, acc)
    ctext(cv, "F9 SET  F10/11 NEXT" if s["hint"] else s["when"], 77, 1, sub)
    return cv

def previews():
    D = datetime.datetime
    a = App(lambda: D(2026, 12, 2, 14, 32), persist=False)
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F10"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    two = a.snapshot()
    b = App(lambda: D(2026, 12, 31, 16, 28), persist=False)
    b.hint_until = 0
    three = b.snapshot()
    return [("1_days.png", one), ("2_set.png", two), ("3_last_day.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t = [D(2026, 12, 2, 14, 32)]
    a = App(lambda: t[0], persist=False)
    a.armed = [False] * SLOTS                                  # never beep from the checks
    s = a.snapshot()
    check("default is next New Year", (s["label"], s["big"], s["unit"], s["line"]), ("NEW YEAR", "29", "DAYS", "09H 28M"))
    check("target text", s["when"], "01 JAN 2027 00:00")
    t[0] = D(2026, 12, 31, 16, 28); s = a.snapshot()
    check("last day", (s["big"], s["unit"]), ("07:32", "HOURS  MIN"))
    t[0] = D(2026, 12, 31, 23, 58, 30); s = a.snapshot()
    check("last hour", (s["big"], s["unit"]), ("01:30", "MIN  SEC"))
    t[0] = D(2027, 1, 1, 0, 0, 4); s = a.snapshot()
    check("just passed", (s["big"], s["unit"], s["past"], s["flash"]), ("00:04", "MIN  SEC AGO", True, True))
    t[0] = D(2027, 1, 3, 5, 0); s = a.snapshot()
    check("days ago", (s["big"], s["unit"]), ("2", "DAYS AGO"))
    a.on_key("F10")
    check("next slot", a.sel, 1)
    a.events[1] = [0, 2027, 1, 31, 9, 0]
    for _ in range(3): a.on_key("F9")                          # label, year, month
    a.on_key("F10")
    check("31 January + 1 month is clamped", a.events[1][1:4], [2027, 2, 28])
    a.on_key("F9"); a.on_key("F10")
    check("day wraps inside the month", a.events[1][3], 1)
    a.on_key("F9"); a.on_key("F11")
    check("hour wraps", a.events[1][4], 8)
    a.on_key("F9"); a.on_key("F11")
    check("minute steps by five", a.events[1][5], 55)
    a.on_key("F9")
    check("back to view", a.cursor, 0)
    a.on_key("F9"); a.edit_until = 0
    check("setting times out", a.snapshot()["cursor"], 0)
    check("valid()", [valid(x) for x in ([0, 2027, 2, 30, 0, 0], [99, 2027, 1, 1, 0, 0], [0, 2027, 1, 1, 0], "x",
                                          [0, 2027, 1, 1, 0, 0])], [False, False, False, False, True])
    for _, sn in previews():
        render(sn)
    print("countdown sim:", "ok" if ok else "FAILED")
    return ok
