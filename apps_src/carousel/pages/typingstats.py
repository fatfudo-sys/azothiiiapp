"""ROG AZOTH II typing stats.

How much you typed today and how fast: keys today, words per minute over the last 10 seconds and the last minute,
today's peak, and a bar chart of the last seven days.
PRIVACY: this page only COUNTS. It never records which keys were pressed, in what order, or any text. The key code
is looked at once, to tell a typing key (letter, digit, punctuation, space) from a control key, and then dropped.
What is stored: three numbers per day (keys, typed characters, peak speed) for eight days. Nothing leaves this PC.
Keys (only these are swallowed, normal typing is untouched):
  F9 today / week   F11 reset today's numbers (press twice within 5 s)   F12 quit
A "word" is five typed characters, as in typing tests. The counts come from the kit's keyboard hook (`watch_key`),
so they cover the time this app runs; keys held down count once.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, datetime
KEYS = {0x78: "F9", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS+3": "F11", "INS+BACKSPACE": "F11"}       # on its own; INS+3 first so the hint fits
CONFIRM_S, KEEP = 5, 8
TAPS = [0, 0]                  # [keys, typing characters] since the start: two counters, written only by the hook

def kind(vk):
    """0 = not counted (modifiers, function keys), 1 = a key, 2 = a key that types a character."""
    if vk in (0x10, 0x11, 0x12, 0x14, 0x5B, 0x5C, 0x5D) or 0x70 <= vk <= 0x87 or 0xA0 <= vk <= 0xA5 or not 8 <= vk <= 0xFE:
        return 0
    return 2 if vk == 0x20 or 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A or 0x60 <= vk <= 0x6F or 0xBA <= vk <= 0xC0 \
        or 0xDB <= vk <= 0xDF or vk == 0xE2 else 1

def watch_key(vk):
    """Called by the keyboard hook for every key press. Counts, and forgets the key."""
    k = kind(vk)
    if k:
        TAPS[0] += 1
        if k == 2:
            TAPS[1] += 1

def local_day(t):
    try:
        return datetime.date.fromtimestamp(t).isoformat()
    except (OverflowError, OSError, ValueError):
        return "1970-01-01"

def is_day(s):
    try:
        return isinstance(s, str) and datetime.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False

def clean(d):
    """Saved data -> ({day: [keys, characters, peak wpm]}, view)."""
    d = d if isinstance(d, dict) else {}
    days = {}
    if isinstance(d.get("days"), dict):
        for k, v in d["days"].items():
            if is_day(k) and isinstance(v, list) and len(v) == 3 and all(type(n) is int and 0 <= n < 10 ** 8 for n in v):
                days[k] = [v[0], min(v[1], v[0]), min(v[2], 400)]
    return days, 1 if d.get("view") == 1 else 0

def week(days, today):
    """[(weekday letter, keys)] for the seven days ending today, oldest first."""
    d0 = datetime.date.fromisoformat(today)
    out = []
    for back in range(6, -1, -1):
        d = d0 - datetime.timedelta(days=back)
        out.append(("MTWTFSS"[d.weekday()], days.get(d.isoformat(), [0, 0, 0])[0]))
    return out

class App:
    def __init__(self, now=time.time, mono=time.monotonic, taps=None, day=local_day, persist=True, saved=None):
        self.now, self.mono, self.day_of, self.persist = now, mono, day, persist
        self.taps = taps or (lambda: (TAPS[0], TAPS[1]))
        d = {"days": {}, "view": 0}
        self.days, self.view = clean(saved if saved is not None else load_settings(d) if persist else d)
        m = mono()
        self.base = tuple(self.taps())                         # only what is typed from now on counts
        self.buckets = collections.deque()                     # [second, characters typed in it], the last minute
        self.day, self.dirty, self.saved_at = "", False, m
        self.armed_until, self.hint_until = 0.0, m + 8
        self._tick()
    def start(self): pass
    def stop(self):
        self._save()
    def state(self):
        return {"days": {k: list(v) for k, v in self.days.items()}, "view": self.view}
    def _save(self):
        self.saved_at, self.dirty = self.mono(), False
        if self.persist:
            save_settings(self.state())
    def _speeds(self, sec):
        """(wpm over the last 10 s, wpm over the last 60 s); five characters make a word."""
        while self.buckets and self.buckets[0][0] <= sec - 60:
            self.buckets.popleft()
        c10 = sum(n for t, n in self.buckets if t > sec - 10)
        return int(c10 * 6 / 5.0 + 0.5), int(sum(n for _, n in self.buckets) / 5.0 + 0.5)
    def _tick(self):
        m = self.mono()
        day = self.day_of(self.now())
        if day != self.day and is_day(day):
            self.day = day
            lo = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP - 1)).isoformat()
            self.days = {k: v for k, v in self.days.items() if lo <= k <= day}
            self.dirty = True
        try:
            cur = tuple(self.taps())
        except Exception:
            cur = self.base
        dk, dc = cur[0] - self.base[0], cur[1] - self.base[1]
        self.base = cur
        sec = int(m)
        if dk > 0 and dc >= 0 and self.day:                    # a counter that went backwards is only a new baseline
            row = self.days.setdefault(self.day, [0, 0, 0])
            row[0] += dk; row[1] += dc
            if dc:
                if self.buckets and self.buckets[-1][0] == sec:
                    self.buckets[-1][1] += dc
                else:
                    self.buckets.append([sec, dc])
            self.dirty = True
        w10, w60 = self._speeds(sec)
        if self.day and w60 > self.days.get(self.day, [0, 0, 0])[2]:
            self.days.setdefault(self.day, [0, 0, 0])[2] = min(w60, 400)
            self.dirty = True
        if self.dirty and m - self.saved_at >= 30:
            self._save()
        return w10, w60
    def on_key(self, key):
        self._tick()
        m = self.mono()
        armed, self.armed_until = m < self.armed_until, 0.0    # any key but the confirming F11 calls the reset off
        if key == "F9":
            self.view = 1 - self.view
        elif key == "F11":
            if armed:
                self.days.pop(self.day, None)
                self.buckets.clear()
            else:
                self.armed_until = m + CONFIRM_S
        self.hint_until = m + 5
        self._save()
    def snapshot(self):
        w10, w60 = self._tick()
        m = self.mono()
        keys, chars, peak = self.days.get(self.day, [0, 0, 0])
        wk = week(self.days, self.day) if self.day else [("-", 0)] * 7
        used = [v for _, v in wk if v > 0]
        return dict(view=self.view, wpm=w10, wpm60=w60, peak=peak, keys=keys, words=chars // 5, week=wk,
                    avg=sum(used) // len(used) if used else 0, armed=m < self.armed_until, hint=m < self.hint_until)

ACCENT = SYS_ORANGE

def num(n):
    return "{:,}".format(n) if n < 1000000 else "%.1fM" % (n / 1e6)

def render(s):
    cv = Canvas()
    if s["view"] == 0:
        header(cv, "TYPING", ACCENT, "COUNTS ONLY", GRAY2)
        live = s["wpm"] > 0
        big = "%d" % s["wpm"]
        draw_smooth(cv, big, L + 1, 16, 28, LABEL if live else GRAY2, 0.16)
        draw_smooth(cv, "WPM", L + 5 + smooth_width(big, 28, 0.16), 37, 7, ACCENT if live else GRAY2, 0.17)
        for y, cap, v in ((13, "1 MIN", s["wpm60"]), (32, "PEAK", s["peak"])):
            rsmooth(cv, cap, R, y, 7, LABEL2, 0.15)
            rsmooth(cv, "%d" % v, R, y + 9, 8, LABEL if v else GRAY2, 0.17)
        cv.rrect(X0 + 1, 52, X1 - X0 - 1, 22, 5, GRAY6)
        for cx, cap, v in ((X0 + 31, "KEYS", s["keys"]), (X0 + 89, "WORDS", s["words"])):
            csmooth(cv, cap, 54, 7, LABEL2, 0.15, cx)
            csmooth(cv, num(v), 64, 8, LABEL, 0.17, cx)
    else:
        header(cv, "TYPING", ACCENT, "7 DAYS")
        draw_smooth(cv, "AVG " + num(s["avg"]), L, 14, 8, LABEL, 0.16)
        rsmooth(cv, "KEYS", R, 14, 8, LABEL2, 0.15)
        top = max([v for _, v in s["week"]] + [100])           # an empty week still has a scale
        y0, y1, x = 26, 64, CX - 54
        for i, (c, v) in enumerate(s["week"]):
            bx = x + i * 16
            cv.rrect(bx, y0, 12, y1 - y0, 3, GRAY6)
            if v > 0:
                h = max(4, int((y1 - y0) * v / float(top) + 0.5))
                cv.rrect(bx, y1 - h, 12, h, 3, ACCENT if i == 6 else GRAY2)
            csmooth(cv, c, 67, 7, LABEL if i == 6 else LABEL2, 0.16, bx + 6)
    if s["armed"]:
        footer(cv, "RESET TODAY? " + ins_label("F11", INS_KEYS), SYS_ORANGE)
    elif s["hint"]:
        footer(cv, "%s %s %s RESET" % (ins_label("F9", INS_KEYS), "WEEK" if s["view"] == 0 else "DAY", ins_label("F11", INS_KEYS)))
    elif s["view"] == 0:
        footer(cv, "NO TEXT IS RECORDED", GRAY2)
    return cv

class Fake:
    """Clocks and a key counter for previews and checks; days are cut in UTC (day 20789 = 2026-12-02, a Wednesday)."""
    def __init__(self, hour=9.0):
        self.t, self.m, self.keys, self.chars, self.a = 20789 * 86400 + hour * 3600, 500.0, 0, 0, None
    def day(self, t):
        return datetime.date.fromordinal(719163 + int(t // 86400)).isoformat()
    def type(self, secs, cps, other=0):
        """Type cps characters (and `other` control keys) a second for secs seconds; the app looks once a second."""
        for _ in range(int(secs)):
            self.keys += cps + other; self.chars += cps
            self.t += 1; self.m += 1
            self.a.snapshot()
        return self.a.snapshot()
    def app(self, saved=None):
        self.a = App(lambda: self.t, lambda: self.m, lambda: (self.keys, self.chars), self.day, persist=False, saved=saved)
        return self.a

SAMPLE = {"2026-11-26": [9120, 8100, 71], "2026-11-27": [14380, 12600, 84], "2026-11-28": [2210, 1900, 55],
          "2026-11-30": [11870, 10300, 77], "2026-12-01": [16240, 14100, 81], "2026-12-02": [12480, 10960, 78]}

def previews():
    f = Fake(15.5)
    a = f.app({"days": {k: list(v) for k, v in SAMPLE.items()}, "view": 0})
    a.hint_until = 0
    f.type(40, 4); f.type(20, 6)                               # a minute of steady typing, faster at the end
    one = a.snapshot()
    a.on_key("F9"); a.hint_until = 0
    two = a.snapshot()
    a.on_key("F9"); f.type(70, 0); a.on_key("F11")             # a pause, then the reset question
    return [("1_typing.png", one), ("2_week.png", two), ("3_reset.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the hook: counting only
    before = list(TAPS)
    for vk in (0x41, 0x5A, 0x31, 0x20, 0xBC, 0x0D, 0x08, 0x10, 0xA0, 0x11, 0x78, 0x7B, 0x5B, 0x25, 0x14):
        watch_key(vk)
    check("letters, digit, space, comma type; Enter, Backspace, arrow are keys; modifiers and F-keys are not counted",
          (TAPS[0] - before[0], TAPS[1] - before[1]), (8, 5))
    check("nothing but two numbers is kept", (len(TAPS), [type(v) for v in TAPS]), (2, [int, int]))
    check("key classes", [kind(v) for v in (0x41, 0x0D, 0x10, 0x70, 0x00, 0xFF, 0x60, 0xDB)], [2, 1, 0, 0, 0, 0, 2, 2])
    f = Fake(); f.keys, f.chars = 5000, 4000                   # typed before the page started: not counted
    a = f.app()
    s = a.snapshot()
    check("fresh start", (s["keys"], s["words"], s["wpm"], s["wpm60"], s["peak"], s["view"], s["armed"], s["hint"]),
          (0, 0, 0, 0, 0, 0, False, True))
    s = f.type(10, 5)
    check("ten seconds at 5 characters a second: 60 wpm now", (s["wpm"], s["wpm60"], s["keys"], s["words"]), (60, 10, 50, 10))
    s = f.type(50, 5)
    check("a full minute: both windows agree, and that is the peak", (s["wpm"], s["wpm60"], s["peak"], s["keys"]),
          (60, 60, 60, 300))
    s = f.type(10, 10, other=2)
    check("a burst shows in the 10 s window first", (s["wpm"], s["wpm60"], s["peak"], s["keys"], s["words"]),
          (120, 70, 70, 420, 80))
    s = f.type(10, 0)
    check("ten seconds of silence: now 0", (s["wpm"], s["wpm60"], s["peak"]), (0, 60, 70))
    s = f.type(60, 0)
    check("a minute of silence: both 0, the peak stays", (s["wpm"], s["wpm60"], s["peak"], s["keys"]), (0, 0, 70, 420))
    s = f.type(5, 0, other=3)
    check("control keys count as keys, not as words", (s["keys"], s["words"], s["wpm"]), (435, 80, 0))
    f.keys, f.chars = 3, 1
    s = a.snapshot()
    check("a counter that starts again is a new baseline, not a negative count", (s["keys"], a.base), (435, (3, 1)))
    # keys
    a.on_key("F9")
    check("F9 shows the week", (a.snapshot()["view"], a.snapshot()["week"][-1]), (1, ("W", 435)))
    a.on_key("F9"); a.on_key("F11")
    s = a.snapshot()
    check("F11 asks first", (s["armed"], s["keys"]), (True, 435))
    a.on_key("F9")
    check("another key calls the reset off", (a.snapshot()["armed"], a.snapshot()["keys"]), (False, 435))
    a.on_key("F9"); a.on_key("F11"); f.type(6, 0); a.on_key("F11")
    check("the question times out, so this F11 only asks again", (a.snapshot()["armed"], a.snapshot()["keys"]), (True, 435))
    a.on_key("F11")
    s = a.snapshot()
    check("the second F11 clears today", (s["armed"], s["keys"], s["words"], s["peak"], s["wpm60"]), (False, 0, 0, 0, 0))
    # days
    f = Fake(23.99); a = f.app({"days": {"2026-12-01": [900, 800, 40], "2026-11-20": [5, 5, 5]}, "view": 0})
    check("old days are dropped on start", sorted(a.days), ["2026-12-01"])
    f.type(30, 5); s = f.type(30, 5)
    check("typing across midnight is split between the days",
          (a.days["2026-12-02"][:2], a.days["2026-12-03"][:2], a.day, s["keys"]), ([175, 175], [125, 125], "2026-12-03", 125))
    check("the week and its average", ([v for _, v in s["week"]][-3:], s["avg"]), ([900, 175, 125], 400))
    st = json.loads(json.dumps(a.state()))
    check("only numbers per day are saved", (sorted(st), sorted(st["days"]), all(len(v) == 3 for v in st["days"].values())),
          (["days", "view"], ["2026-12-01", "2026-12-02", "2026-12-03"], True))
    b = f.app(st)
    check("a restart keeps today's count", b.snapshot()["keys"], 125)
    f.t += 9 * 86400
    check("after more than a week nothing old is left", (b.snapshot()["keys"], sorted(b.days)), (0, []))
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"days": 5, "view": "x"},
                              {"days": {"x": [1, 1, 1], "2026-12-02": [1, 2], "2026-12-01": [1, -1, 0],
                                        "2026-11-30": [1.5, 1, 1], "2026-11-29": "abc"}})], [({}, 0)] * 5)
    check("a good save is kept, impossible values cut", clean({"days": {"2026-12-02": [10, 50, 999]}, "view": 1}),
          ({"2026-12-02": [10, 10, 400]}, 1))
    def boom():
        raise OSError("no counter")
    c = App(lambda: f.t, lambda: f.m, lambda: (0, 0), f.day, persist=False)
    c.taps = boom
    check("a failing counter is survived", c.snapshot()["keys"], 0)
    check("numbers", (num(0), num(12480), num(2500000)), ("0", "12,480", "2.5M"))
    check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
    d = App(persist=False)
    check("without arguments", (d.snapshot()["keys"], d.snapshot()["view"]), (0, 0))
    render(d.snapshot())
    for view in (0, 1):
        for sn in (s, dict(s, hint=True), dict(s, armed=True), dict(s, wpm=0, wpm60=0, peak=0, keys=0, words=0),
                   dict(s, wpm=240, wpm60=188, peak=400, keys=99999999, words=19999999, avg=99999999,
                        week=[("M", 99999999)] * 7), dict(s, week=[("-", 0)] * 7, avg=0)):
            render(dict(sn, view=view))
    for _, sn in previews():
        render(sn)
    print("typingstats sim:", "ok" if ok else "FAILED")
    return ok
