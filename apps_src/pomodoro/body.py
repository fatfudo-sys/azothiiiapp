"""ROG AZOTH II Pomodoro timer.

FOCUS 25 min -> SHORT break 5 min, every 4th focus -> LONG break 15 min. The next phase starts by itself (beep and
a flashing screen for 4 s). Big countdown, a progress bar and four tomatoes, one lit for each finished focus.
The timer starts running when the app starts. Timing is exact; the screen only refreshes ~1.8x/s.
Keys (only these are swallowed, normal typing is untouched):
  INS start / pause   INS+RIGHT skip this phase   INS+BACKSPACE reset (press again: next length preset)
  spare keys: F9 start / pause   F10 skip   F11 reset / next preset   F12 quit
Length presets (focus / short / long minutes): 25/5/15, 50/10/20, 30/5/20, 15/3/10, saved between runs.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): tap = start / pause, INS+RIGHT = skip, INS+BACKSPACE = reset
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": None}
PRESETS = [(25, 5, 15), (50, 10, 20), (30, 5, 20), (15, 3, 10)]
FLASH_S = 4.0
CHIME = ((880, 180), (1175, 180), (1568, 180))

class Pomodoro:
    """The timer itself, ported unchanged from the first version: a real clock, phases advance on their own."""
    def __init__(self, focus=25, short=5, long=15, clock=time.monotonic):
        self.clock = clock
        self.mins = {"FOCUS": focus, "SHORT": short, "LONG": long}
        self.reset()
    def reset(self, running=True):
        self.phase, self.done, self.total_done = "FOCUS", 0, 0
        self.remaining = self.mins["FOCUS"] * 60.0
        self.running, self.t_last, self.flash_until = running, self.clock(), 0.0
        self.beep = 0
    def _advance(self):
        if self.phase == "FOCUS":
            self.done += 1; self.total_done += 1
            self.phase = "LONG" if self.done % 4 == 0 else "SHORT"
        else:
            if self.phase == "LONG":
                self.done = 0
            self.phase = "FOCUS"
        self.remaining = self.mins[self.phase] * 60.0
    def tick(self):
        now = self.clock()
        if self.running:
            self.remaining -= now - self.t_last
            while self.remaining <= 0:
                over = -self.remaining
                self._advance()
                self.remaining -= over
                self.flash_until = now + FLASH_S
                self.beep += 1
        self.t_last = now
        return now
    def toggle(self):
        self.tick(); self.running = not self.running
    def skip(self):
        self.tick()
        if self.phase == "FOCUS":
            self.phase = "SHORT"                       # a skipped focus does not count as a finished tomato
        else:
            if self.phase == "LONG":
                self.done = 0
            self.phase = "FOCUS"
        self.remaining = self.mins[self.phase] * 60.0
    def fresh(self):
        """Reset and not started: the moment where another reset picks the next preset."""
        return (not self.running and self.phase == "FOCUS" and self.total_done == 0
                and self.remaining == self.mins["FOCUS"] * 60.0)
    def take_beep(self):
        n, self.beep = self.beep, 0
        return n

class App:
    def __init__(self, clock=time.monotonic, sound=beep, persist=True, saved=None):
        self.clock, self.sound, self.persist = clock, sound, persist
        d = {"focus": 25, "short": 5, "long": 15}
        s = saved if saved is not None else load_settings(d) if persist else d
        self.s = {k: (s[k] if type(s.get(k)) is int and 1 <= s[k] <= 180 else v) for k, v in d.items()}
        self.p = Pomodoro(self.s["focus"], self.s["short"], self.s["long"], clock)
        self.hint_until = clock() + 8
    def start(self): pass
    def stop(self): pass
    def preset(self):
        t = (self.s["focus"], self.s["short"], self.s["long"])
        return PRESETS.index(t) if t in PRESETS else -1
    def on_key(self, key):
        if key == "F9":
            self.p.toggle()
        elif key == "F10":
            self.p.skip()
        elif key == "F11":
            if self.p.fresh():                         # already reset: next length preset
                f, sh, lo = PRESETS[(self.preset() + 1) % len(PRESETS)]
                self.s.update(focus=f, short=sh, long=lo)
                self.p = Pomodoro(f, sh, lo, self.clock)
                if self.persist:
                    save_settings(self.s)
            self.p.reset(running=False)
        self.hint_until = self.clock() + 5
    def snapshot(self):
        p = self.p
        now = p.tick()
        if p.take_beep() and self.sound:
            self.sound(*CHIME)
        return dict(phase=p.phase, secs=max(0, int(math.ceil(p.remaining))), total=int(p.mins[p.phase] * 60),
                    running=p.running, done=p.done, total_done=p.total_done, fresh=p.fresh(),
                    flash=(now < p.flash_until) and int(now * 2) % 2 == 0, hint=now < self.hint_until,
                    lengths="%d/%d/%d" % (self.s["focus"], self.s["short"], self.s["long"]))

THEME = {"FOCUS": (SYS_RED, "FOCUS"), "SHORT": (SYS_GREEN, "BREAK"), "LONG": (SYS_CYAN, "LONG BREAK")}
TOMATO, LEAF = (255, 79, 64), (52, 199, 89)

def tomato(cv, cx, cy, filled, ink):
    """A finished focus is a red tomato with a leaf; one still to do is an outline."""
    if filled:
        cv.dot(cx, cy + 0.5, 4.6, TOMATO if ink is None else ink)
        cv.polyline([(cx - 2.2, cy - 4.0), (cx, cy - 3.0), (cx + 2.2, cy - 4.0)], 1.3, LEAF if ink is None else ink)
    else:
        cv.ring(cx, cy + 0.5, 4.0, 1.2, GRAY3 if ink is None else ink)

def render(s):
    cv = Canvas()
    col, label = THEME[s["phase"]]
    fg, sub, ink = LABEL, LABEL2, None
    if s["flash"]:                                             # a phase just ended: its colour all over, text in black
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
        fg = sub = col = ink = BLACK
    n = s["total_done"] + (1 if s["phase"] == "FOCUS" else 0)
    header(cv, label, col, "#%d" % n, sub)
    m, sec = divmod(s["secs"], 60)
    t = "%02d:%02d" % (min(m, 999), sec)
    size = fit_size(t, R - L + 1, (30, 28, 26, 24, 22), 0.16)
    csmooth(cv, t, 14 + (32 - size) // 2, size, fg, 0.16)
    frac = 1.0 - s["secs"] / float(s["total"]) if s["total"] else 0.0
    bar(cv, L, 50, R - L + 1, 6, frac, LABEL if s["flash"] else col, BLACK if s["flash"] else tuple(v // 5 for v in col))
    filled = s["done"] if s["done"] else (4 if s["phase"] == "LONG" else 0)
    for i in range(4):
        tomato(cv, CX - 27 + i * 18, 65, i < filled, ink)
    if s["hint"]:
        hint = "INS GO  INS+BKSP LENGTH" if s["fresh"] else "INS PAUSE  INS+> SKIP" if s["running"] else \
            "INS GO  INS+BKSP RESET"
        footer(cv, hint, sub if s["flash"] else GRAY1)
    elif not s["running"]:
        footer(cv, "READY  " + s["lengths"] if s["fresh"] else "PAUSED", BLACK if s["flash"] else SYS_ORANGE)
    else:
        footer(cv, s["lengths"] + " MIN", sub if s["flash"] else GRAY2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def _app(c, **kw):
    a = App(c, sound=None, persist=False, **kw)
    a.hint_until = 0
    return a

def previews():
    c = FakeClock(); a = _app(c)
    for step in (25 * 60, 5 * 60, 9 * 60 + 25):               # into the second focus, one phase at a time
        c.t += step; a.snapshot()
    one = a.snapshot()
    c.t += 16 * 60 - 25 + 0.2                                  # the second focus just ended: flash
    two = a.snapshot()
    a.p.done, a.p.total_done, a.p.phase, a.p.remaining = 4, 4, "LONG", 11 * 60 + 42
    a.p.flash_until = 0; a.on_key("F9"); a.hint_until = 0
    three = a.snapshot()
    return [("1_focus.png", one), ("2_break_flash.png", two), ("3_long_paused.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the first version's --sim: minute steps through two full cycles give this order of phases
    c = FakeClock(); a = _app(c); seq = []
    for _ in range(25 * 4 * 2 + 5 * 3 + 15 + 10):
        c.t += 60; s = a.snapshot()
        if not seq or seq[-1] != s["phase"]:
            seq.append(s["phase"])
    check("phase order", " ".join(seq),
          "FOCUS SHORT FOCUS SHORT FOCUS SHORT FOCUS LONG FOCUS SHORT FOCUS SHORT FOCUS SHORT FOCUS")
    c = FakeClock(); a = _app(c); beeps = []
    a.sound = lambda *t: beeps.append(t)
    s = a.snapshot()
    check("starts running at 25:00", (s["running"], s["secs"], s["phase"], s["fresh"]), (True, 1500, "FOCUS", False))
    c.t += 0.3
    check("rounds up", a.snapshot()["secs"], 1500)
    c.t += 25 * 60
    s = a.snapshot()
    check("focus ends: short break, flash, chime", (s["phase"], s["done"], s["secs"], beeps), ("SHORT", 1, 300, [CHIME]))
    c.t += 0.5
    check("flash blinks", (s["flash"], a.snapshot()["flash"]), (True, False))
    c.t += 4
    check("flash over", a.snapshot()["flash"], False)
    a.on_key("F9"); c.t += 600
    check("pause holds the time", (a.snapshot()["secs"], a.snapshot()["running"]), (296, False))
    a.on_key("F9"); a.on_key("F10")
    check("skip a break: focus", (a.snapshot()["phase"], a.snapshot()["secs"]), ("FOCUS", 1500))
    a.on_key("F10")
    check("skip a focus: break, not counted", (a.snapshot()["phase"], a.snapshot()["done"]), ("SHORT", 1))
    a.p.phase, a.p.done, a.p.remaining = "LONG", 4, 10
    a.on_key("F10")
    check("skip a long break: new cycle", (a.p.phase, a.p.done), ("FOCUS", 0))
    a.on_key("F11")
    s = a.snapshot()
    check("reset: ready, not running", (s["running"], s["fresh"], s["secs"], s["total_done"]), (False, True, 1500, 0))
    a.on_key("F11")
    check("reset again: next preset", (a.s, a.snapshot()["secs"], a.snapshot()["fresh"]),
          ({"focus": 50, "short": 10, "long": 20}, 3000, True))
    for _ in range(3):
        a.on_key("F11")
    check("presets wrap around", (a.preset(), a.snapshot()["lengths"]), (0, "25/5/15"))
    a.on_key("F9"); c.t += 1
    check("start after reset", (a.snapshot()["running"], a.snapshot()["secs"]), (True, 1499))
    b = _app(FakeClock(), saved={"focus": 45, "short": 9, "long": "x"})
    check("saved lengths, a bad one is ignored", (b.s, b.preset(), b.snapshot()["secs"]),
          ({"focus": 45, "short": 9, "long": 15}, -1, 2700))
    b.on_key("F11"); b.on_key("F11")
    check("a custom length goes to the first preset", b.preset(), 0)
    check("zero and huge lengths ignored", _app(FakeClock(), saved={"focus": 0, "short": 999}).s["focus"], 25)
    c = FakeClock(); a = _app(c); c.t += 25 * 60 + 5 * 60 + 25 * 60 + 5 * 60 + 25 * 60 + 5 * 60 + 25 * 60 + 1
    s = a.snapshot()
    check("fourth focus gives the long break", (s["phase"], s["done"]), ("LONG", 4))
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
           "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", s), ("", dict(s, hint=True)), ("", dict(s, running=False, fresh=True)),
                               ("", dict(s, secs=99 * 60 + 59)), ("", dict(s, flash=True, hint=True))]:
        render(sn)
    print("pomodoro sim:", "ok" if ok else "FAILED")
    return ok
