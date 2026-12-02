"""ROG AZOTH II Digital Cat -- a lavender pixel cat that wants pats, food, belly rubs and chin scratches.

The screen shows the cat's MOOD (0-100) and how full it is (FOOD). Mood drops slowly, twice as fast when the cat
is hungry. Ignore it for two minutes (or let its mood get very low) and it turns ANGRY: it hisses, scratches some
of your touches, and needs several friendly touches to calm down. A belly rub is risky: an unhappy cat may bite.
Each touch shows a hand at the spot for three seconds. Mood and food are saved (azoth_cat_save.json); leave the
cat alone for ten minutes or more and it is grumpy when you come back.
Keys (only these are swallowed, normal typing is untouched):
  INS pat the head   INS+2 feed   INS+3 belly rub   INS+4 chin scratch   INS+1 pat   INS+ESC quit
  INS+UP pat   INS+LEFT feed   INS+DOWN belly rub   INS+RIGHT chin scratch
  spare keys: F9 pat   F10 feed   F11 belly rub   F8 chin scratch   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+4": "F8",
            "INS+UP": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+RIGHT": "F8",
            "INS+ENTER": None, "INS+BACKSPACE": None}
ACTIONS = {"F9": "pat", "F10": "feed", "F11": "belly", "F8": "chin"}

MOOD_DECAY_S = 6.0        # seconds per mood point lost
HUNGER_S = 12.0           # seconds per hunger point gained
IDLE_ANGRY_S = 120.0      # ignored this long -> angry
REACT_S = 3.0             # reaction + hand stay this long, then back to normal
SAVE_EVERY_S = 30.0
AWAY_GRUMPY_S = 600.0     # away longer than this -> angry on return
HINT_S = 3.0
HINTS = ("", "INS PAT   INS+2 FEED", "INS+3 BELLY   INS+4 CHIN")

def read_save(path=None):
    """The saved state as a dict ({} when there is none). Format since 1.0: mood, hunger, angry, saved (epoch s)."""
    try:
        with open(path or SAVE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

class Cat:
    """The cat's rules. `clock` is wall time in seconds (saved files store it), `rng` decides hisses and bites."""
    def __init__(self, clock=time.time, rng=None, speed=1.0):
        self.clock, self.rng, self.speed = clock, rng or random.Random(), speed
        self.mood, self.hunger, self.angry = 70.0, 30.0, False
        self.t = clock()
        self.last_touch = self.t
        self.react, self.react_until, self.hand_kind = "", 0.0, ""
    def restore(self, d):
        """Take over a saved state, adding what happened while the app was closed (at half speed, as before)."""
        if not all(_num(d.get(k)) for k in ("mood", "hunger", "saved")):
            return False
        off = max(0.0, self.clock() - d["saved"])
        self.mood = max(0.0, min(100.0, float(d["mood"])))
        self.hunger = max(0.0, min(100.0, float(d["hunger"])))
        self.angry = bool(d.get("angry"))
        self.hunger = min(100.0, self.hunger + off / HUNGER_S / 2)
        self.mood = max(10.0, self.mood - min(40.0, off / MOOD_DECAY_S / 2))
        if off > AWAY_GRUMPY_S:
            self.angry = True
        return True
    def state(self):
        return dict(mood=self.mood, hunger=self.hunger, angry=self.angry, saved=self.clock())
    def _update(self, now):
        dt = max(0.0, now - self.t) * self.speed
        self.t = now
        self.hunger = min(100.0, self.hunger + dt / HUNGER_S)
        self.mood = max(0.0, self.mood - dt / MOOD_DECAY_S * (2 if self.hunger > 70 else 1))
        if (now - self.last_touch) * self.speed > IDLE_ANGRY_S or self.mood < 15:
            self.angry = True
    def _gain(self, amount, now):
        if self.angry:
            if self.rng.random() < 0.3:
                self.mood = max(0.0, self.mood - 2)
                self._set("hiss", now)
                return False
            amount *= 0.6
        self.mood = min(100.0, self.mood + amount)
        if self.angry and self.mood >= 45:
            self.angry = False
        return True
    def _set(self, name, now):
        self.react, self.react_until = name, now + REACT_S
    def touch(self, kind):
        now = self.clock()
        self._update(now)
        self.last_touch = now
        self.hand_kind = kind
        if kind == "pat":
            if self._gain(6, now):
                self._set("pat", now)
        elif kind == "feed":
            if self.hunger < 15:
                self.mood = max(0.0, self.mood - 3)
                self._set("full", now)
            elif self._gain(7, now):
                self.hunger = max(0.0, self.hunger - 35)
                self._set("eat", now)
        elif kind == "belly":
            like = 0.75 if (self.mood >= 60 and not self.angry) else 0.4
            if self.rng.random() < like:
                if self._gain(10, now):
                    self._set("belly", now)
            else:
                self.mood = max(0.0, self.mood - 8)
                self._set("bite", now)
        elif kind == "chin":
            if self._gain(9, now):
                self._set("chin", now)
    def look(self):
        now = self.clock()
        self._update(now)
        react = self.react if now < self.react_until else ""
        if react:
            face = react
        elif self.angry:
            face = "angry"
        elif self.hunger > 70:
            face = "hungry"
        elif self.mood >= 70:
            face = "happy"
        elif self.mood >= 40:
            face = "calm"
        else:
            face = "sad"
        return dict(mood=int(round(self.mood)), food=int(100 - self.hunger), face=face, angry=self.angry,
                    hand=self.hand_kind if react else "", beat=int(now) % 2)

class App:
    def __init__(self, clock=time.time, rng=None, persist=True, load=None, save=None, mono=time.monotonic):
        self.persist, self.mono = persist, mono
        self._load, self._save = load or read_save, save or save_settings
        self.cat = Cat(clock, rng)
        if persist:
            self.cat.restore(self._load())
        self.saved_at = mono()
        self.hint_until = mono() + 2 * HINT_S
    def start(self): pass
    def stop(self):
        self.store()
    def store(self):
        if self.persist:
            self._save(self.cat.state())
        self.saved_at = self.mono()
    def on_key(self, key):
        kind = ACTIONS.get(key)
        if kind:
            self.cat.touch(kind)
            self.hint_until = self.mono() + 2 * HINT_S
    def snapshot(self):
        if self.mono() - self.saved_at > SAVE_EVERY_S:
            self.store()
        left = self.hint_until - self.mono()                   # the key hint has two halves, each shown HINT_S
        return dict(self.cat.look(), hint=0 if left <= 0 else 1 if left > HINT_S else 2)

# ---------------------------------------------------------------- drawing
BODY, SHADE, EARC = (205, 203, 232), (150, 150, 190), (165, 160, 205)
OUT, BELLY, SKIN, FISH = (12, 12, 20), (232, 230, 245), (255, 214, 180), SYS_YELLOW
PINK, TEAR = (255, 130, 165), (130, 180, 255)
GW, GH, U = 44, 30, 2                               # cat grid, 2 px per cell
OX, OY = X0 + 14, 17                                # top left of the cat grid on the screen
HEART = ("01010", "11111", "11111", "01110", "00100")
NAMES = {"happy": "HAPPY", "calm": "CALM", "sad": "SAD", "hungry": "HUNGRY", "angry": "ANGRY", "pat": "PURR",
         "chin": "PURR", "belly": "PURR", "eat": "YUM", "full": "FULL", "hiss": "HISS", "bite": "OUCH"}
FACE_COLOR = {"angry": SYS_RED, "hiss": SYS_RED, "bite": SYS_RED, "hungry": SYS_ORANGE, "sad": SYS_BLUE,
              "calm": LABEL2, "full": LABEL2}

def mood_color(m):
    return SYS_RED if m < 30 else SYS_YELLOW if m < 60 else SYS_GREEN

def cat_cells(face, beat):
    """{(x, y): colour} of the cat on its 44 x 30 grid."""
    g = [[None] * GW for _ in range(GH)]
    def fill(x0, y0, x1, y1, c="B"):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                g[y][x] = c
    angry = face in ("angry", "hiss", "bite")
    fill(12, 12, 36, 22); fill(13, 11, 35, 11); fill(13, 23, 35, 23)          # body
    fill(4, 9, 19, 21); fill(5, 8, 18, 8); fill(5, 22, 18, 22)                 # head
    if angry:                                                                  # ears laid back
        fill(4, 5, 8, 8, "E"); fill(15, 5, 19, 8, "E")
    else:
        fill(7, 3, 7, 3, "E"); fill(6, 4, 8, 4, "E"); fill(6, 5, 9, 5, "E"); fill(5, 6, 9, 7, "E")
        fill(16, 3, 16, 3, "E"); fill(15, 4, 17, 4, "E"); fill(15, 5, 18, 5, "E"); fill(14, 6, 18, 7, "E")
    for lx in (6, 14, 28, 34):                                                 # legs
        fill(lx, 24, lx + 2, 27)
    tx = 37 + (1 if beat else 0)                                               # tail wags with the beat
    if face in ("sad", "hungry"):
        fill(37, 20, 41, 22); fill(40, 22, 41, 26)                             # hanging down
    else:
        fill(37, 12, 38, 18); fill(tx, 6, tx + 1, 12); fill(tx - 4, 3, tx + 1, 5)
        if angry:                                                              # puffed up
            fill(36, 12, 40, 18); fill(tx - 1, 6, tx + 2, 12)
    sh = [row[:] for row in g]
    for y in range(GH):                                                        # shade the right edge of each run
        for x in range(GW - 1):
            if g[y][x] == "B" and g[y][x + 1] is None:
                sh[y][x] = "S"
    for y in range(GH):                                                        # dark outline
        for x in range(GW):
            if g[y][x] is None:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < GW and 0 <= ny < GH and g[ny][nx] is not None:
                        sh[y][x] = "K"
                        break
    pal = {"B": BODY, "S": SHADE, "E": EARC, "K": OUT}
    cells = {(x, y): pal[sh[y][x]] for y in range(GH) for x in range(GW) if sh[y][x]}
    def put(x, y, c=OUT):
        cells[(x, y)] = c
    for x in range(8, 12):                                                     # white chest patch
        put(x, 21, BELLY)
    for x in range(23, 26):                                                    # stripes
        put(x, 14); put(x, 17)
    put(3, 13); put(2, 14); put(3, 15)                                         # whiskers
    def eyes(kind):
        for ex in (8, 16):
            if kind == "dot":
                put(ex, 12)
            elif kind == "arc":                                                # ^ ^
                put(ex - 1, 13); put(ex, 12); put(ex + 1, 13)
            elif kind == "line":                                               # - -
                put(ex - 1, 12); put(ex, 12); put(ex + 1, 12)
            elif kind == "angry":
                put(ex, 13, SYS_RED if face == "bite" else OUT)
                put(ex - 1 if ex < 12 else ex + 1, 11); put(ex, 12); put(ex + 1 if ex < 12 else ex - 1, 12)
            elif kind == "sad":
                put(ex, 12); put(ex, 13, TEAR)
            elif kind == "wide":
                put(ex, 12); put(ex, 13); put(ex + 1, 12); put(ex + 1, 13)
    def mouth(kind):
        if kind == "w":
            put(11, 15); put(12, 16); put(13, 15)
        elif kind == "smile":
            put(10, 15); put(11, 16); put(12, 16); put(13, 16); put(14, 15)
        elif kind == "frown":
            put(10, 16); put(11, 15); put(12, 15); put(13, 16)
        elif kind == "open":
            for x in (11, 12, 13):
                for y in (15, 16, 17):
                    put(x, y)
            put(12, 16, PINK)
        elif kind == "fang":
            for x in range(10, 15):
                put(x, 15)
            put(11, 16, LABEL); put(13, 16, LABEL)
        elif kind == "zig":
            put(10, 16); put(11, 15); put(12, 16); put(13, 15); put(14, 16)
    look = {"happy": ("arc", "smile", True), "calm": ("dot", "w", False), "sad": ("sad", "frown", False),
            "hungry": ("wide", "open", False), "pat": ("arc", "smile", True), "chin": ("arc", "smile", True),
            "belly": ("line", "smile", True), "eat": ("arc", "open", True), "full": ("line", "frown", False),
            "angry": ("angry", "zig", False), "hiss": ("angry", "fang", False), "bite": ("angry", "fang", False)}
    e, m, blush = look.get(face, ("dot", "w", False))
    eyes(e); mouth(m)
    if blush:
        for ex in (6, 17):
            put(ex, 14, PINK); put(ex + 1, 14, PINK)
    if angry:                                                                  # anger mark on the head
        for x, y in ((20, 8), (21, 8), (20, 9), (22, 9), (21, 10), (22, 10)):
            put(x, y, SYS_RED)
    return cells

def hand_cells():
    """Cartoon hand, fingers pointing up: 11 wide x 9 tall (True = skin)."""
    g = [[False] * 11 for _ in range(9)]
    for fx, top in ((0, 2), (3, 0), (6, 0), (9, 2)):
        for y in range(top, 5):
            for x in (fx, fx + 1):
                if x < 11:
                    g[y][x] = True
    for y in range(4, 9):
        for x in range(11):
            g[y][x] = True
    g[8][0] = g[8][10] = False
    return g

def draw_hand(cv, kind, beat):
    """A hand at the touched spot: pat from above (bobs), feed from the left with a fish, belly and chin from below."""
    if not kind:
        return
    base = hand_cells()
    wob = 3 if beat else 0
    if kind == "pat":
        g, x, y = [row[:] for row in reversed(base)], OX + 16, OY + wob          # fingers down, on the head
    elif kind == "feed":
        g = [[base[8 - i][j] for i in range(9)] for j in range(11)]              # fingers right
        x, y = OX - 12 + wob, OY + 27
    elif kind == "belly":
        g, x, y = base, OX + 40 + wob, OY + 44
    else:                                                                      # chin
        g, x, y = base, OX + 15 + wob, OY + 44
    h, w = len(g), len(g[0])
    for j in range(-1, h + 1):                                                 # outline, then skin
        for i in range(-1, w + 1):
            if 0 <= j < h and 0 <= i < w and g[j][i]:
                continue
            if any(0 <= j + dj < h and 0 <= i + di < w and g[j + dj][i + di]
                   for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                cv.rect(x + i, y + j, 1, 1, OUT)
    for j in range(h):
        for i in range(w):
            if g[j][i]:
                cv.rect(x + i, y + j, 1, 1, SKIN)
    if kind == "feed":                                                         # the fish, held at the mouth
        cv.sprite(("0110000", "1111101", "0110011"), x + w + 1, y + 3, {"1": FISH})

def render(s):
    cv = Canvas()
    face, mood = s["face"], s["mood"]
    col = mood_color(mood)
    draw_smooth(cv, "MOOD", L, 2, 8, LABEL2, 0.15)
    draw_smooth(cv, "%d" % mood, L + smooth_width("MOOD", 8) + 4, 2, 8, col, 0.19)
    rsmooth(cv, NAMES.get(face, ""), R, 2, 8, FACE_COLOR.get(face, SYS_PINK), 0.17)
    bar(cv, L, 11, R - L + 1, 3, mood / 100.0, col, tuple(v // 5 for v in col))
    for (x, y), c in cat_cells(face, s["beat"]).items():
        cv.rect(OX + x * U, OY + y * U, U, U, c)
    draw_hand(cv, s["hand"], s["beat"])
    if face in ("pat", "chin", "belly", "eat"):                                # floating hearts
        for k, (hx, dy) in enumerate(((4, 0), (22, -2 if s["beat"] else 0), (40, 8))):
            cv.sprite(HEART, OX + hx * U, OY - 1 + dy, {"1": PINK}, 2 if k == 1 else 1)
    if face == "full":
        draw_smooth(cv, "NO", OX + 46, OY + 2, 8, LABEL2, 0.17)
    elif face in ("hiss", "bite"):
        draw_smooth(cv, "!", OX + 48, OY + 1, 12, SYS_RED, 0.2)
    elif face == "angry" and s["beat"]:
        draw_smooth(cv, "#", OX + 46, OY + 3, 8, SYS_RED, 0.17)
    if s["hint"]:
        footer(cv, HINTS[s["hint"]])
    else:
        food = s["food"]
        draw_smooth(cv, "FOOD", L, 77, 7, LABEL2, 0.15)
        fc = SYS_YELLOW if food > 30 else SYS_RED
        bar(cv, L + 29, 79, 46, 4, food / 100.0, fc, tuple(v // 5 for v in fc))
        rsmooth(cv, "%d%%" % food, R, 77, 7, LABEL2, 0.15)
    return cv

def previews():
    def shot(face, mood, food, hand="", angry=False, beat=0):
        return dict(mood=mood, food=food, face=face, angry=angry, hand=hand, beat=beat, hint=0)
    return [("1_pat.png", shot("pat", 82, 70, "pat")),
            ("2_eat.png", shot("eat", 76, 88, "feed", beat=1)),
            ("3_angry.png", shot("hiss", 14, 46, "belly", angry=True))]

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

class FixedRng:
    """random() answers from a list, so hisses and bites can be tested."""
    def __init__(self, *v): self.v = list(v)
    def random(self): return self.v.pop(0) if self.v else 0.5

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    clk, mono = FakeClock(), FakeClock(0.0)
    rng = FixedRng()
    a = App(clk, rng, persist=False, mono=mono)
    s = a.snapshot()
    check("start", (s["mood"], s["food"], s["face"], s["angry"], s["hint"]), (70, 70, "happy", False, 1))
    mono.t += HINT_S + 0.5
    check("second half of the key hint", a.snapshot()["hint"], 2)
    mono.t += HINT_S
    check("then the hint goes", a.snapshot()["hint"], 0)
    clk.t += 130
    s = a.snapshot()
    check("ignored for 130 s: angry, mood fell", (s["angry"], s["face"], s["mood"], s["food"]), (True, "angry", 48, 59))
    rng.v = [0.1]
    a.on_key("F9")
    s = a.snapshot()
    check("angry cat hisses at a pat (30%)", (s["face"], s["mood"], s["hand"]), ("hiss", 46, "pat"))
    rng.v = [0.5]
    a.on_key("F9")
    check("a friendly touch counts 60% while angry, and 45+ calms it", (round(a.cat.mood, 2), a.cat.angry),
          (49.93, False))
    a.on_key("F8")
    check("chin scratch is F8 now: +9", (a.snapshot()["face"], round(a.cat.mood, 2)), ("chin", 58.93))
    clk.t += REACT_S + 0.1
    s = a.snapshot()
    check("the reaction and the hand go after 3 s", (s["face"] in ("calm", "happy"), s["hand"]), (True, ""))
    a.cat.hunger = 10.0
    m = a.cat.mood
    a.on_key("F10")
    check("a full cat refuses food and sulks", (a.snapshot()["face"], round(a.cat.mood, 3)), ("full", round(m - 3, 3)))
    a.cat.hunger, a.cat.mood = 50.0, 50.0
    a.on_key("F10")
    check("feeding fills and pleases", (a.snapshot()["face"], round(a.cat.hunger), round(a.cat.mood)), ("eat", 15, 57))
    a.cat.mood = 65.0
    rng.v = [0.7]
    a.on_key("F11")
    check("a happy cat likes a belly rub (75%)", (a.snapshot()["face"], round(a.cat.mood)), ("belly", 75))
    a.cat.mood = 50.0
    rng.v = [0.5]
    a.on_key("F11")
    check("an unhappy cat bites (only 40% like it)", (a.snapshot()["face"], round(a.cat.mood), a.snapshot()["hand"]),
          ("bite", 42, "belly"))
    a.cat.mood, a.cat.hunger, a.cat.react_until = 60.0, 75.0, 0.0
    t0 = clk.t
    clk.t = t0 + 12
    s = a.snapshot()
    check("hungry: face, and mood falls twice as fast", (s["face"], round(a.cat.mood, 2)), ("hungry", 56.0))
    a.cat.mood, a.cat.hunger = 14.0, 20.0
    a.on_key("F9")
    check("very low mood makes it angry", a.cat.angry, True)
    # keys and the INS layer
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+1", "INS+2", "INS+3", "INS+4", "INS+UP", "INS+LEFT",
                                            "INS+DOWN", "INS+RIGHT", "INS+ESC", "INS+ENTER")],
          ["F9", "F9", "F10", "F11", "F8", "F9", "F10", "F11", "F8", "QUIT", None])
    layer = InsLayer(t)
    layer.key_down(INS_VK)
    check("INS+4 is a chin scratch", ACTIONS.get(layer.key_down(0x34)[1]), "chin")
    layer.key_up(0x34); layer.key_up(INS_VK)
    layer.key_down(INS_VK)
    check("an INS tap is a pat", ACTIONS.get(layer.key_up(INS_VK)[1]), "pat")
    check("F12 is no longer a cat key", 0x7B in KEYS, False)
    mono.t += 2
    a.on_key("F1")
    check("other key names do nothing", a.cat.hand_kind, "pat")
    # saving: the old file format (1.0) is read back, time away is added at half speed
    disk = {}
    tmp = os.path.join(tempfile.mkdtemp(prefix="azoth_cat_sim_"), "azoth_cat_save.json")
    with open(tmp, "w") as f:
        json.dump({"mood": 55.5, "hunger": 40.0, "angry": False, "saved": 5000.0 - 60}, f)
    clk2 = FakeClock(5000.0)
    b = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
    check("old save file: mood, hunger, angry", (round(b.cat.mood, 2), round(b.cat.hunger, 2), b.cat.angry),
          (50.5, 42.5, False))
    with open(tmp, "w") as f:
        json.dump({"mood": 30, "hunger": 90, "angry": False, "saved": 5000 - 3600}, f)
    c = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
    check("away an hour: grumpy, mood floor 10, hunger capped", (c.cat.angry, c.cat.mood, c.cat.hunger),
          (True, 10.0, 100.0))
    c.stop()
    check("stop saves the same fields", (sorted(disk), disk["saved"], disk["angry"]),
          (["angry", "hunger", "mood", "saved"], 5000.0, True))
    mono.t += SAVE_EVERY_S + 1
    disk.clear(); c.snapshot()
    check("saves every 30 s", sorted(disk), ["angry", "hunger", "mood", "saved"])
    for bad in ({"mood": "x", "hunger": 1, "saved": 1}, {"hunger": 3.0}, [], {"mood": True, "hunger": 1, "saved": 1}):
        with open(tmp, "w") as f:
            json.dump(bad, f)
        d = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
        check("bad save keeps the defaults %r" % (bad,), (d.cat.mood, d.cat.hunger, d.cat.angry), (70.0, 30.0, False))
    with open(tmp, "w") as f:
        f.write("{not json")
    check("a broken file reads as empty", read_save(tmp), {})
    check("a missing file reads as empty", read_save(tmp + ".none"), {})
    e = App(clk2, FixedRng(), persist=False, load=lambda: 1 / 0, save=lambda d: 1 / 0, mono=mono)
    e.stop()
    for face in NAMES:
        for beat in (0, 1):
            for hint in (0, 1, 2):
                render(dict(mood=12, food=20, face=face, angry=face in ("angry", "hiss", "bite"), beat=beat,
                            hand={"pat": "pat", "chin": "chin", "belly": "belly", "eat": "feed", "full": "feed",
                                  "hiss": "pat", "bite": "belly"}.get(face, ""), hint=hint))
    for _, sn in previews():
        render(sn)
    print("cat sim:", "ok" if ok else "FAILED")
    return ok
