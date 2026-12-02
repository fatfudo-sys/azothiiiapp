"""ROG AZOTH II habit tracker.

Five habits, each with a label from a built-in list (EXERCISE, READ, WATER ...). Every row shows a check box for
today, the label, the current streak in days and seven small squares for the last seven days; the last line
counts how many are done today. A streak is the run of days ending today, or ending yesterday while today is
still open. Sixty days of history are kept; a longer streak keeps counting.
Keys (only these are swallowed, normal typing is untouched):
  F9 next habit   F10 tick / untick today for it   F11 give it the next label that is not in use   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+DOWN": "F9", "INS+L": "F11"}    # INS ticks; L: change the label
LABELS = ("EXERCISE", "READ", "WATER", "SLEEP 8H", "MEDITATE", "WALK", "STUDY", "NO SUGAR", "STRETCH", "JOURNAL",
          "VITAMINS", "PRACTICE", "NO PHONE", "EARLY UP", "TIDY UP", "COOK", "FLOSS", "LANGUAGE", "MUSIC",
          "DRAW")                                              # eight characters at most
HABITS, KEEP = 5, 60

def clean(d):
    """Saved data -> (labels, ticked days, first day of the window, carry, cursor). Days are date ordinals; whatever
    is malformed falls back to its default."""
    d = d if isinstance(d, dict) else {}
    labels, days, first, carry, cur = d.get("labels"), d.get("days"), d.get("first"), d.get("carry"), d.get("cur")
    if not (isinstance(labels, list) and len(labels) == HABITS):
        labels = list(range(HABITS))
    out = []
    for n in labels:                                           # every habit needs a label of its own
        if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
            n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
        out.append(n)
    if not (isinstance(days, list) and len(days) == HABITS):
        days = [[]] * HABITS
    days = [{o for o in v if type(o) is int and 0 < o < 4000000} if isinstance(v, list) else set() for v in days]
    first = first if type(first) is int and 0 < first < 4000000 else None
    if first is None or not (isinstance(carry, list) and len(carry) == HABITS):
        carry = [0] * HABITS
    carry = [n if type(n) is int and 0 <= n < 100000 else 0 for n in carry]
    return out, days, first, carry, cur if type(cur) is int and 0 <= cur < HABITS else 0

def streak(days, carry, first, today):
    """Consecutive ticked days ending today, or ending yesterday while today is not ticked yet. `carry` is the run
    of ticked days that ended just before `first`, the oldest day still kept in `days`."""
    o, n = today if today in days else today - 1, 0
    while o >= first and o in days:
        n, o = n + 1, o - 1
    return n + carry if n and o < first else n

class App:
    def __init__(self, today=datetime.date.today, mono=time.monotonic, persist=True, saved=None):
        self.today, self.mono, self.persist = today, mono, persist
        d = {"labels": [], "days": [], "first": 0, "carry": [], "cur": 0}
        st = clean(saved if saved is not None else load_settings(d) if persist else d)
        self.labels, self.days, self.first, self.carry, self.cur = st
        self.seen, self.ver, self.key, self.rows = None, 0, None, []
        self._roll(today().toordinal())
        self.hint_until, self.hint_key = mono() + 8, ""
    def start(self): pass
    def stop(self): pass
    def state(self):
        return {"labels": list(self.labels), "days": [sorted(v) for v in self.days], "first": self.first,
                "carry": list(self.carry), "cur": self.cur}
    def _roll(self, t):
        """Move the window of kept days up to today (ordinal t). Ticked days that drop out of it live on as a number
        per habit: the run of ticked days that ended just before the window, so a long streak stays whole."""
        self.seen, new = t, t - KEEP + 1
        if self.first is None or t <= self.first:              # nothing saved, or the date went far back: start over
            self.first, self.carry = new, [0] * HABITS
        elif self.first < new:
            lo = max(self.first, new - 500)                    # days longer ago cannot reach the window any more
            for h in range(HABITS):
                n = self.carry[h] if lo == self.first else 0
                for o in range(lo, new):
                    n = n + 1 if o in self.days[h] else 0
                self.carry[h] = n
            self.first = new
        self.days = [{o for o in v if o >= self.first} for v in self.days]
    def on_key(self, key):
        t, h = self.today().toordinal(), self.cur
        if t != self.seen:
            self._roll(t)
        if key == "F9":
            self.cur = (h + 1) % HABITS
        elif key == "F10":
            self.days[h] ^= {t}
        elif key == "F11":                                     # only the name changes: the ticks stay
            n = self.labels[h]
            while True:
                n = (n + 1) % len(LABELS)
                if n not in self.labels:
                    break
            self.labels[h] = n
        self.ver += 1
        self.hint_until, self.hint_key = self.mono() + 5, key
        if self.persist:
            save_settings(self.state())
    def snapshot(self):
        t = self.today().toordinal()
        if t != self.seen:
            self._roll(t)
        if self.key != (t, self.ver):                          # the rows change only with a key or with the date
            self.key = (t, self.ver)
            self.rows = [(LABELS[self.labels[h]], t in v, streak(v, self.carry[h], self.first, t),
                          [o in v for o in range(t - 6, t + 1)]) for h, v in enumerate(self.days)]
        left = self.hint_until - self.mono()           # two hint lines in turn; after F11 its line comes at once
        return dict(rows=self.rows, cur=self.cur, done=sum(r[1] for r in self.rows),
                    hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

ACCENT = SYS_GREEN
ROW_H = 13                                                     # five rows, one pixel apart

def render(s):
    cv = Canvas()
    for k, (label, done, run, week) in enumerate(s["rows"]):
        y = 2 + k * (ROW_H + 1)
        sel = k == s["cur"]
        if sel:
            cv.rrect(X0, y, X1 - X0 + 1, ROW_H, 5, GRAY5)
        if done:                                               # a filled circle with a check mark, or an empty ring
            cv.dot(L + 5.5, y + 6.5, 4.5, ACCENT)
            cv.polyline([(L + 3.3, y + 6.6), (L + 4.9, y + 8.2), (L + 7.8, y + 4.8)], 1.4, BLACK)
        else:
            cv.ring(L + 5.5, y + 6.5, 3.8, 1.3, LABEL2 if sel else GRAY2)
        txt = "%dD" % run if run < 100 else str(min(run, 999))
        rsmooth(cv, txt, 105, y + 3, 7, ACCENT if run and done else LABEL2 if run else GRAY3, 0.16)   # dimmer: today open
        room = 105 - smooth_width(txt, 7, 0.16) - 3 - (L + 13)
        size = fit_size(label, room, (8, 7))
        draw_smooth(cv, label, L + 13, y + (ROW_H - size + 1) // 2, size, LABEL if sel else LABEL2, 0.15)
        for i, on in enumerate(week):
            cx = 110.5 + i * 4.5
            if on:
                cv.dot(cx, y + 6.5, 1.7, ACCENT)
            elif i == 6:
                cv.ring(cx, y + 6.5, 1.3, 0.9, GRAY1)          # today, not ticked yet
            else:
                cv.dot(cx, y + 6.5, 1.7, GRAY3 if sel else GRAY4)
    n = len(s["rows"])
    if s["hint"]:
        if s["hint"] == 1:
            footer(cv, "%s TICK  %s NEXT" % (ins_label("F10", INS_KEYS), ins_label("F9", INS_KEYS)))
        else:
            footer(cv, ins_label("F11", INS_KEYS) + " CHANGE LABEL")
    elif s["done"] == n:
        footer(cv, "ALL %d DONE TODAY" % n, ACCENT)
    else:
        footer(cv, "%d/%d DONE TODAY" % (s["done"], n), LABEL2)
    return cv

class FakeDay:
    """The date and the monotonic clock for previews and checks."""
    def __init__(self):
        self.d, self.m = datetime.date(2026, 12, 2), 1000.0
    def today(self): return self.d
    def mono(self): return self.m
    def go(self, days=1):
        self.d += datetime.timedelta(days=days)
    def app(self, saved=None):
        return App(self.today, self.mono, persist=False, saved=saved)

def previews():
    f = FakeDay(); t = f.d.toordinal()
    def back(*ago):
        return [t - a for a in ago]
    a = f.app({"labels": [0, 1, 2, 3, 4], "first": t - KEEP + 1, "carry": [0, 0, 0, 0, 0], "cur": 1,
               "days": [back(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11), back(1, 2, 3, 5, 6), back(0, 1, 3, 4, 6),
                        back(2, 3, 4, 5), back(0, 2, 5, 6)]})
    a.hint_until = 0
    one = a.snapshot()
    b = f.app({"labels": [5, 1, 7, 8, 9], "first": t - KEEP + 1, "carry": [64, 0, 0, 0, 0], "cur": 4,
               "days": [back(*range(KEEP)), back(*range(31)), back(0, 1, 2, 3, 4, 5), back(0, 1, 2, 4, 5, 6),
                        back(0, 1, 3, 4, 5, 6)]})
    b.hint_until = 0
    two = b.snapshot()
    c = f.app()
    c.on_key("F10"); c.on_key("F9"); c.on_key("F9"); c.on_key("F11")
    three = c.snapshot()
    return [("1_today.png", one), ("2_all_done.png", two), ("3_first_day.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = FakeDay(); a = f.app()
    def row(h=0):
        r = a.snapshot()["rows"][h]
        return r[1], r[2]
    s = a.snapshot()
    check("fresh start", (s["rows"][0], s["rows"][4][0], s["cur"], s["done"], s["hint"]),
          (("EXERCISE", False, 0, [False] * 7), "MEDITATE", 0, 0, 1))
    f.m += 6
    check("the second hint line", a.snapshot()["hint"], 2)
    f.m += 3
    check("then no hint", a.snapshot()["hint"], 0)
    a.on_key("F10")
    check("F10 ticks today", (row(), a.snapshot()["done"], a.snapshot()["hint"]), ((True, 1), 1, 1))
    a.on_key("F10")
    check("F10 again takes the tick back", (row(), a.snapshot()["done"]), ((False, 0), 0))
    a.on_key("F10")
    for _ in range(3):
        f.go(); a.on_key("F10")
    check("a streak grows day by day", row(), (True, 4))
    f.go()
    check("a new day starts unticked, the streak holds until the day is over", row(), (False, 4))
    check("the last seven days", a.snapshot()["rows"][0][3], [False, False, True, True, True, True, False])
    a.on_key("F10")
    check("ticked in time", row(), (True, 5))
    f.go(2)
    check("a missed day ends the streak", row(), (False, 0))
    a.on_key("F10")
    check("a streak does not cross a gap", row(), (True, 1))
    f.go(); a.on_key("F10"); f.go()
    check("after the gap it counts from the new start, today still open", row(), (False, 2))
    check("streak()", [streak({5, 6, 8, 9, 10}, 0, 1, t) for t in (10, 11, 12, 7, 6, 4)], [3, 3, 0, 2, 2, 0])
    check("streak() with a carry", [streak({5, 6, 7}, 9, 5, t) for t in (7, 8, 9)] + [streak({6, 7}, 9, 5, 7)], [12, 12, 0, 2])
    check("the labels fit their column", [x for x in LABELS if len(x) > 8 or LABELS.count(x) > 1], [])
    # cursor and labels
    a.on_key("F9")
    check("F9 moves the cursor", (a.cur, a.snapshot()["cur"]), (1, 1))
    for _ in range(4): a.on_key("F9")
    check("the cursor wraps", a.cur, 0)
    before = a.snapshot()["rows"][0]
    a.on_key("F11")
    after = a.snapshot()["rows"][0]
    check("F11 gives the next label that is not in use", (after[0], [r[0] for r in a.snapshot()["rows"]][1:]),
          ("WALK", ["READ", "WATER", "SLEEP 8H", "MEDITATE"]))
    check("the label change keeps the history", (after[1:], a.snapshot()["hint"]), (before[1:], 2))
    a.labels[0] = len(LABELS) - 1; a.on_key("F11")
    check("the label list wraps", a.snapshot()["rows"][0][0], "EXERCISE")
    # sixty days of history, and a streak longer than that
    f = FakeDay(); a = f.app()
    a.on_key("F9"); a.on_key("F10"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    day1 = f.d.toordinal()
    for _ in range(69):
        a.on_key("F10"); f.go()
    a.on_key("F10")
    check("only sixty days are kept", (len(a.days[0]), min(a.days[0]), max(a.days[0])),
          (KEEP, f.d.toordinal() - KEEP + 1, f.d.toordinal()))
    check("but the streak goes on", row(), (True, 70))
    check("a single old tick is gone", (a.days[1], a.carry[1], day1 < a.first), (set(), 0, True))
    b = f.app(json.loads(json.dumps(a.state())))
    check("what is saved comes back", (b.days, b.carry, b.labels, b.cur, b.snapshot()["rows"]),
          (a.days, a.carry, a.labels, a.cur, a.snapshot()["rows"]))
    f.go(30)
    check("thirty days away: the streak is over", row(), (False, 0))
    a.on_key("F10"); f.go(40); a.on_key("F9")
    check("old ticks are dropped and count for nothing", (len(a.days[0]), a.carry[0], row()), (1, 0, (False, 0)))
    f.go(400); a.on_key("F9")
    check("a long absence empties the history", (a.days[0], a.carry, a.first), (set(), [0] * 5, f.d.toordinal() - KEEP + 1))
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F10"); f.go(-1)
    check("the date one day back: nothing is thrown away", (len(a.days[0]), row()), (1, (False, 0)))
    f.go(-200)
    check("the date far back: start over", (a.snapshot()["done"], a.first), (0, f.d.toordinal() - KEEP + 1))
    # save data
    t = f.d.toordinal()
    base = ([0, 1, 2, 3, 4], [set()] * 5, None, [0] * 5, 0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], "x", {}, {"labels": "abc", "days": 5, "first": "x", "carry": None, "cur": 9},
                              {"days": [1, 2, 3, 4, 5], "carry": [1, 1, 1, 1, 1], "first": -4},
                              {"days": [[t]] * 4, "cur": True, "labels": [1, 2, 3]})], [base] * 7)
    check("bad values are repaired one by one",
          clean({"labels": [9, 9, -1, "x", 3], "days": [[t, t, "x", 1.5, -2, None], "x", [], [t - 1], [10 ** 9]],
                 "first": t - 9, "carry": [3, -1, "x", 10 ** 7, 0], "cur": 4}),
          ([9, 0, 1, 2, 3], [{t}, set(), set(), {t - 1}, set()], t - 9, [3, 0, 0, 0, 0], 4))
    c = f.app({"labels": [0, 1, 2, 3, 4], "days": [[t - 1, t - 2, t - 300], [], [], [], []], "first": 7, "carry": [9] * 5})
    check("old save data is pruned when it is loaded", (c.days[0], c.first, c.carry[0], c.snapshot()["rows"][0][2]),
          ({t - 1, t - 2}, t - KEEP + 1, 0, 2))
    d = App(persist=False)
    check("without arguments", (d.snapshot()["done"], len(d.snapshot()["rows"])), (0, 5))
    d.start(); d.stop()
    render(d.snapshot())
    render(dict(a.snapshot(), hint=1)); render(dict(a.snapshot(), hint=2))
    render(dict(d.snapshot(), rows=[("PRACTICE", True, 1234, [True] * 7)] * 5, done=5, hint=0))
    for _, sn in previews():
        render(sn)
    print("habits sim:", "ok" if ok else "FAILED")
    return ok
