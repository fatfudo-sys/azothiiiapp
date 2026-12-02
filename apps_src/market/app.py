"""ROG AZOTH II market watch -- world indices, big stocks, gold, oil and two currency pairs.

One instrument at a time: price, change since the previous close and today's chart, with CLOSED shown when its
market is shut. A second view lists six instruments with their change.
Keys (only these are swallowed, normal typing is untouched):
  F9 next   F10 previous   F11 single view / list   F12 quit
Data: Yahoo Finance chart data, an unofficial source without any guarantee: it can be delayed and may stop
working. The instrument on screen refreshes every minute; the others take turns in the background.
Not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, os, queue, struct, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request, zlib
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
APP = "market"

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
