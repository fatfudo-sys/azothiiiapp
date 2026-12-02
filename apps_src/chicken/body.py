"""ROG AZOTH II Pet Chicken -- every key you press drops a grain of feed for the chicken on the screen.

The chicken walks over to the nearest grain and eats it; every sixth grain it lays an egg (the count at the top
left). Its food level (top right) slowly drops; with no typing for a minute it falls asleep. Eggs and food are
saved (azoth_chicken_save.json), so the chicken is still there next time. The screen refreshes about twice a
second, so the chicken moves in small hops.
Keys: every key press is counted but never swallowed, so typing everywhere goes on as usual. Only these are taken:
  INS (or INS+1, INS+SPACE) throw a handful of feed   INS+ESC quit
  F12 quit   (Ctrl+Alt+Q also quits)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x7C: "F13"}                           # a key the keyboard does not have: INS chords only, F9 stays free
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+1": "F13", "INS+SPACE": "F13"}
GROUND = 71                      # y of the ground line
GRAINS_PER_EGG = 6
SLEEP_AFTER = 60.0               # seconds without typing
HUNGER_DECAY_S = 6.0             # seconds per food point
WALK_PX, MAX_GRAINS, HANDFUL = 8, 10, 3
TICK_S = 0.55                    # one step of the chicken per screen refresh, as before
SAVE_EVERY_S = 15.0
LO, HI = X0 + 17, X1 - 17        # where the chicken's middle may be, so all of it stays on the screen
BEAK = 11                        # the beak is this far in front of the middle
HINT_S = 6.0

PRESSES = queue.SimpleQueue()    # one entry per key press, filled by the hook

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): only count it."""
    PRESSES.put(vk)

def read_save(path=None):
    """The saved state as a dict ({} when there is none). Format since 1.0: eggs, eaten, hunger, ts (epoch s)."""
    try:
        with open(path or SAVE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

class Pet:
    """The chicken's rules: feed() drops grains, tick() is one step (about one screen refresh)."""
    def __init__(self, rng, now):
        self.rng = rng
        self.eggs, self.eaten, self.hunger = 0, 0, 80.0
        self.x, self.dir = CX, 1
        self.grains = []
        self.frame, self.pose = 0, "idle"          # pose: idle | walk | peck | sleep
        self.happy, self.egg_ticks, self.egg_x = 0, 0, 0
        self.last_input = self.last_decay = now
    def restore(self, d, now):
        if not all(_num(d.get(k)) for k in ("eggs", "eaten", "hunger", "ts")):
            return False
        self.eggs, self.eaten = max(0, int(d["eggs"])), max(0, int(d["eaten"]))
        away = max(0.0, now - float(d["ts"]))
        self.hunger = max(20.0, min(100.0, float(d["hunger"])) - min(40.0, away / HUNGER_DECAY_S))
        return True
    def state(self, now):
        return dict(eggs=self.eggs, eaten=self.eaten, hunger=self.hunger, ts=now)
    def feed(self, n, now):
        for _ in range(n):
            if len(self.grains) < MAX_GRAINS:
                self.grains.append(self.rng.randint(X0 + 8, X1 - 8))
        if n:
            self.last_input = now
    def tick(self, now):
        self.frame ^= 1
        while now - self.last_decay >= HUNGER_DECAY_S:
            self.hunger = max(0.0, self.hunger - 1)
            self.last_decay += HUNGER_DECAY_S
        self.happy = max(0, self.happy - 1)
        self.egg_ticks = max(0, self.egg_ticks - 1)
        if self.grains:
            gx = min(self.grains, key=lambda g: abs(g - self.x))
            self.dir = 1 if gx >= self.x else -1
            dist = gx - (self.x + self.dir * BEAK)
            if abs(dist) <= 6:                                 # the grain is under the beak: eat it
                self.grains.remove(gx)
                self.pose = "peck"
                self.hunger = min(100.0, self.hunger + 8)
                self.eaten += 1
                self.happy = 3
                if self.eaten % GRAINS_PER_EGG == 0:
                    self.eggs += 1
                    self.egg_ticks, self.egg_x = 6, self.x - self.dir * 20
            else:
                self.pose = "walk"
                self.x += (1 if dist > 0 else -1) * min(WALK_PX, abs(dist) - 4)
        elif now - self.last_input > SLEEP_AFTER:
            self.pose = "sleep"
        else:
            r = self.rng.random()
            if r < 0.45:
                self.pose = "idle"
            elif r < 0.85:
                self.pose = "walk"
                if not LO <= self.x + self.dir * 6 <= HI or self.rng.random() < 0.15:
                    self.dir = -self.dir
                self.x += self.dir * 6
            else:
                self.pose = "peck"
        self.x = max(LO, min(HI, self.x))

class App:
    def __init__(self, now=time.time, rng=None, persist=True, load=None, save=None, presses=None):
        self.now, self.persist = now, persist
        self._load, self._save = load or read_save, save or save_settings
        self.presses = presses if presses is not None else PRESSES
        t = now()
        self.pet = Pet(rng or random.Random(), t)
        if persist:
            self.pet.restore(self._load(), t)
        self.next_tick, self.saved_at = t, t
        self.hint_until = t + HINT_S
    def start(self): pass
    def stop(self):
        self.store()
    def store(self):
        t = self.now()
        if self.persist:
            self._save(self.pet.state(t))
        self.saved_at = t
    def on_key(self, key):
        if key == "F13":                                       # INS: a handful at once
            self.pet.feed(HANDFUL, self.now())
            self.hint_until = self.now() + HINT_S
    def _take_presses(self):
        n = 0
        while True:
            try:
                self.presses.get_nowait()
            except queue.Empty:
                return n
            n += 1
    def snapshot(self):
        t, p = self.now(), self.pet
        p.feed(self._take_presses(), t)
        if t >= self.next_tick:                                # at most one step per frame: every step is seen
            p.tick(t)
            self.next_tick = max(self.next_tick + TICK_S, t + TICK_S / 2)
        if t - self.saved_at > SAVE_EVERY_S:
            self.store()
        return dict(eggs=p.eggs, food=int(round(p.hunger)), grains=sorted(p.grains), x=p.x, dir=p.dir, pose=p.pose,
                    frame=p.frame, happy=p.happy > 0, egg=p.egg_x if p.egg_ticks else None,
                    next_egg=GRAINS_PER_EGG - p.eaten % GRAINS_PER_EGG, hint=t < self.hint_until)

# ---------------------------------------------------------------- drawing
FEATHER, WING, COMB, BEAKC = (214, 214, 220), (225, 205, 160), SYS_RED, SYS_ORANGE
EGG, GRASS, GRASS2, GRAIN = (255, 236, 196), (40, 150, 70), (26, 92, 46), SYS_YELLOW
LW = 15                         # chicken width in local units (1 unit = 2 px)

def food_color(f):
    return SYS_GREEN if f > 50 else SYS_ORANGE if f > 25 else SYS_RED

def draw_chicken(cv, cx, bottom, d, pose, frame, hungry, happy):
    x0, y0 = cx - LW, bottom - 22
    def r(lx, ly, w, h, c):
        cv.rect(x0 + (lx if d > 0 else LW - lx - w) * 2, y0 + ly * 2, w * 2, h * 2, c)
    sleeping = pose == "sleep"
    oy = 2 if sleeping else 0                                  # the body sits lower when asleep
    r(0, 3 + oy, 2, 4, FEATHER); r(1, 2 + oy, 1, 2, FEATHER)   # tail
    r(1, 4 + oy, 9, 5, LABEL); r(3, 5 + oy, 4, 3, WING)        # body and wing
    if pose == "peck":
        hx, hy = 1, (3 if frame else 5)
    elif sleeping:
        hx, hy = -1, 3
    else:
        hx, hy = 0, 0
    r(8 + hx, 1 + hy + oy, 4, 4, LABEL)                        # head
    r(9 + hx, 0 + hy + oy, 2, 1, COMB)                         # comb
    if sleeping:
        r(10 + hx, 3 + hy + oy, 2, 1, GRAY2)                   # closed eye
    else:
        r(10 + hx, 2 + hy + oy, 1, 1, BLACK)
    r(12 + hx, 2 + hy + oy, 2, 2, BEAKC)                       # beak
    r(11 + hx, 4 + hy + oy, 1, 2, COMB)                        # wattle
    if not sleeping:
        if pose == "walk" and frame:
            r(5, 9, 1, 2, BEAKC); r(6, 9, 1, 2, BEAKC)
        else:
            r(4, 9, 1, 2, BEAKC); r(7, 9, 1, 2, BEAKC)
    ex = x0 + (10 if d > 0 else 2) * 2                         # above the head
    if sleeping:
        draw_smooth(cv, "Z", ex + 6, y0 - 4 - frame * 4, 7 + frame * 2, LABEL2, 0.16)
    elif happy:
        cv.sprite(("01010", "11111", "01110", "00100"), ex, y0 - 12, {"1": SYS_PINK}, 2)
    elif hungry:
        draw_smooth(cv, "!", ex + 3, y0 - 12, 9, SYS_RED, 0.2)

def render(s):
    cv = Canvas()
    cv.dot(L + 3, 6.2, 3.0, EGG)                               # eggs laid, top left
    cv.dot(L + 3, 4.6, 2.4, EGG)
    draw_smooth(cv, "%d" % s["eggs"], L + 9, 2, 8, LABEL, 0.17)
    fc = food_color(s["food"])                                 # food, top right
    rsmooth(cv, "FOOD", R - 46, 2, 7, LABEL2, 0.15)
    bar(cv, R - 41, 3, 42, 5, s["food"] / 100.0, fc, tuple(v // 5 for v in fc))
    cv.rrect(X0 + 1, GROUND, X1 - X0 - 1, 2, 1, GRASS)         # the ground, with a few tufts
    for gx in range(X0 + 4, X1 - 2, 11):
        cv.rect(gx, GROUND - 1, 1, 1, GRASS)
        cv.rect(gx + 1, GROUND + 2, 1, 1, GRASS2)
    for gx in s["grains"]:
        cv.dot(gx + 0.5, GROUND - 1.2, 1.3, GRAIN)
    if s["egg"] is not None:
        x = max(X0 + 2, min(X1 - 8, s["egg"]))
        cv.rect(x + 2, GROUND - 8, 3, 1, EGG); cv.rect(x + 1, GROUND - 7, 5, 6, EGG); cv.rect(x + 2, GROUND - 1, 3, 1, EGG)
    draw_chicken(cv, s["x"], GROUND, s["dir"], s["pose"], s["frame"], s["food"] < 30, s["happy"])
    if s["hint"]:
        footer(cv, "TYPE OR INS TO FEED")
    elif s["pose"] == "sleep":
        footer(cv, "ASLEEP  TYPE TO WAKE", LABEL2)
    elif s["food"] < 30:
        footer(cv, "HUNGRY!  TYPE OR INS", SYS_RED)
    else:
        n = s["next_egg"]
        footer(cv, "NEXT EGG IN %d GRAIN%s" % (n, "" if n == 1 else "S"), LABEL2)
    return cv

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _sample(pose, x, d, frame=0, food=80, eggs=0, grains=(), happy=False, egg=None, next_egg=6):
    return dict(eggs=eggs, food=food, grains=list(grains), x=x, dir=d, pose=pose, frame=frame, happy=happy, egg=egg,
                next_egg=next_egg, hint=False)

def previews():
    return [("1_walk.png", _sample("walk", 92, -1, 1, food=78, eggs=2, grains=(40, 104, 125), next_egg=4)),
            ("2_peck_egg.png", _sample("peck", 96, 1, 0, food=86, eggs=3, grains=(124,), happy=True, egg=60)),
            ("3_sleep.png", _sample("sleep", 70, 1, 1, food=64, eggs=3, next_egg=6))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def steps(a, c, n):
        for _ in range(n):
            c.t += TICK_S
            a.snapshot()
    c, q = FakeClock(), queue.SimpleQueue()
    a = App(c, random.Random(1), persist=False, presses=q)
    s = a.snapshot()
    check("start", (s["eggs"], s["food"], s["grains"], s["hint"], LO <= s["x"] <= HI), (0, 80, [], True, True))
    a.pet.x = CX
    q.put(0x41)
    s = a.snapshot()
    check("a key press drops one grain", len(s["grains"]), 1)
    g = s["grains"][0]
    for _ in range(30):
        if not a.pet.grains:
            break
        steps(a, c, 1)
    check("the chicken walks over and eats it", (a.pet.grains, a.pet.eaten), ([], 1))
    check("eating: peck, happy, food up", (a.pet.pose, a.pet.happy > 0, a.pet.hunger > 77), ("peck", True, True))
    check("the beak was over the grain", abs(g - (a.pet.x + a.pet.dir * BEAK)) <= 6, True)
    for _ in range(MAX_GRAINS + 5):
        watch_key(0x41)
    a.presses = PRESSES
    check("watch_key only queues", PRESSES.qsize(), MAX_GRAINS + 5)
    a.snapshot()
    check("at most ten grains lie on the ground", len(a.pet.grains), MAX_GRAINS)
    check("grains fall inside the screen", all(X0 + 8 <= x <= X1 - 8 for x in a.pet.grains), True)
    for _ in range(200):
        if not a.pet.grains:
            break
        steps(a, c, 1)
        if not LO <= a.pet.x <= HI:
            check("the chicken stays on the screen", a.pet.x, "inside"); break
    check("all grains eaten", a.pet.grains, [])
    check("six grains: an egg", (a.pet.eaten, a.pet.eggs), (11, 1))
    a.pet.eaten, a.pet.grains, a.pet.x = 5, [CX + BEAK], CX
    steps(a, c, 1)
    s = a.snapshot()
    check("the egg is shown behind the chicken", (s["eggs"], s["egg"] is not None, s["next_egg"]), (2, True, 6))
    steps(a, c, 6)
    check("for six steps", a.snapshot()["egg"], None)
    a.pet.hunger, a.pet.last_decay = 50.0, c.t
    c.t += HUNGER_DECAY_S * 3 + 0.1
    a.snapshot()
    check("food drops one point every 6 s", a.pet.hunger, 47.0)
    c.t += SLEEP_AFTER + 1
    steps(a, c, 1)
    check("asleep after a minute without typing", a.snapshot()["pose"], "sleep")
    q2 = queue.SimpleQueue()
    a.presses = q2
    q2.put(0x20)
    steps(a, c, 1)
    check("a key press wakes it (it goes for the grain)", a.pet.pose in ("walk", "peck"), True)
    n = len(a.pet.grains)
    a.on_key("F13")
    check("INS throws a handful", len(a.pet.grains), min(MAX_GRAINS, n + HANDFUL))
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+1", "INS+SPACE", "INS+ESC", "INS+ENTER")],
          ["F13", "F13", "F13", "QUIT", None])
    hits = []
    for _ in range(300):                                      # wandering: always inside, never stuck
        a.pet.grains = []
        a.pet.last_input = c.t
        steps(a, c, 1)
        hits.append(a.pet.x)
    check("wandering stays inside", (min(hits) >= LO, max(hits) <= HI, len(set(hits)) > 5), (True, True, True))
    # saving: the old file format (1.0) is read back; time away costs food, but never below 20
    disk = {}
    tmp = os.path.join(tempfile.mkdtemp(prefix="azoth_chicken_sim_"), "azoth_chicken_save.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"eggs": 7, "eaten": 44, "hunger": 70.0, "ts": 5000.0 - 120}, f)
    c2 = FakeClock(5000.0)
    b = App(c2, random.Random(2), load=lambda: read_save(tmp), save=disk.update, presses=queue.SimpleQueue())
    check("old save file: eggs, eaten, food after 2 min away", (b.pet.eggs, b.pet.eaten, b.pet.hunger), (7, 44, 50.0))
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"eggs": 7, "eaten": 44, "hunger": 30, "ts": 5000 - 86400}, f)
    b = App(c2, random.Random(2), load=lambda: read_save(tmp), save=disk.update, presses=queue.SimpleQueue())
    check("away a day: food not below 20", b.pet.hunger, 20.0)
    b.stop()
    check("stop saves the same fields", disk, {"eggs": 7, "eaten": 44, "hunger": 20.0, "ts": 5000.0})
    disk.clear()
    c2.t += SAVE_EVERY_S + 1
    b.snapshot()
    check("saves every 15 s", sorted(disk), ["eaten", "eggs", "hunger", "ts"])
    for bad in ({"eggs": "3", "eaten": 1, "hunger": 5, "ts": 1}, {"eggs": 1}, [1, 2]):
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(bad, f)
        d = App(c2, random.Random(2), load=lambda: read_save(tmp), save=disk.update, presses=queue.SimpleQueue())
        check("bad save keeps the defaults %r" % (bad,), (d.pet.eggs, d.pet.eaten, d.pet.hunger), (0, 0, 80.0))
    check("a missing file reads as empty", read_save(tmp + ".none"), {})
    e = App(c2, random.Random(2), persist=False, load=lambda: 1 / 0, save=lambda d: 1 / 0, presses=queue.SimpleQueue())
    e.stop()
    for pose in ("idle", "walk", "peck", "sleep"):
        for d in (1, -1):
            for x in (LO, HI):
                for food in (10, 40, 90):
                    render(dict(_sample(pose, x, d, 1, food=food, eggs=123, grains=(X0 + 8, X1 - 8), happy=food > 80,
                                        egg=x - d * 20), hint=food == 40))
    for _, sn in previews():
        render(sn)
    print("chicken sim:", "ok" if ok else "FAILED")
    return ok
