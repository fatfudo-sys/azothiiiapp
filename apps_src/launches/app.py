"""ROG AZOTH II Rocket Launches.

The next rocket launch anywhere in the world: a countdown to lift-off, the rocket, its mission, who launches it,
from where, and whether it is GO. Browse on through the launches after it. The countdown runs on the PC's clock;
when a launch time is only known to the hour or the day, no seconds are shown.
In the carousel the page comes to the front for the last 60 seconds before a confirmed lift-off.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  F9 next launch   F10 previous launch   F12 quit      (it returns to the next launch after two minutes)
Launch data: Launch Library 2 by The Space Devs (ll.thespacedevs.com, free, no key), fetched every 30 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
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
APP = "launches"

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
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
URL = "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=10&mode=list"
POLL_S, ALERT_S, BACK_S = 1800, 60, 120
LEAD_S, AFTER_S = 120, 900                               # after lift-off a launch leads, then stays listed, this long
ACCENT = SYS_ORANGE
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

# long words in place names, shortened so that a launch site fits one line
SHORT = (("PEOPLE'S REPUBLIC OF CHINA", "CHINA"), ("RUSSIAN FEDERATION", "RUSSIA"), ("UNITED STATES OF AMERICA", "USA"),
         ("SATELLITE LAUNCH CENTER", "SLC"), ("SPACE LAUNCH COMPLEX", "SLC"), ("SPACE LAUNCH SITE", "SLS"),
         ("LAUNCH COMPLEX", "LC"), ("SPACE FORCE STATION", "SFS"), ("SPACE FORCE BASE", "SFB"), ("SPACE CENTER", "SC"),
         ("SPACE CENTRE", "SC"), ("KENNEDY SC", "KSC"), ("NEW ZEALAND", "NZ"), ("FRENCH GUIANA", "FR. GUIANA"))

# characters the typeface lacks, turned into ones it has (everything else unknown is dropped)
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xA3): "GBP ",
        chr(0x20AC): "EUR ", "\n": " ", "\t": " ", "|": "/"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s
def when(s):
    """An ISO time such as 2026-12-04T12:55:00Z -> seconds since 1970 (UTC when no zone is given), or None."""
    try:
        d = datetime.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())

def place(loc, width):
    """A launch site on one line of size 7: long terms shortened, then the middle, then the country left out."""
    loc = clean(loc)
    for long, short in SHORT:
        loc = loc.replace(long, short)
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    tries = [", ".join(parts)]
    if len(parts) > 2:
        tries.append(parts[0] + ", " + parts[-1])
    tries.append(parts[0] if parts else "")
    for t in tries:
        if smooth_width(t, 7) <= width:
            return t
    return clip(tries[-1], width, 7)

def parse(j):
    """Launch Library's answer -> launches as plain dicts, soonest first. Entries without an id or a time are skipped."""
    out, seen = [], set()
    results = j.get("results") if isinstance(j, dict) else None
    for x in results if isinstance(results, list) else ():
        if not isinstance(x, dict):
            continue
        net, key = when(x.get("net")), x.get("id")
        if net is None or not isinstance(key, str) or not key or key in seen:
            continue
        seen.add(key)
        name = x.get("name") if isinstance(x.get("name"), str) else ""
        rocket, _, mission = name.partition("|")
        status = x.get("status") if isinstance(x.get("status"), dict) else {}
        prec = x.get("net_precision") if isinstance(x.get("net_precision"), dict) else {}
        out.append(dict(id=key, net=net, rocket=clean(rocket) or "ROCKET", mission=clean(mission) or clean(x.get("mission")),
                        who=clean(x.get("lsp_name")), where=place(x.get("location"), R - L + 1),
                        status=clean(status.get("abbrev"))[:9],
                        prec=prec.get("id") if type(prec.get("id")) is int else 1))
    return sorted(out, key=lambda d: (d["net"], d["id"]))

def countdown(left, prec):
    """(prefix, text) for the seconds left until lift-off. prec is how well the time is known: 0 or 1 to the second
    or minute (a real countdown), 2 to the hour (no seconds), 3 and more only the day or worse (days only)."""
    if left <= 0:
        m, s = divmod(-left, 60)
        return "T+", "%d:%02d:%02d" % (m // 60, m % 60, s) if m >= 60 else "%02d:%02d" % (m, s)
    d, h, m, s = left // 86400, left % 86400 // 3600, left % 3600 // 60, left % 60
    if prec >= 3:
        return "NET", "TODAY" if left < 43200 else "1 DAY" if left < 129600 else "%d DAYS" % ((left + 43200) // 86400)
    if d:
        return "T-", "%dD %02dH %02dM" % (d, h, m)
    if prec == 2:
        return "T-", "%dH %02dM" % (h, m)
    return "T-", "%02d:%02d:%02d" % (h, m, s)

class App:
    def __init__(self, now=time.time, mono=time.monotonic, local=time.localtime, persist=True):
        self.now, self.mono, self.local, self.persist = now, mono, local, persist     # no settings: nothing is saved
        self.poller = Poller(lambda: parse(http_json(URL)), POLL_S, 600)
        self.sel, self.ids, self.back_at = None, [], 0.0     # the launch chosen (None: the next one) and those listed
        self.shown, self.alerting = None, False              # the launch on screen; True during a last minute
        self.alerts = {}                                     # launch id -> monotonic time its one alert ends
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key):
        m, ids = self.mono(), self.ids
        if ids and key in ("F9", "F10") and not self.alerting:
            i = ids.index(self.shown) if self.shown in ids else 0      # browsing starts from the launch on screen
            self.sel = self.shown = ids[(i + (1 if key == "F9" else -1)) % len(ids)]
        self.back_at = m + BACK_S
        self.hint_until = m + 5
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        now, m = self.now(), self.mono()
        hint = m < self.hint_until
        if data is None:
            return dict(wait=True, err=err, hint=hint, alert=False)
        live = [x for x in data if x["net"] > now - AFTER_S]
        self.ids = [x["id"] for x in live]
        base = dict(wait=False, err=bool(err), hint=hint, old=now - at > 3 * POLL_S, n=len(live), alert=False)
        if not live:
            self.alerting = False
            return dict(base, i=0)
        if self.sel is not None and (m > self.back_at or self.sel not in self.ids):
            self.sel = None                                  # back to the next launch after a while without a key
        # the alert: once for each launch, from 60 seconds before a confirmed lift-off, never longer than 60 seconds
        ahead = [x for x in live if x["net"] > now]
        nxt = ahead[0] if ahead else None
        sure = bool(nxt) and nxt["status"] == "GO" and nxt["prec"] <= 1
        if sure and nxt["net"] - now <= ALERT_S and nxt["id"] not in self.alerts:
            if len(self.alerts) > 50:
                self.alerts.clear()
            self.alerts[nxt["id"]] = m + min(ALERT_S, nxt["net"] - now)
            self.sel = None                                  # afterwards the lift-off is shown, not what was browsed
        alert = self.alerting = bool(nxt) and m < self.alerts.get(nxt["id"], 0.0)
        flown = [x for x in live if now - LEAD_S < x["net"] <= now]       # just lifted off: it leads a little longer
        x = nxt if alert else live[self.ids.index(self.sel)] if self.sel else flown[-1] if flown else (nxt or live[-1])
        self.shown = x["id"]
        left = int(math.ceil(x["net"] - now))
        if alert:
            return dict(base, alert=True, secs=left, rocket=x["rocket"], mission=x["mission"])
        prefix, text = countdown(left, x["prec"])
        t = self.local(x["net"])
        return dict(base, i=self.ids.index(x["id"]) + 1, prefix=prefix, count=text, soon=left < 3600, rocket=x["rocket"],
                    mission=x["mission"], who=x["who"], where=x["where"], status="LIFTOFF" if left <= 0 else x["status"],
                    date="%s %d %s %02d:%02d" % (WDAYS[t.tm_wday], t.tm_mday, MONTHS[t.tm_mon - 1], t.tm_hour, t.tm_min))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

def attention(s):
    """Inside the carousel: come to the front for the last minute before a confirmed lift-off."""
    return bool(s.get("alert"))

def chip(cv, text, xr, y):
    """A small status pill ending at xr; returns the x where it starts."""
    fill, ink = ((SYS_GREEN, BLACK) if text in ("GO", "LIFTOFF", "SUCCESS")
                 else (SYS_RED, BLACK) if text in ("HOLD", "FAILURE") else (GRAY4, LABEL))
    w = smooth_width(text, 7, 0.17) + 8
    cv.rrect(xr - w + 1, y, w, 11, 5.5, fill)
    draw_smooth(cv, text, xr - w + 5, y + 2, 7, ink, 0.17)
    return xr - w + 1

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "LAUNCHES", 10, 12, ACCENT, 0.17)
        csmooth(cv, "NEXT LIFTOFF", 32, 10, LABEL)
        note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, "THESPACEDEVS.COM", GRAY2)
        return cv
    if s["alert"]:                                           # the last minute: the whole safe area in the accent
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        size = fit_size(s["rocket"], R - L - 4, (9, 8, 7), 0.17)
        csmooth(cv, clip(s["rocket"], R - L - 4, size, 0.17), 6, size, BLACK, 0.17)
        csmooth(cv, "LIFTOFF IN", 21, 7, BLACK, 0.16)
        csmooth(cv, str(s["secs"]), 32, 30, BLACK, 0.17)
        csmooth(cv, clip(s["mission"], R - L - 4, 8, 0.16), 70, 8, BLACK, 0.16)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "LAUNCHES", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["n"]) if s["n"] else "",
           SYS_ORANGE if warn else LABEL2)
    if not s["n"]:
        csmooth(cv, "NO LAUNCHES", 28, 10, LABEL)
        csmooth(cv, "ON THE LIST", 46, 8, LABEL2)
        return cv
    pw = smooth_width(s["prefix"], 8, 0.16)
    size = fit_size(s["count"], R - L - pw - 3, (18, 16, 14, 12, 10), 0.17)
    x = CX - (pw + 4 + smooth_width(s["count"], size, 0.17)) // 2
    y = 13 + (18 - size) // 2
    draw_smooth(cv, s["prefix"], x, y + size - 8, 8, LABEL2, 0.16)
    draw_smooth(cv, s["count"], x + pw + 4, y, size, ACCENT if s["soon"] else LABEL, 0.17)
    size = fit_size(s["rocket"], R - L + 1, (9, 8), 0.17)
    csmooth(cv, clip(s["rocket"], R - L + 1, size, 0.17), 34, size, LABEL, 0.17)
    csmooth(cv, clip(s["mission"], R - L + 1, 8), 45, 8, ACCENT, 0.15)
    xr = chip(cv, s["status"], R, 54) - 4 if s["status"] else R
    draw_smooth(cv, clip(s["who"], xr - L, 7), L, 56, 7, LABEL2, 0.15)
    draw_smooth(cv, s["where"], L, 67, 7, LABEL2, 0.15)
    footer(cv, hint_text() if s["hint"] else s["date"], GRAY1 if s["hint"] else GRAY2)
    return cv

# a real answer (trimmed to the fields that are read), plus entries that test the parser
SAMPLE = {"count": 467, "next": "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=3&mode=list&offset=3", "results": [
    {"id": "8bf5f61e-a7e1-41e6-aede-7b87e4beebab", "name": "Falcon 9 Block 5 | CHORUS",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-04T12:55:00Z",
     "net_precision": {"id": 1, "name": "Minute", "abbrev": "MIN"}, "lsp_name": "SpaceX", "mission": "CHORUS",
     "mission_type": "Earth Science", "pad": "Space Launch Complex 40", "location": "Cape Canaveral SFS, FL, USA"},
    {"id": "e2523821-9760-4cb4-ad1f-7ce2e30419bd", "name": "Kuaizhou 11 | Unknown Payload",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-02T11:55:00Z",
     "net_precision": {"id": 2, "name": "Hour", "abbrev": "HR"}, "lsp_name": "ExPace", "mission": "Unknown Payload",
     "pad": "Launch Area 95A", "location": "Jiuquan Satellite Launch Center, People's Republic of China"},
    {"id": "5591cfa3-6336-41ab-a37a-7c57aa28ab5f", "name": "Falcon 9 Block 5 | NROL-132",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-04T20:02:00Z",
     "net_precision": {"id": 1, "name": "Minute", "abbrev": "MIN"}, "lsp_name": "SpaceX", "mission": "NROL-132",
     "pad": "Space Launch Complex 4E", "location": "Vandenberg SFB, CA, USA"},
    {"id": "aaaa", "name": "Ariane 64 | Kuiper (LE-03) – Étoile", "status": {"abbrev": "TBC"},
     "net": "2026-12-09T03:10:00Z", "net_precision": {"id": 5, "name": "Day"}, "lsp_name": "Arianespace",
     "location": "Guiana Space Centre, French Guiana"},
    {"id": "bbbb", "name": "Electron", "status": None, "net": "2026-12-06T07:00:00+13:00", "net_precision": None,
     "lsp_name": None, "mission": "A Sky Full Of SARs", "location": None},
    {"id": "aaaa", "name": "A repeat | Again", "net": "2026-12-09T03:10:00Z"},
    {"id": "cccc", "name": "No time | X", "net": None}, {"id": "dddd", "name": "Bad time | X", "net": "soon"},
    {"name": "No id | X", "net": "2026-12-09T03:10:00Z"}, "text", None, 5]}
T0 = 1796192201                                              # 2026-12-02 06:16:41 UTC, when the sample was fetched

class FakeClock:
    def __init__(self, wall=T0):
        self.t, self.w0 = 1000.0, wall - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t
    def to(self, wall): self.t = wall - self.w0

def _app(wall=T0):
    c = FakeClock(wall)
    a = App(now=c.wall, mono=c.mono, local=time.gmtime, persist=False)
    a.hint_until = 0
    return a, c

def previews():
    data = parse(SAMPLE)
    a, c = _app()
    one = a.view(data, c.wall(), "")
    a, c = _app(when("2026-12-04T12:13:28Z"))
    two = a.view(data, c.wall(), "")
    b, c = _app(when("2026-12-04T12:54:18Z"))
    three = b.view(data, c.wall(), "")
    return [("1_next.png", one), ("2_countdown.png", two), ("3_last_minute.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    data = parse(SAMPLE)
    check("five launches, soonest first", [(x["rocket"], x["mission"]) for x in data],
          [("KUAIZHOU 11", "UNKNOWN PAYLOAD"), ("FALCON 9 BLOCK 5", "CHORUS"), ("FALCON 9 BLOCK 5", "NROL-132"),
           ("ELECTRON", "A SKY FULL OF SARS"), ("ARIANE 64", "KUIPER (LE-03) - ETOILE")])
    check("fields", (data[1]["net"], data[1]["who"], data[1]["where"], data[1]["status"], data[1]["prec"]),
          (1796388900, "SPACEX", "CAPE CANAVERAL SFS", "GO", 1))
    check("missing fields", (data[3]["who"], data[3]["where"], data[3]["status"], data[3]["prec"], data[3]["net"]),
          ("", "", "", 1, when("2026-12-05T18:00:00Z")))
    check("places fit one line", ([x["where"] for x in data][0], [x["where"] for x in data][4],
                                  all(smooth_width(x["where"], 7) <= R - L + 1 for x in data)),
          ("JIUQUAN SLC, CHINA", "GUIANA SC, FR. GUIANA", True))
    check("a long place", (place("Rocket Lab Launch Complex 1, Mahia Peninsula, New Zealand", 115),
                           smooth_width(place("X" * 80 + ", Y", 115), 7) <= 115, place(None, 115), place(", ,", 115)),
          ("ROCKET LAB LC 1, NZ", True, "", ""))
    check("odd answers", [parse(x) for x in (None, {}, [], {"results": None}, {"results": "x"}, {"detail": "throttled"})],
          [[]] * 6)
    check("when()", [when(x) for x in ("2026-12-02T06:16:41Z", "2026-12-02T06:16:41", "2026-12-02T07:16:41+01:00", "",
                                       None, 5)],
          [T0, T0, T0, None, None, None])
    check("countdown", [countdown(*x) for x in ((15332, 1), (59, 0), (86400 + 3660, 1), (86399, 1), (15332, 2), (3 * 86400, 2),
                                                (0, 1), (-75, 1), (-3700, 1))],
          [("T-", "04:15:32"), ("T-", "00:00:59"), ("T-", "1D 01H 01M"), ("T-", "23:59:59"), ("T-", "4H 15M"),
           ("T-", "3D 00H 00M"), ("T+", "00:00"), ("T+", "01:15"), ("T+", "1:01:40")])
    check("countdown to a day only", [countdown(x, 5)[1] for x in (3600, 50000, 129599, 129600, 6 * 86400 + 50000)],
          ["TODAY", "1 DAY", "1 DAY", "2 DAYS", "7 DAYS"])
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], attention(v)), (True, "URLError", False))
    v = a.view(data, c.wall(), "")
    check("the next launch", (v["i"], v["n"], v["prefix"], v["count"], v["rocket"], v["status"], v["date"], v["soon"]),
          (1, 5, "T-", "5H 38M", "KUAIZHOU 11", "GO", "WED 2 DEC 11:55", False))
    c.t += 10
    check("no seconds shown: the same picture ten seconds later", a.view(data, c.wall() - 10, ""), v)
    a.on_key("F9")
    v = a.view(data, c.wall(), "")
    check("F9: the one after", (v["i"], v["count"], v["mission"], v["hint"]), (2, "2D 06H 38M", "CHORUS", True))
    a.on_key("F10"); a.on_key("F10")
    check("F10 goes back round the start", a.view(data, c.wall(), "")["i"], 5)
    c.t += BACK_S + 1
    check("back to the next launch after a while", a.view(data, c.wall(), "")["i"], 1)
    a.on_key("F9"); a.on_key("F9")
    newer = [x for x in data if x["id"] != data[2]["id"]]
    check("the launch shown has left the list: the next one", a.view(newer, c.wall(), "")["i"], 1)
    # lift-off of the first one: known to the hour only, so no alert
    c.to(data[0]["net"] - 30)
    v = a.view(data, c.wall(), "")
    check("a time known to the hour never alerts", (v["alert"], v["count"], v["soon"]), (False, "0H 00M", True))
    c.to(data[0]["net"] + 75)
    v = a.view(data, c.wall(), "")
    check("counting up after lift-off", (v["i"], v["prefix"], v["count"], v["status"]), (1, "T+", "01:15", "LIFTOFF"))
    c.to(data[0]["net"] + LEAD_S)
    v = a.view(data, c.wall(), "")
    check("then the next one leads, the old one is still listed", (v["i"], v["n"], v["mission"]), (2, 5, "CHORUS"))
    a.on_key("F10")
    v = a.view(data, c.wall(), "")
    check("F10 from there: the one that flew", (v["i"], v["count"], v["status"]), (1, "02:00", "LIFTOFF"))
    c.to(data[0]["net"] + AFTER_S)
    v = a.view(data, c.wall(), "")
    check("then it drops out", (v["i"], v["n"], v["mission"]), (1, 4, "CHORUS"))
    # the last minute of a confirmed launch
    b, c = _app(data[1]["net"] - 3700)
    v = b.view(data, c.wall(), "")
    check("an hour before", (v["count"], v["soon"], attention(v)), ("01:01:40", False, False))
    c.to(data[1]["net"] - 61)
    v = b.view(data, c.wall(), "")
    check("61 seconds before", (v["count"], v["soon"], attention(v)), ("00:01:01", True, False))
    c.to(data[1]["net"] - 60)
    v = b.view(data, c.wall(), "")
    check("60 seconds before: to the front", (attention(v), v["secs"], v["rocket"]), (True, 60, "FALCON 9 BLOCK 5"))
    b.on_key("F9")
    c.to(data[1]["net"] - 0.5)
    v = b.view(data, c.wall(), "")
    check("half a second before; keys do not browse now", (attention(v), v["secs"], b.sel), (True, 1, None))
    c.to(data[1]["net"])
    v = b.view(data, c.wall(), "")
    check("lift-off ends it", (attention(v), v["prefix"], v["count"], v["status"]), (False, "T+", "00:00", "LIFTOFF"))
    slipped = [dict(x, net=x["net"] + 600) if x["id"] == data[1]["id"] else x for x in data]
    c.to(data[1]["net"] + 600 - 20)
    check("a launch that slips does not alert twice", attention(b.view(slipped, c.wall(), "")), False)
    b, c = _app(data[1]["net"] - 40)
    b.view(data, c.wall(), "")
    late = [dict(x, net=x["net"] + 3600) if x["id"] == data[1]["id"] else x for x in data]
    c.t += 61
    check("an alert never lasts longer than a minute, even if the time moves", attention(b.view(late, c.wall(), "")), False)
    b, c = _app(data[1]["net"] - 40)
    hold = [dict(x, status="HOLD") for x in data]
    check("no alert unless it is GO", attention(b.view(hold, c.wall(), "")), False)
    v = b.view(data, c.wall(), "")
    check("joining 40 seconds before: 40 seconds of alert", (attention(v), b.alerts[data[1]["id"]] - c.t), (True, 40.0))
    e, c = _app(T0 + 10 * 86400)
    v = e.view(data, c.wall() - 4 * POLL_S, "URLError")
    check("everything has flown: empty, old", (v["n"], v["old"], v["err"], attention(v)), (0, True, True, False))
    e.on_key("F9"); e.on_key("F10"); e.on_key("F11")
    check("keys on an empty list do no harm", e.sel, None)
    check("the hint fits", smooth_width(hint_text(), 7) <= R - L + 1, True)
    one = previews()[0][1]
    shots = [x[1] for x in previews()] + [v, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"), dict(one, hint=True),
                                          dict(one, status="", who="W" * 40, rocket="R" * 60, mission="M" * 60, old=True),
                                          dict(one, status="HOLD", count="12D 23H 59M"), dict(one, status="PARTIAL F")]
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("launches sim:", "ok" if ok else "FAILED")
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
