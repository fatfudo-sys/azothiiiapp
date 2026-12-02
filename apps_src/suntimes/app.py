"""ROG AZOTH II Sun Times.

Sunrise, sunset and hours of daylight for a city, a countdown to the next sunset or sunrise, and an arc that
shows where the sun (or, at night, the moon symbol) is now. Places inside the polar circles show NO SUNSET /
NO SUNRISE and count the days until the sun sets or returns.
Everything is computed on this PC with the NOAA sunrise equation, good to a few minutes; nothing is fetched.
All times are in this PC's own time zone (LOCAL TIME), also for cities far away.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to step through the cities):
  F9 next city   F10 previous city   F11 12 / 24 hour   F12 quit
The first city is the listed one whose longitude fits this PC's time zone best.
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
APP = "suntimes"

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

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
            "INS+BACKSPACE": None}                                           # used when it runs on its own
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("REYKJAVIK", 64.15, -21.94), ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41),
          ("MADRID", 40.42, -3.70), ("ROME", 41.90, 12.50), ("TROMSO", 69.65, 18.96), ("MOSCOW", 55.76, 37.62),
          ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24), ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05),
          ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21), ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82),
          ("HONG KONG", 22.32, 114.17), ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98),
          ("SYDNEY", -33.87, 151.21), ("AUCKLAND", -36.85, 174.76)]
NAMES = [c[0] for c in CITIES]
DAY, EPOCH = 86400, 719163     # seconds in a day; the ordinal of 1970-01-01
SCAN_DAYS = 200                # how far ahead to look for the sun's return in the polar regions

def sun_day(lat, lon, ordinal):
    """NOAA sunrise equation for one solar day at a place: (sunrise, sunset, polar), the two instants in seconds since
    1970 UTC. In the polar regions the instants are None and polar is "day" (sun never sets) or "night"."""
    rad = math.radians
    t = (ordinal + 1721425.0 - lon / 360.0 - 2451545.0) / 36525.0        # Julian centuries since 2000, at local noon
    l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360.0         # mean longitude of the sun
    m = rad(357.52911 + t * (35999.05029 - 0.0001537 * t))               # mean anomaly
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)               # eccentricity of the earth's orbit
    c = (math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * m) * (0.019993 - 0.000101 * t)
         + math.sin(3 * m) * 0.000289)                                   # equation of the centre
    om = rad(125.04 - 1934.136 * t)
    lam = rad(l0 + c - 0.00569 - 0.00478 * math.sin(om))                 # apparent longitude
    eps = rad(23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0 + 0.00256 * math.cos(om))
    decl = math.asin(math.sin(eps) * math.sin(lam))
    y = math.tan(eps / 2.0) ** 2
    eot = 4.0 * math.degrees(y * math.sin(2 * rad(l0)) - 2 * e * math.sin(m) + 4 * e * y * math.sin(m) * math.cos(2 * rad(l0))
                             - 0.5 * y * y * math.sin(4 * rad(l0)) - 1.25 * e * e * math.sin(2 * m))    # minutes
    noon = (ordinal - EPOCH) * DAY + (720.0 - 4.0 * lon - eot) * 60.0
    # the sun's centre 0.833 degrees below the horizon: refraction plus the radius of the disc
    x = (math.cos(rad(90.833)) - math.sin(rad(lat)) * math.sin(decl)) / (math.cos(rad(lat)) * math.cos(decl))
    if x >= 1.0:
        return None, None, "night"
    if x <= -1.0:
        return None, None, "day"
    ha = math.degrees(math.acos(x)) * 240.0                              # half the day, in seconds
    return noon - ha, noon + ha, ""

def solar_ordinal(lon, ts):
    """The date, as an ordinal, by the sun at this longitude (mean solar time), so that the day's noon is near `ts`."""
    return int((ts + lon * 240.0) // DAY) + EPOCH

def sun_state(lat, lon, ts):
    """Everything the screen needs at instant `ts`: today's sunrise and sunset, whether the sun is up, the next
    change (kind, instant) and how far along its arc the sun or the night is (0..1)."""
    d = solar_ordinal(lon, ts)
    rise, sset, polar = sun_day(lat, lon, d)
    up = polar == "day" or (not polar and rise <= ts < sset)
    nxt = None
    for k in range(SCAN_DAYS):                                 # the next sunset while it is up, else the next sunrise
        r, s, _ = sun_day(lat, lon, d + k)
        when = s if up else r
        if when is not None and when > ts:
            nxt = ("SUNSET" if up else "SUNRISE", when)
            break
    frac = 0.5
    if up and not polar:
        frac = (ts - rise) / (sset - rise)
    elif not up and nxt:
        prev = sset if (not polar and ts >= sset) else sun_day(lat, lon, d - 1)[1]
        if prev is not None and prev <= ts:
            frac = (ts - prev) / (nxt[1] - prev)
    return dict(rise=rise, set=sset, polar=polar, up=up, next=nxt, frac=max(0.0, min(1.0, frac)))

def system_offset(ts):
    """This PC's UTC offset in seconds (east is positive) at the instant `ts`; 0 when it cannot be found."""
    try:
        return int(datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).astimezone().utcoffset().total_seconds())
    except (OSError, OverflowError, ValueError, AttributeError):
        return 0

def guess_city(offset_s):
    """Index of the city whose longitude is nearest to the middle of a time zone (15 degrees for every hour)."""
    want = offset_s / 240.0
    return min(range(len(CITIES)), key=lambda i: abs((CITIES[i][2] - want + 180.0) % 360.0 - 180.0))

def minute(ts):
    """An instant rounded to the nearest whole minute, in minutes since 1970."""
    return int((ts + 30) // 60)

def clock_text(mins, h12):
    """Minutes since local midnight (any whole number of minutes) as 17:04 or 5:04PM."""
    h, m = mins // 60 % 24, mins % 60
    if h12:
        return "%d:%02d%s" % (h % 12 or 12, m, "AM" if h < 12 else "PM")
    return "%02d:%02d" % (h, m)

def span_text(mins):
    return "%dH %02dM" % (mins // 60, mins % 60) if mins >= 60 else "%dM" % mins

class App:
    def __init__(self, now=time.time, offset=system_offset, persist=True):
        self.now, self.offset, self.persist = now, offset, persist
        d = {"city": "", "h12": False}
        self.s = load_settings(d) if persist else d
        if self.s["city"] not in NAMES:
            # first run: the city that fits this PC's standard time (the smaller of the winter and summer offsets)
            year = time.gmtime(now()).tm_year
            jan, jul = ((datetime.date(year, mo, 1).toordinal() - EPOCH) * DAY for mo in (1, 7))
            self.s["city"] = NAMES[guess_city(min(offset(jan), offset(jul)))]
        self.memo = (None, None)                               # the last (key, state): the sun is computed once a minute
        self.hint_until = now() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        i = NAMES.index(self.s["city"])
        if key == "F9":
            self.s["city"] = NAMES[(i + 1) % len(NAMES)]
        elif key == "F10":
            self.s["city"] = NAMES[(i - 1) % len(NAMES)]
        elif key == "F11":
            self.s["h12"] = not self.s["h12"]
        self.hint_until = self.now() + 5
        if self.persist:
            save_settings(self.s)
    def snapshot(self):
        ts = self.now()
        name, lat, lon = CITIES[NAMES.index(self.s["city"])]
        key = (name, int(ts // 60))
        if self.memo[0] != key:
            self.memo = (key, sun_state(lat, lon, ts))
        st, h12, off = self.memo[1], self.s["h12"], self.offset(ts) // 60
        now_min = int(ts // 60)
        out = dict(city=name, clock=clock_text(now_min + off, h12), up=st["up"], polar=st["polar"], rise="", set="",
                   x=int(round(st["frac"] * 100)), light="24H 00M" if st["polar"] == "day" else "0H 00M", next="",
                   hint=ts < self.hint_until)
        if not st["polar"]:
            out.update(rise=clock_text(minute(st["rise"]) + off, h12), set=clock_text(minute(st["set"]) + off, h12),
                       light=span_text(minute(st["set"]) - minute(st["rise"])))
        if st["next"]:
            kind, when = st["next"]
            left = minute(when) - now_min                      # the same arithmetic the reader would do with the two times
            if left >= 48 * 60:
                out["next"] = "%s IN %d DAYS" % (kind, left // 1440)
            else:
                out["next"] = "%s IN %s" % (kind, span_text(left)) if left > 0 else kind + " NOW"
        return out

HORIZON, ARC_RX, ARC_RY, LABEL_Y = 46, 46, 28, 28
SUN, DUSK, MOON, NIGHT = SYS_YELLOW, SYS_ORANGE, (214, 222, 240), SYS_INDIGO
# the room the sun and the moon take on the arc (the checks make sure this never reaches the text)
SUN_ROWS = (".....y.....", ".y...y...y.", "..y.....y..", "....yyy....", "...yyyyy...", "yy.yyyyy.yy", "...yyyyy...",
            "....yyy....", "..y.....y..", ".y...y...y.", ".....y.....")
MOON_ROWS = ("...mmm...", "..mmm....", ".mmm.....", ".mmm.....", ".mmm.....", ".mmmm...m", "..mmmmmm.", "...mmmm..")
STARS = ((30, 14), (41, 22), (52, 12), (97, 13), (112, 20), (127, 15), (120, 30), (36, 33), (66, 17), (88, 24))

def arc_xy(p):
    """A point on the arc; p runs from 0 (the left foot, sunrise) to 100 (the right foot, sunset)."""
    a = math.pi * p / 100.0
    return int(round(CX - ARC_RX * math.cos(a))), int(round(HORIZON - ARC_RY * math.sin(a)))

def arc_line(p0, p1):
    """The arc from p0 to p1 as points for a smooth line."""
    n = max(1, int((p1 - p0) / 2.5 + 0.5))
    return [(CX - ARC_RX * math.cos(math.pi * (p0 + (p1 - p0) * i / n) / 100.0) + 0.5,
             HORIZON - ARC_RY * math.sin(math.pi * (p0 + (p1 - p0) * i / n) / 100.0) + 0.5) for i in range(n + 1)]

def render(s):
    cv = Canvas()
    up = s["up"]
    accent = SUN if up else NIGHT
    if not up:
        for i, (x, y) in enumerate(STARS):
            cv.dot(x + 0.5, y + 0.5, 0.8, GRAY1 if i % 3 else LABEL, 0.8)
    cv.polyline(arc_line(0, 100), 1.2, GRAY4)                  # the whole path, and brighter where the sun has been
    if s["x"] > 0:
        cv.polyline(arc_line(0, s["x"]), 1.6, accent)
    x, y = arc_xy(s["x"])
    if up:
        cv.dot(x + 0.5, y + 0.5, 6.0, SUN, 0.28)
        cv.dot(x + 0.5, y + 0.5, 4.0, SUN)
    else:                                                      # a crescent: a disc with a bite out of it
        cv.dot(x + 0.5, y + 0.5, 5.5, BLACK)
        cv.dot(x + 0.5, y + 0.5, 4.3, MOON)
        cv.dot(x + 2.7, y - 1.2, 3.6, BLACK)
    cv.rect(X0, HORIZON + 1, X1 - X0 + 1, 8, BLACK)            # whatever is below the horizon is hidden
    cv.rect(L, HORIZON, R - L + 1, 1, GRAY3)
    wide = smooth_width(s["city"], 8, 0.17) + smooth_width(s["clock"], 8, 0.14) > R - L - 7
    draw_smooth(cv, s["city"], L, 3 if wide else 2, 7 if wide else 8, accent, 0.17)    # a long name beside a 12-hour clock
    rsmooth(cv, s["clock"], R, 2, 8, LABEL, 0.14)
    csmooth(cv, "DAYLIGHT", LABEL_Y - 1, 7, LABEL2, 0.15)      # under the arc, where the sun never passes
    csmooth(cv, s["light"], LABEL_Y + 8, 9, LABEL, 0.16)
    if s["polar"]:
        csmooth(cv, "NO SUNSET" if s["polar"] == "day" else "NO SUNRISE", 51, 9, SUN if s["polar"] == "day" else MOON, 0.16)
    else:
        draw_smooth(cv, "▲ " + s["rise"], L, 51, 9, SUN, 0.16)
        rsmooth(cv, "▼ " + s["set"], R, 51, 9, DUSK, 0.16)
    if s["next"]:
        size = fit_size(s["next"], R - L + 1, (8, 7))
        csmooth(cv, s["next"], 65, size, DUSK if s["next"].startswith("SUNSET") else SUN, 0.15)
    keys = "%s CITY %s 12/24H" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
    footer(cv, keys if s["hint"] else "LOCAL TIME", GRAY1 if s["hint"] else GRAY2)
    return cv

def utc(y, mo, d, h=0, mi=0):
    """Seconds since 1970 of a UTC date and time (for the sample screens and the checks)."""
    return (datetime.date(y, mo, d).toordinal() - EPOCH) * DAY + h * 3600 + mi * 60

def _app(city, ts, offset_h, h12=False, hint=False):
    a = App(lambda: ts, lambda t: int(offset_h * 3600), persist=False)
    a.s.update(city=city, h12=h12)
    if not hint:
        a.hint_until = 0
    return a

def previews():
    one = _app("TAIPEI", utc(2026, 12, 2, 6, 32), 8).snapshot()                    # 14:32 in Taipei
    two = _app("LONDON", utc(2026, 6, 21, 21, 40), 1, h12=True, hint=True).snapshot()   # a summer evening, 12-hour clock
    three = _app("TROMSO", utc(2026, 12, 21, 11, 5), 1).snapshot()                 # the polar night
    return [("1_day.png", one), ("2_night.png", two), ("3_polar_night.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def near(name, got, want, tol=300):
        check(name + " (within 5 minutes)", got is not None and abs(got - want) <= tol, True)
    d = datetime.date
    r, s, p = sun_day(51.51, -0.13, d(2026, 6, 21).toordinal())
    near("London sunrise on the longest day", r, utc(2026, 6, 21, 3, 43))
    near("London sunset", s, utc(2026, 6, 21, 20, 21))
    r, s, p = sun_day(-33.87, 151.21, d(2026, 12, 21).toordinal())
    near("Sydney sunrise falls on the previous UTC day", r, utc(2026, 12, 20, 18, 41))
    near("Sydney sunset", s, utc(2026, 12, 21, 9, 5))
    r, s, p = sun_day(1.35, 103.82, d(2026, 3, 20).toordinal())
    near("Singapore sunrise at the equinox", r, utc(2026, 3, 19, 23, 6))
    near("Singapore sunset", s, utc(2026, 3, 20, 11, 13))
    check("day length at the equator is about 12 h 7 m", 12 * 3600 < s - r < 12 * 3600 + 600, True)
    check("78 north in June: the sun never sets", sun_day(78.0, 15.0, d(2026, 6, 21).toordinal()), (None, None, "day"))
    check("78 north in December: it never rises", sun_day(78.0, 15.0, d(2026, 12, 21).toordinal()), (None, None, "night"))
    check("78 south has the opposite seasons", (sun_day(-78.0, 15.0, d(2026, 6, 21).toordinal())[2],
                                                sun_day(-78.0, 15.0, d(2026, 12, 21).toordinal())[2]), ("night", "day"))
    check("the solar date follows the longitude", (solar_ordinal(151.21, utc(2026, 12, 20, 18, 41)) - EPOCH,
                                                   solar_ordinal(-118.24, utc(2026, 12, 21, 3, 0)) - EPOCH,
                                                   solar_ordinal(0.0, utc(2026, 12, 21, 3, 0)) - EPOCH),
          tuple(d(2026, 12, x).toordinal() - EPOCH for x in (21, 20, 21)))
    # London, 21 June 2026, PC on British summer time (UTC+1)
    def london(h, mi, day=21, **kw):
        return _app("LONDON", utc(2026, 6, day, h, mi), 1, **kw).snapshot()
    v = london(2, 30)
    check("before sunrise", (v["rise"], v["set"], v["next"], v["up"], v["clock"]),
          ("04:43", "21:22", "SUNRISE IN 1H 13M", False, "03:30"))
    check("day length", v["light"], "16H 39M")
    v = london(17, 11)
    check("during the day", (v["next"], v["up"], v["polar"]), ("SUNSET IN 3H 11M", True, ""))
    check("the sun is well past the middle of its arc", 70 < v["x"] < 90, True)
    check("the last minutes", london(20, 0)["next"], "SUNSET IN 22M")
    v = london(21, 40)
    check("after sunset: tomorrow's sunrise", (v["next"], v["up"]), ("SUNRISE IN 6H 03M", False))
    check("the night has only just begun", 0 < v["x"] < 30, True)
    check("noon is the top of the arc", london(12, 2)["x"], 50)
    v = london(17, 11, h12=True)
    check("12-hour clock", (v["rise"], v["set"], v["clock"]), ("4:43AM", "9:22PM", "6:11PM"))
    check("clock text", [clock_text(m, True) for m in (0, 59, 720, 779, 1439, 1440 + 61)] + [clock_text(-30, False)],
          ["12:00AM", "12:59AM", "12:00PM", "12:59PM", "11:59PM", "1:01AM", "23:30"])
    check("a far city is shown in this PC's time", _app("TOKYO", utc(2026, 6, 21, 12, 0), 1).snapshot()["rise"], "20:26")
    # the polar regions
    v = _app("TROMSO", utc(2026, 12, 21, 11, 5), 1).snapshot()
    check("polar night", (v["polar"], v["rise"], v["set"], v["light"], v["up"], v["next"]),
          ("night", "", "", "0H 00M", False, "SUNRISE IN 24 DAYS"))
    v = _app("TROMSO", utc(2026, 6, 21, 11, 5), 2).snapshot()
    check("polar day", (v["polar"], v["light"], v["up"], v["next"], v["x"]), ("day", "24H 00M", True, "SUNSET IN 35 DAYS", 50))
    st = sun_state(78.0, 15.0, utc(2026, 12, 21, 12, 0))
    check("far north the sun returns in February", (st["next"][0], time.gmtime(st["next"][1])[:2]), ("SUNRISE", (2027, 2)))
    st = sun_state(89.9, 0.0, utc(2026, 12, 21, 12, 0))
    check("almost at the pole it returns in March", (st["next"][0], time.gmtime(st["next"][1])[:2], st["up"]),
          ("SUNRISE", (2027, 3), False))
    v = _app("TROMSO", utc(2027, 1, 13, 11, 5), 1).snapshot()
    check("the last two days are counted in hours", (v["polar"], v["next"][:11], v["next"][-1]), ("night", "SUNRISE IN ", "M"))
    three_gone = v                                             # (a snapshot without a next change must draw too)
    # choices
    check("first city by time zone", [NAMES[guess_city(h * 3600)] for h in (8, 0, 1, -5, -8, 9, 5.5, 10, 12, -3, 3)],
          ["TAIPEI", "LONDON", "BERLIN", "NEW YORK", "LOS ANGELES", "TOKYO", "DELHI", "SYDNEY", "AUCKLAND", "SAO PAULO",
           "MOSCOW"])
    a = App(lambda: utc(2026, 7, 1, 12, 0), lambda t: 3600 if 4 <= time.gmtime(t).tm_mon <= 10 else 0, persist=False)
    check("summer time does not shift the first city", a.s["city"], "LONDON")
    a.on_key("F10")
    check("F10 previous city", a.s["city"], "REYKJAVIK")
    for _ in range(len(NAMES)):
        a.on_key("F9")
    check("F9 goes round the whole list", a.s["city"], "REYKJAVIK")
    a.s["city"] = NAMES[0]; a.on_key("F10")
    check("and wraps backwards", a.s["city"], NAMES[-1])
    a.on_key("F11")
    check("F11 switches the clock", (a.s["h12"], a.snapshot()["clock"], a.snapshot()["hint"]), (True, "1:00PM", True))
    check("city names fit beside the clock", [n for n in NAMES if len(n) > 11], [])
    for name, lat, lon in CITIES:                              # every city, through a whole year: nothing breaks, text fits
        for day in range(0, 365, 13):
            v = _app(name, utc(2026, 1, 1, 5, 17) + day * DAY, 8, h12=True).snapshot()
            if len(v["next"]) > 19 or not 0 <= v["x"] <= 100 or len(v["city"]) + len(v["clock"]) > 18:
                check("fits: %s day %d" % (name, day), v, None)
            render(v)
    label = Canvas()
    ctext(label, "DAYLIGHT", LABEL_Y, 1, WHITE); ctext(label, "24H 00M", LABEL_Y + 9, 1, WHITE)
    draw_text(label, "MEXICO CITY", L, 2, 1, WHITE); rtext(label, "12:59PM", R, 2, 1, WHITE)
    for x in range(101):                                       # the sun and the moon never cover the text, wherever they are
        for rows, dx in ((SUN_ROWS, 5), (MOON_ROWS, 4)):
            sun = Canvas()
            sun.sprite(rows, arc_xy(x)[0] - dx, arc_xy(x)[1] - dx, {"y": WHITE, "m": WHITE})
            if any(a and b for a, b in zip(sun.px, label.px)):
                check("sun or moon clear of the text at %d" % x, False, True)
    check("the arc stays inside the safe area", (arc_xy(0), arc_xy(50), arc_xy(100)),
          ((CX - ARC_RX, HORIZON), (CX, HORIZON - ARC_RY), (CX + ARC_RX, HORIZON)))
    for _, sn in previews() + [("", london(2, 30)), ("", london(17, 11, hint=True)), ("", dict(three_gone, next=""))]:
        render(sn)
    print("suntimes sim:", "ok" if ok else "FAILED")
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
