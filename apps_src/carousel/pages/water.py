"""ROG AZOTH II water reminder.

Counts the glasses of water you drank today against a goal (8 at first, 4 to 12): a big "5/8", a row of
glasses and how long ago the last one was. When more than the chosen number of minutes have passed since the
last glass (or since the page was first used that day) and the goal is not reached, it beeps once and asks for
attention for 20 seconds. No reminders between 22:00 and 07:00; the count starts again each day.
Keys (only these are swallowed, normal typing is untouched):
  F9 one more glass   F10 undo one (with no glass today: change the goal)
  F11 reminder after 30 / 45 / 60 / 90 / 120 minutes, or OFF   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS+2": "F10", "INS+BACKSPACE": "F10", "INS+3": "F11", "INS+ENTER": "F11"}   # on its own
STEPS = (0, 30, 45, 60, 90, 120)               # minutes without a glass before the reminder; 0 = off
GOAL_MIN, GOAL_MAX, TOP = 4, 12, 99
QUIET_END, QUIET_START = 7 * 3600, 22 * 3600   # seconds of the day: reminders only from 07:00 to 22:00
ALERT_S = 20

def clean(d):
    """Saved data -> (day, glass times, goal, step, first use, start of the wait). Times are seconds of that day;
    whatever is malformed falls back to its default."""
    d = d if isinstance(d, dict) else {}
    def sod(v, low=0):
        return type(v) is int and low <= v < 86400
    day, times, goal, step = d.get("day"), d.get("times"), d.get("goal"), d.get("step")
    day = day if type(day) is int and 0 < day < 4000000 else 0
    if not (day and isinstance(times, list) and len(times) <= TOP and all(sod(v) for v in times)):
        times = []
    return (day, list(times), goal if type(goal) is int and GOAL_MIN <= goal <= GOAL_MAX else 8,
            step if type(step) is int and 0 <= step < len(STEPS) else 3,
            d["first"] if day and sod(d.get("first")) else 0, d["since"] if day and sod(d.get("since"), -1) else -1)

class App:
    def __init__(self, now=datetime.datetime.now, mono=time.monotonic, sound=beep, persist=True, saved=None):
        self.now, self.mono, self.sound, self.persist = now, mono, sound, persist
        d = {"day": 0, "times": [], "goal": 8, "step": 3, "first": 0, "since": -1}
        st = clean(saved if saved is not None else load_settings(d) if persist else d)
        self.day, self.times, self.goal, self.step, self.first, self.since = st
        self.alert_at = None                   # second of the day at which the reminder on screen began
        self.hint_until, self.hint_key = mono() + 8, ""
        self._clock()
    def start(self): pass
    def stop(self): pass
    def state(self):
        return {"day": self.day, "times": list(self.times), "goal": self.goal, "step": self.step, "first": self.first,
                "since": self.since}
    def _save(self):
        if self.persist:
            save_settings(self.state())
    def _clock(self):
        """The second of the day. A new day starts empty, and its first use is where the first wait begins."""
        n = self.now()
        day, sod = n.toordinal(), n.hour * 3600 + n.minute * 60 + n.second
        if day != self.day:
            self.day, self.times, self.first, self.since, self.alert_at = day, [], sod, -1, None
            self._save()
        return sod
    def _next(self):
        """The second of the day after which the next reminder is due, or None if none will come today. The wait
        starts at the last glass, the day's first use, the last reminder or 07:00, whichever is latest."""
        mins = STEPS[self.step]
        if not mins or len(self.times) >= self.goal:
            return None
        at = max([self.first, self.since, QUIET_END] + self.times[-1:]) + mins * 60
        return at if at < QUIET_START else None
    def on_key(self, key):
        sod = self._clock()
        self.alert_at = None                                   # any key answers the reminder
        if key == "F9":
            if len(self.times) < TOP:
                self.times.append(sod)
        elif key == "F10":
            if self.times:
                self.times.pop()
            else:                                              # nothing to undo: F10 sets the goal instead
                self.goal = self.goal + 1 if self.goal < GOAL_MAX else GOAL_MIN
        elif key == "F11":
            self.step = (self.step + 1) % len(STEPS)
            self.since = sod                                   # the wait starts again with the new interval
        self.hint_until, self.hint_key = self.mono() + 5, key
        self._save()
    def snapshot(self):
        sod = self._clock()
        at = self._next()
        if at is not None and at < sod < QUIET_START:
            self.since = self.alert_at = sod                   # once per interval: the next wait starts here
            self.sound((880, 160), (1320, 240))
            self._save()
            at = self._next()
        alert = self.alert_at is not None and 0 <= sod - self.alert_at < ALERT_S
        n, left = len(self.times), self.hint_until - self.mono()   # two hint lines in turn; after F11 its own at once
        if n >= self.goal: status = "goal"
        elif not STEPS[self.step]: status = "off"
        elif at is None or not QUIET_END <= sod < QUIET_START: status = "quiet"
        else: status = "wait"
        return dict(count=n, goal=self.goal, mins=STEPS[self.step], alert=alert, status=status,
                    ago=max(0, sod - self.times[-1]) // 60 if n else -1,
                    wait=max(1, (at - sod + 59) // 60) if status == "wait" else 0,
                    hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

def attention(s):
    """Inside the carousel: come to the front for 20 seconds when it is time for a glass."""
    return bool(s.get("alert"))

ACCENT = SYS_CYAN

def glasses(cv, n, goal, y, full, empty):
    """One small rounded glass per glass of the goal, the ones drunk filled."""
    pitch = min(13, (R - L + 1) // goal)
    x = CX - (goal * pitch - 3) // 2
    for i in range(goal):
        cv.rrect(x + i * pitch, y, pitch - 3, 12, 2.5, full if i < n else empty)

def last_text(ago):
    if ago < 0:
        return "NO GLASS YET TODAY"
    if ago < 60:
        return "LAST %d MIN AGO" % ago if ago else "LAST GLASS JUST NOW"
    return "LAST %dH %02dM AGO" % divmod(ago, 60)

def render(s):
    cv = Canvas()
    n, goal, done = s["count"], s["goal"], s["count"] >= s["goal"]
    a, b = str(n), "/%d" % goal                                # "5/8": the count big, the goal smaller beside it
    w = smooth_width(a, 28, 0.16) + 3 + smooth_width(b, 14, 0.16)
    x = CX - w / 2.0
    if s["alert"]:                                             # time for a glass: the whole page in the accent
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        csmooth(cv, "TIME FOR A GLASS", 5, 8, BLACK, 0.17)
        draw_smooth(cv, a, x, 18, 28, BLACK, 0.16)
        draw_smooth(cv, b, x + smooth_width(a, 28, 0.16) + 3, 32, 14, BLACK, 0.16)
        glasses(cv, n, goal, 52, BLACK, (60, 150, 190))
        footer(cv, last_text(s["ago"]), BLACK)
        return cv
    header(cv, "WATER", ACCENT, "EVERY %dM" % s["mins"] if s["mins"] else "REMIND OFF")
    draw_smooth(cv, a, x, 13, 28, SYS_GREEN if done else LABEL, 0.16)
    draw_smooth(cv, b, x + smooth_width(a, 28, 0.16) + 3, 27, 14, LABEL2, 0.16)
    glasses(cv, n, goal, 46, SYS_GREEN if done else ACCENT, GRAY5)
    csmooth(cv, last_text(s["ago"]), 63, 7, LABEL2, 0.15)
    if s["hint"] == 1:
        footer(cv, "%s GLASS %s %s" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), "UNDO" if n else "GOAL"))
    elif s["hint"]:
        footer(cv, ins_label("F11", INS_KEYS) + " REMINDER TIME")
    elif s["status"] == "wait":
        footer(cv, "REMINDER IN %d MIN" % s["wait"], GRAY2)
    else:
        text = {"goal": "GOAL REACHED", "off": "REMINDER OFF", "quiet": "QUIET UNTIL 07:00"}[s["status"]]
        footer(cv, text, SYS_GREEN if done else GRAY2)
    return cv

class FakeNow:
    """The date and time, the monotonic clock and a silent beep for previews and checks."""
    def __init__(self, hour=9, minute=0):
        self.dt, self.m, self.beeps = datetime.datetime(2026, 12, 2, hour, minute), 1000.0, 0
    def now(self): return self.dt
    def mono(self): return self.m
    def sound(self, *tones):
        self.beeps += 1
    def go(self, secs):
        self.dt += datetime.timedelta(seconds=secs); self.m += secs
    def to(self, hour, minute=0, second=0):
        self.go((self.dt.replace(hour=hour, minute=minute, second=second) - self.dt).total_seconds())
    def app(self, saved=None):
        return App(self.now, self.mono, self.sound, persist=False, saved=saved)

def previews():
    f = FakeNow(14, 32)
    day, hm = f.dt.toordinal(), lambda h, m: h * 3600 + m * 60
    a = f.app({"day": day, "goal": 8, "step": 3, "first": hm(8, 40), "since": -1,
               "times": [hm(8, 45), hm(10, 5), hm(11, 30), hm(12, 40), hm(13, 50)]})
    a.hint_until = 0
    one = a.snapshot()
    f.to(15, 5)
    b = f.app({"day": day, "goal": 8, "step": 3, "first": hm(8, 40), "since": -1, "times": [hm(9, 10), hm(11, 20), hm(14, 4)]})
    b.hint_until = 0
    two = b.snapshot()                                         # an hour and a minute without a glass: the reminder
    f.to(19, 20)
    c = f.app({"day": day, "goal": 10, "step": 4, "first": hm(8, 0), "since": -1, "times": [hm(8 + i, 15) for i in range(10)]})
    c.hint_until = 0
    three = c.snapshot()
    return [("1_today.png", one), ("2_reminder.png", two), ("3_goal_reached.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = FakeNow(9, 0); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["count"], s["goal"], s["mins"], s["ago"], s["status"], s["wait"], s["alert"], s["hint"]),
          (0, 8, 60, -1, "wait", 60, False, 1))
    f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
    f.go(3); check("then no hint", a.snapshot()["hint"], 0)
    a.on_key("F9"); f.go(42 * 60 + 30)
    s = a.snapshot()
    check("a glass, 42 minutes ago", (s["count"], s["ago"], s["wait"], attention(s)), (1, 42, 18, False))
    # the reminder: more than 60 minutes, for 20 seconds, one beep
    f.go(17 * 60 + 30)
    check("exactly an hour is not yet more than an hour", (a.snapshot()["alert"], f.beeps), (False, 0))
    f.go(1)
    s = a.snapshot()
    check("the reminder", (s["alert"], attention(s), f.beeps, s["ago"], s["wait"]), (True, True, 1, 60, 60))
    f.go(19); a.snapshot()
    check("it lasts 20 seconds", (attention(a.snapshot()), f.beeps), (True, 1))
    f.go(1)
    check("and then ends", (attention(a.snapshot()), f.beeps), (False, 1))
    f.go(59 * 60 + 39)
    check("nothing more within the same interval", (attention(a.snapshot()), f.beeps), (False, 1))
    f.go(2)
    check("once per interval: again an hour later", (attention(a.snapshot()), f.beeps, a.snapshot()["ago"]), (True, 2, 120))
    a.on_key("F9")
    s = a.snapshot()
    check("a glass answers it", (s["alert"], s["count"], s["ago"], s["wait"]), (False, 2, 0, 60))
    f.go(61 * 60); a.snapshot(); a.on_key("F11")
    s = a.snapshot()
    check("so does any other key", (attention(s), f.beeps, s["mins"], s["hint"]), (False, 3, 90, 2))
    b = f.app(json.loads(json.dumps(a.state())))
    check("what is saved comes back", b.state(), a.state())
    f.go(100)
    b = f.app(json.loads(json.dumps(a.state())))
    for _ in range(100):
        f.go(1); b.snapshot()
    check("a restart does not repeat the reminder", f.beeps, 3)
    # undo and the goal
    f = FakeNow(9, 0); a = f.app()
    a.on_key("F9"); f.go(600); a.on_key("F9"); f.go(300); a.on_key("F10")
    s = a.snapshot()
    check("undo takes the last glass back", (s["count"], s["ago"], s["wait"]), (1, 15, 45))
    a.on_key("F10"); a.on_key("F10")
    check("undo stops at none and then sets the goal", (a.snapshot()["count"], a.snapshot()["goal"]), (0, 9))
    for _ in range(3): a.on_key("F10")
    check("the goal goes up to 12", a.goal, GOAL_MAX)
    a.on_key("F10")
    check("and wraps to 4", (a.goal, a.snapshot()["count"]), (GOAL_MIN, 0))
    for _ in range(TOP + 5): a.on_key("F9")
    check("the count is capped", a.snapshot()["count"], TOP)
    render(a.snapshot())
    # the interval, OFF, the goal
    f = FakeNow(9, 0); a = f.app()
    seen = []
    for _ in range(len(STEPS)):
        a.on_key("F11"); seen.append(a.snapshot()["mins"])
    check("F11 goes through the intervals", seen, [90, 120, 0, 30, 45, 60])
    a.on_key("F11"); a.on_key("F11"); a.on_key("F11")
    check("OFF", (a.snapshot()["mins"], a.snapshot()["status"]), (0, "off"))
    f.go(5 * 3600); a.snapshot()
    check("OFF never reminds", (f.beeps, a.snapshot()["alert"]), (0, False))
    a.on_key("F11")
    s = a.snapshot()
    check("switched on after a long time: the wait starts now", (s["alert"], s["wait"], f.beeps), (False, 30, 0))
    f.go(30 * 60 + 1)
    check("30 minutes", (a.snapshot()["alert"], f.beeps), (True, 1))
    for _ in range(4): a.on_key("F9")
    a.on_key("F10"); a.on_key("F10"); a.on_key("F10"); a.on_key("F10")      # back to none ...
    for _ in range(5): a.on_key("F10")                                      # ... and the goal from 8 over 12 to 4
    for _ in range(4): a.on_key("F9")
    f.go(3 * 3600)
    s = a.snapshot()
    check("goal reached: no more reminders", (s["count"], s["goal"], s["status"], s["alert"], f.beeps),
          (4, 4, "goal", False, 1))
    a.on_key("F10"); f.go(1)
    check("back under the goal: it reminds again", (a.snapshot()["alert"], f.beeps), (True, 2))
    # quiet hours
    f = FakeNow(20, 30); a = f.app(); a.on_key("F9")
    check("a reminder before 22:00 is still due", (a.snapshot()["status"], a.snapshot()["wait"]), ("wait", 60))
    f.to(21, 30, 1)
    check("21:30", (a.snapshot()["alert"], f.beeps), (True, 1))
    check("the next one would fall into the night", a.snapshot()["status"], "quiet")
    f.to(23, 59, 50)
    check("nothing at night", (a.snapshot()["alert"], a.snapshot()["status"], f.beeps), (False, "quiet", 1))
    f.go(20)
    s = a.snapshot()
    check("a new day starts at zero", (s["count"], s["ago"], s["status"], a.day), (0, -1, "quiet", f.dt.toordinal()))
    for hour in range(1, 7):
        f.to(hour); a.snapshot()
    f.to(7, 59, 59); a.snapshot()
    check("no reminder before 07:00, and the wait starts at 07:00", (f.beeps, a.snapshot()["status"], a.snapshot()["wait"]),
          (1, "wait", 1))
    f.to(8, 0, 1)
    check("08:00", (a.snapshot()["alert"], f.beeps), (True, 2))
    f = FakeNow(21, 30); a = f.app(); f.go(40 * 60)
    s = a.snapshot()
    check("a wait that ends after 22:00 is dropped", (s["alert"], s["status"], f.beeps), (False, "quiet", 0))
    f = FakeNow(20, 0); a = f.app(); a.snapshot(); f.to(22, 30)            # the PC slept through 21:00
    s = a.snapshot()
    check("a reminder missed before 22:00 does not come at night", (s["alert"], s["status"], f.beeps), (False, "quiet", 0))
    f = FakeNow(23, 0)
    a = f.app({"day": f.dt.toordinal() - 1, "times": [100, 200], "goal": 6, "step": 1, "first": 50, "since": 300})
    check("yesterday's glasses do not count; the settings stay", (a.snapshot()["count"], a.goal, a.step, a.first, a.since),
          (0, 6, 1, 23 * 3600, -1))
    f = FakeNow(9, 0); a = f.app(); a.on_key("F9"); f.go(-1800)
    check("the clock set back: no negative time", (a.snapshot()["ago"], a.snapshot()["alert"]), (0, False))
    # save data
    base = (0, [], 8, 3, 0, -1)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], "x", {}, {"day": "x", "times": [1, 2], "first": 5, "since": 7},
                              {"times": "x", "goal": 99, "step": -1}, {"day": True, "goal": 8.0, "step": "3"})], [base] * 7)
    check("bad values are repaired one by one",
          [clean({"day": 700000, "times": t, "goal": 12, "step": 0, "first": 99999, "since": 60})
           for t in ([5, 86400], [1.5], list(range(TOP + 1)), [10, 20])],
          [(700000, [], 12, 0, 0, 60)] * 3 + [(700000, [10, 20], 12, 0, 0, 60)])
    d = App(persist=False)
    check("without arguments", (d.snapshot()["count"], d.snapshot()["alert"]), (0, False))
    render(d.snapshot())
    for st in ("goal", "off", "quiet", "wait"):
        for hint in (0, 1, 2):
            render(dict(s, status=st, hint=hint, wait=120, ago=125, count=3, goal=12, alert=False))
    render(dict(s, count=TOP, goal=12, ago=0)); render(dict(s, count=0, goal=4, ago=-1, hint=1))
    for _, sn in previews():
        render(sn)
    print("water sim:", "ok" if ok else "FAILED")
    return ok
