"""ROG AZOTH II Handheld LCD Clock.

A clock dressed up as a 1980s handheld LCD game: fixed black shapes that light up on a grey-green panel. A little frog
hops across four lily pads after a firefly while the time ticks above. It is only there to watch; there is no game.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS next shell colour    INS+Esc quit
Data: none, only the PC's clock.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
QUIT_KEY = False
KEYS = {0x7C: "F13"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"h24": False}
PADS = (49, 70, 91, 112)
CYCLE = 8                                                      # seconds from one firefly to the next
# shell, its highlight, its lettering, the buttons
SHELLS = (((232, 176, 34), (255, 214, 96), (74, 44, 8), (214, 52, 40)),
          ((178, 34, 44), (222, 80, 84), (255, 226, 190), (240, 188, 40)),
          ((66, 88, 116), (108, 134, 166), (222, 232, 244), (240, 96, 60)),
          ((134, 204, 182), (190, 234, 218), (24, 70, 60), (236, 84, 124)))
GLASS, INK_C, GHOST = (164, 178, 146), (22, 28, 18), (149, 163, 132)
VIZ_LCD["pond"] = (GLASS, INK_C, GHOST)

SIT = ("..XXX.....XXX..",
       ".XX.XX...XX.XX.",
       ".XX.XXXXXXX.XX.",
       "..XXXXXXXXXXX..",
       ".XXXXXXXXXXXXX.",
       ".XX.........XX.",
       ".XXXXXXXXXXXXX.",
       "..XXXXXXXXXXX..",
       "XXX.XXXXXXX.XXX",
       "XXX.XXXXXXX.XXX",
       "XXXXXX...XXXXXX")
FULL = SIT[:4] + ("XXXXXXXXXXXXXXX", "XXXXX.....XXXXX", "XXXXXXXXXXXXXXX", "XXXXXXXXXXXXXXX", "XXXXXXXXXXXXXXX",
                  ".XXXXXXXXXXXXX.", "XXXXXX...XXXXXX")
HOP = ("..XXX.....XXX..",
       ".XX.XX...XX.XX.",
       "..XXXXXXXXXXX..",
       ".XX.........XX.",
       "..XXXXXXXXXXX..",
       "X..XXXXXXXXX..X",
       "XXXXXXXXXXXXXXX",
       ".XX.XXXXXXX.XX.",
       "....XXX.XXX....",
       "...XX.....XX...",
       "..XXX.....XXX..")
FLY = ("XXX.....XXX",                                            # two wings, a head, a lantern of a tail
       "XXXX...XXXX",
       ".XXXX.XXXX.",
       "....XXX....",
       "...XXXXX...",
       "...X...X...",
       "...XXXXX...",
       "....XXX....")

ORDER = (0, 2, 3, 1, 3, 0, 2, 1, 0, 3, 2, 0, 1, 3, 1, 2)      # where the fireflies turn up, no pad twice in a row

def fly_pad(k):
    return ORDER[k % len(ORDER)]

def scene(t):
    """What is lit at second t: {"sit"/"full": pad} or {"hop": gap 0..2}, "fly": pad, "tongue": bool, "splash": pad."""
    k, i = t // CYCLE, t % CYCLE
    start, goal = fly_pad(k - 1), fly_pad(k)
    far, step = abs(goal - start), 1 if goal > start else -1
    out = {"fly": goal, "tongue": False}
    if i < 2 * far:                                            # one hop: in the air, then down on the next pad
        at = start + step * (i // 2)
        if i % 2 == 0:
            out["hop"] = min(at, at + step)
        else:
            out["sit"], out["splash"] = at + step, at + step
    elif i == 2 * far:
        out["sit"] = goal
    elif i == 2 * far + 1:
        out["sit"], out["tongue"] = goal, True
    else:
        out["full" if i == 2 * far + 2 else "sit"], out["fly"] = goal, None
    return out

class App:
    def __init__(self, now=datetime.datetime.now, clock=time.monotonic, persist=True):
        self.now, self.clock, self.persist = now, clock, persist
        saved = load_settings({"shell": 0}) if persist else {"shell": 0}
        self.shell = saved["shell"] % len(SHELLS)
        self.opt, self.read_at = dict(DEFAULTS), None
    def start(self):
        pass
    def stop(self):
        pass
    def on_key(self, key):
        if key == "F13":
            self.shell = (self.shell + 1) % len(SHELLS)
            if self.persist:
                save_settings({"shell": self.shell})
    def snapshot(self):
        if self.persist and (self.read_at is None or self.clock() - self.read_at >= 3.0):
            self.opt, self.read_at = load_options(DEFAULTS), self.clock()
        n = self.now()
        return {"h": n.hour, "m": n.minute, "s": n.second, "wd": ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")[n.weekday()],
                "shell": self.shell, "h24": bool(self.opt["h24"])}

# ---------------------------------------------------------------- drawing
def lcd_shape(cv, rows, x, y, lit):
    """A segment of the panel: always faintly visible, black when lit."""
    if lit:                                                    # a lit segment casts a small shadow onto the back
        cv.sprite(rows, x + 1, y + 1, {"X": (132, 146, 116)})
    cv.sprite(rows, x, y, {"X": INK_C if lit else GHOST})

def draw_scene(cv, sc):
    for p, x in enumerate(PADS):                               # printed lily pads and water
        cv.rrect(x - 9, 61, 18, 6, 3.0, (96, 126, 76))
        viz_poly(cv, [(x + 2, 64), (x + 10, 60), (x + 10, 67)], GLASS)
    for x in range(40, 119, 8):
        cv.polyline([(x, 68.5), (x + 2, 67.5), (x + 4, 68.5)], 1.0, (78, 112, 108))
    for p, x in enumerate(PADS):
        lcd_shape(cv, SIT, x - 7, 50, sc.get("sit") == p)
        if sc.get("full") == p:
            lcd_shape(cv, FULL, x - 7, 50, True)
        lcd_shape(cv, FLY, x - 5, 28, sc["fly"] == p)
        lit = sc["tongue"] and sc.get("sit") == p
        for y in range(37, 50, 4):                             # the tongue, in three pieces
            cv.rect(x - 1, y, 2, 3, INK_C if lit else GHOST)
        lit = sc.get("splash") == p
        for dx, dy in ((-10, 57), (-12, 53), (9, 57), (11, 53)):
            cv.rect(x + dx, dy, 2, 3, INK_C if lit else GHOST)
    for g in range(3):
        lcd_shape(cv, HOP, (PADS[g] + PADS[g + 1]) // 2 - 7, 35, sc.get("hop") == g)

def render(s):
    body, hi, letters, button = SHELLS[s["shell"]]
    cv = Canvas()
    cv.rrect(X0, 0, VIZ_W, H, 13, body)
    cv.rrect(30, 1, 101, 2, 1, hi)
    cv.rrect(35, 3, 91, 72, 6, (34, 34, 38))                   # the dark frame round the glass
    cv.rrect(38, 6, 85, 66, 3, GLASS)
    for x, arrow in ((28, -1), (132, 1)):                      # the two round buttons
        cv.dot(x, 60, 6.0, (0, 0, 0), 0.35)
        cv.dot(x, 58.5, 5.8, button)
        cv.dot(x - 1.5, 56.5, 1.8, (255, 255, 255), 0.45)
        viz_poly(cv, [(x + 3 * arrow, 44), (x - 2 * arrow, 40), (x - 2 * arrow, 48)], letters)
    for y in (12, 16, 20):                                     # a speaker grille
        for x in (25, 29, 133, 137):
            cv.dot(x - 1, y, 1.1, (0, 0, 0), 0.45)
    csmooth(cv, "FIREFLY POND", 77, 7, letters, 0.19)
    h = s["h"] if s["h24"] else (s["h"] % 12 or 12)
    text = "%2d:%02d" % (h, s["m"]) if not s["h24"] else "%02d:%02d" % (h, s["m"])
    viz_lcd(cv, text, 77 - viz_lcd_width(text, 16) // 2, 9, 16, "pond", blink=s["s"] % 2 == 1)
    if not s["h24"]:
        for word, y, pm in (("AM", 9, False), ("PM", 18, True)):
            draw_text(cv, word, 41, y, 1, INK_C if (s["h"] >= 12) == pm else GHOST)
    rtext(cv, s["wd"], 120, 9, 1, INK_C)
    rtext(cv, "%02d" % s["s"], 120, 18, 1, INK_C)
    draw_scene(cv, scene(s["h"] * 3600 + s["m"] * 60 + s["s"]))
    return cv

def sample(h, m, s, shell=0, h24=False, wd="WED"):
    return {"h": h, "m": m, "s": s, "wd": wd, "shell": shell, "h24": h24}

def moment(h, m, want, shell=0, h24=False):
    """A sample at the first second of that minute whose scene passes `want`."""
    for s in range(60):
        if want(scene(h * 3600 + m * 60 + s)):
            return sample(h, m, s, shell, h24)
    return sample(h, m, 0, shell, h24)

def previews():
    return [("1_hop.png", moment(10, 8, lambda c: "hop" in c)), ("2_catch.png", moment(15, 42, lambda c: c["tongue"], 1)),
            ("3_slate.png", moment(21, 30, lambda c: "splash" in c, 2, True))]

def demo():
    """Sixteen seconds in the pond, the shell changing colour half way."""
    return [sample(12, 59, 48 + i, 0 if i < 8 else 3) if i < 12 else sample(13, 0, i - 12, 3) for i in range(16)]

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    pads = [fly_pad(k) for k in range(-1, 3000)]
    check("pads in range", set(pads), {0, 1, 2, 3})
    check("never twice in a row", any(a == b for a, b in zip(pads, pads[1:])), False)
    before, caught = None, 0
    for t in range(CYCLE * 400):
        c = scene(t)
        check("one frog", sum(k in c for k in ("sit", "full", "hop")), 1)
        caught += c["tongue"]
        at = c.get("sit", c.get("full"))
        if c["tongue"]:
            check("tongue under the firefly", at, c["fly"])
        if before is not None and at is not None and before.get("hop") is None:
            check("no jumps without a hop", before.get("sit", before.get("full")), at)
        if before is not None and "hop" in before:
            check("lands next to the hop", at in (before["hop"], before["hop"] + 1), True)
        before = c
    check("a firefly every cycle", caught, 400)
    a = App(now=lambda: datetime.datetime(2026, 3, 11, 14, 5, 9), persist=False)
    check("time", a.snapshot(), sample(14, 5, 9))
    for want in (1, 2, 3, 0):
        a.on_key("F13")
        check("shell", a.snapshot()["shell"], want)
    for s in [p[1] for p in previews()] + demo() + [sample(0, 0, 0), sample(23, 59, 59, 3, True)]:
        px = render(s).px
        check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                          for k in range(3)), False)
    check("keys", KEYS, {0x7C: "F13"})
    check("quit key", QUIT_KEY, False)
    print("retrolcd sim:", "ok" if ok else "FAILED")
    return ok
