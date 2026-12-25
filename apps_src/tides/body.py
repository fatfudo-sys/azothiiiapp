"""ROG AZOTH II Tides and Waves -- the sea by a coast you pick.

SHORE: a cross-section of the coast. The water stands at the modelled sea level, so it creeps up and down the
beach; waves and a small boat move with the model's wave height and period; the sky follows the local hour.
CURVE: the sea level from 6 hours ago to a day ahead with the high and low waters. SWELL: wave crests rolling
in from the model's direction, with height, period and water temperature.
Data: Open-Meteo Marine API (no key, CC BY 4.0, free for non-commercial use). Model values on a grid of a few
kilometres, not official tide tables: never use them for navigation or safety decisions.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / INS+LEFT next / previous place   INS+ESC quit
  F12 is not taken. Ctrl+Alt+Q or the store's stop button also quit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()                                           # no auto-repeat: every step to another place is a request
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+1": "F13", "INS+2": "F14", "INS+3": "F15",
            "INS+ENTER": None, "INS+BACKSPACE": None, "INS+UP": None, "INS+DOWN": None}
VIEWS = ("SHORE", "CURVE", "SWELL")
# id, screen name, latitude, longitude
PLACES = (("tamsui", "TAMSUI", 25.19, 121.40), ("keelung", "KEELUNG", 25.17, 121.76),
          ("taichung", "TAICHUNG", 24.29, 120.47), ("anping", "ANPING", 22.99, 120.14),
          ("kaohsiung", "KAOHSIUNG", 22.60, 120.24), ("kenting", "KENTING", 21.93, 120.74),
          ("hualien", "HUALIEN", 23.98, 121.64), ("toucheng", "TOUCHENG", 24.86, 121.86),
          ("penghu", "PENGHU", 23.55, 119.54), ("kinmen", "KINMEN", 24.41, 118.33),
          ("hongkong", "HONG KONG", 22.27, 114.18), ("tokyobay", "TOKYO BAY", 35.40, 139.82),
          ("naha", "NAHA", 26.22, 127.65), ("singapore", "SINGAPORE", 1.25, 103.85),
          ("sydney", "SYDNEY", -33.86, 151.29), ("honolulu", "HONOLULU", 21.29, -157.87),
          ("sanfrancisco", "SF BAY", 37.81, -122.50), ("vancouver", "VANCOUVER", 49.29, -123.27))
PLACE_IDS = tuple(p[0] for p in PLACES)
DEFAULTS = {"place": "tamsui", "custom": ""}
WIGGLE = 0.05                                         # metres
FIELDS = (("level", "sea_level_height_msl"), ("wave", "wave_height"), ("period", "wave_period"),
          ("dir", "wave_direction"), ("temp", "sea_surface_temperature"))
# what each value can sensibly be; anything else (NaN and infinity included) counts as missing
BOUNDS = {"level": (-30, 30), "wave": (0, 40), "period": (0, 60), "dir": (0, 360), "temp": (-5, 45)}

class NoSea(ValueError):
    """An inland point: the service answers it normally, with every value null."""

def parse_custom(text):
    """"lat,lon" -> (lat, lon) or None."""
    try:
        lat, lon = (float(x) for x in str(text).replace("\uff0c", ",").split(","))
    except ValueError:
        return None
    return (round(lat, 3), round(lon, 3)) if -90 <= lat <= 90 and -180 <= lon <= 180 else None

def url_for(lat, lon):
    return ("https://marine-api.open-meteo.com/v1/marine?latitude=%.3f&longitude=%.3f&hourly=%s&timezone=auto"
            "&past_days=1&forecast_days=3" % (lat, lon, ",".join(api for _, api in FIELDS)))

def parse(d):
    """The API answer -> {"offset", "times" (seconds since 1970), "level", "wave", "period", "dir", "temp"}."""
    offset = int(d.get("utc_offset_seconds") or 0)
    hourly = d["hourly"]
    if abs(offset) > 86400 or len(hourly["time"]) > 500:
        raise ValueError("odd answer")
    times = [calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M")) - offset for s in hourly["time"]]
    if any(b <= a for a, b in zip(times, times[1:])) or (times and not 0 < times[0] <= times[-1] < 4102444800):
        raise ValueError("odd times")
    out = {"offset": offset, "times": times}
    for name, api in FIELDS:
        col = hourly.get(api) or []
        lo, hi = BOUNDS[name]
        out[name] = [float(col[i]) if i < len(col) and isinstance(col[i], (int, float)) and lo <= col[i] <= hi else None
                     for i in range(len(times))]
    if sum(v is not None for v in out["level"]) < 12:
        raise NoSea("no sea data here")
    return out

def interp(times, values, at):
    """The value at a moment: a smooth (Catmull-Rom) curve through the hourly values; None outside them."""
    for i in range(len(times) - 1):
        if times[i] <= at <= times[i + 1]:
            p1, p2 = values[i], values[i + 1]
            if p1 is None or p2 is None:
                return p1 if p2 is None else p2
            p0 = values[i - 1] if i > 0 and values[i - 1] is not None else p1
            p3 = values[i + 2] if i + 2 < len(values) and values[i + 2] is not None else p2
            f = (at - times[i]) / float(times[i + 1] - times[i])
            return 0.5 * (2 * p1 + (p2 - p0) * f + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f * f
                          + (3 * p1 - p0 - 3 * p2 + p3) * f * f * f)
    return None

def turns(times, level):
    """High and low waters [(time, height, is_high)], each placed with a parabola through three hourly values."""
    out = []
    for i in range(1, len(times) - 1):
        a, b, c = level[i - 1], level[i], level[i + 1]
        if a is None or b is None or c is None:
            continue
        high, low = b >= a and b > c, b <= a and b < c
        if high or low:
            bend = a - 2 * b + c
            dx = 0.5 * (a - c) / bend if bend else 0.0
            out.append((int(times[i] + dx * (times[i + 1] - times[i])), b - 0.25 * (a - c) * dx, high))
    # a high and a low within a few centimetres of each other are a flat stretch of the model, not a tide: drop both
    while len(out) > 1:
        i = min(range(len(out) - 1), key=lambda i: abs(out[i][1] - out[i + 1][1]))
        if abs(out[i][1] - out[i + 1][1]) >= WIGGLE:
            break
        del out[i:i + 2]
    return out

class App:
    def __init__(self, now=time.time, persist=True, opts=None):
        self.now, self.persist, self.fixed = now, persist, opts
        blank = {"view": 0, "place": "", "base": ""}
        saved = load_settings(blank) if persist else blank
        self.view = saved["view"] % len(VIEWS)
        self.picked = saved["place"] if saved["place"] in PLACE_IDS else ""
        self.base = saved["base"]                     # the store setting when a key picked another place
        self.opts, self.read_at, self.hint_until = dict(DEFAULTS), 0.0, 0.0
        self.data, self.err, self.poller = None, "", None
        self._options(True)
    def start(self):
        self.hint_until = time.monotonic() + 5
        self.poller = Poller(self._fetch, 3600, retry=120)
        self.poller.start()
    def stop(self):
        pass
    def _fetch(self):
        _, lat, lon = self.spot()
        return dict(parse(http_json(url_for(lat, lon))), at=(lat, lon))
    def _options(self, force=False):
        if self.fixed is not None:
            self.opts = dict(DEFAULTS, **self.fixed)
        elif self.persist and (force or time.monotonic() - self.read_at > 5):
            old = self.spot() if self.read_at else None
            self.opts, self.read_at = load_options(DEFAULTS), time.monotonic()
            if old and old != self.spot() and self.poller:
                self._moved()
    def _moved(self):
        self.poller.err = ""                          # the last error belongs to the place just left
        self.poller.poke()
    def _setting(self):
        return "%s|%s" % (self.opts["place"], self.opts["custom"])
    def spot(self):
        """(screen name, latitude, longitude): a key choice until the store setting changes, else that setting."""
        key = self.picked if self.picked and self.base == self._setting() else ""
        if not key:
            custom = parse_custom(self.opts["custom"])
            if custom:
                return ("MY COAST",) + custom
            key = self.opts["place"] if self.opts["place"] in PLACE_IDS else "tamsui"
        return PLACES[PLACE_IDS.index(key)][1:]
    def on_key(self, key):
        if key == "F13":
            self.view = (self.view + 1) % len(VIEWS)
        elif key in ("F14", "F15"):
            name = self.spot()[0]
            names = [p[1] for p in PLACES]
            i = names.index(name) if name in names else -1 if key == "F14" else 0
            self.picked = PLACE_IDS[(i + (1 if key == "F14" else -1)) % len(PLACES)]
            self.base = self._setting()
            if self.poller:
                self._moved()
        if self.persist:
            save_settings({"view": self.view, "place": self.picked, "base": self.base})
        self.hint_until = time.monotonic() + 3
    def snapshot(self):
        self._options()
        if self.poller:
            self.data, _, self.err, _ = self.poller.get()
        now = int(self.now())
        name, lat, lon = self.spot()
        s = {"view": VIEWS[self.view], "name": name, "t": now, "hint": time.monotonic() < self.hint_until}
        d = self.data
        if not d or d["at"] != (lat, lon):
            return dict(s, state="error" if self.err else "wait", err=self.err, hour=12)
        times, level = d["times"], d["level"]
        v = interp(times, level, now)
        if v is None:
            return dict(s, state="error", err="old data", hour=12)
        off, later = d["offset"], interp(times, level, now + 900)
        def clock(at):
            return time.strftime("%H:%M", time.gmtime(at + off + 30))
        all_turns = turns(times, level)
        coming = [x for x in all_turns if x[0] > now]
        high = next((x for x in coming if x[2]), None)
        low = next((x for x in coming if not x[2]), None)
        span = [level[i] for i, at in enumerate(times) if now - 6 * 3600 <= at <= now + 24 * 3600 and level[i] is not None]
        lo, hi = min(span + [v]), max(span + [v])
        curve = []
        for k in range(61):                           # every half hour from -6 h to +24 h
            c = interp(times, level, now - 6 * 3600 + k * 1800)
            curve.append(None if c is None else int(round(c * 100)))
        marks = [[int((at - now + 6 * 3600) // 60), int(round(h * 100)), up, clock(at)]
                 for at, h, up in all_turns if now - 6 * 3600 < at < now + 24 * 3600]
        def near(key):
            val = interp(times, d[key], now) if key != "dir" else None
            if key == "dir":
                i = min(range(len(times)), key=lambda i: abs(times[i] - now))
                val = d[key][i]
            return None if val is None else round(val, 1)
        local = time.gmtime(now + off)
        return dict(s, state="ok", level=int(round(v * 100)), rising=later is not None and later > v,
                    lo=int(round(lo * 100)), hi=int(round(hi * 100)), wave=near("wave"), period=near("period"),
                    dir=near("dir"), temp=near("temp"), curve=curve, marks=marks, stale=bool(self.err),
                    high=[clock(high[0]), int(round(high[1] * 100))] if high else None,
                    low=[clock(low[0]), int(round(low[1] * 100))] if low else None,
                    hour=local.tm_hour + local.tm_min / 60.0)

# ---------------------------------------------------------------- drawing
def metres(cm):
    return "%+.2f" % (cm / 100.0)

def sky(cv, hour, t):
    night = hour < 5.5 or hour >= 18.5
    dusk = 5.5 <= hour < 7 or 17 <= hour < 18.5
    colors = (((2, 4, 16), (16, 28, 62)) if night else
              ((46, 34, 90), (160, 70, 90), (240, 140, 80)) if dusk else ((14, 66, 140), (80, 150, 215)))
    viz_vgrad(cv, colors, h=64)
    cv.rect(X0, 64, VIZ_W, H - 64, colors[-1])        # a deep wave trough at low water reaches below the gradient
    if night:
        viz_stars(cv, t * 0.5, 30, seed=8, area=(X0, 0, VIZ_W, 40))
        cv.dot(92, 26, 4.5, (235, 235, 210))
        cv.dot(94.5, 24.5, 4.0, viz_ramp(colors, 26 / 63.0))
    else:
        x = 74 + (hour - 12) * 5
        cv.dot(x, 27 + abs(hour - 12) * 1.2, 4.6, (255, 236, 150) if not dusk else (255, 190, 90))

def beach_y(x):
    return 86 - (x - 70) * 0.82

def lighthouse(cv, x, lit):
    """A small tower at the top of the beach; its lamp shines at night, turning from side to side."""
    foot = int(beach_y(x)) + 1
    viz_poly(cv, [(x - 4, foot), (x + 4, foot), (x + 2.5, foot - 13), (x - 2.5, foot - 13)], (240, 236, 228))
    cv.rect(x - 3, foot - 8, 7, 3, (206, 62, 52))
    cv.rect(x - 2, foot - 17, 5, 4, (255, 224, 120) if lit is not None else (90, 100, 120))
    cv.rect(x - 3, foot - 18, 7, 1, (206, 62, 52))
    if lit is not None:
        side = -1 if lit % 4 < 2 else 1
        viz_poly(cv, [(x, foot - 15), (x + side * 30, foot - 20), (x + side * 30, foot - 10)], (255, 230, 140), 0.22)

def boat(cv, x, y, lean):
    c, s = math.cos(lean), math.sin(lean)
    def p(dx, dy):
        return x + dx * c - dy * s, y + dx * s + dy * c
    viz_poly(cv, [p(-9, -3), p(10, -3), p(6, 2.5), p(-6, 2.5)], (210, 70, 56))
    cv.polyline([p(-9, -3), p(10, -3)], 1.0, (255, 225, 200))
    cv.polyline([p(0, -3), p(0, -15)], 1.0, (230, 230, 230))
    viz_poly(cv, [p(1.2, -15), p(9, -5), p(1.2, -5)], (245, 245, 238))

def render_shore(cv, s):
    t = s["t"]
    sky(cv, s["hour"], t)
    span = max(1, s["hi"] - s["lo"])
    def level_y(cm):
        return 61 - 20 * max(0.0, min(1.0, (cm - s["lo"]) / float(span)))
    base = level_y(s["level"])
    wave = s["wave"] if s["wave"] is not None else 0.5
    amp = min(5.0, 0.7 + wave * 2.2)
    length = max(20.0, min(56.0, (s["period"] or 7) * 5.0))
    k = 2 * math.pi / length
    def surface(x):
        calm = max(0.25, min(1.0, (beach_y(x) - base) / 16.0))     # waves shrink in the shallows
        return base + calm * amp * (math.sin(x * k - t * 2.0) + 0.3 * math.sin(x * k * 2.3 - t * 3.1))
    top_y = level_y(s["hi"])
    for x in range(70, X1 + 1):                       # the beach, darker where the tide reaches
        y = int(beach_y(x))
        cv.rect(x, y, 1, H - y, (214, 178, 120) if y < top_y else (160, 126, 84))
        cv.blend(x, y, (250, 225, 170), 0.6)
    for x in range(X0, X1 + 1):
        y0 = surface(x)
        bottom = H if x < 70 else min(H, int(beach_y(x)))
        first = int(y0)
        for y in range(first, bottom):
            f = min(1.0, (y - y0) / 32.0)
            col = viz_ramp(((60, 200, 215), (14, 110, 170), (5, 45, 95)), f)
            cv.blend(x, y, col, 0.55 + 0.4 * f if y > first else 0.6 * (1 - (y0 - first)))
        if first < bottom:
            cv.blend(x, first, (220, 250, 255), 0.9 * (1 - (y0 - first)))
            cv.blend(x, first + 1, (220, 250, 255), 0.35 + 0.5 * (y0 - first))
        elif x >= 70 and abs(y0 - beach_y(x)) < 3 + (t % 3):      # foam running up the sand
            cv.blend(x, int(beach_y(x)) - 1, (240, 255, 255), 0.8)
    for x, r in ((27, 5), (37, 3.4), (60, 4)):        # rocks on the sea bed
        cv.dot(x, 86, r, (30, 44, 56))
    lighthouse(cv, 130, t if s["hour"] < 6 or s["hour"] >= 18 else None)
    bx = 52
    boat(cv, bx, surface(bx) - 0.5, math.atan((surface(bx + 6) - surface(bx - 6)) / 12.0) * 0.8)
    draw_smooth(cv, metres(s["level"]), 23, 3, 14, LABEL, 0.18)
    mx = 23 + smooth_width(metres(s["level"]), 14, 0.18) + 3
    draw_smooth(cv, "M", mx, 10, 7, LABEL, 0.17)
    draw_text(cv, "\u25b2" if s["rising"] else "\u25bc", int(mx) + 1, 2, 1,
              (120, 255, 180) if s["rising"] else (255, 180, 90))
    for row, (word, v) in enumerate((("HI", s["high"]), ("LO", s["low"]))):
        if v:
            rtext(cv, "%s %s" % (word, v[0]), 137, 3 + row * 9, 1, LABEL if row == 0 else (200, 225, 250))
    cv.rrect(23, 73, 66, 11, 4, (2, 18, 36), 0.72)
    label = s["name"]
    if t % 12 >= 6 and s["wave"] is not None:
        label = "WAVE %.1fM" % s["wave"]
    draw_text(cv, label[:10], 26, 75, 1, LABEL)

def render_curve(cv, s):
    cv.rect(X0, 0, VIZ_W, H, (3, 10, 26))
    header(cv, s["name"][:11], (110, 215, 255), metres(s["level"]) + "M")
    pts = [(k, v) for k, v in enumerate(s["curve"]) if v is not None]
    if len(pts) < 2:
        return
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    span = float(max(20, hi - lo))
    def xy(k, v):
        return 23 + k * 114.0 / 60, 64 - 34 * (v - lo) / span
    line = [xy(k, v) for k, v in pts]
    viz_poly(cv, line + [(line[-1][0], 76), (line[0][0], 76)], (14, 86, 140), 0.75)
    nx = int(23 + 12 * 114.0 / 60)
    for y in range(13, 76, 3):
        cv.rect(nx, y, 1, 2, (120, 150, 190))
    cv.polyline(line, 1.7, (120, 225, 255))
    used = []
    for minutes, h, up, clock in s["marks"]:
        x, y = xy(minutes / 30.0, h)
        cv.dot(x, y, 2.4, (255, 220, 120) if up else (200, 225, 250))
        cx = max(37, min(123, int(x)))
        ty = max(12, int(y) - 11) if up else min(66, int(y) + 5)
        if all(abs(cx - ux) > 30 or abs(ty - uy) > 8 for ux, uy in used):
            used.append((cx, ty))
            ctext(cv, clock, ty, 1, (255, 225, 140) if up else LABEL, cx)
    x, y = xy(12, s["level"])
    cv.dot(x, y, 4.0 if s["t"] % 2 else 3.0, LABEL, 0.4)
    cv.dot(x, y, 2.2, LABEL)
    draw_text(cv, "NOW", nx - 8, 78, 1, LABEL2)
    rtext(cv, "+24H", 137, 78, 1, LABEL3)

def render_swell(cv, s):
    t = s["t"]
    wave, period = s["wave"] or 0.0, s["period"] or 7.0
    d = math.radians(s["dir"] if s["dir"] is not None else 0.0)
    ux, uy = math.sin(d), -math.cos(d)                # towards where the waves come from (north is up)
    length = max(16.0, min(44.0, period * 3.6))
    bright = min(1.0, 0.35 + wave * 0.3)
    shift = t * length * 0.23
    ramps = [viz_mix((2, 20, 44), viz_mix((20, 150, 185), (190, 245, 255), max(0.0, i / 31.0 * 2 - 1.4)),
                     bright * (i / 31.0) ** 2.2) for i in range(32)]
    tables = [bytes((c[2], c[1], c[0])) for c in ramps]
    px = cv.px
    for y in range(H):
        row = (y * W + X0) * 3
        cells = []
        for x in range(X0, X1 + 1):
            along = x * ux + y * uy + shift + 2.4 * math.sin((x * uy - y * ux) * 0.11 + t * 0.4)
            f = along / length % 1.0
            v = f ** 2 if f < 0.86 else (1 - f) / 0.14        # a slow rise and a steep front
            cells.append(tables[int(v * 31)])
        px[row:row + len(cells) * 3] = b"".join(cells)
    cv.rrect(23, 3, 58, 50, 7, (2, 10, 22), 0.82)
    big = "%.1f" % wave if s["wave"] is not None else "--"
    draw_smooth(cv, big, 27, 7, 21, LABEL, 0.18)
    draw_smooth(cv, "M", 27 + smooth_width(big, 21, 0.18) + 2, 21, 7, (150, 220, 255), 0.17)
    draw_text(cv, "%d S" % round(period) if s["period"] is not None else "-- S", 27, 32, 1, (150, 220, 255))
    draw_text(cv, "%.1f\u00b0C" % s["temp"] if s["temp"] is not None else "--", 27, 42, 1, (255, 196, 130))
    cv.dot(117, 25, 19, (2, 10, 22), 0.85)
    cv.ring(117, 25, 18, 1.0, (90, 130, 170))
    draw_text(cv, "N", 115, 9, 1, LABEL2)
    if s["dir"] is not None:                          # the arrow points the way the waves travel
        def p(along, side):
            return 117 - ux * along - uy * side, 25 - uy * along + ux * side
        viz_poly(cv, [p(12, 0), p(1, 6), p(3, 0), p(1, -6)], (255, 214, 90))
        cv.polyline([p(-11, 0), p(4, 0)], 2.0, (255, 214, 90))
    cv.rrect(23, 72, 115, 12, 5, (2, 10, 22), 0.85)
    draw_text(cv, s["name"][:13], 27, 75, 1, LABEL)
    if s["dir"] is not None:
        rtext(cv, "FROM " + ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int((s["dir"] + 22.5) // 45) % 8], 134, 75, 1,
              (255, 214, 90))

def render(s):
    cv = Canvas()
    if s["state"] != "ok":
        sky(cv, 12, s["t"])
        for x in range(X0, X1 + 1):
            y = int(52 + 3 * math.sin(x * 0.16 - s["t"] * 2.0))
            cv.rect(x, y, 1, H - y, (10, 80, 140))
            cv.pset(x, y, (210, 245, 255))
        csmooth(cv, s["name"], 8, 11, LABEL, 0.17)
        note = "NO DATA: " + s["err"].upper() if s["state"] == "error" else "LOADING THE SEA.."
        if s["err"] == "NoSea":
            note = "NO SEA DATA HERE"
        while smooth_width(note, 7) > X1 - X0 - 3:    # a long error name is cut, not clipped
            note = note[:-1]
        csmooth(cv, note, 68, 7, LABEL)
        return cv
    {"SHORE": render_shore, "CURVE": render_curve, "SWELL": render_swell}[s["view"]](cv, s)
    if s["stale"]:                                    # placed where each view has nothing to read
        x, y = {"SHORE": (64, 20), "CURVE": (64, 76), "SWELL": (100, 50)}[s["view"]]
        cv.rrect(x, y, 34, 10, 4, (40, 24, 4), 0.95)
        ctext(cv, "OLD", y + 2, 1, SYS_ORANGE, x + 17)
    if s["hint"]:
        cv.rrect(22, 73, 117, 13, 4, (4, 10, 20))
        csmooth(cv, "%s VIEW  %s PLACE" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS)), 76, 7, LABEL, 0.15)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (an invented tide, not real data)
T0 = 1798171200                                       # 2026-12-25 04:00 UTC = 12:00 at UTC+8

def sample(at=(25.19, 121.40), wave=1.2, period=8.0, direction=45.0):
    times = [T0 - 36 * 3600 + i * 3600 for i in range(96)]
    level = [0.95 * math.cos(2 * math.pi * (tm - T0 - 3.4 * 3600) / 44712.0)
             + 0.22 * math.cos(2 * math.pi * (tm - T0) / 86400.0) for tm in times]
    n = len(times)
    return {"offset": 8 * 3600, "times": times, "level": level, "wave": [wave] * n, "period": [period] * n,
            "dir": [direction] * n, "temp": [21.4] * n, "at": at}

def _at(app, view, t, **kw):
    app.data, app.view, app.now = sample(**kw), VIEWS.index(view), lambda: t
    return app.snapshot()

def previews():
    a = App(persist=False, opts={})
    return [("1_shore.png", _at(a, "SHORE", T0 + 1)), ("2_curve.png", _at(a, "CURVE", T0 + 7200)),
            ("3_swell.png", _at(a, "SWELL", T0 + 3, wave=2.3, period=11.0))]

def demo():
    a = App(persist=False, opts={})
    frames = [_at(a, "SHORE", T0 + i * 4320 + i) for i in range(10)]     # the tide turning, then evening
    frames += [_at(a, "CURVE", T0 + 9 * 4320 + i * 3600) for i in range(5)]
    frames += [_at(a, "SWELL", T0 + i, wave=1.8, period=10.0) for i in range(7)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("sim:", name, "got", got, "want", want)
    check("chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E], False))
    check("custom", [parse_custom(x) for x in ("25.2, 121.4", "25.2\uff0c121.4", "", "x,y", "91,0", "1,2,3")],
          [(25.2, 121.4), (25.2, 121.4), None, None, None, None])
    hours = ["2026-12-25T%02d:00" % h for h in range(24)]
    wave = [round(math.sin(h / 2.0), 3) for h in range(24)]
    d = parse({"utc_offset_seconds": 28800, "hourly": {"time": hours, "sea_level_height_msl": wave,
                                                      "wave_height": [1.0] * 24, "wave_period": [None] * 24}})
    check("parsed", (d["times"][0], d["level"][2], d["wave"][0], d["period"][0], d["temp"][0]),
          (1798128000, wave[2], 1.0, None, None))
    for bad in ({"hourly": {"time": hours, "sea_level_height_msl": [None] * 24}},
                {"hourly": {"time": hours}}, {}):
        try:
            parse(bad); check("bad answer", "accepted", "error")
        except (ValueError, KeyError):
            pass
    nan, inf = float("nan"), float("inf")
    odd = parse({"hourly": {"time": hours, "sea_level_height_msl": [nan] * 4 + [0.5] * 20,
                            "wave_height": [inf] * 24, "wave_period": [-1] * 24}})
    check("NaN and infinity are missing values", (odd["level"][0], odd["wave"][0], odd["period"][0]), (None, None, None))
    for name, bad in (("same hour twice", {"hourly": {"time": hours[:1] * 24, "sea_level_height_msl": wave}}),
                      ("huge offset", {"utc_offset_seconds": 10 ** 12,
                                       "hourly": {"time": hours, "sea_level_height_msl": wave}})):
        try:
            parse(bad); check(name, "accepted", "error")
        except ValueError:
            pass
    check("interp at a point", round(interp(d["times"], d["level"], d["times"][5]), 3), wave[5])
    check("interp outside", interp(d["times"], d["level"], 0), None)
    t = turns(d["times"], d["level"])
    peak = d["times"][0] + math.pi * 3600
    check("first high near pi hours", (t[0][2], abs(t[0][0] - peak) < 600, abs(t[0][1] - 1) < 0.02), (True, True, True))
    check("alternate", [x[2] for x in t[:3]], [True, False, True])
    check("url", "latitude=25.190&longitude=121.400" in url_for(25.19, 121.4), True)
    # the live answer's shape (checked 2026-12-25): extra top-level keys, local "YYYY-MM-DDTHH:MM" hours from
    # yesterday on, whole degrees for the direction; an inland point is the same answer with every value null
    def live(column):
        return {"latitude": 25.29, "longitude": 121.29, "generationtime_ms": 0.1, "utc_offset_seconds": -36000,
                "timezone": "Pacific/Honolulu", "timezone_abbreviation": "GMT-10", "elevation": 0.0,
                "hourly_units": {"time": "iso8601", "sea_level_height_msl": "m", "wave_direction": "\u00b0"},
                "hourly": dict({"time": ["2026-12-%dT%02d:00" % (24 + h // 24, h % 24) for h in range(96)]},
                               **{api: column(name) for name, api in FIELDS})}
    sample_of = {"level": lambda h: round(math.cos(h * math.pi / 6.2), 2), "wave": lambda h: 1.06,
                 "period": lambda h: 5.75, "dir": lambda h: 46, "temp": lambda h: 22.9}
    got = parse(live(lambda name: [sample_of[name](h) for h in range(96)]))
    check("live shape", (len(got["times"]), got["times"][0], got["dir"][0], got["temp"][0], got["offset"]),
          (96, 1798106400, 46.0, 22.9, -36000))
    try:
        parse(live(lambda name: [None] * 96)); check("inland", "accepted", "error")
    except NoSea:
        pass
    flat = [0.2, 0.3, 0.47, 0.46, 0.45, 0.46, 0.9, 1.38, 0.9, 0.3, -0.05, 0.3]
    hourly = [3600 * i for i in range(len(flat))]
    check("a two centimetre wiggle is no tide", [(x[2], round(x[1], 1)) for x in turns(hourly, flat)],
          [(True, 1.4), (False, -0.1)])
    a = App(now=lambda: T0, persist=False, opts={})
    s = a.snapshot(); check("waiting", s["state"], "wait"); render(s)
    a.err = "URLError"
    s = a.snapshot(); check("error", s["state"], "error"); render(s)
    render(dict(s, err="NoSea"))
    inland = App(now=lambda: T0, persist=False, opts={"custom": "23.7,120.9"})
    inland.poller = Poller(None, 3600)                # never started: it only holds the last answer
    inland.poller.err = "NoSea"
    inland.on_key("F14")
    check("no sea note stays with its place", inland.snapshot()["err"], "")
    cv = render(dict(_at(a, "SHORE", T0, wave=9.0), level=0, lo=0, hi=100, hint=False))
    check("no black gap in a deep trough", all(any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])
                                                for y in range(56, 72) for x in range(X0, 70)), True)
    a.data = None
    s = _at(a, "SHORE", T0)
    check("ok", (s["state"], s["name"], s["high"] is not None, s["low"] is not None), ("ok", "TAMSUI", True, True))
    check("local clock", s["hour"], 12.0)
    a.on_key("F14"); check("next place", a.spot()[0], "KEELUNG")
    check("data for another place is not shown", a.snapshot()["state"] != "ok", True)
    a.on_key("F15"); a.on_key("F15"); check("wraps", a.spot()[0], "VANCOUVER")
    a.fixed = {"custom": "10,20"}; a.snapshot(); check("store change wins", a.spot(), ("MY COAST", 10.0, 20.0))
    a.on_key("F14"); check("from my coast", a.spot()[0], "TAMSUI")
    a.fixed = {}; a.picked = ""
    a.on_key("F13"); check("view", VIEWS[a.view], "CURVE")
    for view in VIEWS:
        for hour, wv, dr in ((0, 0.0, 0.0), (6, 0.8, 90.0), (10, 4.5, 200.0), (20, None, None)):
            s = _at(a, view, T0 + hour * 3600, wave=wv, period=None if wv is None else 9.0, direction=dr)
            cv = render(dict(s, hint=hour == 6, stale=hour == 10))
            side = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                       for k in range(3))
            check("side strips black %s %d" % (view, hour), side, False)
    check("demo size", 8 <= len(demo()) <= 32, True)
    print("tides sim:", "ok" if ok else "FAILED")
    return ok
