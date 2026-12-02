"""ROG AZOTH II countdown to a date.

Shows how many days, hours and minutes are left until a date you set (three slots: for example New Year, a
trip, a deadline). In the last day it switches to hours:minutes, in the last hour to minutes:seconds; when the
moment arrives it beeps and flashes, then shows how long ago it was.
Keys (only these are swallowed, normal typing is untouched; hold F10/F11 to change a value quickly):
  F9 step through: view -> label -> year -> month -> day -> hour -> minute -> view
  F10 / F11 in view: next / previous countdown; while setting: value up / down   F12 quit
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
APP = "countdown"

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
