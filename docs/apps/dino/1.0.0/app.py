"""ROG AZOTH II dino jump (Chrome-dino style).

The screen only refreshes ~1.8x/s, so the game is turn based: every refresh the world moves one step
(2 steps once the score is high). Press SPACE or UP any time during a step to jump on the next one.
A jump keeps the dino in the air for 4 steps (cacti hit only on the ground, birds only in the air).
Space / Up are swallowed while the game runs; Esc quits. After a crash press Space to restart.
Needs Windows + Python 3 (stdlib only) + screen in Custom Widget mode.
Options: --exe PATH (ROG MCP Service.exe), --preview DIR, --sim N (headless autopilot games), --selftest N.
"""
import argparse, ctypes, ctypes.wintypes as wt, glob, json, os, random, struct, subprocess, tempfile, threading, time, zlib

EXE_CANDIDATES = [os.environ.get("ROG_MCP_EXE", "")]
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
COLS, CELL = 9, 13            # 9 cells x 13 px = 117 px
DINO_COL = 1
GROUND = 72                   # y of the ground line
JUMP_H = (1, 2, 2, 1)         # dino height (cells) for each airborne step

# ---------------------------------------------------------------- game
class Game:
    def __init__(self, rng=random):
        self.rng = rng
        self.lock = threading.Lock()
        self.best = 0
        self.reset()
        self.state = "ready"
    def reset(self):
        self.state, self.score, self.step_n = "play", 0, 0
        self.jump_i = -1                  # -1 = on the ground
        self.want_jump = False
        self.obs = []                     # [col, kind]  kind: "cactus" / "bird"
        self.since_spawn = 4
        self.hit = None
    def press(self):
        with self.lock:
            if self.state in ("ready", "over"):
                self.reset()
            else:
                self.want_jump = True
    def height(self):
        return JUMP_H[self.jump_i] if self.jump_i >= 0 else 0
    def step(self):
        with self.lock:
            if self.state != "play":
                return
            if self.want_jump and self.jump_i < 0:
                self.jump_i = 0
            elif self.jump_i >= 0:
                self.jump_i = self.jump_i + 1 if self.jump_i + 1 < len(JUMP_H) else -1
            self.want_jump = False
            speed = 2 if self.score >= 40 else 1
            hit = False
            for o in self.obs:
                old = o[0]; o[0] -= speed
                if o[0] <= DINO_COL <= old - 1 or (o[0] == DINO_COL):
                    if (o[1] == "cactus" and self.height() == 0) or (o[1] == "bird" and self.height() >= 1):
                        hit = True; self.hit = o[1]
            self.obs = [o for o in self.obs if o[0] > -2]
            self.since_spawn += speed
            if self.since_spawn >= 5 and self.rng.random() < 0.55:
                kind = "bird" if self.score >= 12 and self.rng.random() < 0.3 else "cactus"
                self.obs.append([COLS - 1 + 1, kind]); self.since_spawn = 0
            self.score += 1; self.step_n += 1
            if hit:
                self.state = "over"; self.best = max(self.best, self.score)
    def snapshot(self):
        with self.lock:
            return dict(state=self.state, score=self.score, best=max(self.best, self.score if self.state == "play" else 0),
                        h=self.height(), obs=[tuple(o) for o in self.obs], leg=self.step_n % 2, hit=self.hit)

# ---------------------------------------------------------------- input
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
quit_flag = threading.Event()

def start_keyboard_hook(game):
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
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            vk = k.vkCode
            if not (k.flags & 0x10) and vk in (0x1B, 0x20, 0x26):
                down, up = wparam in (0x100, 0x104), wparam in (0x101, 0x105)
                if down and vk not in held:
                    held.add(vk)
                    if vk == 0x1B:
                        quit_flag.set()
                    else:
                        game.press()
                elif up:
                    held.discard(vk)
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

# ---------------------------------------------------------------- drawing
class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)
    def rect(self, x, y, w, h, c):
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                i = (yy * W + xx) * 3
                self.px[i], self.px[i + 1], self.px[i + 2] = c[2], c[1], c[0]
    def bitmap(self, rows, x, y, c, flip_leg=None):
        for j, r in enumerate(rows):
            for i, ch in enumerate(r):
                if ch == "#":
                    self.rect(x + i, y + j, 1, 1, c)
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
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W * scale, H * scale, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))

DINO = ["......#######.", "......##.#####", "......#######.", "......####....", "#....#####....", "#...######.#..",
        "##.#######....", "#########..#..", ".########.....", "..######......", "...#####......"]
LEGS = [["....##.##.....", "....#...#.....", "....##..##...."],
        ["....##.##.....", "....##.#......", "....#..##....."]]
BIRD_UP = ["......#.......", "....####..#...", "###########...", ".##########...", "...#####......"]
BIRD_DN = ["..............", "..............", "###########...", ".##########...", "..#####.......", "...#.#........"]
FG, GRAY, DIM = (235, 235, 235), (120, 120, 120), (55, 55, 55)
CX = (X0 + X1) // 2

def digits(cv, n, x, y, c, sc=2):
    D = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
         "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
         "8": "111101111101111", "9": "111101111001111"}
    for ch in str(n):
        for i, b in enumerate(D[ch]):
            if b == "1":
                cv.rect(x + (i % 3) * sc, y + (i // 3) * sc, sc, sc, c)
        x += 4 * sc

LET = {"G": "01111100001000010011100011000101111", "A": "01110100011000111111100011000110001",
       "M": "10001110111010110101100011000110001", "E": "11111100001000011110100001000011111",
       "O": "01110100011000110001100011000101110", "V": "10001100011000110001100010101000100",
       "R": "11110100011000111110101001001010001", "S": "01111100001000001110000010000111110",
       "P": "11110100011000111110100001000010000", "C": "01110100011000010000100001000101110",
       "T": "11111001000010000100001000010000100", "I": "01110001000010000100001000010001110",
"H": "10001100011000111111100011000110001"}
def word(cv, s, x, y, c, sc=1):
    for ch in s:
        for j, b in enumerate(LET.get(ch, "0" * 35)):
            if b == "1":
                cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, c)
        x += 6 * sc

def render(s):
    cv = Canvas()
    gx = X0 + 1
    cv.rect(X0, GROUND, X1 - X0 + 1, 1, FG)
    for i in range(0, 119, 9):                       # ground dots
        cv.rect(X0 + (i * 7 + s["score"] * 3) % 118, GROUND + 3 + (i // 9) % 3 * 3, 2, 1, DIM)
    # score (right) and best (left)
    digits(cv, str(s["score"]).zfill(4), X1 - 2 - 4 * 2 * 4 + 2, 3, FG)
    word(cv, "HI", X0 + 2, 4, GRAY); digits(cv, str(s["best"]).zfill(4), X0 + 16, 3, GRAY)
    # dino
    dx = gx + DINO_COL * CELL
    dy = GROUND - 14 - s["h"] * 16
    cv.bitmap(DINO, dx, dy, FG)
    legs = LEGS[s["leg"]] if s["h"] == 0 else LEGS[0]
    cv.bitmap(legs, dx, dy + len(DINO), FG)
    # obstacles
    for col, kind in s["obs"]:
        ox = gx + col * CELL
        if ox + 14 < X0 or ox > X1:
            continue
        if kind == "cactus":
            cv.rect(ox + 4, GROUND - 16, 4, 16, FG)
            cv.rect(ox, GROUND - 11, 2, 6, FG); cv.rect(ox, GROUND - 6, 5, 2, FG)
            cv.rect(ox + 10, GROUND - 13, 2, 6, FG); cv.rect(ox + 7, GROUND - 8, 4, 2, FG)
        else:
            by = GROUND - 14 - 16
            cv.bitmap(BIRD_UP if s["score"] % 2 else BIRD_DN, ox, by, FG)
    # clip to safe area
    for y in range(H):
        for x in list(range(0, X0)) + list(range(X1 + 1, W)):
            i = (y * W + x) * 3
            cv.px[i] = cv.px[i + 1] = cv.px[i + 2] = 0
    if s["state"] == "over":
        word(cv, "GAME OVER", CX - 27, 32, FG, 1)
        word(cv, "SPACE", CX - 14, 46, GRAY, 1)
    elif s["state"] == "ready":
        word(cv, "SPACE", CX - 14, 38, FG, 1)
    return cv

# ---------------------------------------------------------------- MCP link
def find_exe(arg):
    cands = ([arg] if arg else []) + [os.environ.get("ROG_MCP_EXE", "")] + EXE_CANDIDATES
    for pat in ("C:/Users/*/Downloads/ROG_MCP*/**/ROG MCP Service.exe", "C:/Program Files/*ROG*/**/ROG MCP Service.exe"):
        cands += glob.glob(pat, recursive=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None

class Link:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-dino", "version": "1"}}})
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

def autopilot(g):
    """Jump when a cactus is about to reach the dino (for --sim / --selftest)."""
    for col, kind in g.obs:
        if kind == "cactus" and DINO_COL + 1 <= col <= DINO_COL + 3 and g.jump_i < 0:
            g.press(); return

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe"); ap.add_argument("--preview"); ap.add_argument("--sim", type=int, default=0)
    ap.add_argument("--selftest", type=int, default=0)
    a = ap.parse_args()
    g = Game(random.Random(1))
    if a.sim:
        for n in range(a.sim):
            g = Game(random.Random(n)); g.reset()
            while g.state == "play" and g.step_n < 400:
                autopilot(g); g.step()
            print("game", n, "score", g.score, g.hit or "alive")
        return
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        render(g.snapshot()).save_png(os.path.join(a.preview, "1_ready.png"))
        g.reset()
        for i in range(30):
            autopilot(g); g.step()
            if i == 9: render(g.snapshot()).save_png(os.path.join(a.preview, "2_run.png"))
            if g.jump_i == 1: render(g.snapshot()).save_png(os.path.join(a.preview, "3_jump.png"))
        g.score = 60; g.obs = [[3, "bird"], [6, "cactus"]]
        render(g.snapshot()).save_png(os.path.join(a.preview, "4_bird.png"))
        g.state = "over"; g.best = 88
        render(g.snapshot()).save_png(os.path.join(a.preview, "5_over.png"))
        return
    exe = find_exe(a.exe)
    if not exe:
        print("ROG MCP Service.exe not found. Pass --exe PATH (or set ROG_MCP_EXE)."); raise SystemExit(2)
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_dino_"), "frame.bmp")
    link = Link(exe)
    if not a.selftest:
        start_keyboard_hook(g)
        print("Running. Space/Up = jump (or restart), Esc = quit.")
    else:
        g.reset()
    n = 0
    try:
        while not quit_flag.is_set():
            if a.selftest:
                autopilot(g)
            g.step()
            render(g.snapshot()).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
            n += 1
            if a.selftest and n >= a.selftest:
                print("selftest ok, score", g.score); break
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
