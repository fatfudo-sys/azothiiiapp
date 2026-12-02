"""ROG AZOTH II Quotes.

A short saying each day: traditional proverbs and lines from authors who died before 1900 (all in the public
domain). The list is built in (nothing is fetched) and everyone sees the same saying on the same date.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to browse quickly):
  F9 next saying   F10 previous saying   F11 back to today's   F12 quit
Two minutes after the last key it returns to today's saying by itself.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "quotes"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
BACK_S = 120                   # browsing ends by itself after this many seconds without a key
COLS, ROWS, MAX_LEN = 19, 5, 95

# saying | author, or PROVERB for a traditional saying
QUOTE_TEXT = """
A STITCH IN TIME SAVES NINE.|PROVERB
MANY HANDS MAKE LIGHT WORK.|PROVERB
ACTIONS SPEAK LOUDER THAN WORDS.|PROVERB
THE EARLY BIRD CATCHES THE WORM.|PROVERB
PRACTICE MAKES PERFECT.|PROVERB
BETTER LATE THAN NEVER.|PROVERB
WHERE THERE IS A WILL, THERE IS A WAY.|PROVERB
ROME WAS NOT BUILT IN A DAY.|PROVERB
TWO HEADS ARE BETTER THAN ONE.|PROVERB
STILL WATERS RUN DEEP.|PROVERB
EVERY CLOUD HAS A SILVER LINING.|PROVERB
STRIKE WHILE THE IRON IS HOT.|PROVERB
MEASURE TWICE, CUT ONCE.|PROVERB
A FRIEND IN NEED IS A FRIEND INDEED.|PROVERB
THE PROOF OF THE PUDDING IS IN THE EATING.|PROVERB
DON'T COUNT YOUR CHICKENS BEFORE THEY HATCH.|PROVERB
NOTHING VENTURED, NOTHING GAINED.|PROVERB
NECESSITY IS THE MOTHER OF INVENTION.|PROVERB
HONESTY IS THE BEST POLICY.|PROVERB
LOOK BEFORE YOU LEAP.|PROVERB
A WATCHED POT NEVER BOILS.|PROVERB
EMPTY VESSELS MAKE THE MOST NOISE.|PROVERB
MAKE HAY WHILE THE SUN SHINES.|PROVERB
FORTUNE FAVOURS THE BOLD.|PROVERB
TIME AND TIDE WAIT FOR NO MAN.|PROVERB
A BIRD IN THE HAND IS WORTH TWO IN THE BUSH.|PROVERB
WHEN IN ROME, DO AS THE ROMANS DO.|PROVERB
ALL GOOD THINGS COME TO THOSE WHO WAIT.|PROVERB
A CHAIN IS ONLY AS STRONG AS ITS WEAKEST LINK.|PROVERB
OUT OF SIGHT, OUT OF MIND.|PROVERB
PRIDE GOES BEFORE A FALL.|PROVERB
HASTE MAKES WASTE.|PROVERB
SMOOTH SEAS DO NOT MAKE SKILFUL SAILORS.|PROVERB
FALL SEVEN TIMES, STAND UP EIGHT.|PROVERB
DIG THE WELL BEFORE YOU ARE THIRSTY.|PROVERB
A BOOK IS LIKE A GARDEN CARRIED IN THE POCKET.|PROVERB
LITTLE BY LITTLE, ONE TRAVELS FAR.|PROVERB
A GOOD BEGINNING MAKES A GOOD ENDING.|PROVERB
AFTER RAIN COMES FAIR WEATHER.|PROVERB
MIGHTY OAKS FROM LITTLE ACORNS GROW.|PROVERB
IF YOU CHASE TWO RABBITS, YOU WILL CATCH NEITHER.|PROVERB
SHARED JOY IS DOUBLE JOY, SHARED SORROW IS HALF A SORROW.|PROVERB
EVEN A SMALL STAR SHINES IN THE DARKNESS.|PROVERB
ONE KIND WORD CAN WARM THREE WINTER MONTHS.|PROVERB
VISION WITHOUT ACTION IS A DAYDREAM. ACTION WITHOUT VISION IS A NIGHTMARE.|PROVERB
THE FROG IN THE WELL KNOWS NOTHING OF THE GREAT OCEAN.|PROVERB
IT TAKES ALL SORTS TO MAKE A WORLD.|PROVERB
A PROBLEM SHARED IS A PROBLEM HALVED.|PROVERB
THE DARKEST HOUR IS JUST BEFORE THE DAWN.|PROVERB
EASY COME, EASY GO.|PROVERB
IF AT FIRST YOU DON'T SUCCEED, TRY, TRY AGAIN.|PROVERB
A PLACE FOR EVERYTHING, AND EVERYTHING IN ITS PLACE.|PROVERB
GOOD THINGS COME IN SMALL PACKAGES.|PROVERB
BETTER SAFE THAN SORRY.|PROVERB
PRACTISE WHAT YOU PREACH.|PROVERB
THE GRASS IS ALWAYS GREENER ON THE OTHER SIDE.|PROVERB
ONE GOOD TURN DESERVES ANOTHER.|PROVERB
TOMORROW IS ANOTHER DAY.|PROVERB
YOU REAP WHAT YOU SOW.|PROVERB
A ROLLING STONE GATHERS NO MOSS.|PROVERB
LEARN TO WALK BEFORE YOU RUN.|PROVERB
WHEN THE WINDS OF CHANGE BLOW, SOME BUILD WALLS AND OTHERS BUILD WINDMILLS.|PROVERB
A WISE MAN CHANGES HIS MIND, A FOOL NEVER WILL.|PROVERB
DO NOT PUT ALL YOUR EGGS IN ONE BASKET.|PROVERB
EXPERIENCE IS THE BEST TEACHER.|PROVERB
HOPE FOR THE BEST AND PREPARE FOR THE WORST.|PROVERB
WELL BEGUN IS HALF DONE.|PROVERB
A LITTLE AXE CAN CUT DOWN A BIG TREE.|PROVERB
HE WHO WOULD CLIMB THE LADDER MUST BEGIN AT THE BOTTOM.|PROVERB
BE NOT AFRAID OF GROWING SLOWLY, BE AFRAID ONLY OF STANDING STILL.|PROVERB
TALK DOES NOT COOK RICE.|PROVERB
DEEP DOUBTS, DEEP WISDOM. SMALL DOUBTS, LITTLE WISDOM.|PROVERB
TO KNOW THE ROAD AHEAD, ASK THOSE COMING BACK.|PROVERB
THE PALEST INK IS BETTER THAN THE BEST MEMORY.|PROVERB
WHO BEGINS TOO MUCH ACCOMPLISHES LITTLE.|PROVERB
TURN YOUR FACE TO THE SUN AND THE SHADOWS FALL BEHIND YOU.|PROVERB
BY LEARNING YOU WILL TEACH, BY TEACHING YOU WILL LEARN.|PROVERB
THERE IS NO TIME LIKE THE PRESENT.|PROVERB
GREAT MINDS THINK ALIKE.|PROVERB
LAUGHTER IS THE BEST MEDICINE.|PROVERB
DON'T CROSS THE BRIDGE UNTIL YOU COME TO IT.|PROVERB
EVERY DOG HAS ITS DAY.|PROVERB
HE WHO HESITATES IS LOST.|PROVERB
PATIENCE IS BITTER, BUT ITS FRUIT IS SWEET.|J.-J. ROUSSEAU
THE ONLY WAY TO HAVE A FRIEND IS TO BE ONE.|RALPH WALDO EMERSON
HITCH YOUR WAGON TO A STAR.|RALPH WALDO EMERSON
NOTHING GREAT WAS EVER ACHIEVED WITHOUT ENTHUSIASM.|RALPH WALDO EMERSON
THE REWARD OF A THING WELL DONE IS TO HAVE DONE IT.|RALPH WALDO EMERSON
THE EARTH LAUGHS IN FLOWERS.|RALPH WALDO EMERSON
ADOPT THE PACE OF NATURE. HER SECRET IS PATIENCE.|RALPH WALDO EMERSON
THE SKY IS THE DAILY BREAD OF THE EYES.|RALPH WALDO EMERSON
WELL DONE IS BETTER THAN WELL SAID.|BENJAMIN FRANKLIN
LOST TIME IS NEVER FOUND AGAIN.|BENJAMIN FRANKLIN
LITTLE STROKES FELL GREAT OAKS.|BENJAMIN FRANKLIN
THERE ARE NO GAINS WITHOUT PAINS.|BENJAMIN FRANKLIN
HE THAT CAN HAVE PATIENCE CAN HAVE WHAT HE WILL.|BENJAMIN FRANKLIN
ONE TODAY IS WORTH TWO TOMORROWS.|BENJAMIN FRANKLIN
DILIGENCE IS THE MOTHER OF GOOD LUCK.|BENJAMIN FRANKLIN
BREVITY IS THE SOUL OF WIT.|WILLIAM SHAKESPEARE
TO THINE OWN SELF BE TRUE.|WILLIAM SHAKESPEARE
ALL THAT GLITTERS IS NOT GOLD.|WILLIAM SHAKESPEARE
BETTER THREE HOURS TOO SOON THAN A MINUTE TOO LATE.|WILLIAM SHAKESPEARE
WE KNOW WHAT WE ARE, BUT KNOW NOT WHAT WE MAY BE.|WILLIAM SHAKESPEARE
LOVE ALL, TRUST A FEW, DO WRONG TO NONE.|WILLIAM SHAKESPEARE
HOW POOR ARE THEY THAT HAVE NOT PATIENCE!|WILLIAM SHAKESPEARE
NOTHING WILL COME OF NOTHING.|WILLIAM SHAKESPEARE
WHAT'S DONE CANNOT BE UNDONE.|WILLIAM SHAKESPEARE
THE COURSE OF TRUE LOVE NEVER DID RUN SMOOTH.|WILLIAM SHAKESPEARE
THERE IS NOTHING EITHER GOOD OR BAD, BUT THINKING MAKES IT SO.|WILLIAM SHAKESPEARE
BE NOT AFRAID OF GREATNESS.|WILLIAM SHAKESPEARE
THE WHEEL IS COME FULL CIRCLE.|WILLIAM SHAKESPEARE
THE UNEXAMINED LIFE IS NOT WORTH LIVING.|SOCRATES
WONDER IS THE BEGINNING OF WISDOM.|SOCRATES
THE BEGINNING IS THE MOST IMPORTANT PART OF THE WORK.|PLATO
ONE SWALLOW DOES NOT MAKE A SUMMER.|ARISTOTLE
THE ROOTS OF EDUCATION ARE BITTER, BUT THE FRUIT IS SWEET.|ARISTOTLE
A FRIEND TO ALL IS A FRIEND TO NONE.|ARISTOTLE
NO MAN EVER STEPS IN THE SAME RIVER TWICE.|HERACLITUS
CHARACTER IS DESTINY.|HERACLITUS
LIFE IS SHORT, ART IS LONG.|HIPPOCRATES
WHO SEEKS SHALL FIND.|SOPHOCLES
TIME IS THE WISEST COUNSELLOR OF ALL.|PERICLES
THE MIND IS NOT A VESSEL TO BE FILLED BUT A FIRE TO BE KINDLED.|PLUTARCH
SEIZE THE DAY.|HORACE
LOVE CONQUERS ALL.|VIRGIL
DRIPPING WATER HOLLOWS OUT A STONE.|OVID
WHILE THERE IS LIFE, THERE IS HOPE.|CICERO
PRACTICE IS THE BEST OF ALL INSTRUCTORS.|PUBLILIUS SYRUS
SLOW AND STEADY WINS THE RACE.|AESOP
NO ACT OF KINDNESS, NO MATTER HOW SMALL, IS EVER WASTED.|AESOP
UNITED WE STAND, DIVIDED WE FALL.|AESOP
NO GREAT THING IS CREATED SUDDENLY.|EPICTETUS
IT IS NOT WHAT HAPPENS TO YOU, BUT HOW YOU REACT TO IT THAT MATTERS.|EPICTETUS
WHILE WE ARE POSTPONING, LIFE SPEEDS BY.|SENECA
WE SUFFER MORE OFTEN IN IMAGINATION THAN IN REALITY.|SENECA
HE WHO IS BRAVE IS FREE.|SENECA
NOT HOW LONG, BUT HOW WELL YOU HAVE LIVED IS THE MAIN THING.|SENECA
WASTE NO MORE TIME ARGUING WHAT A GOOD MAN SHOULD BE. BE ONE.|MARCUS AURELIUS
THE SOUL BECOMES DYED WITH THE COLOUR OF ITS THOUGHTS.|MARCUS AURELIUS
THE JOURNEY OF A THOUSAND MILES BEGINS WITH A SINGLE STEP.|LAO TZU
NATURE DOES NOT HURRY, YET EVERYTHING IS ACCOMPLISHED.|LAO TZU
HE WHO KNOWS OTHERS IS WISE. HE WHO KNOWS HIMSELF IS ENLIGHTENED.|LAO TZU
IT DOES NOT MATTER HOW SLOWLY YOU GO AS LONG AS YOU DO NOT STOP.|CONFUCIUS
REAL KNOWLEDGE IS TO KNOW THE EXTENT OF ONE'S IGNORANCE.|CONFUCIUS
I THINK, THEREFORE I AM.|RENE DESCARTES
THE HEART HAS ITS REASONS WHICH REASON KNOWS NOT.|BLAISE PASCAL
THE BEST IS THE ENEMY OF THE GOOD.|VOLTAIRE
WE MUST CULTIVATE OUR GARDEN.|VOLTAIRE
KNOWLEDGE IS POWER.|FRANCIS BACON
A WISE MAN WILL MAKE MORE OPPORTUNITIES THAN HE FINDS.|FRANCIS BACON
IF I HAVE SEEN FURTHER IT IS BY STANDING ON THE SHOULDERS OF GIANTS.|ISAAC NEWTON
AND YET IT MOVES.|GALILEO GALILEI
ALL THINGS EXCELLENT ARE AS DIFFICULT AS THEY ARE RARE.|BARUCH SPINOZA
TO ERR IS HUMAN, TO FORGIVE DIVINE.|ALEXANDER POPE
A LITTLE LEARNING IS A DANGEROUS THING.|ALEXANDER POPE
HOPE SPRINGS ETERNAL IN THE HUMAN BREAST.|ALEXANDER POPE
NO MAN IS AN ISLAND.|JOHN DONNE
THEY ALSO SERVE WHO ONLY STAND AND WAIT.|JOHN MILTON
THE MIND IS ITS OWN PLACE.|JOHN MILTON
LIVING WELL IS THE BEST REVENGE.|GEORGE HERBERT
IT IS ALWAYS DARKEST JUST BEFORE THE DAY DAWNETH.|THOMAS FULLER
GOOD COMPANY IN A JOURNEY MAKES THE WAY SEEM SHORTER.|IZAAK WALTON
WHATEVER IS WORTH DOING AT ALL IS WORTH DOING WELL.|LORD CHESTERFIELD
GREAT WORKS ARE PERFORMED NOT BY STRENGTH BUT BY PERSEVERANCE.|SAMUEL JOHNSON
OUR GREATEST GLORY IS NOT IN NEVER FALLING, BUT IN RISING EVERY TIME WE FALL.|OLIVER GOLDSMITH
VARIETY'S THE VERY SPICE OF LIFE.|WILLIAM COWPER
THE BEST LAID SCHEMES OF MICE AND MEN GO OFT AWRY.|ROBERT BURNS
NO BIRD SOARS TOO HIGH IF HE SOARS WITH HIS OWN WINGS.|WILLIAM BLAKE
TO SEE A WORLD IN A GRAIN OF SAND.|WILLIAM BLAKE
THE CHILD IS FATHER OF THE MAN.|WILLIAM WORDSWORTH
A THING OF BEAUTY IS A JOY FOR EVER.|JOHN KEATS
BEAUTY IS TRUTH, TRUTH BEAUTY.|JOHN KEATS
HEARD MELODIES ARE SWEET, BUT THOSE UNHEARD ARE SWEETER.|JOHN KEATS
IF WINTER COMES, CAN SPRING BE FAR BEHIND?|PERCY B. SHELLEY
TRUTH IS ALWAYS STRANGE, STRANGER THAN FICTION.|LORD BYRON
THERE IS NO CHARM EQUAL TO TENDERNESS OF HEART.|JANE AUSTEN
NEVER PUT OFF TILL TOMORROW WHAT YOU CAN DO TODAY.|THOMAS JEFFERSON
THE HARDER THE CONFLICT, THE MORE GLORIOUS THE TRIUMPH.|THOMAS PAINE
KNOWING IS NOT ENOUGH, WE MUST APPLY. WILLING IS NOT ENOUGH, WE MUST DO.|J. W. VON GOETHE
THE PEN IS MIGHTIER THAN THE SWORD.|E. BULWER-LYTTON
'TIS BETTER TO HAVE LOVED AND LOST THAN NEVER TO HAVE LOVED AT ALL.|ALFRED TENNYSON
A MAN'S REACH SHOULD EXCEED HIS GRASP.|ROBERT BROWNING
HOPE IS THE THING WITH FEATHERS.|EMILY DICKINSON
FOREVER IS COMPOSED OF NOWS.|EMILY DICKINSON
I AM LARGE, I CONTAIN MULTITUDES.|WALT WHITMAN
INTO EACH LIFE SOME RAIN MUST FALL.|H. W. LONGFELLOW
THE QUESTION IS NOT WHAT YOU LOOK AT, BUT WHAT YOU SEE.|HENRY DAVID THOREAU
OUR LIFE IS FRITTERED AWAY BY DETAIL. SIMPLIFY, SIMPLIFY.|HENRY DAVID THOREAU
THINGS DO NOT CHANGE, WE CHANGE.|HENRY DAVID THOREAU
HEAVEN IS UNDER OUR FEET AS WELL AS OVER OUR HEADS.|HENRY DAVID THOREAU
NO ONE IS USELESS IN THIS WORLD WHO LIGHTENS THE BURDEN OF IT FOR ANYONE ELSE.|CHARLES DICKENS
A GOOD LAUGH IS SUNSHINE IN THE HOUSE.|W. M. THACKERAY
I AM NO BIRD, AND NO NET ENSNARES ME.|CHARLOTTE BRONTE
WHAT DO WE LIVE FOR, IF IT IS NOT TO MAKE LIFE LESS DIFFICULT FOR EACH OTHER?|GEORGE ELIOT
EVEN THE DARKEST NIGHT WILL END AND THE SUN WILL RISE.|VICTOR HUGO
ALL THAT WE SEE OR SEEM IS BUT A DREAM WITHIN A DREAM.|EDGAR ALLAN POE
IT IS BETTER TO FAIL IN ORIGINALITY THAN TO SUCCEED IN IMITATION.|HERMAN MELVILLE
TIME FLIES OVER US, BUT LEAVES ITS SHADOW BEHIND.|NATHANIEL HAWTHORNE
THE SECRET OF SUCCESS IS CONSTANCY TO PURPOSE.|BENJAMIN DISRAELI
THE BALLOT IS STRONGER THAN THE BULLET.|ABRAHAM LINCOLN
IF THERE IS NO STRUGGLE, THERE IS NO PROGRESS.|FREDERICK DOUGLASS
NEVER GIVE UP, FOR THAT IS JUST THE PLACE AND TIME THAT THE TIDE WILL TURN.|HARRIET B. STOWE
I AM NOT AFRAID OF STORMS, FOR I AM LEARNING HOW TO SAIL MY SHIP.|LOUISA MAY ALCOTT
IT'S NO USE GOING BACK TO YESTERDAY, BECAUSE I WAS A DIFFERENT PERSON THEN.|LEWIS CARROLL
TO TRAVEL HOPEFULLY IS A BETTER THING THAN TO ARRIVE.|R. L. STEVENSON
WHAT WE LEARN WITH PLEASURE WE NEVER FORGET.|ALFRED MERCIER
"""
QUOTES = [tuple(ln.split("|")) for ln in QUOTE_TEXT.split("\n") if ln]

def shuffled(n, seed):
    """A fixed order of 0..n-1, the same on every PC and every Python version: Fisher-Yates driven by a 64-bit LCG."""
    order, x = list(range(n)), seed
    for i in range(n - 1, 0, -1):
        x = (x * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        j = (x >> 33) % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order

ORDER = shuffled(len(QUOTES), 1899)

def daily(ordinal):
    """Index into QUOTES of the saying for a date given as its ordinal (datetime.date.toordinal)."""
    return ORDER[ordinal % len(ORDER)]

def layout(text):
    """(scale, lines): a very short saying is drawn large (three lines of nine letters), the others at normal size."""
    big = wrap_text(text, 9)
    if len(big) <= 3 and all(len(w) <= 9 for w in text.split()):
        return 2, big
    return 1, wrap_text(text, COLS)

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist    # nothing to save: the saying follows the date
        self.off = 0                                           # days ahead of today, counted round the whole list
        self.back_at = 0.0
        self.hint_until = clock() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        n = len(QUOTES)
        if key == "F9":
            self.off = (self.off + 1) % n
        elif key == "F10":
            self.off = (self.off - 1) % n
        elif key == "F11":
            self.off = 0
        self.back_at = self.clock() + BACK_S
        self.hint_until = self.clock() + 5
    def snapshot(self):
        now = self.clock()
        if self.off and now > self.back_at:
            self.off = 0                                       # back to today's saying after a while without a key
        n = len(QUOTES)
        text, author = QUOTES[daily(self.today().toordinal() + self.off)]
        sc, lines = layout(text)
        return dict(sc=sc, lines=lines, author=author, off=self.off if self.off <= n // 2 else self.off - n,
                    hint=now < self.hint_until)

ACCENT = SYS_TEAL
TYPE = (16, 14, 12, 11, 10, 9, 8, 7)                           # sizes to try for the saying, largest first

def wrap_px(text, width, size, weight=0.15):
    """Words wrapped into lines of at most `width` pixels, or None if a single word is wider than that."""
    lines, cur = [], ""
    for word in text.split():
        if smooth_width(word, size, weight) > width:
            return None
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, line pitch, lines): the largest of the sizes at which the wrapped text fits the width and the height."""
    for size in sizes:
        pitch = size + max(3, int(size * 0.34 + 0.5))
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch - (pitch - size) <= height:
            return size, pitch, lines
    return size, pitch, (lines or text.split())[:max(1, (height + pitch - size) // pitch)]

def when(off):
    """The bottom line while browsing: how far the saying shown is from today's."""
    if off in (1, -1):
        return "TOMORROW'S QUOTE" if off > 0 else "YESTERDAY'S QUOTE"
    return "IN %d DAYS" % off if off > 0 else "%d DAYS AGO" % -off

def render(s):
    cv = Canvas()
    foot = bool(s["hint"] or s["off"])                         # the bottom line is used only for key hints and browsing
    header(cv, "QUOTE", ACCENT if not s["off"] else LABEL2, "" if s["off"] else "TODAY", GRAY2)
    by = 66 if foot else 77                                    # the author moves down when the bottom line is free
    top, bottom = 14, by - 5
    size, pitch, lines = fit_block(" ".join(s["lines"]), R - L + 1, bottom - top, TYPE)
    y = top + (bottom - top - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        csmooth(cv, ln, y, size, LABEL, 0.15)
        y += pitch
    proverb = s["author"] == "PROVERB"
    csmooth(cv, s["author"], by, 7, LABEL2 if proverb else ACCENT, 0.16)
    if s["hint"]:
        nxt, back, today = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
        options = ("%s> %s< %s TODAY" % (nxt, back, today), "%s> %s< %s NOW" % (nxt, back, today),
                   "%s> %s TODAY" % (nxt, today))
        footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
    elif s["off"]:
        footer(cv, when(s["off"]), GRAY1)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def day_of(start_of_text, start=datetime.date(2026, 12, 2)):
    """The first date from `start` whose saying begins with the given words (for the sample screens and the checks)."""
    o = next(o for o in range(start.toordinal(), start.toordinal() + len(QUOTES))
             if QUOTES[daily(o)][0].startswith(start_of_text))
    return datetime.date.fromordinal(o)

def previews():
    c = FakeClock()
    a = App(lambda: day_of("NO BIRD SOARS"), c, persist=False)
    c.t += 60
    one = a.snapshot()
    b = App(lambda: day_of("SEIZE THE DAY"), c, persist=False)
    c.t += 60
    two = b.snapshot()
    d = day_of("WHAT DO WE LIVE FOR") - datetime.timedelta(days=1)
    e = App(lambda: d, c, persist=False)
    e.on_key("F9")
    three = e.snapshot()
    return [("1_today.png", one), ("2_short.png", two), ("3_long.png", three)]

def sim():
    D, ok = datetime.date, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    n = len(QUOTES)
    check("at least 140 sayings", n >= 140, True)
    check("two fields each", [q for q in QUOTES if len(q) != 2], [])
    check("no duplicates", len({q[0] for q in QUOTES}), n)
    check("only characters the screen can draw",
          [q[0][:20] for q in QUOTES if any(ch != " " and ch not in FONT for ch in q[0] + q[1])], [])
    check("at most 95 characters", [q[0][:20] for q in QUOTES if not 0 < len(q[0]) <= MAX_LEN], [])
    check("at most five lines of 19", [q[0][:20] for q in QUOTES if len(wrap_text(q[0], COLS)) > ROWS
                                       or any(len(ln) > COLS for ln in wrap_text(q[0], COLS))], [])
    check("the author fits one line", [q[1] for q in QUOTES if not 0 < len(q[1]) <= COLS], [])
    check("large layout only when it fits", [q[0][:20] for q in QUOTES if layout(q[0])[0] == 2
                                             and (len(layout(q[0])[1]) > 3 or any(len(ln) > 9 for ln in layout(q[0])[1]))], [])
    check("short and long layouts", (layout("SEIZE THE DAY."), layout("KNOWLEDGE IS POWER.")[0], layout(QUOTES[0][0])[0]),
          ((2, ["SEIZE THE", "DAY."]), 2, 1))
    check("the fixed order is a permutation", sorted(ORDER), list(range(n)))
    check("the order is the same everywhere", shuffled(10, 1899), [7, 9, 6, 3, 1, 8, 2, 4, 0, 5])
    day = [D(2026, 12, 2)]
    c = FakeClock(); a = App(lambda: day[0], c, persist=False)
    first = a.snapshot()
    want = QUOTES[daily(D(2026, 12, 2).toordinal())]
    check("stable within a day", a.snapshot(), first)
    check("the daily saying", (" ".join(first["lines"]), first["author"]), want)
    check("starts with the key hint, on today's saying", (first["hint"], first["off"]), (True, 0))
    c.t += 9
    check("the hint goes away", a.snapshot()["hint"], False)
    day[0] = D(2026, 12, 3)
    second = a.snapshot()
    check("changes with the date", second["lines"] != first["lines"], True)
    check("a full cycle shows every saying once", len({daily(o) for o in range(730000, 730000 + n)}), n)
    check("and then repeats", daily(730000 + n), daily(730000))
    a.on_key("F10")
    s = a.snapshot()
    check("F10 is yesterday's saying", (s["lines"], s["off"], s["hint"]), (first["lines"], -1, True))
    a.on_key("F9"); a.on_key("F9")
    check("F9 goes forward", (a.snapshot()["off"], a.snapshot()["author"]), (1, QUOTES[daily(day[0].toordinal() + 1)][1]))
    a.on_key("F11")
    check("F11 returns to today", (a.snapshot()["off"], a.snapshot()["lines"]), (0, second["lines"]))
    for _ in range(n):
        a.on_key("F9")
    check("browsing forward wraps round the list", (a.off, a.snapshot()["lines"]), (0, second["lines"]))
    a.on_key("F10")
    check("browsing backward wraps too", (a.off, a.snapshot()["off"]), (n - 1, -1))
    c.t += BACK_S - 1
    check("still browsing", a.snapshot()["off"], -1)
    c.t += 2
    check("returns to today by itself", a.snapshot()["off"], 0)
    check("bottom line", [when(x) for x in (1, -1, 5, -30)],
          ["TOMORROW'S QUOTE", "YESTERDAY'S QUOTE", "IN 5 DAYS", "30 DAYS AGO"])
    for q in QUOTES:                                           # every entry draws inside the safe area, above the bottom line
        sc, lines = layout(q[0])
        cv = render(dict(sc=sc, lines=lines, author=q[1], off=3, hint=False))
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]) or (74 <= y < 77 and any(row)):
                check("inside the safe area and clear of the bottom line: " + q[0][:20], False, True)
                break
    for _, sn in previews() + [("", s), ("", first)]:
        render(sn)
    print("quotes sim:", "ok" if ok else "FAILED")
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
