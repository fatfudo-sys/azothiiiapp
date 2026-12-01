"""ROG AZOTH II key display -- shows the keys you press on the keyboard's own screen.

Big line  : the keys currently held (e.g. CTRL+C); when nothing is held, the LAST combo stays up
            (dimmed), because the screen refreshes only ~1.8x/s and quick taps would be missed otherwise.
Small line: the recent keystroke history.   Corner: total keystroke count.
Nothing is swallowed -- keys still work normally everywhere. Quit with Ctrl+Alt+Q.
Needs Windows + Python 3 (stdlib only), keyboard connected to this PC, screen in Custom Widget mode.
"""
import argparse, ctypes, ctypes.wintypes as wt, json, os, struct, subprocess, tempfile, threading, time

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
CX = (X0 + X1) // 2

# ---------------------------------------------------------------- key names
NAMES = {0x08: "BKSP", 0x09: "TAB", 0x0D: "ENTER", 0x10: "SHIFT", 0x11: "CTRL", 0x12: "ALT", 0x13: "PAUSE",
         0x14: "CAPS", 0x1B: "ESC", 0x20: "SPACE", 0x21: "PGUP", 0x22: "PGDN", 0x23: "END", 0x24: "HOME",
         0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x2C: "PRTSC", 0x2D: "INS", 0x2E: "DEL",
         0x5B: "WIN", 0x5C: "WIN", 0x5D: "MENU", 0x6A: "NUM*", 0x6B: "NUM+", 0x6D: "NUM-", 0x6E: "NUM.",
         0x6F: "NUM/", 0x90: "NUMLK", 0x91: "SCRLK", 0xA0: "SHIFT", 0xA1: "SHIFT", 0xA2: "CTRL", 0xA3: "CTRL",
         0xA4: "ALT", 0xA5: "ALT", 0xBA: "SEMI", 0xBB: "EQUAL", 0xBC: "COMMA", 0xBD: "MINUS", 0xBE: "DOT",
         0xBF: "SLASH", 0xC0: "TILDE", 0xDB: "LBRK", 0xDC: "BSLASH", 0xDD: "RBRK", 0xDE: "QUOTE"}
for i in range(26): NAMES[0x41 + i] = chr(65 + i)
for i in range(10): NAMES[0x30 + i] = str(i); NAMES[0x60 + i] = "NUM" + str(i)
for i in range(12): NAMES[0x70 + i] = "F" + str(i + 1)
MODS = ("CTRL", "ALT", "SHIFT", "WIN")      # shown first, in this order

# ---------------------------------------------------------------- state
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.held = {}            # vk -> name, insertion = press order
        self.last = ""            # last combo text
        self.history = []         # key names
        self.count = 0
        self.version = 0
    def _combo(self):
        names = list(dict.fromkeys(self.held.values()))
        names.sort(key=lambda n: MODS.index(n) if n in MODS else len(MODS))
        return "+".join(names)
    def down(self, vk):
        name = NAMES.get(vk)
        if not name: return
        with self.lock:
            if vk in self.held: return              # auto-repeat
            self.held[vk] = name; self.count += 1
            self.history.append(name); self.history = self.history[-30:]
            self.last = self._combo(); self.version += 1
    def up(self, vk):
        with self.lock:
            if self.held.pop(vk, None) is not None:
                self.version += 1
    def snapshot(self):
        with self.lock:
            return dict(held=bool(self.held), combo=self._combo() if self.held else self.last,
                        history=list(self.history), count=self.count, version=self.version)

quit_flag = threading.Event()
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

def start_hook(st):
    class KBD(ctypes.Structure):
        _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE

    def proc(n, wparam, lparam):
        if n >= 0:
            vk = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents.vkCode
            if wparam in (0x100, 0x104):
                st.down(vk)
                if vk == 0x51 and user32.GetAsyncKeyState(0x11) & 0x8000 and user32.GetAsyncKeyState(0x12) & 0x8000:
                    quit_flag.set()                  # Ctrl+Alt+Q
            elif wparam in (0x101, 0x105):
                st.up(vk)
        return user32.CallNextHookEx(None, n, wparam, lparam)   # never swallow
    cb = HOOKPROC(proc)

    def run():
        if not user32.SetWindowsHookExW(13, cb, kernel32.GetModuleHandleW(None), 0):
            print("SetWindowsHookEx failed"); quit_flag.set(); return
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
FONT["*"] = "00000101010111011111011101010100000"
FONT["."] = "00000000000000000000000000110001100"
FONT["/"] = "00001000010001000100010001000010000"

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

WHITE, CYAN, GRAY, DIM, YELLOW = (255, 255, 255), (80, 220, 255), (110, 110, 110), (55, 55, 55), (255, 220, 60)

def render(s):
    cv = Canvas()
    L, R = X0 + 2, X1 - 2
    draw_text(cv, "KEYS", L, 3, 1, GRAY)
    cnt = str(s["count"])
    draw_text(cv, cnt, R - text_width(cnt, 1), 3, 1, GRAY)
    cv.rect(X0, 13, X1 - X0 + 1, 1, DIM)
    combo = s["combo"]
    if not combo:
        draw_text(cv, "PRESS", CX - text_width("PRESS", 2) // 2, 28, 2, DIM)
        draw_text(cv, "A KEY", CX - text_width("A KEY", 2) // 2, 46, 2, DIM)
    else:
        color = CYAN if s["held"] else GRAY
        sc = 2
        if text_width(combo, 2) > X1 - X0 - 4:
            sc = 1
        lines = [combo]
        if sc == 1 and text_width(combo, 1) > X1 - X0 - 4:   # very long combo: split at the middle '+'
            parts = combo.split("+"); h = len(parts) // 2
            lines = ["+".join(parts[:h]) + "+", "+".join(parts[h:])]
        total_h = len(lines) * (7 * sc + 4) - 4
        y = 14 + (50 - total_h) // 2
        for ln in lines:
            draw_text(cv, ln, CX - text_width(ln, sc) // 2, y, sc, color)
            y += 7 * sc + 4
    # history strip (newest on the right)
    cv.rect(X0, 66, X1 - X0 + 1, 1, DIM)
    toks, width = [], 0
    for name in reversed(s["history"]):
        w = text_width(name, 1) + 6
        if width + w > X1 - X0 - 4:
            break
        toks.append(name); width += w
    x = L
    for i, name in enumerate(reversed(toks)):
        newest = i == len(toks) - 1
        draw_text(cv, name, x, 72, 1, WHITE if newest else GRAY)
        x += text_width(name, 1) + 6
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-keys", "version": "1"}}})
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", help="write sample frames (BMP) to this folder and exit")
    a = ap.parse_args()
    st = State()
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        render(st.snapshot()).save_bmp(os.path.join(a.preview, "idle.bmp"))
        for vk in (0x48, 0x45, 0x4C, 0x4C, 0x4F, 0x20, 0x57): st.down(vk); st.up(vk)
        render(st.snapshot()).save_bmp(os.path.join(a.preview, "last.bmp"))
        st.down(0xA2); st.down(0xA0); st.down(0x43)
        render(st.snapshot()).save_bmp(os.path.join(a.preview, "combo.bmp"))
        return
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_keys_"), "frame.bmp")
    link = Link()
    start_hook(st)
    print("Running. Quit with Ctrl+Alt+Q.")
    shown = -1
    try:
        while not quit_flag.is_set():
            s = st.snapshot()
            if s["version"] == shown and shown != -1:
                time.sleep(0.02); continue
            shown = s["version"]
            render(s).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); shown = -1; time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
