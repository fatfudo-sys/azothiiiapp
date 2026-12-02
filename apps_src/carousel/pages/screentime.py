"""ROG AZOTH II screen time.

How long you have been at this PC today: the time counts while there was keyboard or mouse input within the last
five minutes. Shows today's hours and minutes, when you started today, the daily average, and a bar chart of the
last seven days.
Keys (only these are swallowed, normal typing is untouched):
  F9 today / week   F12 quit
"Active" comes from Windows (GetLastInputInfo: time since the last input); where that cannot be read, all the time
the page runs counts. Only minutes per day are stored (eight days), nothing about what you did.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9"}
REPEAT = ()
IDLE_S, GAP_S, KEEP = 300, 30, 8        # active = input within 5 min; a longer tick = the PC slept; days kept

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]

class Idle:
    """Seconds since the last keyboard or mouse input anywhere in Windows; None where that cannot be read."""
    def __init__(self):
        self.u = self.k = None
        self.tried = False
    def _load(self):
        self.tried = True
        if os.name != "nt":
            return
        try:
            u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
            u.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
            u.GetLastInputInfo.restype = ctypes.c_int
            k.GetTickCount.argtypes = []
            k.GetTickCount.restype = ctypes.c_uint32
            self.u, self.k = u, k
        except Exception:
            pass
    def seconds(self):
        if not self.tried:
            self._load()
        if not self.u:
            return None
        try:
            info = LASTINPUTINFO()
            info.cbSize = ctypes.sizeof(info)
            if not self.u.GetLastInputInfo(ctypes.byref(info)):
                return None
            return ((self.k.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0    # both wrap after 49.7 days
        except Exception:
            return None

def local(t):
    """(day as YYYY-MM-DD, minute of the day) of a wall-clock time."""
    try:
        d = datetime.datetime.fromtimestamp(t)
        return d.date().isoformat(), d.hour * 60 + d.minute
    except (OverflowError, OSError, ValueError):
        return "1970-01-01", 0

def is_day(s):
    try:
        return isinstance(s, str) and datetime.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False

def clean(d):
    """Saved data -> ({day: seconds}, day of `first`, first active minute of that day or -1, view)."""
    d = d if isinstance(d, dict) else {}
    days = {}
    if isinstance(d.get("days"), dict):
        for k, v in d["days"].items():
            if is_day(k) and type(v) in (int, float) and 0 <= v <= 90000:
                days[k] = float(v)
    first = d["first"] if type(d.get("first")) is int and 0 <= d["first"] < 1440 else -1
    day = d["day"] if is_day(d.get("day")) else ""
    return days, day, first if day else -1, 1 if d.get("view") == 1 else 0

def week(days, today):
    """[(weekday letter, seconds)] for the seven days ending today, oldest first."""
    d0 = datetime.date.fromisoformat(today)
    out = []
    for back in range(6, -1, -1):
        d = d0 - datetime.timedelta(days=back)
        out.append(("MTWTFSS"[d.weekday()], days.get(d.isoformat(), 0.0)))
    return out

class App:
    def __init__(self, now=time.time, mono=time.monotonic, idle=None, local=local, persist=True, saved=None):
        self.now, self.mono, self.local, self.persist = now, mono, local, persist
        self.idle = idle or Idle().seconds
        d = {"days": {}, "day": "", "first": -1, "view": 0}
        self.days, self.day, self.first, self.view = clean(saved if saved is not None else load_settings(d) if persist else d)
        m = mono()
        self.last, self.saved_at, self.active, self.hint_until = m, m, False, m + 8
        self._tick()
    def start(self): pass
    def stop(self):
        self._save()
    def state(self):
        return {"days": {k: int(v) for k, v in self.days.items()}, "day": self.day, "first": self.first, "view": self.view}
    def _save(self):
        self.saved_at = self.mono()
        if self.persist:
            save_settings(self.state())
    def _tick(self):
        m = self.mono()
        dt, self.last = m - self.last, m
        day, minute = self.local(self.now())
        if not is_day(day):
            return
        if day != self.day:                                    # a new day (or the first run): keep the last eight
            self.day, self.first = day, -1
            lo = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP - 1)).isoformat()
            self.days = {k: v for k, v in self.days.items() if lo <= k <= day}
            self._save()
        try:
            idle = self.idle()
        except Exception:
            idle = None
        self.active = idle is None or idle < IDLE_S            # no reading: count all the time
        if self.active:
            if self.first < 0:
                self.first = minute
                self._save()
            if 0 <= dt <= GAP_S:                               # a longer step means the PC slept: not screen time
                self.days[day] = self.days.get(day, 0.0) + dt
        if m - self.saved_at >= 60:
            self._save()
    def on_key(self, key):
        self._tick()
        if key == "F9":
            self.view = 1 - self.view
        self.hint_until = self.mono() + 5
        self._save()
    def snapshot(self):
        self._tick()
        wk = [(c, int(v) // 60) for c, v in week(self.days, self.day)] if self.day else [("-", 0)] * 7
        used = [v for _, v in wk if v > 0]
        return dict(view=self.view, mins=wk[-1][1], week=wk, avg=sum(used) // len(used) if used else 0,
                    total=sum(used), first="%02d:%02d" % divmod(self.first, 60) if self.first >= 0 else "--:--",
                    active=self.active, hint=self.mono() < self.hint_until)

ACCENT = SYS_PURPLE

def hm(mins):
    return "%d:%02d" % divmod(mins, 60)

def card(cv, x, w, caption, value, colour=LABEL):
    cv.rrect(x, 49, w, 24, 5, GRAY6)
    csmooth(cv, caption, 52, 7, LABEL2, 0.15, x + w // 2)
    csmooth(cv, value, 62, 8, colour, 0.17, x + w // 2)

def render(s):
    cv = Canvas()
    on = s["active"]
    if s["view"] == 0:
        header(cv, "SCREEN TIME", ACCENT, "ACTIVE" if on else "IDLE", SYS_GREEN if on else GRAY2)
        csmooth(cv, hm(s["mins"]), 15, 28, LABEL if on else GRAY1, 0.16)
        card(cv, X0 + 1, 57, "FIRST", s["first"])
        card(cv, X0 + 61, 57, "AVERAGE", hm(s["avg"]) if s["avg"] else "-:--")
        footer(cv, ins_label("F9") + " WEEK" if s["hint"] else "HOURS AT THE PC TODAY", GRAY1 if s["hint"] else GRAY2)
        return cv
    header(cv, "SCREEN TIME", ACCENT, "7 DAYS")
    draw_smooth(cv, "AVG " + hm(s["avg"]), L, 14, 8, LABEL, 0.16)
    rsmooth(cv, "SUM " + hm(s["total"]), R, 14, 8, LABEL2, 0.15)
    top = max([v for _, v in s["week"]] + [60])                # an empty week still has a scale
    y0, y1, x = 26, 64, CX - 54
    for i, (c, v) in enumerate(s["week"]):
        bx = x + i * 16
        cv.rrect(bx, y0, 12, y1 - y0, 3, GRAY6)
        if v > 0:
            h = max(4, int((y1 - y0) * v / float(top) + 0.5))
            cv.rrect(bx, y1 - h, 12, h, 3, ACCENT if i == 6 else GRAY2)
        csmooth(cv, c, 67, 7, LABEL if i == 6 else LABEL2, 0.16, bx + 6)
    if s["hint"]:
        footer(cv, ins_label("F9") + " TODAY")
    return cv

class Fake:
    """Clocks and idle time for previews and checks; days are cut in UTC so that the checks do not depend on the zone."""
    def __init__(self, hour=9.0, day=20789):                   # day 20789 = 2026-12-02, a Wednesday
        self.t, self.m, self.idle, self.a = day * 86400 + hour * 3600, 500.0, 0.0, None
    def local(self, t):
        d = datetime.date.fromordinal(719163 + int(t // 86400))
        return d.isoformat(), int(t % 86400) // 60
    def go(self, secs, step=20.0):
        """Let time pass in steps, as the page's once-a-second snapshot would."""
        while secs > 1e-9:
            d = min(step, secs)
            self.t += d; self.m += d; secs -= d
            self.a.snapshot()
        return self.a.snapshot()
    def app(self, saved=None, idle=True):
        self.a = App(lambda: self.t, lambda: self.m, (lambda: self.idle) if idle else (lambda: None), self.local,
                     persist=False, saved=saved)
        return self.a

SAMPLE = {"2026-11-26": 19560, "2026-11-27": 25380, "2026-11-28": 7440, "2026-11-29": 3120, "2026-11-30": 28260,
          "2026-12-01": 22500, "2026-12-02": 16620}

def previews():
    f = Fake(15.6)
    a = f.app({"days": dict(SAMPLE), "day": "2026-12-02", "first": 8 * 60 + 42, "view": 0})
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F9")
    two = a.snapshot()
    g = Fake(7.1)                                              # a fresh install, first minutes of the day
    b = g.app()
    b.hint_until = 0
    g.go(125)
    return [("1_today.png", one), ("2_week.png", two), ("3_first_day.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = Fake(8.5); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["view"], s["mins"], s["first"], s["avg"], s["active"], s["hint"], len(s["week"])),
          (0, 0, "08:30", 0, True, True, 7))
    s = f.go(3600)
    check("an active hour", (s["mins"], hm(s["mins"]), s["avg"], s["total"], s["hint"]), (60, "1:00", 60, 60, False))
    f.idle = 299.0
    s = f.go(60)
    check("input within five minutes still counts", (s["mins"], s["active"]), (61, True))
    f.idle = 300.0
    s = f.go(1800)
    check("no input for five minutes: the clock stops", (s["mins"], s["active"]), (61, False))
    f.idle = 0.0
    s = f.go(600)
    check("and goes on with the next input", (s["mins"], s["active"], s["first"]), (71, True, "08:30"))
    f.t += 7200; f.m += 7200
    check("the PC slept: not counted", a.snapshot()["mins"], 71)
    a.on_key("F9")
    check("F9 shows the week", (a.snapshot()["view"], a.snapshot()["hint"]), (1, True))
    a.on_key("F10")
    check("other keys change nothing", a.snapshot()["view"], 1)
    a.on_key("F9")
    check("F9 again: today", a.snapshot()["view"], 0)
    # midnight
    f = Fake(23.5); a = f.app(); f.idle = 0.0
    f.go(1800 - 20)
    check("before midnight", (a.snapshot()["mins"], a.day), (29, "2026-12-02"))
    s = f.go(20 + 900)
    check("after midnight today starts again", (s["mins"], a.day, s["first"]), (15, "2026-12-03", "00:00"))
    check("yesterday is kept in the week", ([v for _, v in s["week"]][-2:], s["week"][-1][0], s["week"][-2][0]),
          ([29, 15], "T", "W"))
    check("the average is over the days with data", (s["avg"], s["total"]), (22, 44))
    f.idle = 9999.0
    s = f.go(3 * 86400, 600)
    check("idle days: nothing today, no first time", (s["mins"], s["first"], a.day, s["avg"]), (0, "--:--", "2026-12-06", 22))
    f.idle = 0.0
    s = f.go(60)
    check("first activity of the new day", (s["first"], s["mins"]), ("00:15", 1))
    f.go(6 * 86400, 600)
    check("only eight days are kept", (len(a.days) <= KEEP, "2026-12-02" in a.days, "2026-12-03" in a.days),
          (True, False, False))
    # no reading: always active
    f = Fake(10.0); a = f.app(idle=False)
    check("no idle reading: all the time counts", (f.go(1200)["mins"], a.active), (20, True))
    def boom():
        raise OSError("no reading")
    b = App(lambda: f.t, lambda: f.m, boom, f.local, persist=False)
    check("a failing reader counts as active", b.snapshot()["active"], True)
    # save data
    st = json.loads(json.dumps(a.state()))
    check("saved state", st, {"days": {"2026-12-02": 1200}, "day": "2026-12-02", "first": 600, "view": 0})
    f.go(300); c = f.app(st)
    s = f.go(600)
    check("a restart goes on from the saved time", (s["mins"], s["first"]), (30, "10:00"))
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"days": [1], "day": 7, "first": "x", "view": 5},
                              {"days": {"yesterday": 5, "2026-13-40": 9, "2026-12-01": -3, "2026-12-02": "x"},
                               "day": "2026-2-3", "first": 100})], [({}, "", -1, 0)] * 5)
    check("a good save is kept", clean({"days": {"2026-12-01": 3600}, "day": "2026-12-02", "first": 61, "view": 1}),
          ({"2026-12-01": 3600.0}, "2026-12-02", 61, 1))
    check("week of a day", week({"2026-12-02": 60.0, "2026-11-26": 120.0, "2026-11-25": 999.0}, "2026-12-02"),
          [("T", 120.0), ("F", 0.0), ("S", 0.0), ("S", 0.0), ("M", 0.0), ("T", 0.0), ("W", 60.0)])
    check("local day and minute", local(time.mktime((2026, 12, 2, 15, 30, 0, 0, 0, -1))), ("2026-12-02", 930))
    check("idle time away from Windows", Idle().seconds() if os.name != "nt" else None, None)
    check("day names", (is_day("2026-12-02"), is_day("2026-12-2"), is_day(None), is_day("x")), (True, False, False, False))
    d = App(persist=False)
    check("without arguments", d.snapshot()["view"], 0)
    render(d.snapshot())
    for view in (0, 1):
        for sn in (s, dict(s, active=False), dict(s, hint=True), dict(s, mins=0, avg=0, total=0, week=[("-", 0)] * 7),
                   dict(s, mins=1439, avg=1439, total=7 * 1439, week=[("M", 1439)] * 7)):
            render(dict(sn, view=view))
    for _, sn in previews():
        render(sn)
    print("screentime sim:", "ok" if ok else "FAILED")
    return ok
