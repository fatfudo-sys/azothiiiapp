"""ROG AZOTH II sundial.

A simulated stone sundial that tells your PC's time: a tilted round dial with Roman numerals around the rim, a
raised triangular gnomon and a dark shadow whose direction and length follow the sun for the latitude you set.
It is an idealised drawing, not a real sundial in real sunlight: the shadow shows the clock of this PC. In "clock time"
mode the shadow points exactly at the numeral of the hour; "true solar" adds the longitude and equation-of-time
correction. Between sunset and sunrise the shadow is gone and a night dial with a moon shows the time.
Keys (hold INS; only INS chords are swallowed, normal typing is untouched):
  INS style (STONE / BRONZE / NIGHT-BLUE)   INS+LEFT / INS+RIGHT shown time -1 h / +1 h   INS+ENTER back to now
  INS+ESC quit   Spare keys: F9 style   F10 -1 h   F11 +1 h   F12 quit
Latitude, longitude, mode, style, digital time, 12/24 h and per-second shadow are options on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13"}       # F13 is a chord-only name (INS+ENTER)
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F13", "INS+BACKSPACE": None}

STYLES = ("stone", "bronze", "night-blue")
STYLE_NAME = {"stone": "STONE", "bronze": "BRONZE", "night-blue": "NIGHT-BLUE"}
DEFAULTS = {"lat": 25.0, "lon": 121.5, "mode": "clock", "style": "stone", "show_digital": True, "time_format": 24,
            "seconds_sweep": False}
OPT_EVERY = 3.0                      # the store page's options are read again this often
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
ROMAN = ("XII", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI")

# dial geometry on the screen: an ellipse (a round dial seen at an angle, about 3:2), its thickness below it
DCY, RX, RY, LIP = 44, 55.0, 31.0, 3
R_IN, R_NUM, R_RIM = 0.66, 0.805, 0.93          # inner disc, numeral ring, rim band (share of the radius)
GN_LEN, GN_LIFT, GN_LEAN = 0.42, 13.0, 10.0      # gnomon: base length (share of the radius), height and lean in pixels
SH_MIN, SH_MAX = 0.30, 0.80                     # shadow length (share of the radius): short at noon, long at dawn

# colours per style: face (inner disc), ring (numeral ring), rim, outline, ink (numerals), line (hour lines), lip (side),
# shadow, fin (gnomon face), hot (the numeral the shadow points at), acc (accent of the text)
PAL = {
    "stone": dict(face=(188, 184, 176), ring=(168, 164, 156), rim=(212, 208, 200), outline=(52, 50, 48), ink=(54, 52, 50),
                  line=(78, 76, 72), lip=(118, 114, 108), shadow=(12, 12, 16), fin=(226, 222, 214), hot=(184, 40, 30),
                  acc=SYS_TEAL),
    "bronze": dict(face=(170, 124, 70), ring=(148, 106, 58), rim=(204, 158, 92), outline=(48, 30, 14), ink=(46, 28, 12),
                   line=(70, 44, 20), lip=(100, 68, 34), shadow=(20, 10, 4), fin=(220, 176, 108), hot=(150, 24, 16),
                   acc=SYS_ORANGE),
    "night-blue": dict(face=(76, 100, 150), ring=(62, 84, 130), rim=(118, 142, 198), outline=(12, 18, 40),
                       ink=(226, 234, 255), line=(206, 220, 255), lip=(36, 48, 88), shadow=(4, 6, 20), fin=(160, 182, 232),
                       hot=(255, 214, 10), acc=SYS_CYAN),
}
NIGHT = dict(face=(26, 36, 70), ring=(20, 28, 56), rim=(54, 68, 112), outline=(6, 8, 20), ink=(132, 150, 214),
             line=(86, 104, 168), lip=(12, 16, 34), shadow=(2, 3, 10), fin=(74, 90, 136), hot=(255, 214, 10), acc=SYS_INDIGO)

# ---------------------------------------------------------------- the astronomy
def day_of_year(dt):
    return dt.timetuple().tm_yday

def declination(n):
    """Sun's declination in degrees on day of year n (the usual cosine approximation, good to about half a degree)."""
    return 23.44 * math.sin(math.radians(360.0 / 365.0 * (284 + n)))

def eot_minutes(n):
    """Equation of time in minutes (sundial time minus clock time): -14 in mid February, +16 in early November."""
    b = math.radians(360.0 / 364.0 * (n - 81))
    return 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)

def shadow_angle(lat, hour_angle):
    """Direction of the shadow on a horizontal dial in degrees clockwise from the top (north): tan = sin(lat) tan(H).
    atan2 keeps the right quadrant after +-90 degrees. A negative latitude mirrors the dial."""
    s = math.sin(math.radians(lat))
    h = math.radians(hour_angle)
    return math.degrees(math.atan2(s * math.sin(h), math.cos(h)))

def day_span(lat, n):
    """(sunrise, sunset) in solar hours on day n, or ("night", None) in polar night and ("day", None) in midnight sun."""
    c = -math.tan(math.radians(lat)) * math.tan(math.radians(declination(n)))
    if c >= 1.0:
        return "night", None
    if c <= -1.0:
        return "day", None
    h0 = math.degrees(math.acos(c)) / 15.0
    return 12.0 - h0, 12.0 + h0

def solar_hour(dt, mode, lon):
    """Hour of the day (0..24) that the dial shows. "clock": the PC's clock itself, i.e. noon is 12:00. "solar": local
    solar time = clock + longitude correction against the time-zone meridian + equation of time."""
    h = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    if mode == "solar":
        off = dt.utcoffset()
        meridian = (off.total_seconds() / 3600.0 * 15.0) if off is not None else lon
        h += (4.0 * (lon - meridian) + eot_minutes(day_of_year(dt))) / 60.0
    return h % 24.0

def shadow_len(sin_alt):
    """Shadow length as a share of the dial radius: short when the sun is high, long (never past the numerals) when low."""
    if sin_alt <= 0:
        return SH_MAX
    c = math.sqrt(max(0.0, 1 - sin_alt * sin_alt)) / sin_alt
    return SH_MIN + (SH_MAX - SH_MIN) * c / (c + 0.8)

def sun(dt, lat, lon, mode):
    """Everything the picture needs for one moment: shadow angle and length, whether the sun is up, hour angle."""
    h = solar_hour(dt, mode, lon)
    ha = (15.0 * (h - 12.0) + 180.0) % 360.0 - 180.0
    dec = math.radians(declination(day_of_year(dt)))
    la = math.radians(lat)
    sa = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(math.radians(ha))
    return dict(theta=shadow_angle(lat, ha), d=shadow_len(sa), night=sa <= 0.0, ha=ha, alt=math.degrees(math.asin(sa)),
                solar=h)

def slot_angle(h, lat):
    """Where the numeral of hour h (0..23) sits on the rim: exactly where the shadow points at that solar hour."""
    return shadow_angle(lat, 15.0 * (h - 12))

def hit_hour(theta, lat, tol=3.0):
    """The hour (0..23) whose line the shadow lies on, within tol degrees, else None."""
    best = min(range(24), key=lambda h: abs((slot_angle(h, lat) - theta + 180.0) % 360.0 - 180.0))
    err = abs((slot_angle(best, lat) - theta + 180.0) % 360.0 - 180.0)
    return best if err <= tol else None

# ---------------------------------------------------------------- the app
def real_clock():
    return datetime.datetime.now().astimezone()

def clean(o):
    """Options from the store page, forced into range."""
    out = dict(DEFAULTS)
    try:
        out["lat"] = max(-90.0, min(90.0, float(o.get("lat", 25.0))))
        out["lon"] = max(-180.0, min(180.0, float(o.get("lon", 121.5))))
    except (TypeError, ValueError):
        pass
    out["mode"] = o.get("mode") if o.get("mode") in ("clock", "solar") else "clock"
    out["style"] = o.get("style") if o.get("style") in STYLES else "stone"
    out["show_digital"] = bool(o.get("show_digital", True))
    out["time_format"] = 12 if o.get("time_format") in (12, "12") else 24
    out["seconds_sweep"] = bool(o.get("seconds_sweep", False))
    return out

class App:
    def __init__(self, clock=real_clock, mono=time.monotonic, options=None, persist=True, style=None, off=0):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.get_options = options or (load_options if persist else dict)
        self.opt = clean(self.get_options(DEFAULTS))
        self.seen_style = self.opt["style"]
        saved = load_settings({"style": ""}) if persist else {"style": ""}
        self.style = style or (saved["style"] if saved["style"] in STYLES else self.opt["style"])
        self.off = off
        self.next_opt = self.mono() + OPT_EVERY
        self.hint_until = self.mono() + 8 if persist else 0
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings({"style": self.style})
    def on_key(self, key):
        if key == "F9":
            self.style = STYLES[(STYLES.index(self.style) + 1) % len(STYLES)]
            self._save()
        elif key == "F10":
            self.off = (self.off - 1 + 12) % 25 - 12
        elif key == "F11":
            self.off = (self.off + 1 + 12) % 25 - 12
        elif key == "F13":
            self.off = 0
        self.hint_until = self.mono() + 6
    def snapshot(self):
        now = self.mono()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new["style"] != self.seen_style:                # the store page's style wins when it changes
                self.seen_style, self.style = new["style"], new["style"]
            self.opt = new
        o = self.opt
        dt = self.clock() + datetime.timedelta(hours=self.off)
        if not o["seconds_sweep"]:
            dt = dt.replace(second=0, microsecond=0)
        sv = sun(dt, o["lat"], o["lon"], o["mode"])
        if o["time_format"] == 24:
            hm = "%02d:%02d" % (dt.hour, dt.minute) + (":%02d" % dt.second if o["seconds_sweep"] else "")
        else:
            hm = "%d:%02d" % (dt.hour % 12 or 12, dt.minute) + (":%02d" % dt.second if o["seconds_sweep"] else "")
            hm += " AM" if dt.hour < 12 else " PM"
        return dict(style=self.style, night=sv["night"], theta=round(sv["theta"] * 4) / 4.0, d=round(sv["d"], 2),
                    lat=round(o["lat"], 1), hm=hm, date="%s %d %s" % (DAYS[dt.weekday()], dt.day, MONTHS[dt.month - 1]),
                    digital=o["show_digital"], off=self.off, hint=now < self.hint_until)

# ---------------------------------------------------------------- drawing
def _mul(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)

def _noise(x, y):
    n = (x * 73856093 ^ y * 19349663) & 0xFFFF
    return ((n * 2654435761) >> 8 & 255) / 255.0

def _ecov(x, y, dy=0):
    """Coverage of pixel (x, y) by the dial ellipse (moved down dy pixels): smooth edge."""
    u, v = (x + 0.5 - CX) / RX, (y + 0.5 - DCY - dy) / RY
    r = math.sqrt(u * u + v * v)
    if r < 0.001:
        return 1.0
    g = math.sqrt((u / RX) ** 2 + (v / RY) ** 2) / r
    return _cov((1.0 - r) / g)

def _pt(r, theta, dz=0.0):
    t = math.radians(theta)
    return (CX + r * math.sin(t) * RX, DCY - r * math.cos(t) * RY - dz)

def _ellipse(cv, r, t, c, a=1.0):
    cv.polyline([_pt(r, 360.0 * i / 48) for i in range(49)], t, c, a)

def _tri(cv, pts, c, a, clip=False, ss=3):
    """Filled triangle with smooth edges (supersampled); clip=True keeps it inside the dial."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    (ax, ay), (bx, by), (cx_, cy_) = pts
    den = (by - cy_) * (ax - cx_) + (cx_ - bx) * (ay - cy_)
    if abs(den) < 1e-6:
        return
    for y in range(int(min(ys)) - 1, int(max(ys)) + 2):
        for x in range(int(min(xs)) - 1, int(max(xs)) + 2):
            n = 0
            for j in range(ss):
                py = y + (j + 0.5) / ss
                for i in range(ss):
                    px = x + (i + 0.5) / ss
                    w1 = ((by - cy_) * (px - cx_) + (cx_ - bx) * (py - cy_)) / den
                    w2 = ((cy_ - ay) * (px - cx_) + (ax - cx_) * (py - cy_)) / den
                    if w1 >= 0 and w2 >= 0 and w1 + w2 <= 1:
                        n += 1
            if n:
                cv.blend(x, y, c, a * n / float(ss * ss) * (_ecov(x, y) if clip else 1.0))

_layouts = {}

def layout(lat):
    """Numerals around the rim: [(hour, x, y, text)]; crowded hours (near noon) are dropped, most important first."""
    key = round(lat, 1)
    if key in _layouts:
        return _layouts[key]
    order = [12, 6, 18, 9, 15, 8, 10, 14, 16, 7, 17, 11, 13, 0, 3, 21, 2, 4, 5, 19, 20, 22, 1, 23]
    boxes, out = [], []
    for h in order:
        txt = ROMAN[h % 12]
        w = smooth_width(txt, 7, 0.17)
        x, y = _pt(R_NUM, slot_angle(h, lat))
        box = (x - w / 2.0 - 1.5, y - 4.5, w + 3.0, 9.0)
        if any(box[0] < b[0] + b[2] and b[0] < box[0] + box[2] and box[1] < b[1] + b[3] and b[1] < box[1] + box[3]
               for b in boxes):
            continue
        boxes.append(box)
        out.append((h, x - w / 2.0, y - 3.5, txt))
    _layouts[key] = out
    return out

def draw_dial(cv, s, P, night):
    # stone, lip below it, speckled like engraved stone
    for y in range(DCY - int(RY) - 2, DCY + int(RY) + LIP + 3):
        for x in range(CX - int(RX) - 2, CX + int(RX) + 3):
            cm = _ecov(x, y)
            cl = _ecov(x, y, LIP)
            if cm <= 0 and cl <= 0:
                continue
            u, v = (x + 0.5 - CX) / RX, (y + 0.5 - DCY) / RY
            r = math.sqrt(u * u + v * v)
            n = _noise(x, y)
            if cm < 1.0 and cl > 0:
                cv.blend(x, y, _mul(P["lip"], 0.8 + 0.4 * n - 0.25 * max(0.0, v)), cl)
            if cm > 0:
                base = P["face"] if r < R_IN else P["ring"] if r < R_RIM else P["rim"]
                f = 1.0 - 0.10 * (u * 0.7 + v * 0.5) + (n - 0.5) * 0.20
                if n > 0.94:
                    f *= 0.74
                cv.blend(x, y, _mul(base, f), cm)
    # engraved rings
    _ellipse(cv, 0.996, 1.3, P["outline"])
    _ellipse(cv, R_RIM, 1.0, P["outline"], 0.8)
    _ellipse(cv, R_IN, 1.0, P["line"], 0.8)
    _ellipse(cv, 0.40, 0.8, P["line"], 0.28)
    _ellipse(cv, 0.24, 0.8, P["line"], 0.28)
    lat = s["lat"]
    for h in range(24):                                     # hour lines: day hours strong, night hours faint
        th = slot_angle(h, lat)
        day = 5 <= h <= 19
        cv.polyline([_pt(0.10, th), _pt(R_IN, th)], 1.25 if h == 12 else 0.95, P["line"], (0.85 if day else 0.25))
    hot = None if night or s["theta"] is None else hit_hour(s["theta"], lat)
    for h, x, y, txt in layout(lat):
        col = P["hot"] if h == hot else P["ink"] if 5 <= h <= 19 else tuple((p + q) // 2 for p, q in zip(P["ink"], P["ring"]))
        draw_smooth(cv, txt, x, int(round(y)), 7, col, 0.19 if h == hot else 0.17)
    if not night:
        a, b = _pt(0, 0), _pt(GN_LEN, 0)
        t = math.radians(s["theta"])
        d = s["d"]
        tip = (CX + d * math.sin(t) * RX, DCY - d * math.cos(t) * RY)
        _tri(cv, [a, b, tip], P["shadow"], 0.92, True)
        cv.polyline([a, tip], 2.4, P["shadow"], 0.92)
    # the gnomon: a raised triangular fin standing on the dial centre
    a, b = (CX + 1.5, DCY), (CX + 1.5, DCY - GN_LEN * RY)
    c = (b[0] + GN_LEAN, b[1] - GN_LIFT)
    _tri(cv, [(a[0] + 2.5, a[1]), (b[0] + 2.5, b[1]), (c[0] + 2.5, c[1])], _mul(P["fin"], 0.55), 1.0)    # the fin's thickness
    _tri(cv, [a, b, c], P["fin"], 1.0)
    cv.polyline([a, b, c, a], 1.0, P["outline"], 0.95)
    cv.polyline([(a[0] + 2.5, a[1]), (c[0] + 2.5, c[1]), (b[0] + 2.5, b[1])], 0.8, P["outline"], 0.7)
    cv.polyline([(a[0] + 1.2, a[1] - 1.5), (c[0] - 0.6, c[1] + 1.0)], 0.8, _mul(P["fin"], 1.15), 0.9)
    cv.dot(CX, DCY, 2.2, P["outline"])
    cv.dot(CX, DCY - 0.5, 1.2, P["fin"])

STARS = []
def _stars():
    if not STARS:
        seed = 12345
        while len(STARS) < 18:
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            x = 21 + (seed >> 8) % 119
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            y = 11 + (seed >> 8) % 66
            u, v = (x - CX) / RX, (y - DCY) / RY
            if u * u + v * v > 1.25 and (y > 12 or x < 60):
                STARS.append((x, y, 0.35 + (seed >> 5) % 5 / 8.0))
    return STARS

def footer_pill(cv, text, color):
    w = smooth_width(text, 7, 0.15)
    cv.rrect(CX - w // 2 - 5, 76, w + 10, 10, 5, (0, 0, 0), 0.85)
    csmooth(cv, text, 77, 7, color, 0.15)

def render(s):
    cv = Canvas()
    night = s["night"]
    P = NIGHT if night else PAL[s["style"]]
    if night:
        for x, y, b in _stars():
            cv.blend(x, y, (220, 228, 255), b)
        cv.dot(127, 23, 5.2, (244, 238, 205))                 # a crescent moon in the dark corner
        cv.dot(124.6, 21.4, 4.6, (0, 0, 0))
    draw_dial(cv, s, P, night)
    acc = PAL[s["style"]]["acc"]
    if night:                                                 # the time in small text on the dial
        w = smooth_width(s["hm"], 9, 0.16)
        cv.rrect(CX - w // 2 - 4, DCY + 6, w + 8, 14, 5, (10, 14, 30), 0.82)
        csmooth(cv, s["hm"], DCY + 8, 9, LABEL, 0.16)
        draw_smooth(cv, s["date"], L, 3, 7, LABEL2, 0.15)
        rsmooth(cv, "NO SHADOW", R, 3, 7, GRAY1, 0.15)
    elif s["digital"]:
        size = 8 if smooth_width(s["hm"], 8, 0.17) + smooth_width(s["date"], 8, 0.14) < 112 else 7
        draw_smooth(cv, s["hm"], L, 2, size, acc, 0.17)
        rsmooth(cv, s["date"], R, 2, size, LABEL2, 0.14)
    parts = []
    if s["off"]:
        parts.append("OFFSET %+dH" % s["off"])
    if s["hint"]:
        parts.append("INS+ENTER NOW" if s["off"] else "INS STYLE  INS+< > 1H")
    if parts:
        text = "  ".join(parts)
        while smooth_width(text, 7, 0.15) > R - L and len(parts) > 1:
            parts.pop()
            text = "  ".join(parts)
        footer_pill(cv, text, SYS_ORANGE if s["off"] else LABEL2)
    return cv

# ---------------------------------------------------------------- previews and checks
def fixed(y, mo, d, h, mi, tz=8):
    t = datetime.datetime(y, mo, d, h, mi, tzinfo=datetime.timezone(datetime.timedelta(hours=tz)))
    return lambda: t

def previews():
    out = []
    for name, args, kw in (("1_morning.png", (2026, 4, 12, 7, 40), {}),
                           ("2_noon.png", (2026, 4, 12, 12, 0), {"style": "bronze"}),
                           ("3_night.png", (2026, 4, 12, 12, 15), {"style": "night-blue", "off": 10})):
        a = App(fixed(*args), lambda: 0.0, dict, False, **kw)
        out.append((name, a.snapshot()))
    return out

def sim():
    bad = []
    def check(name, got, want):
        ok = (abs(got - want) < 1e-6) if isinstance(want, float) else got == want
        if not ok:
            bad.append(name)
            print("FAIL", name, "got", got, "want", want)
    def near(name, got, want, tol):
        if abs(got - want) > tol:
            bad.append(name)
            print("FAIL", name, "got", got, "want", want, "+-", tol)
    # the formula: noon points north, morning and afternoon are mirror images, 6 o'clock is due west / east
    check("noon is north", shadow_angle(25, 0), 0.0)
    check("symmetry", all(abs(shadow_angle(25, h) + shadow_angle(25, -h)) < 1e-9 for h in range(0, 180, 7)), True)
    near("6 am due west", shadow_angle(25, -90), -90.0, 1e-9)
    near("6 pm due east", shadow_angle(25, 90), 90.0, 1e-9)
    want = math.degrees(math.atan(math.sin(math.radians(25)) * math.tan(math.radians(15))))
    near("1 pm Taipei", shadow_angle(25, 15), want, 1e-9)
    check("shadow turns clockwise", all(shadow_angle(25, h) < shadow_angle(25, h + 5) for h in range(-90, 175, 5)), True)
    near("pole = hour angle", shadow_angle(90, 40), 40.0, 1e-9)
    eq = (shadow_angle(0, -45), shadow_angle(0, 45), shadow_angle(0, 120))
    check("equator is degenerate but finite", eq, (0.0, 0.0, 180.0))
    mirror = all(abs(shadow_angle(-33, h) + shadow_angle(33, h)) < 1e-9 for h in range(-170, 171, 10))
    check("south mirrors north", mirror, True)
    check("south noon still top", shadow_angle(-33, 0), 0.0)
    check("south afternoon turns counter-clockwise", shadow_angle(-33, 30) < 0 < shadow_angle(33, 30), True)
    # clock mode hits the right numeral for every hour, in both hemispheres
    for lat in (25.0, 45.0, -33.0, 64.0):
        for h in range(24):
            dt = datetime.datetime(2026, 3, 20, h, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
            sv = sun(dt, lat, 121.5, "clock")
            if hit_hour(sv["theta"], lat) != h:
                check("numeral for %d h at %g" % (h, lat), hit_hour(sv["theta"], lat), h)
    check("every numeral label is a roman numeral", {t for _, _, _, t in layout(25.0)} <= set(ROMAN), True)
    check("XII and VI are always labelled", {t for h, _, _, t in layout(25.0) if h in (12, 6, 18)}, {"XII", "VI"})
    check("no crash on odd latitudes", all(len(layout(la)) >= 2 for la in (0.0, 2.0, 89.0, -60.0)), True)
    # solar mode: longitude + equation of time are a modest correction
    tz = datetime.timezone(datetime.timedelta(hours=8))
    worst = 0.0
    for n in range(1, 366):
        dt = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=tz) + datetime.timedelta(days=n - 1)
        worst = max(worst, abs(solar_hour(dt, "solar", 121.5) - 12.0) * 60)
    check("solar correction under 25 min all year", worst < 25.0, True)
    def corr(mo, d, lon, mode="solar"):
        return (solar_hour(datetime.datetime(2026, mo, d, 12, 0, tzinfo=tz), mode, lon) - 12) * 60
    near("Taipei 12:00 early Nov", corr(11, 3, 121.5), 16.4 + 6.0, 2.0)
    near("Taipei 12:00 mid Feb", corr(2, 11, 121.5), -14.2 + 6.0, 2.0)
    near("on the meridian only EoT", corr(6, 1, 120.0), eot_minutes(152), 1e-6)
    check("clock mode ignores longitude", corr(6, 1, 10.0, "clock"), 0.0)
    check("naive time works in solar mode", 0 <= solar_hour(datetime.datetime(2026, 6, 1, 12, 0), "solar", 121.5) < 24, True)
    # sunrise and sunset
    r, st = day_span(25.0, 355)
    near("Taipei winter day length h", st - r, 10.4, 0.5)
    r, st = day_span(25.0, 172)
    near("Taipei summer day length h", st - r, 13.6, 0.5)
    r, st = day_span(64.1, 172)
    check("Reykjavik midsummer: long day", 19.0 < st - r < 23.5, True)
    r, st = day_span(64.1, 355)
    check("Reykjavik midwinter: short day", 2.5 < st - r < 5.0, True)
    check("polar night", day_span(80.0, 355), ("night", None))
    check("midnight sun", day_span(80.0, 172), ("day", None))
    check("equator is 12 h", abs(day_span(0.0, 80)[1] - day_span(0.0, 80)[0] - 12.0) < 0.2, True)
    for lat, m, d in ((64.1, 6, 21), (64.1, 12, 21), (80.0, 12, 21), (80.0, 6, 21), (-33.0, 12, 21), (0.0, 3, 20),
                      (90.0, 6, 21)):
        for h in range(24):
            sv = sun(datetime.datetime(2026, m, d, h, 30, tzinfo=tz), lat, 20.0, "solar")
            if not (math.isfinite(sv["theta"]) and SH_MIN - 1e-9 <= sv["d"] <= SH_MAX + 1e-9):
                check("finite %g %d %d" % (lat, m, d), sv, "finite")
    def pol(mo, h):
        return sun(datetime.datetime(2026, mo, 21, h, 0, tzinfo=tz), 80.0, 0.0, "clock")["night"]
    check("polar night: always night", all(pol(12, h) for h in range(24)), True)
    check("midnight sun: never night", not any(pol(6, h) for h in range(24)), True)
    # night follows the computed sunrise and sunset
    def night(h, mi, mo=6, d=21):
        return sun(datetime.datetime(2026, mo, d, h, mi, tzinfo=tz), 25.0, 121.5, "clock")["night"]
    check("noon is day", night(12, 0), False)
    check("23:00 is night", night(23, 0), True)
    check("03:00 is night", night(3, 0), True)
    check("summer 18:30 still day", night(18, 30), False)
    check("summer 19:30 night", night(19, 30), True)
    check("winter 17:30 night", night(17, 30, 12, 21), True)
    check("winter 16:30 day", night(16, 30, 12, 21), False)
    n = day_of_year(datetime.date(2026, 6, 21))
    rise, setv = day_span(25.0, n)
    rh, rm, sh, sm = int(rise), int(rise % 1 * 60), int(setv), int(setv % 1 * 60)
    check("night flips at sunrise", (night(rh, rm - 1), night(rh, rm + 2)), (True, False))
    check("night flips at sunset", (night(sh, sm - 2), night(sh, sm + 1)), (False, True))
    # shadow length: short at noon, longer towards the evening and morning, symmetric, strictly increasing
    ds = [sun(datetime.datetime(2026, 4, 12, 12, 0, tzinfo=tz) + datetime.timedelta(minutes=m), 25.0, 121.5, "clock")["d"]
          for m in range(0, 300, 30)]
    check("length grows away from noon", all(a < b for a, b in zip(ds, ds[1:])), True)
    a = sun(datetime.datetime(2026, 4, 12, 9, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    b = sun(datetime.datetime(2026, 4, 12, 15, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    near("morning and afternoon equal", a, b, 1e-9)
    check("length in range", all(SH_MIN <= v <= SH_MAX for v in ds), True)
    check("dawn longer than noon", ds[-1] > ds[0] + 0.15, True)
    wd = sun(datetime.datetime(2026, 12, 21, 12, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    sd = sun(datetime.datetime(2026, 6, 21, 12, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    check("winter noon shadow longer than summer", wd > sd, True)
    # the app: keys, offset, style, options, snapshots
    clk = [fixed(2026, 4, 12, 10, 20)()]
    t = [100.0]
    opts = dict(DEFAULTS)
    a = App(lambda: clk[0], lambda: t[0], lambda d: dict(opts), False)
    s = a.snapshot()
    check("snapshot hm", s["hm"], "10:20")
    check("snapshot date", s["date"], "SUN 12 APR")
    check("no hint without persist", s["hint"], False)
    check("snapshot is plain data", all(isinstance(v, (str, int, float, bool)) for v in s.values()), True)
    a.on_key("F11")
    s = a.snapshot()
    check("INS+RIGHT +1 h", (s["off"], s["hm"], s["hint"]), (1, "11:20", True))
    a.on_key("F10"); a.on_key("F10")
    check("INS+LEFT x2", (a.snapshot()["off"], a.snapshot()["hm"]), (-1, "09:20"))
    a.on_key("F13")
    check("INS+ENTER resets", (a.snapshot()["off"], a.snapshot()["hm"]), (0, "10:20"))
    for _ in range(14):
        a.on_key("F11")
    check("offset wraps at 12", a.off, -11)
    a.on_key("F13")
    a.on_key("F10")
    clk[0] = fixed(2026, 4, 12, 0, 20)()
    check("offset crosses midnight", (a.snapshot()["hm"], a.snapshot()["date"]), ("23:20", "SAT 11 APR"))
    a.on_key("F13")
    check("style cycle", [(a.on_key("F9"), a.style)[1] for _ in range(4)], ["bronze", "night-blue", "stone", "bronze"])
    t[0] += 10
    opts.update(lat=-33.9, mode="solar", style="night-blue", time_format=12, seconds_sweep=True)
    clk[0] = fixed(2026, 4, 12, 15, 5)() + datetime.timedelta(seconds=9)
    s = a.snapshot()
    check("options apply within seconds", (s["lat"], s["hm"], s["style"]), (-33.9, "3:05:09 PM", "night-blue"))
    check("store page style wins when changed", a.style, "night-blue")
    opts.update(show_digital=False, lat=500, lon="x", mode="bad", style="nope", time_format=7)
    t[0] += 10
    s = a.snapshot()
    got = (s["lat"], s["digital"], a.opt["mode"], a.opt["time_format"])
    check("bad options fall back", got, (90.0, False, "clock", 24))
    opts.update(lat=25.0)
    t[0] += 10
    a.snapshot()
    keyset = set(KEYS.values())
    check("INS_KEYS names real keys", all(v is None or v in keyset for v in INS_KEYS.values()), True)
    # every state draws inside x 21..139
    def inside(cv):
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                return False
        return True
    ok, n = True, 0
    for style in STYLES:
        for lat in (25.0, -33.9, 64.1, 0.0, 80.0, 90.0):
            for h in (0, 4, 7, 12, 15, 18, 21):
                for mode in ("clock", "solar"):
                    o = dict(lat=lat, mode=mode, seconds_sweep=(h % 2 == 0))
                    b = App(fixed(2026, 6 if lat > 60 else 12, 21, h, 7), lambda: 0.0, lambda d: o, False, style=style,
                            off=(h % 5) - 2)
                    b.hint_until = 5.0 if h in (4, 12) else 0
                    cv = render(b.snapshot())
                    n += 1
                    if not inside(cv):
                        ok = False
                        print("outside the safe area:", style, lat, h, mode)
    check("every state inside the safe area (%d renders)" % n, ok, True)
    for name, snap in previews():
        check("preview inside " + name, inside(render(snap)), True)
    p = previews()
    check("preview states", (p[0][1]["night"], p[1][1]["night"], p[2][1]["night"]), (False, False, True))
    check("noon shadow points north", p[1][1]["theta"], 0.0)
    check("morning shadow points west and is longer", p[0][1]["theta"] < -30 and p[0][1]["d"] > p[1][1]["d"], True)
    check("offset shows in the night preview", p[2][1]["off"], 10)
    print("sundial sim:", "ok" if not bad else "FAILED " + ", ".join(bad))
    return not bad
