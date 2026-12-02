"""ROG AZOTH II Sudoku -- fill the 9x9 grid so every row, column and box holds 1 to 9.

A full sudoku grid on the screen with a small panel for the level, the clock and your best time.
Every puzzle has exactly one solution: it is made from a built-in set of puzzles (each checked for a unique
solution) by shuffling digits, rows, columns and bands, so you rarely see the same grid twice.
Keys while a puzzle is being played (only these are swallowed): arrows move, 1-9 (also on the number pad) enter,
0 / Backspace clear.   INS pause menu: gives every key except F9-F12 and the INS chords back to other programs.
  INS+ENTER check: marks digits that clash with another one   INS+N new puzzle (menu: INS+ENTER level, INS+N start)
  INS+arrows, INS+0-9 and INS+BACKSPACE work like the plain keys   INS+ESC quit
  Spare keys: F9 pause menu   F10 check / level   F11 new puzzle / start   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x08: "CLEAR", 0x30: "0"}
KEYS.update({0x30 + d: str(d) for d in range(1, 10)})
KEYS.update({0x60 + d: str(d) for d in range(10)})            # number pad
KEYS.update({0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "CLEAR", "INS+0": "0", "INS+N": "F11", "INS+1": "1", "INS+2": "2",
            "INS+3": "3", "INS+4": "4", "INS+5": "5", "INS+6": "6", "INS+7": "7", "INS+8": "8", "INS+9": "9"}
LEVELS = ("EASY", "MEDIUM", "HARD")
SHORT = ("EASY", "MED", "HARD")

# Puzzles made by a backtracking generator (random full grid, then clues removed while the solution stays unique).
# sim() checks every one with the solver below. EASY has 38 clues, MEDIUM 30, HARD 23-28 (no clue can be removed).
SEEDS = ("""
...3..8..153.48967....671239.28..354..16...9....9..6....978.2....815.47.....96..8
...347528.3.9..4.1..51..9.7.2....1...982.13......34.95.6.41..5.7.365...91527.....
.596..1.82...14.36..37.....83.19.26...1..6857.4..2...13.7..8.4....46..19.9..7..83
29..46.....72...6...8..5927....5..7.5..9672.83798.2.....6....9.9145..6.272..9.4.3
3.....7.5.5.8.73...6..3941....6.82396.3.548..7......5.136.9..8..4...59.35.9.8..42
3.18...6....6394.1.4.7.1.385.814..79..3.76.8....3.5....16.9.7.....2...1.83.5.7.96
53...4.6...1.8.3276.2...58.85....192...9.875.793....4...7..54...1..9.87.3..6.7.15
6.4.9.51.9.1.258...8.4.3...49.57........81.4.3..9.....1...384678.27.9.3..4315..2.
8.1356.74.2......6..692..53.8...54.9...4.2.17.547..6..4..2.......8..49..93..61745
81.5.7.3.3..6..1.49.7..38....182.7..6.8...529.2.3596...89.3....1......8.26.1.43.7
8..635....658.9371..3..45...38.9...66.2.5......1.68243.8...69.7....4.8..1.9.8.63.
69....5.1..746.83.835.7.2...6..24...74.3.....12.597648.726.8.......59.1...1.4..8.
""", """
...52..736.......11.36..5.44.8...1.2.6...2..5.2....49..4..7...681...6...3...1..5.
..2...69189567.....6.........6..79.....859.76.......2....7...5..1.3627.94..5..2..
.7.5...68........763.2..49.8....9..391..67.5.....4.6.9...415.7....623.....1.....2
2..4.8...........9.756...8..3.7.5....5.....37.8.9..1.4891324.6.4...8..2..2...7...
...9.1.6.92..6..3..56.724....7.5.6.416.............8..........2215.4...66.81.9.4.
6.5...7.9.7.9.6.34.345.1....98...32......8...762..9.8...749............72..1..8..
.31.5..4.......21.75...96..2...935..4.5...3...1..75.24..8.31..2.9....1....7....9.
.1..783...6.2.35.8....46.....91....7.87...6.....7..8..8.5..71.6..6.....9...6.1.82
....4.7......8.5..2..5.19.6....7.89.....9..2.93125.67.8.93.5....27......65......1
....5.....413....9...2..1.4....6...1...7.9.....6..2.78125......7.4..59.39.86.15.2
.32.45..9.......279.......5845.9.2..3.7.1.59....5.8........9..2.9...3.1..18..69..
.6.925.....5...1...48..3...492...38....3....2..1248.9...4...91......4..738....6.4
""", """
..4..79..7....245....5..12..48....1....2.9....2...........6.....89...2.5.61..3...
....9...5...8..6..4.9.....18.19..7.......7.3.3....5...5..43..166.21.........2..5.
8...32...4....1....9....83.34.7...2......84..2...........819..7...42.1.8..5......
..14...7...6..52...7..6.9..7...2.85..298............3.8.....1.43...8.....12.9....
14.......2....75....7..8....6.7..34.....1.2..3.92......3.......9..3....7..4..2..5
34...5.....82..1....5..1.3....87..2..54......21.5.3...1.23..7............7..9..8.
.9....4.25........271.....31...2.6.......8.....9..4.57...9......4.5.723.........8
......8.64...2.....6.....9..3....2......7...51..4.267......1.82..8.3.5.....9....4
...186.....8.75...4........21......4....1358..3.5..7..7..9.......2..716..9....2..
3.......75261...........9.1......612...2.5.....7.......9...7.3.4..93......16.4..8
.36..5..7..2...34...4...5..47.2...5..98.13...............826...6..73.....1....7..
43.....7....8.....7.2..5.....8.4...5....836..6...5.9.......97.3....6..8..7....2.6
....3.7.......4.5.3.6....1...16.35.....1..........2...4...6...3.7..296.4..3.4..2.
.7.....4....1..92.92..3..166..3.5....1.......73........9..2.1.7.....1.9...5.7...4
""")
SEEDS = tuple(tuple(s.split()) for s in SEEDS)
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]
UNITS = [[r * 9 + c for c in range(9)] for r in range(9)] + [[r * 9 + c for r in range(9)] for c in range(9)] + \
        [[i for i in range(81) if BOX[i] == k] for k in range(9)]

def solve(grid, limit=2):
    """(number of solutions found, stopping at `limit`; the first solution or None) of 81 ints, 0 = empty.
    Backtracking on bit masks, always filling the cell with the fewest candidates first."""
    rows, cols, boxes, g = [0] * 9, [0] * 9, [0] * 9, list(grid)
    for i, v in enumerate(g):
        if v:
            b = 1 << v
            if (rows[i // 9] | cols[i % 9] | boxes[BOX[i]]) & b:
                return 0, None
            rows[i // 9] |= b; cols[i % 9] |= b; boxes[BOX[i]] |= b
    empty = [i for i in range(81) if not g[i]]
    sols = []

    def rec():
        best, bm, bn = -1, 0, 10
        for i in empty:
            if not g[i]:
                m = ~(rows[i // 9] | cols[i % 9] | boxes[BOX[i]]) & 0x3FE
                n = bin(m).count("1")
                if n < bn:
                    best, bm, bn = i, m, n
                    if n <= 1:
                        break
        if best < 0:
            sols.append(list(g))
            return len(sols) >= limit
        r, c, k = best // 9, best % 9, BOX[best]
        for d in range(1, 10):
            if bm >> d & 1:
                b = 1 << d
                g[best] = d; rows[r] |= b; cols[c] |= b; boxes[k] |= b
                stop = rec()
                g[best] = 0; rows[r] &= ~b; cols[c] &= ~b; boxes[k] &= ~b
                if stop:
                    return True
        return False
    rec()
    return len(sols), (sols[0] if sols else None)

def parse(s):
    return [int(ch) if ch.isdigit() else 0 for ch in s]

def shuffled(grid, rng):
    """The same puzzle in disguise: digits relabelled, rows and columns swapped within their band, bands swapped,
    maybe mirrored on the diagonal. None of this changes how many solutions there are."""
    digits = list(range(1, 10)); rng.shuffle(digits)
    relabel = [0] + digits
    def order():
        bands = [0, 1, 2]; rng.shuffle(bands)
        out = []
        for b in bands:
            inner = [0, 1, 2]; rng.shuffle(inner)
            out += [b * 3 + i for i in inner]
        return out
    rows, cols, flip = order(), order(), rng.random() < 0.5
    out = []
    for r in range(9):
        for c in range(9):
            rr, cc = rows[r], cols[c]
            out.append(relabel[grid[cc * 9 + rr] if flip else grid[rr * 9 + cc]])
    return out

def new_puzzle(level, rng):
    """(givens, solution) as lists of 81 ints for a level 0..2."""
    grid = shuffled(parse(rng.choice(SEEDS[level])), rng)
    return grid, solve(grid, 1)[1]

def conflicts(cells):
    """Indexes of filled cells whose digit appears again in the same row, column or box."""
    bad = set()
    for unit in UNITS:
        seen = {}
        for i in unit:
            if cells[i]:
                seen.setdefault(cells[i], []).append(i)
        for group in seen.values():
            if len(group) > 1:
                bad.update(group)
    return bad

def clock(sec):
    sec = int(sec)
    return "%d:%02d" % (sec // 60, sec % 60) if sec < 6000 else "%dH" % (sec // 3600)

class App:
    def __init__(self, now=time.time, rng=None, persist=True):
        self.now, self.rng, self.persist = now, rng or random.Random(), persist
        d = {"best": [0, 0, 0], "won": [0, 0, 0], "level": 0, "game": "", "elapsed": 0}
        self.s = load_settings(d) if persist else d
        for k in ("best", "won"):
            if len(self.s[k]) != 3 or not all(isinstance(v, int) for v in self.s[k]):
                self.s[k] = [0, 0, 0]
        self.level = self.s["level"] if self.s["level"] in (0, 1, 2) else 0
        self.pick, self.cur, self.checked, self.msg = self.level, 40, set(), ""
        self.elapsed, self.t0 = 0.0, None
        self.hint_until = self.now() + 6
        if not self._restore():
            self.new_game(self.level)

    def _restore(self):
        g = self.s["game"]
        if len(g) != 243 or not g.isdigit():
            return False
        self.givens, self.cells, self.solution = parse(g[:81]), parse(g[81:162]), parse(g[162:])
        if 0 in self.solution or any(v and v != self.solution[i] for i, v in enumerate(self.givens)):
            return False
        self.elapsed = float(max(0, self.s["elapsed"]))
        self.mode = "done" if self.cells == self.solution else "play"
        if self.mode == "play":
            self.t0 = self.now()
        return True

    def _save(self):
        self.s["level"] = self.level
        self.s["game"] = "".join(str(v) for v in self.givens + self.cells + self.solution)
        self.s["elapsed"] = int(self.time())
        if self.persist:
            save_settings(self.s)

    def _keys(self):
        """Swallow arrows and digits only while a puzzle is being played."""
        (typing_paused.clear if self.mode == "play" else typing_paused.set)()

    def start(self):
        self._keys()

    def stop(self):
        self._save()
        typing_paused.clear()

    def time(self):
        return self.elapsed + (self.now() - self.t0 if self.t0 is not None else 0.0)

    def _halt(self):
        self.elapsed, self.t0 = self.time(), None

    def new_game(self, level):
        self.level = level
        self.givens, self.solution = new_puzzle(level, self.rng)
        self.cells = list(self.givens)
        self.cur, self.checked, self.msg = 40, set(), ""
        self.elapsed, self.t0, self.mode = 0.0, self.now(), "play"
        self._keys()
        self._save()

    def on_key(self, key):
        self.hint_until = self.now() + 6
        if self.mode != "play":
            if key == "F10" and self.mode == "menu":
                self.pick = (self.pick + 1) % 3
            elif key == "F11" and self.mode == "menu":
                self.new_game(self.pick)
            elif key in ("F9", "F11"):
                if self.mode == "menu" and key == "F9" and self.cells != self.solution:
                    self.mode, self.t0 = "play", self.now()   # back to the game: the clock runs again
                else:
                    self.mode, self.pick = "menu", self.level
                self._keys()
            return
        if key in ("F9", "F11"):                          # pause menu; F11 opens it ready to start a new puzzle
            self._halt()
            self.mode, self.pick, self.msg = "menu", self.level, ""
            self._keys()
            self._save()
        elif key == "F10":
            self.checked = conflicts(self.cells)
            n = len(self.checked)
            self.msg = "ALL OK" if not n else "%d CLASH" % n
        elif key in ("LEFT", "RIGHT", "UP", "DOWN"):
            r, c = divmod(self.cur, 9)
            dr, dc = {"LEFT": (0, -1), "RIGHT": (0, 1), "UP": (-1, 0), "DOWN": (1, 0)}[key]
            self.cur = (r + dr) % 9 * 9 + (c + dc) % 9
        elif key in ("CLEAR", "0") or key.isdigit():
            if self.givens[self.cur]:
                return
            self.cells[self.cur] = 0 if key == "CLEAR" else int(key)
            self.checked, self.msg = set(), ""
            if self.cells == self.solution:
                self._halt()
                self.mode = "done"
                t = int(self.elapsed)
                self.s["won"][self.level] += 1
                self.new_best = not self.s["best"][self.level] or t < self.s["best"][self.level]
                if self.new_best:
                    self.s["best"][self.level] = t
                self._keys()
            self._save()

    def snapshot(self):
        hint = self.now() < self.hint_until
        hint_key = int(self.now() - self.hint_until + 6) // 2 % 3 if hint else -1
        return dict(mode=self.mode, givens=list(self.givens), cells=list(self.cells), cur=self.cur,
                    solution=list(self.solution) if self.mode == "menu" else [],
                    checked=sorted(self.checked), msg=self.msg, level=self.level, pick=self.pick,
                    time=int(self.time()), best=list(self.s["best"]), won=list(self.s["won"]),
                    left=self.cells.count(0), hint=hint_key, new_best=getattr(self, "new_best", False))

ACC = SYS_CYAN
CELL = 8
PX = 105                                                       # left edge of the side panel

def cell_xy(i):
    r, c = divmod(i, 9)
    return X0 + c * (CELL + 1) + c // 3, 2 + r * (CELL + 1) + r // 3

def draw_grid(cv, s):
    cur = s["cur"] if s["mode"] == "play" else -1
    same = s["cells"][cur] if cur >= 0 else 0
    bad = set(s["checked"])
    done = s["mode"] == "done"
    for i in range(81):
        x, y = cell_xy(i)
        v, given = s["cells"][i], s["givens"][i]
        fill, ink, wt = GRAY5, LABEL if given else ACC, 0.17 if given else 0.16
        if cur >= 0 and (i // 9 == cur // 9 or i % 9 == cur % 9 or BOX[i] == BOX[cur]):
            fill = GRAY4                                       # the row, column and box of the cursor
        if same and v == same:
            fill = GRAY2
        if done:
            ink = LABEL if given else SYS_GREEN
        if i in bad:
            fill, ink = SYS_RED, BLACK
        if i == cur:
            fill = tuple(c // 3 for c in ACC)
        cv.rrect(x, y, CELL, CELL, 2, fill)
        if i == cur:
            cv.rframe(x, y, CELL, CELL, 2, ACC)
        if v:
            draw_smooth(cv, str(v), x + (CELL - smooth_width(str(v), 7, wt)) // 2, y + 1, 7, ink, wt)

def panel_pair(cv, title, value, y, color=LABEL, tcolor=LABEL2):
    draw_smooth(cv, title, PX, y, 7, tcolor, 0.15)
    draw_smooth(cv, value, PX, y + 10, fit_size(value, X1 - PX + 1, (9, 8, 7), 0.16), color, 0.16)

def render(s):
    cv = Canvas()
    if s["mode"] == "menu":
        header(cv, "SUDOKU", ACC, "KEYS FREE")
        for k, name in enumerate(LEVELS):
            y = 14 + k * 15
            on = k == s["pick"]
            cv.rrect(L, y, R - L + 1, 13, 5, tuple(c // 4 for c in ACC) if on else GRAY6)
            if on:
                cv.rframe(L, y, R - L + 1, 13, 5, ACC)
            draw_smooth(cv, name, L + 5, y + 3, 7, ACC if on else LABEL2, 0.17 if on else 0.15)
            best = s["best"][k]
            rsmooth(cv, ("BEST " + clock(best)) if best else "NEW", R - 5, y + 3, 7, LABEL if on else GRAY1, 0.15)
        csmooth(cv, "INS+N NEW  INS RESUME" if s["cells"] != s["solution"] else "INS+N NEW PUZZLE", 62, 7, LABEL2, 0.15)
        footer(cv, "INS+ENTER LEVEL")
        return cv
    draw_grid(cv, s)
    draw_smooth(cv, SHORT[s["level"]], PX, 2, 7, ACC, 0.17)
    t = clock(s["time"])
    draw_smooth(cv, t, PX, 12, fit_size(t, X1 - PX + 1, (9, 8, 7), 0.16), LABEL if s["mode"] == "play" else SYS_GREEN, 0.16)
    best = s["best"][s["level"]]
    panel_pair(cv, "BEST", clock(best) if best else "--", 27)
    if s["mode"] == "done":
        draw_smooth(cv, "DONE!", PX, 52, 8, SYS_GREEN, 0.17)
        if s["new_best"]:
            draw_smooth(cv, "BEST!", PX, 64, 7, SYS_YELLOW, 0.17)
        draw_smooth(cv, "INS+N", PX, 77, 7, GRAY1, 0.15)
    elif s["msg"]:
        ok = s["msg"] == "ALL OK"
        word = s["msg"].split()
        draw_smooth(cv, word[0], PX, 54, 9 if not ok else 7, SYS_GREEN if ok else SYS_RED, 0.17)
        draw_smooth(cv, word[1], PX, 66, 7, SYS_GREEN if ok else SYS_RED, 0.15)
    elif s["hint"] >= 0:
        key, word = (("INS+ENTER", "CHECK"), ("INS+N", "NEW"), ("INS", "PAUSE"))[s["hint"]]
        if smooth_width(key, 8, 0.17) > X1 - PX + 1:      # too wide for the panel: INS+ on a line of its own
            draw_smooth(cv, "INS+", PX, 52, 7, LABEL, 0.17)
            draw_smooth(cv, key[4:], PX, 61, 8, LABEL, 0.17)
            draw_smooth(cv, word, PX, 72, 7, GRAY1, 0.15)
        else:
            draw_smooth(cv, key, PX, 54, 8, LABEL, 0.17)
            draw_smooth(cv, word, PX, 66, 7, GRAY1, 0.15)
    else:
        panel_pair(cv, "LEFT", str(s["left"]), 52)
    return cv

def previews():
    t = [1000.0]
    a = App(now=lambda: t[0], rng=random.Random(5), persist=False)
    a.new_game(1)
    for i in range(81):                                        # fill part of the grid with right answers
        if not a.givens[i] and i % 3 == 0 and i < 60:
            a.cells[i] = a.solution[i]
    a.cur = 31
    empty = [i for i in range(81) if not a.cells[i] and i // 9 == 3]
    a.cells[empty[0]] = a.cells[27] if a.cells[27] else a.solution[empty[0]] % 9 + 1
    a.s["best"] = [312, 655, 0]
    t[0] += 252
    a.on_key("F10")
    t[0] += 7
    one = a.snapshot()
    a.on_key("F9")
    a.on_key("F10")
    two = a.snapshot()
    b = App(now=lambda: t[0], rng=random.Random(9), persist=False)
    b.new_game(0)
    b.s["best"] = [377, 655, 0]
    b.cells = list(b.solution)
    b.cells[80] = 0
    b.cur = 80
    t[0] += 341
    b.on_key(str(b.solution[80]))
    t[0] += 8
    return [("1_check.png", one), ("2_menu.png", two), ("3_solved.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    for k, seeds in enumerate(SEEDS):
        counts = [solve(parse(p), 2)[0] for p in seeds]
        check("every %s seed has exactly one solution" % LEVELS[k], counts, [1] * len(seeds))
        check("%s seeds are clean" % LEVELS[k], [p for p in seeds if len(p) != 81], [])
    check("clue counts", [min(81 - p.count(".") for p in s) for s in SEEDS], [38, 30, 23])
    rng = random.Random(3)
    t0 = time.time()
    for level in (0, 1, 2):
        for _ in range(3):
            g, sol = new_puzzle(level, rng)
            check("shuffled puzzle stays unique", solve(g, 2)[0], 1)
            check("solution is a full valid grid", (0 in sol, conflicts(sol)), (False, set()))
            check("givens agree with the solution", [i for i in range(81) if g[i] and g[i] != sol[i]], [])
    check("nine new puzzles in under 2 s", time.time() - t0 < 2, True)
    check("no solution", solve(parse("11" + "." * 79))[0], 0)
    check("many solutions", solve([0] * 81, 2)[0], 2)
    cells = [0] * 81
    cells[0] = cells[8] = 5                                  # same row
    cells[10] = 7; cells[73] = 7                             # same column (1 and 73 are column 1)
    cells[20] = 7                                            # same box as 10
    cells[40] = 3
    check("conflicts", sorted(conflicts(cells)), [0, 8, 10, 20, 73])
    check("clock", (clock(5), clock(754), clock(7300)), ("0:05", "12:34", "2H"))
    t = [100.0]
    a = App(now=lambda: t[0], rng=random.Random(1), persist=False)
    check("starts playing", (a.mode, typing_paused.is_set(), a.cur), ("play", False, 40))
    a.cur = 0
    for k in ("LEFT", "UP"): a.on_key(k)
    check("arrows wrap", a.cur, 80)
    a.on_key("RIGHT")
    check("right wraps in the row", a.cur, 72)
    free = next(i for i in range(81) if not a.givens[i])
    given = next(i for i in range(81) if a.givens[i])
    a.cur = given
    a.on_key("5" if a.givens[given] != 5 else "6")
    check("a given cannot change", a.cells[given], a.givens[given])
    a.cur = free
    wrong = next(d for d in range(1, 10) if d != a.solution[free])
    a.on_key(str(wrong)); check("enter digit", a.cells[free], wrong)
    a.on_key("CLEAR"); check("clear", a.cells[free], 0)
    a.on_key(str(wrong)); a.on_key("0"); check("zero clears", a.cells[free], 0)
    row = [i for i in range(free // 9 * 9, free // 9 * 9 + 9) if a.cells[i]]
    if row:
        a.on_key(str(a.cells[row[0]]))
        a.on_key("F10")
        check("check marks the clash", (free in a.checked, row[0] in a.checked, a.msg.endswith("CLASH")), (True, True, True))
        a.on_key("CLEAR")
        check("an edit clears the marks", (a.checked, a.msg), (set(), ""))
    a.on_key("F10"); check("no clash", a.msg, "ALL OK")
    t[0] += 30
    a.on_key("F9")
    check("pause frees the keys and stops the clock", (a.mode, typing_paused.is_set(), int(a.time())), ("menu", True, 30))
    t[0] += 500
    check("clock stays stopped in the menu", int(a.time()), 30)
    render(a.snapshot())
    a.on_key("5")
    check("digits are ignored in the menu", a.cells[free], 0)
    a.on_key("F9")
    check("F9 resumes", (a.mode, typing_paused.is_set()), ("play", False))
    t[0] += 10
    for i in range(81):
        if not a.cells[i]:
            a.cur = i; a.on_key(str(a.solution[i]))
    s = a.snapshot()
    check("solved", (s["mode"], s["won"], s["best"], s["time"], typing_paused.is_set()),
          ("done", [1, 0, 0], [40, 0, 0], 40, True))
    render(s)
    a.on_key("F11")
    check("F11 after solving opens the menu", a.mode, "menu")
    a.on_key("F10"); a.on_key("F10")
    check("F10 picks the level", a.pick, 2)
    a.on_key("F11")
    check("new hard puzzle", (a.mode, a.level, a.time(), a.cells == a.givens, typing_paused.is_set()),
          ("play", 2, 0.0, True, False))
    a.on_key("F11")
    check("F11 while playing opens the menu", (a.mode, a.pick), ("menu", 2))
    a.on_key("F9")
    saved = dict(a.s)
    b = App(now=lambda: t[0], rng=random.Random(2), persist=False)
    b.s = saved
    check("a saved game is restored", (b._restore(), b.givens == a.givens, b.mode), (True, True, "play"))
    b.s = dict(saved, game="12x")
    check("a broken save is ignored", b._restore(), False)
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("sudoku sim:", "ok" if ok else "FAILED")
    return ok
