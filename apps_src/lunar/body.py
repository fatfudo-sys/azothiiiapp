"""ROG AZOTH II Lunar Calendar.

Today's date in the traditional lunar calendar on a tear-off calendar page, the 24 solar terms on a season wheel and a
list of what comes next. Everything is computed on this PC from astronomical formulas; nothing is downloaded.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS page    INS+> next day    INS+< previous day    INS+Esc quit
Data: none. New moons and solar terms follow J. Meeus, Astronomical Algorithms (truncated VSOP87), in UTC+8.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime
QUIT_KEY = False
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = (0x7D, 0x7E)
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+UP": None, "INS+DOWN": None,
            "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
FIRST_YEAR, LAST_YEAR = 1950, 2099
PAGES = ("day", "wheel", "list")
BACK_AFTER = 90.0                                              # seconds without a key: back to today

# ---------------------------------------------------------------- astronomy (Meeus)
def delta_t(y):
    """TT - UT in seconds (Espenak and Meeus polynomials)."""
    if y < 1961:
        t = y - 1950
        return 29.07 + 0.407 * t - t * t / 233.0 + t ** 3 / 2547.0
    if y < 1986:
        t = y - 1975
        return 45.45 + 1.067 * t - t * t / 260.0 - t ** 3 / 718.0
    if y < 2005:
        t = y - 2000
        return 63.86 + 0.3345 * t - 0.060374 * t ** 2 + 0.0017275 * t ** 3 + 0.000651814 * t ** 4 + 0.00002373599 * t ** 5
    if y < 2050:
        t = y - 2000
        return 62.92 + 0.32217 * t + 0.005589 * t * t
    return -20 + 32 * ((y - 1820) / 100.0) ** 2 - 0.5628 * (2150 - y)

_NEW = ((-0.40720, 0, 0, 1, 0, 0), (0.17241, 1, 1, 0, 0, 0), (0.01608, 0, 0, 2, 0, 0), (0.01039, 0, 0, 0, 2, 0),
        (0.00739, 1, -1, 1, 0, 0), (-0.00514, 1, 1, 1, 0, 0), (0.00208, 2, 2, 0, 0, 0), (-0.00111, 0, 0, 1, -2, 0),
        (-0.00057, 0, 0, 1, 2, 0), (0.00056, 1, 1, 2, 0, 0), (-0.00042, 0, 0, 3, 0, 0), (0.00042, 1, 1, 0, 2, 0),
        (0.00038, 1, 1, 0, -2, 0), (-0.00024, 1, -1, 2, 0, 0), (-0.00017, 0, 0, 0, 0, 1), (-0.00007, 0, 2, 1, 0, 0),
        (0.00004, 0, 0, 2, -2, 0), (0.00004, 0, 3, 0, 0, 0), (0.00003, 0, 1, 1, -2, 0), (0.00003, 0, 0, 2, 2, 0),
        (-0.00003, 0, 1, 1, 2, 0), (0.00003, 0, -1, 1, 2, 0), (-0.00002, 0, -1, 1, -2, 0), (-0.00002, 0, 1, 3, 0, 0),
        (0.00002, 0, 0, 4, 0, 0))                              # (amplitude, power of E, M, M', F, Omega)
_PLANETS = ((299.77, 0.107408, 325), (251.88, 0.016321, 165), (251.83, 26.651886, 164), (349.42, 36.412478, 126),
            (84.66, 18.206239, 110), (141.74, 53.303771, 62), (207.14, 2.453732, 60), (154.84, 7.306860, 56),
            (34.52, 27.261239, 47), (207.19, 0.121824, 42), (291.34, 1.844379, 40), (161.72, 24.198154, 37),
            (239.56, 25.513099, 35), (331.55, 3.592518, 23))

def new_moon(k):
    """Julian day (terrestrial time) of new moon number k (0 = January 2000)."""
    t = k / 1236.85
    e = 1 - 0.002516 * t - 0.0000074 * t * t
    m = 2.5534 + 29.10535670 * k - 0.0000014 * t * t
    mp = 201.5643 + 385.81693528 * k + 0.0107582 * t * t + 0.00001238 * t ** 3
    f = 160.7108 + 390.67050284 * k - 0.0016118 * t * t - 0.00000227 * t ** 3
    om = 124.7746 - 1.56375588 * k + 0.0020672 * t * t
    jd = 2451550.09766 + 29.530588861 * k + 0.00015437 * t * t - 0.000000150 * t ** 3
    for amp, pe, a, b, c, d in _NEW:
        jd += amp * e ** pe * math.sin(math.radians(a * m + b * mp + c * f + d * om))
    for i, (base, rate, amp) in enumerate(_PLANETS):
        jd += amp * 1e-6 * math.sin(math.radians(base + rate * k - (0.009173 * t * t if i == 0 else 0)))
    return jd

# Earth's heliocentric longitude, VSOP87 (amplitude in 1e-8 rad, phase, rate per thousand years), largest terms
_L = (
    ((175347046, 0, 0), (3341656, 4.6692568, 6283.07585), (34894, 4.6261, 12566.1517), (3497, 2.7441, 5753.3849),
     (3418, 2.8289, 3.5231), (3136, 3.6277, 77713.7715), (2676, 4.4181, 7860.4194), (2343, 6.1352, 3930.2097),
     (1324, 0.7425, 11506.7698), (1273, 2.0371, 529.691), (1199, 1.1096, 1577.3435), (990, 5.233, 5884.927),
     (902, 2.045, 26.298), (857, 3.508, 398.149), (780, 1.179, 5223.694), (753, 2.533, 5507.553),
     (505, 4.583, 18849.228), (492, 4.205, 775.523), (357, 2.92, 0.067), (317, 5.849, 11790.629),
     (284, 1.899, 796.298), (271, 0.315, 10977.079), (243, 0.345, 5486.778), (206, 4.806, 2544.314),
     (205, 1.869, 5573.143), (202, 2.458, 6069.777), (156, 0.833, 213.299), (132, 3.411, 2942.463),
     (126, 1.083, 20.775), (115, 0.645, 0.98), (103, 0.636, 4694.003), (102, 0.976, 15720.839),
     (102, 4.267, 7.114), (99, 6.21, 2146.17), (98, 0.68, 155.42), (86, 5.98, 161000.69), (85, 1.3, 6275.96),
     (85, 3.67, 71430.7), (80, 1.81, 17260.15), (79, 3.04, 12036.46), (75, 1.76, 5088.63), (74, 3.5, 3154.69),
     (74, 4.68, 801.82), (70, 0.83, 9437.76), (62, 3.98, 8827.39), (61, 1.82, 7084.9), (57, 2.78, 6286.6),
     (56, 4.39, 14143.5), (56, 3.47, 6279.55), (52, 0.19, 12139.55)),
    ((628331966747, 0, 0), (206059, 2.678235, 6283.07585), (4303, 2.6351, 12566.1517), (425, 1.59, 3.523),
     (119, 5.796, 26.298), (109, 2.966, 1577.344), (93, 2.59, 18849.23), (72, 1.14, 529.69), (68, 1.87, 398.15),
     (67, 4.41, 5507.55), (59, 2.89, 5223.69), (56, 2.17, 155.42), (45, 0.4, 796.3), (36, 0.47, 775.52),
     (29, 2.65, 7.11), (21, 5.34, 0.98), (19, 1.85, 5486.78), (19, 4.97, 213.3), (17, 2.99, 6275.96),
     (16, 0.03, 2544.31), (16, 1.43, 2146.17), (15, 1.21, 10977.08)),
    ((52919, 0, 0), (8720, 1.0721, 6283.0758), (309, 0.867, 12566.152), (27, 0.05, 3.52), (16, 5.19, 26.3),
     (16, 3.68, 155.42), (10, 0.76, 18849.23), (9, 2.06, 77713.77), (7, 0.83, 775.52), (5, 4.66, 1577.34)),
    ((289, 5.844, 6283.076), (35, 0, 0), (17, 5.49, 12566.15), (3, 5.2, 155.42), (1, 4.72, 3.52)),
    ((114, 3.142, 0), (8, 4.13, 6283.08), (1, 3.84, 12566.15)))

def sun_longitude(jd):
    """Apparent geocentric ecliptic longitude of the Sun in degrees at a Julian day (terrestrial time)."""
    tau = (jd - 2451545.0) / 365250.0
    lon = 0.0
    for power, series in enumerate(_L):
        lon += sum(a * math.cos(b + c * tau) for a, b, c in series) * tau ** power
    t = tau * 10.0
    g = math.radians(357.52911 + 35999.05029 * t)
    r = 1.000140 - 0.016708 * math.cos(g) - 0.000141 * math.cos(2 * g)
    om = math.radians(125.04452 - 1934.136261 * t)
    ls, lm = math.radians(280.4665 + 36000.7698 * t), math.radians(218.3165 + 481267.8813 * t)
    nut = -17.20 * math.sin(om) - 1.32 * math.sin(2 * ls) - 0.23 * math.sin(2 * lm) + 0.21 * math.sin(2 * om)
    return (math.degrees(lon / 1e8) + 180.0 + (nut - 0.09033 - 20.4898 / r) / 3600.0) % 360.0

EPOCH = 1721425                                                # Julian day number - date.toordinal()

def china_date(jd):
    """The calendar date in UTC+8 of a terrestrial-time Julian day."""
    year = 2000 + (jd - 2451545.0) / 365.25
    ut = jd - delta_t(year) / 86400.0 + 8.0 / 24.0
    return datetime.date.fromordinal(int(math.floor(ut + 0.5)) - EPOCH)

# terms in calendar order; term i of a year is when the Sun reaches (285 + 15 i) degrees
TERMS = ("小寒", "大寒", "立春", "雨水", "驚蟄", "春分", "清明", "穀雨", "立夏", "小滿", "芒種", "夏至",
         "小暑", "大暑", "立秋", "處暑", "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至")
TERMS_EN = ("MINOR COLD", "MAJOR COLD", "SPRING BEGINS", "RAIN WATER", "INSECTS WAKE", "SPRING EQUINOX", "CLEAR BRIGHT",
            "GRAIN RAIN", "SUMMER BEGINS", "GRAIN FILLS", "GRAIN IN EAR", "SUMMER SOLSTICE", "MINOR HEAT", "MAJOR HEAT",
            "AUTUMN BEGINS", "HEAT ENDS", "WHITE DEW", "AUTUMN EQUINOX", "COLD DEW", "FROST FALLS", "WINTER BEGINS",
            "MINOR SNOW", "MAJOR SNOW", "WINTER SOLSTICE")
_cache = {}

def term_date(year, i):
    """The date (UTC+8) of term i (0 = Minor Cold, early January) of a Gregorian year."""
    key = ("t", year, i)
    if key not in _cache:
        target = (285 + 15 * i) % 360
        jd = datetime.date(year, 1, 1).toordinal() + EPOCH + 4.5 + 15.2184 * i
        for _ in range(8):
            diff = (target - sun_longitude(jd) + 180.0) % 360.0 - 180.0
            jd += diff * 365.2422 / 360.0
            if abs(diff) < 1e-6:
                break
        _cache[key] = china_date(jd)
    return _cache[key]

def moon_date(k):
    key = ("m", k)
    if key not in _cache:
        _cache[key] = china_date(new_moon(k))
    return _cache[key]

def month_start(d):
    """The number of the new moon that starts the lunar month containing date d."""
    k = int((d.toordinal() + EPOCH - 2451550.1) / 29.530588861)
    while moon_date(k) > d:
        k -= 1
    while moon_date(k + 1) <= d:
        k += 1
    return k

def sui(year):
    """The months from the 11th month before the winter solstice of year-1 to the next 11th month:
    [(start date, month number, leap?, lunar year)]."""
    key = ("s", year)
    if key not in _cache:
        k0, k1 = month_start(term_date(year - 1, 23)), month_start(term_date(year, 23))
        zhongqi = [term_date(y, i) for y in (year - 1, year) for i in range(1, 24, 2)]
        leap_at = None
        if k1 - k0 == 13:                                      # 13 months: the first without a major term is leap
            for j in range(1, 13):
                a, b = moon_date(k0 + j), moon_date(k0 + j + 1)
                if not any(a <= z < b for z in zhongqi):
                    leap_at = j
                    break
        out, num, lyear = [], 11, year - 1
        out.append((moon_date(k0), 11, False, lyear))
        for j in range(1, k1 - k0):
            leap = j == leap_at
            if not leap:
                num = num % 12 + 1
                if num == 1:
                    lyear = year
            out.append((moon_date(k0 + j), num, leap, lyear))
        out.append((moon_date(k1), None, False, None))         # end marker
        _cache[key] = out
    return _cache[key]

def lunar_of(d):
    """(lunar year, month, leap?, day, days in that month) of a date."""
    months = sui(d.year)
    if d >= months[-1][0]:
        months = sui(d.year + 1)
    for (a, num, leap, ly), (b, _, _, _) in zip(months, months[1:]):
        if a <= d < b:
            return ly, num, leap, (d - a).days + 1, (b - a).days
    raise ValueError("date outside its sui")

def term_around(d):
    """(index, date, year) of the latest term on or before d, and of the next one after d."""
    seq = [(i, term_date(y, i), y) for y in (d.year - 1, d.year, d.year + 1) for i in range(24)
           if (y == d.year) or (y < d.year and i >= 22) or (y > d.year and i < 6)]
    last = [x for x in seq if x[1] <= d][-1]
    return last, [x for x in seq if x[1] > d]

# ---------------------------------------------------------------- words
STEMS, BRANCHES, ZODIAC = "甲乙丙丁戊己庚辛壬癸", "子丑寅卯辰巳午未申酉戌亥", "鼠牛虎兔龍蛇馬羊猴雞狗豬"
NUM = "一二三四五六七八九十"
WEEK = "一二三四五六日"

def year_name(y):
    return STEMS[(y - 4) % 10] + BRANCHES[(y - 4) % 12] + "年"

def month_name(m, leap=False):
    base = "正月" if m == 1 else "臘月" if m == 12 else "十一月" if m == 11 else NUM[m - 1] + "月"
    return ("閏" if leap else "") + base

def day_name(n):
    if n <= 10:
        return "初" + NUM[n - 1]
    if n < 20:
        return "十" + NUM[n - 11]
    if n == 20:
        return "二十"
    if n < 30:
        return "廿" + NUM[n - 21]
    return "三十"

FESTIVALS = {(1, 1): ("春節", "NEW YEAR"), (1, 15): ("元宵節", "LANTERN"), (5, 5): ("端午節", "DRAGON BOAT"),
             (7, 7): ("七夕", "QIXI"), (8, 15): ("中秋節", "MID-AUTUMN"), (9, 9): ("重陽節", "DOUBLE NINTH"),
             (12, 8): ("臘八", "LABA")}

def festival(d):
    """(Chinese, English) name of a traditional festival on date d, or None."""
    _, m, leap, day, size = lunar_of(d)
    if m == 12 and not leap and day == size:
        return ("除夕", "NEW YEAR'S EVE")
    return None if leap else FESTIVALS.get((m, day))

def next_festival(d):
    for n in range(1, 420):
        x = d + datetime.timedelta(days=n)
        f = festival(x)
        if f:
            return n, x, f
    return None

# ---------------------------------------------------------------- the app
def clamp_date(d):
    return max(datetime.date(FIRST_YEAR, 1, 1), min(datetime.date(LAST_YEAR, 12, 31), d))

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist
        saved = load_settings({"page": "day"}) if persist else {"page": "day"}
        self.page = saved["page"] if saved["page"] in PAGES else "day"
        self.offset, self.touched = 0, 0.0
        self.made = (None, None)
    def start(self):
        self.touched = self.clock()
    def stop(self):
        pass
    def on_key(self, key):
        if key == "F13":
            self.page = PAGES[(PAGES.index(self.page) + 1) % len(PAGES)]
            if self.persist:
                save_settings({"page": self.page})
        elif key in ("F14", "F15"):
            self.offset += 1 if key == "F14" else -1
        self.touched = self.clock()
    def snapshot(self):
        if self.offset and self.clock() - self.touched > BACK_AFTER:
            self.offset = 0
        real = clamp_date(self.today())
        d = clamp_date(real + datetime.timedelta(days=self.offset))
        self.offset = (d - real).days
        if self.made[0] != (d, self.offset):
            self.made = ((d, self.offset), facts(d, self.offset))
        return dict(self.made[1], page=self.page)

def facts(d, offset):
    """Everything the pages show about one date, as plain data."""
    ly, m, leap, day, size = lunar_of(d)
    last, coming = term_around(d)
    nxt = coming[0]
    fest = festival(d)
    nf = next_festival(d)
    return {"y": d.year, "m": d.month, "d": d.day, "wd": d.weekday(), "offset": offset,
            "ly": ly, "lm": m, "leap": leap, "ld": day, "size": size,
            "term": last[0], "term_day": (d - last[1]).days, "next": nxt[0], "next_in": (nxt[1] - d).days,
            "coming": [(i, x.month, x.day, (x - d).days) for i, x, _ in coming[:3]],
            "fest": list(fest) if fest else None,
            "nfest": [nf[0], nf[1].month, nf[1].day, nf[2][0], nf[2][1]] if nf else None}

CJK_GLYPHS = (
    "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"
)

# ---------------------------------------------------------------- Chinese text: Windows GDI, baked glyphs elsewhere
def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 256, 48
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GdiFlush", wt.BOOL, []),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn)
            f.restype, f.argtypes = res, args
        self.g, self.fonts = gdi32, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def raster(self, s, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        if not all(ch in g for ch in s):
            return None                                        # not baked: the caller shows its Latin fallback
        h = max((len(g[ch][1]) for ch in s), default=px)
        rows = [""] * h
        for ch in s:
            adv, rr = g[ch]
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return sum(g[ch][0] for ch in s), tuple(rows)

class Zh:
    """Chinese text on the canvas. The provider is made on first use; any failure means "cannot draw" (None)."""
    def __init__(self):
        self.text, self.cache = None, {}
    def provider(self):
        if self.text is None:
            try:
                self.text = GdiText()
            except Exception:                                  # not Windows, or GDI refused
                blob = "".join(CJK_GLYPHS)
                self.text = GlyphText(json.loads(zlib.decompress(base64.b64decode(blob)).decode("utf-8")) if blob else {})
        return self.text
    def raster(self, s, px):
        """(width, rows of coverage) cut to the rows that hold ink, or None."""
        key = (s, px)
        if key not in self.cache:
            try:
                got = self.provider().raster(s, px)
            except Exception:
                got = None
            if got is not None:
                w, rows = got
                used = [i for i, r in enumerate(rows) if r.strip("0")]
                got = (w, rows[used[0]:used[-1] + 1]) if used else (w, ())
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[key] = got
        return self.cache[key]

ZH = Zh()

def zh_fit(s, max_w, sizes):
    """(raster, px) at the first of `sizes` that fits max_w, the last one cut short if none does; (None, 0) if undrawable."""
    for px in sizes:
        got = ZH.raster(s, px)
        if got is None:
            return None, 0
        if got[0] <= max_w:
            return got, px
    while len(s) > 1:
        s = s[:-1]
        got = ZH.raster(s, sizes[-1])
        if got is None or got[0] <= max_w:
            break
    return got, sizes[-1]

def zh(cv, s, x, cy, sizes, color, align="c", max_w=116):
    """Draw s with its ink centred vertically on cy; x is the centre ("c"), left ("l") or right ("r") end.
    Returns the width, or None when Chinese cannot be drawn here (the caller then draws a Latin fallback)."""
    got, _ = zh_fit(s, max_w, sizes)
    if got is None:
        return None
    w, rows = got
    x0 = int(x - w / 2.0 + 0.5) if align == "c" else x - w if align == "r" else x
    y0 = int(cy - len(rows) / 2.0 + 0.5)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x0 + dx <= X1:
                cv.blend(x0 + dx, y0 + dy, color, int(ch, 16) / 15.0)
    return w

# ---------------------------------------------------------------- drawing
PAPER, INK, RED_INK, FAINT = (232, 222, 200), (38, 30, 26), (176, 34, 30), (130, 112, 92)
SEASON = ((96, 208, 110), (255, 96, 70), (240, 164, 40), (96, 170, 255))      # spring summer autumn winter
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def season_of(i):
    return SEASON[((i - 2) % 24) // 6]                         # spring starts at Lichun (term 2)

def render_day(cv, s):
    cv.rrect(25, 3, 111, 82, 4, PAPER)
    cv.rrect(25, 3, 111, 19, 4, RED_INK)
    cv.rect(25, 16, 111, 6, RED_INK)
    for x in range(27, 133, 6):                                # the torn edge left by yesterday's page
        cv.rect(x, 22, 3, 1 + (x // 6) % 2, RED_INK)
    for x in (48, 112):                                        # binder rings
        cv.dot(x, 5, 3.2, (20, 16, 14))
        cv.rrect(x - 1, 0, 3, 6, 1.5, (188, 188, 196))
    zod = ZODIAC[(s["ly"] - 4) % 12]
    if zh(cv, year_name(s["ly"]) + " " + zod, 29, 13, (12,), PAPER, "l") is None:
        draw_text(cv, "LUNAR %d" % s["ly"], 29, 10, 1, PAPER)
    if zh(cv, "週" + WEEK[s["wd"]], 131, 13, (12,), PAPER, "r") is None:
        rtext(cv, DAYS[s["wd"]], 131, 10, 1, PAPER)
    big = day_name(s["ld"])
    month = month_name(s["lm"], s["leap"])
    greg = "%d/%d" % (s["m"], s["d"])                          # the western date and the days browsed, in the corners
    off = "%+dD" % s["offset"] if s["offset"] else ""
    small = 7 if len(month) > 3 else 8                         # the month keeps between them: 閏十一月 is wide
    left = 29 + smooth_width(greg, small, 0.17) + 2
    right = 131 - smooth_width(off, small, 0.19) - 2 if off else 133
    got, _ = zh_fit(month, right - left, (12, 11, 10, 9))
    if got is None:
        if s["leap"]:                                          # the corners of this line hold the western date
            csmooth(cv, "LEAP", 29, 7, INK, 0.17)
        csmooth(cv, "%d/%d" % (s["lm"], s["ld"]), 39, 22, RED_INK, 0.17)
    else:
        half = got[0] // 2
        zh(cv, month, max(left + half, min(CX, right - half)), 32, (12, 11, 10, 9), INK, max_w=right - left)
        zh(cv, big, CX, 51, (30,), RED_INK)
    cv.rect(31, 66, 99, 1, FAINT)
    if s["fest"]:
        label, en, col = s["fest"][0], s["fest"][1], RED_INK
    elif s["term_day"] == 0:
        label, en, col = "今日" + TERMS[s["term"]], TERMS_EN[s["term"]], RED_INK
    else:
        label = "%s %d 天後" % (TERMS[s["next"]], s["next_in"])
        en, col = "%s IN %dD" % (TERMS_EN[s["next"]], s["next_in"]), INK
    if zh(cv, label, CX, 76, (12,), col) is None:
        size = fit_size(en, 100, (8, 7), 0.16)
        csmooth(cv, en, 72, size, col, 0.16)
    draw_smooth(cv, greg, 29, 29, small, FAINT, 0.17)
    if off:
        rsmooth(cv, off, 131, 29, small, RED_INK, 0.19)

def render_wheel(cv, s):
    cx, cy, r = 60, 43, 33
    for i in range(24):
        a = math.radians(-90 + (i - 23) * 15)                  # the winter solstice at the top
        col = season_of(i)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if i == s["term"]:
            continue
        cv.dot(x, y, 2.3 if i % 6 != 5 else 3.0, col, 1.0 if i == s["next"] else 0.55)
    a0 = (s["term"] - 23) * 15
    span = s["term_day"] + s["next_in"]
    a = math.radians(-90 + a0 + 15.0 * s["term_day"] / span)   # how far we are towards the next term
    cv.ring(cx, cy, r - 6, 2.0, GRAY5)
    cv.ring(cx, cy, r - 6, 2.0, season_of(s["term"]), ((a0 + 15.0 * s["term_day"] / span) % 360) / 360.0 or 0.004)
    px, py = cx + r * math.cos(a), cy + r * math.sin(a)
    cv.dot(px, py, 5.0, LABEL)
    cv.dot(px, py, 3.0, season_of(s["term"]))
    name = TERMS[s["term"]]
    if zh(cv, name[0], cx, 33, (19,), LABEL) is None:
        csmooth(cv, "%d/24" % ((s["term"] - 2) % 24 + 1), 37, 11, LABEL, 0.17, cx)
    else:
        zh(cv, name[1], cx, 54, (19,), LABEL)
    if s["offset"]:                                            # browsing: say how far from today the wheel is
        draw_smooth(cv, "%+dD" % s["offset"], 23, 3, 7, LABEL2, 0.17)
    rx = 118
    if zh(cv, "下一個", rx, 14, (11,), LABEL2) is None:
        csmooth(cv, "NEXT", 10, 8, LABEL2, 0.15, rx)
    col = season_of(s["next"])
    if zh(cv, TERMS[s["next"]], rx, 30, (17, 15), col) is None:
        words = TERMS_EN[s["next"]].split()
        for n, w in enumerate(words[:2]):
            size = fit_size(w, 40, (8, 7, 6))                  # SOLSTICE is the widest word
            csmooth(cv, w, 23 + n * 10, size, col, 0.17, rx)
    _, mm, dd, left = s["coming"][0]
    csmooth(cv, "%d/%d" % (mm, dd), 45, 11, LABEL, 0.17, rx)
    cv.rrect(101, 62, 34, 18, 7, col)
    if zh(cv, "%d 天" % left, rx, 71, (13,), BLACK) is None:
        csmooth(cv, "%dD" % left, 67, 9, BLACK, 0.19, rx)

def render_list(cv, s):
    if zh(cv, "接下來", 23, 8, (13,), SYS_YELLOW, "l") is None:
        draw_smooth(cv, "COMING UP", 23, 3, 9, SYS_YELLOW, 0.17)
    rsmooth(cv, "%s %d" % (MONTHS[s["m"] - 1], s["d"]), R, 3, 8, LABEL2)
    rows = [(TERMS[i], TERMS_EN[i], mm, dd, left, season_of(i)) for i, mm, dd, left in s["coming"]]
    if s["nfest"]:
        left, mm, dd, name, en = s["nfest"]
        rows.append((name, en, mm, dd, left, (255, 72, 60)))
    for n, (name, en, mm, dd, left, col) in enumerate(sorted(rows, key=lambda r: r[4])[:4]):
        y = 16 + n * 17
        cv.rrect(22, y, 117, 15, 5, GRAY6)
        cv.rrect(25, y + 3, 3, 9, 1.5, col)
        date = "%d/%d" % (mm, dd)
        if zh(cv, name, 32, y + 8, (12,), LABEL, "l") is None:
            if smooth_width(en, 7, 0.15) > 56:                 # a long English name takes the date's column
                date = ""
            draw_smooth(cv, en, 30, y + 4, 7, LABEL, 0.15)
        if date:
            rsmooth(cv, date, 111, y + 4, 8, LABEL2, 0.16)
        rsmooth(cv, "%dD" % left, 136, y + 4, 8, col, 0.19)

def render(s):
    cv = Canvas()
    {"day": render_day, "wheel": render_wheel, "list": render_list}[s["page"]](cv, s)
    return cv

def sample(d, page, offset=0):
    return dict(facts(d, offset), page=page)

def previews():
    return [("1_day.png", sample(datetime.date(2026, 10, 5), "day")),
            ("2_wheel.png", sample(datetime.date(2027, 4, 9), "wheel")),
            ("3_list.png", sample(datetime.date(2027, 1, 20), "list"))]

def demo():
    """Days are turned over one by one (to the Mid-Autumn Festival), then the wheel and the list."""
    out = [sample(datetime.date(2026, 9, 20) + datetime.timedelta(days=i), "day", i) for i in range(8)]
    out += [sample(datetime.date(2026, 10, 1) + datetime.timedelta(days=i * 4), "wheel") for i in range(5)]
    out += [sample(datetime.date(2026, 10, d), "list") for d in (17, 19, 24)]
    return out

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    D = datetime.date
    for y, m, d in ((2000, 2, 5), (2020, 1, 25), (2021, 2, 12), (2022, 2, 1), (2023, 1, 22), (2024, 2, 10),
                    (2025, 1, 29), (2026, 2, 17), (2027, 2, 6), (2028, 1, 26), (2029, 2, 13), (2030, 2, 3),
                    (2033, 1, 31), (2034, 2, 19)):
        check("new year %d" % y, lunar_of(D(y, m, d))[:4], (y, 1, False, 1))
    for d, m in ((D(2020, 5, 23), 4), (D(2023, 3, 22), 2), (D(2025, 7, 25), 6), (D(2033, 12, 22), 11)):
        check("leap month from %s" % d, lunar_of(d)[1:4], (m, True, 1))
    check("mid autumn 2026", lunar_of(D(2026, 9, 25))[1:4], (8, False, 15))
    check("dragon boat 2026", festival(D(2026, 6, 19))[0], "端午節")
    check("eve 2027", festival(D(2027, 2, 5))[0], "除夕")
    for i, m, d in ((0, 1, 5), (2, 2, 4), (6, 4, 5), (11, 6, 21), (23, 12, 22)):
        check("term %d of 2026" % i, term_date(2026, i), D(2026, m, d))
    check("winter solstice 2025", term_date(2025, 23), D(2025, 12, 21))
    check("qingming 2024", term_date(2024, 6), D(2024, 4, 4))
    check("ganzhi 2026", year_name(2026), "丙午年")
    check("names", [day_name(n) for n in (1, 10, 11, 20, 21, 30)], ["初一", "初十", "十一", "二十", "廿一", "三十"])
    check("months", [month_name(1), month_name(12), month_name(6, True)], ["正月", "臘月", "閏六月"])
    for d in (D(FIRST_YEAR, 1, 1), D(LAST_YEAR, 12, 31)):
        check("range " + str(d), 1 <= lunar_of(d)[3] <= 30, True)
        facts(d, 0)
    day = D(2026, 1, 1)
    prev = lunar_of(day)
    for _ in range(800):                                       # every day follows the one before
        day += datetime.timedelta(days=1)
        cur = lunar_of(day)
        if not (cur[3] == prev[3] + 1 or (cur[3] == 1 and prev[3] == prev[4] and prev[4] in (29, 30))):
            check("sequence at %s" % day, cur, prev)
            break
        prev = cur
    now = [0.0]
    a = App(today=lambda: D(2026, 12, 25), clock=lambda: now[0], persist=False)
    check("today", (a.snapshot()["page"], a.snapshot()["offset"]), ("day", 0))
    a.on_key("F14"); a.on_key("F14"); a.on_key("F15")
    check("browse", (a.snapshot()["offset"], a.snapshot()["d"]), (1, 26))
    now[0] = BACK_AFTER + 1
    check("back to today", a.snapshot()["offset"], 0)
    for page in ("wheel", "list", "day"):
        a.on_key("F13")
        check("page", a.snapshot()["page"], page)
        render(a.snapshot())
    b = App(today=lambda: D(2150, 1, 1), persist=False)
    check("clamped", b.snapshot()["y"], LAST_YEAR)
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E])
    check("quit key", QUIT_KEY, False)
    saved, ZH.text = ZH.text, GlyphText({})                    # no Chinese font: the Latin fallbacks
    ZH.cache.clear()
    for _, s in previews():
        for page in PAGES:
            px = render(dict(s, page=page)).px
            check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                              for k in range(3)), False)
    for i in range(24):                                        # every term name, in Latin, stays on the screen
        px = render(dict(sample(D(2026, 12, 25), "wheel"), next=i)).px
        check("wheel name %d inside" % i, any(px[(y * W + X1 + 1) * 3 + k] for y in range(H) for k in range(3)), False)
    ZH.text = saved
    ZH.cache.clear()
    print("lunar sim:", "ok" if ok else "FAILED")
    return ok
