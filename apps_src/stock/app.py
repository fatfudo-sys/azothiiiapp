"""ROG AZOTH II stock ticker -- ASUS (2357) real-time price, best bid / ask and K-line chart.
Taiwan colors: red = up, green = down.

 * Price, previous close, volume and best bid (BID = buy price) / ask (ASK = sell price) come from the
   TWSE public real-time feed (mis.twse.com.tw), polled every 5 s.
 * The K-line (candlestick) chart is 15-minute candles from Yahoo Finance, refreshed every 60 s; its
   newest candle follows the live TWSE price.
Only the ticker symbol is sent. Needs Windows + Python 3 (stdlib only), keyboard attached to this PC,
screen in Custom Widget mode. Quit with Ctrl+Alt+Q.
F12 switches between TAIEX (index), 0050 and ASUS 2357 (F12 is swallowed while the ticker runs).
Usage: python -I azoth_stock.py [--start 0|1|2]
Informational only -- not investment advice.
"""
import argparse, ctypes, urllib.parse, datetime, json, os, ssl, struct, subprocess, tempfile, threading, time, urllib.request

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
N_CANDLES = 29            # 4 px per candle -> 116 px
QUOTE_POLL_S, CANDLE_POLL_S = 5, 60
UA = {"User-Agent": "Mozilla/5.0"}

# ---------------------------------------------------------------- data
# label, TWSE code, market, Yahoo symbol, is_index
SYMS = [("TAIEX", "t00", "tse", "^TWII", True), ("0050", "0050", "tse", "0050.TW", False),
        ("ASUS 2357", "2357", "tse", "2357.TW", False)]
cur = {"i": 0}
switch = threading.Event()
data = {"ok": False, "price": 0.0, "prev": 0.0, "bid": None, "ask": None, "vol": 0, "time": "",
        "candles": [], "err": "", "ver": 0}
lock = threading.Lock()
_last_trade = {}

def _num(s):
    try:
        v = float(s)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None

def fetch_quote(code, market):
    code_key = code
    url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={market}_{code}.tw&json=1&delay=0"
    # TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under VERIFY_X509_STRICT.
    # Keep full chain + hostname verification, just drop that one strictness flag.
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10, context=ctx) as r:
        m = json.load(r)["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        _last_trade[code_key] = z          # '-' means no trade in this tick: keep the last one
    price = _last_trade.get(code_key) or _num(m.get("o")) or _num(m.get("y")) or 0.0
    first = lambda k: _num((m.get(k) or "").split("_")[0])
    return dict(price=price, prev=_num(m.get("y")) or price, bid=first("b"), ask=first("a"),
                vol=int(_num(m.get("v")) or 0), time=m.get("t", ""))

def fetch_candles(sym):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=15m&range=5d"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
        q = json.load(r)["chart"]["result"][0]["indicators"]["quote"][0]
    cs = [(o, h, l, c) for o, h, l, c in zip(q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]
    return cs[-N_CANDLES:]

def _publish(new, idx):
    with lock:
        if idx != cur["i"]:
            return                          # a slow fetch for a symbol we already switched away from
        if any(data.get(k) != v for k, v in new.items()):
            data.update(new); data["ver"] += 1

def quote_poller():
    while True:
        idx = cur["i"]; _, code, market, _, _ = SYMS[idx]
        try:
            _publish(dict(fetch_quote(code, market), ok=True, err=""), idx)
        except Exception as e:
            _publish(dict(err=type(e).__name__), idx)
        switch.wait(QUOTE_POLL_S)

def candle_poller():
    while True:
        idx = cur["i"]
        try:
            _publish(dict(candles=fetch_candles(SYMS[idx][3])), idx)
        except Exception as e:
            _publish(dict(err=type(e).__name__), idx)
        switch.wait(CANDLE_POLL_S)

def do_switch():
    with lock:
        cur["i"] = (cur["i"] + 1) % len(SYMS)
        data.update(ok=False, price=0.0, prev=0.0, bid=None, ask=None, vol=0, time="", candles=[], err="")
        data["ver"] += 1
    switch.set(); time.sleep(0.05); switch.clear()      # wake both pollers for an immediate refresh

# F12 hook (swallowed while the ticker runs)
def start_f12_hook():
    import ctypes.wintypes as wt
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
    held = [False]
    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            if k.vkCode == 0x7B and not (k.flags & 0x10):
                if wparam in (0x100, 0x104):
                    if not held[0]:
                        held[0] = True; threading.Thread(target=do_switch, daemon=True).start()
                elif wparam in (0x101, 0x105):
                    held[0] = False
                return 1
        return user32.CallNextHookEx(None, n, wparam, lparam)
    cb = HOOKPROC(proc)
    def run():
        if not user32.SetWindowsHookExW(13, cb, kernel32.GetModuleHandleW(None), 0):
            print("SetWindowsHookEx failed"); return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
    threading.Thread(target=run, daemon=True).start()

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)
    def rect(self, x, y, w, h, c):
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                i = (yy * W + xx) * 3
                self.px[i], self.px[i + 1], self.px[i + 2] = c[2], c[1], c[0]
    def save_bmp(self, path):
        rows = b"".join(bytes(self.px[(H - 1 - y) * W * 3:(H - y) * W * 3]) for y in range(H))
        hdr = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
        dib = struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
        with open(path + ".tmp", "wb") as f:
            f.write(hdr + dib + rows)
        os.replace(path + ".tmp", path)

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
FONT["+"] = "00000001000010011111001000010000000"
FONT["-"] = "00000000000000011111000000000000000"
FONT["."] = "00000000000000000000000000110001100"
FONT[":"] = "00000001000010000000000001000010000"
FONT["%"] = "11001110100001000100010000101110011"

def text_width(s, sc):
    return len(s) * 6 * sc - sc if s else 0
def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        bits = FONT.get(ch)
        if bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc

WHITE, GRAY, DIM = (255, 255, 255), (110, 110, 110), (50, 50, 50)
UP, DOWN, FLAT = (255, 70, 70), (70, 230, 110), (200, 200, 200)   # Taiwan: red up, green down

def render(d, idx):
    label, is_index = SYMS[idx][0], SYMS[idx][4]
    cv = Canvas()
    L, R = X0 + 2, X1 - 2
    draw_text(cv, label, L, 2, 1, GRAY)
    for k in range(len(SYMS)):                              # page dots (current one is bright)
        cv.rect(X0 + 62 + k * 5, 4, 3, 3, WHITE if k == idx else DIM)
    if not d["ok"]:
        draw_text(cv, "NO DATA", (X0 + X1) // 2 - text_width("NO DATA", 2) // 2, 36, 2, DIM)
        if d["err"]:
            draw_text(cv, d["err"][:18].upper(), L, 70, 1, GRAY)
        return cv
    draw_text(cv, d["time"][:5], R - text_width(d["time"][:5], 1), 2, 1, GRAY)
    price, prev = d["price"], d["prev"]
    chg = price - prev
    pct = chg / prev * 100 if prev else 0.0
    color = UP if chg > 0 else DOWN if chg < 0 else FLAT
    draw_text(cv, "%.1f" % price, L, 12, 2, color)
    sign = "+" if chg > 0 else ""
    draw_text(cv, "%s%.1f %s%.2f%%" % (sign, chg, sign, pct), L, 31, 1, color)
    # best ask (sell price) above best bid (buy price)
    bx = L + 66
    for row, (name, v, col) in enumerate(() if is_index else (("ASK", d["ask"], DOWN), ("BID", d["bid"], UP))):
        y = 12 + row * 10
        draw_text(cv, name, bx, y, 1, GRAY)
        draw_text(cv, "%.1f" % v if v else "-", bx + 22, y, 1, col)
    if not is_index:
        draw_text(cv, "V%d" % d["vol"], R - text_width("V%d" % d["vol"], 1), 31, 1, GRAY)
    # K-line
    cs = list(d["candles"])
    if cs:
        o, h, l, c = cs[-1]; cs[-1] = (o, max(h, price), min(l, price), price)   # newest candle follows live price
    top, bot = 45, 83
    if cs:
        hi, lo = max(c[1] for c in cs), min(c[2] for c in cs)
        span = (hi - lo) or 1.0
        def y(v): return bot - int(round((v - lo) / span * (bot - top)))
        if lo <= prev <= hi:
            for x in range(X0, X1 + 1, 4):
                cv.rect(x, y(prev), 2, 1, DIM)       # previous-close reference line
        x = X1 - len(cs) * 4 + 1
        for o, h, l, c in cs:
            col = UP if c >= o else DOWN
            cv.rect(x + 1, y(h), 1, max(1, y(l) - y(h) + 1), col)             # wick
            by0, by1 = sorted((y(o), y(c)))
            cv.rect(x, by0, 3, max(1, by1 - by0 + 1), col)                     # body
            x += 4
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-stock", "version": "2"}}})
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

def quit_pressed():
    g = ctypes.windll.user32.GetAsyncKeyState
    return bool(g(0x11) & 0x8000 and g(0x12) & 0x8000 and g(0x51) & 0x8000)   # Ctrl+Alt+Q

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1, help="0 TAIEX, 1 0050, 2 ASUS 2357")
    ap.add_argument("--preview", help="fetch the symbol given by --start once, save a BMP to this path and exit")
    a = ap.parse_args()
    cur["i"] = a.start % len(SYMS)
    if a.preview:
        _, code, market, ysym, _ = SYMS[cur["i"]]
        d = dict(data, ok=True, candles=fetch_candles(ysym), **fetch_quote(code, market))
        render(d, cur["i"]).save_bmp(a.preview)
        print({k: v for k, v in d.items() if k != "candles"}, len(d["candles"])); return
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_stock_"), "frame.bmp")
    link = Link()
    for fn in (quote_poller, candle_poller):
        threading.Thread(target=fn, daemon=True).start()
    start_f12_hook()
    print("Running. F12 switches TAIEX / 0050 / ASUS 2357. Quit with Ctrl+Alt+Q.")
    shown = -1
    try:
        while not quit_pressed():
            with lock:
                snap, idx = dict(data), cur["i"]
            if snap["ver"] == shown:
                time.sleep(0.05); continue
            shown = snap["ver"]
            render(snap, idx).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); shown = -1; time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
