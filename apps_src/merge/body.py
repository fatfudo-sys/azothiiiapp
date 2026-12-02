"""ROG AZOTH II Merge -- slide the tiles, join equal numbers, reach 2048.

A 4x4 board of numbered tiles. An arrow key slides every tile that way; two equal tiles that meet become one with
their sum (each tile joins only once per move), and a new 2 or 4 appears. Reach 2048 to win, then keep going if you
like. INS+BACKSPACE takes the last move back (once). The board, the score and the best score are saved.
Keys: while a game is active the arrow keys are swallowed (other programs do not receive them).
  INS pause / resume: gives the arrow keys back to other programs (also after a minute without a key)
  INS+BACKSPACE or INS+2 undo the last move   INS+ENTER or INS+3 new game (press twice)   INS+arrows slide too
  INS+ESC quit   (keys pressed with Ctrl or Alt are never swallowed)
  Spare keys: F9 pause / resume   F10 undo   F11 new game   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F10", "INS+ENTER": "F11"}
N, GOAL, IDLE = 4, 2048, 60
LINES = {"LEFT": [[r * N + c for c in range(N)] for r in range(N)],
         "RIGHT": [[r * N + c for c in reversed(range(N))] for r in range(N)],
         "UP": [[r * N + c for r in range(N)] for c in range(N)],
         "DOWN": [[r * N + c for r in reversed(range(N))] for c in range(N)]}

def slide(line):
    """Slide one line towards its start: (new line, points). A tile made by joining does not join again."""
    vals = [v for v in line if v]
    out, pts, i = [], 0, 0
    while i < len(vals):
        if i + 1 < len(vals) and vals[i] == vals[i + 1]:
            out.append(vals[i] * 2)
            pts += vals[i] * 2
            i += 2
        else:
            out.append(vals[i])
            i += 1
    return out + [0] * (len(line) - len(out)), pts

def move(board, d):
    """The board after sliding in direction d: (new board, points)."""
    new, pts = list(board), 0
    for idx in LINES[d]:
        vals, p = slide([board[i] for i in idx])
        pts += p
        for i, v in zip(idx, vals):
            new[i] = v
    return new, pts

def can_move(board):
    return any(move(board, d)[0] != board for d in LINES)

def spawn(board, rng):
    empty = [i for i, v in enumerate(board) if not v]
    if empty:
        board[rng.choice(empty)] = 4 if rng.random() < 0.1 else 2

def valid_board(b):
    return isinstance(b, list) and len(b) == N * N and all(type(v) is int and (v == 0 or (v >= 2 and v & (v - 1) == 0))
                                                         for v in b)

class App:
    def __init__(self, rng=None, now=time.monotonic, persist=True, load=None, save=None):
        self.rng, self.now, self.persist = rng or random.Random(), now, persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"board": [], "score": 0, "best": 0, "reached": 0}
        self.s = self._load(d) if persist else dict(d)
        self.paused, self.prev, self.confirm_until = False, None, 0.0
        self.hint_until, self.last_key = now() + 8, now()
        if valid_board(self.s["board"]) and any(self.s["board"]) and self.s["score"] >= 0:
            self.board, self.score, self.reached = list(self.s["board"]), self.s["score"], bool(self.s["reached"])
            self.state = "play" if can_move(self.board) else "over"
        else:
            self.new_game()
        self.best = max(self.s["best"], self.score, 0)
    def start(self):
        self._pause(self.paused)
    def stop(self):
        typing_paused.clear()
    def _pause(self, p):
        self.paused = p
        (typing_paused.set if p else typing_paused.clear)()
    def store(self):
        self.s.update(board=list(self.board), score=self.score, best=self.best, reached=int(self.reached))
        if self.persist:
            self._save(self.s)
    def new_game(self):
        self.board, self.score, self.reached, self.state, self.prev = [0] * (N * N), 0, False, "play", None
        spawn(self.board, self.rng)
        spawn(self.board, self.rng)
    def slide(self, d):
        new, pts = move(self.board, d)
        if new == self.board:
            return False
        self.prev = (list(self.board), self.score, self.reached)
        spawn(new, self.rng)
        self.board, self.score = new, self.score + pts
        self.best = max(self.best, self.score)
        if not self.reached and max(new) >= GOAL:
            self.reached, self.state = True, "win"             # shown until the next arrow key
        elif not can_move(new):
            self.state = "over"
        return True
    def on_key(self, key):
        t = self.now()
        self.last_key = t
        if key == "F9":
            self._pause(not self.paused)
            self.hint_until = t + 6
        elif key == "F11":
            if t < self.confirm_until or self.state == "over":
                self.new_game()
                self.confirm_until = 0.0
                self._pause(False)
                self.store()
            else:
                self.confirm_until = t + 4
        elif self.paused:
            return
        elif key == "F10":
            if self.prev:
                self.board, self.score, self.reached = self.prev
                self.prev, self.state = None, "play"
                self.store()
        elif key in LINES:
            if self.state == "win":
                self.state = "play"                            # keep going past 2048
            elif self.state == "play" and self.slide(key):
                self.store()
    def snapshot(self):
        t = self.now()
        if not self.paused and t - self.last_key > IDLE:
            self._pause(True)
        return dict(board=list(self.board), score=self.score, best=self.best, state=self.state, paused=self.paused,
                    undo=self.prev is not None, confirm=t < self.confirm_until, hint=t < self.hint_until)

ACCENT = SYS_YELLOW
TW, TH, GAP = 27, 14, 2
BX, BY = CX - (N * TW + (N - 1) * GAP) // 2, 13
TILES = {2: (GRAY4, LABEL), 4: (GRAY3, LABEL), 8: (SYS_MINT, BLACK), 16: (SYS_TEAL, BLACK), 32: (SYS_BLUE, LABEL),
         64: (SYS_INDIGO, LABEL), 128: (SYS_PURPLE, LABEL), 256: (SYS_PINK, LABEL), 512: (SYS_RED, LABEL),
         1024: (SYS_ORANGE, BLACK), 2048: (SYS_YELLOW, BLACK), 4096: (SYS_GREEN, BLACK)}

def render(s):
    cv = Canvas()
    header(cv, "MERGE", ACCENT, str(s["score"]), LABEL)
    for i, v in enumerate(s["board"]):
        x, y = BX + (i % N) * (TW + GAP), BY + (i // N) * (TH + GAP)
        if not v:
            cv.rrect(x, y, TW, TH, 4, GRAY6)
            continue
        fill, ink = TILES.get(v, (LABEL, BLACK))
        cv.rrect(x, y, TW, TH, 4, fill)
        txt = str(v)
        if len(txt) <= 4:
            size = fit_size(txt, TW - 4, (9, 8, 7), 0.18)
            csmooth(cv, txt, y + (TH - size) // 2, size, ink, 0.18, x + TW / 2.0)
        else:                                                  # five digits: closer together so they fit
            step = (TW - 4) / float(len(txt))
            for k, ch in enumerate(txt):
                csmooth(cv, ch, y + 4, 6, ink, 0.17, x + 2 + step * (k + 0.5))
    card = None
    if s["paused"]:
        card = ("PAUSED", LABEL, "KEYS ARE FREE")
    elif s["state"] == "win":
        card = ("2048!", ACCENT, "ARROW: KEEP GOING")
    elif s["state"] == "over":
        card = ("NO MOVES", SYS_RED, "INS+2 UNDO  INS+3 NEW" if s["undo"] else "INS+3 NEW GAME")
    if card:
        cv.rrect(CX - 58, 26, 116, 34, 7, BLACK)
        cv.rframe(CX - 58, 26, 116, 34, 7, GRAY3)
        csmooth(cv, card[0], 32, 10, card[1], 0.18)
        csmooth(cv, card[2], 48, 7, LABEL2, 0.15)
    if s["confirm"]:
        footer(cv, "PRESS AGAIN: NEW GAME", SYS_ORANGE)
    elif s["paused"]:
        footer(cv, "INS PLAY  BEST %d" % s["best"])
    elif s["hint"]:
        footer(cv, "INS+2 UNDO  INS PAUSE")
    else:
        footer(cv, "BEST %d" % s["best"], LABEL2)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    out = []
    for name, board, score, state in (
            ("1_playing.png", [2, 0, 0, 4, 8, 4, 2, 0, 32, 16, 8, 2, 256, 128, 64, 4], 2732, "play"),
            ("2_2048.png", [4, 2, 0, 0, 16, 8, 4, 2, 128, 64, 32, 8, 2048, 512, 256, 16], 20316, "win"),
            ("3_no_moves.png", [2, 4, 2, 8, 4, 16, 64, 2, 8, 32, 128, 16, 2, 1024, 8, 4], 11248, "over")):
        a = App(random.Random(1), FakeClock(), persist=False)
        a.board, a.score, a.state, a.best = board, score, state, max(score, 9104)
        a.prev = (board, score, False) if state == "over" else None
        a.hint_until = 0
        out.append((name, a.snapshot()))
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("2 2 2 2", slide([2, 2, 2, 2]), ([4, 4, 0, 0], 8))
    check("no double merge: 2 2 4", slide([2, 2, 4, 0]), ([4, 4, 0, 0], 4))
    check("no double merge: 4 4 8", slide([4, 4, 8, 0]), ([8, 8, 0, 0], 8))
    check("gaps close: 4 . 4 8", slide([4, 0, 4, 8]), ([8, 8, 0, 0], 8))
    check("the leading pair joins first: 2 2 2", slide([0, 2, 2, 2]), ([4, 2, 0, 0], 4))
    check("nothing to join", slide([2, 4, 2, 4]), ([2, 4, 2, 4], 0))
    b = [2, 0, 0, 2,
         0, 4, 0, 0,
         0, 4, 0, 8,
         0, 0, 0, 8]
    check("left", move(b, "LEFT"), ([4, 0, 0, 0, 4, 0, 0, 0, 4, 8, 0, 0, 8, 0, 0, 0], 4))
    check("right", move(b, "RIGHT")[0][:4], [0, 0, 0, 4])
    check("up", move(b, "UP"), ([2, 8, 0, 2, 0, 0, 0, 16, 0, 0, 0, 0, 0, 0, 0, 0], 24))
    check("down", move(b, "DOWN")[0][12:], [2, 8, 0, 16])
    full = [2, 4, 2, 4, 4, 2, 4, 2, 2, 4, 2, 4, 4, 2, 4, 2]
    check("stuck board", can_move(full), False)
    check("board with a pair can move", can_move(full[:-1] + [4]), True)
    check("valid boards", (valid_board(full), valid_board([3] + full[1:]), valid_board(full[:5]), valid_board("x")),
          (True, False, False, False))
    disk = {}
    c = FakeClock()
    a = App(random.Random(8), c, load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    check("new game has two tiles", sum(1 for v in a.board if v), 2)
    a.board = [2, 2, 0, 0] + [0] * 12
    a.on_key("LEFT")
    check("move joins, scores and adds a tile", (a.board[0], a.score, sum(1 for v in a.board if v)), (4, 4, 2))
    check("board and score saved", (disk.get("score"), disk.get("board") == a.board, disk.get("best")), (4, True, 4))
    before = list(a.board)
    a.on_key("RIGHT")
    a.on_key("F10")
    check("undo restores the board and score", (a.board, a.score, a.prev), (before, 4, None))
    a.on_key("F10")
    check("only one undo", a.board, before)
    a.on_key("F9")
    a.on_key("UP")
    check("paused: arrows do nothing, keys free", (a.board, typing_paused.is_set()), (before, True))
    a.on_key("F9")
    a.board = [1024, 1024] + [0] * 14
    a.on_key("LEFT")
    check("reaching 2048 wins", (a.state, a.reached, a.board[0]), ("win", True, 2048))
    a.on_key("DOWN")
    check("an arrow keeps going without moving", (a.state, a.board[0]), ("play", 2048))
    a.board = [2048, 1024, 1024, 0] + [0] * 12
    a.on_key("LEFT")
    check("a second 2048-class tile does not win again", a.state, "play")
    a.board, a.state = [2, 4, 2, 4, 4, 2, 4, 2, 8, 4, 2, 4, 8, 16, 8, 0], "play"
    a.on_key("RIGHT")
    s = a.snapshot()
    check("no moves left ends the game", (s["state"], s["undo"], a.board[12] in (2, 4)), ("over", True, True))
    render(s)
    a.state, a.board = "over", list(full)
    a.on_key("F11")
    check("F11 on a lost game starts at once", (a.state, sum(1 for v in a.board if v), a.score), ("play", 2, 0))
    a.board[5] = 64
    a.on_key("F11")
    check("F11 mid-game asks first", (a.board[5], a.snapshot()["confirm"]), (64, True))
    a.on_key("F11")
    check("second F11 starts a new game", a.board[5] in (0, 2, 4), True)
    a.board, a.score = [8, 4] + [0] * 14, 40
    a.on_key("RIGHT")
    b = App(random.Random(2), c, load=lambda d: dict(d, **disk), save=lambda d: None)
    check("saved game is read back", (b.board, b.score, b.best), (a.board, a.score, a.best))
    bad = App(random.Random(2), c, load=lambda d: dict(d, board=[3] * 16, score=5), save=lambda d: None)
    check("a bad saved board starts a new game", (sum(1 for v in bad.board if v), bad.score), (2, 0))
    c.t += IDLE + 1
    check("idle pauses", (b.snapshot()["paused"], typing_paused.is_set()), (True, True))
    b.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("merge sim:", "ok" if ok else "FAILED")
    return ok
