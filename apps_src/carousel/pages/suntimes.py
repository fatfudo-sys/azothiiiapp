"""ROG AZOTH II Sun Times.

Sunrise, sunset and hours of daylight for a city, a countdown to the next sunset or sunrise, and an arc that
shows where the sun (or, at night, the moon symbol) is now. Places inside the polar circles show NO SUNSET /
NO SUNRISE and count the days until the sun sets or returns.
Everything is computed on this PC with the NOAA sunrise equation, good to a few minutes; nothing is fetched.
All times are in this PC's own time zone (LOCAL TIME), also for cities far away.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to step through the cities):
  F9 next city   F10 previous city   F11 12 / 24 hour   F12 quit
The first city is the listed one whose longitude fits this PC's time zone best.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, math
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
            "INS+BACKSPACE": None}                                           # used when it runs on its own
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("REYKJAVIK", 64.15, -21.94), ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41),
          ("MADRID", 40.42, -3.70), ("ROME", 41.90, 12.50), ("TROMSO", 69.65, 18.96), ("MOSCOW", 55.76, 37.62),
          ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24), ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05),
          ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21), ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82),
          ("HONG KONG", 22.32, 114.17), ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98),
          ("SYDNEY", -33.87, 151.21), ("AUCKLAND", -36.85, 174.76)]
NAMES = [c[0] for c in CITIES]
DAY, EPOCH = 86400, 719163     # seconds in a day; the ordinal of 1970-01-01
SCAN_DAYS = 200                # how far ahead to look for the sun's return in the polar regions

def sun_day(lat, lon, ordinal):
    """NOAA sunrise equation for one solar day at a place: (sunrise, sunset, polar), the two instants in seconds since
    1970 UTC. In the polar regions the instants are None and polar is "day" (sun never sets) or "night"."""
    rad = math.radians
    t = (ordinal + 1721425.0 - lon / 360.0 - 2451545.0) / 36525.0        # Julian centuries since 2000, at local noon
    l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360.0         # mean longitude of the sun
    m = rad(357.52911 + t * (35999.05029 - 0.0001537 * t))               # mean anomaly
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)               # eccentricity of the earth's orbit
    c = (math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * m) * (0.019993 - 0.000101 * t)
         + math.sin(3 * m) * 0.000289)                                   # equation of the centre
    om = rad(125.04 - 1934.136 * t)
    lam = rad(l0 + c - 0.00569 - 0.00478 * math.sin(om))                 # apparent longitude
    eps = rad(23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0 + 0.00256 * math.cos(om))
    decl = math.asin(math.sin(eps) * math.sin(lam))
    y = math.tan(eps / 2.0) ** 2
    eot = 4.0 * math.degrees(y * math.sin(2 * rad(l0)) - 2 * e * math.sin(m) + 4 * e * y * math.sin(m) * math.cos(2 * rad(l0))
                             - 0.5 * y * y * math.sin(4 * rad(l0)) - 1.25 * e * e * math.sin(2 * m))    # minutes
    noon = (ordinal - EPOCH) * DAY + (720.0 - 4.0 * lon - eot) * 60.0
    # the sun's centre 0.833 degrees below the horizon: refraction plus the radius of the disc
    x = (math.cos(rad(90.833)) - math.sin(rad(lat)) * math.sin(decl)) / (math.cos(rad(lat)) * math.cos(decl))
    if x >= 1.0:
        return None, None, "night"
    if x <= -1.0:
        return None, None, "day"
    ha = math.degrees(math.acos(x)) * 240.0                              # half the day, in seconds
    return noon - ha, noon + ha, ""

def solar_ordinal(lon, ts):
    """The date, as an ordinal, by the sun at this longitude (mean solar time), so that the day's noon is near `ts`."""
    return int((ts + lon * 240.0) // DAY) + EPOCH

def sun_state(lat, lon, ts):
    """Everything the screen needs at instant `ts`: today's sunrise and sunset, whether the sun is up, the next
    change (kind, instant) and how far along its arc the sun or the night is (0..1)."""
    d = solar_ordinal(lon, ts)
    rise, sset, polar = sun_day(lat, lon, d)
    up = polar == "day" or (not polar and rise <= ts < sset)
    nxt = None
    for k in range(SCAN_DAYS):                                 # the next sunset while it is up, else the next sunrise
        r, s, _ = sun_day(lat, lon, d + k)
        when = s if up else r
        if when is not None and when > ts:
            nxt = ("SUNSET" if up else "SUNRISE", when)
            break
    frac = 0.5
    if up and not polar:
        frac = (ts - rise) / (sset - rise)
    elif not up and nxt:
        prev = sset if (not polar and ts >= sset) else sun_day(lat, lon, d - 1)[1]
        if prev is not None and prev <= ts:
            frac = (ts - prev) / (nxt[1] - prev)
    return dict(rise=rise, set=sset, polar=polar, up=up, next=nxt, frac=max(0.0, min(1.0, frac)))

def system_offset(ts):
    """This PC's UTC offset in seconds (east is positive) at the instant `ts`; 0 when it cannot be found."""
    try:
        return int(datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).astimezone().utcoffset().total_seconds())
    except (OSError, OverflowError, ValueError, AttributeError):
        return 0

def guess_city(offset_s):
    """Index of the city whose longitude is nearest to the middle of a time zone (15 degrees for every hour)."""
    want = offset_s / 240.0
    return min(range(len(CITIES)), key=lambda i: abs((CITIES[i][2] - want + 180.0) % 360.0 - 180.0))

def minute(ts):
    """An instant rounded to the nearest whole minute, in minutes since 1970."""
    return int((ts + 30) // 60)

def clock_text(mins, h12):
    """Minutes since local midnight (any whole number of minutes) as 17:04 or 5:04PM."""
    h, m = mins // 60 % 24, mins % 60
    if h12:
        return "%d:%02d%s" % (h % 12 or 12, m, "AM" if h < 12 else "PM")
    return "%02d:%02d" % (h, m)

def span_text(mins):
    return "%dH %02dM" % (mins // 60, mins % 60) if mins >= 60 else "%dM" % mins

class App:
    def __init__(self, now=time.time, offset=system_offset, persist=True):
        self.now, self.offset, self.persist = now, offset, persist
        d = {"city": "", "h12": False}
        self.s = load_settings(d) if persist else d
        if self.s["city"] not in NAMES:
            # first run: the city that fits this PC's standard time (the smaller of the winter and summer offsets)
            year = time.gmtime(now()).tm_year
            jan, jul = ((datetime.date(year, mo, 1).toordinal() - EPOCH) * DAY for mo in (1, 7))
            self.s["city"] = NAMES[guess_city(min(offset(jan), offset(jul)))]
        self.memo = (None, None)                               # the last (key, state): the sun is computed once a minute
        self.hint_until = now() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        i = NAMES.index(self.s["city"])
        if key == "F9":
            self.s["city"] = NAMES[(i + 1) % len(NAMES)]
        elif key == "F10":
            self.s["city"] = NAMES[(i - 1) % len(NAMES)]
        elif key == "F11":
            self.s["h12"] = not self.s["h12"]
        self.hint_until = self.now() + 5
        if self.persist:
            save_settings(self.s)
    def snapshot(self):
        ts = self.now()
        name, lat, lon = CITIES[NAMES.index(self.s["city"])]
        key = (name, int(ts // 60))
        if self.memo[0] != key:
            self.memo = (key, sun_state(lat, lon, ts))
        st, h12, off = self.memo[1], self.s["h12"], self.offset(ts) // 60
        now_min = int(ts // 60)
        out = dict(city=name, clock=clock_text(now_min + off, h12), up=st["up"], polar=st["polar"], rise="", set="",
                   x=int(round(st["frac"] * 100)), light="24H 00M" if st["polar"] == "day" else "0H 00M", next="",
                   hint=ts < self.hint_until)
        if not st["polar"]:
            out.update(rise=clock_text(minute(st["rise"]) + off, h12), set=clock_text(minute(st["set"]) + off, h12),
                       light=span_text(minute(st["set"]) - minute(st["rise"])))
        if st["next"]:
            kind, when = st["next"]
            left = minute(when) - now_min                      # the same arithmetic the reader would do with the two times
            if left >= 48 * 60:
                out["next"] = "%s IN %d DAYS" % (kind, left // 1440)
            else:
                out["next"] = "%s IN %s" % (kind, span_text(left)) if left > 0 else kind + " NOW"
        return out

HORIZON, ARC_RX, ARC_RY, LABEL_Y = 46, 46, 28, 28
SUN, DUSK, MOON, NIGHT = SYS_YELLOW, SYS_ORANGE, (214, 222, 240), SYS_INDIGO
# the room the sun and the moon take on the arc (the checks make sure this never reaches the text)
SUN_ROWS = (".....y.....", ".y...y...y.", "..y.....y..", "....yyy....", "...yyyyy...", "yy.yyyyy.yy", "...yyyyy...",
            "....yyy....", "..y.....y..", ".y...y...y.", ".....y.....")
MOON_ROWS = ("...mmm...", "..mmm....", ".mmm.....", ".mmm.....", ".mmm.....", ".mmmm...m", "..mmmmmm.", "...mmmm..")
STARS = ((30, 14), (41, 22), (52, 12), (97, 13), (112, 20), (127, 15), (120, 30), (36, 33), (66, 17), (88, 24))

def arc_xy(p):
    """A point on the arc; p runs from 0 (the left foot, sunrise) to 100 (the right foot, sunset)."""
    a = math.pi * p / 100.0
    return int(round(CX - ARC_RX * math.cos(a))), int(round(HORIZON - ARC_RY * math.sin(a)))

def arc_line(p0, p1):
    """The arc from p0 to p1 as points for a smooth line."""
    n = max(1, int((p1 - p0) / 2.5 + 0.5))
    return [(CX - ARC_RX * math.cos(math.pi * (p0 + (p1 - p0) * i / n) / 100.0) + 0.5,
             HORIZON - ARC_RY * math.sin(math.pi * (p0 + (p1 - p0) * i / n) / 100.0) + 0.5) for i in range(n + 1)]

def render(s):
    cv = Canvas()
    up = s["up"]
    accent = SUN if up else NIGHT
    if not up:
        for i, (x, y) in enumerate(STARS):
            cv.dot(x + 0.5, y + 0.5, 0.8, GRAY1 if i % 3 else LABEL, 0.8)
    cv.polyline(arc_line(0, 100), 1.2, GRAY4)                  # the whole path, and brighter where the sun has been
    if s["x"] > 0:
        cv.polyline(arc_line(0, s["x"]), 1.6, accent)
    x, y = arc_xy(s["x"])
    if up:
        cv.dot(x + 0.5, y + 0.5, 6.0, SUN, 0.28)
        cv.dot(x + 0.5, y + 0.5, 4.0, SUN)
    else:                                                      # a crescent: a disc with a bite out of it
        cv.dot(x + 0.5, y + 0.5, 5.5, BLACK)
        cv.dot(x + 0.5, y + 0.5, 4.3, MOON)
        cv.dot(x + 2.7, y - 1.2, 3.6, BLACK)
    cv.rect(X0, HORIZON + 1, X1 - X0 + 1, 8, BLACK)            # whatever is below the horizon is hidden
    cv.rect(L, HORIZON, R - L + 1, 1, GRAY3)
    wide = smooth_width(s["city"], 8, 0.17) + smooth_width(s["clock"], 8, 0.14) > R - L - 7
    draw_smooth(cv, s["city"], L, 3 if wide else 2, 7 if wide else 8, accent, 0.17)    # a long name beside a 12-hour clock
    rsmooth(cv, s["clock"], R, 2, 8, LABEL, 0.14)
    csmooth(cv, "DAYLIGHT", LABEL_Y - 1, 7, LABEL2, 0.15)      # under the arc, where the sun never passes
    csmooth(cv, s["light"], LABEL_Y + 8, 9, LABEL, 0.16)
    if s["polar"]:
        csmooth(cv, "NO SUNSET" if s["polar"] == "day" else "NO SUNRISE", 51, 9, SUN if s["polar"] == "day" else MOON, 0.16)
    else:
        draw_smooth(cv, "▲ " + s["rise"], L, 51, 9, SUN, 0.16)
        rsmooth(cv, "▼ " + s["set"], R, 51, 9, DUSK, 0.16)
    if s["next"]:
        size = fit_size(s["next"], R - L + 1, (8, 7))
        csmooth(cv, s["next"], 65, size, DUSK if s["next"].startswith("SUNSET") else SUN, 0.15)
    keys = "%s CITY %s 12/24H" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
    footer(cv, keys if s["hint"] else "LOCAL TIME", GRAY1 if s["hint"] else GRAY2)
    return cv

def utc(y, mo, d, h=0, mi=0):
    """Seconds since 1970 of a UTC date and time (for the sample screens and the checks)."""
    return (datetime.date(y, mo, d).toordinal() - EPOCH) * DAY + h * 3600 + mi * 60

def _app(city, ts, offset_h, h12=False, hint=False):
    a = App(lambda: ts, lambda t: int(offset_h * 3600), persist=False)
    a.s.update(city=city, h12=h12)
    if not hint:
        a.hint_until = 0
    return a

def previews():
    one = _app("TAIPEI", utc(2026, 12, 2, 6, 32), 8).snapshot()                    # 14:32 in Taipei
    two = _app("LONDON", utc(2026, 6, 21, 21, 40), 1, h12=True, hint=True).snapshot()   # a summer evening, 12-hour clock
    three = _app("TROMSO", utc(2026, 12, 21, 11, 5), 1).snapshot()                 # the polar night
    return [("1_day.png", one), ("2_night.png", two), ("3_polar_night.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def near(name, got, want, tol=300):
        check(name + " (within 5 minutes)", got is not None and abs(got - want) <= tol, True)
    d = datetime.date
    r, s, p = sun_day(51.51, -0.13, d(2026, 6, 21).toordinal())
    near("London sunrise on the longest day", r, utc(2026, 6, 21, 3, 43))
    near("London sunset", s, utc(2026, 6, 21, 20, 21))
    r, s, p = sun_day(-33.87, 151.21, d(2026, 12, 21).toordinal())
    near("Sydney sunrise falls on the previous UTC day", r, utc(2026, 12, 20, 18, 41))
    near("Sydney sunset", s, utc(2026, 12, 21, 9, 5))
    r, s, p = sun_day(1.35, 103.82, d(2026, 3, 20).toordinal())
    near("Singapore sunrise at the equinox", r, utc(2026, 3, 19, 23, 6))
    near("Singapore sunset", s, utc(2026, 3, 20, 11, 13))
    check("day length at the equator is about 12 h 7 m", 12 * 3600 < s - r < 12 * 3600 + 600, True)
    check("78 north in June: the sun never sets", sun_day(78.0, 15.0, d(2026, 6, 21).toordinal()), (None, None, "day"))
    check("78 north in December: it never rises", sun_day(78.0, 15.0, d(2026, 12, 21).toordinal()), (None, None, "night"))
    check("78 south has the opposite seasons", (sun_day(-78.0, 15.0, d(2026, 6, 21).toordinal())[2],
                                                sun_day(-78.0, 15.0, d(2026, 12, 21).toordinal())[2]), ("night", "day"))
    check("the solar date follows the longitude", (solar_ordinal(151.21, utc(2026, 12, 20, 18, 41)) - EPOCH,
                                                   solar_ordinal(-118.24, utc(2026, 12, 21, 3, 0)) - EPOCH,
                                                   solar_ordinal(0.0, utc(2026, 12, 21, 3, 0)) - EPOCH),
          tuple(d(2026, 12, x).toordinal() - EPOCH for x in (21, 20, 21)))
    # London, 21 June 2026, PC on British summer time (UTC+1)
    def london(h, mi, day=21, **kw):
        return _app("LONDON", utc(2026, 6, day, h, mi), 1, **kw).snapshot()
    v = london(2, 30)
    check("before sunrise", (v["rise"], v["set"], v["next"], v["up"], v["clock"]),
          ("04:43", "21:22", "SUNRISE IN 1H 13M", False, "03:30"))
    check("day length", v["light"], "16H 39M")
    v = london(17, 11)
    check("during the day", (v["next"], v["up"], v["polar"]), ("SUNSET IN 3H 11M", True, ""))
    check("the sun is well past the middle of its arc", 70 < v["x"] < 90, True)
    check("the last minutes", london(20, 0)["next"], "SUNSET IN 22M")
    v = london(21, 40)
    check("after sunset: tomorrow's sunrise", (v["next"], v["up"]), ("SUNRISE IN 6H 03M", False))
    check("the night has only just begun", 0 < v["x"] < 30, True)
    check("noon is the top of the arc", london(12, 2)["x"], 50)
    v = london(17, 11, h12=True)
    check("12-hour clock", (v["rise"], v["set"], v["clock"]), ("4:43AM", "9:22PM", "6:11PM"))
    check("clock text", [clock_text(m, True) for m in (0, 59, 720, 779, 1439, 1440 + 61)] + [clock_text(-30, False)],
          ["12:00AM", "12:59AM", "12:00PM", "12:59PM", "11:59PM", "1:01AM", "23:30"])
    check("a far city is shown in this PC's time", _app("TOKYO", utc(2026, 6, 21, 12, 0), 1).snapshot()["rise"], "20:26")
    # the polar regions
    v = _app("TROMSO", utc(2026, 12, 21, 11, 5), 1).snapshot()
    check("polar night", (v["polar"], v["rise"], v["set"], v["light"], v["up"], v["next"]),
          ("night", "", "", "0H 00M", False, "SUNRISE IN 24 DAYS"))
    v = _app("TROMSO", utc(2026, 6, 21, 11, 5), 2).snapshot()
    check("polar day", (v["polar"], v["light"], v["up"], v["next"], v["x"]), ("day", "24H 00M", True, "SUNSET IN 35 DAYS", 50))
    st = sun_state(78.0, 15.0, utc(2026, 12, 21, 12, 0))
    check("far north the sun returns in February", (st["next"][0], time.gmtime(st["next"][1])[:2]), ("SUNRISE", (2027, 2)))
    st = sun_state(89.9, 0.0, utc(2026, 12, 21, 12, 0))
    check("almost at the pole it returns in March", (st["next"][0], time.gmtime(st["next"][1])[:2], st["up"]),
          ("SUNRISE", (2027, 3), False))
    v = _app("TROMSO", utc(2027, 1, 13, 11, 5), 1).snapshot()
    check("the last two days are counted in hours", (v["polar"], v["next"][:11], v["next"][-1]), ("night", "SUNRISE IN ", "M"))
    three_gone = v                                             # (a snapshot without a next change must draw too)
    # choices
    check("first city by time zone", [NAMES[guess_city(h * 3600)] for h in (8, 0, 1, -5, -8, 9, 5.5, 10, 12, -3, 3)],
          ["TAIPEI", "LONDON", "BERLIN", "NEW YORK", "LOS ANGELES", "TOKYO", "DELHI", "SYDNEY", "AUCKLAND", "SAO PAULO",
           "MOSCOW"])
    a = App(lambda: utc(2026, 7, 1, 12, 0), lambda t: 3600 if 4 <= time.gmtime(t).tm_mon <= 10 else 0, persist=False)
    check("summer time does not shift the first city", a.s["city"], "LONDON")
    a.on_key("F10")
    check("F10 previous city", a.s["city"], "REYKJAVIK")
    for _ in range(len(NAMES)):
        a.on_key("F9")
    check("F9 goes round the whole list", a.s["city"], "REYKJAVIK")
    a.s["city"] = NAMES[0]; a.on_key("F10")
    check("and wraps backwards", a.s["city"], NAMES[-1])
    a.on_key("F11")
    check("F11 switches the clock", (a.s["h12"], a.snapshot()["clock"], a.snapshot()["hint"]), (True, "1:00PM", True))
    check("city names fit beside the clock", [n for n in NAMES if len(n) > 11], [])
    for name, lat, lon in CITIES:                              # every city, through a whole year: nothing breaks, text fits
        for day in range(0, 365, 13):
            v = _app(name, utc(2026, 1, 1, 5, 17) + day * DAY, 8, h12=True).snapshot()
            if len(v["next"]) > 19 or not 0 <= v["x"] <= 100 or len(v["city"]) + len(v["clock"]) > 18:
                check("fits: %s day %d" % (name, day), v, None)
            render(v)
    label = Canvas()
    ctext(label, "DAYLIGHT", LABEL_Y, 1, WHITE); ctext(label, "24H 00M", LABEL_Y + 9, 1, WHITE)
    draw_text(label, "MEXICO CITY", L, 2, 1, WHITE); rtext(label, "12:59PM", R, 2, 1, WHITE)
    for x in range(101):                                       # the sun and the moon never cover the text, wherever they are
        for rows, dx in ((SUN_ROWS, 5), (MOON_ROWS, 4)):
            sun = Canvas()
            sun.sprite(rows, arc_xy(x)[0] - dx, arc_xy(x)[1] - dx, {"y": WHITE, "m": WHITE})
            if any(a and b for a, b in zip(sun.px, label.px)):
                check("sun or moon clear of the text at %d" % x, False, True)
    check("the arc stays inside the safe area", (arc_xy(0), arc_xy(50), arc_xy(100)),
          ((CX - ARC_RX, HORIZON), (CX, HORIZON - ARC_RY), (CX + ARC_RX, HORIZON)))
    for _, sn in previews() + [("", london(2, 30)), ("", london(17, 11, hint=True)), ("", dict(three_gone, next=""))]:
        render(sn)
    print("suntimes sim:", "ok" if ok else "FAILED")
    return ok
