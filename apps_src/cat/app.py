"""ROG AZOTH II Digital Cat -- a lavender pixel cat that wants pats, food, belly rubs and chin scratches.

The screen shows the cat's MOOD (0-100) and how full it is (FOOD). Mood drops slowly, twice as fast when the cat
is hungry. Ignore it for two minutes (or let its mood get very low) and it turns ANGRY: it hisses, scratches some
of your touches, and needs several friendly touches to calm down. A belly rub is risky: an unhappy cat may bite.
Each touch shows a hand at the spot for three seconds. Mood and food are saved (azoth_cat_save.json); leave the
cat alone for ten minutes or more and it is grumpy when you come back.
Keys (only these are swallowed, normal typing is untouched):
  INS pat the head   INS+2 feed   INS+3 belly rub   INS+4 chin scratch   INS+1 pat   INS+ESC quit
  INS+UP pat   INS+LEFT feed   INS+DOWN belly rub   INS+RIGHT chin scratch
  spare keys: F9 pat   F10 feed   F11 belly rub   F8 chin scratch   F12 quit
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
APP = "cat"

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
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+4": "F8",
            "INS+UP": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+RIGHT": "F8",
            "INS+ENTER": None, "INS+BACKSPACE": None}
ACTIONS = {"F9": "pat", "F10": "feed", "F11": "belly", "F8": "chin"}

MOOD_DECAY_S = 6.0        # seconds per mood point lost
HUNGER_S = 12.0           # seconds per hunger point gained
IDLE_ANGRY_S = 120.0      # ignored this long -> angry
REACT_S = 3.0             # reaction + hand stay this long, then back to normal
SAVE_EVERY_S = 30.0
AWAY_GRUMPY_S = 600.0     # away longer than this -> angry on return
HINT_S = 3.0
HINTS = ("", "INS PAT   INS+2 FEED", "INS+3 BELLY   INS+4 CHIN")

def read_save(path=None):
    """The saved state as a dict ({} when there is none). Format since 1.0: mood, hunger, angry, saved (epoch s)."""
    try:
        with open(path or SAVE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

class Cat:
    """The cat's rules. `clock` is wall time in seconds (saved files store it), `rng` decides hisses and bites."""
    def __init__(self, clock=time.time, rng=None, speed=1.0):
        self.clock, self.rng, self.speed = clock, rng or random.Random(), speed
        self.mood, self.hunger, self.angry = 70.0, 30.0, False
        self.t = clock()
        self.last_touch = self.t
        self.react, self.react_until, self.hand_kind = "", 0.0, ""
    def restore(self, d):
        """Take over a saved state, adding what happened while the app was closed (at half speed, as before)."""
        if not all(_num(d.get(k)) for k in ("mood", "hunger", "saved")):
            return False
        off = max(0.0, self.clock() - d["saved"])
        self.mood = max(0.0, min(100.0, float(d["mood"])))
        self.hunger = max(0.0, min(100.0, float(d["hunger"])))
        self.angry = bool(d.get("angry"))
        self.hunger = min(100.0, self.hunger + off / HUNGER_S / 2)
        self.mood = max(10.0, self.mood - min(40.0, off / MOOD_DECAY_S / 2))
        if off > AWAY_GRUMPY_S:
            self.angry = True
        return True
    def state(self):
        return dict(mood=self.mood, hunger=self.hunger, angry=self.angry, saved=self.clock())
    def _update(self, now):
        dt = max(0.0, now - self.t) * self.speed
        self.t = now
        self.hunger = min(100.0, self.hunger + dt / HUNGER_S)
        self.mood = max(0.0, self.mood - dt / MOOD_DECAY_S * (2 if self.hunger > 70 else 1))
        if (now - self.last_touch) * self.speed > IDLE_ANGRY_S or self.mood < 15:
            self.angry = True
    def _gain(self, amount, now):
        if self.angry:
            if self.rng.random() < 0.3:
                self.mood = max(0.0, self.mood - 2)
                self._set("hiss", now)
                return False
            amount *= 0.6
        self.mood = min(100.0, self.mood + amount)
        if self.angry and self.mood >= 45:
            self.angry = False
        return True
    def _set(self, name, now):
        self.react, self.react_until = name, now + REACT_S
    def touch(self, kind):
        now = self.clock()
        self._update(now)
        self.last_touch = now
        self.hand_kind = kind
        if kind == "pat":
            if self._gain(6, now):
                self._set("pat", now)
        elif kind == "feed":
            if self.hunger < 15:
                self.mood = max(0.0, self.mood - 3)
                self._set("full", now)
            elif self._gain(7, now):
                self.hunger = max(0.0, self.hunger - 35)
                self._set("eat", now)
        elif kind == "belly":
            like = 0.75 if (self.mood >= 60 and not self.angry) else 0.4
            if self.rng.random() < like:
                if self._gain(10, now):
                    self._set("belly", now)
            else:
                self.mood = max(0.0, self.mood - 8)
                self._set("bite", now)
        elif kind == "chin":
            if self._gain(9, now):
                self._set("chin", now)
    def look(self):
        now = self.clock()
        self._update(now)
        react = self.react if now < self.react_until else ""
        if react:
            face = react
        elif self.angry:
            face = "angry"
        elif self.hunger > 70:
            face = "hungry"
        elif self.mood >= 70:
            face = "happy"
        elif self.mood >= 40:
            face = "calm"
        else:
            face = "sad"
        return dict(mood=int(round(self.mood)), food=int(100 - self.hunger), face=face, angry=self.angry,
                    hand=self.hand_kind if react else "", beat=int(now) % 2)

class App:
    def __init__(self, clock=time.time, rng=None, persist=True, load=None, save=None, mono=time.monotonic):
        self.persist, self.mono = persist, mono
        self._load, self._save = load or read_save, save or save_settings
        self.cat = Cat(clock, rng)
        if persist:
            self.cat.restore(self._load())
        self.saved_at = mono()
        self.hint_until = mono() + 2 * HINT_S
    def start(self): pass
    def stop(self):
        self.store()
    def store(self):
        if self.persist:
            self._save(self.cat.state())
        self.saved_at = self.mono()
    def on_key(self, key):
        kind = ACTIONS.get(key)
        if kind:
            self.cat.touch(kind)
            self.hint_until = self.mono() + 2 * HINT_S
    def snapshot(self):
        if self.mono() - self.saved_at > SAVE_EVERY_S:
            self.store()
        left = self.hint_until - self.mono()                   # the key hint has two halves, each shown HINT_S
        return dict(self.cat.look(), hint=0 if left <= 0 else 1 if left > HINT_S else 2)

# ---------------------------------------------------------------- drawing
BODY, SHADE, EARC = (205, 203, 232), (150, 150, 190), (165, 160, 205)
OUT, BELLY, SKIN, FISH = (12, 12, 20), (232, 230, 245), (255, 214, 180), SYS_YELLOW
PINK, TEAR = (255, 130, 165), (130, 180, 255)
GW, GH, U = 44, 30, 2                               # cat grid, 2 px per cell
OX, OY = X0 + 14, 17                                # top left of the cat grid on the screen
HEART = ("01010", "11111", "11111", "01110", "00100")
NAMES = {"happy": "HAPPY", "calm": "CALM", "sad": "SAD", "hungry": "HUNGRY", "angry": "ANGRY", "pat": "PURR",
         "chin": "PURR", "belly": "PURR", "eat": "YUM", "full": "FULL", "hiss": "HISS", "bite": "OUCH"}
FACE_COLOR = {"angry": SYS_RED, "hiss": SYS_RED, "bite": SYS_RED, "hungry": SYS_ORANGE, "sad": SYS_BLUE,
              "calm": LABEL2, "full": LABEL2}

def mood_color(m):
    return SYS_RED if m < 30 else SYS_YELLOW if m < 60 else SYS_GREEN

def cat_cells(face, beat):
    """{(x, y): colour} of the cat on its 44 x 30 grid."""
    g = [[None] * GW for _ in range(GH)]
    def fill(x0, y0, x1, y1, c="B"):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                g[y][x] = c
    angry = face in ("angry", "hiss", "bite")
    fill(12, 12, 36, 22); fill(13, 11, 35, 11); fill(13, 23, 35, 23)          # body
    fill(4, 9, 19, 21); fill(5, 8, 18, 8); fill(5, 22, 18, 22)                 # head
    if angry:                                                                  # ears laid back
        fill(4, 5, 8, 8, "E"); fill(15, 5, 19, 8, "E")
    else:
        fill(7, 3, 7, 3, "E"); fill(6, 4, 8, 4, "E"); fill(6, 5, 9, 5, "E"); fill(5, 6, 9, 7, "E")
        fill(16, 3, 16, 3, "E"); fill(15, 4, 17, 4, "E"); fill(15, 5, 18, 5, "E"); fill(14, 6, 18, 7, "E")
    for lx in (6, 14, 28, 34):                                                 # legs
        fill(lx, 24, lx + 2, 27)
    tx = 37 + (1 if beat else 0)                                               # tail wags with the beat
    if face in ("sad", "hungry"):
        fill(37, 20, 41, 22); fill(40, 22, 41, 26)                             # hanging down
    else:
        fill(37, 12, 38, 18); fill(tx, 6, tx + 1, 12); fill(tx - 4, 3, tx + 1, 5)
        if angry:                                                              # puffed up
            fill(36, 12, 40, 18); fill(tx - 1, 6, tx + 2, 12)
    sh = [row[:] for row in g]
    for y in range(GH):                                                        # shade the right edge of each run
        for x in range(GW - 1):
            if g[y][x] == "B" and g[y][x + 1] is None:
                sh[y][x] = "S"
    for y in range(GH):                                                        # dark outline
        for x in range(GW):
            if g[y][x] is None:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < GW and 0 <= ny < GH and g[ny][nx] is not None:
                        sh[y][x] = "K"
                        break
    pal = {"B": BODY, "S": SHADE, "E": EARC, "K": OUT}
    cells = {(x, y): pal[sh[y][x]] for y in range(GH) for x in range(GW) if sh[y][x]}
    def put(x, y, c=OUT):
        cells[(x, y)] = c
    for x in range(8, 12):                                                     # white chest patch
        put(x, 21, BELLY)
    for x in range(23, 26):                                                    # stripes
        put(x, 14); put(x, 17)
    put(3, 13); put(2, 14); put(3, 15)                                         # whiskers
    def eyes(kind):
        for ex in (8, 16):
            if kind == "dot":
                put(ex, 12)
            elif kind == "arc":                                                # ^ ^
                put(ex - 1, 13); put(ex, 12); put(ex + 1, 13)
            elif kind == "line":                                               # - -
                put(ex - 1, 12); put(ex, 12); put(ex + 1, 12)
            elif kind == "angry":
                put(ex, 13, SYS_RED if face == "bite" else OUT)
                put(ex - 1 if ex < 12 else ex + 1, 11); put(ex, 12); put(ex + 1 if ex < 12 else ex - 1, 12)
            elif kind == "sad":
                put(ex, 12); put(ex, 13, TEAR)
            elif kind == "wide":
                put(ex, 12); put(ex, 13); put(ex + 1, 12); put(ex + 1, 13)
    def mouth(kind):
        if kind == "w":
            put(11, 15); put(12, 16); put(13, 15)
        elif kind == "smile":
            put(10, 15); put(11, 16); put(12, 16); put(13, 16); put(14, 15)
        elif kind == "frown":
            put(10, 16); put(11, 15); put(12, 15); put(13, 16)
        elif kind == "open":
            for x in (11, 12, 13):
                for y in (15, 16, 17):
                    put(x, y)
            put(12, 16, PINK)
        elif kind == "fang":
            for x in range(10, 15):
                put(x, 15)
            put(11, 16, LABEL); put(13, 16, LABEL)
        elif kind == "zig":
            put(10, 16); put(11, 15); put(12, 16); put(13, 15); put(14, 16)
    look = {"happy": ("arc", "smile", True), "calm": ("dot", "w", False), "sad": ("sad", "frown", False),
            "hungry": ("wide", "open", False), "pat": ("arc", "smile", True), "chin": ("arc", "smile", True),
            "belly": ("line", "smile", True), "eat": ("arc", "open", True), "full": ("line", "frown", False),
            "angry": ("angry", "zig", False), "hiss": ("angry", "fang", False), "bite": ("angry", "fang", False)}
    e, m, blush = look.get(face, ("dot", "w", False))
    eyes(e); mouth(m)
    if blush:
        for ex in (6, 17):
            put(ex, 14, PINK); put(ex + 1, 14, PINK)
    if angry:                                                                  # anger mark on the head
        for x, y in ((20, 8), (21, 8), (20, 9), (22, 9), (21, 10), (22, 10)):
            put(x, y, SYS_RED)
    return cells

def hand_cells():
    """Cartoon hand, fingers pointing up: 11 wide x 9 tall (True = skin)."""
    g = [[False] * 11 for _ in range(9)]
    for fx, top in ((0, 2), (3, 0), (6, 0), (9, 2)):
        for y in range(top, 5):
            for x in (fx, fx + 1):
                if x < 11:
                    g[y][x] = True
    for y in range(4, 9):
        for x in range(11):
            g[y][x] = True
    g[8][0] = g[8][10] = False
    return g

def draw_hand(cv, kind, beat):
    """A hand at the touched spot: pat from above (bobs), feed from the left with a fish, belly and chin from below."""
    if not kind:
        return
    base = hand_cells()
    wob = 3 if beat else 0
    if kind == "pat":
        g, x, y = [row[:] for row in reversed(base)], OX + 16, OY + wob          # fingers down, on the head
    elif kind == "feed":
        g = [[base[8 - i][j] for i in range(9)] for j in range(11)]              # fingers right
        x, y = OX - 12 + wob, OY + 27
    elif kind == "belly":
        g, x, y = base, OX + 40 + wob, OY + 44
    else:                                                                      # chin
        g, x, y = base, OX + 15 + wob, OY + 44
    h, w = len(g), len(g[0])
    for j in range(-1, h + 1):                                                 # outline, then skin
        for i in range(-1, w + 1):
            if 0 <= j < h and 0 <= i < w and g[j][i]:
                continue
            if any(0 <= j + dj < h and 0 <= i + di < w and g[j + dj][i + di]
                   for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                cv.rect(x + i, y + j, 1, 1, OUT)
    for j in range(h):
        for i in range(w):
            if g[j][i]:
                cv.rect(x + i, y + j, 1, 1, SKIN)
    if kind == "feed":                                                         # the fish, held at the mouth
        cv.sprite(("0110000", "1111101", "0110011"), x + w + 1, y + 3, {"1": FISH})

def render(s):
    cv = Canvas()
    face, mood = s["face"], s["mood"]
    col = mood_color(mood)
    draw_smooth(cv, "MOOD", L, 2, 8, LABEL2, 0.15)
    draw_smooth(cv, "%d" % mood, L + smooth_width("MOOD", 8) + 4, 2, 8, col, 0.19)
    rsmooth(cv, NAMES.get(face, ""), R, 2, 8, FACE_COLOR.get(face, SYS_PINK), 0.17)
    bar(cv, L, 11, R - L + 1, 3, mood / 100.0, col, tuple(v // 5 for v in col))
    for (x, y), c in cat_cells(face, s["beat"]).items():
        cv.rect(OX + x * U, OY + y * U, U, U, c)
    draw_hand(cv, s["hand"], s["beat"])
    if face in ("pat", "chin", "belly", "eat"):                                # floating hearts
        for k, (hx, dy) in enumerate(((4, 0), (22, -2 if s["beat"] else 0), (40, 8))):
            cv.sprite(HEART, OX + hx * U, OY - 1 + dy, {"1": PINK}, 2 if k == 1 else 1)
    if face == "full":
        draw_smooth(cv, "NO", OX + 46, OY + 2, 8, LABEL2, 0.17)
    elif face in ("hiss", "bite"):
        draw_smooth(cv, "!", OX + 48, OY + 1, 12, SYS_RED, 0.2)
    elif face == "angry" and s["beat"]:
        draw_smooth(cv, "#", OX + 46, OY + 3, 8, SYS_RED, 0.17)
    if s["hint"]:
        footer(cv, HINTS[s["hint"]])
    else:
        food = s["food"]
        draw_smooth(cv, "FOOD", L, 77, 7, LABEL2, 0.15)
        fc = SYS_YELLOW if food > 30 else SYS_RED
        bar(cv, L + 29, 79, 46, 4, food / 100.0, fc, tuple(v // 5 for v in fc))
        rsmooth(cv, "%d%%" % food, R, 77, 7, LABEL2, 0.15)
    return cv

def previews():
    def shot(face, mood, food, hand="", angry=False, beat=0):
        return dict(mood=mood, food=food, face=face, angry=angry, hand=hand, beat=beat, hint=0)
    return [("1_pat.png", shot("pat", 82, 70, "pat")),
            ("2_eat.png", shot("eat", 76, 88, "feed", beat=1)),
            ("3_angry.png", shot("hiss", 14, 46, "belly", angry=True))]

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

class FixedRng:
    """random() answers from a list, so hisses and bites can be tested."""
    def __init__(self, *v): self.v = list(v)
    def random(self): return self.v.pop(0) if self.v else 0.5

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    clk, mono = FakeClock(), FakeClock(0.0)
    rng = FixedRng()
    a = App(clk, rng, persist=False, mono=mono)
    s = a.snapshot()
    check("start", (s["mood"], s["food"], s["face"], s["angry"], s["hint"]), (70, 70, "happy", False, 1))
    mono.t += HINT_S + 0.5
    check("second half of the key hint", a.snapshot()["hint"], 2)
    mono.t += HINT_S
    check("then the hint goes", a.snapshot()["hint"], 0)
    clk.t += 130
    s = a.snapshot()
    check("ignored for 130 s: angry, mood fell", (s["angry"], s["face"], s["mood"], s["food"]), (True, "angry", 48, 59))
    rng.v = [0.1]
    a.on_key("F9")
    s = a.snapshot()
    check("angry cat hisses at a pat (30%)", (s["face"], s["mood"], s["hand"]), ("hiss", 46, "pat"))
    rng.v = [0.5]
    a.on_key("F9")
    check("a friendly touch counts 60% while angry, and 45+ calms it", (round(a.cat.mood, 2), a.cat.angry),
          (49.93, False))
    a.on_key("F8")
    check("chin scratch is F8 now: +9", (a.snapshot()["face"], round(a.cat.mood, 2)), ("chin", 58.93))
    clk.t += REACT_S + 0.1
    s = a.snapshot()
    check("the reaction and the hand go after 3 s", (s["face"] in ("calm", "happy"), s["hand"]), (True, ""))
    a.cat.hunger = 10.0
    m = a.cat.mood
    a.on_key("F10")
    check("a full cat refuses food and sulks", (a.snapshot()["face"], round(a.cat.mood, 3)), ("full", round(m - 3, 3)))
    a.cat.hunger, a.cat.mood = 50.0, 50.0
    a.on_key("F10")
    check("feeding fills and pleases", (a.snapshot()["face"], round(a.cat.hunger), round(a.cat.mood)), ("eat", 15, 57))
    a.cat.mood = 65.0
    rng.v = [0.7]
    a.on_key("F11")
    check("a happy cat likes a belly rub (75%)", (a.snapshot()["face"], round(a.cat.mood)), ("belly", 75))
    a.cat.mood = 50.0
    rng.v = [0.5]
    a.on_key("F11")
    check("an unhappy cat bites (only 40% like it)", (a.snapshot()["face"], round(a.cat.mood), a.snapshot()["hand"]),
          ("bite", 42, "belly"))
    a.cat.mood, a.cat.hunger, a.cat.react_until = 60.0, 75.0, 0.0
    t0 = clk.t
    clk.t = t0 + 12
    s = a.snapshot()
    check("hungry: face, and mood falls twice as fast", (s["face"], round(a.cat.mood, 2)), ("hungry", 56.0))
    a.cat.mood, a.cat.hunger = 14.0, 20.0
    a.on_key("F9")
    check("very low mood makes it angry", a.cat.angry, True)
    # keys and the INS layer
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+1", "INS+2", "INS+3", "INS+4", "INS+UP", "INS+LEFT",
                                            "INS+DOWN", "INS+RIGHT", "INS+ESC", "INS+ENTER")],
          ["F9", "F9", "F10", "F11", "F8", "F9", "F10", "F11", "F8", "QUIT", None])
    layer = InsLayer(t)
    layer.key_down(INS_VK)
    check("INS+4 is a chin scratch", ACTIONS.get(layer.key_down(0x34)[1]), "chin")
    layer.key_up(0x34); layer.key_up(INS_VK)
    layer.key_down(INS_VK)
    check("an INS tap is a pat", ACTIONS.get(layer.key_up(INS_VK)[1]), "pat")
    check("F12 is no longer a cat key", 0x7B in KEYS, False)
    mono.t += 2
    a.on_key("F1")
    check("other key names do nothing", a.cat.hand_kind, "pat")
    # saving: the old file format (1.0) is read back, time away is added at half speed
    disk = {}
    tmp = os.path.join(tempfile.mkdtemp(prefix="azoth_cat_sim_"), "azoth_cat_save.json")
    with open(tmp, "w") as f:
        json.dump({"mood": 55.5, "hunger": 40.0, "angry": False, "saved": 5000.0 - 60}, f)
    clk2 = FakeClock(5000.0)
    b = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
    check("old save file: mood, hunger, angry", (round(b.cat.mood, 2), round(b.cat.hunger, 2), b.cat.angry),
          (50.5, 42.5, False))
    with open(tmp, "w") as f:
        json.dump({"mood": 30, "hunger": 90, "angry": False, "saved": 5000 - 3600}, f)
    c = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
    check("away an hour: grumpy, mood floor 10, hunger capped", (c.cat.angry, c.cat.mood, c.cat.hunger),
          (True, 10.0, 100.0))
    c.stop()
    check("stop saves the same fields", (sorted(disk), disk["saved"], disk["angry"]),
          (["angry", "hunger", "mood", "saved"], 5000.0, True))
    mono.t += SAVE_EVERY_S + 1
    disk.clear(); c.snapshot()
    check("saves every 30 s", sorted(disk), ["angry", "hunger", "mood", "saved"])
    for bad in ({"mood": "x", "hunger": 1, "saved": 1}, {"hunger": 3.0}, [], {"mood": True, "hunger": 1, "saved": 1}):
        with open(tmp, "w") as f:
            json.dump(bad, f)
        d = App(clk2, FixedRng(), load=lambda: read_save(tmp), save=disk.update, mono=mono)
        check("bad save keeps the defaults %r" % (bad,), (d.cat.mood, d.cat.hunger, d.cat.angry), (70.0, 30.0, False))
    with open(tmp, "w") as f:
        f.write("{not json")
    check("a broken file reads as empty", read_save(tmp), {})
    check("a missing file reads as empty", read_save(tmp + ".none"), {})
    e = App(clk2, FixedRng(), persist=False, load=lambda: 1 / 0, save=lambda d: 1 / 0, mono=mono)
    e.stop()
    for face in NAMES:
        for beat in (0, 1):
            for hint in (0, 1, 2):
                render(dict(mood=12, food=20, face=face, angry=face in ("angry", "hiss", "bite"), beat=beat,
                            hand={"pat": "pat", "chin": "chin", "belly": "belly", "eat": "feed", "full": "feed",
                                  "hiss": "pat", "bite": "belly"}.get(face, ""), hint=hint))
    for _, sn in previews():
        render(sn)
    print("cat sim:", "ok" if ok else "FAILED")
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
