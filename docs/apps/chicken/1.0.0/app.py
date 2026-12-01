"""ROG AZOTH II pet chicken.

A little chicken lives on the keyboard screen. Every key you press drops a grain of feed on the
ground; the chicken walks over and eats it. Eat 6 grains and it lays an egg (EGG counter, top left).
Food level (top right) slowly drops; with no typing for a minute the chicken falls asleep.
State (eggs, food) is saved next to this script, so the chicken is still there next time.

Keys are never swallowed. Quit with Ctrl+Alt+Q. Needs Windows + Python 3 (stdlib only), keyboard
attached to this PC, screen in Custom Widget mode. The screen refreshes ~1.8x/s, so the chicken
moves in small hops -- that is the display, not the game.
"""
import argparse, ctypes, ctypes.wintypes as wt, json, os, random, struct, subprocess, tempfile, threading, time

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
GROUND = 71                      # y of the ground line
SAVE = os.path.join(os.environ.get("AZOTH_DATA") or os.path.dirname(os.path.abspath(__file__)), "azoth_chicken_save.json")
GRAINS_PER_EGG = 6
SLEEP_AFTER = 60.0               # seconds without typing
HUNGER_DECAY_S = 6.0             # seconds per food point
WALK_PX, MAX_GRAINS = 8, 10

# ---------------------------------------------------------------- pet logic
class Pet:
    def __init__(self):
        self.eggs, self.eaten, self.hunger = 0, 0, 80.0
        try:
            with open(SAVE, encoding="utf-8") as f:
                d = json.load(f)
            self.eggs, self.eaten = int(d["eggs"]), int(d["eaten"])
            away = max(0.0, time.time() - float(d["ts"]))
            self.hunger = max(20.0, float(d["hunger"]) - min(40.0, away / HUNGER_DECAY_S))
        except Exception:
            pass
        self.x, self.dir = (X0 + X1) // 2, 1
        self.grains = []
        self.frame = 0
        self.pose = "idle"        # idle | walk | peck | sleep
        self.happy = 0            # ticks left showing a heart
        self.egg_ticks, self.egg_x = 0, 0
        self.last_input = time.time()
        self.last_decay = time.time()
        self.last_save = 0.0

    def feed(self, n):
        for _ in range(n):
            if len(self.grains) < MAX_GRAINS:
                self.grains.append(random.randint(X0 + 8, X1 - 8))
        if n:
            self.last_input = time.time()

    def tick(self):
        now = time.time()
        self.frame ^= 1
        while now - self.last_decay >= HUNGER_DECAY_S:
            self.hunger = max(0.0, self.hunger - 1); self.last_decay += HUNGER_DECAY_S
        self.happy = max(0, self.happy - 1)
        self.egg_ticks = max(0, self.egg_ticks - 1)
        lo, hi = X0 + 16, X1 - 16
        if self.grains:
            gx = min(self.grains, key=lambda g: abs(g - self.x))
            dist = gx - self.x
            self.dir = 1 if dist >= 0 else -1
            if abs(dist) <= 6:                       # eat it
                self.grains.remove(gx)
                self.pose = "peck"
                self.hunger = min(100.0, self.hunger + 8); self.eaten += 1; self.happy = 3
                if self.eaten % GRAINS_PER_EGG == 0:
                    self.eggs += 1; self.egg_ticks = 6; self.egg_x = self.x - self.dir * 20
            else:
                self.pose = "walk"
                self.x += self.dir * min(WALK_PX, abs(dist) - 4)
        elif now - self.last_input > SLEEP_AFTER:
            self.pose = "sleep"
        else:
            r = random.random()
            if r < 0.45:
                self.pose = "idle"
            elif r < 0.85:
                self.pose = "walk"
                if self.x + self.dir * 6 < lo or self.x + self.dir * 6 > hi or random.random() < 0.15:
                    self.dir = -self.dir
                self.x = max(lo, min(hi, self.x + self.dir * 6))
            else:
                self.pose = "peck"
        self.x = max(lo, min(hi, self.x))
        if now - self.last_save > 15:
            self.save()

    def save(self):
        self.last_save = time.time()
        try:
            with open(SAVE, "w", encoding="utf-8") as f:
                json.dump(dict(eggs=self.eggs, eaten=self.eaten, hunger=self.hunger, ts=time.time()), f)
        except OSError:
            pass

# ---------------------------------------------------------------- input (counts keystrokes, never swallows)
quit_flag = threading.Event()
_pending = 0
_lock = threading.Lock()
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

def take_keys():
    global _pending
    with _lock:
        n, _pending = _pending, 0
    return n

def start_hook():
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

    def proc(n, wparam, lparam):
        global _pending
        if n >= 0:
            vk = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents.vkCode
            if wparam in (0x100, 0x104):
                if vk not in held:
                    held.add(vk)
                    with _lock:
                        _pending += 1
                    if vk == 0x51 and user32.GetAsyncKeyState(0x11) & 0x8000 and user32.GetAsyncKeyState(0x12) & 0x8000:
                        quit_flag.set()
            elif wparam in (0x101, 0x105):
                held.discard(vk)
        return user32.CallNextHookEx(None, n, wparam, lparam)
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

FONT = {"0": "01110100011001110101110011000101110", "1": "00100011000010000100001000010001110",
        "2": "01110100010000100010001000100011111", "3": "11110000010000101110000010000111110",
        "4": "00010001100101010010111110001000010", "5": "11111100001111000001000011000101110",
        "6": "00110010001000011110100011000101110", "7": "11111000010001000100010000100001000",
        "8": "01110100011000101110100011000101110", "9": "01110100011000101111000010001001100",
        "!": "00100001000010000100001000000000100", "Z": "11111000010001000100010001000011111"}
def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        bits = FONT.get(ch)
        if bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc
def text_width(s, sc):
    return len(s) * 6 * sc - sc if s else 0

WHITE, FEATHER, WING, RED, YELLOW, BLACK = (255, 255, 255), (205, 205, 205), (225, 205, 160), (230, 40, 50), (255, 170, 30), (0, 0, 0)
EGG, GRASS, GRAIN, GRAY, DIM, PINK = (255, 235, 190), (70, 160, 60), (255, 205, 80), (110, 110, 110), (50, 50, 50), (255, 90, 140)
LW = 15   # chicken width in local units (1 unit = 2 px)

def draw_chicken(cv, cx, bottom, d, pose, frame, hungry, happy):
    x0, y0 = cx - LW, bottom - 22
    def r(lx, ly, w, h, c):
        px = x0 + ((lx if d > 0 else LW - lx - w) * 2)
        cv.rect(px, y0 + ly * 2, w * 2, h * 2, c)
    sleeping = pose == "sleep"
    oy = 2 if sleeping else 0                       # body sits lower when asleep
    r(0, 3 + oy, 2, 4, FEATHER); r(1, 2 + oy, 1, 2, FEATHER)          # tail
    r(1, 4 + oy, 9, 5, WHITE); r(3, 5 + oy, 4, 3, WING)               # body + wing
    if pose == "peck":
        hx, hy = 1, (3 if frame else 5)
    elif sleeping:
        hx, hy = -1, 3
    else:
        hx, hy = 0, 0
    r(8 + hx, 1 + hy + oy, 4, 4, WHITE)                               # head
    r(9 + hx, 0 + hy + oy, 2, 1, RED)                                 # comb
    if sleeping:
        r(10 + hx, 3 + hy + oy, 2, 1, GRAY)                           # closed eye
    else:
        r(10 + hx, 2 + hy + oy, 1, 1, BLACK)
    r(12 + hx, 2 + hy + oy, 2, 2, YELLOW)                             # beak
    r(11 + hx, 4 + hy + oy, 1, 2, RED)                                # wattle
    if not sleeping:
        if pose == "walk" and frame:
            r(5, 9, 1, 2, YELLOW); r(6, 9, 1, 2, YELLOW)
        else:
            r(4, 9, 1, 2, YELLOW); r(7, 9, 1, 2, YELLOW)
    ex = x0 + (10 if d > 0 else 2) * 2
    if sleeping:
        draw_text(cv, "Z", ex + 6, y0 - 6 - frame * 3, 1 + frame, GRAY)
    elif happy:
        for j, row in enumerate(("01010", "11111", "01110", "00100")):      # a little heart
            for i, ch in enumerate(row):
                if ch == "1":
                    cv.rect(ex + i * 2, y0 - 12 + j * 2, 2, 2, PINK)
    elif hungry:
        draw_text(cv, "!", ex + 2, y0 - 10, 1, RED)

def render(p):
    cv = Canvas()
    L, R = X0 + 2, X1 - 2
    # HUD: egg count (left), food bar (right)
    for i, row in enumerate((".XX.", "XXXX", "XXXX", "XXXX", ".XX.")):
        for j, ch in enumerate(row):
            if ch == "X":
                cv.rect(L + j, 4 + i, 1, 1, EGG)
    draw_text(cv, str(p.eggs), L + 7, 3, 1, WHITE)
    bw = 44
    cv.rect(R - bw, 4, bw, 6, DIM)
    col = (80, 220, 110) if p.hunger > 50 else (255, 200, 60) if p.hunger > 25 else RED
    cv.rect(R - bw + 1, 5, max(0, int((bw - 2) * p.hunger / 100)), 4, col)
    # ground
    cv.rect(X0, GROUND, X1 - X0 + 1, 2, GRASS)
    for gx in range(X0 + 3, X1, 11):
        cv.rect(gx, GROUND - 1, 1, 1, GRASS)
    for gx in p.grains:
        cv.rect(gx, GROUND - 2, 2, 2, GRAIN)
    if p.egg_ticks:
        x = max(X0 + 2, min(X1 - 10, p.egg_x))
        cv.rect(x + 2, GROUND - 8, 4, 1, EGG); cv.rect(x + 1, GROUND - 7, 6, 4, EGG); cv.rect(x + 2, GROUND - 3, 4, 1, EGG)
    draw_chicken(cv, p.x + 15, GROUND, p.dir, p.pose, p.frame, p.hunger < 30, p.happy)
    return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-chicken", "version": "1"}}})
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
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        p = Pet(); p.hunger = 80; p.x = 70
        p.pose = "idle"; render(p).save_bmp(os.path.join(a.preview, "1_idle.bmp"))
        p.pose, p.frame, p.dir = "walk", 1, -1; p.grains = [40, 100, 125]; render(p).save_bmp(os.path.join(a.preview, "2_walk.bmp"))
        p.pose, p.frame, p.dir, p.happy, p.eggs, p.egg_ticks, p.egg_x = "peck", 0, 1, 3, 3, 4, 40
        render(p).save_bmp(os.path.join(a.preview, "3_peck_egg.bmp"))
        p.pose, p.happy, p.egg_ticks, p.grains = "sleep", 0, 0, []; render(p).save_bmp(os.path.join(a.preview, "4_sleep.bmp"))
        p.pose, p.hunger = "idle", 12; render(p).save_bmp(os.path.join(a.preview, "5_hungry.bmp"))
        return
    pet = Pet()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_chicken_"), "frame.bmp")
    link = Link()
    start_hook()
    print("Running. Quit with Ctrl+Alt+Q.")
    try:
        while not quit_flag.is_set():
            pet.feed(take_keys())
            pet.tick()
            render(pet).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        pet.save(); link.close()

if __name__ == "__main__":
    main()
