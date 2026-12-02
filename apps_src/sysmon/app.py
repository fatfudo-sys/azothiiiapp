"""ROG AZOTH II PC monitor.

Overview: CPU load, memory in use and how full the system drive is as bars with percentages, uptime, battery
(laptops) and a one-minute CPU history. A second page shows the CPU load in big digits with a larger history.
Keys (only these are swallowed, normal typing is untouched):
  F9 overview / big CPU page   F12 quit
The numbers come straight from Windows (kernel32); nothing is installed and nothing leaves this PC.
There are no temperatures or fan speeds: Windows does not offer those without extra drivers.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, collections, json, os, queue, shutil, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "sysmon"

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
