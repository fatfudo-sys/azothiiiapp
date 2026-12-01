"""ROG AZOTH II digital cat (pixel cat, lavender-grey).

F9 = pat head   F10 = feed   F11 = belly rub (risky!)   F12 = scratch chin      Ctrl+Alt+Q = quit
The screen shows the cat's MOOD (0-100) and how full it is (FOOD). Mood drops slowly; if you ignore the
cat for too long (or mood gets very low) it turns ANGRY: it hisses, scratches some of your touches and
you need several friendly touches to calm it down. A hungry cat loses mood twice as fast.
F9-F12 are swallowed while the cat runs. State is saved to azoth_cat_save.json (leave it alone for
10+ minutes and it will be grumpy when you come back).
Needs Windows + Python 3 (stdlib only) + screen in Custom Widget mode.
Options: --preview DIR (PNGs of all expressions), --sim (headless logic test), --exe PATH, --fast (10x decay).
"""
import argparse, ctypes, ctypes.wintypes as wt, glob, json, os, random, struct, subprocess, tempfile, threading, time, zlib

MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
SAVE = os.path.join(os.environ.get("AZOTH_DATA") or os.path.dirname(os.path.abspath(__file__)), "azoth_cat_save.json")

MOOD_DECAY_S = 6.0        # seconds per mood point lost
HUNGER_S = 12.0           # seconds per hunger point gained
IDLE_ANGRY_S = 120.0      # ignored this long -> angry
REACT_S = 3.0             # reaction + hand stay this long, then back to normal

# ---------------------------------------------------------------- the cat
class Cat:
    def __init__(self, clock=time.time, rng=random, speed=1.0):
        self.clock, self.rng, self.speed = clock, rng, speed
        self.lock = threading.Lock()
        self.mood, self.hunger, self.angry = 70.0, 30.0, False
        self.t = clock(); self.last_touch = self.t
        self.react, self.react_until, self.hand_kind = "", 0.0, ""
    def _update(self, now):
        dt = max(0.0, now - self.t) * self.speed; self.t = now
        self.hunger = min(100.0, self.hunger + dt / HUNGER_S)
        self.mood = max(0.0, self.mood - dt / MOOD_DECAY_S * (2 if self.hunger > 70 else 1))
        if (now - self.last_touch) * self.speed > IDLE_ANGRY_S or self.mood < 15:
            if not self.angry:
                self.angry = True
    def _gain(self, amount, now):
        if self.angry:
            if self.rng.random() < 0.3:
                self.mood = max(0.0, self.mood - 2); self._set("hiss", now); return False
            amount *= 0.6
        self.mood = min(100.0, self.mood + amount)
        if self.angry and self.mood >= 45:
            self.angry = False
        return True
    def _set(self, name, now):
        self.react, self.react_until = name, now + REACT_S
    def touch(self, kind):
        now = self.clock()
        with self.lock:
            self._update(now); self.last_touch = now
            self.hand_kind = kind
            if kind == "pat":
                if self._gain(6, now): self._set("pat", now)
            elif kind == "feed":
                if self.hunger < 15:
                    self.mood = max(0.0, self.mood - 3); self._set("full", now)
                elif self._gain(7, now):
                    self.hunger = max(0.0, self.hunger - 35); self._set("eat", now)
            elif kind == "belly":
                like = 0.75 if (self.mood >= 60 and not self.angry) else 0.4
                if self.rng.random() < like:
                    if self._gain(10, now): self._set("belly", now)
                else:
                    self.mood = max(0.0, self.mood - 8); self._set("bite", now)
            elif kind == "chin":
                if self._gain(9, now): self._set("chin", now)
    def snapshot(self):
        now = self.clock()
        with self.lock:
            self._update(now)
            react = self.react if now < self.react_until else ""
            hungry = self.hunger > 70
            if react:
                face = react
            elif self.angry:
                face = "angry"
            elif hungry:
                face = "hungry"
            elif self.mood >= 70:
                face = "happy"
            elif self.mood >= 40:
                face = "calm"
            else:
                face = "sad"
            return dict(mood=int(round(self.mood)), food=int(100 - self.hunger), face=face, angry=self.angry,
                        hand=self.hand_kind if react else "", beat=int(time.time() / 0.6) % 2)
    def save(self):
        try:
            with open(SAVE, "w") as f:
                json.dump(dict(mood=self.mood, hunger=self.hunger, angry=self.angry, saved=time.time()), f)
        except OSError:
            pass
    def load(self):
        try:
            d = json.load(open(SAVE))
            off = max(0.0, time.time() - d["saved"])
            self.mood, self.hunger, self.angry = float(d["mood"]), float(d["hunger"]), bool(d["angry"])
            self.hunger = min(100.0, self.hunger + off / HUNGER_S / 2)
            self.mood = max(10.0, self.mood - min(40.0, off / MOOD_DECAY_S / 2))
            if off > 600:
                self.angry = True
        except (OSError, ValueError, KeyError):
            pass

# ---------------------------------------------------------------- input
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

def start_keyboard_hook(cat):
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
    ACT = {0x78: "pat", 0x79: "feed", 0x7A: "belly", 0x7B: "chin"}      # F9 F10 F11 F12

    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            if k.vkCode in ACT and not (k.flags & 0x10):
                if wparam in (0x100, 0x104):
                    if k.vkCode not in held:
                        held.add(k.vkCode); cat.touch(ACT[k.vkCode])
                elif wparam in (0x101, 0x105):
                    held.discard(k.vkCode)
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

def quit_pressed():
    g = user32.GetAsyncKeyState
    return bool(g(0x11) & 0x8000 and g(0x12) & 0x8000 and g(0x51) & 0x8000)   # Ctrl+Alt+Q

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
DIG = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
       "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111"}

def draw_text(cv, s, x, y, sc, color):
    for ch in s:
        if ch in DIG:
            for i, b in enumerate(DIG[ch]):
                if b == "1":
                    cv.rect(x + sc + (i % 3) * sc, y + sc + (i // 3) * sc, sc, sc, color)
        elif ch in FONT:
            for j, b in enumerate(FONT[ch]):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, color)
        x += 6 * sc
def draw_num(cv, n, x, y, sc, color):
    for ch in str(n):
        for i, b in enumerate(DIG[ch]):
            if b == "1":
                cv.rect(x + (i % 3) * sc, y + (i // 3) * sc, sc, sc, color)
        x += 4 * sc

BLACK = (0, 0, 0)
BODY, SHADE, EARC = (205, 203, 232), (150, 150, 190), (165, 160, 205)
OUT = (12, 12, 20)
PINK, RED, YEL, WHITE, GRAY, DIM = (255, 130, 165), (255, 70, 70), (255, 220, 70), (255, 255, 255), (120, 120, 120), (45, 45, 45)
GW, GH, U = 44, 30, 2                               # cat grid, 2 px per cell

HEART = ["01010", "11111", "11111", "01110", "00100"]

def draw_cat(cv, ox, oy, face, beat):
    g = [[None] * GW for _ in range(GH)]
    def fill(x0, y0, x1, y1, c="B"):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                g[y][x] = c
    angry = face in ("angry", "hiss", "bite")
    # body + head (rounded)
    fill(12, 12, 36, 22); fill(13, 11, 35, 11); fill(13, 23, 35, 23)
    fill(4, 9, 19, 21); fill(5, 8, 18, 8); fill(5, 22, 18, 22)
    # ears (pointing up, laid back when angry)
    if angry:
        fill(4, 5, 8, 8, "E"); fill(15, 5, 19, 8, "E")
    else:
        for i, (a, b) in enumerate(((7, 7), (6, 8), (6, 9), (5, 9), (5, 10))):
            pass
        fill(7, 3, 7, 3, "E"); fill(6, 4, 8, 4, "E"); fill(6, 5, 9, 5, "E"); fill(5, 6, 9, 7, "E")
        fill(16, 3, 16, 3, "E"); fill(15, 4, 17, 4, "E"); fill(15, 5, 18, 5, "E"); fill(14, 6, 18, 7, "E")
    # legs
    for lx in (6, 14, 28, 34):
        fill(lx, 24, lx + 2, 27)
    # tail: upright, wagging 1 cell with the beat; puffed up when angry
    tx = 37 + (1 if beat else 0)
    if face in ("sad", "hungry"):
        fill(37, 20, 41, 22); fill(40, 22, 41, 26)                   # tail hanging down
    else:
        fill(37, 12, 38, 18); fill(tx, 6, tx + 1, 12)
        fill(tx - 4, 3, tx + 1, 5)
        if angry:
            fill(36, 12, 40, 18); fill(tx - 1, 6, tx + 2, 12)
    # shade: right edge of every filled run on its row
    sh = [row[:] for row in g]
    for y in range(GH):
        for x in range(GW - 1):
            if g[y][x] == "B" and g[y][x + 1] is None:
                sh[y][x] = "S"
    for y in range(GH):
        for x in range(GW):
            if g[y][x] == "E":
                sh[y][x] = "E"
    for y in range(GH):                                 # outline
        for x in range(GW):
            if g[y][x] is None:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < GW and 0 <= ny < GH and g[ny][nx] is not None:
                        sh[y][x] = "K"; break
    pal = {"B": BODY, "S": SHADE, "E": EARC, "K": OUT}
    cells = {}
    for y in range(GH):
        for x in range(GW):
            if sh[y][x]:
                cells[(x, y)] = pal[sh[y][x]]
    def put(x, y, c):
        cells[(x, y)] = c
    # belly patch (white-ish) and chest stripes
    for x in range(8, 12):
        put(x, 21, (232, 230, 245))
    for x in range(23, 26):
        put(x, 14, OUT); put(x, 17, OUT)
    # whiskers
    put(3, 13, OUT); put(2, 14, OUT); put(3, 15, OUT)
    # --- face
    closed = face in ("pat", "belly", "chin")
    def eyes(kind):
        for ex in (8, 16):
            if kind == "dot":
                put(ex, 12, OUT)
            elif kind == "arc":                                     # ^ ^
                put(ex - 1, 13, OUT); put(ex, 12, OUT); put(ex + 1, 13, OUT)
            elif kind == "line":                                    # - -
                put(ex - 1, 12, OUT); put(ex, 12, OUT); put(ex + 1, 12, OUT)
            elif kind == "angry":
                put(ex, 13, RED if face == "bite" else OUT)
                put(ex - 1 if ex < 12 else ex + 1, 11, OUT); put(ex, 12, OUT)
                put(ex + 1 if ex < 12 else ex - 1, 12, OUT)
            elif kind == "sad":
                put(ex, 12, OUT); put(ex, 13, (130, 180, 255))      # tear
            elif kind == "wide":
                put(ex, 12, OUT); put(ex, 13, OUT); put(ex + 1, 12, OUT); put(ex + 1, 13, OUT)
    def mouth(kind):
        if kind == "w":                                              # small cat mouth
            put(11, 15, OUT); put(12, 16, OUT); put(13, 15, OUT)
        elif kind == "smile":
            put(10, 15, OUT); put(11, 16, OUT); put(12, 16, OUT); put(13, 16, OUT); put(14, 15, OUT)
        elif kind == "frown":
            put(10, 16, OUT); put(11, 15, OUT); put(12, 15, OUT); put(13, 16, OUT)
        elif kind == "open":
            for x in (11, 12, 13):
                for y in (15, 16, 17):
                    put(x, y, OUT)
            put(12, 16, PINK)
        elif kind == "fang":
            for x in range(10, 15):
                put(x, 15, OUT)
            put(11, 16, WHITE); put(13, 16, WHITE)
        elif kind == "zig":
            put(10, 16, OUT); put(11, 15, OUT); put(12, 16, OUT); put(13, 15, OUT); put(14, 16, OUT)
    blush = False
    if face in ("happy",):
        eyes("arc"); mouth("smile"); blush = True
    elif face == "calm":
        eyes("dot"); mouth("w")
    elif face == "sad":
        eyes("sad"); mouth("frown")
    elif face == "hungry":
        eyes("wide"); mouth("open")
    elif face in ("pat", "chin"):
        eyes("arc"); mouth("smile"); blush = True
    elif face == "belly":
        eyes("line"); mouth("smile"); blush = True
    elif face == "eat":
        eyes("arc"); mouth("open"); blush = True
    elif face == "full":
        eyes("line"); mouth("frown")
    elif face == "angry":
        eyes("angry"); mouth("zig")
    elif face == "hiss":
        eyes("angry"); mouth("fang")
    elif face == "bite":
        eyes("angry"); mouth("fang")
    if blush:
        for ex in (6, 17):
            put(ex, 14, PINK); put(ex + 1, 14, PINK)
    if angry:                                                        # anger vein on the head
        put(20, 8, RED); put(21, 8, RED); put(20, 9, RED); put(22, 9, RED); put(21, 10, RED); put(22, 10, RED)
    for (x, y), c in cells.items():
        cv.rect(ox + x * U, oy + y * U, U, U, c)
    # floating extras
    def sprite(rows, x, y, c, sc=1):
        for j, r in enumerate(rows):
            for i, ch in enumerate(r):
                if ch == "1":
                    cv.rect(x + i * sc, y + j * sc, sc, sc, c)
    if face in ("pat", "chin", "belly", "eat"):
        for k, (hx, hy) in enumerate(((4, 0), (22, -2 if beat else 0), (40, 4))):
            sprite(HEART, ox + hx * U, oy + hy * U - 2, PINK, 1 if k != 1 else 2)
    if face == "full":
        draw_text(cv, "NO", ox + 24 * U, oy + 2, 1, GRAY)
    if face in ("hiss", "bite"):
        draw_text(cv, "!", ox + 24 * U, oy + 2, 2, RED)
    if face == "angry" and beat:
        draw_text(cv, "#", ox + 24 * U, oy + 4, 1, RED) if "#" in FONT else None

SKIN = (255, 214, 180)

def _hand_cells():
    """Cartoon hand, fingers pointing up: 11 wide x 9 tall (True = skin)."""
    g = [[False] * 11 for _ in range(9)]
    for fx, top in ((0, 2), (3, 0), (6, 0), (9, 2)):
        for y in range(top, 5):
            for x in (fx, fx + 1):
                if x < 11: g[y][x] = True
    for y in range(4, 9):
        for x in range(0, 11):
            g[y][x] = True
    g[8][0] = g[8][10] = False
    return g

def draw_hand(cv, kind, beat):
    """A hand at the touched spot: pat = from above (bobs), feed = from the left holding a fish,
    belly = from below, chin = from below, under the chin (wiggles)."""
    if not kind:
        return
    base = _hand_cells()
    wob = 3 if beat else 0
    if kind == "pat":
        g, x, y = [row[:] for row in reversed(base)], 51, 17 + wob           # fingers down, on the head
    elif kind == "feed":
        g = [[base[8 - x][y] for x in range(9)] for y in range(11)]            # fingers right
        x, y = 23 + wob, 44
    elif kind == "belly":
        g, x, y = base, 76 + (wob - 1), 61
    else:                                                                      # chin
        g, x, y = base, 51 + (wob - 1), 61
    h, w = len(g), len(g[0])
    for j in range(-1, h + 1):                                                 # outline, then skin
        for i in range(-1, w + 1):
            inside = 0 <= j < h and 0 <= i < w and g[j][i]
            if inside:
                continue
            if any(0 <= j + dj < h and 0 <= i + di < w and g[j + dj][i + di] for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                cv.rect(x + i, y + j, 1, 1, OUT)
    for j in range(h):
        for i in range(w):
            if g[j][i]:
                cv.rect(x + i, y + j, 1, 1, SKIN)
    if kind == "feed":                                                         # fish held at the mouth
        for j, r in enumerate(("0110000", "1111101", "0110011")):
            for i, ch in enumerate(r):
                if ch == "1":
                    cv.rect(x + w + 1 + i, y + 3 + j, 1, 1, YEL)

LABEL = {"happy": "HAPPY", "calm": "CALM", "sad": "SAD", "hungry": "HUNGRY", "angry": "ANGRY", "pat": "PURR",
         "chin": "PURR", "belly": "PURR", "eat": "YUM", "full": "FULL", "hiss": "HISS", "bite": "OUCH"}

def render(s):
    cv = Canvas()
    L, R = X0 + 2, X1 - 2
    mood = s["mood"]
    col = RED if mood < 30 else YEL if mood < 60 else (90, 230, 140)
    draw_text(cv, "MOOD", L, 3, 1, GRAY)
    draw_num(cv, mood, L + 28, 1, 2, col)
    cv.rect(L + 28 + 3 * 8 + 2, 2, 1, 1, BLACK)
    # mood bar
    cv.rect(X0 + 1, 12, X1 - X0 - 1, 3, DIM)
    cv.rect(X0 + 1, 12, int((X1 - X0 - 1) * mood / 100), 3, col)
    draw_cat(cv, X0 + 14, 17, s["face"], s["beat"])
    draw_hand(cv, s.get("hand", ""), s["beat"])
    # status line + food bar
    draw_text(cv, LABEL.get(s["face"], ""), L, 79, 1, RED if s["angry"] else WHITE)
    cv.rect(R - 36, 81, 36, 3, DIM)
    cv.rect(R - 36, 81, int(36 * s["food"] / 100), 3, YEL if s["food"] > 30 else RED)
    draw_text(cv, "FOOD", R - 36 - 26, 79, 1, GRAY)
    return cv

# ---------------------------------------------------------------- MCP link
def find_exe(arg):
    cands = [arg or "", os.environ.get("ROG_MCP_EXE", "")]
    cands += sorted(glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None

class Link:
    tool = "display_show_image"            # service 1.0.0.4+; older versions call it show_image
    def __init__(self, exe):
        self.p = subprocess.Popen([exe, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-cat", "version": "1"}}})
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
    ap.add_argument("--exe"); ap.add_argument("--preview"); ap.add_argument("--sim", action="store_true")
    ap.add_argument("--fast", action="store_true"); ap.add_argument("--selftest", type=int, default=0)
    a = ap.parse_args()
    if a.sim:
        clk = FakeClock(); c = Cat(clk, random.Random(3))
        print("start", c.snapshot())
        clk.t += 130; print("after 130 s idle:", c.snapshot())
        for k in ("pat", "pat", "chin", "feed", "chin", "pat"):
            clk.t += 3; c.touch(k); s = c.snapshot(); print(k, "->", s["mood"], s["face"], "angry" if s["angry"] else "")
        clk.t += 400; print("after 400 s more:", c.snapshot())
        return
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        for face in LABEL:
            for beat in (0,):
                s = dict(mood={"sad": 22, "angry": 12, "hungry": 38, "hiss": 14, "bite": 18}.get(face, 82),
                         food=20 if face == "hungry" else 70, face=face, angry=face in ("angry", "hiss", "bite"), beat=beat,
                         hand={"pat": "pat", "chin": "chin", "belly": "belly", "eat": "feed", "full": "feed",
                               "hiss": "pat", "bite": "belly"}.get(face, ""))
                render(s).save_png(os.path.join(a.preview, "cat_%s.png" % face))
        return
    exe = find_exe(a.exe)
    if not exe:
        print("ROG MCP Service.exe not found. Pass --exe PATH."); raise SystemExit(2)
    cat = Cat(speed=10.0 if a.fast else 1.0)
    cat.load()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_cat_"), "frame.bmp")
    link = Link(exe)
    if not a.selftest:
        start_keyboard_hook(cat)
        print("Running. F9 pat, F10 feed, F11 belly, F12 chin, Ctrl+Alt+Q quit.")
    last, n, last_save = None, 0, time.time()
    try:
        while not quit_pressed():
            s = cat.snapshot()
            if s != last:
                render(s).save_bmp(frame)
                ok, text = link.show(frame)
                if ok:
                    last = s
                else:
                    print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
                n += 1
                if a.selftest and n >= a.selftest:
                    print("selftest ok"); break
            else:
                time.sleep(0.1)
            if time.time() - last_save > 30:
                cat.save(); last_save = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        cat.save(); link.close()

if __name__ == "__main__":
    main()
