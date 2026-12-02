"""ROG AZOTH II Weather Now -- current weather where you are, anywhere in the world.

NOW page: temperature, weather icon, feels-like and humidity, then the next 12 hours in six columns (hour, icon,
temperature, chance of rain). WEEK page: seven days with high / low and chance of rain.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F9 NOW / WEEK   F10 Celsius / Fahrenheit   F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 15 minutes.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request, zlib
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
APP = "weathernow"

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

# ---------------------------------------------------------------- the app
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
