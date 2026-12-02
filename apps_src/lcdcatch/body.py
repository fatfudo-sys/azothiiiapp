"""ROG AZOTH II LCD Catch -- a calm catch game in the spirit of old LCD handhelds.

Coins and bombs fall down five lanes, one row per step. Move the basket under the coins and away from the bombs:
a missed coin or a caught bomb costs one of three lives. Every ten coins the level goes up and the steps get
quicker (never faster than the screen can show). The best score is saved.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS+LEFT basket left   INS+RIGHT basket right   INS or INS+ENTER start / pause / new game   INS+ESC quit
  (INS+1/2/3 work too)
  Spare keys: F9 basket left   F10 basket right   F11 start / pause / new game   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F11", "INS+LEFT": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
LANES, ROWS, LIVES, PER_LEVEL = 5, 5, 3, 10          # items fall through rows 0..ROWS-1, then reach the basket

def step_seconds(level):
    """Seconds between two steps: 1.2 s at level 1, 0.1 s quicker per level, never below one frame (0.6 s)."""
    return max(0.6, round(1.2 - 0.1 * (level - 1), 2))

def bomb_chance(level):
    return min(0.45, 0.22 + 0.03 * level)

class Game:
    """The rules, without keys or clock: step() moves everything down one row."""
    def __init__(self, rng):
        self.rng = rng
        self.items, self.basket = [], LANES // 2           # items: [lane, row, kind] with kind "coin" or "bomb"
        self.score, self.lives, self.level, self.caught = 0, LIVES, 1, 0
        self.event, self.gap = "", 1                        # what happened on the last step; steps until the next item
    def over(self):
        return self.lives <= 0
    def move(self, d):
        if not self.over():
            self.basket = max(0, min(LANES - 1, self.basket + d))
    def step(self):
        if self.over():
            return
        self.event = ""
        keep = []
        for it in self.items:
            it[1] += 1
            if it[1] < ROWS:
                keep.append(it)
                continue
            hit = it[0] == self.basket                      # the item has reached the basket's row
            if it[2] == "coin" and hit:
                self.score += self.level
                self.caught += 1
                self.event = "CATCH"
                if self.caught % PER_LEVEL == 0:
                    self.level += 1
                    self.event = "LEVEL"
            elif it[2] == "bomb" and hit:
                self.lives -= 1
                self.event = "BOOM"
            elif it[2] == "coin":
                self.lives -= 1
                self.event = "MISS"
        self.items = keep
        self.gap -= 1
        if self.gap <= 0 and not self.over():               # one new item at the top, at most one per row
            lane = self.rng.randrange(LANES)
            kind = "bomb" if self.rng.random() < bomb_chance(self.level) else "coin"
            self.items.append([lane, 0, kind])
            self.gap = 2 if self.rng.random() < max(0.2, 0.75 - 0.08 * self.level) else 1

class App:
    def __init__(self, clock=time.monotonic, persist=True, rng=None):
        self.clock, self.persist, self.rng = clock, persist, rng or random.Random()
        d = {"best": 0}
        self.s = load_settings(d) if persist else d
        self.s["best"] = max(0, self.s["best"])
        self.game = Game(self.rng)
        self.state = "ready"                                # ready, play, pause, over
        self.next_step = 0.0
        self.hint_until = self.clock() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        now = self.clock()
        self.hint_until = now + 4
        if key == "F11":
            if self.state in ("ready", "over"):
                self.game, self.state = Game(self.rng), "play"
                self.next_step = now + step_seconds(1)
            elif self.state == "play":
                self.state = "pause"
            else:
                self.state, self.next_step = "play", now + step_seconds(self.game.level)
        elif key in ("F9", "F10") and self.state == "play":
            self.game.move(-1 if key == "F9" else 1)
    def update(self):
        """Run the steps that are due; after a stall, run one and start counting again (no burst of steps)."""
        if self.state != "play":
            return
        now = self.clock()
        if now >= self.next_step:
            self.game.step()
            gap = step_seconds(self.game.level)
            self.next_step = self.next_step + gap if now - self.next_step < gap else now + gap
            if self.game.over():
                self.state = "over"
                if self.game.score > self.s["best"]:
                    self.s["best"] = self.game.score
                    if self.persist:
                        save_settings(self.s)
    def snapshot(self):
        self.update()
        g = self.game
        return dict(state=self.state, items=[tuple(it) for it in g.items], basket=g.basket, score=g.score,
                    best=max(self.s["best"], g.score), lives=g.lives, level=g.level, event=g.event,
                    record=self.state == "over" and g.score > 0 and g.score >= self.s["best"],
                    hint=self.clock() < self.hint_until)

ACCENT = SYS_TEAL
LANE_W = 22
FX = CX - LANES * LANE_W // 2                               # left edge of the field (25)
ROW_Y = 13                                                  # top of row 0; rows are 11 px apart

def lane_cx(lane):
    return FX + lane * LANE_W + LANE_W / 2.0

def draw_coin(cv, cx, cy):
    cv.dot(cx, cy, 4.2, SYS_YELLOW)
    cv.dot(cx, cy, 2.2, (200, 150, 0))
    cv.dot(cx - 1.2, cy - 1.2, 1.0, (255, 240, 170))

def draw_bomb(cv, cx, cy):
    cv.dot(cx, cy + 0.5, 4.2, GRAY2)
    cv.dot(cx - 1.4, cy - 0.8, 1.2, GRAY1)
    cv.polyline([(cx + 2, cy - 3), (cx + 3.5, cy - 5)], 1.2, SYS_ORANGE)
    cv.dot(cx + 3.8, cy - 5.4, 1.3, SYS_RED)

def draw_field(cv, s):
    for lane in range(LANES):                               # faint lanes so the columns read at a glance
        cv.rrect(int(FX + lane * LANE_W + 2), ROW_Y, LANE_W - 4, 54, 4, GRAY6)
    for lane, row, kind in s["items"]:
        cy = ROW_Y + 5 + row * 11
        (draw_coin if kind == "coin" else draw_bomb)(cv, lane_cx(lane), cy)
    bx = int(lane_cx(s["basket"]) - 9)
    flash = {"CATCH": SYS_GREEN, "LEVEL": SYS_GREEN, "BOOM": SYS_RED, "MISS": SYS_ORANGE}.get(s["event"])
    col = flash if flash and s["state"] == "play" else ACCENT
    cv.rrect(bx, 69, 18, 6, 3, col)                         # the basket: a bowl with a lip
    cv.rrect(bx - 1, 68, 20, 2, 1, col)

def render(s):
    cv = Canvas()
    right = "%d" % s["score"]
    header(cv, "CATCH", ACCENT, right, LABEL)
    for i in range(LIVES):                                  # lives as small dots after the title
        cv.dot(L + 39 + i * 6, 5.5, 2.0, SYS_RED if i < s["lives"] else GRAY4)
    draw_field(cv, s)
    if s["state"] in ("ready", "pause", "over"):            # a card over the field
        cv.rrect(X0 + 10, 22, X1 - X0 - 19, 38, 6, GRAY5, 0.94)
        if s["state"] == "ready":
            csmooth(cv, "READY", 27, 12, LABEL, 0.17)
            csmooth(cv, "BEST %d" % s["best"], 45, 8, LABEL2)
        elif s["state"] == "pause":
            csmooth(cv, "PAUSED", 27, 12, LABEL, 0.17)
            csmooth(cv, "LEVEL %d" % s["level"], 45, 8, LABEL2)
        else:
            csmooth(cv, "NEW BEST!" if s["record"] else "GAME OVER", 27, 11,
                    SYS_GREEN if s["record"] else SYS_RED, 0.17)
            csmooth(cv, "SCORE %d  BEST %d" % (s["score"], s["best"]), 45, fit_size(
                "SCORE %d  BEST %d" % (s["score"], s["best"]), X1 - X0 - 25, (8, 7)), LABEL2)
    if s["state"] == "ready":
        footer(cv, "INS START  INS+< > MOVE")
    elif s["state"] == "over":
        footer(cv, "INS NEW GAME")
    elif s["state"] == "pause":
        footer(cv, "INS GO ON")
    elif s["hint"]:
        footer(cv, "INS+< > MOVE  INS PAUSE")
    else:
        draw_smooth(cv, "LEVEL %d" % s["level"], L, 77, 7, LABEL2)
        rsmooth(cv, "BEST %d" % s["best"], R, 77, 7, GRAY1)
    return cv

def _app(seed=7):
    t = [0.0]
    a = App(clock=lambda: t[0], persist=False, rng=random.Random(seed))
    return a, t

def previews():
    a, t = _app()
    a.on_key("F11")
    a.game.items = [[0, 0, "coin"], [3, 1, "bomb"], [1, 2, "coin"], [4, 3, "coin"], [2, 4, "coin"]]
    a.game.basket, a.game.score, a.game.level, a.game.lives, a.game.caught = 2, 23, 3, 2, 21
    a.hint_until = -1
    one = a.snapshot()
    b, _ = _app()
    b.on_key("F11")
    b.game.items = [[1, 0, "bomb"], [4, 2, "coin"], [0, 3, "coin"]]
    b.game.score, b.game.level, b.game.basket = 12, 2, 0
    b.on_key("F11")
    c, _ = _app()
    c.on_key("F11")
    c.game.items = [[3, 1, "coin"], [1, 3, "bomb"]]
    c.game.score, c.game.lives, c.game.level, c.game.basket = 57, 0, 5, 1
    c.state = "over"
    return [("1_play.png", one), ("2_pause.png", b.snapshot()), ("3_over.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("step times", [step_seconds(n) for n in (1, 2, 4, 7, 20)], [1.2, 1.1, 0.9, 0.6, 0.6])
    check("bomb chance is capped", bomb_chance(50), 0.45)
    g = Game(random.Random(1))
    g.move(-5)
    check("basket stops at the left edge", g.basket, 0)
    g.move(9)
    check("basket stops at the right edge", g.basket, LANES - 1)
    g.items, g.gap, g.basket = [[2, ROWS - 1, "coin"]], 99, 2
    g.step()
    check("a coin in the basket scores", (g.score, g.lives, g.event, g.items), (1, LIVES, "CATCH", []))
    g.items = [[1, ROWS - 1, "coin"]]
    g.step()
    check("a missed coin costs a life", (g.score, g.lives, g.event), (1, LIVES - 1, "MISS"))
    g.items = [[3, ROWS - 1, "bomb"]]
    g.step()
    check("a bomb beside the basket is harmless", (g.lives, g.event), (LIVES - 1, ""))
    g.items = [[2, ROWS - 1, "bomb"], [0, 1, "coin"]]
    g.step()
    check("a caught bomb costs a life, others move down", (g.lives, g.event, g.items), (LIVES - 2, "BOOM", [[0, 2, "coin"]]))
    g = Game(random.Random(2))
    g.gap, g.caught, g.basket = 99, PER_LEVEL - 1, 0
    g.items = [[0, ROWS - 1, "coin"]]
    g.step()
    check("level up after ten coins, coins then score the level", (g.level, g.event, g.score), (2, "LEVEL", 1))
    g.items = [[0, ROWS - 1, "coin"]]
    g.step()
    check("level 2 coin scores 2", g.score, 3)
    g = Game(random.Random(3))
    for _ in range(200):                                    # spawning: one item per row at most, lanes in range
        g.lives = LIVES
        g.step()
        rows = [it[1] for it in g.items]
        if len(rows) != len(set(rows)) or any(not 0 <= it[0] < LANES for it in g.items):
            check("items stay in lanes, one per row", g.items, "ok"); break
    kinds = set()
    g = Game(random.Random(4))
    for _ in range(300):
        g.lives = LIVES; g.step(); kinds.update(it[2] for it in g.items)
    check("both kinds appear", sorted(kinds), ["bomb", "coin"])
    a, t = _app(5)
    check("starts ready, keys do not move", (a.snapshot()["state"], a.on_key("F9"), a.game.basket), ("ready", None, 2))
    a.on_key("F11")
    check("F11 starts", a.state, "play")
    a.on_key("F9"); a.on_key("F9")
    check("F9 moves left", a.game.basket, 0)
    t[0] = 1.25
    s = a.snapshot()
    check("a step after 1.2 s", len(s["items"]) >= 1 or s["event"] != "", True)
    a.on_key("F11"); before = [tuple(i) for i in a.game.items]; t[0] = 30.0
    check("paused: nothing moves", (a.snapshot()["state"], [tuple(i) for i in a.game.items]), ("pause", before))
    a.on_key("F11"); t[0] = 400.0; a.snapshot()
    check("after a stall one step runs, then counting starts again", a.next_step, 400.0 + step_seconds(a.game.level))
    a.game.lives, a.game.score = 1, 9
    a.game.items, a.game.basket = [[4, ROWS - 1, "coin"]], 0
    t[0] = a.next_step + 0.01
    s = a.snapshot()
    check("game over saves the best (in memory when not persisting)", (s["state"], s["best"], s["record"]), ("over", 9, True))
    a.on_key("F11")
    check("F11 after game over starts a new game", (a.state, a.game.score, a.game.lives), ("play", 0, LIVES))
    for _, sn in previews():
        render(sn)
    a.hint_until = -1
    for st in ("ready", "play", "pause", "over"):
        a.state = st
        render(a.snapshot())
    render(dict(a.snapshot(), hint=True, event="BOOM", state="play"))
    print("lcdcatch sim:", "ok" if ok else "FAILED")
    return ok
