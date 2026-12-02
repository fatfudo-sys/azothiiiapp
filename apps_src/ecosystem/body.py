"""ROG AZOTH II Tiny Ecosystem.

A little world that lives by itself: grass spreads and grows back, rabbits eat it, wander and have young when well
fed, foxes hunt the rabbits, and everyone starves when food runs short. Days turn to nights, seasons change (grass
grows fast in spring and hardly at all in winter) and rain makes it grow faster. Populations rise and fall over
minutes and hours. The world goes on while the app is closed: up to 90 minutes are caught up in fast steps when it
starts again. When a species dies out, newcomers wander in after a while, so the world never ends for good.
Keys (only these are swallowed, normal typing is untouched):
  INS info card / graph of the last day / off   INS+RIGHT speed 1x, 4x, 16x   INS+ENTER drop grass seeds where it
  is bare   INS+BACKSPACE twice: a new world
  spare keys: F9 info   F10 speed   F11 seeds   F8 new world (twice)   F12 quit
Keeps azoth_ecosystem_save.json: the whole world, saved every minute and on exit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": "F8"}
GW, GH, CELL = 39, 24, 3                 # the world: 39 x 24 cells of 3 x 3 pixels
WX, WY = X0 + 1, 12                      # its top left pixel
TICK_S = 2.0                             # one step of the world every 2 seconds at 1x
SPEEDS = (1, 4, 16)
DAY_TICKS = 300                          # a day and night: 10 minutes at 1x
SEASON_DAYS = 5
SEASONS = ("SPRING", "SUMMER", "AUTUMN", "WINTER")
SEASON_GROW = (1.6, 1.0, 0.6, 0.2)
SEASON_RAIN = (0.35, 0.2, 0.3, 0.25)
CATCHUP = 2700                           # steps made up at most after the app was closed (90 minutes)
SAVE_S, NOTE_S, HINT_S, AGAIN_S = 60, 3, 6, 5
HIST_EVERY, HIST_KEEP = DAY_TICKS // 60, 60      # the graph: 60 samples over the last day
GROW_TRIES = 36                          # cells looked at per step for growing grass
R_MAX, F_MAX = 48, 6                     # population caps
R_FULL, R_BREED, R_LIFE, R_BITE = 60, 36, 2400, 9
F_FULL, F_BREED, F_LIFE, F_MEAL, F_HUNT = 240, 170, 6000, 80, 200
R_ALONE, F_ALONE = 150, 450              # steps without rabbits / foxes before newcomers arrive
NEAR = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
WATER, TREE = -1, -2

# ---------------------------------------------------------------- the world as plain data
def terrain(seed):
    """(cell kinds, tree positions) of a world: a pond and four trees placed by the seed. -1 water, -2 trunk, 0 land."""
    rng = random.Random(seed * 7 + 3)
    kind = [0] * (GW * GH)
    px, py = rng.randint(8, GW - 9), rng.randint(6, GH - 7)
    rx, ry = rng.uniform(4.0, 6.5), rng.uniform(2.6, 3.8)
    for y in range(GH):
        for x in range(GW):
            if ((x - px) / rx) ** 2 + ((y - py) / ry) ** 2 <= 1.0:
                kind[y * GW + x] = WATER
    trees = []
    while len(trees) < 4:
        x, y = rng.randint(2, GW - 3), rng.randint(3, GH - 2)
        if all(kind[(y + dy) * GW + x + dx] == 0 for dx in (-2, 0, 2) for dy in (-2, 0, 1)) \
                and all(abs(x - a) + abs(y - b) > 7 for a, b in trees):
            trees.append((x, y))
            kind[y * GW + x] = TREE
    return kind, trees

def new_world(seed, now=0.0):
    kind, _ = terrain(seed)
    rng = random.Random(seed)
    grass = [k if k < 0 else rng.choice((0, 1, 1, 2, 2, 3, 3, 3)) for k in kind]
    land = [i for i, k in enumerate(kind) if k == 0]
    spots = rng.sample(land, 8)
    rabbits = [[i % GW, i // GW, 30, rng.randint(0, 600), 0, 1] for i in spots[:6]]
    foxes = [[i % GW, i // GW, 160, rng.randint(0, 900), 200, -1] for i in spots[6:]]
    return {"v": 1, "seed": seed, "tick": DAY_TICKS // 4, "grass": grass, "rabbits": rabbits, "foxes": foxes,
            "weather": "clear", "wleft": 60, "norab": 0, "nofox": 0, "hist": [], "born": 0, "eaten": 0, "starved": 0,
            "saved_at": now}

def clean(w):
    """Saved data -> a world, or None when it is not a sane one (then a new world is made)."""
    try:
        seed, tick = w["seed"], w["tick"]
        if type(seed) is not int or type(tick) is not int or tick < 0 or not 0 < seed < 10 ** 9:
            return None
        kind, _ = terrain(seed)
        g = w["grass"]
        if not (isinstance(g, list) and len(g) == GW * GH and all(type(v) is int for v in g)):
            return None
        grass = [k if k < 0 else max(0, min(3, v)) for k, v in zip(kind, g)]
        def animals(lst, cap):
            out = []
            for a in lst if isinstance(lst, list) else []:
                if isinstance(a, list) and len(a) == 6 and all(type(v) is int for v in a) and 0 <= a[0] < GW \
                        and 0 <= a[1] < GH and kind[a[1] * GW + a[0]] == 0 and a[2] > 0:
                    out.append(list(a))
            return out[:cap]
        hist = [list(h) for h in w.get("hist", []) if isinstance(h, list) and len(h) == 3
                and all(type(v) is int for v in h)][-HIST_KEEP:]
        num = lambda k: w.get(k) if type(w.get(k)) is int and w.get(k) >= 0 else 0
        return {"v": 1, "seed": seed, "tick": tick, "grass": grass, "rabbits": animals(w.get("rabbits"), R_MAX),
                "foxes": animals(w.get("foxes"), F_MAX),
                "weather": w.get("weather") if w.get("weather") in ("clear", "cloudy", "rain") else "clear",
                "wleft": num("wleft"), "norab": num("norab"), "nofox": num("nofox"), "hist": hist,
                "born": num("born"), "eaten": num("eaten"), "starved": num("starved"),
                "saved_at": float(w.get("saved_at")) if type(w.get("saved_at")) in (int, float) else 0.0}
    except (KeyError, TypeError, AttributeError, ValueError):
        return None

def season_of(tick):
    return (tick // DAY_TICKS // SEASON_DAYS) % 4

def night_of(tick):
    """0 by day, up to 1 deep in the night (dusk and dawn in between): the last third of a day is night."""
    p = (tick % DAY_TICKS) / float(DAY_TICKS)
    if p < 0.62:
        return 0.0
    if p < 0.70:
        return (p - 0.62) / 0.08
    if p < 0.94:
        return 1.0
    return 1.0 - (p - 0.94) / 0.06

def grass_share(w):
    land = [v for v in w["grass"] if v >= 0]
    return int(round(100.0 * sum(land) / (3 * len(land)))) if land else 0

class World:
    """The rules. One step() is one tick; everything random comes from rng, so a seed gives the same history."""
    def __init__(self, w, rng):
        self.w, self.rng = w, rng
        self.kind, self.trees = terrain(w["seed"])
        self.notes = []
    def free(self, x, y):
        return 0 <= x < GW and 0 <= y < GH and self.kind[y * GW + x] == 0
    def step(self):
        w, rng = self.w, self.rng
        w["tick"] += 1
        season, night = season_of(w["tick"]), night_of(w["tick"])
        self._weather(season)
        self._grow(season, night)
        self._rabbits(night)
        self._foxes(night)
        self._newcomers()
        if w["tick"] % HIST_EVERY == 0:
            w["hist"] = (w["hist"] + [[grass_share(w), len(w["rabbits"]), len(w["foxes"])]])[-HIST_KEEP:]
    def _weather(self, season):
        w = self.w
        w["wleft"] -= 1
        if w["wleft"] <= 0:
            r = self.rng.random()
            w["weather"] = "rain" if r < SEASON_RAIN[season] else "cloudy" if r < SEASON_RAIN[season] + 0.2 else "clear"
            w["wleft"] = self.rng.randint(40, 160)
    def _grow(self, season, night):
        w, rng, g = self.w, self.rng, self.w["grass"]
        p = 0.3 * SEASON_GROW[season] * (2.2 if w["weather"] == "rain" else 0.9 if w["weather"] == "cloudy" else 1.0)
        p *= 1.0 - 0.5 * night
        for _ in range(GROW_TRIES):
            i = rng.randrange(GW * GH)
            v = g[i]
            if v < 0:
                continue
            if v > 0:
                if v < 3 and rng.random() < p:
                    g[i] = v + 1
            else:
                x, y = i % GW, i // GW
                near = sum(1 for dx, dy in NEAR[1::2] if 0 <= x + dx < GW and 0 <= y + dy < GH and g[i + dy * GW + dx] >= 2)
                if (near and rng.random() < p * 0.6 * near) or rng.random() < 0.002:
                    g[i] = 1
    def _away(self, x, y, fx, fy):
        """The free neighbouring cell furthest from (fx, fy)."""
        best = max(((max(abs(x + dx - fx), abs(y + dy - fy)), self.rng.random(), dx, dy) for dx, dy in NEAR
                    if self.free(x + dx, y + dy)), default=None)
        return (x + best[2], y + best[3]) if best else (x, y)
    def _rabbits(self, night):
        w, rng, g = self.w, self.rng, self.w["grass"]
        foxes = w["foxes"]
        born = []
        alive = []
        for r in w["rabbits"]:
            x, y, e, age, cool, d = r
            age += 1
            e -= 1
            cool = max(0, cool - 1)
            if e <= 0 or age > R_LIFE + (x * 37 + y * 11) % 400:
                w["starved"] += e <= 0
                continue
            fox = min(((max(abs(fx - x), abs(fy - y)), fx, fy) for fx, fy, *_ in foxes), default=None)
            i = y * GW + x
            if fox and fox[0] <= 3:                            # run
                nx, ny = self._away(x, y, fox[1], fox[2])
            elif (g[i] > 1 or g[i] == 1 and e < 15) and e < R_FULL:     # eat, leaving the roots unless starving
                g[i] -= 1
                e = min(R_FULL, e + R_BITE)
                nx, ny = x, y
            elif rng.random() < (0.35 if night > 0.5 else 0.8):
                opts = [(min(2, g[(y + dy) * GW + x + dx]) if e < R_FULL else 0, rng.random(), dx, dy) for dx, dy in NEAR
                        if self.free(x + dx, y + dy)]
                if opts:
                    _, _, dx, dy = max(opts)
                    nx, ny = x + dx, y + dy
                else:
                    nx, ny = x, y
            else:
                nx, ny = x, y
            if nx != x:
                d = 1 if nx > x else -1
            if e >= R_BREED and cool == 0 and len(w["rabbits"]) + len(born) < R_MAX and rng.random() < 0.05:
                spots = [(nx + dx, ny + dy) for dx, dy in NEAR if self.free(nx + dx, ny + dy)]
                if spots:
                    bx, by = rng.choice(spots)
                    born.append([bx, by, 20, 0, 160, d])
                    e -= 16
                    cool = 160
                    w["born"] += 1
            alive.append([nx, ny, e, age, cool, d])
        w["rabbits"] = alive + born
    def _foxes(self, night):
        w, rng = self.w, self.rng
        born, alive = [], []
        rest = night == 0 and w["tick"] % 3 != 0                # foxes doze by day and burn less
        for f in w["foxes"]:
            x, y, e, age, cool, d = f
            age += 1
            e -= 0 if rest else 1
            cool = max(0, cool - 1)
            if e <= 0 or age > F_LIFE + (x * 13 + y * 29) % 900:
                w["starved"] += e <= 0
                continue
            prey = min(((max(abs(rx - x), abs(ry - y)), k) for k, (rx, ry, *_) in enumerate(w["rabbits"])), default=None)
            nx, ny = x, y
            if prey and prey[0] <= 7 and e < F_HUNT:               # only a hungry fox hunts
                rx, ry = w["rabbits"][prey[1]][:2]
                if prey[0] <= 1 and rng.random() < (0.65 if night > 0.5 else 0.45):
                    w["rabbits"].pop(prey[1])
                    w["eaten"] += 1
                    e = min(F_FULL, e + F_MEAL)
                    nx, ny = rx, ry
                else:
                    for _ in range(2 if rng.random() < 0.35 else 1):     # a dash now and then
                        sx, sy = (rx > nx) - (rx < nx), (ry > ny) - (ry < ny)
                        for dx, dy in ((sx, sy), (sx, 0), (0, sy)):
                            if (dx or dy) and self.free(nx + dx, ny + dy):
                                nx, ny = nx + dx, ny + dy
                                break
            elif rng.random() < 0.6:
                dx, dy = rng.choice(NEAR)
                if self.free(x + dx, y + dy):
                    nx, ny = x + dx, y + dy
            if nx != x:
                d = 1 if nx > x else -1
            if e >= F_BREED and cool == 0 and len(w["foxes"]) + len(born) < F_MAX and rng.random() < 0.03:
                spots = [(nx + dx, ny + dy) for dx, dy in NEAR if self.free(nx + dx, ny + dy)]
                if spots:
                    bx, by = rng.choice(spots)
                    born.append([bx, by, 90, 0, 700, d])
                    e -= 80
                    cool = 700
                    w["born"] += 1
            alive.append([nx, ny, e, age, cool, d])
        w["foxes"] = alive + born
    def _edge(self):
        """A free cell at the edge of the world, where newcomers walk in."""
        for _ in range(200):
            x, y = self.rng.choice(((0, self.rng.randrange(GH)), (GW - 1, self.rng.randrange(GH)),
                                    (self.rng.randrange(GW), 0), (self.rng.randrange(GW), GH - 1)))
            if self.free(x, y):
                return x, y
        return next((i % GW, i // GW) for i, k in enumerate(self.kind) if k == 0)
    def _newcomers(self):
        w = self.w
        w["norab"] = 0 if w["rabbits"] else w["norab"] + 1
        if w["norab"] >= R_ALONE:
            for _ in range(2):
                x, y = self._edge()
                w["rabbits"].append([x, y, 30, 0, 60, 1 if x < GW // 2 else -1])
            w["norab"] = 0
            self.notes.append("NEW RABBITS ARRIVED")
        w["nofox"] = 0 if w["foxes"] or len(w["rabbits"]) < 8 else w["nofox"] + 1
        if w["nofox"] >= F_ALONE:
            x, y = self._edge()
            w["foxes"].append([x, y, 160, 0, 300, 1 if x < GW // 2 else -1])
            w["nofox"] = 0
            self.notes.append("A FOX MOVED IN")
    def seed_bare(self):
        """Seeds on the barest 7 x 7 patch: bare land there turns to young grass. Returns the patch's centre."""
        g = self.w["grass"]
        best = None
        for cy in range(3, GH - 3, 2):
            for cx in range(3, GW - 3, 2):
                cells = [g[(cy + dy) * GW + cx + dx] for dy in range(-3, 4) for dx in range(-3, 4)]
                land = [v for v in cells if v >= 0]
                if len(land) >= 30:
                    score = (sum(land) / float(len(land)), self.rng.random())
                    if best is None or score < best[0]:
                        best = (score, cx, cy)
        _, cx, cy = best or (None, GW // 2, GH // 2)
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                i = (cy + dy) * GW + cx + dx
                if 0 <= i < len(g) and g[i] == 0 and self.rng.random() < 0.7:
                    g[i] = 1
        return cx, cy

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, clock=time.time, seed=None, persist=True, saved=None, mono=None):
        self.clock, self.persist = clock, persist
        self.mono = mono or clock
        now = clock()
        try:
            raw = saved if saved is not None else load_settings({"world": {}})["world"] if persist else {}
            w = clean(json.loads(json.dumps(raw))) if raw else None
        except Exception:
            w = None
        self.caught = 0
        if w is None:
            w = new_world(seed if seed else int(now * 1000) % 999999937 + 1, now)
        self.world = World(w, random.Random(w["seed"] * 1000003 + w["tick"]))
        if w["saved_at"] and now > w["saved_at"]:                # the time the app was closed, in fast steps
            self.caught = min(CATCHUP, int((now - w["saved_at"]) / TICK_S))
            for _ in range(self.caught):
                self.world.step()
            self.world.notes = []
        self.speed, self.overlay, self.carry, self.t_last = 1, 0, 0.0, now
        self.again_until, self.seeded, self.seed_until = -1e9, None, -1e9
        m = self.mono()
        self.note, self.note_until = "", -1e9
        if self.caught >= 30:
            self._tell("CAUGHT UP %s" % span(self.caught * TICK_S))
        self.hint_until, self.saved_at = m + 8, m
        self._snap, self._key = None, None
        self._save()
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            self.world.w["saved_at"] = self.clock()
            save_settings({"world": self.world.w})
    def _tell(self, text):
        self.note, self.note_until = text, self.mono() + NOTE_S
    def advance(self):
        """Make the steps that are due since the last call (more of them at a higher speed)."""
        now = self.clock()
        dt = now - self.t_last
        self.t_last = now
        if dt < 0 or dt > 3600:                                # the clock jumped: do not race through it
            dt = 0.0
        ticks = self.carry + dt * self.speed / TICK_S
        n = int(ticks)
        self.carry = ticks - n
        for _ in range(min(n, CATCHUP)):
            self.world.step()
        if self.world.notes:
            self._tell(self.world.notes[-1])
            self.world.notes = []
        m = self.mono()
        if m - self.saved_at >= SAVE_S:
            self.saved_at = m
            self._save()
        return n
    def on_key(self, key):
        self.advance()
        m = self.mono()
        self.hint_until = m + HINT_S
        if key == "F9":
            self.overlay = (self.overlay + 1) % 3
        elif key == "F10":
            self.speed = SPEEDS[(SPEEDS.index(self.speed) + 1) % len(SPEEDS)]
            self._tell("SPEED %dX" % self.speed)
        elif key == "F11":
            self.seeded = self.world.seed_bare()
            self.seed_until = m + 4
            self._tell("SEEDS DROPPED")
        elif key == "F8":
            if m < self.again_until:
                self.world = World(new_world(int(self.clock() * 1000) % 999999937 + 1 + self.world.w["seed"] % 7,
                                             self.clock()), random.Random(int(self.clock())))
                self.again_until, self.overlay, self.seeded = -1e9, 0, None
                self._tell("A NEW WORLD BEGINS")
                self._save()
            else:
                self.again_until = m + AGAIN_S
                self._tell("AGAIN FOR A NEW WORLD")
                self.hint_until = m
    def snapshot(self):
        self.advance()
        m = self.mono()
        w = self.world.w
        left = self.hint_until - m
        key = (w["tick"], self.overlay, self.speed, 0 if left <= 0 else 1 if left > HINT_S / 2.0 else 2,
               self.note if m < self.note_until else "", self.seeded if m < self.seed_until else None)
        if key != self._key:
            self._key = key
            t = w["tick"]
            self._snap = dict(
                tick=t, day=t // DAY_TICKS + 1, season=season_of(t), night=int(night_of(t) * 4 + 0.5),
                weather=w["weather"], seed=w["seed"], grass="".join("~" if v == WATER else "T" if v == TREE else str(v)
                                                                    for v in w["grass"]),
                rabbits=[(r[0], r[1], r[5]) for r in w["rabbits"]], foxes=[(f[0], f[1], f[5]) for f in w["foxes"]],
                share=grass_share(w), overlay=self.overlay, speed=self.speed, hint=key[3], note=key[4], seeded=key[5],
                hist=[tuple(h) for h in w["hist"]] if self.overlay == 2 else [],
                stats=(w["born"], w["eaten"], w["starved"]) if self.overlay == 1 else ())
        return self._snap

def span(seconds):
    m = int(seconds // 60)
    return "%dH %02dM" % divmod(m, 60) if m >= 60 else "%d MIN" % max(1, m)

# ---------------------------------------------------------------- drawing
ACCENTS = (SYS_PINK, SYS_GREEN, SYS_ORANGE, SYS_CYAN)
SOIL = (74, 56, 38)
GREENS = ((112, 140, 62), (62, 156, 70), (36, 128, 58))
TINT = ((None, 0.0), (None, 0.0), ((196, 150, 60), 0.45), ((214, 222, 232), 0.55))     # autumn gold, winter frost
NIGHT_SKY = (6, 10, 30)
RABBIT = ("..w.w", "..w.w", ".wwwk", "wwwww", ".w.w.")
FOX = ("....o.o", "t.ooooo", "ttoooo.", "..o..o.")
CANOPY = ((22, 92, 40), (214, 120, 30), (178, 190, 198))

def mix(c, to, k):
    return tuple(int(a + (b - a) * k) for a, b in zip(c, to))

def cell_hash(i):
    return (i * 2654435761 >> 7) & 0xFF

def round_off(cv, x, y, w, h, r):
    """Blacken what lies outside the round corners of a box, so that whatever was drawn in it gets them."""
    for cy, ys in ((y + r, range(y, y + r)), (y + h - r, range(y + h - r, y + h))):
        for cx, xs in ((x + r, range(x, x + r)), (x + w - r, range(x + w - r, x + w))):
            for yy in ys:
                for xx in xs:
                    cv.blend(xx, yy, BLACK, min(1.0, ((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2) ** 0.5 - r + 0.5))

def draw_world(cv, s):
    season, dark = s["season"], s["night"] / 4.0 * 0.62
    tone = lambda c: mix(c, NIGHT_SKY, dark) if dark else c
    tint, k = TINT[season]
    shades = [SOIL if season != 3 else (96, 88, 84)] + [mix(g, tint, k) if tint else g for g in GREENS]
    shades = [tone(c) for c in shades]
    blade = tone(mix((150, 210, 110), tint, k) if tint else (150, 210, 110))
    flowers = (tone(SYS_PINK), tone(SYS_YELLOW))
    water = tone((150, 196, 226) if season == 3 else (36, 104, 196))
    ripple = tone((210, 232, 246) if season == 3 else (90, 160, 236))
    g = s["grass"]
    for i, ch in enumerate(g):
        x, y = WX + (i % GW) * CELL, WY + (i // GW) * CELL
        if ch == "~":
            cv.rect(x, y, CELL, CELL, water)
            if (cell_hash(i) + s["tick"]) % 23 == 0:
                cv.rect(x, y + 1, 2, 1, ripple)
        else:
            v = 0 if ch == "T" else int(ch)
            cv.rect(x, y, CELL, CELL, shades[v])
            h = cell_hash(i)
            if v == 3 and h % 3 == 0:
                cv.pset(x + h % 2, y + (h >> 2) % 2, blade)
                if season == 0 and h % 29 == 0:
                    cv.pset(x + 1, y + 1, flowers[h % 2])
            elif v == 2 and h % 5 == 0:
                cv.pset(x + 1, y, blade)
    if s["seeded"]:
        cx, cy = s["seeded"]
        for k2 in range(12):
            h = cell_hash(k2 * 31 + cx)
            cv.pset(WX + (cx - 3) * CELL + h % 21, WY + (cy - 3) * CELL + (h >> 3) % 21, tone((236, 214, 150)))
    critters = [(y, 0, x, d) for x, y, d in s["rabbits"]] + [(y, 1, x, d) for x, y, d in s["foxes"]]
    rink = {"w": tone((236, 234, 228)), "k": (20, 20, 20)}
    fink = {"o": tone((246, 132, 36)), "t": tone((244, 240, 232))}
    for y, kind, x, d in sorted(critters):                     # further back first
        rows = FOX if kind else RABBIT
        rows = rows if d > 0 else [r[::-1] for r in rows]
        px = WX + x * CELL + 1 - len(rows[0]) // 2
        cv.sprite(rows, px, WY + y * CELL + CELL - len(rows), fink if kind else rink)
    _, trees = terrain(s["seed"])
    for tx, ty in trees:
        x, y = WX + tx * CELL + 1.5, WY + ty * CELL + 1.5
        cv.dot(x + 1.0, y + 1.5, 4.0, BLACK, 0.3)                 # its shadow
        cv.rect(int(x) - 1, int(y) - 1, 3, 4, tone((110, 74, 44)))
        if season == 3:
            cv.dot(x, y - 4.5, 4.0, tone(CANOPY[2]))
        else:
            leaf = CANOPY[1] if season == 2 else CANOPY[0]
            cv.dot(x, y - 5.0, 5.2, tone(leaf))
            cv.ring(x, y - 5.0, 4.8, 1.0, tone(mix(leaf, BLACK, 0.35)))
            cv.dot(x - 1.5, y - 6.5, 2.2, tone(mix(leaf, (190, 255, 160), 0.45)))
    if s["weather"] == "rain":
        drop = tone((220, 230, 255) if season == 3 else (140, 190, 255))
        for k2 in range(16):
            h = cell_hash(k2 * 97 + s["tick"] * 13)
            x, y = WX + 2 + (h * 7 + k2 * 29) % 112, WY + (h + k2 * 17) % 66
            if season == 3:
                cv.dot(x + 0.5, y + 0.5, 0.9, drop)
            else:
                cv.line(x, y, x - 1, y + 2, drop)
    elif s["weather"] == "cloudy":
        for k2 in range(3):                                    # soft cloud shadows drifting across
            x = WX + (s["tick"] * 2 + k2 * 47) % 150 - 20
            cv.dot(x, WY + 10 + k2 * 22, 9.0, BLACK, 0.18)
    round_off(cv, X0, WY, X1 - X0 + 1, H - WY, 6)

def counts(cv, s):
    """The capsule top right: grass share, rabbits, foxes, each after a dot in its colour."""
    items = (("%d%%" % s["share"], SYS_GREEN), (str(len(s["rabbits"])), LABEL), (str(len(s["foxes"])), SYS_ORANGE))
    widths = [smooth_width(t, 7, 0.16) for t, _ in items]
    total = sum(widths) + len(items) * 7 + (len(items) - 1) * 4 + 8
    x = R + 2 - total
    cv.rrect(x, 0, total, 11, 5.5, GRAY6)
    x += 4
    for (t, col), wd in zip(items, widths):
        cv.dot(x + 2.5, 5.5, 2.3, col)
        draw_smooth(cv, t, x + 7, 2, 7, LABEL, 0.16)
        x += 7 + wd + 4

def card(cv):
    cv.rrect(X0 + 4, WY + 3, X1 - X0 - 7, 60, 6, BLACK, 0.9)

def draw_info(cv, s):
    card(cv)
    sky = "NIGHT" if s["night"] >= 3 else "DUSK" if s["night"] else "DAY"
    wx = {"clear": "CLEAR", "cloudy": "CLOUDY", "rain": "SNOW" if s["season"] == 3 else "RAIN"}[s["weather"]]
    rows = (("%s  DAY %d" % (SEASONS[s["season"]], s["day"]), ACCENTS[s["season"]]), ("%s, %s" % (sky, wx), LABEL),
            ("RABBITS %d   FOXES %d" % (len(s["rabbits"]), len(s["foxes"])), LABEL),
            ("BORN %d  EATEN %d" % s["stats"][:2], LABEL2), ("STARVED %d  SPEED %dX" % (s["stats"][2], s["speed"]), LABEL2))
    for i, (t, col) in enumerate(rows):
        csmooth(cv, t, WY + 8 + i * 11, 7, col, 0.16 if i else 0.17)

def draw_graph(cv, s):
    card(cv)
    legend = (("GRASS", SYS_GREEN), ("RABBITS", LABEL), ("FOX", SYS_ORANGE))
    x = CX - (sum(smooth_width(t, 7, 0.16) for t, _ in legend) + 12) / 2.0
    for word, col in legend:
        draw_smooth(cv, word, x, WY + 6, 7, col, 0.16)
        x += smooth_width(word, 7, 0.16) + 6
    h = s["hist"]
    x0, x1, top, base = L + 4, R - 4, WY + 17, WY + 57
    for y in (top, (top + base) // 2, base):
        for x in range(x0, x1 + 1, 4):
            cv.pset(x, y, GRAY4)
    if len(h) < 2:
        csmooth(cv, "THE LAST DAY SHOWS HERE", WY + 33, 7, GRAY1, 0.15)
        return
    rmax = float(max(8, max(r for _, r, _ in h)))
    fmax = float(max(3, max(f for _, _, f in h)))
    step = (x1 - x0) / float(HIST_KEEP - 1)
    start = x1 - step * (len(h) - 1)
    for idx, scale, col in ((0, 100.0, SYS_GREEN), (1, rmax, LABEL), (2, fmax, SYS_ORANGE)):
        pts = [(start + i * step, base - (base - top) * v[idx] / scale) for i, v in enumerate(h)]
        cv.polyline(pts, 1.4, col)

def hint_text(s):
    if s["hint"] == 1:
        return "%s INFO  %s SPEED" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
    return "%s SEEDS" % ins_label("F11", INS_KEYS)

def render(s):
    cv = Canvas()
    title = "DAY %d" % s["day"]
    header(cv, title, ACCENTS[s["season"]])
    if s["speed"] > 1:
        draw_smooth(cv, "%dX" % s["speed"], L + smooth_width(title, 8, 0.17) + 5, 2, 7, SYS_YELLOW, 0.16)
    counts(cv, s)
    draw_world(cv, s)
    if s["overlay"] == 1:
        draw_info(cv, s)
    elif s["overlay"] == 2:
        draw_graph(cv, s)
    text = s["note"] or (hint_text(s) if s["hint"] else "")
    if text:
        cv.rrect(X0 + 2, 75, X1 - X0 - 3, 11, 5.5, BLACK, 0.85)
        footer(cv, text, LABEL if s["note"] else GRAY1)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1796221920.0): self.t = t
    def __call__(self): return self.t

def _app(seed=11, saved=None, clock=None):
    c = clock or FakeClock()
    return App(clock=c, seed=seed, persist=False, saved=saved if saved is not None else {}), c

def _grown(seed, ticks):
    """A world after some steps, for the previews."""
    w = new_world(seed, 0.0)
    world = World(w, random.Random(seed))
    for _ in range(ticks):
        world.step()
    return w

def previews():
    c = FakeClock()
    w = _grown(5, 2 * DAY_TICKS + 60)
    w.update(saved_at=c.t, weather="clear", wleft=50)
    a, _ = _app(saved=w, clock=c)
    a.hint_until = 0
    one = a.snapshot()
    w = _grown(8, 6 * DAY_TICKS + 230)
    w["saved_at"] = c.t
    b, _ = _app(saved=w, clock=c)
    b.on_key("F9"); b.on_key("F9"); b.hint_until = 0
    two = b.snapshot()
    w = _grown(3, 16 * DAY_TICKS + 40)
    w["saved_at"] = c.t
    w.update(weather="rain", wleft=50)
    d, _ = _app(saved=w, clock=c)
    d.hint_until = 0
    three = d.snapshot()
    return [("1_meadow.png", one), ("2_graph.png", two), ("3_winter.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # ---- the terrain
    kind, trees = terrain(42)
    check("a pond and four trees", (kind.count(WATER) > 20, len(trees), kind.count(TREE)), (True, 4, 4))
    check("the same seed, the same land", terrain(42), (kind, trees))
    check("another seed, other land", terrain(43)[0] != kind, True)
    check("trees stand on the map", all(kind[y * GW + x] == TREE and 2 <= x < GW - 2 for x, y in trees), True)
    w = new_world(42)
    check("a new world", (len(w["rabbits"]), len(w["foxes"]), all(v == k for v, k in zip(w["grass"], kind) if k < 0)),
          (6, 2, True))
    # ---- single rules on a quiet world (no foxes, no weather changes)
    def quiet(seed=42):
        w = new_world(seed)
        w.update(rabbits=[], foxes=[], wleft=10 ** 6, tick=DAY_TICKS // 4)
        return w, World(w, random.Random(1))
    w, world = quiet()
    land = [i for i, k in enumerate(kind) if k == 0]
    i = land[100]
    x, y = i % GW, i // GW
    w["grass"][i] = 2
    w["rabbits"] = [[x, y, 10, 0, 50, 1]]
    world._rabbits(0.0)
    check("a hungry rabbit eats", (w["grass"][i], w["rabbits"][0][2], w["rabbits"][0][:2]), (1, 10 - 1 + R_BITE, [x, y]))
    w["grass"] = [v if v < 0 else 0 for v in w["grass"]]
    w["rabbits"] = [[x, y, 1, 0, 0, 1]]
    world._rabbits(0.0)
    check("one with nothing left starves", (w["rabbits"], w["starved"]), ([], 1))
    w["grass"] = [v if v < 0 else 3 for v in w["grass"]]
    w["rabbits"] = [[x, y, 50, 0, 0, 1]]
    for _ in range(80):
        world._rabbits(0.0)
    check("a well fed rabbit has young", (len(w["rabbits"]) >= 2, w["born"] >= 1), (True, True))
    w["rabbits"] = [[x, y, 50, 0, 0, 1] for _ in range(R_MAX)]
    for _ in range(50):
        world._rabbits(0.0)
    check("rabbits stop at the cap", len(w["rabbits"]), R_MAX)
    w, world = quiet()
    w["rabbits"] = [[x, y, 50, 0, 999, 1]]
    w["foxes"] = [[x + 1 if world.free(x + 1, y) else x - 1, y, 100, 0, 999, 1]]
    for _ in range(12):
        world._foxes(1.0)
        if not w["rabbits"]:
            break
    check("a fox catches the rabbit next to it", (w["rabbits"], w["eaten"], w["foxes"][0][2] > 100), ([], 1, True))
    w, world = quiet()
    fx, fy = land[300] % GW, land[300] // GW
    w["rabbits"] = [[fx, fy, 50, 0, 999, 1]]
    w["foxes"] = [[fx + 2 if world.free(fx + 2, fy) else fx - 2, fy, 100, 0, 999, 1]]
    d0 = max(abs(w["foxes"][0][0] - fx), abs(w["foxes"][0][1] - fy))
    world._rabbits(0.0)
    r = w["rabbits"][0]
    check("a rabbit runs from a fox", max(abs(w["foxes"][0][0] - r[0]), abs(w["foxes"][0][1] - r[1])) >= d0, True)
    w["foxes"] = [[fx, fy, 1, 0, 0, 1]]
    w["rabbits"] = []
    world._foxes(0.0)
    check("a fox without prey starves", w["foxes"], [])
    # ---- extinction and newcomers
    w, world = quiet()
    for _ in range(R_ALONE):
        world.step()
    check("rabbits move in after a while", (len(w["rabbits"]), world.notes[-1:]), (2, ["NEW RABBITS ARRIVED"]))
    check("at the edge", all(r[0] in (0, GW - 1) or r[1] in (0, GH - 1) for r in w["rabbits"]), True)
    w, world = quiet()
    w["grass"] = [v if v < 0 else 3 for v in w["grass"]]
    w["rabbits"] = [[l % GW, l // GW, 55, 0, 9999, 1] for l in land[:10]]
    for _ in range(F_ALONE):
        world.step()
    check("a fox moves in when there are rabbits", (len(w["foxes"]), "A FOX MOVED IN" in world.notes), (1, True))
    w, world = quiet()
    w["grass"] = [v if v < 0 else 0 for v in w["grass"]]
    for _ in range(3000):
        world.step()
    check("grass comes back on bare land", grass_share(w) > 0, True)
    # ---- seasons, nights, growth
    check("seasons in turn", [season_of(k * DAY_TICKS * SEASON_DAYS) for k in range(5)], [0, 1, 2, 3, 0])
    check("day, dusk, night, dawn", [round(night_of(int(DAY_TICKS * p)), 2) for p in (0.1, 0.66, 0.8, 0.97)],
          [0.0, 0.5, 1.0, 0.5])
    grown = []
    for season in (0, 3):
        w, world = quiet()
        w["tick"] = season * DAY_TICKS * SEASON_DAYS
        w["grass"] = [v if v < 0 else 1 for v in w["grass"]]
        for _ in range(100):
            world._grow(season, 0.0)
        grown.append(grass_share(w))
    check("spring grows far more than winter", grown[0] > grown[1] + 15, True)
    w, world = quiet()
    w["grass"] = [v if v < 0 else 1 for v in w["grass"]]
    w2, world2 = quiet()
    w2["grass"] = list(w["grass"]); w2["weather"] = "rain"
    for _ in range(60):
        world._grow(1, 0.0); world2._grow(1, 0.0)
    check("rain helps", grass_share(w2) > grass_share(w) + 5, True)
    # ---- long runs stay bounded and alive
    seen_r, seen_f, peak_r, peak_f, low_r = set(), set(), 0, 0, 99
    for seed in (1, 2, 3):
        w = new_world(seed)
        world = World(w, random.Random(seed))
        for k in range(15000):
            world.step()
            nr, nf = len(w["rabbits"]), len(w["foxes"])
            peak_r, peak_f, low_r = max(peak_r, nr), max(peak_f, nf), min(low_r, nr)
            if k % 50 == 0:
                seen_r.add(nr > 0); seen_f.add(nf > 0)
        check("seed %d: the history is kept for a day" % seed, len(w["hist"]), HIST_KEEP)
    check("populations stay under the caps", (peak_r <= R_MAX, peak_f <= F_MAX), (True, True))
    check("and really move", (peak_r >= 15, peak_f >= 2), (True, True))
    check("rabbits are around most of the time", True in seen_r, True)
    check("the same seed, the same history", _grown(9, 500), _grown(9, 500))
    # ---- the app: time, catch-up, saving, keys
    a, c = _app(7)
    t0 = a.world.w["tick"]
    c.t += 10 * TICK_S
    a.snapshot()
    check("1x: a step every 2 s", a.world.w["tick"] - t0, 10)
    a.on_key("F10")
    check("INS+> speed 4x", a.speed, 4)
    t0 = a.world.w["tick"]
    c.t += 10 * TICK_S
    a.snapshot()
    check("4x: four times as many", a.world.w["tick"] - t0, 40)
    a.on_key("F10"); a.on_key("F10")
    check("16x, then 1x again", a.speed, 1)
    c.t -= 500
    t0 = a.world.w["tick"]
    a.snapshot()
    check("a clock going back does nothing", a.world.w["tick"], t0)
    saved = json.loads(json.dumps(a.world.w))
    saved["saved_at"] = c.t
    b, cb = _app(1, saved, FakeClock(c.t))
    check("a saved world comes back", (b.world.w["tick"], b.world.w["rabbits"], b.world.w["grass"], b.caught),
          (saved["tick"], saved["rabbits"], saved["grass"], 0))
    b2, _ = _app(1, saved, FakeClock(c.t + 60))
    check("a minute closed: 30 steps caught up", (b2.caught, b2.world.w["tick"] - saved["tick"]), (30, 30))
    b3, _ = _app(1, saved, FakeClock(c.t + 10 * 3600))
    check("ten hours closed: capped at 90 minutes", (b3.caught, b3.world.w["tick"] - saved["tick"], b3.note),
          (CATCHUP, CATCHUP, "CAUGHT UP 1H 30M"))
    started = time.time()
    _app(1, saved, FakeClock(c.t + 10 * 3600))
    check("the catch-up is quick", time.time() - started < 8, True)
    check("broken saves give a new world", (clean({"seed": "x"}), clean({}), clean({"seed": 5, "tick": 1, "grass": [1]})),
          (None, None, None))
    bad = dict(saved, rabbits=[[999, 0, 5, 0, 0, 1], [1, 1, 5]], foxes="no", weather="hail")
    cw = clean(bad)
    check("bad animals are dropped", (cw["rabbits"], cw["foxes"], cw["weather"]), ([], [], "clear"))
    n, cn = _app(5, {"world": "nonsense"})
    check("nonsense saves are survived", n.world.w["seed"], 5)
    a.on_key("F9")
    check("INS: info card", a.snapshot()["overlay"], 1)
    a.on_key("F9")
    s = a.snapshot()
    check("INS again: graph with history", (s["overlay"], len(s["hist"]) > 0), (2, True))
    a.on_key("F9")
    check("INS again: off", a.snapshot()["overlay"], 0)
    g = a.world.w["grass"]
    for k in range(len(g)):
        if g[k] >= 0 and (k % GW) < 10:
            g[k] = 0
    before = grass_share(a.world.w)
    a.on_key("F11")
    s = a.snapshot()
    check("INS+ENTER: seeds on the bare side", (grass_share(a.world.w) > before, s["seeded"][0] < 10, s["note"]),
          (True, True, "SEEDS DROPPED"))
    seed0 = a.world.w["seed"]
    a.on_key("F8")
    check("INS+BACKSPACE once only asks", (a.world.w["seed"], a.snapshot()["note"]), (seed0, "AGAIN FOR A NEW WORLD"))
    c.t += AGAIN_S + 1
    a.on_key("F8")
    check("too late: asks again", a.world.w["seed"], seed0)
    a.on_key("F8")
    check("twice: a new world", (a.world.w["seed"] != seed0, a.world.w["tick"], a.snapshot()["note"]),
          (True, DAY_TICKS // 4, "A NEW WORLD BEGINS"))
    s1 = a.snapshot()
    check("snapshots are cached between steps", a.snapshot() is s1, True)
    c.t += TICK_S
    check("and change with a step", a.snapshot()["tick"], s1["tick"] + 1)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": "F8",
                                                    "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    check("hints fit", [smooth_width(hint_text({"hint": k}), 7) <= X1 - X0 - 7 for k in (1, 2)], [True, True])
    # ---- every kind of picture inside the safe area
    snaps = [p for _, p in previews()]
    for seed in (1, 2, 3, 4):
        w = _grown(seed, seed * 1700)
        w["saved_at"] = c.t
        for over in (0, 1, 2):
            for wx in ("clear", "cloudy", "rain"):
                e, ce = _app(saved=dict(w, weather=wx, wleft=99), clock=FakeClock(c.t))
                e.overlay = over
                e.on_key("F10")
                snaps.append(e.snapshot())
        e.on_key("F11")
        snaps.append(e.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: day %d overlay %d" % (sn["day"], sn["overlay"]), False, True)
                break
    print("ecosystem sim:", "ok" if ok else "FAILED")
    return ok
