"""ROG AZOTH II stopwatch and countdown timer.

STOPWATCH counts up and keeps your last laps. TIMER counts down from a preset, then beeps and flashes and
keeps counting so you can see how long ago it ended. Timing is exact; the screen only refreshes ~1.8x/s.
Keys (only these are swallowed, normal typing is untouched):
  F9 start / pause   F10 lap (stopwatch) or +1 minute (timer, hold to add faster)
  F11 reset; when already reset: switch between STOPWATCH and TIMER   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79,)

class App:
    def __init__(self, clock=time.monotonic, persist=True):
        self.clock, self.persist = clock, persist
        d = {"mode": 0, "preset": 5}                 # mode 0 = stopwatch, 1 = timer; preset in minutes
        self.s = load_settings(d) if persist else d
        self.s["mode"] = 1 if self.s["mode"] else 0
        self.s["preset"] = max(1, min(180, self.s["preset"]))
        self._reset()
    def start(self): pass
    def stop(self): pass
    def _reset(self):
        self.running, self.acc, self.t0 = False, 0.0, 0.0     # acc = seconds counted before the current run
        self.laps, self.total = [], self.s["preset"] * 60.0
        self.rang = False
    def _elapsed(self):
        return self.acc + (self.clock() - self.t0 if self.running else 0.0)
    def on_key(self, key):
        timer = self.s["mode"] == 1
        if key == "F9":
            if self.running:
                self.acc, self.running = self._elapsed(), False
            else:
                self.t0, self.running = self.clock(), True
        elif key == "F10":
            if not timer:
                if self.running:
                    self.laps.append(self._elapsed())
            elif self._elapsed() < self.total:                # still counting down (or not started): one more minute
                self.total = min(self.total + 60, 180 * 60.0)
                if not self.running and self.acc == 0:
                    self.s["preset"] = int(self.total // 60)
        elif key == "F11":
            if not self.running and self.acc == 0 and not self.laps:
                self.s["mode"] = 0 if timer else 1
            self._reset()
        if self.persist and key in ("F10", "F11"):
            save_settings(self.s)
    def snapshot(self):
        e = self._elapsed()
        if self.s["mode"] == 0:
            return dict(mode=0, secs=int(e), running=self.running, laps=[int(x) for x in self.laps[-2:]],
                        nlaps=len(self.laps), ready=not self.running and e == 0, flash=False, frac=0.0)
        left = self.total - e
        if left <= 0 and not self.rang:
            self.rang = True
            beep((880, 180), (1175, 180), (1568, 260), (880, 180), (1175, 180), (1568, 260))
        over = max(0.0, -left)
        return dict(mode=1, secs=int(left + 0.999) if left > 0 else int(over), running=self.running, laps=[], nlaps=0,
                    ready=not self.running and e == 0, done=left <= 0, total=int(self.total),
                    flash=left <= 0 and over < 10 and int(over * 2) % 2 == 0, ringing=left <= 0 and over < 30,
                    frac=max(0.0, min(1.0, e / self.total)))

def attention(s):
    """Inside the carousel: come to the front for half a minute when the timer ends."""
    return bool(s.get("ringing"))

def fmt(secs):
    h, r = divmod(secs, 3600)
    return "%d:%02d:%02d" % (h, r // 60, r % 60) if h else "%02d:%02d" % (r // 60, r % 60)

STOPW, TIMER = (80, 210, 255), (255, 170, 60)

def render(s):
    cv = Canvas()
    col = STOPW if s["mode"] == 0 else TIMER
    fg, sub = WHITE, GRAY
    if s["flash"]:
        cv.rect(X0, 0, X1 - X0 + 1, H, col)
        fg = sub = col = BLACK
    draw_text(cv, "STOPWATCH" if s["mode"] == 0 else "TIMER", L, 2, 1, col)
    state = "DONE" if s.get("done") else "RUN" if s["running"] else "READY" if s["ready"] else "PAUSED"
    rtext(cv, state, R, 2, 1, sub if state != "PAUSED" or s["flash"] else AMBER)
    t = fmt(s["secs"])
    if s.get("done"):
        t = "+" + t
    sc = 6 if len(t) <= 5 else 4
    plus = t.startswith("+")
    digits = t.lstrip("+")
    w = big_width(digits, sc) + (8 if plus else 0)
    x = CX - w // 2
    y = 13 if sc == 6 else 18
    if plus:
        draw_text(cv, "+", x, y + 10, 1, sub); x += 8
    draw_big(cv, digits, x, y, sc, fg)
    if s["mode"] == 0:
        n = s["nlaps"] - len(s["laps"])
        for i, lap in enumerate(s["laps"]):
            draw_text(cv, "LAP %d" % (n + i + 1), L, 50 + i * 10, 1, sub)
            rtext(cv, fmt(lap), R, 50 + i * 10, 1, fg)
        hint = "F9 GO  F11 MODE" if s["ready"] else "F9 STOP F10 LAP" if s["running"] else "F9 GO  F11 RESET"
    else:
        cv.rect(L, 50, R - L + 1, 5, BLACK if s["flash"] else DIM)
        cv.rect(L, 50, int((R - L + 1) * s["frac"]), 5, fg if s["flash"] else col)
        draw_text(cv, "OF " + fmt(s["total"]), L, 60, 1, sub)
        hint = "F9 GO F10 +1 MIN" if s["ready"] else "F11 RESET" if s.get("done") else \
            "F9 STOP F10 +1M" if s["running"] else "F9 GO  F11 RESET"
    ctext(cv, hint, 76, 1, sub if s["flash"] else DIM if s["running"] else GRAY)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock(); a = App(c, persist=False)
    a.on_key("F9"); c.t += 83; a.on_key("F10"); c.t += 126; a.on_key("F10"); c.t += 45.5
    one = a.snapshot()
    a = App(c, persist=False); a.on_key("F11"); a.on_key("F9"); c.t += 107
    two = a.snapshot()
    c.t += 5 * 60 - 107 + 4.2
    a.rang = True                                   # a preview must not try to beep
    three = a.snapshot()
    return [("1_stopwatch.png", one), ("2_timer.png", two), ("3_done.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    c = FakeClock(); a = App(c, persist=False)
    check("ready", (a.snapshot()["ready"], a.snapshot()["secs"]), (True, 0))
    a.on_key("F9"); c.t += 61.4
    check("counts up", a.snapshot()["secs"], 61)
    a.on_key("F10"); c.t += 10; a.on_key("F9"); c.t += 500
    s = a.snapshot()
    check("pause holds the time", (s["secs"], s["running"], s["laps"]), (71, False, [61]))
    a.on_key("F9"); c.t += 3600
    check("hours", fmt(a.snapshot()["secs"]), "1:01:11")
    a.on_key("F11")
    check("reset keeps the mode", (a.s["mode"], a.snapshot()["secs"], a.snapshot()["ready"]), (0, 0, True))
    a.on_key("F11")
    check("second reset switches to the timer", a.s["mode"], 1)
    a.on_key("F10"); a.on_key("F10")
    check("preset grows by minutes", (a.s["preset"], a.snapshot()["secs"]), (7, 420))
    a.on_key("F9"); c.t += 0.2
    check("rounds up while counting down", a.snapshot()["secs"], 420)
    c.t += 418.9
    check("last second", (a.snapshot()["secs"], a.snapshot().get("done")), (1, False))
    a.rang = True; c.t += 1.0
    s = a.snapshot()
    check("done", (s["done"], s["secs"]), (True, 0))
    c.t += 75
    check("keeps counting after the end", fmt(a.snapshot()["secs"]), "01:15")
    a.on_key("F10")
    check("no extra minute once it has ended", a.snapshot()["done"], True)
    a.on_key("F11")
    check("reset restores the preset", (a.snapshot()["secs"], a.s["preset"]), (420, 7))
    for _, sn in previews():
        render(sn)
    print("timer sim:", "ok" if ok else "FAILED")
    return ok
