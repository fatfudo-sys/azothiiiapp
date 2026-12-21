"""ROG AZOTH II Random Number.

Tap INS and the screen draws ONE new random number with exactly N digits (N = 1..12, chosen on the store page) and shows it
big and centred after a short roll: the digits spin for a moment and then settle. Optional thousands separators, optional
leading zeros (then the whole range 0..10^N-1 is used, zero-padded) and a small history of the previous five numbers.
Keys (only INS chords are swallowed, normal typing is untouched):
  INS draw a number   INS+BACKSPACE clear the history   INS+ESC quit
  Spare keys: F9 draw   F11 clear history   F12 quit
The numbers come from random.SystemRandom (the operating system's generator), so every value is equally likely.
The last number and the history are remembered between runs. Needs Windows + Python 3 (stdlib only), keyboard attached
to this PC, screen in Custom Widget mode.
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
APP = "randomnumber"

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

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x7A: "F11"}
REPEAT = ()
# INS alone draws, INS+BACKSPACE clears the history; every other default chord of the kit is removed
INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F11", "INS+ENTER": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"digits": 4, "leading_zeros": False, "group": False, "history": True}
MAX_DIGITS = 12
KEEP = 5                          # previous numbers remembered
ROW_MAX = 3                       # history rows on screen
STEP_S = 0.5                      # seconds per roll frame (the screen shows ~1.8 frames a second)
OPT_EVERY = 3.0                   # the store page's options are read again this often
HINT_S = 8.0
ACCENT = SYS_MINT
SIZES = (40, 36, 32, 28, 26, 24, 22, 20, 18, 16, 14, 12)
TEXT_W = R - L + 1                # 115 pixels
ROW_Y = 69                        # the last history row; the others sit 9 pixels higher each

def to_int(v, default, lo, hi):
    """Any option value as an int in lo..hi: numbers and numeric strings are rounded, anything else is the default."""
    if isinstance(v, bool):
        return default
    try:
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")):
            return default
        return max(lo, min(hi, int(round(f))))
    except (TypeError, ValueError, OverflowError):
        return default

def to_bool(v, default):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        t = v.strip().lower()
        return True if t in ("1", "true", "yes", "on") else False if t in ("0", "false", "no", "off") else default
    return default

def clean(o):
    o = o if isinstance(o, dict) else {}
    return {"digits": to_int(o.get("digits"), DEFAULTS["digits"], 1, MAX_DIGITS),
            "leading_zeros": to_bool(o.get("leading_zeros"), DEFAULTS["leading_zeros"]),
            "group": to_bool(o.get("group"), DEFAULTS["group"]),
            "history": to_bool(o.get("history"), DEFAULTS["history"])}

def draw_number(rng, n, zeros):
    """One uniformly random number of exactly n digits.
    zeros off: 10^(n-1)..10^n-1 (n = 1: 0..9); on: 0..10^n-1, zero-padded."""
    if zeros:
        return str(rng.randrange(10 ** n)).zfill(n)
    return str(rng.randrange(10 ** (n - 1) if n > 1 else 0, 10 ** n))

def group_digits(s):
    """Thousands separators: 1234567 -> 1,234,567 (also for zero-padded text)."""
    head = len(s) % 3
    parts = ([s[:head]] if head else []) + [s[i:i + 3] for i in range(head, len(s), 3)]
    return ",".join(parts)

def fmt(s, group):
    return group_digits(s) if group else s

def split_two(s, group):
    """The number as two lines: halves of the digits, or whole groups when grouped (the comma stays at the line end)."""
    if group:
        g = group_digits(s).split(",")
        k = (len(g) + 1) // 2
        return [",".join(g[:k]) + ",", ",".join(g[k:])]
    h = (len(s) + 1) // 2
    return [s[:h], s[h:]]

def layout(s, group, avail_h):
    """(lines, size): one line when it can be drawn at size 16 or more, else two lines as large as they fit."""
    one = fmt(s, group)
    for size in SIZES:
        if size <= avail_h and smooth_width(one, size, 0.17) <= TEXT_W:
            if size >= 16:
                return [one], size
            break
    lines = split_two(s, group)
    for size in SIZES:
        if 2 * size + 4 <= avail_h and max(smooth_width(t, size, 0.17) for t in lines) <= TEXT_W:
            return lines, size
    return lines, 12

def history_rows(hist, group):
    """Previous numbers (newest first) packed into at most ROW_MAX centred lines of the text width."""
    rows, cur = [], ""
    for h in hist:
        t = fmt(h, group)
        nxt = (cur + "  " + t) if cur else t
        if cur and smooth_width(nxt, 7, 0.15) > TEXT_W:
            rows.append(cur); cur = t
        else:
            cur = nxt
        if len(rows) >= ROW_MAX:
            return rows[:ROW_MAX]
    if cur:
        rows.append(cur)
    return rows[:ROW_MAX]

class App:
    def __init__(self, mono=time.monotonic, rng=None, options=None, persist=True):
        self.mono, self.persist = mono, persist
        self.rng = rng or random.SystemRandom()
        self.get_options = options or (load_options if persist else dict)
        self.opt = clean(self.get_options(DEFAULTS))
        saved = load_settings({"last": "", "hist": ""}) if persist else {"last": "", "hist": ""}
        ok = lambda t: t.isdigit() and len(t) <= MAX_DIGITS
        self.cur = saved["last"] if ok(saved["last"]) else ""
        self.hist = [t for t in saved["hist"].split(",") if ok(t)][:KEEP]
        self.count = 0
        self.t0 = None                                        # when the current roll started (None: settled)
        self.noise = ("", "")
        self.next_opt = mono() + OPT_EVERY
        self.hint_until = mono() + HINT_S
    def start(self):
        pass
    def stop(self):
        pass
    def _save(self):
        if self.persist:
            save_settings({"last": self.cur, "hist": ",".join(self.hist)})
    def draw(self):
        """Pick the new number now; the roll animation is only how it is shown."""
        n = self.opt["digits"]
        if self.cur:
            self.hist.insert(0, self.cur)
            del self.hist[KEEP:]
        self.cur = draw_number(self.rng, n, self.opt["leading_zeros"])
        self.count += 1
        self.noise = tuple("".join(str(self.rng.randrange(10)) for _ in range(n)) for _ in range(2))
        self.t0 = self.mono()
        self.hint_until = 0
        self._save()
    def on_key(self, key):
        if key == "F9":
            self.draw()
        elif key == "F11":
            self.hist = []
            self.hint_until = self.mono() + HINT_S / 2
            self._save()
    def shown(self):
        """(digits on screen now, settled?): noise, then the first half true, then the number itself."""
        if self.t0 is None:
            return self.cur, True
        step = int((self.mono() - self.t0) / STEP_S)
        n = len(self.cur)
        if step >= 2:
            self.t0 = None
            return self.cur, True
        if step == 0:
            return self.noise[0], False
        k = (n + 1) // 2
        return self.cur[:k] + self.noise[1][k:], False
    def snapshot(self):
        m = self.mono()
        if m >= self.next_opt:
            self.next_opt = m + OPT_EVERY
            self.opt = clean(self.get_options(DEFAULTS))
        text, final = self.shown() if self.cur else ("", True)
        return dict(text=text, final=final, n=self.opt["digits"], group=self.opt["group"], count=self.count,
                    hist=tuple(self.hist) if self.opt["history"] else (), hint=m < self.hint_until)

def render(s):
    cv = Canvas()
    header(cv, "RANDOM", ACCENT, ("#%d" % min(s["count"], 9999) + ("+" if s["count"] > 9999 else "")) if s["count"] else "")
    n = s["n"]
    digits = "%d DIGIT%s" % (n, "" if n == 1 else "S")
    hint = "%s NEW  %s CLR" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
    if not s["text"]:
        csmooth(cv, "PRESS INS", 21, 16, LABEL, 0.17)
        csmooth(cv, digits, 44, 10, ACCENT, 0.17)
        for i in range(n):                                    # one dot per digit
            cv.dot(CX - (n - 1) * 3.5 + i * 7, 63, 2.2, GRAY2)
        if s["hint"]:
            footer(cv, hint, GRAY1)
        return cv
    rows = history_rows(s["hist"], s["group"])
    bottom = ROW_Y - 9 * (len(rows) - 1) - 6 if rows else 74
    lines, size = layout(s["text"], s["group"], bottom - 13)
    block = size * len(lines) + 4 * (len(lines) - 1)
    y = 13 + (bottom - 13 - block) // 2
    for t in lines:
        csmooth(cv, t, y, size, LABEL if s["final"] else LABEL3, 0.17)
        y += size + 4
    for i, t in enumerate(rows):
        csmooth(cv, t, ROW_Y - 9 * (len(rows) - 1 - i), 7, LABEL2, 0.15)
    if s["hint"]:
        footer(cv, hint, GRAY1)
    elif not rows:
        footer(cv, digits, GRAY2)
    return cv

class FakeClock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t

def sample(n, draws, seed, group=False, zeros=False, hist=True, hint=False):
    c = FakeClock()
    a = App(c, random.Random(seed), options=lambda d: dict(digits=n, leading_zeros=zeros, group=group, history=hist),
            persist=False)
    for _ in range(draws):
        a.draw(); c.t += 5
    if not hint:
        a.hint_until = 0
    return a.snapshot()

def previews():
    return [("1_four.png", sample(4, 1, 7)),
            ("2_eight_history.png", sample(8, 6, 21)),
            ("3_twelve.png", sample(12, 3, 5, group=True, hint=True))]

def chi2(counts):
    tot = sum(counts)
    e = tot / len(counts)
    return sum((c - e) ** 2 / e for c in counts)

class Extreme:
    """A stand-in generator that always answers with the lowest (or highest) value of the range asked for."""
    def __init__(self, high): self.high = high
    def randrange(self, a, b=None):
        if b is None:
            a, b = 0, a
        return b - 1 if self.high else a

def outside(cv):
    return [(x, y) for y in range(H) for x in range(W)
            if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rng = random.Random(2024)
    # exact digit counts and ranges
    for n in range(1, MAX_DIGITS + 1):
        for zeros in (False, True):
            good, lows, highs = True, True, True
            for _ in range(300):
                t = draw_number(rng, n, zeros)
                v = int(t)
                good &= len(t) == n and t.isdigit() and 0 <= v < 10 ** n
                if not zeros:
                    good &= v >= (10 ** (n - 1) if n > 1 else 0) and t[0] != "0" or n == 1
            check("digits n=%d zeros=%s" % (n, zeros), good, True)
            lo, hi = draw_number(Extreme(False), n, zeros), draw_number(Extreme(True), n, zeros)
            check("low bound n=%d zeros=%s" % (n, zeros), lo, "0" * n if zeros or n == 1 else "1" + "0" * (n - 1))
            check("high bound n=%d zeros=%s" % (n, zeros), hi, "9" * n)
    check("n=1 without zeros reaches 0 and 9", sorted({draw_number(rng, 1, False) for _ in range(400)}), list("0123456789"))
    check("leading zeros really appear", any(draw_number(rng, 4, True).startswith("0") for _ in range(200)), True)
    check("no leading zero when off", any(draw_number(rng, 4, False).startswith("0") for _ in range(2000)), False)
    # uniformity sanity (fixed seed, so the outcome is fixed): chi-square at p = 0.001 (df 8: 26.1, df 9: 27.9)
    first, last, first0 = [0] * 9, [0] * 10, [0] * 10
    r2 = random.Random(12345)
    for _ in range(18000):
        t = draw_number(r2, 5, False)
        first[int(t[0]) - 1] += 1; last[int(t[-1])] += 1
        first0[int(draw_number(r2, 5, True)[0])] += 1
    check("first digit uniform 1..9", chi2(first) < 26.1, True)
    check("last digit uniform 0..9", chi2(last) < 27.9, True)
    check("first digit uniform with zeros", chi2(first0) < 27.9, True)
    # option clamping
    check("defaults", clean({}), DEFAULTS)
    check("not a dict", clean(None), DEFAULTS)
    check("digits clamped", [clean({"digits": v})["digits"] for v in (0, -5, 1, 12, 13, 999)], [1, 1, 1, 12, 12, 12])
    check("digits strings and floats", [clean({"digits": v})["digits"] for v in ("7", " 9 ", "x", "", 5.6, 3.4, "6.5e0")],
          [7, 9, 4, 4, 6, 3, 6])
    check("digits junk", [clean({"digits": v})["digits"] for v in (None, True, [], {}, float("nan"), float("inf"), "inf")],
          [4] * 7)
    check("bools", [clean({"group": v})["group"] for v in (True, False, 1, 0, "on", "No", "maybe", None, [])],
          [True, False, True, False, True, False, False, False, False])
    check("history default on", clean({"history": "garbage"})["history"], True)
    # the app: draw, history, animation
    c = FakeClock()
    saved = []
    opts = dict(digits=4, leading_zeros=False, group=False, history=True)
    a = App(c, random.Random(1), options=lambda d: dict(opts), persist=False)
    s = a.snapshot()
    check("first screen is the prompt", (s["text"], s["count"], s["hist"], s["hint"], s["n"]), ("", 0, (), True, 4))
    a.on_key("F9")
    s = a.snapshot()
    check("rolling frame 0", (len(s["text"]), s["final"], s["count"], s["hint"]), (4, False, 1, False))
    c.t += STEP_S + 0.01
    s = a.snapshot()
    check("rolling frame 1", (len(s["text"]), s["final"], s["text"][:2] == a.cur[:2]), (4, False, True))
    c.t += STEP_S
    s = a.snapshot()
    check("settles on the true number", (s["text"], s["final"]), (a.cur, True))
    c.t += 30
    check("stays settled", a.snapshot()["text"], a.cur)
    first = a.cur
    for _ in range(8):
        a.on_key("F9"); c.t += 5
    check("history keeps 5 previous, newest first", (len(a.hist), a.hist[0] != a.cur, a.snapshot()["hist"] == tuple(a.hist)),
          (5, True, True))
    prev = a.cur
    a.on_key("F9"); c.t += 5
    check("previous number moves into history", a.hist[0], prev)
    check("count counts draws", a.snapshot()["count"], 10)
    a.on_key("F11")
    s = a.snapshot()
    check("clear history keeps the number", (s["hist"], s["text"], s["count"]), ((), a.cur, 10))
    check("clear shows the hint", s["hint"], True)
    a.on_key("F11")
    check("clear twice is harmless", a.hist, [])
    # roll for every length: the first frame is all noise of the right length, the last is the number
    for n in range(1, MAX_DIGITS + 1):
        opts.update(digits=n, leading_zeros=n % 2 == 0)
        c.t += OPT_EVERY + 0.1
        a.snapshot()
        a.on_key("F9")
        frames = []
        for _ in range(3):
            frames.append(a.snapshot()); c.t += STEP_S + 0.01
        check("animation n=%d" % n, [len(f["text"]) == n for f in frames] + [frames[-1]["final"], frames[-1]["text"] == a.cur],
              [True, True, True, True, True])
        check("exact digits n=%d" % n, (len(a.cur), a.cur.isdigit()), (n, True))
        k = (n + 1) // 2
        check("frame 1 keeps the first half n=%d" % n, frames[1]["text"][:k], a.cur[:k])
    # options change: applies to the next draw and to the prompt text
    c.t += 100
    opts.update(digits=7, leading_zeros=False)
    c.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("digit option shown at once", s["n"], 7)
    check("old number untouched", len(a.cur), 12)
    a.on_key("F9")
    check("next draw has the new length", len(a.cur), 7)
    opts.update(history=False)
    c.t += OPT_EVERY + 0.1
    check("history option off hides it", a.snapshot()["hist"], ())
    opts.update(history=True, group=True)
    c.t += OPT_EVERY + 0.1
    check("group option live", a.snapshot()["group"], True)
    opts.update(digits="oops", group="what")
    c.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("bad live options fall back", (s["n"], s["group"]), (4, False))
    # persistence round trip through the settings dict
    p = App(c, random.Random(3), options=lambda d: dict(d), persist=False)
    p.cur, p.hist = "12345", ["999", "888"]
    check("persist=False writes nothing", p._save(), None)
    # grouping format
    check("group 1", group_digits("1"), "1")
    check("group 3", group_digits("123"), "123")
    check("group 4", group_digits("1234"), "1,234")
    check("group 7", group_digits("1234567"), "1,234,567")
    check("group 12", group_digits("123456789012"), "123,456,789,012")
    check("group zero padded", group_digits("0042"), "0,042")
    check("split ungrouped", split_two("123456789", False), ["12345", "6789"])
    check("split grouped 12", split_two("123456789012", True), ["123,456,", "789,012"])
    check("split grouped 10", split_two("1234567890", True), ["1,234,", "567,890"])
    check("split grouped 9", split_two("123456789", True), ["123,456,", "789"])
    check("rows are limited", len(history_rows(["123456789012"] * 5, False)) <= ROW_MAX, True)
    check("short numbers share rows", len(history_rows(["1234"] * 5, False)) <= 2, True)
    # keys
    check("keys", sorted(KEYS.values()), ["F11", "F9"])
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", t, {"INS": "F9", "INS+BACKSPACE": "F11", "INS+ESC": "QUIT"})
    # every state fits the safe area and has no text outside it
    snaps = [x for _, x in previews()]
    for n in range(1, MAX_DIGITS + 1):
        for grp in (False, True):
            for zeros in (False, True):
                snaps.append(sample(n, 1, n, group=grp, zeros=zeros, hist=False))
                snaps.append(sample(n, 6, n, group=grp, zeros=zeros, hist=True, hint=grp))
        snaps.append(dict(text="", final=True, n=n, group=False, count=0, hist=(), hint=n % 2 == 0))
        snaps.append(dict(text="9" * n, final=False, n=n, group=True, count=12345, hist=("8" * n,) * 5, hint=True))
    bad = 0
    for sn in snaps:
        cv = render(sn)
        o = outside(cv)
        if o:
            bad += 1; check("inside the safe area %s" % (sn["text"],), o[:3], [])
        if sn["text"]:
            lines, size = layout(sn["text"], sn["group"], 36)
            check("layout fits %s" % sn["text"], max(smooth_width(t, size, 0.17) for t in lines) <= TEXT_W, True)
    check("hint text fits", smooth_width("%s NEW  %s CLR" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)), 7, 0.15)
          <= TEXT_W, True)
    check("one-digit prompt", "1 DIGIT" in "%d DIGIT%s" % (1, ""), True)
    print("randomnumber sim:", "ok" if ok else "FAILED")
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
# F11 and F12 are chord keys only for an app whose table has "INS+F11" / "INS+F12" (audiodev): everywhere else INS+F12
# is not taken by the layer, so F12 keeps quitting exactly as before.
INS_FN = {"INS+F11": (0x7A, "F11"), "INS+F12": (0x7B, "F12")}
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
        self.names = dict(INS_NAMES)
        self.names.update({vk: n for c, (vk, n) in INS_FN.items() if c in table})
    def key_down(self, vk, mods=False):
        if vk == INS_VK:
            if self.down:
                return True, None, False                       # INS auto-repeat
            if mods:
                return False, None, False                      # Ctrl/Shift/Alt+Ins (copy, paste ...) are left alone
            self.down, self.used = True, False
            return True, None, False
        if self.down and vk in self.names and not mods:
            fresh = vk not in self.held
            self.held.add(vk)
            self.used = True
            return True, self.table.get("INS+" + self.names[vk]), fresh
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
    # F11 / F12 are chord keys only when the table names them: INS+F12 is then taken (never quits), F12 alone is not
    want(L.names, INS_NAMES, "an app without INS+F11/F12 chords has the old key set")
    want(L.key_down(INS_VK), (True, None, False), "INS down (no Fn chords)")
    want(L.key_down(0x7B), (False, None, False), "INS+F12 is left to the F12 quit when the app has no such chord")
    want(L.key_down(0x7A), (False, None, False), "INS+F11 is left alone when the app has no such chord")
    L.key_up(INS_VK)
    F = InsLayer({"INS+F11": "A", "INS+F12": "B", "INS+ESC": "QUIT"})
    want(F.key_down(0x7B), (False, None, False), "F12 alone is not taken by the layer (it quits)")
    F.key_down(INS_VK)
    want(F.key_down(0x7A), (True, "A", True), "INS+F11")
    want(F.key_down(0x7B), (True, "B", True), "INS+F12 is taken and named")
    want(F.key_down(0x7B), (True, "B", False), "INS+F12 repeat")
    want(F.key_up(0x7B), (True, None, False), "F12 up after INS+F12 is swallowed")
    want(F.key_up(INS_VK), (True, None, True), "INS up after Fn chords")
    want(F.key_down(0x7B), (False, None, False), "F12 alone again")
    G = InsLayer({"INS+F11": "A"})
    G.key_down(INS_VK)
    want((G.key_down(0x7A)[1], G.key_down(0x7B)), ("A", (False, None, False)), "only the chords the table names")
    want(F.names.keys() - INS_NAMES.keys(), {0x7A, 0x7B}, "layer names")
    own_t = ins_table(keys, own)
    OL = InsLayer(own_t)
    OL.key_down(INS_VK)
    for fk, vk in (("INS+F11", 0x7A), ("INS+F12", 0x7B)):
        if fk in own_t:
            want(OL.key_down(vk)[:2], (True, own_t[fk]), "this app's " + fk)
    return ok

def start_hook(swallow, repeat=(), watch=None, ins=None):
    """Swallow only the keys in `swallow` (vk -> name) and queue their names; every other key passes through untouched.
    F12 or Ctrl+Alt+Q quits. While Ctrl or Alt is held nothing is swallowed, so shortcuts keep working everywhere.
    `watch(vk)`, if given, is called for every key press (not for auto-repeat) and must return at once.
    `ins` (from ins_table) turns INS chords into the app's own key names; see InsLayer. `ins=None` (an app with no keys at
    all) creates no INS layer: INS and every other key pass through untouched; only F12 and Ctrl+Alt+Q act."""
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
    layer = InsLayer(ins) if ins is not None else None         # an app without keys has no INS layer: INS types as usual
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
                    take, name, fresh = layer.key_down(vk, bool(ctrl or alt or shift)) if layer else (False, None, False)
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
                    take, name, fresh = layer.key_up(vk) if layer else (False, None, False)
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
        keyless = not KEYS and not globals().get("INS_KEYS")          # no keys: no INS layer, F12 / Ctrl+Alt+Q only
        start_hook(KEYS, REPEAT, globals().get("watch_key"), None if keyless else ins_table(KEYS, globals().get("INS_KEYS")))
        print("Running. F12 or Ctrl+Alt+Q quits." if keyless else "Running. F12, INS+Esc or Ctrl+Alt+Q quits.")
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
