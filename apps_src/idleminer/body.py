"""ROG AZOTH II Idle Miner -- dig ore, buy drills, and let the mine work while you do something else.

A gentle idle game: tap INS to swing the pick, spend the ore on better picks and on machines that dig by
themselves, and watch the counter grow. The mine keeps working while the app is closed (up to 8 hours).
Keys: hold INS (only INS chords are swallowed, so typing elsewhere is never blocked):
  INS or INS+SPACE mine   INS+RIGHT next upgrade   INS+ENTER buy the upgrade shown   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 next upgrade   F10 mine   F11 buy   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F10", "INS+SPACE": "F10", "INS+RIGHT": "F9", "INS+ENTER": "F11", "INS+BACKSPACE": None}
AWAY_CAP = 8 * 3600                                   # offline earnings stop after this many seconds

# (name, first price, ore per second each; the pick adds ore per hit instead)
UPGRADES = (
    ("PICK", 15, 0.0),
    ("DRILL", 25, 0.2),
    ("CART", 120, 1.0),
    ("MINER", 600, 5.0),
    ("DIGGER", 3000, 25.0),
    ("ROBOT", 15000, 120.0),
    ("SHAFT", 80000, 600.0),
)
GROWTH = (1.6, 1.15, 1.15, 1.15, 1.15, 1.15, 1.15)     # each one bought makes the next dearer

def compact(n):
    """1234 -> 1.2K, 56789000 -> 56.8M; whole numbers below 1000."""
    n = max(0.0, float(n))
    for div, suffix in ((1e15, "Q"), (1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            v = n / div
            return ("%.1f" % v if v < 100 else "%d" % v) + suffix
    return "%d" % n

def rate_text(r):
    return ("%.1f" % r if r < 10 else compact(r)) + "/S"

def price(k, owned):
    return int(UPGRADES[k][1] * GROWTH[k] ** owned)

def rate(owned):
    return sum(c * UPGRADES[k][2] for k, c in enumerate(owned))

def per_hit(owned):
    return 1 + owned[0]

def away_gain(owned, saved_at, now):
    """Ore earned while the app was closed: the machines run for at most AWAY_CAP seconds; a clock that went
    backwards earns nothing."""
    if saved_at <= 0:
        return 0.0, 0
    dt = max(0.0, min(float(AWAY_CAP), now - saved_at))
    return rate(owned) * dt, int(dt)

class App:
    def __init__(self, now=time.time, persist=True, state=None):
        self.now, self.persist = now, persist
        d = {"ore": 0.0, "total": 0.0, "owned": [0] * len(UPGRADES), "ts": 0.0, "hits": 0}
        self.s = dict(d, **state) if state else load_settings(d) if persist else d
        if len(self.s["owned"]) != len(UPGRADES) or not all(isinstance(v, int) and v >= 0 for v in self.s["owned"]):
            self.s["owned"] = [0] * len(UPGRADES)
        for k in ("ore", "total", "ts"):
            if isinstance(self.s[k], int):
                self.s[k] = float(self.s[k])
            if self.s[k] != self.s[k] or self.s[k] < 0:                # NaN or negative from a damaged file
                self.s[k] = 0.0
        t = self.now()
        gain, secs = away_gain(self.s["owned"], self.s["ts"], t)
        self.s["ore"] += gain
        self.s["total"] += gain
        self.away = (gain, secs)
        self.msg, self.msg_until = ("AWAY +" + compact(gain), t + 12) if gain >= 1 else ("", 0)
        self.sel, self.last, self.saved, self.hit_until = 0, t, t, 0
        self.hint_until = t + 6
        self.s["ts"] = t

    def start(self): pass

    def stop(self):
        self._tick()
        self._save()

    def _save(self):
        self.s["ts"] = self.now()
        self.saved = self.s["ts"]
        if self.persist:
            save_settings(self.s)

    def _tick(self):
        t = self.now()
        dt = max(0.0, t - self.last)
        self.last = t
        gain = rate(self.s["owned"]) * dt
        self.s["ore"] += gain
        self.s["total"] += gain
        if t - self.saved > 30:
            self._save()

    def _say(self, text):
        self.msg, self.msg_until = text, self.now() + 4

    def on_key(self, key):
        self._tick()
        self.hint_until = self.now() + 6
        if key == "F9":
            self.sel = (self.sel + 1) % len(UPGRADES)
        elif key == "F10":
            n = per_hit(self.s["owned"])
            self.s["ore"] += n
            self.s["total"] += n
            self.s["hits"] += 1
            self.hit_until = self.now() + 1.2
        elif key == "F11":
            cost = price(self.sel, self.s["owned"][self.sel])
            if self.s["ore"] >= cost:
                self.s["ore"] -= cost
                self.s["owned"][self.sel] += 1
                self._say("GOT " + UPGRADES[self.sel][0])
                self._save()
            else:
                self._say("NEED " + compact(cost - self.s["ore"]) + " MORE")

    def snapshot(self):
        self._tick()
        t = self.now()
        owned = self.s["owned"]
        cost = price(self.sel, owned[self.sel])
        return dict(ore=compact(self.s["ore"]), rate=rate_text(rate(owned)), hit=per_hit(owned), sel=self.sel,
                    owned=list(owned), cost=compact(cost), can=self.s["ore"] >= cost,
                    msg=self.msg if t < self.msg_until else "", hint=t < self.hint_until,
                    swing=t < self.hit_until, frame=int(t) % 2 if rate(owned) > 0 else 0)

ACC = SYS_YELLOW
GOLD = (255, 200, 40)

def draw_scene(cv, s):
    """A rock with gold in it, a pick that swings when you mine and a cart once you own one."""
    cx, cy = 120, 30
    cv.dot(cx - 5, cy + 4, 9, GRAY4)
    cv.dot(cx + 6, cy + 6, 7, GRAY3)
    cv.dot(cx - 1, cy - 2, 7, GRAY3)
    for gx, gy in ((cx - 5, cy + 1), (cx + 4, cy + 6), (cx - 1, cy - 4), (cx - 9, cy + 8)):
        cv.dot(gx, gy, 1.5, GOLD)
    if s["swing"]:                                     # the pick strikes the rock: sparks fly
        handle, head = [(cx - 22, cy + 2), (cx - 9, cy - 4)], [(cx - 12, cy - 10), (cx - 8, cy - 4), (cx - 4, cy + 1)]
        for dx, dy in ((-4, -6), (2, -9), (-8, -2)):
            cv.polyline([(cx - 7 + dx * 0.3, cy - 4 + dy * 0.3), (cx - 7 + dx, cy - 4 + dy)], 1.0, GOLD)
    else:
        handle, head = [(cx - 24, cy + 4), (cx - 18, cy - 9)], [(cx - 25, cy - 9), (cx - 18, cy - 10), (cx - 12, cy - 7)]
    cv.polyline(handle, 1.6, (176, 120, 70))
    cv.polyline(head, 1.8, LABEL2)
    machines = sum(s["owned"][1:])
    if machines:                                       # a cart rolls along the track below the rock
        x = 104 + (4 if s["frame"] else 0)
        cv.rrect(L + 78, 43, 39, 1, 0.5, GRAY4)
        cv.rrect(x, 37, 11, 5, 1.5, SYS_ORANGE)
        cv.dot(x + 2.5, 42.5, 1.4, GRAY1)
        cv.dot(x + 8.5, 42.5, 1.4, GRAY1)
        cv.dot(x + 5, 36, 1.6, GOLD)

def render(s):
    cv = Canvas()
    header(cv, "IDLE MINER", ACC, "+" + s["rate"])
    ore = s["ore"]
    draw_smooth(cv, ore, L, 15, fit_size(ore, 70, (20, 18, 16, 14), 0.17), LABEL, 0.17)
    draw_smooth(cv, "ORE  +%s A HIT" % compact(s["hit"]), L, 38, 7, LABEL2, 0.15)
    draw_scene(cv, s)
    name, _, each = UPGRADES[s["sel"]]
    cv.rrect(L, 48, R - L + 1, 26, 5, GRAY6)
    draw_smooth(cv, name, L + 5, 52, 8, ACC, 0.17)
    draw_smooth(cv, "X%d" % s["owned"][s["sel"]], L + 9 + smooth_width(name, 8, 0.17), 53, 7, LABEL2, 0.15)
    draw_smooth(cv, "+1 A HIT" if not each else "+" + rate_text(each) + " EACH", L + 5, 64, 7, GRAY1, 0.15)
    rsmooth(cv, s["cost"], R - 5, 51, 9, SYS_GREEN if s["can"] else GRAY2, 0.17)
    for k in range(len(UPGRADES)):                     # which of the upgrades is shown
        cv.dot(R - 5 - (len(UPGRADES) - 1 - k) * 5, 67, 1.5, ACC if k == s["sel"] else GRAY4)
    if s["msg"]:
        footer(cv, s["msg"], SYS_GREEN if s["msg"].startswith(("GOT", "AWAY")) else SYS_ORANGE)
    elif s["hint"]:
        footer(cv, "INS+> NEXT  INS+3 BUY")
    else:
        footer(cv, "INS TO MINE", GRAY2)
    return cv

def previews():
    t = [1.0e6]
    a = App(now=lambda: t[0], persist=False)
    for _ in range(12):
        a.on_key("F10")
    a.on_key("F9")
    t[0] += 0.5
    one = a.snapshot()
    b = App(now=lambda: t[0], persist=False, state=dict(ore=1234.0, owned=[3, 12, 5, 1, 0, 0, 0], ts=t[0] - 3 * 3600))
    b.sel, b.hint_until = 2, 0
    two = b.snapshot()
    c = App(now=lambda: t[0], persist=False)
    c.s.update(ore=8.43e6, owned=[14, 40, 31, 22, 15, 9, 3])
    c.sel, c.hint_until = 6, 0
    c.on_key("F11")
    c.on_key("F10")
    c.hint_until = 0
    return [("1_mining.png", one), ("2_away.png", two), ("3_tycoon.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("compact numbers", [compact(v) for v in (0, 999, 1000, 1250, 99949, 123456, 4.56e6, 7.8e9, 1.2e13, -5)],
          ["0", "999", "1.0K", "1.2K", "99.9K", "123K", "4.6M", "7.8B", "12.0T", "0"])
    check("rate text", (rate_text(0.2), rate_text(12.5), rate_text(1500)), ("0.2/S", "12/S", "1.5K/S"))
    check("prices grow", [price(1, n) for n in range(4)], [25, 28, 33, 38])
    owned = [2, 10, 3, 1, 0, 0, 0]
    check("rate", rate(owned), 10 * 0.2 + 3 + 5)
    check("ore per hit", per_hit(owned), 3)
    check("offline earnings", away_gain(owned, 1000.0, 1000.0 + 600), (6000.0, 600))
    check("offline earnings stop after 8 h", away_gain(owned, 1000.0, 1000.0 + 30 * 3600), (10 * 8 * 3600.0, 8 * 3600))
    check("a clock that went back earns nothing", away_gain(owned, 5000.0, 4000.0), (0.0, 0))
    check("never saved earns nothing", away_gain(owned, 0.0, 4000.0), (0.0, 0))
    t = [50000.0]
    a = App(now=lambda: t[0], persist=False)
    check("a fresh mine", (a.s["ore"], a.away, a.msg), (0.0, (0.0, 0), ""))
    for _ in range(14):
        a.on_key("F10")
    check("mining", (a.s["ore"], a.snapshot()["swing"]), (14.0, True))
    a.on_key("F11")
    check("too poor to buy", (a.s["owned"][0], a.msg), (0, "NEED 1 MORE"))
    a.on_key("F10"); a.on_key("F11")
    check("buy a better pick", (a.s["ore"], a.s["owned"][0], per_hit(a.s["owned"]), a.msg), (0.0, 1, 2, "GOT PICK"))
    for _ in range(13):
        a.on_key("F10")
    a.on_key("F9"); a.on_key("F11")
    check("buy a drill", (a.s["owned"][1], a.s["ore"]), (1, 1.0))
    t[0] += 100
    check("the drill digs by itself", (round(a.s["ore"] + 0.0, 1), a.snapshot()["ore"]), (1.0, "21"))
    for _ in range(len(UPGRADES)):
        a.on_key("F9")
    check("F9 wraps", a.sel, 1)
    a.stop()
    saved = dict(a.s, owned=list(a.s["owned"]))
    t[0] += 3600
    b = App(now=lambda: t[0], persist=False, state=saved)
    check("an hour away with one drill", (round(b.away[0]), b.away[1], round(b.s["ore"]), b.msg), (720, 3600, 741, "AWAY +720"))
    t[0] += 30 * 3600
    b.stop()
    b2 = App(now=lambda: t[0] + 30 * 3600, persist=False, state=dict(b.s, owned=list(b.s["owned"])))
    check("capped at 8 hours", b2.away, (0.2 * 8 * 3600, 8 * 3600))
    c = App(now=lambda: t[0], persist=False, state=dict(ore=float("nan"), owned=[1, 2], ts=-5))
    check("a damaged save is repaired", (c.s["ore"], c.s["owned"], c.away), (0.0, [0] * len(UPGRADES), (0.0, 0)))
    check("snapshot is plain and stable", a.snapshot() == a.snapshot(), True)
    for _, sn in previews():
        render(sn)
    render(App(now=lambda: 0.0, persist=False).snapshot())
    print("idleminer sim:", "ok" if ok else "FAILED")
    return ok
