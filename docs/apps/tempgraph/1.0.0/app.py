"""ROG AZOTH II temperature graph -- the next 24 hours as one curve.

A smooth curve from two hours ago to 22 hours ahead, with the highest and lowest value written at their points,
a marker at now, the night hours shaded and the value right now in figures.
F9 changes what is drawn: temperature, feels-like temperature or the chance of rain.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F9 temperature / feels like / chance of rain   F10 Celsius / Fahrenheit
  F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 15 minutes.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
import zlib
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
APP = "tempgraph"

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
REPEAT = ()
INS_KEYS = {"INS+2": "F10", "INS+RIGHT": "F11"}          # used when it runs on its own
POLL_S, GEO_MAX_AGE = 900, 7 * 86400
BACK, POINTS = 2, 25                           # hours shown before the current one; points on the curve (24 hours)
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&timeformat=unixtime"
       "&hourly=temperature_2m,apparent_temperature,precipitation_probability,is_day&past_hours=2&forecast_hours=24")
MODES = (("TEMP", "NEXT 24H", SYS_ORANGE), ("FEELS", "NEXT 24H", SYS_PINK), ("RAIN %", "NEXT 24H", SYS_CYAN))
CHART_W = 115

def ascii_name(s, fallback="LOCAL"):
    """A place name in the letters this screen can draw: accents folded away, upper case."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).strip().upper()
    return s or fallback

def locate():
    """(name, lat, lon) of this PC's internet address, city level."""
    try:
        j = http_json("https://ipwho.is/?fields=success,city,country_code,latitude,longitude")
        if j.get("success") and j.get("latitude") is not None:
            return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])
    except Exception:
        pass
    j = http_json("https://get.geojs.io/v1/ip/geo.json")
    return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])

def stamp(v, off):
    """Seconds since 1970 of an Open-Meteo time: already a number, or local ISO text with the zone's offset."""
    if isinstance(v, (int, float)):
        return int(v)
    return calendar.timegm(time.strptime(str(v)[:16], "%Y-%m-%dT%H:%M")) - off

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

def parse(j):
    """Open-Meteo JSON -> dict(off, hours=[(time, temp C, feels C, rain chance %, is day)]) in time order.
    An hour without a temperature is left out; a missing feels-like is the temperature, a missing chance is 0."""
    off = j.get("utc_offset_seconds")
    off = int(off) if _real(off) else 0
    h = j.get("hourly") if isinstance(j.get("hourly"), dict) else {}
    times, temps = h.get("time") or [], h.get("temperature_2m") or []
    def col(key, i):
        c = h.get(key) or []
        return c[i] if i < len(c) and _real(c[i]) else None
    hours = []
    for i, (t, v) in enumerate(zip(times, temps)):
        if not _real(v):
            continue
        try:
            ts = stamp(t, off)
        except (ValueError, TypeError, OverflowError):
            continue
        feel, pop, day = col("apparent_temperature", i), col("precipitation_probability", i), col("is_day", i)
        hours.append((ts, float(v), float(v if feel is None else feel), max(0.0, min(100.0, float(pop or 0))),
                      1 if day is None else int(bool(day))))
    if len(hours) < 2:
        raise ValueError("no hourly temperatures in the answer")
    return dict(off=off, hours=sorted(hours))

def conv(c, unit):
    return int(round(c * 9 / 5 + 32)) if unit == "F" else int(round(c))

def window(hours, now):
    """The hours to draw: from BACK hours before the one that contains `now`, POINTS of them."""
    i = next((k for k, h in enumerate(hours) if h[0] + 3600 > now), len(hours))
    return hours[max(0, i - BACK):max(0, i - BACK) + POINTS]

def graph(d, now, mode, unit):
    """Everything the chart needs at a moment, or None when fewer than six hours of the forecast are left."""
    win = window(d["hours"], now)
    if len(win) < 6 or win[-1][0] < now:
        return None
    vals = [int(round(h[3])) if mode == 2 else conv(h[1 + mode], unit) for h in win]
    t0, span = win[0][0], float(win[-1][0] - win[0][0])
    xs = [int(round((h[0] - t0) / span * (CHART_W - 1))) for h in win]
    f = max(0.0, min(1.0, (now - t0) / span))
    k = max(0, max(i for i, h in enumerate(win) if h[0] <= now) if win[0][0] <= now else 0)
    k = min(k, len(win) - 2)
    part = max(0.0, min(1.0, (now - win[k][0]) / float(win[k + 1][0] - win[k][0])))
    raw = [h[3] if mode == 2 else h[1 + mode] for h in win]
    cur = raw[k] + (raw[k + 1] - raw[k]) * part
    if mode != 2 and unit == "F":
        raw = [c * 9 / 5 + 32 for c in raw]
    ticks = []
    for x, h in zip(xs, win):                  # a label every six hours of local time
        hh = (h[0] + d["off"]) // 3600 % 24
        if hh % 6 == 0 and (h[0] + d["off"]) % 3600 == 0:
            ticks.append((x, "%02d" % hh))
    plot = [int(round(v * 10)) for v in raw]
    return dict(vals=vals, plot=plot, xs=xs, night=[1 - h[4] for h in win], nowx=int(round(f * (CHART_W - 1))),
                cur=int(round(cur)) if mode == 2 else conv(cur, unit), hi=plot.index(max(plot)),
                lo=plot.index(min(plot)), ticks=ticks)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"unit": "C", "loc": "AUTO", "mode": 0, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
        if self.s["mode"] not in (0, 1, 2): self.s["mode"] = 0
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _fetch(self):
        loc = self.s["loc"]
        if loc == "AUTO":
            if not self.s["geo_name"] or time.time() - self.s["geo_ts"] > GEO_MAX_AGE:
                try:
                    name, lat, lon = locate()
                    self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=time.time()); self._save()
                except Exception:
                    if not self.s["geo_name"]:
                        raise                  # never located: nothing to show yet
            name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        else:
            name, lat, lon = next(c for c in CITIES if c[0] == loc)
        return dict(parse(http_json(URL % (lat, lon))), name=name, loc=loc)
    def on_key(self, key):
        if key == "F9":
            self.s["mode"] = (self.s["mode"] + 1) % len(MODES)
        elif key == "F10":
            self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.poller.poke()
        self.hint_until = self.mono() + 5
        self._save()
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u, mode = self.s["unit"], self.s["mode"]
        base = dict(unit=u, mode=mode, hint=mono < self.hint_until)
        if not data or data.get("loc") != self.s["loc"]:
            return dict(base, wait=self.s["loc"], err=err)
        g = graph(data, now - now % 300, mode, u)          # the picture moves every five minutes, not every second
        if g is None:                                      # the forecast we hold has run out: as good as none
            return dict(base, wait=self.s["loc"], err=err or "FORECAST TOO OLD")
        return dict(base, wait="", err=err, name=data["name"], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0, **g)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

NIGHT = (20, 22, 40)
TOP, BOT = 37, 56                              # the curve lives between these lines; the labels just outside

def short(name, room, size=8, weight=0.14):
    """The name cut to fit `room` pixels."""
    while name and smooth_width(name, size, weight) > room:
        name = name[:-1].rstrip()
    return name

def smooth_path(pts, steps=4):
    """A Catmull-Rom curve through the points, as a list of points for polyline."""
    if len(pts) < 3:
        return list(pts)
    out = []
    ext = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(steps):
            t = k / float(steps)
            out.append(tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t
                                    + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(p0, p1, p2, p3)))
    return out + [pts[-1]]

def render(s):
    cv = Canvas()
    title, words, accent = MODES[s["mode"]]
    if s["wait"]:
        csmooth(cv, "NEXT 24 HOURS", 10, 11, accent, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        if s["err"]:
            csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
            csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 52, 8, LABEL2)
        footer(cv, ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    unit = "%" if s["mode"] == 2 else "\u00b0"
    right = ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else short(s["name"], R - L - smooth_width(title, 8, 0.17) - 6)
    header(cv, title, accent, right,
           GRAY1 if s["hint"] else LABEL2)
    draw_smooth(cv, "NOW", L, 15, 7, LABEL2, 0.15)
    now_text = "%d%s" % (s["cur"], unit)
    draw_smooth(cv, now_text, L + 22, 13, 11, LABEL, 0.17)
    end = L + 22 + smooth_width(now_text, 11, 0.17)
    if s["mode"] != 2:
        draw_smooth(cv, s["unit"], end + 2, 13, 7, LABEL2, 0.16)
        end += 2 + smooth_width(s["unit"], 7, 0.16)
    if end + 8 + smooth_width(words, 7, 0.15) <= R:      # what the curve is, in full, when there is room
        rsmooth(cv, words, R, 15, 7, GRAY2, 0.15)
    vals, xs = s["vals"], s["xs"]
    lo, hi = (0, 100) if s["mode"] == 2 else (min(s["plot"]) / 10.0, max(s["plot"]) / 10.0)
    if hi - lo < 4:                            # an even day: do not blow one degree up to the full height
        mid = (hi + lo) / 2.0
        lo, hi = mid - 2, mid + 2
    def yy(v):
        return BOT - (v - lo) * (BOT - TOP) / float(hi - lo)
    for i, dark in enumerate(s["night"]):      # night hours as a faint band behind the curve
        if dark:
            a = L + (xs[i] + xs[i - 1] + 1) // 2 if i else L
            b = L + (xs[i] + xs[i + 1] + 1) // 2 if i + 1 < len(xs) else L + CHART_W
            cv.rect(a, 26, b - a, 41, NIGHT)
    for yv in range(26, 67, 2):
        cv.pset(L + s["nowx"], yv, GRAY1)
    pts = [(L + x + 0.5, max(TOP - 0.5, min(BOT + 0.5, yy(v / 10.0)))) for x, v in zip(xs, s["plot"])]
    path = [(x, max(TOP - 1.0, min(BOT + 1.0, y))) for x, y in smooth_path(pts)]
    cv.polyline(path, 1.6, accent)
    near = min(path, key=lambda p: abs(p[0] - (L + s["nowx"] + 0.5)))
    cv.dot(L + s["nowx"] + 0.5, near[1], 3.2, BLACK)
    cv.dot(L + s["nowx"] + 0.5, near[1], 2.2, LABEL)
    marks = [(s["hi"], -11)] + ([(s["lo"], 5)] if s["mode"] != 2 and vals[s["lo"]] != vals[s["hi"]] else [])
    for i, dy in marks:
        text = "%d%s" % (vals[i], unit)
        w = smooth_width(text, 7, 0.17)
        x = max(L, min(R - w + 1, L + xs[i] - w // 2))
        cv.dot(pts[i][0], pts[i][1], 1.6, LABEL)
        draw_smooth(cv, text, x, int(round(pts[i][1])) + dy, 7, LABEL, 0.17)
    for x, label in s["ticks"]:
        w = smooth_width(label, 7, 0.15)
        draw_smooth(cv, label, max(L, min(R - w + 1, L + x - w // 2)), 69, 7, GRAY2, 0.15)
    if s["hint"]:                              # the third key is named in the top line, where the city is
        footer(cv, "%s VIEW  %s C/F" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    return cv

def sample(t0, off, temps, feels=None, pops=None, sunrise=7, sunset=17):
    """An answer in Open-Meteo's shape: hourly values from t0 (seconds since 1970, a full local hour) on."""
    times = [t0 + i * 3600 for i in range(len(temps))]
    return {"utc_offset_seconds": off,
            "hourly": {"time": times, "temperature_2m": list(temps),
                       "apparent_temperature": list(feels or [t - 2.0 for t in temps]),
                       "precipitation_probability": list(pops or [0] * len(temps)),
                       "is_day": [1 if sunrise <= (t + off) // 3600 % 24 < sunset else 0 for t in times]}}

T0 = 1796184000                                # 2026-12-02 04:00 UTC
MILD = (12.8, 12.9, 13.0, 13.0, 12.9, 12.8, 13.0, 13.0, 13.0, 13.1, 13.4, 13.9, 12.6, 11.2, 10.3, 9.8, 9.6, 9.3, 9.1,
        9.0, 8.8, 8.7, 8.8, 8.8, 8.9, 9.1)
FROST = (-9.5, -10.4, -11.0, -11.6, -11.9, -11.2, -9.0, -6.5, -4.4, -3.1, -2.6, -3.0, -4.2, -6.0, -7.4, -8.3, -9.0,
         -9.8, -10.5, -11.1, -11.8, -12.4, -12.9, -13.3, -13.6, -13.0)
POPS = (5, 5, 10, 15, 20, 35, 55, 70, 85, 90, 80, 60, 45, 30, 20, 15, 10, 10, 5, 5, 0, 0, 5, 10, 20, 30)
# the start of one real answer as saved (London, ISO local times)
REAL = {"utc_offset_seconds": 0,
        "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(6, 14)],
                   "temperature_2m": [12.8, 12.9, 13.0, 13.0, 12.9, 12.8, 13.0, 13.0]}}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _data(temps, off=0, name="LONDON", loc="AUTO", pops=None, t0=T0, **kw):
    return dict(parse(sample(t0 - off, off, temps, pops=pops, **kw)), name=name, loc=loc)

def previews():
    now = T0 + 2 * 3600 + 900
    one = _app().view(_data(MILD, sunrise=8, sunset=16), now, "", now)
    frost = _data(FROST, 7200, "HELSINKI", "AUTO", sunrise=9, sunset=15)
    two = _app(unit="F", mode=1).view(frost, now - 7200, "", now - 7200)
    wet = _data(MILD, 28800, "TAIPEI", "TAIPEI", POPS, sunrise=6, sunset=17)
    three = _app(mode=2, loc="TAIPEI").view(wet, now - 28800 - 3600, "", now - 28800)
    return [("1_temperature.png", one), ("2_feels_f.png", two), ("3_rain_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(sample(T0, 0, MILD, pops=POPS))
    check("parsed", (len(d["hours"]), d["hours"][0], d["hours"][9]),
          (26, (T0, 12.8, 10.8, 5.0, 0), (T0 + 9 * 3600, 13.1, 11.1, 90.0, 1)))
    r = parse(REAL)
    check("a real answer: ISO times, columns missing", (len(r["hours"]), r["hours"][1]),
          (8, (1796194800, 12.9, 12.9, 0.0, 1)))
    odd = parse({"hourly": {"time": [T0, "junk", T0 + 7200, T0 + 3600], "temperature_2m": [1, 2, None, 4.4],
                            "precipitation_probability": [None, 3], "is_day": [0]}})
    check("odd rows are dropped, gaps filled, order restored", odd["hours"],
          [(T0, 1.0, 1.0, 0.0, 0), (T0 + 3600, 4.4, 4.4, 0.0, 1)])
    for bad in ({}, {"hourly": None}, {"hourly": {"time": [T0], "temperature_2m": [3]}}):
        try:
            parse(bad); check("too little is an error", "no error", "ValueError")
        except ValueError:
            pass
    now = T0 + 2 * 3600 + 900
    g = graph(d, now, 0, "C")
    check("24 hours from two hours back", (len(g["vals"]), g["vals"][0], g["vals"][-1], g["xs"][0], g["xs"][-1]),
          (25, 13, 9, 0, 114))
    check("now sits two and a quarter hours in", (g["nowx"], g["cur"]), (11, 13))
    check("the curve is drawn from tenths, in the unit shown", (g["plot"][:2], graph(d, now, 0, "F")["plot"][0]),
          ([128, 129], 550))
    check("highest and lowest", (g["vals"][g["hi"]], g["hi"], g["vals"][g["lo"]]), (14, 11, 9))
    check("ticks every six local hours", g["ticks"], [(10, "06"), (38, "12"), (66, "18"), (95, "00")])
    check("night from the answer", (g["night"][:5], g["night"][12:15]), ([1, 1, 1, 0, 0], [0, 1, 1]))
    check("fahrenheit", (graph(d, now, 0, "F")["cur"], conv(-12.4, "F"), conv(-0.6, "C")), (55, 10, -1))
    check("feels like", graph(d, now, 1, "C")["cur"], 11)
    g2 = graph(d, now, 2, "F")
    check("rain chance ignores the unit", (g2["cur"], g2["vals"][g2["hi"]], g2["vals"][:3]), (11, 90, [5, 5, 10]))
    later = graph(d, T0 + 5 * 3600, 0, "C")
    check("three hours later the window has moved and is shorter", (len(later["vals"]), later["vals"][0]), (23, 13))
    check("a forecast that has run out", (graph(d, T0 + 23 * 3600, 0, "C"), graph(d, T0 + 40 * 3600, 0, "C")), (None, None))
    check("before the first hour", graph(d, T0 - 1800, 0, "C")["nowx"], 0)
    half = parse(sample(T0 - 19800, 19800, MILD))          # a zone half an hour off: hours on the local grid
    check("half-hour zones get their ticks", [t[1] for t in graph(half, T0 - 19800 + 7200, 0, "C")["ticks"]],
          ["06", "12", "18", "00"])
    path = smooth_path([(0.0, 0.0), (10.0, 10.0), (20.0, 0.0)])
    check("the curve passes through its points", (path[0], path[4], path[-1], len(path)),
          ((0.0, 0.0), (10.0, 10.0), (20.0, 0.0), 9))
    a = _app()
    w = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (w["wait"], w["err"]), ("AUTO", "URLError"))
    data = dict(d, name="LONDON", loc="AUTO")
    v = a.view(data, now, "", now)
    check("the view", (v["mode"], v["unit"], v["cur"], v["old"], v["name"]), (0, "C", 13, 0, "LONDON"))
    check("the same five minutes give the same picture", a.view(data, now, "", now + 299), v)
    a.on_key("F9"); a.on_key("F10")
    v = a.view(data, now, "", now)
    check("F9 and F10", (v["mode"], v["unit"], v["cur"]), (1, "F", 52))
    a.on_key("F9"); a.on_key("F9")
    check("three views, then round", (a.s["mode"], a.view(data, now, "", now)["cur"]), (0, 55))
    old = a.view(data, now, "TimeoutError", now + 3600)
    gone = a.view(data, now, "", now + 30 * 3600)
    check("stale data is flagged", (old["old"], age_text(old["old"])), (60, "UPDATED 1H AGO"))
    check("and dropped when it no longer covers now", (gone["wait"], gone["err"]), ("AUTO", "FORECAST TOO OLD"))
    a.on_key("F11")
    check("another place waits for its own data", (a.s["loc"], a.view(data, now, "", now)["wait"]), ("NEW YORK", "NEW YORK"))
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    b = _app()
    flat = dict(parse(sample(T0, 0, (5.0,) * 26)), name="FLAT", loc="AUTO")
    shots = [x[1] for x in previews()] + [w, old, gone, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           b.view(flat, now, "", now), b.view(dict(odd, name="X", loc="AUTO"), T0, "", T0),
                                           b.view(data, now, "", T0 + 20 * 3600)]
    for m in range(3):
        b.s["mode"] = m
        shots += [b.view(flat, now, "", now), b.view(data, now, "", now)]
    for sn in shots:
        render(sn)
    print("tempgraph sim:", "ok" if ok else "FAILED")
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
