"""ROG AZOTH II Mines -- Minesweeper on a 12x7 field.

Move the cursor with the arrow keys, Enter opens a cell, INS+SPACE plants or lifts a flag. The first cell you open is
always safe, empty areas open by themselves, and Enter on an opened number whose flags are all set opens its
neighbours. The clock and the number of mines left are on top; the best time of each difficulty is saved.
Keys: while a game is active the arrow keys and Enter are swallowed (other programs do not receive them).
  INS pause / resume: gives the arrow keys and Enter back to other programs (also after a minute without a key)
  INS+SPACE or INS+2 flag   INS+BACKSPACE or INS+3 next difficulty (new game)   INS+arrows / INS+ENTER move / open
  INS+ESC quit   (keys pressed with Ctrl or Alt are never swallowed)
  Spare keys: F9 pause / resume   F10 flag   F11 next difficulty   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x0D: "ENTER", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "ENTER", "INS+SPACE": "F10", "INS+BACKSPACE": "F11"}
COLS, ROWS = 12, 7
DIFFS = (("EASY", 8), ("NORMAL", 12), ("HARD", 16))
IDLE = 60                                      # seconds without a key before the game pauses and frees the keys
MOVES = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}

def neighbours(i):
    x, y = i % COLS, i // COLS
    return [(y + dy) * COLS + x + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)
            if (dx or dy) and 0 <= x + dx < COLS and 0 <= y + dy < ROWS]

def lay_mines(rng, n, safe):
    """n mine positions that keep the first opened cell (and its neighbours, when there is room) free."""
    keep = {safe} | set(neighbours(safe))
    free = [i for i in range(COLS * ROWS) if i not in keep]
    if len(free) < n:
        free = [i for i in range(COLS * ROWS) if i != safe]
    return set(rng.sample(free, n))

def counts(mines):
    return [sum(j in mines for j in neighbours(i)) for i in range(COLS * ROWS)]

def flood(start, mines, num, opened):
    """Open `start`; from every opened cell without a mine next to it keep opening its neighbours. Returns new cells."""
    new, todo = [], [start]
    while todo:
        i = todo.pop()
        if i in opened or i in mines:
            continue
        opened.add(i)
        new.append(i)
        if num[i] == 0:
            todo.extend(j for j in neighbours(i) if j not in opened)
    return new

def fmt_time(t):
    t = int(t)
    return "%d:%02d" % (t // 60, t % 60) if t < 6000 else "99:59"

class App:
    def __init__(self, rng=None, now=time.monotonic, persist=True, load=None, save=None):
        self.rng, self.now, self.persist = rng or random.Random(), now, persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"diff": 1, "best": [0, 0, 0], "won": 0, "played": 0}
        self.s = self._load(d) if persist else dict(d)
        if not (0 <= self.s["diff"] < len(DIFFS)):
            self.s["diff"] = 1
        b = self.s["best"]
        self.s["best"] = [v if type(v) is int and v > 0 else 0 for v in (list(b) + [0, 0, 0])[:3]]
        self.paused, self.hint_until, self.last_key = False, now() + 8, now()
        self.new_game()
    def start(self):
        self._pause(self.paused)
    def stop(self):
        typing_paused.clear()
    def store(self):
        if self.persist:
            self._save(self.s)
    def _pause(self, p):
        if p and not self.paused and self.t_run is not None:
            self.elapsed += self.now() - self.t_run            # the clock stops while paused
            self.t_run = None
        elif not p and self.paused and self.state == "play" and self.mines:
            self.t_run = self.now()
        self.paused = p
        (typing_paused.set if p else typing_paused.clear)()
    def new_game(self):
        self.mines, self.num, self.opened, self.flags = set(), [0] * (COLS * ROWS), set(), set()
        self.cur, self.state, self.boom, self.newbest = (COLS // 2, ROWS // 2), "play", -1, False
        self.elapsed, self.t_run = 0.0, None
    def time(self):
        return self.elapsed + (self.now() - self.t_run if self.t_run is not None else 0)
    def open(self, i):
        """Open a cell (or, on an opened number with its flags set, its neighbours). Returns the cells opened."""
        if self.state != "play" or i in self.flags:
            return []
        if not self.mines:                                     # the first click decides where the mines are
            self.mines = lay_mines(self.rng, DIFFS[self.s["diff"]][1], i)
            self.num = counts(self.mines)
            self.t_run = self.now()
        if i in self.opened:
            around = neighbours(i)
            if self.num[i] == 0 or sum(j in self.flags for j in around) != self.num[i]:
                return []
            targets = [j for j in around if j not in self.flags and j not in self.opened]
        else:
            targets = [i]
        new = []
        for j in targets:
            if j in self.mines:
                self.boom = j
                self._end(False)
                return new
            new += flood(j, self.mines, self.num, self.opened)
        self.flags -= self.opened
        if len(self.opened) == COLS * ROWS - len(self.mines):
            self._end(True)
        return new
    def _end(self, won):
        self.elapsed = self.time()
        self.t_run = None
        self.state = "won" if won else "lost"
        self.s["played"] += 1
        if won:
            self.flags = set(self.mines)
            self.s["won"] += 1
            t, d = max(1, int(self.elapsed)), self.s["diff"]
            if not self.s["best"][d] or t < self.s["best"][d]:
                self.s["best"][d], self.newbest = t, True
        self.store()
    def on_key(self, key):
        self.last_key = self.now()
        if key == "F9":
            self._pause(not self.paused)
            self.hint_until = self.now() + 6
        elif key == "F11":
            self.s["diff"] = (self.s["diff"] + 1) % len(DIFFS)
            self.store()
            self.new_game()
            self._pause(False)
            self.hint_until = self.now() + 6
        elif self.paused:
            return
        elif key in MOVES:
            dx, dy = MOVES[key]
            self.cur = ((self.cur[0] + dx) % COLS, (self.cur[1] + dy) % ROWS)
        elif key == "ENTER":
            if self.state != "play":
                self.new_game()
            else:
                self.open(self.cur[1] * COLS + self.cur[0])
        elif key == "F10" and self.state == "play":
            i = self.cur[1] * COLS + self.cur[0]
            if i not in self.opened:
                self.flags ^= {i}
    def snapshot(self):
        t = self.now()
        if not self.paused and t - self.last_key > IDLE:
            self._pause(True)
        cells = []
        for i in range(COLS * ROWS):
            if i in self.opened:
                cells.append(self.num[i])                       # 0..8: opened
            elif self.state == "lost" and i in self.mines:
                cells.append(11 if i == self.boom else 10)      # 10 mine, 11 the mine that went off
            elif i in self.flags:
                cells.append(13 if self.state == "lost" else 12)  # 12 flag, 13 wrong flag
            else:
                cells.append(9)                                 # 9 closed
        name, n = DIFFS[self.s["diff"]]
        return dict(cells=cells, cur=self.cur, state=self.state, paused=self.paused, diff=name,
                    left=n - len(self.flags), time=int(self.time()), best=self.s["best"][self.s["diff"]],
                    newbest=self.newbest, hint=t < self.hint_until)

ACCENT = SYS_ORANGE
PITCH, CELL = 9, 8
GX, GY = CX - (COLS * PITCH - 1) // 2, 13
NUMC = {1: SYS_CYAN, 2: SYS_GREEN, 3: SYS_RED, 4: SYS_PURPLE, 5: SYS_ORANGE, 6: SYS_TEAL, 7: LABEL, 8: GRAY1}

def fill_poly(cv, pts, c, a=1.0):
    """A filled polygon with smooth edges (3x3 samples per pixel)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    for yy in range(int(min(ys)), int(max(ys)) + 1):
        for xx in range(int(min(xs)), int(max(xs)) + 1):
            hit = 0
            for sy in (0.17, 0.5, 0.83):
                for sx in (0.17, 0.5, 0.83):
                    px, py, inside = xx + sx, yy + sy, False
                    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                        if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                            inside = not inside
                    hit += inside
            cv.blend(xx, yy, c, a * hit / 9.0)

def flag(cv, x, y):
    cv.rect(x + 3, y + 2, 1, 5, LABEL)
    fill_poly(cv, [(x + 3.5, y + 1.5), (x + 7.0, y + 3.2), (x + 3.5, y + 5.0)], SYS_RED)

def render(s):
    cv = Canvas()
    header(cv, "MINES", ACCENT, "%d LEFT  %s" % (s["left"], fmt_time(s["time"])))
    for i, v in enumerate(s["cells"]):
        x, y = GX + (i % COLS) * PITCH, GY + (i // COLS) * PITCH
        if v <= 8:
            cv.rrect(x, y, CELL, CELL, 2, GRAY6)
            if v:
                csmooth(cv, str(v), y + 1, 7, NUMC[v], 0.18, x + CELL / 2.0 + 0.5)
        elif v == 9:
            cv.rrect(x, y, CELL, CELL, 2, GRAY3)
        elif v in (10, 11):
            cv.rrect(x, y, CELL, CELL, 2, SYS_RED if v == 11 else GRAY5)
            cv.dot(x + 4, y + 4, 2.3, BLACK if v == 11 else LABEL)
        else:
            cv.rrect(x, y, CELL, CELL, 2, GRAY3)
            flag(cv, x, y)
            if v == 13:                                         # a flag where there was no mine
                cv.polyline([(x + 1, y + 1), (x + 7, y + 7)], 1.2, SYS_ORANGE)
                cv.polyline([(x + 7, y + 1), (x + 1, y + 7)], 1.2, SYS_ORANGE)
    if s["state"] == "play" and not s["paused"]:
        cx, cy = s["cur"]
        cv.rframe(GX + cx * PITCH - 1, GY + cy * PITCH - 1, CELL + 2, CELL + 2, 3, LABEL, 1.3)
    if s["paused"]:
        cv.rrect(CX - 38, 26, 76, 36, 6, GRAY6)
        cv.rframe(CX - 38, 26, 76, 36, 6, GRAY3)
        csmooth(cv, "PAUSED", 31, 9, LABEL, 0.17)
        csmooth(cv, "KEYS ARE FREE", 46, 7, LABEL2, 0.15)
        footer(cv, "INS PLAY  INS+3 LEVEL")
    elif s["hint"]:
        footer(cv, "INS+2 FLAG  INS PAUSE")
    elif s["state"] == "won":
        footer(cv, "NEW BEST! ENTER NEW" if s["newbest"] else "CLEARED!  ENTER NEW", SYS_GREEN)
    elif s["state"] == "lost":
        footer(cv, "BOOM!  ENTER TO RETRY", SYS_RED)
    else:
        footer(cv, s["diff"] + ("  BEST " + fmt_time(s["best"]) if s["best"] else ""), LABEL2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    out = []
    for name, seed, opens, state in (("1_playing.png", 4, [(5, 3), (0, 0)], "play"),
                                     ("2_cleared.png", 9, None, "won"), ("3_boom.png", 4, [(5, 3)], "lost")):
        c = FakeClock()
        a = App(random.Random(seed), c, persist=False)
        a.open(3 * COLS + 5)
        c.t += 47
        if state == "play":
            for i in range(COLS * ROWS):                       # flag two mines next to opened numbers
                if i in a.mines and any(j in a.opened for j in neighbours(i)) and len(a.flags) < 3:
                    a.flags.add(i)
            a.cur, a.s["best"] = (8, 2), [0, 52, 0]
        elif state == "won":
            for i in range(COLS * ROWS):
                if i not in a.mines:
                    a.open(i)
        else:
            a.flags.add(next(i for i in range(COLS * ROWS) if i not in a.mines and i not in a.opened))
            a.open(next(iter(sorted(a.mines))))
        a.hint_until = 0
        out.append((name, a.snapshot()))
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("corner has 3 neighbours", sorted(neighbours(0)), [1, COLS, COLS + 1])
    check("middle has 8 neighbours", len(neighbours(2 * COLS + 3)), 8)
    # flood fill on a known field: one mine in the corner
    mines = {0}
    num = counts(mines)
    check("counts around a corner mine", (num[1], num[COLS], num[COLS + 1], num[2]), (1, 1, 1, 0))
    opened = set()
    new = flood(COLS * ROWS - 1, mines, num, opened)
    check("flood fill opens everything but the mine", (len(new), 0 in opened), (COLS * ROWS - 1, False))
    opened = set()
    check("a number opens only itself", flood(1, mines, num, opened), [1])
    wall = {r * COLS + 4 for r in range(ROWS)}                 # a wall of mines stops the fill
    opened = set()
    flood(COLS - 1, wall, counts(wall), opened)
    check("flood stops at numbers", (max(i % COLS for i in opened), min(i % COLS for i in opened)), (COLS - 1, 5))
    # first click is always safe, for every difficulty and many seeds
    safe = True
    for seed in range(60):
        for d in range(len(DIFFS)):
            m = lay_mines(random.Random(seed), DIFFS[d][1], seed % (COLS * ROWS))
            safe &= len(m) == DIFFS[d][1] and seed % (COLS * ROWS) not in m
            safe &= not (set(neighbours(seed % (COLS * ROWS))) & m)
    check("first click and its neighbours are safe", safe, True)
    # a whole game through on_key, with a fake save file
    disk = {}
    c = FakeClock()
    a = App(random.Random(3), c, load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    a.on_key("ENTER")
    check("first open starts the clock and is safe", (a.state, len(a.opened) > 1, a.t_run is not None), ("play", True, True))
    c.t += 10
    a.on_key("F9")
    check("pause frees the keys and stops the clock", (typing_paused.is_set(), a.snapshot()["time"]), (True, 10))
    c.t += 100
    a.on_key("RIGHT")
    check("paused: arrows are ignored", a.cur, (COLS // 2, ROWS // 2))
    a.on_key("F9")
    check("resume", (typing_paused.is_set(), a.snapshot()["time"]), (False, 10))
    closed = next(i for i in range(COLS * ROWS) if i not in a.opened)
    a.cur = (closed % COLS, closed // COLS)
    a.on_key("F10")
    check("flag", (closed in a.flags, a.snapshot()["left"]), (True, DIFFS[1][1] - 1))
    a.on_key("ENTER")
    check("a flagged cell does not open", closed in a.opened, False)
    a.on_key("F10")
    check("flag lifted", closed in a.flags, False)
    # chord: flag all mines around an opened number, then Enter on it opens the rest
    num_cell = next((i for i in sorted(a.opened) if a.num[i] and any(j not in a.opened and j not in a.mines
                                                                       for j in neighbours(i))), None)
    if num_cell is not None:
        for j in neighbours(num_cell):
            if j in a.mines:
                a.flags.add(j)
        before = len(a.opened)
        a.open(num_cell)
        check("chord opens the unflagged neighbours", len(a.opened) > before, True)
    c.t += 5
    for i in range(COLS * ROWS):
        if i not in a.mines:
            a.open(i)
    s = a.snapshot()
    check("won", (s["state"], s["newbest"], s["left"], s["time"]), ("won", True, 0, 15))
    check("best time saved", (disk.get("best"), disk.get("won"), disk.get("played")), ([0, 15, 0], 1, 1))
    b = App(random.Random(5), c, load=lambda d: dict(d, **disk), save=lambda d: disk.update(d))
    check("saved best is read back", b.snapshot()["best"], 15)
    b.on_key("ENTER")
    b.open(next(iter(b.mines)))
    s = b.snapshot()
    check("lost", (s["state"], 11 in s["cells"], b.s["played"]), ("lost", True, 2))
    render(s)
    b.on_key("ENTER")
    check("Enter after the end starts a new game", (b.state, b.mines, b.opened), ("play", set(), set()))
    b.on_key("F11")
    check("F11 changes the difficulty", (b.snapshot()["diff"], disk.get("diff")), ("HARD", 2))
    c.t += IDLE + 1
    check("idle pauses", (b.snapshot()["paused"], typing_paused.is_set()), (True, True))
    b.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    bad = App(random.Random(1), c, load=lambda d: dict(d, diff=7, best=[-3, "x"]), save=lambda d: None)
    check("bad saved values are fixed", (bad.s["diff"], bad.s["best"]), (1, [0, 0, 0]))
    for _, sn in previews():
        render(sn)
    print("mines sim:", "ok" if ok else "FAILED")
    return ok
