"""ROG AZOTH II Nixie Clock.

Glowing number tubes on a wooden stand: hours and minutes (or with seconds, six tubes), a neon bar that fills with the
seconds, and the date on a brass plate. When a minute changes the new figures spin through the cathodes first.
Keys (only these are taken, normal typing is untouched):
  INS tap show the date on the tubes   INS+> four or six tubes   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
The time comes from this PC's clock. No network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None, "INS+RIGHT": "F14"}

DATE_S = 8.0                     # how long the tubes show the date
ROLL_S = 2.0                     # the figures that just changed spin this long
OPT_EVERY = 3.0
DEFAULTS = {"h24": True, "tubes": 4, "night": True}
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
# tube layout: (left edges, width, digit box w, digit box h, digit top, colon centres)
LAYOUT = {4: ((24, 50, 86, 112), 24, 13, 34, 18, (80.0,)),
          6: ((22, 40, 62, 80, 102, 120), 18, 9, 30, 20, (60.0, 100.0))}
TUBE_TOP, TUBE_BOT = 6, 63
HALO, CORE = (255, 104, 16), (255, 204, 128)

_masks = {}

def digit_mask(ch, w, h):
    """[(dx, dy, glow, wire)] of one cathode: a thin bent wire (from the kit typeface's strokes) and its orange halo."""
    key = (ch, w, h)
    m = _masks.get(key)
    if m is None:
        strokes = GLYPHS[ch][1]
        xs = [p[0] for s in strokes for p in s]
        mid = (min(xs) + max(xs)) / 2.0
        segs = []
        for pts in strokes:
            q = [((px - mid) / 0.6 * w + w / 2.0, py * h) for px, py in pts]
            segs += list(zip(q, q[1:]))
        m = []
        for yy in range(-6, h + 6):
            for xx in range(-6, w + 6):
                px, py, best = xx + 0.5, yy + 0.5, 99.0
                for (x0, y0), (x1, y1) in segs:
                    dx, dy = x1 - x0, y1 - y0
                    n = dx * dx + dy * dy
                    u = 0.0 if n == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / n))
                    d = (px - x0 - u * dx) ** 2 + (py - y0 - u * dy) ** 2
                    if d < best:
                        best = d
                d = best ** 0.5
                glow = 0.62 * math.exp(-(d / 3.0) ** 2)
                wire = _cov(1.05 - d)
                if glow > 0.02 or wire > 0:
                    m.append((xx, yy, glow, wire))
        _masks[key] = m
    return m

def draw_tube(cv, x, w, ch, dw, dh, top):
    """One glass tube with its mesh, the dark cathodes stacked behind and the lit one."""
    r = w // 2
    cv.rrect(x, TUBE_TOP, w, TUBE_BOT - TUBE_TOP + 6, r, (132, 128, 150), 0.42)        # the glass wall ...
    cv.rrect(x + 1, TUBE_TOP + 1, w - 2, TUBE_BOT - TUBE_TOP + 5, r - 1, (17, 11, 10))   # ... and the dark inside
    cv.rect(x + w // 2 - 1, TUBE_TOP - 3, 2, 3, (96, 92, 112))                          # the pumping tip
    for yy in range(top - 3, top + dh + 4, 3):                                          # the anode mesh
        for xx in range(x + 3 + (yy % 2), x + w - 3, 3):
            cv.blend(xx, yy, (120, 92, 74), 0.30)
    left = x + (w - dw) // 2
    for other in "80":
        for dx, dy, _, wire in digit_mask(other, dw, dh):
            if wire > 0:
                cv.blend(left + dx, top + dy, (108, 62, 40), wire * 0.22)
    if ch != " ":
        for dx, dy, glow, wire in digit_mask(ch, dw, dh):
            xx = left + dx
            if x < xx < x + w - 1:                                                      # the light stays in the glass
                cv.blend(xx, top + dy, HALO, glow)
                if wire > 0:
                    cv.blend(xx, top + dy, CORE, wire)
    for yy in range(TUBE_TOP + r - 2, TUBE_BOT - 8):                                    # reflections on the glass
        cv.blend(x + 2, yy, (220, 225, 255), 0.26)
    for yy in range(TUBE_TOP + r, TUBE_TOP + r + 12):
        cv.blend(x + w - 3, yy, (220, 225, 255), 0.14)
    cv.rrect(x, TUBE_BOT, w, 6, 2, (30, 28, 30))                                        # socket
    cv.rect(x + 1, TUBE_BOT, w - 2, 1, (176, 138, 82))

def draw_stand(cv, s):
    cv.rrect(X0, 68, X1 - X0 + 1, 22, 4, (92, 52, 28))
    cv.rect(X0 + 1, 69, X1 - X0 - 1, 1, (158, 100, 56))
    for k, (y, a) in enumerate(((74, 0.35), (79, 0.25), (84, 0.35))):                    # wood grain
        for i in range(7):
            x = X0 + 2 + int(viz_rand(i, k) * 100)
            cv.rrect(x, y + i % 2, 6 + int(viz_rand(i, k + 5) * 12), 1, 0.5, (50, 26, 14), a * 2)
    cv.rrect(29, 71, 103, 4, 2, (20, 10, 8))                                           # the neon seconds bar
    n = int(101 * (s["sec"] + 1) / 60.0)
    cv.rect(30, 72, n, 2, (255, 120, 28))
    cv.rect(29 + n, 72, 2, 2, CORE)
    for k in range(0, 101, 25):
        cv.rect(30 + k, 75, 1, 1, (200, 160, 100))
    w = text_width(s["plate"]) + 10
    cv.rrect(81 - w // 2, 76, w, 10, 2, (184, 148, 92))
    ctext(cv, s["plate"], 78, 1, (34, 20, 6), 81)

def render(s):
    cv = Canvas()
    lefts, w, dw, dh, top, colons = LAYOUT[len(s["chars"])]
    for x, ch in zip(lefts, s["chars"]):
        draw_tube(cv, x, w, ch, dw, dh, top)
    for cx in colons:
        ys = (top + dh - 2,) if s["date"] else (top + dh * 0.3, top + dh * 0.72)
        for yy in ys:
            r = 1.9 if len(s["chars"]) == 4 else 1.1
            cv.dot(cx, yy, r + 1.8, HALO, 0.28)
            cv.dot(cx, yy, r, CORE, 1.0 if s["colon"] else 0.3)
    draw_stand(cv, s)
    if s["dim"]:
        viz_shade(cv, 0.55)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- the app
def options(d):
    o = dict(DEFAULTS)
    for k in ("h24", "night"):
        if isinstance(d.get(k), bool):
            o[k] = d[k]
    if d.get("tubes") in (4, 6):
        o["tubes"] = int(d["tubes"])
    return o

def figures(t, tubes, h24):
    hour = t.hour if h24 else (t.hour % 12 or 12)
    text = ("%02d%02d" if h24 else "%2d%02d") % (hour, t.minute)
    return text + ("%02d" % t.second if tubes == 6 else "")

class App:
    def __init__(self, clock=datetime.datetime.now, mono=time.monotonic, persist=True, opts=None):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        saved = load_settings({"tubes": 0, "from": 0}) if persist else {"tubes": 0, "from": 0}
        keep = saved["from"] == self.opt["tubes"] and saved["tubes"] in LAYOUT
        self.tubes = saved["tubes"] if keep else self.opt["tubes"]
        self.date_until = 0.0
        self.next_opt = mono() + OPT_EVERY
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F13":
            self.date_until = 0.0 if self.mono() < self.date_until else self.mono() + DATE_S
        elif key == "F14":
            self.tubes = 10 - self.tubes
            if self.persist:
                save_settings({"tubes": self.tubes, "from": self.opt["tubes"]})
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            new = options(load_options(DEFAULTS))
            if new["tubes"] != self.opt["tubes"]:
                self.tubes = new["tubes"]
            self.opt, self.next_opt = new, now + OPT_EVERY
        t = self.clock()
        date = now < self.date_until
        plate = "%s %02d %s" % (WDAYS[t.weekday()], t.day, MONTHS[t.month - 1])
        if date:
            chars = ("%02d" % (t.year % 100) if self.tubes == 6 else "") + "%02d%02d" % (t.month, t.day)   # month first
            plate = "DATE %d" % t.year
        else:
            chars = figures(t, self.tubes, self.opt["h24"])
            since = t.second + t.microsecond / 1e6
            if since < ROLL_S:                             # just after the minute: changed figures spin into place
                before = figures(t - datetime.timedelta(seconds=since + 1), self.tubes, self.opt["h24"])
                left = 4 - int(since / ROLL_S * 4)
                chars = "".join(c if c == b or i >= 4 else str((int(c.strip() or 0) + left * 3 + i) % 10)
                                for i, (c, b) in enumerate(zip(chars, before)))
            if not self.opt["h24"]:
                plate += " AM" if t.hour < 12 else " PM"
        return dict(chars=chars, sec=t.second, plate=plate, date=date, colon=date or t.second % 2 == 0,
                    dim=self.opt["night"] and not 7 <= t.hour < 22)

def sample(chars, sec, plate="FRI 25 DEC", date=False, dim=False, colon=True):
    return dict(chars=chars, sec=sec, plate=plate, date=date, colon=colon, dim=dim)

def previews():
    return [("1_time.png", sample("1009", 24)),
            ("2_six.png", sample("214538", 38)),
            ("3_date.png", sample("1225", 47, "DATE 2026", True))]

def demo():
    start = datetime.datetime(2026, 12, 25, 9, 59, 56)
    t = [0.0]
    a = App(clock=lambda: start + datetime.timedelta(seconds=t[0]), mono=lambda: t[0], persist=False, opts={})
    frames = []
    for i in range(28):
        if i == 15:
            a.on_key("F13")                                # the date
        if i == 20:
            a.on_key("F13")
            a.on_key("F14")                                # six tubes
        frames.append(a.snapshot())
        t[0] += 0.5 if i < 15 else 1.0
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("keys are chord only", all(0x7C <= k <= 0x7F for k in KEYS), True)
    check("F12 is left alone", QUIT_KEY, False)
    D = datetime.datetime
    check("24 hour", figures(D(2026, 1, 1, 0, 5, 9), 6, True), "000509")
    check("12 hour", figures(D(2026, 1, 1, 0, 5), 4, False), "1205")
    check("12 hour blank", figures(D(2026, 1, 1, 13, 5), 4, False), " 105")
    now, t = [D(2026, 12, 25, 14, 30, 30)], [0.0]
    a = App(clock=lambda: now[0], mono=lambda: t[0], persist=False, opts={})
    s = a.snapshot()
    check("time", (s["chars"], s["plate"], s["dim"]), ("1430", "FRI 25 DEC", False))
    now[0] = D(2026, 12, 25, 15, 0, 0)
    spin = a.snapshot()["chars"]
    check("changed figures spin", spin[0] == "1" and spin[1:] != "500", True)
    now[0] = D(2026, 12, 25, 15, 0, 2)
    check("then settle", a.snapshot()["chars"], "1500")
    a.on_key("F13")
    s = a.snapshot()
    check("date", (s["chars"], s["plate"]), ("1225", "DATE 2026"))
    a.tubes = 6
    check("date on six tubes", a.snapshot()["chars"], "261225")
    a.tubes = 4
    t[0] = 9.0
    check("date ends by itself", a.snapshot()["chars"], "1500")
    a.on_key("F14")
    check("six tubes", a.snapshot()["chars"], "150002")
    a.on_key("F14")
    check("four again", a.tubes, 4)
    now[0] = D(2026, 12, 25, 23, 0, 30)
    check("dim at night", a.snapshot()["dim"], True)
    check("bad options", options({"h24": 1, "tubes": 5, "night": None}), DEFAULTS)
    black = bytes(3)
    for _, snap in previews() + [("", f) for f in demo()]:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    frames = demo()
    for f in frames:
        render(f)
    t0 = time.perf_counter()
    for f in frames:
        render(f)
    check("renders quickly", (time.perf_counter() - t0) / len(frames) < 0.08, True)
    print("nixie sim:", "ok" if ok else "FAIL")
    return ok
