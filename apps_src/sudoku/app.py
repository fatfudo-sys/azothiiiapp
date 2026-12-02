"""ROG AZOTH II Sudoku -- fill the 9x9 grid so every row, column and box holds 1 to 9.

A full sudoku grid on the screen with a small panel for the level, the clock and your best time.
Every puzzle has exactly one solution: it is made from a built-in set of puzzles (each checked for a unique
solution) by shuffling digits, rows, columns and bands, so you rarely see the same grid twice.
Keys while a puzzle is being played (only these are swallowed): arrows move, 1-9 (also on the number pad) enter,
0 / Backspace clear.   INS pause menu: gives every key except F9-F12 and the INS chords back to other programs.
  INS+ENTER check: marks digits that clash with another one   INS+N new puzzle (menu: INS+ENTER level, INS+N start)
  INS+arrows, INS+0-9 and INS+BACKSPACE work like the plain keys   INS+ESC quit
  Spare keys: F9 pause menu   F10 check / level   F11 new puzzle / start   F12 quit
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
APP = "sudoku"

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
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x08: "CLEAR", 0x30: "0"}
KEYS.update({0x30 + d: str(d) for d in range(1, 10)})
KEYS.update({0x60 + d: str(d) for d in range(10)})            # number pad
KEYS.update({0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "CLEAR", "INS+0": "0", "INS+N": "F11", "INS+1": "1", "INS+2": "2",
            "INS+3": "3", "INS+4": "4", "INS+5": "5", "INS+6": "6", "INS+7": "7", "INS+8": "8", "INS+9": "9"}
LEVELS = ("EASY", "MEDIUM", "HARD")
SHORT = ("EASY", "MED", "HARD")

# Puzzles made by a backtracking generator (random full grid, then clues removed while the solution stays unique).
# sim() checks every one with the solver below. EASY has 38 clues, MEDIUM 30, HARD 23-28 (no clue can be removed).
SEEDS = ("""
...3..8..153.48967....671239.28..354..16...9....9..6....978.2....815.47.....96..8
...347528.3.9..4.1..51..9.7.2....1...982.13......34.95.6.41..5.7.365...91527.....
.596..1.82...14.36..37.....83.19.26...1..6857.4..2...13.7..8.4....46..19.9..7..83
29..46.....72...6...8..5927....5..7.5..9672.83798.2.....6....9.9145..6.272..9.4.3
3.....7.5.5.8.73...6..3941....6.82396.3.548..7......5.136.9..8..4...59.35.9.8..42
3.18...6....6394.1.4.7.1.385.814..79..3.76.8....3.5....16.9.7.....2...1.83.5.7.96
53...4.6...1.8.3276.2...58.85....192...9.875.793....4...7..54...1..9.87.3..6.7.15
6.4.9.51.9.1.258...8.4.3...49.57........81.4.3..9.....1...384678.27.9.3..4315..2.
8.1356.74.2......6..692..53.8...54.9...4.2.17.547..6..4..2.......8..49..93..61745
81.5.7.3.3..6..1.49.7..38....182.7..6.8...529.2.3596...89.3....1......8.26.1.43.7
8..635....658.9371..3..45...38.9...66.2.5......1.68243.8...69.7....4.8..1.9.8.63.
69....5.1..746.83.835.7.2...6..24...74.3.....12.597648.726.8.......59.1...1.4..8.
""", """
...52..736.......11.36..5.44.8...1.2.6...2..5.2....49..4..7...681...6...3...1..5.
..2...69189567.....6.........6..79.....859.76.......2....7...5..1.3627.94..5..2..
.7.5...68........763.2..49.8....9..391..67.5.....4.6.9...415.7....623.....1.....2
2..4.8...........9.756...8..3.7.5....5.....37.8.9..1.4891324.6.4...8..2..2...7...
...9.1.6.92..6..3..56.724....7.5.6.416.............8..........2215.4...66.81.9.4.
6.5...7.9.7.9.6.34.345.1....98...32......8...762..9.8...749............72..1..8..
.31.5..4.......21.75...96..2...935..4.5...3...1..75.24..8.31..2.9....1....7....9.
.1..783...6.2.35.8....46.....91....7.87...6.....7..8..8.5..71.6..6.....9...6.1.82
....4.7......8.5..2..5.19.6....7.89.....9..2.93125.67.8.93.5....27......65......1
....5.....413....9...2..1.4....6...1...7.9.....6..2.78125......7.4..59.39.86.15.2
.32.45..9.......279.......5845.9.2..3.7.1.59....5.8........9..2.9...3.1..18..69..
.6.925.....5...1...48..3...492...38....3....2..1248.9...4...91......4..738....6.4
""", """
..4..79..7....245....5..12..48....1....2.9....2...........6.....89...2.5.61..3...
....9...5...8..6..4.9.....18.19..7.......7.3.3....5...5..43..166.21.........2..5.
8...32...4....1....9....83.34.7...2......84..2...........819..7...42.1.8..5......
..14...7...6..52...7..6.9..7...2.85..298............3.8.....1.43...8.....12.9....
14.......2....75....7..8....6.7..34.....1.2..3.92......3.......9..3....7..4..2..5
34...5.....82..1....5..1.3....87..2..54......21.5.3...1.23..7............7..9..8.
.9....4.25........271.....31...2.6.......8.....9..4.57...9......4.5.723.........8
......8.64...2.....6.....9..3....2......7...51..4.267......1.82..8.3.5.....9....4
...186.....8.75...4........21......4....1358..3.5..7..7..9.......2..716..9....2..
3.......75261...........9.1......612...2.5.....7.......9...7.3.4..93......16.4..8
.36..5..7..2...34...4...5..47.2...5..98.13...............826...6..73.....1....7..
43.....7....8.....7.2..5.....8.4...5....836..6...5.9.......97.3....6..8..7....2.6
....3.7.......4.5.3.6....1...16.35.....1..........2...4...6...3.7..296.4..3.4..2.
.7.....4....1..92.92..3..166..3.5....1.......73........9..2.1.7.....1.9...5.7...4
""")
SEEDS = tuple(tuple(s.split()) for s in SEEDS)
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]
UNITS = [[r * 9 + c for c in range(9)] for r in range(9)] + [[r * 9 + c for r in range(9)] for c in range(9)] + \
        [[i for i in range(81) if BOX[i] == k] for k in range(9)]

def solve(grid, limit=2):
    """(number of solutions found, stopping at `limit`; the first solution or None) of 81 ints, 0 = empty.
    Backtracking on bit masks, always filling the cell with the fewest candidates first."""
    rows, cols, boxes, g = [0] * 9, [0] * 9, [0] * 9, list(grid)
    for i, v in enumerate(g):
        if v:
            b = 1 << v
            if (rows[i // 9] | cols[i % 9] | boxes[BOX[i]]) & b:
                return 0, None
            rows[i // 9] |= b; cols[i % 9] |= b; boxes[BOX[i]] |= b
    empty = [i for i in range(81) if not g[i]]
    sols = []

    def rec():
        best, bm, bn = -1, 0, 10
        for i in empty:
            if not g[i]:
                m = ~(rows[i // 9] | cols[i % 9] | boxes[BOX[i]]) & 0x3FE
                n = bin(m).count("1")
                if n < bn:
                    best, bm, bn = i, m, n
                    if n <= 1:
                        break
        if best < 0:
            sols.append(list(g))
            return len(sols) >= limit
        r, c, k = best // 9, best % 9, BOX[best]
        for d in range(1, 10):
            if bm >> d & 1:
                b = 1 << d
                g[best] = d; rows[r] |= b; cols[c] |= b; boxes[k] |= b
                stop = rec()
                g[best] = 0; rows[r] &= ~b; cols[c] &= ~b; boxes[k] &= ~b
                if stop:
                    return True
        return False
    rec()
    return len(sols), (sols[0] if sols else None)

def parse(s):
    return [int(ch) if ch.isdigit() else 0 for ch in s]

def shuffled(grid, rng):
    """The same puzzle in disguise: digits relabelled, rows and columns swapped within their band, bands swapped,
    maybe mirrored on the diagonal. None of this changes how many solutions there are."""
    digits = list(range(1, 10)); rng.shuffle(digits)
    relabel = [0] + digits
    def order():
        bands = [0, 1, 2]; rng.shuffle(bands)
        out = []
        for b in bands:
            inner = [0, 1, 2]; rng.shuffle(inner)
            out += [b * 3 + i for i in inner]
        return out
    rows, cols, flip = order(), order(), rng.random() < 0.5
    out = []
    for r in range(9):
        for c in range(9):
            rr, cc = rows[r], cols[c]
            out.append(relabel[grid[cc * 9 + rr] if flip else grid[rr * 9 + cc]])
    return out

def new_puzzle(level, rng):
    """(givens, solution) as lists of 81 ints for a level 0..2."""
    grid = shuffled(parse(rng.choice(SEEDS[level])), rng)
    return grid, solve(grid, 1)[1]

def conflicts(cells):
    """Indexes of filled cells whose digit appears again in the same row, column or box."""
    bad = set()
    for unit in UNITS:
        seen = {}
        for i in unit:
            if cells[i]:
                seen.setdefault(cells[i], []).append(i)
        for group in seen.values():
            if len(group) > 1:
                bad.update(group)
    return bad

def clock(sec):
    sec = int(sec)
    return "%d:%02d" % (sec // 60, sec % 60) if sec < 6000 else "%dH" % (sec // 3600)

class App:
    def __init__(self, now=time.time, rng=None, persist=True):
        self.now, self.rng, self.persist = now, rng or random.Random(), persist
        d = {"best": [0, 0, 0], "won": [0, 0, 0], "level": 0, "game": "", "elapsed": 0}
        self.s = load_settings(d) if persist else d
        for k in ("best", "won"):
            if len(self.s[k]) != 3 or not all(isinstance(v, int) for v in self.s[k]):
                self.s[k] = [0, 0, 0]
        self.level = self.s["level"] if self.s["level"] in (0, 1, 2) else 0
        self.pick, self.cur, self.checked, self.msg = self.level, 40, set(), ""
        self.elapsed, self.t0 = 0.0, None
        self.hint_until = self.now() + 6
        if not self._restore():
            self.new_game(self.level)

    def _restore(self):
        g = self.s["game"]
        if len(g) != 243 or not g.isdigit():
            return False
        self.givens, self.cells, self.solution = parse(g[:81]), parse(g[81:162]), parse(g[162:])
        if 0 in self.solution or any(v and v != self.solution[i] for i, v in enumerate(self.givens)):
            return False
        self.elapsed = float(max(0, self.s["elapsed"]))
        self.mode = "done" if self.cells == self.solution else "play"
        if self.mode == "play":
            self.t0 = self.now()
        return True

    def _save(self):
        self.s["level"] = self.level
        self.s["game"] = "".join(str(v) for v in self.givens + self.cells + self.solution)
        self.s["elapsed"] = int(self.time())
        if self.persist:
            save_settings(self.s)

    def _keys(self):
        """Swallow arrows and digits only while a puzzle is being played."""
        (typing_paused.clear if self.mode == "play" else typing_paused.set)()

    def start(self):
        self._keys()

    def stop(self):
        self._save()
        typing_paused.clear()

    def time(self):
        return self.elapsed + (self.now() - self.t0 if self.t0 is not None else 0.0)

    def _halt(self):
        self.elapsed, self.t0 = self.time(), None

    def new_game(self, level):
        self.level = level
        self.givens, self.solution = new_puzzle(level, self.rng)
        self.cells = list(self.givens)
        self.cur, self.checked, self.msg = 40, set(), ""
        self.elapsed, self.t0, self.mode = 0.0, self.now(), "play"
        self._keys()
        self._save()

    def on_key(self, key):
        self.hint_until = self.now() + 6
        if self.mode != "play":
            if key == "F10" and self.mode == "menu":
                self.pick = (self.pick + 1) % 3
            elif key == "F11" and self.mode == "menu":
                self.new_game(self.pick)
            elif key in ("F9", "F11"):
                if self.mode == "menu" and key == "F9" and self.cells != self.solution:
                    self.mode, self.t0 = "play", self.now()   # back to the game: the clock runs again
                else:
                    self.mode, self.pick = "menu", self.level
                self._keys()
            return
        if key in ("F9", "F11"):                          # pause menu; F11 opens it ready to start a new puzzle
            self._halt()
            self.mode, self.pick, self.msg = "menu", self.level, ""
            self._keys()
            self._save()
        elif key == "F10":
            self.checked = conflicts(self.cells)
            n = len(self.checked)
            self.msg = "ALL OK" if not n else "%d CLASH" % n
        elif key in ("LEFT", "RIGHT", "UP", "DOWN"):
            r, c = divmod(self.cur, 9)
            dr, dc = {"LEFT": (0, -1), "RIGHT": (0, 1), "UP": (-1, 0), "DOWN": (1, 0)}[key]
            self.cur = (r + dr) % 9 * 9 + (c + dc) % 9
        elif key in ("CLEAR", "0") or key.isdigit():
            if self.givens[self.cur]:
                return
            self.cells[self.cur] = 0 if key == "CLEAR" else int(key)
            self.checked, self.msg = set(), ""
            if self.cells == self.solution:
                self._halt()
                self.mode = "done"
                t = int(self.elapsed)
                self.s["won"][self.level] += 1
                self.new_best = not self.s["best"][self.level] or t < self.s["best"][self.level]
                if self.new_best:
                    self.s["best"][self.level] = t
                self._keys()
            self._save()

    def snapshot(self):
        hint = self.now() < self.hint_until
        hint_key = int(self.now() - self.hint_until + 6) // 2 % 3 if hint else -1
        return dict(mode=self.mode, givens=list(self.givens), cells=list(self.cells), cur=self.cur,
                    solution=list(self.solution) if self.mode == "menu" else [],
                    checked=sorted(self.checked), msg=self.msg, level=self.level, pick=self.pick,
                    time=int(self.time()), best=list(self.s["best"]), won=list(self.s["won"]),
                    left=self.cells.count(0), hint=hint_key, new_best=getattr(self, "new_best", False))

ACC = SYS_CYAN
CELL = 8
PX = 105                                                       # left edge of the side panel

def cell_xy(i):
    r, c = divmod(i, 9)
    return X0 + c * (CELL + 1) + c // 3, 2 + r * (CELL + 1) + r // 3

def draw_grid(cv, s):
    cur = s["cur"] if s["mode"] == "play" else -1
    same = s["cells"][cur] if cur >= 0 else 0
    bad = set(s["checked"])
    done = s["mode"] == "done"
    for i in range(81):
        x, y = cell_xy(i)
        v, given = s["cells"][i], s["givens"][i]
        fill, ink, wt = GRAY5, LABEL if given else ACC, 0.17 if given else 0.16
        if cur >= 0 and (i // 9 == cur // 9 or i % 9 == cur % 9 or BOX[i] == BOX[cur]):
            fill = GRAY4                                       # the row, column and box of the cursor
        if same and v == same:
            fill = GRAY2
        if done:
            ink = LABEL if given else SYS_GREEN
        if i in bad:
            fill, ink = SYS_RED, BLACK
        if i == cur:
            fill = tuple(c // 3 for c in ACC)
        cv.rrect(x, y, CELL, CELL, 2, fill)
        if i == cur:
            cv.rframe(x, y, CELL, CELL, 2, ACC)
        if v:
            draw_smooth(cv, str(v), x + (CELL - smooth_width(str(v), 7, wt)) // 2, y + 1, 7, ink, wt)

def panel_pair(cv, title, value, y, color=LABEL, tcolor=LABEL2):
    draw_smooth(cv, title, PX, y, 7, tcolor, 0.15)
    draw_smooth(cv, value, PX, y + 10, fit_size(value, X1 - PX + 1, (9, 8, 7), 0.16), color, 0.16)

def render(s):
    cv = Canvas()
    if s["mode"] == "menu":
        header(cv, "SUDOKU", ACC, "KEYS FREE")
        for k, name in enumerate(LEVELS):
            y = 14 + k * 15
            on = k == s["pick"]
            cv.rrect(L, y, R - L + 1, 13, 5, tuple(c // 4 for c in ACC) if on else GRAY6)
            if on:
                cv.rframe(L, y, R - L + 1, 13, 5, ACC)
            draw_smooth(cv, name, L + 5, y + 3, 7, ACC if on else LABEL2, 0.17 if on else 0.15)
            best = s["best"][k]
            rsmooth(cv, ("BEST " + clock(best)) if best else "NEW", R - 5, y + 3, 7, LABEL if on else GRAY1, 0.15)
        csmooth(cv, "INS+N NEW  INS RESUME" if s["cells"] != s["solution"] else "INS+N NEW PUZZLE", 62, 7, LABEL2, 0.15)
        footer(cv, "INS+ENTER LEVEL")
        return cv
    draw_grid(cv, s)
    draw_smooth(cv, SHORT[s["level"]], PX, 2, 7, ACC, 0.17)
    t = clock(s["time"])
    draw_smooth(cv, t, PX, 12, fit_size(t, X1 - PX + 1, (9, 8, 7), 0.16), LABEL if s["mode"] == "play" else SYS_GREEN, 0.16)
    best = s["best"][s["level"]]
    panel_pair(cv, "BEST", clock(best) if best else "--", 27)
    if s["mode"] == "done":
        draw_smooth(cv, "DONE!", PX, 52, 8, SYS_GREEN, 0.17)
        if s["new_best"]:
            draw_smooth(cv, "BEST!", PX, 64, 7, SYS_YELLOW, 0.17)
        draw_smooth(cv, "INS+N", PX, 77, 7, GRAY1, 0.15)
    elif s["msg"]:
        ok = s["msg"] == "ALL OK"
        word = s["msg"].split()
        draw_smooth(cv, word[0], PX, 54, 9 if not ok else 7, SYS_GREEN if ok else SYS_RED, 0.17)
        draw_smooth(cv, word[1], PX, 66, 7, SYS_GREEN if ok else SYS_RED, 0.15)
    elif s["hint"] >= 0:
        key, word = (("INS+ENTER", "CHECK"), ("INS+N", "NEW"), ("INS", "PAUSE"))[s["hint"]]
        if smooth_width(key, 8, 0.17) > X1 - PX + 1:      # too wide for the panel: INS+ on a line of its own
            draw_smooth(cv, "INS+", PX, 52, 7, LABEL, 0.17)
            draw_smooth(cv, key[4:], PX, 61, 8, LABEL, 0.17)
            draw_smooth(cv, word, PX, 72, 7, GRAY1, 0.15)
        else:
            draw_smooth(cv, key, PX, 54, 8, LABEL, 0.17)
            draw_smooth(cv, word, PX, 66, 7, GRAY1, 0.15)
    else:
        panel_pair(cv, "LEFT", str(s["left"]), 52)
    return cv

def previews():
    t = [1000.0]
    a = App(now=lambda: t[0], rng=random.Random(5), persist=False)
    a.new_game(1)
    for i in range(81):                                        # fill part of the grid with right answers
        if not a.givens[i] and i % 3 == 0 and i < 60:
            a.cells[i] = a.solution[i]
    a.cur = 31
    empty = [i for i in range(81) if not a.cells[i] and i // 9 == 3]
    a.cells[empty[0]] = a.cells[27] if a.cells[27] else a.solution[empty[0]] % 9 + 1
    a.s["best"] = [312, 655, 0]
    t[0] += 252
    a.on_key("F10")
    t[0] += 7
    one = a.snapshot()
    a.on_key("F9")
    a.on_key("F10")
    two = a.snapshot()
    b = App(now=lambda: t[0], rng=random.Random(9), persist=False)
    b.new_game(0)
    b.s["best"] = [377, 655, 0]
    b.cells = list(b.solution)
    b.cells[80] = 0
    b.cur = 80
    t[0] += 341
    b.on_key(str(b.solution[80]))
    t[0] += 8
    return [("1_check.png", one), ("2_menu.png", two), ("3_solved.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    for k, seeds in enumerate(SEEDS):
        counts = [solve(parse(p), 2)[0] for p in seeds]
        check("every %s seed has exactly one solution" % LEVELS[k], counts, [1] * len(seeds))
        check("%s seeds are clean" % LEVELS[k], [p for p in seeds if len(p) != 81], [])
    check("clue counts", [min(81 - p.count(".") for p in s) for s in SEEDS], [38, 30, 23])
    rng = random.Random(3)
    t0 = time.time()
    for level in (0, 1, 2):
        for _ in range(3):
            g, sol = new_puzzle(level, rng)
            check("shuffled puzzle stays unique", solve(g, 2)[0], 1)
            check("solution is a full valid grid", (0 in sol, conflicts(sol)), (False, set()))
            check("givens agree with the solution", [i for i in range(81) if g[i] and g[i] != sol[i]], [])
    check("nine new puzzles in under 2 s", time.time() - t0 < 2, True)
    check("no solution", solve(parse("11" + "." * 79))[0], 0)
    check("many solutions", solve([0] * 81, 2)[0], 2)
    cells = [0] * 81
    cells[0] = cells[8] = 5                                  # same row
    cells[10] = 7; cells[73] = 7                             # same column (1 and 73 are column 1)
    cells[20] = 7                                            # same box as 10
    cells[40] = 3
    check("conflicts", sorted(conflicts(cells)), [0, 8, 10, 20, 73])
    check("clock", (clock(5), clock(754), clock(7300)), ("0:05", "12:34", "2H"))
    t = [100.0]
    a = App(now=lambda: t[0], rng=random.Random(1), persist=False)
    check("starts playing", (a.mode, typing_paused.is_set(), a.cur), ("play", False, 40))
    a.cur = 0
    for k in ("LEFT", "UP"): a.on_key(k)
    check("arrows wrap", a.cur, 80)
    a.on_key("RIGHT")
    check("right wraps in the row", a.cur, 72)
    free = next(i for i in range(81) if not a.givens[i])
    given = next(i for i in range(81) if a.givens[i])
    a.cur = given
    a.on_key("5" if a.givens[given] != 5 else "6")
    check("a given cannot change", a.cells[given], a.givens[given])
    a.cur = free
    wrong = next(d for d in range(1, 10) if d != a.solution[free])
    a.on_key(str(wrong)); check("enter digit", a.cells[free], wrong)
    a.on_key("CLEAR"); check("clear", a.cells[free], 0)
    a.on_key(str(wrong)); a.on_key("0"); check("zero clears", a.cells[free], 0)
    row = [i for i in range(free // 9 * 9, free // 9 * 9 + 9) if a.cells[i]]
    if row:
        a.on_key(str(a.cells[row[0]]))
        a.on_key("F10")
        check("check marks the clash", (free in a.checked, row[0] in a.checked, a.msg.endswith("CLASH")), (True, True, True))
        a.on_key("CLEAR")
        check("an edit clears the marks", (a.checked, a.msg), (set(), ""))
    a.on_key("F10"); check("no clash", a.msg, "ALL OK")
    t[0] += 30
    a.on_key("F9")
    check("pause frees the keys and stops the clock", (a.mode, typing_paused.is_set(), int(a.time())), ("menu", True, 30))
    t[0] += 500
    check("clock stays stopped in the menu", int(a.time()), 30)
    render(a.snapshot())
    a.on_key("5")
    check("digits are ignored in the menu", a.cells[free], 0)
    a.on_key("F9")
    check("F9 resumes", (a.mode, typing_paused.is_set()), ("play", False))
    t[0] += 10
    for i in range(81):
        if not a.cells[i]:
            a.cur = i; a.on_key(str(a.solution[i]))
    s = a.snapshot()
    check("solved", (s["mode"], s["won"], s["best"], s["time"], typing_paused.is_set()),
          ("done", [1, 0, 0], [40, 0, 0], 40, True))
    render(s)
    a.on_key("F11")
    check("F11 after solving opens the menu", a.mode, "menu")
    a.on_key("F10"); a.on_key("F10")
    check("F10 picks the level", a.pick, 2)
    a.on_key("F11")
    check("new hard puzzle", (a.mode, a.level, a.time(), a.cells == a.givens, typing_paused.is_set()),
          ("play", 2, 0.0, True, False))
    a.on_key("F11")
    check("F11 while playing opens the menu", (a.mode, a.pick), ("menu", 2))
    a.on_key("F9")
    saved = dict(a.s)
    b = App(now=lambda: t[0], rng=random.Random(2), persist=False)
    b.s = saved
    check("a saved game is restored", (b._restore(), b.givens == a.givens, b.mode), (True, True, "play"))
    b.s = dict(saved, game="12x")
    check("a broken save is ignored", b._restore(), False)
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("sudoku sim:", "ok" if ok else "FAILED")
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
# what an INS chord means when the app does not say otherwise (an app's INS_KEYS overrides, None removes one)
INS_DEFAULT = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
               "INS+LEFT": "LEFT", "INS+RIGHT": "RIGHT", "INS+UP": "UP", "INS+DOWN": "DOWN", "INS+ESC": "QUIT"}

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
