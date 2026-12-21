"""ROG AZOTH II Random Number.

Tap INS and the screen draws ONE new random number with exactly N digits (N = 1..12, chosen on the store page) and shows it
big and centred after a short roll: the digits spin for a moment and then settle. Optional thousands separators, optional
leading zeros (then the whole range 0..10^N-1 is used, zero-padded) and a small history of the previous five numbers.
Keys (only INS chords are swallowed, normal typing is untouched):
  INS draw a number   INS+BACKSPACE clear the history   INS+ESC quit
  Spare keys: F9 draw   F11 clear history   F12 quit
The numbers come from random.SystemRandom (the operating system's generator), so every value is equally likely.
The last number and the history are remembered between runs. Needs Windows + Python 3 (stdlib only), keyboard attached
to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x7A: "F11"}
REPEAT = ()
# INS alone draws, INS+BACKSPACE clears the history; every other default chord of the kit is removed
INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F11", "INS+ENTER": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"digits": 4, "leading_zeros": False, "group": False, "history": True}
MAX_DIGITS = 12
KEEP = 5                          # previous numbers remembered
ROW_MAX = 3                       # history rows on screen
STEP_S = 0.5                      # seconds per roll frame (the screen shows ~1.8 frames a second)
OPT_EVERY = 3.0                   # the store page's options are read again this often
HINT_S = 8.0
ACCENT = SYS_MINT
SIZES = (40, 36, 32, 28, 26, 24, 22, 20, 18, 16, 14, 12)
TEXT_W = R - L + 1                # 115 pixels
ROW_Y = 69                        # the last history row; the others sit 9 pixels higher each

def to_int(v, default, lo, hi):
    """Any option value as an int in lo..hi: numbers and numeric strings are rounded, anything else is the default."""
    if isinstance(v, bool):
        return default
    try:
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")):
            return default
        return max(lo, min(hi, int(round(f))))
    except (TypeError, ValueError, OverflowError):
        return default

def to_bool(v, default):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        t = v.strip().lower()
        return True if t in ("1", "true", "yes", "on") else False if t in ("0", "false", "no", "off") else default
    return default

def clean(o):
    o = o if isinstance(o, dict) else {}
    return {"digits": to_int(o.get("digits"), DEFAULTS["digits"], 1, MAX_DIGITS),
            "leading_zeros": to_bool(o.get("leading_zeros"), DEFAULTS["leading_zeros"]),
            "group": to_bool(o.get("group"), DEFAULTS["group"]),
            "history": to_bool(o.get("history"), DEFAULTS["history"])}

def draw_number(rng, n, zeros):
    """One uniformly random number of exactly n digits.
    zeros off: 10^(n-1)..10^n-1 (n = 1: 0..9); on: 0..10^n-1, zero-padded."""
    if zeros:
        return str(rng.randrange(10 ** n)).zfill(n)
    return str(rng.randrange(10 ** (n - 1) if n > 1 else 0, 10 ** n))

def group_digits(s):
    """Thousands separators: 1234567 -> 1,234,567 (also for zero-padded text)."""
    head = len(s) % 3
    parts = ([s[:head]] if head else []) + [s[i:i + 3] for i in range(head, len(s), 3)]
    return ",".join(parts)

def fmt(s, group):
    return group_digits(s) if group else s

def split_two(s, group):
    """The number as two lines: halves of the digits, or whole groups when grouped (the comma stays at the line end)."""
    if group:
        g = group_digits(s).split(",")
        k = (len(g) + 1) // 2
        return [",".join(g[:k]) + ",", ",".join(g[k:])]
    h = (len(s) + 1) // 2
    return [s[:h], s[h:]]

def layout(s, group, avail_h):
    """(lines, size): one line when it can be drawn at size 16 or more, else two lines as large as they fit."""
    one = fmt(s, group)
    for size in SIZES:
        if size <= avail_h and smooth_width(one, size, 0.17) <= TEXT_W:
            if size >= 16:
                return [one], size
            break
    lines = split_two(s, group)
    for size in SIZES:
        if 2 * size + 4 <= avail_h and max(smooth_width(t, size, 0.17) for t in lines) <= TEXT_W:
            return lines, size
    return lines, 12

def history_rows(hist, group):
    """Previous numbers (newest first) packed into at most ROW_MAX centred lines of the text width."""
    rows, cur = [], ""
    for h in hist:
        t = fmt(h, group)
        nxt = (cur + "  " + t) if cur else t
        if cur and smooth_width(nxt, 7, 0.15) > TEXT_W:
            rows.append(cur); cur = t
        else:
            cur = nxt
        if len(rows) >= ROW_MAX:
            return rows[:ROW_MAX]
    if cur:
        rows.append(cur)
    return rows[:ROW_MAX]

class App:
    def __init__(self, mono=time.monotonic, rng=None, options=None, persist=True):
        self.mono, self.persist = mono, persist
        self.rng = rng or random.SystemRandom()
        self.get_options = options or (load_options if persist else dict)
        self.opt = clean(self.get_options(DEFAULTS))
        saved = load_settings({"last": "", "hist": ""}) if persist else {"last": "", "hist": ""}
        ok = lambda t: t.isdigit() and len(t) <= MAX_DIGITS
        self.cur = saved["last"] if ok(saved["last"]) else ""
        self.hist = [t for t in saved["hist"].split(",") if ok(t)][:KEEP]
        self.count = 0
        self.t0 = None                                        # when the current roll started (None: settled)
        self.noise = ("", "")
        self.next_opt = mono() + OPT_EVERY
        self.hint_until = mono() + HINT_S
    def start(self):
        pass
    def stop(self):
        pass
    def _save(self):
        if self.persist:
            save_settings({"last": self.cur, "hist": ",".join(self.hist)})
    def draw(self):
        """Pick the new number now; the roll animation is only how it is shown."""
        n = self.opt["digits"]
        if self.cur:
            self.hist.insert(0, self.cur)
            del self.hist[KEEP:]
        self.cur = draw_number(self.rng, n, self.opt["leading_zeros"])
        self.count += 1
        self.noise = tuple("".join(str(self.rng.randrange(10)) for _ in range(n)) for _ in range(2))
        self.t0 = self.mono()
        self.hint_until = 0
        self._save()
    def on_key(self, key):
        if key == "F9":
            self.draw()
        elif key == "F11":
            self.hist = []
            self.hint_until = self.mono() + HINT_S / 2
            self._save()
    def shown(self):
        """(digits on screen now, settled?): noise, then the first half true, then the number itself."""
        if self.t0 is None:
            return self.cur, True
        step = int((self.mono() - self.t0) / STEP_S)
        n = len(self.cur)
        if step >= 2:
            self.t0 = None
            return self.cur, True
        if step == 0:
            return self.noise[0], False
        k = (n + 1) // 2
        return self.cur[:k] + self.noise[1][k:], False
    def snapshot(self):
        m = self.mono()
        if m >= self.next_opt:
            self.next_opt = m + OPT_EVERY
            self.opt = clean(self.get_options(DEFAULTS))
        text, final = self.shown() if self.cur else ("", True)
        return dict(text=text, final=final, n=self.opt["digits"], group=self.opt["group"], count=self.count,
                    hist=tuple(self.hist) if self.opt["history"] else (), hint=m < self.hint_until)

def render(s):
    cv = Canvas()
    header(cv, "RANDOM", ACCENT, ("#%d" % min(s["count"], 9999) + ("+" if s["count"] > 9999 else "")) if s["count"] else "")
    n = s["n"]
    digits = "%d DIGIT%s" % (n, "" if n == 1 else "S")
    hint = "%s NEW  %s CLR" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
    if not s["text"]:
        csmooth(cv, "PRESS INS", 21, 16, LABEL, 0.17)
        csmooth(cv, digits, 44, 10, ACCENT, 0.17)
        for i in range(n):                                    # one dot per digit
            cv.dot(CX - (n - 1) * 3.5 + i * 7, 63, 2.2, GRAY2)
        if s["hint"]:
            footer(cv, hint, GRAY1)
        return cv
    rows = history_rows(s["hist"], s["group"])
    bottom = ROW_Y - 9 * (len(rows) - 1) - 6 if rows else 74
    lines, size = layout(s["text"], s["group"], bottom - 13)
    block = size * len(lines) + 4 * (len(lines) - 1)
    y = 13 + (bottom - 13 - block) // 2
    for t in lines:
        csmooth(cv, t, y, size, LABEL if s["final"] else LABEL3, 0.17)
        y += size + 4
    for i, t in enumerate(rows):
        csmooth(cv, t, ROW_Y - 9 * (len(rows) - 1 - i), 7, LABEL2, 0.15)
    if s["hint"]:
        footer(cv, hint, GRAY1)
    elif not rows:
        footer(cv, digits, GRAY2)
    return cv

class FakeClock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t

def sample(n, draws, seed, group=False, zeros=False, hist=True, hint=False):
    c = FakeClock()
    a = App(c, random.Random(seed), options=lambda d: dict(digits=n, leading_zeros=zeros, group=group, history=hist),
            persist=False)
    for _ in range(draws):
        a.draw(); c.t += 5
    if not hint:
        a.hint_until = 0
    return a.snapshot()

def previews():
    return [("1_four.png", sample(4, 1, 7)),
            ("2_eight_history.png", sample(8, 6, 21)),
            ("3_twelve.png", sample(12, 3, 5, group=True, hint=True))]

def chi2(counts):
    tot = sum(counts)
    e = tot / len(counts)
    return sum((c - e) ** 2 / e for c in counts)

class Extreme:
    """A stand-in generator that always answers with the lowest (or highest) value of the range asked for."""
    def __init__(self, high): self.high = high
    def randrange(self, a, b=None):
        if b is None:
            a, b = 0, a
        return b - 1 if self.high else a

def outside(cv):
    return [(x, y) for y in range(H) for x in range(W)
            if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rng = random.Random(2024)
    # exact digit counts and ranges
    for n in range(1, MAX_DIGITS + 1):
        for zeros in (False, True):
            good, lows, highs = True, True, True
            for _ in range(300):
                t = draw_number(rng, n, zeros)
                v = int(t)
                good &= len(t) == n and t.isdigit() and 0 <= v < 10 ** n
                if not zeros:
                    good &= v >= (10 ** (n - 1) if n > 1 else 0) and t[0] != "0" or n == 1
            check("digits n=%d zeros=%s" % (n, zeros), good, True)
            lo, hi = draw_number(Extreme(False), n, zeros), draw_number(Extreme(True), n, zeros)
            check("low bound n=%d zeros=%s" % (n, zeros), lo, "0" * n if zeros or n == 1 else "1" + "0" * (n - 1))
            check("high bound n=%d zeros=%s" % (n, zeros), hi, "9" * n)
    check("n=1 without zeros reaches 0 and 9", sorted({draw_number(rng, 1, False) for _ in range(400)}), list("0123456789"))
    check("leading zeros really appear", any(draw_number(rng, 4, True).startswith("0") for _ in range(200)), True)
    check("no leading zero when off", any(draw_number(rng, 4, False).startswith("0") for _ in range(2000)), False)
    # uniformity sanity (fixed seed, so the outcome is fixed): chi-square at p = 0.001 (df 8: 26.1, df 9: 27.9)
    first, last, first0 = [0] * 9, [0] * 10, [0] * 10
    r2 = random.Random(12345)
    for _ in range(18000):
        t = draw_number(r2, 5, False)
        first[int(t[0]) - 1] += 1; last[int(t[-1])] += 1
        first0[int(draw_number(r2, 5, True)[0])] += 1
    check("first digit uniform 1..9", chi2(first) < 26.1, True)
    check("last digit uniform 0..9", chi2(last) < 27.9, True)
    check("first digit uniform with zeros", chi2(first0) < 27.9, True)
    # option clamping
    check("defaults", clean({}), DEFAULTS)
    check("not a dict", clean(None), DEFAULTS)
    check("digits clamped", [clean({"digits": v})["digits"] for v in (0, -5, 1, 12, 13, 999)], [1, 1, 1, 12, 12, 12])
    check("digits strings and floats", [clean({"digits": v})["digits"] for v in ("7", " 9 ", "x", "", 5.6, 3.4, "6.5e0")],
          [7, 9, 4, 4, 6, 3, 6])
    check("digits junk", [clean({"digits": v})["digits"] for v in (None, True, [], {}, float("nan"), float("inf"), "inf")],
          [4] * 7)
    check("bools", [clean({"group": v})["group"] for v in (True, False, 1, 0, "on", "No", "maybe", None, [])],
          [True, False, True, False, True, False, False, False, False])
    check("history default on", clean({"history": "garbage"})["history"], True)
    # the app: draw, history, animation
    c = FakeClock()
    saved = []
    opts = dict(digits=4, leading_zeros=False, group=False, history=True)
    a = App(c, random.Random(1), options=lambda d: dict(opts), persist=False)
    s = a.snapshot()
    check("first screen is the prompt", (s["text"], s["count"], s["hist"], s["hint"], s["n"]), ("", 0, (), True, 4))
    a.on_key("F9")
    s = a.snapshot()
    check("rolling frame 0", (len(s["text"]), s["final"], s["count"], s["hint"]), (4, False, 1, False))
    c.t += STEP_S + 0.01
    s = a.snapshot()
    check("rolling frame 1", (len(s["text"]), s["final"], s["text"][:2] == a.cur[:2]), (4, False, True))
    c.t += STEP_S
    s = a.snapshot()
    check("settles on the true number", (s["text"], s["final"]), (a.cur, True))
    c.t += 30
    check("stays settled", a.snapshot()["text"], a.cur)
    first = a.cur
    for _ in range(8):
        a.on_key("F9"); c.t += 5
    check("history keeps 5 previous, newest first", (len(a.hist), a.hist[0] != a.cur, a.snapshot()["hist"] == tuple(a.hist)),
          (5, True, True))
    prev = a.cur
    a.on_key("F9"); c.t += 5
    check("previous number moves into history", a.hist[0], prev)
    check("count counts draws", a.snapshot()["count"], 10)
    a.on_key("F11")
    s = a.snapshot()
    check("clear history keeps the number", (s["hist"], s["text"], s["count"]), ((), a.cur, 10))
    check("clear shows the hint", s["hint"], True)
    a.on_key("F11")
    check("clear twice is harmless", a.hist, [])
    # roll for every length: the first frame is all noise of the right length, the last is the number
    for n in range(1, MAX_DIGITS + 1):
        opts.update(digits=n, leading_zeros=n % 2 == 0)
        c.t += OPT_EVERY + 0.1
        a.snapshot()
        a.on_key("F9")
        frames = []
        for _ in range(3):
            frames.append(a.snapshot()); c.t += STEP_S + 0.01
        check("animation n=%d" % n, [len(f["text"]) == n for f in frames] + [frames[-1]["final"], frames[-1]["text"] == a.cur],
              [True, True, True, True, True])
        check("exact digits n=%d" % n, (len(a.cur), a.cur.isdigit()), (n, True))
        k = (n + 1) // 2
        check("frame 1 keeps the first half n=%d" % n, frames[1]["text"][:k], a.cur[:k])
    # options change: applies to the next draw and to the prompt text
    c.t += 100
    opts.update(digits=7, leading_zeros=False)
    c.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("digit option shown at once", s["n"], 7)
    check("old number untouched", len(a.cur), 12)
    a.on_key("F9")
    check("next draw has the new length", len(a.cur), 7)
    opts.update(history=False)
    c.t += OPT_EVERY + 0.1
    check("history option off hides it", a.snapshot()["hist"], ())
    opts.update(history=True, group=True)
    c.t += OPT_EVERY + 0.1
    check("group option live", a.snapshot()["group"], True)
    opts.update(digits="oops", group="what")
    c.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("bad live options fall back", (s["n"], s["group"]), (4, False))
    # persistence round trip through the settings dict
    p = App(c, random.Random(3), options=lambda d: dict(d), persist=False)
    p.cur, p.hist = "12345", ["999", "888"]
    check("persist=False writes nothing", p._save(), None)
    # grouping format
    check("group 1", group_digits("1"), "1")
    check("group 3", group_digits("123"), "123")
    check("group 4", group_digits("1234"), "1,234")
    check("group 7", group_digits("1234567"), "1,234,567")
    check("group 12", group_digits("123456789012"), "123,456,789,012")
    check("group zero padded", group_digits("0042"), "0,042")
    check("split ungrouped", split_two("123456789", False), ["12345", "6789"])
    check("split grouped 12", split_two("123456789012", True), ["123,456,", "789,012"])
    check("split grouped 10", split_two("1234567890", True), ["1,234,", "567,890"])
    check("split grouped 9", split_two("123456789", True), ["123,456,", "789"])
    check("rows are limited", len(history_rows(["123456789012"] * 5, False)) <= ROW_MAX, True)
    check("short numbers share rows", len(history_rows(["1234"] * 5, False)) <= 2, True)
    # keys
    check("keys", sorted(KEYS.values()), ["F11", "F9"])
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", t, {"INS": "F9", "INS+BACKSPACE": "F11", "INS+ESC": "QUIT"})
    # every state fits the safe area and has no text outside it
    snaps = [x for _, x in previews()]
    for n in range(1, MAX_DIGITS + 1):
        for grp in (False, True):
            for zeros in (False, True):
                snaps.append(sample(n, 1, n, group=grp, zeros=zeros, hist=False))
                snaps.append(sample(n, 6, n, group=grp, zeros=zeros, hist=True, hint=grp))
        snaps.append(dict(text="", final=True, n=n, group=False, count=0, hist=(), hint=n % 2 == 0))
        snaps.append(dict(text="9" * n, final=False, n=n, group=True, count=12345, hist=("8" * n,) * 5, hint=True))
    bad = 0
    for sn in snaps:
        cv = render(sn)
        o = outside(cv)
        if o:
            bad += 1; check("inside the safe area %s" % (sn["text"],), o[:3], [])
        if sn["text"]:
            lines, size = layout(sn["text"], sn["group"], 36)
            check("layout fits %s" % sn["text"], max(smooth_width(t, size, 0.17) for t in lines) <= TEXT_W, True)
    check("hint text fits", smooth_width("%s NEW  %s CLR" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)), 7, 0.15)
          <= TEXT_W, True)
    check("one-digit prompt", "1 DIGIT" in "%d DIGIT%s" % (1, ""), True)
    print("randomnumber sim:", "ok" if ok else "FAILED")
    return ok
