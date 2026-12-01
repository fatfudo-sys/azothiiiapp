"""ROG AZOTH II typing game.

The keyboard screen shows a word; type it before the time bar runs out, then the next word appears.
Endless: there is no game over -- a timed-out word is just skipped. Live score, KPS (keys/second over
the last 3 s), MAX KPS and accuracy are shown. Needs Windows + Python 3 (stdlib only) + screen in
Custom Widget mode.

Space = start / reset score and KPS, Esc = quit. Letter keys are swallowed system-wide while the game runs
(so they don't type into other windows); Ctrl/Alt combos still pass through.
Note: the screen refreshes only ~1.8x/s (HID speed), so the display lags your typing by ~0.5 s;
the timer itself runs in real time, and LAG below adds that delay to every word's limit.
"""
import argparse, ctypes, ctypes.wintypes as wt, json, os, random, struct, subprocess, tempfile, threading, time

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139          # safe area; the 21 px / 20 px on each side stay black
LAG = 0.6                 # seconds added to every word's limit to cover display delay

WORDS = {
    3: "CAT DOG SUN SKY RUN FLY BOX KEY MAP CUP JAM FOX ICE LAB NET OWL PIG RED TOP WIN".split(),
    4: "GAME TYPE FAST KEYS JUMP FIRE WAVE BLUE MOON STAR WIND ROCK LION COOL DARK GOLD".split(),
    5: "ROBOT LASER SPEED POWER TYPED QUICK SHIFT ARMOR GHOST FLAME NINJA STORM CYBER PIXEL".split(),
    6: "KEYCAP SCREEN ATTACK DRAGON ZOMBIE ROCKET SHADOW FROZEN TURBOS".split(),
    7: "RAINBOW MONSTER CAPTAIN WARRIOR HUNTERS MACHINE PHANTOM".split(),
    8: "KEYBOARD OVERLORD GALACTIC DARKNESS".split(),
}

KPS_WINDOW = 3.0         # seconds of recent keystrokes used for the live KPS

def pick_word():
    return random.choice(WORDS[random.choice((3, 4, 4, 5, 5, 6))])

def time_limit(word):
    return 2.0 + 0.6 * len(word) + LAG

# ---------------------------------------------------------------- game logic
class Game:
    """Endless: no game over. A word that runs out of time is skipped (no points)."""
    def __init__(self):
        self.lock = threading.Lock()
        self.state = "ready"
        self.reset()
    def reset(self):
        self.score, self.words, self.missed = 0, 0, 0
        self.presses, self.hits = 0, 0          # all letter keys / correct letters
        self.log = []                           # monotonic timestamps of recent keystrokes
        self.t0 = None                          # first keystroke of this session
        self.max_kps = 0.0
        self.typed, self.word, self.deadline, self.limit = 0, "TYPE", 0.0, 1.0
        self.flash, self.flash_kind = 0.0, ""
    def start(self):
        with self.lock:
            self.reset(); self.state = "play"; self._next_word(time.monotonic())
    def _next_word(self, now):
        self.word = pick_word(); self.typed = 0
        self.limit = time_limit(self.word); self.deadline = now + self.limit
    def _kps(self, now):
        self.log = [t for t in self.log if now - t <= KPS_WINDOW]
        if self.t0 is None or not self.log:
            return 0.0
        span = max(1.0, min(KPS_WINDOW, now - self.t0))
        return len(self.log) / span
    def key(self, ch):
        now = time.monotonic()
        with self.lock:
            self._tick(now)
            if self.state != "play":
                return
            if self.t0 is None:
                self.t0 = now
            self.log.append(now); self.presses += 1
            if ch == self.word[self.typed]:
                self.hits += 1; self.typed += 1
                if self.typed == len(self.word):
                    self.score += len(self.word) * 10 + int(max(0, self.deadline - now) * 5)
                    self.words += 1; self.flash, self.flash_kind = now, "OK"
                    self._next_word(now)
            if self.t0 is not None and now - self.t0 >= 1.0:
                self.max_kps = max(self.max_kps, self._kps(now))
    def _tick(self, now):
        if self.state == "play" and now >= self.deadline:
            self.missed += 1; self.flash, self.flash_kind = now, "MISS"
            self._next_word(now)
    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            self._tick(now)
            return dict(state=self.state, score=self.score, word=self.word, typed=self.typed,
                        frac=max(0.0, min(1.0, (self.deadline - now) / self.limit)) if self.state == "play" else 0.0,
                        kps=self._kps(now), max_kps=self.max_kps, words=self.words,
                        acc=int(100 * self.hits / self.presses) if self.presses else 100,
                        flash=self.flash_kind if (now - self.flash) < 0.8 else "")

# ---------------------------------------------------------------- input (low-level keyboard hook)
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
            down = wparam in (0x100, 0x104)
            up = wparam in (0x101, 0x105)
            if not (k.flags & 0x10):  # ignore injected keys
                vk = k.vkCode
                if down and vk == 0x1B:
                    quit_flag.set()
                elif down and vk == 0x20:
                    if vk not in held:        # ignore auto-repeat
                        game.start()          # start, or reset the score / KPS
                    held.add(vk)
                elif up and vk == 0x20:
                    held.discard(vk)
                elif 0x41 <= vk <= 0x5A:
                    modded = (user32.GetAsyncKeyState(0x11) & 0x8000) or (user32.GetAsyncKeyState(0x12) & 0x8000)
                    if not modded:
                        if down:
                            if vk not in held:  # a held key's auto-repeat is not a new keystroke
                                game.key(chr(vk))
                            held.add(vk)
                        elif up:
                            held.discard(vk)
                        if down or up:
                            return 1  # swallow letters while the game runs
        return user32.CallNextHookEx(None, n, wparam, lparam)
    cb = HOOKPROC(proc)

    def run():
        hook = user32.SetWindowsHookExW(13, cb, kernel32.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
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
DIG = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
       "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111"}

def text_width(s, sc):
    return len(s) * 6 * sc - sc if s else 0
def draw_text(cv, s, x, y, sc, color):
    """s may contain letters; color is one color or a list per char."""
    for i, ch in enumerate(s):
        c = color[i] if isinstance(color, list) else color
        bits = FONT.get(ch)
        if bits:
            for j, b in enumerate(bits):
                if b == "1":
                    cv.rect(x + (j % 5) * sc, y + (j // 5) * sc, sc, sc, c)
        x += 6 * sc
def draw_num(cv, n, x, y, sc, c):
    for ch in str(n):
        for i, b in enumerate(DIG[ch]):
            if b == "1":
                cv.rect(x + (i % 3) * sc, y + (i // 3) * sc, sc, sc, c)
        x += 4 * sc
def num_width(n, sc):
    return len(str(n)) * 4 * sc - sc

WHITE, GREEN, YELLOW, RED, CYAN, GRAY, DIM = ((255, 255, 255), (80, 255, 120), (255, 220, 60), (255, 70, 70),
                                              (80, 220, 255), (90, 90, 90), (50, 50, 50))
CX = (X0 + X1) // 2

def render(s):
    cv = Canvas()
    if s["state"] == "ready":
        draw_text(cv, "TYPING", CX - text_width("TYPING", 3) // 2, 14, 3, CYAN)
        draw_text(cv, "KPS", CX - text_width("KPS", 3) // 2, 40, 3, CYAN)
        draw_text(cv, "SPACE", CX - text_width("SPACE", 2) // 2, 68, 2, YELLOW)
        return cv
    # playing (endless: no game over)
    L, R = X0 + 2, X1 - 2
    draw_text(cv, "SCORE", L, 2, 1, GRAY); draw_text(cv, "KPS", R - text_width("KPS", 1), 2, 1, GRAY)
    draw_num(cv, s["score"], L, 12, 2, YELLOW)
    kps = "%.1f" % s["kps"]
    draw_dec(cv, kps, R - dec_width(kps, 2), 12, 2, CYAN)
    word, t = s["word"], s["typed"]
    sc = 2
    cols = [GREEN if i < t else YELLOW if i == t else WHITE for i in range(len(word))]
    x, y = CX - text_width(word, sc) // 2, 34
    draw_text(cv, word, x, y, sc, cols)
    if t < len(word):
        cv.rect(x + t * 6 * sc, y + 7 * sc + 2, 5 * sc, 2, YELLOW)
    if s["flash"]:
        draw_text(cv, s["flash"], CX - text_width(s["flash"], 1) // 2, 24, 1, GREEN if s["flash"] == "OK" else RED)
    f = s["frac"]
    color = GREEN if f > 0.5 else YELLOW if f > 0.25 else RED
    cv.rect(X0, 58, X1 - X0 + 1, 6, DIM)
    cv.rect(X0, 58, int((X1 - X0 + 1) * f), 6, color)
    mx = "%.1f" % s["max_kps"]
    draw_text(cv, "MAX", L, 72, 1, GRAY); draw_dec(cv, mx, L + text_width("MAX", 1) + 5, 73, 1, WHITE)
    acc = str(s["acc"])
    nx = R - num_width(acc, 1)
    draw_num(cv, acc, nx, 73, 1, WHITE)
    draw_text(cv, "ACC", nx - 4 - text_width("ACC", 1), 72, 1, GRAY)
    return cv

def dec_width(s, sc):
    return sum(2 * sc if ch == "." else 4 * sc for ch in s) - sc
def draw_dec(cv, s, x, y, sc, c):
    for ch in s:
        if ch == ".":
            cv.rect(x, y + 4 * sc, sc, sc, c); x += 2 * sc
        else:
            draw_num(cv, ch, x, y, sc, c); x += 4 * sc

# ---------------------------------------------------------------- MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-typing", "version": "1"}}})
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
    ap.add_argument("--selftest", type=int, default=0, help="N frames, scripted typing, no keyboard hook")
    ap.add_argument("--preview", help="save a PNG-able BMP of each screen state to this folder and exit (no keyboard)")
    a = ap.parse_args()
    game = Game()
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        render(game.snapshot()).save_bmp(os.path.join(a.preview, "ready.bmp"))
        game.start(); game.key(game.word[0])
        render(game.snapshot()).save_bmp(os.path.join(a.preview, "play.bmp"))
        for _ in range(12):                      # type fast: fills score / KPS / MAX
            game.key(game.word[game.typed]); time.sleep(0.12)
        game.key("Q")                            # one wrong key
        render(game.snapshot()).save_bmp(os.path.join(a.preview, "stats.bmp"))
        return
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_typing_"), "frame.bmp")
    link = Link()
    if not a.selftest:
        start_keyboard_hook(game)
        print("Running. Space = start/restart, Esc = quit.")
    else:
        game.start()
    frames = 0
    try:
        while not quit_flag.is_set():
            if a.selftest and game.state == "play" and random.random() < 0.7:
                game.key(game.word[game.typed])      # scripted perfect typist
            render(game.snapshot()).save_bmp(frame)
            ok, text = link.show(frame)
            if not ok:
                print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
            frames += 1
            if a.selftest and frames >= a.selftest:
                print("selftest ok, frames:", frames, "score:", game.score, "words:", game.words); break
    except KeyboardInterrupt:
        pass
    finally:
        link.close()

if __name__ == "__main__":
    main()
