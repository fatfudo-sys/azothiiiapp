"""ROG AZOTH II Life -- Conway's Game of Life.

A grid of 59 x 43 cells that wraps round at the edges, one generation per second. A cell with two or three
neighbours lives on, an empty cell with exactly three comes alive; cells born in the last step are drawn brighter.
When the board dies out, stands still or only repeats itself for a while, a fresh start is seeded.
Keys (only these are swallowed, normal typing is untouched):
  F9 next start pattern (RANDOM, GLIDERS, R-PENTOMINO, ACORN, PULSARS) and restart
  F10 pause / run   F11 colour theme   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F9", "INS+DOWN": "F11"}
GW, GH, CELL = 59, 43, 2       # 59 x 43 cells of 2 x 2 pixels: 118 x 86, the safe area
MASK = (1 << GW) - 1
MAX_CATCH = 4                  # after a pause (PC asleep, busy) do at most this many generations at once
CALM_GENS = 10                 # empty, still or blinking with period 2 for this long: start again
CYCLE, STEADY_GENS = 12, 150   # the population repeating every 12 generations for this long (gliders, pulsars) too
PATTERNS = ("RANDOM", "GLIDERS", "R-PENTOMINO", "ACORN", "PULSARS")
GLIDER = ((1, 0), (2, 1), (0, 2), (1, 2), (2, 2))
R_PENTOMINO = ((1, 0), (2, 0), (0, 1), (1, 1), (1, 2))
ACORN = ((1, 0), (3, 1), (0, 2), (1, 2), (4, 2), (5, 2), (6, 2))
PULSAR = tuple((x, y) for y in (0, 5, 7, 12) for x in (2, 3, 4, 8, 9, 10)) + \
    tuple((x, y) for x in (0, 5, 7, 12) for y in (2, 3, 4, 8, 9, 10))

# The board is a list of GH whole numbers; bit x of row y is the cell in column x.
def board(cells):
    rows = [0] * GH
    for x, y in cells:
        rows[y % GH] |= 1 << (x % GW)
    return rows

def cells_of(rows):
    return {(x, y) for y, r in enumerate(rows) for x in range(GW) if r >> x & 1}

def population(rows):
    return sum(bin(r).count("1") for r in rows)

def step(rows):
    """The next generation. All cells of a row are handled at once: the eight neighbour rows are added up bit by
    bit into a small counter (ones, twos, fours-or-more) made of three whole numbers."""
    out = []
    for y in range(GH):
        a, b, c = rows[y - 1], rows[y], rows[(y + 1) % GH]
        ones = twos = more = 0
        for i, r in enumerate((a, b, c)):
            left = (r << 1 | r >> (GW - 1)) & MASK             # each cell's left neighbour, wrapping round the edge
            right = r >> 1 | (r & 1) << (GW - 1)
            for n in ((left, right) if i == 1 else (left, r, right)):
                carry = ones & n
                ones ^= n
                more |= twos & carry
                twos ^= carry
        out.append(twos & ~more & (ones | b))                  # three neighbours, or two and alive already
    return out

def placed(shape, x, y, flip_x=False, flip_y=False, turn=False):
    """The cells of a shape moved to (x, y), optionally mirrored or turned over its diagonal."""
    w, h = max(c[0] for c in shape), max(c[1] for c in shape)
    out = []
    for cx, cy in shape:
        cx, cy = (w - cx if flip_x else cx), (h - cy if flip_y else cy)
        out.append((x + cy, y + cx) if turn else (x + cx, y + cy))
    return out

def seed(pattern, rng):
    """A fresh board for a start pattern; `rng` decides the soup and where and which way round the shapes go."""
    name = PATTERNS[pattern]
    if name == "RANDOM":                                       # about every fourth cell alive
        return [rng.getrandbits(GW) & rng.getrandbits(GW) for _ in range(GH)]
    flips = lambda: (rng.random() < 0.5, rng.random() < 0.5, rng.random() < 0.5)
    cells = []
    if name == "GLIDERS":                                      # one glider in each field of a 4 x 2 grid, minus one
        fields = [(fx, fy) for fy in range(2) for fx in range(4)]
        fields.pop(rng.randrange(len(fields)))
        for fx, fy in fields:
            cells += placed(GLIDER, fx * 15 + rng.randrange(1, 11), fy * 21 + rng.randrange(1, 17), *flips())
    elif name == "PULSARS":                                    # six of them, three by two
        for i in range(6):
            cells += placed(PULSAR, 3 + (i % 3) * 20, 4 + (i // 3) * 22)
    else:
        shape = R_PENTOMINO if name == "R-PENTOMINO" else ACORN
        cells = placed(shape, GW // 2 - 3 + rng.randrange(-8, 9), GH // 2 - 2 + rng.randrange(-6, 7), *flips())
    return board(cells)

class App:
    def __init__(self, clock=time.monotonic, rng=None, persist=True):
        self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
        d = {"pattern": 0, "theme": 0}
        self.s = load_settings(d) if persist else d
        self.s["pattern"] %= len(PATTERNS)
        self.s["theme"] %= len(THEMES)
        self.paused = False
        self.hint_until = clock() + 8
        self._new_board()
        self.t0, self.done = clock(), 0                        # generations are counted in whole seconds since t0
    def start(self): pass
    def stop(self): pass
    def _new_board(self):
        self.rows = seed(self.s["pattern"], self.rng)
        self.prev = self.prev2 = None
        self.gen, self.calm, self.steady, self.pops = 0, 0, 0, []
    def _step(self):
        new = step(self.rows)
        self.prev2, self.prev, self.rows = self.prev, self.rows, new
        self.gen += 1
        pop = population(new)
        self.calm = self.calm + 1 if (pop == 0 or new == self.prev or new == self.prev2) else 0
        self.pops.append(pop)
        if len(self.pops) > CYCLE:
            self.steady = self.steady + 1 if pop == self.pops.pop(0) else 0
        if self.calm >= CALM_GENS or self.steady >= STEADY_GENS:
            self._new_board()                                  # nothing new will happen: start again
    def on_key(self, key):
        now = self.clock()
        if key == "F9":
            self.s["pattern"] = (self.s["pattern"] + 1) % len(PATTERNS)
            self._new_board()
            self.t0, self.done = now, 0
        elif key == "F10":
            self.paused = not self.paused
            self.t0, self.done = now, 0                        # resuming continues from here, without catching up
        elif key == "F11":
            self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
        self.hint_until = now + 5
        if self.persist and key in ("F9", "F11"):
            save_settings(self.s)
    def snapshot(self):
        now = self.clock()
        if not self.paused:
            due = int(now - self.t0) - self.done
            if due > 0:
                n = min(due, MAX_CATCH)
                for _ in range(n):
                    self._step()
                self.done += n
                if due > n:                                    # far behind (the PC slept): forget the backlog
                    self.t0 = now - self.done
        return dict(rows=self.rows, old=self.prev or self.rows, gen=self.gen, name=PATTERNS[self.s["pattern"]],
                    theme=self.s["theme"], paused=self.paused, hint=now < self.hint_until)

# colour themes: name, settled cells, cells born in the last generation (None: a gradient down the screen)
THEMES = (("GREEN", (30, 150, 62), SYS_GREEN), ("AMBER", (190, 112, 8), SYS_YELLOW),
          ("ICE", (8, 100, 200), SYS_CYAN), ("PINK", (190, 40, 96), (255, 130, 160)),
          ("MONO", GRAY2, LABEL), ("SUNSET", None, None))

def fit_hint(*options):
    """The first of the hints that fits the line (the last one if none does)."""
    return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

def sunset(y):
    """The colour of row y in the SUNSET theme: yellow at the top through red to purple at the bottom."""
    stops = (SYS_YELLOW, SYS_RED, SYS_PURPLE)
    f = y / (GH - 1) * 2
    a, b, f = (stops[0], stops[1], f) if f < 1 else (stops[1], stops[2], f - 1)
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

def render(s):
    cv = Canvas()
    name, base, fresh = THEMES[s["theme"]]
    for y, row in enumerate(s["rows"]):
        if base is None:
            c1 = sunset(y)
            c0 = tuple(v * 2 // 3 for v in c1)
        else:
            c0, c1 = base, fresh
        old = s["old"][y]
        while row:
            low = row & -row
            cv.rect(X0 + (low.bit_length() - 1) * CELL, y * CELL, CELL, CELL, c0 if old & low else c1)
            row ^= low
    accent = fresh or sunset(0)
    tag, ink = ("PAUSED", SYS_ORANGE) if s["paused"] else (str(s["gen"]), LABEL2)
    if s["hint"]:                                              # for a few seconds: what is running, and the keys
        cv.rrect(X0, 0, X1 - X0 + 1, 12, 5, BLACK, 0.82)
        header(cv, s["name"], accent, tag, ink)
        cv.rrect(X0, 64, X1 - X0 + 1, H - 64, 5, BLACK, 0.82)
        run, nxt, col = (ins_label(k, INS_KEYS) for k in ("F10", "F9", "F11"))
        act = "RUN" if s["paused"] else "PAUSE"
        csmooth(cv, fit_hint("%s %s  %s NEXT" % (run, act, nxt), "%s %s  %s NEW" % (run, act, nxt)), 67, 7, GRAY1, 0.15)
        footer(cv, fit_hint("%s COLOUR: %s" % (col, name), "%s %s" % (col, name)))
    else:                                                      # otherwise only a small counter in the corner
        w = int(smooth_width(tag, 7, 0.15)) + 9
        cv.rrect(X1 - w, H - 12, w, 11, 5.5, BLACK, 0.82)
        rsmooth(cv, tag, X1 - 5, H - 10, 7, ink if s["paused"] else GRAY1, 0.15)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def run(a, c, seconds):
    """Let `seconds` pass one at a time, as the main loop would, and return the last snapshot."""
    s = a.snapshot()
    for _ in range(seconds):
        c.t += 1
        s = a.snapshot()
    return s

def previews():
    c = FakeClock(); a = App(c, random.Random(7), persist=False)
    c.t += 9
    one = run(a, c, 46)
    c = FakeClock(); a = App(c, random.Random(3), persist=False)
    a.s.update(pattern=PATTERNS.index("PULSARS"), theme=2); a._new_board()
    two = run(a, c, 10)
    c = FakeClock(); a = App(c, random.Random(11), persist=False)
    a.s.update(pattern=PATTERNS.index("R-PENTOMINO"), theme=5); a._new_board()
    run(a, c, 180)
    for _ in range(len(THEMES)):                               # all the way round: the same theme, and the key hint
        a.on_key("F11")
    three = a.snapshot()
    return [("1_random.png", one), ("2_pulsars.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def after(cells, n):
        rows = board(cells)
        for _ in range(n):
            rows = step(rows)
        return cells_of(rows)
    blinker = [(10, 5), (11, 5), (12, 5)]
    check("blinker turns", after(blinker, 1), {(11, 4), (11, 5), (11, 6)})
    check("and turns back", after(blinker, 2), set(blinker))
    block = [(20, 20), (21, 20), (20, 21), (21, 21)]
    check("block stays", after(block, 5), set(block))
    check("also in the first columns", after([(1, 1), (2, 1), (1, 2), (2, 2)], 3), {(1, 1), (2, 1), (1, 2), (2, 2)})
    check("a lonely cell dies, three in a corner make a block", (after([(5, 5)], 1), after([(5, 5), (6, 5), (5, 6)], 1)),
          (set(), {(5, 5), (6, 5), (5, 6), (6, 6)}))
    check("a crowded cell dies", (2, 2) in after([(1, 1), (2, 1), (3, 1), (1, 2), (2, 2)], 1), False)
    glider = placed(GLIDER, 10, 10)
    check("glider: one cell diagonally every 4 generations", after(glider, 4), set(placed(GLIDER, 11, 11)))
    check("glider after 40", after(glider, 40), set(placed(GLIDER, 20, 20)))
    check("wraps round the corner", after(placed(GLIDER, GW - 4, GH - 4), 16),
          {(x % GW, y % GH) for x, y in placed(GLIDER, GW, GH)})
    check("a full lap of the board", after(glider, 4 * GW * GH), set(glider))
    check("blinker across the left and right edge", after([(GW - 1, 7), (0, 7), (1, 7)], 1), {(0, 6), (0, 7), (0, 8)})
    check("blinker across the top and bottom edge", after([(30, GH - 1), (30, 0), (30, 1)], 1), {(29, 0), (30, 0), (31, 0)})
    check("pulsar has period 3", (after(PULSAR, 3) == set(PULSAR), after(PULSAR, 1) == set(PULSAR)), (True, False))
    check("board and back", (cells_of(board(glider)) == set(glider), population(board(PULSAR))), (True, 48))
    check("mirrored and turned shapes",
          (sorted(placed(R_PENTOMINO, 0, 0, flip_x=True)), sorted(placed(GLIDER, 5, 5, turn=True))),
          ([(0, 0), (1, 0), (1, 1), (1, 2), (2, 1)], [(5, 6), (6, 7), (7, 5), (7, 6), (7, 7)]))
    pops = [population(seed(i, random.Random(1))) for i in range(len(PATTERNS))]
    check("start patterns", (400 < pops[0] < 900, pops[1:]), (True, [35, 5, 7, 288]))
    check("same random source, same soup", seed(0, random.Random(4)), seed(0, random.Random(4)))
    c = FakeClock(); a = App(c, random.Random(2), persist=False)
    first = a.snapshot()
    check("starts at generation 0 with the key hint", (first["gen"], first["hint"], first["name"], first["paused"]),
          (0, True, "RANDOM", False))
    c.t += 0.9
    check("nothing within the first second", a.snapshot()["gen"], 0)
    c.t += 0.2
    check("one generation per second", (a.snapshot()["gen"], a.snapshot()["rows"] == step(first["rows"])), (1, True))
    check("the generation before is kept for the colours", a.snapshot()["old"], first["rows"])
    c.t += 2
    check("two more", a.snapshot()["gen"], 3)
    c.t += 5000
    check("after a long sleep only a few generations at once", a.snapshot()["gen"], 3 + MAX_CATCH)
    c.t += 1
    check("and no backlog afterwards", a.snapshot()["gen"], 4 + MAX_CATCH)
    a.on_key("F10"); c.t += 30
    s = a.snapshot()
    check("paused", (s["gen"], s["paused"]), (4 + MAX_CATCH, True))
    a.on_key("F10"); c.t += 2.5
    check("runs again from where it stopped", (a.snapshot()["gen"], a.snapshot()["paused"]), (6 + MAX_CATCH, False))
    c.t += 20
    check("the hint goes away", a.snapshot()["hint"], False)
    for i in range(1, len(PATTERNS) + 1):
        a.on_key("F9")
        check("F9 pattern %d, restarted" % i, (a.s["pattern"], a.snapshot()["gen"], a.snapshot()["name"]),
              (i % len(PATTERNS), 0, PATTERNS[i % len(PATTERNS)]))
    for i in range(1, len(THEMES) + 1):
        a.on_key("F11")
        check("F11 theme %d" % i, a.s["theme"], i % len(THEMES))
        render(a.snapshot())
    # starting again by itself
    def lone(cells, pattern="R-PENTOMINO"):
        c = FakeClock(); b = App(c, random.Random(5), persist=False)
        b.s["pattern"] = PATTERNS.index(pattern)
        b.rows = board(cells)
        return b, c
    b, c = lone([])
    check("a dead board waits a while", (run(b, c, CALM_GENS - 1)["gen"], population(b.rows)), (CALM_GENS - 1, 0))
    check("then a new start is seeded", (run(b, c, 1)["gen"], population(b.rows)), (0, 5))
    b, c = lone(block)
    run(b, c, CALM_GENS - 1)
    check("a still board waits too", cells_of(b.rows), set(block))
    check("and is replaced", (run(b, c, 1)["gen"], cells_of(b.rows) == set(block)), (0, False))
    b, c = lone(blinker)
    check("so is one that only blinks", (run(b, c, CALM_GENS + 1)["gen"], population(b.rows)), (0, 5))
    b, c = lone(glider)
    check("a glider alone flies on for a while", run(b, c, CYCLE + STEADY_GENS - 1)["gen"], CYCLE + STEADY_GENS - 1)
    check("but not for ever", (run(b, c, 1)["gen"], population(b.rows)), (0, 5))
    b, c = lone(placed(R_PENTOMINO, 28, 20))
    check("a board that is still changing is left alone", run(b, c, 300)["gen"], 300)
    b, c = lone(PULSAR, "PULSARS")
    check("pulsars start again after their time, as six", (run(b, c, CYCLE + STEADY_GENS)["gen"], population(b.rows)), (0, 288))
    c1 = FakeClock(); a1 = App(c1, random.Random(9), persist=False)
    c2 = FakeClock(); a2 = App(c2, random.Random(9), persist=False)
    check("the same clock and random source give the same board", run(a1, c1, 60), run(a2, c2, 60))
    hinted = dict(first, paused=True)
    for _, sn in previews() + [("", first), ("", hinted), ("", s), ("", dict(s, hint=False)), ("", a.snapshot())]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("life sim:", "ok" if ok else "FAILED")
    return ok
