"""ROG AZOTH II dice and coin.

Rolls one, two or three six-sided dice (drawn as faces with pips, with their sum), a twenty-sided die, a coin,
or a number from 1 to 100. The last five results of the mode on screen are listed below it.
Keys (only these are swallowed, normal typing is untouched):
  F9 roll / flip   F10 next mode   F11 previous mode   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11"}
MODES = ("1 DIE", "2 DICE", "3 DICE", "D20", "COIN", "1-100")
COIN, KEEP = 4, 5

class App:
    def __init__(self, rng=None, mono=time.monotonic, persist=True, saved=None):
        self.rng, self.mono, self.persist = rng or random.Random(), mono, persist
        d = saved if saved is not None else load_settings({"mode": 0}) if persist else {}
        m = d.get("mode") if isinstance(d, dict) else None
        self.mode = m if type(m) is int and 0 <= m < len(MODES) else 0
        n = len(MODES)
        self.vals = [None] * n                 # per mode: what the latest roll shows (the dice, the number, 1 = heads)
        self.hist = [[] for _ in range(n)]     # per mode: the latest results, newest first
        self.count, self.total = [0] * n, [0] * n
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def roll(self):
        m, r = self.mode, self.rng
        if m <= 2: vals = [r.randint(1, 6) for _ in range(m + 1)]
        elif m == 3: vals = [r.randint(1, 20)]
        elif m == COIN: vals = [r.randint(0, 1)]
        else: vals = [r.randint(1, 100)]
        res = sum(vals)
        self.vals[m] = vals
        self.hist[m] = [res] + self.hist[m][:KEEP - 1]
        self.count[m] += 1
        self.total[m] += res
        return res
    def on_key(self, key):
        if key == "F9":
            self.roll()
        elif key in ("F10", "F11"):
            self.mode = (self.mode + (1 if key == "F10" else -1)) % len(MODES)
            if self.persist:
                save_settings({"mode": self.mode})
        self.hint_until = self.mono() + 5
    def snapshot(self):
        m = self.mode
        n, total = self.count[m], self.total[m]
        if not n:
            stat = ""
        elif m == COIN:
            stat = "HEADS %d  TAILS %d" % (total, n - total)
            stat = stat if len(stat) <= 19 else "H %d  T %d" % (total, n - total)
        else:
            stat = "AVERAGE %.1f" % (total / n)
        hist = ["HT"[1 - v] if m == COIN else str(v) for v in self.hist[m]]
        return dict(mode=m, vals=self.vals[m], hist=hist, n=n, stat=stat, hint=self.mono() < self.hint_until)

ACCENT, GOLD, SILVER = SYS_PURPLE, SYS_YELLOW, (200, 206, 218)
SPOTS = {1: ((1, 1),), 2: ((0, 0), (2, 2)), 3: ((0, 0), (1, 1), (2, 2)), 4: ((0, 0), (2, 0), (0, 2), (2, 2)),
         5: ((0, 0), (2, 0), (1, 1), (0, 2), (2, 2)), 6: ((0, 0), (2, 0), (0, 1), (2, 1), (0, 2), (2, 2))}

def die(cv, x, y, sz, n):
    """A die face sz pixels square with n pips: a dark rounded face with a light rim, so that no large bright block
    stays on the screen. 1 and 4 are red, as on the dice used in Taiwan. n = 0 draws an empty, dim face."""
    cv.rrect(x, y, sz, sz, sz * 0.22, GRAY6)
    cv.rframe(x, y, sz, sz, sz * 0.22, GRAY1 if n else GRAY4, 1.5)
    off, r = sz * 0.26, sz * 0.07 + 0.3
    pos = (off, sz / 2.0, sz - off)
    for px, py in SPOTS.get(n, ()):
        cv.dot(x + pos[px], y + pos[py], r * (1.5 if n == 1 else 1), SYS_RED if n in (1, 4) else LABEL)

def coin(cv, cx, cy, side):
    """A coin: 1 heads (gold), 0 tails (silver), None not flipped yet."""
    col = GRAY3 if side is None else GOLD if side else SILVER
    cv.dot(cx, cy, 21, tuple(c // 5 for c in col))
    cv.ring(cx, cy, 19.5, 2.5, col)
    csmooth(cv, "?" if side is None else "TH"[side], int(cy) - 9, 18, col, 0.17, cx)

def render(s):
    cv = Canvas()
    m, vals = s["mode"], s["vals"]
    header(cv, MODES[m], ACCENT, "#%d" % s["n"] if s["n"] else "")    # the number of the roll shows that F9 did something
    if m == 0:
        die(cv, CX - 23, 13, 46, vals[0] if vals else 0)
    elif m <= 2:
        gap = 10 if m == 1 else 6
        x = CX - ((m + 1) * 30 + m * gap) // 2
        for i in range(m + 1):
            die(cv, x + i * (30 + gap), 13, 30, vals[i] if vals else 0)
        if vals:
            total = str(sum(vals))
            x = CX - (smooth_width("SUM", 8, 0.15) + 5 + smooth_width(total, 13, 0.16)) // 2
            draw_smooth(cv, "SUM", x, 51, 8, LABEL2, 0.15)
            draw_smooth(cv, total, x + smooth_width("SUM", 8, 0.15) + 5, 46, 13, LABEL, 0.16)
    elif m == COIN:
        coin(cv, L + 24.5, 36.5, vals[0] if vals else None)
        if vals:
            word = "HEADS" if vals[0] else "TAILS"
            size = fit_size(word, R - L - 55, (14, 12, 10), 0.16)
            draw_smooth(cv, word, L + 56, 37 - size // 2, size, GOLD if vals[0] else SILVER, 0.16)
    else:
        txt = str(vals[0]) if vals else "--"
        top = 20 if m == 3 else 100
        col = GRAY3 if not vals else SYS_GREEN if vals[0] == top else SYS_RED if vals[0] == 1 else LABEL
        csmooth(cv, txt, 17, 38, col, 0.16)
    if s["hist"]:                                              # the newest first and brightest, each on a small card
        for i, v in enumerate(s["hist"]):
            x = L + i * 23 + (0 if i < 3 else 1)
            cv.rrect(x, 62, 22, 12, 4, GRAY4 if i == 0 else GRAY6)
            csmooth(cv, v, 65, 7, LABEL if i == 0 else LABEL2, 0.16, x + 11)
    else:
        csmooth(cv, "%s TO %s" % (ins_label("F9", INS_KEYS), "FLIP" if m == COIN else "ROLL"), 64, 8, LABEL2, 0.15)
    if s["hint"]:
        nxt, prev = ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)      # INS+</> or INS+2/3
        mode = "INS+" + "/".join(sorted((nxt[4:], prev[4:]))) if nxt[:4] == prev[:4] == "INS+" else nxt + "/" + prev
        footer(cv, "%s %s  %s DIE" % (ins_label("F9", INS_KEYS), "FLIP" if m == COIN else "ROLL", mode))
    else:
        footer(cv, s["stat"], LABEL2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    out = []
    for name, mode, seed, rolls in (("1_three_dice.png", 2, 21, 9), ("2_coin.png", COIN, 3, 7), ("3_d20.png", 3, 19, 12)):
        a = App(random.Random(seed), FakeClock(), persist=False, saved={"mode": mode})
        for _ in range(rolls):
            a.on_key("F9")
        a.hint_until = 0
        out.append((name, a.snapshot()))
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    c = FakeClock(); a = App(random.Random(2026), c, persist=False)
    s = a.snapshot()
    check("fresh start", (s["mode"], s["vals"], s["hist"], s["n"], s["stat"], s["hint"]), (0, None, [], 0, "", True))
    render(s)
    c.t += 8.1
    check("the hint goes away", a.snapshot()["hint"], False)
    a.on_key("F9")
    check("and comes back with a key", a.snapshot()["hint"], True)
    # every mode: the right number of dice, every face turns up, nothing outside the range
    want = ((1, 1, 6), (2, 1, 6), (3, 1, 6), (1, 1, 20), (1, 0, 1), (1, 1, 100))
    for m, (dice, lo, hi) in enumerate(want):
        a = App(random.Random(2026 + m), c, persist=False, saved={"mode": m})
        faces, sums, bad = set(), set(), 0
        for i in range(3000):
            a.on_key("F9")
            s = a.snapshot()
            faces.update(s["vals"]); sums.add(sum(s["vals"]))
            bad += len(s["vals"]) != dice or s["hist"][0] != ("HT"[1 - s["vals"][0]] if m == COIN else str(sum(s["vals"])))
            bad += s["n"] != i + 1 or len(s["hist"]) != min(i + 1, KEEP)
        check("%s: faces" % MODES[m], faces, set(range(lo, hi + 1)))
        check("%s: sums" % MODES[m], sums, set(range(dice * lo, dice * hi + 1)))
        check("%s: the result is the sum, the list holds the last five" % MODES[m], bad, 0)
        render(s)
    # the list of results
    a = App(random.Random(1), c, persist=False, saved={"mode": 1})
    got = []
    for _ in range(8):
        got.insert(0, a.roll())
    s = a.snapshot()
    check("newest first, five kept", (s["hist"], s["n"]), ([str(v) for v in got[:5]], 8))
    check("the average", s["stat"], "AVERAGE %.1f" % (sum(got) / 8))
    check("the sum on screen", sum(s["vals"]), got[0])
    a.on_key("F10")
    s = a.snapshot()
    check("every mode has its own results", (s["mode"], s["vals"], s["hist"], s["n"]), (2, None, [], 0))
    a.on_key("F11")
    check("and they are still there on the way back", a.snapshot()["hist"], [str(v) for v in got[:5]])
    a.on_key("F11"); a.on_key("F11")
    check("F11 wraps to the last mode", a.mode, len(MODES) - 1)
    a.on_key("F10")
    check("F10 wraps to the first", a.mode, 0)
    seen = []
    for _ in MODES:
        seen.append(a.mode); a.on_key("F10")
    check("F10 visits every mode", (seen, a.mode), (list(range(len(MODES))), 0))
    b = App(random.Random(4), c, persist=False, saved={"mode": COIN})
    for _ in range(40): b.on_key("F9")
    s = b.snapshot()
    heads = b.total[COIN]
    check("the coin counts heads and tails", (s["stat"], 0 < heads < 40, set(s["hist"]) <= {"H", "T"}),
          ("HEADS %d  TAILS %d" % (heads, 40 - heads), True, True))
    b.count[COIN], b.total[COIN] = 30000, 14000
    check("big counts still fit the line", (b.snapshot()["stat"], len(b.snapshot()["stat"]) <= 19), ("H 14000  T 16000", True))
    check("the same seed gives the same rolls",
          [App(random.Random(9), c, persist=False).roll() for _ in range(3)], [random.Random(9).randint(1, 6)] * 3)
    check("malformed save data: the first mode",
          [App(random.Random(1), c, persist=False, saved=x).mode for x in (None, [], "x", {}, {"mode": 6}, {"mode": -1},
                                                                           {"mode": "2"}, {"mode": True}, {"mode": 5})],
          [0] * 8 + [5])
    d = App(persist=False)
    d.on_key("F9")
    check("without arguments", (d.snapshot()["n"], 1 <= d.snapshot()["vals"][0] <= 6), (1, True))
    for m in range(len(MODES)):                                # every screen, before and after the first roll
        e = App(random.Random(m), c, persist=False, saved={"mode": m})
        render(e.snapshot()); e.on_key("F9"); render(e.snapshot())
        e.hint_until = 0
        render(e.snapshot())
    for v in (1, 20):
        render(dict(e.snapshot(), mode=3, vals=[v]))
    for _, sn in previews():
        render(sn)
    print("dice sim:", "ok" if ok else "FAILED")
    return ok
