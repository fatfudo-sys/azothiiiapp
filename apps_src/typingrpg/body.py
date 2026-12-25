"""ROG AZOTH II Typing Quest (打字打怪).

Your typing is the sword: every key you press anywhere hits the monster on the keyboard screen. Beat it, gain XP,
move to the next stage; every tenth is a crowned boss. It only counts presses: which key it was is never looked
at beyond leaving out Shift, Ctrl, Alt, Windows, F and volume / media keys, and nothing about your text is kept.
Keys (only these are swallowed, normal typing is untouched):
  INS monster book / back   INS+ESC quit   (spare: F13)
Progress is saved on this PC. All monsters are original pixel art.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
OPT_DEFAULTS = {"difficulty": 1, "sound": False}
FACTOR = {0: 0.5, 1: 1.0, 2: 2.0}
SKIP = frozenset((0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x2D, 0x14, 0x90)
                 + tuple(range(0x70, 0x88)) + tuple(range(0xA6, 0xB8)))     # the volume knob and media keys: not typing
HITS = queue.SimpleQueue()
COMBO_WINDOW, COMBO_AT, REST_S, BOOK_S, FALL_S, UP_S, SAVE_S = 4.0, 14, 60, 20, 2.0, 3.0, 15
GROUND = 66

def watch_key(vk):
    """Runs inside the keyboard hook: one more press, nothing about which."""
    if vk not in SKIP:
        HITS.put(1)

# ---------------------------------------------------------------- original pixel monsters (k outline, a body, b light)
HERO = ("....hhhh....",
        "...hhhhhh...",
        "..rhssssh...",
        "..rhsksks...",
        ".rr.ssss....",
        ".rcbbbbbb...",
        "rrcbbbbbbss.",
        "rrc.byyb....",
        ".r..bbbb....",
        "....d..d....",
        "...dd..dd...")
HERO_INK = {"h": (196, 204, 220), "s": (255, 210, 170), "k": (30, 26, 40), "r": (214, 58, 58), "c": (60, 100, 200),
            "b": (90, 140, 232), "y": (250, 204, 70), "d": (74, 56, 48)}
INK = {"k": (22, 16, 30), "e": (20, 14, 24), "w": (255, 255, 255), "p": (255, 120, 150), "t": (232, 214, 170)}
MONSTERS = (
    ("SLIME", (90, 205, 110), (170, 240, 170), (
        ".....kkkk.....", "...kkbbaakk...", "..kbwbaaaaak..", ".kbbaaaaaaaak.", ".kaweaaaweaak.",
        "kaaeeaaaeeaaak", "kaaaaakkaaaaak", "kaaaaaaaaaaaak", ".kkkkkkkkkkkk.")),
    ("SHROOM", (222, 72, 66), (255, 232, 216), (
        ".....kkkk.....", "...kkaaaakk...", "..kaabbaaaak..", ".kaaabbaaabak.", "kaaaaaaaaabbak",
        "kabbaaaaaaaaak", "kkkkkkkkkkkkkk", "...kttttttk...", "...ktettetk...", "...kttpptttk..", "....kkkkkkk...")),
    ("BAT", (132, 92, 190), (188, 152, 240), (
        "k............k", "kk..........kk", "kak..k..k..kak", "kaak.kkkk.kaak", "kaaakaaaakaaak",
        "kaaaaweaweaaak", "kakaaaaaaaakak", "k.k.kawwak.k.k", ".....kkkk.....")),
    ("CRAB", (240, 128, 52), (255, 186, 110), (
        ".kk........kk.", "kaak......kaak", "kak.w....w.kak", ".kak.e..e.kak.", "..kakkkkkkak..",
        ".kaaabbbbaaak.", "kaaaaaaaaaaaak", ".kkaakkkkaakk.", ".k.k.k..k.k.k.")),
    ("WISP", (64, 196, 232), (190, 248, 255), (
        "......k.......", ".....kak......", "....kaak..k...", "...kaaaakkak..", "..kaabbaaaak..",
        ".kaabbbbaaaak.", ".kabwebbweaak.", ".kabeebbeeaak.", ".kaabbbbbbaak.", "..kaabbbbaak..", "...kkkkkkkk...")),
    ("GOLEM", (130, 136, 150), (182, 188, 200), (
        "....kkkkkk....", "...kbbaaaak...", "...kaeaaeak...", ".kkkaaaaaakkk.", "kbakkkkkkkkaak",
        "kaakbbaaaakaak", "kaakaaaaaakaak", "kkkkaaaaaakkkk", "...kaakkaak...", "..kaaak.kaaak.")),
    ("CACTUS", (58, 164, 92), (120, 214, 132), (
        ".....kkk......", "....kbaakp....", "....kbaak.....", ".kk.keaek.kk..", "kbak.aaa.kaak.",
        "kbakkbaakkaak.", ".kaaabaaaaak..", "..kkkbaakkk...", "....kbaak.....", "....kbaak.....", "...kkkkkkk....")),
    ("BOOK", (170, 60, 90), (240, 228, 200), (
        ".kkkkkkkkkkkk.", "kaaaaaaaaaaaak", "kawwaaaaawwaak", "kawekaaakweaak", "kaaaaaaaaaaaak",
        "kbbbbbbbbbbbbk", "kbwbwbwbwbwbbk", "kbbbbbbbbbbbbk", "kaaaaaaaaaaaak", ".kkkkkkkkkkkk.", "..kk......kk..")),
)
CROWN = ("y..y..y", "yy.y.yy", "yyyryyy", "yyyyyyy")
# zones of ten stages: (name, sky top, sky bottom, far, ground, ground edge)
ZONES = (("MEADOW", (92, 170, 232), (186, 226, 246), (96, 170, 116), (58, 130, 58), (124, 204, 90)),
         ("CAVE", (20, 14, 34), (52, 36, 70), (78, 56, 98), (50, 40, 60), (128, 104, 150)),
         ("SNOWFIELD", (44, 66, 120), (150, 178, 220), (206, 220, 244), (176, 194, 224), (244, 248, 255)),
         ("DUNES", (250, 150, 90), (255, 208, 140), (206, 128, 80), (182, 122, 66), (240, 190, 108)),
         ("VOLCANO", (30, 8, 10), (110, 30, 20), (66, 24, 26), (48, 26, 28), (255, 120, 30)))

def kind_of(stage):
    """Which monster stands at a stage, and whether it is a boss (every tenth)."""
    boss = stage % 10 == 0
    return (stage // 10 - 1 if boss else (stage - 1 + (stage - 1) // 10) % len(MONSTERS)) % len(MONSTERS), boss

def max_hp(stage, difficulty):
    n = stage - 1
    hp = (20 + 6 * n + 0.25 * n * n) * FACTOR.get(difficulty, 1.0)
    return max(5, int(hp * (4 if stage % 10 == 0 else 1)))

def need_xp(level):
    return 20 * level + 10

def clean(d):
    """A saved game with every value in range."""
    def whole(k, lo, hi, default):
        v = d.get(k)
        return v if type(v) is int and lo <= v <= hi else default
    d = d if isinstance(d, dict) else {}
    book = d.get("book") if isinstance(d.get("book"), list) else []
    return dict(stage=whole("stage", 1, 99999, 1), level=whole("level", 1, 9999, 1), xp=whole("xp", 0, 10 ** 7, 0),
                keys=whole("keys", 0, 10 ** 12, 0), hp=whole("hp", 0, 10 ** 12, 0), bosses=whole("bosses", 0, 10 ** 6, 0),
                book=[(book[i] if i < len(book) and type(book[i]) is int and 0 <= book[i] < 10 ** 6 else 0)
                      for i in range(len(MONSTERS))])

# ---------------------------------------------------------------- the game
class App:
    def __init__(self, persist=True, now=time.time, options=None, saved=None):
        self.persist, self.now = persist, now
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        raw = saved if saved is not None else load_settings(clean({})) if persist else {}
        self.g = clean(raw)
        self.opt, self.opt_at = dict(OPT_DEFAULTS), -1e9
        self._opts()
        full = max_hp(self.g["stage"], self.opt["difficulty"])
        self.g["hp"] = self.g["hp"] if 0 < self.g["hp"] <= full else full
        t = now()
        self.recent, self.last_key, self.dmg, self.fall, self.up = [], t - REST_S + 20, [], -1e9, -1e9
        self.fallen, self.gain, self.book_until, self.dirty, self.saved_at = (0, False), 0, 0.0, False, t
        while not HITS.empty():
            HITS.get()
    def start(self): pass
    def stop(self):
        self.save()
    def save(self):
        if self.persist and self.dirty:
            save_settings(self.g)
        self.dirty, self.saved_at = False, self.now()
    def _opts(self):
        t = self.now()
        if t - self.opt_at >= 5 or t < self.opt_at:
            self.opt_at = t
            o = self.options()
            self.opt = dict(difficulty=o.get("difficulty") if o.get("difficulty") in FACTOR else 1,
                            sound=bool(o.get("sound")))
    def hit(self, n):
        """n key presses, one after the other."""
        t, g = self.now(), self.g
        self.last_key = t
        for _ in range(min(n, 500)):
            self.recent = [x for x in self.recent[-60:] if t - x < COMBO_WINDOW] + [t]
            crit = len(self.recent) >= COMBO_AT
            d = g["level"] * (2 if crit else 1)
            g["keys"] += 1
            g["hp"] -= d
            self.dmg = [x for x in self.dmg if t - x[0] < 1.0] + [(t, d, crit)]
            if g["hp"] <= 0:
                self.defeat(t)
        self.dirty = True
    def defeat(self, t):
        g = self.g
        kind, boss = kind_of(g["stage"])
        g["book"][kind] += 1
        g["bosses"] += boss
        self.gain = (4 + g["stage"] // 2) * (4 if boss else 1)
        g["xp"] += self.gain
        self.fallen, self.fall = (kind, boss), t
        up = False
        while g["xp"] >= need_xp(g["level"]) and g["level"] < 9999:
            g["xp"] -= need_xp(g["level"])
            g["level"] += 1
            up = True
        if up:
            self.up = t
            if self.opt["sound"]:
                beep((660, 90), (880, 90), (1320, 160))
        g["stage"] = min(99999, g["stage"] + 1)
        g["hp"] = max_hp(g["stage"], self.opt["difficulty"])
        self.dmg = []
    def on_key(self, key):
        if key == "F13":
            self.book_until = 0.0 if self.book_until > self.now() else self.now() + BOOK_S
    def snapshot(self):
        self._opts()
        n = 0
        while not HITS.empty():
            HITS.get()
            n += 1
        if n:
            self.hit(n)
        t, g = self.now(), self.g
        if self.dirty and t - self.saved_at >= SAVE_S:
            self.save()
        if t < self.book_until:
            return dict(view="book", book=tuple(g["book"]), bosses=g["bosses"], keys=g["keys"], t=int(t))
        kind, boss = kind_of(g["stage"])
        full = max_hp(g["stage"], self.opt["difficulty"])
        dmg = [x for x in self.dmg if t - x[0] < 1.0]
        idle = t - self.last_key
        s = dict(view="fight", t=int(t), stage=g["stage"], level=g["level"], keys=g["keys"], kind=kind, boss=boss,
                 hp=min(g["hp"], full), full=full, xp=round(min(1.0, g["xp"] / need_xp(g["level"])), 2),
                 dmg=sum(x[1] for x in dmg), crit=any(x[2] for x in dmg), hit=idle < 0.8, rest=idle >= REST_S,
                 up=t - self.up < UP_S, fall=None)
        if t - self.fall < FALL_S:
            s["fall"] = (self.fallen[0], self.fallen[1], int((t - self.fall) * 2), self.gain)
        return s

# ---------------------------------------------------------------- drawing
def backdrop(cv, zone, t):
    name, top, low, far, ground, edge = ZONES[zone]
    viz_vgrad(cv, (top, low), 0, GROUND)
    if name == "MEADOW":
        for i in range(3):
            x = X0 - 20 + (i * 53 + t) % 150
            y = 26 + i * 5 % 12
            for dx, dy, r in ((0, 0, 5), (6, -2, 6), (13, 0, 4)):
                cv.dot(x + dx, y + dy, r, (236, 246, 252), 0.8)
    elif name == "CAVE":
        for i in range(9):
            x = X0 + i * 14
            viz_poly(cv, [(x, 0), (x + 12, 0), (x + 6, 14 + viz_rand(i, 4) * 16)], far, 0.7)
        for i in range(8):
            cv.blend(X0 + int(viz_rand(i, 6) * 119), 30 + int(viz_rand(i, 7) * 30), (140, 240, 255),
                     0.3 + 0.6 * viz_rand(i + t, 8))
    elif name == "VOLCANO":
        for i in range(10):
            k = (viz_rand(i, 2) + t * 0.11) % 1.0
            cv.dot(X0 + viz_rand(i, 3) * 119, GROUND - k * 55, 0.9, (255, 140, 40), 1.0 - k)
    hill = [(X0 - 1, GROUND)] + [(X0 + i * 17, GROUND - 7 - viz_rand(i + zone * 9, 1) * 17) for i in range(8)]
    hill.append((X1 + 2, GROUND))
    viz_poly(cv, hill, far)
    if name == "SNOWFIELD":
        viz_snow(cv, t, 22, seed=3, area=(21, 0, 119, GROUND), ground=False)
    cv.rect(X0, GROUND, VIZ_W, H - GROUND, ground)
    cv.rect(X0, GROUND, VIZ_W, 2, edge)
    for i in range(14):
        cv.rect(X0 + int(viz_rand(i, 30) * 116), GROUND + 3 + int(viz_rand(i, 31) * 4), 3, 1, viz_mix(ground, BLACK, 0.25))

def monster(cv, kind, cx, sc, t, flash=False, dy=0, silhouette=None):
    """A monster standing on the ground (or floating), centred at cx. Returns its top."""
    name, a, b, rows = MONSTERS[kind]
    ink = dict(INK, a=a, b=b)
    if flash:                                                 # a critical hit: washed out, still recognisable
        ink = {k: viz_mix(c, (255, 255, 255), 0.55) if k not in "ke" else (120, 40, 40) for k, c in ink.items()}
    w, h = len(rows[0]) * sc, len(rows) * sc
    float_up = 7 + (t % 2) * 2 if name in ("BAT", "WISP") else 0
    y = GROUND - h - float_up + 1 + dy
    if float_up:
        cv.rrect(int(cx - w * 0.3), GROUND - 1, int(w * 0.6), 2, 1, BLACK, 0.35)
    viz_sprite(cv, rows, int(cx - w // 2), int(y), ink, sc, silhouette=silhouette)
    return int(y)

def hero(cv, x, t, swing):
    """The adventurer; swing 0 sword resting, 1 raised, 2 swung forward."""
    bob = 0 if swing else t % 2
    y = GROUND - 22 + bob
    viz_sprite(cv, HERO, x, y, HERO_INK, 2)
    hx, hy = x + 21, y + 13
    tip = {0: (hx + 6, hy - 13), 1: (hx - 2, hy - 18), 2: (hx + 19, hy + 2)}[swing]
    cv.polyline([(hx, hy), tip], 2.4, (232, 240, 255))
    cv.polyline([(hx - 2, hy - 3), (hx + 3, hy + 3)], 1.6, (250, 204, 70))
    if swing == 2:
        cv.ring(hx - 1, hy, 18.0, 1.6, (255, 255, 255), 0.2, -68.0, 0.8)

def campfire(cv, x, t):
    cv.polyline([(x - 7, GROUND - 1), (x + 7, GROUND - 4)], 2.4, (120, 76, 44))
    cv.polyline([(x - 7, GROUND - 4), (x + 7, GROUND - 1)], 2.4, (96, 60, 36))
    for i, (col, h, w) in enumerate((((255, 90, 30), 15, 6), ((255, 170, 40), 11, 4), ((255, 236, 140), 7, 2))):
        sway = viz_rand(t * 3 + i, 41) * 4 - 2
        viz_poly(cv, [(x - w, GROUND - 4), (x + sway, GROUND - 4 - h - viz_rand(t + i, 42) * 4), (x + w, GROUND - 4)], col)

def outlined(cv, text, x, y, size, color):
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
        draw_smooth(cv, text, x + dx, y + dy, size, (12, 8, 20), 0.2)
    draw_smooth(cv, text, x, y, size, color, 0.2)

def comma(n):
    return "{:,}".format(n) if n < 10 ** 6 else "%.1fM" % (n / 1e6)

def fight_view(cv, s):
    t, stage = s["t"], s["stage"]
    fall = s["fall"]
    shown_stage = stage - 1 if fall and fall[2] < 2 else stage
    zone = (max(1, shown_stage) - 1) // 10 % len(ZONES)
    backdrop(cv, zone, t)
    cx, sc = 108, 3 if s["boss"] else 2
    swing = 0 if not s["hit"] else 2 if t % 2 == 0 or s["dmg"] % 2 else 1
    if s["rest"]:
        hero(cv, 27, t, 0)
        campfire(cv, 68, t)
        top = monster(cv, s["kind"], cx, sc, 0, dy=0)
        for i in range(3):
            k = (t + i) % 3
            outlined(cv, "Z", int(cx + 9 + k * 5), int(top - 6 - k * 6), 7, (220, 230, 255))
    elif fall and fall[2] < 2:                                 # the one just beaten bursts apart
        hero(cv, 36, t, 2)
        k = fall[2] + 1
        for i in range(12):
            ang = i * math.pi / 6 + 0.3
            r = 7 * k + 5 * viz_rand(i, 51)
            cv.dot(cx + math.cos(ang) * r, 52 + math.sin(ang) * r * 0.8, 2.6 - k * 0.6, MONSTERS[fall[0]][1 + i % 2])
        if not s["up"]:                                        # the level-up banner has that place
            outlined(cv, "+%d XP" % fall[3], 88, 30 - k * 4, 9, (255, 226, 90))
    else:
        hero(cv, 36 if s["hit"] else 27, t, swing)
        shake = (2, -2)[s["dmg"] % 2] if s["hit"] else 0
        slide = 12 if fall else 0
        top = monster(cv, s["kind"], cx + shake + slide, sc, t, flash=s["hit"] and s["crit"] and t % 2 == 0)
        if s["boss"]:
            viz_sprite(cv, CROWN, cx - 7 + shake + slide, max(27, top - 7), {"y": (255, 214, 60), "r": (230, 50, 60)}, 2)
        if s["hit"] and s["dmg"]:
            x = cx - 30 - (8 if s["boss"] else 0)
            outlined(cv, "-%s" % comma(s["dmg"]), x, max(30, top - 6 - s["dmg"] % 3 * 2), 11 if s["crit"] else 9,
                     (255, 214, 60) if s["crit"] else (255, 255, 255))
    # the head-up display
    outlined(cv, "LV %d" % s["level"], L, 3, 8, (255, 226, 90))
    bar(cv, L, 14, 36, 4, s["xp"], (255, 214, 60), (30, 24, 40))
    label = ("BOSS " if s["boss"] else "") + MONSTERS[s["kind"]][0]
    w = smooth_width(label, 7, 0.2)
    outlined(cv, label, R - w, 3, 7, (255, 150, 130) if s["boss"] else LABEL)
    bar(cv, R - 46, 13, 46, 6, s["hp"] / float(s["full"]), (240, 62, 62), (44, 16, 22))
    if s["up"]:
        cv.rrect(41, 21, 78, 15, 6, (60, 40, 140))
        csmooth(cv, "LEVEL UP!", 24, 9, (255, 236, 120), 0.2)
    foot = "STAGE %d" % stage
    outlined(cv, foot, L, 74, 8, LABEL)
    right = "REST" if s["rest"] else "HP %s" % comma(s["hp"])
    outlined(cv, right, R - smooth_width(right, 8, 0.2), 74, 8, (190, 200, 230) if s["rest"] else (255, 170, 160))

def book_view(cv, s):
    """The monster book: what has been beaten, and how often; the others stay shadows."""
    viz_vgrad(cv, ((70, 46, 30), (40, 26, 18)))
    cv.rrect(X0 + 1, 12, VIZ_W - 2, 62, 4, (236, 224, 190))
    cv.rect(CX, 13, 1, 60, (180, 160, 120))
    draw_smooth(cv, "MONSTER BOOK", L, 2, 7, (255, 226, 150), 0.18)
    rsmooth(cv, "BOSS %d" % s["bosses"], R, 2, 7, (255, 150, 130), 0.18)
    for i, (name, a, b, rows) in enumerate(MONSTERS):
        cx, cy = X0 + 15 + i % 4 * 29 + (2 if i % 4 > 1 else 0), 14 + i // 4 * 30
        n = s["book"][i]
        w, h = len(rows[0]), len(rows)
        viz_sprite(cv, rows, cx - w, cy + 22 - h * 2, dict(INK, a=a, b=b), 2,
                   silhouette=None if n else (170, 154, 120))
        csmooth(cv, str(min(n, 9999)) if n else "?", cy + 23, 6, (90, 60, 40), 0.18, cx)
    csmooth(cv, "%s KEYS SO FAR" % comma(s["keys"]), 77, 7, (255, 226, 150), 0.17)

def render(s):
    cv = Canvas()
    if s["view"] == "book":
        book_view(cv, s)
    else:
        fight_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
def sample(stage=1, level=1, t=0, hp=None, dmg=0, crit=False, hit=False, rest=False, fall=None, up=False, keys=1284, xp=0.4):
    kind, boss = kind_of(stage)
    full = max_hp(stage, 1)
    return dict(view="fight", t=t, stage=stage, level=level, keys=keys, kind=kind, boss=boss,
                hp=full if hp is None else int(full * hp), full=full, xp=xp, dmg=dmg, crit=crit, hit=hit, rest=rest,
                up=up, fall=fall)

def previews():
    return [("1_fight.png", sample(4, 3, 1, 0.55, 24, False, True)),
            ("2_boss.png", sample(20, 9, 2, 0.7, 144, True, True)),
            ("3_book.png", dict(view="book", book=(14, 11, 9, 7, 6, 0, 0, 0), bosses=3, keys=18452, t=0))]

def demo():
    out = []
    for i, hp in enumerate((1.0, 0.7, 0.42, 0.16)):            # a slime goes down
        out.append(sample(1, 2, i, hp, 6 if i else 0, False, i > 0, xp=0.8))
    out.append(sample(2, 3, 4, fall=(0, False, 0, 5), up=True, xp=0.1))
    out.append(sample(2, 3, 5, fall=(0, False, 1, 5), up=True, xp=0.1))
    for i, hp in enumerate((0.8, 0.55, 0.3)):                  # the next one, typing fast
        out.append(sample(2, 3, 6 + i, hp, 30, True, True, up=i == 0, xp=0.1))
    for i, hp in enumerate((0.9, 0.62, 0.35)):                 # deeper zones
        out.append(sample(17, 9, 9 + i, hp, 90 + i, False, True))
    for i, hp in enumerate((0.8, 0.5, 0.2)):
        out.append(sample(30, 14, 12 + i, hp, 168 + i, i == 1, True))
    out += [sample(30, 14, 15, fall=(2, True, 0, 76)), sample(30, 14, 16, fall=(2, True, 1, 76))]
    out += [sample(44, 18, 17 + i, rest=True) for i in range(5)]
    out += [dict(previews()[2][1])] * 3
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    check("bosses", ([kind_of(n)[1] for n in (9, 10, 11, 20)], kind_of(10)[0], kind_of(20)[0]),
          ([False, True, False, True], 0, 1))
    check("every kind comes", sorted({kind_of(n)[0] for n in range(1, 30)}), list(range(len(MONSTERS))))
    check("sprites are square", [m[0] for m in MONSTERS if len({len(r) for r in m[3]}) != 1], [])
    check("hp grows", max_hp(1, 1) < max_hp(2, 1) < max_hp(9, 1) < max_hp(10, 1) > max_hp(11, 1), True)
    check("easy and hard", (max_hp(1, 0), max_hp(1, 2)), (10, 40))
    check("clean", clean({"stage": -3, "level": "x", "book": [1, "a"], "keys": True}),
          clean({"book": [1]}))
    clock = {"t": 1000.0}
    a = App(persist=False, now=lambda: clock["t"], saved={})
    for vk in (0x41, 0x42, 0x10, 0xA2, 0x5B, 0x70, 0x7C, 0x2D, 0xAD, 0xAE, 0xAF, 0xB3):
        watch_key(vk)
    s = a.snapshot()
    check("only typing keys count", (s["keys"], s["hp"], s["dmg"], s["hit"]), (2, 18, 2, True))
    for _ in range(18):
        clock["t"] += 1.0
        watch_key(0x20)
        s = a.snapshot()
    check("beaten", (s["stage"], s["fall"][0], a.g["book"][0], a.g["xp"]), (2, 0, 1, 4))
    for _ in range(COMBO_AT):
        watch_key(0x41)
    s = a.snapshot()
    check("fast typing is critical", s["crit"], True)
    clock["t"] += REST_S + 1
    s = a.snapshot()
    check("rest", (s["rest"], s["hit"], s["fall"]), (True, False, None))
    for _ in range(3000):
        watch_key(0x41)
    a.snapshot()
    for _ in range(20):
        a.hit(500)
    check("levels and stages", (a.g["level"] > 3, a.g["stage"] > 10, a.g["bosses"] >= 1), (True, True, True))
    a.on_key("F13")
    check("book", a.snapshot()["view"], "book")
    a.on_key("F13")
    check("back", a.snapshot()["view"], "fight")
    a.on_key("F13")
    clock["t"] += BOOK_S + 1
    check("book closes itself", a.snapshot()["view"], "fight")
    b = App(persist=False, saved=a.g)
    check("save round trip", clean(json.loads(json.dumps(b.g))), a.g)
    check("keys", sorted(KEYS), [0x7C])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    shots += [sample(n, 5, n, rest=n % 2 == 0, hit=True, dmg=10 ** 7, crit=True, keys=10 ** 9) for n in range(1, 101, 7)]
    shots += [sample(10 * n, 5, 1, hit=True, dmg=9) for n in range(1, 9)]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("typingrpg sim:", "ok" if ok else "FAILED")
    return ok
