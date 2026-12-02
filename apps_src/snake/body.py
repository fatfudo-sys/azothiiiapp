"""ROG AZOTH II Snake -- the classic snake, one calm step at a time.

The snake moves one cell per step (about one step per screen refresh at the top speed); the arrow keys turn it.
Eat the red dots to grow and score; running into yourself (or into the wall, in WALLS mode) ends the game.
In WRAP mode the snake comes out on the other side. Four speeds; the high score of each mode is saved.
Keys: while the snake is moving the arrow keys are swallowed (other programs do not receive them).
  INS start / pause (paused or over, the arrow keys go back to other programs)   INS+ENTER or INS+2 speed
  INS+BACKSPACE or INS+3 walls / wrap   INS+arrows steer too   INS+ESC quit
  (keys pressed with Ctrl or Alt are never swallowed)
  Spare keys: F9 start / pause   F10 speed   F11 walls / wrap   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
COLS, ROWS = 19, 10
STEPS = (1.3, 1.0, 0.75, 0.55)                 # seconds per step at speed 1..4 (a frame takes about 0.55 s)
DIRS = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}
MODES = ("WALLS", "WRAP")

class Game:
    """The rules, without time or keys: step() moves one cell."""
    def __init__(self, rng, wrap):
        self.rng, self.wrap = rng, wrap
        y = ROWS // 2
        self.body = [(6, y), (5, y), (4, y)]                   # head first
        self.dir, self.turns, self.score, self.alive, self.full = (1, 0), [], 0, True, False
        self.food = self.place_food()
    def place_food(self):
        free = [(x, y) for y in range(ROWS) for x in range(COLS) if (x, y) not in self.body]
        return self.rng.choice(free) if free else None
    def turn(self, d):
        """Queue a turn (at most two ahead, so quick presses between steps are not lost); reversing is ignored."""
        last = self.turns[-1] if self.turns else self.dir
        if d != last and (d[0] + last[0], d[1] + last[1]) != (0, 0) and len(self.turns) < 2:
            self.turns.append(d)
    def step(self, points=1):
        if not self.alive:
            return
        if self.turns:
            self.dir = self.turns.pop(0)
        hx, hy = self.body[0][0] + self.dir[0], self.body[0][1] + self.dir[1]
        if self.wrap:
            hx, hy = hx % COLS, hy % ROWS
        elif not (0 <= hx < COLS and 0 <= hy < ROWS):
            self.alive = False
            return
        eat = (hx, hy) == self.food
        if (hx, hy) in (self.body if eat else self.body[:-1]):  # the tail moves away unless the snake grows
            self.alive = False
            return
        self.body.insert(0, (hx, hy))
        if eat:
            self.score += points
            self.food = self.place_food()
            if self.food is None:                              # the board is full: nothing left to eat
                self.alive, self.full = False, True
        else:
            self.body.pop()

class App:
    def __init__(self, rng=None, now=time.monotonic, persist=True, load=None, save=None):
        self.rng, self.now, self.persist = rng or random.Random(), now, persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"speed": 2, "wrap": 0, "best": [0, 0]}
        self.s = self._load(d) if persist else dict(d)
        self.s["speed"] = self.s["speed"] if 1 <= self.s["speed"] <= len(STEPS) else 2
        self.s["wrap"] = 1 if self.s["wrap"] else 0
        b = list(self.s["best"]) + [0, 0]
        self.s["best"] = [v if type(v) is int and v > 0 else 0 for v in b[:2]]
        self.paused, self.state, self.hint_until, self.newbest = True, "ready", now() + 8, False
        self.game, self.next_step = Game(self.rng, bool(self.s["wrap"])), 0.0
    def start(self):
        self._pause(self.paused)
    def stop(self):
        typing_paused.clear()
    def store(self):
        if self.persist:
            self._save(self.s)
    def _pause(self, p):
        self.paused = p
        (typing_paused.set if p else typing_paused.clear)()
    def new_game(self):
        self.game, self.state, self.newbest = Game(self.rng, bool(self.s["wrap"])), "ready", False
    def on_key(self, key):
        if key == "F9":
            if self.state == "over":
                self.new_game()
            if self.state == "ready" or self.paused:
                self.state = "run"
                self._pause(False)
                self.next_step = self.now() + STEPS[self.s["speed"] - 1]
            else:
                self._pause(True)
            self.hint_until = self.now() + 5
        elif key == "F10":
            self.s["speed"] = self.s["speed"] % len(STEPS) + 1
            self.store()
            self.hint_until = 0
        elif key == "F11":
            self.s["wrap"] = 1 - self.s["wrap"]
            self.store()
            self.new_game()
            self._pause(True)
            self.hint_until = self.now() + 5
        elif key in DIRS and not self.paused and self.state == "run":
            self.game.turn(DIRS[key])
    def tick(self):
        """Take at most one step per call, so every step is shown on the screen."""
        t = self.now()
        if self.state != "run" or self.paused or t < self.next_step:
            return
        g = self.game
        g.step(self.s["speed"])
        self.next_step = max(self.next_step + STEPS[self.s["speed"] - 1], t + 0.3)
        if not g.alive:
            self.state = "over"
            w = self.s["wrap"]
            if g.score > self.s["best"][w]:
                self.s["best"][w], self.newbest = g.score, True
            self.store()
            self._pause(True)                                  # the game is over: give the keys back
    def snapshot(self):
        self.tick()
        g = self.game
        return dict(body=list(g.body), food=g.food, dir=g.dir, score=g.score, best=self.s["best"][self.s["wrap"]],
                    speed=self.s["speed"], wrap=self.s["wrap"], state=self.state, paused=self.paused,
                    full=g.full, newbest=self.newbest, hint=self.now() < self.hint_until)

ACCENT = SYS_GREEN
PITCH, SEG = 6, 5
BX, BY = CX - (COLS * PITCH - 1) // 2, 14
HEAD, TAIL = (60, 230, 110), (20, 110, 120)

def mix(a, b, f):
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))

def render(s):
    cv = Canvas()
    w, h = COLS * PITCH + 1, ROWS * PITCH + 1
    cv.rrect(BX - 1, BY - 1, w + 1, h + 1, 4, GRAY6)
    if not s["wrap"]:
        cv.rframe(BX - 2, BY - 2, w + 3, h + 3, 5, GRAY3, 1.0)
    over = s["state"] == "over"
    header(cv, "SNAKE", ACCENT, "%d" % s["score"], LABEL)
    if s["food"]:
        fx, fy = s["food"]
        cv.dot(BX + fx * PITCH + 2.5, BY + fy * PITCH + 2.5, 2.6, SYS_RED)
    body, n = s["body"], len(s["body"])
    def centre(c):
        return (BX + c[0] * PITCH + 2.5, BY + c[1] * PITCH + 2.5)
    for i in range(n - 1, 0, -1):                              # tail first: a smooth tube, darker towards the tail
        col = mix(HEAD, TAIL, i / max(1, n - 1))
        a, b = body[i], body[i - 1]
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1:
            cv.polyline([centre(a), centre(b)], 4.2, col)
        else:                                                  # the snake went through the edge here
            cv.dot(centre(a)[0], centre(a)[1], 2.1, col)
    hx, hy = centre(body[0])
    cv.dot(hx, hy, 3.3, SYS_RED if over and not s["full"] else HEAD)
    dx, dy = s["dir"]
    for e in (-1, 1):                                          # two eyes looking ahead
        cv.dot(hx + dx * 1.3 + (e * 1.4 if dy else 0), hy + dy * 1.3 + (e * 1.4 if dx else 0), 0.8, BLACK)
    if s["state"] in ("ready", "over") or s["paused"]:
        if s["state"] == "over":
            t1, t2 = ("BOARD FULL!", SYS_GREEN) if s["full"] else ("GAME OVER", SYS_RED), "SCORE %d" % s["score"]
        elif s["state"] == "ready":
            t1, t2 = ("%s  SPEED %d" % (MODES[s["wrap"]], s["speed"]), ACCENT), "INS+2 SPD  INS+3 MODE"
        else:
            t1, t2 = ("PAUSED", LABEL), "KEYS ARE FREE"
        lower = body[0][1] < ROWS // 2                         # away from the head, and from the food if it can
        if s["food"] and body[0][1] == ROWS // 2 and s["food"][1] < ROWS // 2:
            lower = True
        top = BY + ROWS * PITCH - 24 if lower else BY + 1
        cv.rrect(CX - 56, top, 112, 23, 6, BLACK, 0.9)
        cv.rframe(CX - 56, top, 112, 23, 6, GRAY3)
        csmooth(cv, t1[0], top + 3, 8, t1[1], 0.17)
        csmooth(cv, t2, top + 13, 7, LABEL2, 0.15)
    if s["state"] == "run" and not s["paused"]:
        footer(cv, "ARROWS  INS PAUSE" if s["hint"] else "SPEED %d  BEST %d" % (s["speed"], s["best"]),
               GRAY1 if s["hint"] else LABEL2)
    elif s["newbest"]:
        footer(cv, "NEW BEST!  INS AGAIN", SYS_GREEN)
    else:
        footer(cv, ("INS AGAIN" if s["state"] == "over" else "INS PLAY") + "  BEST %d" % s["best"])
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def play(a, c, moves):
    """Run the snake with a list of (steps, key) for previews and checks."""
    for steps, key in moves:
        if key:
            a.on_key(key)
        for _ in range(steps):
            c.t += STEPS[a.s["speed"] - 1]
            a.snapshot()

def previews():
    c = FakeClock()
    a = App(random.Random(7), c, persist=False)
    a.s["best"] = [41, 0]
    a.on_key("F9")
    g = a.game
    g.body = [(9, 4), (8, 4), (7, 4), (6, 4), (6, 5), (6, 6), (7, 6), (8, 6), (9, 6), (10, 6), (11, 6), (12, 6)]
    g.food, g.score, g.dir = (13, 2), 18, (1, 0)
    a.hint_until = 0
    one = a.snapshot()
    c2 = FakeClock()
    b = App(random.Random(3), c2, persist=False)
    b.s.update(wrap=1, speed=4, best=[0, 30])
    b.new_game()
    b.on_key("F9")
    b.game.body = [(2, 3), (1, 3), (0, 3), (18, 3), (17, 3), (16, 3), (16, 2), (16, 1), (15, 1)]
    b.game.dir, b.game.score, b.game.food = (1, 0), 24, (10, 2)
    b.on_key("F9")
    b.hint_until = 0
    two = b.snapshot()
    c3 = FakeClock()
    d = App(random.Random(11), c3, persist=False)
    d.s["best"] = [12, 0]
    d.on_key("F9")
    d.game.body = [(3, 5), (4, 5), (5, 5), (5, 6), (4, 6), (3, 6), (2, 6), (2, 5), (2, 4), (3, 4), (4, 4)]
    d.game.dir, d.game.score, d.game.turns = (0, 1), 15, []
    play(d, c3, [(1, "DOWN")])
    d.hint_until = 0
    return [("1_playing.png", one), ("2_paused_wrap.png", two), ("3_game_over.png", d.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    g = Game(random.Random(1), False)
    check("start", (g.body[0], g.dir, len(g.body), g.food not in g.body), ((6, 5), (1, 0), 3, True))
    g.food = (8, 5)
    g.step(); g.step()
    check("eat grows and scores", (g.body[0], len(g.body), g.score, g.food not in g.body), ((8, 5), 4, 1, True))
    g.turn((-1, 0))
    check("reverse is ignored", g.turns, [])
    g.turn((0, -1)); g.turn((-1, 0)); g.turn((0, 1))
    check("two turns are queued", g.turns, [(0, -1), (-1, 0)])
    g.food = (0, 0)
    g.step(); g.step()
    check("queued turns are taken one per step", (g.body[0], g.dir), ((7, 4), (-1, 0)))
    g = Game(random.Random(1), False)
    g.body, g.dir, g.food = [(COLS - 1, 2), (COLS - 2, 2)], (1, 0), (0, 0)
    g.step()
    check("walls: leaving the board ends the game", g.alive, False)
    g = Game(random.Random(1), True)
    g.body, g.dir, g.food = [(COLS - 1, 2), (COLS - 2, 2)], (1, 0), (0, 0)
    g.step()
    check("wrap: comes out on the other side", (g.alive, g.body[0]), (True, (0, 2)))
    g.body, g.dir, g.food = [(5, 0), (6, 0)], (0, -1), (0, 0)
    g.step()
    check("wrap: top to bottom", g.body[0], (5, ROWS - 1))
    g = Game(random.Random(1), False)
    g.body, g.dir, g.food = [(5, 5), (5, 6), (4, 6), (4, 5), (4, 4)], (0, -1), (0, 0)
    g.turn((-1, 0)); g.step()
    check("running into the body ends the game", g.alive, False)
    g = Game(random.Random(1), False)
    g.body, g.dir, g.food = [(5, 5), (5, 6), (4, 6), (4, 5)], (0, -1), (0, 0)
    g.turn((-1, 0)); g.step()
    check("moving into the cell the tail leaves is fine", (g.alive, g.body[0]), (True, (4, 5)))
    g.body, g.dir, g.food = [(5, 5), (5, 6), (4, 6), (4, 5)], (0, -1), (4, 5)
    g.turns = [(-1, 0)]; g.step()
    check("but not when the snake grows into it", g.alive, False)
    g = Game(random.Random(1), True)
    g.body = [(1, 0)] + [(x, y) for y in range(ROWS) for x in range(COLS) if (x, y) not in ((0, 0), (1, 0))]
    g.food, g.dir = (0, 0), (-1, 0)
    g.step()
    check("a full board ends the game as a win", (g.full, g.alive, g.food), (True, False, None))
    # the app: start paused, play, pause, speed, saved best
    disk = {}
    c = FakeClock()
    a = App(random.Random(5), c, load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    a.start()
    check("starts ready with the keys free", (a.state, a.paused, typing_paused.is_set()), ("ready", True, True))
    play(a, c, [(3, None)])
    check("does not move before F9", a.game.body[0], (6, 5))
    a.on_key("F9")
    check("F9 starts and takes the arrows", (a.state, typing_paused.is_set()), ("run", False))
    a.snapshot()
    check("no step before its time", a.game.body[0], (6, 5))
    play(a, c, [(1, None)])
    check("one step after one interval", a.game.body[0], (7, 5))
    c.t += 10
    a.snapshot()
    check("at most one step per frame", a.game.body[0], (8, 5))
    a.on_key("F9")
    play(a, c, [(3, "UP")])
    check("paused: no steps, arrows ignored", (a.game.body[0], a.game.turns, typing_paused.is_set()), ((8, 5), [], True))
    a.on_key("F9")
    a.game.food = (8, 3)
    play(a, c, [(2, "UP")])
    check("turn and eat; points = speed", (a.game.body[0], a.game.score), ((8, 3), 2))
    a.on_key("F10"); a.on_key("F10"); a.on_key("F10")
    check("speed cycles and is saved", (a.s["speed"], disk.get("speed")), (1, 1))
    play(a, c, [(4, None)])
    s = a.snapshot()
    check("hits the top wall", (s["state"], s["newbest"], s["best"], typing_paused.is_set()), ("over", True, 2, True))
    check("best saved per mode", disk.get("best"), [2, 0])
    render(s)
    a.on_key("F9")
    check("F9 after the end plays again", (a.state, a.game.score, len(a.game.body)), ("run", 0, 3))
    a.on_key("F11")
    check("F11 switches to wrap and resets", (a.s["wrap"], a.state, a.paused, disk.get("wrap")), (1, "ready", True, 1))
    b = App(random.Random(5), c, load=lambda d: dict(d, **disk), save=lambda d: None)
    check("saved settings are read back", (b.s["speed"], b.s["wrap"], b.snapshot()["best"]), (1, 1, 0))
    b.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    bad = App(random.Random(1), c, load=lambda d: dict(d, speed=9, best=["x"]), save=lambda d: None)
    check("bad saved values are fixed", (bad.s["speed"], bad.s["best"]), (2, [0, 0]))
    for _, sn in previews():
        render(sn)
    print("snake sim:", "ok" if ok else "FAILED")
    return ok
