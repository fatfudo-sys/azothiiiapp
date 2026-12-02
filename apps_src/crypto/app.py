"""ROG AZOTH II crypto ticker.

One coin at a time: price, change over the last 24 hours and a 24-hour chart, for ten major coins
in US dollars, euros, pounds or yen. Prices refresh every two minutes.
Keys (only these are swallowed, normal typing is untouched):
  F9 next coin   F10 previous coin   F11 next currency (USD / EUR / GBP / JPY)   F12 quit
Data provided by CoinGecko (free public API, no key). If CoinGecko cannot be reached, the coin on screen is
read from Coinbase Exchange instead (US dollars only). Not investment advice; prices can be delayed.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, os, queue, struct, subprocess, sys, tempfile, threading, time, urllib.request, zlib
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
APP = "crypto"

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
