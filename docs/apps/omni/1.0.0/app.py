"""ROG OMNI raising game for the ROG AZOTH II keyboard screen (160x86, safe area 119x86 at x=21..139).

Goal: raise OMNI into a super gamer (FPS pro, LoL pro, or beat FAKER) in 360 days.
Windows + Python 3 (stdlib only) + keyboard screen in Custom Widget mode.

How to play (letters/digits are swallowed system-wide while it runs; F12 pauses so you can type elsewhere):
  * Every key you type feeds OMNI resources: any key = +1 AP, top row QWERTYUIOP = +2 $, home row ASDFGHJKL = +2 STA,
    bottom row ZXCVBNM = +2 AP.  When AP is enough, OMNI decides by himself: TRAIN / WORK / REST / SOCIAL
    (each action = 1 day).   F1..F4 force TRAIN / WORK / REST / SOCIAL, Enter = "decide now".
  * Type words with feelings (LOVE, HATE, MONEY, SLEEP, CRY, WOW, PIZZA, GG ...  120+ of them) and OMNI changes his
    face (and mood / stats a little).  Space = poke OMNI (random face), Backspace = pat him (stress down).
  * Matches vs gaming brands (RAZER, LOGITECH, STEELSERIES ... FAKER): mash keys during each 6 s round to boost power.
  * Exams, story days, random events, 10 endings.  Time only moves when OMNI acts, so there is no real-time limit.
Title: 1=FPS  2=LOL  3=FAKER starts a new run, C continues a saved run.  Esc quits.  Progress is saved to
azoth_omni_save.json next to this script.
"""
import argparse, collections, ctypes, ctypes.wintypes as wt, json, math, os, random, struct, subprocess, tempfile
import threading, time, zlib

import glob as _glob, os as _os
# ROG MCP Service: ROG_MCP_EXE env var wins, otherwise look for the install pack in any user's Downloads folder.
EXE = _os.environ.get("ROG_MCP_EXE") or next(iter(sorted(
    _glob.glob(r"C:\Users\*\Downloads\ROG_MCP*\**\ROG MCP Service.exe", recursive=True), reverse=True)), "")
MODEL = "M708"
W, H = 160, 86
X0, X1 = 21, 139
SAVE_PATH = os.path.join(os.environ.get("AZOTH_DATA") or os.path.dirname(os.path.abspath(__file__)), "azoth_omni_save.json")

# ------------------------------------------------------------------ canvas
PAL = {"r": (255, 70, 50), "y": (255, 225, 70), "k": (255, 120, 180), "p": (130, 90, 210), "g": (150, 150, 165),
       "w": (255, 255, 255), "+": (80, 220, 255), "G": (80, 255, 120), "o": (255, 150, 40)}
MAINC = {"W": (255, 255, 255), "P": (255, 120, 180), "G": (80, 255, 120), "Y": (255, 225, 70), "R": (255, 70, 60),
         "C": (80, 220, 255), "O": (255, 150, 40), "V": (170, 110, 255), "B": (90, 150, 255)}
WHITE, GRAY, DIM, YELLOW, CYAN, GREEN, RED = ((255, 255, 255), (110, 110, 120), (38, 38, 46), (255, 225, 70),
                                              (80, 220, 255), (80, 255, 120), (255, 70, 60))


class Canvas:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def pset(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i], self.px[i + 1], self.px[i + 2] = c

    def rect(self, x, y, w, h, c):
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        chunk = bytes(c) * (x1 - x0)
        for yy in range(max(0, y), min(self.h, y + h)):
            i = (yy * self.w + x0) * 3
            self.px[i:i + len(chunk)] = chunk

    def bitmap(self, rows, x, y, main=(255, 255, 255), mirror=False):
        for r, row in enumerate(rows):
            if mirror:
                row = row[::-1]
            for k, ch in enumerate(row):
                if ch != ".":
                    self.pset(x + k, y + r, main if ch == "#" else PAL.get(ch, main))

    def ellipse(self, cx, cy, rx, ry, colorfn):
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            if abs(dy) > 1:
                continue
            hw = rx * math.sqrt(1 - dy * dy)
            for x in range(int(round(cx - hw)), int(round(cx + hw)) + 1):
                self.pset(x, y, colorfn(x, y))

    def save_bmp(self, path):
        rows = []
        for y in range(self.h - 1, -1, -1):
            r = bytearray(self.px[y * self.w * 3:(y + 1) * self.w * 3])
            r[0::3], r[2::3] = r[2::3], r[0::3]
            rows.append(bytes(r))
        data = b"".join(rows)
        hdr = b"BM" + struct.pack("<IHHI", 54 + len(data), 0, 0, 54)
        dib = struct.pack("<IiiHHIIiiII", 40, self.w, self.h, 1, 24, 0, len(data), 2835, 2835, 0, 0)
        with open(path + ".tmp", "wb") as f:
            f.write(hdr + dib + data)
        os.replace(path + ".tmp", path)

    def save_png(self, path, scale=4):
        raw = bytearray()
        for y in range(self.h):
            row = self.px[y * self.w * 3:(y + 1) * self.w * 3]
            line = b"\x00" + b"".join(bytes(row[x * 3:x * 3 + 3]) * scale for x in range(self.w))
            raw += line * scale

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w * scale, self.h * scale, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))
        with open(path, "wb") as f:
            f.write(png)


# ------------------------------------------------------------------ font (5x7 letters, 3x5 digits/symbols)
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
G3 = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
      "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
      "8": "111101111101111", "9": "111101111001111",
      "+": "000010111010000", "-": "000000111000000", ".": "000000000000010", ":": "000010000010000",
      "/": "001001010100100", "!": "010010010000010", "?": "111001010000010", "$": "011110010011110",
      "%": "101001010100101", "x": "000101010101000", "*": "101010111010101"}


def adv(ch):
    return 6 if ch in FONT else 4


def text_w(s, sc=1):
    return sum(adv(c) for c in s) * sc - sc if s else 0


def draw_text(cv, s, x, y, c, sc=1):
    for ch in s.upper():
        if ch in FONT:
            bits, w, yo = FONT[ch], 5, 0
        elif ch in G3:
            bits, w, yo = G3[ch], 3, sc
        else:
            x += adv(ch) * sc
            continue
        for j, b in enumerate(bits):
            if b == "1":
                cv.rect(x + (j % w) * sc, y + yo + (j // w) * sc, sc, sc, c)
        x += adv(ch) * sc


def draw_center(cv, s, cx, y, c, sc=1):
    draw_text(cv, s, cx - text_w(s, sc) // 2, y, c, sc)


def draw_right(cv, s, rx, y, c, sc=1):
    draw_text(cv, s, rx - text_w(s, sc), y, c, sc)


def draw_bar(cv, x, y, w, h, frac, color):
    cv.rect(x, y, w, h, DIM)
    cv.rect(x, y, int(round(w * max(0.0, min(1.0, frac)))), h, color)


# ------------------------------------------------------------------ faces (24x16 screen on OMNI's helmet)
EYES = {
    "serious": [".....", "##...", ".###.", "..###", "....."],
    "angry": ["##...", "###..", ".###.", "..###", "....."],
    "sad": [".....", "..###", ".###.", "##...", "....."],
    "line": [".....", ".....", "#####", ".....", "....."],
    "dot": [".....", ".###.", ".###.", ".###.", "....."],
    "big": [".###.", "#####", "#####", "#####", ".###."],
    "happy": [".....", ".###.", "#...#", ".....", "....."],
    "smile": [".....", "#...#", ".###.", ".....", "....."],
    "heart": [".#.#.", "#####", "#####", ".###.", "..#.."],
    "star": ["#.#.#", ".###.", "#####", ".###.", "#.#.#"],
    "dollar": [".###.", "#.#..", ".###.", "..#.#", ".###."],
    "dead": ["#...#", ".#.#.", "..#..", ".#.#.", "#...#"],
    "dizzy": [".###.", "#...#", "#.#.#", "#.###", ".###."],
    "cry": [".....", ".....", "#####", "..+..", "..+.."],
    "shock": ["#####", "#...#", "#.#.#", "#...#", "#####"],
    "sleepy": [".....", ".....", "#####", "#####", "....."],
    "tired": [".....", ".###.", ".###.", ".....", "ppppp"],
    "shades": ["ggggg", "gwggg", "ggggg", ".ggg.", "....."],
}
MOUTHS = {
    "flat": ["#####"], "tiny": ["###"],
    "smile": ["#...#", ".###."],
    "grin": ["#######", ".#####.", "..###.."],
    "teeth": ["#######", "#.#.#.#", "#######"],
    "sad": [".###.", "#...#"],
    "o": [".##.", "#..#", "#..#", ".##."],
    "oh": [".##.", "#..#", ".##."],
    "tongue": ["#######", "..kkk.."],
    "smirk": ["...###", "###..."],
    "wavy": ["#.#.#.#", ".#.#.#."],
    "cat": ["#.#.#", ".#.#."],
    "kiss": [".k.k.", "kkkkk", ".kkk.", "..k.."],
    "drool": ["#...#", ".###.", "..+..", "..+.."],
    "yawn": [".###.", "#...#", "#...#", "#...#", ".###."],
    "scream": ["#######", "#.....#", "#.....#", "#######"],
}
PINK2 = (255, 110, 150)


def _g3(p, ch, x, y, c):
    for i, b in enumerate(G3[ch]):
        if b == "1":
            p(x + i % 3, y + i // 3, c)


def _plus(p, x, y, c):
    for dx, dy in ((1, 0), (0, 1), (1, 1), (2, 1), (1, 2)):
        p(x + dx, y + dy, c)


def _pts(color, pts):
    return lambda p: [p(x, y, color) for x, y in pts]


EXTRAS = {
    "blush": lambda p: [p(x, y, PINK2) for x in (1, 2, 3, 20, 21, 22) for y in (8, 9)],
    "sweat": _pts((80, 220, 255), [(1, 0), (1, 1), (0, 2), (1, 2), (2, 2), (0, 3), (1, 3), (2, 3), (1, 4)]),
    "vein": _pts((255, 70, 60), [(21, 0), (23, 0), (22, 1), (21, 2), (23, 2)]),
    "zzz": _pts((200, 200, 255), [(21, 0), (22, 0), (23, 0), (22, 1), (21, 2), (22, 2), (23, 2)]),
    "hearts": lambda p: [p(x + ox, y, (255, 120, 180)) for ox in (0, 21)
                         for x, y in ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2))],
    "note": _pts((255, 225, 70), [(23, 0), (23, 1), (23, 2), (23, 3), (22, 3), (22, 4), (21, 4), (21, 3)]),
    "ques": lambda p: _g3(p, "?", 21, 0, (255, 225, 70)),
    "excl": lambda p: _g3(p, "!", 21, 0, (255, 80, 60)),
    "tears": _pts((80, 220, 255), [(3, 8), (3, 9), (3, 10), (3, 11), (20, 8), (20, 9), (20, 10), (20, 11)]),
    "bridge": lambda p: [p(x, 4, (150, 150, 165)) for x in range(8, 16)],
    "flame": lambda p: [p(10 + x, y, (255, 225, 70) if ch == "y" else (255, 80, 40))
                        for y, row in enumerate(("..r..", ".rrr.", "rryrr", ".rrr.")) for x, ch in enumerate(row) if ch != "."],
    "gloom": _pts((90, 90, 220), [(9, 0), (9, 1), (9, 2), (12, 0), (12, 1), (12, 2), (12, 3), (15, 0), (15, 1), (15, 2)]),
    "dollars": lambda p: (_g3(p, "$", 21, 0, (80, 255, 120)), _g3(p, "$", 0, 0, (80, 255, 120))),
    "stars": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 10, 21)],
    "spark": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 21)],
    "snow": _pts((230, 240, 255), [(1, 1), (22, 2), (3, 13), (20, 12), (11, 0), (8, 14), (15, 14)]),
}

EXPR_SRC = """
normal|serious|flat||W|calm|
happy|happy|smile|blush|W|joy|HAPPY,JOY,SMILE,FUN,YAY
laugh|happy|grin||W|joy|LOL,HAHA,LMAO,ROFL
love|heart|smile|hearts|P|love|LOVE,LUV,ILU
hate|angry|teeth|vein|R|anger|HATE,GRR,DISLIKE
money|dollar|grin|dollars|G|money|MONEY,CASH,RICH,COIN
sleep|sleepy|flat|zzz|W|sleep|SLEEP,ZZZ,NAP,BED
cry|cry|sad|tears|W|sad|CRY,TEAR,SOB
wow|shock|o|excl|W|surprise|WOW,OMG,WHOA
dizzy|dizzy|wavy|stars|Y|tired|DIZZY,SPIN
dead|dead|flat||W|tired|DEAD,RIP,DIE
cool|shades|smirk|bridge|W|cool|COOL,SWAG,BOSS
angry|angry|scream|vein,flame|R|anger|ANGRY,RAGE,MAD
think|dot|flat|ques|W|brain|THINK,HMM,WHY
wink|dot,happy|tongue||W|joy|WINK,TEASE
kiss|smile|kiss|hearts|P|love|KISS,MUA,XOXO
shy|smile|tiny|blush|P|love|SHY,BLUSH,CUTE
nervous|dot|wavy|sweat|W|stress|NERVOUS,PANIC,SWEAT
starry|star|grin|spark|Y|joy|STAR,SHINE
gg|happy|grin|spark|Y|gamer|GG,WP,GLHF
win|star|grin|stars|Y|gamer|WIN,VICTORY,CHAMP
lose|cry|sad|gloom|C|sad|LOSE,LOSS,DEFEAT
noob|dot|flat|ques|W|stress|NOOB,NEWBIE
carry|shades|grin|flame|Y|gamer|CARRY,MVP
headshot|serious|smirk|spark|R|gamer|HEADSHOT,AIM,SNIPE
ace|star|teeth|flame|Y|gamer|ACE,PENTA
clutch|serious|flat|flame|O|gamer|CLUTCH,FOCUS
lag|dizzy|wavy|sweat|C|stress|LAG,PING,DISCONNECT
pro|shades|smile|spark|W|gamer|PRO,ELITE
faker|serious|smirk|flame|R|gamer|FAKER,UNKILLABLE
rog|serious|grin|flame|R|gamer|ROG,REPUBLIC,OMNI
razer|angry|teeth|vein|G|anger|RAZER,SNAKE
logi|angry|flat|vein|C|anger|LOGI,LOGITECH
steel|serious|flat||C|calm|STEELSERIES,STEEL
corsair|serious|smirk||Y|calm|CORSAIR,PIRATE
hyperx|angry|smirk|vein|R|anger|HYPERX
buff|big|grin|flame|O|gamer|BUFF,POWER,STRONG
nerf|sad|wavy|gloom|C|sad|NERF,WEAK
tilt|angry|wavy|vein,sweat|R|anger|TILT,TOXIC
afk|sleepy|flat|zzz|W|sleep|AFK,IDLE
rush|serious|grin|flame|O|gamer|RUSH,GANK,FIGHT
hungry|dot|drool||W|hungry|HUNGRY,FOOD,EAT
pizza|heart|drool|hearts|O|hungry|PIZZA,BURGER,FRIES
boba|happy|smile|hearts|P|hungry|BOBA,TEA,MILK
ramen|happy|grin|spark|O|hungry|RAMEN,NOODLE,SUSHI
cake|star|smile|hearts|P|joy|CAKE,SWEET,CANDY
coffee|big|flat|spark|O|brain|COFFEE,CAFE
beer|smile|smirk|blush|Y|joy|BEER,CHEERS
full|smile|flat||W|calm|FULL,BURP
sick|dizzy|sad|sweat|G|tired|SICK,FLU,ILL
cold|dot|wavy|snow|C|tired|COLD,FREEZE,SNOW
hot|dizzy|o|sweat,flame|R|tired|HOT,FIRE,BURN
rain|sad|flat|gloom|C|sad|RAIN,STORM,CLOUD
sunny|shades|smile|spark|Y|joy|SUN,SUNNY,BEACH
tired|tired|flat||W|tired|TIRED,EXHAUSTED
yawn|sleepy|yawn|zzz|W|sleep|YAWN,SLEEPY
lazy|sleepy|smirk||W|sleep|LAZY,CHILL
bored|line|flat||W|calm|BORED,MEH,BLAH
busy|serious|flat|sweat|W|brain|BUSY,WORK,JOB
study|dot|flat|ques|W|brain|STUDY,LEARN,BOOK
genius|star|smirk|spark|Y|brain|GENIUS,SMART,BRAIN
idea|big|smile|excl|Y|brain|IDEA,LIGHT,EUREKA
sorry|cry|tiny|tears|W|sad|SORRY,FORGIVE
thanks|smile|smile|hearts|P|love|THANKS,THX
hello|happy|smile||W|joy|HELLO,HEY,YOYO
bye|smile|smile||W|calm|BYE,SEEYA,CYA
yes|happy|grin||G|joy|YES,YEP,SURE
nope|line|flat||R|calm|NOPE,NAH,NEVER
oops|shock|wavy|sweat|W|stress|OOPS,WHOOPS,MISTAKE
what|shock|o|ques|W|surprise|WHAT,HUH
wtf|shock|scream|excl|R|anger|WTF,WTH
please|cry|smile|tears|W|sad|PLEASE,PLS,BEG
nice|happy|smile|spark|G|joy|NICE,GOOD,GREAT
bad|angry|sad||R|sad|BAD,AWFUL,TERRIBLE
evil|angry|grin|flame|V|dark|EVIL,DARK,VILLAIN
devil|angry|grin|flame|R|dark|DEVIL,IMP,DEMON
angel|smile|smile|spark|Y|love|ANGEL,HEAVEN,HALO
ghost|dot|o|gloom|V|tired|GHOST,BOO,SPOOK
alien|big|flat|stars|G|calm|ALIEN,UFO,SPACE
robot|serious|flat||C|calm|ROBOT,BEEP,CYBORG
cat|dot|cat||W|joy|CAT,MEOW,KITTY
dog|happy|tongue||W|joy|DOG,WOOF,PUPPY
duck|dot|tiny||Y|joy|DUCK,QUACK
panda|dot|cat||W|joy|PANDA,BEAR
fish|dot|oh||C|calm|FISH,SEA
pig|dot|tiny|blush|P|joy|PIG,OINK
bunny|dot|cat|blush|P|joy|BUNNY,RABBIT
fox|serious|smirk||O|cool|FOX,TRICK
shark|angry|teeth||C|anger|SHARK,BITE
dragon|angry|teeth|flame|G|gamer|DRAGON,DINO
jump|happy|grin||W|joy|JUMP,HOP,DANCE
run|serious|oh|sweat|W|train|RUN,SPRINT,JOG
gym|angry|teeth|sweat|O|train|GYM,LIFT,TRAIN
punch|angry|scream|vein|R|anger|PUNCH,KICK,HIT
music|happy|smile|note|P|joy|MUSIC,SONG,SING
dj|shades|grin|note|P|cool|DJ,BEAT,DISCO
movie|big|oh|spark|W|joy|MOVIE,FILM,TV
shop|dollar|smile|dollars|G|money|SHOP,BUY,SALE
broke|cry|sad|dollars|G|sad|BROKE,POOR,DEBT
bank|dollar|smile|spark|G|money|BANK,SAVE,PRIZE
vip|shades|grin|dollars|Y|money|VIP,LUXURY,GOLD
gift|star|smile|hearts|P|joy|GIFT,PRESENT
lucky|star|grin|stars|Y|joy|LUCKY,LUCK,CLOVER
sad|sad|sad||W|sad|SAD,BLUE,LONELY
miss|sad|tiny|hearts|P|love|MISS,MISSU
hug|smile|smile|hearts|P|love|HUG,CUDDLE
date|heart|smile|blush|P|love|DATE,CRUSH,ROMANCE
jealous|angry|sad|vein|G|anger|JEALOUS,ENVY
proud|star|smirk|spark|Y|joy|PROUD,HERO
brave|serious|smirk|flame|O|gamer|BRAVE,COURAGE
scared|shock|wavy|sweat|C|stress|SCARED,FEAR,HORROR
stress|dizzy|teeth|sweat,vein|R|stress|STRESS,DEADLINE,EXAM
relax|smile|smile||W|calm|SPA,ZEN,PEACE,RELAX
pray|smile|tiny|spark|Y|calm|PRAY,WISH,HOPE
cheer|happy|grin|stars|Y|joy|CHEER,HOORAY,PARTY
smug|serious|smirk||W|cool|SMUG,EZ,EASY
salty|angry|flat|sweat|C|anger|SALTY,BM
error|dead|wavy||R|tired|ERROR,BUG,CRASH
loading|dizzy|flat||W|calm|LOADING,WAIT
virus|dizzy|scream|gloom|G|tired|VIRUS
hack|serious|grin|flame|G|dark|HACKER,CHEAT
queen|shades|smile|hearts,spark|P|love|QUEEN,KING,CROWN
ending|smile|tiny|stars|Y|calm|ENDING,FINISH
"""
EXPR, KW = {}, {}
for _line in EXPR_SRC.strip().splitlines():
    _n, _eyes, _mouth, _ex, _col, _cat, _kws = _line.split("|")
    _l, _, _r = _eyes.partition(",")
    EXPR[_n] = dict(name=_n, eyes=(_l, _r or _l), mouth=_mouth, extras=[x for x in _ex.split(",") if x],
                    col=_col, cat=_cat)
    for _k in [k for k in _kws.split(",") if k]:
        KW.setdefault(_k, _n)
MAXKW = max(len(k) for k in KW)


def draw_face(cv, fx, fy, name):
    e = EXPR[name]
    main = MAINC[e["col"]]
    cv.rect(fx, fy, 24, 16, (8, 8, 12))
    cv.bitmap(EYES[e["eyes"][0]], fx + 3, fy + 2, main)
    cv.bitmap(EYES[e["eyes"][1]], fx + 16, fy + 2, main, mirror=True)
    m = MOUTHS.get(e["mouth"])
    if m:
        cv.bitmap(m, fx + (24 - len(m[0])) // 2, fy + 10, main)
    for x in e["extras"]:
        EXTRAS[x](lambda px, py, c: cv.pset(fx + px, fy + py, c))


# ------------------------------------------------------------------ OMNI sprite
HELM, HELM_HI, HELM_SH, HELM_DK = (205, 205, 215), (240, 240, 248), (150, 150, 165), (95, 75, 120)
HOOD, HOOD_SH, HOOD_HI = (205, 35, 40), (140, 20, 30), (235, 70, 70)
GLOVE, LEG, BOOT, BOOT_SH = (55, 55, 65), (70, 70, 85), (190, 190, 200), (110, 110, 125)
SCREEN_BG = (8, 8, 12)


def draw_omni(cv, ox, oy, face):
    cx = ox + 22
    for sx in (0, 35):                                     # ear pods
        cv.rect(ox + sx, oy + 3, 9, 6, HELM)
        cv.rect(ox + sx + 2, oy + 5, 5, 2, (220, 50, 50))
        cv.rect(ox + sx, oy + 8, 9, 1, HELM_DK)

    def hc(x, y):
        if x >= cx + 15 or (x >= cx + 11 and y > oy + 24):
            return HELM_DK
        if x >= cx + 11 or y >= oy + 29:
            return HELM_SH
        if y < oy + 8 and x < cx - 4:
            return HELM_HI
        return HELM
    cv.ellipse(cx, oy + 17, 21, 16, hc)
    cv.rect(cx - 6, oy + 3, 3, 1, (220, 50, 50))
    cv.rect(cx + 3, oy + 3, 3, 1, (220, 50, 50))
    cv.rect(ox + 9, oy + 8, 26, 20, SCREEN_BG)             # face screen
    cv.rect(ox + 8, oy + 9, 28, 18, SCREEN_BG)
    draw_face(cv, ox + 10, oy + 10, face)
    cv.ellipse(cx, oy + 33, 17, 3, lambda x, y: HOOD_SH)  # hood collar
    for y in range(oy + 32, oy + 48):                      # hoodie
        hw = 12 + int((y - (oy + 32)) * 0.35)
        for x in range(cx - hw, cx + hw + 1):
            cv.pset(x, y, HOOD_SH if (x > cx + hw - 4 or y > oy + 45) else HOOD)
    for sx in (-18, 14):                                   # sleeves + gloves
        cv.rect(cx + sx, oy + 35, 5, 12, HOOD)
        cv.rect(cx + sx + (4 if sx > 0 else 0), oy + 35, 1, 12, HOOD_SH)
        cv.rect(cx + sx, oy + 47, 5, 4, GLOVE)
    cv.rect(cx - 7, oy + 41, 14, 4, HOOD_SH)               # pocket
    cv.rect(cx - 6, oy + 41, 12, 1, HOOD_HI)
    cv.rect(cx - 5, oy + 36, 10, 1, WHITE)                  # logo
    cv.rect(cx - 4, oy + 38, 8, 1, WHITE)
    cv.rect(cx - 3, oy + 39, 3, 1, WHITE)
    for sx in (-3, 3):                                     # hood strings
        cv.rect(cx + sx, oy + 33, 1, 2, WHITE)
    for sx in (-9, 3):                                     # legs + boots
        cv.rect(cx + sx, oy + 48, 7, 5, LEG)
        cv.rect(cx + sx - 1, oy + 53, 9, 4, BOOT)
        cv.rect(cx + sx - 1, oy + 55, 9, 2, BOOT_SH)
        cv.rect(cx + sx, oy + 53, 7, 1, (220, 50, 50))
    for dx, dy in ((19, 50), (20, 49), (21, 48), (21, 47), (20, 46)):   # cable tail
        cv.pset(cx + dx, oy + dy, (100, 100, 112))


def draw_enemy(cv, x, y, color):
    dark = tuple(int(c * 0.55) for c in color)
    cv.rect(x + 3, y, 24, 22, color)
    cv.rect(x, y + 3, 30, 16, color)
    cv.rect(x + 4, y + 4, 22, 14, SCREEN_BG)
    cv.bitmap(EYES["angry"], x + 6, y + 6, (255, 70, 60))
    cv.bitmap(EYES["angry"], x + 19, y + 6, (255, 70, 60), mirror=True)
    cv.rect(x + 10, y + 15, 10, 1, WHITE)
    cv.rect(x + 14, y - 4, 2, 4, dark)
    cv.rect(x + 13, y - 6, 4, 3, color)
    cv.rect(x + 5, y + 23, 20, 10, dark)
    cv.rect(x + 7, y + 33, 6, 5, dark)
    cv.rect(x + 17, y + 33, 6, 5, dark)
    cv.rect(x + 11, y + 26, 8, 2, color)


def icon(cv, kind, x, y):
    if kind == "train":
        cv.rect(x, y + 1, 2, 5, WHITE); cv.rect(x + 2, y + 3, 3, 1, GRAY); cv.rect(x + 5, y + 1, 2, 5, WHITE)
    elif kind == "work":
        cv.bitmap([".yyy.", "yoyyy", "yyoyy", "yyyoy", ".yyy."], x + 1, y + 1)
    elif kind == "rest":
        draw_text(cv, "Z", x + 1, y, (200, 200, 255))
    elif kind == "social":
        cv.bitmap([".k.k.", "kkkkk", ".kkk.", "..k.."], x + 1, y + 1)


# ------------------------------------------------------------------ game data
MATCH_LOG = []      # (day, opponent, my power, opponent power, won) -- only used by --sim for tuning
COST_AP = 10
AP_CAP = 40
DAYS = 360
ROUND_S, GAP_S, RESULT_S = 6.0, 1.8, 5.0
MATCHES = {                    # day: (name, power, color)
    30: ("RAZER", 22, (68, 214, 44)),
    60: ("LOGITECH", 36, (0, 184, 252)),
    120: ("STEELSERIES", 54, (255, 95, 0)),
    150: ("CORSAIR", 68, (250, 205, 0)),
    180: ("HYPERX", 82, (230, 20, 50)),
    240: ("ZOWIE", 96, (160, 90, 255)),
    270: ("RAZER PRO", 108, (68, 214, 44)),
    300: ("LOGI PRO", 118, (0, 184, 252)),
    330: ("T1 ACADEMY", 128, (226, 1, 45)),
    360: ("FAKER", 140, (226, 1, 45)),
}
EXAMS = {90: 25, 200: 45, 300: 65}
STORY = {10: ("MEET THE TEAM", {"bond": 5}), 45: ("FIRST FAN SIGN", {"fans": 4, "cha": 1}),
         75: ("SCOUT NOTICED YOU", {"fans": 5, "stress": 3}), 100: ("BOOTCAMP START", {"int": 2, "pwr": 2, "fatigue": 10}),
         140: ("TEAM FIGHT", {"bond": -8, "stress": 6}), 165: ("SPONSOR DEAL", {"gold": 80, "fans": 4}),
         195: ("MEDIA INTERVIEW", {"cha": 2, "fans": 5}), 225: ("DARK OFFER", "shady"),
         255: ("HEALTH SCARE", {"fatigue": 10, "stress": 4}), 285: ("FANS CHEER LOUD", {"fans": 8, "stress": -6}),
         315: ("COACH ADVICE", {"int": 3, "stress": -4}), 345: ("FINALS EVE", "eve")}
EVENTS = [("FOUND $30", {"gold": 30}), ("SKIPPED A MEAL", {"sta": -6, "stress": 2}),
          ("CAUGHT A COLD", {"fatigue": 10, "sta": -5}), ("FAN LETTER", {"bond": 3, "stress": -3, "fans": 2}),
          ("NEW GAME PATCH", {"int": 1, "stress": 2}), ("NOISY NEIGHBOR", {"fatigue": 5, "stress": 4}),
          ("TEAM DINNER", {"bond": 4, "gold": -8, "stress": -4}), ("LAPTOP BROKE", {"gold": -15, "stress": 5}),
          ("STREAM GIFT", {"gold": 25, "cha": 1, "fans": 3}), ("ALL NIGHTER", {"int": 2, "fatigue": 15}),
          ("RIVAL TAUNT", {"stress": 4, "pwr": 1}), ("RAINY DAY", {"stress": 2, "fatigue": -2}),
          ("LUCKY DRAW $20", {"gold": 20}), ("VIRAL CLIP", {"fans": 6, "cha": 0.5}),
          ("NEW CHAIR", {"fatigue": -6, "gold": -10}), ("BAD PING", {"stress": 5}), ("SHADY OFFER", "shady")]
LABEL = {"stress": "STRESS", "bond": "BOND", "cha": "CHA", "gold": "$", "fatigue": "FATIGUE", "sta": "STA", "ap": "AP",
         "int": "INT", "pwr": "PWR", "dark": "DARK", "fans": "FANS"}
CAT_EFFECT = {"joy": [("stress", -3), ("bond", 0.5)], "love": [("stress", -4), ("bond", 1), ("cha", 0.3)],
              "anger": [("stress", 4), ("pwr", 0.3)], "money": [("gold", 8)], "sleep": [("fatigue", -4), ("sta", 3)],
              "sad": [("stress", 3)], "surprise": [("ap", 2)], "tired": [("fatigue", 3)], "cool": [("cha", 0.5)],
              "brain": [("int", 0.5)], "gamer": [("pwr", 0.3), ("int", 0.3)], "stress": [("stress", 3)],
              "calm": [("stress", -1)], "dark": [("dark", 1), ("stress", 1), ("pwr", 0.3)],
              "train": [("pwr", 0.4), ("fatigue", 1)], "hungry": [("sta", 4), ("gold", -1)]}
ENDINGS = {"QUEEN": ("QUEEN", "CROWN OF ESPORTS", "queen"), "CHAMP": ("CHAMPION", "BEAT FAKER!", "win"),
           "LEGEND": ("LEGEND", "PRO HALL OF FAME", "pro"), "STREAMER": ("STREAMER", "MILLIONS OF FANS", "cool"),
           "COACH": ("COACH", "TEACHES NEXT GEN", "genius"), "TYCOON": ("TYCOON", "RICH AND HAPPY", "money"),
           "DARK": ("DARK LORD", "TURNED TO THE DARK", "evil"), "BURNOUT": ("BURNOUT", "TOO MUCH TOO FAST", "dead"),
           "FRIENDS": ("BEST FRIENDS", "LOVED BY THE TEAM", "love"), "NORMAL": ("NORMAL LIFE", "PEACEFUL DAYS", "relax")}
GOALS = {"1": "FPS", "2": "LOL", "3": "FAKER"}
ACT_FACE = {"train": "gym", "work": "busy", "rest": "sleep", "social": "happy"}
HOME, TOP, BOT = set("ASDFGHJKL"), set("QWERTYUIOP"), set("ZXCVBNM")
RUN_FIELDS = ["day", "sta", "gold", "ap", "int", "cha", "pwr", "stress", "fatigue", "bond", "fans", "dark", "wins",
              "losses", "rank", "goal", "faker_win"]


class Game:
    def __init__(self, clock=time.monotonic, rng=None, persist=True):
        self.lock = threading.RLock()
        self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
        self.paused = False
        self.endings, self.saved_run = set(), None
        self.state = "title"
        self._blank()
        if persist:
            self._load_meta()

    def _blank(self):
        self.day, self.sta, self.gold, self.ap = 1, 60.0, 30.0, 0.0
        self.int, self.cha, self.pwr = 10.0, 10.0, 10.0
        self.stress, self.fatigue, self.bond, self.fans, self.dark = 10.0, 0.0, 20.0, 0.0, 0.0
        self.wins = self.losses = self.rank = 0
        self.goal, self.faker_win = "FAKER", False
        self.done = set()
        self.buf, self.emo, self.emo_until, self.emo_cd = "", None, 0.0, 0.0
        self.last_act, self.act_until = None, 0.0
        self.msgs = []
        self.match, self.ending = None, None

    # ---------------------------------------------------------- persistence
    def _load_meta(self):
        try:
            with open(SAVE_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.endings = set(d.get("endings", []))
            self.saved_run = d.get("run")
        except Exception:
            pass

    def save(self):
        if not self.persist:
            return
        run = None
        if self.state in ("play", "match") and self.day >= 1:
            run = {k: getattr(self, k) for k in RUN_FIELDS}
            run["done"] = sorted(self.done)
        self.saved_run = run
        try:
            with open(SAVE_PATH + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"endings": sorted(self.endings), "run": run}, f)
            os.replace(SAVE_PATH + ".tmp", SAVE_PATH)
        except Exception:
            pass

    def start_new(self, goal, now):
        self._blank(); self.goal = goal; self.state = "play"
        self._msg("DAY 1 - GO OMNI!", now)
        self.save()

    def continue_run(self, now):
        r = self.saved_run
        if not r:
            return
        self._blank()
        for k in RUN_FIELDS:
            setattr(self, k, r[k])
        self.done = set(r.get("done", []))
        self.state = "play"
        self._msg("WELCOME BACK", now)
        self._day_events(now, random_ok=False)

    # ---------------------------------------------------------- helpers
    def _msg(self, text, now):
        start = max([now] + [m[2] for m in self.msgs])
        self.msgs = [m for m in self.msgs if m[2] > now]
        self.msgs.append((text, start, start + 2.2))

    def apply(self, d):
        for k, v in d.items():
            x = getattr(self, k) + v
            if k == "gold":
                x = max(0.0, x)
            elif k == "ap":
                x = max(0.0, min(AP_CAP, x))
            elif k == "dark":
                x = max(0.0, x)
            else:
                x = max(0.0, min(100.0, x))
            setattr(self, k, x)

    def power(self):
        wi, wp = {"FPS": (0.3, 0.65), "LOL": (0.65, 0.3), "FAKER": (0.5, 0.5)}[self.goal]
        p = self.int * wi + self.pwr * wp + self.cha * 0.2
        return p * (0.9 if self.stress > 70 else 1.0) * (0.9 if self.fatigue > 70 else 1.0) * (1.05 if self.bond >= 60 else 1.0)

    # ---------------------------------------------------------- input
    def handle_vk(self, vk):
        with self.lock:
            now = self.clock()
            self._tick(now)
            if 0x41 <= vk <= 0x5A:
                self._letter(chr(vk), now)
            elif 0x30 <= vk <= 0x39 or 0x60 <= vk <= 0x69:
                self._digit(vk - 0x30 if vk < 0x60 else vk - 0x60, now)
            elif vk == 0x20:
                self._poke(now)
            elif vk == 0x08:
                self._pat(now)
            elif vk == 0x0D:
                self._enter(now)
            elif 0x70 <= vk <= 0x73:
                self._fkey(vk - 0x70, now)
            else:
                return False
            return True

    def letter(self, ch):
        with self.lock:
            now = self.clock(); self._tick(now); self._letter(ch, now)

    def _letter(self, ch, now):
        if self.state == "title":
            if ch == "C" and self.saved_run:
                self.continue_run(now)
            return
        if self.state == "ending":
            return
        if self.state == "match":
            if self.match["phase"] == "round":
                self.match["presses"] += 1
            return
        self.buf = (self.buf + ch)[-14:]
        d = {"ap": 1}
        if ch in TOP:
            d["gold"] = 2
        elif ch in HOME:
            d["sta"] = 2
        elif ch in BOT:
            d["ap"] = 3
        self.apply(d)
        for n in range(min(len(self.buf), MAXKW), 1, -1):
            if self.buf[-n:] in KW:
                self._emotion(KW[self.buf[-n:]], now)
                self.buf = ""
                break
        self._maybe_act(now)

    def _digit(self, d, now):
        if self.state == "title":
            if str(d) in GOALS:
                self.start_new(GOALS[str(d)], now)
        elif self.state == "match":
            if self.match["phase"] == "round":
                self.match["presses"] += 1
        elif self.state == "play":
            self.apply({"ap": 2})
            self._maybe_act(now)

    def _poke(self, now):
        if self.state in ("play", "title"):
            self._emotion(self.rng.choice([n for n in EXPR if n != "normal"]), now, effect=False)

    def _pat(self, now):
        if self.state == "play":
            self.buf = self.buf[:-1]
            self.apply({"stress": -2})
            self.emo, self.emo_until = "happy", now + 2.0
            self._msg("PAT PAT STRESS-2", now)

    def _enter(self, now):
        if self.state == "title" and self.saved_run:
            self.continue_run(now)
        elif self.state == "ending":
            self.state = "title"; self.save()
        elif self.state == "play":
            self._maybe_act(now, force=True)

    def _fkey(self, i, now):
        if self.state != "play":
            return
        if self.ap < COST_AP:
            self._msg("NEED MORE AP", now); return
        self._act(("train", "work", "rest", "social")[i], now)

    # ---------------------------------------------------------- emotions
    def _emotion(self, name, now, effect=True):
        e = EXPR[name]
        self.emo, self.emo_until = name, now + 4.0
        txt = name.upper()
        if effect and now >= self.emo_cd:
            self.emo_cd = now + 1.5
            eff = CAT_EFFECT.get(e["cat"], [])
            self.apply({k: v for k, v in eff})
            big = [(k, v) for k, v in eff if abs(v) >= 1]
            if big:
                k, v = big[0]
                txt += " %s%+d" % (LABEL[k], v)
        self._msg(txt, now)
        self.msgs = self.msgs[-1:]
        self.msgs[0] = (self.msgs[0][0], now, now + 2.5)

    # ---------------------------------------------------------- actions
    def _maybe_act(self, now, force=False):
        if self.state != "play" or self.ap < COST_AP:
            return
        self._act(self._choose(), now)

    def _choose(self):
        if self.sta < 8 or self.fatigue >= 92 or self.stress >= 96:
            return "rest"
        w = {"train": 4.0, "work": 1.0, "rest": 1.0, "social": 1.0}
        if self.sta < 25 or self.fatigue > 70:
            w["rest"] += 6
        if self.gold < 12:
            w["work"] += 6
        elif self.gold > 150:
            w["work"] = 0.3
        if self.stress > 55:
            w["social"] += 3; w["rest"] += 2
        if self.bond < 25:
            w["social"] += 2
        near = min([d - self.day for d in MATCHES if d >= self.day] or [99])
        if near <= 4:
            w["train"] += 3
        if self.gold < 3:
            w["train"] = 0.1
        kinds = list(w)
        return self.rng.choices(kinds, [max(0.1, w[k]) for k in kinds])[0]

    def _act(self, kind, now):
        if self.ap < COST_AP:
            return
        self.ap -= COST_AP
        if kind in ("train", "work", "social") and self.sta < 8:
            kind = "rest"
        if kind == "train" and self.gold < 3:
            kind = "work"
        r = self.rng
        if kind == "train":
            w = {"FPS": (0.2, 0.2, 0.6), "LOL": (0.6, 0.2, 0.2), "FAKER": (0.4, 0.15, 0.45)}[self.goal]
            stat = r.choices(("int", "cha", "pwr"), w)[0]
            gain = r.uniform(0.7, 1.6) * max(0.4, 1 - self.fatigue / 150) * (0.7 if self.stress > 70 else 1.0)
            self.apply({stat: gain, "sta": -10, "fatigue": 7, "stress": 3, "gold": -3})
            txt = "TRAIN %s+%d" % (LABEL[stat], round(gain))
        elif kind == "work":
            earn = 14 + self.cha * 0.15 + r.uniform(0, 8)
            self.apply({"gold": earn, "sta": -10, "fatigue": 7, "stress": 3})
            txt = "WORK +$%d" % round(earn)
        elif kind == "rest":
            self.apply({"sta": 30, "fatigue": -28, "stress": -10, "gold": -2})
            txt = "REST WELL SLEPT"
        else:
            b = r.uniform(3, 6)
            self.apply({"bond": b, "cha": r.uniform(0.6, 1.4), "stress": -9, "sta": -6, "gold": -min(5, self.gold), "fans": 1})
            txt = "HANGOUT BOND+%d" % round(b)
        self.last_act, self.act_until = kind, now + 2.5
        self.day += 1
        self._msg(txt, now)
        self._day_events(now, random_ok=True)

    def _day_events(self, now, random_ok):
        d = self.day
        if d not in self.done:
            if d in MATCHES:
                self._start_match(d, now); return
            if d in EXAMS:
                self.done.add(d)
                if self.int + self.rng.uniform(-8, 8) >= EXAMS[d]:
                    self.apply({"int": 3, "stress": -3}); self._msg("EXAM PASSED INT+3", now)
                else:
                    self.apply({"stress": 8, "bond": -2}); self._msg("EXAM FAILED", now)
            if d in STORY:
                self.done.add(d)
                text, eff = STORY[d]
                if eff == "shady":
                    self._shady(now, big=True)
                elif eff == "eve":
                    self.apply({"stress": -8 if self.bond >= 40 else 6}); self._msg(text, now)
                else:
                    self.apply(eff); self._msg(text, now)
        if random_ok and self.rng.random() < 0.28:
            text, eff = self.rng.choice(EVENTS)
            if eff == "shady":
                self._shady(now, big=False)
            else:
                self.apply(eff); self._msg(text, now)
        self.save()

    def _shady(self, now, big):
        accept = (self.stress > 55 and self.bond < 35) or self.rng.random() < 0.08 + self.dark * 0.03
        if accept:
            self.apply({"gold": 90 if big else 60, "dark": 3, "bond": -5, "stress": 3}); self._msg("TOOK SHADY DEAL", now)
        else:
            self.apply({"bond": 1, "stress": 2}); self._msg("REFUSED SHADY DEAL", now)

    # ---------------------------------------------------------- matches
    def _start_match(self, d, now):
        name, power, color = MATCHES[d]
        self.state = "match"
        self.match = dict(name=name, power=power, color=color, rnd=1, pw=0, ew=0, phase="round", until=0.0,
                          presses=0, text="", lastwin=False, final=(d >= DAYS), res="", reward="", day=d)
        self._round_setup(now)
        self.save()

    def _round_setup(self, now):
        m = self.match
        m["t0"], m["presses"] = now, 0
        m["you0"] = self.power() * self.rng.uniform(0.85, 1.15)
        m["et"] = m["power"] * self.rng.uniform(0.85, 1.15)

    def _tick(self, now):
        if self.state != "match":
            return
        m = self.match
        ph = m["phase"]
        if ph == "round" and now - m["t0"] >= ROUND_S:
            win = m["you0"] + min(m["presses"], 45) * 0.35 >= m["et"]
            m["pw" if win else "ew"] += 1
            m["text"], m["lastwin"] = ("ROUND WIN" if win else "ROUND LOSE"), win
            m["phase"] = "done_wait" if (m["pw"] == 2 or m["ew"] == 2) else "gap"
            m["until"] = now + GAP_S
        elif ph == "gap" and now >= m["until"]:
            m["rnd"] += 1; m["phase"] = "round"; self._round_setup(now)
        elif ph == "done_wait" and now >= m["until"]:
            self._finish_match(now)
        elif ph == "result" and now >= m["until"]:
            self._leave_match(now)

    def _finish_match(self, now):
        m = self.match
        won = m["pw"] > m["ew"]
        MATCH_LOG.append((m["day"], m["name"], round(self.power()), m["power"], won))
        if won:
            g = 40 + int(m["power"] * 0.5)
            self.wins += 1; self.rank += 10
            self.apply({"gold": g, "fans": 5, "bond": 2, "stress": -8, "int": 1, "pwr": 1, "fatigue": 5})
            m["res"], m["reward"] = "WIN", "+$%d FANS+5" % g
            if m["final"]:
                self.faker_win = True
        else:
            self.losses += 1; self.rank += 3
            self.apply({"stress": 10, "pwr": 0.5, "int": 0.5, "fans": 1, "fatigue": 5})
            m["res"], m["reward"] = "LOSE", "STRESS+10"
        m["phase"], m["until"] = "result", now + RESULT_S
        self.done.add(m["day"])

    def _leave_match(self, now):
        final = self.match["final"]
        self.match = None
        if final:
            self._to_ending(now)
        else:
            self.state = "play"
            self.act_until = 0.0
            self.save()

    def pick_ending(self):
        if self.dark >= 10 or (self.stress >= 88 and self.bond < 25):
            return "DARK"
        if self.faker_win and self.wins >= 9 and self.fans >= 80 and self.bond >= 70:
            return "QUEEN"
        if self.faker_win:
            return "CHAMP"
        if self.wins >= 7 and self.pwr + self.int >= 120:
            return "LEGEND"
        if self.fans >= 70 and self.cha >= 50:
            return "STREAMER"
        if self.int >= 70 and self.wins >= 4:
            return "COACH"
        if self.gold >= 1200:
            return "TYCOON"
        if self.fatigue >= 80 and self.wins <= 3:
            return "BURNOUT"
        if self.bond >= 75:
            return "FRIENDS"
        return "NORMAL"

    def _to_ending(self, now):
        self.ending = self.pick_ending()
        self.endings.add(self.ending)
        self.state = "ending"
        self.save()

    # ---------------------------------------------------------- snapshot for the renderer
    def face_name(self, now):
        if self.state == "match":
            m = self.match
            if m["phase"] == "round":
                return "clutch"
            if m["phase"] in ("result",):
                return "win" if m["res"] == "WIN" else "lose"
            return "gg" if m["lastwin"] else "tilt"
        if self.state == "ending":
            return ENDINGS[self.ending][2]
        if self.state == "title":
            return self.emo if (self.emo and now < self.emo_until) else "happy"
        if self.emo and now < self.emo_until:
            return self.emo
        if self.last_act and now < self.act_until:
            return ACT_FACE[self.last_act]
        if self.stress >= 80:
            return "stress"
        if self.fatigue >= 80:
            return "tired"
        if self.sta < 15:
            return "hungry"
        return "normal"

    def snapshot(self):
        with self.lock:
            now = self.clock()
            self._tick(now)
            s = dict(state=self.state, paused=self.paused, face=self.face_name(now),
                     endings=len(self.endings), has_run=bool(self.saved_run))
            if self.state == "play":
                msg = next((m[0] for m in self.msgs if m[1] <= now < m[2]), "")
                s.update(day=self.day, gold=int(self.gold), msg=msg, buf=self.buf,
                         act=self.last_act if now < self.act_until else "", goal=self.goal,
                         vals=tuple(int(x) for x in (self.sta, self.ap * 100 / AP_CAP, self.int, self.cha, self.pwr,
                                                     self.stress, self.fatigue, self.bond)))
            elif self.state == "match":
                m = self.match
                el = max(0.0, now - m["t0"]) if m["phase"] == "round" else 0.0
                you = m["you0"] + min(m["presses"], 45) * 0.35
                s.update(name=m["name"], color=m["color"], rnd=m["rnd"], pw=m["pw"], ew=m["ew"], phase=m["phase"],
                         text=m["text"], tug=int(100 * you / (you + m["et"])), clock=int(el / ROUND_S * 24),
                         presses=m["presses"], res=m["res"], reward=m["reward"])
            elif self.state == "ending":
                s.update(ending=self.ending, wins=self.wins, losses=self.losses, fans=int(self.fans),
                         bond=int(self.bond), gold=int(self.gold))
            return s


# ------------------------------------------------------------------ rendering
CX = (X0 + X1) // 2
BARS = [("STA", GREEN), ("AP", CYAN), ("INT", (90, 150, 255)), ("CHA", (255, 120, 180)), ("PWR", (255, 150, 40)),
        ("STRS", (170, 110, 255)), ("FATG", (255, 225, 70)), ("BOND", (255, 90, 150))]


def render(s):
    cv = Canvas()
    st = s["state"]
    if st == "title":
        draw_center(cv, "ROG OMNI", CX, 1, RED, 2)
        draw_omni(cv, 22, 16, s["face"])
        draw_text(cv, "GOAL", 80, 20, GRAY)
        for i, (k, v) in enumerate(GOALS.items()):
            draw_text(cv, k, 80, 31 + i * 10, YELLOW)
            draw_text(cv, v, 92, 31 + i * 10, WHITE)
        if s["has_run"]:
            draw_text(cv, "C CONTINUE", 80, 64, GREEN)
        draw_text(cv, "ENDINGS %d/%d" % (s["endings"], len(ENDINGS)), 80, 77, GRAY)
    elif st == "play":
        draw_text(cv, "DAY %d/%d" % (s["day"], DAYS), 22, 1, GRAY)
        draw_right(cv, "$%d" % s["gold"], X1 - 1, 1, YELLOW)
        draw_omni(cv, 22, 10, s["face"])
        if s["act"]:
            icon(cv, s["act"], 67, 58)
        for i, ((lab, col), v) in enumerate(zip(BARS, s["vals"])):
            y = 10 + i * 8
            if lab in ("STRS", "FATG") and v >= 80:
                col = RED
            draw_text(cv, lab, 76, y, GRAY)
            draw_bar(cv, 101, y + 1, 37, 5, v / 100, col)
        if s["paused"]:
            draw_center(cv, "PAUSED F12", CX, 77, RED)
        elif s["msg"]:
            draw_center(cv, s["msg"], CX, 77, YELLOW)
        else:
            draw_center(cv, s["buf"], CX, 77, (80, 80, 92))
    elif st == "match":
        draw_center(cv, "VS " + s["name"], CX, 1, s["color"])
        draw_omni(cv, 22, 10, s["face"])
        if s["phase"] == "result":
            win = s["res"] == "WIN"
            draw_center(cv, s["res"], 107, 18, GREEN if win else RED, 3 if win else 2)
            draw_center(cv, "%d-%d" % (s["pw"], s["ew"]), 107, 40, WHITE, 2)
            draw_center(cv, s["reward"], 107, 60, YELLOW)
        else:
            draw_enemy(cv, 92, 24, s["color"])
            draw_center(cv, "ROUND %d" % s["rnd"], 107, 62, GRAY)
            draw_center(cv, "%d - %d" % (s["pw"], s["ew"]), 107, 11, WHITE)
            f = s["tug"] / 100.0
            cv.rect(76, 70, 62, 5, (200, 60, 60)); cv.rect(76, 70, int(62 * f), 5, (80, 220, 255))
            cv.rect(106, 68, 1, 9, WHITE)
        if s["phase"] == "round":
            draw_text(cv, "MASH KEYS!", 22, 77, YELLOW)
            draw_right(cv, str(s["presses"]), X1 - 1, 77, WHITE)
            draw_bar(cv, X0, 69, 50, 3, 1 - s["clock"] / 24.0, YELLOW)
        elif s["phase"] != "result":
            draw_center(cv, s["text"], CX, 77, GREEN if "WIN" in s["text"] else RED)
    else:
        title, sub, _ = ENDINGS[s["ending"]]
        sc = 2 if text_w(title, 2) <= X1 - X0 else 1
        draw_center(cv, title, CX, 2, YELLOW, sc)
        draw_center(cv, sub, CX, 19, WHITE)
        draw_omni(cv, 22, 28, s["face"])
        for i, (k, v) in enumerate((("WINS", s["wins"]), ("LOSS", s["losses"]), ("FANS", s["fans"]), ("BOND", s["bond"]),
                                    )):
            draw_text(cv, "%s %d" % (k, v), 78, 32 + i * 9, GRAY if i != 0 else WHITE)
        draw_text(cv, "ENDS %d/%d" % (s["endings"], len(ENDINGS)), 78, 66, CYAN)
        draw_text(cv, "ENTER NEW", 78, 77, GREEN)
    return cv


# ------------------------------------------------------------------ keyboard hook
user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
quit_flag = threading.Event()
GAMEKEYS = set(range(0x41, 0x5B)) | set(range(0x30, 0x3A)) | set(range(0x60, 0x6A)) | {0x20, 0x08, 0x0D, 0x70, 0x71, 0x72, 0x73}


def start_keyboard_hook(game, passthrough):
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
            down, up = wparam in (0x100, 0x104), wparam in (0x101, 0x105)
            if not (k.flags & 0x10):  # ignore injected keys
                vk = k.vkCode
                first = down and vk not in held
                if down:
                    held.add(vk)
                elif up:
                    held.discard(vk)
                if first and vk == 0x1B:
                    quit_flag.set()
                elif first and vk == 0x7B:
                    game.paused = not game.paused
                elif vk in GAMEKEYS and not game.paused and (down or up):
                    modded = (user32.GetAsyncKeyState(0x11) & 0x8000) or (user32.GetAsyncKeyState(0x12) & 0x8000)
                    if not modded:
                        if first:
                            game.handle_vk(vk)
                        if not passthrough:
                            return 1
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


# ------------------------------------------------------------------ MCP link
class Link:
    def __init__(self):
        self.p = subprocess.Popen([EXE, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.id = 0
        self._send({"jsonrpc": "2.0", "id": self._nid(), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "azoth-omni", "version": "1"}}})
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


# ------------------------------------------------------------------ preview / simulation
class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


def simulate(n, seed):
    ends, days_keys, wins = collections.Counter(), [], []
    for i in range(n):
        MATCH_LOG.clear()
        rnd = random.Random(seed + i)
        clk = FakeClock()
        g = Game(clock=clk, rng=random.Random(seed * 7 + i), persist=False)
        g.start_new(rnd.choice(["FPS", "LOL", "FAKER"]), clk())
        keys = 0
        words = list(KW)
        while g.state != "ending" and keys < 80000:
            clk.t += 0.17; keys += 1
            if g.state == "play" and rnd.random() < 0.02:
                for ch in rnd.choice(words):
                    g.letter(ch)
            else:
                g.letter(chr(rnd.randint(65, 90)))
        ends[g.ending] += 1; days_keys.append(keys); wins.append(g.wins)
        if i == 0:
            print("sample run: int %.0f cha %.0f pwr %.0f power %.0f stress %.0f fatigue %.0f bond %.0f fans %.0f gold %.0f"
                  % (g.int, g.cha, g.pwr, g.power(), g.stress, g.fatigue, g.bond, g.fans, g.gold))
            print("  matches (day, opp, my power, opp power, won):", MATCH_LOG)
    print("endings:", dict(ends))
    print("avg keys %.0f (=%.1f min at 5.9 keys/s)  avg wins %.1f/10" % (
        sum(days_keys) / n, sum(days_keys) / n * 0.17 / 60, sum(wins) / n))
    return g


def preview(folder):
    os.makedirs(folder, exist_ok=True)
    clk = FakeClock()
    g = Game(clock=clk, rng=random.Random(5), persist=False)
    def snap(name, scale=4):
        render(g.snapshot()).save_png(os.path.join(folder, name + ".png"), scale)
    snap("1_title")
    g.start_new("FAKER", clk())
    g.day, g.gold = 123, 345
    g.int, g.cha, g.pwr, g.sta, g.ap, g.stress, g.fatigue, g.bond = 42, 28, 55, 70, 24, 35, 45, 60
    clk.t += 5; g.msgs = []
    snap("2_play")
    for ch in "LOVE":
        g.letter(ch)
    snap("3_love")
    g.last_act, g.act_until, g.emo = "train", clk() + 2, None
    g._msg("TRAIN PWR+2", clk()); snap("4_train")
    g.stress, g.last_act = 85, None; clk.t += 9; g.msgs = []; snap("5_stressed")
    g.day = 180; g._start_match(180, clk()); g.letter("A"); snap("6_match")
    clk.t += 6.1; g.snapshot(); snap("7_round_end")
    clk.t += 2; g.snapshot(); snap("8_round2")
    for _ in range(3):
        if g.state == "match" and g.match["phase"] != "result":
            g.match["you0"], g.match["et"] = 999, 1; clk.t += 6.1; g.snapshot(); clk.t += 2; g.snapshot()
    snap("9_result")
    for key in ("QUEEN", "DARK", "NORMAL"):
        g.state, g.ending = "ending", key; g.match = None
        snap("ending_" + key)
    cols, rows = 12, (len(EXPR) + 11) // 12
    sheet = Canvas(cols * 26 + 2, rows * 18 + 2)
    sheet.rect(0, 0, sheet.w, sheet.h, (45, 45, 60))
    names = list(EXPR)
    for i, nme in enumerate(names):
        draw_face(sheet, 2 + (i % cols) * 26, 2 + (i // cols) * 18, nme)
    sheet.save_png(os.path.join(folder, "faces.png"), 3)
    print(len(EXPR), "expressions,", len(KW), "keywords")
    print(", ".join("%d=%s" % (i, nme) for i, nme in enumerate(names)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", help="save PNG previews to this folder and exit")
    ap.add_argument("--sim", type=int, default=0, help="simulate N full playthroughs and print the endings")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--passthrough", action="store_true", help="do not swallow keys")
    ap.add_argument("--selftest", type=int, default=0, help="send N frames to the keyboard with scripted typing")
    a = ap.parse_args()
    if a.sim:
        simulate(a.sim, a.seed); return
    if a.preview:
        preview(a.preview); return
    game = Game()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_omni_"), "frame.bmp")
    link = Link()
    if a.selftest:
        game.start_new("FAKER", game.clock())
    else:
        start_keyboard_hook(game, a.passthrough)
        print("Running. 1/2/3 new game, C continue, F12 pause, Esc quit.")
    last, frames = None, 0
    try:
        while not quit_flag.is_set():
            if a.selftest:
                game.letter(chr(random.randint(65, 90)))
            s = game.snapshot()
            if s != last:
                render(s).save_bmp(frame)
                ok, text = link.show(frame)
                if ok:
                    last = s
                else:
                    print(text, "- is the screen in Custom Widget mode?"); time.sleep(2)
                frames += 1
                if a.selftest and frames >= a.selftest:
                    print("selftest ok, frames:", frames, "day:", game.day); break
            else:
                time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        game.save()
        link.close()


if __name__ == "__main__":
    main()
