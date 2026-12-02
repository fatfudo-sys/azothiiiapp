"""ROG AZOTH II world clock.

Your PC's local time in big digits with the date and week number, plus the time in two other cities.
A second layout shows only the time and the full date.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS layout (WORLD / BIG)   INS+RIGHT next city on line 1 (BIG layout: 12/24 h)   INS+DOWN next city on line 2
  INS+ESC quit   (INS+1/2/3 and INS+ENTER / INS+BACKSPACE work too)
  Spare keys: F9 layout   F10 city on line 1 (12/24 h)   F11 city on line 2   F12 quit
City times use Windows' own time-zone rules, which Windows Update keeps current; a built-in table is the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+DOWN": "F11"}

# display name, Windows time-zone id, standard UTC offset (minutes), daylight-saving rule used by the built-in fallback
CITIES = [
    ("HONOLULU", "Hawaiian Standard Time", -600, None), ("LOS ANGELES", "Pacific Standard Time", -480, "US"),
    ("DENVER", "Mountain Standard Time", -420, "US"), ("CHICAGO", "Central Standard Time", -360, "US"),
    ("MEXICO CITY", "Central Standard Time (Mexico)", -360, None), ("NEW YORK", "Eastern Standard Time", -300, "US"),
    ("TORONTO", "Eastern Standard Time", -300, "US"), ("BOGOTA", "SA Pacific Standard Time", -300, None),
    ("SAO PAULO", "E. South America Standard Time", -180, None), ("B. AIRES", "Argentina Standard Time", -180, None),
    ("UTC", "UTC", 0, None), ("LONDON", "GMT Standard Time", 0, "EU"), ("LISBON", "GMT Standard Time", 0, "EU"),
    ("PARIS", "Romance Standard Time", 60, "EU"), ("BERLIN", "W. Europe Standard Time", 60, "EU"),
    ("MADRID", "Romance Standard Time", 60, "EU"), ("ROME", "W. Europe Standard Time", 60, "EU"),
    ("LAGOS", "W. Central Africa Standard Time", 60, None), ("ATHENS", "GTB Standard Time", 120, "EU"),
    ("HELSINKI", "FLE Standard Time", 120, "EU"), ("JO'BURG", "South Africa Standard Time", 120, None),
    ("ISTANBUL", "Turkey Standard Time", 180, None), ("MOSCOW", "Russian Standard Time", 180, None),
    ("RIYADH", "Arab Standard Time", 180, None), ("DUBAI", "Arabian Standard Time", 240, None),
    ("KARACHI", "Pakistan Standard Time", 300, None), ("DELHI", "India Standard Time", 330, None),
    ("DHAKA", "Bangladesh Standard Time", 360, None), ("BANGKOK", "SE Asia Standard Time", 420, None),
    ("SINGAPORE", "Singapore Standard Time", 480, None), ("HONG KONG", "China Standard Time", 480, None),
    ("SHANGHAI", "China Standard Time", 480, None), ("TAIPEI", "Taipei Standard Time", 480, None),
    ("PERTH", "W. Australia Standard Time", 480, None), ("TOKYO", "Tokyo Standard Time", 540, None),
    ("SEOUL", "Korea Standard Time", 540, None), ("ADELAIDE", "Cen. Australia Standard Time", 570, "AU"),
    ("SYDNEY", "AUS Eastern Standard Time", 600, "AU"), ("BRISBANE", "E. Australia Standard Time", 600, None),
    ("AUCKLAND", "New Zealand Standard Time", 720, "NZ"),
]
CITY = {c[0]: c for c in CITIES}
DAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
          "NOVEMBER", "DECEMBER")
MIN = datetime.timedelta(minutes=1)

# ---- built-in fallback rules: (start month, which Sunday, hour, end month, which Sunday, hour, hours are UTC)
# hours are local standard time unless the last field says UTC; "which Sunday" -1 means the last one
RULES = {"US": (3, 2, 2, 11, 1, 1, False), "EU": (3, -1, 1, 10, -1, 1, True),
         "AU": (10, 1, 2, 4, 1, 2, False), "NZ": (9, -1, 2, 4, 1, 2, False)}

def _sunday(y, m, n):
    if n > 0:
        return 1 + (6 - datetime.date(y, m, 1).weekday()) % 7 + 7 * (n - 1)
    last = calendar.monthrange(y, m)[1]
    return last - (datetime.date(y, m, last).weekday() + 1) % 7

def rule_offset(std, rule, utc):
    """UTC offset in minutes at the naive UTC time `utc`, from the built-in rules."""
    if not rule:
        return std
    sm, sn, sh, em, en, eh, in_utc = RULES[rule]
    adj = (0 if in_utc else std) * MIN
    y = (utc + std * MIN).year
    s = datetime.datetime(y, sm, _sunday(y, sm, sn), sh) - adj
    e = datetime.datetime(y, em, _sunday(y, em, en), eh) - adj
    dst = (s <= utc < e) if s < e else not (e <= utc < s)
    return std + (60 if dst else 0)

# ---- Windows registry time zones (REG_TZI_FORMAT: Bias, StandardBias, DaylightBias, StandardDate, DaylightDate)
def tzi_parse(b):
    v = struct.unpack("<3l16H", b[:44])
    return v[0], v[1], v[2], v[3:11], v[11:19]

def _tzi_date(y, st):
    """A SYSTEMTIME transition rule (year, month, day of week, day, hour, minute, second, ms) as a date in year y."""
    year, month, dow, n, hh, mm, ss, _ = st
    if year:                                                  # an absolute date
        return datetime.datetime(year, month, n, hh, mm, ss)
    first_dow = (datetime.date(y, month, 1).weekday() + 1) % 7      # Sunday = 0, as in SYSTEMTIME
    day = 1 + (dow - first_dow) % 7 + 7 * (n - 1)             # n-th such weekday; 5 means the last one
    while day > calendar.monthrange(y, month)[1]:
        day -= 7
    return datetime.datetime(y, month, day, hh, mm, ss)

def tzi_offset(tzi, utc):
    """UTC offset in minutes at the naive UTC time `utc` for one parsed TZI record."""
    bias, sbias, dbias, std, dlt = tzi
    if not std[1] or not dlt[1]:                              # month 0: this zone has no daylight saving time
        return -(bias + sbias)
    y = (utc - bias * MIN).year
    start = _tzi_date(y, dlt) + (bias + sbias) * MIN          # DST starts: given in local standard time
    end = _tzi_date(y, std) + (bias + dbias) * MIN            # DST ends: given in local daylight time
    dst = (start <= utc < end) if start < end else not (end <= utc < start)
    return -(bias + (dbias if dst else sbias))

def load_windows_zones():
    """{zone id: {0: current rule, year: that year's rule, ...}} from the registry; {} on other systems."""
    zones = {}
    try:
        import winreg
    except ImportError:
        return zones
    base = "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Time Zones\\"
    for zid in {c[1] for c in CITIES}:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + zid) as k:
                z = {0: tzi_parse(winreg.QueryValueEx(k, "TZI")[0])}
                try:
                    with winreg.OpenKey(k, "Dynamic DST") as dk:
                        for i in range(winreg.QueryInfoKey(dk)[1]):
                            name, val, _ = winreg.EnumValue(dk, i)
                            if name.isdigit() and isinstance(val, bytes) and len(val) >= 44:
                                z[int(name)] = tzi_parse(val)
                except OSError:
                    pass
            zones[zid] = z
        except (OSError, struct.error, TypeError):
            pass                                              # unknown id on this Windows: the built-in rule is used
    return zones

def city_offset(city, utc, zones):
    _, zid, std, rule = city
    z = zones.get(zid)
    if not z:
        return rule_offset(std, rule, utc)
    years = sorted(k for k in z if k)
    y = (utc - z[0][0] * MIN).year
    if not years:
        t = z[0]
    else:                                                     # per-year rules; outside their range the nearest one applies
        t = z.get(y) or z[years[0] if y < years[0] else years[-1]]
    return tzi_offset(t, utc)

def real_clock():
    return datetime.datetime.now(), datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

def fmt_time(t, h24):
    if h24:
        return "%02d:%02d" % (t.hour, t.minute), ""
    return "%d:%02d" % (t.hour % 12 or 12, t.minute), "AM" if t.hour < 12 else "PM"

class App:
    def __init__(self, clock=real_clock, persist=True, zones=None):
        self.clock, self.persist = clock, persist
        self.zones = load_windows_zones() if zones is None else zones
        self.s = load_settings({"layout": 0, "h24": True, "a": "NEW YORK", "b": "TOKYO"}) if persist else \
            {"layout": 0, "h24": True, "a": "NEW YORK", "b": "TOKYO"}
        for k in ("a", "b"):
            if self.s[k] not in CITY:
                self.s[k] = "LONDON"
        self.hint_until = time.monotonic() + 8
    def start(self): pass
    def stop(self): pass
    def _next_city(self, slot, other):
        names = [c[0] for c in CITIES]
        i = names.index(self.s[slot])
        while True:
            i = (i + 1) % len(names)
            if names[i] != self.s[other]:
                self.s[slot] = names[i]; return
    def on_key(self, key):
        if key == "F9":
            self.s["layout"] ^= 1
        elif key == "F10":
            if self.s["layout"]: self.s["h24"] = not self.s["h24"]
            else: self._next_city("a", "b")
        elif key == "F11" and not self.s["layout"]:
            self._next_city("b", "a")
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings(self.s)
    def snapshot(self):
        local, utc = self.clock()
        hm, ampm = fmt_time(local, self.s["h24"])
        rows = []
        for k in ("a", "b"):
            t = utc + city_offset(CITY[self.s[k]], utc, self.zones) * MIN
            ct, ap = fmt_time(t, self.s["h24"])
            rows.append((self.s[k], ct + ap[:1], (t.date() - local.date()).days))
        return dict(layout=self.s["layout"], hm=hm, ampm=ampm, wd=local.weekday(), day=local.day, month=local.month,
                    year=local.year, week=local.isocalendar()[1], rows=rows, hint=time.monotonic() < self.hint_until)

ACCENT = SYS_ORANGE

def big_time(cv, s, y, sizes):
    """The time in large smooth digits, centred; AM / PM small beside it."""
    tag = 16 if s["ampm"] else 0
    size = fit_size(s["hm"], R - L + 1 - tag, sizes, 0.16)
    x = CX - (smooth_width(s["hm"], size, 0.16) + tag) // 2
    draw_smooth(cv, s["hm"], x, y, size, LABEL, 0.16)
    if s["ampm"]:
        draw_smooth(cv, s["ampm"], x + smooth_width(s["hm"], size, 0.16) + 3, y + 1, 8, ACCENT, 0.17)

def render(s):
    cv = Canvas()
    if s["layout"] == 0:                                      # WORLD: date, time, two cities
        if s["hint"]:
            header(cv, "INS VIEW", LABEL2, "INS+>\u25bc CITY")
        else:
            header(cv, "%s %d %s" % (DAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1][:3]), ACCENT, "W%02d" % s["week"])
        big_time(cv, s, 14, (30, 28, 26))
        for i, (name, t, dd) in enumerate(s["rows"]):         # each city on its own rounded card
            y = 51 + i * 17
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 15, 5, GRAY6)
            tw = smooth_width(t, 9, 0.16)
            mark = ("%+d" % dd) if dd else ""
            room = R - L - 6 - tw - (smooth_width(mark, 7) + 4 if mark else 0)
            while smooth_width(name, 8, 0.15) > room and len(name) > 1:
                name = name[:-1]
            draw_smooth(cv, name, L + 3, y + 4, 8, LABEL2, 0.15)
            rsmooth(cv, t, R - 3, y + 3, 9, LABEL, 0.16)
            if mark:
                rsmooth(cv, mark, R - 7 - tw, y + 4, 7, ACCENT, 0.17)
    else:                                                     # BIG: time and the full date
        big_time(cv, s, 6, (32, 30, 28, 26))
        if s["hint"]:
            csmooth(cv, "INS VIEW  INS+> 12/24H", 48, 7, LABEL2, 0.15)
        else:
            csmooth(cv, DAYS[s["wd"]], 45, 12, ACCENT, 0.17)
        csmooth(cv, "%d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"]), 63, 8, LABEL2, 0.14)
        csmooth(cv, "WEEK %d" % s["week"], 76, 7, GRAY2, 0.15)
    return cv

def _fixed(local, utc):
    return lambda: (local, utc)

def previews():
    D = datetime.datetime
    a = App(_fixed(D(2026, 12, 2, 14, 32), D(2026, 12, 2, 6, 32)), persist=False, zones={})
    a.hint_until = 0
    one = a.snapshot()
    a.s.update(layout=1, h24=False)
    two = a.snapshot()
    b = App(_fixed(D(2026, 7, 4, 21, 5), D(2026, 7, 5, 1, 5)), persist=False, zones={})       # New York evening
    b.hint_until = 0
    b.s.update(a="LONDON", b="SYDNEY", h24=False)
    three = b.snapshot()
    return [("1_world.png", one), ("2_big.png", two), ("3_cities.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # hand-checked 2026 transitions (UTC) for the built-in rules
    for name, std, rule, before, after, off_before, off_after in [
            ("NY spring", -300, "US", D(2026, 3, 8, 6, 59), D(2026, 3, 8, 7, 0), -300, -240),
            ("NY autumn", -300, "US", D(2026, 11, 1, 5, 59), D(2026, 11, 1, 6, 0), -240, -300),
            ("London spring", 0, "EU", D(2026, 3, 29, 0, 59), D(2026, 3, 29, 1, 0), 0, 60),
            ("Berlin autumn", 60, "EU", D(2026, 10, 25, 0, 59), D(2026, 10, 25, 1, 0), 120, 60),
            ("Sydney autumn", 600, "AU", D(2026, 4, 4, 15, 59), D(2026, 4, 4, 16, 0), 660, 600),
            ("Sydney spring", 600, "AU", D(2026, 10, 3, 15, 59), D(2026, 10, 3, 16, 0), 600, 660),
            ("Auckland autumn", 720, "NZ", D(2026, 4, 4, 13, 59), D(2026, 4, 4, 14, 0), 780, 720),
            ("Auckland spring", 720, "NZ", D(2026, 9, 26, 13, 59), D(2026, 9, 26, 14, 0), 720, 780)]:
        check(name + " before", rule_offset(std, rule, before), off_before)
        check(name + " after", rule_offset(std, rule, after), off_after)
    # the registry reader must agree with the built-in rules on records shaped like the ones Windows stores
    def blob(bias, dbias, std, dlt):
        return struct.pack("<3l16H", bias, 0, dbias, *std, *dlt)
    canned = {
        "US": (blob(300, -60, (0, 11, 0, 1, 2, 0, 0, 0), (0, 3, 0, 2, 2, 0, 0, 0)), -300),
        "EU": (blob(0, -60, (0, 10, 0, 5, 2, 0, 0, 0), (0, 3, 0, 5, 1, 0, 0, 0)), 0),
        "AU": (blob(-600, -60, (0, 4, 0, 1, 3, 0, 0, 0), (0, 10, 0, 1, 2, 0, 0, 0)), 600),
        "NZ": (blob(-720, -60, (0, 4, 0, 1, 3, 0, 0, 0), (0, 9, 0, 5, 2, 0, 0, 0)), 720),
    }
    for rule, (b, std) in canned.items():
        tzi, t, bad = tzi_parse(b), D(2025, 12, 30), 0
        while t < D(2028, 1, 3):
            bad += tzi_offset(tzi, t) != rule_offset(std, rule, t)
            t += 30 * MIN
        check("registry rule " + rule, bad, 0)
    check("no-DST record", tzi_offset(tzi_parse(blob(-540, 0, (0,) * 8, (0,) * 8)), D(2026, 7, 1)), 540)
    zones = {"Eastern Standard Time": {0: tzi_parse(canned["US"][0]),
                                       2026: tzi_parse(blob(300, -60, (0,) * 8, (0,) * 8))}}
    check("per-year rule wins", city_offset(CITY["NEW YORK"], D(2026, 7, 1), zones), -300)
    check("nearest year applies later", city_offset(CITY["NEW YORK"], D(2027, 7, 1), zones), -300)
    check("unknown zone falls back", city_offset(CITY["TOKYO"], D(2026, 7, 1), zones), 540)
    # snapshot: day marker and 12 h formatting
    a = App(_fixed(D(2026, 12, 2, 23, 30), D(2026, 12, 2, 15, 30)), persist=False, zones={})
    s = a.snapshot()
    check("rows", s["rows"], [("NEW YORK", "10:30", 0), ("TOKYO", "00:30", 1)])
    a.on_key("F9"); a.on_key("F10")
    check("12h", (a.snapshot()["hm"], a.snapshot()["ampm"]), ("11:30", "PM"))
    check("midnight 12h", fmt_time(D(2026, 1, 1, 0, 5), False), ("12:05", "AM"))
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11")
    check("cities advance", (a.s["a"], a.s["b"]), ("TORONTO", "SEOUL"))
    for sn in [x[1] for x in previews()] + [s]:
        render(sn)
    print("clock sim:", "ok" if ok else "FAILED")
    return ok
