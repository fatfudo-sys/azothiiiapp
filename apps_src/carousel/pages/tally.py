"""ROG AZOTH II tally counter.

Four counters, each with a label picked from a built-in list (COUNT, COFFEE, WATER, WINS ...). The selected
counter is shown with a big number, the other three in a row below it, and everything is kept between runs.
Keys (only these are swallowed, normal typing is untouched; hold F10 / F11 to count quickly):
  F9 next counter   F10 +1   F11 -1; on a counter that is already 0, a new press gives it the next label   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79, 0x7A)
INS_KEYS = {"INS": "F10", "INS+UP": "F10", "INS+DOWN": "F11", "INS+RIGHT": "F9", "INS+ENTER": "F9"}
# INS_KEYS is used when it runs on its own: INS counts, INS+DOWN (or INS+BACKSPACE) takes one off
LABELS = ("COUNT", "COFFEE", "WATER", "WINS", "LAPS", "REPS", "BUGS", "CALLS", "PAGES", "GOALS", "TEA", "TASKS",
          "STEPS", "ITEMS", "POINTS", "VISITS", "SALES", "ERRORS")      # six characters at most: three share a row
SLOTS, TOP = 4, 99999
REPEAT_S, NEW_PRESS = 0.15, 0.6        # F11 this soon after an F11 / after one that did something is the held key

def clean(d):
    """Saved data -> (counts, label numbers, selected counter). Whatever is malformed falls back to its default."""
    d = d if isinstance(d, dict) else {}
    counts, labels, sel = d.get("counts"), d.get("labels"), d.get("sel")
    if not (isinstance(counts, list) and len(counts) == SLOTS):
        counts = [0] * SLOTS
    counts = [max(0, min(TOP, c)) if type(c) is int else 0 for c in counts]
    if not (isinstance(labels, list) and len(labels) == SLOTS):
        labels = list(range(SLOTS))
    out = []
    for n in labels:                                           # every counter needs a label of its own
        if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
            n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
        out.append(n)
    return counts, out, sel if type(sel) is int and 0 <= sel < SLOTS else 0

class App:
    def __init__(self, mono=time.monotonic, persist=True, saved=None):
        self.mono, self.persist = mono, persist
        d = {"counts": [], "labels": [], "sel": 0}
        self.counts, self.labels, self.sel = clean(saved if saved is not None else load_settings(d) if persist else d)
        self.f11_seen = self.f11_done = -1e9                   # when F11 last arrived / last changed something
        self.dirty = False
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self):
        self._save()
    def state(self):
        return {"counts": list(self.counts), "labels": list(self.labels), "sel": self.sel}
    def _save(self):
        if self.dirty and self.persist:
            save_settings(self.state())
        self.dirty = False
    def on_key(self, key):
        now, i = self.mono(), self.sel
        if key == "F9":
            self.sel = (i + 1) % SLOTS
        elif key == "F10":
            self.counts[i] = min(TOP, self.counts[i] + 1)
        elif key == "F11":
            held = now - self.f11_seen < REPEAT_S or now - self.f11_done < NEW_PRESS
            self.f11_seen = now
            if self.counts[i] > 0:
                self.counts[i] -= 1
                self.f11_done = now
            elif not held:                                     # a held key stops at 0: only a new press renames
                n = self.labels[i]
                while True:
                    n = (n + 1) % len(LABELS)
                    if n not in self.labels:
                        break
                self.labels[i], self.f11_done = n, now
        self.hint_until = now + 5
        self.dirty = True                                      # written once per frame, not once per repeated key
    def snapshot(self):
        self._save()
        i = self.sel
        order = [(i + k) % SLOTS for k in range(1, SLOTS)]     # the counter F9 goes to next comes first
        return dict(sel=i, label=LABELS[self.labels[i]], count=self.counts[i], total=sum(self.counts),
                    others=[(j, LABELS[self.labels[j]], self.counts[j]) for j in order],
                    hint=self.mono() < self.hint_until)

SLOT_COL = (SYS_CYAN, SYS_GREEN, SYS_ORANGE, SYS_PINK)        # one colour per counter, so it can be followed
BIG = (32, 28, 26)                                             # sizes for the big number: five digits need the last

def render(s):
    cv = Canvas()
    right = ins_label("F9", INS_KEYS) + " NEXT" if s["hint"] else "%d/%d" % (s["sel"] + 1, SLOTS)
    header(cv, s["label"], SLOT_COL[s["sel"]], right)
    num = str(s["count"])
    size = fit_size(num, R - L + 1, BIG, 0.16)
    csmooth(cv, num, 13 + (32 - size) // 2, size, LABEL, 0.16)
    for k, (slot, label, count) in enumerate(s["others"]):     # the other counters, each on a small card
        x = X0 + k * 40
        cv.rrect(x, 49, 39, 25, 5, GRAY6)
        csmooth(cv, label, 52, 7, SLOT_COL[slot], 0.16, x + 19.5)
        csmooth(cv, str(count), 62, 9, LABEL, 0.16, x + 19.5)
    if s["hint"]:
        footer(cv, "%s +   %s %s" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS), "-" if s["count"] else "LABEL"))
    else:
        footer(cv, "TOTAL %d" % s["total"], LABEL2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(c, persist=False, saved={"counts": [128, 3, 5, 12], "labels": [0, 1, 2, 3], "sel": 1})
    a.hint_until = 0
    one = a.snapshot()
    b = App(c, persist=False, saved={"counts": [7, 0, 41, 24817], "labels": [6, 7, 8, 4], "sel": 3})
    b.hint_until = 0
    two = b.snapshot()
    b.on_key("F9"); b.on_key("F9"); c.t += 2; b.on_key("F11")  # the empty counter: F11 gives it the next label
    three = b.snapshot()
    return [("1_counter.png", one), ("2_big_number.png", two), ("3_new_label.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    c = FakeClock(); a = App(c, persist=False)
    def press(key, n=1, gap=1.0):
        for _ in range(n):
            c.t += gap; a.on_key(key)
    s = a.snapshot()
    check("fresh start", (s["label"], s["count"], s["others"], s["total"], s["hint"]),
          ("COUNT", 0, [(1, "COFFEE", 0), (2, "WATER", 0), (3, "WINS", 0)], 0, True))
    c.t += 8.1
    check("the hint goes away", a.snapshot()["hint"], False)
    press("F10", 3)
    check("F10 counts up", (a.counts, a.snapshot()["hint"]), ([3, 0, 0, 0], True))
    press("F9"); press("F10", 2)
    check("F9 selects the next counter", (a.sel, a.counts), (1, [3, 2, 0, 0]))
    s = a.snapshot()
    check("the others follow in order", (s["label"], s["others"], s["total"]),
          ("COFFEE", [(2, "WATER", 0), (3, "WINS", 0), (0, "COUNT", 3)], 5))
    press("F9", 3)
    check("the selection wraps", a.sel, 0)
    press("F11", 2)
    check("F11 counts down, the label stays", (a.counts[0], a.labels[0]), (1, 0))
    press("F11")
    check("down to 0, the label still stays", (a.counts[0], a.labels[0]), (0, 0))
    press("F11")
    check("a new press at 0 gives the next label that is not in use", (a.counts[0], LABELS[a.labels[0]]), (0, "LAPS"))
    press("F10", 5)
    press("F11", 40, gap=0.03)                                 # the key held down: 5 steps to 0, then it only repeats
    check("holding F11 stops at 0 and leaves the label alone", (a.counts[0], LABELS[a.labels[0]]), (0, "LAPS"))
    press("F11")
    check("then a new press changes it", LABELS[a.labels[0]], "REPS")
    c.t += 0.5; a.on_key("F11")                                # still down: the first repeat, then the fast ones
    press("F11", 30, gap=0.03)
    check("and the held key does not run through the list", LABELS[a.labels[0]], "REPS")
    press("F11"); press("F11", 3, gap=0.25)
    check("quick taps: BUGS, then only the third tap counts", LABELS[a.labels[0]], "CALLS")
    press("F10"); press("F11"); c.t += 0.5; a.on_key("F11"); press("F11", 20, gap=0.03)
    check("held from 1: down to 0 and no further", (a.counts[0], LABELS[a.labels[0]]), (0, "CALLS"))
    a.labels[0] = len(LABELS) - 1
    press("F11")
    check("the list wraps past the labels in use", LABELS[a.labels[0]], "COUNT")
    a.counts[0] = TOP - 1
    press("F10", 3, gap=0.03)
    check("capped", a.counts[0], TOP)
    top = str(TOP)
    check("five digits fit the screen", smooth_width(top, fit_size(top, R - L + 1, BIG, 0.16), 0.16) <= R - L + 1, True)
    check("the labels fit their column", [x for x in LABELS if len(x) > 6 or LABELS.count(x) > 1], [])
    render(a.snapshot())
    b = App(c, persist=False, saved=json.loads(json.dumps(a.state())))
    check("what is saved comes back", (b.counts, b.labels, b.sel), (a.counts, a.labels, a.sel))
    base = ([0, 0, 0, 0], [0, 1, 2, 3], 0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], "x", {}, {"counts": "9", "labels": 7, "sel": "1"}, {"counts": [1, 2], "sel": 9},
                              {"labels": [0, 1, 2], "sel": -1}, {"sel": True})], [base] * 8)
    check("bad values are repaired one by one",
          clean({"counts": [5, -3, 10 ** 9, "7"], "labels": [2, 2, 99, None], "sel": 3}), ([5, 0, TOP, 0], [2, 0, 1, 3], 3))
    check("a count that is not a whole number is dropped", clean({"counts": [1.5, True, None, 4]})[0], [0, 0, 0, 4])
    d = App(persist=False)
    check("without arguments", (d.counts, d.labels, d.sel), ([0, 0, 0, 0], [0, 1, 2, 3], 0))
    render(d.snapshot())
    for _, sn in previews():
        render(sn)
    print("tally sim:", "ok" if ok else "FAILED")
    return ok
