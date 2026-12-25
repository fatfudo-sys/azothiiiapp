"""ROG AZOTH II Atmospheric CO2 -- the Mauna Loa record on your keyboard.

TREND: the latest monthly mean in ppm over the whole record since 1958, painted as yearly stripes from cool to hot,
with a cursor that walks through the years. SEASONS: the last five years, the yearly saw-tooth of plant growth.
DOTS: one dot for each ppm; grey is the pre-industrial level of about 280, the coloured ones were added since.
Data: NOAA Global Monitoring Laboratory, Mauna Loa monthly mean CO2 (public, no key), fetched twice a day.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+ENTER fetch again (at most once a minute)   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: net, viz
KEYS = {0x7C: "F13", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": "F16", "INS+1": "F13", "INS+2": None, "INS+3": None, "INS+BACKSPACE": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
URL = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_mm_mlo.csv"
VIEWS = ("TREND", "SEASONS", "DOTS")
DEFAULTS = {"since": 1990}
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PRE = 280                                             # ppm before industry, the usual round figure
HEAT = ((60, 130, 210), (120, 195, 215), (245, 224, 150), (250, 150, 50), (222, 55, 45), (135, 12, 62))

def parse(text):
    """NOAA's CSV (comment lines, then year,month,decimal date,average,deseasonalized,...) ->
    [[year, month, average, deseasonalized], ...]. Missing values (negative) are left out."""
    rows, cols = [], {"year": 0, "month": 1, "average": 3, "deseasonalized": 4}
    for line in str(text).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if not parts[0].isdigit():                    # the header line names the columns
            names = [p.lower() for p in parts]
            if "year" in names and "average" in names:
                cols = {k: names.index(k) if k in names else v for k, v in cols.items()}
            continue
        try:
            y, m = int(parts[cols["year"]]), int(parts[cols["month"]])
            v = float(parts[cols["average"]])
            d = float(parts[cols["deseasonalized"]])
        except (ValueError, IndexError):
            continue
        if 1950 <= y <= 2200 and 1 <= m <= 12 and 200 < v < 1000:
            rows.append([y, m, round(v, 2), round(d, 2) if 200 < d < 1000 else round(v, 2)])
    if len(rows) < 24:
        raise ValueError("too few rows")
    return rows

def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(600_001)
    if len(data) > 600_000:
        raise ValueError("response too large")
    return parse(data.decode("utf-8", "replace"))

def summary(rows, since):
    """What the pages need, small enough to compare between frames."""
    years = {}
    for y, m, v, d in rows:
        years.setdefault(y, []).append(d)
    yearly = [[y, round(sum(v) / len(v), 1)] for y, v in sorted(years.items())]
    y, m, v, d = rows[-1]
    ago = [r for r in rows if r[0] == y - 1 and r[1] == m]
    then = dict(yearly).get(since)
    return {"latest": v, "month": "%s %d" % (MONTHS[m - 1], y), "yoy": round(v - ago[0][2], 1) if ago else None,
            "years": yearly, "last": [[r[1], r[2], r[3]] for r in rows[-60:]],
            "since": since, "rise": round(d - then, 1) if then else None}

class App:
    def __init__(self, now=time.time, persist=True, opts=None):
        self.now, self.persist, self.fixed = now, persist, opts
        saved = load_settings({"view": 0, "rows": []}) if persist else {"view": 0, "rows": []}
        self.view = saved["view"] % len(VIEWS)
        self.rows = saved["rows"] if self._sound(saved["rows"]) else []
        self.opts, self.read_at, self.hint_until, self.err = dict(DEFAULTS), 0.0, 0.0, ""
        self.poller, self.poked, self.saved_ver, self.cache = None, 0.0, 0, (None, None)
        self._options(True)
    def _sound(self, rows):
        def good(r):
            return (type(r) is list and len(r) == 4 and type(r[0]) is int and 1950 <= r[0] <= 2200
                    and type(r[1]) is int and 1 <= r[1] <= 12
                    and all(type(v) in (int, float) and 200 < v < 1000 for v in r[2:]))
        return len(rows) >= 24 and all(good(r) for r in rows)
    def start(self):
        self.hint_until = time.monotonic() + 5
        self.poller = Poller(fetch, 12 * 3600, retry=300)
        self.poller.start()
    def stop(self):
        pass
    def _options(self, force=False):
        if self.fixed is not None:
            self.opts = dict(DEFAULTS, **self.fixed)
        elif self.persist and (force or time.monotonic() - self.read_at > 5):
            self.opts, self.read_at = load_options(DEFAULTS), time.monotonic()
    def _save(self):
        if self.persist:
            save_settings({"view": self.view, "rows": self.rows})
    def on_key(self, key):
        if key == "F13":
            self.view = (self.view + 1) % len(VIEWS)
            self._save()
        elif key == "F16" and self.poller and time.monotonic() - self.poked > 60:
            self.poked = time.monotonic()
            self.poller.poke()
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        if self.poller:
            data, _, self.err, ver = self.poller.get()
            if data and data is not self.rows:
                self.rows = data
                self._save()
        try:
            since = max(1959, min(2100, int(self.opts["since"])))
        except (ValueError, OverflowError):           # NaN or infinity in the settings file
            since = DEFAULTS["since"]
        s = {"view": VIEWS[self.view], "t": int(self.now()), "hint": time.monotonic() < self.hint_until}
        if not self.rows:
            return dict(s, state="error" if self.err else "wait", err=self.err)
        key = (id(self.rows), len(self.rows), since)
        if self.cache[0] != key:
            self.cache = (key, summary(self.rows, since))
        return dict(s, state="ok", cached=bool(self.err), **self.cache[1])

# ---------------------------------------------------------------- drawing
def heat(v):
    return viz_ramp(HEAT, (v - 310.0) / (440.0 - 310.0))

def render_trend(cv, s):
    years, t = s["years"], s["t"]
    n = len(years)
    lo, hi = 296.0, max(s["latest"], years[-1][1]) + 4
    top, base = 28, 85
    def level(v):
        return base - (base - top) * max(0.0, min(1.0, (v - lo) / (hi - lo)))
    for x in range(X0, X1 + 1):
        f = (x - X0) / float(X1 - X0) * (n - 1)
        i = int(f)
        a, b = years[i][1], years[min(n - 1, i + 1)][1]
        y = level(a + (b - a) * (f - i))
        col = heat(years[int(f + 0.5)][1])
        if int(f + 0.5) % 2:
            col = viz_mix(col, BLACK, 0.22)           # neighbouring years differ: stripes
        for yy in range(int(y), H):
            cv.blend(x, yy, col, 1.0 if yy > y else 1 - (y - int(y)))
        cv.blend(x, int(y), LABEL, 0.7)
    step = (t * 3) % (n + 18)
    if step < n:
        x = int(X0 + step / float(n - 1) * (X1 - X0))
        y = int(level(years[step][1]))
        cv.rect(x, y, 1, H - y, LABEL)
        cv.dot(x + 0.5, y, 2.6, LABEL)
        label = "%d  %d" % (years[step][0], int(years[step][1] + 0.5))
        w = text_width(label) + 6
        bx = max(X0 + 1, min(X1 - w, x - w // 2))
        by = max(24, y - 15)
        cv.rrect(bx, by, w, 11, 4, (12, 12, 16), 0.92)
        draw_text(cv, label, bx + 3, by + 2, 1, LABEL)
    else:
        cv.dot(X1 - 2, level(years[-1][1]), 3.5 if t % 2 else 2.5, LABEL)
    draw_smooth(cv, "%.1f" % s["latest"], 23, 3, 18, LABEL, 0.17)
    rsmooth(cv, "PPM CO2", 137, 3, 8, (250, 160, 70), 0.17)
    rtext(cv, s["month"], 137, 14, 1, LABEL2)

def render_season(cv, s):
    last, t = s["last"], s["t"]
    mint = (90, 235, 205)
    viz_vgrad(cv, ((0, 16, 20), (0, 4, 8)))
    header(cv, "SEASONS", mint, "CACHED" if s["cached"] else "5 YEARS", SYS_ORANGE if s["cached"] else LABEL2)
    values = [r[1] for r in last]
    lo, hi = min(values) - 1.0, max(values) + 1.0
    def pt(i, v):
        return 25 + i * 109.0 / max(1, len(last) - 1), 62 - 43 * (v - lo) / (hi - lo)
    pts = [pt(i, r[1]) for i, r in enumerate(last)]
    for i in range(1, len(last)):
        if last[i][0] == 1:                           # January: a faint year line
            viz_dash(cv, int(pts[i][0]), 16, int(pts[i][0]), 64, (24, 60, 66), 2, 2)
    for i, (x, y) in enumerate(pts):
        cv.polyline([(x, y), (x, 64)], 1.0, mint, 0.16)
    cv.polyline([pt(i, r[2]) for i, r in enumerate(last)], 1.0, (255, 190, 90), 0.85)
    cv.polyline(pts, 1.7, mint)
    i = (t * 2) % len(last)
    x, y = pts[i]
    cv.dot(x, y, 4.4, mint, 0.35)
    cv.dot(x, y, 2.4, LABEL)
    draw_text(cv, "%s %.1f" % (MONTHS[last[i][0] - 1], last[i][1]), 23, 67, 1, LABEL)
    if s["rise"] is not None:
        rtext(cv, "%+d SINCE %d" % (math.floor(s["rise"] + 0.5), s["since"]), 137, 77, 1, (255, 190, 90))

def render_dots(cv, s):
    t, total = s["t"], int(s["latest"] + 0.5)
    shown = PRE + int((total - PRE) * min(1.0, (t % 24) / 8.0))
    cv.rect(X0, 0, VIZ_W, H, (6, 6, 10))
    draw_text(cv, "CACHED" if s["cached"] else "1 DOT = 1 PPM", 23, 2, 1, SYS_ORANGE if s["cached"] else LABEL2)
    rtext(cv, str(shown), 137, 2, 1, (255, 150, 50))
    for i in range(min(total, 29 * 16)):
        x, y = 23 + (i % 29) * 4, 72 - (i // 29) * 4          # filled from the bottom up
        if i < PRE:
            cv.rect(x, y, 3, 3, (70, 78, 96))
        elif i < shown:
            glow = viz_noise(i * 0.37 + t * 0.9, 3)
            cv.rect(x, y, 3, 3, viz_mix((200, 60, 30), (255, 200, 80), glow))
    draw_text(cv, "GREY %d" % PRE, 23, 78, 1, (140, 150, 172))
    rtext(cv, "+%d ADDED" % max(0, total - PRE), 137, 78, 1, (255, 150, 50))

def render(s):
    cv = Canvas()
    if s["state"] != "ok":
        for i in range(70):                           # drifting molecules while there is nothing to show
            x = X0 + (viz_rand(i, 1) * VIZ_W + s["t"] * (2 + i % 5)) % VIZ_W
            cv.dot(x, 4 + viz_rand(i, 2) * 56, 1.2, (110, 190, 210), 0.6)
        csmooth(cv, "CO2", 22, 22, LABEL, 0.17)
        note = "NO DATA: " + s["err"].upper() if s["state"] == "error" else "LOADING NOAA DATA.."
        while smooth_width(note, 7, 0.16) > X1 - X0 - 3:          # a long error name is cut, not clipped
            note = note[:-1]
        csmooth(cv, note, 68, 7,
                SYS_ORANGE if s["state"] == "error" else LABEL2, 0.16)
        viz_clip(cv)
        return cv
    {"TREND": render_trend, "SEASONS": render_season, "DOTS": render_dots}[s["view"]](cv, s)
    if s["cached"] and s["view"] == "TREND":          # the other views say it in their top line
        cv.rrect(23, 24, 41, 11, 4, (30, 18, 4), 0.95)
        draw_text(cv, "CACHED", 26, 26, 1, SYS_ORANGE)
    if s["hint"]:
        cv.rrect(22, 74, 117, 12, 4, (10, 10, 14))
        footer(cv, "%s NEXT VIEW" % ins_label("F13", INS_KEYS))
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (a smooth invented curve, not NOAA data)
def sample_rows():
    season = (0.4, 1.3, 2.1, 3.0, 3.5, 2.7, 1.0, -1.2, -2.8, -3.0, -1.9, -0.7)
    rows = []
    for k in range(816):
        y, m = 1958 + (k + 2) // 12, (k + 2) % 12 + 1
        x = k / 12.0
        trend = 315.0 + 0.75 * x + 0.0140 * x * x
        rows.append([y, m, round(trend + season[m - 1], 2), round(trend, 2)])
    return rows

def _at(app, view, t):
    app.view, app.now = VIEWS.index(view), lambda: t
    return app.snapshot()

def previews():
    a = App(persist=False, opts={})
    a.rows = sample_rows()
    return [("1_trend.png", _at(a, "TREND", 14)), ("2_seasons.png", _at(a, "SEASONS", 25)),
            ("3_dots.png", _at(a, "DOTS", 17))]

def demo():
    a = App(persist=False, opts={})
    a.rows = sample_rows()
    frames = [_at(a, "TREND", i) for i in (1, 4, 7, 10, 13, 16, 19, 22, 23, 24)]
    frames += [_at(a, "SEASONS", t) for t in (3, 8, 13, 18, 23, 28)]
    frames += [_at(a, "DOTS", 24 + i) for i in (0, 1, 2, 4, 6, 8, 9)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7F], False))
    head = "# comment\n#\nyear,month,decimal date,average,deseasonalized,ndays,sdev,unc\n"
    body = "".join("%d,%d,%d.5,%.2f,%.2f,30,0.3,0.1\n" % (2000 + i // 12, i % 12 + 1, 2000 + i // 12, 370 + i * 0.2,
                                                          369 + i * 0.2) for i in range(36))
    rows = parse(head + body + "2003,1,2003.04,-99.99,-99.99,0,-9.99,-0.99\nnot,a,row\n")
    check("parsed", (len(rows), rows[0], rows[-1][:2]), (36, [2000, 1, 370.0, 369.0], [2002, 12]))
    # the live file's shape (checked 2026-12-25): a long "#" preamble, this header, then rows from March 1958 on;
    # the early Scripps rows carry -1 / -9.99 / -0.99 for the day count and errors, which are not the CO2 value
    live = ("# --------------------------------------------------------------------\n# USE OF NOAA GML DATA\n#\n"
            "# NOTE: measurements were suspended, see the text\n#\n"
            "year,month,decimal date,average,deseasonalized,ndays,sdev,unc\n")
    live += "".join("1958,%d,1958.%04d,315.71,314.44,-1,-9.99,-0.99\n" % (m, m * 800) for m in range(3, 13))
    live += "".join("%d,%d,%d.5000,%.2f,%.2f,25,0.55,0.21\n" % (y, m, y, 420 + m / 10.0, 421 + m / 10.0)
                    for y in (2025, 2026) for m in range(1, 13))
    got = parse(live)
    check("live shape", (len(got), got[0], got[-1]), (34, [1958, 3, 315.71, 314.44], [2026, 12, 421.2, 422.2]))
    s = summary(got, 1958)
    check("live shape pages", (s["latest"], s["month"], s["yoy"], s["rise"]), (421.2, "DEC 2026", 0.0, 107.8))
    for bad in ("", "<html>nope</html>", head):
        try:
            parse(bad); check("bad text", "accepted", "error")
        except ValueError:
            pass
    check("saved rows", [App(persist=False, opts={})._sound(x) for x in (
        rows, [{"a": 1, "b": 2, "c": 3, "d": 4}] * 30, [["x", 1.5, 300, "y"]] + rows, rows[:3])], [True, False, False, False])
    for v in (float("nan"), float("inf")):
        odd = App(persist=False, opts={"since": v})
        odd.rows = rows
        check("odd since %s" % v, odd.snapshot()["since"], 1990)
    s = summary(rows, 2000)
    check("latest", (s["latest"], s["month"], s["yoy"], s["rise"]), (377.0, "DEC 2002", 2.4, 5.9))
    check("unknown since year", summary(rows, 1970)["rise"], None)
    a = App(persist=False, opts={})
    a.now = lambda: 5
    s = a.snapshot(); check("waiting", s["state"], "wait"); render(s)
    a.err = "URLError"
    s = a.snapshot(); check("error", s["state"], "error"); render(s)
    a.on_key("F13"); check("view", VIEWS[a.view], "SEASONS")
    a.rows = sample_rows()
    check("sample is plausible", 420 < a.snapshot()["latest"] < 440, True)
    for view in VIEWS:
        for t in (0, 3, 9, 23, 100, 289):
            cv = render(dict(_at(a, view, t), hint=t == 9, cached=t == 100))
            side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                       for k in range(3))
            check("side strips black %s %d" % (view, t), side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("co2 sim:", "ok" if ok else "FAILED")
    return ok
