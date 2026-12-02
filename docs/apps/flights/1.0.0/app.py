"""ROG AZOTH II Flights Overhead.

The aircraft in the air nearest to you: its callsign, which way it is flying, altitude, speed, how far away and
in which direction it is, and the country it is registered in. Browse on to the next nearest; the top line counts
all aircraft in the air within about 100 km.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched; hold F9 to browse quickly):
  F9 next aircraft   F10 feet, knots, nautical miles / metres, km/h, km   F11 next location (AUTO, then cities)
  F12 quit
Aircraft positions: The OpenSky Network, https://opensky-network.org (free, no key; only a box of coordinates
is sent), refreshed every 5 minutes because anonymous use is limited to a few hundred requests a day.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request, zlib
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
APP = "flights"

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
REPEAT = (0x78,)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+U": "F10", "INS+C": "F11"}    # U: units, C: city
POLL_S, GAP_S, GEO_MAX_AGE, KEEP = 300, 20, 7 * 86400, 12   # GAP_S: never two requests closer together than this
BOX_DEG = 1.0                                               # the box asked for reaches this far north and south
URL = "https://opensky-network.org/api/states/all?lamin=%.2f&lomin=%.2f&lamax=%.2f&lomax=%.2f"
ACCENT = SYS_BLUE
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
# long names of countries of registration as OpenSky writes them, shortened to fit a line
LANDS = {"KINGDOM OF THE NETHERLANDS": "NETHERLANDS", "UNITED ARAB EMIRATES": "UAE", "RUSSIAN FEDERATION": "RUSSIA",
         "REPUBLIC OF KOREA": "SOUTH KOREA", "REPUBLIC OF MOLDOVA": "MOLDOVA", "ISLAMIC REPUBLIC OF IRAN": "IRAN",
         "SYRIAN ARAB REPUBLIC": "SYRIA", "LIBYAN ARAB JAMAHIRIYA": "LIBYA", "DEMOCRATIC REPUBLIC OF THE CONGO": "DR CONGO",
         "LAO PEOPLE'S DEMOCRATIC REPUBLIC": "LAOS", "UNITED REPUBLIC OF TANZANIA": "TANZANIA", "VIET NAM": "VIETNAM",
         "BRUNEI DARUSSALAM": "BRUNEI", "DEMOCRATIC PEOPLE'S REPUBLIC OF KOREA": "NORTH KOREA",
         "THE FORMER YUGOSLAV REPUBLIC OF MACEDONIA": "N. MACEDONIA", "BOSNIA AND HERZEGOVINA": "BOSNIA",
         "SAINT VINCENT AND THE GRENADINES": "ST VINCENT", "TRINIDAD AND TOBAGO": "TRINIDAD"}

def land(s):
    """A country of registration, upper case and short enough for its row."""
    s = ascii_name(s, "")
    return LANDS.get(s, s)

class RateLimited(Exception):
    """OpenSky answered 429: today's anonymous allowance is used up."""

def ascii_name(s, fallback="LOCAL"):
    """A name in the letters this screen can draw: accents folded away, upper case."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = " ".join("".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).upper().split())
    return s or fallback

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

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

def box(lat, lon):
    """(lamin, lomin, lamax, lomax) around a place: BOX_DEG north and south, and as many km east and west."""
    lat = max(-89.0 + BOX_DEG, min(89.0 - BOX_DEG, lat))
    dlon = min(3.0, BOX_DEG / max(0.2, math.cos(math.radians(lat))))
    return lat - BOX_DEG, max(-180.0, lon - dlon), lat + BOX_DEG, min(180.0, lon + dlon)

def num(v):
    """A JSON number as float; None for null, text, true/false and NaN."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None

def away(lat, lon, plat, plon):
    """(km, compass bearing in degrees) from a place to an aircraft."""
    p1, p2, dl = math.radians(lat), math.radians(plat), math.radians(plon - lon)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    brg = math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                  math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h))), brg % 360

def parse(j, lat, lon, keep=KEEP):
    """OpenSky's /states/all answer -> dict(count=aircraft in the air, planes=the `keep` nearest, nearest first).
    A state vector is a list: 0 icao24, 1 callsign, 2 origin_country, 5 longitude, 6 latitude, 7 baro_altitude (m),
    8 on_ground, 9 velocity (m/s), 10 true_track (degrees), 11 vertical_rate (m/s), 13 geo_altitude (m)."""
    states = j.get("states") if isinstance(j, dict) else None
    planes = []
    for st in states if isinstance(states, list) else ():
        if not isinstance(st, (list, tuple)) or len(st) < 9 or st[8] is not False:
            continue                                         # malformed, or on the ground
        plon, plat = num(st[5]), num(st[6])
        if plon is None or plat is None or not (-90 <= plat <= 90 and -180 <= plon <= 180) or not isinstance(st[0], str):
            continue                                         # no position: nothing to say about it
        get = lambda i: num(st[i]) if len(st) > i else None
        alt = get(7) if get(7) is not None else get(13)
        track = get(10)
        dist, brg = away(lat, lon, plat, plon)
        call = ascii_name(st[1], "")
        planes.append(dict(id=st[0].strip().lower(), call=call.replace(" ", "") or st[0].strip().upper()[:8],
                           country=land(st[2]), alt=alt, spd=get(9), vr=get(11),
                           track=None if track is None else track % 360, dist=dist, brg=brg))
    planes.sort(key=lambda p: (p["dist"], p["id"]))
    return dict(count=len(planes), planes=planes[:keep])

def retry_after(headers):
    """Seconds to stay away after a 429, from the answer's headers; between 5 minutes and 6 hours, 15 minutes if unsaid."""
    for name in ("X-Rate-Limit-Retry-After-Seconds", "Retry-After"):
        try:
            return max(POLL_S, min(6 * 3600, int(float(headers.get(name)))))
        except (AttributeError, TypeError, ValueError):
            pass
    return 900

def compass(deg):
    return POINTS[int((deg % 360) / 45.0 + 0.5) % 8]

def alt_text(m, unit):
    if m is None:
        return "--"
    return "%d FT" % (int(round(m * 3.28084 / 25.0)) * 25) if unit == "FT" else "%d M" % (int(round(m / 10.0)) * 10)

def spd_text(v, unit):
    if v is None:
        return "--"
    return "%d KT" % round(v * 1.943844) if unit == "FT" else "%d KM/H" % round(v * 3.6)

def dist_text(km, brg, unit):
    d, name = (km / 1.852, "NM") if unit == "FT" else (km, "KM")
    return "%s %s %s" % ("%.1f" % d if d < 9.95 else "%d" % round(d), name, compass(brg))

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, sleep=time.sleep, get=None, find=None):
        self.persist, self.now, self.mono, self.sleep = persist, now, mono, sleep
        self.get, self.find = get, find                      # stand-ins for http_json and locate (checks only)
        d = {"unit": "FT", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("FT", "M"): self.s["unit"] = "FT"
        self.poller = Poller(self._fetch, POLL_S, POLL_S)    # after an error, too, never sooner than every 5 minutes
        self.last_req, self.hold_until = 0.0, 0.0
        self.sel, self.shown, self.ids = None, None, []      # the aircraft chosen (None: the nearest), on screen, listed
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _fetch(self):
        wait = self.last_req + GAP_S - self.now()            # F11 pressed several times: one request, for the last choice
        if 0 < wait <= GAP_S:
            self.sleep(wait)
        loc = self.s["loc"]
        if loc == "AUTO":
            if not self.s["geo_name"] or self.now() - self.s["geo_ts"] > GEO_MAX_AGE:
                try:
                    name, lat, lon = (self.find or locate)()
                    self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=self.now()); self._save()
                except Exception:
                    if not self.s["geo_name"]:
                        raise                                # never located: nothing to show yet
            name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        else:
            name, lat, lon = next(c for c in CITIES if c[0] == loc)
        if self.now() < self.hold_until:
            raise RateLimited()                              # told to stay away: do not even ask
        self.last_req = self.now()
        try:
            j = (self.get or http_json)(URL % box(lat, lon))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.hold_until = self.now() + retry_after(e.headers)
                raise RateLimited() from None
            raise
        return dict(parse(j, lat, lon), name=name, loc=loc)
    def on_key(self, key):
        if key == "F9":
            ids = self.ids
            if ids:
                self.sel = self.shown = ids[((ids.index(self.shown) if self.shown in ids else -1) + 1) % len(ids)]
        elif key == "F10":
            self.s["unit"] = "M" if self.s["unit"] == "FT" else "FT"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.sel = None
            self.poller.poke()
        self.hint_until = self.mono() + 5
        self._save()
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u = self.s["unit"]
        base = dict(unit=u, hint=self.mono() < self.hint_until)
        if not data or data["loc"] != self.s["loc"]:         # nothing yet for the chosen place
            self.ids = []
            return dict(base, wait=self.s["loc"], err=err)
        planes = data["planes"]
        self.ids = [p["id"] for p in planes]
        base.update(wait="", err=err, name=data["name"], count=data["count"], n=len(planes),
                    old=self.now() - at > 3 * POLL_S)
        if not planes:
            return dict(base, i=0)
        if self.sel not in self.ids:
            self.sel = None                                  # it has flown out of range: back to the nearest
        i = self.ids.index(self.sel) if self.sel else 0
        p = planes[i]
        self.shown = p["id"]
        return dict(base, i=i + 1, call=p["call"], country=p["country"], alt=alt_text(p["alt"], u), spd=spd_text(p["spd"], u),
                    dist=dist_text(p["dist"], p["brg"], u), track=None if p["track"] is None else int(round(p["track"])) % 360,
                    climb=0 if p["vr"] is None or abs(p["vr"]) < 1.0 else 1 if p["vr"] > 0 else -1)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

def dial(cv, cx, cy, r, track):
    """A compass ring with north marked and an arrow showing where the aircraft is heading."""
    cv.ring(cx, cy, r, 1.2, GRAY4)
    cv.dot(cx, cy - r, 1.4, LABEL2)
    if track is None:
        return
    a = math.radians(track)
    dx, dy = math.sin(a), -math.cos(a)                       # 0 degrees is north, which is up
    tip, tail = (cx + dx * (r - 3), cy + dy * (r - 3)), (cx - dx * (r - 3.5), cy - dy * (r - 3.5))
    wing = r * 0.55
    left = (tip[0] - dx * wing - dy * wing * 0.7, tip[1] - dy * wing + dx * wing * 0.7)
    right = (tip[0] - dx * wing + dy * wing * 0.7, tip[1] - dy * wing - dx * wing * 0.7)
    cv.polyline([tail, tip], 1.6, ACCENT)
    cv.polyline([left, tip, right], 1.6, ACCENT)

def hint_text():
    """The keys, short: the first chord in full, the others as +key ("INS> +U UNIT +C CITY", "INS+1> +2 UNIT +3 CITY")."""
    nxt, unit, city = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    return "%s> %s UNIT %s CITY" % (nxt, unit[3:] if unit[:4] == "INS+" else unit, city[3:] if city[:4] == "INS+" else city)

def note_of(err):
    return "QUOTA USED UP" if err == "RateLimited" else clip("NO DATA: " + err.upper(), R - L, 7)

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "FLIGHTS", 10, 12, ACCENT, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        csmooth(cv, note_of(s["err"]) if s["err"] else "LOADING", 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, hint_text() if s["hint"] else "OPENSKY NETWORK", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "FLIGHTS", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["count"]) if s["n"] else "",
           SYS_ORANGE if warn else LABEL2)
    over = clip("%d OVER %s" % (s["count"], s["name"]), R - L + 1, 7)
    if not s["n"]:
        csmooth(cv, "CLEAR SKY", 24, 12, LABEL, 0.16)
        csmooth(cv, "NO AIRCRAFT NEAR", 44, 7, LABEL2)
        csmooth(cv, clip(s["name"], R - L, 8, 0.16), 55, 8, ACCENT, 0.16)
        footer(cv, hint_text() if s["hint"] else note_of(s["err"]) if s["err"] else "OPENSKY NETWORK",
               GRAY1 if s["hint"] else SYS_ORANGE if s["err"] else GRAY2)
        return cv
    size = fit_size(s["call"], R - L - 26, (16, 14, 12, 10), 0.17)
    draw_smooth(cv, clip(s["call"], R - L - 26, size, 0.17), L, 13 + (16 - size) // 2, size, LABEL, 0.17)
    dial(cv, R - 9.5, 22.5, 8.5, s["track"])
    rows = (("ALT", s["alt"]), ("SPEED", s["spd"]), ("AWAY", s["dist"]), ("REG", s["country"] or "--"))
    for k, (cap, val) in enumerate(rows):
        y = 34 + k * 10
        draw_smooth(cv, cap, L, y + 1, 7, LABEL2, 0.15)
        room = R - L - smooth_width(cap, 7) - 5
        size = fit_size(val, room, (8, 7), 0.16)
        val = clip(val, room, size, 0.16)
        rsmooth(cv, val, R, y + 8 - size, size, LABEL, 0.16)
        if k == 0 and s["climb"]:                            # climbing or descending: a small triangle before the altitude
            rsmooth(cv, chr(0x25B2) if s["climb"] > 0 else chr(0x25BC), R - smooth_width(val, 8, 0.16) - 3, y, 8, ACCENT, 0.16)
    footer(cv, hint_text() if s["hint"] else note_of(s["err"]) if s["err"] and not s["old"] else over,
           GRAY1 if s["hint"] else SYS_ORANGE if s["err"] and not s["old"] else GRAY2)
    return cv

# An answer in the format OpenSky documents for /states/all (built by hand around London: the service could not be
# reached where this page was written), plus state vectors that test the parser.
SAMPLE = {"time": 1796192200, "states": [
    ["4ca7b5", "RYR82KP ", "Ireland", 1796192199, 1796192199, -0.4611, 51.6903, 3352.8, False, 141.3, 301.2, 9.75,
     None, 3406.14, "4553", False, 0],
    ["400f02", "BAW117  ", "United Kingdom", 1796192198, 1796192199, -0.2104, 51.4702, 1150.62, False, 92.1, 269.8, -4.2,
     None, 1203.96, "2231", False, 0],
    ["3c6753", "DLH9EN  ", "Germany", 1796192190, 1796192197, 0.6123, 51.9304, 11277.6, False, 236.4, 94.5, 0.0,
     None, 11353.8, "1000", False, 0],
    ["a4f2c1", "", "United States", 1796192195, 1796192196, -0.9012, 51.2011, None, False, None, None, None,
     None, 10972.8, None, False, 0],
    ["406a93", "EZY45GX ", "United Kingdom", 1796192199, 1796192199, -0.1823, 51.1512, 0, True, 4.1, 80.0, None,
     None, None, "7000", False, 0],
    ["4b1805", "SWR32M  ", "Switzerland", None, 1796192100, None, None, 10058.4, False, 221.0, 130.0, 0.0,
     None, None, None, False, 0],
    ["48415e", "KLM1009 ", "Kingdom of the Netherlands", 1796192199, 1796192199, 0.3312, 51.3409, 5791.2, False, 180.2,
     365.0, -9.1],
    ["short"], "text", None, 7,
    [None, "NOID", "Nowhere", 0, 0, 0.0, 51.5, 1000.0, False, 100.0, 10.0, 0.0],
    ["abc123", "BAD", "Nowhere", 0, 0, "x", 51.5, 1000.0, False, 100.0, 10.0, 0.0],
    ["abc124", "FAR", "Nowhere", 0, 0, 0.0, 951.5, 1000.0, False, 100.0, 10.0, 0.0]]}
LONDON = (51.51, -0.13)

class FakeClock:
    def __init__(self):
        self.t, self.naps = 1000.0, []
    def mono(self): return self.t
    def sleep(self, secs):
        self.naps.append(secs); self.t += secs

def _app(get=None, find=None, **kw):
    c = FakeClock()
    a = App(persist=False, now=c.mono, mono=c.mono, sleep=c.sleep, get=get, find=find)
    a.s.update(kw)
    a.hint_until = 0
    return a, c

def previews():
    data = dict(parse(SAMPLE, *LONDON), name="LONDON", loc="AUTO")
    a, c = _app()
    one = a.view(data, 1000.0, "")
    b, c = _app(unit="M")
    b.view(data, 1000.0, ""); b.on_key("F9"); b.on_key("F9"); b.hint_until = 0
    two = b.view(data, 1000.0, "")
    e, c = _app(loc="AUCKLAND")
    three = e.view(dict(count=0, planes=[], name="AUCKLAND", loc="AUCKLAND"), 1000.0, "")
    return [("1_nearest.png", one), ("2_metric.png", two), ("3_clear.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE, *LONDON)
    check("airborne with a position, nearest first", (d["count"], [p["call"] for p in d["planes"]]),
          (5, ["BAW117", "RYR82KP", "KLM1009", "A4F2C1", "DLH9EN"]))
    p = d["planes"][0]
    check("fields", (p["id"], p["country"], p["alt"], p["spd"], p["track"], p["vr"], round(p["dist"], 1), round(p["brg"])),
          ("400f02", "UNITED KINGDOM", 1150.62, 92.1, 269.8, -4.2, 7.1, 232))
    q = d["planes"][3]
    check("no callsign: its address; no barometer: GPS altitude; no speed or track",
          (q["call"], q["alt"], q["spd"], q["track"]),
          ("A4F2C1", 10972.8, None, None))
    check("a short state vector and a track past 360", (d["planes"][2]["vr"], d["planes"][2]["track"]), (-9.1, 5.0))
    check("only the nearest are kept, all are counted", (len(parse(SAMPLE, *LONDON, keep=2)["planes"]),
                                                         parse(SAMPLE, *LONDON, keep=2)["count"]), (2, 5))
    check("odd answers", [parse(x, 0.0, 0.0) for x in (None, {}, [], {"states": None}, {"time": 1, "states": "x"})],
          [dict(count=0, planes=[])] * 5)
    check("distance and bearing", [(round(a), round(b)) for a, b in (away(0, 0, 1, 0), away(0, 0, 0, 1), away(51.5, 0, 50.5, 0),
                                                                   away(0, 0, 0, -1), away(10, 10, 10, 10))],
          [(111, 0), (111, 90), (111, 180), (111, 270), (0, 0)])
    check("compass", [compass(x) for x in (0, 22, 23, 90, 180, 225, 337, 338, 359.9, 720)],
          ["N", "N", "NE", "E", "S", "SW", "NW", "N", "N", "N"])
    check("box", ([round(v, 2) for v in box(0.0, 10.0)], [round(v, 2) for v in box(60.0, 179.5)], box(89.9, 0.0)[2] <= 90,
                  [round(v, 2) for v in box(-36.85, -179.9)][1]),
          ([-1.0, 9.0, 1.0, 11.0], [59.0, 177.5, 61.0, 180.0], True, -180.0))
    check("url", URL % box(51.51, -0.13),
          "https://opensky-network.org/api/states/all?lamin=50.51&lomin=-1.74&lamax=52.51&lomax=1.48")
    check("units", (alt_text(10668.0, "FT"), alt_text(10668.0, "M"), alt_text(None, "FT"), alt_text(-12.0, "FT"),
                    spd_text(231.5, "FT"), spd_text(231.5, "M"), spd_text(None, "M"),
                    dist_text(7.1, 232, "FT"), dist_text(7.1, 232, "M"), dist_text(64.4, 5, "FT"), dist_text(18.45, 90, "FT")),
          ("35000 FT", "10670 M", "--", "-50 FT", "450 KT", "833 KM/H", "--", "3.8 NM SW", "7.1 KM SW", "35 NM N", "10 NM E"))
    check("retry_after", [retry_after(h) for h in ({"X-Rate-Limit-Retry-After-Seconds": "4321"}, {"Retry-After": "30"},
                                                   {"Retry-After": "999999"}, {"Retry-After": "soon"}, {}, None)],
          [4321, POLL_S, 6 * 3600, 900, 900, 900])
    check("names", (ascii_name("São Paulo"), ascii_name("台北", "TW"), ascii_name(None), ascii_name(" baw117  ", "")),
          ("SAO PAULO", "TW", "LOCAL", "BAW117"))
    check("countries", (land("Kingdom of the Netherlands"), land("Türkiye"), land(None), land(7), d["planes"][2]["country"],
                        all(clip(v, R - L - 23, 7, 0.16) == v for v in LANDS.values())),
          ("NETHERLANDS", "TURKIYE", "", "", "NETHERLANDS", True))
    check("the hint fits", smooth_width(hint_text(), 7) <= R - L + 1, True)
    # the screen
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
    data = dict(d, name="LONDON", loc="AUTO")
    v = a.view(data, 1000.0, "")
    check("the nearest",
          (v["i"], v["n"], v["count"], v["call"], v["alt"], v["spd"], v["dist"], v["track"], v["climb"], v["old"]),
          (1, 5, 5, "BAW117", "3775 FT", "179 KT", "3.8 NM SW", 270, -1, False))
    a.on_key("F9")
    v = a.view(data, 1000.0, "")
    check("F9: the next nearest", (v["i"], v["call"], v["climb"], v["hint"]), (2, "RYR82KP", 1, True))
    a.on_key("F10")
    v = a.view(data, 1000.0, "")
    check("F10: metric", (v["unit"], v["alt"], v["spd"], v["dist"]), ("M", "3350 M", "509 KM/H", "30 KM NW"))
    gone = dict(data, planes=[p for p in data["planes"] if p["call"] != "RYR82KP"])
    turned = dict(data, planes=data["planes"][::-1])
    check("the same aircraft stays chosen when the list changes", a.view(turned, 1000.0, "")["i"], 4)
    check("it has flown away: the nearest again", a.view(gone, 1000.0, "")["i"], 1)
    a.view(data, 1000.0, "")
    for _ in range(5):
        a.on_key("F9")
    check("F9 goes round", a.view(data, 1000.0, "")["i"], 1)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    q = a.view(data, 1000.0, "")
    check("missing values show as --", (q["call"], q["alt"], q["spd"], q["track"], q["climb"]),
          ("A4F2C1", "10970 M", "--", None, 0))
    c.t += 3 * POLL_S + 1
    v = a.view(data, 1000.0, "RateLimited")
    check("stale data is flagged", (v["old"], v["err"], v["wait"]), (True, "RateLimited", ""))
    a.on_key("F11")
    v = a.view(data, 1000.0, "")
    check("another place waits for its own data", (a.s["loc"], v["wait"], a.sel), ("NEW YORK", "NEW YORK", None))
    a.on_key("F9")
    check("F9 with nothing listed does no harm", a.sel, None)
    v = a.view(dict(count=0, planes=[], name="NEW YORK", loc="NEW YORK"), c.t, "")
    check("an empty sky", (v["wait"], v["n"], v["i"], v["count"]), ("", 0, 0, 0))
    # fetching: the box asked for, the pause between requests, and 429
    asked = []
    def get(url):
        asked.append(url)
        if len(asked) == 2:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"X-Rate-Limit-Retry-After-Seconds": "1800"}, None)
        if len(asked) == 3:
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
        return SAMPLE
    b, c = _app(get=get, loc="LONDON")
    r = b._fetch()
    check("a fetch", (r["name"], r["loc"], r["count"], asked[0], c.naps), ("LONDON", "LONDON", 5, URL % box(51.51, -0.13), []))
    def attempt():
        try:
            return b._fetch()["count"]
        except Exception as e:
            return type(e).__name__
    c.t += 5
    check("429 becomes RateLimited, after waiting out the gap", (attempt(), len(asked), c.naps),
          ("RateLimited", 2, [GAP_S - 5]))
    c.t += 1700
    check("told to stay away: nothing is sent", (attempt(), len(asked)), ("RateLimited", 2))
    c.t += 101
    check("afterwards it asks again; another error keeps its name", (attempt(), len(asked)), ("HTTPError", 3))
    c.t += POLL_S
    check("and works again", (attempt(), len(asked), c.naps), (5, 4, [GAP_S - 5]))
    found = []
    def find():
        found.append(1)
        if len(found) == 2:
            raise OSError("offline")
        return "TESTVILLE", 10.0, 20.0
    e, c = _app(get=lambda url: SAMPLE, find=find)
    r = e._fetch()
    check("AUTO: located once and remembered", (r["name"], r["loc"], e.s["geo_lat"], e.s["geo_ts"], len(found)),
          ("TESTVILLE", "AUTO", 10.0, 1000.0, 1))
    c.t += POLL_S; e._fetch()
    check("not located again while fresh", len(found), 1)
    c.t += GEO_MAX_AGE + 1
    check("a failed refresh keeps the old place", (e._fetch()["name"], len(found)), ("TESTVILLE", 2))
    def nowhere():
        raise OSError("offline")
    f, c = _app(get=lambda url: SAMPLE, find=nowhere)
    try:
        f._fetch(); check("never located", "data", "error")
    except OSError:
        pass
    one = previews()[0][1]
    shots = [x[1] for x in previews()] + [v, q, a.view(None, 0.0, ""), a.view(None, 0.0, "RateLimited"), dict(one, hint=True),
                                          dict(one, err="RateLimited"), dict(one, err="URLError", old=True),
                                          dict(one, call="W" * 20, country="W" * 40, alt="-99999 FT", dist="9999 KM NW"),
                                          dict(v, err="RateLimited"), dict(v, hint=True),
                                          dict(a.view(None, 0.0, "X" * 40), hint=True)]
    shots += [dict(one, track=t) for t in range(0, 360, 45)]
    for sn in shots:
        render(sn)
    print("flights sim:", "ok" if ok else "FAILED")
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
