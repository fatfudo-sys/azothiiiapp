"""ROG AZOTH II earthquakes -- the latest strong earthquakes around the world.

The most recent earthquake of the past day in large print: magnitude, how long ago, depth and the place.
F9 and F10 walk through the list (the page goes back to the latest after two minutes); F11 sets the smallest
magnitude shown: 4.5, 5 or 6. Inside the carousel the page comes to the front for a minute when a new earthquake
of magnitude 6 or more is reported.
Keys (only these are swallowed, normal typing is untouched):
  F9 older   F10 newer   F11 magnitude 4.5+ / 5+ / 6+   F12 quit
Data: U.S. Geological Survey, "M4.5+ earthquakes, past day" feed (earthquake.usgs.gov, public domain),
read every 5 minutes. Reports arrive some minutes after an earthquake and magnitudes may be revised.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request, zlib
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
APP = "earthquakes"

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

# ---------------------------------------------------------------- network
def http_json(url, timeout=15, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

class Poller:
    """Calls fetch() on a background thread every `every` seconds (sooner after poke()) and keeps the last good result.
    A failure keeps the old data and records the error; after errors the next try comes sooner, but never in a tight loop."""
    def __init__(self, fetch, every, retry=60):
        self.fetch, self.every, self.retry = fetch, every, retry
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.at, self.err, self.ver = None, 0.0, "", 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def poke(self):
        self.wake.set()
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            try:
                d = self.fetch()
                with self.lock:
                    self.data, self.at, self.err = d, time.time(), ""; self.ver += 1
                fails = 0
            except Exception as e:
                fails += 1
                with self.lock:
                    self.err = type(e).__name__; self.ver += 1
            self.wake.wait(self.every if not fails else min(self.every, self.retry * fails))
    def get(self):
        with self.lock:
            return self.data, self.at, self.err, self.ver

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+M": "F11"}    # M: smallest magnitude
REPEAT = ()
URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"
POLL_S = 300
MAGS = (4.5, 5.0, 6.0)                         # the choices of F11
BIG, ALERT_S, NEWS_S = 6.0, 60, 6 * 3600       # what interrupts, for how long, and how fresh it must be
BROWSE_S = 120                                 # seconds until a page left on an older entry shows the latest again

def clean(s):
    """Text in the letters this screen can draw: accents folded away, curly quotes straightened, upper case."""
    s = unicodedata.normalize("NFKD", str(s or "").replace("\u2019", "'").replace("\u2018", "'"))
    s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.,/")).upper()
    return " ".join(s.split())

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

def parse(j):
    """USGS GeoJSON -> [dict(id, mag, place, t, depth)], newest first. Entries without a magnitude or a time,
    and things that are not earthquakes (blasts, collapses), are left out."""
    out = []
    for f in j.get("features") or []:
        if not isinstance(f, dict):
            continue
        p = f.get("properties") if isinstance(f.get("properties"), dict) else {}
        g = f.get("geometry") if isinstance(f.get("geometry"), dict) else {}
        xyz = g.get("coordinates") if isinstance(g.get("coordinates"), list) else []
        if not _real(p.get("mag")) or not _real(p.get("time")) or p.get("type", "earthquake") != "earthquake":
            continue
        depth = xyz[2] if len(xyz) > 2 and _real(xyz[2]) else None
        out.append(dict(id=str(f.get("id") or p.get("code") or p["time"]), mag=round(float(p["mag"]), 1),
                        place=clean(p.get("place")) or "PLACE UNKNOWN", t=int(p["time"] // 1000),
                        depth=None if depth is None else int(round(max(0.0, depth)))))
    out.sort(key=lambda q: -q["t"])
    return out

def split_place(place):
    """("156 KM S OF", "SEVERO-KURIL'SK, RUSSIA") -- the distance part apart from the name; ("", place) without one."""
    m = re.match(r"^(\d+ ?KM [NSEW]{1,3} OF) (.+)$", place)
    return (m.group(1), m.group(2)) if m else ("", place)

def ago(secs):
    m = max(0, int(secs)) // 60
    if m < 1: return "JUST NOW"
    if m < 60: return "%d MIN AGO" % m
    if m < 1440: return "%dH %02dM AGO" % (m // 60, m % 60)
    return "%dD AGO" % (m // 1440)

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"minmag": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["minmag"] < len(MAGS): self.s["minmag"] = 0
        self.poller = Poller(lambda: parse(http_json(URL)), POLL_S)
        self.sel, self.browse_until = None, 0.0           # id of the entry being looked at; None = the latest
        self.seen, self.ver, self.alert_until = None, -1, 0.0
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def shown(self, quakes):
        return [q for q in quakes or [] if q["mag"] >= MAGS[self.s["minmag"]]]
    def pos(self, rows):
        return next((i for i, q in enumerate(rows) if q["id"] == self.sel), 0)
    def on_key(self, key, quakes=None):
        if quakes is None:
            quakes = self.poller.get()[0]
        rows, now = self.shown(quakes), self.mono()
        if key in ("F9", "F10") and rows:
            i = (self.pos(rows) + (1 if key == "F9" else -1)) % len(rows)
            self.sel = rows[i]["id"]
        elif key == "F11":
            self.s["minmag"] = (self.s["minmag"] + 1) % len(MAGS)
            self.sel = None
            if self.persist:
                save_settings(self.s)
        self.alert_until = 0.0                 # any key answers the alert
        self.browse_until, self.hint_until = now + BROWSE_S, now + 5
    def notice(self, quakes, now, mono):
        """Remember what has been reported; a strong, recent earthquake that was not there before starts the alert.
        The first answer only fills the memory: what is already known when the page starts is not news."""
        ids = set(q["id"] for q in quakes)
        if self.seen is not None:
            fresh = [q for q in quakes if q["id"] not in self.seen and q["mag"] >= BIG and now - q["t"] <= NEWS_S]
            if fresh:
                self.alert_until, self.sel, self.browse_until = mono + ALERT_S, fresh[0]["id"], mono + ALERT_S
        self.seen = ids if self.seen is None or len(self.seen) > 2000 else self.seen | ids
    def view(self, quakes, at, err, now, mono=0.0, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(minmag=self.s["minmag"], hint=mono < self.hint_until, alert=False)
        if quakes is None:
            return dict(base, wait=True, err=err)
        if ver != self.ver:
            self.ver = ver
            self.notice(quakes, now, mono)
        if self.sel is not None and mono >= self.browse_until:
            self.sel = None
        rows = self.shown(quakes)
        old = int((now - at) // 60) if now - at > 3 * POLL_S else 0
        if not rows:
            return dict(base, wait=False, err=err, n=0, old=old)
        i = self.pos(rows)
        q = rows[i]
        near, place = split_place(q["place"])
        return dict(base, wait=False, err=err, n=len(rows), i=i, mag=int(round(q["mag"] * 10)), near=near, place=place,
                    ago=ago(now - q["t"]), depth=q["depth"], old=old, alert=mono < self.alert_until and q["mag"] >= BIG)
    def snapshot(self):
        quakes, at, err, ver = self.poller.get()
        return self.view(quakes, at, err, self.now(), self.mono(), ver)

def attention(s):
    """Inside the carousel: come to the front for a minute when a new earthquake of magnitude 6+ is reported."""
    return bool(s.get("alert"))

ACCENT = SYS_ORANGE

def mag_colour(tenths):
    return SYS_YELLOW if tenths < 50 else SYS_ORANGE if tenths < 60 else SYS_RED if tenths < 70 else SYS_PURPLE

def mag_label(i):
    return "M%g+" % MAGS[i]

def place_lines(place, width, weight=0.16):
    """(size, lines): the place in one line as large as it fits, else in two lines, the second cut if it must be."""
    for size in (11, 10, 9):
        if smooth_width(place, size, weight) <= width:
            return size, [place]
    for marks in (" ", " -"):                  # break at spaces; only if that fails, after a hyphen too
        for size in (9, 8, 7):
            text, lines = place, [""]
            for ch in marks:
                text = text.replace(ch, ch + "\n")
            for w in text.split("\n"):
                if smooth_width((lines[-1] + w).rstrip(), size, weight) <= width or not lines[-1]:
                    lines[-1] += w
                else:
                    lines.append(w)
            lines = [ln.rstrip() for ln in lines]
            if len(lines) <= 2 and all(smooth_width(ln, size, weight) <= width for ln in lines):
                return size, lines
    lines = lines[:2]
    for k in range(len(lines)):
        while lines[k] and smooth_width(lines[k], 7, weight) > width:
            lines[k] = lines[k][:-1].rstrip()
    return 7, lines

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "EARTHQUAKES", 10, 12, ACCENT, 0.17)
        csmooth(cv, "PAST 24 HOURS", 30, 8, LABEL, 0.15)
        if s["err"]:
            csmooth(cv, "OFFLINE", 48, 8, SYS_ORANGE, 0.17)
            csmooth(cv, s["err"].upper()[:20], 60, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 50, 8, LABEL2)
        footer(cv, "USGS.GOV", GRAY2)
        return cv
    if s["n"] == 0:
        header(cv, "QUAKES", ACCENT, mag_label(s["minmag"]))
        csmooth(cv, "NONE", 22, 16, LABEL, 0.17)
        csmooth(cv, "OF %s IN 24 HOURS" % mag_label(s["minmag"]), 46, 8, LABEL2)
        if s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + " MAGNITUDE")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        return cv
    mag = "%d.%d" % divmod(s["mag"], 10)
    alert = s["alert"]
    ink, soft, colour = (BLACK, BLACK, BLACK) if alert else (LABEL, LABEL2, mag_colour(s["mag"]))
    if alert:                                  # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        draw_smooth(cv, "NEW EARTHQUAKE", L + 2, 3, 8, BLACK, 0.18)
    else:
        header(cv, "QUAKES", ACCENT, "%d/%d  %s" % (s["i"] + 1, s["n"], mag_label(s["minmag"])))
    draw_smooth(cv, mag, L + (2 if alert else 0), 15, 22, colour, 0.17)
    x = L + smooth_width(mag, 22, 0.17) + 9
    draw_smooth(cv, s["ago"], x, 15, fit_size(s["ago"], R - x - 1, (9, 8, 7), 0.16), ink, 0.16)
    deep = "NO DEPTH" if s["depth"] is None else "%d KM DEEP" % s["depth"]
    draw_smooth(cv, deep, x, 29, 7, soft, 0.15)
    size, lines = place_lines(s["place"], R - L - (3 if alert else 0))
    two = len(lines) > 1
    y = 41 if s["near"] or two else 46
    if s["near"]:
        draw_smooth(cv, s["near"], L + (2 if alert else 0), y, 7, soft, 0.15)
        y += 10 if two else 11
    for ln in lines:
        draw_smooth(cv, ln, L + (2 if alert else 0), y, size, ink, 0.16)
        y += size + 3
    if alert:
        return cv
    if s["hint"]:
        older, newer = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
        walk = older + "/" + newer[4:] + " LIST" if older[:4] == newer[:4] == "INS+" else older + " OLDER"
        footer(cv, "%s  %s MAG" % (walk, ins_label("F11", INS_KEYS)))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    else:
        footer(cv, "USGS  PAST 24 HOURS", GRAY2)
    return cv

def feature(qid, mag, place, t, depth=10.0, kind="earthquake"):
    """One entry in the shape of the USGS feed (only the fields that matter here)."""
    return {"type": "Feature", "id": qid, "properties": {"mag": mag, "place": place, "time": t * 1000, "type": kind},
            "geometry": {"type": "Point", "coordinates": [0.0, 0.0, depth]}}

T0 = 1796192135                                # when the sample below was generated (2026-12-02 06:15 UTC)
# the first entries of one real answer, trimmed to the fields that are read
SAMPLE = {"type": "FeatureCollection", "metadata": {"generated": T0 * 1000, "count": 6}, "features": [
    {"type": "Feature", "id": "aka2026xvdqji", "geometry": {"type": "Point", "coordinates": [-150.122, 61.414, 38.1]},
     "properties": {"mag": 4.8, "place": "9 km NW of Point MacKenzie, Alaska", "time": 1796188155116, "tsunami": 1,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000uez8", "geometry": {"type": "Point", "coordinates": [156.032, 49.2675, 40.353]},
     "properties": {"mag": 4.8, "place": "156 km S of Severo-Kuril\u2019sk, Russia", "time": 1796184647885,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueyv", "geometry": {"type": "Point", "coordinates": [161.5842, -10.2983, 71.25]},
     "properties": {"mag": 4.6, "place": "40 km WNW of Kirakira, Solomon Islands", "time": 1796181527226,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueys", "geometry": {"type": "Point", "coordinates": [149.7926, 45.357, 79.83]},
     "properties": {"mag": 4.6, "place": "150 km E of Kuril\u2019sk, Russia", "time": 1796180311877,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "aka2026xuzgkh", "geometry": {"type": "Point", "coordinates": [-152.47, 59.243, 69.7]},
     "properties": {"mag": 5.2, "place": "33 km WSW of Nanwalek, Alaska", "time": 1796180245806, "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueye", "geometry": {"type": "Point", "coordinates": [176.7419, 51.4991, 35]},
     "properties": {"mag": 4.5, "place": "285 km ESE of Attu Station, Alaska", "time": 1796177729307,
                    "type": "earthquake"}}]}
STRONG = feature("us7000zzzz", 6.4, "58 km SSE of Hualien City, Taiwan", T0 - 240, 22.4)

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(**kw):
    f = FakeTime()
    a = App(persist=False, now=f.now, mono=f.mono)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def previews():
    rows = parse(SAMPLE)
    a, f = _app()
    one = a.view(rows, T0, "", f.now(), f.mono(), 1)
    b, f = _app(minmag=1)
    two = b.view(rows, T0, "", f.now() + 3600, f.mono(), 1)
    c, f = _app()
    c.view(rows, T0, "", f.now(), f.mono(), 1)
    f.go(300)
    three = c.view(parse(dict(SAMPLE, features=[STRONG] + SAMPLE["features"])), f.now(), "", f.now(), f.mono(), 2)
    return [("1_latest.png", one), ("2_m5_old.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rows = parse(SAMPLE)
    check("a real answer", (len(rows), rows[0], rows[1]["place"]),
          (6, dict(id="aka2026xvdqji", mag=4.8, place="9 KM NW OF POINT MACKENZIE, ALASKA", t=1796188155, depth=38),
           "156 KM S OF SEVERO-KURIL'SK, RUSSIA"))
    check("newest first", [q["id"] for q in rows] == [f["id"] for f in SAMPLE["features"]], True)
    odd = parse({"features": [feature("a", None, "x", T0), feature("b", 5.04, "Região de Coquimbo, Chile", T0, None),
                              feature("c", 4.9, "x", T0, kind="explosion"), "junk", {"properties": None},
                              {"id": 7, "properties": {"mag": 6, "time": (T0 + 5) * 1000.0, "place": None}},
                              feature("d", 5.5, "x", T0 - 9, -1.2)]})
    check("odd entries", odd, [dict(id="7", mag=6.0, place="PLACE UNKNOWN", t=T0 + 5, depth=None),
                               dict(id="b", mag=5.0, place="REGIAO DE COQUIMBO, CHILE", t=T0, depth=None),
                               dict(id="d", mag=5.5, place="X", t=T0 - 9, depth=0)])
    check("an empty feed is an empty list", (parse({}), parse({"features": None})), ([], []))
    check("place and distance", [split_place(p) for p in ("156 KM S OF SEVERO-KURIL'SK, RUSSIA", "SOUTH OF THE FIJI ISLANDS",
                                                           "9 KM NW OF POINT MACKENZIE, ALASKA", "MID-INDIAN RIDGE")],
          [("156 KM S OF", "SEVERO-KURIL'SK, RUSSIA"), ("", "SOUTH OF THE FIJI ISLANDS"),
           ("9 KM NW OF", "POINT MACKENZIE, ALASKA"), ("", "MID-INDIAN RIDGE")])
    check("time ago", [ago(x) for x in (-5, 59, 60, 3599, 3600, 7500, 86399, 90000)],
          ["JUST NOW", "JUST NOW", "1 MIN AGO", "59 MIN AGO", "1H 00M AGO", "2H 05M AGO", "23H 59M AGO", "1D AGO"])
    names = ("ALASKA", "SOUTH SANDWICH ISLANDS REGION", "SEVERO-KURIL'SK, RUSSIA", "PETROPAVLOVSK-KAMCHATSKY, RUSSIA",
             "CENTRAL MID-ATLANTIC RIDGE " * 3)
    check("long places take two lines and stay inside",
          [all(smooth_width(ln, sz, 0.16) <= 114 for ln in lines) and len(lines) <= 2
           for sz, lines in (place_lines(p, 114) for p in names)], [True] * 5)
    check("short ones one line, large", (place_lines("ALASKA", 114), place_lines(names[1], 114)[1]),
          ((11, ["ALASKA"]), ["SOUTH SANDWICH", "ISLANDS REGION"]))
    check("a long name breaks at its hyphen", place_lines(names[3], 114)[1], ["PETROPAVLOVSK-", "KAMCHATSKY, RUSSIA"])
    check("but not when spaces are enough", place_lines("CENTRAL MID-ATLANTIC RIDGE", 114)[1],
          ["CENTRAL", "MID-ATLANTIC RIDGE"])
    a, f = _app()
    w = a.view(None, 0.0, "URLError", f.now(), f.mono())
    check("nothing fetched yet", (w["wait"], w["err"], attention(w)), (True, "URLError", False))
    def snap(r=rows, ver=1):
        return a.view(r, T0, "", f.now(), f.mono(), ver)
    v = snap()
    check("the latest first", (v["i"], v["n"], v["mag"], v["near"], v["place"], v["ago"], v["depth"], v["alert"]),
          (0, 6, 48, "9 KM NW OF", "POINT MACKENZIE, ALASKA", "1H 06M AGO", 38, False))
    a.on_key("F9", rows); a.on_key("F9", rows)
    check("F9 goes to older ones", (snap()["i"], snap()["place"]), (2, "KIRAKIRA, SOLOMON ISLANDS"))
    a.on_key("F10", rows)
    check("F10 back", snap()["i"], 1)
    more = parse(dict(SAMPLE, features=[feature("new1", 5.1, "Tonga", T0 + 60)] + SAMPLE["features"]))
    v = snap(more, 2)
    check("a new entry does not move the one being read", (v["i"], v["n"], v["place"], v["alert"]),
          (2, 7, "SEVERO-KURIL'SK, RUSSIA", False))
    f.go(BROWSE_S)
    check("left alone, the latest comes back", (snap(more, 2)["i"], snap(more, 2)["place"]), (0, "TONGA"))
    a.on_key("F10", more)
    check("F10 from the latest wraps to the oldest", snap(more, 2)["i"], 6)
    a.on_key("F11", more)
    v = snap(more, 2)
    check("F11: magnitude 5 and up", (a.s["minmag"], v["n"], v["i"], v["mag"]), (1, 2, 0, 51))
    a.on_key("F11", more)
    v = snap(more, 2)
    check("magnitude 6 and up: none today", (v["n"], attention(v)), (0, False))
    a.on_key("F9", more)
    check("browsing an empty list is harmless", snap(more, 2)["n"], 0)
    a.on_key("F11", more)
    check("and round to 4.5", (a.s["minmag"], snap(more, 2)["n"]), (0, 7))
    # attention: only for a strong earthquake that appears after the first load
    b, f = _app()
    first = parse(dict(SAMPLE, features=[STRONG] + SAMPLE["features"]))
    v = b.view(first, T0, "", f.now(), f.mono(), 1)
    check("already known at the first load: no alert", (v["mag"], attention(v)), (64, False))
    a, f = _app()
    snap()
    f.go(POLL_S)
    v = snap(more, 2)
    check("a new 5.1 is no reason", (v["place"], attention(v)), ("TONGA", False))
    f.go(POLL_S)
    big = parse(dict(SAMPLE, features=[feature("big", 6.0, "12 km E of Somewhere", int(f.now()) - 400, 9.6)]
                     + SAMPLE["features"]))
    v = snap(big, 3)
    check("a new 6.0: attention, and it is the one shown", (v["mag"], v["near"], v["ago"], v["depth"], attention(v)),
          (60, "12 KM E OF", "6 MIN AGO", 10, True))
    f.go(ALERT_S - 1); check("for a minute", attention(snap(big, 3)), True)
    f.go(1); check("then no longer", attention(snap(big, 3)), False)
    f.go(POLL_S); check("not again for the same one", attention(snap(big, 4)), False)
    late = parse(dict(SAMPLE, features=[feature("late", 7.1, "Old news", int(f.now()) - NEWS_S - 60)]))
    check("a strong one reported many hours late does not interrupt", attention(snap(late, 5)), False)
    f.go(POLL_S)
    two = parse({"features": [feature("x1", 6.2, "A", int(f.now()) - 100), feature("x2", 4.6, "B", int(f.now()) - 50)]})
    v = snap(two, 6)
    check("the strong one is shown, not the newer small one", (v["mag"], v["i"], attention(v)), (62, 1, True))
    a.on_key("F9", two)
    check("a key answers the alert", attention(snap(two, 6)), False)
    old = a.view(rows, T0, "TimeoutError", T0 + 4 * POLL_S, f.mono(), 6)
    check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(rows, T0, "", T0 + POLL_S, f.mono(), 6)["old"]),
          (20, "UPDATED 20M AGO", 0))
    check("labels", ([mag_label(i) for i in range(3)], [mag_colour(m) for m in (45, 50, 60, 70)]),
          (["M4.5+", "M5+", "M6+"], [SYS_YELLOW, SYS_ORANGE, SYS_RED, SYS_PURPLE]))
    shots = [x[1] for x in previews()] + [w, v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           dict(v, alert=True), dict(old, n=0), dict(old, n=0, hint=True)]
    for q in odd + parse({"features": [feature("l", 8.9, "1234 km WSW of " + "Central Mid-Atlantic Ridge " * 2, T0)]}):
        c, f = _app()
        shots.append(c.view([q], T0, "", T0 + 99999, 0.0, 1))
        shots.append(dict(shots[-1], alert=True))
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("earthquakes sim:", "ok" if ok else "FAILED")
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
