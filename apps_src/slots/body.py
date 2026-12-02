"""ROG AZOTH II Lucky Slots -- a classic three-reel slot machine played with virtual coins.

Tap INS to spin: the bet comes off your coins, the reels stop one after another and the middle row pays from the
pay table (three of a kind, or cherries anywhere on the line). Three sevens is the jackpot. The machine returns
about 95 coins of every 100 bet in the long run. Coins are virtual and saved; when they run out a free 100 comes
after a one-minute break (or at once with INS+BACKSPACE twice). For fun only: no real money, nothing to buy.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS spin   INS+UP / INS+RIGHT next bet   INS+DOWN previous bet   INS+ENTER auto-spin 10 (again: stop)
  INS+LEFT pay table / stats   INS+BACKSPACE twice: free coins when broke   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 spin   F10 auto-spin   F11 next bet   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
# F13-F15: keys the keyboard does not have, so they are reached only with INS chords
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+SPACE": "F9", "INS+ENTER": "F10", "INS+UP": "F11", "INS+RIGHT": "F11",
            "INS+DOWN": "F13", "INS+LEFT": "F14", "INS+BACKSPACE": "F15"}
BETS = (1, 2, 5, 10)
START, REFILL, COOLDOWN = 100, 100, 60
AUTO_SPINS = 10
STEP = 0.55                        # one frame on the keyboard screen
STOPS = (2, 3, 4)                  # the step at which each reel stops
FLASH = 4                          # steps a win flashes after the last reel stops
CELEB = 8                          # steps of jackpot celebration
AUTO_GAP = 2                       # steps between the last reel stopping and the next auto-spin
BIG = 20                           # a win of at least this many bets is a big win (auto-spin stops)

# symbols: id -> name on the pay table
NAMES = {"CH": "CHERRY", "LE": "LEMON", "BE": "BELL", "CL": "CLOVER", "BA": "BAR", "ST": "STAR", "SE": "SEVEN"}
# each reel strip as a weighted list (symbol, how many stops of the strip show it)
WEIGHTS = (("CH", 6), ("LE", 7), ("BE", 6), ("CL", 6), ("BA", 4), ("ST", 3), ("SE", 2))
PAY3 = {"SE": 100, "ST": 50, "BA": 25, "BE": 15, "CL": 10, "CH": 10, "LE": 8}    # three of a kind, times the bet
CHERRY_PAY = {1: 1, 2: 3}                                                         # cherries anywhere on the line

def build_strip(weights, shift):
    """The weighted list laid out as a reel: each symbol spread evenly round the strip, so neighbours vary.
    `shift` turns the reels differently so they do not all look alike."""
    n = sum(w for _, w in weights)
    marks = []
    for k, (sym, w) in enumerate(weights):
        for j in range(w):
            marks.append((((j + 0.5) / w + k * 0.071 + shift) % 1.0, k, sym))
    marks.sort()
    strip = [m[2] for m in marks]
    return strip if len(strip) == n else []

STRIPS = tuple(tuple(build_strip(WEIGHTS, sh)) for sh in (0.0, 0.33, 0.61))

def payout(line):
    """(times the bet, kind) for the three symbols on the pay line."""
    a, b, c = line
    if a == b == c:
        return PAY3[a], ("JACKPOT" if a == "SE" else "THREE")
    n = sum(1 for x in line if x == "CH")
    return CHERRY_PAY.get(n, 0), ("CHERRY" if n else "")

def exact_return():
    """The long-run return of one coin bet, worked out over every stop of every reel."""
    total, sizes = 0, [len(s) for s in STRIPS]
    for a in STRIPS[0]:
        for b in STRIPS[1]:
            for c in STRIPS[2]:
                total += payout((a, b, c))[0]
    return total / float(sizes[0] * sizes[1] * sizes[2])

def window(stops):
    """For each reel: (above, centre, below) symbols around its stop."""
    out = []
    for strip, i in zip(STRIPS, stops):
        n = len(strip)
        out.append((strip[(i - 1) % n], strip[i % n], strip[(i + 1) % n]))
    return out

def mmss(sec):
    sec = max(0, int(sec + 0.999))
    return "%d:%02d" % (sec // 60, sec % 60)

class App:
    def __init__(self, now=time.time, rng=None, persist=True, load=None, save=None):
        self.now, self.rng, self.persist = now, rng or random.Random(), persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"bank": START, "bet": BETS[0], "spins": 0, "best": 0, "jackpots": 0, "bet_total": 0, "won_total": 0,
             "refills": 0, "broke_at": 0.0}
        self.s = self._load(d) if persist else dict(d)
        for k, v in d.items():
            if isinstance(v, float) and isinstance(self.s[k], int):
                self.s[k] = float(self.s[k])
            if not self.s[k] >= 0:                         # negative or NaN from a damaged file
                self.s[k] = v
        if self.s["bet"] not in BETS:
            self.s["bet"] = BETS[0]
        t = self.now()
        self.stops = [self.rng.randrange(len(s)) for s in STRIPS]
        self.cur = None                                    # the spin on show: t0, stops, win, bet, kind, shown bank
        self.auto, self.page, self.force = 0, 0, None
        self.arm_until, self.msg, self.msg_until = 0.0, "", 0.0
        self.hint_until = t + 6
        if self.s["bank"] < 1 and self.s["broke_at"] <= 0:
            self.s["broke_at"] = t

    def start(self): pass
    def stop(self):
        self.store()
    def store(self):
        if self.persist:
            self._save(self.s)

    # ---- the spin
    def step(self):
        """Steps since the spin on show started (large when there is none)."""
        return 999 if self.cur is None else max(0, int((self.now() - self.cur["t0"]) / STEP + 1e-6))
    def busy(self):
        return self.step() < STOPS[-1]
    def bet_now(self):
        """The bet the next spin takes: the chosen one, or the largest that the coins still cover."""
        fit = [b for b in BETS if b <= self.s["bank"]]
        return min(self.s["bet"], fit[-1]) if fit else 0
    def spin(self):
        bet = self.bet_now()
        if self.busy() or bet <= 0:
            return False
        t = self.now()
        stops = self.force or [self.rng.randrange(len(s)) for s in STRIPS]
        self.force = None
        mult, kind = payout([w[1] for w in window(stops)])
        win = mult * bet
        if kind != "JACKPOT" and mult >= BIG:
            kind = "BIG"
        shown = self.s["bank"] - bet                       # the coins on show until the last reel stops
        self.s["bank"] += win - bet
        self.s["spins"] += 1
        self.s["bet_total"] += bet
        self.s["won_total"] += win
        self.s["best"] = max(self.s["best"], win)
        self.s["jackpots"] += kind == "JACKPOT"
        if self.s["bank"] < 1:
            self.s["broke_at"] = t + STOPS[-1] * STEP      # the break starts once the reels have stopped
        self.stops = list(stops)
        self.cur = dict(t0=t, win=win, bet=bet, kind=kind, shown=shown, mult=mult)
        if kind in ("BIG", "JACKPOT"):
            self.auto = 0                                  # a big win ends auto-spin (it shows once the reels stop)
        self.store()
        beep((660, 40))
        return True

    def refill(self):
        self.s["bank"] += REFILL
        self.s["refills"] += 1
        self.s["broke_at"] = 0.0
        self.arm_until = 0.0
        self.say("+%d FREE COINS" % REFILL)
        self.store()

    def say(self, text, secs=4):
        self.msg, self.msg_until = text, self.now() + secs

    def broke(self):
        return self.s["bank"] < 1 and not self.busy()

    def tick(self):
        """Time-driven things: auto-spin, the free coins after the break, the win sound."""
        t, st = self.now(), self.step()
        cur = self.cur
        if cur is not None and st >= STOPS[-1] and not cur.get("told"):
            cur["told"] = True
            if cur["kind"] == "JACKPOT":
                beep((784, 120), (988, 120), (1175, 120), (1568, 300))
            elif cur["win"] > 0:
                beep((880, 60), (1175, 90))
        if self.s["bank"] < 1:
            self.auto = 0
            if not self.busy():
                if self.s["broke_at"] <= 0 or self.s["broke_at"] > t + COOLDOWN + 60:   # unset, or a clock jump
                    self.s["broke_at"] = t
                if t >= self.s["broke_at"] + COOLDOWN:
                    self.refill()
        elif self.auto > 0 and st >= STOPS[-1] + AUTO_GAP:
            self.auto -= 1
            if not self.spin():
                self.auto = 0

    def on_key(self, key):
        self.tick()
        t = self.now()
        self.hint_until = t + 6
        if key == "F9":
            if self.page:
                self.page = 0
            elif self.broke():
                self.say("FREE COINS IN " + mmss(self.s["broke_at"] + COOLDOWN - t))
            elif not self.busy():
                self.auto = 0
                self.spin()
        elif key == "F10":
            self.page = 0
            if self.auto:
                self.auto = 0
                self.say("AUTO OFF")
            elif not self.broke() and not self.busy():
                self.auto = AUTO_SPINS - 1
                self.spin()
        elif key in ("F11", "F13"):
            i = BETS.index(self.s["bet"])
            self.s["bet"] = BETS[(i + (1 if key == "F11" else -1)) % len(BETS)]
            if self.s["bet"] > self.s["bank"] >= 1:
                self.say("BET %d: ONLY %d LEFT" % (self.s["bet"], self.s["bank"]))
            self.store()
        elif key == "F14":
            self.page = (self.page + 1) % 3
        elif key == "F15":
            if not self.broke():
                self.say("ONLY WHEN BROKE")
            elif t < self.arm_until:
                self.refill()
            else:
                self.arm_until = t + 4
                self.say("AGAIN FOR %d COINS" % REFILL)

    def snapshot(self):
        self.tick()
        t, st = self.now(), self.step()
        cur = self.cur
        msg = self.msg if t < self.msg_until else ""
        base = dict(bank=self.s["bank"], bet=self.s["bet"], hint=t < self.hint_until, msg=msg)
        if self.page == 1:
            return dict(base, mode="pay")
        if self.page == 2:
            s = self.s
            ret = int(round(100.0 * s["won_total"] / s["bet_total"])) if s["bet_total"] else 0
            return dict(base, mode="stats", spins=s["spins"], best=s["best"], jackpots=s["jackpots"], ret=ret,
                        refills=s["refills"])
        if self.broke():
            left = self.s["broke_at"] + COOLDOWN - t
            return dict(base, mode="broke", left=mmss(left), frac=round(max(0.0, min(1.0, left / COOLDOWN)), 2))
        reels, spinning = [], []
        for i in range(3):
            if cur is not None and st < STOPS[i]:
                # rolling towards its stop: the strip a few places before it, a different place every step
                lead = (STOPS[i] - st) * 5 + i
                reels.append(tuple(window([0] * i + [self.stops[i] - lead])[i]))
                spinning.append(STOPS[i] - st)
            else:
                reels.append(tuple(window(self.stops)[i]))
                spinning.append(0)
        win = kind = ""
        flash, celeb = -1, -1
        if cur is not None and st >= STOPS[-1]:
            after = st - STOPS[-1]
            if cur["win"] > 0:
                win, kind = cur["win"], cur["kind"]
                flash = after % 2 if after < FLASH else 2
                if kind == "JACKPOT" and after < CELEB:
                    celeb = after
        shown = cur["shown"] if cur is not None and st < STOPS[-1] else self.s["bank"]
        return dict(base, mode="play", reels=tuple(reels), spinning=tuple(spinning), win=win, kind=kind,
                    flash=flash, celeb=celeb, shown=shown, auto=self.auto, rolling=cur is not None and st < STOPS[-1],
                    bet_now=self.bet_now())

# ---------------------------------------------------------------- drawing
ACCENT = SYS_ORANGE
GOLD = (255, 196, 40)
CELL_W, CELL_H, GAP = 30, 15, 4
REEL_X = CX - (3 * CELL_W + 2 * GAP) // 2          # 31
WIN_Y, WIN_H = 13, 46                              # the reel window
MID = WIN_Y + WIN_H // 2                           # the pay line

def poly(cv, pts, c, a=1.0):
    """A filled polygon with smooth edges (3x3 samples per pixel)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    for yy in range(int(min(ys)), int(max(ys)) + 1):
        for xx in range(int(min(xs)), int(max(xs)) + 1):
            hit = 0
            for sy in (0.17, 0.5, 0.83):
                for sx in (0.17, 0.5, 0.83):
                    px, py, inside = xx + sx, yy + sy, False
                    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                        if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                            inside = not inside
                    hit += inside
            if hit:
                cv.blend(xx, yy, c, a * hit / 9.0)

def symbol(cv, k, cx, cy, s=1.0, a=1.0):
    """One reel symbol, about 14 * s pixels tall, centred on cx, cy. Original drawings made of simple shapes."""
    if k == "CH":                                          # two cherries on stems
        green = (70, 190, 80)
        cv.polyline([(cx - 3.4 * s, cy + 1 * s), (cx - 1.4 * s, cy - 3.5 * s), (cx + 1.2 * s, cy - 6 * s)], 1.3 * s, green, a)
        cv.polyline([(cx + 3.6 * s, cy + 0.5 * s), (cx + 1.2 * s, cy - 6 * s)], 1.3 * s, green, a)
        cv.dot(cx + 3.4 * s, cy - 5.6 * s, 1.7 * s, green, a)
        cv.dot(cx - 3.4 * s, cy + 3.2 * s, 3.4 * s, (225, 30, 45), a)
        cv.dot(cx + 3.6 * s, cy + 2.6 * s, 3.4 * s, (245, 45, 60), a)
        cv.dot(cx - 4.4 * s, cy + 2.2 * s, 0.9 * s, LABEL, a * 0.8)
        cv.dot(cx + 2.6 * s, cy + 1.6 * s, 0.9 * s, LABEL, a * 0.8)
    elif k == "LE":                                        # a lemon
        y = (250, 220, 40)
        cv.dot(cx - 6.4 * s, cy + 0.4 * s, 1.5 * s, y, a)
        cv.dot(cx + 6.4 * s, cy - 0.4 * s, 1.5 * s, y, a)
        cv.dot(cx - 2.4 * s, cy + 0.2 * s, 4.4 * s, y, a)
        cv.dot(cx + 2.4 * s, cy - 0.2 * s, 4.4 * s, y, a)
        cv.dot(cx, cy, 4.9 * s, y, a)
        cv.dot(cx - 2.2 * s, cy - 2.2 * s, 1.1 * s, (255, 250, 200), a * 0.8)
    elif k == "BE":                                        # a golden bell
        cv.dot(cx, cy - 6.6 * s, 1.3 * s, GOLD, a)
        cv.dot(cx, cy - 2.4 * s, 3.9 * s, GOLD, a)
        poly(cv, [(cx - 3.9 * s, cy - 2.4 * s), (cx + 3.9 * s, cy - 2.4 * s), (cx + 6 * s, cy + 3.8 * s),
                  (cx - 6 * s, cy + 3.8 * s)], GOLD, a)
        cv.dot(cx, cy + 5.4 * s, 1.6 * s, (200, 120, 20), a)
        cv.rrect(int(cx - 6.5 * s + 0.5), int(cy + 3 * s + 0.5), int(13 * s + 0.5), max(1, int(2 * s + 0.5)), s,
                 (230, 150, 20), a)
        cv.polyline([(cx - 1.8 * s, cy - 3.5 * s), (cx - 3 * s, cy + 1.5 * s)], 1.0 * s, (255, 240, 170), a * 0.8)
    elif k == "CL":                                        # a four-leaf clover
        g, dk = (60, 200, 90), (30, 120, 50)
        cv.polyline([(cx + 0.5 * s, cy + 1 * s), (cx + 2 * s, cy + 4.5 * s), (cx + 4.5 * s, cy + 6.5 * s)], 1.3 * s, dk, a)
        for dx, dy in ((-2.6, -2.6), (2.6, -2.6), (-2.6, 2.6), (2.6, 2.6)):
            cv.dot(cx + dx * s - 0.3 * s, cy + dy * s - 1 * s, 2.9 * s, g, a)
        cv.dot(cx - 0.3 * s, cy - 1 * s, 1.2 * s, dk, a)
    elif k == "BA":                                        # a BAR plate
        w, h = int((19 if s >= 0.9 else 14) * s + 0.5), int(10 * s + 0.5)
        x, y = int(cx - w / 2.0 + 0.5), int(cy - h / 2.0 + 0.5)
        cv.rrect(x, y, w, h, 2 * s, (235, 235, 240), a)
        if s >= 0.9:
            csmooth(cv, "BAR", y + 2, 7, (20, 20, 26), 0.2, cx + 0.5)
        else:
            cv.rrect(x + 2, y + h // 2 - 1, w - 4, 2, 1, (20, 20, 26), a)
    elif k == "ST":                                        # a star
        pts = []
        for j in range(10):
            r = (7.2 if j % 2 == 0 else 3.0) * s
            ang = math.radians(-90 + 36 * j)
            pts.append((cx + r * math.cos(ang), cy + 0.6 * s + r * math.sin(ang)))
        poly(cv, pts, (190, 110, 255), a)
        cv.dot(cx - 1.4 * s, cy - 0.8 * s, 1.0 * s, (240, 220, 255), a * 0.8)
    elif k == "SE":                                        # a red seven with a darker shadow
        size = max(7, int(14 * s + 0.5))
        y = int(cy - size / 2.0 + 0.5)
        csmooth(cv, "7", y + 1, size, (110, 10, 20) if a >= 1 else (0, 0, 0), 0.27, cx + 1.5)
        csmooth(cv, "7", y, size, (255, 50, 50) if a >= 1 else tuple(int(v * a) for v in (255, 50, 50)), 0.27, cx)

def coin_icon(cv, cx, cy, r=3.2):
    cv.dot(cx, cy, r, GOLD)
    cv.dot(cx, cy, r - 1.3, (215, 150, 20))

def head(cv, s, title="LUCKY SLOTS", right=None):
    draw_smooth(cv, title, L, 2, 8, ACCENT, 0.17)
    txt = str(s["bank"] if right is None else right)
    rsmooth(cv, txt, R, 2, 8, LABEL, 0.15)
    coin_icon(cv, R - smooth_width(txt, 8, 0.15) - 5, 5.5)

def render_reels(cv, s):
    for i, (above, mid, below) in enumerate(s["reels"]):
        x = REEL_X + i * (CELL_W + GAP)
        cx = x + CELL_W / 2.0
        cv.rrect(x, WIN_Y, CELL_W, WIN_H, 4, GRAY6)
        left = s["spinning"][i]
        if left:                                           # rolling: smeared symbols and speed streaks
            blur = 6 if left > 1 else 3
            for k, sym in ((-1, above), (0, mid), (1, below)):
                y = MID + k * CELL_H - blur
                if WIN_Y + 7 <= y <= WIN_Y + WIN_H - 7:
                    symbol(cv, sym, cx, y, 0.9, 0.35)
                if WIN_Y + 7 <= y + blur <= WIN_Y + WIN_H - 7:
                    symbol(cv, sym, cx, y + blur, 0.9, 0.7 if left == 1 else 0.5)
            for sx in (x + 4, x + CELL_W - 5):
                cv.rect(sx, WIN_Y + 4, 1, WIN_H - 8, GRAY4)
        else:
            symbol(cv, above, cx, MID - CELL_H, 0.9, 0.3)
            symbol(cv, mid, cx, MID, 1.0)
            symbol(cv, below, cx, MID + CELL_H, 0.9, 0.3)
    win = s["flash"] >= 0
    on = s["flash"] in (0, 2)
    col = (GOLD if s["kind"] == "JACKPOT" else SYS_GREEN) if win and on else GRAY2
    poly(cv, [(L, MID - 3), (L + 5, MID), (L, MID + 3)], col)              # the pay line markers
    poly(cv, [(R + 1, MID - 3), (R - 4, MID), (R + 1, MID + 3)], col)
    if win and on:
        for i in range(3):
            line = s["reels"]
            if s["kind"] != "CHERRY" or line[i][1] == "CH":
                cv.rframe(REEL_X + i * (CELL_W + GAP) + 1, MID - 8, CELL_W - 2, 17, 4, col, 1.5)

def celebrate(cv, s):
    """The jackpot: the screen flashes gold, with sparkles in between."""
    if s["celeb"] % 2 == 0:
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, GOLD)
        csmooth(cv, "JACKPOT!", 12, 16, BLACK, 0.2)
        csmooth(cv, "+%d" % s["win"], 38, 20, BLACK, 0.2)
        for k in range(3):
            symbol(cv, "SE", CX - 30 + 30 * k, 70, 0.7)
        return
    head(cv, s)
    render_reels(cv, s)
    for k in range(9):                                     # sparkles that move every other frame
        a = (k * 47 + s["celeb"] * 31) % 113
        x, y = X0 + 4 + a, 14 + (k * 23 + s["celeb"] * 7) % 44
        cv.polyline([(x - 2, y), (x + 2, y)], 1.0, GOLD)
        cv.polyline([(x, y - 2), (x, y + 2)], 1.0, GOLD)
    csmooth(cv, "JACKPOT  +%d" % s["win"], 63, 10, GOLD, 0.18)

def render_play(cv, s):
    if s["celeb"] >= 0:
        celebrate(cv, s)
        return
    head(cv, s, right=s["shown"])
    render_reels(cv, s)
    if s["win"]:
        big = s["kind"] in ("BIG", "JACKPOT")
        txt = "+%d" % s["win"]
        col = GOLD if big else SYS_GREEN
        if big:
            draw_smooth(cv, "BIG WIN" if s["kind"] == "BIG" else "JACKPOT", L, 65, 7, col, 0.17)
        rsmooth(cv, txt, R, 62, 11, col, 0.18)
        if not big:
            draw_smooth(cv, "WIN", L, 65, 7, LABEL2, 0.15)
    elif s["rolling"]:
        csmooth(cv, "GOOD LUCK", 64, 8, GRAY2, 0.15)
    else:
        draw_smooth(cv, "BET", L, 65, 7, LABEL2, 0.15)
        bx = L + smooth_width("BET", 7) + 4
        draw_smooth(cv, str(s["bet_now"]), bx, 62, 11, LABEL, 0.18)
        if s["bet_now"] < s["bet"]:
            draw_smooth(cv, "OF %d" % s["bet"], bx + 4 + smooth_width(str(s["bet_now"]), 11, 0.18), 65, 7, GRAY2, 0.15)
    if s["auto"] and not s["win"]:
        rsmooth(cv, "AUTO %d" % s["auto"], R, 65, 7, SYS_CYAN, 0.17)
    if s["msg"]:
        footer(cv, s["msg"], SYS_GREEN if s["msg"].startswith("+") else SYS_ORANGE)
    elif s["hint"]:
        footer(cv, "INS SPIN  INS+%s BET" % "▲")
    elif s["auto"]:
        footer(cv, "INS+ENTER STOPS AUTO", GRAY2)
    else:
        footer(cv, "INS+ENTER AUTO 10", GRAY2)

def render_broke(cv, s):
    head(cv, s)
    cx, cy, r = L + 22, 41, 19
    cv.ring(cx, cy, r, 4, tuple(v // 5 for v in ACCENT))
    cv.ring(cx, cy, r, 4, ACCENT, 1.0 - s["frac"])
    csmooth(cv, s["left"], cy - 5, 11, LABEL, 0.17, cx)
    x = L + 50
    draw_smooth(cv, "OUT OF", x, 22, 8, LABEL2, 0.15)
    draw_smooth(cv, "COINS", x, 33, 8, LABEL2, 0.15)
    draw_smooth(cv, "FREE +%d" % REFILL, x, 48, 8, SYS_GREEN, 0.17)
    if s["msg"]:
        footer(cv, s["msg"], SYS_GREEN if s["msg"].startswith("+") else SYS_ORANGE)
    else:
        footer(cv, "INS+BKSP TWICE: NOW", GRAY1 if s["hint"] else GRAY2)

def render_pay(cv, s):
    draw_smooth(cv, "PAY TABLE", L, 2, 8, ACCENT, 0.17)
    rsmooth(cv, "X BET", R, 2, 8, LABEL2, 0.14)
    rows = [("SE", 100), ("ST", 50), ("BA", 25), ("BE", 15), ("CL", 10), ("CH", 10), ("LE", 8)]
    for n, (k, mult) in enumerate(rows):
        col, row = n // 4, n % 4
        x, y = L + col * 61, 14 + row * 15
        for j in range(3):
            symbol(cv, k, x + 4 + j * 10, y + 5, 0.6)
        rsmooth(cv, str(mult), x + (52 if col == 0 else 53), y + 1, 8, GOLD if k == "SE" else LABEL, 0.17)
    x, y = L + 61, 14 + 3 * 15                             # cherries anywhere on the line
    symbol(cv, "CH", x + 4, y + 5, 0.6)
    draw_smooth(cv, "1=1", x + 11, y + 2, 7, LABEL2, 0.15)
    rsmooth(cv, "2=3", x + 53, y + 2, 7, LABEL2, 0.15)
    footer(cv, s["msg"] or "INS+< STATS  INS BACK", SYS_ORANGE if s["msg"] else GRAY1)

def render_stats(cv, s):
    draw_smooth(cv, "STATS", L, 2, 8, ACCENT, 0.17)
    rsmooth(cv, "VIRTUAL COINS", R, 2, 7, LABEL2, 0.14)
    rows = (("SPINS", str(s["spins"])), ("BIGGEST WIN", str(s["best"])), ("JACKPOTS", str(s["jackpots"])),
            ("PAID BACK", "%d%%" % s["ret"] if s["spins"] else "--"), ("FREE REFILLS", str(s["refills"])))
    for n, (name, val) in enumerate(rows):
        y = 14 + n * 12
        draw_smooth(cv, name, L, y + 1, 7, LABEL2, 0.15)
        rsmooth(cv, val, R, y, 9, GOLD if name == "JACKPOTS" and s["jackpots"] else LABEL, 0.17)
    footer(cv, s["msg"] or "INS+< GAME  INS BACK", SYS_ORANGE if s["msg"] else GRAY1)

def render(s):
    cv = Canvas()
    {"play": render_play, "broke": render_broke, "pay": render_pay, "stats": render_stats}[s["mode"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1.0e6): self.t = t
    def __call__(self): return self.t

def find_stops(line):
    """Stops that put these three symbols on the pay line."""
    return [strip.index(sym) for strip, sym in zip(STRIPS, line)]

def _app(bank=START, seed=5):
    c = FakeClock()
    a = App(now=c, rng=random.Random(seed), persist=False)
    a.s["bank"] = bank
    return a, c

def previews():
    one, c1 = _app(bank=137)
    one.s["bet"] = 5
    one.force = find_stops(["BE", "BE", "LE"])
    one.on_key("F9")
    c1.t += STOPS[0] * STEP + 0.01                         # the first reel has stopped, two still roll
    one.hint_until = 0
    two, c2 = _app(bank=212)
    two.s["bet"] = 10
    two.force = find_stops(["SE", "SE", "SE"])
    two.on_key("F9")
    c2.t += (STOPS[-1] + 1) * STEP + 0.01                  # the celebration, gold frame
    three, c3 = _app(bank=318)
    three.s["bet"] = 5
    three.force = find_stops(["BA", "BA", "BA"])
    three.on_key("F9")
    c3.t += STOPS[-1] * STEP + 0.01
    three.hint_until = 0
    return [("1_spinning.png", one.snapshot()), ("2_jackpot.png", two.snapshot()), ("3_win.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- the reels and the pay table
    n = sum(w for _, w in WEIGHTS)
    check("strips are the weighted lists", [sorted(s) == sorted(k for k, w in WEIGHTS for _ in range(w)) for s in STRIPS],
          [True] * 3)
    check("strip length", [len(s) for s in STRIPS], [n] * 3)
    check("no symbol twice in a row on a strip", [any(s[i] == s[i - 1] for i in range(len(s))) for s in STRIPS],
          [False] * 3)
    check("the strips differ", len({s for s in STRIPS}), 3)
    check("pays", [payout(x) for x in (("SE", "SE", "SE"), ("BA", "BA", "BA"), ("CH", "LE", "BE"), ("LE", "CH", "CH"),
                                       ("CH", "CH", "CH"), ("LE", "LE", "BE"), ("SE", "SE", "ST"))],
          [(100, "JACKPOT"), (25, "THREE"), (1, "CHERRY"), (3, "CHERRY"), (10, "THREE"), (0, ""), (0, "")])
    rtp = exact_return()
    check("exact long-run return is 94-96%", 0.94 <= rtp <= 0.96, True)
    # 200 000 spins through the same functions the app uses, with a seed
    r = random.Random(2026)
    bet = won = jackpots = hits = 0
    for _ in range(200000):
        line = [STRIPS[i][r.randrange(n)] for i in range(3)]
        m, kind = payout(line)
        bet += 1; won += m; jackpots += kind == "JACKPOT"; hits += m > 0
    sim_rtp = won / float(bet)
    print("slots: exact return %.4f, simulated over %d spins %.4f, hit rate %.3f, jackpots %d" %
          (rtp, bet, sim_rtp, hits / float(bet), jackpots))
    check("simulated return is near the exact one", abs(sim_rtp - rtp) < 0.02, True)
    check("jackpots happen but are rare", 10 <= jackpots <= 80, True)
    # -- a spin through on_key: bet taken, reels stop one after another, the win shows at the end
    a, c = _app()
    a.s["bet"] = 5
    a.force = find_stops(["BE", "BE", "BE"])
    a.on_key("F9")
    s = a.snapshot()
    check("spin: bet taken, the old number shows until the reels stop", (s["shown"], a.s["bank"], s["spinning"]),
          (95, 95 + 75, (2, 3, 4)))
    check("busy: a second tap does nothing", (a.spin(), a.s["spins"]), (False, 1))
    c.t += STOPS[0] * STEP + 0.01
    check("reel 1 stops first", (a.snapshot()["spinning"], a.snapshot()["reels"][0][1]), ((0, 1, 2), "BE"))
    c.t += STEP
    check("then reel 2", a.snapshot()["spinning"], (0, 0, 1))
    c.t += STEP
    s = a.snapshot()
    check("then reel 3, and the win", (s["spinning"], s["win"], s["shown"], s["flash"], s["kind"]),
          ((0, 0, 0), 75, 170, 0, "THREE"))
    c.t += STEP
    check("the win flashes", a.snapshot()["flash"], 1)
    c.t += STEP * FLASH
    check("and settles", a.snapshot()["flash"], 2)
    check("stats", (a.s["spins"], a.s["best"], a.s["bet_total"], a.s["won_total"]), (1, 75, 5, 75))
    # -- jackpot celebration
    a.force = find_stops(["SE", "SE", "SE"])
    a.on_key("F9")
    c.t += STOPS[-1] * STEP + 0.01
    s = a.snapshot()
    check("jackpot", (s["kind"], s["win"], s["celeb"], a.s["jackpots"]), ("JACKPOT", 500, 0, 1))
    c.t += STEP * CELEB
    check("the celebration ends", a.snapshot()["celeb"], -1)
    # -- bets
    a.s["bet"] = 1
    a.on_key("F11"); a.on_key("F11")
    check("bet up", a.s["bet"], 5)
    a.on_key("F11"); a.on_key("F11")
    check("bet cycles", a.s["bet"], 1)
    a.on_key("F13")
    check("bet down wraps", a.s["bet"], 10)
    b, cb = _app(bank=7)
    b.s["bet"] = 10
    check("a bet larger than the coins uses what they cover", b.bet_now(), 5)
    b.force = find_stops(["LE", "BE", "ST"])
    b.on_key("F9")
    check("losing spin", (b.s["bank"], b.cur["bet"]), (2, 5))
    # -- auto-spin: ten spins, stops on a big win or when the coins run out
    d, cd = _app(bank=500)
    d.force = find_stops(["LE", "BE", "ST"])
    d.on_key("F10")
    spins = [d.s["spins"]]
    for _ in range(80):
        cd.t += STEP
        d.snapshot()
        spins.append(d.s["spins"])
    check("auto-spin makes ten spins", (d.s["spins"], d.auto), (AUTO_SPINS, 0))
    check("auto waits for the reels", spins[STOPS[-1] + AUTO_GAP - 1], 1)
    e, ce = _app(bank=500)
    e.on_key("F10")
    ce.t += STEP * 30
    e.snapshot()
    before = e.s["spins"]
    e.force = find_stops(["BA", "BA", "BA"])
    for _ in range(4):
        ce.t += STEP
        e.snapshot()
    while e.cur["kind"] != "BIG" and e.auto:              # the forced big win comes on the next auto-spin
        ce.t += STEP
        e.snapshot()
    ce.t += STEP * 20
    e.snapshot()
    check("a big win ends auto-spin", (e.auto, e.cur["kind"], e.s["spins"] <= before + 2), (0, "BIG", True))
    e.on_key("F10")
    check("auto again", e.auto, AUTO_SPINS - 1)
    e.on_key("F10")
    check("and a second INS+ENTER stops it", e.auto, 0)
    f, cf = _app(bank=3)
    f.s["bet"] = 1
    f.force = find_stops(["LE", "BE", "ST"])
    f.on_key("F10")
    for _ in range(60):
        f.force = find_stops(["LE", "BE", "ST"])
        cf.t += STEP
        f.snapshot()
    check("auto stops when the coins run out", (f.s["bank"], f.auto, f.s["spins"]), (0, 0, 3))
    # -- broke: a minute's break, then 100 free coins; or INS+BACKSPACE twice
    check("broke screen", f.snapshot()["mode"], "broke")
    f.on_key("F9")
    check("no spin while broke", (f.s["spins"], f.msg.startswith("FREE COINS IN")), (3, True))
    cf.t = f.s["broke_at"] + 30.5
    s = f.snapshot()
    check("half way", (s["mode"], s["left"], s["frac"]), ("broke", "0:30", 0.49))
    cf.t += 29
    check("still waiting a moment before the minute", (f.snapshot()["mode"], f.s["bank"]), ("broke", 0))
    cf.t += 1
    s = f.snapshot()
    check("free refill after a minute", (s["mode"], f.s["bank"], f.s["refills"], s["msg"]), ("play", 100, 1, "+100 FREE COINS"))
    g, cg = _app(bank=0)
    check("a broke start", g.snapshot()["mode"], "broke")
    g.on_key("F15")
    check("one INS+BACKSPACE only asks", (g.s["bank"], g.msg), (0, "AGAIN FOR 100 COINS"))
    cg.t += 5
    g.on_key("F15")
    check("too slow: asks again", g.s["bank"], 0)
    g.on_key("F15")
    check("twice: coins now", (g.s["bank"], g.s["refills"]), (100, 1))
    g.on_key("F15")
    check("not when there are coins", (g.s["bank"], g.msg), (100, "ONLY WHEN BROKE"))
    # -- pages
    g.on_key("F14")
    check("pay table", g.snapshot()["mode"], "pay")
    g.on_key("F14")
    check("stats", (g.snapshot()["mode"], g.snapshot()["ret"]), ("stats", 0))
    g.on_key("F9")
    check("INS goes back to the game without spinning", (g.snapshot()["mode"], g.s["spins"]), ("play", 0))
    # -- saving
    disk = {}
    h = App(now=FakeClock(), rng=random.Random(1), load=lambda x: dict(x, **disk), save=lambda x: disk.update(x))
    h.force = find_stops(["CL", "CL", "CL"])
    h.on_key("F9")
    check("saved at once", (disk.get("bank"), disk.get("spins"), disk.get("best")), (109, 1, 10))
    k = App(now=FakeClock(), rng=random.Random(1), load=lambda x: dict(x, **disk), save=lambda x: None)
    check("read back", (k.s["bank"], k.s["spins"]), (109, 1))
    bad = App(now=FakeClock(), load=lambda x: dict(x, bank=-4, bet=3, best=float("nan")), save=lambda x: None)
    check("a damaged save is repaired", (bad.s["bank"], bad.s["bet"], bad.s["best"]), (START, 1, 0))
    check("no file access with persist=False", App(persist=False).s["bank"], START)
    # -- text fits, every screen draws
    for t in ("INS SPIN  INS+%s BET" % "▲", "INS+BKSP TWICE: NOW", "INS+ENTER STOPS AUTO",
              "INS+< STATS  INS BACK", "FREE COINS IN 0:59", "BET 10: ONLY 9 LEFT", "ONLY WHEN BROKE"):
        check("fits: " + t, smooth_width(t, 7) <= R - L + 1, True)
    check("snapshot is stable", a.snapshot() == a.snapshot(), True)
    for st in range(STOPS[-1] + CELEB + 2):
        m, cm = _app()
        m.force = find_stops(["SE", "SE", "SE"] if st % 2 else ["CH", "LE", "CH"])
        m.on_key("F9" if st % 3 else "F10")
        cm.t += st * STEP + 0.01
        render(m.snapshot())
    for mode in range(3):
        m, cm = _app(bank=0)
        m.page = mode
        render(m.snapshot())
    for _, sn in previews():
        render(sn)
    print("slots sim:", "ok" if ok else "FAILED")
    return ok
