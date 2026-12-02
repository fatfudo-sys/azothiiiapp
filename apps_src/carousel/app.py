"""ROG AZOTH II Carousel -- many small pages in one app, shown in turn.

Clock, calendar, weather, markets, PC status and the other pages take turns on the screen. Which pages, in
which order, for how long and under which rules is set on the store web page (Carousel -> settings) and
applies within a second. Rules, strongest first:
  1. a page you pinned with F6
  2. a page that needs attention (a timer that ended, ...), until it is over or you press F7/F8
  3. the page chosen for when the keyboard has been idle
  4. the set of pages for the current time of day, if one is defined
  5. the normal rotation, each page for its own number of seconds
Keys (only these are swallowed, normal typing is untouched):
  F6 pin this page / resume   F7 previous page   F8 next page
  F9 F10 F11 belong to the page on screen (see that page's own description)   F12 quit
After you press a key the page stays for 30 seconds before the rotation continues.
A page that fails is skipped; the others keep running.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, collections, contextlib, datetime, io, json, os, queue, shutil, struct, subprocess, sys, tempfile
import threading, time, unicodedata, urllib.parse, urllib.request, zlib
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
APP = "carousel"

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

# ---------------------------------------------------------------- network
def http_json(url, timeout=15, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

class Poller:
    """Calls fetch() on a background thread every `every` seconds (sooner after poke()) and keeps the last good result.
    A failure keeps the old data and records the error; after errors the next try comes sooner, but never in a tight loop."""
    def __init__(self, fetch, every, retry=60):
        self.fetch, self.every, self.retry = fetch, every, retry
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.at, self.err, self.ver = None, 0.0, "", 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def poke(self):
        self.wake.set()
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            try:
                d = self.fetch()
                with self.lock:
                    self.data, self.at, self.err = d, time.time(), ""; self.ver += 1
                fails = 0
            except Exception as e:
                fails += 1
                with self.lock:
                    self.err = type(e).__name__; self.ver += 1
            self.wake.wait(self.every if not fails else min(self.every, self.retry * fails))
    def get(self):
        with self.lock:
            return self.data, self.at, self.err, self.ver

# ---------------------------------------------------------------- the pages
# Each page is the code of one small app, wrapped in a function so that it has its own namespace.

def _page_clock():
    APP = "clock"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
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
    return locals()

def _page_calendar():
    APP = "calendar"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
              "NOVEMBER", "DECEMBER")
    COL = 17                       # 7 columns x 17 px = the 119 px safe area

    class App:
        def __init__(self, today=datetime.date.today, persist=True):
            self.today, self.persist = today, persist
            self.s = load_settings({"monday": True}) if persist else {"monday": True}
            t = today()
            self.y, self.m = t.year, t.month
            self.back_at = 0.0
            self.hint_until = time.monotonic() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            t = self.today()
            if key == "F9":
                self.y, self.m = (self.y, self.m - 1) if self.m > 1 else (self.y - 1, 12)
            elif key == "F10":
                self.y, self.m = (self.y, self.m + 1) if self.m < 12 else (self.y + 1, 1)
            elif key == "F11":
                if (self.y, self.m) == (t.year, t.month):
                    self.s["monday"] = not self.s["monday"]
                    if self.persist:
                        save_settings(self.s)
                self.y, self.m = t.year, t.month
            self.y = max(1900, min(2999, self.y))
            self.back_at = time.monotonic() + 60
            self.hint_until = time.monotonic() + 4
        def snapshot(self):
            t = self.today()
            cur = (self.y, self.m) == (t.year, t.month)
            if not cur and time.monotonic() > self.back_at:
                self.y, self.m, cur = t.year, t.month, True
            weeks = calendar.Calendar(0 if self.s["monday"] else 6).monthdayscalendar(self.y, self.m)
            return dict(y=self.y, m=self.m, weeks=weeks, today=t.day if cur else 0, monday=self.s["monday"],
                        week=t.isocalendar()[1], doy=t.timetuple().tm_yday, ydays=366 if calendar.isleap(t.year) else 365,
                        hint=time.monotonic() < self.hint_until)

    ACCENT, WEEKEND = (255, 70, 96), (255, 140, 150)

    def render(s):
        cv = Canvas()
        if s["hint"]:
            draw_text(cv, "F9< F10> F11 TODAY", L, 2, 1, GRAY)
        else:
            draw_text(cv, "%s %d" % (MONTHS[s["m"] - 1], s["y"]), L, 2, 1, WHITE)
            if s["today"]:
                rtext(cv, "W%02d" % s["week"], R, 2, 1, GRAY)
        names = "MTWTFSS" if s["monday"] else "SMTWTFS"
        weekend = (5, 6) if s["monday"] else (0, 6)
        for i, ch in enumerate(names):
            draw_text(cv, ch, X0 + i * COL + 6, 12, 1, WEEKEND if i in weekend else GRAY)
        cv.rect(X0, 20, X1 - X0 + 1, 1, DIM)
        for r, week in enumerate(s["weeks"]):
            y = 23 + r * 10
            for i, d in enumerate(week):
                if not d:
                    continue
                x = X0 + i * COL
                txt = str(d)
                if d == s["today"]:
                    cv.rect(x + 1, y - 1, COL - 2, 9, ACCENT)
                    rtext(cv, txt, x + COL - 4, y, 1, BLACK)
                else:
                    rtext(cv, txt, x + COL - 4, y, 1, WEEKEND if i in weekend else WHITE)
        # how far the year has come: a line of text when the month leaves room for it, and a thin bar at the bottom
        frac = s["doy"] / s["ydays"]
        if len(s["weeks"]) < 6:
            draw_text(cv, "DAY %d/%d" % (s["doy"], s["ydays"]), L, 74, 1, GRAY)
            rtext(cv, "%d%%" % int(frac * 100), R, 74, 1, GRAY)
        cv.rect(X0, 84, X1 - X0 + 1, 2, DIM)
        cv.rect(X0, 84, int((X1 - X0 + 1) * frac), 2, ACCENT)
        return cv

    def previews():
        a = App(lambda: datetime.date(2026, 12, 2), persist=False)
        a.hint_until = 0
        one = a.snapshot()
        a.y, a.m, a.back_at = 2026, 8, time.monotonic() + 999          # a six-row month, browsing
        two = a.snapshot()
        b = App(lambda: datetime.date(2027, 2, 14), persist=False)
        b.hint_until = 0
        b.s["monday"] = False
        three = b.snapshot()
        return [("1_month.png", one), ("2_six_rows.png", two), ("3_sunday_start.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        a = App(lambda: datetime.date(2026, 12, 2), persist=False)
        s = a.snapshot()
        check("december 2026 starts on a Tuesday", s["weeks"][0], [0, 1, 2, 3, 4, 5, 6])
        check("today", (s["today"], s["week"], s["doy"], s["ydays"]), (2, 49, 336, 365))
        a.on_key("F10")
        check("next month rolls the year", (a.y, a.m), (2027, 1))
        check("no today mark while browsing", a.snapshot()["today"], 0)
        a.on_key("F9"); a.on_key("F9")
        check("previous month", (a.y, a.m), (2026, 11))
        a.on_key("F11")
        check("F11 returns to today", (a.y, a.m, a.s["monday"]), (2026, 12, True))
        a.on_key("F11")
        check("F11 on the current month flips the week start", a.s["monday"], False)
        check("sunday start", a.snapshot()["weeks"][0], [0, 0, 1, 2, 3, 4, 5])
        a.on_key("F9"); a.back_at = 0
        check("returns by itself", a.snapshot()["today"], 2)
        b = App(lambda: datetime.date(2028, 2, 29), persist=False)
        check("leap year", (b.snapshot()["ydays"], b.snapshot()["today"]), (366, 29))
        check("six rows", len(calendar.Calendar(0).monthdayscalendar(2026, 8)), 6)
        for _, sn in previews():
            render(sn)
        print("calendar sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_weathernow():
    APP = "weathernow"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    POLL_S, GEO_MAX_AGE = 900, 7 * 86400
    CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
              ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
              ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
              ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
              ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
              ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
              ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
              ("AUCKLAND", -36.85, 174.76)]
    LOCS = ["AUTO"] + [c[0] for c in CITIES]
    WD = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

    def ascii_name(s, fallback="LOCAL"):
        """A place name in the letters this screen can draw: accents folded away, upper case."""
        s = unicodedata.normalize("NFKD", s or "")
        s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).strip().upper()
        return s or fallback

    def locate():
        """(name, lat, lon) of this PC's internet address, city level."""
        try:
            j = http_json("https://ipwho.is/?fields=success,city,country_code,latitude,longitude")
            if j.get("success") and j.get("latitude") is not None:
                return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])
        except Exception:
            pass
        j = http_json("https://get.geojs.io/v1/ip/geo.json")
        return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])

    def kind_of(code, day=True):
        if code == 0: return "sun" if day else "moon"
        if code in (1, 2): return "partly" if day else "partly_n"
        if code == 3: return "cloud"
        if code in (45, 48): return "fog"
        if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
        if code in (71, 73, 75, 77, 85, 86): return "snow"
        if code >= 95: return "storm"
        return "cloud"

    def parse(j, name):
        """Open-Meteo forecast JSON -> what the screen needs (temperatures stay in Celsius here)."""
        c, h, d = j["current"], j["hourly"], j["daily"]
        hours = []
        for i in range(1, len(h["time"]), 2)[:6]:                  # +1 h, +3 h ... +11 h
            hours.append((int(h["time"][i][11:13]), h["temperature_2m"][i], h["precipitation_probability"][i] or 0,
                          kind_of(h["weather_code"][i], bool(h["is_day"][i]))))
        days = []
        for i, ds in enumerate(d["time"][:7]):
            days.append((datetime.date.fromisoformat(ds).weekday(), kind_of(d["weather_code"][i]),
                         d["temperature_2m_max"][i], d["temperature_2m_min"][i], d["precipitation_probability_max"][i] or 0))
        return dict(name=name, t=c["temperature_2m"], feel=c["apparent_temperature"], hum=c["relative_humidity_2m"],
                    wind=c["wind_speed_10m"], kind=kind_of(c["weather_code"], bool(c["is_day"])), hours=hours, days=days,
                    at=c["time"][11:16])

    URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto"
           "&current=temperature_2m,apparent_temperature,relative_humidity_2m,is_day,weather_code,wind_speed_10m"
           "&hourly=temperature_2m,precipitation_probability,weather_code,is_day&forecast_hours=12"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=7")

    def conv(c, unit):
        return int(round(c * 9 / 5 + 32)) if unit == "F" else int(round(c))

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"unit": "C", "loc": "AUTO", "page": 0, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
            self.s = load_settings(d) if persist else d
            if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
            if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def _save(self):
            if self.persist:
                save_settings(self.s)
        def _fetch(self):
            loc = self.s["loc"]
            if loc == "AUTO":
                if not self.s["geo_name"] or time.time() - self.s["geo_ts"] > GEO_MAX_AGE:
                    try:
                        name, lat, lon = locate()
                        self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=time.time()); self._save()
                    except Exception:
                        if not self.s["geo_name"]:
                            raise                                  # never located: nothing to show yet
                name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
            else:
                name, lat, lon = next(c for c in CITIES if c[0] == loc)
            return dict(parse(http_json(URL % (lat, lon)), name), loc=loc)
        def on_key(self, key):
            if key == "F9":
                self.s["page"] ^= 1
            elif key == "F10":
                self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
            elif key == "F11":
                self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
                self.poller.poke()
            self.hint_until = time.monotonic() + 5
            self._save()
        def view(self, data, at, err, now):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            u = self.s["unit"]
            base = dict(page=self.s["page"], unit=u, hint=time.monotonic() < self.hint_until)
            if not data or data["loc"] != self.s["loc"]:           # nothing yet for the chosen place
                return dict(base, wait=self.s["loc"], err=err)
            return dict(base, wait="", err=err, name=data["name"], t=conv(data["t"], u), feel=conv(data["feel"], u),
                        hum=int(data["hum"]), kind=data["kind"], at=data["at"], old=now - at > 3 * POLL_S,
                        hours=[(h, conv(t, u), int(p), k) for h, t, p, k in data["hours"]],
                        days=[(w, k, conv(hi, u), conv(lo, u), int(p)) for w, k, hi, lo, p in data["days"]])
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    # 9x9 pixel icons: y sun, m moon, w cloud, g grey cloud / fog, b rain, s snow, z lightning
    ICONS = {
        "sun": "....y.... .y.....y. ...yyy... ..yyyyy.. y.yyyyy.y ..yyyyy.. ...yyy... .y.....y. ....y....",
        "moon": "...mmm... ..mm..... .mm...... .mm...... .mm...... .mmm..... ..mmm..m. ...mmmm.. .........",
        "cloud": "......... ...ww.... ..wwww... .wwwwwww. wwwwwwwww wwwwwwwww .wwwwwww. ......... .........",
        "partly": "..y..y... ...yy..y. .y.yyy... ...yww... ..wwwwww. .wwwwwwww .wwwwwwww ..wwwwww. .........",
        "partly_n": "....mm... ...mm.... ...mm.... ...mww... ..wwwwww. .wwwwwwww .wwwwwwww ..wwwwww. .........",
        "fog": "......... ..ggggg.. ......... ggggggggg ......... .ggggggg. ......... ..ggggg.. .........",
        "rain": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ......... .b..b..b. b..b..b.. .........",
        "snow": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ......... .s..s..s. ......... ..s..s...",
        "storm": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ....zz... ...zz.... ..zzzz... ....z....",
    }
    INK = {"y": (255, 200, 40), "m": (230, 225, 170), "w": (225, 230, 240), "g": (150, 158, 172), "b": (70, 160, 255),
           "s": (240, 248, 255), "z": (255, 230, 60)}
    WARM, COOL, WET = (255, 150, 90), (110, 170, 255), (70, 160, 255)

    def draw_icon(cv, kind, x, y, sc=1):
        for r, row in enumerate(ICONS[kind].split()):
            for c, ch in enumerate(row):
                if ch != ".":
                    cv.rect(x + c * sc, y + r * sc, sc, sc, INK[ch])

    def render(s):
        cv = Canvas()
        if s["wait"]:
            ctext(cv, "WEATHER NOW", 10, 1, CYAN)
            ctext(cv, "LOCATING" if s["wait"] == "AUTO" else s["wait"], 30, 2 if len(s["wait"]) < 9 else 1, WHITE)
            ctext(cv, ("NO DATA: " + s["err"])[:19] if s["err"] else "LOADING", 52, 1, AMBER if s["err"] else GRAY)
            ctext(cv, "OPEN-METEO.COM", 74, 1, DIM)
            return cv
        if s["page"] == 0:                                         # NOW
            if s["hint"]:
                draw_text(cv, "F9 WEEK F10 C/F F11", L, 2, 1, GRAY)
            else:
                draw_text(cv, s["name"][:12], L, 2, 1, CYAN)
                rtext(cv, "OLD" if s["old"] else s["at"], R, 2, 1, AMBER if s["old"] or s["err"] else GRAY)
            draw_icon(cv, s["kind"], L + 2, 13, 3)
            t = str(s["t"])
            x = L + 38
            draw_big(cv, t, x, 14, 5, WHITE)
            x += big_width(t, 5) + 3
            cv.frame(x, 14, 5, 5, WHITE)                           # degree sign
            draw_text(cv, s["unit"], x + 7, 14, 1, GRAY)
            draw_text(cv, "FEELS %d  HUM %d%%" % (s["feel"], s["hum"]), L, 43, 1, GRAY)
            cv.rect(X0, 52, X1 - X0 + 1, 1, DIM)
            for i, (h, temp, pop, kind) in enumerate(s["hours"]):
                x = L + i * 19
                draw_text(cv, "%02d" % h, x + 2, 55, 1, GRAY)
                draw_icon(cv, kind, x + 3, 64)
                tt = str(temp)
                draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, 75, 1, WHITE)
                cv.rect(x + 1, 84, 15, 1, DIM)
                cv.rect(x + 1, 84, int(15 * pop / 100 + 0.5), 1, WET)
        else:                                                      # WEEK
            for i, (wd, kind, hi, lo, pop) in enumerate(s["days"]):
                x = X0 + i * 17
                draw_text(cv, WD[wd], x + 3, 2, 1, WHITE if i == 0 else GRAY)
                draw_icon(cv, kind, x + 4, 13)
                for val, y, col in ((hi, 27, WARM), (lo, 38, COOL)):
                    tt = str(val)
                    draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, y, 1, col)
                cv.rect(x + 2, 49, 13, 3, DIM)
                cv.rect(x + 2, 49, int(13 * pop / 100 + 0.5), 3, WET)
                if pop >= 30:
                    tt = str(pop)
                    draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, 55, 1, WET)
            cv.rect(X0, 66, X1 - X0 + 1, 1, DIM)
            if s["hint"]:
                draw_text(cv, "F9 NOW F10 C/F F11", L, 72, 1, GRAY)
            else:
                draw_text(cv, s["name"][:12], L, 72, 1, CYAN)
                rtext(cv, "°" + s["unit"], R, 72, 1, GRAY)
        return cv

    # one real Open-Meteo response (trimmed), used by the previews and the checks
    SAMPLE = {"current": {"time": "2026-12-02T14:30", "temperature_2m": 12.8, "apparent_temperature": 10.6,
                          "relative_humidity_2m": 90, "is_day": 1, "weather_code": 3, "wind_speed_10m": 17.6},
              "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(14, 24)] + ["2026-12-03T00:00", "2026-12-03T01:00"],
                         "temperature_2m": [12.9, 12.8, 12.9, 12.4, 11.6, 10.9, 10.1, 9.4, 9.0, 8.8, 8.7, 8.9],
                         "precipitation_probability": [5, 11, 18, 23, 45, 60, 71, 80, 64, 30, None, 8],
                         "weather_code": [3, 3, 51, 3, 61, 63, 63, 61, 61, 3, 2, 1],
                         "is_day": [1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
              "daily": {"time": ["2026-12-%02d" % d for d in range(2, 9)], "weather_code": [63, 55, 51, 3, 0, 71, 95],
                        "temperature_2m_max": [13.3, 10.9, 10.0, 8.4, 6.1, 1.2, 4.4],
                        "temperature_2m_min": [8.7, 8.7, 7.4, 3.1, -0.6, -3.4, 0.5],
                        "precipitation_probability_max": [99, 61, 0, 12, 0, 70, 85]}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = dict(parse(SAMPLE, "LONDON"), loc="AUTO")
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(unit="F", page=1).view(data, 1000.0, "", 1000.0)
        night = dict(data, kind="moon", t=-3.2, feel=-8.0, hum=41, name="HELSINKI", at="23:10",
                     hours=[(1, -4.0, 0, "moon"), (3, -5.1, 0, "partly_n"), (5, -5.6, 20, "cloud"), (7, -5.0, 55, "snow"),
                            (9, -3.4, 80, "snow"), (11, -1.9, 40, "partly")])
        three = _app().view(night, 1000.0, "", 1000.0)
        return [("1_now.png", one), ("2_week.png", two), ("3_night.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(SAMPLE, "LONDON")
        check("current", (d["t"], d["feel"], d["hum"], d["kind"], d["at"]), (12.8, 10.6, 90, "cloud", "14:30"))
        check("six hourly columns, every second hour", [h[0] for h in d["hours"]], [15, 17, 19, 21, 23, 1])
        check("hourly values", d["hours"][2], (19, 10.9, 60, "rain"))
        check("a missing rain chance counts as 0", [h[2] for h in d["hours"]][-1], 8)
        check("seven days", (len(d["days"]), d["days"][0], d["days"][5]), (7, (2, "rain", 13.3, 8.7, 99), (0, "snow", 1.2, -3.4, 70)))
        check("weather codes", [kind_of(c, dy) for c, dy in ((0, True), (0, False), (2, False), (48, True), (81, True),
                                                               (86, True), (99, True), (4, True))],
              ["sun", "moon", "partly_n", "fog", "rain", "snow", "storm", "cloud"])
        check("fahrenheit", (conv(12.8, "F"), conv(-3.4, "F"), conv(12.4, "C"), conv(-0.6, "C")), (55, 26, 12, -1))
        check("names", (ascii_name("São Paulo"), ascii_name("台北", "TW"), ascii_name(None), ascii_name("Xi'an")),
              ("SAO PAULO", "TW", "LOCAL", "XI'AN"))
        a = _app()
        v = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
        data = dict(d, loc="AUTO")
        v = a.view(data, 1000.0, "", 1000.0 + 4 * POLL_S)
        check("stale data is flagged", (v["old"], v["t"]), (True, 13))
        a.on_key("F11")
        check("another place waits for its own data", (a.s["loc"], a.view(data, 1000.0, "", 1000.0)["wait"]),
              ("NEW YORK", "NEW YORK"))
        a.on_key("F10"); a.on_key("F9")
        check("unit and page", (a.s["unit"], a.s["page"]), ("F", 1))
        check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
        for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "", 0.0))]:
            render(sn)
        print("weathernow sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_sysmon():
    APP = "sysmon"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    HISTORY = 58                                                 # CPU samples kept: one per second, drawn 2 px wide

    # fixed-width types, so the layouts are the same wherever this file is checked
    U8, U32, U64 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint64
    class FILETIME(ctypes.Structure):
        _fields_ = [("lo", U32), ("hi", U32)]
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", U32), ("dwMemoryLoad", U32)] + [(n, U64) for n in (
            "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
            "ullAvailExtendedVirtual")]
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", U8), ("BatteryFlag", U8), ("BatteryLifePercent", U8), ("SystemStatusFlag", U8),
                    ("BatteryLifeTime", U32), ("BatteryFullLifeTime", U32)]

    def cpu_percent(prev, cur):
        """Busy share between two (idle, kernel, user) readings of GetSystemTimes; kernel time includes idle time."""
        di, dk, du = (c - p for c, p in zip(cur, prev))
        total = dk + du
        if total <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * (1 - di / total)))

    def battery(st):
        """(percent or None, plugged in) from a SYSTEM_POWER_STATUS; (None, True) on a PC without a battery."""
        if st.BatteryFlag & 128 or st.BatteryLifePercent > 100:
            return None, True
        return int(st.BatteryLifePercent), st.ACLineStatus == 1

    class Reader:
        """Reads the numbers from Windows. On any other system every value is None (previews and checks do not need it)."""
        def __init__(self):
            self.k, self.prev = None, None
            self.drive = (os.environ.get("SystemDrive") or "C:") + "\\"
            try:
                k = ctypes.WinDLL("kernel32", use_last_error=True)
                P = ctypes.POINTER
                k.GetSystemTimes.argtypes = [P(FILETIME), P(FILETIME), P(FILETIME)]
                k.GetSystemTimes.restype = ctypes.c_int
                k.GlobalMemoryStatusEx.argtypes = [P(MEMORYSTATUSEX)]
                k.GlobalMemoryStatusEx.restype = ctypes.c_int
                k.GetTickCount64.argtypes = []
                k.GetTickCount64.restype = U64                     # the default (a 32-bit int) would cut the value off
                k.GetSystemPowerStatus.argtypes = [P(SYSTEM_POWER_STATUS)]
                k.GetSystemPowerStatus.restype = ctypes.c_int
                self.k = k
            except (AttributeError, OSError):
                pass
        def _times(self):
            i, k, u = FILETIME(), FILETIME(), FILETIME()
            if not self.k.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
                return None
            return tuple((f.hi << 32) | f.lo for f in (i, k, u))
        def sample(self):
            out = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
            if not self.k:
                return out
            try:
                cur = self._times()
                if cur and self.prev:
                    out["cpu"] = cpu_percent(self.prev, cur)
                self.prev = cur or self.prev
                m = MEMORYSTATUSEX()
                m.dwLength = ctypes.sizeof(m)                      # the call fails unless the size is filled in first
                if self.k.GlobalMemoryStatusEx(ctypes.byref(m)):
                    out["mem"] = float(m.dwMemoryLoad)
                out["up"] = int(self.k.GetTickCount64() // 1000)
                st = SYSTEM_POWER_STATUS()
                if self.k.GetSystemPowerStatus(ctypes.byref(st)):
                    out["bat"], out["plugged"] = battery(st)
            except Exception:
                pass
            try:
                d = shutil.disk_usage(self.drive)
                out["disk"] = 100.0 * d.used / d.total if d.total else None
            except OSError:
                pass
            return out

    def fmt_up(secs):
        d, r = divmod(int(secs), 86400)
        return "%dD %02dH" % (d, r // 3600) if d else "%02dH %02dM" % (r // 3600, r % 3600 // 60)

    class App:
        def __init__(self, persist=True, reader=None):
            self.persist = persist
            d = {"page": 0}
            self.s = load_settings(d) if persist else d
            self.s["page"] = 1 if self.s["page"] else 0
            self.reader = reader or Reader()
            self.lock = threading.Lock()
            self.last = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
            self.hist = collections.deque(maxlen=HISTORY)
            self.hint_until = time.monotonic() + 8
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self): pass
        def tick(self):
            s = self.reader.sample()
            with self.lock:
                self.last = s
                if s["cpu"] is not None:
                    self.hist.append(int(round(s["cpu"])))
        def _run(self):
            while True:
                self.tick()
                time.sleep(1.0)
        def on_key(self, key):
            if key == "F9":
                self.s["page"] ^= 1
                if self.persist:
                    save_settings(self.s)
            self.hint_until = time.monotonic() + 5
        def snapshot(self):
            with self.lock:
                s, hist = dict(self.last), tuple(self.hist)
            pct = lambda v: None if v is None else int(round(v))
            return dict(page=self.s["page"], cpu=pct(s["cpu"]), mem=pct(s["mem"]), disk=pct(s["disk"]),
                        up="" if s["up"] is None else fmt_up(s["up"]), bat=s["bat"], plugged=s["plugged"], hist=hist,
                        drive=self.reader.drive[:2].upper(), hint=time.monotonic() < self.hint_until)

    def attention(s):
        """Inside the carousel: come to the front when the CPU has been at 90 % or more for ten seconds."""
        h = s["hist"]
        return len(h) >= 10 and min(h[-10:]) >= 90

    def load_col(v):
        return GREEN if v < 60 else AMBER if v < 85 else RED

    def bar_row(cv, label, v, y):
        draw_text(cv, label, L, y, 1, GRAY)
        cv.rect(L + 22, y, 62, 7, DIM)
        if v is None:
            rtext(cv, "--", R, y, 1, DIM)
        else:
            cv.rect(L + 22, y, int(62 * v / 100 + 0.5), 7, load_col(v))
            rtext(cv, "%d%%" % v, R, y, 1, WHITE)

    def history(cv, hist, y0, h):
        """One 2-px column per sample, newest on the right."""
        cv.rect(X0, y0 + h, X1 - X0 + 1, 1, DIM)
        for i, v in enumerate(hist[-HISTORY:]):
            x = R - 2 * (len(hist[-HISTORY:]) - i) + 1
            ph = max(1, int(h * v / 100 + 0.5))
            cv.rect(x, y0 + h - ph, 2, ph, load_col(v))

    def render(s):
        cv = Canvas()
        if s["page"] == 0:
            bar_row(cv, "CPU", s["cpu"], 3)
            bar_row(cv, "RAM", s["mem"], 15)
            bar_row(cv, s["drive"], s["disk"], 27)
            if s["hint"]:
                draw_text(cv, "F9 BIG CPU", L, 39, 1, GRAY)
            else:
                draw_text(cv, "UP " + s["up"] if s["up"] else "UP --", L, 39, 1, GRAY)
                if s["bat"] is not None:
                    rtext(cv, "%s %d%%" % ("AC" if s["plugged"] else "BAT", s["bat"]), R, 39, 1,
                          WHITE if s["plugged"] or s["bat"] > 20 else RED)
            history(cv, s["hist"], 50, 33)
        else:
            draw_text(cv, "CPU", L, 3, 1, GRAY)
            rtext(cv, "F9 OVERVIEW" if s["hint"] else ("RAM --" if s["mem"] is None else "RAM %d%%" % s["mem"]), R, 3, 1, GRAY)
            t = "--" if s["cpu"] is None else str(s["cpu"])
            w = big_width(t, 6) + 16
            x = CX - w // 2
            draw_big(cv, t, x, 13, 6, WHITE if s["cpu"] is None else load_col(s["cpu"]))
            draw_text(cv, "%", x + big_width(t, 6) + 5, 29, 2, GRAY)
            history(cv, s["hist"], 48, 35)
        return cv

    class FakeReader:
        drive = "C:\\"
        def __init__(self, rows): self.rows = list(rows)
        def sample(self): return self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]

    def _demo(cpu, mem, disk, up, bat, plugged, wave):
        a = App(persist=False, reader=FakeReader([dict(cpu=float(c), mem=mem, disk=disk, up=up, bat=bat, plugged=plugged)
                                                  for c in wave + [cpu]]))
        for _ in range(len(wave) + 1):
            a.tick()
        a.hint_until = 0
        return a

    def previews():
        calm = [8 + (i * 7) % 13 + (22 if i % 17 == 9 else 0) for i in range(57)]
        busy = [min(100, 35 + (i * 11) % 40 + (30 if 20 < i < 44 else 0)) for i in range(57)]
        one = _demo(12, 43.0, 61.0, 277_400, None, True, calm).snapshot()
        b = _demo(93, 78.0, 61.0, 277_460, None, True, busy)
        b.s["page"] = 1
        two = b.snapshot()
        three = _demo(37, 58.0, 82.0, 15_300, 18, False, calm[20:] + busy[:20]).snapshot()
        return [("1_overview.png", one), ("2_cpu.png", two), ("3_laptop.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("structure sizes match Windows", (ctypes.sizeof(FILETIME), ctypes.sizeof(MEMORYSTATUSEX),
                                                ctypes.sizeof(SYSTEM_POWER_STATUS)), (8, 64, 12))
        check("field offsets", (MEMORYSTATUSEX.ullTotalPhys.offset, MEMORYSTATUSEX.ullAvailPhys.offset,
                                SYSTEM_POWER_STATUS.BatteryLifePercent.offset, SYSTEM_POWER_STATUS.BatteryLifeTime.offset),
              (8, 16, 2, 4))
        # 4 cores for 1 s = 40,000,000 ticks of 100 ns; 30,000,000 of them idle -> 25 % busy
        check("cpu share", cpu_percent((100, 500, 300), (100 + 30_000_000, 500 + 32_000_000, 300 + 8_000_000)), 25.0)
        check("no time passed", cpu_percent((1, 2, 3), (1, 2, 3)), None)
        check("never outside 0..100", cpu_percent((0, 0, 0), (50, 40, 0)), 0.0)
        st = SYSTEM_POWER_STATUS(1, 8, 87, 0, 0xFFFFFFFF, 0xFFFFFFFF)
        check("charging laptop", battery(st), (87, True))
        check("on battery", battery(SYSTEM_POWER_STATUS(0, 1, 42, 0, 5400, 0)), (42, False))
        check("desktop: no battery", battery(SYSTEM_POWER_STATUS(1, 128, 255, 0, 0, 0)), (None, True))
        check("unknown charge", battery(SYSTEM_POWER_STATUS(1, 0, 255, 0, 0, 0)), (None, True))
        check("uptime text", [fmt_up(s) for s in (59, 3 * 3600 + 5 * 60, 86400 * 3 + 4 * 3600 + 59)], ["00H 00M", "03H 05M", "3D 04H"])
        a = _demo(12, 43.0, 61.0, 277_400, None, True, [5.0, 99.6])
        s = a.snapshot()
        check("snapshot", (s["cpu"], s["mem"], s["disk"], s["up"], s["bat"], s["hist"], s["drive"]),
              (12, 43, 61, "3D 05H", None, (5, 100, 12), "C:"))
        a.on_key("F9")
        check("page", a.snapshot()["page"], 1)
        if os.name != "nt":                                       # away from Windows nothing is read and nothing breaks
            r = Reader()
            e = App(persist=False, reader=r)
            e.tick()
            es = e.snapshot()
            check("no readings away from Windows", (r.k, es["cpu"], es["mem"], es["up"], es["hist"]), (None, None, None, "", ()))
            render(es); render(dict(es, page=1))
        else:                                                     # on Windows: two real readings a moment apart
            r = Reader(); r.sample(); time.sleep(0.3); live = r.sample()
            check("live readings are in range", all(live[k] is not None and 0 <= live[k] <= 100 for k in ("cpu", "mem", "disk"))
                  and live["up"] > 0, True)
        for _, sn in previews():
            render(sn)
        print("sysmon sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_timer():
    APP = "timer"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79,)

    class App:
        def __init__(self, clock=time.monotonic, persist=True):
            self.clock, self.persist = clock, persist
            d = {"mode": 0, "preset": 5}                 # mode 0 = stopwatch, 1 = timer; preset in minutes
            self.s = load_settings(d) if persist else d
            self.s["mode"] = 1 if self.s["mode"] else 0
            self.s["preset"] = max(1, min(180, self.s["preset"]))
            self._reset()
        def start(self): pass
        def stop(self): pass
        def _reset(self):
            self.running, self.acc, self.t0 = False, 0.0, 0.0     # acc = seconds counted before the current run
            self.laps, self.total = [], self.s["preset"] * 60.0
            self.rang = False
        def _elapsed(self):
            return self.acc + (self.clock() - self.t0 if self.running else 0.0)
        def on_key(self, key):
            timer = self.s["mode"] == 1
            if key == "F9":
                if self.running:
                    self.acc, self.running = self._elapsed(), False
                else:
                    self.t0, self.running = self.clock(), True
            elif key == "F10":
                if not timer:
                    if self.running:
                        self.laps.append(self._elapsed())
                elif self._elapsed() < self.total:                # still counting down (or not started): one more minute
                    self.total = min(self.total + 60, 180 * 60.0)
                    if not self.running and self.acc == 0:
                        self.s["preset"] = int(self.total // 60)
            elif key == "F11":
                if not self.running and self.acc == 0 and not self.laps:
                    self.s["mode"] = 0 if timer else 1
                self._reset()
            if self.persist and key in ("F10", "F11"):
                save_settings(self.s)
        def snapshot(self):
            e = self._elapsed()
            if self.s["mode"] == 0:
                return dict(mode=0, secs=int(e), running=self.running, laps=[int(x) for x in self.laps[-2:]],
                            nlaps=len(self.laps), ready=not self.running and e == 0, flash=False, frac=0.0)
            left = self.total - e
            if left <= 0 and not self.rang:
                self.rang = True
                beep((880, 180), (1175, 180), (1568, 260), (880, 180), (1175, 180), (1568, 260))
            over = max(0.0, -left)
            return dict(mode=1, secs=int(left + 0.999) if left > 0 else int(over), running=self.running, laps=[], nlaps=0,
                        ready=not self.running and e == 0, done=left <= 0, total=int(self.total),
                        flash=left <= 0 and over < 10 and int(over * 2) % 2 == 0, ringing=left <= 0 and over < 30,
                        frac=max(0.0, min(1.0, e / self.total)))

    def attention(s):
        """Inside the carousel: come to the front for half a minute when the timer ends."""
        return bool(s.get("ringing"))

    def fmt(secs):
        h, r = divmod(secs, 3600)
        return "%d:%02d:%02d" % (h, r // 60, r % 60) if h else "%02d:%02d" % (r // 60, r % 60)

    STOPW, TIMER = (80, 210, 255), (255, 170, 60)

    def render(s):
        cv = Canvas()
        col = STOPW if s["mode"] == 0 else TIMER
        fg, sub = WHITE, GRAY
        if s["flash"]:
            cv.rect(X0, 0, X1 - X0 + 1, H, col)
            fg = sub = col = BLACK
        draw_text(cv, "STOPWATCH" if s["mode"] == 0 else "TIMER", L, 2, 1, col)
        state = "DONE" if s.get("done") else "RUN" if s["running"] else "READY" if s["ready"] else "PAUSED"
        rtext(cv, state, R, 2, 1, sub if state != "PAUSED" or s["flash"] else AMBER)
        t = fmt(s["secs"])
        if s.get("done"):
            t = "+" + t
        sc = 6 if len(t) <= 5 else 4
        plus = t.startswith("+")
        digits = t.lstrip("+")
        w = big_width(digits, sc) + (8 if plus else 0)
        x = CX - w // 2
        y = 13 if sc == 6 else 18
        if plus:
            draw_text(cv, "+", x, y + 10, 1, sub); x += 8
        draw_big(cv, digits, x, y, sc, fg)
        if s["mode"] == 0:
            n = s["nlaps"] - len(s["laps"])
            for i, lap in enumerate(s["laps"]):
                draw_text(cv, "LAP %d" % (n + i + 1), L, 50 + i * 10, 1, sub)
                rtext(cv, fmt(lap), R, 50 + i * 10, 1, fg)
            hint = "F9 GO  F11 MODE" if s["ready"] else "F9 STOP F10 LAP" if s["running"] else "F9 GO  F11 RESET"
        else:
            cv.rect(L, 50, R - L + 1, 5, BLACK if s["flash"] else DIM)
            cv.rect(L, 50, int((R - L + 1) * s["frac"]), 5, fg if s["flash"] else col)
            draw_text(cv, "OF " + fmt(s["total"]), L, 60, 1, sub)
            hint = "F9 GO F10 +1 MIN" if s["ready"] else "F11 RESET" if s.get("done") else \
                "F9 STOP F10 +1M" if s["running"] else "F9 GO  F11 RESET"
        ctext(cv, hint, 76, 1, sub if s["flash"] else DIM if s["running"] else GRAY)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def previews():
        c = FakeClock(); a = App(c, persist=False)
        a.on_key("F9"); c.t += 83; a.on_key("F10"); c.t += 126; a.on_key("F10"); c.t += 45.5
        one = a.snapshot()
        a = App(c, persist=False); a.on_key("F11"); a.on_key("F9"); c.t += 107
        two = a.snapshot()
        c.t += 5 * 60 - 107 + 4.2
        a.rang = True                                   # a preview must not try to beep
        three = a.snapshot()
        return [("1_stopwatch.png", one), ("2_timer.png", two), ("3_done.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        c = FakeClock(); a = App(c, persist=False)
        check("ready", (a.snapshot()["ready"], a.snapshot()["secs"]), (True, 0))
        a.on_key("F9"); c.t += 61.4
        check("counts up", a.snapshot()["secs"], 61)
        a.on_key("F10"); c.t += 10; a.on_key("F9"); c.t += 500
        s = a.snapshot()
        check("pause holds the time", (s["secs"], s["running"], s["laps"]), (71, False, [61]))
        a.on_key("F9"); c.t += 3600
        check("hours", fmt(a.snapshot()["secs"]), "1:01:11")
        a.on_key("F11")
        check("reset keeps the mode", (a.s["mode"], a.snapshot()["secs"], a.snapshot()["ready"]), (0, 0, True))
        a.on_key("F11")
        check("second reset switches to the timer", a.s["mode"], 1)
        a.on_key("F10"); a.on_key("F10")
        check("preset grows by minutes", (a.s["preset"], a.snapshot()["secs"]), (7, 420))
        a.on_key("F9"); c.t += 0.2
        check("rounds up while counting down", a.snapshot()["secs"], 420)
        c.t += 418.9
        check("last second", (a.snapshot()["secs"], a.snapshot().get("done")), (1, False))
        a.rang = True; c.t += 1.0
        s = a.snapshot()
        check("done", (s["done"], s["secs"]), (True, 0))
        c.t += 75
        check("keeps counting after the end", fmt(a.snapshot()["secs"]), "01:15")
        a.on_key("F10")
        check("no extra minute once it has ended", a.snapshot()["done"], True)
        a.on_key("F11")
        check("reset restores the preset", (a.snapshot()["secs"], a.s["preset"]), (420, 7))
        for _, sn in previews():
            render(sn)
        print("timer sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_countdown():
    APP = "countdown"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79, 0x7A)
    LABELS = ("EVENT", "NEW YEAR", "BIRTHDAY", "HOLIDAY", "TRIP", "DEADLINE", "LAUNCH", "EXAM", "WEDDING", "PARTY",
              "PAYDAY", "GAME DAY", "MOVE", "MEETING", "CONCERT", "WEEKEND", "RELEASE", "VISIT")
    FIELDS = ("", "LABEL", "YEAR", "MONTH", "DAY", "HOUR", "MINUTE")
    MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    SLOTS = 3

    def defaults(now):
        a, b = now + datetime.timedelta(days=30), now + datetime.timedelta(days=90)
        return [[1, now.year + 1, 1, 1, 0, 0], [0, a.year, a.month, a.day, 9, 0], [4, b.year, b.month, b.day, 9, 0]]

    def valid(e):
        """An event is [label index, year, month, day, hour, minute] and must be a real date."""
        try:
            if len(e) != 6 or any(type(v) is not int for v in e) or not 0 <= e[0] < len(LABELS):
                return False
            datetime.datetime(*e[1:])
            return 1970 <= e[1] <= 2999
        except (TypeError, ValueError):
            return False

    class App:
        def __init__(self, now=datetime.datetime.now, persist=True):
            self.now, self.persist = now, persist
            d = {"events": [], "sel": 0}
            s = load_settings(d) if persist else d
            evs = [list(e) for e in s["events"] if valid(e)]
            self.events = evs[:SLOTS] if len(evs) >= SLOTS else defaults(now())
            self.sel = s["sel"] % SLOTS
            self.cursor, self.edit_until = 0, 0.0
            self.hint_until = time.monotonic() + 8
            self.armed = [self._left(i) > 0 for i in range(SLOTS)]    # still ahead: beep when it arrives
        def start(self): pass
        def stop(self): pass
        def _left(self, i):
            return (datetime.datetime(*self.events[i][1:]) - self.now()).total_seconds()
        def on_key(self, key):
            step = 1 if key == "F10" else -1
            e = self.events[self.sel]
            if key == "F9":
                self.cursor = (self.cursor + 1) % len(FIELDS)
            elif self.cursor == 0:
                self.sel = (self.sel + step) % SLOTS
            else:
                c = self.cursor
                if c == 1: e[0] = (e[0] + step) % len(LABELS)
                elif c == 2: e[1] = max(1970, min(2999, e[1] + step))
                elif c == 3: e[2] = (e[2] - 1 + step) % 12 + 1
                elif c == 4: e[3] = (e[3] - 1 + step) % calendar.monthrange(e[1], e[2])[1] + 1
                elif c == 5: e[4] = (e[4] + step) % 24
                elif c == 6: e[5] = (e[5] // 5 * 5 + 5 * step) % 60
                e[3] = min(e[3], calendar.monthrange(e[1], e[2])[1])     # 31 January -> February keeps a real date
                self.armed[self.sel] = self._left(self.sel) > 0
            self.edit_until = time.monotonic() + 20
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings({"events": self.events, "sel": self.sel})
        def snapshot(self):
            if self.cursor and time.monotonic() > self.edit_until:
                self.cursor = 0                                    # stop setting after 20 s without a key
            e = self.events[self.sel]
            base = dict(label=LABELS[e[0]], pos=self.sel + 1, cursor=self.cursor)
            if self.cursor:
                return dict(base, y=e[1], mo=e[2], d=e[3], hh=e[4], mi=e[5])
            left = self._left(self.sel)
            if left <= 0 and self.armed[self.sel]:
                self.armed[self.sel] = False
                beep((1047, 200), (1319, 200), (1568, 200), (2093, 400))
            a = abs(left)
            days, rem = int(a // 86400), int(a % 86400)
            if days:
                big, unit, line = str(days), "DAY" if days == 1 else "DAYS", "%02dH %02dM" % (rem // 3600, rem % 3600 // 60)
            elif a >= 3600:
                big, unit, line = "%02d:%02d" % (rem // 3600, rem % 3600 // 60), "HOURS  MIN", ""
            else:
                big, unit, line = "%02d:%02d" % (rem // 60, rem % 60), "MIN  SEC", ""
            return dict(base, big=big, unit=unit + (" AGO" if left <= 0 else ""), line=line, past=left <= 0,
                        when="%02d %s %d %02d:%02d" % (e[3], MON[e[2] - 1], e[1], e[4], e[5]),
                        flash=-10 < left <= 0 and int(-left * 2) % 2 == 0, due=-30 < left <= 0,
                        hint=time.monotonic() < self.hint_until)

    ACCENT = (255, 70, 96)

    def attention(s):
        """Inside the carousel: come to the front for half a minute when the moment arrives."""
        return bool(s.get("due"))

    def render(s):
        cv = Canvas()
        if s["cursor"]:                                            # setting a value
            c = s["cursor"]
            draw_text(cv, "SET " + FIELDS[c], L, 2, 1, AMBER)
            rtext(cv, "%d/%d" % (s["pos"], SLOTS), R, 2, 1, GRAY)
            ctext(cv, s["label"], 15, 2, AMBER if c == 1 else WHITE)
            year, mon, day = str(s["y"]), MON[s["mo"] - 1], "%02d" % s["d"]
            w = big_width(year, 3) + 6 + text_width(mon, 2) + 6 + big_width(day, 3)
            x = CX - w // 2
            draw_big(cv, year, x, 36, 3, AMBER if c == 2 else WHITE)
            xm = x + big_width(year, 3) + 6
            draw_text(cv, mon, xm, 36, 2, AMBER if c == 3 else WHITE)
            xd = xm + text_width(mon, 2) + 6
            draw_big(cv, day, xd, 36, 3, AMBER if c == 4 else WHITE)
            hh, mi = "%02d" % s["hh"], "%02d" % s["mi"]
            xt = CX - big_width(hh + ":" + mi, 3) // 2
            draw_big(cv, hh, xt, 57, 3, AMBER if c == 5 else WHITE)
            draw_big(cv, ":", xt + 24, 57, 3, GRAY)
            draw_big(cv, mi, xt + 30, 57, 3, AMBER if c == 6 else WHITE)
            ctext(cv, "F9 NEXT F10+ F11-", 77, 1, GRAY)
            return cv
        fg, sub, acc = WHITE, GRAY, ACCENT if not s["past"] else CYAN
        if s["flash"]:
            cv.rect(X0, 0, X1 - X0 + 1, H, ACCENT)
            fg = sub = acc = BLACK
        draw_text(cv, s["label"], L, 2, 1, acc)
        rtext(cv, "%d/%d" % (s["pos"], SLOTS), R, 2, 1, sub)
        sc = 6 if big_width(s["big"], 6) <= R - L else 5
        if s["line"]:
            draw_big(cv, s["big"], CX - big_width(s["big"], sc) // 2, 12, sc, fg)
            ctext(cv, s["unit"], 46, 1, acc)
            ctext(cv, s["line"], 57, 2, fg)
        else:
            draw_big(cv, s["big"], CX - big_width(s["big"], sc) // 2, 18, sc, fg)
            ctext(cv, s["unit"], 54, 1, acc)
        ctext(cv, "F9 SET  F10/11 NEXT" if s["hint"] else s["when"], 77, 1, sub)
        return cv

    def previews():
        D = datetime.datetime
        a = App(lambda: D(2026, 12, 2, 14, 32), persist=False)
        a.hint_until = 0
        one = a.snapshot()
        a.on_key("F10"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
        two = a.snapshot()
        b = App(lambda: D(2026, 12, 31, 16, 28), persist=False)
        b.hint_until = 0
        three = b.snapshot()
        return [("1_days.png", one), ("2_set.png", two), ("3_last_day.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        t = [D(2026, 12, 2, 14, 32)]
        a = App(lambda: t[0], persist=False)
        a.armed = [False] * SLOTS                                  # never beep from the checks
        s = a.snapshot()
        check("default is next New Year", (s["label"], s["big"], s["unit"], s["line"]), ("NEW YEAR", "29", "DAYS", "09H 28M"))
        check("target text", s["when"], "01 JAN 2027 00:00")
        t[0] = D(2026, 12, 31, 16, 28); s = a.snapshot()
        check("last day", (s["big"], s["unit"]), ("07:32", "HOURS  MIN"))
        t[0] = D(2026, 12, 31, 23, 58, 30); s = a.snapshot()
        check("last hour", (s["big"], s["unit"]), ("01:30", "MIN  SEC"))
        t[0] = D(2027, 1, 1, 0, 0, 4); s = a.snapshot()
        check("just passed", (s["big"], s["unit"], s["past"], s["flash"]), ("00:04", "MIN  SEC AGO", True, True))
        t[0] = D(2027, 1, 3, 5, 0); s = a.snapshot()
        check("days ago", (s["big"], s["unit"]), ("2", "DAYS AGO"))
        a.on_key("F10")
        check("next slot", a.sel, 1)
        a.events[1] = [0, 2027, 1, 31, 9, 0]
        for _ in range(3): a.on_key("F9")                          # label, year, month
        a.on_key("F10")
        check("31 January + 1 month is clamped", a.events[1][1:4], [2027, 2, 28])
        a.on_key("F9"); a.on_key("F10")
        check("day wraps inside the month", a.events[1][3], 1)
        a.on_key("F9"); a.on_key("F11")
        check("hour wraps", a.events[1][4], 8)
        a.on_key("F9"); a.on_key("F11")
        check("minute steps by five", a.events[1][5], 55)
        a.on_key("F9")
        check("back to view", a.cursor, 0)
        a.on_key("F9"); a.edit_until = 0
        check("setting times out", a.snapshot()["cursor"], 0)
        check("valid()", [valid(x) for x in ([0, 2027, 2, 30, 0, 0], [99, 2027, 1, 1, 0, 0], [0, 2027, 1, 1, 0], "x",
                                              [0, 2027, 1, 1, 0, 0])], [False, False, False, False, True])
        for _, sn in previews():
            render(sn)
        print("countdown sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_crypto():
    APP = "crypto"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    COINS = [("BTC", "bitcoin"), ("ETH", "ethereum"), ("SOL", "solana"), ("XRP", "ripple"), ("BNB", "binancecoin"),
             ("DOGE", "dogecoin"), ("ADA", "cardano"), ("TRX", "tron"), ("LTC", "litecoin"), ("DOT", "polkadot")]
    FIATS = ("usd", "eur", "gbp", "jpy")
    POLL_S = 120
    GECKO = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=%s&ids=%s&sparkline=true"
             "&price_change_percentage=24h")

    def parse_markets(j):
        """CoinGecko /coins/markets -> {coin id: (price, 24 h change in % or None, last 24 hourly prices)}."""
        out = {}
        for x in j:
            if x.get("current_price") is None:
                continue
            hist = [float(p) for p in ((x.get("sparkline_in_7d") or {}).get("price") or []) if p is not None][-24:]
            chg = x.get("price_change_percentage_24h")
            out[x["id"]] = (float(x["current_price"]), None if chg is None else float(chg), hist)
        return out

    def parse_coinbase(stats, candles):
        """Coinbase Exchange product stats + hourly candles [time, low, high, open, close, volume] -> the same tuple."""
        last, opened = float(stats["last"]), float(stats["open"])
        hist = [float(c[4]) for c in sorted(candles)[-24:]]
        return last, ((last - opened) / opened * 100 if opened else None), hist

    def fmt_price(p):
        a = abs(p)
        if a >= 1000: return "{:,.0f}".format(p)
        if a >= 1: return "%.2f" % p
        if a >= 0.01: return "%.4f" % p
        return "%.6f" % p

    SP_H = 28                                                    # chart height in pixels
    def chart_ys(vals):
        """Scale a price series to pixel rows (0 = top of the chart)."""
        if len(vals) < 2:
            return []
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"coin": 0, "fiat": "usd"}
            self.s = load_settings(d) if persist else d
            self.s["coin"] %= len(COINS)
            if self.s["fiat"] not in FIATS: self.s["fiat"] = "usd"
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def _fetch(self):
            fiat, (sym, cid) = self.s["fiat"], COINS[self.s["coin"]]
            try:
                coins = parse_markets(http_json(GECKO % (fiat, ",".join(c[1] for c in COINS))))
                if not coins:
                    raise ValueError("empty answer")
                return dict(fiat=fiat, coins=coins, src="COINGECKO")
            except Exception:
                if fiat != "usd":
                    raise
                base = "https://api.exchange.coinbase.com/products/%s-USD/" % sym
                return dict(fiat=fiat, coins={cid: parse_coinbase(http_json(base + "stats"),
                                                                  http_json(base + "candles?granularity=3600"))},
                            src="COINBASE")
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["coin"] = (self.s["coin"] + (1 if key == "F9" else -1)) % len(COINS)
            elif key == "F11":
                self.s["fiat"] = FIATS[(FIATS.index(self.s["fiat"]) + 1) % len(FIATS)]
            self.hint_until = time.monotonic() + 5
            data = self.poller.get()[0]
            if key == "F11" or not data or COINS[self.s["coin"]][1] not in data["coins"]:
                self.poller.poke()                                 # nothing on hand for what is now on screen
            if self.persist:
                save_settings(self.s)
        def view(self, data, at, err, now):
            sym, cid = COINS[self.s["coin"]]
            base = dict(sym=sym, pos=self.s["coin"] + 1, fiat=self.s["fiat"].upper(), err=err,
                        hint=time.monotonic() < self.hint_until)
            if not data or data["fiat"] != self.s["fiat"] or cid not in data["coins"]:
                return dict(base, wait=True)
            price, chg, hist = data["coins"][cid]
            return dict(base, wait=False, price=fmt_price(price), chg=None if chg is None else round(chg, 2),
                        ys=chart_ys(hist), old=now - at > 5 * POLL_S, src=data["src"])
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    COIN_COL = (255, 170, 60)

    def render(s):
        cv = Canvas()
        draw_text(cv, s["sym"], L, 3, 2, COIN_COL)
        rtext(cv, s["fiat"], R, 3, 1, GRAY)
        rtext(cv, "%d/%d" % (s["pos"], len(COINS)), R, 12, 1, DIM)
        if s["wait"]:
            ctext(cv, ("NO DATA: " + s["err"])[:19] if s["err"] else "LOADING", 34, 1, AMBER if s["err"] else GRAY)
            ctext(cv, "RETRYING" if s["err"] else "COINGECKO", 48, 1, DIM)
            ctext(cv, "F9/F10 COIN F11 CUR", 76, 1, DIM)
            return cv
        sc = 3 if text_width(s["price"], 3) <= R - L else 2
        ctext(cv, s["price"], 21 if sc == 3 else 24, sc, WHITE)
        up = s["chg"] is None or s["chg"] >= 0
        col = GREEN if up else RED
        if s["chg"] is not None:
            draw_text(cv, ("▲" if up else "▼") + " %+.2f%%" % s["chg"], L, 45, 1, col)
        rtext(cv, "OLD" if s["old"] else "24H", R, 45, 1, AMBER if s["old"] else GRAY)
        if s["hint"]:
            ctext(cv, "F9/F10 COIN F11 CUR", 66, 1, GRAY)
            return cv
        ys, n = s["ys"], len(s["ys"])
        if n >= 2:                                                 # 24 h chart with a dotted line at the opening level
            for x in range(L, R + 1, 4):
                cv.pset(x, 56 + ys[0], DIM)
            for i in range(n - 1):
                x0 = L + (R - L) * i // (n - 1)
                x1 = L + (R - L) * (i + 1) // (n - 1)
                cv.line(x0, 56 + ys[i], x1, 56 + ys[i + 1], col)
        return cv

    # the shape of real answers (trimmed), used by the previews and the checks
    SAMPLE = [
        {"id": "bitcoin", "symbol": "btc", "current_price": 60112, "price_change_percentage_24h": -0.48665,
         "sparkline_in_7d": {"price": [60480 - 9 * i + 140 * ((i * 7) % 5 - 2) for i in range(60)]}},
        {"id": "ethereum", "symbol": "eth", "current_price": 1668.6, "price_change_percentage_24h": 2.3149,
         "sparkline_in_7d": {"price": [1630 + 0.9 * i + 6 * ((i * 3) % 7 - 3) for i in range(60)]}},
        {"id": "dogecoin", "symbol": "doge", "current_price": 0.08412, "price_change_percentage_24h": None,
         "sparkline_in_7d": {"price": [0.084, None, 0.0845]}},
        {"id": "tron", "symbol": "trx", "current_price": None},
    ]

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = dict(fiat="usd", coins=parse_markets(SAMPLE), src="COINGECKO")
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(coin=1).view(data, 1000.0, "", 1000.0)
        yen = dict(fiat="jpy", coins={"bitcoin": (9612455.0, 1.07, [9.50e6 + 2.1e4 * ((i * 5) % 9) + 4500 * i for i in range(24)])},
                   src="COINGECKO")
        three = _app(fiat="jpy").view(yen, 1000.0, "", 1000.0)
        return [("1_btc.png", one), ("2_eth.png", two), ("3_yen.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        m = parse_markets(SAMPLE)
        check("coins parsed, the one without a price is skipped", sorted(m), ["bitcoin", "dogecoin", "ethereum"])
        check("btc", (m["bitcoin"][0], round(m["bitcoin"][1], 2), len(m["bitcoin"][2])), (60112.0, -0.49, 24))
        check("gaps in the history are dropped", m["dogecoin"], (0.08412, None, [0.084, 0.0845]))
        cb = parse_coinbase({"open": "60474.36", "high": "61435.11", "low": "59450.45", "last": "59986.53"},
                            [[1796184000, 59751.9, 59909.85, 59787.76, 59902.05, 37.1],
                             [1796176800, 59530.42, 60054.19, 59645.24, 59723.33, 364.5],
                             [1796180400, 59450.45, 59895.28, 59723.58, 59787.76, 305.6]])
        check("coinbase fallback, oldest candle first", (cb[0], round(cb[1], 2), cb[2]),
              (59986.53, -0.81, [59723.33, 59787.76, 59902.05]))
        check("price formats", [fmt_price(p) for p in (60112, 9612455, 1668.6, 72.58, 0.08412, 0.00001234)],
              ["60,112", "9,612,455", "1,669", "72.58", "0.0841", "0.000012"])
        check("chart scaling", chart_ys([1, 2, 3]), [27, 14, 0])
        check("flat chart", chart_ys([5, 5]), [27, 27])
        a = _app()
        data = dict(fiat="usd", coins=m, src="COINGECKO")
        v = a.view(data, 1000.0, "", 1000.0)
        check("card", (v["sym"], v["price"], v["chg"], v["wait"], v["old"]), ("BTC", "60,112", -0.49, False, False))
        a.on_key("F10")
        check("previous wraps to the last coin and waits for its data",
              (a.s["coin"], a.view(data, 1000.0, "", 1000.0)["wait"]), (9, True))
        a.on_key("F9"); a.on_key("F9")
        check("next", COINS[a.s["coin"]][0], "ETH")
        a.on_key("F11")
        check("another currency waits for its own prices", (a.s["fiat"], a.view(data, 1000.0, "", 1000.0)["wait"]), ("eur", True))
        check("old data is flagged", _app().view(data, 1000.0, "", 1000.0 + 6 * POLL_S)["old"], True)
        for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "HTTPError", 0.0)), ("", _app(coin=5).view(data, 1.0, "", 1.0))]:
            render(sn)
        print("crypto sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_market():
    APP = "market"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    SYMBOLS = [("S&P 500", "^GSPC"), ("NASDAQ", "^IXIC"), ("DOW", "^DJI"), ("NIKKEI", "^N225"), ("FTSE 100", "^FTSE"),
               ("DAX", "^GDAXI"), ("HANG SENG", "^HSI"), ("AAPL", "AAPL"), ("MSFT", "MSFT"), ("NVDA", "NVDA"),
               ("GOOGL", "GOOGL"), ("AMZN", "AMZN"), ("META", "META"), ("TSLA", "TSLA"), ("GOLD", "GC=F"),
               ("OIL WTI", "CL=F"), ("EUR/USD", "EURUSD=X"), ("USD/JPY", "JPY=X")]
    ROWS = 6                                                     # instruments per list page
    SHOWN_S, CLOSED_S, OTHER_S, TICK_S = 60, 600, 900, 15        # refresh ages, and the pause between two requests

    def parse_chart(j, now):
        """Yahoo chart JSON -> dict(price, prev, chg, hist, closed, fx)."""
        r = j["chart"]["result"][0]
        m = r["meta"]
        price = float(m["regularMarketPrice"])
        prev = m.get("chartPreviousClose") or m.get("previousClose")
        hist = [float(c) for c in (r.get("indicators", {}).get("quote") or [{}])[0].get("close") or [] if c is not None]
        reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
        closed = bool(reg) and not (reg.get("start", 0) <= now < reg.get("end", 0))
        return dict(price=price, prev=float(prev) if prev else None, hist=hist, closed=closed,
                    chg=(price - float(prev)) / float(prev) * 100 if prev else None,
                    fx=m.get("instrumentType") == "CURRENCY")

    def fetch(symbol):
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=1d" % urllib.parse.quote(symbol)
        return parse_chart(http_json(url), time.time())

    def next_target(sel, ages, closed):
        """Which instrument to request now: the one on screen when it is due, else the stalest other one, else nothing."""
        if ages[sel] > (CLOSED_S if closed else SHOWN_S):
            return sel
        other = max((i for i in range(len(ages)) if i != sel), key=lambda i: ages[i])
        return other if ages[other] > OTHER_S else None

    class Feed:
        """Background thread: keeps one entry per instrument, asking politely (one request per tick, slower after errors)."""
        def __init__(self):
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.err, self.sel = {}, "", 0
            self.tried = {}                                        # instrument -> time of its last failed request
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
            self.wake.set()
        def _run(self):
            fails = 0
            while True:
                self.wake.clear()
                now = time.time()
                with self.lock:
                    sel = self.sel
                    ages = [0.0 if now - self.tried.get(i, 0) < 120 else             # just failed: leave it for 2 minutes
                            now - self.data[i]["at"] if i in self.data else 1e9 for i in range(len(SYMBOLS))]
                    closed = self.data.get(sel, {}).get("closed", False)
                t = next_target(sel, ages, closed)
                if t is not None:
                    try:
                        d = fetch(SYMBOLS[t][1])
                        with self.lock:
                            self.data[t] = dict(d, at=time.time()); self.err = ""
                        fails = 0
                    except Exception as e:
                        fails += 1
                        with self.lock:
                            self.err = type(e).__name__
                            self.tried[t] = time.time()
                self.wake.wait(min(600, TICK_S * (1 + fails * fails)))
        def get(self):
            with self.lock:
                return {i: dict(d) for i, d in self.data.items()}, self.err

    def fmt_price(p, fx=False):
        a = abs(p)
        if fx and a < 20: return "%.4f" % p
        if a >= 1000: return "{:,.0f}".format(p)
        return "%.2f" % p

    SP_H = 28
    def chart_ys(vals, level):
        """Pixel rows (0 = top) for the prices, and for `level` (the previous close) when it is inside the range."""
        if len(vals) < 2:
            return [], None
        lo, hi = min(vals + [level]) if level else min(vals), max(vals + [level]) if level else max(vals)
        span = (hi - lo) or 1.0
        f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / span)))
        return [f(v) for v in vals], (f(level) if level else None)

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"sel": 0, "board": False}
            self.s = load_settings(d) if persist else d
            self.s["sel"] %= len(SYMBOLS)
            self.feed = Feed()
            self.feed.sel = self.s["sel"]
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(SYMBOLS)
                self.feed.select(self.s["sel"])
            elif key == "F11":
                self.s["board"] = not self.s["board"]
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, err, now):
            sel = self.s["sel"]
            hint = time.monotonic() < self.hint_until
            if self.s["board"]:
                first = sel // ROWS * ROWS
                rows = []
                for i in range(first, min(first + ROWS, len(SYMBOLS))):
                    d = data.get(i)
                    rows.append((SYMBOLS[i][0], None if not d or d["chg"] is None else round(d["chg"], 2), i == sel))
                return dict(board=True, rows=rows, page=sel // ROWS + 1, pages=-(-len(SYMBOLS) // ROWS), hint=hint)
            d = data.get(sel)
            base = dict(board=False, name=SYMBOLS[sel][0], pos=sel + 1, err=err, hint=hint)
            if not d:
                return dict(base, wait=True)
            ys, level = chart_ys(d["hist"], d["prev"])
            return dict(base, wait=False, price=fmt_price(d["price"], d["fx"]), ys=ys, level=level, closed=d["closed"],
                        chg=None if d["chg"] is None else round(d["chg"], 2),
                        old=now - d["at"] > (3 * CLOSED_S if d["closed"] else 10 * SHOWN_S))
        def snapshot(self):
            data, err = self.feed.get()
            return self.view(data, err, time.time())

    def render(s):
        cv = Canvas()
        if s["board"]:
            for i, (name, chg, sel) in enumerate(s["rows"]):
                y = 2 + i * 12
                if sel:
                    cv.rect(X0, y - 1, X1 - X0 + 1, 10, DIM)
                draw_text(cv, name, L, y, 1, WHITE if sel else GRAY)
                if chg is None:
                    rtext(cv, "--", R, y, 1, DIM)
                else:
                    rtext(cv, "%+.2f%%" % chg, R, y, 1, GREEN if chg >= 0 else RED)
            ctext(cv, "F9/F10 MOVE F11 ONE" if s["hint"] else "%d/%d" % (s["page"], s["pages"]), 77, 1, GRAY if s["hint"] else DIM)
            return cv
        sc = 2 if text_width(s["name"], 2) <= R - L - 30 else 1
        draw_text(cv, s["name"], L, 3 if sc == 2 else 6, sc, CYAN)
        rtext(cv, "%d/%d" % (s["pos"], len(SYMBOLS)), R, 3, 1, DIM)
        if s["wait"]:
            ctext(cv, ("NO DATA: " + s["err"])[:19] if s["err"] else "LOADING", 34, 1, AMBER if s["err"] else GRAY)
            ctext(cv, "RETRYING" if s["err"] else "YAHOO FINANCE", 48, 1, DIM)
            ctext(cv, "F9/F10 NEXT F11 LIST", 76, 1, DIM)
            return cv
        psc = 3 if text_width(s["price"], 3) <= R - L else 2
        ctext(cv, s["price"], 21 if psc == 3 else 24, psc, WHITE)
        up = s["chg"] is None or s["chg"] >= 0
        col = GREEN if up else RED
        if s["chg"] is not None:
            draw_text(cv, ("▲" if up else "▼") + " %+.2f%%" % s["chg"], L, 45, 1, col)
        tag = "OLD" if s["old"] else "CLOSED" if s["closed"] else "TODAY"
        rtext(cv, tag, R, 45, 1, AMBER if s["old"] else GRAY)
        if s["hint"]:
            ctext(cv, "F9/F10 NEXT F11 LIST", 66, 1, GRAY)
            return cv
        ys, n = s["ys"], len(s["ys"])
        if n >= 2:                                                 # today's chart; the dotted line is the previous close
            if s["level"] is not None:
                for x in range(L, R + 1, 4):
                    cv.pset(x, 56 + s["level"], GRAY)
            for i in range(n - 1):
                x0 = L + (R - L) * i // (n - 1)
                x1 = L + (R - L) * (i + 1) // (n - 1)
                cv.line(x0, 56 + ys[i], x1, 56 + ys[i + 1], col)
        return cv

    # the shape of a real answer (trimmed), used by the previews and the checks
    def _sample(symbol, price, prev, closes, kind="EQUITY", start=100, end=200):
        return {"chart": {"result": [{"meta": {
            "currency": "USD", "symbol": symbol, "instrumentType": kind, "regularMarketPrice": price,
            "chartPreviousClose": prev, "previousClose": prev, "regularMarketTime": 150,
            "currentTradingPeriod": {"regular": {"timezone": "EST", "start": start, "end": end, "gmtoffset": -18000}}},
            "timestamp": list(range(len(closes))), "indicators": {"quote": [{"close": closes}]}}], "error": None}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        up = [7340 + 2.6 * i + 9 * ((i * 5) % 7 - 3) for i in range(26)]
        down = [354 - 0.11 * i + 0.5 * ((i * 3) % 5 - 2) for i in range(27)]
        data = {0: dict(parse_chart(_sample("^GSPC", 7404.2, 7344.73, up, "INDEX"), 150), at=1000.0),
                7: dict(parse_chart(_sample("AAPL", 351.19, 354.0, down + [None]), 250), at=1000.0)}
        for i, chg in ((1, 1.12), (2, 0.35), (3, -0.64), (4, 0.08), (5, -1.31)):
            data[i] = dict(price=1.0, prev=1.0, chg=chg, hist=[], closed=False, fx=False, at=1000.0)
        one = _app().view(data, "", 1000.0)
        two = _app(sel=7).view(data, "", 1000.0)
        three = _app(sel=2, board=True).view(data, "", 1000.0)
        return [("1_index.png", one), ("2_stock_closed.png", two), ("3_list.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse_chart(_sample("AAPL", 351.19, 354.0, [350.7, None, 350.4, 351.19]), 150)
        check("quote", (d["price"], d["prev"], round(d["chg"], 3), d["hist"], d["closed"], d["fx"]),
              (351.19, 354.0, -0.794, [350.7, 350.4, 351.19], False, False))
        check("market closed outside the session", parse_chart(_sample("AAPL", 1, 1, [1, 1]), 250)["closed"], True)
        fxd = parse_chart(_sample("EURUSD=X", 1.0862, 1.086, [1.0861, 1.0862], "CURRENCY"), 150)
        check("currency pair", (fxd["fx"], fmt_price(fxd["price"], fxd["fx"])), (True, "1.0862"))
        check("price formats", [fmt_price(7404.2), fmt_price(351.19), fmt_price(159.87, True), fmt_price(52871.4)],
              ["7,404", "351.19", "159.87", "52,871"])
        try:
            parse_chart({"chart": {"result": None, "error": {"code": "Not Found"}}}, 0); check("bad answer raises", False, True)
        except (TypeError, KeyError, IndexError):
            pass
        n = len(SYMBOLS)
        check("on-screen instrument first", next_target(3, [1e9] * n, False), 3)
        ages = [10.0] * n; ages[5] = 1e9
        check("then the stalest other one", next_target(3, ages, False), 5)
        check("nothing to do when all are fresh", next_target(3, [10.0] * n, False), None)
        ages = [10.0] * n; ages[3] = 61.0
        check("on-screen one after a minute", next_target(3, ages, False), 3)
        check("closed market waits ten minutes", next_target(3, ages, True), None)
        check("chart rows with the previous close", chart_ys([2.0, 3.0], 1.0), ([14, 0], 27))
        a = _app()
        data = {0: dict(d, at=1000.0)}
        v = a.view(data, "", 1000.0)
        check("card", (v["name"], v["price"], v["chg"], v["closed"], v["old"], v["wait"]),
              ("S&P 500", "351.19", -0.79, False, False, False))
        a.on_key("F10")
        check("previous wraps and waits", (a.s["sel"], a.view(data, "", 1000.0)["wait"], a.feed.sel), (n - 1, True, n - 1))
        a.on_key("F9"); a.on_key("F11")
        b = a.view(data, "", 1000.0)
        check("list", (b["board"], len(b["rows"]), b["rows"][0], b["rows"][1][1], b["pages"]),
              (True, 6, ("S&P 500", -0.79, True), None, 3))
        check("old quote is flagged", _app().view(data, "", 1000.0 + 11 * SHOWN_S)["old"], True)
        for _, sn in previews() + [("", v), ("", b), ("", _app(sel=6).view({}, "HTTPError", 0.0))]:
            render(sn)
        print("market sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_fx():
    APP = "fx"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    BASES = ("USD", "EUR", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF")
    QUOTES = ("EUR", "USD", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF", "HKD", "SGD", "KRW", "INR", "MXN", "BRL", "SEK", "NZD")
    ROWS, POLL_S, DAYS_BACK = 5, 3600, 40
    MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    def parse_series(j):
        """Frankfurter time series -> (last date, {quote: rate}, {quote: change in % or None}, {quote: [rates by day]})."""
        rates = j["rates"]
        dates = sorted(rates)
        if not dates:
            raise ValueError("no rates")
        last, prev = rates[dates[-1]], rates[dates[-2]] if len(dates) > 1 else {}
        latest = {q: float(v) for q, v in last.items()}
        chg = {q: ((latest[q] - prev[q]) / prev[q] * 100 if prev.get(q) else None) for q in latest}
        hist = {q: [float(rates[d][q]) for d in dates if q in rates[d]] for q in latest}
        return dates[-1], latest, chg, hist

    def parse_latest(j):
        """open.er-api.com latest rates -> the same shape, without change or history."""
        if j.get("result") != "success":
            raise ValueError("no rates")
        date = datetime.datetime.fromtimestamp(j["time_last_update_unix"], datetime.timezone.utc).strftime("%Y-%m-%d")
        latest = {q: float(v) for q, v in j["rates"].items()}
        return date, latest, {q: None for q in latest}, {q: [] for q in latest}

    def fmt_rate(v):
        if v >= 1000: return "{:,.0f}".format(v)
        if v >= 100: return "%.2f" % v
        if v >= 10: return "%.3f" % v
        if v >= 0.1: return "%.4f" % v
        return "%.6f" % v                                         # e.g. one yen in euros

    SP_H = 28
    def chart_ys(vals):
        if len(vals) < 2:
            return []
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

    class App:
        def __init__(self, persist=True, today=datetime.date.today):
            self.persist, self.today = persist, today
            d = {"base": "USD", "page": 0, "chart": -1}
            self.s = load_settings(d) if persist else d
            if self.s["base"] not in BASES: self.s["base"] = "USD"
            self.s["page"] %= self.pages()
            self.s["chart"] = max(-1, min(ROWS - 1, self.s["chart"]))
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def quotes(self):
            return [q for q in QUOTES if q != self.s["base"]]
        def pages(self):
            return -(-len(self.quotes()) // ROWS)
        def _fetch(self):
            base = self.s["base"]
            try:
                start = (self.today() - datetime.timedelta(days=DAYS_BACK)).isoformat()
                out, src = parse_series(http_json("https://api.frankfurter.dev/v1/%s..?base=%s" % (start, base))), "ECB"
            except Exception:
                out, src = parse_latest(http_json("https://open.er-api.com/v6/latest/" + base)), "ER-API"
            return dict(base=base, date=out[0], latest=out[1], chg=out[2], hist=out[3], src=src)
        def on_key(self, key):
            if key == "F9":
                self.s["base"] = BASES[(BASES.index(self.s["base"]) + 1) % len(BASES)]
                self.poller.poke()
            elif key == "F10":
                self.s["page"], self.s["chart"] = (self.s["page"] + 1) % self.pages(), -1
            elif key == "F11":
                self.s["chart"] = self.s["chart"] + 1 if self.s["chart"] < ROWS - 1 else -1
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, at, err, now):
            base = dict(base=self.s["base"], err=err, hint=time.monotonic() < self.hint_until)
            if not data or data["base"] != self.s["base"]:
                return dict(base, wait=True)
            qs = self.quotes()[self.s["page"] * ROWS:(self.s["page"] + 1) * ROWS]
            y, m, d = data["date"].split("-")
            common = dict(base, wait=False, date="%s %s" % (d, MON[int(m) - 1]), src=data["src"], old=now - at > 3 * POLL_S)
            c = self.s["chart"]
            if 0 <= c < len(qs) and qs[c] in data["latest"]:
                q, ch = qs[c], data["chg"].get(qs[c])
                return dict(common, chart=True, pair="%s/%s" % (self.s["base"], q), rate=fmt_rate(data["latest"][q]),
                            chg=None if ch is None else round(ch, 2), ys=chart_ys(data["hist"].get(q, [])),
                            days=len(data["hist"].get(q, [])))
            rows = []
            for q in qs:
                v, ch = data["latest"].get(q), data["chg"].get(q)
                rows.append((q, "--" if v is None else fmt_rate(v), None if ch is None else round(ch, 2)))
            return dict(common, chart=False, rows=rows, page=self.s["page"] + 1, pages=self.pages())
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    def render(s):
        cv = Canvas()
        if s["wait"]:
            draw_text(cv, "1 %s =" % s["base"], L, 2, 1, AMBER)
            ctext(cv, ("NO DATA: " + s["err"])[:19] if s["err"] else "LOADING", 34, 1, AMBER if s["err"] else GRAY)
            ctext(cv, "RETRYING" if s["err"] else "ECB RATES", 48, 1, DIM)
            ctext(cv, "F9 BASE F10 PAGE", 76, 1, DIM)
            return cv
        if s["chart"]:
            draw_text(cv, s["pair"], L, 3, 2, CYAN)
            sc = 3 if text_width(s["rate"], 3) <= R - L else 2
            ctext(cv, s["rate"], 22 if sc == 3 else 25, sc, WHITE)
            up = s["chg"] is None or s["chg"] >= 0
            col = GREEN if up else RED
            if s["chg"] is not None:
                draw_text(cv, ("▲" if up else "▼") + " %+.2f%%" % s["chg"], L, 46, 1, col)
            rtext(cv, "OLD" if s["old"] else s["date"], R, 46, 1, AMBER if s["old"] else GRAY)
            if s["hint"]:
                ctext(cv, "F11 NEXT PAIR", 66, 1, GRAY)
                return cv
            if s["days"] >= 2:
                ys, n = s["ys"], len(s["ys"])
                for i in range(n - 1):
                    cv.line(L + (R - L) * i // (n - 1), 57 + ys[i], L + (R - L) * (i + 1) // (n - 1), 57 + ys[i + 1], col)
            else:
                ctext(cv, "NO HISTORY", 66, 1, DIM)
            return cv
        draw_text(cv, "1 %s =" % s["base"], L, 2, 1, AMBER)
        rtext(cv, "OLD" if s["old"] else s["date"], R, 2, 1, AMBER if s["old"] else GRAY)
        cv.rect(X0, 11, X1 - X0 + 1, 1, DIM)
        for i, (q, rate, chg) in enumerate(s["rows"]):
            y = 15 + i * 12
            draw_text(cv, q, L, y, 1, CYAN)
            rtext(cv, rate, L + 68, y, 1, WHITE)
            if chg is not None:
                rtext(cv, "%+.2f" % chg, R, y, 1, GREEN if chg >= 0 else RED)
        if s["hint"]:
            ctext(cv, "F9 BASE F10 PG F11", 77, 1, GRAY)
        else:
            draw_text(cv, s["src"] + " %CHG" if s["src"] == "ECB" else s["src"], L, 77, 1, DIM)
            rtext(cv, "%d/%d" % (s["page"], s["pages"]), R, 77, 1, DIM)
        return cv

    # the shape of real answers (trimmed), used by the previews and the checks
    def _series(base="USD"):
        days = ["2026-11-%02d" % d for d in (3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27, 30)]
        days.append("2026-12-01")
        seed = {"EUR": 0.9168, "GBP": 0.76596, "JPY": 159.87, "CNY": 6.6646, "AUD": 1.5039, "CAD": 1.4257, "CHF": 0.84285,
                "HKD": 7.8377, "SGD": 1.2914, "KRW": 1327.45, "INR": 92.5, "MXN": 19.5819, "BRL": 5.5566, "SEK": 10.265,
                "NZD": 1.8371}
        rates = {}
        for i, d in enumerate(days):
            k = len(days) - 1 - i
            rates[d] = {q: round(v * (1 + 0.0011 * k * (1 if j % 2 else -1) + 0.002 * ((k * (j + 3)) % 5 - 2) * (k > 0)), 5)
                        for j, (q, v) in enumerate(seed.items())}
        return {"amount": 1.0, "base": base, "start_date": days[0], "end_date": days[-1], "rates": rates}

    def _data(j):
        d = parse_series(j)
        return dict(base=j["base"], date=d[0], latest=d[1], chg=d[2], hist=d[3], src="ECB")

    def _app(**kw):
        a = App(persist=False, today=lambda: datetime.date(2026, 12, 2))
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = _data(_series())
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(chart=2).view(data, 1000.0, "", 1000.0)
        three = _app(page=1).view(data, 1000.0, "", 1000.0)
        return [("1_board.png", one), ("2_pair.png", two), ("3_page2.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        j = {"base": "USD", "rates": {"2026-11-30": {"EUR": 0.92, "JPY": 160.0},
                                      "2026-12-01": {"EUR": 0.9292, "JPY": 158.4, "ISK": 125.79},
                                      "2026-11-27": {"EUR": 0.90, "JPY": 161.0}}}
        date, latest, chg, hist = parse_series(j)
        check("latest day wins whatever the order", (date, latest["EUR"], latest["JPY"]), ("2026-12-01", 0.9292, 158.4))
        check("change against the previous day", (round(chg["EUR"], 2), round(chg["JPY"], 2), chg["ISK"]), (1.0, -1.0, None))
        check("history is oldest first", (hist["EUR"], hist["ISK"]), ([0.90, 0.92, 0.9292], [125.79]))
        d2 = parse_latest({"result": "success", "time_last_update_unix": 1796169752, "rates": {"EUR": 0.919351, "TWD": 32.903759}})
        check("fallback source", (d2[0], d2[1]["TWD"], d2[2]["EUR"], d2[3]["EUR"]), ("2026-12-02", 32.903759, None, []))
        try:
            parse_latest({"result": "error"}); check("a failed answer raises", False, True)
        except ValueError:
            pass
        check("rate formats", [fmt_rate(v) for v in (0.9168, 7.8377, 92.5, 159.87, 1327.45, 18361, 0.0057348)],
              ["0.9168", "7.8377", "92.500", "159.87", "1,327", "18,361", "0.005735"])
        a = _app()
        data = _data(_series())
        v = a.view(data, 1000.0, "", 1000.0)
        check("board", (v["chart"], [r[0] for r in v["rows"]], v["rows"][0][1], v["date"], v["pages"]),
              (False, ["EUR", "GBP", "JPY", "CNY", "AUD"], "0.9168", "01 DEC", 3))
        a.on_key("F10")
        check("second page", [r[0] for r in a.view(data, 1000.0, "", 1000.0)["rows"]], ["CAD", "CHF", "HKD", "SGD", "KRW"])
        a.on_key("F11"); a.on_key("F11")
        c = a.view(data, 1000.0, "", 1000.0)
        check("chart of the second pair on the page", (c["chart"], c["pair"], c["rate"], c["days"]), (True, "USD/CHF", "0.8428", 21))
        for _ in range(4): a.on_key("F11")
        check("after the last pair comes the board", (a.s["chart"], a.view(data, 1000.0, "", 1000.0)["chart"]), (-1, False))
        a.on_key("F9")
        w = a.view(data, 1000.0, "", 1000.0)
        check("another base waits for its own rates and never lists itself", (a.s["base"], w["wait"], "EUR" in a.quotes()),
              ("EUR", True, False))
        check("old rates are flagged", _app().view(data, 1000.0, "", 1000.0 + 4 * POLL_S)["old"], True)
        nohist = dict(data, hist={q: [] for q in data["hist"]}, chg={q: None for q in data["chg"]}, src="ER-API")
        for _, sn in previews() + [("", v), ("", c), ("", w), ("", _app(chart=0).view(nohist, 1.0, "", 1.0)),
                                   ("", _app().view(nohist, 1.0, "", 1.0)), ("", _app().view(None, 0.0, "URLError", 0.0))]:
            render(sn)
        print("fx sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

PAGE_META = [
    {'id': 'clock', 'name': {'zh': '世界時鐘', 'en': 'World Clock'}, 'group': 'time', 'default': True},
    {'id': 'calendar', 'name': {'zh': '月曆', 'en': 'Calendar'}, 'group': 'time', 'default': True},
    {'id': 'weathernow', 'name': {'zh': '即時天氣', 'en': 'Weather Now'}, 'group': 'weather', 'default': True},
    {'id': 'sysmon',
     'name': {'zh': '電腦狀態', 'en': 'PC Monitor'},
     'group': 'system',
     'default': True,
     'alert': {'zh': 'CPU 持續滿載十秒', 'en': 'CPU at 90 % or more for ten seconds', 'on': False}},
    {'id': 'timer',
     'name': {'zh': '碼錶計時器', 'en': 'Timer'},
     'group': 'time',
     'default': False,
     'alert': {'zh': '計時器時間到', 'en': 'The timer ends', 'on': True}},
    {'id': 'countdown',
     'name': {'zh': '倒數日', 'en': 'Countdown'},
     'group': 'time',
     'default': False,
     'alert': {'zh': '倒數日到期', 'en': 'A countdown reaches zero', 'on': True}},
    {'id': 'crypto', 'name': {'zh': '加密貨幣行情', 'en': 'Crypto Ticker'}, 'group': 'finance', 'default': False},
    {'id': 'market', 'name': {'zh': '全球股市看盤', 'en': 'Market Watch'}, 'group': 'finance', 'default': False},
    {'id': 'fx', 'name': {'zh': '匯率看板', 'en': 'FX Rates'}, 'group': 'finance', 'default': False},
]
PAGE_FUNCS = {
    "clock": _page_clock,
    "calendar": _page_calendar,
    "weathernow": _page_weathernow,
    "sysmon": _page_sysmon,
    "timer": _page_timer,
    "countdown": _page_countdown,
    "crypto": _page_crypto,
    "market": _page_market,
    "fx": _page_fx,
}

# ---------------------------------------------------------------- the app
KEYS = {0x75: "F6", 0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79, 0x7A)                    # the page on screen decides whether a held key repeats (see on_key)
VK = {name: vk for vk, name in KEYS.items()}
HOLD_S, TOAST_S, TICK_S = 30, 2.0, 1.0
PAGE_IDS = [m["id"] for m in PAGE_META]
META = {m["id"]: m for m in PAGE_META}
CONFIG = os.path.join(os.path.dirname(SAVE), "config.json")     # written by the store launcher

def page_store(pid):
    """load_settings / save_settings for one page: each page keeps its own file next to the carousel's."""
    path = os.path.join(os.path.dirname(SAVE), "azoth_%s_save.json" % pid)
    def load(defaults):
        out = dict(defaults)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            for k, v in defaults.items():
                if type(d.get(k)) is type(v):
                    out[k] = d[k]
        except (OSError, ValueError, AttributeError):
            pass
        return out
    def save(d):
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    return load, save

_spaces = {}
def page_ns(pid):
    """The namespace of a page (its App, render, KEYS ...), built the first time it is needed."""
    if pid not in _spaces:
        _spaces[pid] = PAGE_FUNCS[pid]()
    return _spaces[pid]

# ---- keys seen by the hook: when the keyboard was last used, and which presses are new (not auto-repeat)
last_key = [time.monotonic()]
fresh_q = queue.SimpleQueue()
watchers = []                                  # watch_key functions of running pages

def watch_key(vk):
    last_key[0] = time.monotonic()
    fresh_q.put(vk)
    for w in watchers:
        w(vk)

# ---- settings made on the store page
def hhmm(s):
    h, m = str(s).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(s)
    return h * 60 + m

def default_config():
    return {"v": 1, "mode": "auto", "secs": 10,
            "pages": [{"id": m["id"], "on": bool(m.get("default")), "secs": 0} for m in PAGE_META],
            "schedules": [],
            "alerts": {m["id"]: bool(m["alert"].get("on", True)) for m in PAGE_META if m.get("alert")},
            "idle": {"on": False, "mins": 5, "page": PAGE_IDS[0]}}

def clean_config(raw):
    """Whatever config.json held -> settings this app can rely on. Unknown pages are dropped; pages that an update
    added appear switched off; anything malformed falls back to its default."""
    c = default_config()
    if not isinstance(raw, dict):
        return c
    if raw.get("mode") in ("auto", "manual"):
        c["mode"] = raw["mode"]
    if type(raw.get("secs")) is int:
        c["secs"] = max(3, min(3600, raw["secs"]))
    pages, seen = [], set()
    for p in raw["pages"] if isinstance(raw.get("pages"), list) else []:
        if isinstance(p, dict) and p.get("id") in META and p["id"] not in seen:
            seen.add(p["id"])
            secs = p["secs"] if type(p.get("secs")) is int else 0
            pages.append({"id": p["id"], "on": bool(p.get("on")), "secs": max(0, min(3600, secs))})
    if any(p["on"] for p in pages):
        c["pages"] = pages + [{"id": i, "on": False, "secs": 0} for i in PAGE_IDS if i not in seen]
    for s in raw["schedules"] if isinstance(raw.get("schedules"), list) else []:
        try:
            days = sorted({d for d in s.get("days", range(7)) if type(d) is int and 0 <= d <= 6})
            ids = [i for i in s["pages"] if i in META]
            if days and ids and len(c["schedules"]) < 12:
                c["schedules"].append({"days": days, "from": hhmm(s["from"]), "to": hhmm(s["to"]), "pages": ids})
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    if isinstance(raw.get("alerts"), dict):
        c["alerts"] = {i: bool(raw["alerts"].get(i, on)) for i, on in c["alerts"].items()}
    idle = raw.get("idle")
    if isinstance(idle, dict) and idle.get("page") in META:
        mins = idle["mins"] if type(idle.get("mins")) is int else 5
        c["idle"] = {"on": bool(idle.get("on")), "mins": max(1, min(240, mins)), "page": idle["page"]}
    return c

def scheduled(cfg, wall):
    """The pages of the first time-of-day rule that covers `wall` (a datetime), or None. A rule whose end is not
    after its start runs past midnight and belongs to the day it starts on."""
    now, day = wall.hour * 60 + wall.minute, wall.weekday()
    for s in cfg["schedules"]:
        a, b = s["from"], s["to"]
        if a < b:
            hit = day in s["days"] and a <= now < b
        else:
            hit = (day in s["days"] and now >= a) or ((day - 1) % 7 in s["days"] and now < b)
        if hit:
            return s["pages"]
    return None

class Rotor:
    """Decides which page is on screen. Pure logic: every call is given the time and the facts it needs."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.cur, self.since = None, 0.0
        self.pinned, self.hold_until = False, 0.0
        self.dismissed = set()                 # pages whose present alert the user skipped
        self.why, self.back = "rotate", None   # why the page is shown (rotate / alert / idle) and where to return to
    def playlist(self, wall):
        return scheduled(self.cfg, wall) or [p["id"] for p in self.cfg["pages"] if p["on"]]
    def secs(self, pid):
        for p in self.cfg["pages"]:
            if p["id"] == pid and p["secs"]:
                return p["secs"]
        return self.cfg["secs"]
    def _show(self, pid, mono):
        self.cur, self.since = pid, mono
    def _resume(self, ids, mono):
        self.why = "rotate"
        self._show(self.back if self.back in ids else (ids[0] if ids else None), mono)
        self.back = None
    def step(self, d, mono, wall, ok):
        """F7 / F8: one page back or forward in the current list. Also skips an alert that is on screen."""
        ids = [p for p in self.playlist(wall) if ok(p)]
        if self.why == "alert":
            self.dismissed.add(self.cur)
        self.why, self.back = "rotate", None
        if ids:
            i = ids.index(self.cur) if self.cur in ids else (-1 if d > 0 else 0)
            self._show(ids[(i + d) % len(ids)], mono)
        self.hold_until = mono + HOLD_S
    def touch(self, mono):
        self.hold_until = mono + HOLD_S
    def update(self, mono, wall, alerting, idle_s, ok):
        """The page to show now. alerting: pages asking for attention; idle_s: seconds since the last key press;
        ok(page): whether a page can be shown."""
        ids = [p for p in self.playlist(wall) if ok(p)]
        self.dismissed &= set(alerting)
        if self.pinned and self.cur and ok(self.cur):
            return self.cur
        want = [p for p in PAGE_IDS if p in alerting and self.cfg["alerts"].get(p) and p not in self.dismissed and ok(p)]
        if want:
            if self.why != "alert":
                self.back = self.back if self.why == "idle" else self.cur
                self.why = "alert"
            if self.cur not in want:
                self._show(want[0], mono)
            return self.cur
        if self.why == "alert":
            self._resume(ids, mono)
        idle = self.cfg["idle"]
        if idle["on"] and idle_s >= idle["mins"] * 60 and ok(idle["page"]):
            if self.why != "idle":
                self.back, self.why = self.cur, "idle"
                self._show(idle["page"], mono)
            return self.cur
        if self.why == "idle":
            self._resume(ids, mono)
        if not ids:
            self.cur = None
        elif self.cur not in ids:
            self._show(ids[0], mono)
        elif mono >= self.hold_until and self.cfg["mode"] == "auto" and len(ids) > 1 \
                and mono - self.since >= self.secs(self.cur):
            self._show(ids[(ids.index(self.cur) + 1) % len(ids)], mono)
        return self.cur

class App:
    def __init__(self, persist=True, cfg=None, mono=time.monotonic, wall=datetime.datetime.now, idle=None):
        self.persist, self.mono, self.wall = persist, mono, wall
        self.idle = idle or (lambda: time.monotonic() - last_key[0])
        self.pages, self.broken, self.live = {}, {}, False
        self.cfg_mtime = None
        self.rotor = Rotor(clean_config(cfg) if cfg is not None else self._read_cfg())
        self.alerting, self.fresh = [], []
        self.toast_until, self.next_tick = 0.0, 0.0
    def start(self):
        self.live = True
    def stop(self):
        for p in list(self.pages.values()):
            try: p["app"].stop()
            except Exception: pass
    def _read_cfg(self):
        self.cfg_mtime = None
        if self.persist:
            try:
                self.cfg_mtime = os.stat(CONFIG).st_mtime
                with open(CONFIG, encoding="utf-8") as f:
                    return clean_config(json.load(f))
            except (OSError, ValueError):
                pass
        return default_config()
    def _reload_cfg(self):
        """Pick up settings saved from the store page while the app runs."""
        if not self.persist:
            return
        try: m = os.stat(CONFIG).st_mtime
        except OSError: m = None
        if m != self.cfg_mtime:
            self.rotor.cfg = self._read_cfg()
    def _fail(self, pid, e):
        self.broken[pid] = type(e).__name__
        self.pages.pop(pid, None)
    def page(self, pid):
        """The running page, created on first use. None when it cannot be used; the reason is kept in self.broken."""
        if pid in self.broken or pid not in META:
            return None
        try:
            p = self.pages.get(pid)
            if p is None:
                ns = page_ns(pid)
                p = self.pages[pid] = {"ns": ns, "app": ns["App"](persist=self.persist), "started": False, "snap": None}
            if self.live and not p["started"]:
                p["started"] = True
                p["app"].start()
                if p["ns"].get("watch_key"):
                    watchers.append(p["ns"]["watch_key"])
            return p
        except Exception as e:
            self._fail(pid, e)
            return None
    def usable(self, pid):
        return self.page(pid) is not None
    def wanted(self):
        """Pages that must be running: all that can come on screen, plus those whose alert is switched on."""
        c = self.rotor.cfg
        ids = {p["id"] for p in c["pages"] if p["on"]} | {i for s in c["schedules"] for i in s["pages"]}
        ids |= {i for i, on in c["alerts"].items() if on}
        if c["idle"]["on"]:
            ids.add(c["idle"]["page"])
        return ids
    def _tick(self):
        """Once a second: let every running page do its work, and collect the pages that ask for attention."""
        out = []
        for pid in PAGE_IDS:
            p = self.page(pid) if pid in self.wanted() else None
            if not p:
                continue
            try:
                p["snap"] = p["app"].snapshot()
                want = p["ns"].get("attention")
                if want and want(p["snap"]):
                    out.append(pid)
            except Exception as e:
                self._fail(pid, e)
        return out
    def on_key(self, key):
        now, vk = self.mono(), VK[key]
        while True:
            try: self.fresh.append(fresh_q.get_nowait())
            except queue.Empty: break
        fresh = vk in self.fresh                               # a new press, as opposed to auto-repeat
        if fresh:
            self.fresh.remove(vk)
        del self.fresh[:-16]
        if key in ("F6", "F7", "F8"):
            if fresh:
                if key == "F6":
                    self.rotor.pinned = not self.rotor.pinned
                else:
                    self.rotor.step(-1 if key == "F7" else 1, now, self.wall(), self.usable)
                self.toast_until = now + TOAST_S
            return
        p = self.page(self.rotor.cur) if self.rotor.cur else None
        if p and vk in p["ns"].get("KEYS", {}) and (fresh or vk in p["ns"].get("REPEAT", ())):
            try:
                p["app"].on_key(p["ns"]["KEYS"][vk])
            except Exception as e:
                self._fail(self.rotor.cur, e)
            self.rotor.touch(now)
    def snapshot(self):
        now = self.mono()
        if now >= self.next_tick:
            self.next_tick = now + TICK_S
            self._reload_cfg()
            self.alerting = self._tick()
        cur = self.rotor.update(now, self.wall(), self.alerting, self.idle(), self.usable)
        p = self.page(cur) if cur else None
        if not p:
            return dict(page="", s=None, toast=None, err=", ".join(sorted(self.broken))[:19])
        try:
            s = p["app"].snapshot()
        except Exception as e:
            self._fail(cur, e)
            return dict(page="", s=None, toast=None, err=cur.upper() + " FAILED")
        toast = None
        if now < self.toast_until:
            ids = self.rotor.playlist(self.wall())
            pos = "%d/%d" % (ids.index(cur) + 1, len(ids)) if cur in ids else ""
            toast = (META[cur]["name"]["en"].upper(), pos, self.rotor.pinned)
        return dict(page=cur, s=s, toast=toast, err="")

def render(s):
    if not s["page"]:
        cv = Canvas()
        ctext(cv, "CAROUSEL", 14, 2, AMBER)
        ctext(cv, s["err"] or "NO PAGES", 40, 1, GRAY)
        ctext(cv, "CHOOSE PAGES ON THE", 58, 1, DIM)
        ctext(cv, "STORE PAGE", 68, 1, DIM)
        return cv
    try:
        cv = page_ns(s["page"])["render"](s["s"])
    except Exception as e:                                     # a page that cannot draw must not stop the others
        cv = Canvas()
        ctext(cv, s["page"].upper()[:19], 24, 1, AMBER)
        ctext(cv, type(e).__name__[:19], 40, 1, GRAY)
    if s["toast"]:                                             # after F6/F7/F8: which page this is
        name, pos, pinned = s["toast"]
        cv.rect(X0, 0, X1 - X0 + 1, 12, BLACK)
        cv.rect(X0, 11, X1 - X0 + 1, 1, DIM)
        tail = (pos + " PIN").strip() if pinned else pos
        draw_text(cv, name[:(R - L - text_width(tail, 1) - 4) // 6], L, 2, 1, AMBER)
        rtext(cv, tail, R, 2, 1, WHITE)
    return cv

def _first(pid, i=0):
    return page_ns(pid)["previews"]()[i][1]

def previews():
    """Three screens for the store, then one thumbnail per page for the settings on the store page."""
    out = [("1_clock.png", dict(page="clock", s=_first("clock"), toast=None, err="")),
           ("2_switch.png", dict(page="weathernow", s=_first("weathernow"), toast=("WEATHER NOW", "3/4", False), err="")),
           ("3_alert.png", dict(page="timer", s=_first("timer", 2), toast=None, err=""))]
    return out + [("page_%s.png" % pid, dict(page=pid, s=_first(pid), toast=None, err="")) for pid in PAGE_IDS]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # every page works inside the carousel: its own checks pass, it starts without arguments, it draws
    for pid in PAGE_IDS:
        ns, buf = page_ns(pid), io.StringIO()
        with contextlib.redirect_stdout(buf):
            good = ns["sim"]()
        check("page %s: its own checks" % pid, bool(good), True)
        if not good:
            print(buf.getvalue()[-600:])
        a = ns["App"](persist=False)
        s = a.snapshot()
        ns["render"](s)
        check("page %s: three previews" % pid, len(ns["previews"]()), 3)
        if ns.get("attention"):
            check("page %s: attention answers yes or no" % pid, ns["attention"](s) in (True, False), True)
        check("page %s: keys are function keys" % pid, [k for k in ns["KEYS"] if not 0x78 <= k <= 0x7A], [])
    # settings
    base = default_config()
    check("defaults", ([p["id"] for p in base["pages"] if p["on"]], base["mode"], base["secs"], base["idle"]["on"]),
          ([m["id"] for m in PAGE_META if m.get("default")], "auto", 10, False))
    check("garbage becomes the defaults", [clean_config(x) == base for x in (None, 7, [], {}, {"pages": "x", "mode": 3})],
          [True] * 5)
    c = clean_config({"mode": "manual", "secs": 1, "pages": [{"id": "timer", "on": True, "secs": 99999},
                      {"id": "nosuch", "on": True}, {"id": "timer", "on": False}, {"id": "clock", "on": 0}],
                      "schedules": [{"days": [0, 9, "x"], "from": "22:30", "to": "06:00", "pages": ["clock", "bogus"]},
                                    {"from": "25:00", "to": "06:00", "pages": ["clock"]}, {"pages": []}, "junk"],
                      "alerts": {"timer": False, "bogus": True}, "idle": {"on": 1, "mins": 0, "page": "calendar"}})
    check("cleaned pages", (c["mode"], c["secs"], c["pages"][:2], len(c["pages"])),
          ("manual", 3, [{"id": "timer", "on": True, "secs": 3600}, {"id": "clock", "on": False, "secs": 0}], len(PAGE_IDS)))
    check("cleaned rules", (c["schedules"], c["alerts"]["timer"], c["idle"]),
          ([{"days": [0], "from": 1350, "to": 360, "pages": ["clock"]}], False, {"on": True, "mins": 1, "page": "calendar"}))
    check("no page switched on keeps the default list", clean_config({"pages": [{"id": "clock", "on": False}]})["pages"],
          base["pages"])
    # time-of-day rules; 2026-12-07 is a Monday
    sc = {"schedules": [{"days": [0, 1, 2, 3, 4], "from": 540, "to": 1080, "pages": ["market"]},
                        {"days": [4], "from": 1320, "to": 120, "pages": ["clock"]}]}
    check("office hours", [scheduled(sc, D(2026, 12, 7, 9, 0)), scheduled(sc, D(2026, 12, 7, 8, 59)),
                           scheduled(sc, D(2026, 12, 7, 18, 0)), scheduled(sc, D(2026, 12, 12, 10, 0))],
          [["market"], None, None, None])
    check("past midnight belongs to the day it starts on",
          [scheduled(sc, D(2026, 12, 11, 22, 0)), scheduled(sc, D(2026, 12, 12, 1, 59)), scheduled(sc, D(2026, 12, 12, 2, 0)),
           scheduled(sc, D(2026, 12, 11, 1, 0))], [["clock"], ["clock"], None, None])
    # the rotation
    cfg = clean_config({"pages": [{"id": "clock", "on": True}, {"id": "timer", "on": True, "secs": 4},
                                  {"id": "sysmon", "on": True}, {"id": "calendar", "on": False}],
                        "alerts": {"timer": True, "sysmon": True, "countdown": True},
                        "idle": {"on": True, "mins": 2, "page": "calendar"}})
    r, yes, noon = Rotor(cfg), (lambda p: True), D(2026, 12, 7, 12, 0)
    def at(t, alerting=(), idle_s=0, ok_fn=yes, wall=noon):
        return r.update(float(t), wall, list(alerting), idle_s, ok_fn)
    check("starts on the first page", at(0), "clock")
    check("default seconds, then the page's own", [at(9.9), at(10), at(13.9), at(14), at(23.9), at(24)],
          ["clock", "timer", "timer", "sysmon", "sysmon", "clock"])
    check("an alert comes to the front", at(25, ["timer"]), "timer")
    check("and stays while it lasts", at(90, ["timer"]), "timer")
    check("then the rotation picks up where it was", (at(91), r.why), ("clock", "rotate"))
    at(92, ["sysmon", "timer"])
    first = next(p for p in PAGE_IDS if p in ("sysmon", "timer"))
    other = "timer" if first == "sysmon" else "sysmon"
    check("several alerts: the first in page order, and no flipping", (r.cur, at(93, ["sysmon", "timer"])), (first, first))
    r.step(1, 94.0, noon, yes)
    check("F8 skips that alert and shows the next one", (r.dismissed, at(94.5, ["sysmon", "timer"])), ({first}, other))
    r.step(1, 95.0, noon, yes)
    check("both skipped: back in the rotation, held for a while", (at(96, ["sysmon", "timer"]), at(124.9, ["sysmon", "timer"])),
          (r.cur, r.cur))
    at(126); at(127, ["timer"])
    check("a skipped alert may come again after it has ended", r.cur, "timer")
    at(128)
    r.hold_until = 0.0
    check("idle keyboard: the chosen page", (at(200, idle_s=119), at(201, idle_s=120), r.why), (r.back or "clock", "calendar", "idle"))
    check("an alert beats the idle page, and idle resumes after it", (at(202, ["timer"], idle_s=130), at(203, idle_s=131)),
          ("timer", "calendar"))
    back = r.back
    check("a key press ends idle", (at(204, idle_s=0), r.why), (back, "rotate"))
    r.pinned = True
    check("pinned: nothing moves it", [at(900), at(901, ["timer"]), at(902, idle_s=999)], [back] * 3)
    r.pinned = False
    r2 = Rotor(clean_config({"mode": "manual", "pages": [{"id": "clock", "on": True}, {"id": "fx", "on": True}]}))
    check("manual mode never advances by itself", [r2.update(0.0, noon, [], 0, yes), r2.update(9999.0, noon, [], 0, yes)],
          ["clock", "clock"])
    r2.step(-1, 10000.0, noon, yes)
    check("F7 wraps around", r2.cur, "fx")
    check("a page that cannot be used is left out", r2.update(10001.0, noon, [], 0, lambda p: p != "fx"), "clock")
    check("no usable page at all", r2.update(10002.0, noon, [], 0, lambda p: False), None)
    r3 = Rotor(clean_config({"pages": [{"id": "clock", "on": True}],
                             "schedules": [{"days": [0], "from": "09:00", "to": "18:00", "pages": ["market", "fx"]}]}))
    check("the time-of-day set replaces the list, then gives it back",
          [r3.update(0.0, noon, [], 0, yes), r3.update(10.0, noon, [], 0, yes), r3.update(11.0, D(2026, 12, 7, 18, 0), [], 0, yes)],
          ["market", "fx", "clock"])
    # the app: keys, isolation of a failing page
    t = [1000.0]
    a = App(persist=False, cfg={"pages": [{"id": "timer", "on": True}, {"id": "clock", "on": True}],
                                "alerts": {"timer": True}}, mono=lambda: t[0], wall=lambda: noon, idle=lambda: 0.0)
    def press(key, new=True):
        if new:
            fresh_q.put(VK[key])
        a.on_key(key)
    s = a.snapshot()
    check("first page", (s["page"], s["toast"]), ("timer", None))
    press("F9")
    check("F9 reaches the page on screen", a.pages["timer"]["app"].running, True)
    press("F10", new=False); press("F9", new=False)
    check("auto-repeat only for keys the page allows (the timer allows F10, not F9)",
          (len(a.pages["timer"]["app"].laps), a.pages["timer"]["app"].running), (1, True))
    t[0] += 20
    check("the page stays after a key press", a.snapshot()["page"], "timer")
    press("F8")
    s = a.snapshot()
    check("F8 next page, with its name shown", (s["page"], s["toast"]), ("clock", ("WORLD CLOCK", "2/2", False)))
    press("F8", new=False)
    check("holding F8 does not race through the pages", a.snapshot()["page"], "clock")
    press("F6")
    t[0] += 500
    check("F6 pins", (a.rotor.pinned, a.snapshot()["page"], a.snapshot()["toast"]), (True, "clock", None))
    press("F6")
    check("wanted pages include those with an alert switched on", a.wanted(),
          {"timer", "clock"} | {m["id"] for m in PAGE_META if m.get("alert", {}).get("on") and m["id"] != "timer"})
    a.pages["clock"]["app"].snapshot = lambda: 1 / 0
    t[0] += 500
    a.snapshot(); a.snapshot()
    check("a failing page is dropped and the rest goes on", (a.broken, a.snapshot()["page"]), ({"clock": "ZeroDivisionError"}, "timer"))
    a.pages["timer"]["app"].snapshot = lambda: 1 / 0
    t[0] += 5
    a.snapshot()
    check("nothing left to show", (a.snapshot()["page"], sorted(a.broken)), ("", ["clock", "timer"]))
    for _, sn in previews() + [("", s), ("", a.snapshot()), ("", dict(page="clock", s={"bad": 1}, toast=None, err=""))]:
        render(sn)
    print("carousel sim:", "ok" if ok else "FAILED")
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
