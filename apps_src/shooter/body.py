"""ROG AZOTH II Plane Shooter -- steer left and right, the ship fires on its own.

Shoot down the ships falling from the top: every hit scores 10, and the more you score the faster they come.
A ship that rams you or gets past you costs one of three lives. The screen refreshes about twice a second, so
the game moves one step per refresh. The best score is saved.
Keys: INS start / fire an extra shot   INS+LEFT / INS+RIGHT move (hold to keep moving)   INS+ENTER or INS+2 pause
  INS+ESC quit
  while a game runs, Left / Right and A / D move, Space fires and Esc quits (swallowed only while it runs: paused,
  before the start and after a game they reach other programs)
  spare keys: F9 start / fire   F10 pause   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x25: "LEFT", 0x27: "RIGHT", 0x41: "A", 0x44: "D", 0x20: "SPACE", 0x1B: "ESC", 0x78: "F9", 0x79: "F10"}
REPEAT = (0x25, 0x27, 0x41, 0x44)
INS_KEYS = {"INS": "F9", "INS+1": "F9", "INS+SPACE": "F9", "INS+UP": "F9", "INS+LEFT": "LEFT", "INS+RIGHT": "RIGHT",
            "INS+A": "A", "INS+D": "D", "INS+ENTER": "F10", "INS+2": "F10", "INS+BACKSPACE": None}
MOVES = {"LEFT": -1, "A": -1, "RIGHT": 1, "D": 1}
SHIP_W, SHIP_Y = 7, H - 9
STEP_PX = 7               # pixels moved per key press (a held key repeats)
MAX_NOTCHES = 5           # at most this many presses count per step: holding a key moves about 60 px a second, as before
BULLET_SPEED = 16         # px per step
ENEMY_W, ENEMY_H = 9, 7
LIVES = 3
STEP_S = 0.6              # one step per screen refresh, as before
GRACE_S = 1.5             # after a game the keys stay taken (and do nothing) this long

class Game:
    """The rules, without keys or clock: step(notches) moves everything one step."""
    def __init__(self, rng):
        self.rng = rng
        self.ship_x = CX - SHIP_W // 2
        self.enemies, self.bullets = [], []
        self.score, self.lives, self.tick, self.over = 0, LIVES, 0, False
        self.extra = False                                     # an extra shot asked for this step
        self.stars = [(rng.randint(X0, X1 - 1), rng.randint(0, H - 1)) for _ in range(14)]
    def fire(self):
        self.extra = True
    def step(self, notches):
        if self.over:
            return
        rng = self.rng
        self.tick += 1
        self.ship_x = max(X0, min(X1 - SHIP_W + 1, self.ship_x + notches * STEP_PX))
        sx = self.ship_x + SHIP_W // 2
        shots = [(sx, SHIP_Y)] + ([(sx, SHIP_Y - BULLET_SPEED // 2)] if self.extra else [])
        self.extra = False
        new_b = []
        for bx, by in self.bullets + shots:                    # bullets sweep upwards and hit the first enemy crossed
            top = by - BULLET_SPEED
            hit = None
            for e in self.enemies:
                if e[0] <= bx < e[0] + ENEMY_W and e[1] + ENEMY_H > top and e[1] <= by:
                    if hit is None or e[1] > hit[1]:
                        hit = e
            if hit:
                self.enemies.remove(hit)
                self.score += 10
            elif top > -BULLET_SPEED:
                new_b.append((bx, top))
        self.bullets = new_b
        speed = 5 + min(4, self.score // 150)                  # enemies fall, faster with the score, and drift
        for e in self.enemies:
            e[1] += speed
            e[0] = max(X0, min(X1 + 1 - ENEMY_W, e[0] + rng.choice((-6, -3, 0, 3, 6))))
        p = min(0.9, 0.55 + self.score / 600)
        if rng.random() < p:
            self.enemies.append([rng.randint(X0, X1 + 1 - ENEMY_W), -ENEMY_H])
        if rng.random() < p - 0.4:
            self.enemies.append([rng.randint(X0, X1 + 1 - ENEMY_W), -ENEMY_H - 8])
        keep = []
        for e in self.enemies:                                 # rammed or got past: a life lost
            rams = e[0] < self.ship_x + SHIP_W and e[0] + ENEMY_W > self.ship_x and e[1] + ENEMY_H > SHIP_Y
            if rams or e[1] >= H:
                self.lives -= 1
            else:
                keep.append(e)
        self.enemies = keep
        if self.lives <= 0:
            self.lives, self.over = 0, True

class App:
    def __init__(self, clock=time.monotonic, rng=None, persist=True, load=None, save=None, quit=None):
        self.clock, self.persist, self.rng = clock, persist, rng or random.Random()
        self._load, self._save, self._quit = load or load_settings, save or save_settings, quit or quit_flag.set
        d = {"best": 0}
        self.s = self._load(d) if persist else dict(d)
        self.s["best"] = max(0, self.s["best"])
        self.game = Game(self.rng)
        self.state = "ready"                                   # ready, play, pause, over
        self.notches, self.next_step, self.over_at, self.newbest = 0, 0.0, 0.0, False
    def start(self):
        typing_paused.set()                                    # nothing runs yet: the arrows type as usual
    def stop(self):
        typing_paused.clear()
    def _free(self, free):
        (typing_paused.set if free else typing_paused.clear)()
    def _go(self, now):
        self.state, self.next_step, self.notches = "play", now + STEP_S, 0
        self._free(False)
    def on_key(self, key):
        now = self.clock()
        if key == "ESC":
            if self.state == "play":
                self._quit()
        elif key == "F10":
            if self.state == "play":
                self.state = "pause"
                self._free(True)
            elif self.state == "pause":
                self._go(now)
        elif key in ("F9", "SPACE"):
            if self.state == "play":
                self.game.fire()
            elif self.state == "pause":
                self._go(now)
            elif self.state == "ready" or now - self.over_at >= GRACE_S:
                self.game, self.newbest = Game(self.rng), False
                self._go(now)
        elif key in MOVES and self.state == "play":
            self.notches = max(-MAX_NOTCHES, min(MAX_NOTCHES, self.notches + MOVES[key]))
    def tick(self):
        """At most one step per call, so every step is shown; after a stall the count starts again."""
        now = self.clock()
        if self.state == "over" and now - self.over_at >= GRACE_S and not typing_paused.is_set():
            self._free(True)
        if self.state != "play" or now < self.next_step:
            return
        g = self.game
        g.step(self.notches)
        self.notches = 0
        self.next_step = max(self.next_step + STEP_S, now + STEP_S / 2)
        if g.over:
            self.state, self.over_at = "over", now
            if g.score > self.s["best"]:
                self.s["best"], self.newbest = g.score, True
                if self.persist:
                    self._save(self.s)
    def snapshot(self):
        self.tick()
        g = self.game
        return dict(state=self.state, ship=g.ship_x, enemies=[tuple(e) for e in g.enemies], bullets=list(g.bullets),
                    stars=[(x, (y + g.tick * 3) % H) for x, y in g.stars], score=g.score, lives=g.lives,
                    best=max(self.s["best"], g.score), newbest=self.newbest)

# ---------------------------------------------------------------- drawing
ACCENT = SYS_CYAN
SHIP = ("...#...", "...#...", "..###..", "..###..", "#######", "#######", ".r...r.")
ENEMY = (".RRRRRRR.", ".RwRRRwR.", "RRRRRRRRR", "RRRRRRRRR", "..R...R..", "..R...R..", "..R...R..")

def render(s):
    cv = Canvas()
    st = s["state"]
    for x, y in s["stars"]:
        cv.rect(x, y, 1, 1, GRAY3)
    if st != "over":
        for bx, by in s["bullets"]:
            cv.rrect(bx, by, 1, 5, 0.5, SYS_YELLOW)
        for ex, ey in s["enemies"]:
            cv.sprite(ENEMY, ex, ey, {"R": SYS_RED, "w": LABEL})
        cv.sprite(SHIP, s["ship"], SHIP_Y, {"#": ACCENT, "r": SYS_ORANGE})
    cv.rect(0, 0, X0, H, BLACK)                                # nothing outside the safe area
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    if st == "over":
        cv.rframe(X0, 0, X1 - X0 + 1, H, 8, SYS_RED, 1.5)
        csmooth(cv, "NEW BEST!" if s["newbest"] else "GAME OVER", 12, 9, SYS_GREEN if s["newbest"] else SYS_RED, 0.17)
        csmooth(cv, "%d" % s["score"], 28, 24, SYS_YELLOW, 0.17)
        csmooth(cv, "BEST %d" % s["best"], 60, 7, LABEL2)
        csmooth(cv, "INS AGAIN", 72, 7, GRAY1)
        return cv
    draw_smooth(cv, "%d" % s["score"], L, 2, 8, LABEL, 0.17)
    for i in range(LIVES):                                     # lives as dots, top right
        cv.dot(R - 2.5 - i * 7, 5.5, 2.4, SYS_GREEN if i < s["lives"] else GRAY4)
    if st in ("ready", "pause"):
        cv.rrect(X0 + 8, 16, X1 - X0 - 15, 46, 6, GRAY5, 0.94)
        if st == "ready":
            csmooth(cv, "SHOOTER", 20, 10, ACCENT, 0.17)
            csmooth(cv, "INS+< > MOVE", 34, 7, LABEL2)
            csmooth(cv, "INS START / FIRE", 44, 7, LABEL2)
            csmooth(cv, "BEST %d" % s["best"], 54, 7, GRAY1)
        else:
            csmooth(cv, "PAUSED", 21, 10, LABEL, 0.17)
            csmooth(cv, "KEYS ARE FREE", 36, 7, LABEL2)
            csmooth(cv, "INS GO ON", 48, 7, GRAY1)
    return cv

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(c, random.Random(7), persist=False)
    a.s["best"] = 340
    one = a.snapshot()
    a.on_key("F9")
    rng = random.Random(7)
    for _ in range(14):
        for _ in range(rng.choice((0, 0, 1, 2))):
            a.on_key(rng.choice(("LEFT", "RIGHT")))
        c.t += STEP_S
        a.snapshot()
    a.game.over, a.game.lives = False, max(1, a.game.lives)
    a.state = "play"
    two = a.snapshot()
    a.game.score, a.state, a.newbest = 410, "over", True
    return [("1_start.png", one), ("2_fight.png", two), ("3_over.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    class NoSpawn:
        """Never spawns, never drifts: random() is always 1 and choice() picks 0."""
        def __init__(self, seed): self.r = random.Random(seed)
        def random(self): return 1.0
        def choice(self, seq): return 0 if 0 in seq else seq[0]
        def randint(self, a, b): return self.r.randint(a, b)
    g = Game(NoSpawn(1))
    sx = g.ship_x + SHIP_W // 2
    g.enemies = [[sx - 4, SHIP_Y - 14]]
    g.step(0)
    check("the new bullet hits an enemy above", (g.score, g.enemies), (10, []))
    g.bullets, g.enemies = [], [[sx - 4, SHIP_Y - 60], [sx - 4, SHIP_Y - 40]]
    g.step(0); g.step(0)
    check("a bullet hits the lowest enemy first", g.score, 20)
    g = Game(NoSpawn(1))
    g.enemies = [[X0, H - 4]]
    g.step(0)
    check("an enemy that gets past costs a life", (g.lives, g.enemies), (LIVES - 1, []))
    g.ship_x, g.bullets = X0 + 40, []
    g.enemies = [[X0 + 44, SHIP_Y - 11]]                       # beside the line of fire, but over the ship's wing
    g.step(0)
    check("ramming costs a life", (g.lives, g.score, g.enemies), (LIVES - 2, 0, []))
    g.enemies = [[X0 + 80, H - 2]]
    g.step(0)
    check("three lives, then over", (g.lives, g.over), (0, True))
    g = Game(NoSpawn(1))
    g.step(-99)
    check("the ship stops at the left edge", g.ship_x, X0)
    g.step(99)
    check("and at the right edge", g.ship_x + SHIP_W - 1, X1)
    g = Game(NoSpawn(1))
    g.fire(); g.step(0)
    check("INS fires an extra shot", len(g.bullets), 2)
    g.step(0)
    check("only once", len(g.bullets), 3)
    g = Game(random.Random(5))
    for _ in range(60):
        g.lives = LIVES
        g.step(g.rng.choice((-1, 0, 1)))
        if any(not X0 <= e[0] <= X1 + 1 - ENEMY_W for e in g.enemies):
            check("enemies stay inside", g.enemies, "inside"); break
    check("enemies come", g.score > 0 or len(g.enemies) > 0, True)
    check("faster with the score", (5 + min(4, 0 // 150), 5 + min(4, 2000 // 150)), (5, 9))
    # the app: keys, steps, moving, pause, grace after a game, saved best
    disk, quits = {}, []
    c = FakeClock()
    a = App(c, NoSpawn(3), load=lambda d: dict(d, **disk), save=lambda d: disk.update(d), quit=lambda: quits.append(1))
    a.start()
    check("starts ready with the keys free", (a.state, typing_paused.is_set()), ("ready", True))
    a.on_key("LEFT"); a.on_key("ESC")
    check("before the start nothing moves or quits", (a.game.ship_x, quits), (CX - SHIP_W // 2, []))
    a.on_key("F9")
    check("INS starts and takes the keys", (a.state, typing_paused.is_set()), ("play", False))
    x0 = a.game.ship_x
    a.on_key("LEFT")
    a.snapshot()
    check("no step before its time", (a.game.tick, a.game.ship_x), (0, x0))
    c.t += STEP_S; a.snapshot()
    check("one press moves 7 px", a.game.ship_x, x0 - STEP_PX)
    for _ in range(20):
        a.on_key("RIGHT")
    c.t += STEP_S; a.snapshot()
    check("a held key moves at most 5 x 7 px per step", a.game.ship_x, x0 - STEP_PX + MAX_NOTCHES * STEP_PX)
    a.on_key("A"); a.on_key("D"); a.on_key("D")
    c.t += 30; a.snapshot()
    check("A / D move too; at most one step per frame", (a.game.ship_x, a.game.tick), (x0 + 5 * STEP_PX, 3))
    a.on_key("F10")
    t0 = a.game.tick
    a.on_key("LEFT"); c.t += 10; a.snapshot()
    check("paused: nothing moves, keys free", (a.state, a.game.tick, a.notches, typing_paused.is_set()),
          ("pause", t0, 0, True))
    a.on_key("F9")
    check("INS goes on", (a.state, typing_paused.is_set()), ("play", False))
    a.on_key("ESC")
    check("Esc quits while playing", quits, [1])
    a.game.lives, a.game.score, a.game.enemies = 1, 120, [[X0, H - 1]]
    c.t += STEP_S; s = a.snapshot()
    check("last life lost: over, new best saved", (s["state"], s["lives"], s["newbest"], disk.get("best")),
          ("over", 0, True, 120))
    check("keys still taken just after the end", typing_paused.is_set(), False)
    a.on_key("SPACE")
    check("a late key does not restart", a.state, "over")
    c.t += GRACE_S; a.snapshot()
    check("then the keys are free", typing_paused.is_set(), True)
    a.on_key("F9")
    check("INS plays again", (a.state, a.game.score, a.game.lives), ("play", 0, LIVES))
    b = App(c, NoSpawn(1), load=lambda d: dict(d, **disk), save=lambda d: None)
    check("best is read back", b.snapshot()["best"], 120)
    check("no save file of the old version (it kept nothing): starts at 0", App(c, load=lambda d: d).s["best"], 0)
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+LEFT", "INS+RIGHT", "INS+ENTER", "INS+2", "INS+ESC", "INS+DOWN")],
          ["F9", "LEFT", "RIGHT", "F10", "F10", "QUIT", None])
    layer = InsLayer(t)
    layer.key_down(INS_VK)
    first, again = layer.key_down(0x25), layer.key_down(0x25)
    check("INS+LEFT moves and repeats while held", (first, again[1], 0x25 in REPEAT), ((True, "LEFT", True), "LEFT", True))
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for st in ("ready", "play", "pause", "over"):
        for nb in (True, False):
            render(dict(a.snapshot(), state=st, newbest=nb, enemies=[(X0, -5), (X1 - 8, 80)], bullets=[(CX, -10)]))
    for _, sn in previews():
        render(sn)
    print("shooter sim:", "ok" if ok else "FAILED")
    return ok
