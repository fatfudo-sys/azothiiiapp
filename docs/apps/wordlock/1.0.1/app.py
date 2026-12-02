"""ROG AZOTH II Word Lock -- crack the five-letter code word in six tries.

Type a five-letter word and press Enter. Each letter is then marked: a filled block means right letter in the
right place, a hollow box means the letter is in the word but elsewhere, a dim letter is not in the word.
There is one DAILY word per date (the same for everyone); after it you can keep playing PRACTICE rounds.
Your streak and results are saved.
Keys: while it runs, A-Z, Enter and Backspace are swallowed (other programs do not receive them).
  F9 new practice round   F10 pause: gives the letter keys back to other programs until you press F10 again
  F12 quit   (keys pressed together with Ctrl or Alt are never swallowed)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "wordlock"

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
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}
KEYS.update({0x0D: "ENTER", 0x08: "BACK", 0x78: "F9", 0x79: "F10"})
REPEAT = (0x08,)
TRIES = 6

WORDS = """
about above actor acute admit adopt adult after again agent agree ahead alarm album alert alike alive allow alone
along alter among anger angle angry apart apple apply arena argue arise array aside asset audio audit avoid award
aware badly baker basic basis beach began begin being below bench birth black blame blank blast blend bless blind
block blood board boost booth bound brain brand bread break breed brief bring broad broke brown build built buyer
cable carry catch cause chain chair chart chase cheap check chest chief child chose civil claim class clean clear
click clock close coach coast could count court cover craft crash cream crime cross crowd crown curve cycle daily
dance death debut delay depth doubt dozen draft drama drawn dream dress drill drink drive drove eager early earth
eight elite empty enemy enjoy enter entry equal error event every exact exist extra faith false fault fiber field
fifth fifty fight final first flash fleet floor fluid focus force forth forty forum found frame fraud fresh front
fruit fully funny giant given glass globe grace grade grand grant grass great green gross group grown guard guess
guest guide happy heart heavy hence horse hotel house human ideal image index inner input issue joint judge known
label large laser later laugh layer learn lease least leave legal level light limit local logic loose lower lucky
lunch magic major maker march match maybe mayor meant media metal might minor minus model money month moral motor
mount mouse mouth movie music never newly night noise north novel nurse occur ocean offer often order other ought
paint panel paper party peace phase phone photo piece pilot pitch place plain plane plant plate point pound power
press price pride prime print prior prize proof proud prove queen quick quiet quite radio raise range rapid ratio
reach ready refer right rival river robin rough round route royal rural scale scene scope score sense serve seven
shall shape share sharp sheet shelf shell shift shirt shock shoot short shown sight since sixth sixty skill sleep
slide small smart smile smoke solid solve sorry sound south space spare speak speed spend spent split spoke sport
staff stage stake stand start state steam steel stick still stock stone stood store storm story strip stuck study
stuff style sugar suite super sweet table taken taste teach teeth thank theft their theme there these thick thing
think third those three threw throw tight tired title today topic total touch tough tower track trade train treat
trend trial tried truck truly trust truth twice under union unity until upper upset urban usage usual valid value
video virus visit vital voice waste watch water wheel where which while white whole whose woman women world worry
worse worst worth would wound write wrong wrote yield young youth zebra pizza lemon mango grape peach melon berry
honey toast salad pasta spice sauce juice candy cocoa tiger eagle shark whale snake sheep camel panda koala otter
robot pixel piano flute tempo opera cloud sunny rainy windy frost flame spark shade couch towel brush broom brake
pedal metro ferry canoe kayak chess quest bonus sword armor arrow dwarf witch ghost fairy angel jewel pearl amber
coral ivory olive lilac tulip daisy lotus maple cedar birch grove cliff delta oasis lunar solar comet orbit quark
joker kebab sushi curry bagel donut fudge mocha latte chili onion bacon steak wafer brave witty jolly merry loyal
noble swift agile vivid crisp fuzzy shiny dusty rusty misty foggy snowy sandy rocky climb crawl fetch float glide
greet shout skate spell swing trace email login modem debug stack queue macro cache clone merge parse patch proxy
query reset token
""".split()
WORDS = [w.upper() for w in dict.fromkeys(WORDS)]
random.Random(708).shuffle(WORDS)                 # a fixed order: the daily word is the same on every PC

def marks(guess, target):
    """Per letter: 2 = right place, 1 = in the word elsewhere, 0 = not in the word (each target letter counts once)."""
    out = [2 if g == t else 0 for g, t in zip(guess, target)]
    rest = [t for g, t in zip(guess, target) if g != t]
    for i, g in enumerate(guess):
        if not out[i] and g in rest:
            out[i] = 1
            rest.remove(g)
    return out

def daily_word(day):
    return WORDS[day % len(WORDS)]

class App:
    def __init__(self, today=lambda: datetime.date.today().toordinal(), persist=True, rng=None):
        self.today, self.persist, self.rng = today, persist, rng or random.Random()
        d = {"day": 0, "guesses": [], "streak": 0, "last_win": 0, "played": 0, "wins": 0}
        self.s = load_settings(d) if persist else d
        self.paused = False
        self._daily()
    def start(self): pass
    def stop(self):
        typing_paused.clear()
    def _daily(self):
        day = self.today()
        if self.s["day"] != day or not all(isinstance(g, str) and len(g) == 5 and g.isalpha() for g in self.s["guesses"]):
            self.s["day"], self.s["guesses"] = day, []
        self.mode, self.target, self.cur, self.msg = "DAILY", daily_word(day), "", ""
        self.guesses = [g.upper() for g in self.s["guesses"][:TRIES]]
        self.over = bool(self.guesses) and (self.guesses[-1] == self.target or len(self.guesses) >= TRIES)
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        if key == "F10":
            self.paused = not self.paused
            (typing_paused.set if self.paused else typing_paused.clear)()
        elif self.paused:
            return
        elif key == "F9":
            if self.mode == "DAILY" and not self.over:
                self.msg = "FINISH DAILY"
            else:
                self.mode, self.target = "PRACTICE", self.rng.choice(WORDS)
                self.guesses, self.cur, self.over, self.msg = [], "", False, ""
        elif self.over:
            return
        elif key == "BACK":
            self.cur, self.msg = self.cur[:-1], ""
        elif key == "ENTER":
            if len(self.cur) < 5:
                self.msg = "5 LETTERS"
                return
            self.guesses.append(self.cur)
            won = self.cur == self.target
            self.cur, self.msg = "", ""
            self.over = won or len(self.guesses) >= TRIES
            if self.mode == "DAILY":
                self.s["guesses"] = list(self.guesses)
                if self.over:
                    self.s["played"] += 1
                    if won:
                        self.s["wins"] += 1
                        self.s["streak"] = self.s["streak"] + 1 if self.s["last_win"] == self.s["day"] - 1 else 1
                        self.s["last_win"] = self.s["day"]
                    else:
                        self.s["streak"] = 0
                self._save()
        elif len(key) == 1 and len(self.cur) < 5:
            self.cur, self.msg = self.cur + key, ""
    def snapshot(self):
        if self.mode == "DAILY" and self.today() != self.s["day"]:
            self._daily()                                      # a new day began while the app was running
        rows = [(g, marks(g, self.target)) for g in self.guesses]
        best = {}
        for g, m in rows:
            for ch, v in zip(g, m):
                best[ch] = max(best.get(ch, 0), v)
        won = bool(self.guesses) and self.guesses[-1] == self.target
        return dict(rows=rows, cur=self.cur, mode=self.mode, over=self.over, won=won, paused=self.paused,
                    letters=sorted(best.items()), msg=self.msg, answer=self.target if self.over and not won else "",
                    streak=self.s["streak"], wins=self.s["wins"], played=self.s["played"])

HIT, NEAR, MISS = (80, 210, 255), (255, 120, 220), (70, 70, 80)
CELL = 12

def render(s):
    cv = Canvas()
    for r in range(TRIES):                                     # the six rows of the lock
        y = 2 + r * CELL
        for c in range(5):
            x = L + c * CELL
            if r < len(s["rows"]):
                ch, m = s["rows"][r][0][c], s["rows"][r][1][c]
                if m == 2:
                    cv.rect(x, y, 11, 11, HIT); draw_text(cv, ch, x + 3, y + 2, 1, BLACK)
                elif m == 1:
                    cv.frame(x, y, 11, 11, NEAR); draw_text(cv, ch, x + 3, y + 2, 1, NEAR)
                else:
                    draw_text(cv, ch, x + 3, y + 2, 1, MISS)
            elif r == len(s["rows"]) and not s["over"]:
                if c < len(s["cur"]):
                    draw_text(cv, s["cur"][c], x + 3, y + 2, 1, WHITE)
                cv.rect(x + 1, y + 10, 9, 1, AMBER if c == len(s["cur"]) else GRAY)
            else:
                cv.rect(x + 5, y + 5, 1, 1, DIM)
    msg = s["msg"] or ("SOLVED!" if s["won"] else "WAS " + s["answer"] if s["answer"] else "TYPE WORD")
    draw_text(cv, msg[:12 if s["msg"] else 9], L, 77, 1, HIT if s["won"] else NEAR if s["answer"] or s["msg"] else GRAY)
    x0 = L + 5 * CELL + 6                                      # right-hand panel
    draw_text(cv, "WORDLOCK", x0, 2, 1, AMBER)
    draw_text(cv, s["mode"], x0, 12, 1, GRAY)
    if s["paused"]:
        draw_text(cv, "PAUSED", x0, 30, 1, WHITE)
        draw_text(cv, "KEYS ARE", x0, 44, 1, GRAY); draw_text(cv, "FREE", x0, 53, 1, GRAY)
        draw_text(cv, "F10 PLAY", x0, 70, 1, AMBER)
    elif s["over"]:
        draw_text(cv, "STREAK", x0, 26, 1, GRAY); draw_text(cv, str(s["streak"]), x0, 35, 1, WHITE)
        draw_text(cv, "WON", x0, 47, 1, GRAY); draw_text(cv, "%d/%d" % (s["wins"], s["played"]), x0, 56, 1, WHITE)
        draw_text(cv, "F9 MORE", x0, 70, 1, AMBER)
    else:
        draw_text(cv, "TRY %d/%d" % (len(s["rows"]) + 1, TRIES), x0, 22, 1, WHITE)
        known = dict(s["letters"])
        for i in range(26):                                    # the alphabet, coloured by what is known so far
            ch = chr(65 + i)
            v = known.get(ch)
            draw_text(cv, ch, x0 + (i % 7) * 7, 36 + (i // 7) * 10, 1,
                      GRAY if v is None else HIT if v == 2 else NEAR if v == 1 else DIM)
        if not s["msg"]:
            rtext(cv, "F10 PAUSE", R, 77, 1, DIM)
    return cv

def previews():
    def game(target, guesses, cur=""):
        a = App(lambda: 0, persist=False)
        a.target, a.guesses, a.cur = target, list(guesses), cur
        a.over = bool(guesses) and (guesses[-1] == target or len(guesses) >= TRIES)
        return a
    one = game("ROBOT", ["STAGE", "MOUTH"], "ROB").snapshot()
    two = game("PIXEL", ["CRANE", "SPOIL", "PIXEL"])
    two.s.update(streak=4, wins=12, played=15)
    three = game("LEMON", ["TRAIN", "CLOUD", "MONEY", "MELON", "DEMON", "FELON"])
    three.s.update(streak=0, wins=12, played=16)
    return [("1_playing.png", one), ("2_solved.png", two.snapshot()), ("3_missed.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("word list is clean", [w for w in WORDS if len(w) != 5 or not w.isalpha() or not w.isupper()], [])
    check("word list is big enough and has no repeats", (len(WORDS) >= 500, len(set(WORDS)) == len(WORDS)), (True, True))
    check("marks 1", marks("PAPER", "APPLE"), [1, 1, 2, 1, 0])
    check("marks 2", marks("FLOOR", "ROBOT"), [0, 0, 1, 2, 1])
    check("marks 3 (a letter counts once)", marks("LLAMA", "ALLOY"), [1, 2, 1, 0, 0])
    check("marks solved", marks("ROBOT", "ROBOT"), [2] * 5)
    check("daily word is fixed per day", (daily_word(739587), daily_word(739587) == daily_word(739587 + len(WORDS))),
          (WORDS[739587 % len(WORDS)], True))
    day = [100]
    a = App(lambda: day[0], persist=False, rng=random.Random(1))
    target = a.target
    wrong = next(w for w in WORDS if w != target)
    for ch in wrong[:3]: a.on_key(ch)
    a.on_key("ENTER")
    check("short word is refused", (len(a.guesses), a.msg), (0, "5 LETTERS"))
    a.on_key("BACK"); a.on_key(wrong[2]); a.on_key(wrong[3]); a.on_key(wrong[4]); a.on_key("Z"); a.on_key("ENTER")
    check("a guess is entered", a.guesses, [wrong])
    a.on_key("F9")
    check("no practice before the daily is done", (a.mode, a.msg), ("DAILY", "FINISH DAILY"))
    a.on_key("F10"); a.on_key("A")
    check("paused: letters are ignored and released", (a.cur, typing_paused.is_set()), ("", True))
    a.on_key("F10")
    check("resumed", typing_paused.is_set(), False)
    for ch in target: a.on_key(ch)
    a.on_key("ENTER")
    s = a.snapshot()
    check("solved", (s["won"], s["over"], s["streak"], s["wins"], s["played"]), (True, True, 1, 1, 1))
    a.on_key("A")
    check("no typing after the end", a.cur, "")
    a.on_key("F9")
    check("practice starts", (a.mode, a.guesses, a.over), ("PRACTICE", [], False))
    for _ in range(TRIES):
        for ch in next(w for w in WORDS if w != a.target): a.on_key(ch)
        a.on_key("ENTER")
    s = a.snapshot()
    check("lost after six tries, answer shown, daily stats untouched", (s["over"], s["won"], s["answer"], s["played"]),
          (True, False, a.target, 1))
    day[0] = 101
    a.on_key("F9")                                             # practice again, then a new day arrives
    a.mode = "DAILY"
    s = a.snapshot()
    check("new day gives a new daily", (a.s["day"], s["rows"], s["over"]), (101, [], False))
    for ch in a.target: a.on_key(ch)
    a.on_key("ENTER")
    check("streak continues on the next day", a.s["streak"], 2)
    day[0] = 105; a.snapshot()
    for _ in range(TRIES):
        for ch in next(w for w in WORDS if w != a.target): a.on_key(ch)
        a.on_key("ENTER")
    check("a lost daily resets the streak", (a.s["streak"], a.s["played"], a.s["wins"]), (0, 3, 2))
    for _, sn in previews():
        render(sn)
    print("wordlock sim:", "ok" if ok else "FAILED")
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
