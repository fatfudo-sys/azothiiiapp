"""ROG AZOTH II screen shooter -- steer with Left/Right arrows (or A/D), ship auto-fires.
(The old mouse-wheel hook, _start_wheel_hook, is still in the file but no longer used.)

Needs: Windows, Python 3 (stdlib only), keyboard screen in Custom Widget mode.
Controls: wheel up = left, wheel down = right (swap with --invert).
          Space = restart after game over, Esc = quit.
The wheel is swallowed system-wide while the game runs, so it won't scroll other windows.
"""
import argparse, ctypes, ctypes.wintypes as wt, json, os, random, struct, subprocess, sys, tempfile, threading, time

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139          # safe area (leave status bars black)
SHIP_W = 7
STEP_PX = 7               # pixels moved per wheel notch
BULLET_SPEED = 16         # px per tick (a tick is ~0.55 s: the HID transfer time)
ENEMY_W, ENEMY_H = 9, 7
LIVES = 3

# ---------------------------------------------------------------- wheel input
_wheel = 0
_wheel_lock = threading.Lock()

def _start_wheel_hook():
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    class MSLL(ctypes.Structure):
        _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE

    def proc(n, wparam, lparam):
        global _wheel
        if n >= 0 and wparam == 0x020A:  # WM_MOUSEWHEEL
            info = ctypes.cast(lparam, ctypes.POINTER(MSLL)).contents
            delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
            with _wheel_lock:
                _wheel += delta / 120.0
            return 1  # swallow
        return user32.CallNextHookEx(None, n, wparam, lparam)
    cb = HOOKPROC(proc)

    def run():
        hook = user32.SetWindowsHookExW(14, cb, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            print("SetWindowsHookEx failed"); return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
    threading.Thread(target=run, daemon=True).start()

def _start_key_poller(speed_px_s=60.0):
    """Poll the arrow keys at ~100 Hz and accumulate movement, so a short tap between two
    (slow, ~0.55 s) frames still counts and holding a key moves ~speed_px_s pixels/second."""
    def run():
        global _wheel
        last = time.time()
        while True:
            time.sleep(0.01)
            now = time.time(); dt, last = now - last, now
            d = (key_down(0x27) or key_down(0x44)) - (key_down(0x25) or key_down(0x41))  # right/D - left/A
            if d:
                with _wheel_lock:
                    _wheel += d * speed_px_s * dt / STEP_PX
    threading.Thread(target=run, daemon=True).start()

def take_wheel():
    global _wheel
    with _wheel_lock:
        v, _wheel = _wheel, 0.0
    return v

def key_down(vk):
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)  # BGR, top-down
    def rect(self, x, y, w, h, c):
        b, g, r = c[2], c[1], c[0]
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                i = (yy * W + xx) * 3
                self.px[i], self.px[i + 1], self.px[i + 2] = b, g, r
    def dot(self, x, y, c):
        self.rect(x, y, 1, 1, c)
    def save_bmp(self, path):
        rows = b"".join(bytes(self.px[(H - 1 - y) * W * 3:(H - y) * W * 3]) for y in range(H))
        hdr = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
        dib = struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(hdr + dib + rows)
        os.replace(tmp, path)

DIGITS = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
    "8": "111101111101111", "9": "111101111001111",
}
def draw_num(cv, n, x, y, c, s=1):
    for ch in str(n):
        bits = DIGITS[ch]
        for i, b in enumerate(bits):
            if b == "1":
                cv.rect(x + (i % 3) * s, y + (i // 3) * s, s, s, c)
        x += 4 * s

WHITE, CYAN, YELLOW, RED, GREEN, GRAY = (255, 255, 255), (80, 220, 255), (255, 220, 60), (255, 70, 70), (80, 255, 120), (70, 70, 70)

def draw_ship(cv, x, y):  # x = left, y = top; 7x7
    cv.rect(x + 3, y, 1, 7, CYAN); cv.rect(x + 2, y + 2, 3, 4, CYAN)
    cv.rect(x, y + 4, 7, 2, CYAN); cv.rect(x + 1, y + 6, 1, 1, RED); cv.rect(x + 5, y + 6, 1, 1, RED)

def draw_enemy(cv, x, y):  # 9x7
    cv.rect(x + 1, y, 7, 3, RED); cv.rect(x, y + 2, 9, 2, RED)
    cv.rect(x + 2, y + 4, 1, 3, RED); cv.rect(x + 6, y + 4, 1, 3, RED)
    cv.dot(x + 2, y + 1, WHITE); cv.dot(x + 6, y + 1, WHITE)

# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.reset()
    def reset(self):
        self.ship_x = (X0 + X1) // 2 - SHIP_W // 2
        self.enemies, self.bullets = [], []
        self.score, self.lives, self.tick, self.over = 0, LIVES, 0, False
        self.stars = [(random.randint(X0, X1 - 1), random.randint(0, H - 1)) for _ in range(14)]
    def step(self, notches):
        self.tick += 1
        self.ship_x = max(X0, min(X1 - SHIP_W, self.ship_x + int(round(notches * STEP_PX))))
        ship_y = H - 9
        # bullets: sweep upward, hit first enemy crossed
        new_b = []
        for bx, by in self.bullets + [(self.ship_x + SHIP_W // 2, ship_y)]:
            top = by - BULLET_SPEED
            hit = None
            for e in self.enemies:
                if e[0] <= bx < e[0] + ENEMY_W and e[1] + ENEMY_H > top and e[1] <= by:
                    if hit is None or e[1] > hit[1]:
                        hit = e
            if hit:
                self.enemies.remove(hit); self.score += 10
            elif top > -BULLET_SPEED:
                new_b.append((bx, top))
        self.bullets = new_b
        # enemies fall, drift sideways
        speed = 5 + min(4, self.score // 150)
        for e in self.enemies:
            e[1] += speed
            e[0] = max(X0, min(X1 - ENEMY_W, e[0] + random.choice((-6, -3, 0, 3, 6))))
        # spawn
        p = min(0.9, 0.55 + self.score / 600)
        if random.random() < p:
            self.enemies.append([random.randint(X0, X1 - ENEMY_W), -ENEMY_H])
        if random.random() < p - 0.4:
            self.enemies.append([random.randint(X0, X1 - ENEMY_W), -ENEMY_H - 8])
        # collisions / escapes
        keep = []
        for e in self.enemies:
            rams = (e[0] < self.ship_x + SHIP_W and e[0] + ENEMY_W > self.ship_x and e[1] + ENEMY_H > ship_y)
            if rams or e[1] >= H:
                self.lives -= 1
            else:
                keep.append(e)
        self.enemies = keep
        if self.lives <= 0:
            self.over = True
    def render(self):
        cv = Canvas()
        for sx, sy in self.stars:
            cv.dot(sx, (sy + self.tick * 3) % H, GRAY)
        if self.over:
            cv.rect(X0, 0, X1 - X0 + 1, 1, RED); cv.rect(X0, H - 1, X1 - X0 + 1, 1, RED)
            cv.rect(X0, 0, 1, H, RED); cv.rect(X1, 0, 1, H, RED)
            draw_num(cv, self.score, X0 + 30, 30, YELLOW, 3)
            return cv
        for bx, by in self.bullets:
            cv.rect(bx, by, 1, 5, YELLOW)
        for ex, ey in self.enemies:
            draw_enemy(cv, ex, ey)
        draw_ship(cv, self.ship_x, H - 9)
        draw_num(cv, self.score, X0 + 1, 1, WHITE)
        for i in range(self.lives):
            cv.rect(X1 - 4 - i * 6, 2, 4, 4, GREEN)
        return cv

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-shooter", "version": "1"}}})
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
    ap.add_argument("--invert", action="store_true", help="swap wheel direction")
    ap.add_argument("--selftest", type=int, default=0, help="run N ticks with random input, no wheel hook")
    ap.add_argument("--preview", help="write sample frames (BMP) to this folder and exit")
    a = ap.parse_args()
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        random.seed(7)
        g = Game()
        g.render().save_bmp(os.path.join(a.preview, "1_start.bmp"))
        for i in range(60):
            g.step(random.choice((-1, 0, 1)))
            if g.over: break
            if i == 12: g.render().save_bmp(os.path.join(a.preview, "2_fight.bmp"))
        g.render().save_bmp(os.path.join(a.preview, "3_late.bmp"))
        g.over = True; g.score = max(g.score, 120)
        g.render().save_bmp(os.path.join(a.preview, "4_over.bmp"))
        return
    outdir = tempfile.mkdtemp(prefix="azoth_shooter_")
    frame = os.path.join(outdir, "frame.bmp")
    game = Game(); link = Link()
    if not a.selftest:
        _start_key_poller()
    print("Running. Left/Right (or A/D) = steer, Space = restart, Esc = quit. Frames in", outdir)
    ticks = 0
    try:
        while True:
            if key_down(0x1B) and not a.selftest:
                break
            notches = random.choice((-1, 0, 0, 1)) if a.selftest else take_wheel()
            if a.invert: notches = -notches
            if game.over:
                if key_down(0x20) or a.selftest:
                    game.reset()
            else:
                game.step(notches)
            game.render().save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text); print("Is the keyboard screen in Custom Widget mode?"); time.sleep(2)
            ticks += 1
            if a.selftest and ticks >= a.selftest:
                print("selftest ok, ticks:", ticks, "score:", game.score); break
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
