"""ROG AZOTH II Dino Jump -- jump the cacti and dodge the birds, one step at a time.

The screen only refreshes about twice a second, so the game is step based: every step the world moves one cell
(two once the score reaches 40). Press jump at any time during a step to jump on the next one. A jump keeps the
dino in the air for four steps; cacti hit only on the ground, birds only in the air. The best score is saved.
Keys: INS jump (and start / restart)   INS+ENTER or INS+2 pause   INS+ESC quit
  while a game runs, Space and Up jump too and Esc quits (these three are swallowed only while it runs:
  paused, before the start and after a crash they reach other programs)
  spare keys: F9 jump / start   F10 pause   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x20: "SPACE", 0x26: "UP", 0x1B: "ESC", 0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+1": "F9", "INS+SPACE": "F9", "INS+UP": "F9", "INS+ENTER": "F10", "INS+2": "F10",
            "INS+BACKSPACE": None}
COLS, CELL = 9, 13            # 9 cells x 13 px = 117 px
DINO_COL = 1
GROUND = 69                   # y of the ground line
JUMP_H = (1, 2, 2, 1)         # dino height (cells) for each airborne step
STEP_S = 0.6                  # one step per screen refresh, as before
GRACE_S = 1.5                 # after a crash the keys stay taken (and do nothing) this long, so a late jump is not typed
HINT_S = 5.0

class Game:
    """The rules, without keys or clock: press() asks for a jump, step() moves the world one step."""
    def __init__(self, rng):
        self.rng = rng
        self.score, self.step_n = 0, 0
        self.jump_i = -1                  # -1 = on the ground
        self.want_jump = False
        self.obs = []                     # [col, kind]  kind: "cactus" / "bird"
        self.since_spawn = 4
        self.hit = None
    def over(self):
        return self.hit is not None
    def press(self):
        self.want_jump = True
    def height(self):
        return JUMP_H[self.jump_i] if self.jump_i >= 0 else 0
    def step(self):
        if self.over():
            return
        if self.want_jump and self.jump_i < 0:
            self.jump_i = 0
        elif self.jump_i >= 0:
            self.jump_i = self.jump_i + 1 if self.jump_i + 1 < len(JUMP_H) else -1
        self.want_jump = False
        speed = 2 if self.score >= 40 else 1
        hit = None
        for o in self.obs:
            old = o[0]
            o[0] -= speed
            if o[0] <= DINO_COL <= old - 1 or o[0] == DINO_COL:
                if (o[1] == "cactus" and self.height() == 0) or (o[1] == "bird" and self.height() >= 1):
                    hit = o[1]
        self.obs = [o for o in self.obs if o[0] > -2]
        self.since_spawn += speed
        if self.since_spawn >= 5 and self.rng.random() < 0.55:
            kind = "bird" if self.score >= 12 and self.rng.random() < 0.3 else "cactus"
            self.obs.append([COLS, kind])
            self.since_spawn = 0
        self.score += 1
        self.step_n += 1
        self.hit = hit

def autopilot(g):
    """Jump when a cactus is about to reach the dino (checks and previews)."""
    for col, kind in g.obs:
        if kind == "cactus" and DINO_COL + 1 <= col <= DINO_COL + 3 and g.jump_i < 0:
            g.press()
            return

class App:
    def __init__(self, clock=time.monotonic, rng=None, persist=True, load=None, save=None, quit=None):
        self.clock, self.persist, self.rng = clock, persist, rng or random.Random()
        self._load, self._save, self._quit = load or load_settings, save or save_settings, quit or quit_flag.set
        d = {"best": 0}
        self.s = self._load(d) if persist else dict(d)
        self.s["best"] = max(0, self.s["best"])
        self.game = Game(self.rng)
        self.state = "ready"                                   # ready, play, pause, over
        self.next_step = self.over_at = 0.0
        self.newbest = False
        self.hint_until = clock() + HINT_S
    def start(self):
        typing_paused.set()                                    # nothing runs yet: Space, Up and Esc type as usual
    def stop(self):
        typing_paused.clear()
    def _free(self, free):
        (typing_paused.set if free else typing_paused.clear)()
    def on_key(self, key):
        now = self.clock()
        if key == "ESC":
            if self.state == "play":
                self._quit()
        elif key == "F10":
            if self.state in ("play", "pause"):
                self.state = "pause" if self.state == "play" else "play"
                self.next_step = now + STEP_S
                self._free(self.state == "pause")
                self.hint_until = now + HINT_S if self.state == "play" else 0
        elif key in ("F9", "SPACE", "UP"):
            if self.state == "play":
                self.game.press()
            elif self.state == "pause":
                self.state, self.next_step = "play", now + STEP_S
                self._free(False)
            elif self.state == "ready" or now - self.over_at >= GRACE_S:
                self.game, self.state, self.newbest = Game(self.rng), "play", False
                self.next_step = now + STEP_S
                self._free(False)
                self.hint_until = now + HINT_S
    def tick(self):
        """At most one step per call, so every step is shown; after a stall the count starts again."""
        now = self.clock()
        if self.state == "over" and now - self.over_at >= GRACE_S and not typing_paused.is_set():
            self._free(True)
        if self.state != "play" or now < self.next_step:
            return
        g = self.game
        g.step()
        self.next_step = max(self.next_step + STEP_S, now + STEP_S / 2)
        if g.over():
            self.state, self.over_at = "over", now
            if g.score > self.s["best"]:
                self.s["best"], self.newbest = g.score, True
                if self.persist:
                    self._save(self.s)
    def snapshot(self):
        self.tick()
        g = self.game
        return dict(state=self.state, score=g.score, best=max(self.s["best"], g.score), h=g.height(),
                    obs=[tuple(o) for o in g.obs], leg=g.step_n % 2, hit=g.hit, newbest=self.newbest,
                    hint=self.clock() < self.hint_until)

# ---------------------------------------------------------------- drawing
ACCENT = SYS_GREEN
DINO = ["......#######.", "......##.#####", "......#######.", "......####....", "#....#####....", "#...######.#..",
        "##.#######....", "#########..#..", ".########.....", "..######......", "...#####......"]
LEGS = [["....##.##.....", "....#...#.....", "....##..##...."],
        ["....##.##.....", "....##.#......", "....#..##....."]]
BIRD_UP = ["......#.......", "....####..#...", "###########...", ".##########...", "...#####......"]
BIRD_DN = ["..............", "..............", "###########...", ".##########...", "..#####.......", "...#.#........"]
FG, CACTUS, BIRD = (236, 236, 240), SYS_GREEN, SYS_ORANGE
GX = X0 + 1                   # left edge of cell 0

def draw_cactus(cv, ox):
    cv.rrect(ox + 4, GROUND - 16, 4, 17, 2, CACTUS)
    cv.rrect(ox, GROUND - 11, 2, 7, 1, CACTUS); cv.rect(ox, GROUND - 6, 5, 2, CACTUS)
    cv.rrect(ox + 10, GROUND - 13, 2, 7, 1, CACTUS); cv.rect(ox + 7, GROUND - 8, 4, 2, CACTUS)

def render(s):
    cv = Canvas()
    cv.rrect(X0, GROUND, X1 - X0 + 1, 1, 0.5, GRAY1)
    for i in range(0, 119, 9):                                 # ground pebbles scroll with the score
        cv.rect(X0 + (i * 7 + s["score"] * 3) % 118, GROUND + 3 + (i // 9) % 3 * 2, 2, 1, GRAY3)
    for col, kind in s["obs"]:
        ox = GX + col * CELL
        if kind == "cactus":
            draw_cactus(cv, ox)
        else:
            cv.sprite(BIRD_UP if s["score"] % 2 else BIRD_DN, ox, GROUND - 30, {"#": BIRD})
    dx, dy = GX + DINO_COL * CELL, GROUND - 14 - s["h"] * 16  # the dino in front, red after a crash
    ink = {"#": SYS_RED if s["state"] == "over" else FG}
    cv.sprite(DINO, dx, dy, ink)
    cv.sprite(LEGS[s["leg"]] if s["h"] == 0 and s["state"] == "play" else LEGS[0], dx, dy + len(DINO), ink)
    cv.rect(0, 0, X0, H, BLACK)                                # nothing outside the safe area
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    header(cv, "DINO", ACCENT, "%d" % s["score"], LABEL)
    st = s["state"]
    if st != "play":                                           # a card above the ground
        cv.rrect(X0 + 12, 13, X1 - X0 - 23, 26, 6, GRAY5, 0.94)
        if st == "ready":
            t1, c1, t2 = "DINO JUMP", ACCENT, "BEST %d" % s["best"]
        elif st == "pause":
            t1, c1, t2 = "PAUSED", LABEL, "KEYS ARE FREE"
        elif s["newbest"]:
            t1, c1, t2 = "NEW BEST!", SYS_GREEN, "SCORE %d" % s["score"]
        else:
            t1, c1, t2 = "GAME OVER", SYS_RED, "SCORE %d  BEST %d" % (s["score"], s["best"])
        csmooth(cv, t1, 16, 10, c1, 0.17)
        csmooth(cv, t2, 29, fit_size(t2, X1 - X0 - 30, (8, 7)), LABEL2)
    if st == "ready":
        footer(cv, "INS START")
    elif st == "pause":
        footer(cv, "INS GO ON")
    elif st == "over":
        footer(cv, "INS AGAIN" + ("" if s["newbest"] else "   BEST %d" % s["best"]))
    elif s["hint"]:
        footer(cv, "INS JUMP  INS+2 PAUSE")
    else:
        footer(cv, "BEST %d" % s["best"], LABEL2)
    return cv

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(c, random.Random(1), persist=False)
    a.s["best"] = 88
    a.on_key("F9")
    g = a.game
    g.score, g.step_n, g.obs = 23, 23, [[3, "cactus"], [7, "cactus"]]
    a.hint_until = 0
    one = a.snapshot()
    g.jump_i, g.score, g.step_n, g.obs = 1, 60, 60, [[1, "cactus"], [5, "bird"], [9, "cactus"]]
    two = a.snapshot()
    g.jump_i, g.score, g.obs, g.hit = -1, 97, [[1, "cactus"], [6, "bird"]], "cactus"
    a.state, a.s["best"], a.newbest = "over", 97, True
    return [("1_run.png", one), ("2_jump.png", two), ("3_over.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    g = Game(random.Random(1))
    g.press(); g.step()
    check("a press jumps on the next step", (g.jump_i, g.height()), (0, 1))
    for _ in range(4):
        g.step()
    check("four steps in the air, then down", (g.jump_i, g.height()), (-1, 0))
    g = Game(random.Random(1))
    g.since_spawn, g.obs = -99, [[DINO_COL + 1, "cactus"]]
    g.step()
    check("a cactus hits a dino on the ground", g.hit, "cactus")
    g = Game(random.Random(1))
    g.since_spawn, g.obs = -99, [[DINO_COL + 1, "cactus"]]
    g.jump_i = 0
    g.step()
    check("a jumping dino clears it", g.hit, None)
    g = Game(random.Random(1))
    g.since_spawn, g.obs = -99, [[DINO_COL + 1, "bird"]]
    g.step()
    check("a bird passes over a dino on the ground", g.hit, None)
    g = Game(random.Random(1))
    g.since_spawn, g.obs, g.jump_i = -99, [[DINO_COL + 1, "bird"]], 0
    g.step()
    check("a bird hits a dino in the air", g.hit, "bird")
    g = Game(random.Random(1))
    g.since_spawn, g.score, g.obs = -99, 40, [[DINO_COL + 2, "cactus"]]
    g.step()
    check("from score 40 the world moves two cells (and cannot skip the dino)", (g.obs, g.hit), ([[DINO_COL, "cactus"]],
                                                                                              "cactus"))
    scores = []                                                # the old --sim: autopilot games
    for n in range(8):
        g = Game(random.Random(n))
        while not g.over() and g.step_n < 400:
            autopilot(g); g.step()
        scores.append(g.score)
        if any(k not in ("cactus", "bird") or not -2 < c <= COLS for c, k in g.obs):
            check("obstacles stay in range", g.obs, "ok")
    check("autopilot games run and score", (min(scores) >= 12, max(scores) > 40), (True, True))
    # the app: keys, steps, pause, grace after a crash, saved best
    disk, quits = {}, []
    c = FakeClock()
    a = App(c, random.Random(3), load=lambda d: dict(d, **disk), save=lambda d: disk.update(d), quit=lambda: quits.append(1))
    a.start()
    check("starts ready with the keys free", (a.state, typing_paused.is_set()), ("ready", True))
    a.on_key("ESC")
    check("Esc does nothing before the start", quits, [])
    c.t += 5; a.snapshot()
    check("nothing moves before the start", a.game.step_n, 0)
    a.on_key("F9")
    check("INS starts and takes Space / Up / Esc", (a.state, typing_paused.is_set()), ("play", False))
    a.snapshot()
    check("no step before its time", a.game.step_n, 0)
    c.t += STEP_S; a.snapshot()
    check("one step per interval", a.game.step_n, 1)
    c.t += 30; a.snapshot()
    check("at most one step per frame", a.game.step_n, 2)
    a.on_key("UP")
    c.t += STEP_S; a.snapshot()
    check("Up jumps", a.game.height(), 1)
    a.on_key("F10")
    n = a.game.step_n
    c.t += 10; a.snapshot()
    check("paused: nothing moves, keys free", (a.state, a.game.step_n, typing_paused.is_set()), ("pause", n, True))
    a.on_key("SPACE")
    check("jump key resumes", (a.state, typing_paused.is_set()), ("play", False))
    a.on_key("ESC")
    check("Esc quits while playing", quits, [1])
    a.game.obs, a.game.jump_i, a.game.since_spawn = [[DINO_COL + 1, "cactus"]], -1, -99
    a.game.score = 50
    c.t += STEP_S; s = a.snapshot()
    check("crash: over, new best saved", (s["state"], s["hit"], s["newbest"], disk.get("best")), ("over", "cactus", True, 51))
    check("keys still taken just after the crash", typing_paused.is_set(), False)
    a.on_key("SPACE")
    check("a late jump does not restart", a.state, "over")
    c.t += GRACE_S; a.snapshot()
    check("then the keys are free", typing_paused.is_set(), True)
    a.on_key("F9")
    check("INS plays again", (a.state, a.game.score, a.newbest), ("play", 0, False))
    b = App(c, random.Random(3), load=lambda d: dict(d, **disk), save=lambda d: None)
    check("best is read back", b.snapshot()["best"], 51)
    bad = App(c, random.Random(3), load=lambda d: dict(d, best=-5), save=lambda d: None)
    check("a bad best is fixed", bad.s["best"], 0)
    check("no save file of the old version (it kept nothing): starts at 0", App(c, load=lambda d: d).s["best"], 0)
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+SPACE", "INS+UP", "INS+ENTER", "INS+2", "INS+ESC",
                                            "INS+BACKSPACE")], ["F9", "F9", "F9", "F10", "F10", "QUIT", None])
    layer = InsLayer(t)
    layer.key_down(INS_VK)
    check("INS tap = jump", layer.key_up(INS_VK)[1], "F9")
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for st in ("ready", "play", "pause", "over"):
        for nb in (True, False):
            render(dict(a.snapshot(), state=st, newbest=nb, hint=nb, obs=[(-1, "cactus"), (9, "bird"), (COLS, "cactus")]))
    for _, sn in previews():
        render(sn)
    print("dino sim:", "ok" if ok else "FAILED")
    return ok
