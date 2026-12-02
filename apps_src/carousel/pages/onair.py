"""ROG AZOTH II on-air sign.

A status sign for the people walking past your desk: ON AIR, IN A MEETING, FOCUS, FREE, or BACK SOON with a
countdown. You set it by hand; it remembers the state across restarts and shows since when it has been showing.
Keys (only these are swallowed, normal typing is untouched):
  F9 next state   F10 BACK SOON, each press adds 5 minutes (up to 3 hours)   F11 back to FREE   F12 quit
The sign is manual on purpose: it does not look at the microphone, the camera or the calendar.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# (lines of the sign, colour)
STATES = ((("ON AIR",), SYS_RED), (("IN A", "MEETING"), SYS_ORANGE), (("FOCUS",), SYS_PURPLE), (("FREE",), SYS_GREEN),
          (("BACK SOON",), SYS_CYAN))
FREE, BACK = 3, 4
STEP_S, MAX_S = 300, 3 * 3600

def clock_text(t):
    try:
        return time.strftime("%H:%M", time.localtime(t))
    except (OverflowError, OSError, ValueError):
        return "--:--"

def clean(d):
    """Saved data -> (state, since when, when BACK SOON runs out)."""
    d = d if isinstance(d, dict) else {}
    def stamp(v):
        return float(v) if type(v) in (int, float) and 1 <= v <= 1e11 else 0.0
    state = d["state"] if type(d.get("state")) is int and 0 <= d["state"] < len(STATES) else FREE
    return state, stamp(d.get("since")), stamp(d.get("back")) if state == BACK else 0.0

class App:
    def __init__(self, now=time.time, mono=time.monotonic, clock=clock_text, persist=True, saved=None):
        self.now, self.mono, self.clock, self.persist = now, mono, clock, persist
        d = {"state": FREE, "since": 0.0, "back": 0.0}
        self.state, self.since, self.back = clean(saved if saved is not None else load_settings(d) if persist else d)
        t = now()
        if not 0 < self.since <= t:                            # never set, or the clock was set back
            self.since = t
        self.back = min(self.back, t + MAX_S)
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def saved_state(self):
        return {"state": self.state, "since": float(self.since), "back": float(self.back)}
    def _set(self, state, t):
        if state != self.state:
            self.state, self.since = state, t
            self.back = t + STEP_S if state == BACK else 0.0
    def on_key(self, key):
        t = self.now()
        if key == "F9":
            self._set((self.state + 1) % len(STATES), t)
        elif key == "F10":
            if self.state != BACK:
                self._set(BACK, t)
            else:                                              # more time; a countdown that ran out starts from now
                self.back = min(max(self.back, t) + STEP_S, t + MAX_S)
        elif key == "F11":
            self._set(FREE, t)
        self.hint_until = self.mono() + 5
        if self.persist:
            save_settings(self.saved_state())
    def snapshot(self):
        t, left = self.now(), self.hint_until - self.mono()
        mins = int(math.ceil((self.back - t) / 60.0)) if self.state == BACK else -1
        return dict(state=self.state, since=self.clock(self.since), left=max(0, mins),
                    hint=0 if left <= 0 else 2 if left <= 2.5 else 1)

def left_text(mins):
    if mins <= 0:
        return "ANY MINUTE"
    return "%d MIN" % mins if mins < 60 else "%d:%02d H" % divmod(mins, 60)

def fit_hint(*options):
    """The first of the hints that fits the footer line (the last one if none does)."""
    return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

def render(s):
    cv = Canvas()
    lines, colour = STATES[s["state"] if 0 <= s["state"] < len(STATES) else FREE]
    header(cv, "STATUS", colour, "SINCE " + s["since"])
    x, y, w, h = X0 + 1, 13, X1 - X0 - 1, 61
    cv.rrect(x, y, w, h, 8, tuple(v // 6 for v in colour))     # a dark tint and a bright edge: no bright block for hours
    cv.rframe(x, y, w, h, 8, colour, 2.0)
    if s["state"] == BACK:
        csmooth(cv, lines[0], 22, fit_size(lines[0], w - 14, (15, 14, 13, 12), 0.18), colour, 0.18)
        text = left_text(s["left"])
        csmooth(cv, text, 46, fit_size(text, w - 14, (17, 15, 13), 0.17), LABEL, 0.17)
    elif len(lines) == 1:
        size = fit_size(lines[0], w - 16, (28, 26, 24, 22, 20, 18), 0.19)
        csmooth(cv, lines[0], y + (h - size) // 2, size, colour, 0.19)
    else:
        csmooth(cv, lines[0], 21, 14, colour, 0.18)
        csmooth(cv, lines[1], 43, fit_size(lines[1], w - 14, (22, 20, 18, 16), 0.19), colour, 0.19)
    nxt, back, free = (ins_label(k) for k in ("F9", "F10", "F11"))
    if s["hint"] == 1:
        footer(cv, fit_hint("%s NEXT  %s FREE" % (nxt, free), "%s NEXT %s FREE" % (nxt, free)))
    elif s["hint"]:
        footer(cv, fit_hint("%s BACK SOON +5" % back, "%s BACK +5 MIN" % back))
    return cv

class Fake:
    def __init__(self, hour=14.0):
        self.t, self.m = 20789 * 86400 + hour * 3600, 500.0
    def go(self, secs):
        self.t += secs; self.m += secs
    def clock(self, t):
        return "%02d:%02d" % (t % 86400 // 3600, t % 3600 // 60)
    def app(self, saved=None):
        return App(lambda: self.t, lambda: self.m, self.clock, persist=False, saved=saved)

def previews():
    f = Fake(14.1)
    a = f.app({"state": 0, "since": f.t - 1500.0, "back": 0.0})
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F9"); a.hint_until = 0
    two = a.snapshot()
    f.go(2400); a.on_key("F10"); a.on_key("F10"); a.on_key("F10"); f.go(200); a.hint_until = 0
    return [("1_on_air.png", one), ("2_meeting.png", two), ("3_back_soon.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    f = Fake(); a = f.app()
    check("fresh start: free, since now", a.snapshot(), dict(state=FREE, since="14:00", left=0, hint=1))
    f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
    f.go(3); check("then no hint", a.snapshot()["hint"], 0)
    f.go(591); a.on_key("F9")
    s = a.snapshot()
    check("F9 goes on to BACK SOON with five minutes", (s["state"], s["since"], s["left"], left_text(s["left"])),
          (BACK, "14:10", 5, "5 MIN"))
    f.go(61)
    check("the countdown runs in whole minutes, rounded up", a.snapshot()["left"], 4)
    a.on_key("F10"); a.on_key("F10")
    s = a.snapshot()
    check("F10 adds five minutes each; since does not move", (s["left"], s["since"]), (14, "14:10"))
    f.go(14 * 60)
    s = a.snapshot()
    check("run out: the sign stays", (s["state"], s["left"], left_text(s["left"])), (BACK, 0, "ANY MINUTE"))
    f.go(1200); a.on_key("F10")
    check("more time after it ran out counts from now", a.snapshot()["left"], 5)
    for _ in range(60):
        a.on_key("F10")
    s = a.snapshot()
    check("at most three hours", (s["left"], left_text(s["left"]), left_text(75)), (180, "3:00 H", "1:15 H"))
    seq = []
    for _ in range(5):
        a.on_key("F9"); seq.append(STATES[a.snapshot()["state"]][0][-1])
    check("F9 cycles the five signs", seq, ["ON AIR", "MEETING", "FOCUS", "FREE", "BACK SOON"])
    a.on_key("F11"); t0 = a.since
    check("F11: free, the countdown is gone", (a.state, a.back, a.snapshot()["left"]), (FREE, 0.0, 0))
    f.go(600); a.on_key("F11")
    check("F11 when already free keeps since", a.since, t0)
    a.on_key("F10")
    check("F10 from any sign: BACK SOON, 5 min", (a.state, a.snapshot()["left"]), (BACK, 5))
    # remembered
    st = json.loads(json.dumps(a.saved_state()))
    f.go(120); b = f.app(st)
    s = b.snapshot()
    check("a restart keeps sign, since and countdown", (s["state"], s["since"], s["left"]), (BACK, a.snapshot()["since"], 3))
    f.go(-7200); c = f.app(st)
    s = c.snapshot()
    check("the clock set back: since is now, the countdown is capped",
          (s["since"], s["left"] <= 180, c.since), (f.clock(f.t), True, f.t))
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"state": 9, "since": "x", "back": None},
                              {"state": True, "since": float("nan"), "back": float("inf")}, {"state": 2, "back": 5e9})],
          [(FREE, 0.0, 0.0)] * 5 + [(2, 0.0, 0.0)])
    check("a good save is kept", clean({"state": 4, "since": 1e9, "back": 1e9 + 300}), (4, 1e9, 1e9 + 300))
    check("clock text", clock_text(time.mktime((2026, 12, 2, 9, 5, 0, 0, 0, -1))), "09:05")
    check("every line fits the sign", [l for ls, _ in STATES for l in ls if smooth_width(l, 12, 0.19) > 103], [])
    d = App(persist=False)
    check("without arguments", d.snapshot()["state"], FREE)
    render(d.snapshot())
    for state in range(len(STATES)):
        for extra in (dict(), dict(hint=1), dict(hint=2), dict(left=0), dict(left=180), dict(left=7)):
            render(dict(s, state=state, **extra))
    render(dict(s, state=99))
    for _, sn in previews():
        render(sn)
    print("onair sim:", "ok" if ok else "FAILED")
    return ok
