"""ROG AZOTH II Population Clock.

An ESTIMATE of the world's population, ticking over a slowly turning globe. It is worked out on this PC from a
published base figure and yearly births and deaths; nothing is measured live and nothing is downloaded.
Base (UN World Population Prospects 2024, medium variant, as reproduced by public statistics sites):
8,231,613,070 people on 1 July 2025 (UTC); 132,399,173 births and 63,135,984 deaths a year. All of it can be changed on
the store page. The further the date is from the base, the further the real figure may be from this one.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS next page (count / today / next milestone)   INS+ESC quit. Ctrl+Alt+Q or the store's stop button quit too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, datetime
# uses: viz
KEYS = {0x7C: "F13"}                                  # chord-only name: the keyboard has no F13, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13"}

BASE, BASE_DATE = 8_231_613_070, "2025-07-01"
BIRTHS, DEATHS = 132_399_173, 63_135_984              # a year
DEFAULTS = {"base": BASE, "date": BASE_DATE, "births": BIRTHS, "deaths": DEATHS}
YEAR_S = 365.25 * 86400
STEP = 100_000_000                                    # milestones are the hundred millions
PAGES = 3
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

# ---------------------------------------------------------------- the estimate
def parse_date(s):
    """"YYYY-MM-DD" -> seconds since 1970 at 00:00 UTC, or None."""
    try:
        d = datetime.datetime.strptime(s.strip(), "%Y-%m-%d")
    except (ValueError, AttributeError):
        return None
    return calendar.timegm(d.timetuple()) if 1950 <= d.year <= 2100 else None

def settings(opt):
    """Store options -> a usable model; anything odd falls back to the built-in figure."""
    def num(key, lo, hi):
        v = opt.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else DEFAULTS[key]
    base, at = num("base", 1e9, 2e10), parse_date(opt.get("date", ""))
    if at is None:                                     # a base figure without its date means nothing: both built in
        base, at = BASE, parse_date(BASE_DATE)
    return {"base": float(base), "at": at, "births": float(num("births", 0, 5e8)), "deaths": float(num("deaths", 0, 5e8))}

def population(m, now):
    return max(0.0, m["base"] + (m["births"] - m["deaths"]) * (now - m["at"]) / YEAR_S)   # odd options: never below 0

def today(m, now):
    """(born, died) since 00:00 UTC, at the yearly average."""
    s = now % 86400
    return int(m["births"] * s / YEAR_S), int(m["deaths"] * s / YEAR_S)

def milestone(m, now):
    """(next hundred-million mark, when the estimate reaches it or None, share of the way from the last mark)."""
    p = population(m, now)
    target = (int(p // STEP) + 1) * STEP
    rate = (m["births"] - m["deaths"]) / YEAR_S
    when = now + (target - p) / rate if rate > 0 else None
    return target, when, (p - (target - STEP)) / STEP

def month_year(ts):
    if not ts < 7258118400:                            # 2200 and beyond: datetime cannot even hold the far ones
        return "LATER"
    d = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=ts)
    return "%s %d" % (MONTHS[d.month - 1], d.year)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, options=None, persist=True):
        self.now, self.persist = now, persist
        self.fixed = options
        self.page, self.read_at, self.model = 0, -1e9, settings(dict(DEFAULTS, **(options or {})))

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key == "F13":
            self.page = (self.page + 1) % PAGES

    def snapshot(self):
        now = self.now()
        if self.persist and self.fixed is None and not 0 <= now - self.read_at < 5:
            self.read_at, self.model = now, settings(load_options(DEFAULTS))
        t, m = int(now), self.model
        born, died = today(m, t)
        s = {"page": self.page, "t": t, "pop": int(population(m, t))}
        if self.page == 1:
            s.update(born=born, died=died, hm="%02d:%02d" % (t % 86400 // 3600, t % 3600 // 60))
        elif self.page == 2:
            target, when, frac = milestone(m, t)
            s.update(target=target, when=month_year(when) if when else "NOT GROWING",
                     days=int((when - t) / 86400) if when else -1, frac=round(frac, 4))
        return s

# ---------------------------------------------------------------- the globe
# Coarse outlines (longitude, latitude): enough to recognise the continents on a disc 124 pixels wide.
LAND = (
    ((-168, 65), (-156, 71), (-125, 70), (-95, 69), (-80, 73), (-62, 60), (-55, 52), (-66, 45), (-75, 36), (-81, 25),
     (-83, 29), (-90, 30), (-97, 27), (-97, 20), (-87, 21), (-88, 16), (-83, 10), (-78, 8), (-86, 12), (-105, 20),
     (-115, 30), (-124, 40), (-125, 49), (-135, 58), (-150, 60), (-166, 55)),
    ((-55, 60), (-43, 60), (-20, 70), (-18, 81), (-35, 84), (-62, 82), (-72, 77), (-56, 70)),
    ((-80, 9), (-71, 12), (-60, 10), (-50, 0), (-35, -6), (-39, -15), (-48, -26), (-58, -36), (-65, -42), (-68, -54),
     (-74, -50), (-72, -30), (-70, -18), (-81, -5)),
    ((-17, 15), (-13, 28), (-6, 36), (10, 37), (20, 31), (32, 31), (35, 27), (43, 12), (51, 12), (40, -3), (40, -16),
     (35, -25), (27, -34), (18, -34), (12, -18), (9, -1), (9, 5), (-8, 4)),
    ((-10, 37), (-9, 43), (-1, 46), (-5, 48), (3, 51), (8, 54), (9, 57), (13, 55), (20, 55), (30, 60), (22, 60),
     (18, 63), (12, 56), (5, 59), (5, 62), (15, 69), (28, 71), (45, 68), (70, 73), (105, 77), (140, 73), (180, 69),
     (180, 65), (163, 60), (156, 51), (142, 54), (130, 43), (126, 35), (121, 40), (122, 31), (110, 20), (106, 9),
     (100, 13), (104, 1), (98, 8), (94, 17), (90, 22), (80, 15), (77, 8), (72, 20), (66, 25), (57, 25), (50, 30),
     (48, 30), (56, 26), (60, 22), (52, 16), (43, 13), (35, 28), (36, 36), (27, 37), (27, 41), (23, 37), (19, 42),
     (13, 45), (18, 40), (16, 38), (9, 44), (3, 43), (-2, 37)),
    ((-6, 50), (1, 51), (0, 54), (-2, 58), (-6, 58), (-3, 54), (-5, 52)),
    ((130, 31), (136, 34), (141, 36), (142, 40), (145, 44), (140, 44), (139, 37), (131, 34)),
    ((95, 6), (100, 3), (106, -4), (104, -6), (99, 0)), ((109, 1), (117, 7), (119, 1), (115, -4), (110, -3)),
    ((105, -6), (115, -8), (114, -9), (106, -8)), ((131, -1), (141, -3), (150, -10), (141, -9)),
    ((113, -22), (122, -17), (131, -12), (137, -12), (142, -11), (146, -19), (153, -28), (150, -37), (140, -38),
     (131, -32), (115, -34)),
    ((44, -25), (47, -25), (50, -15), (49, -12), (44, -17)),
)
CELL = 3                                               # degrees per cell of the land grid

def inside(poly, x, y):
    odd = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            odd = not odd
    return odd

def land_grid(cache={}):
    """Rows (north to south) of bytes, 1 = land, built once."""
    if "g" not in cache:
        cols, rows = 360 // CELL, 180 // CELL
        g = [bytearray(cols) for _ in range(rows)]
        for poly in LAND:
            lons, lats = [p[0] for p in poly], [p[1] for p in poly]
            for j in range(int((90 - max(lats)) // CELL), min(rows, int((90 - min(lats)) // CELL) + 1)):
                lat = 90 - (j + 0.5) * CELL
                for i in range(int((min(lons) + 180) // CELL), min(cols, int((max(lons) + 180) // CELL) + 1)):
                    if inside(poly, -180 + (i + 0.5) * CELL, lat):
                        g[j][i] = 1
        for j in range(rows - 20 // CELL, rows):       # Antarctica
            g[j][:] = b"\x01" * cols
        cache["g"] = g
    return cache["g"]

GX, GY, GR, TILT = 80, 93, 62, -28.0                   # the globe: centre below the screen, seen from 28 S

def globe_table(cache={}):
    """For every pixel of the visible cap: (x, y, land grid row, longitude offset, brightness)."""
    if "t" not in cache:
        out, p0 = [], math.radians(TILT)
        for y in range(GY - GR, H):
            for x in range(X0, X1 + 1):
                nx, ny = (x + 0.5 - GX) / GR, (GY - y - 0.5) / GR
                d = nx * nx + ny * ny
                if d >= 1:
                    continue
                nz = math.sqrt(1 - d)
                lat = math.degrees(math.asin(max(-1.0, min(1.0, ny * math.cos(p0) + nz * math.sin(p0)))))
                lon = math.degrees(math.atan2(nx, nz * math.cos(p0) - ny * math.sin(p0)))
                light = max(0.45, min(1.2, 0.65 + 0.6 * nz - 0.15 * nx))
                out.append((x, y, min(180 // CELL - 1, int((90 - lat) / CELL)), lon, light))
        cache["t"] = out
    return cache["t"]

SEA, SOIL, ICE = (16, 62, 128), (58, 168, 108), (214, 232, 240)
_shades = {}

def shade(c, k):
    key = (c, int(k * 20))
    v = _shades.get(key)
    if v is None:
        v = _shades[key] = tuple(min(255, int(q * key[1] / 20.0)) for q in c)
    return v

def draw_globe(cv, turn, births=0, seed=0):
    """The turning globe with a thin glow; `births` little lights appear on its land (picked by `seed`)."""
    g, cols, land = land_grid(), 360 // CELL, []
    for x, y, j, lon, k in globe_table():
        on = g[j][int((lon + turn + 180) % 360) // CELL]
        cv.pset(x, y, shade((ICE if j < 8 else SOIL) if on else SEA, k))
        if on and k > 0.55 and y < H - 2:
            land.append((x, y))
    for r, a in ((GR + 0.6, 0.75), (GR + 1.8, 0.35), (GR + 3.0, 0.15)):
        for i in range(-150, -29):
            v = math.radians(i * 1.0)
            x, y = int(GX + r * math.cos(v)), int(GY + r * math.sin(v))
            if X0 <= x <= X1:
                cv.blend(x, y, (110, 200, 255), a)
    for i in range(births if land else 0):
        x, y = land[int(viz_rand(seed * 11 + i, 5) * len(land))]
        cv.dot(x + 0.5, y + 0.5, 3.2, SYS_YELLOW, 0.3)
        cv.rect(x - 1, y - 1, 2, 2, (255, 244, 170))

def group(n):
    return format(int(n), ",")

def draw_counter(cv, n, y):
    """The big figure in fixed cells so it does not jump; the three digits that keep moving are tinted."""
    s = group(n)
    total = sum(c != "," for c in s)
    size, cell, gap = (13, 10, 4) if total <= 10 else (11, 9, 3)     # eleven digits still fit the safe area
    w = sum(gap if c == "," else cell for c in s) - 1
    x, seen = CX - w // 2, 0
    for c in s:
        if c == ",":
            draw_smooth(cv, c, x, y, size, GRAY1, 0.17)
            x += gap
            continue
        col = SYS_YELLOW if seen >= total - 3 else LABEL
        draw_smooth(cv, c, x + (cell - 1 - smooth_width(c, size, 0.18)) // 2, y, size, col, 0.18)
        x += cell
        seen += 1

def person(cv, x, y, c):
    cv.dot(x, y, 2.6, c)
    cv.rrect(int(x) - 4, int(y) + 4, 8, 6, 3, c)

def render(s):
    cv = Canvas()
    t, page = s["t"], s["page"]
    if page == 0:
        viz_stars(cv, t, 34, seed=8, area=(X0, 20, 119, 40))
        draw_globe(cv, -5.0 * (t % 72), 4, t)         # features drift eastwards, one turn in 72 s
        draw_counter(cv, s["pop"], 3)
        csmooth(cv, "PEOPLE - ESTIMATE", 20, 7, SYS_CYAN, 0.16)
    elif page == 1:
        draw_smooth(cv, "TODAY", L, 3, 9, LABEL, 0.18)
        rsmooth(cv, "%s UTC" % s["hm"], R, 3, 8, LABEL2)
        for y, name, value, c in ((14, "BORN", s["born"], SYS_GREEN), (37, "DIED", s["died"], (150, 140, 220))):
            cv.rrect(L, y, R - L + 1, 21, 6, GRAY6)
            person(cv, L + 9, y + 6, c)
            draw_smooth(cv, name, L + 18, y + 7, 7, c, 0.17)
            rsmooth(cv, group(value), R - 4, y + 5, 11, LABEL, 0.17)
        rsmooth(cv, "+" + group(max(0, s["born"] - s["died"])), R - 4, 61, 10, SYS_YELLOW, 0.17)
        draw_smooth(cv, "NET", L + 4, 63, 7, LABEL2, 0.16)
        csmooth(cv, "ESTIMATE", 76, 7, GRAY1, 0.15)
    else:
        viz_stars(cv, t, 26, seed=12)
        cx, cy = 80, 40
        cv.ring(cx, cy, 33, 6, GRAY5)
        cv.ring(cx, cy, 33, 6, SYS_CYAN, max(0.01, s["frac"]))
        v = math.radians(-90 + 360 * s["frac"])
        cv.dot(cx + 33 * math.cos(v), cy + 33 * math.sin(v), 3.5 + (t % 2), LABEL)
        csmooth(cv, "NEXT", 20, 7, LABEL2, 0.16, cx)
        csmooth(cv, "%.1f" % (s["target"] / 1e9), 30, 17, LABEL, 0.17, cx)
        csmooth(cv, "BILLION", 52, 7, SYS_CYAN, 0.17, cx)
        csmooth(cv, s["when"] if s["days"] < 0 else "EST. " + s["when"], 78, 7, SYS_YELLOW, 0.16)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
def sample_app(now):
    return App(now=lambda: now[0], options={}, persist=False)

def previews():
    now = [parse_date("2026-03-14") + 15 * 3600 + 922.0]
    a, out = sample_app(now), []
    for name in ("1_globe.png", "2_today.png", "3_milestone.png"):
        out.append((name, a.snapshot()))
        a.on_key("F13")
    return out

def demo():
    now = [parse_date("2026-03-14") + 15 * 3600 + 916.0]
    a, frames = sample_app(now), []
    for i in range(20):
        if i in (12, 16):
            a.on_key("F13")
        frames.append(a.snapshot())
        now[0] += 1 if i < 12 else 3
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("popclock sim: %s: got %r, want %r" % (name, got, want))
    m = settings(DEFAULTS)
    check("base at its date", int(population(m, m["at"])), BASE)
    check("one year on", round(population(m, m["at"] + YEAR_S)), BASE + BIRTHS - DEATHS)
    check("midnight", today(m, parse_date("2026-01-01")), (0, 0))
    born, died = today(m, parse_date("2026-01-01") + 43200)
    check("noon", (born // 1000, died // 1000), (181, 86))
    target, when, frac = milestone(m, parse_date("2026-03-14"))
    check("milestone", (target, month_year(when)), (8_300_000_000, "JUN 2026"))
    check("next one", round(population(m, when)), 8_300_000_000)
    check("frac in range", 0 <= frac < 1, True)
    shrink = settings(dict(DEFAULTS, births=1000, deaths=2000))
    check("shrinking has no date", milestone(shrink, shrink["at"])[1], None)
    check("bad date falls back", settings(dict(DEFAULTS, base=9e9, date="soon"))["base"], float(BASE))
    check("bad number falls back", settings(dict(DEFAULTS, births=-4))["births"], float(BIRTHS))
    check("own base", settings(dict(DEFAULTS, base=8300000000, date="2026-06-15"))["base"], 8.3e9)
    now = [parse_date("2026-05-01") + 0.4]
    a = sample_app(now)
    s0 = a.snapshot()
    check("same second same picture", a.snapshot(), s0)
    now[0] += 1
    check("ticks", a.snapshot()["pop"] > s0["pop"], True)
    for page in range(PAGES):
        check("page", a.snapshot()["page"], page)
        cv = render(a.snapshot())
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area, page %d" % page, side, False)
        a.on_key("F13")
    check("wraps", a.page, 0)
    check("land", (land_grid()[(90 - 48) // CELL][(10 + 180) // CELL], land_grid()[(90 - 0) // CELL][(-140 + 180) // CELL]),
          (1, 0))
    slow = settings(dict(DEFAULTS, births=100, deaths=99))
    check("almost no growth", month_year(milestone(slow, slow["at"])[1]), "LATER")
    check("never below zero", population(settings(dict(DEFAULTS, base=1e9, births=0, deaths=5e8)), parse_date("2090-01-01")), 0)
    for opt in ({"base": 2e10}, {"births": 100, "deaths": 99}, {"births": 0}):
        b = App(now=lambda: parse_date("2026-05-01"), options=opt, persist=False)
        for page in range(PAGES):
            cv = render(b.snapshot())
            check("odd options, page %d" % page, any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in (X0 - 1, X1 + 1)
                                                     for c in range(3)), False)
            b.on_key("F13")
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("popclock sim: ok")
    return ok
