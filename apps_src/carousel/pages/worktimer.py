"""ROG AZOTH II work timer.

Four projects (WORK, STUDY, CODE ...) and how long you have worked on each today. One project runs at a time.
The times start again at local midnight; a project left running keeps counting while the app is closed, and time
that runs past midnight is split between the two days.
Keys (only these are swallowed, normal typing is untouched):
  F9 select the next project   F10 start / stop it (starting it stops the one that was running)
  F11 on a stopped project with no time today: next label; otherwise press twice within 5 s to clear its time
  F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+ENTER": "F10", "INS+RIGHT": "F9"}   # used when it runs on its own
LABELS = ("WORK", "STUDY", "CODE", "MEETING", "EMAIL", "DESIGN", "WRITING", "CALLS", "ADMIN", "READING")
SLOTS, CONFIRM_S = 4, 5
DAY_MAX = 25 * 3600.0          # the longest local day (the clocks go back an hour)

def local_midnight(t):
    """Epoch seconds of the local midnight that starts the day containing t."""
    try:
        d = datetime.datetime.fromtimestamp(t)
        return datetime.datetime(d.year, d.month, d.day).timestamp()
    except (OverflowError, OSError, ValueError):
        return t - t % 86400

def clean(d):
    """Saved data -> (labels, selected, day, seconds, running, start, yesterday). Malformed parts fall back to
    their defaults; `day` is None when the times cannot be trusted and today has to start empty."""
    d = d if isinstance(d, dict) else {}
    def num(v, lo, hi):
        return type(v) in (int, float) and lo <= v <= hi           # not a number (NaN) fails every comparison
    labels, sel, secs, run, t0 = d.get("labels"), d.get("sel"), d.get("secs"), d.get("run"), d.get("t0")
    if not (isinstance(labels, list) and len(labels) == SLOTS):
        labels = list(range(SLOTS))
    out = []
    for n in labels:                                           # every project needs a label of its own
        if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
            n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
        out.append(n)
    day = float(d["day"]) if num(d.get("day"), 1, 1e11) else None
    if day is None or not (isinstance(secs, list) and len(secs) == SLOTS):
        secs = [0.0] * SLOTS
    secs = [float(v) if num(v, 0, DAY_MAX) else 0.0 for v in secs]
    if day is None or type(run) is not int or not 0 <= run < SLOTS or not num(t0, 1, 1e11):
        run, t0 = -1, 0.0
    yday = float(d["yday"]) if day is not None and num(d.get("yday"), 0, SLOTS * DAY_MAX) else 0.0
    return out, sel if type(sel) is int and 0 <= sel < SLOTS else 0, day, secs, run, float(t0), yday

class App:
    def __init__(self, now=time.time, midnight=local_midnight, mono=time.monotonic, persist=True, saved=None):
        self.now, self.midnight, self.mono, self.persist = now, midnight, mono, persist
        d = {"labels": [], "sel": 0, "day": 0.0, "secs": [], "run": -1, "t0": 0.0, "yday": 0.0}
        st = clean(saved if saved is not None else load_settings(d) if persist else d)
        self.labels, self.sel, self.day, self.secs, self.run, self.t0, self.yday = st
        t = now()
        if self.day is None:
            self.day = midnight(t)
        self.t0 = min(self.t0, t)                              # a start in the future: the clock was set back
        self.armed, self.armed_until = -1, 0.0                 # project whose reset waits for a second F11
        self.hint_until, self.hint_key = mono() + 8, ""
        self._roll()
    def start(self): pass
    def stop(self): pass
    def state(self):
        return {"labels": list(self.labels), "sel": self.sel, "day": float(self.day), "secs": list(self.secs),
                "run": self.run, "t0": float(self.t0), "yday": float(self.yday)}
    def _save(self):
        if self.persist:
            save_settings(self.state())
    def _today(self, i, t):
        """Seconds worked on project i today, up to wall time t."""
        return self.secs[i] + (max(0.0, t - max(self.t0, self.day)) if self.run == i else 0.0)
    def _roll(self):
        """Start a new day once local midnight has passed. A running project is split there: what came before
        midnight stays with the old day, the new day counts from midnight."""
        t = self.now()
        m = self.midnight(t)
        if m == self.day:
            return
        if abs(m - self.day) < 12 * 3600:                      # same day, midnight moved: the time zone was changed
            self.day = m
        elif m > self.day:
            end = self.midnight(self.day + 36 * 3600)          # the midnight that ended the saved day
            if self.run >= 0:
                self.secs[self.run] += max(0.0, end - max(self.t0, self.day))
            if end == m:
                self.yday = sum(self.secs)
            else:                                              # days in between: yesterday is a full day, or nothing
                self.yday = m - self.midnight(m - 12 * 3600) if self.run >= 0 else 0.0
            self.secs, self.day, self.t0 = [0.0] * SLOTS, m, max(self.t0, m)
        else:                                                  # the clock went back a day or more: start clean
            self.secs, self.day, self.yday, self.t0 = [0.0] * SLOTS, m, 0.0, t
        self._save()
    def on_key(self, key):
        self._roll()
        t, now, i = self.now(), self.mono(), self.sel
        armed = self.armed == i and now < self.armed_until
        self.armed = -1                                        # any key but the confirming F11 calls the reset off
        if key == "F9":
            self.sel = (i + 1) % SLOTS
        elif key == "F10":
            was = self.run
            if was >= 0:
                self.secs[was] = self._today(was, t)
                self.run = -1
            if was != i:
                self.run, self.t0 = i, t
        elif key == "F11":
            if self.run != i and self._today(i, t) < 1:        # nothing to lose: F11 picks the next free label
                n = self.labels[i]
                while True:
                    n = (n + 1) % len(LABELS)
                    if n not in self.labels:
                        break
                self.labels[i], self.secs[i] = n, 0.0
            elif armed:
                self.secs[i] = 0.0
                if self.run == i:
                    self.t0 = t                                # still running: it counts from zero again
            else:
                self.armed, self.armed_until = i, now + CONFIRM_S
        self.hint_until, self.hint_key = now + 5, key
        self._save()
    def snapshot(self):
        self._roll()
        t, now = self.now(), self.mono()
        times = [int(self._today(i, t)) for i in range(SLOTS)]
        left = self.hint_until - now                   # two hint lines in turn; after F11 its line comes at once
        return dict(sel=self.sel, labels=[LABELS[n] for n in self.labels], times=times, run=self.run, total=sum(times),
                    yday=int(self.yday), armed=self.armed == self.sel and now < self.armed_until,
                    hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

ACCENT = SYS_BLUE

def fmt(secs):
    h, r = divmod(secs, 3600)
    return "%d:%02d:%02d" % (h, r // 60, r % 60) if h else "%02d:%02d" % (r // 60, r % 60)

def render(s):
    cv = Canvas()
    i = s["sel"]
    on, t = s["run"] == i, s["times"][i]
    header(cv, s["labels"][i], ACCENT, "RUN" if on else "STOPPED", SYS_GREEN if on else LABEL2)
    csmooth(cv, fmt(t), 12, 16, LABEL if on else GRAY1, 0.16)
    for k in range(SLOTS):                                     # every project on its own card; green is the one running
        y = 31 + k * 11
        live = s["run"] == k
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 10, 4, GRAY5 if k == i else GRAY6)
        if k == i:
            cv.rframe(X0 + 1, y, X1 - X0 - 1, 10, 4, ACCENT, 1.0)
        cv.dot(L + 5.5, y + 5, 2.0, SYS_GREEN if live else GRAY3)
        col = SYS_GREEN if live else LABEL if k == i else LABEL2
        draw_smooth(cv, s["labels"][k], L + 11, y + 2, 7, col, 0.16)
        rsmooth(cv, fmt(s["times"][k]), R - 4, y + 2, 7, col, 0.16)
    if s["armed"]:
        footer(cv, "RESET TODAY? " + ins_label("F11", INS_KEYS), SYS_ORANGE)
    elif s["hint"] == 1:
        footer(cv, "%s NEXT  %s %s" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), "STOP" if on else "START"))
    elif s["hint"]:
        footer(cv, ins_label("F11", INS_KEYS) + (" RESET TODAY" if on or t else " NEXT LABEL"))
    else:
        past = not s["total"] and s["yday"] > 0                # nothing yet today: show what yesterday came to
        footer(cv, "%s %s" % ("YESTERDAY" if past else "TOTAL", fmt(s["yday"] if past else s["total"])),
               GRAY2 if past else LABEL2)
    return cv

class FakeTime:
    """Wall clock and monotonic clock for previews and checks; days are cut at multiples of 86400 s."""
    def __init__(self, hour=9.0):
        self.t = 20789 * 86400 + hour * 3600
        self.m = 500.0
    def wall(self): return self.t
    def mono(self): return self.m
    def midnight(self, t): return t - t % 86400
    def go(self, secs):
        self.t += secs; self.m += secs
    def app(self, saved=None):
        return App(self.wall, self.midnight, self.mono, persist=False, saved=saved)

def previews():
    f = FakeTime(15.5)
    day = f.midnight(f.t)
    a = f.app({"labels": [0, 2, 3, 4], "sel": 0, "day": day, "secs": [6412.0, 4980.0, 2700.0, 1335.0], "run": 0,
               "t0": f.t - 1633, "yday": 0.0})
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F9"); a.on_key("F9")                             # another project selected while WORK goes on
    two = a.snapshot()
    a.on_key("F11")
    three = a.snapshot()
    return [("1_running.png", one), ("2_other_project.png", two), ("3_reset.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = FakeTime(9.0); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["labels"], s["times"], s["run"], s["total"], s["hint"], s["armed"]),
          (["WORK", "STUDY", "CODE", "MEETING"], [0, 0, 0, 0], -1, 0, 1, False))
    f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
    f.go(3); check("then no hint", a.snapshot()["hint"], 0)
    # start, stop, switch
    a.on_key("F10"); f.go(125.4)
    s = a.snapshot()
    check("F10 starts the selected project", (s["run"], s["times"], fmt(s["times"][0])), (0, [125, 0, 0, 0], "02:05"))
    a.on_key("F10"); f.go(600)
    check("F10 stops it and the time holds", (a.run, a.snapshot()["times"]), (-1, [125, 0, 0, 0]))
    a.on_key("F10"); f.go(60); a.on_key("F9"); f.go(40)
    check("selecting another project leaves the first running", (a.sel, a.run, a.snapshot()["times"]), (1, 0, [225, 0, 0, 0]))
    a.on_key("F10"); f.go(3700)
    s = a.snapshot()
    check("starting one stops the other", (s["run"], s["times"], s["total"]), (1, [225, 3700, 0, 0], 3925))
    check("hours", fmt(s["times"][1]), "1:01:40")
    for _ in range(3): a.on_key("F9")
    check("the selection wraps", a.sel, 0)
    # restart while running
    f.go(100)
    b = f.app(json.loads(json.dumps(a.state())))
    f.go(1800)
    check("a restart keeps the running project counting", (b.run, b.snapshot()["times"]), (1, [225, 5600, 0, 0]))
    f.go(-6000)                                                # the PC clock was set back to before the start
    c = f.app(json.loads(json.dumps(b.state()))); f.go(50)
    check("a start that lies in the future counts from now", c.snapshot()["times"], [225, 50, 0, 0])
    # the label rule and the reset
    f = FakeTime(9.0); a = f.app()
    a.on_key("F11")
    s = a.snapshot()
    check("F11 on an empty stopped project: next free label", (s["labels"][0], s["armed"]), ("EMAIL", False))
    a.labels = [9, 0, 1, 2]; a.on_key("F11")
    check("the labels wrap and skip those in use", a.snapshot()["labels"], ["MEETING", "WORK", "STUDY", "CODE"])
    a.on_key("F10"); f.go(0.3); a.on_key("F10"); a.on_key("F11")
    check("a fraction of a second is still nothing", a.snapshot()["labels"][0], "EMAIL")
    a.on_key("F10"); f.go(30); a.on_key("F11")
    s = a.snapshot()
    check("F11 on a running project asks first", (s["armed"], s["times"][0], s["labels"][0]), (True, 30, "EMAIL"))
    f.go(4.9); a.on_key("F11"); f.go(7)
    s = a.snapshot()
    check("the second F11 clears it; it runs on from zero", (s["armed"], s["times"][0], s["run"]), (False, 7, 0))
    a.on_key("F10"); a.on_key("F11"); f.go(5.1)
    check("the question times out", a.snapshot()["armed"], False)
    a.on_key("F11")
    check("so the next F11 only asks again", (a.snapshot()["armed"], a.snapshot()["times"][0]), (True, 7))
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F11")
    check("another key calls the reset off", (a.snapshot()["armed"], a.snapshot()["times"][0]), (True, 7))
    a.on_key("F11")
    s = a.snapshot()
    check("stopped project with time: two presses clear it", (s["times"][0], a.run, s["labels"][0]), (0, -1, "EMAIL"))
    a.on_key("F11")
    check("and then F11 changes the label again", a.snapshot()["labels"][0], "DESIGN")
    # midnight
    f = FakeTime(22.0); a = f.app()
    a.on_key("F10"); f.go(1800); a.on_key("F10"); a.on_key("F9"); a.on_key("F10")    # 30 min, then project 2 at 22:30
    f.go(1.5 * 3600 + 900)                                     # ... until 00:15
    s = a.snapshot()
    check("past midnight: today counts from midnight", (s["times"], s["run"], s["total"]), ([0, 900, 0, 0], 1, 900))
    check("and yesterday got the rest", (s["yday"], a.day), (1800 + 5400, f.midnight(f.t)))
    a.on_key("F10"); a.on_key("F9")
    s = a.snapshot()
    check("stopped after midnight", (s["times"], s["run"]), ([0, 900, 0, 0], -1))
    f = FakeTime(23.0); a = f.app(); a.on_key("F10"); f.go(1800)
    saved = json.loads(json.dumps(a.state()))
    f.go(3 * 3600)                                             # closed at 23:30, opened again at 02:30
    b = f.app(saved); s = b.snapshot()
    check("split at midnight across a restart", (s["times"], s["yday"], s["run"]), ([9000, 0, 0, 0], 3600, 0))
    f.go(2 * 86400)
    s = b.snapshot()
    check("left running for days: a full yesterday, today from midnight", (s["times"][0], s["yday"]), (9000, 86400))
    b.on_key("F10"); f.go(86400)
    s = b.snapshot()
    check("a new day starts empty", (s["times"], s["yday"], s["total"]), ([0, 0, 0, 0], 9000, 0))
    f.go(3 * 86400)
    check("days without the app leave no yesterday", b.snapshot()["yday"], 0)
    b.on_key("F10"); f.go(50); f.t -= 5 * 86400
    s = b.snapshot()
    check("the clock set back by days: start clean, no negative time", (s["times"], s["yday"], b.day),
          ([0] * 4, 0, f.midnight(f.t)))
    # a change of time zone moves midnight by a few hours: that is not a new day
    zone = [0]
    f = FakeTime(10.0)
    a = App(f.wall, lambda t: t - (t + zone[0]) % 86400, f.mono, persist=False)
    a.on_key("F10"); f.go(600); a.on_key("F10")
    zone[0] = 3 * 3600
    check("time zone change keeps today's times", (a.snapshot()["times"], a.day), ([600, 0, 0, 0], f.t - (f.t + 10800) % 86400))
    # save data
    base = ([0, 1, 2, 3], 0, None, [0.0] * 4, -1, 0.0, 0.0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], "x", {}, {"labels": 3, "secs": "x", "day": "today", "run": 2, "t0": 5.0},
                              {"day": float("nan"), "secs": [1, 2, 3, 4], "run": 1, "t0": 99.0, "yday": 50.0},
                              {"day": True, "sel": 7, "yday": -1})], [base] * 7)
    check("bad values are repaired one by one",
          clean({"labels": [3, 3, "x", 42], "sel": 2, "day": 1e9, "secs": [10, -1, 1e9, None], "run": 9, "t0": 1e9,
                 "yday": float("inf")}), ([3, 0, 1, 2], 2, 1e9, [10.0, 0.0, 0.0, 0.0], -1, 0.0, 0.0))
    check("a good save is kept", clean({"labels": [4, 5, 6, 7], "sel": 3, "day": 1e9, "secs": [1.5, 2, 3, 4], "run": 2,
                                        "t0": 1e9 + 5, "yday": 77.0}),
          ([4, 5, 6, 7], 3, 1e9, [1.5, 2.0, 3.0, 4.0], 2, 1e9 + 5, 77.0))
    check("local midnight", local_midnight(time.mktime((2026, 12, 2, 15, 30, 0, 0, 0, -1))),
          time.mktime((2026, 12, 2, 0, 0, 0, 0, 0, -1)))
    check("the labels fit their row", [x for x in LABELS if len(x) > 9 or LABELS.count(x) > 1], [])
    d = App(persist=False)
    check("without arguments", (d.snapshot()["times"], d.run), ([0, 0, 0, 0], -1))
    render(d.snapshot())
    render(dict(a.snapshot(), yday=7200, total=0, times=[0] * 4, hint=False))      # the YESTERDAY line
    for hint in (1, 2):
        render(dict(s, hint=hint, run=0)); render(dict(s, hint=hint, run=-1)); render(dict(s, hint=hint, times=[0] * 4))
    for _, sn in previews():
        render(sn)
    print("worktimer sim:", "ok" if ok else "FAILED")
    return ok
