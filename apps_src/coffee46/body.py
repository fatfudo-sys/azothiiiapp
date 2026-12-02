"""ROG AZOTH II 4:6 pour-over timer.

A brew timer for the 4:6 pour-over method: the water is split 40 % / 60 %. The first 40 % goes in two pours that
set the balance of sweetness and acidity, the last 60 % in two to four pours that set the strength. A pour starts
every 45 seconds (every 30 s when the last part has four pours, so the brew still ends near 3:30). The screen shows
the elapsed time, which pour is due, the scale weight to pour up to, the size of this pour, a ring counting down to
the next pour and the weights still to come. A beep sounds 3 s before each pour and at the pour itself. After the
last pour it shows DRAWDOWN; press INS when the bed has drained (or it ends by itself at 3:30) to see the total time.
Settings (setup screen, saved): coffee dose (10-40 g; water = dose x 15), taste (balanced 50/70, sweeter 40/80,
brighter 70/50 for a 20 g dose, scaled with the dose) and strength (light / medium / strong = 4, 5 or 6 pours).
Their defaults (and the beep) can also be set on the store page.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS start / pause (drawdown: finished, done: new brew)   INS+BACKSPACE reset   INS+UP / INS+DOWN pick a setting
  INS+LEFT / INS+RIGHT change it   INS+ESC quit
  Spare keys: F9 start / pause   F10 change the setting   F11 next setting (setup) or reset   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# F13-F16 are not on the keyboard: they are reached only through INS chords, so no real key is taken for them
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = (0x79, 0x7C)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F14", "INS+UP": "F15",
            "INS+BACKSPACE": "F16", "INS+ENTER": None}

RATIO = 15                     # grams of water per gram of coffee
DOSES = (10, 40)
TASTES = ("BALANCED", "SWEETER", "BRIGHTER")
TASTE_SPLIT = ((5, 7), (4, 8), (7, 5))          # the first 40 % in twelfths: 50/70, 40/80, 70/50 g for 20 g
STRENGTHS = ("LIGHT", "MEDIUM", "STRONG")
STRENGTH_POURS = (2, 3, 4)                      # pours in the last 60 %
OPT_TASTE = ("balanced", "sweeter", "brighter")
OPT_STRENGTH = ("light", "medium", "strong")
PRE_S = 3                      # warning beep this long before a pour
DONE_AT = 210                  # the brew is over at 3:30
NOW_S = 6                      # a pour counts as "now" this long after it is due
HINT_S, OPT_EVERY = 5, 5
ACCENT = SYS_ORANGE
TRACK = tuple(v // 5 for v in ACCENT)
FIELDS = ("dose", "taste", "strength")

def schedule(dose, taste, strength):
    """[(start second, grams of this pour, scale weight after it), ...] for the 4:6 method."""
    total = dose * RATIO
    first = int(total * 0.4 + 0.5)
    a, _ = TASTE_SPLIT[taste]
    p1 = int(first * a / 12.0 + 0.5)
    amounts = [p1, first - p1]
    n = STRENGTH_POURS[strength]
    rest = total - first
    amounts += [rest // n + (1 if i >= n - rest % n else 0) for i in range(n)]
    gap = 45 if n <= 3 else 30
    times = [0, 45] + [90 + k * gap for k in range(n)]
    out, cum = [], 0
    for t, g in zip(times, amounts):
        cum += g
        out.append((t, g, cum))
    return out

def fmt(secs):
    return "%d:%02d" % (secs // 60, secs % 60)

class App:
    def __init__(self, clock=time.monotonic, persist=True, beeper=None, options=None):
        self.clock, self.persist = clock, persist
        self.beeper = beep if beeper is None else beeper
        self.options = options if options is not None else (load_options if persist else None)
        d = {"dose": 20, "taste": 0, "strength": 1, "beep": True, "opt": ""}
        self.s = load_settings(d) if persist else dict(d)
        self._valid()
        self.sel, self.opt_at = 0, -1e9
        self.hint_until = clock() + 8
        self._sync()
        self._reset()
    def start(self): pass
    def stop(self): pass
    def _valid(self):
        s = self.s
        s["dose"] = max(DOSES[0], min(DOSES[1], s["dose"] if isinstance(s["dose"], int) else 20))
        s["taste"] = s["taste"] if s["taste"] in (0, 1, 2) else 0
        s["strength"] = s["strength"] if s["strength"] in (0, 1, 2) else 1
    def _sync(self):
        """Take the store page's options when they changed since they were last taken (keys may override them)."""
        self.opt_at = self.clock()
        if self.options is None:
            return
        try:
            o = self.options({"dose": 20, "taste": "balanced", "strength": "medium", "beep": True})
            sig = json.dumps(o, sort_keys=True)
        except Exception:
            return
        if sig == self.s["opt"]:
            return
        self.s["opt"] = sig
        try:
            self.s["dose"] = int(o["dose"])
        except (TypeError, ValueError):
            pass
        if o["taste"] in OPT_TASTE:
            self.s["taste"] = OPT_TASTE.index(o["taste"])
        if o["strength"] in OPT_STRENGTH:
            self.s["strength"] = OPT_STRENGTH.index(o["strength"])
        self.s["beep"] = bool(o["beep"])
        self._valid()
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _reset(self):
        self.started, self.running, self.acc, self.t0 = False, False, 0.0, 0.0
        self.total, self.fired, self.flash_until = None, set(), 0.0
        self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
    def elapsed(self):
        return self.acc + (self.clock() - self.t0 if self.running else 0.0)
    def _beep(self, *tones):
        if self.s["beep"]:
            self.beeper(*tones)
    def _finish(self):
        self.total, self.acc, self.running = int(min(self.elapsed(), DONE_AT)), 0.0, False
        self.flash_until = self.clock() + 3
        self.fired.add("end")
        self._beep((1568, 150), (1175, 150), (1568, 300))
    def _adjust(self, step, wrap):
        f = FIELDS[self.sel]
        if f == "dose":
            v = self.s["dose"] + step
            lo, hi = DOSES
            self.s["dose"] = (lo if v > hi else hi if v < lo else v) if wrap else max(lo, min(hi, v))
        else:
            self.s[f] = (self.s[f] + step) % 3
        self._save()
        self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
    def on_key(self, key):
        self.hint_until = self.clock() + HINT_S
        if key == "F9":
            if self.total is not None:
                self._reset()
            elif not self.started:
                self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
                self.started, self.running, self.t0 = True, True, self.clock()
                self.fired.add(("pour", 0))
                self._beep((1175, 180), (1568, 220))
            elif self.elapsed() >= self.plan[-1][0] + NOW_S and self.running:
                self._finish()                                  # drained: the brew is over
            elif self.running:
                self.acc, self.running = self.elapsed(), False
            else:
                self.t0, self.running = self.clock(), True
        elif key == "F16" or (key == "F11" and self.started):
            self._reset()
        elif not self.started:
            if key == "F11" or key == "F14":
                self.sel = (self.sel + 1) % len(FIELDS)
            elif key == "F15":
                self.sel = (self.sel - 1) % len(FIELDS)
            elif key == "F10":
                self._adjust(1, True)
            elif key == "F13":
                self._adjust(-1, True)
    def _tick(self, e):
        """Beeps: 3 s before each pour and at it. Each one once; a beep long overdue (after a pause) stays quiet."""
        due = []
        for i, (t, _, _) in enumerate(self.plan):
            if i:
                due += [(t - PRE_S, ("pre", i)), (t, ("pour", i))]
        play = None
        for t, ev in due:
            if ev not in self.fired and t <= e:
                self.fired.add(ev)
                if e - t < 1.5:
                    play = ev
        if play:
            if play[0] == "pre":
                self._beep((880, 120))
            else:
                self._beep((1175, 180), (1568, 220))
        if e >= DONE_AT and self.total is None:
            self._finish()
    def snapshot(self):
        now = self.clock()
        hint = now < self.hint_until
        base = dict(dose=self.s["dose"], taste=self.s["taste"], strength=self.s["strength"], hint=hint,
                    water=self.s["dose"] * RATIO, pours=len(self.plan), plan=[c for _, _, c in self.plan])
        if self.total is not None:
            base.update(phase="done", secs=self.total, flash=now < self.flash_until and int(now * 2) % 2 == 0)
            return base
        if not self.started:
            if now - self.opt_at >= OPT_EVERY:
                self._sync()
                self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
            base.update(phase="setup", sel=self.sel, dose=self.s["dose"], taste=self.s["taste"],
                        strength=self.s["strength"], water=self.s["dose"] * RATIO, pours=len(self.plan),
                        plan=[c for _, _, c in self.plan])
            return base
        e = self.elapsed()
        if self.running:
            self._tick(e)
            if self.total is not None:
                return self.snapshot()
        secs = int(e)
        i = max(k for k, (t, _, _) in enumerate(self.plan) if t <= e)
        t_i, grams, cum = self.plan[i]
        if i + 1 < len(self.plan):
            nxt = self.plan[i + 1][0]
            left = max(0, int(nxt - e + 0.999))
            base.update(phase="brew", pour=i + 1, target=cum, grams=grams, left=left,
                        frac=round(left / float(nxt - t_i), 2), upcoming=[c for _, _, c in self.plan[i + 1:]],
                        now=e - t_i < NOW_S)
        else:
            left = max(0, int(DONE_AT - e + 0.999))
            base.update(phase="drawdown" if e >= t_i + NOW_S else "brew", pour=i + 1, target=cum, grams=grams,
                        left=left, frac=round(left / float(DONE_AT - t_i), 2), upcoming=[], now=e - t_i < NOW_S)
        base.update(secs=secs, running=self.running)
        return base

# ---------------------------------------------------------------- drawing
def hint_line(s):
    own = INS_KEYS
    if s["phase"] == "setup":
        return "%s GO  %s PICK  %s SET" % (ins_label("F9", own), "INS+▲▼", "INS+<>")
    if s["phase"] == "done":
        return "%s NEW BREW" % ins_label("F9", own)
    if s["phase"] == "drawdown":
        return "%s DRAINED  INS+BKSP RESET" % ins_label("F9", own)
    return "%s %s  INS+BKSP RESET" % (ins_label("F9", own), "PAUSE" if s["running"] else "GO")

def render_setup(cv, s):
    header(cv, "4:6 BREW", ACCENT, "SETUP")
    rows = (("DOSE", "%d G" % s["dose"]), ("TASTE", TASTES[s["taste"]]), ("STRENGTH", STRENGTHS[s["strength"]]))
    for k, (name, val) in enumerate(rows):
        y = 13 + k * 15
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 13, 5, GRAY6)
        if k == s["sel"]:
            cv.rframe(X0 + 1, y, X1 - X0 - 1, 13, 5, ACCENT, 1.2)
        draw_smooth(cv, name, L + 3, y + 3, 7, LABEL2 if k != s["sel"] else LABEL, 0.15)
        rsmooth(cv, val, R - 3, y + 2, 9, ACCENT if k == s["sel"] else LABEL, 0.16)
    summary = "%d G WATER  %d POURS" % (s["water"], s["pours"])
    csmooth(cv, summary, 60, fit_size(summary, R - L, [8, 7]), LABEL, 0.15)
    if s["hint"]:
        footer(cv, hint_line(s))
    else:
        line = " ".join(str(c) for c in s["plan"])
        csmooth(cv, line, 77, 7, GRAY1, 0.15)

def render_brew(cv, s):
    dd = s["phase"] == "drawdown"
    paused = not s["running"]
    header(cv, "DRAWDOWN" if dd else "POUR %d/%d" % (s["pour"], s["pours"]), ACCENT,
           "PAUSED" if paused else "%d G" % s["dose"], SYS_ORANGE if paused else LABEL2)
    cx, cy, r = 41, 39, 16
    cv.ring(cx, cy, r, 4, TRACK)
    col = (LABEL if dd else ACCENT) if not paused else GRAY2
    cv.ring(cx, cy, r, 4, col, s["frac"])
    num = str(s["left"])
    csmooth(cv, num, cy - 7, 14, LABEL if not paused else LABEL2, 0.17, cx)
    rx = 66
    draw_smooth(cv, fmt(s["secs"]), rx, 13, 20, LABEL if not paused else LABEL2, 0.17)
    if dd:
        draw_smooth(cv, "%d G" % s["target"], rx, 38, 11, LABEL, 0.16)
        draw_smooth(cv, "LET IT DRAIN", rx, 53, 7, LABEL2, 0.15)
    else:
        tgt = "TO %d G" % s["target"]
        draw_smooth(cv, tgt, rx, 38, fit_size(tgt, R - rx, [11, 10, 9]), LABEL, 0.16)
        draw_smooth(cv, "POUR %d G" % s["grams"], rx, 53, 8, ACCENT if s["now"] else LABEL2, 0.15)
    if s["upcoming"]:
        line = "NEXT " + "  ".join(str(c) for c in s["upcoming"][:4])
        draw_smooth(cv, line, L, 64, fit_size(line, R - L, [8, 7]), GRAY1, 0.15)
    else:
        draw_smooth(cv, "UNTIL 3:30" if dd else "LAST POUR", L, 64, 8, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, hint_line(s))
    else:
        footer(cv, "%s  %s" % (TASTES[s["taste"]], STRENGTHS[s["strength"]]), GRAY2)

def render_done(cv, s):
    fg, sub, col = LABEL, LABEL2, SYS_GREEN
    if s["flash"]:
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        fg = sub = col = BLACK
    header(cv, "DONE", col, "TOTAL", sub)
    t = fmt(s["secs"])
    csmooth(cv, t, 17, 30, fg, 0.17)
    line = "%d G WATER  %d G COFFEE" % (s["water"], s["dose"])
    csmooth(cv, line, 56, fit_size(line, R - L, [8, 7]), sub, 0.15)
    if s["hint"] or s["flash"]:
        footer(cv, hint_line(s), sub if s["flash"] else GRAY1)
    else:
        footer(cv, "%s  %s" % (TASTES[s["taste"]], STRENGTHS[s["strength"]]), GRAY2)

def render(s):
    cv = Canvas()
    if s["phase"] == "setup":
        render_setup(cv, s)
    elif s["phase"] == "done":
        render_done(cv, s)
    else:
        render_brew(cv, s)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(c, persist=False, beeper=lambda *t: None)
    a.sel = 1
    one = a.snapshot()
    c.t += 10
    a.on_key("F9"); c.t += 62.4
    a.hint_until = 0
    two = a.snapshot()
    c.t += 140
    a.on_key("F9")
    a.flash_until = 0; a.hint_until = 0
    three = a.snapshot()
    return [("1_setup.png", one), ("2_pour.png", two), ("3_done.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # schedule maths for every dose, taste and strength
    for dose in range(DOSES[0], DOSES[1] + 1):
        for taste in range(3):
            for strength in range(3):
                p = schedule(dose, taste, strength)
                total = dose * RATIO
                tag = "%d/%d/%d" % (dose, taste, strength)
                if len(p) != 2 + STRENGTH_POURS[strength] or p[-1][2] != total or sum(g for _, g, _ in p) != total:
                    check("schedule " + tag, p, "sums to %d" % total)
                if p[1][2] != int(total * 0.4 + 0.5):
                    check("40 % " + tag, p[1][2], int(total * 0.4 + 0.5))
                if [t for t, _, _ in p] != sorted(set(t for t, _, _ in p)) or p[-1][0] > 180 or p[0][0] != 0:
                    check("times " + tag, [t for t, _, _ in p], "rising, last <= 180")
                rest = [g for _, g, _ in p[2:]]
                if max(rest) - min(rest) > 1 or min(g for _, g, _ in p) <= 0:
                    check("even 60 % " + tag, rest, "even")
    check("20 g balanced medium", schedule(20, 0, 1),
          [(0, 50, 50), (45, 70, 120), (90, 60, 180), (135, 60, 240), (180, 60, 300)])
    check("20 g sweeter", [g for _, g, _ in schedule(20, 1, 1)][:2], [40, 80])
    check("20 g brighter", [g for _, g, _ in schedule(20, 2, 1)][:2], [70, 50])
    check("light", [(t, g) for t, g, _ in schedule(20, 0, 0)], [(0, 50), (45, 70), (90, 90), (135, 90)])
    check("strong", [(t, g) for t, g, _ in schedule(20, 0, 2)],
          [(0, 50), (45, 70), (90, 45), (120, 45), (150, 45), (180, 45)])
    check("30 g balanced", [g for _, g, _ in schedule(30, 0, 1)], [75, 105, 90, 90, 90])
    check("odd dose sums", [g for _, g, _ in schedule(13, 0, 0)], [32, 46, 58, 59])
    # setup keys
    c = FakeClock(); beeps = []
    a = App(c, persist=False, beeper=lambda *t: beeps.append(t))
    s = a.snapshot()
    check("setup", (s["phase"], s["dose"], s["water"], s["pours"], s["plan"]), ("setup", 20, 300, 5, [50, 120, 180, 240, 300]))
    a.on_key("F10")
    check("dose +", a.s["dose"], 21)
    a.on_key("F13"); a.on_key("F13")
    check("dose -", a.s["dose"], 19)
    for _ in range(21):
        a.on_key("F10")
    check("dose up to 40", a.s["dose"], 40)
    a.on_key("F10")
    check("dose wraps", a.s["dose"], 10)
    a.on_key("F13")
    check("dose wraps down", a.s["dose"], 40)
    a.on_key("F14"); a.on_key("F10")
    check("taste next", (a.sel, a.s["taste"]), (1, 1))
    a.on_key("F13"); a.on_key("F13")
    check("taste wraps", a.s["taste"], 2)
    a.on_key("F15"); a.on_key("F15")
    check("select wraps up", a.sel, 2)
    a.on_key("F10")
    check("strength", (a.s["strength"], a.snapshot()["pours"]), (2, 6))
    a.on_key("F11")
    check("spare F11 picks the next setting", a.sel, 0)
    a.s.update(dose=20, taste=0, strength=1); a.plan = schedule(20, 0, 1)
    # brewing, timing and beeps
    a.on_key("F9")
    check("start beeps the first pour", len(beeps), 1)
    s = a.snapshot()
    check("pour 1", (s["phase"], s["pour"], s["target"], s["grams"], s["left"], s["upcoming"]),
          ("brew", 1, 50, 50, 45, [120, 180, 240, 300]))
    a.on_key("F10"); a.on_key("F14")
    check("settings locked while brewing", (a.s["dose"], a.sel), (20, 0))
    c.t += 41.5; a.snapshot()
    check("no beep yet", len(beeps), 1)
    c.t += 0.6; a.snapshot()
    check("3 s warning", (len(beeps), beeps[-1]), (2, ((880, 120),)))
    c.t += 0.6; a.snapshot()
    check("warning only once", len(beeps), 2)
    c.t += 2.5; s = a.snapshot()
    check("pour 2", (len(beeps), s["pour"], s["target"], s["grams"], s["now"]), (3, 2, 120, 70, True))
    a.on_key("F9"); c.t += 300; s = a.snapshot()
    check("pause holds", (s["secs"], s["running"], len(beeps)), (45, False, 3))
    a.on_key("F9"); c.t += 46; s = a.snapshot()
    check("resume", (s["secs"], s["pour"], s["target"], s["left"]), (91, 3, 180, 44))
    a.on_key("F9"); c.t += 200; a.on_key("F9")
    c.t += 50; s = a.snapshot()
    check("long pause: overdue beeps stay quiet", (s["pour"], len(beeps)), (4, 4))
    c.t += 40; s = a.snapshot()
    check("last pour", (s["pour"], s["target"], s["upcoming"], s["phase"], len(beeps)), (5, 300, [], "brew", 5))
    c.t += 10; s = a.snapshot()
    check("drawdown", (s["phase"], s["left"]), ("drawdown", 19))
    c.t += 25; s = a.snapshot()
    check("done at 3:30", (s["phase"], s["secs"]), ("done", 210))
    check("done beep", beeps[-1], ((1568, 150), (1175, 150), (1568, 300)))
    a.on_key("F9")
    check("INS after done: new brew", a.snapshot()["phase"], "setup")
    # finishing the drawdown by hand, reset, beep off
    a.on_key("F9"); c.t += 195
    a.on_key("F9"); s = a.snapshot()
    check("drained early", (s["phase"], s["secs"]), ("done", 195))
    a.on_key("F16")
    check("reset", (a.snapshot()["phase"], a.started), ("setup", False))
    a.on_key("F9"); c.t += 20; a.on_key("F11")
    check("spare F11 resets a brew", a.snapshot()["phase"], "setup")
    n = len(beeps); a.s["beep"] = False
    a.on_key("F9"); c.t += 45; a.snapshot()
    check("beep off", len(beeps), n)
    # options from the store page
    opts = {"dose": 18, "taste": "brighter", "strength": "strong", "beep": True}
    b = App(c, persist=False, beeper=lambda *t: None, options=lambda d: dict(d, **opts))
    check("options", (b.s["dose"], b.s["taste"], b.s["strength"]), (18, 2, 2))
    b.on_key("F10")
    c.t += 10; b.snapshot()
    check("keys win until the options change", b.s["dose"], 19)
    opts["dose"] = 25; c.t += 10; b.snapshot()
    check("changed options apply", b.s["dose"], 25)
    opts["dose"] = 400; c.t += 10; b.snapshot()
    check("options are clamped", b.s["dose"], 40)
    bad = App(c, persist=False, beeper=lambda *t: None, options=lambda d: 1 / 0)
    check("broken options", bad.s["dose"], 20)
    for _, sn in previews():
        render(sn)
    for st in range(3):
        d = App(c, persist=False, beeper=lambda *t: None)
        d.s["strength"] = st; d.plan = schedule(20, 0, st)
        d.on_key("F9")
        for k in range(0, 240, 5):
            c.t += 5; render(d.snapshot())
        d.on_key("F9"); render(d.snapshot())
    print("coffee46 sim:", "ok" if ok else "FAILED")
    return ok
