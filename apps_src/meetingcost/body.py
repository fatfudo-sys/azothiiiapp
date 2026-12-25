"""ROG AZOTH II Meeting Meter.

A taxi meter for meetings: people x hourly cost x time, adding up while the meeting runs, with the time on the clock and
the head count. Ending a meeting prints a receipt with the average per minute.
It is a rough figure from the numbers you enter, nothing more.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS start / pause   INS+UP one more person   INS+DOWN one person less   INS+BACKSPACE end (receipt), again to clear
  INS+ESC quit. Ctrl+Alt+Q or the store's stop button quit too.
Nothing is sent anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}   # chord-only names: no real key is taken
REPEAT = (0x7D, 0x7E)
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+UP": "F14", "INS+DOWN": "F15", "INS+BACKSPACE": "F16"}
DEFAULTS = {"people": 5, "rate": 500, "currency": "NT$"}
CURRENCIES = ("NT$", "$", "HK$", "EUR", "GBP", "JPY", "CNY")
CENTS = ("$", "HK$", "EUR", "GBP", "CNY")             # shown with two decimals while the figure is small
MAX_PEOPLE = 99
HINT_S, FLASH_S = 8, 3

# ---------------------------------------------------------------- the meter
def settings(opt):
    def num(key, lo, hi):
        v = opt.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else DEFAULTS[key]
    cur = opt.get("currency")
    return {"people": int(num("people", 1, MAX_PEOPLE)), "rate": float(num("rate", 0, 1_000_000)),
            "currency": cur if cur in CURRENCIES else DEFAULTS["currency"]}

def money(v, currency):
    """The figure as the seven-segment window shows it (no thousands marks there)."""
    if currency in CENTS and v < 10000:
        return "%.2f" % v
    return "%d" % min(v + 1e-6, 99_999_999)            # 1e-6: a sum of many small steps may end a hair below

def grouped(v, currency):
    return "{:,.2f}".format(v) if currency in CENTS and v < 10000 else "{:,}".format(int(v + 1e-6))

def short(v, currency):
    """A figure for the receipt, which has room for nine characters: ten million and up is written in millions."""
    return "{:,.1f}M".format(v / 1e6) if v >= 10_000_000 else grouped(v, currency)

def hms(sec):
    sec = int(sec)
    if sec >= 1000 * 3600:                             # the receipt cannot hold a longer clock
        return "%dH" % (sec // 3600)
    return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)

class App:
    def __init__(self, now=time.monotonic, options=None, persist=True):
        self.now, self.persist, self.fixed = now, persist, options
        self.cfg = settings(dict(DEFAULTS, **(options or {})))
        self.people = self.cfg["people"]
        self.state, self.cost, self.secs, self.since, self.peak = "ready", 0.0, 0.0, 0.0, self.people
        self.read_at, self.hint_until, self.flash_until = -1e9, self.now() + HINT_S, 0.0

    def start(self):
        self.reload()

    def stop(self):
        pass

    def reload(self):
        if self.persist and self.fixed is None:
            cfg = settings(load_options(DEFAULTS))
            if cfg != self.cfg:
                if cfg["people"] != self.cfg["people"] and self.state == "ready":
                    self.people = self.peak = cfg["people"]
                self.bank()                            # the old rate counts up to now
                self.cfg = cfg

    def bank(self):
        """Add the running stretch to the totals, at the people and rate that applied during it."""
        now = self.now()
        if self.state == "run":
            d = max(0.0, now - self.since)
            self.secs += d
            self.cost += self.people * self.cfg["rate"] * d / 3600.0
        self.since = now

    def on_key(self, key):
        now = self.now()
        self.hint_until = now + 4
        self.bank()
        if key == "F13":
            if self.state == "receipt":
                self.clear()
            self.state = "stop" if self.state == "run" else "run"
        elif key in ("F14", "F15"):
            if self.state != "receipt":
                self.people = max(1, min(MAX_PEOPLE, self.people + (1 if key == "F14" else -1)))
                self.peak = self.people if self.state == "ready" else max(self.peak, self.people)
                self.flash_until = now + FLASH_S
        elif key == "F16":
            if self.state in ("run", "stop"):
                self.state = "receipt"
            else:
                self.clear()

    def clear(self):
        self.state, self.cost, self.secs, self.peak = "ready", 0.0, 0.0, self.people

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.read_at = now
            self.reload()
        self.bank()
        c = self.cfg["currency"]
        per_min = self.people * self.cfg["rate"] / 60.0
        s = {"state": self.state, "cur": c, "people": self.people, "time": hms(self.secs)}
        if self.state == "receipt":
            s.update(total=short(self.cost, c), peak=self.peak, rate=grouped(self.cfg["rate"], c),
                     avg=short(self.cost * 60.0 / self.secs if self.secs >= 1 else per_min, c))
        else:
            s.update(fare=money(self.cost, c), per_min=grouped(per_min, c), t=int(now) if self.state == "run" else 0,
                     hint=now < self.hint_until, flash=now < self.flash_until)
        return s

# ---------------------------------------------------------------- drawing
CAB = (255, 196, 20)
TAXI = ("....kkkkkk....", "...kwwkwwwk...", "..kwwwkwwwwk..", "kyyyyyyyyyyyyk", "yyyyyyyyyyyyyr",
        "kkyyyyyyyyyykk", ".kggk....kggk.", "..kk......kk..")

def lamp(cv, state, t):
    """The roof sign of the meter, with its state written on it."""
    body = CAB if state == "run" else (240, 240, 230) if state == "ready" else (255, 90, 70)
    cv.rrect(44, 1, 72, 16, 6, body)
    viz_shade(cv, 0.86, range(11, 16), 45, 114)
    word = {"run": "ON METER", "ready": "FOR HIRE", "stop": "PAUSED"}[state]
    csmooth(cv, word, 5, 8, (30, 22, 4), 0.19, 80)
    if state == "run":                                 # two little beacons taking turns
        for i, x in enumerate((35, 125)):
            lit = (t + i) % 2 == 0
            cv.dot(x, 9, 4.2, CAB, 0.25 if lit else 0.0)
            cv.dot(x, 9, 2.4, CAB if lit else (80, 62, 10))

def road(cv, s):
    t, moving = s["t"], s["state"] == "run"
    cv.rect(X0, 72, 119, 14, (38, 38, 46))
    cv.rect(X0, 72, 119, 1, (90, 90, 100))
    shift = (t * 7) % 20 if moving else 0
    for k in range(-1, 8):
        x = X0 + k * 20 - shift
        a, b = max(X0, x), min(X1 + 1, x + 10)
        if b > a:
            cv.rect(a, 82, b - a, 2, (210, 210, 190))
    x, y = 46 + (t * 5 % 11 if moving else 0), 68 + (t % 2 if moving else 0)
    ink = {"y": CAB, "k": (20, 18, 16), "w": (150, 210, 255), "g": (130, 130, 138),
           "r": (255, 60, 50) if not moving else (120, 30, 26)}
    cv.sprite(TAXI, x, y, ink, 2)
    if moving:                                         # speed lines behind the cab
        for i in range(3):
            cv.rect(x - 14 - (t + i) % 3 * 4, y + 6 + i * 3, 10, 1, (150, 150, 165))

def people_icons(cv, n, x, y, colour):
    for i in range(min(n, 8)):
        px = x + i * 7
        cv.dot(px + 2.5, y + 2, 2.2, colour)
        cv.rrect(px, y + 5, 5, 5, 2, colour)

def render(s):
    cv = Canvas()
    if s["state"] == "receipt":
        # the currency goes in the label: a value longer than nine characters would be cut to a wrong number
        word = "TOTAL" if smooth_width("TOTAL", 8, 0.18) <= 89 - smooth_width(s["total"], 10, 0.18) else "SUM"
        viz_ticket(cv, "Receipt", [("Time", s["time"]), ("People", str(s["peak"])), (s["cur"] + "/H", s["rate"]),
                                   ("Per min", s["avg"])], (word, s["total"]))
        return cv
    state, cur = s["state"], s["cur"]
    lamp(cv, state, s["t"])
    cv.rrect(22, 19, 117, 47, 6, (96, 100, 112))       # the meter's case
    cv.rrect(23, 20, 115, 45, 5, (44, 46, 56))
    cv.rrect(26, 22, 109, 29, 4, (22, 4, 4))           # the red window
    draw_text(cv, cur, 29, 24, 1, (255, 150, 130))
    fare = s["fare"]
    left = 29 + max(text_width(cur), 12) + 4
    h = 24
    while h > 14 and viz_lcd_width(fare, h) > 131 - left:
        h -= 1
    viz_lcd(cv, fare, 131 - viz_lcd_width(fare, h), 24 + (24 - h) // 2, h, "led")
    if s["flash"] or (s["hint"] and state == "ready"):
        note = "%d PEOPLE" % s["people"] if s["flash"] else "INS START"
        csmooth(cv, note, 54, 8, CAB, 0.18, 80)
    else:
        draw_smooth(cv, s["time"], 27, 54, 8, LABEL, 0.17)
        n = s["people"]
        if n <= 6:
            people_icons(cv, n, 133 - n * 7, 53, CAB)
        else:
            rsmooth(cv, "X%d" % n, 133, 54, 8, CAB, 0.18)
            people_icons(cv, 1, 133 - smooth_width("X%d" % n, 8, 0.18) - 9, 53, CAB)
    road(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
def sample_app(now, **opt):
    return App(now=lambda: now[0], options=dict({"people": 6, "rate": 500, "currency": "NT$"}, **opt), persist=False)

def previews():
    now = [1000.0]
    a = sample_app(now)
    a.hint_until = 0
    ready = dict(a.snapshot(), hint=False)
    a.on_key("F13")
    now[0] += 1423
    a.hint_until = 0
    run = a.snapshot()
    a.on_key("F16")
    return [("1_running.png", run), ("2_for_hire.png", ready), ("3_receipt.png", a.snapshot())]

def demo():
    now = [1000.0]
    a = sample_app(now, people=4)
    frames = [dict(a.snapshot()), dict(a.snapshot(), hint=False)]
    a.on_key("F13")
    a.hint_until = 0
    for i in range(16):
        if i in (5, 6):
            a.on_key("F14")                            # two late arrivals
            a.hint_until = 0
            a.flash_until = now[0] + 98                # shows the new head count on this frame only (97 s steps)
        if i == 11:
            a.on_key("F13")                            # a break
            a.hint_until = 0
        if i == 13:
            a.on_key("F16")                            # the receipt
        now[0] += 1 if i < 2 else 97 if i < 11 else 1
        frames.append(a.snapshot())
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("meetingcost sim: %s: got %r, want %r" % (name, got, want))
    check("options clamped", settings({"people": 0, "rate": -1, "currency": "???"}),
          {"people": 5, "rate": 500.0, "currency": "NT$"})
    check("money", (money(12.5, "$"), money(12.5, "NT$"), money(12345.6, "EUR")), ("12.50", "12", "12345"))
    check("grouped", (grouped(1234567, "NT$"), grouped(12.5, "$")), ("1,234,567", "12.50"))
    check("time", (hms(3725), hms(3600000)), ("1:02:05", "1000H"))
    check("short", (short(24_750_000, "EUR"), short(1185.8, "NT$"), grouped(59.9999999999, "NT$")), ("24.8M", "1,185", "60"))
    for sn in ({"rate": 1_000_000, "currency": "HK$", "people": 99}, {"rate": 25000, "currency": "EUR"}):
        t = [0.0]
        b = sample_app(t, **sn)
        b.on_key("F13")
        t[0] = 36000.0
        b.on_key("F16")
        r = b.snapshot()
        check("receipt figures fit", max(len(r[k]) for k in ("time", "rate", "avg")) <= 9, True)
    now = [0.0]
    a = sample_app(now, people=4, rate=900)
    shots = [a.snapshot()]
    now[0] = 50.0
    check("nothing before start", a.snapshot()["fare"], "0")
    a.on_key("F13")
    now[0] += 60
    check("a minute of four", (a.snapshot()["fare"], a.snapshot()["per_min"]), ("60", "60"))
    a.on_key("F14")
    now[0] += 60
    shots.append(a.snapshot())
    check("then five", shots[-1]["fare"], "135")
    a.on_key("F13")
    now[0] += 500
    shots.append(a.snapshot())
    check("paused adds nothing", (shots[-1]["fare"], shots[-1]["time"], shots[-1]["t"]), ("135", "0:02:00", 0))
    a.on_key("F13")
    now[0] += 1
    a.on_key("F16")
    shots.append(a.snapshot())
    check("receipt", (shots[-1]["state"], shots[-1]["total"], shots[-1]["peak"]), ("receipt", "136", 5))
    now[0] += 100
    check("receipt is frozen", a.snapshot(), shots[-1])
    a.on_key("F14")
    check("people stay on the receipt", a.people, 5)
    a.on_key("F16")
    check("cleared", (a.state, a.cost, a.secs), ("ready", 0.0, 0.0))
    for _ in range(200):
        a.on_key("F14")
    check("max people", a.people, MAX_PEOPLE)
    a.on_key("F13")
    now[0] += 360000
    shots.append(a.snapshot())
    for _ in range(200):
        a.on_key("F15")
    check("min people", a.people, 1)
    a.on_key("F16")
    shots.append(a.snapshot())
    big = sample_app(now, currency="HK$", rate=1_000_000)
    big.on_key("F13"); now[0] += 36000
    shots.append(big.snapshot())
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("meetingcost sim: ok")
    return ok
