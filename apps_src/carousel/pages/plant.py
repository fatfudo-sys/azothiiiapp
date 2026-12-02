"""ROG AZOTH II Desk Plant.

A potted plant that grows from a seed to full flower in eight stages. It grows one stage on each day you water
it. Left dry for two days it wilts, and watering then only revives it; every five dry days cost it one stage.
The days you were away are counted when the app next runs.
Keys (only these are swallowed, normal typing is untouched):
  F9 water (counts once a day)   F10 start over with a new seed (press twice within 5 seconds)
  F11 pot colour   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
WILT_DAYS, LOSE_DAYS = 2, 5    # dry days until it wilts; dry days that cost one stage (again every five days)
CONFIRM_S, RAIN_S, NOTE_S = 5, 3, 3
TOP = 7                        # the last stage

# name, stem height, leaves as (row on the stem, side -1 left / 1 right, size 0-2), what grows at the tip,
# side branches as (row, side); rows and sizes are in 2 x 2 pixel units
STAGES = (
    ("SEED", 0, (), "seed", ()),
    ("SPROUT", 2, (), "sprout", ()),
    ("SEEDLING", 5, ((2, -1, 0), (3, 1, 0)), "pair", ()),
    ("YOUNG", 9, ((2, 1, 0), (4, -1, 1), (6, 1, 1)), "pair", ()),
    ("LEAFY", 13, ((2, -1, 1), (4, 1, 2), (7, -1, 2), (10, 1, 1)), "pair", ()),
    ("BUDDING", 17, ((2, 1, 1), (4, -1, 2), (7, 1, 2), (10, -1, 1), (13, 1, 1)), "bud", ()),
    ("BLOOMING", 20, ((2, -1, 1), (4, 1, 2), (7, -1, 2), (10, 1, 2), (13, -1, 1), (16, 1, 0)), "flower", ()),
    ("FLOWERING", 23, ((2, 1, 1), (4, -1, 2), (7, 1, 2), (10, -1, 2), (19, 1, 0)), "flower", ((12, 1), (15, -1))),
)
POTS = (("CLAY", (232, 138, 92), (198, 100, 60), (146, 68, 40)), ("BLUE", (110, 170, 250), (60, 116, 214), (36, 74, 150)),
        ("CREAM", (250, 240, 214), (216, 200, 164), (160, 144, 112)), ("SUN", (255, 222, 96), (232, 176, 40), (168, 118, 20)),
        ("PLUM", (204, 136, 232), (150, 84, 190), (98, 50, 130)), ("MINT", (132, 232, 200), (64, 180, 150), (34, 118, 100)))

def clean(d, today):
    """Saved values -> a state that makes sense on the day `today` (an ordinal): ranges checked, no dates in the future.
    A plant that was never planted (planted 0) becomes a fresh seed, last watered the day before."""
    stage, pot = max(0, min(TOP, d["stage"])), d["pot"] % len(POTS)
    planted = d["planted"]
    if not 0 < planted <= today:
        return dict(stage=0 if planted <= 0 else stage, pot=pot, planted=today, watered=today - 1, seen=today)
    watered = max(planted - 1, min(today, d["watered"]))
    return dict(stage=stage, pot=pot, planted=planted, watered=watered, seen=max(watered, min(today, d["seen"])))

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist
        d = {"stage": 0, "planted": 0, "watered": 0, "seen": 0, "pot": 0}
        self.s = clean(load_settings(d) if persist else d, today().toordinal())
        self.confirm_until = self.rain_until = self.note_until = 0.0
        self.hint_until = clock() + 8
        self._catch_up()
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _catch_up(self):
        """Apply the days that passed since the plant was last looked at: one stage lost for every five dry days."""
        s, t = self.s, self.today().toordinal()
        if t > s["seen"]:
            lost = (t - s["watered"]) // LOSE_DAYS - (s["seen"] - s["watered"]) // LOSE_DAYS
            s["stage"] = max(0, s["stage"] - lost)
            s["seen"] = t
            self._save()
        elif t < s["seen"]:                                    # the PC's date was set back
            self.s = clean(s, t)
            self._save()
        return t
    def on_key(self, key):
        now, t, s = self.clock(), self._catch_up(), self.s
        if key == "F9":
            if s["watered"] == t:
                self.note_until = now + NOTE_S                 # only the first watering of a day counts
            else:
                if t - s["watered"] < WILT_DAYS and s["stage"] < TOP:
                    s["stage"] += 1                            # a wilted plant only recovers today
                s["watered"] = t
                self.rain_until = now + RAIN_S
        elif key == "F10":
            if now < self.confirm_until:
                self.s = dict(stage=0, pot=s["pot"], planted=t, watered=t - 1, seen=t)
                self.confirm_until = 0.0
            else:
                self.confirm_until = now + CONFIRM_S
        elif key == "F11":
            s["pot"] = (s["pot"] + 1) % len(POTS)
        if key != "F10":
            self.confirm_until = 0.0
        self.hint_until = now + 5
        self._save()
    def snapshot(self):
        now, t, s = self.clock(), self._catch_up(), self.s
        dry = t - s["watered"]
        wilt = dry >= WILT_DAYS and s["stage"] > 0
        if now < self.confirm_until:
            status, tone = ("NEW SEED?", "F10 = YES"), "ask"
        elif now < self.note_until:
            status, tone = ("ENOUGH", "FOR TODAY"), "ok"
        elif dry <= 0:
            status, tone = ("WATERED", "TODAY"), "ok"
        else:
            days = "%d DAYS DRY" % dry if dry < 10 else "DRY %dD" % dry
            status, tone = (("WILTING" if wilt else "THIRSTY"), days if dry >= WILT_DAYS else ""), ("bad" if wilt else "warn")
        rain = 1 + int(self.rain_until - now) % 2 if now < self.rain_until else 0
        return dict(stage=s["stage"], day=max(1, t - s["planted"] + 1), wilt=wilt, wet=dry <= 0, drops=max(0, LOSE_DAYS - dry),
                    status=status, tone=tone, pot=s["pot"], rain=rain, confirm=now < self.confirm_until,
                    hint=now < self.hint_until)

# ---- the picture. Everything of the plant is drawn in 2 x 2 pixel units from the middle of the soil upwards.
PX, SOIL_Y, TX = 48, 66, 79    # the stem's x, the top of the soil, the left edge of the text column
INK = {"g": (30, 132, 62), "G": (92, 208, 106), "s": (44, 150, 70), "p": (224, 66, 124), "P": (255, 142, 182),
       "y": (255, 214, 80), "e": (196, 160, 104)}
DRY = {"g": (128, 118, 40), "G": (206, 190, 86), "s": (116, 122, 54), "p": (150, 84, 100), "P": (208, 146, 146),
       "y": (180, 150, 70), "e": (196, 160, 104)}
# leaves pointing right, in three sizes (the left ones are mirrored; a wilted plant hangs them upside down)
LEAF = (("..ggg", ".gGGg", "gggg."), ("...gggg", "..gGGGg", ".gGGGg.", "gggg..."),
        (".....gggg", "...ggGGGg", "..gGGGGg.", ".gGGGgg..", "gggg....."))
PAIR = ("gg...gg", "gGg.gGg", ".gGgGg.", "..ggg..")
SPROUT = ("gg.gg", ".ggg.")
BUD = (".p.", "pPp", "pPp", "ggg")
FLOWER = (".pp.pp.", "pPPpPPp", "pPPyPPp", ".pyyyp.", "pPPyPPp", "pPPpPPp", ".pp.pp.")
BLOSSOM = (".p.p.", "pPyPp", ".yyy.", "pPyPp", ".p.p.")
FLOWER_DRY = ("..ggg..", ".pPPPp.", "pPPyPPp", "pP.p.Pp", "p.....p")       # hanging head down
BLOSSOM_DRY = (".g.", "pPp", "pyp", "p.p")
HOOK = ((1, 1), (1, 0), (1, -1))                               # how the top of a wilted stem bends over
DROP = ("...#...", "...#...", "..###..", "..###..", ".#####.", "#######", "#######", ".#####.")
RAIN = (((-13, 14), (-6, 30), (2, 8), (9, 24), (15, 40), (-18, 46), (5, 52), (-2, 44)),
        ((-10, 24), (-3, 12), (6, 36), (12, 12), (17, 28), (-15, 34), (0, 58), (-8, 50)))

def mirror(rows):
    return tuple(r[::-1] for r in rows)

def hook_len(height):
    return min(len(HOOK), height // 3)

def stem_path(height, wilt):
    """The stem as (x, row) steps from the soil up. The top of a wilted stem bends over to the right."""
    k = hook_len(height) if wilt else 0
    pts = [(1 if 7 <= r < 15 else 0, r) for r in range(1, height - k + 1)]
    x, y = pts[-1] if pts else (0, 0)
    for dx, dy in HOOK[len(HOOK) - k:]:
        x, y = x + dx, y + dy
        pts.append((x, y))
    return pts

def draw_plant(cv, stage, wilt, ink):
    name, height, leaves, tip, branches = STAGES[stage]
    def at(rows, bx, row_top):                                 # a sprite with its left edge at bx and its top at row_top
        cv.sprite(rows, PX + bx * 2, SOIL_Y - row_top * 2, ink, 2)
    if tip == "seed":
        cv.sprite((".ee.", "eeee"), PX - 3, SOIL_Y - 3, ink, 2)
        return
    pts = stem_path(height, wilt)
    straight = height - (hook_len(height) if wilt else 0)
    for x, row in pts:
        at(("s",), x, row)
    for row, side, size in leaves:
        if row > straight:
            continue                                           # no leaves on the bent part
        x, y = pts[row - 1]
        leaf = LEAF[size] if side > 0 else mirror(LEAF[size])
        bx = x + 1 if side > 0 else x - len(leaf[0])
        if wilt:
            at(leaf[::-1], bx, y)                              # hanging down from where it is attached
        else:
            at(leaf, bx, y + len(leaf) - 1)
    for row, side in branches:
        x, y = pts[row - 1]
        if wilt:
            at(("s",), x + side, y); at(("s",), x + side * 2, y - 1)
            at(BLOSSOM_DRY, x + side * 2 - 1, y - 2)
        else:
            for k in (1, 2, 3):
                at(("s",), x + side * k, y + k)
            at(BLOSSOM, x + side * 4 - 2, y + 7)
    x, y = pts[-1]
    if tip == "sprout":
        at(SPROUT[::-1] if wilt else SPROUT, x - 2, y + 2)
    elif tip == "pair":
        at(PAIR[::-1] if wilt else PAIR, x - 3, y if wilt else y + 4)
    elif tip == "bud":
        at(BUD[::-1] if wilt else BUD, x - 1, y - 1 if wilt else y + 4)
    elif tip == "flower":
        at(FLOWER_DRY if wilt else FLOWER, x - 3, y - 1 if wilt else y + 7)
        if wilt:
            cv.rect(PX + 20, SOIL_Y + 18, 4, 2, ink["P"])      # a petal has dropped beside the pot

def render(s):
    cv = Canvas()
    name, light, mid, dark = POTS[s["pot"]]
    # the pot: rim, body with a lighter stripe, saucer; the soil is darker when it has been watered today
    cv.rect(PX - 10, SOIL_Y, 22, 2, (58, 38, 26) if s["wet"] else (112, 82, 52))
    cv.rect(PX - 14, SOIL_Y + 2, 30, 2, light)
    cv.rect(PX - 14, SOIL_Y + 4, 30, 2, mid)
    for i, inset in enumerate((2, 2, 4, 4, 6, 6)):
        y = SOIL_Y + 6 + i * 2
        cv.rect(PX - 14 + inset, y, 30 - 2 * inset, 2, dark if i == 0 else mid)
        if i:
            cv.rect(PX - 14 + inset + 2, y, 2, 2, light)
            cv.rect(PX + 14 - inset - 2, y, 4, 2, dark)
    cv.rect(PX - 12, SOIL_Y + 18, 26, 2, dark)
    draw_plant(cv, s["stage"], s["wilt"], DRY if s["wilt"] else INK)
    if s["rain"]:
        for dx, y in RAIN[s["rain"] - 1]:
            cv.rect(PX + dx, y, 2, 4, (90, 180, 255))
    # the text column
    draw_text(cv, "DAY", TX, 9, 1, GRAY)
    num = str(min(s["day"], 99999))
    sc = 3 if len(num) <= 3 else 2
    draw_big(cv, num, R - big_width(num, sc) + 1, 1 + (3 - sc) * 5, sc, WHITE)
    draw_text(cv, STAGES[s["stage"]][0], TX, 21, 1, (150, 150, 70) if s["wilt"] else GREEN)
    for i in range(TOP + 1):                                   # one pip per stage
        cv.rect(TX + i * 7, 31, 5, 3, (GREEN if not s["wilt"] else (150, 150, 70)) if i <= s["stage"] else DIM)
    tone = {"ok": CYAN, "warn": AMBER, "bad": RED, "ask": AMBER}[s["tone"]]
    draw_text(cv, s["status"][0], TX, 39, 1, tone)
    draw_text(cv, s["status"][1], TX, 48, 1, tone if s["tone"] in ("ok", "ask") else GRAY)
    if s["hint"]:
        for i, line in enumerate(("F9 WATER", "F10 NEW", "F11 POT")):
            draw_text(cv, line, TX, 59 + i * 9, 1, GRAY)
    else:                                                      # how much water is left: one drop goes each dry day
        for i in range(LOSE_DAYS):
            cv.sprite(DROP, TX + i * 11, 64, {"#": (70, 160, 255) if i < s["drops"] else DIM})
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class FakeDate:
    def __init__(self, y=2026, m=12, d=2): self.d = datetime.date(y, m, d)
    def __call__(self): return self.d
    def step(self, days=1): self.d += datetime.timedelta(days=days)

def grown(days, pot=0, skip=0):
    """An app whose plant was watered on `days` days in a row and then left alone for `skip` days."""
    day, c = FakeDate(), FakeClock()
    a = App(day, c, persist=False)
    a.s["pot"] = pot
    for i in range(days):
        a.on_key("F9")
        if i < days - 1:
            day.step()
    day.step(skip); c.t += 60
    return a, day, c

def previews():
    one = grown(8, 0)[0].snapshot()
    a, day, c = grown(4, 1, skip=1)
    a.on_key("F9")                                             # just watered: drops are falling, the keys are shown
    two = a.snapshot()
    three = grown(6, 3, skip=3)[0].snapshot()
    return [("1_flowering.png", one), ("2_watered.png", two), ("3_wilting.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    day, c = FakeDate(), FakeClock()
    a = App(day, c, persist=False)
    s = a.snapshot()
    check("a new seed", (s["stage"], s["day"], s["status"], s["wilt"], s["hint"], s["drops"]),
          (0, 1, ("THIRSTY", ""), False, True, 4))
    a.on_key("F9")
    s = a.snapshot()
    check("watered: one stage", (s["stage"], s["status"], s["wet"], s["rain"] > 0, s["drops"]),
          (1, ("WATERED", "TODAY"), True, True, 5))
    a.on_key("F9")
    check("twice in a day counts once", (a.snapshot()["stage"], a.snapshot()["status"]), (1, ("ENOUGH", "FOR TODAY")))
    c.t += 4
    check("the note and the drops go away", (a.snapshot()["status"], a.snapshot()["rain"]), (("WATERED", "TODAY"), 0))
    for want in range(2, TOP + 1):
        day.step(); a.on_key("F9")
        check("day %d: stage %d" % (want, want), (a.snapshot()["stage"], a.snapshot()["day"]), (want, want))
    check("in full flower after eight days", (STAGES[a.s["stage"]][0], a.snapshot()["day"]), ("FLOWERING", 7))
    day.step(); a.on_key("F9"); day.step(); a.on_key("F9")
    check("the last stage stays", (a.snapshot()["stage"], a.snapshot()["day"]), (TOP, 9))
    day.step()
    s = a.snapshot()
    check("one day without water: thirsty", (s["status"], s["wilt"], s["stage"], s["drops"]), (("THIRSTY", ""), False, TOP, 4))
    day.step()
    s = a.snapshot()
    check("two days: wilting", (s["status"], s["wilt"], s["stage"]), (("WILTING", "2 DAYS DRY"), True, TOP))
    day.step(2)
    check("four days: still the same stage", (a.snapshot()["stage"], a.snapshot()["drops"]), (TOP, 1))
    day.step()
    s = a.snapshot()
    check("five days: back one stage", (s["stage"], s["status"], s["drops"]), (TOP - 1, ("WILTING", "5 DAYS DRY"), 0))
    check("looking again the same day changes nothing", a.snapshot()["stage"], TOP - 1)
    a.on_key("F9")
    s = a.snapshot()
    check("watering a wilted plant revives it without growth", (s["stage"], s["wilt"], s["status"]),
          (TOP - 1, False, ("WATERED", "TODAY")))
    day.step(); a.on_key("F9")
    check("and the next day it grows again", a.snapshot()["stage"], TOP)
    day.step(12)
    s = a.snapshot()
    check("twelve days away, applied at once: two stages", (s["stage"], s["status"]), (TOP - 2, ("WILTING", "DRY 12D")))
    b, bday, _ = grown(8)
    for _ in range(12):
        bday.step(); b.snapshot()
    check("the same as looking every day", b.snapshot()["stage"], TOP - 2)
    day.step(100)
    check("a long absence ends at the seed, never below", (a.snapshot()["stage"], a.snapshot()["wilt"]), (0, False))
    check("a dry seed is only thirsty", a.snapshot()["status"][0], "THIRSTY")
    a.on_key("F9")
    check("after so long the first watering only wets the soil", a.snapshot()["stage"], 0)
    day.step(); a.on_key("F9")
    check("then it grows", a.snapshot()["stage"], 1)
    # starting over
    a, day, c = grown(4)
    a.on_key("F10")
    s = a.snapshot()
    check("F10 asks first", (s["confirm"], s["status"], s["stage"]), (True, ("NEW SEED?", "F10 = YES"), 4))
    c.t += CONFIRM_S + 0.5
    check("the question times out", (a.snapshot()["confirm"], a.snapshot()["stage"]), (False, 4))
    a.on_key("F10"); c.t += 2; a.on_key("F11")
    check("another key withdraws it", (a.snapshot()["confirm"], a.s["pot"]), (False, 1))
    a.on_key("F10")
    check("so the next F10 asks again", (a.snapshot()["confirm"], a.snapshot()["stage"]), (True, 4))
    c.t += CONFIRM_S - 1; a.on_key("F10")
    s = a.snapshot()
    check("a second F10 in time plants a new seed", (s["confirm"], s["stage"], s["day"], s["status"], s["pot"]),
          (False, 0, 1, ("THIRSTY", ""), 1))
    for i in range(len(POTS)):
        a.on_key("F11")
    check("F11 goes round the pot colours", a.s["pot"], 1)
    # dates
    a, day, c = grown(3)
    day.d = datetime.date(2026, 11, 1)
    s = a.snapshot()
    check("the date set back before planting: day 1 again, the plant is kept", (s["day"], s["stage"], s["status"][0]),
          (1, 3, "THIRSTY"))
    t = datetime.date(2026, 12, 2).toordinal()
    check("saved values are checked", [clean(d, t) for d in (
        dict(stage=99, planted=t - 5, watered=t + 40, seen=t + 3, pot=-1),
        dict(stage=3, planted=t + 9, watered=0, seen=0, pot=2),
        dict(stage=5, planted=0, watered=0, seen=0, pot=7),
        dict(stage=2, planted=t - 9, watered=t - 30, seen=t - 20, pot=0))],
        [dict(stage=TOP, pot=len(POTS) - 1, planted=t - 5, watered=t, seen=t),
         dict(stage=3, pot=2, planted=t, watered=t - 1, seen=t),
         dict(stage=0, pot=1, planted=t, watered=t - 1, seen=t),
         dict(stage=2, pot=0, planted=t - 9, watered=t - 10, seen=t - 10)])
    check("stage names fit the text column", [n[0] for n in STAGES if len(n[0]) > 9], [])
    for stage in range(TOP + 1):                               # every stage, fresh and wilted, stays left of the text
        for wilt in (False, True):
            for rain in (0, 1, 2):
                cv = render(dict(a.snapshot(), stage=stage, wilt=wilt, rain=rain, status=("", ""), day=1, hint=True))
                cols = [x for x in range(W) for y in range(H - 28) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                if min(cols) < X0 or [x for x in cols if TX - 2 <= x < TX] or max(cols) > X1:
                    check("stage %d wilt %s keeps to its side" % (stage, wilt), (min(cols), max(cols)), "inside")
    c.t += 1
    for _, sn in previews() + [("", a.snapshot()), ("", s), ("", dict(s, day=123456, tone="bad", confirm=True))]:
        render(sn)
    print("plant sim:", "ok" if ok else "FAILED")
    return ok
