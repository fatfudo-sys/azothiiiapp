"""ROG AZOTH II exchange rates.

A board of what one unit of your base currency buys in five others, with the change since the previous
working day; three pages cover fifteen currencies. Any pair can be opened as a chart of the last weeks.
Keys (only these are swallowed, normal typing is untouched):
  F9 next base currency   F10 next page   F11 chart of the next pair on the page, then back to the board   F12 quit
Rates: European Central Bank reference rates via frankfurter.dev (free, no key), published once per working
day around 16:00 CET, so this is not a live trading feed. If that source cannot be reached, the latest rates
come from open.er-api.com (Rates By Exchange Rate API) without history.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, os, queue, struct, subprocess, sys, tempfile, threading, time, urllib.request, zlib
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
APP = "fx"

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
