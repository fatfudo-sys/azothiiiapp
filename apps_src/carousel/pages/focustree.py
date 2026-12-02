"""ROG AZOTH II focus tree.

Plant a tree and leave it alone: a focus session of 15, 25, 45 or 60 minutes grows a tree from a seed, stage by
stage. Give up and the sapling withers. Every finished tree joins today's row of the forest; the page counts the
trees of today and of all time. A session keeps running while the app is closed (it goes by the clock).
Keys (only these are swallowed, normal typing is untouched):
  F9 plant a tree (start the session)   F10 session length, before planting
  F11 give up the running session (press twice within 5 s)   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+T": "F10", "INS+DEL": "F11"}    # T: session time, DEL (twice): give up
LENGTHS = (15, 25, 45, 60)
ALERT_S, CONFIRM_S, LATE_S, ROW = 60, 5, 120, 8   # LATE_S: a session that ended longer ago finishes without a call

def local_day(t):
    try:
        return datetime.date.fromtimestamp(t).isoformat()
    except (OverflowError, OSError, ValueError):
        return "1970-01-01"

def clean(d):
    """Saved data -> (length, day, trees today, trees in all, start of the running session, its minutes or 0)."""
    d = d if isinstance(d, dict) else {}
    def count(v):
        return v if type(v) is int and 0 <= v < 10 ** 6 else 0
    mins = d["len"] if type(d.get("len")) is int and d["len"] in LENGTHS else 25
    run = d["run"] if type(d.get("run")) is int and d["run"] in LENGTHS else 0
    t0 = float(d["t0"]) if type(d.get("t0")) in (int, float) and 1 <= d["t0"] <= 1e11 else 0.0
    if not t0 or not run:
        run, t0 = 0, 0.0
    today = count(d.get("today"))
    return mins, d["day"] if isinstance(d.get("day"), str) else "", today, max(today, count(d.get("total"))), t0, run

class App:
    def __init__(self, now=time.time, mono=time.monotonic, day=local_day, persist=True, saved=None, sound=None):
        self.now, self.mono, self.day_of, self.persist, self.sound = now, mono, day, persist, sound
        d = {"len": 25, "day": "", "today": 0, "total": 0, "t0": 0.0, "run": 0}
        self.len, self.day, self.today, self.total, self.t0, self.run = clean(
            saved if saved is not None else load_settings(d) if persist else d)
        m = mono()
        self.show, self.show_until, self.alert_until = "", 0.0, 0.0    # "done" / "dead": the screen after a session
        self.lost, self.armed_until, self.hint_until = (0, 0), 0.0, m + 8
        self._tick()
    def start(self):
        if self.sound is None:
            self.sound = beep
    def stop(self): pass
    def state(self):
        return {"len": self.len, "day": self.day, "today": self.today, "total": self.total, "t0": float(self.t0),
                "run": self.run}
    def _save(self):
        if self.persist:
            save_settings(self.state())
    def _tick(self):
        t, m = self.now(), self.mono()
        day = self.day_of(t)
        if day != self.day:
            self.day, self.today = day, 0
            self._save()
        if self.run:
            if t < self.t0:                                    # the clock was set back: the session starts over
                self.t0 = t
            elif t >= self.t0 + self.run * 60:
                late = t - (self.t0 + self.run * 60)
                self.lost, self.run = (self.run, self.run), 0
                self.today, self.total = self.today + 1, self.total + 1
                if late < LATE_S:                              # finished just now: show it and ask for attention
                    self.show, self.show_until, self.alert_until = "done", m + ALERT_S, m + ALERT_S
                    if self.sound:
                        self.sound((660, 120), (880, 120), (1320, 260))
                self._save()
        if self.show == "done" and m >= self.show_until:
            self.show = ""
    def on_key(self, key):
        self._tick()
        t, m = self.now(), self.mono()
        armed, self.armed_until = m < self.armed_until, 0.0    # any key but the confirming F11 calls it off
        self.alert_until = 0.0
        if self.show:                                          # any key puts the finished or withered tree away
            self.show = ""
        elif self.run:
            if key == "F11":
                if armed:
                    self.lost, self.run = (int(t - self.t0) // 60, self.run), 0
                    self.show = "dead"
                else:
                    self.armed_until = m + CONFIRM_S
        elif key == "F9":
            self.run, self.t0 = self.len, t
        elif key == "F10":
            self.len = LENGTHS[(LENGTHS.index(self.len) + 1) % len(LENGTHS)]
        self.hint_until = m + 5
        self._save()
    def snapshot(self):
        self._tick()
        t, m = self.now(), self.mono()
        view = self.show or ("grow" if self.run else "idle")
        mins = self.run if self.run else self.lost[1] if self.show else self.len
        left = max(0, int(math.ceil(self.t0 + self.run * 60 - t))) if self.run else 0
        gone = self.run * 60 - left if self.run else 0         # whole seconds, so that the stages change on the dot
        return dict(view=view, mins=mins, left=left, pct=gone * 100 // (mins * 60),
                    stage=5 if view == "done" else min(4, gone * 5 // (mins * 60)),
                    at=self.lost[0] if self.show == "dead" else 0, today=self.today, total=self.total,
                    armed=m < self.armed_until, alert=view == "done" and m < self.alert_until, hint=m < self.hint_until)

def attention(s):
    """Inside the carousel: come to the front when a tree is fully grown, for at most a minute or until a key."""
    return bool(s.get("alert"))

ACCENT = SYS_GREEN
LEAF, LEAF2, BARK, SOIL = (48, 209, 88), (36, 150, 66), (150, 100, 60), (70, 50, 34)
DEADLEAF, DEADBARK = (150, 116, 60), (140, 122, 104)

def draw_tree(cv, cx, base, stage, dead=False):
    """The tree at one of six stages (0 seed .. 5 fully grown) standing on `base`; withered when dead."""
    bark, leaf, leaf2 = (DEADBARK, DEADLEAF, DEADLEAF) if dead else (BARK, LEAF, LEAF2)
    cv.rrect(cx - 17, base, 34, 3, 1.5, SOIL)
    if stage <= 0:
        cv.dot(cx, base - 1.5, 2.2, bark)
        return
    h = (0, 7, 14, 18, 22, 25)[stage]                          # trunk height
    r = (0, 0, 4.5, 7.5, 10.5, 12.5)[stage]                    # crown radius
    if dead:                                                   # a bent bare stem, a branch or two, leaves on the ground
        top = (cx + 4, base - h * 0.8)
        cv.polyline([(cx, base), (cx - 1, base - h * 0.45), top], 2.0 if stage > 2 else 1.5, bark)
        if stage > 1:
            cv.polyline([(cx - 1, base - h * 0.45), (cx - 6, base - h * 0.7)], 1.3, bark)
            cv.polyline([top, (cx + 9, top[1] - 3)], 1.3, bark)
        for dx in (-11, -5, 8, 13)[:stage + 1]:
            cv.dot(cx + dx, base - 1.2, 1.5, leaf)
        return
    if stage == 1:
        cv.polyline([(cx, base), (cx, base - h)], 1.5, leaf2)
        cv.dot(cx - 3, base - h - 1, 2.4, leaf); cv.dot(cx + 3, base - h - 2, 2.4, leaf)
        return
    w = (0, 0, 2, 4, 5, 6)[stage]
    cv.rrect(cx - w // 2, base - h, w, h + 1, 1.5, bark)
    cy = base - h - r * 0.45
    cv.dot(cx - r * 0.62, cy + r * 0.38, r * 0.72, leaf2); cv.dot(cx + r * 0.62, cy + r * 0.38, r * 0.72, leaf2)
    cv.dot(cx, cy, r, leaf)
    if stage >= 4:
        cv.dot(cx - r * 0.3, cy - r * 0.3, r * 0.42, (110, 232, 136))    # light on the crown
    if stage == 5:
        for dx, dy in ((-0.55, 0.35), (0.45, -0.1), (0.1, 0.6)):
            cv.dot(cx + r * dx, cy + r * dy, 1.6, SYS_RED)

def small_tree(cv, cx, base, on):
    cv.rect(cx - 1, base - 6, 2, 6, BARK if on else GRAY5)
    cv.dot(cx, base - 10, 5.0, LEAF if on else GRAY6)

def clock(secs):
    return "%d:%02d" % divmod(secs, 60)

def render(s):
    cv = Canvas()
    view = s["view"]
    if view == "done" and s["alert"]:                          # the finished tree, as an alert
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        csmooth(cv, "TREE GROWN", 8, 13, BLACK, 0.18)
        csmooth(cv, "%d MIN" % s["mins"], 29, 22, BLACK, 0.17)
        csmooth(cv, "TODAY %d   TOTAL %d" % (s["today"], s["total"]), 60, 7, BLACK, 0.17)
        csmooth(cv, "ANY KEY: OK", 73, 7, BLACK, 0.16)
        return cv
    header(cv, "FOCUS TREE", ACCENT, "%d MIN" % s["mins"])
    if view == "idle":
        n = min(s["today"], ROW)
        for i in range(ROW):                                   # today's row of the forest
            small_tree(cv, CX - 49 + i * 14, 36, i < n)
        cv.rrect(CX - 56, 36, 112, 2, 1, SOIL)
        for x, cap, v in ((X0 + 1, "TODAY", s["today"]), (X0 + 61, "ALL TREES", s["total"])):
            cv.rrect(x, 45, 57, 28, 5, GRAY6)
            csmooth(cv, cap, 48, 7, LABEL2, 0.15, x + 28)
            csmooth(cv, "%d" % v, 59, 10, ACCENT if v else GRAY2, 0.17, x + 28)
        if s["hint"]:
            footer(cv, "%s PLANT  %s TIME" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
        return cv
    dead = view == "dead"
    draw_tree(cv, 50, 68, 4 if dead and s["stage"] > 4 else s["stage"], dead)
    rx = 106
    if view == "grow":
        csmooth(cv, clock(s["left"]), 20, 15, LABEL, 0.17, rx)
        bar(cv, rx - 26, 42, 52, 5, s["pct"] / 100.0, ACCENT, tuple(v // 5 for v in ACCENT))
        csmooth(cv, "GROWING", 53, 7, LABEL2, 0.15, rx)
        if s["armed"]:
            footer(cv, "GIVE UP? %s AGAIN" % ins_label("F11", INS_KEYS), SYS_ORANGE)
        elif s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + " TWICE: GIVE UP")
        else:
            footer(cv, "STAY FOCUSED", GRAY2)
    elif dead:
        csmooth(cv, "WITHERED", 22, 9, SYS_ORANGE, 0.17, rx)
        csmooth(cv, "AFTER", 39, 7, LABEL2, 0.15, rx)
        csmooth(cv, "%d MIN" % s["at"], 50, 9, LABEL, 0.17, rx)
        footer(cv, "ANY KEY: NEW START")
    else:                                                      # finished, the alert already answered
        csmooth(cv, "GROWN", 22, 11, ACCENT, 0.17, rx)
        csmooth(cv, "TODAY", 41, 7, LABEL2, 0.15, rx)
        csmooth(cv, "%d" % s["today"], 51, 11, LABEL, 0.17, rx)
        footer(cv, "ANY KEY: OK")
    return cv

class Fake:
    """Clocks for previews and checks; days are cut at multiples of 86400 s."""
    def __init__(self, hour=9.0):
        self.t, self.m, self.beeps = 20789 * 86400 + hour * 3600, 500.0, []
    def go(self, secs):
        self.t += secs; self.m += secs
    def app(self, saved=None):
        return App(lambda: self.t, lambda: self.m, lambda t: "D%d" % (t // 86400), persist=False, saved=saved,
                   sound=lambda *x: self.beeps.append(x))

def previews():
    f = Fake(14.0)
    a = f.app({"len": 25, "day": "D20789", "today": 3, "total": 41, "t0": 0.0, "run": 0})
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F9"); f.go(16 * 60 + 36)
    two = a.snapshot()
    f.go(8 * 60 + 24)
    return [("1_forest.png", one), ("2_growing.png", two), ("3_grown.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = Fake(); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["view"], s["mins"], s["today"], s["total"], s["alert"], s["hint"]), ("idle", 25, 0, 0, False, True))
    seq = []
    for _ in range(4):
        a.on_key("F10"); seq.append(a.snapshot()["mins"])
    check("F10 cycles the length", seq, [45, 60, 15, 25])
    a.on_key("F11")
    check("F11 with nothing planted does nothing", a.snapshot()["view"], "idle")
    a.on_key("F9")
    s = a.snapshot()
    check("F9 plants: a seed", (s["view"], s["left"], s["stage"], s["pct"], clock(s["left"])), ("grow", 1500, 0, 0, "25:00"))
    a.on_key("F10"); a.on_key("F9")
    check("length and planting are locked while it grows", (a.len, a.snapshot()["left"]), (25, 1500))
    stages = []
    for _ in range(5):
        stages.append(a.snapshot()["stage"]); f.go(300)
    check("it grows through the stages", stages, [0, 1, 2, 3, 4])
    f.go(-1)
    s = a.snapshot()
    check("one second to go", (s["view"], s["left"], s["stage"], s["pct"], attention(s)), ("grow", 1, 4, 99, False))
    f.go(1)
    s = a.snapshot()
    check("grown: counted, and asking for attention", (s["view"], s["stage"], s["today"], s["total"], s["alert"], attention(s)),
          ("done", 5, 1, 1, True, True))
    check("with a sound", len(f.beeps), 1)
    f.go(ALERT_S - 1)
    check("attention lasts", attention(a.snapshot()), True)
    f.go(1)
    s = a.snapshot()
    check("but at most a minute, then back to the forest", (s["view"], s["alert"], s["today"]), ("idle", False, 1))
    a.on_key("F9"); f.go(1500)
    check("the next tree", a.snapshot()["alert"], True)
    a.on_key("F9")
    s = a.snapshot()
    check("any key answers it, and does nothing else", (s["view"], s["alert"], s["today"], a.run), ("idle", False, 2, 0))
    # giving up
    a.on_key("F10"); a.on_key("F9"); f.go(12 * 60 + 30); a.on_key("F11")
    s = a.snapshot()
    check("F11 asks first", (s["view"], s["armed"], s["mins"]), ("grow", True, 45))
    f.go(CONFIRM_S + 1); a.on_key("F11")
    check("the question times out, so this F11 only asks again", (a.snapshot()["view"], a.snapshot()["armed"]), ("grow", True))
    a.on_key("F9"); a.on_key("F11")
    check("another key calls it off", (a.snapshot()["view"], a.snapshot()["armed"]), ("grow", True))
    a.on_key("F11")
    s = a.snapshot()
    check("the second F11 kills the sapling: nothing counted",
          (s["view"], s["at"], s["today"], s["total"], attention(s), s["mins"]),
          ("dead", 12, 2, 2, False, 45))
    f.go(3600)
    check("the withered tree stays", a.snapshot()["view"], "dead")
    a.on_key("F9")
    check("until a key puts it away", (a.snapshot()["view"], a.run), ("idle", 0))
    # the clock and restarts
    a.on_key("F9"); f.go(600)
    st = json.loads(json.dumps(a.state()))
    f.go(300); b = f.app(st)
    s = b.snapshot()
    check("a restart keeps the session", (s["view"], s["left"], s["mins"], s["today"]), ("grow", 1800, 45, 2))
    f.go(1800 + 30)
    s = b.snapshot()
    check("it finishes on time", (s["view"], s["today"], s["alert"]), ("done", 3, True))
    f.go(-30); c = f.app(st); f.go(86400)
    s = c.snapshot()
    check("ended while the PC was off: counted, no call, and the day starts at zero",
          (s["view"], s["today"], s["total"], s["alert"]),
          ("idle", 0, 3, False))
    g = Fake(); d = g.app(st); d.on_key("F9"); g.go(100); g.t -= 7200
    s = d.snapshot()
    check("the clock set back: the session starts over, never a negative time", (s["view"], s["left"], s["pct"]),
          ("grow", 2700, 0))
    f = Fake(23.9); a = f.app({"len": 15, "day": "D20789", "today": 4, "total": 9, "t0": 0.0, "run": 0})
    a.on_key("F9"); f.go(900)
    s = a.snapshot()
    check("a tree finished after midnight belongs to the new day", (s["view"], s["today"], s["total"]), ("done", 1, 10))
    base = (25, "", 0, 0, 0.0, 0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"len": 20, "day": 3, "today": -1, "total": "x", "t0": "y", "run": 25},
                              {"len": True, "run": 33, "t0": 5.0, "today": 2.5, "total": float("nan")})], [base] * 5)
    check("a good save is kept; the total is never below today",
          clean({"len": 60, "day": "D1", "today": 5, "total": 2, "t0": 1e9, "run": 15}), (60, "D1", 5, 5, 1e9, 15))
    check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
    e = App(persist=False)
    check("without arguments", (e.snapshot()["view"], attention(e.snapshot())), ("idle", False))
    render(e.snapshot())
    for view in ("idle", "grow", "done", "dead"):
        for stage in range(6):
            for extra in (dict(), dict(hint=True), dict(armed=True), dict(alert=view == "done"), dict(today=99, total=99999)):
                render(dict(s, view=view, stage=stage, left=754, pct=20 * stage, at=7, **extra))
    for _, sn in previews():
        render(sn)
    print("focustree sim:", "ok" if ok else "FAILED")
    return ok
