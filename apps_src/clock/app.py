"""ROG AZOTH II world clock.

Your PC's local time in big digits with the date and week number, plus the time in two other cities.
A second layout shows only the time and the full date.
Keys (only these are swallowed, normal typing is untouched):
  F9 layout (WORLD / BIG)   F10 next city on line 1 (BIG layout: 12/24 h)   F11 next city on line 2   F12 quit
City times use Windows' own time-zone rules, which Windows Update keeps current; a built-in table is the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, datetime, json, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
import ctypes, ctypes.wintypes as wt

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139              # safe area: the strips left and right of it stay black
CX = (X0 + X1) // 2
L, R = X0 + 2, X1 - 2         # text margins
APP = "clock"

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)
    def pset(self, x, y, c):
        if 0 <= x < W and 0 <= y < H:
            i = (y * W + x) * 3
            self.px[i], self.px[i + 1], self.px[i + 2] = c[2], c[1], c[0]
    def rect(self, x, y, w, h, c):
        x0, x1 = max(0, x), min(W, x + w)
        if x1 > x0:
            row = bytes((c[2], c[1], c[0])) * (x1 - x0)
            for yy in range(max(0, y), min(H, y + h)):
                i = (yy * W + x0) * 3
                self.px[i:i + len(row)] = row
    def frame(self, x, y, w, h, c):
        self.rect(x, y, w, 1, c); self.rect(x, y + h - 1, w, 1, c)
        self.rect(x, y, 1, h, c); self.rect(x + w - 1, y, 1, h, c)
    def line(self, x0, y0, x1, y1, c):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.pset(x0, y0, c)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy: err += dy; x0 += sx
            if e2 <= dx: err += dx; y0 += sy
    def disc(self, cx, cy, r, c):
        for yy in range(cy - r, cy + r + 1):
            for xx in range(cx - r, cx + r + 1):
                if (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r + r:
                    self.pset(xx, yy, c)
    def sprite(self, rows, x, y, ink, sc=1):
        """Draw rows of characters as pixels: each character is looked up in `ink` (char -> colour), others are skipped."""
        for r, row in enumerate(rows):
            for c, ch in enumerate(row):
                col = ink.get(ch)
                if col:
                    self.rect(x + c * sc, y + r * sc, sc, sc, col)
    def save_bmp(self, path):
        rows = b"".join(bytes(self.px[(H - 1 - y) * W * 3:(H - y) * W * 3]) for y in range(H))
        hdr = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
        dib = struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
        with open(path + ".tmp", "wb") as f:
            f.write(hdr + dib + rows)
        os.replace(path + ".tmp", path)
    def save_png(self, path, scale=4):
        raw = bytearray()
        for y in range(H):
            row = bytearray()
            for x in range(W):
                i = (y * W + x) * 3
                row += bytes((self.px[i + 2], self.px[i + 1], self.px[i])) * scale
            raw += (b"\x00" + bytes(row)) * scale
        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W * scale, H * scale, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))
        with open(path, "wb") as f:
            f.write(png)

# 5x7 font (upper case only), one 35-bit string per glyph, row by row
_F = ("01110100011000110001111111000110001 11110100011000111110100011000111110 01110100011000010000100001000101110 "
      "11110100011000110001100011000111110 11111100001000011110100001000011111 11111100001000011110100001000010000 "
      "01110100011000010111100011000101111 10001100011000111111100011000110001 01110001000010000100001000010001110 "
      "00111000100001000010100101001001100 10001100101010011000101001001010001 10000100001000010000100001000011111 "
      "10001110111010110101100011000110001 10001110011010110011100011000110001 01110100011000110001100011000101110 "
      "11110100011000111110100001000010000 01110100011000110001101011001001101 11110100011000111110101001001010001 "
      "01111100001000001110000010000111110 11111001000010000100001000010000100 10001100011000110001100011000101110 "
      "10001100011000110001100010101000100 10001100011000110101101011101110001 10001100010101000100010101000110001 "
      "10001100010101000100001000010000100 11111000010001000100010001000011111").split()
FONT = {chr(65 + i): s for i, s in enumerate(_F)}
_D = ("01110100011001110101110011000101110 00100011000010000100001000010001110 01110100010000100010001000100011111 "
      "11110000010000101110000010000111110 00010001100101010010111110001000010 11111100001111000001000011000101110 "
      "00110010001000011110100011000101110 11111000010001000100010000100001000 01110100011000101110100011000101110 "
      "01110100011000101111000010001001100").split()
FONT.update({str(i): s for i, s in enumerate(_D)})
FONT.update({
    ":": "00000001000010000000001000010000000", "-": "00000000000000011111000000000000000",
    "+": "00000001000010011111001000010000000", ".": "00000000000000000000000000110001100",
    "/": "00001000010001000100010001000010000", "%": "11001110100001000100010000101110011",
    ",": "00000000000000000000001100010001000", "'": "00100001000100000000000000000000000",
    "!": "00100001000010000100001000000000100", "?": "01110100010000100010001000000000100",
    "$": "00100011111010001110001011111000100", "=": "00000000001111100000111110000000000",
    "<": "00010001000100010000010000010000010", ">": "01000001000001000001000100010001000",
    "(": "00010001000100001000010000010000010", ")": "01000001000001000010000100010001000",
    "#": "01010010101111101010111110101001010", "&": "01100100101010001000101011001001101",
    "_": "00000000000000000000000000000011111", "*": "00000101010111011111011101010100000",
    "\u00b0": "01100100101001001100000000000000000",        # degree sign
    "\u25b2": "00000000000010001110111110000000000",        # up triangle
    "\u25bc": "00000000001111101110001000000000000",        # down triangle
})
# 3x5 digits for big numbers
DIG = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
       "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111"}

def text_width(s, sc=1):
    return len(s) * 6 * sc - sc if s else 0
def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        bits = FONT.get(ch)
        if bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc
def ctext(cv, s, y, sc, color, cx=CX):
    draw_text(cv, s, cx - text_width(s, sc) // 2, y, sc, color)
def rtext(cv, s, xr, y, sc, color):
    draw_text(cv, s, xr - text_width(s, sc) + 1, y, sc, color)
def wrap_text(s, cols):
    """Split text into lines of at most `cols` characters, breaking at spaces (a longer word is cut)."""
    lines, cur = [], ""
    for word in s.split():
        while len(word) > cols:
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:cols]); word = word[cols:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= cols:
            cur += " " + word
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines
def big_width(s, sc):
    """Width of a string drawn with draw_big: 3x5 digits, narrow ':' and '.', '-' and space."""
    return sum((2 if ch in ":." else 4) * sc for ch in s) - sc if s else 0
def draw_big(cv, s, x, y, sc, color):
    for ch in s:
        if ch in DIG:
            for i, b in enumerate(DIG[ch]):
                if b == "1":
                    cv.rect(x + (i % 3) * sc, y + (i // 3) * sc, sc, sc, color)
        elif ch == ":":
            cv.rect(x, y + sc, sc, sc, color); cv.rect(x, y + 3 * sc, sc, sc, color)
        elif ch == ".":
            cv.rect(x, y + 4 * sc, sc, sc, color)
        elif ch == "-":
            cv.rect(x, y + 2 * sc, 3 * sc, sc, color)
        x += (2 if ch in ":." else 4) * sc

WHITE, GRAY, DIM, BLACK = (255, 255, 255), (120, 120, 120), (48, 48, 56), (0, 0, 0)
RED, GREEN, CYAN, AMBER = (255, 90, 80), (80, 225, 130), (80, 210, 255), (255, 200, 60)

# ---------------------------------------------------------------- settings (kept in the folder the store gives this app)
SAVE = os.path.join(os.environ.get("AZOTH_DATA") or os.path.dirname(os.path.abspath(__file__)), "azoth_%s_save.json" % APP)

def load_settings(defaults):
    """The saved settings merged over the defaults; a missing or wrong-typed value keeps its default."""
    out = dict(defaults)
    try:
        with open(SAVE, encoding="utf-8") as f:
            d = json.load(f)
        for k, v in defaults.items():
            if type(d.get(k)) is type(v):
                out[k] = d[k]
    except (OSError, ValueError, AttributeError):
        pass
    return out

def save_settings(d):
    try:
        with open(SAVE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(SAVE + ".tmp", SAVE)
    except OSError:
        pass

def beep(*tones):
    """Play (frequency, ms) tones on the PC speaker output without blocking; silent where winsound is missing."""
    def run():
        try:
            import winsound
            for f, ms in tones:
                winsound.Beep(f, ms)
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()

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

ACCENT = (255, 70, 96)

def render(s):
    cv = Canvas()
    if s["layout"] == 0:                                      # WORLD: date, time, two cities
        if s["hint"]:
            draw_text(cv, "F9 VIEW", L, 2, 1, GRAY); rtext(cv, "F10/11 CITY", R, 2, 1, GRAY)
        else:
            draw_text(cv, "%s %02d %s" % (DAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1][:3]), L, 2, 1, GRAY)
            rtext(cv, "W%02d" % s["week"], R, 2, 1, DIM if False else GRAY)
        w = big_width(s["hm"], 6)
        x = CX - (w + (14 if s["ampm"] else 0)) // 2
        draw_big(cv, s["hm"], x, 13, 6, WHITE)
        if s["ampm"]:
            draw_text(cv, s["ampm"], x + w + 3, 13, 1, ACCENT)
        cv.rect(X0, 48, X1 - X0 + 1, 1, DIM)
        for i, (name, t, dd) in enumerate(s["rows"]):
            y = 54 + i * 16
            mark = ("%+dD" % dd) if dd else ""
            tw = text_width(t, 1)
            room = R - L - tw - 4 - (text_width(mark, 1) + 4 if mark else 0)
            draw_text(cv, name[:max(1, (room + 1) // 6)], L, y, 1, CYAN)
            rtext(cv, t, R, y, 1, WHITE)
            if mark:
                rtext(cv, mark, R - tw - 4, y, 1, AMBER)
            cv.rect(L, y + 10, R - L + 1, 1, DIM)
    else:                                                     # BIG: time and the full date
        w = big_width(s["hm"], 6)
        x = CX - (w + (14 if s["ampm"] else 0)) // 2
        draw_big(cv, s["hm"], x, 8, 6, WHITE)
        if s["ampm"]:
            draw_text(cv, s["ampm"], x + w + 3, 8, 1, ACCENT)
        if s["hint"]:
            ctext(cv, "F9 VIEW  F10 12/24H", 50, 1, GRAY)
        else:
            ctext(cv, DAYS[s["wd"]], 46, 2, ACCENT)
        ctext(cv, "%d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"]), 68, 1, GRAY)
        ctext(cv, "WEEK %d" % s["week"], 78, 1, DIM)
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

# ---------------------------------------------------------------- keyboard (low-level hook)
keys_q = queue.SimpleQueue()
quit_flag = threading.Event()
typing_paused = threading.Event()              # while set, only function keys are swallowed (letters reach other programs)

def start_hook(swallow, repeat=(), watch=None):
    """Swallow only the keys in `swallow` (vk -> name) and queue their names; every other key passes through untouched.
    F12 or Ctrl+Alt+Q quits. While Ctrl or Alt is held nothing is swallowed, so shortcuts keep working everywhere.
    `watch(vk)`, if given, is called for every key press (not for auto-repeat) and must return at once."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    class KBD(ctypes.Structure):
        _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE
    held = set()                               # keys whose key-down we swallowed: their key-up is swallowed too
    seen = set()                               # keys that are down, so `watch` is not called for auto-repeat

    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            vk = k.vkCode
            if not (k.flags & 0x10):                                   # ignore injected keys
                if wparam in (0x100, 0x104):                           # key down
                    if watch is not None and vk not in seen:
                        seen.add(vk)
                        watch(vk)
                    ctrl = user32.GetAsyncKeyState(0x11) & 0x8000
                    alt = user32.GetAsyncKeyState(0x12) & 0x8000
                    if vk == 0x51 and ctrl and alt:
                        quit_flag.set()                                # Ctrl+Alt+Q, passed on
                    elif (vk == 0x7B or vk in swallow) and not ctrl and not alt and \
                            (0x70 <= vk <= 0x87 or not typing_paused.is_set()):
                        if vk not in held or vk in repeat:
                            if vk == 0x7B:
                                quit_flag.set()                        # F12
                            else:
                                keys_q.put(swallow[vk])                # the main loop handles it: keep the hook fast
                        held.add(vk)
                        return 1
                elif wparam in (0x101, 0x105):                         # key up
                    seen.discard(vk)
                    if vk in held:                                     # of a swallowed key
                        held.discard(vk)
                        return 1
        return user32.CallNextHookEx(None, n, wparam, lparam)
    cb = HOOKPROC(proc)

    def run():
        if not user32.SetWindowsHookExW(13, cb, kernel32.GetModuleHandleW(None), 0):
            print("SetWindowsHookEx failed"); quit_flag.set(); return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
    threading.Thread(target=run, daemon=True).start()

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-" + APP, "version": "1"}}})
        self._recv()
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    def _nid(self):
        self.id += 1; return self.id
    def _send(self, o):
        self.p.stdin.write((json.dumps(o) + "\n").encode()); self.p.stdin.flush()
    def _recv(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("MCP service closed the connection")
        return json.loads(line)
    tool = "display_show_image"            # service 1.0.0.4+; older versions call it show_image
    def show(self, path):
        for _ in range(2):
            self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "tools/call",
                        "params": {"name": self.tool, "arguments": {"model": MODEL, "imagePath": path}}})
            r = self._recv()
            if r.get("error", {}).get("message", "").startswith("Unknown tool") and self.tool != "show_image":
                self.tool = "show_image"; continue
            break
        text = r.get("result", {}).get("content", [{}])[0].get("text", "") or str(r.get("error", ""))
        return text.startswith("Success"), text
    def close(self):
        try: self.p.terminate()
        except Exception: pass

def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--preview", metavar="DIR", help="write PNGs of sample screens to DIR and exit (no keyboard needed)")
    ap.add_argument("--sim", action="store_true", help="run the built-in logic checks and exit")
    ap.add_argument("--selftest", type=int, default=0, metavar="N", help="send N frames to the keyboard without hooking keys")
    a = ap.parse_args()
    if a.sim:
        sys.exit(0 if sim() else 1)
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        for name, s in previews():
            render(s).save_png(os.path.join(a.preview, name))
        return
    app = App()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_%s_" % APP), "frame.bmp")
    link = Link()
    app.start()
    if not a.selftest:
        start_hook(KEYS, REPEAT, globals().get("watch_key"))
        print("Running. F12 or Ctrl+Alt+Q quits.")
    last, frames = None, 0
    try:
        while not quit_flag.is_set():
            while True:
                try: app.on_key(keys_q.get_nowait())
                except queue.Empty: break
            s = app.snapshot()
            if s != last:
                render(s).save_bmp(frame)
                ok, text = link.show(frame)
                if not ok:
                    print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
                else:
                    last = s
                frames += 1
                if a.selftest and frames >= a.selftest:
                    print("selftest ok, frames:", frames); break
            else:
                time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()
        link.close()

if __name__ == "__main__":
    main()
