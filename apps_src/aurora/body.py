"""ROG AZOTH II Aurora Watch -- the planetary Kp index as an aurora over your keyboard.

NOW: a curtain of northern lights whose height and brightness follow the current Kp, over a mountain skyline,
with a dial and the NOAA storm level (G1-G5). FORECAST: three-hour Kp bars for about the next day.
Kp is one number for the whole planet (0-9). It says how disturbed Earth's magnetic field is, not whether
an aurora can be seen where you are: that also depends on latitude, darkness and cloud.
Data: NOAA Space Weather Prediction Center, planetary K-index observed and forecast (no key).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS now / forecast   INS+ENTER fetch again (at most once a minute)   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar
# uses: net, viz
KEYS = {0x7C: "F13", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": "F16", "INS+1": "F13", "INS+2": None, "INS+3": None, "INS+BACKSPACE": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"
VIEWS = ("NOW", "FORECAST")
DEFAULTS = {"every": 15, "alert": 0}
PERIOD = 3 * 3600

def parse_time(text):
    """"2026-12-25 03:00:00" or "2026-12-25T03:00:00Z" (UTC) -> seconds since 1970."""
    s = str(text).strip().replace("T", " ").rstrip("Z")[:19]
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M:%S"))

def parse(data):
    """SWPC's list of objects (or the older table: rows under a header row) -> [(start, kp, kind, scale)] by time."""
    if not isinstance(data, list) or not data:
        raise ValueError("not a list")
    if isinstance(data[0], list):
        head = [str(h).strip().lower() for h in data[0]]
        data = [dict(zip(head, row)) for row in data[1:] if isinstance(row, list)]
    rows = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        low = {str(k).lower(): v for k, v in item.items()}
        try:
            start, kp = parse_time(low["time_tag"]), float(low["kp"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 <= kp <= 9:
            kind = str(low.get("observed") or "observed").lower()
            rows[start] = (start, kp, kind, str(low.get("noaa_scale") or ""))
    if not rows:
        raise ValueError("no Kp rows")
    return [rows[k] for k in sorted(rows)]

def storm(kp):
    """NOAA G scale number for a Kp value: 0 below storm level, 1..5 (5- counts as 5, and so on)."""
    return 5 if kp >= 9 else 4 if kp >= 7.67 else 3 if kp >= 6.67 else 2 if kp >= 5.67 else 1 if kp >= 4.67 else 0

def word(kp):
    g = storm(kp)
    return "G%d STORM" % g if g else "ACTIVE" if kp >= 4 else "UNSETTLED" if kp >= 3 else "QUIET"

def level_color(kp):
    return ((60, 220, 130) if kp < 3 else (190, 230, 80) if kp < 4 else (255, 200, 40) if kp < 4.67 else
            (255, 130, 30) if kp < 6.67 else (255, 60, 70) if kp < 8 else (230, 80, 255))

def current(rows, now):
    """Index of the three-hour period that holds `now` (or the last one that started before it); -1 if none did."""
    best = -1
    for i, r in enumerate(rows):
        if r[0] <= now:
            best = i
    return best

class App:
    def __init__(self, now=time.time, persist=True, opts=None, tz=None):
        self.now, self.persist, self.fixed, self.tz = now, persist, opts, tz
        saved = load_settings({"view": 0}) if persist else {"view": 0}
        self.view = saved["view"] % len(VIEWS)
        self.opts, self.read_at, self.hint_until = dict(DEFAULTS), 0.0, 0.0
        self.rows, self.at, self.err, self.poller, self.poked, self.armed = None, 0.0, "", None, 0.0, True
        self._options(True)
    def start(self):
        self.hint_until = time.monotonic() + 5
        self.poller = Poller(lambda: parse(http_json(URL)), self.opts["every"] * 60)
        self.poller.start()
    def stop(self):
        pass
    def _options(self, force=False):
        if self.fixed is not None:
            self.opts = dict(DEFAULTS, **self.fixed)
        elif self.persist and (force or time.monotonic() - self.read_at > 5):
            self.opts, self.read_at = load_options(DEFAULTS), time.monotonic()
        if self.opts["every"] not in (15, 30, 60):
            self.opts["every"] = 15
        if self.opts["alert"] not in (0, 4, 5, 6, 7):
            self.opts["alert"] = 0
    def on_key(self, key):
        if key == "F13":
            self.view = (self.view + 1) % len(VIEWS)
            if self.persist:
                save_settings({"view": self.view})
        elif key == "F16" and self.poller and time.monotonic() - self.poked > 60:
            self.poked = time.monotonic()
            self.poller.poke()
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        if self.poller:
            self.poller.every = self.opts["every"] * 60
            self.rows, self.at, self.err, _ = self.poller.get()
        now = self.now()
        s = {"view": VIEWS[self.view], "t": int(now), "hint": time.monotonic() < self.hint_until}
        i = current(self.rows, now) if self.rows else -1
        if i < 0:
            return dict(s, state="error" if self.err else "wait", err=self.err)
        start, kp, kind, scale = self.rows[i]
        tz = self.tz if self.tz is not None else time.localtime(now).tm_gmtoff
        ahead = [r for r in self.rows[i:] if r[0] < now + 24 * 3600]
        bars = [[int(((r[0] + tz) // 3600) % 24), round(r[1], 2), r[0] > start or r[2] == "predicted"]
                for r in self.rows[max(0, i - 2):i + 9]]
        old = now - self.at > max(3600, self.opts["every"] * 180) or now - start > 2 * PERIOD
        limit = self.opts["alert"]
        if limit and not old:
            if kp >= limit - 0.34 and self.armed:     # "5-" (4.67) counts as 5
                self.armed = False
                beep((660, 150), (880, 150), (1175, 300))
            elif kp < limit - 1:
                self.armed = True
        return dict(s, state="ok", kp=round(kp, 2), kind=kind, peak=round(max(r[1] for r in ahead), 2), bars=bars,
                    now_bar=i - max(0, i - 2), old=bool(old))

# ---------------------------------------------------------------- drawing
def curtain(cv, t, kp, base=52, dim=1.0):
    """Vertical rays hanging in folds: taller, brighter and more violet as Kp rises."""
    s = max(0.0, min(1.0, kp / 9.0))
    top_col = (255, 60, 110) if s >= 0.72 else (170, 80, 255)
    for layer, (lift, seed, speed, amp) in enumerate(((-13, 7, 0.23, 0.5), (0, 2, 0.41, 1.0))):
        for x in range(X0, X1 + 1):
            yb = base + lift + 6.0 * math.sin(x * 0.065 + t * speed + layer * 2) + 3.5 * math.sin(x * 0.17 - t * 0.6)
            ray = viz_noise(x / 2.4 + t * (0.55 if layer else -0.35), seed)
            fold = viz_noise(x / 13.0 - t * 0.22, seed + 1)
            h = 6.0 + (8 + 40 * s) * (0.35 + 0.65 * fold) * (0.6 + 0.4 * ray)
            power = min(1.0, (0.22 + 0.95 * s) * (0.35 + 0.95 * ray * ray + 0.25 * fold)) * amp * dim
            top = max(0, int(yb - h))
            for y in range(top, min(H, int(yb) + 2)):
                f = max(0.0, min(1.0, (yb - y) / h))
                col = (viz_mix((70, 255, 140), (30, 200, 190), f * 2.6) if f < 0.38 else
                       viz_mix((30, 200, 190), top_col, (f - 0.38) * 2.2))
                a = power * (1.0 - f) ** 1.15 if y <= yb - 1 else power * 0.5
                if y > yb - 3:
                    a = min(1.0, a * 1.35)            # the bright lower hem
                cv.blend(x, y, col, a)

def skyline(cv, t, kp):
    glow = viz_mix((6, 14, 20), (24, 64, 48), min(1.0, kp / 7.0))
    far = [(X0, 61), (33, 53), (45, 60), (62, 49), (79, 61), (96, 55), (109, 62), (124, 50), (X1 + 1, 60)]
    viz_poly(cv, far + [(X1 + 1, 86), (X0, 86)], glow)
    for px, py in ((33, 53), (62, 49), (124, 50)):    # snow caps catching the light
        viz_poly(cv, [(px, py), (px + 5, py + 4), (px + 2, py + 3), (px - 1, py + 5), (px - 5, py + 4)],
                 viz_mix((190, 205, 230), glow, 0.35))
    near = [(X0, 68), (38, 63), (58, 68), (84, 62), (112, 69), (X1 + 1, 64), (X1 + 1, 86), (X0, 86)]
    viz_poly(cv, near, (3, 6, 10))
    for x, h in ((113, 9), (118, 13), (124, 8), (134, 11)):    # pines
        viz_poly(cv, [(x, 68 - h), (x + 3.5, 69), (x - 3.5, 69)], (1, 3, 5))

def dial(cv, cx, cy, r, kp):
    """Nine arc segments for Kp 0-9 and a needle."""
    for i in range(9):
        col = level_color(i + 0.5)
        lit = kp > i + 0.15
        cv.ring(cx, cy, r, 4.5, col if lit else viz_mix(BLACK, col, 0.28), 1 / 18.0 - 0.006, 180 + 20 * i)
    a = math.radians(180 + 20 * max(0.0, min(9.0, kp)))
    cv.polyline([(cx, cy), (cx + (r - 6) * math.cos(a), cy + (r - 6) * math.sin(a))], 2.0, LABEL)
    cv.dot(cx, cy, 3.2, LABEL)
    cv.dot(cx, cy, 1.3, (20, 20, 30))

def render_now(cv, s):
    kp, t = s["kp"], s["t"]
    viz_vgrad(cv, ((1, 2, 10), (4, 12, 30)))
    viz_stars(cv, t * 0.6, 55, seed=11, area=(X0, 0, VIZ_W, 56))
    curtain(cv, t, kp)
    skyline(cv, t, kp)
    dial(cv, 47, 83, 21, kp)
    col = level_color(kp)
    text = "%.1f" % kp
    draw_smooth(cv, text, 74, 60, 16, LABEL, 0.18)
    draw_smooth(cv, "KP", 74 + smooth_width(text, 16, 0.18) + 3, 69, 7, LABEL2, 0.17)
    draw_smooth(cv, word(kp), 74, 78, 7, col, 0.17)
    draw_text(cv, "MAX 24H %.1f" % s["peak"], 23, 2, 1, (200, 215, 230))
    rtext(cv, "OLD" if s["old"] else "EST" if s["kind"] != "observed" else "", 137, 2, 1,
          SYS_ORANGE if s["old"] else LABEL2)

def render_forecast(cv, s):
    viz_vgrad(cv, ((2, 4, 14), (0, 0, 2)))
    curtain(cv, s["t"], s["kp"], base=34, dim=0.28)
    header(cv, "KP FORECAST", (120, 255, 180), "OLD" if s["old"] else "3H")
    top, bottom = 15, 74
    scale = (bottom - top - 7) / 9.0
    gy = int(bottom - 4.67 * scale)
    viz_dash(cv, 23, gy, 130, gy, (130, 90, 60), 2, 2)
    draw_text(cv, "G1", 126, gy - 9, 1, (255, 160, 80))
    bars = s["bars"][:11]
    for i, (hour, kp, future) in enumerate(bars):
        x = 23 + i * 9                                # eleven bars end left of the G1 label, however high they get
        h = max(2, int(kp * scale + 0.5))
        col = level_color(kp)
        here = i == s["now_bar"]
        if not future and not here:
            col = viz_mix(BLACK, col, 0.45)
        cv.rrect(x, bottom - h, 7, h, 2, col)
        if here:                                      # the frame of the current period pulses
            cv.rframe(x - 1, bottom - h - 1, 9, h + 2, 3, LABEL if s["t"] % 2 else GRAY1, 1.0)
        if i % 3 == s["now_bar"] % 3:
            ctext(cv, "%02d" % hour, 77, 1, LABEL if here else LABEL3, x + 3)
    peak = max(range(s["now_bar"], len(bars)), key=lambda i: bars[i][1])
    px = max(32, 26 + peak * 9)
    csmooth(cv, "%.1f" % bars[peak][1], bottom - int(bars[peak][1] * scale + 0.5) - 10, 7, LABEL, 0.18, px)

def trimmed(text, size, weight=0.17):
    """Cut a line that would leave the screen (error names can be long)."""
    while text and smooth_width(text, size, weight) > X1 - X0 - 3:
        text = text[:-1]
    return text

def render(s):
    cv = Canvas()
    if s["state"] != "ok":
        viz_vgrad(cv, ((1, 2, 10), (4, 12, 30)))
        viz_stars(cv, s["t"] * 0.6, 40, seed=11, area=(X0, 0, VIZ_W, 56))
        curtain(cv, s["t"], 1.5, dim=0.6)
        skyline(cv, s["t"], 1.5)
        csmooth(cv, "AURORA WATCH", 66, 9, LABEL, 0.17)
        csmooth(cv, trimmed("NO DATA: " + s["err"].upper(), 6) if s["state"] == "error" else "LOADING NOAA KP..", 79, 6,
                SYS_ORANGE if s["state"] == "error" else LABEL2, 0.17)
    elif s["view"] == "NOW":
        render_now(cv, s)
    else:
        render_forecast(cv, s)
    if s["hint"] and s["state"] == "ok":
        cv.rrect(22, 0 if s["view"] == "NOW" else 74, 117, 12, 4, (8, 10, 16))
        csmooth(cv, "%s %s" % (ins_label("F13", INS_KEYS), "FORECAST" if s["view"] == "NOW" else "NOW"),
                2 if s["view"] == "NOW" else 77, 7, LABEL2, 0.15)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (invented values)
T0 = 1798196400 + 1800                                # a fixed moment, 2026-12-25 11:00 UTC plus half an hour

def sample(values, now=T0, kind="estimated"):
    """Rows as parse() gives them: two past periods, the current one and the ones to come."""
    start = now - now % PERIOD
    return [(start + (i - 2) * PERIOD, v, "observed" if i < 2 else kind if i == 2 else "predicted", "")
            for i, v in enumerate(values)]

def _at(app, values, view="NOW", now=T0):
    app.rows, app.at, app.view, app.now = sample(values, T0), now, VIEWS.index(view), lambda: now
    return app.snapshot()

STORM = [3.33, 4.67, 7.0, 6.67, 5.67, 5.0, 4.0, 3.67, 3.0, 2.67, 2.33]
CALM = [1.67, 2.0, 1.33, 1.67, 2.33, 2.0, 1.67, 1.0, 1.33, 2.0, 2.33]
RISING = [2.33, 3.0, 3.67, 4.33, 5.33, 6.33, 5.67, 4.67, 4.0, 3.33, 3.0]

def previews():
    a = App(persist=False, opts={}, tz=8 * 3600)
    return [("1_storm.png", _at(a, STORM)), ("2_forecast.png", _at(a, RISING, "FORECAST")),
            ("3_quiet.png", _at(a, CALM, now=T0 + 7))]

def demo():
    a = App(persist=False, opts={}, tz=8 * 3600)
    frames = []
    for i, kp in enumerate((1.33, 1.67, 2.33, 3.33, 4.0, 4.67, 5.67, 6.33, 7.0, 7.33, 7.0, 6.67)):
        frames.append(_at(a, [1.0, 1.33, kp] + RISING[3:], now=T0 + i))
    frames += [_at(a, STORM, "FORECAST", T0 + 12 + i) for i in range(6)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7F], False))
    table = [["time_tag", "kp", "observed", "noaa_scale"], ["2026-12-25 09:00:00", "4.67", "observed", "G1"],
             ["2026-12-25 12:00:00", "5.33", "predicted", None], ["bad", "x", "", None]]
    objs = [{"time_tag": "2026-12-25T09:00:00", "Kp": 4.67, "observed": "observed"}, {"time_tag": "2026-12-25T12:00:00"}]
    rows = parse(table)
    check("table form", [(r[1], r[2]) for r in rows], [(4.67, "observed"), (5.33, "predicted")])
    check("object form", [r[1] for r in parse(objs)], [4.67])
    check("utc", rows[0][0], 1798189200)
    # the live answer's shape (checked 2026-12-25): objects, a "T" time without zone, noaa_scale null below G1
    live = parse([{"time_tag": "2026-12-25T00:00:00", "kp": 3.33, "observed": "observed", "noaa_scale": None},
                  {"time_tag": "2026-12-25T03:00:00", "kp": 5.67, "observed": "estimated", "noaa_scale": "G2"},
                  {"time_tag": "2026-12-26T00:00:00", "kp": 2.00, "observed": "predicted", "noaa_scale": None}])
    check("live shape", [r[1:] for r in live], [(3.33, "observed", ""), (5.67, "estimated", "G2"), (2.0, "predicted", "")])
    check("live time and scale", (live[0][0], storm(live[1][1])), (1798156800, 2))
    def label_dots(values):                           # pixels of the orange "G1" left after the bars are drawn
        cv = render(dict(_at(App(persist=False, opts={}, tz=0), values, "FORECAST"), hint=False))
        return sum(bytes(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]) == bytes((80, 160, 255))
                   for y in range(38, 46) for x in range(125, X1 + 1))
    check("G1 label not under a storm bar", label_dots([1.0] * 9 + [9.0, 9.0]), label_dots([1.0] * 11))
    check("G1 label drawn", label_dots([1.0] * 11) > 8, True)
    for bad in ([], {}, [["time_tag", "kp"]], [{"time_tag": "2026-12-25 00:00:00", "kp": 12}]):
        try:
            parse(bad); check("bad data " + str(bad), "accepted", "error")
        except ValueError:
            pass
    check("storm levels", [storm(v) for v in (4.33, 4.67, 5.67, 6.67, 7.67, 8.67, 9)], [0, 1, 2, 3, 4, 4, 5])
    check("words", [word(v) for v in (1, 3, 4.33, 5)], ["QUIET", "UNSETTLED", "ACTIVE", "G1 STORM"])
    check("current", (current(rows, rows[0][0] - 1), current(rows, rows[1][0] + 5)), (-1, 1))
    a = App(persist=False, opts={}, tz=0)
    a.now = lambda: T0
    s = a.snapshot()
    check("waiting", s["state"], "wait")
    render(s)
    a.err = "URLError"
    s = a.snapshot(); check("error", s["state"], "error"); render(s)
    s = _at(a, STORM)
    check("now value", (s["kp"], s["peak"], s["now_bar"], s["old"]), (7.0, 7.0, 2, False))
    a.at = T0 - 8000
    check("stale", a.snapshot()["old"], True)
    a.on_key("F13"); check("view", VIEWS[a.view], "FORECAST")
    for kp in (0.0, 2.0, 4.0, 5.0, 7.0, 9.0):
        for view in VIEWS:
            cv = render(dict(_at(a, [kp] * 11, view), hint=kp == 5.0, old=kp == 2.0))
            side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                       for k in range(3))
            check("side strips black %s %s" % (view, kp), side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("aurora sim:", "ok" if ok else "FAILED")
    return ok
