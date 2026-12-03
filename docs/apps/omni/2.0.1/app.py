"""ROG AZOTH II Omni -- a raising game: turn OMNI into a super gamer in 360 days.

Pick a goal (FPS pro, LOL pro or BEAT FAKER). Every key you type, in any program, feeds OMNI: any key +1 AP,
top row QWERTYUIOP +2 $, home row ASDFGHJKL +2 STA, bottom row ZXCVBNM +2 more AP, digits +2 AP. With 10 AP he
decides by himself to TRAIN, WORK, REST or SOCIALISE (one day each). Words with feelings (LOVE, HATE, MONEY, PIZZA,
GG ... 300+ of them) change his face (120+ faces) and nudge his mood. Exams, story days, random events, ten matches
against gaming brands up to FAKER (type fast during each 6 s round to boost him) and ten endings.
Time only moves when OMNI acts. Your typing is only counted, never shown or saved (except in TALK mode).
Keys (normal typing is never blocked, except in TALK mode):
  INS            main action: title = start / continue, play = decide now, ending = back to the title
  INS+1/2/3/4    play: TRAIN / WORK / REST / SOCIAL now; title: new game FPS / LOL / FAKER
  INS+LEFT/RIGHT play: switch view (OMNI / STATS / NEXT); title: choose
  INS+ENTER      TALK mode: letters, digits, Space, Backspace go to OMNI only; Enter or Esc ends it
  INS+SPACE poke OMNI (random face)   INS+BACKSPACE pat him (stress -2)   INS+P pause (he ignores your typing)
  INS+ESC or F12 quit   spare keys: F9 = INS   F10 / F11 = INS+LEFT / RIGHT
Progress is saved in azoth_omni_save.json (same file and fields as version 1).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "omni"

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
    def blend(self, x, y, c, a):
        """Mix colour c into one pixel with opacity a (0..1). Every smooth shape below is built on this."""
        if a > 0 and 0 <= x < W and 0 <= y < H:
            i, p = (y * W + x) * 3, self.px
            if a >= 1:
                p[i], p[i + 1], p[i + 2] = c[2], c[1], c[0]
            else:
                p[i] += int((c[2] - p[i]) * a)
                p[i + 1] += int((c[1] - p[i + 1]) * a)
                p[i + 2] += int((c[0] - p[i + 2]) * a)
    def rrect(self, x, y, w, h, r, c, a=1.0):
        """Filled rectangle with smooth round corners of radius r (r >= h / 2 makes a capsule)."""
        r = max(0.0, min(float(r), w / 2.0, h / 2.0))
        k = int(r + 0.999)                                    # columns that can touch a corner
        for yy in range(y, y + h):
            py = yy + 0.5
            dy = y + r - py if py < y + r else py - (y + h - r) if py > y + h - r else 0.0
            if a >= 1 and (dy <= 0 or w > 2 * k):             # the straight part of the row in one go
                self.rect(x if dy <= 0 else x + k, yy, w if dy <= 0 else w - 2 * k, 1, c)
                cols = () if dy <= 0 else list(range(x, x + k)) + list(range(x + w - k, x + w))
            else:
                cols = range(x, x + w)
            for xx in cols:
                px = xx + 0.5
                dx = x + r - px if px < x + r else px - (x + w - r) if px > x + w - r else 0.0
                self.blend(xx, yy, c, a if dx <= 0 or dy <= 0 else a * _cov(r - (dx * dx + dy * dy) ** 0.5))
    def rframe(self, x, y, w, h, r, c, t=1.0, a=1.0):
        """Outline of a rounded rectangle, t pixels thick, drawn inside the given box."""
        r = max(0.0, min(float(r), w / 2.0, h / 2.0))
        hx, hy, mx, my = w / 2.0 - r, h / 2.0 - r, x + w / 2.0, y + h / 2.0
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                qx, qy = abs(xx + 0.5 - mx) - hx, abs(yy + 0.5 - my) - hy
                sd = (max(qx, 0.0) ** 2 + max(qy, 0.0) ** 2) ** 0.5 + min(max(qx, qy), 0.0) - r
                self.blend(xx, yy, c, a * _cov(t / 2.0 - abs(sd + t / 2.0)))
    def dot(self, cx, cy, r, c, a=1.0):
        """Smooth filled circle; centre and radius may be fractions."""
        for yy in range(int(cy - r - 1), int(cy + r + 2)):
            for xx in range(int(cx - r - 1), int(cx + r + 2)):
                self.blend(xx, yy, c, a * _cov(r - ((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2) ** 0.5))
    def polyline(self, pts, t, c, a=1.0):
        """Smooth line through the points, t pixels thick, with round ends and joints (also a single segment)."""
        for (x, y), v in _coverage(pts, t).items():
            self.blend(x, y, c, a * v)
    def ring(self, cx, cy, r, t, c, frac=1.0, start=-90.0, a=1.0):
        """Smooth circle line of radius r, t pixels thick. frac < 1 draws that share of it clockwise from `start`
        degrees (-90 is the top) with round ends: a progress ring."""
        if frac <= 0:
            return
        h, a0, sweep = t / 2.0, math.radians(start), 2 * math.pi * min(1.0, frac)
        ends = [(cx + r * math.cos(v), cy + r * math.sin(v)) for v in (a0, a0 + sweep)]
        lim = int(r + h + 2)
        for yy in range(int(cy) - lim, int(cy) + lim + 1):
            for xx in range(int(cx) - lim, int(cx) + lim + 1):
                dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
                cov = _cov(h - abs((dx * dx + dy * dy) ** 0.5 - r))
                if frac < 1.0:
                    if cov > 0 and (math.atan2(dy, dx) - a0) % (2 * math.pi) > sweep:
                        cov = 0.0
                    if cov < 1:
                        for ex, ey in ends:
                            cov = max(cov, _cov(h - ((xx + 0.5 - ex) ** 2 + (yy + 0.5 - ey) ** 2) ** 0.5))
                self.blend(xx, yy, c, a * cov)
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

# ---------------------------------------------------------------- smooth drawing: the look of the newer pages
# Black background, a few system colours, rounded shapes, big rounded numerals. See "The look" in the kit README.
SYS_RED, SYS_ORANGE, SYS_YELLOW, SYS_GREEN = (255, 69, 58), (255, 159, 10), (255, 214, 10), (48, 209, 88)
SYS_MINT, SYS_TEAL, SYS_CYAN, SYS_BLUE = (99, 230, 226), (64, 200, 224), (100, 210, 255), (10, 132, 255)
SYS_INDIGO, SYS_PURPLE, SYS_PINK = (94, 92, 230), (191, 90, 242), (255, 55, 95)
LABEL, LABEL2, LABEL3 = (255, 255, 255), (152, 152, 159), (99, 99, 102)       # text: main, secondary, faint
GRAY1, GRAY2, GRAY3, GRAY4, GRAY5, GRAY6 = ((142, 142, 147), (99, 99, 102), (72, 72, 74), (58, 58, 60),
                                            (44, 44, 46), (28, 28, 30))       # fills, lightest to darkest

def _cov(d):
    """How much of a pixel is covered when its centre lies d pixels inside (+) or outside (-) an edge."""
    return 0.0 if d <= -0.5 else 1.0 if d >= 0.5 else d + 0.5

def _coverage(pts, t):
    """{(x, y): coverage} of a line t pixels thick through the points, each segment only looked at near itself."""
    out, h = {}, t / 2.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]) if len(pts) > 1 else [(pts[0], pts[0])]:
        dx, dy = x1 - x0, y1 - y0
        n = dx * dx + dy * dy
        for yy in range(int(min(y0, y1) - h - 1), int(max(y0, y1) + h + 2)):
            for xx in range(int(min(x0, x1) - h - 1), int(max(x0, x1) + h + 2)):
                px, py = xx + 0.5 - x0, yy + 0.5 - y0
                u = 0.0 if n == 0 else max(0.0, min(1.0, (px * dx + py * dy) / n))
                v = _cov(h - ((px - u * dx) ** 2 + (py - u * dy) ** 2) ** 0.5)
                if v > out.get((xx, yy), 0.0):
                    out[(xx, yy)] = v
    return out

def _arc(cx, cy, rx, ry, a0, a1, n=10):
    """Points on an ellipse from angle a0 to a1 in degrees (0 = right, 90 = down)."""
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]

# The smooth typeface: every glyph is a few strokes on a grid where the capital height is 1 (y grows downwards),
# drawn with a round pen. Value: (width, strokes). All digits share one width so that numbers do not jump.
GLYPHS = {
    " ": (0.30, []),
    "0": (0.60, [_arc(0.30, 0.50, 0.30, 0.50, 0, 360, 20)]),
    "1": (0.60, [[(0.12, 0.24), (0.36, 0.00), (0.36, 1.00)]]),
    "2": (0.60, [_arc(0.30, 0.28, 0.28, 0.28, 190, 400, 10) + [(0.02, 1.00), (0.60, 1.00)]]),
    "3": (0.60, [_arc(0.29, 0.26, 0.26, 0.26, 205, 450, 9) + _arc(0.29, 0.75, 0.30, 0.25, 270, 515, 10)]),
    "4": (0.60, [[(0.46, 1.00), (0.46, 0.00), (0.02, 0.70), (0.60, 0.70)]]),
    "5": (0.60, [[(0.54, 0.00), (0.10, 0.00), (0.068, 0.454)] + _arc(0.28, 0.68, 0.30, 0.32, 225, 510, 12)]),
    "6": (0.60, [[(0.50, 0.02), (0.30, 0.14), (0.12, 0.36), (0.03, 0.60)] + _arc(0.30, 0.68, 0.28, 0.32, 180, 540, 16)]),
    "7": (0.60, [[(0.02, 0.00), (0.58, 0.00), (0.22, 1.00)]]),
    "8": (0.60, [_arc(0.30, 0.25, 0.24, 0.25, 90, 450, 14), _arc(0.30, 0.75, 0.29, 0.25, 270, 630, 16)]),
    "9": (0.60, [_arc(0.30, 0.32, 0.28, 0.32, 0, 360, 16) + [(0.57, 0.40), (0.48, 0.64), (0.30, 0.86), (0.10, 0.98)]]),
    "A": (0.66, [[(0.00, 1.00), (0.33, 0.00), (0.66, 1.00)], [(0.12, 0.66), (0.54, 0.66)]]),
    "B": (0.58, [[(0.00, 0.00), (0.00, 1.00)],
                 [(0.00, 0.00), (0.30, 0.00)] + _arc(0.30, 0.25, 0.24, 0.25, 270, 450, 8) + [(0.00, 0.50)],
                 [(0.30, 0.50)] + _arc(0.32, 0.75, 0.26, 0.25, 270, 450, 8) + [(0.00, 1.00)]]),
    "C": (0.64, [_arc(0.34, 0.50, 0.34, 0.50, 48, 312, 14)]),
    "D": (0.62, [[(0.00, 1.00), (0.00, 0.00), (0.22, 0.00)] + _arc(0.22, 0.50, 0.40, 0.50, 270, 450, 12) + [(0.00, 1.00)]]),
    "E": (0.54, [[(0.54, 0.00), (0.00, 0.00), (0.00, 1.00), (0.54, 1.00)], [(0.00, 0.50), (0.46, 0.50)]]),
    "F": (0.52, [[(0.52, 0.00), (0.00, 0.00), (0.00, 1.00)], [(0.00, 0.50), (0.44, 0.50)]]),
    "G": (0.68, [[(0.38, 0.52), (0.68, 0.52)] + _arc(0.34, 0.52, 0.34, 0.50, 0, 312, 15)]),
    "H": (0.62, [[(0.00, 0.00), (0.00, 1.00)], [(0.62, 0.00), (0.62, 1.00)], [(0.00, 0.50), (0.62, 0.50)]]),
    "I": (0.00, [[(0.00, 0.00), (0.00, 1.00)]]),
    "J": (0.46, [[(0.46, 0.00), (0.46, 0.72)] + _arc(0.23, 0.72, 0.23, 0.28, 0, 165, 7)]),
    "K": (0.60, [[(0.00, 0.00), (0.00, 1.00)], [(0.58, 0.00), (0.00, 0.60)], [(0.20, 0.42), (0.60, 1.00)]]),
    "L": (0.50, [[(0.00, 0.00), (0.00, 1.00), (0.50, 1.00)]]),
    "M": (0.78, [[(0.00, 1.00), (0.00, 0.00), (0.39, 0.70), (0.78, 0.00), (0.78, 1.00)]]),
    "N": (0.62, [[(0.00, 1.00), (0.00, 0.00), (0.62, 1.00), (0.62, 0.00)]]),
    "O": (0.70, [_arc(0.35, 0.50, 0.35, 0.50, 0, 360, 20)]),
    "P": (0.58, [[(0.00, 1.00), (0.00, 0.00), (0.30, 0.00)] + _arc(0.30, 0.27, 0.26, 0.27, 270, 450, 8) + [(0.00, 0.54)]]),
    "Q": (0.70, [_arc(0.35, 0.50, 0.35, 0.50, 0, 360, 20), [(0.44, 0.74), (0.70, 1.02)]]),
    "R": (0.60, [[(0.00, 1.00), (0.00, 0.00), (0.30, 0.00)] + _arc(0.30, 0.27, 0.26, 0.27, 270, 450, 8) + [(0.00, 0.54)],
                 [(0.28, 0.54), (0.60, 1.00)]]),
    "S": (0.58, [_arc(0.30, 0.26, 0.26, 0.26, 325, 90, 9) + _arc(0.29, 0.75, 0.29, 0.25, 270, 500, 10)]),
    "T": (0.62, [[(0.00, 0.00), (0.62, 0.00)], [(0.31, 0.00), (0.31, 1.00)]]),
    "U": (0.62, [[(0.00, 0.00), (0.00, 0.66)] + _arc(0.31, 0.66, 0.31, 0.34, 180, 0, 10) + [(0.62, 0.00)]]),
    "V": (0.64, [[(0.00, 0.00), (0.32, 1.00), (0.64, 0.00)]]),
    "W": (0.88, [[(0.00, 0.00), (0.21, 1.00), (0.44, 0.22), (0.67, 1.00), (0.88, 0.00)]]),
    "X": (0.60, [[(0.00, 0.00), (0.60, 1.00)], [(0.60, 0.00), (0.00, 1.00)]]),
    "Y": (0.62, [[(0.00, 0.00), (0.31, 0.52), (0.62, 0.00)], [(0.31, 0.52), (0.31, 1.00)]]),
    "Z": (0.58, [[(0.02, 0.00), (0.58, 0.00), (0.00, 1.00), (0.58, 1.00)]]),
    ":": (0.00, [[(0.00, 0.30)], [(0.00, 0.82)]]),
    ".": (0.00, [[(0.00, 1.00)]]),
    ",": (0.08, [[(0.08, 0.98), (0.00, 1.16)]]),
    "-": (0.36, [[(0.00, 0.56), (0.36, 0.56)]]),
    "+": (0.46, [[(0.00, 0.56), (0.46, 0.56)], [(0.23, 0.33), (0.23, 0.79)]]),
    "/": (0.40, [[(0.40, 0.00), (0.00, 1.00)]]),
    "%": (0.72, [_arc(0.15, 0.20, 0.15, 0.20, 0, 360, 10), _arc(0.57, 0.80, 0.15, 0.20, 0, 360, 10),
                 [(0.60, 0.00), (0.12, 1.00)]]),
    "\u00b0": (0.26, [_arc(0.13, 0.14, 0.13, 0.14, 0, 360, 10)]),
    "'": (0.00, [[(0.00, 0.00), (0.00, 0.22)]]),
    "!": (0.00, [[(0.00, 0.00), (0.00, 0.66)], [(0.00, 1.00)]]),
    "?": (0.50, [_arc(0.25, 0.25, 0.25, 0.25, 180, 430, 9) + [(0.25, 0.52), (0.25, 0.68)], [(0.25, 1.00)]]),
    "(": (0.22, [_arc(0.42, 0.50, 0.42, 0.62, 122, 238, 8)]),
    ")": (0.22, [_arc(-0.20, 0.50, 0.42, 0.62, 58, -58, 8)]),
    "$": (0.58, [_arc(0.30, 0.30, 0.26, 0.22, 325, 90, 9) + _arc(0.29, 0.72, 0.29, 0.22, 270, 500, 10),
                 [(0.29, -0.08), (0.29, 1.10)]]),
    "&": (0.66, [[(0.64, 1.00), (0.16, 0.30)] + _arc(0.30, 0.20, 0.17, 0.20, 150, 400, 8) + [(0.06, 0.62)]
                 + _arc(0.26, 0.76, 0.24, 0.24, 215, -10, 8) + [(0.64, 0.50)]]),
    "#": (0.62, [[(0.20, 0.00), (0.10, 1.00)], [(0.52, 0.00), (0.42, 1.00)], [(0.02, 0.34), (0.62, 0.34)],
                 [(0.00, 0.68), (0.60, 0.68)]]),
    "=": (0.44, [[(0.00, 0.40), (0.44, 0.40)], [(0.00, 0.70), (0.44, 0.70)]]),
    "<": (0.42, [[(0.42, 0.20), (0.00, 0.56), (0.42, 0.92)]]),
    ">": (0.42, [[(0.00, 0.20), (0.42, 0.56), (0.00, 0.92)]]),
    "_": (0.50, [[(0.00, 1.10), (0.50, 1.10)]]),
    "\u25b2": (0.50, [[(0.25, 0.30), (0.50, 0.78), (0.00, 0.78), (0.25, 0.30)]]),
    "\u25bc": (0.50, [[(0.25, 0.78), (0.50, 0.30), (0.00, 0.30), (0.25, 0.78)]]),
}
_masks = {}

def _glyph(ch, size, weight):
    """(advance in pixels, [(dx, dy, coverage), ...]) of one character at a size; kept once computed."""
    key = (ch, size, weight)
    m = _masks.get(key)
    if m is None:
        width, strokes = GLYPHS.get(ch, GLYPHS[" "])
        t = max(1.0, size * weight)                           # pen thickness
        s = size - t                                          # the strokes' centre lines span this height
        cover = {}
        for pts in strokes:
            for k, v in _coverage([(t / 2.0 + px * s, t / 2.0 + py * s) for px, py in pts], t).items():
                if v > cover.get(k, 0.0):
                    cover[k] = v
        gap = max(1, int(size * 0.12 + 0.5)) if strokes else 0
        m = _masks[key] = (int(width * s + t + 0.999) + gap, [(x, y, v) for (x, y), v in cover.items() if v > 0.03])
    return m

def smooth_width(s, size, weight=0.15):
    """Width in pixels of text drawn with draw_smooth."""
    return sum(_glyph(ch, size, weight)[0] for ch in s) - (max(1, int(size * 0.12 + 0.5)) if s.strip() else 0)

def draw_smooth(cv, s, x, y, size, color, weight=0.15):
    """Text in the smooth rounded typeface: `size` is the height of capitals and digits in pixels (from about 9 up;
    use draw_text for small labels), weight the pen thickness as a share of it (0.12 light, 0.15 regular, 0.19 bold)."""
    x = int(round(x))
    for ch in s:
        adv, dots = _glyph(ch, size, weight)
        for dx, dy, v in dots:
            cv.blend(x + dx, y + dy, color, v)
        x += adv

def csmooth(cv, s, y, size, color, weight=0.15, cx=CX):
    draw_smooth(cv, s, cx - smooth_width(s, size, weight) / 2.0, y, size, color, weight)

def rsmooth(cv, s, xr, y, size, color, weight=0.15):
    draw_smooth(cv, s, xr - smooth_width(s, size, weight) + 1, y, size, color, weight)

def fit_size(s, max_w, sizes, weight=0.15):
    """The first of `sizes` (give them largest first) at which the text is at most max_w pixels wide."""
    for size in sizes:
        if smooth_width(s, size, weight) <= max_w:
            return size
    return sizes[-1]

def header(cv, title, color, right="", right_color=LABEL2):
    """The top line of a page: its name in the page's colour on the left, secondary information on the right."""
    draw_smooth(cv, title, L, 2, 8, color, 0.17)
    if right:
        rsmooth(cv, right, R, 2, 8, right_color, 0.14)

def footer(cv, s, color=GRAY1):
    """One line of small text at the bottom: a key hint, a source, a date."""
    csmooth(cv, s, 77, 7, color, 0.15)

def bar(cv, x, y, w, h, frac, color, track=GRAY5):
    """A capsule-shaped progress bar."""
    cv.rrect(x, y, w, h, h / 2.0, track)
    fill = int(w * max(0.0, min(1.0, frac)) + 0.5)
    if fill > 0:
        cv.rrect(x, y, max(fill, h), h, h / 2.0, color)

# what an INS chord means when the app does not say otherwise (an app's INS_KEYS overrides, None removes one)
INS_DEFAULT = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
               "INS+LEFT": "LEFT", "INS+RIGHT": "RIGHT", "INS+UP": "UP", "INS+DOWN": "DOWN", "INS+ESC": "QUIT"}

def ins_label(key, own=None):
    """How to press one of the app's keys (e.g. "F9") with INS, for on-screen hints: "INS", "INS+>", "INS+BKSP" ...
    Inside the carousel a page's F9/F10/F11 are reached with INS+1/2/3; on its own, the app's INS_KEYS (pass it as
    `own`) over the kit's defaults. Falls back to the key's own name."""
    if "PAGE_FUNCS" in globals():
        return {"F9": "INS+1", "F10": "INS+2", "F11": "INS+3"}.get(key, key)
    table = dict(INS_DEFAULT)
    table.update({k: v for k, v in (own or {}).items()})
    short = {"LEFT": "<", "RIGHT": ">", "BACKSPACE": "BKSP", "DOWN": "DN"}
    order = list(own or {}) + [c for c in table if c not in (own or {})]       # the app's own chords first
    chords = [c for c in order if table.get(c) == key]
    if not chords:
        return key
    best = "INS" if "INS" in chords else chords[0]
    return best if best == "INS" else "INS+" + short.get(best[4:], best[4:])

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

CONFIG = os.path.join(os.path.dirname(SAVE), "config.json")     # written by the store page (app.json "options")

def load_options(defaults):
    """The settings made on the store page, merged over the defaults the same way as load_settings. Cheap enough to
    call every few seconds, so a change on the store page applies while the app runs."""
    out = dict(defaults)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            d = json.load(f)
        for k, v in defaults.items():
            if type(d.get(k)) is type(v) or (type(v) in (int, float) and type(d.get(k)) in (int, float)):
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
# ---------------------------------------------------------------- faces (24x16 screen on OMNI's helmet)
PAL = {"r": (255, 70, 50), "y": (255, 225, 70), "k": (255, 120, 180), "p": (130, 90, 210), "g": (150, 150, 165),
       "w": (255, 255, 255), "+": (80, 220, 255), "G": (80, 255, 120), "o": (255, 150, 40)}
MAINC = {"W": (255, 255, 255), "P": (255, 120, 180), "G": (80, 255, 120), "Y": (255, 225, 70), "R": (255, 70, 60),
         "C": (80, 220, 255), "O": (255, 150, 40), "V": (170, 110, 255), "B": (90, 150, 255)}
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
G3 = {"?": "111001010000010", "!": "010010010000010", "$": "011110010011110"}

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
                        for y, row in enumerate(("..r..", ".rrr.", "rryrr", ".rrr.")) for x, ch in enumerate(row)
                        if ch != "."],
    "gloom": _pts((90, 90, 220), [(9, 0), (9, 1), (9, 2), (12, 0), (12, 1), (12, 2), (12, 3), (15, 0), (15, 1), (15, 2)]),
    "dollars": lambda p: (_g3(p, "$", 21, 0, (80, 255, 120)), _g3(p, "$", 0, 0, (80, 255, 120))),
    "stars": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 10, 21)],
    "spark": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 21)],
    "snow": _pts((230, 240, 255), [(1, 1), (22, 2), (3, 13), (20, 12), (11, 0), (8, 14), (15, 14)]),
}

# name | eyes (left,right) | mouth | extras | colour | mood category | words that show it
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

def parse_expr(src):
    """The table above -> ({face name: face}, {word: face name})."""
    expr, kw = {}, {}
    for line in src.strip().splitlines():
        n, eyes, mouth, ex, col, cat, kws = line.split("|")
        left, _, right = eyes.partition(",")
        expr[n] = dict(eyes=(left, right or left), mouth=mouth, extras=[x for x in ex.split(",") if x], col=col, cat=cat)
        for k in [k for k in kws.split(",") if k]:
            kw.setdefault(k, n)
    return expr, kw

EXPR, KW = parse_expr(EXPR_SRC)
MAXKW = max(len(k) for k in KW)

# ---- more looks for Omni Moods. They live only in EXPR_ALL: EXPR, KW and the rows above are what the game uses.
PAL.update({"d": (34, 38, 56), "e": (130, 145, 190), "z": (200, 200, 255)})
EYES.update({
    # Ready to Rock: a stern brow over a small bar on each side; the right brow is raised one step higher.
    "rock_l": [".......", "##.....", ".###...", "...###.", ".......", ".#####.", ".#####."],
    "rock_r": ["##.....", ".###...", "...###.", ".......", ".......", ".#####.", ".#####."],
    # sunglasses: a frame, a dark lens and a glint (the bridge and the arms are the "shades2" extra)
    "lens": ["########", "#dddewd#", "#ddewdd#", "#dewddd#", "#dddddd#", ".######."],
    "heart2": [".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."],
    "dot2": [".###.", "#w###", "#####", "#####", ".###."],
    "gt": ["#....", ".##..", "..###", ".##..", "#...."],
    "brow_dot": ["#####", ".....", ".###.", ".###.", "....."],
    "sq": ["#####", "#w###", "#####", "#####", "....."],
    "closed": [".....", ".....", ".....", ".....", "#####", "#####"],
    "specs": [".#####.", "#.....#", "#.###.#", "#.###.#", "#.###.#", "#.....#", ".#####."],
    "oval": [".##.", "####", "####", "####", ".##."],
    "almond": [".......", "###....", ".#####.", "..#####", "...###."],
})
MOUTHS.update({
    "rock": ["........#", "#......#.", ".######.."],
    "mini": ["#.#", ".#."],
    "grill": ["#.#.#.#.#"],
    "bar": ["#########", "#.###...#", "#########"],
})
MOUTH_Y = {"rock": 10, "mini": 11, "bar": 10}

def _rows(p, rows, x, y, col=None):
    """A little picture for EXTRAS: letters from PAL (or `col` for '#'), '.' is empty."""
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch != ".":
                p(x + i, y + j, col if (ch == "#" and col) else PAL.get(ch, col))

EXTRAS.update({
    "shades2": lambda p: [p(x, y, (255, 255, 255)) for x, y in ((11, 3), (12, 3), (1, 3), (2, 3), (21, 3), (22, 3))],
    "heart1": lambda p: _rows(p, ["k.k", "kkk", ".k."], 21, 0),
    "confetti": lambda p: [p(x, y, PAL[c]) for x, y, c in (
        (1, 1, "r"), (5, 0, "y"), (9, 1, "+"), (12, 0, "k"), (15, 1, "G"), (19, 0, "o"), (22, 1, "+"), (0, 6, "y"),
        (23, 7, "k"), (1, 11, "G"), (22, 12, "r"), (3, 14, "+"), (8, 15, "y"), (14, 14, "k"), (20, 15, "G"))],
    "leds": lambda p: [p(x, 0, PAL[c]) for x, c in ((9, "r"), (11, "y"), (13, "G"), (15, "+"))],
    "matrix": lambda p: [p(x, y, (40 + 30 * ((x + y) % 3), 255 - 70 * ((x + y) % 3), 90)) for x in (0, 1, 22, 23)
                         for y in range(0, 16) if (y + x * 2) % 3],
    "spin": lambda p: [p(x, y, c) for x, y, c in ((9, 0, (90, 90, 90)), (12, 0, (160, 160, 160)), (15, 0, (255, 255, 255)))],
    "zzz2": lambda p: (_rows(p, ["#####", "...#.", "..#..", ".#...", "#####"], 19, 0, PAL["z"]),
                       _rows(p, ["###", "..#", "###"], 14, 0, PAL["z"])),
    "drop": lambda p: _rows(p, [".+.", "+++", "+++", ".+."], 0, 0),
    "specs2": lambda p: [p(x, 5, (255, 255, 255)) for x in (10, 11, 12, 13)],
    "whisk": lambda p: [p(x, y, (200, 200, 210)) for x, y in ((0, 9), (1, 9), (0, 11), (1, 11), (22, 9), (23, 9),
                                                              (22, 11), (23, 11))],
    "ears": lambda p: (_rows(p, ["#..", "##.", "###"], 0, 0, (200, 200, 210)),
                       _rows(p, ["..#", ".##", "###"], 21, 0, (200, 200, 210))),
    "wisp": lambda p: [p(x, y, PAL["p"]) for x, y in ((1, 9), (2, 10), (1, 11), (2, 12), (22, 9), (21, 10), (22, 11),
                                                      (21, 12), (11, 15), (12, 14), (13, 15))],
})

MOOD_SRC = """
ready_to_rock|rock_l,rock_r|rock||W|cool|
chilled_out|lens|tiny|shades2|W|cool|
brave2|rock_l|smile|spark|O|cool|
in_love|heart2|mini||W|love|
thanks2|happy|smile|blush,spark|P|love|
hug2|smile|smile|blush,hearts|P|love|
crush|dot2|mini|blush,heart1|P|love|
party_time|happy|grin|confetti|Y|joy|
giggles|gt|grin|blush|W|joy|
focused|brow_dot|flat||C|calm|
study2|specs|mini|specs2,ques|W|brain|
hacking|serious|smirk|matrix|G|dark|
loading2|dot|bar|spin|W|calm|
sleepy2|closed|flat|zzz2|W|sleep|
yawn2|closed|yawn||W|sleep|
stressed2|dizzy|teeth|drop,vein|R|stress|
oops2|dot|wavy|drop|W|stress|
salty2|angry|flat|drop|C|anger|
scared2|shock|wavy|drop|C|stress|
ghost2|oval|o|wisp|V|tired|
alien2|almond|tiny||G|calm|
robot2|sq|grill|leds|C|calm|
cat2|dot2|cat|whisk,ears|W|joy|
"""
EXPR_ALL = dict(EXPR)
EXPR_ALL.update(parse_expr(MOOD_SRC)[0])

def bitmap(cv, rows, x, y, main, mirror=False):
    """Rows of characters as pixels: '#' in the main colour, other letters from PAL, '.' transparent."""
    for r, row in enumerate(rows):
        if mirror:
            row = row[::-1]
        for k, ch in enumerate(row):
            if ch != ".":
                cv.pset(x + k, y + r, main if ch == "#" else PAL.get(ch, main))

def ellipse(cv, cx, cy, rx, ry, colorfn):
    for y in range(int(cy - ry), int(cy + ry) + 1):
        dy = (y - cy) / ry
        if abs(dy) > 1:
            continue
        hw = rx * math.sqrt(1 - dy * dy)
        for x in range(int(round(cx - hw)), int(round(cx + hw)) + 1):
            cv.pset(x, y, colorfn(x, y))

def draw_face(cv, fx, fy, name):
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    cv.rect(fx, fy, 24, 16, SCREEN_BG)
    right = EYES[e["eyes"][1]]
    bitmap(cv, EYES[e["eyes"][0]], fx + 3, fy + 2, main)
    bitmap(cv, right, fx + 21 - len(right[0]), fy + 2, main, mirror=True)       # (16 for the 5 wide eyes of the game)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(cv, m, fx + (24 - len(m[0])) // 2, fy + MOUTH_Y.get(e["mouth"], 10), main)
    for x in e["extras"]:
        EXTRAS[x](lambda px, py, c: cv.pset(fx + px, fy + py, c))

# ---------------------------------------------------------------- OMNI and his rivals (pixel sprites)
HELM, HELM_HI, HELM_SH, HELM_DK = (205, 205, 215), (240, 240, 248), (150, 150, 165), (95, 75, 120)
HOOD, HOOD_SH, HOOD_HI = (205, 35, 40), (140, 20, 30), (235, 70, 70)
GLOVE, LEG, BOOT, BOOT_SH = (55, 55, 65), (70, 70, 85), (190, 190, 200), (110, 110, 125)
SCREEN_BG, ROGRED = (8, 8, 12), (220, 50, 50)

def draw_omni(cv, ox, oy, face):
    """OMNI, 44 x 57 pixels, top-left at (ox, oy)."""
    cx = ox + 22
    for sx in (0, 35):                                     # ear pods
        cv.rect(ox + sx, oy + 3, 9, 6, HELM)
        cv.rect(ox + sx + 2, oy + 5, 5, 2, ROGRED)
        cv.rect(ox + sx, oy + 8, 9, 1, HELM_DK)

    def hc(x, y):
        if x >= cx + 15 or (x >= cx + 11 and y > oy + 24):
            return HELM_DK
        if x >= cx + 11 or y >= oy + 29:
            return HELM_SH
        if y < oy + 8 and x < cx - 4:
            return HELM_HI
        return HELM
    ellipse(cv, cx, oy + 17, 21, 16, hc)
    cv.rect(cx - 6, oy + 3, 3, 1, ROGRED)
    cv.rect(cx + 3, oy + 3, 3, 1, ROGRED)
    cv.rect(ox + 9, oy + 8, 26, 20, SCREEN_BG)             # face screen
    cv.rect(ox + 8, oy + 9, 28, 18, SCREEN_BG)
    draw_face(cv, ox + 10, oy + 10, face)
    ellipse(cv, cx, oy + 33, 17, 3, lambda x, y: HOOD_SH)  # hood collar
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
    cv.rect(cx - 5, oy + 36, 10, 1, WHITE)                 # logo
    cv.rect(cx - 4, oy + 38, 8, 1, WHITE)
    cv.rect(cx - 3, oy + 39, 3, 1, WHITE)
    for sx in (-3, 3):                                     # hood strings
        cv.rect(cx + sx, oy + 33, 1, 2, WHITE)
    for sx in (-9, 3):                                     # legs + boots
        cv.rect(cx + sx, oy + 48, 7, 5, LEG)
        cv.rect(cx + sx - 1, oy + 53, 9, 4, BOOT)
        cv.rect(cx + sx - 1, oy + 55, 9, 2, BOOT_SH)
        cv.rect(cx + sx, oy + 53, 7, 1, ROGRED)
    for dx, dy in ((19, 50), (20, 49), (21, 48), (21, 47), (20, 46)):   # cable tail
        cv.pset(cx + dx, oy + dy, (100, 100, 112))

# ---------------------------------------------------------------- OMNI's head, big (Omni Moods)
class _Zoom:
    """Looks like a Canvas to draw_face, but every pixel becomes sc x sc pixels at (ox, oy) on the real one."""
    def __init__(self, cv, ox, oy, sc):
        self.cv, self.ox, self.oy, self.sc = cv, ox, oy, sc
    def pset(self, x, y, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, self.sc, self.sc, c)
    def rect(self, x, y, w, h, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, w * self.sc, h * self.sc, c)

def draw_face_big(cv, x, y, name, scale=3):
    """The 24 x 16 face with its top-left corner at (x, y), every pixel scale x scale (so 72 x 48 at scale 3)."""
    draw_face(_Zoom(cv, x, y, max(1, int(scale))), 0, 0, name)

BIG_RED, BIG_RED_DK, BIG_RED_HI = (214, 38, 44), (110, 16, 26), (255, 150, 140)
BIG_FLASH, BIG_FLASH_HI = (255, 40, 52), (255, 235, 225)
BEZEL = (30, 30, 38)
CUP, CUP_HI, TAB = (52, 54, 64), (104, 106, 120), (40, 40, 50)
METAL_LO, METAL_HI = (96, 96, 110), (228, 228, 238)

def _geo(scale):
    """Sizes of the round head for a scale: R head radius, Rs screen radius, b/a ear half width / half length,
    W, H of the box and (cx, cy) the head centre inside it. Scale 1 is the gallery thumbnail, 2 the big head."""
    sc = max(1, int(scale))
    R = 14.0 if sc == 1 else 17.0 * sc
    g = dict(sc=sc, R=R, Rs=10.5 if sc == 1 else 0.74 * R, b=0.24 * R, a=0.07 * R, d=1.18 * R)
    ext = g["d"] * 0.7071 + g["b"] + g["a"] * 0.7071                  # how far the ear pods reach up and out
    cx = int(math.ceil(max(ext, R + 2.5)))
    cy = int(math.ceil(ext))
    g.update(cx=cx, cy=cy, W=2 * cx, H=cy + int(math.ceil(R)) + (0 if sc == 1 else 2))
    return g

def omni_big_size(scale=2):
    """(width, height) of draw_omni_big: 82 x 76 for the big head (scale 2), 34 x 31 for a gallery thumbnail (scale 1)."""
    g = _geo(scale)
    return g["W"], g["H"]

def _mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return (c1[0] + (c2[0] - c1[0]) * t, c1[1] + (c2[1] - c1[1]) * t, c1[2] + (c2[2] - c1[2]) * t)

def _helmet(cv, cx, cy, g):
    """The round metal head: light upper left, dark lower right, edge line, grey band, light bezel ring, black screen."""
    R, Rs, th = g["R"], g["Rs"], g["sc"] > 1
    rt, bt = (1.4, 2.0) if th else (1.0, 1.0)                    # bezel ring and grey band thickness
    for yy in range(int(cy - R - 2), int(cy + R + 3)):
        for xx in range(int(cx - R - 2), int(cx + R + 3)):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            d = (dx * dx + dy * dy) ** 0.5
            a = _cov(R - d)
            if a <= 0:
                continue
            u = (0.5 - 0.5 * (0.6 * dx + 0.8 * dy) / R) if d > 0 else 0.5
            t = 1.0 - max(0.0, min(1.0, u))                      # 1 on the upper left, 0 on the lower right
            body = _mix(METAL_LO, METAL_HI, t ** 1.2)
            col = _mix(body, _mix(METAL_LO, body, 0.55), _cov(d - (R - 1.1)))          # darker edge line
            col = _mix(col, _mix((52, 52, 66), body, 0.4), _cov(Rs + rt + bt - d))     # the grey band
            col = _mix(col, _mix((120, 120, 138), (246, 246, 252), t), _cov(Rs + rt - d))   # the bezel ring
            col = _mix(col, SCREEN_BG, _cov(Rs - d))
            cv.blend(xx, yy, (int(col[0]), int(col[1]), int(col[2])), a)

def _ear(cv, px, py, ux, uy, g, flash):
    """One ear pod: a capsule at (px, py) pointing along (ux, uy), grey housing, light rim, glossy red dome."""
    b, a, big = g["b"], g["a"], g["sc"] > 1
    p0, p1 = (px - ux * a, py - uy * a), (px + ux * a, py + uy * a)
    red, red_dk, hi = (BIG_FLASH, (140, 14, 24), BIG_FLASH_HI) if flash else (BIG_RED, BIG_RED_DK, BIG_RED_HI)
    cv.polyline([p0, p1], 2 * b + (1.4 if big else 1.0), (214, 214, 224))                       # light rim
    cv.polyline([p0, p1], 2 * b - (0.2 if big else 0.0), (128, 128, 144))                       # housing
    cv.polyline([(p0[0] - ux * 0.5, p0[1] - uy * 0.5), p1], 2 * b - (2.6 if big else 2.0), red_dk)   # dark seat
    o = 1.0 if big else 0.6                                                                    # dome, pushed outward
    cv.polyline([(p0[0] + ux * o, p0[1] + uy * o), (p1[0] + ux * o, p1[1] + uy * o)], 2 * b - (4.6 if big else 3.2), red)
    cv.dot(px + ux * o - 0.35 * b, py + uy * o - 0.45 * b, max(0.8, 0.24 * b), hi, 0.85)       # gloss

def _fits(pts, limit):
    return all(max(abs(x - 12), abs(x + 1 - 12)) ** 2 + max(abs(y - 8), abs(y + 1 - 8)) ** 2 <= limit * limit
               for x, y, _ in pts)

def _clusters(pts):
    """Group the pixels of an extra into pieces that touch (within 2 pixels)."""
    out = []
    for p in pts:
        near = [c for c in out if any(abs(p[0] - q[0]) <= 2 and abs(p[1] - q[1]) <= 2 for q in c)]
        for c in near:
            out.remove(c)
        out.append(sum(near, []) + [p])
    return out

def _inward(pts, limit, busy=()):
    """Move each piece of an extra the smallest step towards the middle so it fits the round screen (else clip it)."""
    res = []
    for c in _clusters(pts):
        best = None
        for sx in range(-3, 4):
            for sy in range(-3, 4):
                m = [(x + sx, y + sy, k) for x, y, k in c]
                cost = sx * sx + sy * sy + 30 * sum(1 for x, y, _ in m if (x, y) in busy)
                if _fits(m, limit) and (best is None or cost < best[0]):
                    best = (cost, m)
        res += best[1] if best else [q for q in c if _fits([q], limit)]
    return res

def draw_face_round(cv, fx, fy, name, sc, limit):
    """draw_face for a round screen: the 24 x 16 face at (fx, fy), every pixel sc x sc, extras moved inside the circle
    of radius `limit` (in face pixels) around the face's middle."""
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    px = lambda x, y, c: cv.rect(fx + x * sc, fy + y * sc, sc, sc, c)
    z = type("Z", (), dict(pset=staticmethod(px), rect=staticmethod(lambda *a: None)))
    busy = set()
    z2 = type("Z2", (), dict(pset=staticmethod(lambda x, y, c: (busy.add((x, y)), px(x, y, c))),
                             rect=staticmethod(lambda *a: None)))
    z = z2
    right = EYES[e["eyes"][1]]
    bitmap(z, EYES[e["eyes"][0]], 3, 2, main)
    bitmap(z, right, 21 - len(right[0]), 2, main, mirror=True)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(z, m, (24 - len(m[0])) // 2, MOUTH_Y.get(e["mouth"], 10), main)
    for k in e["extras"]:
        pts = []
        EXTRAS[k](lambda x, y, c: pts.append((x, y, c)))
        for x, y, c in _inward(pts, limit, busy):
            px(x, y, c)

def draw_omni_big(cv, x, y, face_name, scale=2, flash=False):
    """OMNI's round head like the real mascot: metal sphere, light bezel ring round a black circular screen, two red
    ear pods tilted 45 degrees at the top corners, a dark tab on top and dark cups at the sides. (x, y) is the
    top-left of the box omni_big_size(scale) gives. flash=True lights the ear pods up in ROG red with a halo.
    scale 2 is the big head (the face at 2x), scale 1 a small thumbnail with the face at 1x."""
    g = _geo(scale)
    sc, R, b = g["sc"], g["R"], g["b"]
    cx, cy = x + g["cx"], y + g["cy"]
    big = sc > 1
    ears = [(s * g["d"] * 0.7071, -g["d"] * 0.7071, s * 0.7071, -0.7071) for s in (-1, 1)]
    if flash:
        for ex, ey, _, _ in ears:
            cv.dot(cx + ex, cy + ey, b + (3.5 if big else 2.0), BIG_FLASH, 0.35)
    if big:                                                         # a hint of the red hoodie collar
        cv.rrect(cx - int(0.62 * R), cy + int(R) - 5, int(1.24 * R), 7, 3, (190, 34, 40))
        cv.rrect(cx - int(0.62 * R) + 2, cy + int(R) - 5, int(1.24 * R) - 4, 1, 1, BIG_RED_HI, 0.5)
    _helmet(cv, cx, cy, g)
    tw, th = (int(0.3 * R), 3) if big else (5, 2)                   # tab on top, cups at the sides
    cv.rrect(cx - tw // 2, cy - int(R) - th + 1, tw, th + 1, 1.2, TAB)
    cw, ch = (6, int(0.8 * R)) if big else (3, 11)
    for s in (-1, 1):
        px = cx + s * (R - 0.5) - cw / 2.0 + s * (cw / 2.0 - 0.5)
        cv.rrect(int(round(px)), int(round(cy - ch / 2.0 - 1)), cw, ch, cw / 2.0 if not big else 2.6, CUP)
        cv.rrect(int(round(px + (0 if s < 0 else cw - 1))), int(round(cy - ch / 2.0 + 2)), 1, ch - 6, 0.5, CUP_HI, 0.8)
    for ex, ey, ux, uy in ears:
        _ear(cv, cx + ex, cy + ey, ux, uy, g, flash)
    fx, fy = cx - 12 * sc, cy - 8 * sc
    draw_face_round(cv, fx, fy, face_name, sc, g["Rs"] / sc + 0.15)

# ---------------------------------------------------------------- the app
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}                   # letters, digits ...: taken only in TALK mode
KEYS.update({0x30 + i: str(i) for i in range(10)})
KEYS.update({0x60 + i: str(i) for i in range(10)})                  # number pad
KEYS.update({0x20: "SPACE", 0x08: "BACK", 0x0D: "ENTER", 0x1B: "ESC", 0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = ()
# hold INS: outside TALK mode only function keys are swallowed, so these chords are the way to play
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "ENTER", "INS+SPACE": "SPACE",
            "INS+BACKSPACE": "BACK", "INS+1": "1", "INS+2": "2", "INS+3": "3", "INS+4": "4", "INS+P": "P"}

TYPED = queue.SimpleQueue()                    # every key press seen by the hook (vk), handled on the main loop

def watch_key(vk):
    TYPED.put(vk)

def vk_char(vk):
    """A typed key as a character: 'A'-'Z', '0'-'9' (number row or pad), or '' for anything else."""
    if 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return chr(vk - 0x30)
    return ""

def draw_enemy(cv, x, y, color):
    """A rival robot in the brand's colour, 30 x 44 pixels from (x, y - 6)."""
    dark = tuple(int(c * 0.55) for c in color)
    cv.rect(x + 3, y, 24, 22, color)
    cv.rect(x, y + 3, 30, 16, color)
    cv.rect(x + 4, y + 4, 22, 14, SCREEN_BG)
    bitmap(cv, EYES["angry"], x + 6, y + 6, (255, 70, 60))
    bitmap(cv, EYES["angry"], x + 19, y + 6, (255, 70, 60), mirror=True)
    cv.rect(x + 10, y + 15, 10, 1, WHITE)
    cv.rect(x + 14, y - 4, 2, 4, dark)
    cv.rect(x + 13, y - 6, 4, 3, color)
    cv.rect(x + 5, y + 23, 20, 10, dark)
    cv.rect(x + 7, y + 33, 6, 5, dark)
    cv.rect(x + 17, y + 33, 6, 5, dark)
    cv.rect(x + 11, y + 26, 8, 2, color)

def icon(cv, kind, x, y):
    """A 7 x 7 picture of what OMNI is doing."""
    if kind == "train":                                    # dumbbell
        cv.rect(x, y + 1, 2, 5, LABEL); cv.rect(x + 2, y + 3, 3, 1, GRAY1); cv.rect(x + 5, y + 1, 2, 5, LABEL)
    elif kind == "work":                                   # coin
        bitmap(cv, [".yyy.", "yoyyy", "yyoyy", "yyyoy", ".yyy."], x + 1, y + 1, SYS_YELLOW)
    elif kind == "rest":                                   # Z
        cv.polyline([(x + 1, y + 1), (x + 6, y + 1), (x + 1, y + 6), (x + 6, y + 6)], 1.2, (200, 200, 255))
    elif kind == "social":                                 # heart
        bitmap(cv, [".k.k.", "kkkkk", ".kkk.", "..k.."], x + 1, y + 1, SYS_PINK)

# ---------------------------------------------------------------- game data (unchanged from version 1)
COST_AP, AP_CAP, DAYS = 10, 40, 360
ROUND_S, GAP_S, RESULT_S = 6.0, 1.8, 5.0
MSG_S, EMO_S, EMO_CD_S, ACT_S, HINT_S, TALK_IDLE_S = 2.2, 4.0, 1.5, 2.5, 6.0, 60.0
MATCHES = {                    # day: (name, power, colour)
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
         75: ("SCOUT NOTICED YOU", {"fans": 5, "stress": 3}),
         100: ("BOOTCAMP START", {"int": 2, "pwr": 2, "fatigue": 10}),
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
STAT_NAME = {"stress": "STRESS", "bond": "BOND", "cha": "CHA", "gold": "$", "fatigue": "FATIGUE", "sta": "STA",
             "ap": "AP", "int": "INT", "pwr": "PWR", "dark": "DARK", "fans": "FANS"}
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
GOALS = ("FPS", "LOL", "FAKER")
ACTS = ("train", "work", "rest", "social")
ACT_FACE = {"train": "gym", "work": "busy", "rest": "sleep", "social": "happy"}
HOME, TOP, BOT = set("ASDFGHJKL"), set("QWERTYUIOP"), set("ZXCVBNM")
RUN_FIELDS = ["day", "sta", "gold", "ap", "int", "cha", "pwr", "stress", "fatigue", "bond", "fans", "dark", "wins",
              "losses", "rank", "goal", "faker_win"]
VIEWS = ("OMNI", "STATS", "NEXT")

def clean_run(r):
    """A saved run (version 1 format) checked field by field; None when it cannot be continued."""
    if not isinstance(r, dict):
        return None
    out = {}
    for k in RUN_FIELDS:
        v = r.get(k)
        if k == "goal":
            if v not in GOALS:
                return None
        elif k == "faker_win":
            v = bool(v)
        elif isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        out[k] = v
    out["day"] = max(1, min(DAYS, int(out["day"])))
    for k in ("wins", "losses", "rank"):
        out[k] = int(out[k])
    done = r.get("done", [])
    out["done"] = sorted(d for d in done if isinstance(d, int)) if isinstance(done, list) else []
    return out

class App:
    def __init__(self, clock=time.monotonic, rng=None, persist=True, path=None):
        self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
        self.path = path or SAVE                                   # azoth_omni_save.json, as in version 1
        self.paused, self.talking, self.talk_last = False, False, 0.0
        self.endings, self.saved_run = set(), None
        self.state, self.view, self.sel = "title", 0, 0
        self.hint_until = self.clock() + HINT_S
        self._blank()
        if persist:
            self._load()
        self.sel = 0 if self.saved_run else 3                      # title rows: CONTINUE, FPS, LOL, FAKER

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

    # ---------------------------------------------------------- start / stop / saving
    def start(self):
        typing_paused.set()                    # letters and digits reach other programs unless TALK mode is on

    def stop(self):
        typing_paused.clear()
        if self.state in ("play", "match"):
            self.save()                        # (version 1 also saved on the title screen, which lost the saved run)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            ends = d.get("endings", [])
            self.endings = {e for e in ends if e in ENDINGS} if isinstance(ends, list) else set()
            self.saved_run = clean_run(d.get("run"))
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def save(self):
        run = None
        if self.state in ("play", "match") and self.day >= 1:
            run = {k: getattr(self, k) for k in RUN_FIELDS}
            run["done"] = sorted(self.done)
        self.saved_run = run
        if not self.persist:
            return
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"endings": sorted(self.endings), "run": run}, f)
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass

    def start_new(self, goal, now):
        self._talk(False)
        self._blank(); self.goal = goal; self.state = "play"; self.view = 0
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
        self.state, self.view = "play", 0
        self._msg("WELCOME BACK", now)
        self._day_events(now, random_ok=False)

    # ---------------------------------------------------------- helpers
    def _msg(self, text, now):
        start = max([now] + [m[2] for m in self.msgs])
        self.msgs = [m for m in self.msgs if m[2] > now]
        self.msgs.append((text, start, start + MSG_S))

    def apply(self, d):
        for k, v in d.items():
            x = getattr(self, k) + v
            if k in ("gold", "dark"):
                x = max(0.0, x)
            elif k == "ap":
                x = max(0.0, min(AP_CAP, x))
            else:
                x = max(0.0, min(100.0, x))
            setattr(self, k, x)

    def power(self):
        wi, wp = {"FPS": (0.3, 0.65), "LOL": (0.65, 0.3), "FAKER": (0.5, 0.5)}[self.goal]
        p = self.int * wi + self.pwr * wp + self.cha * 0.2
        return p * (0.9 if self.stress > 70 else 1.0) * (0.9 if self.fatigue > 70 else 1.0) * (1.05 if self.bond >= 60 else 1.0)

    def _talk(self, on):
        """TALK mode takes letters, digits, Space, Backspace, Enter and Esc; leaving it gives them back."""
        self.talking = on
        self.talk_last = self.clock()
        if not on:
            self.buf = ""
        (typing_paused.clear if on else typing_paused.set)()

    # ---------------------------------------------------------- input
    def drain(self, now=None):
        """Handle the key presses the hook saw (typing in any program) and return them."""
        got = []
        while True:
            try:
                got.append(TYPED.get_nowait())
            except queue.Empty:
                break
        if got and not self.talking:           # in TALK mode the same keys arrive through on_key
            now = self.clock() if now is None else now
            for vk in got:
                self.typed(vk, now)
        return got

    def typed(self, vk, now):
        """One key typed anywhere (not swallowed). Backspace undoes the last letter of a word being typed."""
        if vk == 0x08:
            self.buf = self.buf[:-1]
        ch = vk_char(vk)
        if ch and not self.paused:
            self._char(ch, now)

    def on_key(self, key):
        now = self.clock()
        self.hint_until = now + HINT_S
        if self.talking:
            self.drain(now)                    # (ignored: they come through here)
            self.talk_last = now
            self._tick(now)
            if key in ("ENTER", "ESC"):
                self._talk(False)
            elif key == "SPACE":
                self._poke(now)
            elif key == "BACK":
                self._pat(now)
            elif len(key) == 1:
                self._char(key, now)
            elif key in ("F10", "F11"):
                self.view = (self.view + (1 if key == "F11" else -1)) % len(VIEWS)
            elif key == "F9":
                self._decide(now)
            return
        if len(key) == 1:
            self._drain_chord(key, now)
        else:
            self.drain(now)
        self._tick(now)
        st = self.state
        if key == "P":
            self.paused = not self.paused
            self._msg("PAUSED" if self.paused else "LISTENING AGAIN", now)
        elif key == "SPACE":
            self._poke(now)
        elif st == "title":
            if key in ("F9", "ENTER"):
                self._pick(self.sel, now)
            elif key in ("F10", "F11"):
                rows = [0, 1, 2, 3] if self.saved_run else [1, 2, 3]
                i = rows.index(self.sel) if self.sel in rows else 0
                self.sel = rows[(i + (1 if key == "F11" else -1)) % len(rows)]
            elif key in ("1", "2", "3"):
                self._pick(int(key), now)
        elif st == "ending":
            if key in ("F9", "ENTER"):
                self.state = "title"; self.sel = 1 + GOALS.index(self.goal); self.save()
        elif st == "match":
            if key == "F9" and self.match["phase"] == "round":
                self.match["presses"] += 1
        elif st == "play":
            if key == "F9":
                self._decide(now)
            elif key in ("F10", "F11"):
                self.view = (self.view + (1 if key == "F11" else -1)) % len(VIEWS)
            elif key == "ENTER":
                self._talk(True)
            elif key == "BACK":
                self._pat(now)
            elif key in ("1", "2", "3", "4"):
                self._force(ACTS[int(key) - 1], now)

    def _drain_chord(self, key, now):
        """INS+1 or INS+P: the hook also reported that digit or letter as typed (once for the key itself and once for
        the name it was turned into). Those presses are the chord, not typing, so they do not feed OMNI."""
        got = []
        while True:
            try:
                got.append(TYPED.get_nowait())
            except queue.Empty:
                break
        drop = 0
        while got and drop < 2 and vk_char(got[-1]) == key:
            got.pop(); drop += 1
        for vk in got:
            self.typed(vk, now)
        return got

    def _pick(self, row, now):
        if row == 0:
            if self.saved_run:
                self.continue_run(now)
        elif 1 <= row <= 3:
            self.start_new(GOALS[row - 1], now)

    def _char(self, ch, now):
        """A letter or digit typed to OMNI (anywhere, or in TALK mode)."""
        self._tick(now)
        if self.state == "match":
            if self.match["phase"] == "round":
                self.match["presses"] += 1
            return
        if self.state != "play":
            return
        if ch.isdigit():
            self.apply({"ap": 2})
            self._maybe_act(now)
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

    def _poke(self, now):
        if self.state in ("play", "title"):
            self._emotion(self.rng.choice([n for n in EXPR if n != "normal"]), now, effect=False)

    def _pat(self, now):
        if self.state == "play":
            self.buf = self.buf[:-1]
            self.apply({"stress": -2})
            self.emo, self.emo_until = "happy", now + 2.0
            self._msg("PAT PAT STRESS-2", now)

    def _decide(self, now):
        if self.state != "play":
            return
        if self.ap < COST_AP:
            self._msg("NEED MORE AP", now)
        else:
            self._maybe_act(now)

    def _force(self, kind, now):
        if self.ap < COST_AP:
            self._msg("NEED MORE AP", now)
        else:
            self._act(kind, now)

    # ---------------------------------------------------------- emotions
    def _emotion(self, name, now, effect=True):
        e = EXPR[name]
        self.emo, self.emo_until = name, now + EMO_S
        txt = name.upper()
        if effect and now >= self.emo_cd:
            self.emo_cd = now + EMO_CD_S
            eff = CAT_EFFECT.get(e["cat"], [])
            self.apply({k: v for k, v in eff})
            big = [(k, v) for k, v in eff if abs(v) >= 1]
            if big:
                k, v = big[0]
                txt += " %s%+d" % (STAT_NAME[k], v)
        self.msgs = [(txt, now, now + 2.5)]

    # ---------------------------------------------------------- actions
    def _maybe_act(self, now):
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
        if self.state != "play" or self.ap < COST_AP:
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
            txt = "TRAIN %s+%d" % (STAT_NAME[stat], round(gain))
        elif kind == "work":
            earn = 14 + self.cha * 0.15 + r.uniform(0, 8)
            self.apply({"gold": earn, "sta": -10, "fatigue": 7, "stress": 3})
            txt = "WORK +$%d" % round(earn)
        elif kind == "rest":
            self.apply({"sta": 30, "fatigue": -28, "stress": -10, "gold": -2})
            txt = "REST WELL SLEPT"
        else:
            b = r.uniform(3, 6)
            self.apply({"bond": b, "cha": r.uniform(0.6, 1.4), "stress": -9, "sta": -6, "gold": -min(5, self.gold),
                        "fans": 1})
            txt = "HANGOUT BOND+%d" % round(b)
        self.last_act, self.act_until = kind, now + ACT_S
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

    # ---------------------------------------------------------- matches (real time: 6 s rounds, best of three)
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
        if self.talking and now - self.talk_last > TALK_IDLE_S:
            self._talk(False)                  # forgotten: give the keyboard back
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
        self._talk(False)
        self.ending = self.pick_ending()
        self.endings.add(self.ending)
        self.state = "ending"
        self.save()

    # ---------------------------------------------------------- snapshot for render()
    def face_name(self, now):
        if self.state == "match":
            m = self.match
            if m["phase"] == "round":
                return "clutch"
            if m["phase"] == "result":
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

    def next_event(self):
        """(days until the next match, its name, its power) or None after the last one."""
        for d in sorted(MATCHES):
            if d >= self.day and d not in self.done:
                name, power, _ = MATCHES[d]
                return d - self.day, name, power
        return None

    def snapshot(self):
        now = self.clock()
        self.drain(now)
        self._tick(now)
        msg = next((m[0] for m in self.msgs if m[1] <= now < m[2]), "")
        s = dict(state=self.state, paused=self.paused, face=self.face_name(now), endings=len(self.endings),
                 has_run=bool(self.saved_run), msg=msg, hint=now < self.hint_until, talking=self.talking)
        if self.state == "title":
            s.update(sel=self.sel)
        elif self.state == "play":
            nxt = self.next_event()
            s.update(day=self.day, gold=int(self.gold), act=self.last_act if now < self.act_until else "",
                     goal=self.goal, view=self.view, buf=self.buf if self.talking else "",
                     vals=tuple(int(x) for x in (self.sta, self.ap * 100 / AP_CAP, self.int, self.cha, self.pwr,
                                                 self.stress, self.fatigue, self.bond)),
                     fans=int(self.fans), wins=self.wins, losses=self.losses, power=int(self.power()),
                     next=nxt and (nxt[0], nxt[1], nxt[2]),
                     exam=next(((d - self.day, EXAMS[d]) for d in sorted(EXAMS) if d >= self.day and d not in self.done),
                               None))
        elif self.state == "match":
            m = self.match
            el = max(0.0, now - m["t0"]) if m["phase"] == "round" else 0.0
            you = m["you0"] + min(m["presses"], 45) * 0.35
            s.update(name=m["name"], color=m["color"], rnd=m["rnd"], pw=m["pw"], ew=m["ew"], phase=m["phase"],
                     text=m["text"], tug=int(100 * you / (you + m["et"])), left=max(0, int(ROUND_S - el + 0.999)),
                     presses=m["presses"], res=m["res"], reward=m["reward"])
        else:
            s.update(ending=self.ending, wins=self.wins, losses=self.losses, fans=int(self.fans),
                     bond=int(self.bond), gold=int(self.gold))
        return s

# ---------------------------------------------------------------- drawing
ACCENT = SYS_RED                                   # ROG red: the title and OMNI's own pages
OX, OY, PX = 22, 13, 71                            # OMNI's top-left corner; left edge of the right-hand panel
BARS = [("STA", SYS_GREEN), ("AP", SYS_CYAN), ("INT", SYS_BLUE), ("CHA", SYS_PINK), ("PWR", SYS_ORANGE),
        ("STRESS", SYS_PURPLE), ("FATIGUE", SYS_YELLOW), ("BOND", SYS_MINT)]

def fit_line(t, width, size=7, weight=0.15):
    """Cut text with '..' until it fits."""
    if smooth_width(t, size, weight) <= width:
        return t
    while t and smooth_width(t + "..", size, weight) > width:
        t = t[:-1]
    return t.rstrip() + ".."

def stat_row(cv, x, y, w, i, v):
    """One stat: its name and value on a line, a capsule under it. Stress and fatigue turn red at 80."""
    name, col = BARS[i]
    if i in (5, 6) and v >= 80:
        col = SYS_RED
    draw_smooth(cv, name, x, y, 7, LABEL2)
    rsmooth(cv, str(v), x + w - 1, y, 7, LABEL if not (i in (5, 6) and v >= 80) else SYS_RED)
    bar(cv, x, y + 9, w, 4, v / 100.0, col)

def view_dots(cv, n, k, y=5):
    for i in range(n):
        cv.dot(CX + (i - (n - 1) / 2.0) * 6, y + 0.5, 1.6, LABEL if i == k else GRAY4)

def foot(cv, s, play_hint):
    """The bottom line: a message, else PAUSED, else the key hint for a few seconds, else a quiet caption."""
    if s["msg"]:
        t = fit_line(s["msg"], R - L - (10 if s.get("act") else 0), 7, 0.16)
        w = smooth_width(t, 7, 0.16) + (10 if s.get("act") else 0)
        x = CX - w / 2.0
        if s.get("act"):
            icon(cv, s["act"], int(x), 77)
            x += 10
        draw_smooth(cv, t, x, 77, 7, SYS_YELLOW, 0.16)
    elif s["paused"]:
        footer(cv, "PAUSED  INS+P", SYS_ORANGE)
    elif s["hint"]:
        footer(cv, play_hint)
    else:
        return False
    return True

def render_title(cv, s):
    header(cv, "ROG OMNI", ACCENT, "%d/%d" % (s["endings"], len(ENDINGS)))
    draw_omni(cv, OX, OY, s["face"])
    rows = (["CONTINUE"] if s["has_run"] else []) + list(GOALS)
    first = 0 if s["has_run"] else 1
    draw_smooth(cv, "NEW GAME" if not s["has_run"] else "PLAY", PX, 14, 7, LABEL2)
    for j, name in enumerate(rows):
        row = first + j
        y = 24 + j * 12
        sel = row == s["sel"]
        col = SYS_GREEN if row == 0 else LABEL
        cv.rrect(PX, y, R - PX + 1, 11, 5, GRAY5 if sel else GRAY6)
        if sel:
            cv.rframe(PX, y, R - PX + 1, 11, 5, col, 1.0)
        if row:
            draw_smooth(cv, str(row), PX + 4, y + 2, 7, ACCENT, 0.17)
        draw_smooth(cv, name, PX + (12 if row else 5), y + 2, 7, col if sel or row == 0 else LABEL2, 0.16)
    if not foot(cv, s, "INS GO  INS+1/2/3 NEW"):
        footer(cv, "ENDINGS %d/%d" % (s["endings"], len(ENDINGS)))

def render_play(cv, s):
    v = s["vals"]
    header(cv, "DAY %d" % s["day"], ACCENT, "$%d" % s["gold"], SYS_YELLOW)
    view_dots(cv, len(VIEWS), s["view"])
    if s["talking"]:
        draw_omni(cv, OX, OY, s["face"])
        cv.rrect(PX, 14, R - PX + 1, 24, 5, GRAY6)
        cv.rframe(PX, 14, R - PX + 1, 24, 5, SYS_PINK, 1.0)
        draw_smooth(cv, "TALK", PX + 4, 17, 7, SYS_PINK, 0.17)
        t = s["buf"]
        while t and smooth_width(t, 8, 0.16) > R - PX - 10:
            t = t[1:]                                          # the end of what was typed
        draw_smooth(cv, t, PX + 4, 27, 8, LABEL, 0.16)
        cv.rect(int(PX + 4 + smooth_width(t, 8, 0.16) + (2 if t else 0)), 26, 1, 10, SYS_PINK)
        draw_smooth(cv, "SPACE POKE", PX, 41, 7, LABEL2)
        draw_smooth(cv, "BKSP PAT", PX, 50, 7, LABEL2)
        stat_row(cv, PX, 62, R - PX + 1, 1, v[1])
        if not foot(cv, s, "ENTER DONE  KEYS TAKEN"):
            footer(cv, "ENTER DONE  KEYS TAKEN")
        return
    view = VIEWS[s["view"]]
    if view == "OMNI":
        draw_omni(cv, OX, OY, s["face"])
        for j, i in enumerate((0, 1, 5, 6)):
            stat_row(cv, PX, 13 + j * 15, R - PX + 1, i, v[i])
    elif view == "STATS":
        w = (R - L - 6) // 2
        for i in range(8):
            stat_row(cv, L + (i // 4) * (w + 6), 13 + (i % 4) * 15, w, i, v[i])
    else:
        cv.rrect(X0 + 1, 13, X1 - X0 - 1, 29, 5, GRAY6)
        nxt = s["next"]
        if nxt:
            days, name, power = nxt
            col = next(c for n, p, c in MATCHES.values() if n == name)
            when = "TODAY" if days == 0 else "IN %d DAY%s" % (days, "" if days == 1 else "S")
            draw_smooth(cv, "NEXT MATCH " + when, L + 3, 16, 7, LABEL2)
            draw_smooth(cv, name, L + 3, 27, fit_size(name, 60, (9, 8, 7), 0.17), col, 0.17)
            pc = SYS_GREEN if s["power"] >= power else SYS_ORANGE
            rsmooth(cv, "%d VS %d" % (s["power"], power), R - 3, 29, 7, pc)
        else:
            draw_smooth(cv, "ALL MATCHES PLAYED", L + 3, 23, 7, LABEL2)
        rows = [("GOAL", s["goal"]), ("WINS - LOSSES", "%d - %d" % (s["wins"], s["losses"])), ("FANS", str(s["fans"]))]
        for j, (k, val) in enumerate(rows):
            draw_smooth(cv, k, L + 3, 46 + j * 10, 7, LABEL2)
            rsmooth(cv, val, R - 3, 46 + j * 10, 7, LABEL, 0.16)
    if not foot(cv, s, "INS GO  INS+1-4 DO  INS+<>"):
        nxt, exam = s["next"], s["exam"]
        if view != "NEXT":
            cap = "%s IN %d DAYS" % (nxt[1], nxt[0]) if nxt and nxt[0] > 1 else "INS+ENTER TALK"
        elif exam:
            cap = "EXAM IN %d DAYS  INT %d" % exam if exam[0] else "EXAM TODAY  INT %d" % exam[1]
        else:
            cap = "ENDINGS %d/%d" % (s["endings"], len(ENDINGS))
        footer(cv, fit_line(cap, R - L))

def render_match(cv, s):
    header(cv, "VS " + s["name"], s["color"], "%d - %d" % (s["pw"], s["ew"]), LABEL)
    draw_omni(cv, OX, OY, s["face"])
    pcx = (PX + R) // 2
    if s["phase"] == "result":
        win = s["res"] == "WIN"
        csmooth(cv, s["res"], 18, 16, SYS_GREEN if win else SYS_RED, 0.18, pcx)
        csmooth(cv, "%d - %d" % (s["pw"], s["ew"]), 41, 10, LABEL, 0.17, pcx)
        csmooth(cv, fit_line(s["reward"], R - PX + 1), 60, 7, SYS_YELLOW, 0.16, pcx)
        footer(cv, "MATCH OVER")
        return
    draw_enemy(cv, pcx - 15, 21, s["color"])
    csmooth(cv, "ROUND %d" % s["rnd"], 61, 7, LABEL2, 0.15, pcx)
    f = s["tug"] / 100.0                                       # tug of war: OMNI (cyan) against the rival (red)
    w = R - PX + 1
    cv.rrect(PX, 71, w, 4, 2, (120, 30, 30))
    cv.rrect(PX, 71, max(4, int(w * f)), 4, 2, SYS_CYAN)
    cv.rect(PX + w // 2, 69, 1, 8, LABEL)
    if s["phase"] == "round":
        bar(cv, L, 71, 42, 4, s["left"] / ROUND_S, SYS_YELLOW)
        draw_smooth(cv, "TYPE FAST!", L, 77, 7, SYS_YELLOW, 0.17)
        rsmooth(cv, str(s["presses"]), R, 77, 7, LABEL, 0.17)
    else:
        footer(cv, s["text"], SYS_GREEN if "WIN" in s["text"] else SYS_RED)

def render_ending(cv, s):
    title, sub, _ = ENDINGS[s["ending"]]
    header(cv, "ENDING", SYS_YELLOW, "%d/%d" % (s["endings"], len(ENDINGS)))
    draw_omni(cv, OX, OY, s["face"])
    draw_smooth(cv, title, PX, 14, fit_size(title, R - PX + 1, (12, 10, 9, 8, 7), 0.17), SYS_YELLOW, 0.17)
    for j, ln in enumerate(wrap_text(sub, 11)[:2]):
        draw_smooth(cv, ln, PX, 30 + j * 9, 7, LABEL)
    cv.rrect(PX, 47, R - PX + 1, 28, 5, GRAY6)
    for j, (k, val) in enumerate((("W - L", "%d - %d" % (s["wins"], s["losses"])), ("FANS", str(s["fans"])),
                                  ("BOND", str(s["bond"])))):
        draw_smooth(cv, k, PX + 4, 49 + j * 8, 7, LABEL2)
        rsmooth(cv, val, R - 4, 49 + j * 8, 7, LABEL, 0.16)
    footer(cv, "INS NEW GAME", SYS_GREEN)

def render(s):
    cv = Canvas()
    {"title": render_title, "play": render_play, "match": render_match, "ending": render_ending}[s["state"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self):
        self.t = 1000.0
    def __call__(self):
        return self.t

def _game(seed=5):
    clk = FakeClock()
    return App(clock=clk, rng=random.Random(seed), persist=False), clk

def previews():
    g, clk = _game()
    g.start_new("FAKER", clk())
    g.day, g.gold = 123, 345
    g.int, g.cha, g.pwr, g.sta, g.ap, g.stress, g.fatigue, g.bond = 42, 28, 55, 70, 24, 35, 45, 60
    clk.t += 9; g.msgs = []
    g._emotion("love", clk(), effect=False)
    g.msgs, g.hint_until = [], 0
    play = g.snapshot()
    m, mclk = _game()
    m.start_new("FAKER", mclk())
    m.day = 180; m.int, m.pwr = 60, 70
    m._start_match(180, mclk())
    m.match.update(pw=1, rnd=2, presses=17)
    mclk.t += 2.5
    m.hint_until = 0
    match = m.snapshot()
    e, _ = _game()
    e.endings = {"QUEEN", "LEGEND", "NORMAL"}
    e.state, e.ending, e.wins, e.losses, e.fans, e.bond = "ending", "QUEEN", 9, 1, 86, 74
    e.hint_until = 0
    return [("1_play.png", play), ("2_match.png", match), ("3_ending.png", e.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    shots = []
    check("faces and words", (len(EXPR) >= 120, len(KW) >= 300, all(v in EXPR for v in ACT_FACE.values())), (True,) * 3)
    check("every ending has a face", all(f in EXPR for _, _, f in ENDINGS.values()), True)
    check("INS chords name app keys", all(v in KEYS.values() for v in INS_KEYS.values()), True)

    # an old (version 1) save file is read and continued, and written back in the same format
    folder = tempfile.mkdtemp(prefix="azoth_omni_sim_")
    path = os.path.join(folder, "azoth_omni_save.json")
    old_run = {"day": 57, "sta": 44.5, "gold": 120.25, "ap": 6.0, "int": 21.0, "cha": 15.5, "pwr": 23.0,
               "stress": 30.0, "fatigue": 12.0, "bond": 33.0, "fans": 9.0, "dark": 0.0, "wins": 1, "losses": 0,
               "rank": 10, "goal": "LOL", "faker_win": False, "done": [10, 30, 45]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"endings": ["NORMAL", "DARK"], "run": old_run}, f)
    clk = FakeClock()
    a = App(clock=clk, rng=random.Random(3), persist=True, path=path)
    s = a.snapshot()
    check("old file: endings and saved run", (s["endings"], s["has_run"], s["sel"]), (2, True, 0))
    shots.append(s)
    a.on_key("F9")                                             # INS: continue
    check("INS continues the saved run", (a.state, a.day, a.goal, a.gold, a.done, a.wins), ("play", 57, "LOL", 120.25,
                                                                                         {10, 30, 45}, 1))
    a.on_key("1")                                              # INS+1 with only 6 AP
    check("INS+1 needs AP", (a.day, a.msgs[-1][0]), (57, "NEED MORE AP"))
    a.ap = 10; a.on_key("3")                                   # INS+3 rest
    check("INS+3 rests one day", (a.day, a.last_act), (58, "rest"))
    a.stop()
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    check("saved in the same format", (sorted(d), sorted(d["run"]), d["run"]["day"], d["endings"]),
          (["endings", "run"], sorted(RUN_FIELDS + ["done"]), 58, ["DARK", "NORMAL"]))
    b = App(clock=clk, persist=True, path=path)
    b.on_key("F9")
    check("reloaded run", (b.day, b.goal), (58, "LOL"))
    b.state = "title"; b.stop()                                # quitting on the title keeps the saved run
    check("title quit keeps the run", App(persist=True, path=path).saved_run is not None, True)
    for bad in ('{"endings": "x", "run": {"day": "ten"}}', "not json", '{"run": {"goal": "LOL"}}', "[]"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(bad)
        c = App(clock=clk, persist=True, path=path)
        check("bad file is ignored: " + bad[:12], (c.saved_run, c.endings, c.sel), (None, set(), 3))
        c.on_key("F9")
        check("INS without a save starts the selected goal", (c.state, c.goal), ("play", "FAKER"))
    os.remove(path)

    # title: INS+LEFT/RIGHT choose, INS+1/2/3 start
    t, clk = _game()
    check("no save: FAKER selected", t.sel, 3)
    t.on_key("F11")
    check("INS+RIGHT wraps to FPS", t.sel, 1)
    t.on_key("F10"); t.on_key("F10")
    check("INS+LEFT", t.sel, 2)
    t.on_key("SPACE")
    check("poke on the title", t.snapshot()["face"] != "happy", True)
    shots.append(t.snapshot())
    t.on_key("2")
    check("INS+2 starts LOL", (t.state, t.goal, t.day), ("play", "LOL", 1))

    # typing anywhere feeds OMNI through watch_key, without taking the keys
    g, clk = _game(7)
    g.start(); g.on_key("1")
    check("typing is free outside TALK", typing_paused.is_set(), True)
    for ch in "QWA":
        watch_key(ord(ch))
    g.snapshot()
    check("rows: Q gold, A stamina, all AP", (round(g.gold), round(g.sta), g.ap), (34, 62, 3.0))
    for ch in "ZXC":
        watch_key(ord(ch))
    watch_key(0x61)                                            # number pad 1: +2 AP
    g.snapshot()
    check("bottom row acts at 10 AP, digits +2", (g.ap, g.day), (4.0, 2))
    g2, clk2 = _game(8)
    g2.start_new("FPS", clk2())
    for ch in "I LOVE":
        watch_key(0x20 if ch == " " else ord(ch))
    s = g2.snapshot()
    check("a word changes his face", (s["face"], s["msg"][:4], s["buf"]), ("love", "LOVE", ""))
    check("typed text is not shown outside TALK", g2.buf, "")
    shots.append(s)
    ap0 = g2.ap
    watch_key(0x31); watch_key(0x61); g2.on_key("1")           # INS+1: the hook saw 1 twice, it is not typing
    check("chord digits are not counted", (g2.ap, g2.msgs[-1][0]), (ap0, "NEED MORE AP"))
    watch_key(0x50); g2.on_key("P")                            # INS+P
    watch_key(ord("K")); g2.snapshot()
    check("INS+P pauses: typing ignored", (g2.paused, g2.ap), (True, ap0))
    shots.append(g2.snapshot())
    g2.on_key("P")
    watch_key(ord("K")); g2.snapshot()
    check("resumed", (g2.paused, g2.ap), (False, ap0 + 1))
    g2.on_key("F11")
    check("INS+RIGHT next view", g2.view, 1)
    shots.append(g2.snapshot())
    g2.on_key("F11"); shots.append(g2.snapshot())
    g2.on_key("F11")
    check("views wrap", g2.view, 0)
    g2.ap, d0 = 10, g2.day
    g2.on_key("F9")
    check("INS decides now", g2.day, d0 + 1)
    g2.on_key("F9")
    check("INS without AP", g2.msgs[-1][0], "NEED MORE AP")
    st0 = g2.stress = 50.0
    g2.on_key("BACK")
    check("INS+BACKSPACE pats", g2.stress, st0 - 2)

    # TALK mode takes the keys only while it is on
    g2.on_key("ENTER")
    check("INS+ENTER: TALK takes the keys", (g2.talking, typing_paused.is_set()), (True, False))
    g2.ap = 0.0
    for k in "HAHA":
        watch_key(ord(k)); g2.on_key(k)                        # the hook reports them and hands them on
    s = g2.snapshot()
    check("TALK: letters counted once, word found", (g2.ap, s["face"]), (4.0, "laugh"))
    for k in "PIZ":
        g2.on_key(k)
    check("TALK shows what is typed", g2.snapshot()["buf"], "PIZ")
    shots.append(g2.snapshot())
    g2.on_key("BACK")
    check("TALK: Backspace deletes and pats", g2.buf, "PI")
    g2.on_key("SPACE")
    g2.on_key("ENTER")
    check("Enter ends TALK and frees the keys", (g2.talking, typing_paused.is_set(), g2.buf), (False, True, ""))
    g2.on_key("A")
    check("letters ignored outside TALK", g2.buf, "")
    g2.on_key("ENTER"); g2.on_key("ESC")
    check("Esc ends TALK", g2.talking, False)
    g2.on_key("ENTER")
    clk2.t += TALK_IDLE_S + 1
    g2.snapshot()
    check("TALK ends by itself after a minute", (g2.talking, typing_paused.is_set()), (False, True))

    # a match: rounds in real time, typing boosts OMNI
    m, mclk = _game(11)
    m.start_new("FAKER", mclk())
    m.day, m.ap = 29, 10
    m.on_key("4")
    check("day 30 starts the RAZER match", (m.state, m.match["name"]), ("match", "RAZER"))
    for _ in range(20):
        watch_key(ord("J"))
    m.on_key("F9")
    check("typing and INS count in a round", m.snapshot()["presses"], 21)
    shots.append(m.snapshot())
    m.match["you0"], m.match["et"] = 999, 1
    mclk.t += ROUND_S + 0.1; s = m.snapshot()
    check("round won", (s["pw"], s["phase"], s["text"]), (1, "gap", "ROUND WIN"))
    shots.append(s)
    mclk.t += GAP_S + 0.1; m.snapshot()
    m.match["you0"], m.match["et"] = 999, 1
    mclk.t += ROUND_S + 0.1; m.snapshot()
    mclk.t += GAP_S + 0.1; s = m.snapshot()
    check("match won", (s["res"], m.wins, 30 in m.done), ("WIN", 1, True))
    shots.append(s)
    mclk.t += RESULT_S + 0.1; m.snapshot()
    check("back to play", (m.state, m.match), ("play", None))
    m.day, m.done = 359, set(MATCHES) - {360}
    m.ap = 10; m.on_key("1")
    m.match["you0"], m.match["et"] = 1, 999
    for _ in range(3):
        mclk.t += ROUND_S + 0.1; m.snapshot(); mclk.t += GAP_S + 0.1; m.snapshot()
    mclk.t += RESULT_S + 0.1; s = m.snapshot()
    check("the final leads to an ending", (s["state"], m.faker_win, s["ending"] in ENDINGS), ("ending", False, True))
    shots.append(s)
    m.on_key("F9")
    check("INS on an ending: title", m.state, "title")

    # endings rules (ported from version 1)
    e, _ = _game()
    e.faker_win, e.wins, e.fans, e.bond = True, 9, 80, 70
    check("QUEEN", e.pick_ending(), "QUEEN")
    e.dark = 10
    check("DARK wins over everything", e.pick_ending(), "DARK")
    e.dark, e.bond = 0, 20
    check("CHAMP", e.pick_ending(), "CHAMP")
    e2, _ = _game()
    check("NORMAL", e2.pick_ending(), "NORMAL")
    e2.gold = 1500
    check("TYCOON", e2.pick_ending(), "TYCOON")

    # whole playthroughs by random typing (version 1's --sim): every run ends, endings vary
    ends, wins = {}, []
    for i in range(16):
        rnd = random.Random(100 + i)
        p, pclk = _game(700 + i)
        p.start_new(rnd.choice(GOALS), pclk())
        words, n = list(KW), 0
        while p.state != "ending" and n < 80000:
            pclk.t += 0.17; n += 1
            if p.state == "play" and rnd.random() < 0.02:
                for ch in rnd.choice(words):
                    p._char(ch, pclk())
            else:
                p._char(chr(rnd.randint(65, 90)), pclk())
            p._tick(pclk())
        ends[p.ending] = ends.get(p.ending, 0) + 1
        wins.append(p.wins)
    check("every run reaches an ending", sum(ends.values()), 16)
    check("several endings happen", len(ends) >= 3, True)
    check("matches are winnable but not all", 2 <= sum(wins) / 16.0 <= 9.8, True)

    # persist=False never writes; render everything
    n = App(persist=False, path=os.path.join(folder, "never.json"))
    n.on_key("1"); n.stop()
    check("persist=False writes nothing", os.path.exists(os.path.join(folder, "never.json")), False)
    for _, sn in previews():
        shots.append(sn)
    base = previews()[0][1]
    shots += [dict(base, msg="REFUSED SHADY DEAL", act="social"), dict(base, paused=True, msg=""),
              dict(base, hint=True, msg=""), dict(base, next=None, exam=None, view=2),
              dict(base, talking=True, buf="SUPERCALIFRAGIL"), dict(base, talking=True, buf=""),
              dict(base, vals=(0, 100, 100, 100, 100, 100, 100, 0), view=1)]
    for k in ENDINGS:
        shots.append(dict(previews()[2][1], ending=k, face=ENDINGS[k][2]))
    for sn in shots:
        render(sn)
    typing_paused.clear()
    try:
        os.rmdir(folder)
    except OSError:
        pass
    print("omni sim:", "ok" if ok else "FAILED")
    return ok

# ---------------------------------------------------------------- keyboard (low-level hook)
keys_q = queue.SimpleQueue()
quit_flag = threading.Event()
typing_paused = threading.Event()              # while set, only function keys are swallowed (letters reach other programs)

# ---- the INS layer: hold INS and press another key. Only then are those keys taken; without INS everything types as usual.
INS_VK = 0x2D
INS_NAMES = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x0D: "ENTER", 0x20: "SPACE", 0x08: "BACKSPACE",
             0x1B: "ESC", 0x2E: "DEL", 0x09: "TAB"}
INS_NAMES.update({0x30 + i: str(i) for i in range(10)})
INS_NAMES.update({0x60 + i: str(i) for i in range(10)})                  # number pad
INS_NAMES.update({0x41 + i: chr(0x41 + i) for i in range(26)})
def ins_table(keys, own=None):
    """INS chord -> the key name the app already handles (or "QUIT"). Defaults naming a key the app lacks are dropped."""
    names = set(dict.values(keys))
    t = {k: v for k, v in INS_DEFAULT.items() if v == "QUIT" or v in names}
    for k, v in (own or {}).items():
        if v is None:
            t.pop(k, None)
        else:
            t[k] = v
    return t

class InsLayer:
    """The INS layer as plain logic, so it can be tested without Windows. Each call answers
    (swallow the key?, key name to hand to the app or None, is it a new press rather than auto-repeat?)."""
    def __init__(self, table):
        self.table, self.down, self.used, self.held = table, False, False, set()
    def key_down(self, vk, mods=False):
        if vk == INS_VK:
            if self.down:
                return True, None, False                       # INS auto-repeat
            if mods:
                return False, None, False                      # Ctrl/Shift/Alt+Ins (copy, paste ...) are left alone
            self.down, self.used = True, False
            return True, None, False
        if self.down and vk in INS_NAMES and not mods:
            fresh = vk not in self.held
            self.held.add(vk)
            self.used = True
            return True, self.table.get("INS+" + INS_NAMES[vk]), fresh
        return False, None, False
    def key_up(self, vk):
        if vk == INS_VK and self.down:
            self.down = False
            return True, (None if self.used else self.table.get("INS")), True
        if vk in self.held:
            self.held.discard(vk)
            return True, None, False
        return False, None, False

def ins_check(keys, own):
    """Logic checks of the INS layer, run by --sim in every app."""
    bad = [v for v in (own or {}).values() if v is not None and v != "QUIT" and v not in set(dict.values(keys))]
    if bad:
        print("INS_KEYS names keys the app does not have:", bad); return False
    t = {"INS": "A", "INS+RIGHT": "B", "INS+ESC": "QUIT"}
    L, ok = InsLayer(t), True
    def want(got, exp, what):
        nonlocal ok
        if got != exp:
            ok = False; print("INS layer:", what, "got", got, "want", exp)
    want(L.key_down(INS_VK), (True, None, False), "INS down")
    want(L.key_down(INS_VK), (True, None, False), "INS repeat")
    want(L.key_up(INS_VK), (True, "A", True), "INS tap")
    L.key_down(INS_VK)
    want(L.key_down(0x27), (True, "B", True), "INS+RIGHT")
    want(L.key_down(0x27), (True, "B", False), "INS+RIGHT repeat")
    want(L.key_up(0x27), (True, None, False), "RIGHT up")
    want(L.key_up(INS_VK), (True, None, True), "INS up after a chord")
    want(L.key_down(0x27), (False, None, False), "RIGHT without INS")
    want(L.key_down(INS_VK, True), (False, None, False), "Shift+INS")
    want(L.key_up(INS_VK), (False, None, False), "Shift+INS up")
    L.key_down(INS_VK)
    want(L.key_down(0x41), (True, None, True), "INS+A is held back")
    L.key_down(0x1B)
    want(L.key_up(INS_VK), (True, None, True), "INS up")
    want(L.key_up(0x41), (True, None, False), "A up after INS")
    want(ins_table({1: "F9", 2: "LEFT"}, {"INS": "LEFT", "INS+2": None}),
         {"INS": "LEFT", "INS+1": "F9", "INS+LEFT": "LEFT", "INS+ESC": "QUIT"}, "table")
    return ok

def start_hook(swallow, repeat=(), watch=None, ins=None):
    """Swallow only the keys in `swallow` (vk -> name) and queue their names; every other key passes through untouched.
    F12 or Ctrl+Alt+Q quits. While Ctrl or Alt is held nothing is swallowed, so shortcuts keep working everywhere.
    `watch(vk)`, if given, is called for every key press (not for auto-repeat) and must return at once.
    `ins` (from ins_table) turns INS chords into the app's own key names; see InsLayer."""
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
    layer = InsLayer(ins or {})
    vk_of = {name: vk for vk, name in dict.items(swallow)}

    def hand_on(name, fresh):
        if name == "QUIT":
            quit_flag.set()
        elif name:
            tvk = vk_of.get(name)
            if fresh or tvk in repeat:
                if fresh and watch is not None and tvk is not None:
                    watch(tvk)                                         # so the app sees it as a new press of that key
                keys_q.put(name)

    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            vk = k.vkCode
            if not (k.flags & 0x10):                                   # ignore injected keys
                if wparam in (0x100, 0x104):                           # key down
                    ctrl = user32.GetAsyncKeyState(0x11) & 0x8000
                    alt = user32.GetAsyncKeyState(0x12) & 0x8000
                    shift = user32.GetAsyncKeyState(0x10) & 0x8000
                    take, name, fresh = layer.key_down(vk, bool(ctrl or alt or shift))
                    if take:                                           # INS and INS chords are not typing: no watch(vk)
                        hand_on(name, fresh)
                        return 1
                    if watch is not None and vk not in seen:
                        seen.add(vk)
                        watch(vk)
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
                    take, name, fresh = layer.key_up(vk)
                    if take:
                        hand_on(name, fresh)
                        return 1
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
        ins_ok = ins_check(KEYS, globals().get("INS_KEYS"))
        sys.exit(0 if sim() and ins_ok else 1)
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
        start_hook(KEYS, REPEAT, globals().get("watch_key"), ins_table(KEYS, globals().get("INS_KEYS")))
        print("Running. F12, INS+Esc or Ctrl+Alt+Q quits.")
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
