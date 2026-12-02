"""ROG AZOTH II Box Pusher -- push every crate onto a target in twenty small warehouse puzzles.

A Sokoban-style puzzle: you can push one crate at a time and never pull, so think before you push into a corner.
Twenty original levels, from warm-up to tricky; your fewest moves per level are saved.
Keys while a level is being played (only these are swallowed): arrows move (INS+arrows too).
  INS pause / level menu: gives the arrows back to other programs (in the menu INS+2 / INS+3 pick the level, INS plays)
  INS+BACKSPACE or INS+2 undo   INS+ENTER or INS+3 restart the level   INS+ESC quit
  Spare keys: F9 pause / play   F10 undo / previous level   F11 restart / next level   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x25, 0x26, 0x27, 0x28, 0x79)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F10", "INS+ENTER": "F11"}

# Original levels, made for this app with a reverse-play generator (crates pulled away from their targets) and
# hand-picked by difficulty; sim() proves each one solvable. # wall, . target, $ crate, * crate on target, @ you.
LEVELS = (
    ("######", "#. $@#", "## $##", "# #  #", "# *. #", "######"),
    ("   ###", "####@#", "# .$$#", "# $ .#", "#   .#", "######"),
    (" #######", "##@#   #", "# *    #", "#  $#. #", "#     ##", "####### "),
    ("###### ", "#. $@##", "# $*#.#", "#     #", "## #  #", " ######"),
    (" #####", "## .*#", "#.$  #", "#@$  #", "# #  #", "######"),
    ("####  ", "#@ ###", "# $#.#", "##.$ #", "#  $ #", "#   .#", "######"),
    ("######", "#    #", "#  ..#", "#  ###", "##$$ #", "#. $@#", "######"),
    (" #### ", "##  ##", "#.   #", "##.$ #", "#@ $*#", "#    #", "######"),
    ("######", "#  @ #", "##$* #", "## $##", "#   ##", "#.   #", "##  .#", " #####"),
    ("########", "#.     #", "#  .$###", "# #$ $@#", "# .   ##", "####### "),
    ("######", "#@#  #", "#$$ .#", "# ## #", "#. $ #", "# #  #", "#.   #", "######"),
    ("######## ", "# #    ##", "# #.# #.#", "# @ $$  #", "#  *    #", "#########"),
    ("#######", "#.$ . #", "#@$$  #", "##$   #", "#  #. #", "#  .###", "#####  "),
    ("#########", "#  .$   #", "# $. $  #", "##   #$##", " ## .. @#", "  #######"),
    ("########", "# .    #", "# .  # #", "#     ##", "## #$$ #", " # . $@#", " #######"),
    ("#########", "#   . * #", "# #  $# #", "###. $  #", "#@$  .  #", "#########"),
    ("#########", "# ##    #", "# $     #", "#@##.$ ##", "## ###  #", "# $ .#  #", "#      .#", "#########"),
    ("#######  ", "# ##  ###", "#   $@$ #", "## $$#. #", "#       #", "## .   ##", " #.##.  #", " ########"),
    ("#########", "#.@ #   #", "# $$#   #", "##$ # # #", "#     . #", "#   ### #", "# #    .#", "#########"),
    ("   ######", " ###   .#", " #    . #", "##   ## #", "# .   $ #", "# $ # $##", "##    *@#", " ########"),
)
N = len(LEVELS)
DIRS = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}

def parse(rows):
    """Level rows -> dict(walls, goals, boxes, player, floor, w, h). Floor is what you can ever stand on or push to."""
    walls, goals, boxes, player = set(), set(), set(), None
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "#":
                walls.add((x, y))
            if ch in ".*+":
                goals.add((x, y))
            if ch in "$*":
                boxes.add((x, y))
            if ch in "@+":
                player = (x, y)
    floor, todo = {player}, [player]
    while todo:
        x, y = todo.pop()
        for dx, dy in DIRS.values():
            q = (x + dx, y + dy)
            if q not in walls and q not in floor and 0 <= q[1] < len(rows) and 0 <= q[0] < len(rows[q[1]]):
                floor.add(q); todo.append(q)
    return dict(walls=walls, goals=frozenset(goals), boxes=frozenset(boxes), player=player, floor=frozenset(floor),
                w=max(len(r) for r in rows), h=len(rows))

def step(lv, boxes, player, d):
    """(boxes, player, pushed) after trying to move one square in direction d; unchanged if blocked."""
    t = (player[0] + d[0], player[1] + d[1])
    if t not in lv["floor"]:
        return boxes, player, False
    if t in boxes:
        b = (t[0] + d[0], t[1] + d[1])
        if b not in lv["floor"] or b in boxes:
            return boxes, player, False
        return (boxes - {t}) | {b}, t, True
    return boxes, t, False

def _reach(lv, boxes, start):
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for dx, dy in DIRS.values():
            q = (x + dx, y + dy)
            if q in lv["floor"] and q not in boxes and q not in seen:
                seen.add(q); todo.append(q)
    return seen

def solve(lv, limit=300000):
    """Fewest pushes that solve the level (breadth-first over crate positions), or None."""
    start = lv["boxes"]
    region = _reach(lv, start, lv["player"])
    seen = {(start, min(region)): 0}
    todo = collections.deque([(start, region)])
    while todo:
        boxes, region = todo.popleft()
        d = seen[(boxes, min(region))]
        if boxes == lv["goals"]:
            return d
        for b in boxes:
            for dx, dy in DIRS.values():
                t = (b[0] + dx, b[1] + dy)
                if (b[0] - dx, b[1] - dy) in region and t in lv["floor"] and t not in boxes:
                    nb = (boxes - {b}) | {t}
                    nr = _reach(lv, nb, b)
                    k = (nb, min(nr))
                    if k not in seen:
                        seen[k] = d + 1
                        if len(seen) > limit:
                            return None
                        todo.append((nb, nr))
    return None

class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        d = {"level": 0, "best": [0] * N}
        self.s = load_settings(d) if persist else d
        if len(self.s["best"]) != N or not all(isinstance(v, int) and v >= 0 for v in self.s["best"]):
            self.s["best"] = [0] * N
        self.solved_msg = False
        self.load(self.s["level"] if 0 <= self.s["level"] < N else 0)
        self.mode, self.hint_until = "play", self.now() + 6

    def load(self, k):
        self.k, self.lv = k, parse(LEVELS[k])
        self.boxes, self.player, self.hist, self.moves = self.lv["boxes"], self.lv["player"], [], 0
        self.pick = k

    def _keys(self):
        (typing_paused.clear if self.mode == "play" else typing_paused.set)()

    def start(self):
        self._keys()

    def stop(self):
        typing_paused.clear()

    def _save(self):
        self.s["level"] = self.k
        if self.persist:
            save_settings(self.s)

    def on_key(self, key):
        self.hint_until = self.now() + 6
        if self.mode == "menu":
            if key in ("F10", "F11"):
                if not self.solved_msg:                   # the first press after a win shows the picked level
                    self.pick = (self.pick + (1 if key == "F11" else -1)) % N
                self.solved_msg = False
            elif key == "F9":
                if self.pick != self.k or self.boxes == self.lv["goals"]:
                    self.load(self.pick)
                self.mode, self.solved_msg = "play", False
                self._save()
                self._keys()
            return
        if key == "F9":
            self.mode, self.pick = "menu", self.k
            self._keys()
        elif key == "F10":
            if self.hist:
                self.boxes, self.player = self.hist.pop()
                self.moves -= 1
        elif key == "F11":
            self.load(self.k)
        elif key in DIRS:
            boxes, player, pushed = step(self.lv, self.boxes, self.player, DIRS[key])
            if player != self.player:
                self.hist.append((self.boxes, self.player))
                self.boxes, self.player = boxes, player
                self.moves += 1
                if boxes == self.lv["goals"]:
                    best = self.s["best"][self.k]
                    self.new_best = not best or self.moves < best
                    if self.new_best:
                        self.s["best"][self.k] = self.moves
                    self.mode, self.solved_msg, self.pick = "menu", True, (self.k + 1) % N
                    self._save()
                    self._keys()

    def snapshot(self):
        hint = self.now() < self.hint_until and self.mode == "play"
        menu = self.mode == "menu"
        k = self.pick if menu and not self.solved_msg else self.k
        lv = parse(LEVELS[k]) if k != self.k or (menu and self.boxes == self.lv["goals"] and not self.solved_msg) else None
        boxes, player = (lv["boxes"], lv["player"]) if lv else (self.boxes, self.player)
        return dict(mode=self.mode, k=k, boxes=sorted(boxes), player=player, nxt=self.pick,
                    moves=self.moves if not lv else 0, best=self.s["best"][k],
                    solved=self.solved_msg, done=sum(1 for v in self.s["best"] if v),
                    new_best=self.solved_msg and getattr(self, "new_best", False),
                    hint=int(self.now() - self.hint_until + 6) // 2 % 3 if hint else -1)

ACC = SYS_ORANGE
T = 8                                                         # tile size
PX = 97                                                       # side panel

def draw_board(cv, s):
    lv = parse(LEVELS[s["k"]])
    ox = X0 + (PX - 3 - X0 - lv["w"] * T) // 2
    oy = (H - lv["h"] * T) // 2
    boxes = set(tuple(b) for b in s["boxes"])
    for (x, y) in lv["floor"]:
        cv.rect(ox + x * T, oy + y * T, T, T, GRAY6)
    walls = [w for w in lv["walls"] if any((w[0] + dx, w[1] + dy) in lv["floor"] for dx in (-1, 0, 1) for dy in (-1, 0, 1))]
    shown = set(walls)
    for (x, y) in walls:                                      # rounded blocks joined to their wall neighbours
        cv.rrect(ox + x * T + 1, oy + y * T + 1, T - 2, T - 2, 2, GRAY3)
        if (x + 1, y) in shown:
            cv.rect(ox + x * T + 4, oy + y * T + 1, T, T - 2, GRAY3)
        if (x, y + 1) in shown:
            cv.rect(ox + x * T + 1, oy + y * T + 4, T - 2, T, GRAY3)
    for (x, y) in lv["goals"]:
        if (x, y) not in boxes:
            cv.ring(ox + x * T + 4, oy + y * T + 4, 2.2, 1.2, SYS_YELLOW)
    for (x, y) in boxes:
        on = (x, y) in lv["goals"]
        cv.rrect(ox + x * T + 1, oy + y * T + 1, T - 2, T - 2, 2, SYS_GREEN if on else ACC)
    px, py = s["player"]
    cv.dot(ox + px * T + 4, oy + py * T + 4, 3, SYS_CYAN)

def pair(cv, title, value, y, color=LABEL):
    draw_smooth(cv, title, PX, y, 7, LABEL2, 0.15)
    draw_smooth(cv, value, PX, y + 9, fit_size(value, X1 - PX + 1, (9, 8, 7), 0.16), color, 0.16)

def render(s):
    cv = Canvas()
    draw_board(cv, s)
    best = str(s["best"]) if s["best"] else "--"
    if s["mode"] == "menu":
        if s["solved"]:
            draw_smooth(cv, "SOLVED", PX, 2, 7, SYS_GREEN, 0.17)
            pair(cv, "BEST!" if s["new_best"] else "MOVES", str(s["moves"]), 13,
                 SYS_YELLOW if s["new_best"] else LABEL)
            pair(cv, "NEXT", "%d/%d" % (s["nxt"] + 1, N), 36)
        else:
            draw_smooth(cv, "PAUSED", PX, 2, 7, ACC, 0.17)
            pair(cv, "LEVEL", "%d/%d" % (s["k"] + 1, N), 13)
            pair(cv, "BEST", best, 36)
        draw_smooth(cv, "INS PLAY", PX, 60, 7, LABEL, 0.17)
        draw_smooth(cv, "INS+2/3", PX, 69, 7, GRAY1, 0.15)
        draw_smooth(cv, "LEVEL", PX, 78, 7, GRAY1, 0.15)
        return cv
    draw_smooth(cv, "LV %d" % (s["k"] + 1), PX, 2, 7, ACC, 0.17)
    pair(cv, "MOVES", str(s["moves"]), 15)
    pair(cv, "BEST", best, 38)
    if s["hint"] >= 0:
        key, word = (("INS+2", "UNDO"), ("INS+3", "RESET"), ("INS", "PAUSE"))[s["hint"]]
        draw_smooth(cv, key, PX, 65, 7, LABEL, 0.17)
        draw_smooth(cv, word, PX, 75, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "%d/%d" % (s["done"], N), PX, 65, 7, LABEL2, 0.15)
        draw_smooth(cv, "SOLVED", PX, 75, 7, GRAY2, 0.15)
    return cv

def previews():
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.s["best"] = [9, 14, 21, 25, 30] + [0] * (N - 5)
    a.load(12)
    for k in ("RIGHT", "DOWN", "UP", "RIGHT", "RIGHT"):
        a.on_key(k)
    t[0] += 3
    one = a.snapshot()
    c = App(now=lambda: t[0], persist=False)
    c.s["best"] = [9, 14, 21] + [0] * (N - 3)
    c.lv = parse(LEVELS[2])
    c.k, c.boxes, c.player, c.moves = 2, c.lv["boxes"] - {(3, 3)} | {(5, 2)}, (5, 1), 18
    c.on_key("DOWN")
    two = c.snapshot()
    b = App(now=lambda: t[0], persist=False)
    b.s["best"] = [9, 14] + [0] * (N - 2)
    b.load(2)
    b.on_key("F9"); b.on_key("F11"); b.on_key("F11"); b.on_key("F11")
    return [("1_playing.png", one), ("2_solved.png", two), ("3_menu.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    pushes = []
    for k, rows in enumerate(LEVELS):
        lv = parse(rows)
        check("level %d: as many crates as targets, none outside" % (k + 1),
              (len(lv["boxes"]), lv["boxes"] <= lv["floor"], lv["goals"] <= lv["floor"]), (len(lv["goals"]), True, True))
        check("level %d fits the board" % (k + 1), lv["w"] <= 9 and lv["h"] <= 8 and lv["boxes"] != lv["goals"], True)
        pushes.append(solve(lv))
    check("every level is solvable", [k + 1 for k, p in enumerate(pushes) if p is None], [])
    check("levels get harder", pushes == sorted(pushes), True)
    lv = parse(("#######", "#@$ $.#", "#   . #", "#######"))
    b, p, pushed = step(lv, lv["boxes"], lv["player"], DIRS["RIGHT"])
    check("push a crate", (sorted(b), p, pushed), ([(3, 1), (4, 1)], (2, 1), True))
    b2, p2, pushed = step(lv, b, p, DIRS["RIGHT"])
    check("two crates in a row cannot move", (b2, p2, pushed), (b, p, False))
    b3, p3, _ = step(lv, lv["boxes"], lv["player"], DIRS["UP"])
    check("walls block", p3, lv["player"])
    lv2 = parse(("#####", "#@$.#", "#####"))
    check("one-push level", solve(lv2), 1)
    check("unsolvable level", solve(parse(("#####", "#@ .#", "#$  #", "#####"))), None)
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.lv = lv2; a.boxes, a.player = lv2["boxes"], lv2["player"]
    a.on_key("LEFT")
    check("blocked move costs nothing", (a.moves, a.hist), (0, []))
    a.on_key("RIGHT")
    check("solving opens the menu on the next level and frees the arrows",
          (a.mode, a.solved_msg, a.pick, a.s["best"][0], typing_paused.is_set()), ("menu", True, 1, 1, True))
    s = a.snapshot()
    check("the win screen shows the solved board", (s["k"], s["moves"], s["nxt"], s["new_best"]), (0, 1, 1, True))
    render(s)
    a.on_key("F9")
    check("F9 plays the next level", (a.mode, a.k, a.moves, typing_paused.is_set()), ("play", 1, 0, False))
    start = (a.boxes, a.player)
    for k in ("DOWN", "LEFT", "LEFT", "UP"):
        a.on_key(k)
    moved = a.moves
    a.on_key("F10")
    check("undo", (a.moves, len(a.hist)), (moved - 1, moved - 1))
    a.on_key("F11")
    check("restart", ((a.boxes, a.player), a.moves, a.hist), (start, 0, []))
    a.on_key("F9")
    check("pause frees the arrows", (a.mode, typing_paused.is_set()), ("menu", True))
    a.on_key("LEFT")
    check("arrows ignored in the menu", a.player, start[1])
    a.on_key("F10"); a.on_key("F10")
    check("F10 goes back with wrap-around", a.pick, N - 1)
    check("the menu shows the picked level", a.snapshot()["k"], N - 1)
    render(a.snapshot())
    a.on_key("F11"); a.on_key("F11"); a.on_key("DOWN"); a.on_key("F9")
    check("F9 on the same level resumes it", (a.mode, a.k, a.moves), ("play", 1, 0))
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("boxpusher sim:", "ok" if ok else "FAILED")
    return ok
