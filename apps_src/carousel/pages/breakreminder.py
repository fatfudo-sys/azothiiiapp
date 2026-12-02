"""ROG AZOTH II break reminder.

Counts the time you are active at the PC and, after 50 minutes of it, fills the screen with TAKE A BREAK and a
five-minute countdown. With the work length set to 20 minutes it is the 20-20-20 eye rule instead: every 20 minutes
look at something far away for 20 seconds. A ring shows how close the next break is; breaks taken today are counted.
Three minutes (or a whole break length) without any input count as a break you took by yourself: the ring starts again.
Keys (only these are swallowed, normal typing is untouched):
  F9 start the break now / skip the break that is running   F10 work length 20/25/30/45/50/60 min
  F11 snooze the break for 5 minutes   F12 quit
"Active" comes from Windows (GetLastInputInfo: time since the last key or mouse input). Where that cannot be read
the page goes by the key presses it sees (it only notes THAT a key was pressed, never which one), else it counts
all the time. `break_min` (1-30, default 5) can be changed in the save file.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+T": "F10", "INS+L": "F11"}      # T: work time, L: later (snooze)
WORKS = (20, 25, 30, 45, 50, 60)
SNOOZE_S, ALERT_S = 300, 60    # F11 puts the break off this long; the page asks for attention at most this long
ACTIVE_S, AWAY_S, GAP_S = 60, 180, 30   # input within 60 s = active; 180 s without = away; a longer tick = PC slept
SEEN = [0]                     # key presses seen by the hook: a count only, written there and read by the app

def watch_key(vk):
    SEEN[0] += 1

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

def day_of(t):
    try:
        return datetime.date.fromtimestamp(t).isoformat()
    except (OverflowError, OSError, ValueError):
        return "1970-01-01"

def break_secs(work, break_min):
    """The 20-minute setting is the 20-20-20 eye rule: a 20-second look into the distance."""
    return 20 if work == 20 else break_min * 60

def clean(d):
    """Saved data -> (work minutes, break minutes, day, breaks today, active seconds so far, when that was saved)."""
    d = d if isinstance(d, dict) else {}
    def num(v, lo, hi):
        return type(v) in (int, float) and lo <= v <= hi           # not a number (NaN) fails every comparison
    work = d.get("work") if d.get("work") in WORKS and type(d.get("work")) is int else 50
    brk = d["break_min"] if type(d.get("break_min")) is int and 1 <= d["break_min"] <= 30 else 5
    day = d["day"] if isinstance(d.get("day"), str) else ""
    n = d["breaks"] if type(d.get("breaks")) is int and 0 <= d["breaks"] < 1000 else 0
    acc = float(d["acc"]) if num(d.get("acc"), 0, work * 60) else 0.0
    return work, brk, day, n, acc, float(d["at"]) if num(d.get("at"), 1, 1e11) else 0.0

class App:
    def __init__(self, now=time.time, mono=time.monotonic, idle=None, keys=None, day=day_of, persist=True, saved=None,
                 sound=None):
        self.now, self.mono, self.day, self.persist = now, mono, day, persist
        self.idle, self.keys = idle or Idle().seconds, keys or (lambda: SEEN[0])
        self.sound = sound                                     # set in start(): previews and checks stay silent
        d = {"work": 50, "break_min": 5, "day": "", "breaks": 0, "acc": 0.0, "at": 0.0}
        self.work, self.break_min, self.today, self.breaks, self.acc, at = clean(
            saved if saved is not None else load_settings(d) if persist else d)
        t, m = now(), mono()
        if not 0 <= t - at < AWAY_S:                           # saved long ago: that pause was a break
            self.acc = 0.0
        self.mode, self.break_end, self.alert_until = "work", 0.0, 0.0
        self.last, self.saved_at, self.seen_n, self.key_at, self.away = m, m, self.keys(), None, False
        self.hint_until = m + 8
        self._tick()
    def start(self):
        if self.sound is None:
            self.sound = beep
    def stop(self):
        self._save()
    def state(self):
        return {"work": self.work, "break_min": self.break_min, "day": self.today, "breaks": self.breaks,
                "acc": round(self.acc, 1), "at": float(self.now())}
    def _save(self):
        self.saved_at = self.mono()
        if self.persist:
            save_settings(self.state())
    def _beep(self, *tones):
        if self.sound:
            self.sound(*tones)
    def _idle(self, m):
        """Seconds without input: from Windows, else from the key presses seen, else 0 (always active)."""
        n = self.keys()
        if n != self.seen_n:
            self.seen_n, self.key_at = n, m
        try:
            v = self.idle()
        except Exception:
            v = None
        if v is None:
            v = m - self.key_at if self.key_at is not None else 0.0
        return max(0.0, v)
    def _begin(self, m):
        secs = break_secs(self.work, self.break_min)
        self.mode, self.break_end, self.alert_until = "break", m + secs, m + min(ALERT_S, secs)
        self._beep((660, 150), (880, 250))
    def _tick(self):
        m = self.mono()
        dt, self.last = m - self.last, m
        idle = self._idle(m)
        self.away = idle >= ACTIVE_S
        today = self.day(self.now())
        if today != self.today:
            self.today, self.breaks = today, 0
            self._save()
        if self.mode == "work":
            rest = max(AWAY_S, break_secs(self.work, self.break_min))
            if not 0 <= dt <= GAP_S:                           # the PC slept, or the clock jumped
                idle = max(idle, dt)
            elif not self.away:
                self.acc += dt
            if idle >= rest and self.acc:                      # away long enough: that was a break of your own
                self.acc = 0.0
                self._save()
            if self.acc >= self.work * 60:
                self._begin(m)
        elif m >= self.break_end:                              # the break is over: count it, start the next stretch
            self.mode, self.acc, self.breaks = "work", 0.0, self.breaks + 1
            self._beep((880, 150), (660, 250))
            self._save()
        if m - self.saved_at >= 60:
            self._save()
    def on_key(self, key):
        self._tick()
        m = self.mono()
        self.alert_until = 0.0                                 # any key answers the reminder
        if self.mode == "break":
            if key == "F9":                                    # skipped: it does not count as a break
                self.mode, self.acc = "work", 0.0
            elif key == "F11":
                self.mode, self.acc = "work", max(0.0, self.work * 60.0 - SNOOZE_S)
        elif key == "F9":
            self._begin(m)
            self.alert_until = 0.0                             # asked for: no need to call for attention
        elif key == "F10":
            self.work = WORKS[(WORKS.index(self.work) + 1) % len(WORKS)]
            self.acc = min(self.acc, self.work * 60.0 - 60)    # a shorter length never fires at once
        self.hint_until = m + 5
        self._save()
    def snapshot(self):
        self._tick()
        m = self.mono()
        total, on = self.work * 60.0, self.mode == "break"
        left = max(0.0, self.break_end - m) if on else max(0.0, total - self.acc)
        return dict(mode=self.mode, work=self.work, brk=break_secs(self.work, self.break_min),
                    left=int(math.ceil(left)) if on else int(math.ceil(left / 60.0)),
                    pct=0 if on else int(100 * self.acc / total), breaks=self.breaks, away=self.away and not on,
                    alert=on and m < self.alert_until, hint=m < self.hint_until)

def attention(s):
    """Inside the carousel: come to the front when a break is due, for at most a minute or until a key answers."""
    return bool(s.get("alert"))

ACCENT = SYS_TEAL

def brk_text(secs):
    return "%d S" % secs if secs < 60 else "%d MIN" % (secs // 60)

def render(s):
    cv = Canvas()
    eyes = s["work"] == 20
    if s["mode"] == "break":
        ink = BLACK if s["alert"] else ACCENT
        if s["alert"]:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        title = "LOOK FAR AWAY" if eyes else "TAKE A BREAK"
        csmooth(cv, title, 7, fit_size(title, 108, (13, 12, 11, 10), 0.18), ink, 0.18)
        left = s["left"]
        csmooth(cv, "%d" % left if s["brk"] < 60 else "%d:%02d" % divmod(left, 60), 26, 28, ink if s["alert"] else LABEL,
                0.16)
        csmooth(cv, "RELAX YOUR EYES" if eyes else "STAND UP AND STRETCH", 60, 7, ink if s["alert"] else LABEL2, 0.16)
        keys = "%s SKIP  %s LATER" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
        csmooth(cv, keys, 73, 7, ink if s["alert"] else GRAY1, 0.16)
        return cv
    header(cv, "BREAK", ACCENT, "20-20-20" if eyes else "%d MIN" % s["work"])
    cx, cy = 51, 43
    cv.ring(cx, cy, 25, 5, tuple(v // 5 for v in ACCENT))
    cv.ring(cx, cy, 25, 5, GRAY2 if s["away"] else ACCENT, s["pct"] / 100.0)
    csmooth(cv, "%d" % s["left"], cy - 11, 16, GRAY1 if s["away"] else LABEL, 0.17, cx)
    csmooth(cv, "MIN", cy + 9, 7, LABEL2, 0.16, cx)
    rx = 110
    csmooth(cv, "BREAKS", 17, 7, LABEL2, 0.16, rx)
    csmooth(cv, "%d" % s["breaks"], 28, 18, ACCENT if s["breaks"] else GRAY2, 0.17, rx)
    csmooth(cv, "TODAY", 50, 7, LABEL2, 0.16, rx)
    csmooth(cv, "AWAY" if s["away"] else "ACTIVE", 63, 7, GRAY2 if s["away"] else SYS_GREEN, 0.16, rx)
    if s["hint"]:
        footer(cv, "%s BREAK  %s TIME" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    else:
        footer(cv, "THEN LOOK AWAY 20 S" if eyes else "THEN A %s BREAK" % brk_text(s["brk"]), GRAY2)
    return cv

class Fake:
    """Clocks, idle time and key counter for previews and checks; days are cut at multiples of 86400 s."""
    def __init__(self, hour=9.0):
        self.t, self.m, self.idle, self.n, self.beeps = 20789 * 86400 + hour * 3600, 500.0, 0.0, 0, []
    def go(self, secs, step=10.0):
        """Let time pass in steps, as the page's once-a-second snapshot would, and return the app's last snapshot."""
        while secs > 1e-9:
            d = min(step, secs)
            self.t += d; self.m += d; secs -= d
            if self.a:
                self.s = self.a.snapshot()
        return self.s
    a = s = None
    def app(self, saved=None, idle=True):
        self.a = App(lambda: self.t, lambda: self.m, (lambda: self.idle) if idle else (lambda: None), lambda: self.n,
                     lambda t: "D%d" % (t // 86400), persist=False, saved=saved, sound=lambda *x: self.beeps.append(x))
        self.s = self.a.snapshot()
        return self.a

def previews():
    f = Fake(14.0)
    a = f.app({"work": 50, "break_min": 5, "day": "D20789", "breaks": 3, "acc": 1620.0, "at": f.t})
    a.hint_until = 0
    one = a.snapshot()
    f.go(23 * 60 + 28)                                         # the 50 minutes are up; 28 s into the break
    two = f.s
    g = Fake(16.0)
    b = g.app({"work": 20, "break_min": 5, "day": "D20789", "breaks": 7, "acc": 1195.0, "at": g.t})
    g.go(8); b.on_key("F10")                                   # 20-20-20: a key answered it, so the dark version
    return [("1_working.png", one), ("2_break_due.png", two), ("3_eye_rule.png", g.go(1, 1))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = Fake(); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["mode"], s["work"], s["brk"], s["left"], s["pct"], s["breaks"], s["alert"], s["hint"]),
          ("work", 50, 300, 50, 0, 0, False, True))
    s = f.go(600)
    check("ten active minutes", (s["left"], s["pct"], s["away"], s["hint"]), (40, 20, False, False))
    f.idle = 90.0
    s = f.go(120)
    check("no input for over a minute: the count stands still", (s["left"], s["away"]), (40, True))
    f.idle = 0.0
    s = f.go(39 * 60 + 50)
    check("just before the break", (s["mode"], s["left"], attention(s)), ("work", 1, False))
    s = f.go(10)
    check("50 active minutes: break due, asking for attention", (s["mode"], s["left"], s["alert"], attention(s)),
          ("break", 300, True, True))
    check("with a sound", f.beeps, [((660, 150), (880, 250))])
    s = f.go(59)
    check("attention lasts", (s["alert"], s["left"]), (True, 241))
    s = f.go(2)
    check("but at most a minute", (s["alert"], s["mode"]), (False, "break"))
    s = f.go(238)
    check("the last second of the break", (s["mode"], s["left"], s["breaks"]), ("break", 1, 0))
    s = f.go(1)
    check("break over: counted, the ring starts again", (s["mode"], s["breaks"], s["left"], s["pct"]), ("work", 1, 50, 0))
    check("and a second sound", len(f.beeps), 2)
    # keys
    a.on_key("F9")
    s = a.snapshot()
    check("F9 starts a break now, without calling for attention", (s["mode"], s["left"], s["alert"]), ("break", 300, False))
    a.on_key("F9")
    s = a.snapshot()
    check("F9 again skips it: not counted", (s["mode"], s["breaks"], s["left"]), ("work", 1, 50))
    s = f.go(3000)
    check("due again", (s["mode"], s["alert"]), ("break", True))
    a.on_key("F10")
    s = a.snapshot()
    check("any key answers the reminder, the break goes on", (s["mode"], s["alert"], s["work"]), ("break", False, 50))
    a.on_key("F11")
    s = a.snapshot()
    check("F11 snoozes for five minutes", (s["mode"], s["left"], s["pct"]), ("work", 5, 90))
    s = f.go(SNOOZE_S)
    check("then it is back", (s["mode"], s["alert"]), ("break", True))
    s = f.go(300)
    check("taken this time", (s["mode"], s["breaks"]), ("work", 2))
    # work length and the eye rule
    seq = []
    for _ in range(6):
        a.on_key("F10"); seq.append((a.work, a.snapshot()["brk"]))
    check("F10 cycles the work length; 20 means a 20 s break",
          seq, [(60, 300), (20, 20), (25, 300), (30, 300), (45, 300), (50, 300)])
    f.go(40 * 60); a.on_key("F10"); a.on_key("F10")            # 40 minutes in, then down to 20
    s = a.snapshot()
    check("a shorter length leaves a minute, it does not fire at once", (s["work"], s["mode"], s["left"]), (20, "work", 1))
    s = f.go(60)
    check("20-20-20: a 20 second break", (s["mode"], s["left"], s["alert"]), ("break", 20, True))
    s = f.go(19)
    check("attention for the whole short break", (s["alert"], s["left"]), (True, 1))
    s = f.go(1)
    check("and done", (s["mode"], s["breaks"], s["alert"]), ("work", 3, False))
    # a break of your own, sleep, midnight
    f.go(600); f.idle = 170.0
    s = f.go(10)
    check("away, but not yet for three minutes", (s["left"], s["away"]), (10, True))
    f.idle = 181.0
    s = f.go(10)
    check("three minutes without input: the ring starts again, nothing counted", (s["left"], s["pct"], s["breaks"]), (20, 0, 3))
    f.idle = 0.0
    f.go(300); f.t += 3600; f.m += 3600
    s = a.snapshot()
    check("the PC slept for an hour: that was a break too", (s["left"], s["mode"]), (20, "work"))
    f.go(300); f.t += 20; f.m += 20
    check("a short stall is neither work nor a break", a.snapshot()["left"], 15)
    f.idle = 1000.0
    f.go(86400 - 4000, 600)
    check("a new day starts the count of breaks again", (a.snapshot()["breaks"], a.today), (0, "D20790"))
    # no idle reading: go by the keys seen, and with no keys at all count everything
    f = Fake(); a = f.app(idle=False)
    s = f.go(300)
    check("nothing to go by: all time counts", (s["left"], s["away"]), (45, False))
    f.n += 1
    s = f.go(50)
    check("a key was seen: still active", (s["left"], s["away"]), (45, False))
    s = f.go(100)
    check("then no key for over a minute: away", (s["left"], s["away"]), (44, True))
    watch_key(0x41)
    check("the hook only counts", SEEN[0] > 0, True)
    def boom():
        raise OSError("no reading")
    b = App(lambda: f.t, lambda: f.m, boom, lambda: 0, persist=False)
    check("a failing idle reader is survived", b.snapshot()["mode"], "work")
    # save data
    f = Fake(); a = f.app(); f.go(900); a.on_key("F10")
    st = json.loads(json.dumps(a.state()))
    check("saved state", (st["work"], st["acc"], st["breaks"], st["day"]), (60, 900.0, 0, "D20789"))
    f.go(100, 100); a2 = f.app(st)
    check("a quick restart keeps the active time", a2.snapshot()["left"], 45)
    f.t += 1000; a3 = f.app(st)
    check("a restart after a long pause starts again", a3.snapshot()["left"], 60)
    base = (50, 5, "", 0, 0.0, 0.0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"work": 33, "break_min": 0, "day": 5, "breaks": -1, "acc": "x", "at": None},
                              {"work": True, "break_min": 99, "acc": float("nan"), "at": float("inf")})], [base] * 5)
    check("a good save is kept", clean({"work": 25, "break_min": 10, "day": "D1", "breaks": 4, "acc": 61.5, "at": 9.0}),
          (25, 10, "D1", 4, 61.5, 9.0))
    check("break lengths", (break_secs(20, 5), break_secs(50, 5), break_secs(25, 10), brk_text(20), brk_text(600)),
          (20, 300, 600, "20 S", "10 MIN"))
    check("idle time away from Windows", Idle().seconds() if os.name != "nt" else None, None)
    check("day names", day_of(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
    d = App(persist=False)
    check("without arguments", (d.snapshot()["mode"], attention(d.snapshot())), ("work", False))
    render(d.snapshot())
    for sn in (s, dict(s, away=True), dict(s, hint=True), dict(s, work=20, brk=20, hint=False), dict(s, breaks=12, left=60)):
        render(sn)
    for alert in (True, False):
        render(dict(s, mode="break", left=300, alert=alert))
        render(dict(s, mode="break", work=20, brk=20, left=7, alert=alert))
    for _, sn in previews():
        render(sn)
    print("breakreminder sim:", "ok" if ok else "FAILED")
    return ok
