"""ROG AZOTH II Pomodoro timer.

FOCUS 25 min -> SHORT break 5 min, every 4th focus -> LONG break 15 min. The next phase starts by itself
(beep + flashing screen). Real-time clock: the screen only refreshes ~1.8x/s, the timer itself is exact.
Keys (only these are swallowed, normal typing is untouched):
  F9 start/pause   F10 skip phase   F11 reset   F12 quit
Needs Windows + Python 3 (stdlib only) + screen in Custom Widget mode.
Options: --focus/--short/--long minutes, --preview DIR (PNG of each screen, no keyboard), --selftest N frames.
"""
import argparse, ctypes, ctypes.wintypes as wt, json, math, os, struct, subprocess, tempfile, threading, time, zlib

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
CX = (X0 + X1) // 2

# ---------------------------------------------------------------- timer logic
class Pomodoro:
    def __init__(self, focus=25, short=5, long=15, clock=time.monotonic):
        self.clock = clock
        self.mins = {"FOCUS": focus, "SHORT": short, "LONG": long}
        self.lock = threading.Lock()
        self.reset()
    def reset(self):
        self.phase, self.done, self.total_done = "FOCUS", 0, 0
        self.remaining = self.mins["FOCUS"] * 60.0
        self.running, self.t_last, self.flash_until = True, self.clock(), 0.0
        self.beep = 0
    def _advance(self, now):
        if self.phase == "FOCUS":
            self.done += 1; self.total_done += 1
            self.phase = "LONG" if self.done % 4 == 0 else "SHORT"
        else:
            if self.phase == "LONG":
                self.done = 0
            self.phase = "FOCUS"
        self.remaining = self.mins[self.phase] * 60.0
    def _tick(self, now):
        if self.running:
            self.remaining -= now - self.t_last
            while self.remaining <= 0:
                over = -self.remaining
                self._advance(now)
                self.remaining -= over
                self.flash_until = now + 4.0
                self.beep += 1
        self.t_last = now
    def toggle(self):
        with self.lock:
            self._tick(self.clock()); self.running = not self.running
    def skip(self):
        with self.lock:
            now = self.clock(); self._tick(now)
            if self.phase == "FOCUS":
                self.done -= 0              # a skipped focus does not count as a finished tomato
                self.phase = "SHORT"
            else:
                if self.phase == "LONG":
                    self.done = 0
                self.phase = "FOCUS"
            self.remaining = self.mins[self.phase] * 60.0
    def hard_reset(self):
        with self.lock:
            self.reset()
    def take_beep(self):
        with self.lock:
            n, self.beep = self.beep, 0
            return n
    def snapshot(self):
        with self.lock:
            now = self.clock(); self._tick(now)
            return dict(phase=self.phase, secs=max(0, int(math.ceil(self.remaining))),
                        total=int(self.mins[self.phase] * 60), running=self.running, done=self.done,
                        total_done=self.total_done,
                        flash=(now < self.flash_until) and int(now * 2) % 2 == 0)

# ---------------------------------------------------------------- input (low-level keyboard hook)
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
quit_flag = threading.Event()

def start_keyboard_hook(pomo):
    class KBD(ctypes.Structure):
        _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE
    held = set()
    ACTIONS = {0x78: pomo.toggle, 0x79: pomo.skip, 0x7A: pomo.hard_reset, 0x7B: quit_flag.set}  # F9..F12

    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            if not (k.flags & 0x10) and k.vkCode in ACTIONS:
                if wparam in (0x100, 0x104):
                    if k.vkCode not in held:
                        held.add(k.vkCode); ACTIONS[k.vkCode]()
                elif wparam in (0x101, 0x105):
                    held.discard(k.vkCode)
                return 1
        return user32.CallNextHookEx(None, n, wparam, lparam)
    cb = HOOKPROC(proc)

    def run():
        hook = user32.SetWindowsHookExW(13, cb, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            print("SetWindowsHookEx failed"); quit_flag.set(); return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
    threading.Thread(target=run, daemon=True).start()

def beeper(pomo):
    try:
        import winsound
    except ImportError:
        return
    def run():
        while not quit_flag.is_set():
            if pomo.take_beep():
                for f in (880, 1175, 1568):
                    winsound.Beep(f, 180)
            time.sleep(0.2)
    threading.Thread(target=run, daemon=True).start()

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)
    def pset(self, x, y, c):
        if 0 <= x < W and 0 <= y < H:
            i = (y * W + x) * 3
            self.px[i], self.px[i + 1], self.px[i + 2] = c[2], c[1], c[0]
    def rect(self, x, y, w, h, c):
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                self.pset(xx, yy, c)
    def disc(self, cx, cy, r, c):
        for yy in range(cy - r, cy + r + 1):
            for xx in range(cx - r, cx + r + 1):
                if (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r + r:
                    self.pset(xx, yy, c)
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
FONT["#"] = "01010111110101011111010100000000000"[:35].ljust(35, "0")
DIG = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
       "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111"}

def text_width(s, sc):
    return len(s) * 6 * sc - sc if s else 0
def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        bits = FONT.get(ch)
        if ch in DIG:
            draw_digit(cv, ch, x + sc, y + sc, sc, color)
        elif bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc
def draw_digit(cv, d, x, y, sc, c):
    for i, b in enumerate(DIG[d]):
        if b == "1":
            cv.rect(x + (i % 3) * sc, y + (i // 3) * sc, sc, sc, c)

WHITE, GRAY, DIM, BLACK = (255, 255, 255), (110, 110, 110), (45, 45, 45), (0, 0, 0)
THEME = {"FOCUS": ((255, 95, 75), "FOCUS"), "SHORT": ((90, 235, 130), "BREAK"), "LONG": ((90, 210, 255), "LONG BREAK")}

def tomato(cv, cx, cy, filled, col):
    if filled:
        cv.disc(cx, cy + 1, 4, col)
        cv.rect(cx - 1, cy - 4, 3, 2, (60, 200, 80))
        cv.pset(cx - 2, cy - 3, (60, 200, 80)); cv.pset(cx + 2, cy - 3, (60, 200, 80))
    else:
        for yy in range(cy - 3, cy + 6):
            for xx in range(cx - 4, cx + 5):
                d = (xx - cx) ** 2 + (yy - cy - 1) ** 2
                if 12 <= d <= 22:
                    cv.pset(xx, yy, DIM if True else col)

def render(s):
    cv = Canvas()
    col, label = THEME[s["phase"]]
    if s["flash"]:
        cv.rect(X0, 0, X1 - X0 + 1, H, col)
        fg = BLACK
    else:
        fg = col
    sub = BLACK if s["flash"] else GRAY
    # header
    draw_text(cv, label, X0 + 2, 3, 2, fg)
    n = str(s["total_done"] + (1 if s["phase"] == "FOCUS" else 0))
    nx = X1 - 2 - (len(n) * 4 - 1) * 2
    for ch in n:
        draw_digit(cv, ch, nx, 4, 2, sub); nx += 8
    # time MM:SS, 3x5 digits at scale 4
    m, sec = divmod(s["secs"], 60)
    digits = "%02d%02d" % (min(m, 99), sec)
    sc = 4
    wid = 4 * (3 * sc) + 3 * sc + (sc + 5)         # four digits (12 px + 4 gap) incl colon room
    x = CX - (4 * 12 + 3 * 4 + 10) // 2
    for i, d in enumerate(digits):
        draw_digit(cv, d, x, 22, sc, WHITE if not s["flash"] else BLACK)
        x += 16
        if i == 1:
            cv.rect(x - 2, 28, 4, 4, fg); cv.rect(x - 2, 36, 4, 4, fg)
            x += 6
    # progress bar
    f = 1.0 - (s["secs"] / s["total"]) if s["total"] else 0
    cv.rect(X0 + 2, 50, X1 - X0 - 3, 5, BLACK if s["flash"] else DIM)
    cv.rect(X0 + 2, 50, int((X1 - X0 - 3) * max(0.0, min(1.0, f))), 5, fg if not s["flash"] else WHITE)
    # tomatoes (4 per cycle)
    filled = s["done"] if s["done"] else (4 if s["phase"] == "LONG" else 0)
    for i in range(4):
        tomato(cv, CX - 27 + i * 18, 65, i < filled, (255, 70, 55))
    # footer
    draw_text(cv, "PAUSED" if not s["running"] else "F9 PAUSE", CX - text_width("PAUSED" if not s["running"] else "F9 PAUSE", 1) // 2, 78, 1,
              (255, 220, 60) if not s["running"] else sub)
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-pomodoro", "version": "1"}}})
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

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--focus", type=float, default=25); ap.add_argument("--short", type=float, default=5)
    ap.add_argument("--long", type=float, default=15)
    ap.add_argument("--preview", help="write PNGs of sample screens to this folder and exit")
    ap.add_argument("--selftest", type=int, default=0, help="N frames on the hardware, no keyboard hook")
    ap.add_argument("--sim", action="store_true", help="headless logic test with a fake clock")
    a = ap.parse_args()
    if a.sim:
        clk = FakeClock(); p = Pomodoro(25, 5, 15, clk); seq = []
        for _ in range(25 * 4 * 2 + 5 * 3 + 15 + 10):
            clk.t += 60; s = p.snapshot()
            if not seq or seq[-1] != s["phase"]: seq.append(s["phase"])
        print(" ".join(seq)); return
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        clk = FakeClock(); p = Pomodoro(a.focus, a.short, a.long, clk)
        render(p.snapshot()).save_png(os.path.join(a.preview, "1_start.png"))
        clk.t += 600; render(p.snapshot()).save_png(os.path.join(a.preview, "2_mid.png"))
        p.toggle(); render(p.snapshot()).save_png(os.path.join(a.preview, "3_paused.png")); p.toggle()
        clk.t += a.focus * 60 - 600 + 0.1; render(p.snapshot()).save_png(os.path.join(a.preview, "4_break_flash.png"))
        clk.t += 10; render(p.snapshot()).save_png(os.path.join(a.preview, "5_break.png"))
        p.done = 3; p.phase = "FOCUS"; p.remaining = 61; render(p.snapshot()).save_png(os.path.join(a.preview, "6_third.png"))
        p.done = 4; p.phase = "LONG"; p.remaining = 14 * 60 + 5; render(p.snapshot()).save_png(os.path.join(a.preview, "7_long.png"))
        return
    pomo = Pomodoro(a.focus, a.short, a.long)
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_pomo_"), "frame.bmp")
    link = Link()
    beeper(pomo)
    if not a.selftest:
        start_keyboard_hook(pomo)
        print("Running. F9 start/pause, F10 skip, F11 reset, F12 quit.")
    last, frames = None, 0
    try:
        while not quit_flag.is_set():
            s = pomo.snapshot()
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
                time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
