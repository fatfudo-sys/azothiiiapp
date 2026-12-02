"""ROG AZOTH II Memory -- find the pairs among the face-down cards.

Cards lie face down in a grid (3x4, 4x4 or 4x6). Move the cursor with the arrow keys and press Enter to turn a card;
turn two per move. A matching pair stays open, two different cards turn back after a moment (or at your next key).
Clear the board in as few moves as you can: the best of each layout is saved.
Keys: while a game is active the arrow keys and Enter are swallowed (other programs do not receive them).
  INS pause / resume: gives the arrow keys and Enter back to other programs (also after a minute without a key)
  INS+2 new game   INS+BACKSPACE or INS+3 next layout (new game)   INS+arrows / INS+ENTER / INS+SPACE move and turn
  INS+ESC quit   (keys pressed with Ctrl or Alt are never swallowed)
  Spare keys: F9 pause / resume   F10 new game   F11 next layout   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x0D: "ENTER", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "ENTER", "INS+SPACE": "ENTER", "INS+BACKSPACE": "F11"}
LAYOUTS = (("3X4", 3, 4), ("4X4", 4, 4), ("4X6", 4, 6))       # name, rows, columns
SHOW = 1.6                                     # seconds two different cards stay open (two or three frames)
IDLE = 60
MOVES = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}
SYMBOLS = (("dot", SYS_RED), ("ring", SYS_CYAN), ("square", SYS_YELLOW), ("tri", SYS_GREEN), ("diamond", SYS_PURPLE),
           ("plus", SYS_ORANGE), ("tri", SYS_PINK), ("square", SYS_BLUE), ("diamond", SYS_MINT), ("ring", LABEL),
           ("plus", SYS_INDIGO), ("dot", SYS_TEAL))

def deal(rng, pairs):
    deck = [i for i in range(pairs) for _ in (0, 1)]
    rng.shuffle(deck)
    return deck

class App:
    def __init__(self, rng=None, now=time.monotonic, persist=True, load=None, save=None):
        self.rng, self.now, self.persist = rng or random.Random(), now, persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"layout": 2, "best": [0, 0, 0], "won": 0}
        self.s = self._load(d) if persist else dict(d)
        if not (0 <= self.s["layout"] < len(LAYOUTS)):
            self.s["layout"] = 2
        b = list(self.s["best"]) + [0, 0, 0]
        self.s["best"] = [v if type(v) is int and v > 0 else 0 for v in b[:3]]
        self.paused, self.hint_until, self.last_key = False, now() + 8, now()
        self.new_game()
    def start(self):
        self._pause(self.paused)
    def stop(self):
        typing_paused.clear()
    def _pause(self, p):
        self.paused = p
        (typing_paused.set if p else typing_paused.clear)()
    def store(self):
        if self.persist:
            self._save(self.s)
    def new_game(self):
        _, rows, cols = LAYOUTS[self.s["layout"]]
        self.rows, self.cols = rows, cols
        self.deck = deal(self.rng, rows * cols // 2)
        self.up, self.matched, self.cur, self.moves = [], set(), (0, 0), 0
        self.hide_at, self.state, self.newbest = None, "play", False
    def _settle(self):
        """Turn back two different cards that have been shown."""
        if self.hide_at is not None:
            self.up, self.hide_at = [], None
    def flip(self, i):
        """Turn card i. Returns 'match', 'miss', 'one' or '' (nothing happened)."""
        self._settle()
        if self.state != "play" or i in self.matched or i in self.up:
            return ""
        self.up.append(i)
        if len(self.up) < 2:
            return "one"
        self.moves += 1
        a, b = self.up
        if self.deck[a] == self.deck[b]:
            self.matched |= {a, b}
            self.up = []
            if len(self.matched) == len(self.deck):
                self.state = "won"
                self.s["won"] += 1
                k = self.s["layout"]
                if not self.s["best"][k] or self.moves < self.s["best"][k]:
                    self.s["best"][k], self.newbest = self.moves, True
                self.store()
            return "match"
        self.hide_at = self.now() + SHOW
        return "miss"
    def on_key(self, key):
        self.last_key = self.now()
        if key == "F9":
            self._pause(not self.paused)
            self.hint_until = self.now() + 6
        elif key in ("F10", "F11"):
            if key == "F11":
                self.s["layout"] = (self.s["layout"] + 1) % len(LAYOUTS)
                self.store()
            self.new_game()
            self._pause(False)
            self.hint_until = self.now() + 6
        elif self.paused:
            return
        elif key in MOVES:
            self._settle()
            dx, dy = MOVES[key]
            self.cur = ((self.cur[0] + dx) % self.cols, (self.cur[1] + dy) % self.rows)
        elif key == "ENTER":
            if self.state == "won":
                self.new_game()
            else:
                self.flip(self.cur[1] * self.cols + self.cur[0])
    def snapshot(self):
        t = self.now()
        if self.hide_at is not None and t >= self.hide_at:
            self._settle()
        if not self.paused and t - self.last_key > IDLE:
            self._pause(True)
        cards = [self.deck[i] if i in self.up else 100 + self.deck[i] if i in self.matched else -1
                 for i in range(len(self.deck))]
        k = self.s["layout"]
        return dict(cards=cards, rows=self.rows, cols=self.cols, cur=self.cur, moves=self.moves, layout=LAYOUTS[k][0],
                    best=self.s["best"][k], state=self.state, paused=self.paused, newbest=self.newbest,
                    hint=t < self.hint_until)

ACCENT = SYS_PURPLE
AX, AY, AW, AH, GAP = 23, 13, 115, 62, 2       # the area the cards share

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

def symbol(cv, k, cx, cy, r, a=1.0):
    shape, col = SYMBOLS[k % len(SYMBOLS)]
    if shape == "dot":
        cv.dot(cx, cy, r, col, a)
    elif shape == "ring":
        cv.ring(cx, cy, r - 0.7, 1.7, col, 1.0, -90.0, a)
    elif shape == "square":
        q = int(round(r * 1.7))
        cv.rrect(int(round(cx - q / 2.0)), int(round(cy - q / 2.0)), q, q, 1.5, col, a)
    elif shape == "tri":
        fill_poly(cv, [(cx, cy - r * 1.05), (cx + r * 1.15, cy + r * 0.9), (cx - r * 1.15, cy + r * 0.9)], col, a)
    elif shape == "diamond":
        fill_poly(cv, [(cx, cy - r * 1.2), (cx + r * 0.95, cy), (cx, cy + r * 1.2), (cx - r * 0.95, cy)], col, a)
    else:
        t = max(1.6, r * 0.7)
        cv.polyline([(cx - r, cy), (cx + r, cy)], t, col, a)
        cv.polyline([(cx, cy - r), (cx, cy + r)], t, col, a)

def geometry(rows, cols):
    cw = min(24, (AW - (cols - 1) * GAP) // cols)
    ch = (AH - (rows - 1) * GAP) // rows
    x0 = AX + (AW - (cols * cw + (cols - 1) * GAP)) // 2
    return x0, cw, ch

def render(s):
    cv = Canvas()
    header(cv, "MEMORY", ACCENT, "MOVES %d" % s["moves"])
    rows, cols = s["rows"], s["cols"]
    x0, cw, ch = geometry(rows, cols)
    r = min(cw, ch) * 0.3
    for i, v in enumerate(s["cards"]):
        x, y = x0 + (i % cols) * (cw + GAP), AY + (i // cols) * (ch + GAP)
        cx, cy = x + cw / 2.0, y + ch / 2.0
        if v < 0:                                              # face down
            cv.rrect(x, y, cw, ch, 3, GRAY4)
            cv.dot(cx, cy, 1.3, GRAY2)
        elif v >= 100:                                         # found: the symbol stays, dimmed
            symbol(cv, v - 100, cx, cy, r, 0.35)
        else:                                                  # open
            cv.rrect(x, y, cw, ch, 3, GRAY6)
            cv.rframe(x, y, cw, ch, 3, GRAY2)
            symbol(cv, v, cx, cy, r)
    if s["state"] == "play" and not s["paused"]:
        c, rr = s["cur"]
        cv.rframe(x0 + c * (cw + GAP) - 1, AY + rr * (ch + GAP) - 1, cw + 2, ch + 2, 4, LABEL, 1.3)
    card = None
    if s["paused"]:
        card = ("PAUSED", LABEL, "KEYS ARE FREE")
    elif s["state"] == "won":
        card = ("%d MOVES" % s["moves"], SYS_GREEN, "NEW BEST!" if s["newbest"] else "BEST %d" % s["best"])
    if card:
        cv.rrect(CX - 44, 26, 88, 34, 7, BLACK)
        cv.rframe(CX - 44, 26, 88, 34, 7, GRAY3)
        csmooth(cv, card[0], 31, 10, card[1], 0.18)
        csmooth(cv, card[2], 47, 7, LABEL2, 0.15)
    if s["paused"]:
        footer(cv, "INS PLAY  INS+3 LAYOUT")
    elif s["hint"]:
        footer(cv, "ENTER TURN  INS PAUSE")
    elif s["state"] == "won":
        footer(cv, "ENTER NEW GAME", SYS_GREEN)
    else:
        footer(cv, s["layout"] + ("  BEST %d" % s["best"] if s["best"] else ""), LABEL2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(random.Random(6), c, persist=False)
    a.s["best"] = [0, 0, 21]
    pairs = {}
    for i, v in enumerate(a.deck):
        pairs.setdefault(v, []).append(i)
    for v in (0, 3, 5, 9):
        a.flip(pairs[v][0]); a.flip(pairs[v][1])
    a.flip(pairs[1][0]); a.flip(pairs[2][0])                   # a miss, still showing
    a.moves, a.cur = 9, (pairs[2][0] % a.cols, pairs[2][0] // a.cols)
    a.hint_until = 0
    one = a.snapshot()
    b = App(random.Random(2), FakeClock(), persist=False)
    b.s["best"] = [0, 0, 22]
    for v in range(12):
        idx = [i for i, d in enumerate(b.deck) if d == v]
        b.flip(idx[0]); b.flip(idx[1])
    b.moves = 18
    b.newbest, b.s["best"][2] = True, 18
    b.hint_until = 0
    d = App(random.Random(4), FakeClock(), persist=False)
    d.s["layout"], d.s["best"] = 0, [9, 0, 0]
    d.new_game()
    d.flip(5)
    d.cur, d.hint_until = (1, 1), 0
    return [("1_playing.png", one), ("2_cleared.png", b.snapshot()), ("3_small.png", d.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    deck = deal(random.Random(1), 12)
    check("a deck holds every symbol twice", sorted(deck), sorted(list(range(12)) * 2))
    check("the deck is shuffled", deck != sorted(deck), True)
    check("symbols are all different", len(set(SYMBOLS)), len(SYMBOLS))
    for _, rows, cols in LAYOUTS:
        x0, cw, ch = geometry(rows, cols)
        check("layout %dx%d fits" % (rows, cols), (x0 >= AX, x0 + cols * cw + (cols - 1) * GAP <= AX + AW,
                                                 rows * ch + (rows - 1) * GAP <= AH, (rows * cols) % 2), (True,) * 3 + (0,))
    disk = {}
    c = FakeClock()
    a = App(random.Random(3), c, load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    check("default layout 4x6", (a.rows, a.cols, len(a.deck)), (4, 6, 24))
    first = 0
    other = next(i for i in range(1, 24) if a.deck[i] != a.deck[0])
    same = next(i for i in range(1, 24) if a.deck[i] == a.deck[0])
    a.on_key("ENTER")
    check("one card open", (a.snapshot()["cards"][0], a.moves), (a.deck[0], 0))
    a.on_key("ENTER")
    check("the same card twice does nothing", (a.up, a.moves), ([0], 0))
    a.cur = (other % 6, other // 6)
    a.on_key("ENTER")
    s = a.snapshot()
    check("a miss shows both cards", (s["cards"][first] >= 0, s["cards"][other] >= 0, s["moves"]), (True, True, 1))
    c.t += SHOW + 0.1
    s = a.snapshot()
    check("and turns them back after a moment", (s["cards"][first], s["cards"][other]), (-1, -1))
    a.flip(first); a.flip(other)
    a.on_key("RIGHT")
    check("a key turns a miss back at once", (a.up, a.hide_at), ([], None))
    a.flip(first)
    check("a third card after a miss starts a new move", (a.up, a.moves), ([first], 2))
    a.flip(same)
    check("a match stays open", (sorted(a.matched), a.up, a.moves), (sorted([first, same]), [], 3))
    a.flip(first)
    check("a found card cannot be turned", a.up, [])
    a.on_key("F9")
    a.on_key("ENTER")
    check("paused: keys free, Enter ignored", (typing_paused.is_set(), a.up), (True, []))
    a.on_key("F9")
    for v in set(a.deck):
        idx = [i for i, d in enumerate(a.deck) if d == v]
        if idx[0] not in a.matched:
            a.flip(idx[0]); a.flip(idx[1])
    s = a.snapshot()
    check("all pairs found wins", (s["state"], s["moves"], s["newbest"]), ("won", 14, True))
    check("best moves saved per layout", (disk.get("best"), disk.get("won")), ([0, 0, 14], 1))
    render(s)
    a.on_key("ENTER")
    check("Enter after a win deals again", (a.state, a.moves, a.matched), ("play", 0, set()))
    a.on_key("F11")
    check("F11 switches layout and saves it", (a.rows, a.cols, len(a.deck), disk.get("layout")), (3, 4, 12, 0))
    a.cur = (3, 2)
    a.on_key("RIGHT"); a.on_key("DOWN")
    check("cursor wraps around", a.cur, (0, 0))
    b = App(random.Random(3), c, load=lambda d: dict(d, **disk), save=lambda d: None)
    check("saved layout and best are read back", (b.rows, b.s["best"]), (3, [0, 0, 14]))
    bad = App(random.Random(1), c, load=lambda d: dict(d, layout=-1, best=[1.5]), save=lambda d: None)
    check("bad saved values are fixed", (bad.s["layout"], bad.s["best"]), (2, [0, 0, 0]))
    c.t += IDLE + 1
    check("idle pauses", (b.snapshot()["paused"], typing_paused.is_set()), (True, True))
    b.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("memory sim:", "ok" if ok else "FAILED")
    return ok
