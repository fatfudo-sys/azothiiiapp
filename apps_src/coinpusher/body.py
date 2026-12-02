"""ROG AZOTH II Coin Pusher -- an arcade coin pusher seen from above, played with virtual coins.

Drop coins (tap INS) through a chute that sweeps along the back. They land in front of a pusher that slides in and
out, pile up, and get shoved towards the front edge: coins pushed over the front come back to you, coins that slide
off the sides are lost. Now and then a bonus drops in: a big gold coin (10), a gem (25) or a wall that stops side
losses for 30 seconds. The board is saved, so the pile stays; a free coin comes every 2 minutes while you have
fewer than 20 (also while the app is closed). For fun only: virtual coins, no real money, nothing to buy.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS drop a coin   INS+LEFT / INS+RIGHT aim the chute (it waits there a few seconds)   INS+ENTER stats
  INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 drop   F10 aim left   F11 aim right   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
# F13: a key the keyboard does not have, reached only with INS+ENTER
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13"}
REPEAT = (0x79, 0x7A)
INS_KEYS = {"INS": "F9", "INS+SPACE": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F13",
            "INS+BACKSPACE": None}
COLS, ROWS, MAXH = 9, 7, 3         # the board: columns across, rows from the back (0) to the front edge (ROWS - 1)
STEP = 0.55                        # one frame on the keyboard screen; the physics moves one step per frame
PUSH = (0, 1, 2, 1)                # how far the pusher reaches into the board, changing every second step
FLIGHT, ITEM_FLIGHT = 2, 3         # steps a coin (an item) takes from the chute to the board
MAX_FLIGHT = 4                     # coins in the air at once
SCATTER = (0.25, 0.5, 0.25)        # a coin lands one column left / straight / one column right of the chute
SLIDE = 0.9                        # chance that a coin landing on other coins slides off sideways
TUMBLE = 0.4                       # chance that a pushed stack sheds its top coin sideways
OUTWARD = 0.7                      # coins slide away from the middle more often than towards it
GUTTER = 0.3                       # chance that a coin pushed off a front corner drops into the side gutter
BONUS = (("g", 1 / 120.0), ("j", 1 / 500.0), ("w", 1 / 300.0))     # items that drop in with a coin, and how often
VALUE = {"c": 1, "g": 10, "j": 25, "w": 0}
WALL_STEPS = int(30 / STEP)        # the wall bonus lasts 30 seconds
HOLD_STEPS = int(6 / STEP)         # the chute waits where you aimed it this long, then sweeps again
START = 50
FREE_EVERY, FREE_CAP = 120, 20     # a free coin every 2 minutes while you have fewer than 20
CASCADE = 6                        # a push that wins this much is called a cascade

def mmss(sec):
    sec = max(0, int(sec + 0.999))
    return "%d:%02d" % (sec // 60, sec % 60)

def new_state(rng=None):
    """A fresh machine: coins in hand and a board that already holds one layer of coins at the front."""
    board = ["" if r < 3 else "c" for r in range(ROWS) for _ in range(COLS)]
    if rng is not None:                                    # a few small stacks so the first pushes pay something
        for _ in range(6):
            i = (rng.randrange(3, ROWS)) * COLS + rng.randrange(COLS)
            board[i] += "c"
    seeded = sum(len(x) for x in board)
    return dict(hand=START, board=board, k=0, flights=[], wall=0, aim=COLS // 2, dir=1, hold=0, dropped=0, won=0,
                bonus=0, lost=0, lost_items=0, golds=0, gems=0, walls=0, granted=START, seeded=seeded, best=0,
                free_ts=0.0, ts=0.0)

def free_coins(hand, free_ts, now):
    """(coins to add, new free_ts): one coin per FREE_EVERY seconds while the hand is below FREE_CAP, never past it.
    The timer restarts when the hand is full or the clock went backwards."""
    if free_ts <= 0 or free_ts > now or hand >= FREE_CAP:
        return 0, now
    n = int((now - free_ts) // FREE_EVERY)
    add = min(n, FREE_CAP - hand)
    if hand + add >= FREE_CAP:
        return add, now
    return add, free_ts + n * FREE_EVERY

class Game:
    """The machine without keys or clock: drop() and step() change it, everything else only reads it."""
    def __init__(self, rng, state=None):
        self.rng = rng
        st = new_state(rng)
        if state:
            st.update(state)
        self.s = st
        b = st["board"]
        self.grid = [[list(b[r * COLS + c]) for c in range(COLS)] for r in range(ROWS)]
        self.falls = []                                    # this step: (column, tokens, lost?) gone over an edge
        self.spills = []                                   # this step: (row, side) where a coin slid off a side
        self.step_won = 0

    # ---- reading
    def p(self):
        return PUSH[(self.s["k"] // 2) % len(PUSH)]
    def board_coins(self):
        return sum(cell.count("c") for row in self.grid for cell in row)
    def flight_coins(self):
        return sum(1 for f in self.s["flights"] if f[2] == "c")
    def total(self):
        """Every coin that ever came into the game: given, already on the board at the start, or paid by a bonus."""
        return self.s["granted"] + self.s["seeded"] + self.s["bonus"]
    def save_board(self):
        self.s["board"] = ["".join(self.grid[r][c]) for r in range(ROWS) for c in range(COLS)]
        return self.s

    # ---- actions
    def drop(self):
        s = self.s
        if s["hand"] < 1 or len(s["flights"]) >= MAX_FLIGHT:
            return False
        s["hand"] -= 1
        s["dropped"] += 1
        u, acc, off = self.rng.random(), 0.0, 0
        for i, w in enumerate(SCATTER):
            acc += w
            if u < acc:
                off = i - len(SCATTER) // 2
                break
        s["flights"].append([max(0, min(COLS - 1, s["aim"] + off)), FLIGHT, "c"])
        u, acc = self.rng.random(), 0.0
        for tok, chance in BONUS:
            acc += chance
            if u < acc:
                s["flights"].append([self.rng.randrange(COLS), ITEM_FLIGHT, tok])
                break
        return True
    def aim(self, d):
        s = self.s
        s["aim"] = max(0, min(COLS - 1, s["aim"] + d))
        s["dir"], s["hold"] = d, HOLD_STEPS

    # ---- physics
    def _out(self, c):
        """Which way a coin slides from column c: away from the middle with chance OUTWARD."""
        mid = (COLS - 1) / 2.0
        d = 1 if c > mid else -1 if c < mid else self.rng.choice((-1, 1))
        return d if self.rng.random() < OUTWARD else -d
    def _win(self, col, toks):
        s, gain, lost = self.s, 0, []
        for t in toks:
            if (col in (0, COLS - 1)) and not s["wall"] and self.rng.random() < GUTTER:
                lost.append(t)                             # into the gutter at a front corner
                if t == "c":
                    s["lost"] += 1
                else:
                    s["lost_items"] += 1
                continue
            if t == "c":
                s["won"] += 1
            else:
                s["bonus"] += VALUE[t]
                s["hand"] += VALUE[t]
                s[{"g": "golds", "j": "gems", "w": "walls"}[t]] += 1
                if t == "w":
                    s["wall"] = max(s["wall"], WALL_STEPS)
            if t == "c":
                s["hand"] += 1
            gain += VALUE[t]
        won = [t for t in toks]
        for t in lost:
            won.remove(t)
        if won:
            self.falls.append((col, "".join(won), False))
        if lost:
            self.falls.append((col, "".join(lost), True))
        self.step_won += gain
    def _lose_side(self, row, side, t):
        if t == "c":
            self.s["lost"] += 1
        else:
            self.s["lost_items"] += 1
        self.spills.append((row, side))
    def _place(self, r, c, t):
        """A token lands on cell (r, c): it stays, or slides sideways over other coins until it finds room or goes
        off a side (lost, unless the wall is up)."""
        for _ in range(COLS * 2):
            if r >= ROWS:
                self._win(c, t)
                return
            cell = self.grid[r][c]
            if not cell or (len(cell) < MAXH and self.rng.random() >= SLIDE):
                cell.append(t)
                return
            nc = c + self._out(c)
            if not 0 <= nc < COLS:
                if not self.s["wall"]:
                    self._lose_side(r, -1 if nc < 0 else 1, t)
                    return
                if len(cell) < MAXH:                       # the wall stops it: it stays on its stack
                    cell.append(t)
                    return
                r += 1                                     # a full stack against the wall: it slides forward
                continue
            c = nc
        r = min(r, ROWS - 1)
        self.grid[r][c].append(t)                         # (never reached in practice) keep the coin, do not lose it
    def _push(self, r):
        """The pusher reaches into row r: in every column the coins touching it move one row forward, the whole
        closed line of them; the one at the front edge falls."""
        for c in range(COLS):
            if not self.grid[r][c]:
                continue
            j = r
            while j + 1 < ROWS and self.grid[j + 1][c]:
                j += 1
            if j == ROWS - 1:
                self._win(c, self.grid[j][c])
                self.grid[j][c] = []
                j -= 1
            for rr in range(j, r - 1, -1):
                self.grid[rr + 1][c], self.grid[rr][c] = self.grid[rr][c], []
            for rr in range(r + 1, min(j + 2, ROWS)):
                cell = self.grid[rr][c]
                if len(cell) >= 2 and self.rng.random() < TUMBLE:
                    t = cell.pop()
                    nc = c + self._out(c)
                    if not 0 <= nc < COLS:
                        if self.s["wall"]:
                            cell.append(t)
                        else:
                            self._lose_side(rr, -1 if nc < 0 else 1, t)
                    elif len(self.grid[rr][nc]) < MAXH:
                        self.grid[rr][nc].append(t)
                    else:
                        cell.append(t)
    def step(self):
        s = self.s
        self.falls, self.spills, self.step_won = [], [], 0
        s["k"] += 1
        if s["wall"] > 0:
            s["wall"] -= 1
        if s["hold"] > 0:
            s["hold"] -= 1
        else:                                              # the chute sweeps along the back by itself
            if not 0 <= s["aim"] + s["dir"] < COLS:
                s["dir"] = -s["dir"]
            s["aim"] += s["dir"]
        p = self.p()
        landing, keep = [], []
        for f in s["flights"]:
            f[1] -= 1
            (landing if f[1] <= 0 else keep).append(f)
        s["flights"] = keep
        for col, _, tok in landing:
            self._place(p, col, tok)
        if s["k"] % 2 == 0:
            old = PUSH[(s["k"] // 2 - 1) % len(PUSH)]
            if p > old:
                for r in range(old, p):
                    self._push(r)
        s["best"] = max(s["best"], self.step_won)
        return self.step_won

class App:
    def __init__(self, now=time.time, rng=None, persist=True, state=None, load=None, save=None):
        self.now, self.persist = now, persist
        self.rng = rng or random.Random()
        self._load, self._save = load or load_settings, save or save_settings
        d = new_state()
        if state is not None:
            raw = dict(d, **state)
        elif persist:
            raw = self._load(dict(d, board=[], flights=[]))
        else:
            raw = None
        self.game = Game(self.rng, clean(raw))
        t = self.now()
        s = self.game.s
        add, s["free_ts"] = free_coins(s["hand"], s["free_ts"] or t, t)
        s["hand"] += add
        s["granted"] += add
        self.t0, self.done = t, 0                          # the physics clock: steps done since t0
        self.page, self.session, self.recent = 0, 0, []
        self.msg, self.msg_until, self.saved = "", 0.0, t
        if add:
            self.say("AWAY: +%d FREE COIN%s" % (add, "" if add == 1 else "S"), 10)
        self.hint_until = t + 6
        self.store()

    def start(self): pass
    def stop(self):
        self.tick()
        self.store()
    def store(self):
        self.game.s["ts"] = self.now()
        self.saved = self.now()
        if self.persist:
            self._save(self.game.save_board())
        else:
            self.game.save_board()

    def say(self, text, secs=4):
        self.msg, self.msg_until = text, self.now() + secs

    def tick(self):
        """Run the steps that are due (at most a few dozen: after a long pause the board simply waits)."""
        t = self.now()
        due = int((t - self.t0) / STEP)
        if due - self.done > 40 or due < self.done:
            self.done = due
        g = self.game
        while self.done < due:
            self.done += 1
            gain = g.step()
            self.session += gain
            self.recent = [(age + 1, f) for age, f in self.recent if age < 1] + [(0, f) for f in g.falls]
            for col, toks, lost in g.falls:
                if not lost and "g" in toks:
                    self.say("GOLD COIN +10")
                elif not lost and "j" in toks:
                    self.say("GEM +25")
                elif not lost and "w" in toks:
                    self.say("WALL! SIDES SAFE 30S")
            if gain >= CASCADE and not self.msg_until > t:
                self.say("CASCADE +%d" % gain, 3)
            if gain >= CASCADE:
                beep((784, 60), (988, 60), (1319, 90))
            elif gain:
                beep((988, 40))
        s = g.s
        add, s["free_ts"] = free_coins(s["hand"], s["free_ts"], t)
        if add:
            s["hand"] += add
            s["granted"] += add
            self.say("FREE COIN +%d" % add)
            self.store()
        elif t - self.saved > 20:
            self.store()

    def on_key(self, key):
        self.tick()
        self.hint_until = self.now() + 6
        g = self.game
        if key == "F13":
            self.page = 1 - self.page
        elif self.page:
            self.page = 0
        elif key == "F9":
            if g.s["hand"] < 1:
                self.say("FREE COIN IN " + mmss(g.s["free_ts"] + FREE_EVERY - self.now()))
            elif not g.drop():
                self.say("WAIT FOR THE COINS")
            else:
                beep((523, 25))
        elif key in ("F10", "F11"):
            g.aim(-1 if key == "F10" else 1)

    def snapshot(self):
        self.tick()
        t, s, g = self.now(), self.game.s, self.game
        msg = self.msg if t < self.msg_until else ""
        free = mmss(s["free_ts"] + FREE_EVERY - t) if s["hand"] < FREE_CAP else ""
        if self.page:
            paid = s["won"] + s["bonus"]
            return dict(mode="stats", hand=s["hand"], dropped=s["dropped"], paid=paid, lost=s["lost"],
                        rate=int(round(100.0 * paid / s["dropped"])) if s["dropped"] else -1, best=s["best"],
                        items=(s["golds"], s["gems"], s["walls"]), free=free, msg=msg)
        return dict(mode="board", hand=s["hand"], board=tuple(g.save_board()["board"]), p=g.p(), aim=s["aim"],
                    held=s["hold"] > 0, flights=tuple((f[0], f[1], f[2]) for f in s["flights"]),
                    recent=tuple(self.recent), wall=int(s["wall"] * STEP + 0.999) if s["wall"] else 0,
                    session=self.session, msg=msg, hint=t < self.hint_until, free=free if s["hand"] < 1 else "")

def clean(raw):
    """A saved state made safe: wrong types, a damaged board or coins inside the pusher are repaired (or a fresh
    machine is started) so that the game never crashes on a bad file."""
    if not isinstance(raw, dict):
        return None
    d = new_state()
    out = {}
    for k, v in d.items():
        got = raw.get(k, v)
        if isinstance(v, float) and isinstance(got, int):
            got = float(got)
        out[k] = got if type(got) is type(v) else v
    for k, v in out.items():
        if isinstance(v, (int, float)) and not v >= 0:
            out[k] = d[k]
    b = out["board"]
    if len(b) != ROWS * COLS or not all(isinstance(x, str) and len(x) <= MAXH and set(x) <= set("cgjw") for x in b):
        return None
    fl = []
    for f in out["flights"]:
        if (isinstance(f, list) and len(f) == 3 and isinstance(f[0], int) and 0 <= f[0] < COLS and isinstance(f[1], int)
                and f[2] in VALUE):
            fl.append([f[0], max(1, min(ITEM_FLIGHT, f[1])), f[2]])
    out["flights"] = fl[:MAX_FLIGHT + 1]
    out["aim"] = min(COLS - 1, out["aim"])
    out["dir"] = 1 if out["dir"] >= 0 else -1
    p = PUSH[(out["k"] // 2) % len(PUSH)]
    b = list(b)
    for r in range(p):                                     # nothing may sit inside the pusher: move it in front
        for c in range(COLS):
            if b[r * COLS + c]:
                b[p * COLS + c] = (b[p * COLS + c] + b[r * COLS + c])[:MAXH]
                b[r * COLS + c] = ""
    out["board"] = b
    # keep the books true after a repair: every coin on the board was dropped or there from the start, and every
    # coin anywhere was given, there from the start or paid by a bonus
    counted = sum(x.count("c") for x in b) + sum(1 for f in fl if f[2] == "c")
    out["lost"] = max(0, out["dropped"] + out["seeded"] - counted - out["won"])
    out["seeded"] += max(0, counted + out["won"] + out["lost"] - out["dropped"] - out["seeded"])
    out["granted"] = out["hand"] + counted + out["lost"] - out["seeded"] - out["bonus"]
    if out["granted"] < 0:
        out["bonus"] -= out["granted"]
        out["granted"] = 0
    return out

# ---------------------------------------------------------------- drawing
ACCENT = SYS_YELLOW
GOLD, RIM, SHINE = (255, 196, 40), (190, 125, 15), (255, 240, 170)
BX, CW, BY, RH = 31, 11, 17, 7     # board left, cell width, board top, row height
BW, BH = COLS * CW, ROWS * RH

def cx_of(c):
    return BX + c * CW + CW / 2.0

def cy_of(r):
    return BY + r * RH + RH / 2.0

def token(cv, t, x, y, a=1.0):
    if t == "c":
        cv.dot(x, y, 4.0, RIM, a)
        cv.dot(x, y - 0.4, 3.0, GOLD, a)
        cv.dot(x - 1.2, y - 1.6, 0.8, SHINE, a * 0.9)
    elif t == "g":                                         # the big gold coin, worth 10
        cv.dot(x, y, 5.0, (150, 95, 0), a)
        cv.dot(x, y - 0.4, 4.2, (255, 225, 80), a)
        cv.ring(x, y - 0.4, 2.6, 1.0, RIM, 1.0, -90, a)
        cv.dot(x - 1.6, y - 2.0, 0.9, LABEL, a)
    elif t == "j":                                         # the gem, worth 25
        pts = [(x - 4, y - 1.5), (x - 2, y - 4), (x + 2, y - 4), (x + 4, y - 1.5), (x, y + 4)]
        cv.polyline(pts + [pts[0]], 1.2, (40, 150, 230), a)
        cv.dot(x, y - 1, 2.6, SYS_CYAN, a)
        cv.dot(x - 1, y - 2.2, 0.9, LABEL, a)
    elif t == "w":                                         # the wall bonus: a little teal brick
        cv.rrect(int(x - 4.5), int(y - 3), 9, 6, 1.5, SYS_TEAL, a)
        cv.rect(int(x - 3), int(y), 7, 1, (20, 90, 100))
        cv.rect(int(x), int(y - 2), 1, 2, (20, 90, 100))

def stack(cv, toks, x, y, a=1.0):
    for i, t in enumerate(toks):                           # each coin of a stack a little higher, so piles show
        if i:
            cv.dot(x, y - 2.4 * i + 1.6, 3.6, (120, 75, 5), a)
        token(cv, t, x, y - 2.4 * i, a)

def render_board(cv, s):
    wall = s["wall"] > 0
    side = SYS_TEAL if wall else (70, 22, 26)
    cv.rrect(BX - 6, BY, 4, BH, 2, side)                   # the side gutters (lost), or the wall
    cv.rrect(BX + BW + 2, BY, 4, BH, 2, side)
    cv.rrect(BX - 1, BY - 1, BW + 2, BH + 2, 3, GRAY6)
    for c in (0, COLS - 1):                                # the front corners lead into the gutters
        cv.rect(BX + c * CW + 1, BY + BH - 1, CW - 2, 2, side)
    cv.rect(BX + CW + 1, BY + BH - 1, BW - 2 * CW - 2, 2, GRAY3)
    board = s["board"]
    for r in range(ROWS):
        for c in range(COLS):
            toks = board[r * COLS + c]
            if toks:
                stack(cv, toks, cx_of(c), cy_of(r) + 0.5)
    py = BY + s["p"] * RH                                  # the pusher: a metal shelf, its face at py
    cv.rect(BX - 1, BY - 4, BW + 2, py - BY + 4, GRAY4)
    cv.rect(BX - 1, py - 1, BW + 2, 1, GRAY1)
    for c in range(1, COLS):
        cv.rect(BX + c * CW, BY - 3, 1, max(1, py - BY + 1), GRAY5)
    ax = cx_of(s["aim"])                                   # the chute
    col = ACCENT if s["held"] else (200, 170, 30)
    cv.polyline([(ax - 4, 11), (ax - 2, 14)], 1.4, col)
    cv.polyline([(ax + 4, 11), (ax + 2, 14)], 1.4, col)
    for c, left, tok in s["flights"]:
        x = cx_of(c)
        if left >= FLIGHT:                                 # still up in the chute area
            token(cv, tok, x, 12.5, 0.85)
        else:                                              # dropping onto the board in front of the pusher
            cv.dot(x + 1.5, py + 4.5, 3.5, BLACK, 0.5)
            token(cv, tok, x, py + 1.5)
    for age, (c, toks, lost) in s["recent"]:               # over the edge in the last two steps
        x, y = cx_of(c), BY + BH + 4 + 3 * age
        if lost:
            cv.dot(x + (-6 if c == 0 else 6), y, 2.5, SYS_RED, 0.8 - 0.4 * age)
        else:
            stack(cv, toks, x, y, 1.0 - 0.45 * age)

def render(s):
    cv = Canvas()
    if s["mode"] == "stats":
        draw_smooth(cv, "STATS", L, 2, 8, ACCENT, 0.17)
        rsmooth(cv, "VIRTUAL COINS", R, 2, 7, LABEL2, 0.14)
        g, j, w = s["items"]
        rows = (("COINS DROPPED", str(s["dropped"])), ("PAID BACK", str(s["paid"])),
                ("RETURN", "%d%%" % s["rate"] if s["rate"] >= 0 else "--"), ("BEST PUSH", "+%d" % s["best"]),
                ("GOLD GEM WALL", "%d %d %d" % (g, j, w)))
        for n, (name, val) in enumerate(rows):
            y = 14 + n * 12
            draw_smooth(cv, name, L, y + 1, 7, LABEL2, 0.15)
            rsmooth(cv, val, R, y, 9, LABEL, 0.17)
        if s["msg"]:
            footer(cv, s["msg"], SYS_ORANGE)
        else:
            footer(cv, "FREE COIN IN " + s["free"] if s["free"] else "INS BACK TO THE BOARD", GRAY1)
        return cv
    render_board(cv, s)
    draw_smooth(cv, "COIN PUSHER", L, 2, 8, ACCENT, 0.17)
    txt = str(s["hand"])
    rsmooth(cv, txt, R, 2, 8, LABEL if s["hand"] else SYS_RED, 0.15)
    x = R - smooth_width(txt, 8, 0.15) - 5
    cv.dot(x, 5.5, 3.2, RIM)
    cv.dot(x, 5.3, 2.3, GOLD)
    if s["msg"]:
        good = s["msg"].startswith(("+", "GOLD", "GEM", "WALL", "CASCADE", "FREE", "AWAY"))
        footer(cv, s["msg"], SYS_GREEN if good else SYS_ORANGE)
    elif s["hand"] < 1:
        footer(cv, "FREE COIN IN " + s["free"], SYS_ORANGE)
    elif s["hint"]:
        footer(cv, "INS DROP  INS+<> AIM")
    elif s["wall"]:
        footer(cv, "WALL UP %dS" % s["wall"], SYS_TEAL)
    else:
        footer(cv, "WON %d THIS TIME" % s["session"], GRAY2)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1.0e6): self.t = t
    def __call__(self): return self.t

def _app(seed=3, state=None):
    c = FakeClock()
    return App(now=c, rng=random.Random(seed), persist=False, state=state), c

def play(app, clock, steps, every=2, aim=None):
    """Let time pass step by step, dropping a coin every `every` steps (aiming at a column if asked)."""
    for i in range(steps):
        if every and i % every == 0:
            if aim is not None and app.game.s["aim"] != aim:
                app.game.aim(1 if aim > app.game.s["aim"] else -1)
            app.on_key("F9")
        clock.t += STEP
        app.tick()

def long_run(seed, drops, every=2, aim=None, hand=None):
    """A long game straight on Game: (return rate after the board has filled, the game)."""
    g = Game(random.Random(seed))
    g.s["hand"] = hand or drops + 10
    g.s["granted"] = g.s["hand"]
    warm, base = drops // 10, None
    i = 0
    while g.s["dropped"] < drops:
        if i % every == 0:
            if aim is not None:
                g.s["aim"], g.s["hold"] = aim, 5
            g.drop()
        g.step()
        i += 1
        if base is None and g.s["dropped"] >= warm:
            base = (g.s["dropped"], g.s["won"] + g.s["bonus"])
    for _ in range(4):
        g.step()
    return (g.s["won"] + g.s["bonus"] - base[1]) / float(g.s["dropped"] - base[0]), g

def previews():
    one, c1 = _app(seed=4)
    play(one, c1, 18, every=1)
    c1.t += STEP * 0.5
    one.hint_until = 0
    one.msg_until = 0
    two, c2 = _app(seed=7)
    play(two, c2, 90, every=1)
    two.game.s["hand"] = 37
    for _ in range(3):                                     # find a step in which several stacks go over the edge
        two.on_key("F9")
    for _ in range(40):
        c2.t += STEP
        two.tick()
        if sum(1 for age, f in two.recent if age == 0 and not f[2]) >= 3:
            break
    two.hint_until = 0
    three, c3 = _app(seed=9)
    play(three, c3, 160, every=2)
    three.game.s.update(golds=2, gems=1, walls=1)
    three.on_key("F13")
    return [("1_board.png", one.snapshot()), ("2_cascade.png", two.snapshot()), ("3_stats.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def books(g):
        """Coins are never made or destroyed: hand + board + air + lost = all coins that came in."""
        s = g.s
        return (s["hand"] + g.board_coins() + g.flight_coins() + s["lost"] == g.total(),
                s["dropped"] + s["seeded"] == g.board_coins() + g.flight_coins() + s["won"] + s["lost"])
    def give(g, n):
        g.s["hand"] += n
        g.s["granted"] += n
    def pusher_clear(g):
        return all(not g.grid[r][c] for r in range(g.p()) for c in range(COLS))
    # -- the free coins
    check("free coin every 2 minutes", free_coins(5, 1000.0, 1000.0 + 250), (2, 1240.0))
    check("only up to 20", free_coins(15, 1000.0, 1000.0 + 3600 * 5), (5, 1000.0 + 3600 * 5))
    check("a full hand restarts the timer", free_coins(20, 1000.0, 5000.0), (0, 5000.0))
    check("a clock that went back", free_coins(3, 9000.0, 5000.0), (0, 5000.0))
    # -- physics on a small, known board
    g = Game(random.Random(1))
    check("a new machine", (g.s["hand"], g.board_coins(), g.p(), books(g)), (START, g.s["seeded"], 0, (True, True)))
    g.grid = [[[] for _ in range(COLS)] for _ in range(ROWS)]
    g.s["seeded"] = 6
    g.s["hand"] = g.s["granted"] = 10
    g.grid[0][4] = ["c"]
    for r in range(2, ROWS):
        g.grid[r][4] = ["c"]
    g.s["k"] = 1
    g.step()                                               # k = 2: the pusher reaches row 0
    check("a push moves only the closed line in front of it", (g.grid[0][4], g.grid[1][4], g.grid[2][4]), ([], ["c"], ["c"]))
    g.step(); g.step()                                     # k = 4: it reaches row 1; the line now touches the edge
    check("the coin at the front edge falls and is won", (g.s["won"], g.s["hand"], g.grid[1][4], g.falls),
          (1, 11, [], [(4, "c", False)]))
    check("books after a push", books(g), (True, True))
    # -- long runs: conservation, nothing inside the pusher, bounded board, return rate
    rate_sweep, gs = long_run(11, 40000)
    rate_tap, gt = long_run(12, 40000, every=1)
    rate_mid, gm = long_run(13, 40000, aim=COLS // 2)
    print("coinpusher: return over 40000 drops: chute sweeping %.3f, tapping fast %.3f, parked in the middle %.3f" %
          (rate_sweep, rate_tap, rate_mid))
    check("long-run return 85-95% when the chute sweeps", 0.85 <= rate_sweep <= 0.95, True)
    check("tapping fast is no better", 0.75 <= rate_tap <= rate_sweep + 0.02, True)
    check("aiming at the middle is skill, but still under 100%", rate_mid < 1.0, True)
    for name, gg in (("sweep", gs), ("tap", gt), ("middle", gm)):
        check(name + ": coins conserved", books(gg), (True, True))
        check(name + ": bonus items came and were paid", gg.s["golds"] > 0 and gg.s["bonus"] > 0, True)
    worst, clear, most = (True, True), True, 0
    h = Game(random.Random(21))
    h.s["hand"] = h.s["granted"] = 20000
    for i in range(30000):
        if i % 3:
            h.drop()
        if i % 50 == 0:
            h.aim(1 if (i // 50) % 2 else -1)
        h.step()
        clear = clear and pusher_clear(h)
        if i % 97 == 0:
            b = books(h)
            worst = b if not all(b) else worst
        most = max(most, h.board_coins() + sum(len(x) - x.count("c") for row in h.grid for x in row))
    check("coins conserved at every point", worst, (True, True))
    check("no coin is ever inside the pusher", clear, True)
    check("the board stays bounded", most <= ROWS * COLS * MAXH, True)
    check("stacks never pass the height limit", max(len(x) for row in h.grid for x in row) <= MAXH, True)
    # -- the wall bonus stops side losses
    w = Game(random.Random(5))
    w.s["hand"] = w.s["granted"] = 3000
    w.s["wall"] = 10 ** 6
    for i in range(6000):
        if i % 2 == 0:
            w.drop()
        w.aim(-1)                                          # keep it at the left side
        w.step()
    check("with the wall nothing is lost", (w.s["lost"], books(w)), (0, (True, True)))
    # -- determinism with a seed
    a1, a2 = long_run(99, 3000)[1], long_run(99, 3000)[1]
    check("same seed, same game", (a1.save_board()["board"], a1.s["won"], a1.s["lost"]),
          (a2.save_board()["board"], a2.s["won"], a2.s["lost"]))
    # -- the app: keys, chute, flights, stats page
    app, c = _app()
    s0 = app.snapshot()
    check("start", (s0["hand"], s0["mode"], s0["hint"]), (START, "board", True))
    app.on_key("F9")
    s = app.snapshot()
    check("a coin in the air", (s["hand"], len(s["flights"]), s["flights"][0][1]), (START - 1, 1, FLIGHT))
    for _ in range(MAX_FLIGHT + 2):
        app.on_key("F9")
    check("at most a few coins in the air", (len(app.game.s["flights"]) <= MAX_FLIGHT + 1, app.msg),
          (True, "WAIT FOR THE COINS"))
    app.on_key("F10"); app.on_key("F10")
    check("aim left and wait there", (app.game.s["aim"], app.game.s["hold"]), (COLS // 2 - 2, HOLD_STEPS))
    for _ in range(3):
        c.t += STEP
        app.tick()
    check("the chute holds", app.game.s["aim"], COLS // 2 - 2)
    for _ in range(HOLD_STEPS + 2):
        c.t += STEP
        app.tick()
    check("then sweeps again", app.game.s["aim"] != COLS // 2 - 2, True)
    check("books in the app", books(app.game), (True, True))
    app.on_key("F13")
    check("INS+ENTER: stats", app.snapshot()["mode"], "stats")
    n = app.game.s["dropped"]
    app.on_key("F9")
    check("INS: back to the board without dropping", (app.snapshot()["mode"], app.game.s["dropped"]), ("board", n))
    # -- out of coins: a free one every two minutes
    e, ce = _app(seed=6)
    give(e.game, -START)
    e.game.s["free_ts"] = ce.t
    e.on_key("F9")
    check("no coins", (e.game.s["dropped"], e.msg), (0, "FREE COIN IN 2:00"))
    ce.t += FREE_EVERY + 1
    e.snapshot()
    check("a free coin after two minutes", (e.game.s["hand"], e.game.s["granted"]), (1, 1))
    check("books with free coins", books(e.game), (True, True))
    # -- save, load, offline catch-up
    disk = {}
    ck = FakeClock()
    f = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    for _ in range(10):
        f.on_key("F9")
        ck.t += STEP
        f.tick()
    give(f.game, 3 - f.game.s["hand"])
    f.stop()
    before = (list(disk["board"]), disk["won"], disk["dropped"])
    ck.t += 3 * 3600                                       # three hours away: at most 20 coins
    f2 = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: disk.update(d))
    check("the board is still there", (f2.game.save_board()["board"], f2.game.s["won"], f2.game.s["dropped"]),
          (before[0], before[1], before[2]))
    check("offline free coins are capped", (f2.game.s["hand"], f2.msg), (FREE_CAP, "AWAY: +17 FREE COINS"))
    check("books after loading", books(f2.game), (True, True))
    ck.t += 50
    f3 = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: None)
    check("no free coins with a full hand", f3.game.s["hand"], FREE_CAP)
    for bad in ({"board": ["x"] * 63}, {"board": ["c"] * 5}, {"hand": -3, "k": "no"}, {"flights": [[99, 1, "c"], "z"]},
                {"board": ["cc"] * (ROWS * COLS), "k": 4}):
        b = App(now=FakeClock(), rng=random.Random(1), load=lambda d, x=bad: dict(d, **x), save=lambda d: None)
        check("a damaged save is repaired: %s" % sorted(bad), (books(b.game), pusher_clear(b.game), b.game.s["hand"] >= 0),
              ((True, True), True, True))
        render(b.snapshot())
    check("App() works with persist=False", App(persist=False).snapshot()["mode"], "board")
    # -- text fits; every screen draws
    for t in ("INS DROP  INS+<> AIM", "WALL! SIDES SAFE 30S", "FREE COIN IN 2:00", "AWAY: +20 FREE COINS",
              "INS BACK TO THE BOARD", "WON 1234 THIS TIME"):
        check("fits: " + t, smooth_width(t, 7) <= R - L + 1, True)
    check("the board fits the safe area", (BX - 6 >= X0, BX + BW + 6 <= X1 + 1, BY + BH + 10 <= 77), (True, True, True))
    check("snapshot is stable", app.snapshot() == app.snapshot(), True)
    x, cx = _app(seed=8)
    x.game.s["wall"] = WALL_STEPS
    x.game.s["hand"] = 0
    for _ in range(30):
        x.game.s["hand"] += 1
        x.on_key("F9")
        cx.t += STEP
        render(x.snapshot())
    for _, sn in previews():
        render(sn)
    print("coinpusher sim:", "ok" if ok else "FAILED")
    return ok
