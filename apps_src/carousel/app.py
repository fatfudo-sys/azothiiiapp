"""ROG AZOTH II Carousel -- many small pages in one app, shown in turn.

Clock, calendar, weather, markets, PC status and the other pages take turns on the screen. Which pages, in
which order, for how long and under which rules is set on the store web page (Carousel -> settings) and
applies within a second. Rules, strongest first:
  1. a page you pinned with F6
  2. a page that needs attention (a timer that ended, ...), until it is over or you press F7/F8
  3. the page chosen for when the keyboard has been idle
  4. the set of pages for the current time of day, if one is defined
  5. the normal rotation, each page for its own number of seconds
Keys (only these are swallowed, normal typing is untouched):
  F6 pin this page / resume   F7 previous page   F8 next page
  F9 F10 F11 belong to the page on screen (see that page's own description)   F12 quit
After you press a key the page stays for 30 seconds before the rotation continues.
A page that fails is skipped; the others keep running.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, collections, contextlib, datetime, io, itertools, json, math, os, queue, random, re, shutil, struct
import subprocess, sys, tempfile, threading, time, unicodedata, urllib.parse, urllib.request, zlib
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
APP = "carousel"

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

# ---------------------------------------------------------------- the pages
# Each page is the code of one small app, wrapped in a function so that it has its own namespace.

def _page_clock():
    APP = "clock"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()

    # display name, Windows time-zone id, standard UTC offset (minutes), daylight-saving rule used by the built-in fallback
    CITIES = [
        ("HONOLULU", "Hawaiian Standard Time", -600, None), ("LOS ANGELES", "Pacific Standard Time", -480, "US"),
        ("DENVER", "Mountain Standard Time", -420, "US"), ("CHICAGO", "Central Standard Time", -360, "US"),
        ("MEXICO CITY", "Central Standard Time (Mexico)", -360, None), ("NEW YORK", "Eastern Standard Time", -300, "US"),
        ("TORONTO", "Eastern Standard Time", -300, "US"), ("BOGOTA", "SA Pacific Standard Time", -300, None),
        ("SAO PAULO", "E. South America Standard Time", -180, None), ("B. AIRES", "Argentina Standard Time", -180, None),
        ("UTC", "UTC", 0, None), ("LONDON", "GMT Standard Time", 0, "EU"), ("LISBON", "GMT Standard Time", 0, "EU"),
        ("PARIS", "Romance Standard Time", 60, "EU"), ("BERLIN", "W. Europe Standard Time", 60, "EU"),
        ("MADRID", "Romance Standard Time", 60, "EU"), ("ROME", "W. Europe Standard Time", 60, "EU"),
        ("LAGOS", "W. Central Africa Standard Time", 60, None), ("ATHENS", "GTB Standard Time", 120, "EU"),
        ("HELSINKI", "FLE Standard Time", 120, "EU"), ("JO'BURG", "South Africa Standard Time", 120, None),
        ("ISTANBUL", "Turkey Standard Time", 180, None), ("MOSCOW", "Russian Standard Time", 180, None),
        ("RIYADH", "Arab Standard Time", 180, None), ("DUBAI", "Arabian Standard Time", 240, None),
        ("KARACHI", "Pakistan Standard Time", 300, None), ("DELHI", "India Standard Time", 330, None),
        ("DHAKA", "Bangladesh Standard Time", 360, None), ("BANGKOK", "SE Asia Standard Time", 420, None),
        ("SINGAPORE", "Singapore Standard Time", 480, None), ("HONG KONG", "China Standard Time", 480, None),
        ("SHANGHAI", "China Standard Time", 480, None), ("TAIPEI", "Taipei Standard Time", 480, None),
        ("PERTH", "W. Australia Standard Time", 480, None), ("TOKYO", "Tokyo Standard Time", 540, None),
        ("SEOUL", "Korea Standard Time", 540, None), ("ADELAIDE", "Cen. Australia Standard Time", 570, "AU"),
        ("SYDNEY", "AUS Eastern Standard Time", 600, "AU"), ("BRISBANE", "E. Australia Standard Time", 600, None),
        ("AUCKLAND", "New Zealand Standard Time", 720, "NZ"),
    ]
    CITY = {c[0]: c for c in CITIES}
    DAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
    MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
              "NOVEMBER", "DECEMBER")
    MIN = datetime.timedelta(minutes=1)

    # ---- built-in fallback rules: (start month, which Sunday, hour, end month, which Sunday, hour, hours are UTC)
    # hours are local standard time unless the last field says UTC; "which Sunday" -1 means the last one
    RULES = {"US": (3, 2, 2, 11, 1, 1, False), "EU": (3, -1, 1, 10, -1, 1, True),
             "AU": (10, 1, 2, 4, 1, 2, False), "NZ": (9, -1, 2, 4, 1, 2, False)}

    def _sunday(y, m, n):
        if n > 0:
            return 1 + (6 - datetime.date(y, m, 1).weekday()) % 7 + 7 * (n - 1)
        last = calendar.monthrange(y, m)[1]
        return last - (datetime.date(y, m, last).weekday() + 1) % 7

    def rule_offset(std, rule, utc):
        """UTC offset in minutes at the naive UTC time `utc`, from the built-in rules."""
        if not rule:
            return std
        sm, sn, sh, em, en, eh, in_utc = RULES[rule]
        adj = (0 if in_utc else std) * MIN
        y = (utc + std * MIN).year
        s = datetime.datetime(y, sm, _sunday(y, sm, sn), sh) - adj
        e = datetime.datetime(y, em, _sunday(y, em, en), eh) - adj
        dst = (s <= utc < e) if s < e else not (e <= utc < s)
        return std + (60 if dst else 0)

    # ---- Windows registry time zones (REG_TZI_FORMAT: Bias, StandardBias, DaylightBias, StandardDate, DaylightDate)
    def tzi_parse(b):
        v = struct.unpack("<3l16H", b[:44])
        return v[0], v[1], v[2], v[3:11], v[11:19]

    def _tzi_date(y, st):
        """A SYSTEMTIME transition rule (year, month, day of week, day, hour, minute, second, ms) as a date in year y."""
        year, month, dow, n, hh, mm, ss, _ = st
        if year:                                                  # an absolute date
            return datetime.datetime(year, month, n, hh, mm, ss)
        first_dow = (datetime.date(y, month, 1).weekday() + 1) % 7      # Sunday = 0, as in SYSTEMTIME
        day = 1 + (dow - first_dow) % 7 + 7 * (n - 1)             # n-th such weekday; 5 means the last one
        while day > calendar.monthrange(y, month)[1]:
            day -= 7
        return datetime.datetime(y, month, day, hh, mm, ss)

    def tzi_offset(tzi, utc):
        """UTC offset in minutes at the naive UTC time `utc` for one parsed TZI record."""
        bias, sbias, dbias, std, dlt = tzi
        if not std[1] or not dlt[1]:                              # month 0: this zone has no daylight saving time
            return -(bias + sbias)
        y = (utc - bias * MIN).year
        start = _tzi_date(y, dlt) + (bias + sbias) * MIN          # DST starts: given in local standard time
        end = _tzi_date(y, std) + (bias + dbias) * MIN            # DST ends: given in local daylight time
        dst = (start <= utc < end) if start < end else not (end <= utc < start)
        return -(bias + (dbias if dst else sbias))

    def load_windows_zones():
        """{zone id: {0: current rule, year: that year's rule, ...}} from the registry; {} on other systems."""
        zones = {}
        try:
            import winreg
        except ImportError:
            return zones
        base = "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Time Zones\\"
        for zid in {c[1] for c in CITIES}:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + zid) as k:
                    z = {0: tzi_parse(winreg.QueryValueEx(k, "TZI")[0])}
                    try:
                        with winreg.OpenKey(k, "Dynamic DST") as dk:
                            for i in range(winreg.QueryInfoKey(dk)[1]):
                                name, val, _ = winreg.EnumValue(dk, i)
                                if name.isdigit() and isinstance(val, bytes) and len(val) >= 44:
                                    z[int(name)] = tzi_parse(val)
                    except OSError:
                        pass
                zones[zid] = z
            except (OSError, struct.error, TypeError):
                pass                                              # unknown id on this Windows: the built-in rule is used
        return zones

    def city_offset(city, utc, zones):
        _, zid, std, rule = city
        z = zones.get(zid)
        if not z:
            return rule_offset(std, rule, utc)
        years = sorted(k for k in z if k)
        y = (utc - z[0][0] * MIN).year
        if not years:
            t = z[0]
        else:                                                     # per-year rules; outside their range the nearest one applies
            t = z.get(y) or z[years[0] if y < years[0] else years[-1]]
        return tzi_offset(t, utc)

    def real_clock():
        return datetime.datetime.now(), datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    def fmt_time(t, h24):
        if h24:
            return "%02d:%02d" % (t.hour, t.minute), ""
        return "%d:%02d" % (t.hour % 12 or 12, t.minute), "AM" if t.hour < 12 else "PM"

    class App:
        def __init__(self, clock=real_clock, persist=True, zones=None):
            self.clock, self.persist = clock, persist
            self.zones = load_windows_zones() if zones is None else zones
            self.s = load_settings({"layout": 0, "h24": True, "a": "NEW YORK", "b": "TOKYO"}) if persist else \
                {"layout": 0, "h24": True, "a": "NEW YORK", "b": "TOKYO"}
            for k in ("a", "b"):
                if self.s[k] not in CITY:
                    self.s[k] = "LONDON"
            self.hint_until = time.monotonic() + 8
        def start(self): pass
        def stop(self): pass
        def _next_city(self, slot, other):
            names = [c[0] for c in CITIES]
            i = names.index(self.s[slot])
            while True:
                i = (i + 1) % len(names)
                if names[i] != self.s[other]:
                    self.s[slot] = names[i]; return
        def on_key(self, key):
            if key == "F9":
                self.s["layout"] ^= 1
            elif key == "F10":
                if self.s["layout"]: self.s["h24"] = not self.s["h24"]
                else: self._next_city("a", "b")
            elif key == "F11" and not self.s["layout"]:
                self._next_city("b", "a")
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def snapshot(self):
            local, utc = self.clock()
            hm, ampm = fmt_time(local, self.s["h24"])
            rows = []
            for k in ("a", "b"):
                t = utc + city_offset(CITY[self.s[k]], utc, self.zones) * MIN
                ct, ap = fmt_time(t, self.s["h24"])
                rows.append((self.s[k], ct + ap[:1], (t.date() - local.date()).days))
            return dict(layout=self.s["layout"], hm=hm, ampm=ampm, wd=local.weekday(), day=local.day, month=local.month,
                        year=local.year, week=local.isocalendar()[1], rows=rows, hint=time.monotonic() < self.hint_until)

    ACCENT = SYS_ORANGE

    def big_time(cv, s, y, sizes):
        """The time in large smooth digits, centred; AM / PM small beside it."""
        tag = 16 if s["ampm"] else 0
        size = fit_size(s["hm"], R - L + 1 - tag, sizes, 0.16)
        x = CX - (smooth_width(s["hm"], size, 0.16) + tag) // 2
        draw_smooth(cv, s["hm"], x, y, size, LABEL, 0.16)
        if s["ampm"]:
            draw_smooth(cv, s["ampm"], x + smooth_width(s["hm"], size, 0.16) + 3, y + 1, 8, ACCENT, 0.17)

    def render(s):
        cv = Canvas()
        if s["layout"] == 0:                                      # WORLD: date, time, two cities
            if s["hint"]:
                header(cv, "F9 VIEW", LABEL2, "F10/F11 CITY")
            else:
                header(cv, "%s %d %s" % (DAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1][:3]), ACCENT, "W%02d" % s["week"])
            big_time(cv, s, 14, (30, 28, 26))
            for i, (name, t, dd) in enumerate(s["rows"]):         # each city on its own rounded card
                y = 51 + i * 17
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 15, 5, GRAY6)
                tw = smooth_width(t, 9, 0.16)
                mark = ("%+d" % dd) if dd else ""
                room = R - L - 6 - tw - (smooth_width(mark, 7) + 4 if mark else 0)
                while smooth_width(name, 8, 0.15) > room and len(name) > 1:
                    name = name[:-1]
                draw_smooth(cv, name, L + 3, y + 4, 8, LABEL2, 0.15)
                rsmooth(cv, t, R - 3, y + 3, 9, LABEL, 0.16)
                if mark:
                    rsmooth(cv, mark, R - 7 - tw, y + 4, 7, ACCENT, 0.17)
        else:                                                     # BIG: time and the full date
            big_time(cv, s, 6, (32, 30, 28, 26))
            if s["hint"]:
                csmooth(cv, "F9 VIEW  F10 12/24H", 48, 7, LABEL2, 0.15)
            else:
                csmooth(cv, DAYS[s["wd"]], 45, 12, ACCENT, 0.17)
            csmooth(cv, "%d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"]), 63, 8, LABEL2, 0.14)
            csmooth(cv, "WEEK %d" % s["week"], 76, 7, GRAY2, 0.15)
        return cv

    def _fixed(local, utc):
        return lambda: (local, utc)

    def previews():
        D = datetime.datetime
        a = App(_fixed(D(2026, 12, 2, 14, 32), D(2026, 12, 2, 6, 32)), persist=False, zones={})
        a.hint_until = 0
        one = a.snapshot()
        a.s.update(layout=1, h24=False)
        two = a.snapshot()
        b = App(_fixed(D(2026, 7, 4, 21, 5), D(2026, 7, 5, 1, 5)), persist=False, zones={})       # New York evening
        b.hint_until = 0
        b.s.update(a="LONDON", b="SYDNEY", h24=False)
        three = b.snapshot()
        return [("1_world.png", one), ("2_big.png", two), ("3_cities.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # hand-checked 2026 transitions (UTC) for the built-in rules
        for name, std, rule, before, after, off_before, off_after in [
                ("NY spring", -300, "US", D(2026, 3, 8, 6, 59), D(2026, 3, 8, 7, 0), -300, -240),
                ("NY autumn", -300, "US", D(2026, 11, 1, 5, 59), D(2026, 11, 1, 6, 0), -240, -300),
                ("London spring", 0, "EU", D(2026, 3, 29, 0, 59), D(2026, 3, 29, 1, 0), 0, 60),
                ("Berlin autumn", 60, "EU", D(2026, 10, 25, 0, 59), D(2026, 10, 25, 1, 0), 120, 60),
                ("Sydney autumn", 600, "AU", D(2026, 4, 4, 15, 59), D(2026, 4, 4, 16, 0), 660, 600),
                ("Sydney spring", 600, "AU", D(2026, 10, 3, 15, 59), D(2026, 10, 3, 16, 0), 600, 660),
                ("Auckland autumn", 720, "NZ", D(2026, 4, 4, 13, 59), D(2026, 4, 4, 14, 0), 780, 720),
                ("Auckland spring", 720, "NZ", D(2026, 9, 26, 13, 59), D(2026, 9, 26, 14, 0), 720, 780)]:
            check(name + " before", rule_offset(std, rule, before), off_before)
            check(name + " after", rule_offset(std, rule, after), off_after)
        # the registry reader must agree with the built-in rules on records shaped like the ones Windows stores
        def blob(bias, dbias, std, dlt):
            return struct.pack("<3l16H", bias, 0, dbias, *std, *dlt)
        canned = {
            "US": (blob(300, -60, (0, 11, 0, 1, 2, 0, 0, 0), (0, 3, 0, 2, 2, 0, 0, 0)), -300),
            "EU": (blob(0, -60, (0, 10, 0, 5, 2, 0, 0, 0), (0, 3, 0, 5, 1, 0, 0, 0)), 0),
            "AU": (blob(-600, -60, (0, 4, 0, 1, 3, 0, 0, 0), (0, 10, 0, 1, 2, 0, 0, 0)), 600),
            "NZ": (blob(-720, -60, (0, 4, 0, 1, 3, 0, 0, 0), (0, 9, 0, 5, 2, 0, 0, 0)), 720),
        }
        for rule, (b, std) in canned.items():
            tzi, t, bad = tzi_parse(b), D(2025, 12, 30), 0
            while t < D(2028, 1, 3):
                bad += tzi_offset(tzi, t) != rule_offset(std, rule, t)
                t += 30 * MIN
            check("registry rule " + rule, bad, 0)
        check("no-DST record", tzi_offset(tzi_parse(blob(-540, 0, (0,) * 8, (0,) * 8)), D(2026, 7, 1)), 540)
        zones = {"Eastern Standard Time": {0: tzi_parse(canned["US"][0]),
                                           2026: tzi_parse(blob(300, -60, (0,) * 8, (0,) * 8))}}
        check("per-year rule wins", city_offset(CITY["NEW YORK"], D(2026, 7, 1), zones), -300)
        check("nearest year applies later", city_offset(CITY["NEW YORK"], D(2027, 7, 1), zones), -300)
        check("unknown zone falls back", city_offset(CITY["TOKYO"], D(2026, 7, 1), zones), 540)
        # snapshot: day marker and 12 h formatting
        a = App(_fixed(D(2026, 12, 2, 23, 30), D(2026, 12, 2, 15, 30)), persist=False, zones={})
        s = a.snapshot()
        check("rows", s["rows"], [("NEW YORK", "10:30", 0), ("TOKYO", "00:30", 1)])
        a.on_key("F9"); a.on_key("F10")
        check("12h", (a.snapshot()["hm"], a.snapshot()["ampm"]), ("11:30", "PM"))
        check("midnight 12h", fmt_time(D(2026, 1, 1, 0, 5), False), ("12:05", "AM"))
        a.on_key("F9"); a.on_key("F10"); a.on_key("F11")
        check("cities advance", (a.s["a"], a.s["b"]), ("TORONTO", "SEOUL"))
        for sn in [x[1] for x in previews()] + [s]:
            render(sn)
        print("clock sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_calendar():
    APP = "calendar"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
              "NOVEMBER", "DECEMBER")
    COL = 17                       # 7 columns x 17 px = the 119 px safe area

    class App:
        def __init__(self, today=datetime.date.today, persist=True):
            self.today, self.persist = today, persist
            self.s = load_settings({"monday": True}) if persist else {"monday": True}
            t = today()
            self.y, self.m = t.year, t.month
            self.back_at = 0.0
            self.hint_until = time.monotonic() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            t = self.today()
            if key == "F9":
                self.y, self.m = (self.y, self.m - 1) if self.m > 1 else (self.y - 1, 12)
            elif key == "F10":
                self.y, self.m = (self.y, self.m + 1) if self.m < 12 else (self.y + 1, 1)
            elif key == "F11":
                if (self.y, self.m) == (t.year, t.month):
                    self.s["monday"] = not self.s["monday"]
                    if self.persist:
                        save_settings(self.s)
                self.y, self.m = t.year, t.month
            self.y = max(1900, min(2999, self.y))
            self.back_at = time.monotonic() + 60
            self.hint_until = time.monotonic() + 4
        def snapshot(self):
            t = self.today()
            cur = (self.y, self.m) == (t.year, t.month)
            if not cur and time.monotonic() > self.back_at:
                self.y, self.m, cur = t.year, t.month, True
            weeks = calendar.Calendar(0 if self.s["monday"] else 6).monthdayscalendar(self.y, self.m)
            return dict(y=self.y, m=self.m, weeks=weeks, today=t.day if cur else 0, monday=self.s["monday"],
                        week=t.isocalendar()[1], doy=t.timetuple().tm_yday, ydays=366 if calendar.isleap(t.year) else 365,
                        hint=time.monotonic() < self.hint_until)

    ACCENT = SYS_RED
    WEEKEND = tuple((v * 2 + 255) // 3 for v in ACCENT)             # the accent, softened: Saturdays and Sundays
    HINT = "F9<  F10>  F11 TODAY"
    TOP, ROW = 22, 10                                              # first row of day numbers, row height

    def _centred(cv, txt, x, y, size, color, weight=0.15):
        """Text centred in the 17 px column that starts at x; returns where it was drawn."""
        tx = x + (COL + 1 - smooth_width(txt, size, weight)) // 2
        draw_smooth(cv, txt, tx, y, size, color, weight)
        return tx

    def render(s):
        cv = Canvas()
        six = len(s["weeks"]) > 5                                  # a six-row month fills the screen: no caption line
        month, year = MONTHS[s["m"] - 1], str(s["y"])
        week = "W%02d" % s["week"] if s["today"] else ""
        header(cv, month, ACCENT, week)
        mw = smooth_width(month, 8, 0.17)
        size = fit_size(year, R - L - mw - 4 - (smooth_width(week, 8, 0.14) + 5 if week else 0), (8, 7), 0.14)
        draw_smooth(cv, year, L + mw + 5, 10 - size, size, LABEL2, 0.14)
        weekend = (5, 6) if s["monday"] else (0, 6)
        if s["hint"] and six:                                      # nowhere else to put it: the initials give way
            csmooth(cv, HINT, 12, 7, GRAY1, 0.15)
        else:
            for i, ch in enumerate("MTWTFSS" if s["monday"] else "SMTWTFS"):
                _centred(cv, ch, X0 + i * COL, 12, 7, WEEKEND if i in weekend else GRAY1, 0.15)
        for r, week_days in enumerate(s["weeks"]):
            y = TOP + r * ROW
            for i, d in enumerate(week_days):
                if not d:
                    continue
                x, txt = X0 + i * COL, str(d)
                if d == s["today"]:                                # a filled pill with the number in black
                    w = smooth_width(txt, 8, 0.17)
                    tx = x + (COL + 1 - w) // 2
                    c, k = tx + (w - 0.7) / 2.0, 0.0 if d < 10 else 2.5     # middle of the ink; half the straight part
                    cv.polyline([(c - k, y + 4), (c + k, y + 4)], 11, ACCENT)
                    draw_smooth(cv, txt, tx, y, 8, BLACK, 0.17)
                else:
                    _centred(cv, txt, x, y, 8, WEEKEND if i in weekend else LABEL)
        # how far the year has come: a thin capsule, with a line of text under it when the month leaves room
        frac = s["doy"] / s["ydays"]
        bar(cv, L, 83 if six else 73, R - L + 1, 2, frac, ACCENT, GRAY5)
        if not six:
            if s["hint"]:
                footer(cv, HINT)
            else:
                draw_smooth(cv, "DAY %d/%d" % (s["doy"], s["ydays"]), L, 77, 7, LABEL2, 0.15)
                rsmooth(cv, "%d%%" % int(frac * 100), R, 77, 7, LABEL2, 0.15)
        return cv

    def previews():
        a = App(lambda: datetime.date(2026, 12, 2), persist=False)
        a.hint_until = 0
        one = a.snapshot()
        a.y, a.m, a.back_at = 2026, 8, time.monotonic() + 999          # a six-row month, browsing
        two = a.snapshot()
        b = App(lambda: datetime.date(2027, 2, 14), persist=False)
        b.hint_until = 0
        b.s["monday"] = False
        three = b.snapshot()
        return [("1_month.png", one), ("2_six_rows.png", two), ("3_sunday_start.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        a = App(lambda: datetime.date(2026, 12, 2), persist=False)
        s = a.snapshot()
        check("december 2026 starts on a Tuesday", s["weeks"][0], [0, 1, 2, 3, 4, 5, 6])
        check("today", (s["today"], s["week"], s["doy"], s["ydays"]), (2, 49, 336, 365))
        a.on_key("F10")
        check("next month rolls the year", (a.y, a.m), (2027, 1))
        check("no today mark while browsing", a.snapshot()["today"], 0)
        a.on_key("F9"); a.on_key("F9")
        check("previous month", (a.y, a.m), (2026, 11))
        a.on_key("F11")
        check("F11 returns to today", (a.y, a.m, a.s["monday"]), (2026, 12, True))
        a.on_key("F11")
        check("F11 on the current month flips the week start", a.s["monday"], False)
        check("sunday start", a.snapshot()["weeks"][0], [0, 0, 1, 2, 3, 4, 5])
        a.on_key("F9"); a.back_at = 0
        check("returns by itself", a.snapshot()["today"], 2)
        b = App(lambda: datetime.date(2028, 2, 29), persist=False)
        check("leap year", (b.snapshot()["ydays"], b.snapshot()["today"]), (366, 29))
        check("six rows", len(calendar.Calendar(0).monthdayscalendar(2026, 8)), 6)
        for _, sn in previews():
            render(sn)
        print("calendar sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_weathernow():
    APP = "weathernow"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    POLL_S, GEO_MAX_AGE = 900, 7 * 86400
    CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
              ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
              ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
              ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
              ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
              ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
              ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
              ("AUCKLAND", -36.85, 174.76)]
    LOCS = ["AUTO"] + [c[0] for c in CITIES]
    WD = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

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

    def kind_of(code, day=True):
        if code == 0: return "sun" if day else "moon"
        if code in (1, 2): return "partly" if day else "partly_n"
        if code == 3: return "cloud"
        if code in (45, 48): return "fog"
        if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
        if code in (71, 73, 75, 77, 85, 86): return "snow"
        if code >= 95: return "storm"
        return "cloud"

    def parse(j, name):
        """Open-Meteo forecast JSON -> what the screen needs (temperatures stay in Celsius here)."""
        c, h, d = j["current"], j["hourly"], j["daily"]
        hours = []
        for i in range(1, len(h["time"]), 2)[:6]:                  # +1 h, +3 h ... +11 h
            hours.append((int(h["time"][i][11:13]), h["temperature_2m"][i], h["precipitation_probability"][i] or 0,
                          kind_of(h["weather_code"][i], bool(h["is_day"][i]))))
        days = []
        for i, ds in enumerate(d["time"][:7]):
            days.append((datetime.date.fromisoformat(ds).weekday(), kind_of(d["weather_code"][i]),
                         d["temperature_2m_max"][i], d["temperature_2m_min"][i], d["precipitation_probability_max"][i] or 0))
        return dict(name=name, t=c["temperature_2m"], feel=c["apparent_temperature"], hum=c["relative_humidity_2m"],
                    wind=c["wind_speed_10m"], kind=kind_of(c["weather_code"], bool(c["is_day"])), hours=hours, days=days,
                    at=c["time"][11:16])

    URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto"
           "&current=temperature_2m,apparent_temperature,relative_humidity_2m,is_day,weather_code,wind_speed_10m"
           "&hourly=temperature_2m,precipitation_probability,weather_code,is_day&forecast_hours=12"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=7")

    def conv(c, unit):
        return int(round(c * 9 / 5 + 32)) if unit == "F" else int(round(c))

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"unit": "C", "loc": "AUTO", "page": 0, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
            self.s = load_settings(d) if persist else d
            if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
            if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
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
                            raise                                  # never located: nothing to show yet
                name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
            else:
                name, lat, lon = next(c for c in CITIES if c[0] == loc)
            return dict(parse(http_json(URL % (lat, lon)), name), loc=loc)
        def on_key(self, key):
            if key == "F9":
                self.s["page"] ^= 1
            elif key == "F10":
                self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
            elif key == "F11":
                self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
                self.poller.poke()
            self.hint_until = time.monotonic() + 5
            self._save()
        def view(self, data, at, err, now):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            u = self.s["unit"]
            base = dict(page=self.s["page"], unit=u, hint=time.monotonic() < self.hint_until)
            if not data or data["loc"] != self.s["loc"]:           # nothing yet for the chosen place
                return dict(base, wait=self.s["loc"], err=err)
            return dict(base, wait="", err=err, name=data["name"], t=conv(data["t"], u), feel=conv(data["feel"], u),
                        hum=int(data["hum"]), kind=data["kind"], at=data["at"], old=now - at > 3 * POLL_S,
                        hours=[(h, conv(t, u), int(p), k) for h, t, p, k in data["hours"]],
                        days=[(w, k, conv(hi, u), conv(lo, u), int(p)) for w, k, hi, lo, p in data["days"]])
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    SUN, MOON, CLOUD, RAINCLOUD = SYS_YELLOW, (236, 228, 188), (228, 232, 240), (150, 156, 168)

    def _cloud(cv, cx, cy, s, c):
        """A cloud about two s wide: three bumps on a flat base."""
        cv.dot(cx - 0.45 * s, cy + 0.10 * s, 0.42 * s, c)
        cv.dot(cx + 0.05 * s, cy - 0.20 * s, 0.56 * s, c)
        cv.dot(cx + 0.60 * s, cy + 0.12 * s, 0.40 * s, c)
        cv.rrect(int(cx - 0.86 * s), int(cy + 0.06 * s), int(1.86 * s + 0.5), max(2, int(0.50 * s + 0.5)), 0.25 * s, c)

    def draw_icon(cv, kind, cx, cy, s):
        """A weather symbol drawn from smooth shapes, about 2 s across, centred on (cx, cy)."""
        pen = max(1.0, 0.17 * s)
        if kind in ("sun", "partly"):
            ox, oy, r = (cx, cy, 0.50 * s) if kind == "sun" else (cx + 0.42 * s, cy - 0.38 * s, 0.36 * s)
            cv.dot(ox, oy, r, SUN)
            for i in range(8):
                a = math.pi / 4 * i
                cv.polyline([(ox + math.cos(a) * r * 1.5, oy + math.sin(a) * r * 1.5),
                             (ox + math.cos(a) * r * 2.0, oy + math.sin(a) * r * 2.0)], pen, SUN)
        if kind in ("moon", "partly_n"):
            ox, oy, r = (cx, cy, 0.66 * s) if kind == "moon" else (cx + 0.42 * s, cy - 0.40 * s, 0.44 * s)
            cv.dot(ox, oy, r, MOON)
            cv.dot(ox + 0.45 * r, oy - 0.28 * r, 0.80 * r, BLACK)        # the bite that makes it a crescent
        if kind in ("partly", "partly_n"):
            _cloud(cv, cx - 0.12 * s, cy + 0.28 * s, 0.80 * s, CLOUD)
        elif kind == "cloud":
            _cloud(cv, cx, cy, s, CLOUD)
        elif kind == "fog":
            for i in range(3):
                w = (0.85, 0.65, 0.80)[i] * s
                cv.polyline([(cx - w, cy - 0.5 * s + i * 0.5 * s), (cx + w, cy - 0.5 * s + i * 0.5 * s)], pen * 1.2, RAINCLOUD)
        elif kind in ("rain", "snow", "storm"):
            _cloud(cv, cx, cy - 0.32 * s, 0.88 * s, RAINCLOUD)
            if kind == "storm":
                cv.polyline([(cx + 0.18 * s, cy + 0.22 * s), (cx - 0.16 * s, cy + 0.62 * s), (cx + 0.14 * s, cy + 0.62 * s),
                             (cx - 0.12 * s, cy + 1.02 * s)], pen, SYS_YELLOW)
            for i in (-1, 0, 1) if kind != "storm" else ():
                x = cx + i * 0.52 * s
                if kind == "rain":
                    cv.polyline([(x + 0.10 * s, cy + 0.42 * s), (x - 0.10 * s, cy + 0.86 * s)], pen, SYS_CYAN)
                else:
                    cv.dot(x, cy + 0.62 * s + (0.16 * s if i == 0 else 0), max(0.9, 0.14 * s), LABEL)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "WEATHER", 10, 12, SYS_CYAN, 0.17)
            place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
            csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
            csmooth(cv, ("NO DATA: " + s["err"])[:22] if s["err"] else "LOADING", 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, "OPEN-METEO.COM", GRAY2)
            return cv
        if s["page"] == 0:                                         # NOW
            if s["hint"]:
                header(cv, "F9 WEEK", LABEL2, "F10 C/F  F11 CITY")
            else:
                header(cv, s["name"][:13], SYS_CYAN, "OLD" if s["old"] else s["at"],
                       SYS_ORANGE if s["old"] or s["err"] else LABEL2)
            draw_icon(cv, s["kind"], L + 16, 29, 11)
            t = "%d\u00b0" % s["t"]
            draw_smooth(cv, t, L + 38, 15, 24, LABEL, 0.15)
            draw_smooth(cv, s["unit"], L + 40 + smooth_width(t, 24), 16, 8, LABEL2, 0.16)
            draw_smooth(cv, "FEELS %d\u00b0  HUM %d%%" % (s["feel"], s["hum"]), L, 44, 7, LABEL2, 0.15)
            for i, (h, temp, pop, kind) in enumerate(s["hours"]):
                x = L + i * 19 + 9                                 # centre of the column
                csmooth(cv, "%02d" % h, 54, 7, LABEL2, 0.15, x)
                draw_icon(cv, kind, x, 66, 4.4)
                csmooth(cv, str(temp), 73, 8, LABEL, 0.16, x)
                if pop >= 10:
                    bar(cv, x - 7, 83, 14, 2, pop / 100.0, SYS_CYAN, GRAY5)
        else:                                                      # WEEK
            for i, (wd, kind, hi, lo, pop) in enumerate(s["days"]):
                x = X0 + i * 17 + 8
                csmooth(cv, WD[wd], 2, 7, LABEL if i == 0 else LABEL2, 0.16, x)
                draw_icon(cv, kind, x, 19, 4.6)
                csmooth(cv, str(hi), 30, 8, LABEL, 0.16, x)
                csmooth(cv, str(lo), 42, 8, LABEL2, 0.15, x)
                bar(cv, x - 6, 54, 13, 3, pop / 100.0, SYS_CYAN, GRAY5)
                if pop >= 30:
                    csmooth(cv, str(pop), 60, 7, SYS_CYAN, 0.15, x)
            if s["hint"]:
                footer(cv, "F9 NOW  F10 C/F  F11 CITY")
            else:
                draw_smooth(cv, s["name"][:13], L, 75, 8, SYS_CYAN, 0.17)
                rsmooth(cv, "\u00b0" + s["unit"], R, 75, 8, LABEL2, 0.15)
        return cv

    # one real Open-Meteo response (trimmed), used by the previews and the checks
    SAMPLE = {"current": {"time": "2026-12-02T14:30", "temperature_2m": 12.8, "apparent_temperature": 10.6,
                          "relative_humidity_2m": 90, "is_day": 1, "weather_code": 3, "wind_speed_10m": 17.6},
              "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(14, 24)] + ["2026-12-03T00:00", "2026-12-03T01:00"],
                         "temperature_2m": [12.9, 12.8, 12.9, 12.4, 11.6, 10.9, 10.1, 9.4, 9.0, 8.8, 8.7, 8.9],
                         "precipitation_probability": [5, 11, 18, 23, 45, 60, 71, 80, 64, 30, None, 8],
                         "weather_code": [3, 3, 51, 3, 61, 63, 63, 61, 61, 3, 2, 1],
                         "is_day": [1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
              "daily": {"time": ["2026-12-%02d" % d for d in range(2, 9)], "weather_code": [63, 55, 51, 3, 0, 71, 95],
                        "temperature_2m_max": [13.3, 10.9, 10.0, 8.4, 6.1, 1.2, 4.4],
                        "temperature_2m_min": [8.7, 8.7, 7.4, 3.1, -0.6, -3.4, 0.5],
                        "precipitation_probability_max": [99, 61, 0, 12, 0, 70, 85]}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = dict(parse(SAMPLE, "LONDON"), loc="AUTO")
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(unit="F", page=1).view(data, 1000.0, "", 1000.0)
        night = dict(data, kind="moon", t=-3.2, feel=-8.0, hum=41, name="HELSINKI", at="23:10",
                     hours=[(1, -4.0, 0, "moon"), (3, -5.1, 0, "partly_n"), (5, -5.6, 20, "cloud"), (7, -5.0, 55, "snow"),
                            (9, -3.4, 80, "snow"), (11, -1.9, 40, "partly")])
        three = _app().view(night, 1000.0, "", 1000.0)
        return [("1_now.png", one), ("2_week.png", two), ("3_night.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(SAMPLE, "LONDON")
        check("current", (d["t"], d["feel"], d["hum"], d["kind"], d["at"]), (12.8, 10.6, 90, "cloud", "14:30"))
        check("six hourly columns, every second hour", [h[0] for h in d["hours"]], [15, 17, 19, 21, 23, 1])
        check("hourly values", d["hours"][2], (19, 10.9, 60, "rain"))
        check("a missing rain chance counts as 0", [h[2] for h in d["hours"]][-1], 8)
        check("seven days", (len(d["days"]), d["days"][0], d["days"][5]), (7, (2, "rain", 13.3, 8.7, 99), (0, "snow", 1.2, -3.4, 70)))
        check("weather codes", [kind_of(c, dy) for c, dy in ((0, True), (0, False), (2, False), (48, True), (81, True),
                                                               (86, True), (99, True), (4, True))],
              ["sun", "moon", "partly_n", "fog", "rain", "snow", "storm", "cloud"])
        check("fahrenheit", (conv(12.8, "F"), conv(-3.4, "F"), conv(12.4, "C"), conv(-0.6, "C")), (55, 26, 12, -1))
        check("names", (ascii_name("São Paulo"), ascii_name("台北", "TW"), ascii_name(None), ascii_name("Xi'an")),
              ("SAO PAULO", "TW", "LOCAL", "XI'AN"))
        a = _app()
        v = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
        data = dict(d, loc="AUTO")
        v = a.view(data, 1000.0, "", 1000.0 + 4 * POLL_S)
        check("stale data is flagged", (v["old"], v["t"]), (True, 13))
        a.on_key("F11")
        check("another place waits for its own data", (a.s["loc"], a.view(data, 1000.0, "", 1000.0)["wait"]),
              ("NEW YORK", "NEW YORK"))
        a.on_key("F10"); a.on_key("F9")
        check("unit and page", (a.s["unit"], a.s["page"]), ("F", 1))
        check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
        for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "", 0.0))]:
            render(sn)
        print("weathernow sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_sysmon():
    APP = "sysmon"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    HISTORY = 58                                                 # CPU samples kept: one per second, drawn 2 px wide

    # fixed-width types, so the layouts are the same wherever this file is checked
    U8, U32, U64 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint64
    class FILETIME(ctypes.Structure):
        _fields_ = [("lo", U32), ("hi", U32)]
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", U32), ("dwMemoryLoad", U32)] + [(n, U64) for n in (
            "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
            "ullAvailExtendedVirtual")]
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", U8), ("BatteryFlag", U8), ("BatteryLifePercent", U8), ("SystemStatusFlag", U8),
                    ("BatteryLifeTime", U32), ("BatteryFullLifeTime", U32)]

    def cpu_percent(prev, cur):
        """Busy share between two (idle, kernel, user) readings of GetSystemTimes; kernel time includes idle time."""
        di, dk, du = (c - p for c, p in zip(cur, prev))
        total = dk + du
        if total <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * (1 - di / total)))

    def battery(st):
        """(percent or None, plugged in) from a SYSTEM_POWER_STATUS; (None, True) on a PC without a battery."""
        if st.BatteryFlag & 128 or st.BatteryLifePercent > 100:
            return None, True
        return int(st.BatteryLifePercent), st.ACLineStatus == 1

    class Reader:
        """Reads the numbers from Windows. On any other system every value is None (previews and checks do not need it)."""
        def __init__(self):
            self.k, self.prev = None, None
            self.drive = (os.environ.get("SystemDrive") or "C:") + "\\"
            try:
                k = ctypes.WinDLL("kernel32", use_last_error=True)
                P = ctypes.POINTER
                k.GetSystemTimes.argtypes = [P(FILETIME), P(FILETIME), P(FILETIME)]
                k.GetSystemTimes.restype = ctypes.c_int
                k.GlobalMemoryStatusEx.argtypes = [P(MEMORYSTATUSEX)]
                k.GlobalMemoryStatusEx.restype = ctypes.c_int
                k.GetTickCount64.argtypes = []
                k.GetTickCount64.restype = U64                     # the default (a 32-bit int) would cut the value off
                k.GetSystemPowerStatus.argtypes = [P(SYSTEM_POWER_STATUS)]
                k.GetSystemPowerStatus.restype = ctypes.c_int
                self.k = k
            except (AttributeError, OSError):
                pass
        def _times(self):
            i, k, u = FILETIME(), FILETIME(), FILETIME()
            if not self.k.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
                return None
            return tuple((f.hi << 32) | f.lo for f in (i, k, u))
        def sample(self):
            out = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
            if not self.k:
                return out
            try:
                cur = self._times()
                if cur and self.prev:
                    out["cpu"] = cpu_percent(self.prev, cur)
                self.prev = cur or self.prev
                m = MEMORYSTATUSEX()
                m.dwLength = ctypes.sizeof(m)                      # the call fails unless the size is filled in first
                if self.k.GlobalMemoryStatusEx(ctypes.byref(m)):
                    out["mem"] = float(m.dwMemoryLoad)
                out["up"] = int(self.k.GetTickCount64() // 1000)
                st = SYSTEM_POWER_STATUS()
                if self.k.GetSystemPowerStatus(ctypes.byref(st)):
                    out["bat"], out["plugged"] = battery(st)
            except Exception:
                pass
            try:
                d = shutil.disk_usage(self.drive)
                out["disk"] = 100.0 * d.used / d.total if d.total else None
            except OSError:
                pass
            return out

    def fmt_up(secs):
        d, r = divmod(int(secs), 86400)
        return "%dD %02dH" % (d, r // 3600) if d else "%02dH %02dM" % (r // 3600, r % 3600 // 60)

    class App:
        def __init__(self, persist=True, reader=None):
            self.persist = persist
            d = {"page": 0}
            self.s = load_settings(d) if persist else d
            self.s["page"] = 1 if self.s["page"] else 0
            self.reader = reader or Reader()
            self.lock = threading.Lock()
            self.last = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
            self.hist = collections.deque(maxlen=HISTORY)
            self.hint_until = time.monotonic() + 8
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self): pass
        def tick(self):
            s = self.reader.sample()
            with self.lock:
                self.last = s
                if s["cpu"] is not None:
                    self.hist.append(int(round(s["cpu"])))
        def _run(self):
            while True:
                self.tick()
                time.sleep(1.0)
        def on_key(self, key):
            if key == "F9":
                self.s["page"] ^= 1
                if self.persist:
                    save_settings(self.s)
            self.hint_until = time.monotonic() + 5
        def snapshot(self):
            with self.lock:
                s, hist = dict(self.last), tuple(self.hist)
            pct = lambda v: None if v is None else int(round(v))
            return dict(page=self.s["page"], cpu=pct(s["cpu"]), mem=pct(s["mem"]), disk=pct(s["disk"]),
                        up="" if s["up"] is None else fmt_up(s["up"]), bat=s["bat"], plugged=s["plugged"], hist=hist,
                        drive=self.reader.drive[:2].upper(), hint=time.monotonic() < self.hint_until)

    def attention(s):
        """Inside the carousel: come to the front when the CPU has been at 90 % or more for ten seconds."""
        h = s["hist"]
        return len(h) >= 10 and min(h[-10:]) >= 90

    CPU_C, RAM_C, DISK_C = SYS_PINK, SYS_GREEN, SYS_CYAN

    def load_col(v):
        return SYS_GREEN if v < 60 else SYS_ORANGE if v < 85 else SYS_RED

    def dim(c):
        return tuple(v // 5 for v in c)

    def history(cv, hist, y0, h):
        """The last minute of CPU load: one thin rounded bar per sample, newest on the right."""
        hist = hist[-HISTORY:]
        for i, v in enumerate(hist):
            x = R - 2 * (len(hist) - i) + 1
            ph = max(1, int(h * v / 100 + 0.5))
            cv.rect(x, y0 + h - ph, 1, ph, load_col(v))

    def render(s):
        cv = Canvas()
        if s["page"] == 0:                                         # three rings and their numbers
            cx, cy = L + 28, 34
            rows = (("CPU", s["cpu"], CPU_C, 27), ("RAM", s["mem"], RAM_C, 20), (s["drive"], s["disk"], DISK_C, 13))
            for i, (name, v, col, r) in enumerate(rows):
                cv.ring(cx, cy, r, 5.5, dim(col))
                if v:
                    cv.ring(cx, cy, r, 5.5, col, v / 100.0)
                y = 4 + i * 21
                draw_smooth(cv, name, L + 64, y, 7, col, 0.17)
                draw_smooth(cv, "--" if v is None else "%d%%" % v, L + 64, y + 9, 10, LABEL if v is not None else GRAY2, 0.16)
            if s["hint"]:
                draw_smooth(cv, "F9 BIG CPU", L, 67, 7, LABEL2, 0.15)
            else:
                draw_smooth(cv, "UP " + (s["up"] or "--"), L, 67, 7, LABEL2, 0.15)
                if s["bat"] is not None:
                    low = not s["plugged"] and s["bat"] <= 20
                    rsmooth(cv, "%s %d%%" % ("AC" if s["plugged"] else "BAT", s["bat"]), R, 67, 7,
                            SYS_RED if low else LABEL2, 0.15)
            history(cv, s["hist"], 77, 9)
        else:                                                      # one big ring for the CPU
            header(cv, "CPU", CPU_C, "F9 OVERVIEW" if s["hint"] else ("RAM --" if s["mem"] is None else "RAM %d%%" % s["mem"]))
            col = GRAY2 if s["cpu"] is None else load_col(s["cpu"])
            cv.ring(CX, 43, 27, 6, dim(col) if s["cpu"] is not None else GRAY5)
            if s["cpu"]:
                cv.ring(CX, 43, 27, 6, col, s["cpu"] / 100.0)
            t = "--" if s["cpu"] is None else str(s["cpu"])
            size = 20 if len(t) < 3 else 16
            csmooth(cv, t, 43 - size // 2, size, LABEL, 0.16)
            csmooth(cv, "%", 43 + size // 2 + 3, 7, LABEL2, 0.16)
            history(cv, s["hist"], 77, 9)
        return cv

    class FakeReader:
        drive = "C:\\"
        def __init__(self, rows): self.rows = list(rows)
        def sample(self): return self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]

    def _demo(cpu, mem, disk, up, bat, plugged, wave):
        a = App(persist=False, reader=FakeReader([dict(cpu=float(c), mem=mem, disk=disk, up=up, bat=bat, plugged=plugged)
                                                  for c in wave + [cpu]]))
        for _ in range(len(wave) + 1):
            a.tick()
        a.hint_until = 0
        return a

    def previews():
        calm = [8 + (i * 7) % 13 + (22 if i % 17 == 9 else 0) for i in range(57)]
        busy = [min(100, 35 + (i * 11) % 40 + (30 if 20 < i < 44 else 0)) for i in range(57)]
        one = _demo(12, 43.0, 61.0, 277_400, None, True, calm).snapshot()
        b = _demo(93, 78.0, 61.0, 277_460, None, True, busy)
        b.s["page"] = 1
        two = b.snapshot()
        three = _demo(37, 58.0, 82.0, 15_300, 18, False, calm[20:] + busy[:20]).snapshot()
        return [("1_overview.png", one), ("2_cpu.png", two), ("3_laptop.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("structure sizes match Windows", (ctypes.sizeof(FILETIME), ctypes.sizeof(MEMORYSTATUSEX),
                                                ctypes.sizeof(SYSTEM_POWER_STATUS)), (8, 64, 12))
        check("field offsets", (MEMORYSTATUSEX.ullTotalPhys.offset, MEMORYSTATUSEX.ullAvailPhys.offset,
                                SYSTEM_POWER_STATUS.BatteryLifePercent.offset, SYSTEM_POWER_STATUS.BatteryLifeTime.offset),
              (8, 16, 2, 4))
        # 4 cores for 1 s = 40,000,000 ticks of 100 ns; 30,000,000 of them idle -> 25 % busy
        check("cpu share", cpu_percent((100, 500, 300), (100 + 30_000_000, 500 + 32_000_000, 300 + 8_000_000)), 25.0)
        check("no time passed", cpu_percent((1, 2, 3), (1, 2, 3)), None)
        check("never outside 0..100", cpu_percent((0, 0, 0), (50, 40, 0)), 0.0)
        st = SYSTEM_POWER_STATUS(1, 8, 87, 0, 0xFFFFFFFF, 0xFFFFFFFF)
        check("charging laptop", battery(st), (87, True))
        check("on battery", battery(SYSTEM_POWER_STATUS(0, 1, 42, 0, 5400, 0)), (42, False))
        check("desktop: no battery", battery(SYSTEM_POWER_STATUS(1, 128, 255, 0, 0, 0)), (None, True))
        check("unknown charge", battery(SYSTEM_POWER_STATUS(1, 0, 255, 0, 0, 0)), (None, True))
        check("uptime text", [fmt_up(s) for s in (59, 3 * 3600 + 5 * 60, 86400 * 3 + 4 * 3600 + 59)], ["00H 00M", "03H 05M", "3D 04H"])
        a = _demo(12, 43.0, 61.0, 277_400, None, True, [5.0, 99.6])
        s = a.snapshot()
        check("snapshot", (s["cpu"], s["mem"], s["disk"], s["up"], s["bat"], s["hist"], s["drive"]),
              (12, 43, 61, "3D 05H", None, (5, 100, 12), "C:"))
        a.on_key("F9")
        check("page", a.snapshot()["page"], 1)
        if os.name != "nt":                                       # away from Windows nothing is read and nothing breaks
            r = Reader()
            e = App(persist=False, reader=r)
            e.tick()
            es = e.snapshot()
            check("no readings away from Windows", (r.k, es["cpu"], es["mem"], es["up"], es["hist"]), (None, None, None, "", ()))
            render(es); render(dict(es, page=1))
        else:                                                     # on Windows: two real readings a moment apart
            r = Reader(); r.sample(); time.sleep(0.3); live = r.sample()
            check("live readings are in range", all(live[k] is not None and 0 <= live[k] <= 100 for k in ("cpu", "mem", "disk"))
                  and live["up"] > 0, True)
        for _, sn in previews():
            render(sn)
        print("sysmon sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_timer():
    APP = "timer"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79,)

    class App:
        def __init__(self, clock=time.monotonic, persist=True):
            self.clock, self.persist = clock, persist
            d = {"mode": 0, "preset": 5}                 # mode 0 = stopwatch, 1 = timer; preset in minutes
            self.s = load_settings(d) if persist else d
            self.s["mode"] = 1 if self.s["mode"] else 0
            self.s["preset"] = max(1, min(180, self.s["preset"]))
            self._reset()
        def start(self): pass
        def stop(self): pass
        def _reset(self):
            self.running, self.acc, self.t0 = False, 0.0, 0.0     # acc = seconds counted before the current run
            self.laps, self.total = [], self.s["preset"] * 60.0
            self.rang = False
        def _elapsed(self):
            return self.acc + (self.clock() - self.t0 if self.running else 0.0)
        def on_key(self, key):
            timer = self.s["mode"] == 1
            if key == "F9":
                if self.running:
                    self.acc, self.running = self._elapsed(), False
                else:
                    self.t0, self.running = self.clock(), True
            elif key == "F10":
                if not timer:
                    if self.running:
                        self.laps.append(self._elapsed())
                elif self._elapsed() < self.total:                # still counting down (or not started): one more minute
                    self.total = min(self.total + 60, 180 * 60.0)
                    if not self.running and self.acc == 0:
                        self.s["preset"] = int(self.total // 60)
            elif key == "F11":
                if not self.running and self.acc == 0 and not self.laps:
                    self.s["mode"] = 0 if timer else 1
                self._reset()
            if self.persist and key in ("F10", "F11"):
                save_settings(self.s)
        def snapshot(self):
            e = self._elapsed()
            if self.s["mode"] == 0:
                return dict(mode=0, secs=int(e), running=self.running, laps=[int(x) for x in self.laps[-2:]],
                            nlaps=len(self.laps), ready=not self.running and e == 0, flash=False, frac=0.0)
            left = self.total - e
            if left <= 0 and not self.rang:
                self.rang = True
                beep((880, 180), (1175, 180), (1568, 260), (880, 180), (1175, 180), (1568, 260))
            over = max(0.0, -left)
            return dict(mode=1, secs=int(left + 0.999) if left > 0 else int(over), running=self.running, laps=[], nlaps=0,
                        ready=not self.running and e == 0, done=left <= 0, total=int(self.total),
                        flash=left <= 0 and over < 10 and int(over * 2) % 2 == 0, ringing=left <= 0 and over < 30,
                        frac=max(0.0, min(1.0, e / self.total)))

    def attention(s):
        """Inside the carousel: come to the front for half a minute when the timer ends."""
        return bool(s.get("ringing"))

    def fmt(secs):
        h, r = divmod(secs, 3600)
        return "%d:%02d:%02d" % (h, r // 60, r % 60) if h else "%02d:%02d" % (r // 60, r % 60)

    STOPW, TIMER = SYS_CYAN, SYS_ORANGE

    def big_time(cv, t, y, h, fg, sub):
        """The time as large as fits, centred in the band of h pixels below y. A leading + (time since the end) stays small."""
        digits = t.lstrip("+")
        lead = 11 if digits != t else 0
        size = fit_size(digits, R - L + 1 - lead, [z for z in (32, 30, 28, 26, 24, 22, 20, 18) if z <= h - 4], 0.16)
        x, y = CX - (smooth_width(digits, size, 0.16) + lead) // 2, y + (h - size) // 2
        if lead:
            draw_smooth(cv, "+", x, y + size // 2 - 7, 12, sub, 0.17)
        draw_smooth(cv, digits, x + lead, y, size, fg, 0.16)

    def render(s):
        cv = Canvas()
        col = STOPW if s["mode"] == 0 else TIMER
        fg, sub = LABEL, LABEL2
        if s["flash"]:                                             # the alert: the page's colour all over, text in black
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
            fg = sub = col = BLACK
        state = "DONE" if s.get("done") else "RUN" if s["running"] else "READY" if s["ready"] else "PAUSED"
        header(cv, "STOPWATCH" if s["mode"] == 0 else "TIMER", col, state, SYS_ORANGE if state == "PAUSED" else sub)
        t = fmt(s["secs"])
        if s["mode"] == 0:
            big_time(cv, t, 12, 33 if s["laps"] else 63, fg, sub)  # alone it sits in the middle; laps push it up
            n = s["nlaps"] - len(s["laps"])
            for i, lap in enumerate(s["laps"]):                    # the last two laps, each on its card
                y = 45 + i * 16
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 14, 5, GRAY6)
                draw_smooth(cv, "LAP %d" % (n + i + 1), L + 3, y + 3, 8, LABEL2, 0.15)
                rsmooth(cv, fmt(lap), R - 3, y + 2, 9, LABEL, 0.16)
            hint = "F9 GO  F11 MODE" if s["ready"] else "F9 STOP  F10 LAP" if s["running"] else "F9 GO  F11 RESET"
        else:
            big_time(cv, "+" + t if s.get("done") else t, 12, 34, fg, sub)
            bar(cv, L, 50, R - L + 1, 6, s["frac"], col, BLACK if s["flash"] else tuple(v // 5 for v in col))
            draw_smooth(cv, "OF " + fmt(s["total"]), L, 61, 8, sub, 0.15)
            rsmooth(cv, "%d%%" % int(s["frac"] * 100), R, 61, 8, sub, 0.15)
            hint = "F9 GO  F10 +1 MIN" if s["ready"] else "F11 RESET" if s.get("done") else \
                "F9 STOP  F10 +1 MIN" if s["running"] else "F9 GO  F11 RESET"
        footer(cv, hint, sub if s["flash"] else GRAY2 if s["running"] else GRAY1)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def previews():
        c = FakeClock(); a = App(c, persist=False)
        a.on_key("F9"); c.t += 83; a.on_key("F10"); c.t += 126; a.on_key("F10"); c.t += 45.5
        one = a.snapshot()
        a = App(c, persist=False); a.on_key("F11"); a.on_key("F9"); c.t += 107
        two = a.snapshot()
        c.t += 5 * 60 - 107 + 4.2
        a.rang = True                                   # a preview must not try to beep
        three = a.snapshot()
        return [("1_stopwatch.png", one), ("2_timer.png", two), ("3_done.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        c = FakeClock(); a = App(c, persist=False)
        check("ready", (a.snapshot()["ready"], a.snapshot()["secs"]), (True, 0))
        a.on_key("F9"); c.t += 61.4
        check("counts up", a.snapshot()["secs"], 61)
        a.on_key("F10"); c.t += 10; a.on_key("F9"); c.t += 500
        s = a.snapshot()
        check("pause holds the time", (s["secs"], s["running"], s["laps"]), (71, False, [61]))
        a.on_key("F9"); c.t += 3600
        check("hours", fmt(a.snapshot()["secs"]), "1:01:11")
        a.on_key("F11")
        check("reset keeps the mode", (a.s["mode"], a.snapshot()["secs"], a.snapshot()["ready"]), (0, 0, True))
        a.on_key("F11")
        check("second reset switches to the timer", a.s["mode"], 1)
        a.on_key("F10"); a.on_key("F10")
        check("preset grows by minutes", (a.s["preset"], a.snapshot()["secs"]), (7, 420))
        a.on_key("F9"); c.t += 0.2
        check("rounds up while counting down", a.snapshot()["secs"], 420)
        c.t += 418.9
        check("last second", (a.snapshot()["secs"], a.snapshot().get("done")), (1, False))
        a.rang = True; c.t += 1.0
        s = a.snapshot()
        check("done", (s["done"], s["secs"]), (True, 0))
        c.t += 75
        check("keeps counting after the end", fmt(a.snapshot()["secs"]), "01:15")
        a.on_key("F10")
        check("no extra minute once it has ended", a.snapshot()["done"], True)
        a.on_key("F11")
        check("reset restores the preset", (a.snapshot()["secs"], a.s["preset"]), (420, 7))
        for _, sn in previews():
            render(sn)
        print("timer sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_countdown():
    APP = "countdown"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79, 0x7A)
    LABELS = ("EVENT", "NEW YEAR", "BIRTHDAY", "HOLIDAY", "TRIP", "DEADLINE", "LAUNCH", "EXAM", "WEDDING", "PARTY",
              "PAYDAY", "GAME DAY", "MOVE", "MEETING", "CONCERT", "WEEKEND", "RELEASE", "VISIT")
    FIELDS = ("", "LABEL", "YEAR", "MONTH", "DAY", "HOUR", "MINUTE")
    MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    SLOTS = 3

    def defaults(now):
        a, b = now + datetime.timedelta(days=30), now + datetime.timedelta(days=90)
        return [[1, now.year + 1, 1, 1, 0, 0], [0, a.year, a.month, a.day, 9, 0], [4, b.year, b.month, b.day, 9, 0]]

    def valid(e):
        """An event is [label index, year, month, day, hour, minute] and must be a real date."""
        try:
            if len(e) != 6 or any(type(v) is not int for v in e) or not 0 <= e[0] < len(LABELS):
                return False
            datetime.datetime(*e[1:])
            return 1970 <= e[1] <= 2999
        except (TypeError, ValueError):
            return False

    class App:
        def __init__(self, now=datetime.datetime.now, persist=True):
            self.now, self.persist = now, persist
            d = {"events": [], "sel": 0}
            s = load_settings(d) if persist else d
            evs = [list(e) for e in s["events"] if valid(e)]
            self.events = evs[:SLOTS] if len(evs) >= SLOTS else defaults(now())
            self.sel = s["sel"] % SLOTS
            self.cursor, self.edit_until = 0, 0.0
            self.hint_until = time.monotonic() + 8
            self.armed = [self._left(i) > 0 for i in range(SLOTS)]    # still ahead: beep when it arrives
        def start(self): pass
        def stop(self): pass
        def _left(self, i):
            return (datetime.datetime(*self.events[i][1:]) - self.now()).total_seconds()
        def on_key(self, key):
            step = 1 if key == "F10" else -1
            e = self.events[self.sel]
            if key == "F9":
                self.cursor = (self.cursor + 1) % len(FIELDS)
            elif self.cursor == 0:
                self.sel = (self.sel + step) % SLOTS
            else:
                c = self.cursor
                if c == 1: e[0] = (e[0] + step) % len(LABELS)
                elif c == 2: e[1] = max(1970, min(2999, e[1] + step))
                elif c == 3: e[2] = (e[2] - 1 + step) % 12 + 1
                elif c == 4: e[3] = (e[3] - 1 + step) % calendar.monthrange(e[1], e[2])[1] + 1
                elif c == 5: e[4] = (e[4] + step) % 24
                elif c == 6: e[5] = (e[5] // 5 * 5 + 5 * step) % 60
                e[3] = min(e[3], calendar.monthrange(e[1], e[2])[1])     # 31 January -> February keeps a real date
                self.armed[self.sel] = self._left(self.sel) > 0
            self.edit_until = time.monotonic() + 20
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings({"events": self.events, "sel": self.sel})
        def snapshot(self):
            if self.cursor and time.monotonic() > self.edit_until:
                self.cursor = 0                                    # stop setting after 20 s without a key
            e = self.events[self.sel]
            base = dict(label=LABELS[e[0]], pos=self.sel + 1, cursor=self.cursor)
            if self.cursor:
                return dict(base, y=e[1], mo=e[2], d=e[3], hh=e[4], mi=e[5])
            left = self._left(self.sel)
            if left <= 0 and self.armed[self.sel]:
                self.armed[self.sel] = False
                beep((1047, 200), (1319, 200), (1568, 200), (2093, 400))
            a = abs(left)
            days, rem = int(a // 86400), int(a % 86400)
            if days:
                big, unit, line = str(days), "DAY" if days == 1 else "DAYS", "%02dH %02dM" % (rem // 3600, rem % 3600 // 60)
            elif a >= 3600:
                big, unit, line = "%02d:%02d" % (rem // 3600, rem % 3600 // 60), "HOURS  MIN", ""
            else:
                big, unit, line = "%02d:%02d" % (rem // 60, rem % 60), "MIN  SEC", ""
            return dict(base, big=big, unit=unit + (" AGO" if left <= 0 else ""), line=line, past=left <= 0,
                        when="%02d %s %d %02d:%02d" % (e[3], MON[e[2] - 1], e[1], e[4], e[5]),
                        flash=-10 < left <= 0 and int(-left * 2) % 2 == 0, due=-30 < left <= 0,
                        hint=time.monotonic() < self.hint_until)

    ACCENT, PAST = SYS_PINK, SYS_CYAN                              # still ahead; over and counting up
    CARD_H = 17

    def attention(s):
        """Inside the carousel: come to the front for half a minute when the moment arrives."""
        return bool(s.get("due"))

    def field(cv, txt, x, y, w, active):
        """One value of the setting screen on its rounded card; the one being set is filled with the accent."""
        cv.rrect(x, y, w, CARD_H, 5, ACCENT if active else GRAY6)
        size = fit_size(txt, w - 8, (11, 10, 9, 8), 0.16)
        tw = smooth_width(txt, size, 0.16)
        draw_smooth(cv, txt, x + (w - tw + 1) // 2, y + (CARD_H - size) // 2, size, BLACK if active else LABEL, 0.16)

    def render(s):
        cv = Canvas()
        pos = "%d/%d" % (s["pos"], SLOTS)
        if s["cursor"]:                                            # setting a value: label, date and time on cards
            c, x, w = s["cursor"], X0 + 1, X1 - X0 - 1
            header(cv, "SET " + FIELDS[c], ACCENT, pos)
            field(cv, s["label"], x, 14, w, c == 1)
            field(cv, str(s["y"]), x, 34, 45, c == 2)
            field(cv, MON[s["mo"] - 1], x + 48, 34, 41, c == 3)
            field(cv, "%02d" % s["d"], x + 92, 34, 25, c == 4)
            field(cv, "%02d" % s["hh"], x, 54, 54, c == 5)
            field(cv, "%02d" % s["mi"], x + 63, 54, 54, c == 6)
            cv.dot(CX + 0.5, 60, 1.2, LABEL2); cv.dot(CX + 0.5, 65, 1.2, LABEL2)
            footer(cv, "F9 NEXT  F10 +  F11 -")
            return cv
        fg, sub = LABEL, LABEL2
        acc = PAST if s["past"] and not s["due"] else ACCENT       # the alert keeps the page's colour while it lasts
        if s["flash"]:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            fg = sub = acc = BLACK
        header(cv, s["label"], acc, pos, sub)
        if s["line"]:                                              # days, with the hours and minutes below
            size = fit_size(s["big"], R - L + 1, (30, 26, 22, 18), 0.17)
            csmooth(cv, s["big"], 13 + (30 - size) // 2, size, fg, 0.17)
            csmooth(cv, s["unit"], 47, 8, acc, 0.17)
            csmooth(cv, s["line"], 60, 11, fg, 0.16)
        else:                                                      # the last day: hours:minutes, then minutes:seconds
            size = fit_size(s["big"], R - L + 1, (32, 30, 28), 0.17)
            x = CX - smooth_width(s["big"], size, 0.17) // 2
            draw_smooth(cv, s["big"], x, 17, size, fg, 0.17)
            pair = smooth_width("00", size, 0.17)                  # each unit sits under its two digits
            for name, cx in zip(s["unit"].split("  "), (x + pair / 2.0, x + smooth_width(s["big"], size, 0.17) - pair / 2.0)):
                csmooth(cv, name, 56, 8, acc, 0.17, cx)
        footer(cv, "F9 SET  F10/F11 NEXT" if s["hint"] else s["when"], sub if s["flash"] else GRAY1)
        return cv

    def previews():
        D = datetime.datetime
        a = App(lambda: D(2026, 12, 2, 14, 32), persist=False)
        a.hint_until = 0
        one = a.snapshot()
        a.on_key("F10"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
        two = a.snapshot()
        b = App(lambda: D(2026, 12, 31, 16, 28), persist=False)
        b.hint_until = 0
        three = b.snapshot()
        return [("1_days.png", one), ("2_set.png", two), ("3_last_day.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        t = [D(2026, 12, 2, 14, 32)]
        a = App(lambda: t[0], persist=False)
        a.armed = [False] * SLOTS                                  # never beep from the checks
        s = a.snapshot()
        check("default is next New Year", (s["label"], s["big"], s["unit"], s["line"]), ("NEW YEAR", "29", "DAYS", "09H 28M"))
        check("target text", s["when"], "01 JAN 2027 00:00")
        t[0] = D(2026, 12, 31, 16, 28); s = a.snapshot()
        check("last day", (s["big"], s["unit"]), ("07:32", "HOURS  MIN"))
        t[0] = D(2026, 12, 31, 23, 58, 30); s = a.snapshot()
        check("last hour", (s["big"], s["unit"]), ("01:30", "MIN  SEC"))
        t[0] = D(2027, 1, 1, 0, 0, 4); s = a.snapshot()
        check("just passed", (s["big"], s["unit"], s["past"], s["flash"]), ("00:04", "MIN  SEC AGO", True, True))
        t[0] = D(2027, 1, 3, 5, 0); s = a.snapshot()
        check("days ago", (s["big"], s["unit"]), ("2", "DAYS AGO"))
        a.on_key("F10")
        check("next slot", a.sel, 1)
        a.events[1] = [0, 2027, 1, 31, 9, 0]
        for _ in range(3): a.on_key("F9")                          # label, year, month
        a.on_key("F10")
        check("31 January + 1 month is clamped", a.events[1][1:4], [2027, 2, 28])
        a.on_key("F9"); a.on_key("F10")
        check("day wraps inside the month", a.events[1][3], 1)
        a.on_key("F9"); a.on_key("F11")
        check("hour wraps", a.events[1][4], 8)
        a.on_key("F9"); a.on_key("F11")
        check("minute steps by five", a.events[1][5], 55)
        a.on_key("F9")
        check("back to view", a.cursor, 0)
        a.on_key("F9"); a.edit_until = 0
        check("setting times out", a.snapshot()["cursor"], 0)
        check("valid()", [valid(x) for x in ([0, 2027, 2, 30, 0, 0], [99, 2027, 1, 1, 0, 0], [0, 2027, 1, 1, 0], "x",
                                              [0, 2027, 1, 1, 0, 0])], [False, False, False, False, True])
        for _, sn in previews():
            render(sn)
        print("countdown sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_crypto():
    APP = "crypto"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    COINS = [("BTC", "bitcoin"), ("ETH", "ethereum"), ("SOL", "solana"), ("XRP", "ripple"), ("BNB", "binancecoin"),
             ("DOGE", "dogecoin"), ("ADA", "cardano"), ("TRX", "tron"), ("LTC", "litecoin"), ("DOT", "polkadot")]
    FIATS = ("usd", "eur", "gbp", "jpy")
    POLL_S = 120
    GECKO = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=%s&ids=%s&sparkline=true"
             "&price_change_percentage=24h")

    def parse_markets(j):
        """CoinGecko /coins/markets -> {coin id: (price, 24 h change in % or None, last 24 hourly prices)}."""
        out = {}
        for x in j:
            if x.get("current_price") is None:
                continue
            hist = [float(p) for p in ((x.get("sparkline_in_7d") or {}).get("price") or []) if p is not None][-24:]
            chg = x.get("price_change_percentage_24h")
            out[x["id"]] = (float(x["current_price"]), None if chg is None else float(chg), hist)
        return out

    def parse_coinbase(stats, candles):
        """Coinbase Exchange product stats + hourly candles [time, low, high, open, close, volume] -> the same tuple."""
        last, opened = float(stats["last"]), float(stats["open"])
        hist = [float(c[4]) for c in sorted(candles)[-24:]]
        return last, ((last - opened) / opened * 100 if opened else None), hist

    def fmt_price(p):
        a = abs(p)
        if a >= 1000: return "{:,.0f}".format(p)
        if a >= 1: return "%.2f" % p
        if a >= 0.01: return "%.4f" % p
        return "%.6f" % p

    SP_H = 28                                                    # chart height in pixels
    def chart_ys(vals):
        """Scale a price series to pixel rows (0 = top of the chart)."""
        if len(vals) < 2:
            return []
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"coin": 0, "fiat": "usd"}
            self.s = load_settings(d) if persist else d
            self.s["coin"] %= len(COINS)
            if self.s["fiat"] not in FIATS: self.s["fiat"] = "usd"
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def _fetch(self):
            fiat, (sym, cid) = self.s["fiat"], COINS[self.s["coin"]]
            try:
                coins = parse_markets(http_json(GECKO % (fiat, ",".join(c[1] for c in COINS))))
                if not coins:
                    raise ValueError("empty answer")
                return dict(fiat=fiat, coins=coins, src="COINGECKO")
            except Exception:
                if fiat != "usd":
                    raise
                base = "https://api.exchange.coinbase.com/products/%s-USD/" % sym
                return dict(fiat=fiat, coins={cid: parse_coinbase(http_json(base + "stats"),
                                                                  http_json(base + "candles?granularity=3600"))},
                            src="COINBASE")
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["coin"] = (self.s["coin"] + (1 if key == "F9" else -1)) % len(COINS)
            elif key == "F11":
                self.s["fiat"] = FIATS[(FIATS.index(self.s["fiat"]) + 1) % len(FIATS)]
            self.hint_until = time.monotonic() + 5
            data = self.poller.get()[0]
            if key == "F11" or not data or COINS[self.s["coin"]][1] not in data["coins"]:
                self.poller.poke()                                 # nothing on hand for what is now on screen
            if self.persist:
                save_settings(self.s)
        def view(self, data, at, err, now):
            sym, cid = COINS[self.s["coin"]]
            base = dict(sym=sym, pos=self.s["coin"] + 1, fiat=self.s["fiat"].upper(), err=err,
                        hint=time.monotonic() < self.hint_until)
            if not data or data["fiat"] != self.s["fiat"] or cid not in data["coins"]:
                return dict(base, wait=True)
            price, chg, hist = data["coins"][cid]
            return dict(base, wait=False, price=fmt_price(price), chg=None if chg is None else round(chg, 2),
                        ys=chart_ys(hist), old=now - at > 5 * POLL_S, src=data["src"])
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    ACCENT = SYS_ORANGE
    HINT = "F9/F10 COIN  F11 CUR"

    def trend(chg, unknown):
        """Green for up, red for down, the given gray when the change is not known."""
        return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

    def pct(chg, unit="%"):
        """The change with its sign, -- when it is not known."""
        return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

    def waiting(cv, err, source, hint):
        """Until the first prices arrive: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            lines = wrap_text(words, 19)[:2]
            y = 24 if len(lines) < 2 else 18
            csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
            for i, ln in enumerate(lines):
                size = fit_size(ln, R - L + 1, (8, 7))
                while smooth_width(ln, size) > R - L + 1:          # last resort for one very long word
                    ln = ln[:-1]
                csmooth(cv, ln, y + 18 + i * 11, size, LABEL2)
            csmooth(cv, "RETRYING", y + 21 + len(lines) * 11, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, source, 50, 7, GRAY2)
        footer(cv, hint)

    def big_number(cv, t):
        """The one big number of the page, at the largest size that fits the width."""
        size = fit_size(t, R - L + 1, range(20, 9, -1), 0.17)
        draw_smooth(cv, t, L, 33 - size, size, LABEL, 0.17)

    def change_pill(cv, chg, tag, tag_color=LABEL2):
        """Under the number: the change as a rounded tag (black on green or red), and a word about it on the right."""
        t = pct(chg)
        cv.rrect(L, 37, smooth_width(t, 8, 0.17) + 10, 12, 6, trend(chg, GRAY5))
        draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
        rsmooth(cv, tag, R, 39, 8, tag_color, 0.14)

    def draw_chart(cv, ys, level, col):
        """The last 24 hours as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
        y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
        if level is not None:
            for x in range(L, R, 4):
                cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
        pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
        cv.polyline(pts, 1.5, col)
        cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

    def render(s):
        cv = Canvas()
        header(cv, s["sym"], ACCENT, s["fiat"])
        if s["wait"]:
            waiting(cv, s["err"], "COINGECKO", HINT)
            return cv
        big_number(cv, s["price"])
        change_pill(cv, s["chg"], "OLD" if s["old"] else "24H", SYS_ORANGE if s["old"] else LABEL2)
        if len(s["ys"]) >= 2:                                      # the dotted line is the level 24 hours ago
            draw_chart(cv, s["ys"], s["ys"][0], trend(s["chg"], GRAY1))
        else:
            csmooth(cv, "NO CHART", 59, 7, GRAY2)
        if s["hint"]:
            footer(cv, HINT)
        else:
            draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
            rsmooth(cv, "%d/%d" % (s["pos"], len(COINS)), R, 77, 7, GRAY2)
        return cv

    # the shape of real answers (trimmed), used by the previews and the checks
    SAMPLE = [
        {"id": "bitcoin", "symbol": "btc", "current_price": 60112, "price_change_percentage_24h": -0.48665,
         "sparkline_in_7d": {"price": [60480 - 9 * i + 140 * ((i * 7) % 5 - 2) for i in range(60)]}},
        {"id": "ethereum", "symbol": "eth", "current_price": 1668.6, "price_change_percentage_24h": 2.3149,
         "sparkline_in_7d": {"price": [1630 + 0.9 * i + 6 * ((i * 3) % 7 - 3) for i in range(60)]}},
        {"id": "dogecoin", "symbol": "doge", "current_price": 0.08412, "price_change_percentage_24h": None,
         "sparkline_in_7d": {"price": [0.084, None, 0.0845]}},
        {"id": "tron", "symbol": "trx", "current_price": None},
    ]

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = dict(fiat="usd", coins=parse_markets(SAMPLE), src="COINGECKO")
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(coin=1).view(data, 1000.0, "", 1000.0)
        yen = dict(fiat="jpy", coins={"bitcoin": (9612455.0, 1.07, [9.50e6 + 2.1e4 * ((i * 5) % 9) + 4500 * i for i in range(24)])},
                   src="COINGECKO")
        three = _app(fiat="jpy").view(yen, 1000.0, "", 1000.0)
        return [("1_btc.png", one), ("2_eth.png", two), ("3_yen.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        m = parse_markets(SAMPLE)
        check("coins parsed, the one without a price is skipped", sorted(m), ["bitcoin", "dogecoin", "ethereum"])
        check("btc", (m["bitcoin"][0], round(m["bitcoin"][1], 2), len(m["bitcoin"][2])), (60112.0, -0.49, 24))
        check("gaps in the history are dropped", m["dogecoin"], (0.08412, None, [0.084, 0.0845]))
        cb = parse_coinbase({"open": "60474.36", "high": "61435.11", "low": "59450.45", "last": "59986.53"},
                            [[1796184000, 59751.9, 59909.85, 59787.76, 59902.05, 37.1],
                             [1796176800, 59530.42, 60054.19, 59645.24, 59723.33, 364.5],
                             [1796180400, 59450.45, 59895.28, 59723.58, 59787.76, 305.6]])
        check("coinbase fallback, oldest candle first", (cb[0], round(cb[1], 2), cb[2]),
              (59986.53, -0.81, [59723.33, 59787.76, 59902.05]))
        check("price formats", [fmt_price(p) for p in (60112, 9612455, 1668.6, 72.58, 0.08412, 0.00001234)],
              ["60,112", "9,612,455", "1,669", "72.58", "0.0841", "0.000012"])
        check("chart scaling", chart_ys([1, 2, 3]), [27, 14, 0])
        check("flat chart", chart_ys([5, 5]), [27, 27])
        a = _app()
        data = dict(fiat="usd", coins=m, src="COINGECKO")
        v = a.view(data, 1000.0, "", 1000.0)
        check("card", (v["sym"], v["price"], v["chg"], v["wait"], v["old"]), ("BTC", "60,112", -0.49, False, False))
        a.on_key("F10")
        check("previous wraps to the last coin and waits for its data",
              (a.s["coin"], a.view(data, 1000.0, "", 1000.0)["wait"]), (9, True))
        a.on_key("F9"); a.on_key("F9")
        check("next", COINS[a.s["coin"]][0], "ETH")
        a.on_key("F11")
        check("another currency waits for its own prices", (a.s["fiat"], a.view(data, 1000.0, "", 1000.0)["wait"]), ("eur", True))
        check("old data is flagged", _app().view(data, 1000.0, "", 1000.0 + 6 * POLL_S)["old"], True)
        for _, sn in previews() + [("", v), ("", dict(v, hint=True, old=True)), ("", a.view(None, 0.0, "HTTPError", 0.0)),
                                   ("", _app(coin=5).view(data, 1.0, "", 1.0))]:
            render(sn)
        print("crypto sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_market():
    APP = "market"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    SYMBOLS = [("S&P 500", "^GSPC"), ("NASDAQ", "^IXIC"), ("DOW", "^DJI"), ("NIKKEI", "^N225"), ("FTSE 100", "^FTSE"),
               ("DAX", "^GDAXI"), ("HANG SENG", "^HSI"), ("AAPL", "AAPL"), ("MSFT", "MSFT"), ("NVDA", "NVDA"),
               ("GOOGL", "GOOGL"), ("AMZN", "AMZN"), ("META", "META"), ("TSLA", "TSLA"), ("GOLD", "GC=F"),
               ("OIL WTI", "CL=F"), ("EUR/USD", "EURUSD=X"), ("USD/JPY", "JPY=X")]
    ROWS = 6                                                     # instruments per list page
    SHOWN_S, CLOSED_S, OTHER_S, TICK_S = 60, 600, 900, 15        # refresh ages, and the pause between two requests

    def parse_chart(j, now):
        """Yahoo chart JSON -> dict(price, prev, chg, hist, closed, fx)."""
        r = j["chart"]["result"][0]
        m = r["meta"]
        price = float(m["regularMarketPrice"])
        prev = m.get("chartPreviousClose") or m.get("previousClose")
        hist = [float(c) for c in (r.get("indicators", {}).get("quote") or [{}])[0].get("close") or [] if c is not None]
        reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
        closed = bool(reg) and not (reg.get("start", 0) <= now < reg.get("end", 0))
        return dict(price=price, prev=float(prev) if prev else None, hist=hist, closed=closed,
                    chg=(price - float(prev)) / float(prev) * 100 if prev else None,
                    fx=m.get("instrumentType") == "CURRENCY")

    def fetch(symbol):
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=1d" % urllib.parse.quote(symbol)
        return parse_chart(http_json(url), time.time())

    def next_target(sel, ages, closed):
        """Which instrument to request now: the one on screen when it is due, else the stalest other one, else nothing."""
        if ages[sel] > (CLOSED_S if closed else SHOWN_S):
            return sel
        other = max((i for i in range(len(ages)) if i != sel), key=lambda i: ages[i])
        return other if ages[other] > OTHER_S else None

    class Feed:
        """Background thread: keeps one entry per instrument, asking politely (one request per tick, slower after errors)."""
        def __init__(self):
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.err, self.sel = {}, "", 0
            self.tried = {}                                        # instrument -> time of its last failed request
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
            self.wake.set()
        def _run(self):
            fails = 0
            while True:
                self.wake.clear()
                now = time.time()
                with self.lock:
                    sel = self.sel
                    ages = [0.0 if now - self.tried.get(i, 0) < 120 else             # just failed: leave it for 2 minutes
                            now - self.data[i]["at"] if i in self.data else 1e9 for i in range(len(SYMBOLS))]
                    closed = self.data.get(sel, {}).get("closed", False)
                t = next_target(sel, ages, closed)
                if t is not None:
                    try:
                        d = fetch(SYMBOLS[t][1])
                        with self.lock:
                            self.data[t] = dict(d, at=time.time()); self.err = ""
                        fails = 0
                    except Exception as e:
                        fails += 1
                        with self.lock:
                            self.err = type(e).__name__
                            self.tried[t] = time.time()
                self.wake.wait(min(600, TICK_S * (1 + fails * fails)))
        def get(self):
            with self.lock:
                return {i: dict(d) for i, d in self.data.items()}, self.err

    def fmt_price(p, fx=False):
        a = abs(p)
        if fx and a < 20: return "%.4f" % p
        if a >= 1000: return "{:,.0f}".format(p)
        return "%.2f" % p

    SP_H = 28
    def chart_ys(vals, level):
        """Pixel rows (0 = top) for the prices, and for `level` (the previous close) when it is inside the range."""
        if len(vals) < 2:
            return [], None
        lo, hi = min(vals + [level]) if level else min(vals), max(vals + [level]) if level else max(vals)
        span = (hi - lo) or 1.0
        f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / span)))
        return [f(v) for v in vals], (f(level) if level else None)

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"sel": 0, "board": False}
            self.s = load_settings(d) if persist else d
            self.s["sel"] %= len(SYMBOLS)
            self.feed = Feed()
            self.feed.sel = self.s["sel"]
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(SYMBOLS)
                self.feed.select(self.s["sel"])
            elif key == "F11":
                self.s["board"] = not self.s["board"]
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, err, now):
            sel = self.s["sel"]
            hint = time.monotonic() < self.hint_until
            if self.s["board"]:
                first = sel // ROWS * ROWS
                rows = []
                for i in range(first, min(first + ROWS, len(SYMBOLS))):
                    d = data.get(i)
                    rows.append((SYMBOLS[i][0], None if not d or d["chg"] is None else round(d["chg"], 2), i == sel))
                return dict(board=True, rows=rows, page=sel // ROWS + 1, pages=-(-len(SYMBOLS) // ROWS), hint=hint)
            d = data.get(sel)
            base = dict(board=False, name=SYMBOLS[sel][0], pos=sel + 1, err=err, hint=hint)
            if not d:
                return dict(base, wait=True)
            ys, level = chart_ys(d["hist"], d["prev"])
            return dict(base, wait=False, price=fmt_price(d["price"], d["fx"]), ys=ys, level=level, closed=d["closed"],
                        chg=None if d["chg"] is None else round(d["chg"], 2),
                        old=now - d["at"] > (3 * CLOSED_S if d["closed"] else 10 * SHOWN_S))
        def snapshot(self):
            data, err = self.feed.get()
            return self.view(data, err, time.time())

    ACCENT = SYS_BLUE

    def trend(chg, unknown):
        """Green for up, red for down, the given gray when the change is not known."""
        return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

    def pct(chg, unit="%"):
        """The change with its sign, -- when it is not known."""
        return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

    def waiting(cv, err, source, hint):
        """Until the first quote arrives: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            lines = wrap_text(words, 19)[:2]
            y = 24 if len(lines) < 2 else 18
            csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
            for i, ln in enumerate(lines):
                size = fit_size(ln, R - L + 1, (8, 7))
                while smooth_width(ln, size) > R - L + 1:          # last resort for one very long word
                    ln = ln[:-1]
                csmooth(cv, ln, y + 18 + i * 11, size, LABEL2)
            csmooth(cv, "RETRYING", y + 21 + len(lines) * 11, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, source, 50, 7, GRAY2)
        footer(cv, hint)

    def big_number(cv, t):
        """The one big number of the page, at the largest size that fits the width."""
        size = fit_size(t, R - L + 1, range(20, 9, -1), 0.17)
        draw_smooth(cv, t, L, 33 - size, size, LABEL, 0.17)

    def change_pill(cv, chg, tag, tag_color=LABEL2):
        """Under the number: the change as a rounded tag (black on green or red), and a word about it on the right."""
        t = pct(chg)
        cv.rrect(L, 37, smooth_width(t, 8, 0.17) + 10, 12, 6, trend(chg, GRAY5))
        draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
        rsmooth(cv, tag, R, 39, 8, tag_color, 0.14)

    def draw_chart(cv, ys, level, col):
        """Today's prices as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
        y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
        if level is not None:
            for x in range(L, R, 4):
                cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
        pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
        cv.polyline(pts, 1.5, col)
        cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

    def page_dots(cv, page, pages, x, y):
        """One dot per page from x to the right, the current page bright."""
        for i in range(pages):
            cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

    def render(s):
        cv = Canvas()
        if s["board"]:                                             # six instruments, each on its own rounded card
            for i, (name, chg, sel) in enumerate(s["rows"]):
                y, weight = 2 + i * 12, 0.17 if sel else 0.15
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
                draw_smooth(cv, name, L + 3, y + 2, 8, LABEL if sel else LABEL2, weight)
                size = fit_size(pct(chg), R - L - 9 - smooth_width(name, 8, weight), (8, 7), 0.16)
                rsmooth(cv, pct(chg), R - 3, y + 10 - size, size, trend(chg, GRAY2), 0.16)
            if s["hint"]:
                footer(cv, "F9/F10 MOVE  F11 ONE")
            else:
                page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
            return cv
        hint = "F9/F10 NEXT  F11 LIST"
        header(cv, s["name"], ACCENT)
        if s["wait"]:
            waiting(cv, s["err"], "YAHOO FINANCE", hint)
            return cv
        big_number(cv, s["price"])
        change_pill(cv, s["chg"], "OLD" if s["old"] else "CLOSED" if s["closed"] else "TODAY", SYS_ORANGE if s["old"] else LABEL2)
        if len(s["ys"]) >= 2:                                      # the dotted line is the previous close
            draw_chart(cv, s["ys"], s["level"], trend(s["chg"], GRAY1))
        else:
            csmooth(cv, "NO CHART", 59, 7, GRAY2)
        if s["hint"]:
            footer(cv, hint)
        else:
            draw_smooth(cv, "YAHOO FINANCE", L, 77, 7, GRAY2)
            rsmooth(cv, "%d/%d" % (s["pos"], len(SYMBOLS)), R, 77, 7, GRAY2)
        return cv

    # the shape of a real answer (trimmed), used by the previews and the checks
    def _sample(symbol, price, prev, closes, kind="EQUITY", start=100, end=200):
        return {"chart": {"result": [{"meta": {
            "currency": "USD", "symbol": symbol, "instrumentType": kind, "regularMarketPrice": price,
            "chartPreviousClose": prev, "previousClose": prev, "regularMarketTime": 150,
            "currentTradingPeriod": {"regular": {"timezone": "EST", "start": start, "end": end, "gmtoffset": -18000}}},
            "timestamp": list(range(len(closes))), "indicators": {"quote": [{"close": closes}]}}], "error": None}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        up = [7340 + 2.6 * i + 9 * ((i * 5) % 7 - 3) for i in range(26)]
        down = [354 - 0.11 * i + 0.5 * ((i * 3) % 5 - 2) for i in range(27)]
        data = {0: dict(parse_chart(_sample("^GSPC", 7404.2, 7344.73, up, "INDEX"), 150), at=1000.0),
                7: dict(parse_chart(_sample("AAPL", 351.19, 354.0, down + [None]), 250), at=1000.0)}
        for i, chg in ((1, 1.12), (2, 0.35), (3, -0.64), (4, 0.08), (5, -1.31)):
            data[i] = dict(price=1.0, prev=1.0, chg=chg, hist=[], closed=False, fx=False, at=1000.0)
        one = _app().view(data, "", 1000.0)
        two = _app(sel=7).view(data, "", 1000.0)
        three = _app(sel=2, board=True).view(data, "", 1000.0)
        return [("1_index.png", one), ("2_stock_closed.png", two), ("3_list.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse_chart(_sample("AAPL", 351.19, 354.0, [350.7, None, 350.4, 351.19]), 150)
        check("quote", (d["price"], d["prev"], round(d["chg"], 3), d["hist"], d["closed"], d["fx"]),
              (351.19, 354.0, -0.794, [350.7, 350.4, 351.19], False, False))
        check("market closed outside the session", parse_chart(_sample("AAPL", 1, 1, [1, 1]), 250)["closed"], True)
        fxd = parse_chart(_sample("EURUSD=X", 1.0862, 1.086, [1.0861, 1.0862], "CURRENCY"), 150)
        check("currency pair", (fxd["fx"], fmt_price(fxd["price"], fxd["fx"])), (True, "1.0862"))
        check("price formats", [fmt_price(7404.2), fmt_price(351.19), fmt_price(159.87, True), fmt_price(52871.4)],
              ["7,404", "351.19", "159.87", "52,871"])
        try:
            parse_chart({"chart": {"result": None, "error": {"code": "Not Found"}}}, 0); check("bad answer raises", False, True)
        except (TypeError, KeyError, IndexError):
            pass
        n = len(SYMBOLS)
        check("on-screen instrument first", next_target(3, [1e9] * n, False), 3)
        ages = [10.0] * n; ages[5] = 1e9
        check("then the stalest other one", next_target(3, ages, False), 5)
        check("nothing to do when all are fresh", next_target(3, [10.0] * n, False), None)
        ages = [10.0] * n; ages[3] = 61.0
        check("on-screen one after a minute", next_target(3, ages, False), 3)
        check("closed market waits ten minutes", next_target(3, ages, True), None)
        check("chart rows with the previous close", chart_ys([2.0, 3.0], 1.0), ([14, 0], 27))
        a = _app()
        data = {0: dict(d, at=1000.0)}
        v = a.view(data, "", 1000.0)
        check("card", (v["name"], v["price"], v["chg"], v["closed"], v["old"], v["wait"]),
              ("S&P 500", "351.19", -0.79, False, False, False))
        a.on_key("F10")
        check("previous wraps and waits", (a.s["sel"], a.view(data, "", 1000.0)["wait"], a.feed.sel), (n - 1, True, n - 1))
        a.on_key("F9"); a.on_key("F11")
        b = a.view(data, "", 1000.0)
        check("list", (b["board"], len(b["rows"]), b["rows"][0], b["rows"][1][1], b["pages"]),
              (True, 6, ("S&P 500", -0.79, True), None, 3))
        check("old quote is flagged", _app().view(data, "", 1000.0 + 11 * SHOWN_S)["old"], True)
        for _, sn in previews() + [("", v), ("", b), ("", dict(v, hint=True, old=True)), ("", dict(b, hint=True)),
                                   ("", _app(sel=6).view({}, "HTTPError", 0.0))]:
            render(sn)
        print("market sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_fx():
    APP = "fx"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    BASES = ("USD", "EUR", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF")
    QUOTES = ("EUR", "USD", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF", "HKD", "SGD", "KRW", "INR", "MXN", "BRL", "SEK", "NZD")
    ROWS, POLL_S, DAYS_BACK = 5, 3600, 40
    MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    def parse_series(j):
        """Frankfurter time series -> (last date, {quote: rate}, {quote: change in % or None}, {quote: [rates by day]})."""
        rates = j["rates"]
        dates = sorted(rates)
        if not dates:
            raise ValueError("no rates")
        last, prev = rates[dates[-1]], rates[dates[-2]] if len(dates) > 1 else {}
        latest = {q: float(v) for q, v in last.items()}
        chg = {q: ((latest[q] - prev[q]) / prev[q] * 100 if prev.get(q) else None) for q in latest}
        hist = {q: [float(rates[d][q]) for d in dates if q in rates[d]] for q in latest}
        return dates[-1], latest, chg, hist

    def parse_latest(j):
        """open.er-api.com latest rates -> the same shape, without change or history."""
        if j.get("result") != "success":
            raise ValueError("no rates")
        date = datetime.datetime.fromtimestamp(j["time_last_update_unix"], datetime.timezone.utc).strftime("%Y-%m-%d")
        latest = {q: float(v) for q, v in j["rates"].items()}
        return date, latest, {q: None for q in latest}, {q: [] for q in latest}

    def fmt_rate(v):
        if v >= 1000: return "{:,.0f}".format(v)
        if v >= 100: return "%.2f" % v
        if v >= 10: return "%.3f" % v
        if v >= 0.1: return "%.4f" % v
        return "%.6f" % v                                         # e.g. one yen in euros

    SP_H = 28
    def chart_ys(vals):
        if len(vals) < 2:
            return []
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

    class App:
        def __init__(self, persist=True, today=datetime.date.today):
            self.persist, self.today = persist, today
            d = {"base": "USD", "page": 0, "chart": -1}
            self.s = load_settings(d) if persist else d
            if self.s["base"] not in BASES: self.s["base"] = "USD"
            self.s["page"] %= self.pages()
            self.s["chart"] = max(-1, min(ROWS - 1, self.s["chart"]))
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def quotes(self):
            return [q for q in QUOTES if q != self.s["base"]]
        def pages(self):
            return -(-len(self.quotes()) // ROWS)
        def _fetch(self):
            base = self.s["base"]
            try:
                start = (self.today() - datetime.timedelta(days=DAYS_BACK)).isoformat()
                out, src = parse_series(http_json("https://api.frankfurter.dev/v1/%s..?base=%s" % (start, base))), "ECB"
            except Exception:
                out, src = parse_latest(http_json("https://open.er-api.com/v6/latest/" + base)), "ER-API"
            return dict(base=base, date=out[0], latest=out[1], chg=out[2], hist=out[3], src=src)
        def on_key(self, key):
            if key == "F9":
                self.s["base"] = BASES[(BASES.index(self.s["base"]) + 1) % len(BASES)]
                self.poller.poke()
            elif key == "F10":
                self.s["page"], self.s["chart"] = (self.s["page"] + 1) % self.pages(), -1
            elif key == "F11":
                self.s["chart"] = self.s["chart"] + 1 if self.s["chart"] < ROWS - 1 else -1
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, at, err, now):
            base = dict(base=self.s["base"], err=err, hint=time.monotonic() < self.hint_until)
            if not data or data["base"] != self.s["base"]:
                return dict(base, wait=True)
            qs = self.quotes()[self.s["page"] * ROWS:(self.s["page"] + 1) * ROWS]
            y, m, d = data["date"].split("-")
            common = dict(base, wait=False, date="%s %s" % (d, MON[int(m) - 1]), src=data["src"], old=now - at > 3 * POLL_S)
            c = self.s["chart"]
            if 0 <= c < len(qs) and qs[c] in data["latest"]:
                q, ch = qs[c], data["chg"].get(qs[c])
                return dict(common, chart=True, pair="%s/%s" % (self.s["base"], q), rate=fmt_rate(data["latest"][q]),
                            chg=None if ch is None else round(ch, 2), ys=chart_ys(data["hist"].get(q, [])),
                            days=len(data["hist"].get(q, [])))
            rows = []
            for q in qs:
                v, ch = data["latest"].get(q), data["chg"].get(q)
                rows.append((q, "--" if v is None else fmt_rate(v), None if ch is None else round(ch, 2)))
            return dict(common, chart=False, rows=rows, page=self.s["page"] + 1, pages=self.pages())
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    ACCENT = SYS_PURPLE

    def trend(chg, unknown):
        """Green for up, red for down, the given gray when the change is not known."""
        return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

    def pct(chg, unit="%"):
        """The change with its sign, -- when it is not known."""
        return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

    def waiting(cv, err, source, hint):
        """Until the first rates arrive: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            lines = wrap_text(words, 19)[:2]
            y = 24 if len(lines) < 2 else 18
            csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
            for i, ln in enumerate(lines):
                size = fit_size(ln, R - L + 1, (8, 7))
                while smooth_width(ln, size) > R - L + 1:          # last resort for one very long word
                    ln = ln[:-1]
                csmooth(cv, ln, y + 18 + i * 11, size, LABEL2)
            csmooth(cv, "RETRYING", y + 21 + len(lines) * 11, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, source, 50, 7, GRAY2)
        footer(cv, hint)

    def big_number(cv, t):
        """The one big number of the page, at the largest size that fits the width."""
        size = fit_size(t, R - L + 1, range(20, 9, -1), 0.17)
        draw_smooth(cv, t, L, 33 - size, size, LABEL, 0.17)

    def change_pill(cv, chg, tag, tag_color=LABEL2):
        """Under the number: the change as a rounded tag (black on green or red), and a word about it on the right."""
        t = pct(chg)
        cv.rrect(L, 37, smooth_width(t, 8, 0.17) + 10, 12, 6, trend(chg, GRAY5))
        draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
        rsmooth(cv, tag, R, 39, 8, tag_color, 0.14)

    def draw_chart(cv, ys, level, col):
        """The last weeks as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
        y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
        if level is not None:
            for x in range(L, R, 4):
                cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
        pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
        cv.polyline(pts, 1.5, col)
        cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

    def page_dots(cv, page, pages, x, y):
        """One dot per page from x to the right, the current page bright."""
        for i in range(pages):
            cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            header(cv, "1 %s =" % s["base"], ACCENT)
            waiting(cv, s["err"], "ECB RATES", "F9 BASE  F10 PAGE")
            return cv
        # while the key hint shows, its first part takes the place of the date
        right, right_col = ("F9 BASE", LABEL2) if s["hint"] else ("OLD", SYS_ORANGE) if s["old"] else (s["date"], LABEL2)
        if s["chart"]:                                             # one pair: rate, change since the day before, chart
            header(cv, s["pair"], ACCENT, right, right_col)
            big_number(cv, s["rate"])
            change_pill(cv, s["chg"], "" if s["chg"] is None else "1 DAY")
            if s["days"] >= 2:                                     # dotted: where the chart starts; green when it ends higher
                draw_chart(cv, s["ys"], s["ys"][0], SYS_GREEN if s["ys"][-1] <= s["ys"][0] else SYS_RED)
            else:
                csmooth(cv, "NO HISTORY", 59, 7, GRAY2)
            if s["hint"]:
                footer(cv, "F10 PAGE  F11 NEXT")
            else:
                draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
                if s["days"] >= 2:
                    rsmooth(cv, "%d DAYS" % s["days"], R, 77, 7, GRAY2)
            return cv
        header(cv, "1 %s =" % s["base"], ACCENT, right, right_col)
        for i, (q, rate, chg) in enumerate(s["rows"]):             # each currency on its own rounded card
            y, t = 14 + i * 12, pct(chg, "")
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY6)
            draw_smooth(cv, q, L + 3, y + 2, 8, LABEL2, 0.16)
            size = fit_size(t, 30, (8, 7), 0.16)
            rsmooth(cv, t, R - 3, y + 10 - size, size, trend(chg, GRAY2), 0.16)
            xr = min(100, R - 7 - smooth_width(t, size, 0.16))     # the rates end here, clear of the change
            size = fit_size(rate, xr - L - 6 - smooth_width(q, 8, 0.16), (8, 7), 0.16)
            rsmooth(cv, rate, xr, y + 10 - size, size, LABEL, 0.16)
        if s["hint"]:
            footer(cv, "F10 PAGE  F11 CHART")
        else:
            draw_smooth(cv, s["src"] + " %CHG" if s["src"] == "ECB" else s["src"], L, 77, 7, GRAY2)
            page_dots(cv, s["page"], s["pages"], R - 1.5 - 6 * (s["pages"] - 1), 80.5)
        return cv

    # the shape of real answers (trimmed), used by the previews and the checks
    def _series(base="USD"):
        days = ["2026-11-%02d" % d for d in (3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27, 30)]
        days.append("2026-12-01")
        seed = {"EUR": 0.9168, "GBP": 0.76596, "JPY": 159.87, "CNY": 6.6646, "AUD": 1.5039, "CAD": 1.4257, "CHF": 0.84285,
                "HKD": 7.8377, "SGD": 1.2914, "KRW": 1327.45, "INR": 92.5, "MXN": 19.5819, "BRL": 5.5566, "SEK": 10.265,
                "NZD": 1.8371}
        rates = {}
        for i, d in enumerate(days):
            k = len(days) - 1 - i
            rates[d] = {q: round(v * (1 + 0.0011 * k * (1 if j % 2 else -1) + 0.002 * ((k * (j + 3)) % 5 - 2) * (k > 0)), 5)
                        for j, (q, v) in enumerate(seed.items())}
        return {"amount": 1.0, "base": base, "start_date": days[0], "end_date": days[-1], "rates": rates}

    def _data(j):
        d = parse_series(j)
        return dict(base=j["base"], date=d[0], latest=d[1], chg=d[2], hist=d[3], src="ECB")

    def _app(**kw):
        a = App(persist=False, today=lambda: datetime.date(2026, 12, 2))
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        data = _data(_series())
        one = _app().view(data, 1000.0, "", 1000.0)
        two = _app(chart=2).view(data, 1000.0, "", 1000.0)
        three = _app(page=1).view(data, 1000.0, "", 1000.0)
        return [("1_board.png", one), ("2_pair.png", two), ("3_page2.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        j = {"base": "USD", "rates": {"2026-11-30": {"EUR": 0.92, "JPY": 160.0},
                                      "2026-12-01": {"EUR": 0.9292, "JPY": 158.4, "ISK": 125.79},
                                      "2026-11-27": {"EUR": 0.90, "JPY": 161.0}}}
        date, latest, chg, hist = parse_series(j)
        check("latest day wins whatever the order", (date, latest["EUR"], latest["JPY"]), ("2026-12-01", 0.9292, 158.4))
        check("change against the previous day", (round(chg["EUR"], 2), round(chg["JPY"], 2), chg["ISK"]), (1.0, -1.0, None))
        check("history is oldest first", (hist["EUR"], hist["ISK"]), ([0.90, 0.92, 0.9292], [125.79]))
        d2 = parse_latest({"result": "success", "time_last_update_unix": 1796169752, "rates": {"EUR": 0.919351, "TWD": 32.903759}})
        check("fallback source", (d2[0], d2[1]["TWD"], d2[2]["EUR"], d2[3]["EUR"]), ("2026-12-02", 32.903759, None, []))
        try:
            parse_latest({"result": "error"}); check("a failed answer raises", False, True)
        except ValueError:
            pass
        check("rate formats", [fmt_rate(v) for v in (0.9168, 7.8377, 92.5, 159.87, 1327.45, 18361, 0.0057348)],
              ["0.9168", "7.8377", "92.500", "159.87", "1,327", "18,361", "0.005735"])
        a = _app()
        data = _data(_series())
        v = a.view(data, 1000.0, "", 1000.0)
        check("board", (v["chart"], [r[0] for r in v["rows"]], v["rows"][0][1], v["date"], v["pages"]),
              (False, ["EUR", "GBP", "JPY", "CNY", "AUD"], "0.9168", "01 DEC", 3))
        a.on_key("F10")
        check("second page", [r[0] for r in a.view(data, 1000.0, "", 1000.0)["rows"]], ["CAD", "CHF", "HKD", "SGD", "KRW"])
        a.on_key("F11"); a.on_key("F11")
        c = a.view(data, 1000.0, "", 1000.0)
        check("chart of the second pair on the page", (c["chart"], c["pair"], c["rate"], c["days"]),
              (True, "USD/CHF", "0.8428", 21))
        for _ in range(4): a.on_key("F11")
        check("after the last pair comes the board", (a.s["chart"], a.view(data, 1000.0, "", 1000.0)["chart"]), (-1, False))
        a.on_key("F9")
        w = a.view(data, 1000.0, "", 1000.0)
        check("another base waits for its own rates and never lists itself", (a.s["base"], w["wait"], "EUR" in a.quotes()),
              ("EUR", True, False))
        check("old rates are flagged", _app().view(data, 1000.0, "", 1000.0 + 4 * POLL_S)["old"], True)
        nohist = dict(data, hist={q: [] for q in data["hist"]}, chg={q: None for q in data["chg"]}, src="ER-API")
        for _, sn in previews() + [("", v), ("", c), ("", w), ("", _app(chart=0).view(nohist, 1.0, "", 1.0)),
                                   ("", _app().view(nohist, 1.0, "", 1.0)), ("", _app().view(None, 0.0, "URLError", 0.0)),
                                   ("", dict(v, hint=True, old=True)), ("", dict(c, hint=True, old=True))]:
            render(sn)
        print("fx sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_clockfaces():
    APP = "clockfaces"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    FACES = ("FLIP", "BINARY", "ANALOG", "BARS")
    TICKING = (False, True, False, True)                     # faces that show seconds
    WDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    # colour themes: (digits, hands, lit dots and bars; the second colour for AM/PM, weekday and the hour hand)
    THEMES = ((LABEL, SYS_PINK), (SYS_ORANGE, LABEL), (SYS_CYAN, LABEL), (SYS_GREEN, SYS_YELLOW), (SYS_PINK, LABEL))

    def clock_hour(h, h24):
        """The hour to show and its AM/PM mark ("" on a 24 hour clock)."""
        return (h, "") if h24 else (h % 12 or 12, "AM" if h < 12 else "PM")

    def bcd(n):
        """A number 0..99 as its two decimal digits, each as four bits worth 8, 4, 2, 1."""
        return tuple(tuple(d >> k & 1 for k in (3, 2, 1, 0)) for d in divmod(n, 10))

    def hand_angles(h, m):
        """Degrees clockwise from 12 o'clock: (hour hand, minute hand). The hour hand creeps on with the minutes."""
        return (h % 12) * 30 + m * 0.5, m * 6.0

    def hand_tip(cx, cy, deg, length):
        a = math.radians(deg)
        return cx + int(round(length * math.sin(a))), cy - int(round(length * math.cos(a)))

    def fractions(h, m, s):
        """How much of the day, of the hour and of the minute is over, each 0..1."""
        return (h * 3600 + m * 60 + s) / 86400.0, (m * 60 + s) / 3600.0, s / 60.0

    class App:
        def __init__(self, clock=datetime.datetime.now, persist=True, mono=time.monotonic):
            self.clock, self.persist, self.mono = clock, persist, mono
            d = {"face": 0, "h24": True, "theme": 0}
            self.s = load_settings(d) if persist else d
            self.s["face"] %= len(FACES)
            self.s["theme"] %= len(THEMES)
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            if key == "F9":
                self.s["face"] = (self.s["face"] + 1) % len(FACES)
            elif key == "F10":
                self.s["h24"] = not self.s["h24"]
            elif key == "F11":
                self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
            self.hint_until = self.mono() + 5
            if self.persist:
                save_settings(self.s)
        def snapshot(self):
            t = self.clock()
            face = self.s["face"]
            return dict(face=face, h24=self.s["h24"], theme=self.s["theme"], h=t.hour, m=t.minute,
                        s=t.second if TICKING[face] else 0,          # a face without seconds changes once a minute
                        wd=t.weekday(), day=t.day, month=t.month, year=t.year, hint=self.mono() < self.hint_until)

    def title_colour(main, mark):
        """The colour of the top line: the theme's colour, never plain white."""
        return mark if mark != LABEL else main

    def top_line(cv, s, title, colour, right=""):
        """The page's top line; while the key hint shows, the first two keys stand there and the third at the bottom."""
        if s["hint"]:
            header(cv, "F9 FACE", LABEL2, "F10 12/24H")
            footer(cv, "F11 COLOUR")
        else:
            header(cv, title, colour, right, colour)

    def date_line(s):
        return "%s %02d %s" % (WDAYS[s["wd"]][:3], s["day"], MONTHS[s["month"] - 1])

    def long_date(s):
        return "%d %s %d" % (s["day"], MONTHS[s["month"] - 1], s["year"])

    def draw_flip(cv, s, main, mark):
        hour, ampm = clock_hour(s["h"], s["h24"])
        digits = ("%02d" if s["h24"] else "%2d") % hour + "%02d" % s["m"]
        top_line(cv, s, WDAYS[s["wd"]], title_colour(main, mark), ampm)
        y, h = 14, 58
        for i, ch in enumerate(digits):
            x = X0 + i * 29 + (5 if i > 1 else 0)
            cv.rrect(x, y, 27, h, 6, GRAY5)                  # the upper leaf a little lighter than the lower one
            cv.rrect(x, y + h // 2, 27, h // 2, 6, GRAY6)
            cv.rect(x, y + h // 2, 27, 6, GRAY6)
            if ch != " ":
                csmooth(cv, ch, y + 13, 32, main, 0.16, x + 14)
            cv.rect(x, y + h // 2 - 1, 27, 1, BLACK)         # the fold across the middle of the card
        for dy in (20, 38):
            cv.dot(80.5, y + dy, 1.8, GRAY1)
        if not s["hint"]:
            footer(cv, long_date(s), LABEL2)

    def draw_binary(cv, s, main, mark):
        hour, ampm = clock_hour(s["h"], s["h24"])
        top_line(cv, s, date_line(s), title_colour(main, mark), ampm or "24H")
        for r, weight in enumerate("8421"):
            draw_smooth(cv, weight, L, 15 + r * 12, 7, GRAY2, 0.15)
        for g, (n, label) in enumerate(((hour, "HR"), (s["m"], "MIN"), (s["s"], "SEC"))):
            for d, bits in enumerate(bcd(n)):
                cx = 44.5 + g * 37 + d * 14
                most = 9 if d else (2 if g == 0 else 5)      # the largest digit this column ever shows
                for r, bit in enumerate(bits):
                    if (8, 4, 2, 1)[r] <= most:
                        cv.dot(cx, 18.5 + r * 12, 4.5, main if bit else GRAY5)
                csmooth(cv, str(divmod(n, 10)[d]), 63, 8, LABEL, 0.16, cx)
            if not s["hint"]:
                csmooth(cv, label, 77, 7, GRAY1, 0.15, 51.5 + g * 37)

    def spoke(cx, cy, deg, r0, r1):
        """The two ends of a line pointing away from the centre, deg clockwise from 12 o'clock."""
        a = math.radians(deg)
        return [(cx + r0 * math.sin(a), cy - r0 * math.cos(a)), (cx + r1 * math.sin(a), cy - r1 * math.cos(a))]

    def draw_analog(cv, s, main, mark):
        cx, cy, r = 59, 43, 36
        cv.ring(cx + 0.5, cy + 0.5, r - 0.5, 1.5, GRAY5)
        for k in range(12):
            big = k % 3 == 0
            cv.polyline(spoke(cx + 0.5, cy + 0.5, k * 30, r - (9 if big else 6), r - 4), 1.6 if big else 1.2,
                        LABEL if big else GRAY2)
        ha, ma = hand_angles(s["h"], s["m"])
        hx, hy = hand_tip(cx, cy, ha, 19)
        cv.polyline([(cx + 0.5, cy + 0.5), (hx + 0.5, hy + 0.5)], 3.6, mark)
        mx, my = hand_tip(cx, cy, ma, 29)
        cv.polyline([(cx + 0.5, cy + 0.5), (mx + 0.5, my + 0.5)], 2.4, main)
        cv.dot(cx + 0.5, cy + 0.5, 3.2, main)
        cv.dot(cx + 0.5, cy + 0.5, 1.2, BLACK)
        mid = 119                                            # the column beside the dial
        if s["hint"]:
            for i, (key, what) in enumerate((("F9", "FACE"), ("F10", "12/24H"), ("F11", "COLOUR"))):
                csmooth(cv, key, 6 + i * 27, 7, LABEL2, 0.15, mid)
                csmooth(cv, what, 16 + i * 27, 7, LABEL, 0.15, mid)
            return
        hour, ampm = clock_hour(s["h"], s["h24"])
        csmooth(cv, WDAYS[s["wd"]][:3], 5, 8, title_colour(main, mark), 0.17, mid)
        csmooth(cv, "%02d" % s["day"], 19, 20, LABEL, 0.16, mid)
        csmooth(cv, MONTHS[s["month"] - 1], 44, 8, LABEL2, 0.15, mid)
        csmooth(cv, ("%02d:%02d" if s["h24"] else "%d:%02d") % (hour, s["m"]), 61, 9, main, 0.16, mid)
        csmooth(cv, ampm, 74, 7, title_colour(main, mark), 0.17, mid)

    def draw_bars(cv, s, main, mark):
        hour, ampm = clock_hour(s["h"], s["h24"])
        top_line(cv, s, WDAYS[s["wd"]], title_colour(main, mark), ampm)
        csmooth(cv, ("%02d" if s["h24"] else "%d") % hour + ":%02d:%02d" % (s["m"], s["s"]), 14, 16, LABEL, 0.16)
        for i, (label, f) in enumerate(zip(("DAY", "HOUR", "MIN"), fractions(s["h"], s["m"], s["s"]))):
            y = 37 + i * 13
            draw_smooth(cv, label, L, y, 7, LABEL2, 0.15)
            bar(cv, L + 28, y + 1, 58, 5, f, main)
            rsmooth(cv, "%d%%" % int(f * 100), R, y, 7, LABEL, 0.16)
        if not s["hint"]:
            footer(cv, long_date(s), LABEL2)

    def render(s):
        cv = Canvas()
        main, mark = THEMES[s["theme"]]
        (draw_flip, draw_binary, draw_analog, draw_bars)[s["face"]](cv, s, main, mark)
        return cv

    class FakeTime:
        def __init__(self, t): self.t, self.m = t, 1000.0
        def clock(self): return self.t
        def mono(self): return self.m

    def _app(t, **settings):
        f = FakeTime(t)
        a = App(f.clock, persist=False, mono=f.mono)
        a.s.update(settings)
        f.m += 60                                            # past the key hint
        return a, f

    def previews():
        D = datetime.datetime
        one = _app(D(2026, 12, 2, 14, 32, 7))[0].snapshot()
        two = _app(D(2026, 12, 2, 10, 8, 0), face=2, h24=False, theme=2)[0].snapshot()
        three = _app(D(2026, 12, 2, 21, 47, 36), face=1, theme=1)[0].snapshot()
        return [("1_flip.png", one), ("2_analog.png", two), ("3_binary.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # binary: each decimal digit on its own, 8-4-2-1
        check("bcd 0", bcd(0), ((0, 0, 0, 0), (0, 0, 0, 0)))
        check("bcd 59", bcd(59), ((0, 1, 0, 1), (1, 0, 0, 1)))
        check("bcd 23", bcd(23), ((0, 0, 1, 0), (0, 0, 1, 1)))
        check("bcd 8, 10, 47", [bcd(8), bcd(10), bcd(47)], [((0, 0, 0, 0), (1, 0, 0, 0)), ((0, 0, 0, 1), (0, 0, 0, 0)),
                                                            ((0, 1, 0, 0), (0, 1, 1, 1))])
        check("bcd reads back", [sum(b * w for b, w in zip(t, (8, 4, 2, 1))) * 10 + sum(b * w for b, w in zip(o, (8, 4, 2, 1)))
                                 for t, o in map(bcd, range(100))], list(range(100)))
        # analog: angles clockwise from 12, and where the hands point (the screen's y grows downwards)
        check("hands at 3:00", hand_angles(3, 0), (90, 0.0))
        check("hands at 6:30", hand_angles(6, 30), (195.0, 180.0))
        check("hands at 12:00 and 0:00", (hand_angles(12, 0), hand_angles(0, 0)), ((0, 0.0), (0, 0.0)))
        check("afternoon is the same dial", (hand_angles(15, 0), hand_angles(18, 30), hand_angles(23, 59)),
              ((90, 0.0), (195.0, 180.0), (359.5, 354.0)))
        check("tips at 3:00: hour right, minute up", (hand_tip(60, 40, 90, 20), hand_tip(60, 40, 0.0, 30)), ((80, 40), (60, 10)))
        check("tips at 6:30: minute down, hour down and a little left",
              (hand_tip(60, 40, 180.0, 30), hand_tip(60, 40, 195.0, 20)), ((60, 70), (55, 59)))
        check("tip at 9", hand_tip(60, 40, 270, 20), (40, 40))
        # 12 hour clock
        check("00:xx is 12 AM", clock_hour(0, False), (12, "AM"))
        check("12:xx is 12 PM", clock_hour(12, False), (12, "PM"))
        check("the rest", [clock_hour(h, False) for h in (1, 11, 13, 23)], [(1, "AM"), (11, "AM"), (1, "PM"), (11, "PM")])
        check("24 hour clock", [clock_hour(h, True) for h in (0, 12, 23)], [(0, ""), (12, ""), (23, "")])
        # bars
        check("bars at midnight", fractions(0, 0, 0), (0.0, 0.0, 0.0))
        check("bars at noon", fractions(12, 0, 0), (0.5, 0.0, 0.0))
        check("bars at 18:30:30", [round(x, 4) for x in fractions(18, 30, 30)], [0.7712, 0.5083, 0.5])
        last = fractions(23, 59, 59)
        check("bars never reach the end", ([int(x * 100) for x in last], all(x < 1.0 for x in last)), ([99, 99, 98], True))
        # the app
        a, f = _app(D(2026, 12, 2, 0, 5, 7))
        s = a.snapshot()
        check("flip face: no seconds", (FACES[s["face"]], s["h"], s["m"], s["s"], s["hint"]), ("FLIP", 0, 5, 0, False))
        f.t = D(2026, 12, 2, 0, 5, 59)
        check("flip face: nothing changes within the minute", a.snapshot(), s)
        f.t = D(2026, 12, 2, 0, 6, 0)
        check("flip face: the next minute", a.snapshot()["m"], 6)
        a.on_key("F9")
        s1 = a.snapshot()
        f.t = D(2026, 12, 2, 0, 6, 1)
        s2 = a.snapshot()
        check("binary face ticks", (FACES[s1["face"]], s1["s"], s2["s"], s1["hint"]), ("BINARY", 0, 1, True))
        a.on_key("F9")
        f.t = D(2026, 12, 2, 0, 6, 30)
        s3 = a.snapshot()
        check("analog face: no seconds", (FACES[s3["face"]], s3["s"]), ("ANALOG", 0))
        a.on_key("F9")
        s4 = a.snapshot()
        check("bars face ticks", (FACES[s4["face"]], s4["s"]), ("BARS", 30))
        a.on_key("F9")
        check("after the last face comes the first", a.snapshot()["face"], 0)
        a.on_key("F10")
        check("F10: 12 hour", (a.snapshot()["h24"], clock_hour(a.snapshot()["h"], a.snapshot()["h24"])), (False, (12, "AM")))
        a.on_key("F10")
        check("F10 again: 24 hour", a.snapshot()["h24"], True)
        seen = []
        for _ in range(len(THEMES)):
            a.on_key("F11"); seen.append(a.snapshot()["theme"])
        check("F11 goes round the themes", seen, list(range(1, len(THEMES))) + [0])
        f.m += 4.9
        still = a.snapshot()["hint"]
        f.m += 0.2
        check("hint for five seconds after a key", (still, a.snapshot()["hint"]), (True, False))
        shots = [x[1] for x in previews()] + [s, s1, s2, s3, s4, App(persist=False).snapshot()]
        for h, m, sec in ((0, 0, 0), (9, 5, 3), (12, 34, 56), (18, 30, 30), (23, 59, 59)):
            for face in range(len(FACES)):                   # every face, both clocks, with and without the hint
                for h24 in (True, False):
                    shots.append(dict(s, face=face, h24=h24, theme=(h + face) % len(THEMES), h=h, m=m, s=sec,
                                      hint=(h + face + h24) % 2 == 0))
        for sn in shots:
            render(sn)
        print("clockfaces sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_wordclock():
    APP = "wordclock"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    HOURS = ("TWELVE", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN")
    STEPS = ("", "FIVE PAST", "TEN PAST", "QUARTER PAST", "TWENTY PAST", "TWENTY FIVE PAST", "HALF PAST",
             "TWENTY FIVE TO", "TWENTY TO", "QUARTER TO", "TEN TO", "FIVE TO")
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    COLS = 9                                                 # the most characters on one line
    # colour themes: the words, the hour word and lit dots
    THEMES = ((LABEL, SYS_YELLOW), (SYS_YELLOW, LABEL), (SYS_CYAN, LABEL), (SYS_GREEN, LABEL), (SYS_PINK, LABEL),
              (GRAY1, SYS_PINK))

    def words(h, m):
        """The time in words (without IT IS), and the minutes left over after the five-minute step (0..4)."""
        step, extra = divmod(m, 5)
        hour = HOURS[(h + (1 if step > 6 else 0)) % 12]      # "... TO" names the hour that comes next
        return (hour + " O'CLOCK" if step == 0 else STEPS[step] + " " + hour), extra

    def layout(h, m):
        """The words as lines that fit the screen: a list of lines, each a list of (word, is it the hour)."""
        text, _ = words(h, m)
        ws = text.split()
        hour_at = 0 if ws[-1] == "O'CLOCK" else len(ws) - 1
        lines, cur, used = [], [], 0
        for i, w in enumerate(ws):
            if cur and used + 1 + len(w) > COLS:
                lines.append(cur); cur, used = [], 0
            used += len(w) + (1 if cur else 0)
            cur.append((w, i == hour_at))
        lines.append(cur)
        return lines

    class App:
        def __init__(self, clock=datetime.datetime.now, persist=True, mono=time.monotonic):
            self.clock, self.persist, self.mono = clock, persist, mono
            d = {"style": 0, "theme": 0}
            self.s = load_settings(d) if persist else d
            self.s["style"] = 1 if self.s["style"] else 0
            self.s["theme"] %= len(THEMES)
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            if key == "F9":
                self.s["style"] ^= 1
            elif key == "F10":
                self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
            self.hint_until = self.mono() + 5
            if self.persist:
                save_settings(self.s)
        def snapshot(self):
            t = self.clock()
            return dict(h=t.hour, m=t.minute, wd=t.weekday(), day=t.day, month=t.month, style=self.s["style"],
                        theme=self.s["theme"], hint=self.mono() < self.hint_until)

    WEIGHT = 0.16

    def word_size(lines, digits=False):
        """One size for all lines: the largest at which the widest line fits between the margins and the lines fit the
    room of the style (less of it when the digits and the date stand below)."""
        if len(lines) > 2:
            sizes = (14, 13, 12, 11, 10) if digits else (15, 14, 13, 12, 11, 10)
        else:
            sizes = (20, 18, 16, 14, 12)
        return min(fit_size(" ".join(w for w, _ in line), R - L + 1, sizes, WEIGHT) for line in lines)

    def render(s):
        cv = Canvas()
        main, mark = THEMES[s["theme"]]
        lines = layout(s["h"], s["m"])
        extra = s["m"] % 5
        digits = s["style"] == 1
        # the room for the words, the gap between lines and where the dots go depend on the style
        top, bottom, gap, dots_y = (12, 63, 4, 69) if digits else (13, 71, 6, 78)
        if s["hint"]:
            csmooth(cv, "F9 STYLE  F10 THEME", 2, 7, LABEL2, 0.15)
        else:
            csmooth(cv, "IT IS", 2, 8, LABEL2, 0.15)
        size = word_size(lines, digits)
        if len(lines) > 2:
            gap = min(gap, (bottom - top - 3 * size) // 2)
        y = top + (bottom - top - (len(lines) * size + (len(lines) - 1) * gap)) // 2
        for line in lines:
            x = CX - smooth_width(" ".join(w for w, _ in line), size, WEIGHT) / 2.0
            for w, is_hour in line:
                draw_smooth(cv, w, x, y, size, mark if is_hour else main, WEIGHT)
                x += smooth_width(w + " I", size, WEIGHT) - smooth_width("I", size, WEIGHT)
            y += size + gap
        for i in range(4):                                   # four places, lit from the left
            cv.dot(CX - 13.5 + i * 9, dots_y + 0.5, 2.2, mark if i < extra else GRAY4)
        if digits:
            footer(cv, "%02d:%02d  %s %02d %s" % (s["h"], s["m"], WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1]), LABEL2)
        return cv

    class FakeTime:
        def __init__(self, t): self.t, self.m = t, 1000.0
        def clock(self): return self.t
        def mono(self): return self.m

    def _app(t):
        f = FakeTime(t)
        return App(f.clock, persist=False, mono=f.mono), f

    def previews():
        D = datetime.datetime
        a, f = _app(D(2026, 12, 2, 16, 27))
        f.m += 60
        one = a.snapshot()                                   # three lines, two minute dots
        b, f = _app(D(2026, 12, 2, 21, 0))
        f.m += 60
        b.s.update(style=1, theme=2)
        two = b.snapshot()                                   # with digits and date
        c, f = _app(D(2026, 12, 5, 7, 49))
        c.on_key("F10")
        three = c.snapshot()                                 # another theme, with the key hint
        return [("1_words.png", one), ("2_digits.png", two), ("3_theme.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("every step of an hour", [words(4, m)[0] for m in range(0, 60, 5)],
              ["FOUR O'CLOCK", "FIVE PAST FOUR", "TEN PAST FOUR", "QUARTER PAST FOUR", "TWENTY PAST FOUR",
               "TWENTY FIVE PAST FOUR", "HALF PAST FOUR", "TWENTY FIVE TO FIVE", "TWENTY TO FIVE", "QUARTER TO FIVE",
               "TEN TO FIVE", "FIVE TO FIVE"])
        check("the step holds for five minutes", [words(16, m) for m in (25, 26, 29, 30)],
              [("TWENTY FIVE PAST FOUR", 0), ("TWENTY FIVE PAST FOUR", 1), ("TWENTY FIVE PAST FOUR", 4), ("HALF PAST FOUR", 0)])
        check("minute dots", [words(9, m)[1] for m in (0, 1, 2, 3, 4, 5, 58, 59)], [0, 1, 2, 3, 4, 0, 3, 4])
        check("12 -> 1", [words(12, 30)[0], words(12, 35)[0], words(12, 59)[0], words(13, 0)[0]],
              ["HALF PAST TWELVE", "TWENTY FIVE TO ONE", "FIVE TO ONE", "ONE O'CLOCK"])
        check("11 -> 12", [words(11, 34)[0], words(11, 35)[0], words(23, 45)[0]],
              ["HALF PAST ELEVEN", "TWENTY FIVE TO TWELVE", "QUARTER TO TWELVE"])
        check("midnight", [words(0, 0), words(0, 4), words(0, 5)[0], words(0, 30)[0], words(0, 40)[0], words(23, 59)],
              [("TWELVE O'CLOCK", 0), ("TWELVE O'CLOCK", 4), "FIVE PAST TWELVE", "HALF PAST TWELVE", "TWENTY TO ONE",
               ("FIVE TO TWELVE", 4)])
        check("noon", [words(12, 0), words(11, 55)[0], words(12, 5)[0]],
              [("TWELVE O'CLOCK", 0), "FIVE TO TWELVE", "FIVE PAST TWELVE"])
        check("afternoon uses the same twelve words", [words(15, 15)[0], words(19, 50)[0]],
              ["QUARTER PAST THREE", "TEN TO EIGHT"])
        # the layout: every minute of the day fits in at most three lines of nine characters, nothing is lost
        most, longest, lost, wide = 0, 0, 0, 0
        for h in range(24):
            for m in range(60):
                lines = layout(h, m)
                texts = [" ".join(w for w, _ in ln) for ln in lines]
                most, longest = max(most, len(lines)), max(longest, max(len(t) for t in texts))
                lost += " ".join(texts) != words(h, m)[0] or sum(mark for ln in lines for _, mark in ln) != 1
                for style in (False, True):                  # drawn at the size picked for them, every line fits
                    wide = max(wide, max(smooth_width(t, word_size(lines, style), WEIGHT) for t in texts))
        check("fits the screen", (most, longest <= COLS, wide <= R - L + 1, lost), (3, True, True, 0))
        def plain(h, m):
            return [" ".join(w for w, _ in ln) for ln in layout(h, m)]
        def hour(h, m):
            return [w for ln in layout(h, m) for w, mark in ln if mark]
        check("lines", [plain(16, 25), plain(4, 0), plain(7, 15), plain(11, 45), plain(5, 5)],
              [["TWENTY", "FIVE PAST", "FOUR"], ["FOUR", "O'CLOCK"], ["QUARTER", "PAST", "SEVEN"], ["QUARTER", "TO TWELVE"],
               ["FIVE PAST", "FIVE"]])
        check("only the hour word is marked", [hour(5, 5), hour(4, 55), hour(10, 10), hour(4, 0)],
              [["FIVE"], ["FIVE"], ["TEN"], ["FOUR"]])
        check("FIVE PAST FIVE marks the second FIVE", layout(5, 5), [[("FIVE", False), ("PAST", False)], [("FIVE", True)]])
        # the app
        a, f = _app(D(2026, 12, 31, 23, 58))
        s = a.snapshot()
        check("snapshot", (s["h"], s["m"], s["style"], s["theme"], s["hint"], WDAYS[s["wd"]]), (23, 58, 0, 0, True, "THU"))
        f.m += 8
        check("hint ends", a.snapshot()["hint"], False)
        s1 = a.snapshot()
        f.t = D(2026, 12, 31, 23, 58, 59)
        check("same minute, same picture", a.snapshot(), s1)
        f.t = D(2027, 1, 1, 0, 0)
        s2 = a.snapshot()
        check("new year", (words(s2["h"], s2["m"]), s2["day"], s2["month"]), (("TWELVE O'CLOCK", 0), 1, 1))
        a.on_key("F9")
        check("F9 style", (a.snapshot()["style"], a.snapshot()["hint"]), (1, True))
        a.on_key("F9")
        check("F9 again", a.snapshot()["style"], 0)
        seen = []
        for _ in range(len(THEMES)):
            a.on_key("F10"); seen.append(a.snapshot()["theme"])
        check("F10 goes round the themes", seen, list(range(1, len(THEMES))) + [0])
        f.m += 5
        check("hint ends after a key", a.snapshot()["hint"], False)
        shots = [x[1] for x in previews()] + [s, s2, App(persist=False).snapshot()]
        for m in range(0, 60, 5):                            # every step, both styles, every theme
            for style in (0, 1):
                shots.append(dict(s, h=(m + 7) % 24, m=m + style, style=style, theme=(m // 5) % len(THEMES), hint=m % 2 == 0))
        for sn in shots:
            render(sn)
        print("wordclock sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_alarm():
    APP = "alarm"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79, 0x7A)
    RULES = ("EVERY DAY", "WEEKDAYS", "WEEKENDS", "ONCE")
    FIELDS = ("HOUR", "MINUTE", "ON/OFF", "REPEAT")
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    SLOTS = 3
    RING_S, BEEP_S, EDIT_S = 60, 3, 20                       # ring this long at most; beep this often; setting ends after
    TUNE = ((1760, 110), (1319, 110), (1760, 110), (1319, 110), (1760, 110), (1319, 110))
    DEFAULTS = ((7, 0, 0, 1), (9, 0, 0, 2), (12, 0, 0, 3))   # hour, minute, on, rule: nothing rings until it is switched on

    def valid(a):
        """An alarm is [hour, minute, on (0 or 1), index of its repeat rule]."""
        return (isinstance(a, list) and len(a) == 4 and all(type(v) is int for v in a)
                and 0 <= a[0] < 24 and 0 <= a[1] < 60 and a[2] in (0, 1) and 0 <= a[3] < len(RULES))

    def rings_on(rule, wd):
        """May an alarm with this rule ring on weekday wd (0 = Monday)? ONCE takes whichever day comes first."""
        return wd < 5 if rule == 1 else wd >= 5 if rule == 2 else True

    def next_ring(a, now):
        """When alarm `a` rings next: the first minute after the current one with its time, on a day its rule allows."""
        base = now.replace(second=0, microsecond=0)
        for d in range(8):                                   # every rule allows a day within a week
            t = (base + datetime.timedelta(days=d)).replace(hour=a[0], minute=a[1])
            if t > base and rings_on(a[3], t.weekday()):
                break
        return t

    def soonest(alarms, now):
        """(index, when) of the alarm that rings next among those switched on, or None when all are off."""
        best = None
        for i, a in enumerate(alarms):
            if a[2]:
                t = next_ring(a, now)
                if best is None or t < best[1]:
                    best = (i, t)
        return best

    def until(mins):
        if mins < 60:
            return "%d MIN" % mins
        if mins < 1440:
            return "%dH %02dM" % (mins // 60, mins % 60)
        return "%dD %dH" % (mins // 1440, mins % 1440 // 60)

    class App:
        def __init__(self, clock=datetime.datetime.now, persist=True, sound=None, mono=time.monotonic):
            self.clock, self.persist, self.mono = clock, persist, mono
            # previews and checks run with persist off: they stay silent unless they pass their own `sound`
            self.sound = sound or (beep if persist else (lambda *tones: None))
            d = {"alarms": []}
            s = load_settings(d) if persist else d
            saved = [list(a) for a in s["alarms"] if valid(a)]
            self.alarms = saved[:SLOTS] if len(saved) >= SLOTS else [list(a) for a in DEFAULTS]
            self.cursor, self.edit_until = 0, 0.0            # cursor 0 = view, then four fields for each alarm
            self.ring, self.ring_t0, self.next_beep = None, 0.0, 0.0
            self.last_min = clock().replace(second=0, microsecond=0)      # alarms ring when a new minute begins
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self): pass
        def _save(self):
            if self.persist:
                save_settings({"alarms": self.alarms})
        def on_key(self, key):
            mono = self.mono()
            self.hint_until = mono + 5
            if self.ring is not None:                        # while it rings every key only stops it
                self.ring = None
                return
            self.edit_until = mono + EDIT_S
            if key == "F9":
                self.cursor = (self.cursor + 1) % (SLOTS * len(FIELDS) + 1)
            elif self.cursor:
                a, field = self.alarms[(self.cursor - 1) // 4], (self.cursor - 1) % 4
                step = 1 if key == "F10" else -1
                if field == 0: a[0] = (a[0] + step) % 24
                elif field == 1: a[1] = (a[1] + step) % 60
                elif field == 2: a[2] = 1 - a[2]
                else: a[3] = (a[3] + step) % len(RULES)
                self._save()
        def _start_ring(self, due, mono):
            first = self.alarms[due[0]]
            self.ring, self.ring_t0, self.next_beep = (due[0], first[0], first[1], first[3]), mono, mono
            self.cursor = 0
            once = [i for i in due if self.alarms[i][3] == 3]
            for i in once:
                self.alarms[i][2] = 0                        # a ONCE alarm has done its job
            if once:
                self._save()
        def snapshot(self):
            now, mono = self.clock(), self.mono()
            cur = now.replace(second=0, microsecond=0)
            if cur != self.last_min:                         # a new minute has begun: is an alarm due?
                self.last_min = cur
                due = [i for i, a in enumerate(self.alarms)
                       if a[2] and (a[0], a[1]) == (cur.hour, cur.minute) and rings_on(a[3], cur.weekday())]
                if due:
                    self._start_ring(due, mono)
            if self.ring is not None and mono - self.ring_t0 >= RING_S:
                self.ring = None                             # nobody came: give up
            base = dict(hh=now.hour, mm=now.minute, wd=now.weekday(), day=now.day, month=now.month)
            if self.ring is not None:
                if mono >= self.next_beep:
                    self.next_beep = mono + BEEP_S
                    self.sound(*TUNE)
                return dict(base, ringing=True, flash=int(mono - self.ring_t0) % 2 == 0, ring=self.ring)
            if self.cursor and mono >= self.edit_until:
                self.cursor = 0
            nxt = soonest(self.alarms, now)
            return dict(base, ringing=False, cursor=self.cursor, rows=[tuple(a) for a in self.alarms],
                        nxt=(nxt[0], int((nxt[1] - cur).total_seconds()) // 60) if nxt else None,
                        hint=mono < self.hint_until)

    def attention(s):
        """Inside the carousel: come to the front while an alarm rings."""
        return bool(s.get("ringing"))

    ACCENT = SYS_ORANGE
    ROW_Y, ROW_H = 34, 13                                    # the first alarm card and its height; one pixel between cards

    def switch(cv, x, y, on):
        """A switch 15 x 9 pixels: green with the knob on the right when on, gray with the knob on the left when off."""
        cv.rrect(x, y, 15, 9, 4.5, SYS_GREEN if on else GRAY4)
        cv.dot(x + (10.5 if on else 4.5), y + 4.5, 3.0, LABEL if on else GRAY1)

    def cell(cv, text, x, y, size, colour, picked):
        """One value of an alarm row; the one being set stands on a pill in the accent. Returns the x where it ends."""
        w = smooth_width(text, size, 0.16)
        if picked:
            cv.rrect(x - 2, y - 2, w + 4, size + 4, 3, ACCENT)
        draw_smooth(cv, text, x, y, size, BLACK if picked else colour, 0.16)
        return x + w

    def big_time(cv, hh, mm, x, y, size, hour_c, min_c, colon_c):
        """HH:MM in large digits with a colour for each part; returns the x where it ends."""
        for text, colour in (("%02d" % hh, hour_c), (":", colon_c), ("%02d" % mm, min_c)):
            draw_smooth(cv, text, x, y, size, colour, 0.16)
            x += smooth_width(text, size, 0.16) + max(1, int(size * 0.12 + 0.5))
        return x

    def render(s):
        cv = Canvas()
        if s["ringing"]:                                     # the whole safe area in the accent, every other second
            i, hh, mm, rule = s["ring"]
            fg, big, sub = ACCENT, LABEL, GRAY1
            if s["flash"]:
                cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
                fg = big = sub = BLACK
            csmooth(cv, "ALARM %d" % (i + 1), 6, 10, fg, 0.17)
            csmooth(cv, "%02d:%02d" % (hh, mm), 22, 30, big, 0.17)
            csmooth(cv, RULES[rule], 59, 8, fg, 0.16)
            footer(cv, "F9-F11 STOP", sub)
            return cv
        c, rows, nxt = s["cursor"], s["rows"], s["nxt"]
        sel, field = divmod(c - 1, 4) if c else (-1, -1)
        header(cv, "SET ALARM %d" % (sel + 1) if c else "NEXT ALARM" if nxt else "ALARM", ACCENT,
               "%02d:%02d" % (s["hh"], s["mm"]))
        show = sel if c else nxt[0] if nxt else -1           # the big time: the alarm being set, or the next to ring
        if show < 0:
            x = L + smooth_width("--:--", 18, 0.16) + 8
            draw_smooth(cv, "--:--", L, 13, 18, GRAY3, 0.16)
            draw_smooth(cv, "ALL OFF", x, 18, 8, LABEL2, 0.15)
        else:
            x = big_time(cv, rows[show][0], rows[show][1], L, 13, 18, ACCENT if field == 0 else LABEL,
                         ACCENT if field == 1 else LABEL, GRAY1) + 4
            if c:
                draw_smooth(cv, FIELDS[field], x, 13, 8, ACCENT, 0.17)
                draw_smooth(cv, "ON" if rows[sel][2] else "OFF", x, 24, 8, SYS_GREEN if rows[sel][2] else GRAY2, 0.16)
            else:
                left = until(nxt[1])
                draw_smooth(cv, "IN", x, 13, 7, LABEL2, 0.15)
                draw_smooth(cv, left, x, 23, fit_size(left, R - x + 1, (9, 8, 7), 0.16), LABEL, 0.16)
        for i, (hh, mm, on, rule) in enumerate(rows):        # each alarm on its own card: time, repeat rule, switch
            y = ROW_Y + i * (ROW_H + 1)
            mine = i == sel
            first = bool(nxt) and nxt[0] == i and not c
            cv.rrect(X0 + 1, y, X1 - X0 - 1, ROW_H, 5, GRAY5 if mine else GRAY6)
            ink = ACCENT if first else LABEL if on else GRAY2
            x = cell(cv, "%02d" % hh, L + 3, y + 3, 8, ink, mine and field == 0) + 2
            draw_smooth(cv, ":", x, y + 3, 8, GRAY1 if on else GRAY2, 0.16)
            x = cell(cv, "%02d" % mm, x + 4, y + 3, 8, ink, mine and field == 1)
            cell(cv, RULES[rule], x + 5, y + 3, 7, LABEL2 if on else GRAY3, mine and field == 3)
            if mine and field == 2:
                cv.rrect(R - 19, y + 1, 17, ROW_H - 2, 5.5, ACCENT)
            switch(cv, R - 18, y + 2, on)
        if c:
            footer(cv, "F9 NEXT  F10 +  F11 -")
        elif s["hint"]:
            footer(cv, "F9 SET ALARMS")
        else:
            footer(cv, "%s %02d %s" % (WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1]), GRAY2)
        return cv

    class FakeTime:
        """A clock for previews and checks: the time of day and the monotonic seconds move together."""
        def __init__(self, t):
            self.t, self.m, self.beeps = t, 1000.0, 0
        def clock(self): return self.t
        def mono(self): return self.m
        def sound(self, *tones): self.beeps += 1
        def go(self, secs):
            self.t += datetime.timedelta(seconds=secs); self.m += secs
        def to(self, t):
            self.go((t - self.t).total_seconds())

    def _app(t, alarms):
        f = FakeTime(t)
        a = App(f.clock, persist=False, sound=f.sound, mono=f.mono)
        a.alarms = [list(x) for x in alarms]
        return a, f

    def previews():
        D = datetime.datetime
        sample = ((7, 30, 1, 1), (9, 0, 1, 2), (22, 30, 0, 3))
        a, f = _app(D(2026, 12, 2, 14, 31), sample)
        f.go(60)
        one = a.snapshot()                                   # the next alarm and the list
        for _ in range(6):
            a.on_key("F9")
        two = a.snapshot()                                   # setting the minute of alarm 2
        b, f = _app(D(2026, 12, 3, 7, 29, 58), sample)
        f.go(2)
        three = b.snapshot()                                 # ringing (silent: the sound is a stand-in)
        return [("1_next.png", one), ("2_set.png", two), ("3_ringing.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("valid()", [valid(x) for x in ([7, 30, 1, 1], [24, 0, 0, 0], [7, 60, 1, 0], [7, 30, 2, 0], [7, 30, 1, 4],
                                             [7, 30, True, 0], [7, 30, 1], "0730", None)], [True] + [False] * 8)
        check("rules by weekday", [[rings_on(r, wd) for wd in range(7)] for r in range(4)],
              [[True] * 7, [True] * 5 + [False] * 2, [False] * 5 + [True] * 2, [True] * 7])
        # when it rings next; 2026-12-02 is a Wednesday
        wed, fri, sat, sun = D(2026, 12, 2, 14, 32, 40), D(2026, 12, 4, 8, 0), D(2026, 12, 5, 10, 0), D(2026, 12, 6, 10, 0)
        check("every day: later today", next_ring([15, 0, 1, 0], wed), D(2026, 12, 2, 15, 0))
        check("every day: tomorrow", next_ring([7, 30, 1, 0], wed), D(2026, 12, 3, 7, 30))
        check("every day: the next minute counts, the current one is over", (next_ring([14, 33, 1, 0], wed),
                                                                            next_ring([14, 32, 1, 0], wed)),
              (D(2026, 12, 2, 14, 33), D(2026, 12, 3, 14, 32)))
        check("every day: across midnight", next_ring([0, 10, 1, 0], D(2026, 12, 31, 23, 50)), D(2027, 1, 1, 0, 10))
        check("every day: the weekend is like any other day", (next_ring([7, 30, 1, 0], fri), next_ring([7, 30, 1, 0], sat),
                                                                next_ring([7, 30, 1, 0], sun)),
              (D(2026, 12, 5, 7, 30), D(2026, 12, 6, 7, 30), D(2026, 12, 7, 7, 30)))
        check("weekdays: Friday morning, still to come", next_ring([8, 30, 1, 1], fri), D(2026, 12, 4, 8, 30))
        check("weekdays: Friday, after it rang -> Monday", next_ring([7, 30, 1, 1], fri), D(2026, 12, 7, 7, 30))
        check("weekdays: from Saturday and Sunday -> Monday", (next_ring([7, 30, 1, 1], sat), next_ring([7, 30, 1, 1], sun)),
              (D(2026, 12, 7, 7, 30), D(2026, 12, 7, 7, 30)))
        check("weekdays: Sunday night across midnight", next_ring([0, 0, 1, 1], D(2026, 12, 6, 23, 59)), D(2026, 12, 7, 0, 0))
        check("weekdays: Friday night, not Saturday 00:10", next_ring([0, 10, 1, 1], D(2026, 12, 4, 23, 50)), D(2026, 12, 7, 0, 10))
        check("weekends: from Wednesday -> Saturday", next_ring([9, 0, 1, 2], wed), D(2026, 12, 5, 9, 0))
        check("weekends: Saturday after it rang -> Sunday", next_ring([9, 0, 1, 2], sat), D(2026, 12, 6, 9, 0))
        check("weekends: Sunday after it rang -> next Saturday", next_ring([9, 0, 1, 2], sun), D(2026, 12, 12, 9, 0))
        check("weekends: Friday night across midnight", next_ring([0, 10, 1, 2], D(2026, 12, 4, 23, 50)), D(2026, 12, 5, 0, 10))
        check("weekends: Sunday night, not Monday 00:10", next_ring([0, 10, 1, 2], D(2026, 12, 6, 23, 50)), D(2026, 12, 12, 0, 10))
        check("once: today or tomorrow, whatever the weekday", (next_ring([15, 0, 1, 3], wed), next_ring([7, 30, 1, 3], wed),
                                                                next_ring([0, 10, 1, 3], D(2026, 12, 4, 23, 50)),
                                                                next_ring([9, 0, 1, 3], sun)),
              (D(2026, 12, 2, 15, 0), D(2026, 12, 3, 7, 30), D(2026, 12, 5, 0, 10), D(2026, 12, 7, 9, 0)))
        check("the soonest of those switched on", soonest([[7, 30, 1, 1], [9, 0, 1, 2], [15, 0, 0, 0]], fri),
              (1, D(2026, 12, 5, 9, 0)))
        check("a tie goes to the first", soonest([[9, 0, 0, 0], [7, 30, 1, 0], [7, 30, 1, 3]], wed)[0], 1)
        check("all off", soonest([[7, 30, 0, 1], [9, 0, 0, 2], [15, 0, 0, 0]], wed), None)
        check("until()", [until(n) for n in (1, 59, 60, 1018, 1439, 1440, 4000)],
              ["1 MIN", "59 MIN", "1H 00M", "16H 58M", "23H 59M", "1D 0H", "2D 18H"])
        # ringing: alarm 1 every day and alarm 2 once, both at 07:30
        a, f = _app(D(2026, 12, 2, 7, 29, 30), ((7, 30, 1, 0), (7, 30, 1, 3), (8, 0, 0, 0)))
        s = a.snapshot()
        check("before", (s["ringing"], s["nxt"], attention(s)), (False, (0, 1), False))
        f.go(29.9)
        check("one tenth of a second early", (a.snapshot()["ringing"], f.beeps), (False, 0))
        f.go(0.1)
        s = ring = a.snapshot()
        check("rings as the minute begins", (s["ringing"], s["flash"], s["ring"], f.beeps, attention(s)),
              (True, True, (0, 7, 30, 0), 1, True))
        check("the ONCE alarm switched itself off, the other stays on", [x[2] for x in a.alarms], [1, 0, 0])
        f.go(1); s = a.snapshot()
        check("flashes once a second, beeps every few", (s["flash"], f.beeps), (False, 1))
        check("same second, same picture", a.snapshot(), s)
        f.go(2); s = a.snapshot()
        check("second beep", (s["flash"], f.beeps), (False, 2))
        before = [list(x) for x in a.alarms]
        a.on_key("F10")
        s = a.snapshot()
        check("a key stops it and changes nothing else", (s["ringing"], s["cursor"], a.alarms, attention(s)),
              (False, 0, before, False))
        f.go(20); s = a.snapshot()
        check("only once in its minute", (s["ringing"], f.beeps, s["nxt"]), (False, 2, (0, 1440)))
        f.go(60)
        check("nor in the next", a.snapshot()["ringing"], False)
        f.to(D(2026, 12, 3, 7, 29, 59)); a.snapshot(); f.go(1); s = a.snapshot()
        check("the next day: the daily alarm again", (s["ringing"], s["ring"][0], a.alarms[1][2]), (True, 0, 0))
        seen, n0 = [], f.beeps
        for _ in range(RING_S):
            f.go(1); seen.append(a.snapshot()["ringing"])
        check("left alone it stops after a minute", (seen[:RING_S - 1] == [True] * (RING_S - 1), seen[-1], f.beeps - n0),
              (True, False, RING_S // BEEP_S - 1))
        f.go(5)
        check("and stays quiet", (a.snapshot()["ringing"], f.beeps - n0), (False, RING_S // BEEP_S - 1))
        # rules decide the day: 2026-12-05 is a Saturday
        b, f = _app(D(2026, 12, 5, 8, 59, 59), ((9, 0, 1, 1), (9, 0, 0, 0), (9, 1, 1, 2)))
        b.snapshot(); f.go(1)
        check("a weekday alarm is silent on Saturday, so is one switched off", (b.snapshot()["ringing"], f.beeps), (False, 0))
        f.go(60); s = b.snapshot()
        check("the weekend alarm rings", (s["ringing"], s["ring"]), (True, (2, 9, 1, 2)))
        b.on_key("F9")
        check("F9 stops it too, without starting to set", (b.snapshot()["ringing"], b.cursor), (False, 0))
        f.to(D(2026, 12, 5, 9, 5)); b.snapshot()
        f.to(D(2026, 12, 6, 9, 2)); s = b.snapshot()
        check("a minute that was slept through is not made up for; next is Monday", (s["ringing"], s["nxt"]), (False, (0, 1438)))
        c, f = _app(D(2026, 12, 2, 7, 30, 10), ((7, 30, 1, 0),) * 3)
        check("no ring when started in the middle of the minute", c.snapshot()["ringing"], False)
        # setting
        a, f = _app(D(2026, 12, 2, 14, 32), ((0, 0, 0, 0), (23, 59, 1, 3), (12, 0, 0, 2)))
        a.on_key("F10"); a.on_key("F11")
        check("in the view F10/F11 change nothing", (a.cursor, a.alarms[0]), (0, [0, 0, 0, 0]))
        a.on_key("F9"); a.on_key("F11")
        check("hour wraps down", (a.cursor, a.alarms[0]), (1, [23, 0, 0, 0]))
        a.on_key("F10"); a.on_key("F10")
        check("hour wraps up", a.alarms[0], [1, 0, 0, 0])
        a.on_key("F9"); a.on_key("F11")
        check("minute wraps down, the hour stays", (a.cursor, a.alarms[0]), (2, [1, 59, 0, 0]))
        a.on_key("F10"); a.on_key("F10")
        check("minute wraps up", a.alarms[0], [1, 1, 0, 0])
        a.on_key("F9"); a.on_key("F10")
        check("on", (a.cursor, a.alarms[0]), (3, [1, 1, 1, 0]))
        a.on_key("F11"); a.on_key("F11")
        check("off and on again", a.alarms[0], [1, 1, 1, 0])
        a.on_key("F9"); a.on_key("F11")
        check("repeat wraps down", (a.cursor, RULES[a.alarms[0][3]]), (4, "ONCE"))
        a.on_key("F10"); a.on_key("F10")
        check("repeat wraps up", RULES[a.alarms[0][3]], "WEEKDAYS")
        a.on_key("F9"); a.on_key("F10"); a.on_key("F9"); a.on_key("F10")
        check("then alarm 2", (a.cursor, a.alarms[1], a.alarms[0]), (6, [0, 0, 1, 3], [1, 1, 1, 1]))
        s = a.snapshot()
        check("snapshot while setting", (s["cursor"], s["rows"][1], s["nxt"]), (6, (0, 0, 1, 3), (1, 568)))
        steps = 0
        while a.cursor:
            a.on_key("F9"); steps += 1
        check("after alarm 3 comes the view", (steps, a.snapshot()["cursor"]), (7, 0))
        a.on_key("F9"); f.go(EDIT_S - 1)
        left = a.snapshot()["cursor"]
        f.go(1)
        check("setting ends by itself", (left, a.snapshot()["cursor"]), (1, 0))
        a.on_key("F9"); a.on_key("F9")
        a.alarms[2] = [14, 33, 1, 0]
        f.to(D(2026, 12, 2, 14, 33)); s = a.snapshot()
        check("an alarm interrupts setting", (s["ringing"], s["ring"][0], a.cursor), (True, 2, 0))
        a.on_key("F11")
        check("the key that stops it sets nothing", (a.snapshot()["ringing"], a.alarms[2], a.cursor), (False, [14, 33, 1, 0], 0))
        f.go(4)
        check("hint after a key", a.snapshot()["hint"], True)
        f.go(1)
        check("hint ends", a.snapshot()["hint"], False)
        quiet = App(persist=False)
        check("checks never beep", (quiet.sound is beep, quiet.sound((880, 100))), (False, None))
        shots = [x[1] for x in previews()] + [ring, dict(ring, flash=False), s, quiet.snapshot()]
        view = previews()[0][1]
        shots += [dict(view, cursor=k) for k in range(1, SLOTS * 4 + 1)]
        shots += [dict(view, nxt=None, rows=[(0, 0, 0, 0)] * 3, hint=True), dict(view, nxt=(2, 6 * 1440 + 61))]
        for sn in shots:
            render(sn)
            check("attention answers yes or no", attention(sn) in (True, False), True)
        print("alarm sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_moonphase():
    APP = "moonphase"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79,)
    SYNODIC = 29.530588853                                   # average days from one new moon to the next
    EPOCH = datetime.datetime(2000, 1, 6, 18, 14)            # a new moon (UTC)
    NAMES = ("NEW MOON", "WAXING CRESCENT", "FIRST QUARTER", "WAXING GIBBOUS",
             "FULL MOON", "WANING GIBBOUS", "LAST QUARTER", "WANING CRESCENT")
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    MAX_AHEAD, AHEAD_S = 99, 120                             # days one can look ahead; seconds until today comes back

    def phase(utc):
        """Where the moon is in its cycle at a naive UTC time: 0 new, 0.25 first quarter, 0.5 full, 0.75 last quarter."""
        return (utc - EPOCH).total_seconds() / 86400.0 / SYNODIC % 1.0

    def illumination(p):
        """The lit fraction of the disc, 0..1."""
        return (1.0 - math.cos(2.0 * math.pi * p)) / 2.0

    def name_index(p):
        """Eight equal parts of the cycle, the four main phases in the middle of theirs."""
        return int(p * 8.0 + 0.5) % 8

    def days_until(p, target, local):
        """Calendar days from the local day of `local` to the day the moon is next at `target`; 0 all through the
    day it happens, also once the moment itself has passed."""
        ahead = (target - p) % 1.0 * SYNODIC
        for d in (ahead - SYNODIC, ahead):                   # the last time it happened, then the next time
            n = ((local + datetime.timedelta(days=d)).date() - local.date()).days
            if n >= 0:
                return n
        return 0

    def lit(p, dx, dy, r, south=False):
        """Is the point (dx, dy) of a moon disc of radius r lit at phase p? Seen from the north a waxing moon is lit
    on the right; from the south everything is mirrored."""
        edge = math.sqrt(max(0.0, r * r + r - dy * dy)) * math.cos(2.0 * math.pi * p)     # where the shadow line is
        if south:
            dx = -dx
        return dx >= edge if p < 0.5 else dx <= -edge

    def real_clock():
        return datetime.datetime.now(), datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    class App:
        def __init__(self, clock=real_clock, persist=True, mono=time.monotonic):
            self.clock, self.persist, self.mono = clock, persist, mono    # clock() -> (local time, UTC time)
            d = {"south": False}
            self.s = load_settings(d) if persist else d
            self.ahead, self.ahead_until = 0, 0.0
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            now = self.mono()
            if key == "F9":
                self.s["south"] = not self.s["south"]
                if self.persist:
                    save_settings(self.s)
            elif key == "F10":
                self.ahead = min(MAX_AHEAD, self.ahead + 1)
            elif key == "F11":
                self.ahead = 0
            self.ahead_until = now + AHEAD_S
            self.hint_until = now + 5
        def snapshot(self):
            now = self.mono()
            if self.ahead and now >= self.ahead_until:
                self.ahead = 0                               # a page left on another day would mislead at a glance
            local, utc = self.clock()
            step = datetime.timedelta(days=self.ahead)
            local, utc = local + step, utc + step
            p = phase(utc)
            return dict(p=int(round(p * 100)) % 100, lit=int(round(illumination(p) * 100)), name=name_index(p),
                        full=days_until(p, 0.5, local), new=days_until(p, 0.0, local), wd=local.weekday(),
                        day=local.day, month=local.month, ahead=self.ahead, south=self.s["south"],
                        hint=now < self.hint_until)

    ACCENT, MOON, SHADE, MARE = SYS_PURPLE, (236, 230, 204), GRAY5, (188, 184, 166)
    SPOTS = ((-8, -7, 5), (5, -11, 3), (8, 1, 4), (-3, 8, 4), (-12, 4, 2), (9, 12, 2))     # dark patches: dx, dy, radius
    SUB = (-0.375, -0.125, 0.125, 0.375)                     # where a pixel is sampled across the shadow line

    def draw_moon(cv, cx, cy, r, p, south):
        """A smooth disc: the dark side first, then the lit part pixel by pixel, soft at the rim and at the shadow line."""
        cv.dot(cx + 0.5, cy + 0.5, r + 0.5, SHADE)
        turn = -1 if south else 1                            # from the south the whole disc is seen upside down
        for dy in range(-r - 1, r + 2):
            for dx in range(-r - 1, r + 2):
                rim = min(1.0, r + 1.0 - math.sqrt(dx * dx + dy * dy))
                if rim <= 0:
                    continue
                share = sum(lit(p, dx + o, dy, r, south) for o in SUB) / float(len(SUB))
                if share <= 0:
                    continue
                dark = max(0.0, min(1.0, max(q + 0.5 - math.sqrt((dx * turn - a) ** 2 + (dy * turn - b) ** 2)
                                             for a, b, q in SPOTS)))
                cv.blend(cx + dx, cy + dy, tuple(int(m + (d - m) * dark) for m, d in zip(MOON, MARE)), rim * share)

    def in_days(n):
        return "TODAY" if n == 0 else "1 DAY" if n == 1 else "%d DAYS" % n

    def render(s):
        cv = Canvas()
        away = s["ahead"] > 0
        tint = SYS_ORANGE if away else ACCENT                # another day than today is marked in orange
        date = "%s %02d %s" % (WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1])
        ahead = "+" + in_days(s["ahead"])
        if smooth_width(date, 8, 0.17) + smooth_width(ahead, 8, 0.14) > R - L - 5:
            ahead = "+%dD" % s["ahead"]                      # two digits: the short form leaves room for the date
        header(cv, date, tint, ahead if away else "TODAY", tint if away else LABEL2)
        draw_moon(cv, L + 21, 33, 20, s["p"] / 100.0, s["south"])
        draw_smooth(cv, "S" if s["south"] else "N", L, 47, 7, GRAY2, 0.15)
        x = L + 48
        for i, word in enumerate(NAMES[s["name"]].split()):
            draw_smooth(cv, word, x, 13 + i * 10, fit_size(word, R - x + 1, (8, 7)), LABEL2, 0.15)
        num = str(s["lit"])
        draw_smooth(cv, num, x, 35, 18, LABEL, 0.16)
        draw_smooth(cv, "%", x + smooth_width(num, 18, 0.16) + 3, 44, 9, LABEL2, 0.16)
        for i, (label, n) in enumerate((("FULL MOON", s["full"]), ("NEW MOON", s["new"]))):
            draw_smooth(cv, label, L, 57 + i * 10, 7, LABEL2, 0.15)
            rsmooth(cv, in_days(n), R, 57 + i * 10, 7, LABEL if n else ACCENT, 0.17)
        if s["hint"]:
            footer(cv, "F10 +1 DAY  F11 NOW" if away else "F9 N/S  F10 +1 DAY")
        else:
            footer(cv, ("SOUTHERN" if s["south"] else "NORTHERN") + " HEMISPHERE", GRAY2)
        return cv

    class FakeTime:
        """A clock for previews and checks: local time, UTC time and the monotonic seconds move together."""
        def __init__(self, utc, offset_hours=0):
            self.utc, self.off, self.m = utc, datetime.timedelta(hours=offset_hours), 1000.0
        def clock(self): return self.utc + self.off, self.utc
        def mono(self): return self.m
        def go(self, secs):
            self.utc += datetime.timedelta(seconds=secs); self.m += secs

    def _app(utc, offset_hours=0):
        t = FakeTime(utc, offset_hours)
        return App(t.clock, persist=False, mono=t.mono), t

    def previews():
        D = datetime.datetime
        a, t = _app(D(2026, 12, 19, 12, 30), 8)
        t.go(60)
        one = a.snapshot()                                   # waxing gibbous, a few days before full
        b, t = _app(D(2026, 12, 24, 2, 0), 8)
        t.go(60)
        two = b.snapshot()                                   # the day of the full moon
        c, t = _app(D(2026, 12, 2, 6, 32), 8)
        c.on_key("F9")
        for _ in range(3):
            c.on_key("F10")
        three = c.snapshot()                                 # southern view, three days ahead, with the key hint
        return [("1_gibbous.png", one), ("2_full.png", two), ("3_ahead_south.png", three)]

    def sim():
        D, ok = datetime.datetime, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        def near(a, b):                                      # distance between two points of the cycle, in days
            return abs((a - b + 0.5) % 1.0 - 0.5) * SYNODIC
        check("the reference new moon", (phase(EPOCH), illumination(0.0), name_index(0.0)), (0.0, 0.0, 0))
        # published moments (UTC): the average month must land within about a day of each
        for name, when, want, idx in (("new moon 2024-01-11", D(2024, 1, 11, 11, 57), 0.0, 0),
                                      ("full moon 2024-01-25", D(2024, 1, 25, 17, 54), 0.5, 4),
                                      ("full moon 2025-03-14", D(2025, 3, 14, 6, 55), 0.5, 4)):
            p = phase(when)
            check(name + ": within a day", near(p, want) < 1.0, True)
            check(name + ": name", NAMES[name_index(p)], NAMES[idx])
            pct = illumination(p) * 100
            check(name + ": lit", pct < 2.0 if want == 0.0 else pct > 98.0, True)
        check("lit fraction at the four main phases", [round(illumination(x), 6) for x in (0.0, 0.25, 0.5, 0.75)],
              [0.0, 0.5, 1.0, 0.5])
        check("half way between new and first quarter", round(illumination(0.125), 3), 0.146)
        # names: eight equal parts, each main phase in the middle of its part
        check("name boundaries", [name_index(x) for x in (0.0, 0.0624, 0.0626, 0.1874, 0.1876, 0.25, 0.3126, 0.4374,
                                                          0.4376, 0.5, 0.5624, 0.5626, 0.6876, 0.75, 0.8126, 0.9374,
                                                          0.9376, 0.9999)],
              [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 5, 6, 6, 7, 7, 0, 0])
        check("a week after new: waxing, about half", (NAMES[name_index(phase(EPOCH + datetime.timedelta(days=7.4)))],
                                                       round(illumination(phase(EPOCH + datetime.timedelta(days=7.4))), 1)),
              ("FIRST QUARTER", 0.5))
        # the lit side: right when waxing (north), left when waning; the southern view is the mirror image
        check("waxing crescent, north", (lit(0.1, 19, 0, 20), lit(0.1, -19, 0, 20), lit(0.1, 0, 0, 20)), (True, False, False))
        check("waxing crescent, south", (lit(0.1, 19, 0, 20, True), lit(0.1, -19, 0, 20, True)), (False, True))
        check("waning crescent, north", (lit(0.9, 19, 0, 20), lit(0.9, -19, 0, 20)), (False, True))
        check("first quarter: the right half", [lit(0.25, x, 0, 20) for x in (-10, -1, 1, 10)], [False, False, True, True])
        check("waning gibbous: only the right edge is dark", [lit(0.6, x, 0, 20) for x in (-19, 0, 15, 19)],
              [True, True, True, False])
        cells = [(x, y) for x in range(-20, 21) for y in range(-20, 21) if x * x + y * y <= 420]
        check("new: nothing lit, full: everything", (sum(lit(0.0, x, y, 20) for x, y in cells),
                                                     sum(lit(0.5, x, y, 20) for x, y in cells)), (0, len(cells)))
        for p in (0.07, 0.2, 0.33, 0.5, 0.61, 0.8, 0.96):
            share = sum(lit(p, x, y, 20) for x, y in cells) / float(len(cells))
            check("drawn share matches the lit fraction at %.2f" % p, abs(share - illumination(p)) < 0.03, True)
            check("mirror image at %.2f" % p, all(lit(p, x, y, 20) == lit(p, -x, y, 20, True) for x, y in cells), True)
        # days until: by calendar day, and "today" for the whole day of the event
        noon = D(2026, 6, 10, 12, 0)
        check("full in half a day is tomorrow", days_until(0.5 - 0.5 / SYNODIC, 0.5, noon), 1)
        check("full in six hours is today", days_until(0.5 - 0.25 / SYNODIC, 0.5, noon), 0)
        check("full six hours ago is still today", days_until(0.5 + 0.25 / SYNODIC, 0.5, noon), 0)
        check("full yesterday: the next one", days_until(0.5 + 0.75 / SYNODIC, 0.5, noon), 29)
        check("new moon from the first quarter", days_until(0.25, 0.0, noon), 22)
        # the app: 2024-01-25 around the full moon, local time = UTC + 8
        a, t = _app(D(2024, 1, 25, 4, 0), 8)
        s = a.snapshot()
        check("around the full moon", (NAMES[s["name"]], s["lit"] >= 99, s["full"] <= 1, 13 <= s["new"] <= 16, s["ahead"]),
              ("FULL MOON", True, True, True, 0))
        check("date shown is local", (WDAYS[s["wd"]], s["day"], s["month"]), ("THU", 25, 1))
        t.go(9)
        check("hint after start, then gone", (s["hint"], a.snapshot()["hint"]), (True, False))
        t.go(1800)
        check("half an hour later the picture is the same", a.snapshot(), dict(s, hint=False))
        a.on_key("F10"); a.on_key("F10")
        s2 = a.snapshot()
        check("two days ahead", (s2["ahead"], s2["day"], s2["hint"], (s2["p"] - s["p"]) % 100 in (6, 7)), (2, 27, True, True))
        for _ in range(MAX_AHEAD + 5):
            a.on_key("F10")
        check("look-ahead stops at its limit", a.snapshot()["ahead"], MAX_AHEAD)
        a.on_key("F11")
        check("F11 is today again", a.snapshot()["ahead"], 0)
        a.on_key("F10"); t.go(AHEAD_S - 1)
        left = a.snapshot()["ahead"]
        t.go(1)
        check("a forgotten look-ahead returns to today", (left, a.snapshot()["ahead"]), (1, 0))
        a.on_key("F9"); a.on_key("F11")
        check("F9 mirrors, F11 leaves the view alone", a.snapshot()["south"], True)
        a.on_key("F9")
        check("and back", a.snapshot()["south"], False)
        b, t = _app(D(2024, 1, 11, 12, 0))
        s = b.snapshot()
        check("around the new moon", (NAMES[s["name"]], s["lit"] <= 1, s["new"] <= 1, 13 <= s["full"] <= 16),
              ("NEW MOON", True, True, True))
        check("in_days", [in_days(n) for n in (0, 1, 2, 29)], ["TODAY", "1 DAY", "2 DAYS", "29 DAYS"])
        shots = [x[1] for x in previews()] + [s, s2, App(persist=False).snapshot()]
        for p in range(0, 100, 7):
            shots.append(dict(s, p=p, lit=int(round(illumination(p / 100.0) * 100)), name=name_index(p / 100.0),
                              south=p % 2 == 0, ahead=p, hint=p % 3 == 0))
        for sn in shots:
            render(sn)
        print("moonphase sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_suntimes():
    APP = "suntimes"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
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
        footer(cv, "F9> F10< F11 12/24H" if s["hint"] else "LOCAL TIME", GRAY1 if s["hint"] else GRAY2)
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
    return locals()

def _page_worktimer():
    APP = "worktimer"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    LABELS = ("WORK", "STUDY", "CODE", "MEETING", "EMAIL", "DESIGN", "WRITING", "CALLS", "ADMIN", "READING")
    SLOTS, CONFIRM_S = 4, 5
    DAY_MAX = 25 * 3600.0          # the longest local day (the clocks go back an hour)

    def local_midnight(t):
        """Epoch seconds of the local midnight that starts the day containing t."""
        try:
            d = datetime.datetime.fromtimestamp(t)
            return datetime.datetime(d.year, d.month, d.day).timestamp()
        except (OverflowError, OSError, ValueError):
            return t - t % 86400

    def clean(d):
        """Saved data -> (labels, selected, day, seconds, running, start, yesterday). Malformed parts fall back to
    their defaults; `day` is None when the times cannot be trusted and today has to start empty."""
        d = d if isinstance(d, dict) else {}
        def num(v, lo, hi):
            return type(v) in (int, float) and lo <= v <= hi           # not a number (NaN) fails every comparison
        labels, sel, secs, run, t0 = d.get("labels"), d.get("sel"), d.get("secs"), d.get("run"), d.get("t0")
        if not (isinstance(labels, list) and len(labels) == SLOTS):
            labels = list(range(SLOTS))
        out = []
        for n in labels:                                           # every project needs a label of its own
            if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
                n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
            out.append(n)
        day = float(d["day"]) if num(d.get("day"), 1, 1e11) else None
        if day is None or not (isinstance(secs, list) and len(secs) == SLOTS):
            secs = [0.0] * SLOTS
        secs = [float(v) if num(v, 0, DAY_MAX) else 0.0 for v in secs]
        if day is None or type(run) is not int or not 0 <= run < SLOTS or not num(t0, 1, 1e11):
            run, t0 = -1, 0.0
        yday = float(d["yday"]) if day is not None and num(d.get("yday"), 0, SLOTS * DAY_MAX) else 0.0
        return out, sel if type(sel) is int and 0 <= sel < SLOTS else 0, day, secs, run, float(t0), yday

    class App:
        def __init__(self, now=time.time, midnight=local_midnight, mono=time.monotonic, persist=True, saved=None):
            self.now, self.midnight, self.mono, self.persist = now, midnight, mono, persist
            d = {"labels": [], "sel": 0, "day": 0.0, "secs": [], "run": -1, "t0": 0.0, "yday": 0.0}
            st = clean(saved if saved is not None else load_settings(d) if persist else d)
            self.labels, self.sel, self.day, self.secs, self.run, self.t0, self.yday = st
            t = now()
            if self.day is None:
                self.day = midnight(t)
            self.t0 = min(self.t0, t)                              # a start in the future: the clock was set back
            self.armed, self.armed_until = -1, 0.0                 # project whose reset waits for a second F11
            self.hint_until, self.hint_key = mono() + 8, ""
            self._roll()
        def start(self): pass
        def stop(self): pass
        def state(self):
            return {"labels": list(self.labels), "sel": self.sel, "day": float(self.day), "secs": list(self.secs),
                    "run": self.run, "t0": float(self.t0), "yday": float(self.yday)}
        def _save(self):
            if self.persist:
                save_settings(self.state())
        def _today(self, i, t):
            """Seconds worked on project i today, up to wall time t."""
            return self.secs[i] + (max(0.0, t - max(self.t0, self.day)) if self.run == i else 0.0)
        def _roll(self):
            """Start a new day once local midnight has passed. A running project is split there: what came before
        midnight stays with the old day, the new day counts from midnight."""
            t = self.now()
            m = self.midnight(t)
            if m == self.day:
                return
            if abs(m - self.day) < 12 * 3600:                      # same day, midnight moved: the time zone was changed
                self.day = m
            elif m > self.day:
                end = self.midnight(self.day + 36 * 3600)          # the midnight that ended the saved day
                if self.run >= 0:
                    self.secs[self.run] += max(0.0, end - max(self.t0, self.day))
                if end == m:
                    self.yday = sum(self.secs)
                else:                                              # days in between: yesterday is a full day, or nothing
                    self.yday = m - self.midnight(m - 12 * 3600) if self.run >= 0 else 0.0
                self.secs, self.day, self.t0 = [0.0] * SLOTS, m, max(self.t0, m)
            else:                                                  # the clock went back a day or more: start clean
                self.secs, self.day, self.yday, self.t0 = [0.0] * SLOTS, m, 0.0, t
            self._save()
        def on_key(self, key):
            self._roll()
            t, now, i = self.now(), self.mono(), self.sel
            armed = self.armed == i and now < self.armed_until
            self.armed = -1                                        # any key but the confirming F11 calls the reset off
            if key == "F9":
                self.sel = (i + 1) % SLOTS
            elif key == "F10":
                was = self.run
                if was >= 0:
                    self.secs[was] = self._today(was, t)
                    self.run = -1
                if was != i:
                    self.run, self.t0 = i, t
            elif key == "F11":
                if self.run != i and self._today(i, t) < 1:        # nothing to lose: F11 picks the next free label
                    n = self.labels[i]
                    while True:
                        n = (n + 1) % len(LABELS)
                        if n not in self.labels:
                            break
                    self.labels[i], self.secs[i] = n, 0.0
                elif armed:
                    self.secs[i] = 0.0
                    if self.run == i:
                        self.t0 = t                                # still running: it counts from zero again
                else:
                    self.armed, self.armed_until = i, now + CONFIRM_S
            self.hint_until, self.hint_key = now + 5, key
            self._save()
        def snapshot(self):
            self._roll()
            t, now = self.now(), self.mono()
            times = [int(self._today(i, t)) for i in range(SLOTS)]
            left = self.hint_until - now                   # two hint lines in turn; after F11 its line comes at once
            return dict(sel=self.sel, labels=[LABELS[n] for n in self.labels], times=times, run=self.run, total=sum(times),
                        yday=int(self.yday), armed=self.armed == self.sel and now < self.armed_until,
                        hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

    ACCENT = SYS_BLUE

    def fmt(secs):
        h, r = divmod(secs, 3600)
        return "%d:%02d:%02d" % (h, r // 60, r % 60) if h else "%02d:%02d" % (r // 60, r % 60)

    def render(s):
        cv = Canvas()
        i = s["sel"]
        on, t = s["run"] == i, s["times"][i]
        header(cv, s["labels"][i], ACCENT, "RUN" if on else "STOPPED", SYS_GREEN if on else LABEL2)
        csmooth(cv, fmt(t), 12, 16, LABEL if on else GRAY1, 0.16)
        for k in range(SLOTS):                                     # every project on its own card; green is the one running
            y = 31 + k * 11
            live = s["run"] == k
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 10, 4, GRAY5 if k == i else GRAY6)
            if k == i:
                cv.rframe(X0 + 1, y, X1 - X0 - 1, 10, 4, ACCENT, 1.0)
            cv.dot(L + 5.5, y + 5, 2.0, SYS_GREEN if live else GRAY3)
            col = SYS_GREEN if live else LABEL if k == i else LABEL2
            draw_smooth(cv, s["labels"][k], L + 11, y + 2, 7, col, 0.16)
            rsmooth(cv, fmt(s["times"][k]), R - 4, y + 2, 7, col, 0.16)
        if s["armed"]:
            footer(cv, "RESET TODAY? F11", SYS_ORANGE)
        elif s["hint"] == 1:
            footer(cv, "F9 NEXT  F10 STOP" if on else "F9 NEXT  F10 START")
        elif s["hint"]:
            footer(cv, "F11 RESET TODAY" if on or t else "F11 NEXT LABEL")
        else:
            past = not s["total"] and s["yday"] > 0                # nothing yet today: show what yesterday came to
            footer(cv, "%s %s" % ("YESTERDAY" if past else "TOTAL", fmt(s["yday"] if past else s["total"])),
                   GRAY2 if past else LABEL2)
        return cv

    class FakeTime:
        """Wall clock and monotonic clock for previews and checks; days are cut at multiples of 86400 s."""
        def __init__(self, hour=9.0):
            self.t = 20789 * 86400 + hour * 3600
            self.m = 500.0
        def wall(self): return self.t
        def mono(self): return self.m
        def midnight(self, t): return t - t % 86400
        def go(self, secs):
            self.t += secs; self.m += secs
        def app(self, saved=None):
            return App(self.wall, self.midnight, self.mono, persist=False, saved=saved)

    def previews():
        f = FakeTime(15.5)
        day = f.midnight(f.t)
        a = f.app({"labels": [0, 2, 3, 4], "sel": 0, "day": day, "secs": [6412.0, 4980.0, 2700.0, 1335.0], "run": 0,
                   "t0": f.t - 1633, "yday": 0.0})
        a.hint_until = 0
        one = a.snapshot()
        a.on_key("F9"); a.on_key("F9")                             # another project selected while WORK goes on
        two = a.snapshot()
        a.on_key("F11")
        three = a.snapshot()
        return [("1_running.png", one), ("2_other_project.png", two), ("3_reset.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        f = FakeTime(9.0); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["labels"], s["times"], s["run"], s["total"], s["hint"], s["armed"]),
              (["WORK", "STUDY", "CODE", "MEETING"], [0, 0, 0, 0], -1, 0, 1, False))
        f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
        f.go(3); check("then no hint", a.snapshot()["hint"], 0)
        # start, stop, switch
        a.on_key("F10"); f.go(125.4)
        s = a.snapshot()
        check("F10 starts the selected project", (s["run"], s["times"], fmt(s["times"][0])), (0, [125, 0, 0, 0], "02:05"))
        a.on_key("F10"); f.go(600)
        check("F10 stops it and the time holds", (a.run, a.snapshot()["times"]), (-1, [125, 0, 0, 0]))
        a.on_key("F10"); f.go(60); a.on_key("F9"); f.go(40)
        check("selecting another project leaves the first running", (a.sel, a.run, a.snapshot()["times"]), (1, 0, [225, 0, 0, 0]))
        a.on_key("F10"); f.go(3700)
        s = a.snapshot()
        check("starting one stops the other", (s["run"], s["times"], s["total"]), (1, [225, 3700, 0, 0], 3925))
        check("hours", fmt(s["times"][1]), "1:01:40")
        for _ in range(3): a.on_key("F9")
        check("the selection wraps", a.sel, 0)
        # restart while running
        f.go(100)
        b = f.app(json.loads(json.dumps(a.state())))
        f.go(1800)
        check("a restart keeps the running project counting", (b.run, b.snapshot()["times"]), (1, [225, 5600, 0, 0]))
        f.go(-6000)                                                # the PC clock was set back to before the start
        c = f.app(json.loads(json.dumps(b.state()))); f.go(50)
        check("a start that lies in the future counts from now", c.snapshot()["times"], [225, 50, 0, 0])
        # the label rule and the reset
        f = FakeTime(9.0); a = f.app()
        a.on_key("F11")
        s = a.snapshot()
        check("F11 on an empty stopped project: next free label", (s["labels"][0], s["armed"]), ("EMAIL", False))
        a.labels = [9, 0, 1, 2]; a.on_key("F11")
        check("the labels wrap and skip those in use", a.snapshot()["labels"], ["MEETING", "WORK", "STUDY", "CODE"])
        a.on_key("F10"); f.go(0.3); a.on_key("F10"); a.on_key("F11")
        check("a fraction of a second is still nothing", a.snapshot()["labels"][0], "EMAIL")
        a.on_key("F10"); f.go(30); a.on_key("F11")
        s = a.snapshot()
        check("F11 on a running project asks first", (s["armed"], s["times"][0], s["labels"][0]), (True, 30, "EMAIL"))
        f.go(4.9); a.on_key("F11"); f.go(7)
        s = a.snapshot()
        check("the second F11 clears it; it runs on from zero", (s["armed"], s["times"][0], s["run"]), (False, 7, 0))
        a.on_key("F10"); a.on_key("F11"); f.go(5.1)
        check("the question times out", a.snapshot()["armed"], False)
        a.on_key("F11")
        check("so the next F11 only asks again", (a.snapshot()["armed"], a.snapshot()["times"][0]), (True, 7))
        a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F11")
        check("another key calls the reset off", (a.snapshot()["armed"], a.snapshot()["times"][0]), (True, 7))
        a.on_key("F11")
        s = a.snapshot()
        check("stopped project with time: two presses clear it", (s["times"][0], a.run, s["labels"][0]), (0, -1, "EMAIL"))
        a.on_key("F11")
        check("and then F11 changes the label again", a.snapshot()["labels"][0], "DESIGN")
        # midnight
        f = FakeTime(22.0); a = f.app()
        a.on_key("F10"); f.go(1800); a.on_key("F10"); a.on_key("F9"); a.on_key("F10")    # 30 min, then project 2 at 22:30
        f.go(1.5 * 3600 + 900)                                     # ... until 00:15
        s = a.snapshot()
        check("past midnight: today counts from midnight", (s["times"], s["run"], s["total"]), ([0, 900, 0, 0], 1, 900))
        check("and yesterday got the rest", (s["yday"], a.day), (1800 + 5400, f.midnight(f.t)))
        a.on_key("F10"); a.on_key("F9")
        s = a.snapshot()
        check("stopped after midnight", (s["times"], s["run"]), ([0, 900, 0, 0], -1))
        f = FakeTime(23.0); a = f.app(); a.on_key("F10"); f.go(1800)
        saved = json.loads(json.dumps(a.state()))
        f.go(3 * 3600)                                             # closed at 23:30, opened again at 02:30
        b = f.app(saved); s = b.snapshot()
        check("split at midnight across a restart", (s["times"], s["yday"], s["run"]), ([9000, 0, 0, 0], 3600, 0))
        f.go(2 * 86400)
        s = b.snapshot()
        check("left running for days: a full yesterday, today from midnight", (s["times"][0], s["yday"]), (9000, 86400))
        b.on_key("F10"); f.go(86400)
        s = b.snapshot()
        check("a new day starts empty", (s["times"], s["yday"], s["total"]), ([0, 0, 0, 0], 9000, 0))
        f.go(3 * 86400)
        check("days without the app leave no yesterday", b.snapshot()["yday"], 0)
        b.on_key("F10"); f.go(50); f.t -= 5 * 86400
        s = b.snapshot()
        check("the clock set back by days: start clean, no negative time", (s["times"], s["yday"], b.day),
              ([0] * 4, 0, f.midnight(f.t)))
        # a change of time zone moves midnight by a few hours: that is not a new day
        zone = [0]
        f = FakeTime(10.0)
        a = App(f.wall, lambda t: t - (t + zone[0]) % 86400, f.mono, persist=False)
        a.on_key("F10"); f.go(600); a.on_key("F10")
        zone[0] = 3 * 3600
        check("time zone change keeps today's times", (a.snapshot()["times"], a.day), ([600, 0, 0, 0], f.t - (f.t + 10800) % 86400))
        # save data
        base = ([0, 1, 2, 3], 0, None, [0.0] * 4, -1, 0.0, 0.0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], "x", {}, {"labels": 3, "secs": "x", "day": "today", "run": 2, "t0": 5.0},
                                  {"day": float("nan"), "secs": [1, 2, 3, 4], "run": 1, "t0": 99.0, "yday": 50.0},
                                  {"day": True, "sel": 7, "yday": -1})], [base] * 7)
        check("bad values are repaired one by one",
              clean({"labels": [3, 3, "x", 42], "sel": 2, "day": 1e9, "secs": [10, -1, 1e9, None], "run": 9, "t0": 1e9,
                     "yday": float("inf")}), ([3, 0, 1, 2], 2, 1e9, [10.0, 0.0, 0.0, 0.0], -1, 0.0, 0.0))
        check("a good save is kept", clean({"labels": [4, 5, 6, 7], "sel": 3, "day": 1e9, "secs": [1.5, 2, 3, 4], "run": 2,
                                            "t0": 1e9 + 5, "yday": 77.0}),
              ([4, 5, 6, 7], 3, 1e9, [1.5, 2.0, 3.0, 4.0], 2, 1e9 + 5, 77.0))
        check("local midnight", local_midnight(time.mktime((2026, 12, 2, 15, 30, 0, 0, 0, -1))),
              time.mktime((2026, 12, 2, 0, 0, 0, 0, 0, -1)))
        check("the labels fit their row", [x for x in LABELS if len(x) > 9 or LABELS.count(x) > 1], [])
        d = App(persist=False)
        check("without arguments", (d.snapshot()["times"], d.run), ([0, 0, 0, 0], -1))
        render(d.snapshot())
        render(dict(a.snapshot(), yday=7200, total=0, times=[0] * 4, hint=False))      # the YESTERDAY line
        for hint in (1, 2):
            render(dict(s, hint=hint, run=0)); render(dict(s, hint=hint, run=-1)); render(dict(s, hint=hint, times=[0] * 4))
        for _, sn in previews():
            render(sn)
        print("worktimer sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_habits():
    APP = "habits"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    LABELS = ("EXERCISE", "READ", "WATER", "SLEEP 8H", "MEDITATE", "WALK", "STUDY", "NO SUGAR", "STRETCH", "JOURNAL",
              "VITAMINS", "PRACTICE", "NO PHONE", "EARLY UP", "TIDY UP", "COOK", "FLOSS", "LANGUAGE", "MUSIC",
              "DRAW")                                              # eight characters at most
    HABITS, KEEP = 5, 60

    def clean(d):
        """Saved data -> (labels, ticked days, first day of the window, carry, cursor). Days are date ordinals; whatever
    is malformed falls back to its default."""
        d = d if isinstance(d, dict) else {}
        labels, days, first, carry, cur = d.get("labels"), d.get("days"), d.get("first"), d.get("carry"), d.get("cur")
        if not (isinstance(labels, list) and len(labels) == HABITS):
            labels = list(range(HABITS))
        out = []
        for n in labels:                                           # every habit needs a label of its own
            if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
                n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
            out.append(n)
        if not (isinstance(days, list) and len(days) == HABITS):
            days = [[]] * HABITS
        days = [{o for o in v if type(o) is int and 0 < o < 4000000} if isinstance(v, list) else set() for v in days]
        first = first if type(first) is int and 0 < first < 4000000 else None
        if first is None or not (isinstance(carry, list) and len(carry) == HABITS):
            carry = [0] * HABITS
        carry = [n if type(n) is int and 0 <= n < 100000 else 0 for n in carry]
        return out, days, first, carry, cur if type(cur) is int and 0 <= cur < HABITS else 0

    def streak(days, carry, first, today):
        """Consecutive ticked days ending today, or ending yesterday while today is not ticked yet. `carry` is the run
    of ticked days that ended just before `first`, the oldest day still kept in `days`."""
        o, n = today if today in days else today - 1, 0
        while o >= first and o in days:
            n, o = n + 1, o - 1
        return n + carry if n and o < first else n

    class App:
        def __init__(self, today=datetime.date.today, mono=time.monotonic, persist=True, saved=None):
            self.today, self.mono, self.persist = today, mono, persist
            d = {"labels": [], "days": [], "first": 0, "carry": [], "cur": 0}
            st = clean(saved if saved is not None else load_settings(d) if persist else d)
            self.labels, self.days, self.first, self.carry, self.cur = st
            self.seen, self.ver, self.key, self.rows = None, 0, None, []
            self._roll(today().toordinal())
            self.hint_until, self.hint_key = mono() + 8, ""
        def start(self): pass
        def stop(self): pass
        def state(self):
            return {"labels": list(self.labels), "days": [sorted(v) for v in self.days], "first": self.first,
                    "carry": list(self.carry), "cur": self.cur}
        def _roll(self, t):
            """Move the window of kept days up to today (ordinal t). Ticked days that drop out of it live on as a number
        per habit: the run of ticked days that ended just before the window, so a long streak stays whole."""
            self.seen, new = t, t - KEEP + 1
            if self.first is None or t <= self.first:              # nothing saved, or the date went far back: start over
                self.first, self.carry = new, [0] * HABITS
            elif self.first < new:
                lo = max(self.first, new - 500)                    # days longer ago cannot reach the window any more
                for h in range(HABITS):
                    n = self.carry[h] if lo == self.first else 0
                    for o in range(lo, new):
                        n = n + 1 if o in self.days[h] else 0
                    self.carry[h] = n
                self.first = new
            self.days = [{o for o in v if o >= self.first} for v in self.days]
        def on_key(self, key):
            t, h = self.today().toordinal(), self.cur
            if t != self.seen:
                self._roll(t)
            if key == "F9":
                self.cur = (h + 1) % HABITS
            elif key == "F10":
                self.days[h] ^= {t}
            elif key == "F11":                                     # only the name changes: the ticks stay
                n = self.labels[h]
                while True:
                    n = (n + 1) % len(LABELS)
                    if n not in self.labels:
                        break
                self.labels[h] = n
            self.ver += 1
            self.hint_until, self.hint_key = self.mono() + 5, key
            if self.persist:
                save_settings(self.state())
        def snapshot(self):
            t = self.today().toordinal()
            if t != self.seen:
                self._roll(t)
            if self.key != (t, self.ver):                          # the rows change only with a key or with the date
                self.key = (t, self.ver)
                self.rows = [(LABELS[self.labels[h]], t in v, streak(v, self.carry[h], self.first, t),
                              [o in v for o in range(t - 6, t + 1)]) for h, v in enumerate(self.days)]
            left = self.hint_until - self.mono()           # two hint lines in turn; after F11 its line comes at once
            return dict(rows=self.rows, cur=self.cur, done=sum(r[1] for r in self.rows),
                        hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

    ACCENT = SYS_GREEN
    ROW_H = 13                                                     # five rows, one pixel apart

    def render(s):
        cv = Canvas()
        for k, (label, done, run, week) in enumerate(s["rows"]):
            y = 2 + k * (ROW_H + 1)
            sel = k == s["cur"]
            if sel:
                cv.rrect(X0, y, X1 - X0 + 1, ROW_H, 5, GRAY5)
            if done:                                               # a filled circle with a check mark, or an empty ring
                cv.dot(L + 5.5, y + 6.5, 4.5, ACCENT)
                cv.polyline([(L + 3.3, y + 6.6), (L + 4.9, y + 8.2), (L + 7.8, y + 4.8)], 1.4, BLACK)
            else:
                cv.ring(L + 5.5, y + 6.5, 3.8, 1.3, LABEL2 if sel else GRAY2)
            txt = "%dD" % run if run < 100 else str(min(run, 999))
            rsmooth(cv, txt, 105, y + 3, 7, ACCENT if run and done else LABEL2 if run else GRAY3, 0.16)   # dimmer: today open
            room = 105 - smooth_width(txt, 7, 0.16) - 3 - (L + 13)
            size = fit_size(label, room, (8, 7))
            draw_smooth(cv, label, L + 13, y + (ROW_H - size + 1) // 2, size, LABEL if sel else LABEL2, 0.15)
            for i, on in enumerate(week):
                cx = 110.5 + i * 4.5
                if on:
                    cv.dot(cx, y + 6.5, 1.7, ACCENT)
                elif i == 6:
                    cv.ring(cx, y + 6.5, 1.3, 0.9, GRAY1)          # today, not ticked yet
                else:
                    cv.dot(cx, y + 6.5, 1.7, GRAY3 if sel else GRAY4)
        n = len(s["rows"])
        if s["hint"]:
            footer(cv, "F9 NEXT  F10 TICK" if s["hint"] == 1 else "F11 CHANGE LABEL")
        elif s["done"] == n:
            footer(cv, "ALL %d DONE TODAY" % n, ACCENT)
        else:
            footer(cv, "%d/%d DONE TODAY" % (s["done"], n), LABEL2)
        return cv

    class FakeDay:
        """The date and the monotonic clock for previews and checks."""
        def __init__(self):
            self.d, self.m = datetime.date(2026, 12, 2), 1000.0
        def today(self): return self.d
        def mono(self): return self.m
        def go(self, days=1):
            self.d += datetime.timedelta(days=days)
        def app(self, saved=None):
            return App(self.today, self.mono, persist=False, saved=saved)

    def previews():
        f = FakeDay(); t = f.d.toordinal()
        def back(*ago):
            return [t - a for a in ago]
        a = f.app({"labels": [0, 1, 2, 3, 4], "first": t - KEEP + 1, "carry": [0, 0, 0, 0, 0], "cur": 1,
                   "days": [back(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11), back(1, 2, 3, 5, 6), back(0, 1, 3, 4, 6),
                            back(2, 3, 4, 5), back(0, 2, 5, 6)]})
        a.hint_until = 0
        one = a.snapshot()
        b = f.app({"labels": [5, 1, 7, 8, 9], "first": t - KEEP + 1, "carry": [64, 0, 0, 0, 0], "cur": 4,
                   "days": [back(*range(KEEP)), back(*range(31)), back(0, 1, 2, 3, 4, 5), back(0, 1, 2, 4, 5, 6),
                            back(0, 1, 3, 4, 5, 6)]})
        b.hint_until = 0
        two = b.snapshot()
        c = f.app()
        c.on_key("F10"); c.on_key("F9"); c.on_key("F9"); c.on_key("F11")
        three = c.snapshot()
        return [("1_today.png", one), ("2_all_done.png", two), ("3_first_day.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        f = FakeDay(); a = f.app()
        def row(h=0):
            r = a.snapshot()["rows"][h]
            return r[1], r[2]
        s = a.snapshot()
        check("fresh start", (s["rows"][0], s["rows"][4][0], s["cur"], s["done"], s["hint"]),
              (("EXERCISE", False, 0, [False] * 7), "MEDITATE", 0, 0, 1))
        f.m += 6
        check("the second hint line", a.snapshot()["hint"], 2)
        f.m += 3
        check("then no hint", a.snapshot()["hint"], 0)
        a.on_key("F10")
        check("F10 ticks today", (row(), a.snapshot()["done"], a.snapshot()["hint"]), ((True, 1), 1, 1))
        a.on_key("F10")
        check("F10 again takes the tick back", (row(), a.snapshot()["done"]), ((False, 0), 0))
        a.on_key("F10")
        for _ in range(3):
            f.go(); a.on_key("F10")
        check("a streak grows day by day", row(), (True, 4))
        f.go()
        check("a new day starts unticked, the streak holds until the day is over", row(), (False, 4))
        check("the last seven days", a.snapshot()["rows"][0][3], [False, False, True, True, True, True, False])
        a.on_key("F10")
        check("ticked in time", row(), (True, 5))
        f.go(2)
        check("a missed day ends the streak", row(), (False, 0))
        a.on_key("F10")
        check("a streak does not cross a gap", row(), (True, 1))
        f.go(); a.on_key("F10"); f.go()
        check("after the gap it counts from the new start, today still open", row(), (False, 2))
        check("streak()", [streak({5, 6, 8, 9, 10}, 0, 1, t) for t in (10, 11, 12, 7, 6, 4)], [3, 3, 0, 2, 2, 0])
        check("streak() with a carry", [streak({5, 6, 7}, 9, 5, t) for t in (7, 8, 9)] + [streak({6, 7}, 9, 5, 7)], [12, 12, 0, 2])
        check("the labels fit their column", [x for x in LABELS if len(x) > 8 or LABELS.count(x) > 1], [])
        # cursor and labels
        a.on_key("F9")
        check("F9 moves the cursor", (a.cur, a.snapshot()["cur"]), (1, 1))
        for _ in range(4): a.on_key("F9")
        check("the cursor wraps", a.cur, 0)
        before = a.snapshot()["rows"][0]
        a.on_key("F11")
        after = a.snapshot()["rows"][0]
        check("F11 gives the next label that is not in use", (after[0], [r[0] for r in a.snapshot()["rows"]][1:]),
              ("WALK", ["READ", "WATER", "SLEEP 8H", "MEDITATE"]))
        check("the label change keeps the history", (after[1:], a.snapshot()["hint"]), (before[1:], 2))
        a.labels[0] = len(LABELS) - 1; a.on_key("F11")
        check("the label list wraps", a.snapshot()["rows"][0][0], "EXERCISE")
        # sixty days of history, and a streak longer than that
        f = FakeDay(); a = f.app()
        a.on_key("F9"); a.on_key("F10"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
        day1 = f.d.toordinal()
        for _ in range(69):
            a.on_key("F10"); f.go()
        a.on_key("F10")
        check("only sixty days are kept", (len(a.days[0]), min(a.days[0]), max(a.days[0])),
              (KEEP, f.d.toordinal() - KEEP + 1, f.d.toordinal()))
        check("but the streak goes on", row(), (True, 70))
        check("a single old tick is gone", (a.days[1], a.carry[1], day1 < a.first), (set(), 0, True))
        b = f.app(json.loads(json.dumps(a.state())))
        check("what is saved comes back", (b.days, b.carry, b.labels, b.cur, b.snapshot()["rows"]),
              (a.days, a.carry, a.labels, a.cur, a.snapshot()["rows"]))
        f.go(30)
        check("thirty days away: the streak is over", row(), (False, 0))
        a.on_key("F10"); f.go(40); a.on_key("F9")
        check("old ticks are dropped and count for nothing", (len(a.days[0]), a.carry[0], row()), (1, 0, (False, 0)))
        f.go(400); a.on_key("F9")
        check("a long absence empties the history", (a.days[0], a.carry, a.first), (set(), [0] * 5, f.d.toordinal() - KEEP + 1))
        a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F10"); f.go(-1)
        check("the date one day back: nothing is thrown away", (len(a.days[0]), row()), (1, (False, 0)))
        f.go(-200)
        check("the date far back: start over", (a.snapshot()["done"], a.first), (0, f.d.toordinal() - KEEP + 1))
        # save data
        t = f.d.toordinal()
        base = ([0, 1, 2, 3, 4], [set()] * 5, None, [0] * 5, 0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], "x", {}, {"labels": "abc", "days": 5, "first": "x", "carry": None, "cur": 9},
                                  {"days": [1, 2, 3, 4, 5], "carry": [1, 1, 1, 1, 1], "first": -4},
                                  {"days": [[t]] * 4, "cur": True, "labels": [1, 2, 3]})], [base] * 7)
        check("bad values are repaired one by one",
              clean({"labels": [9, 9, -1, "x", 3], "days": [[t, t, "x", 1.5, -2, None], "x", [], [t - 1], [10 ** 9]],
                     "first": t - 9, "carry": [3, -1, "x", 10 ** 7, 0], "cur": 4}),
              ([9, 0, 1, 2, 3], [{t}, set(), set(), {t - 1}, set()], t - 9, [3, 0, 0, 0, 0], 4))
        c = f.app({"labels": [0, 1, 2, 3, 4], "days": [[t - 1, t - 2, t - 300], [], [], [], []], "first": 7, "carry": [9] * 5})
        check("old save data is pruned when it is loaded", (c.days[0], c.first, c.carry[0], c.snapshot()["rows"][0][2]),
              ({t - 1, t - 2}, t - KEEP + 1, 0, 2))
        d = App(persist=False)
        check("without arguments", (d.snapshot()["done"], len(d.snapshot()["rows"])), (0, 5))
        d.start(); d.stop()
        render(d.snapshot())
        render(dict(a.snapshot(), hint=1)); render(dict(a.snapshot(), hint=2))
        render(dict(d.snapshot(), rows=[("PRACTICE", True, 1234, [True] * 7)] * 5, done=5, hint=0))
        for _, sn in previews():
            render(sn)
        print("habits sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_water():
    APP = "water"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    STEPS = (0, 30, 45, 60, 90, 120)               # minutes without a glass before the reminder; 0 = off
    GOAL_MIN, GOAL_MAX, TOP = 4, 12, 99
    QUIET_END, QUIET_START = 7 * 3600, 22 * 3600   # seconds of the day: reminders only from 07:00 to 22:00
    ALERT_S = 20

    def clean(d):
        """Saved data -> (day, glass times, goal, step, first use, start of the wait). Times are seconds of that day;
    whatever is malformed falls back to its default."""
        d = d if isinstance(d, dict) else {}
        def sod(v, low=0):
            return type(v) is int and low <= v < 86400
        day, times, goal, step = d.get("day"), d.get("times"), d.get("goal"), d.get("step")
        day = day if type(day) is int and 0 < day < 4000000 else 0
        if not (day and isinstance(times, list) and len(times) <= TOP and all(sod(v) for v in times)):
            times = []
        return (day, list(times), goal if type(goal) is int and GOAL_MIN <= goal <= GOAL_MAX else 8,
                step if type(step) is int and 0 <= step < len(STEPS) else 3,
                d["first"] if day and sod(d.get("first")) else 0, d["since"] if day and sod(d.get("since"), -1) else -1)

    class App:
        def __init__(self, now=datetime.datetime.now, mono=time.monotonic, sound=beep, persist=True, saved=None):
            self.now, self.mono, self.sound, self.persist = now, mono, sound, persist
            d = {"day": 0, "times": [], "goal": 8, "step": 3, "first": 0, "since": -1}
            st = clean(saved if saved is not None else load_settings(d) if persist else d)
            self.day, self.times, self.goal, self.step, self.first, self.since = st
            self.alert_at = None                   # second of the day at which the reminder on screen began
            self.hint_until, self.hint_key = mono() + 8, ""
            self._clock()
        def start(self): pass
        def stop(self): pass
        def state(self):
            return {"day": self.day, "times": list(self.times), "goal": self.goal, "step": self.step, "first": self.first,
                    "since": self.since}
        def _save(self):
            if self.persist:
                save_settings(self.state())
        def _clock(self):
            """The second of the day. A new day starts empty, and its first use is where the first wait begins."""
            n = self.now()
            day, sod = n.toordinal(), n.hour * 3600 + n.minute * 60 + n.second
            if day != self.day:
                self.day, self.times, self.first, self.since, self.alert_at = day, [], sod, -1, None
                self._save()
            return sod
        def _next(self):
            """The second of the day after which the next reminder is due, or None if none will come today. The wait
        starts at the last glass, the day's first use, the last reminder or 07:00, whichever is latest."""
            mins = STEPS[self.step]
            if not mins or len(self.times) >= self.goal:
                return None
            at = max([self.first, self.since, QUIET_END] + self.times[-1:]) + mins * 60
            return at if at < QUIET_START else None
        def on_key(self, key):
            sod = self._clock()
            self.alert_at = None                                   # any key answers the reminder
            if key == "F9":
                if len(self.times) < TOP:
                    self.times.append(sod)
            elif key == "F10":
                if self.times:
                    self.times.pop()
                else:                                              # nothing to undo: F10 sets the goal instead
                    self.goal = self.goal + 1 if self.goal < GOAL_MAX else GOAL_MIN
            elif key == "F11":
                self.step = (self.step + 1) % len(STEPS)
                self.since = sod                                   # the wait starts again with the new interval
            self.hint_until, self.hint_key = self.mono() + 5, key
            self._save()
        def snapshot(self):
            sod = self._clock()
            at = self._next()
            if at is not None and at < sod < QUIET_START:
                self.since = self.alert_at = sod                   # once per interval: the next wait starts here
                self.sound((880, 160), (1320, 240))
                self._save()
                at = self._next()
            alert = self.alert_at is not None and 0 <= sod - self.alert_at < ALERT_S
            n, left = len(self.times), self.hint_until - self.mono()   # two hint lines in turn; after F11 its own at once
            if n >= self.goal: status = "goal"
            elif not STEPS[self.step]: status = "off"
            elif at is None or not QUIET_END <= sod < QUIET_START: status = "quiet"
            else: status = "wait"
            return dict(count=n, goal=self.goal, mins=STEPS[self.step], alert=alert, status=status,
                        ago=max(0, sod - self.times[-1]) // 60 if n else -1,
                        wait=max(1, (at - sod + 59) // 60) if status == "wait" else 0,
                        hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

    def attention(s):
        """Inside the carousel: come to the front for 20 seconds when it is time for a glass."""
        return bool(s.get("alert"))

    ACCENT = SYS_CYAN

    def glasses(cv, n, goal, y, full, empty):
        """One small rounded glass per glass of the goal, the ones drunk filled."""
        pitch = min(13, (R - L + 1) // goal)
        x = CX - (goal * pitch - 3) // 2
        for i in range(goal):
            cv.rrect(x + i * pitch, y, pitch - 3, 12, 2.5, full if i < n else empty)

    def last_text(ago):
        if ago < 0:
            return "NO GLASS YET TODAY"
        if ago < 60:
            return "LAST %d MIN AGO" % ago if ago else "LAST GLASS JUST NOW"
        return "LAST %dH %02dM AGO" % divmod(ago, 60)

    def render(s):
        cv = Canvas()
        n, goal, done = s["count"], s["goal"], s["count"] >= s["goal"]
        a, b = str(n), "/%d" % goal                                # "5/8": the count big, the goal smaller beside it
        w = smooth_width(a, 28, 0.16) + 3 + smooth_width(b, 14, 0.16)
        x = CX - w / 2.0
        if s["alert"]:                                             # time for a glass: the whole page in the accent
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            csmooth(cv, "TIME FOR A GLASS", 5, 8, BLACK, 0.17)
            draw_smooth(cv, a, x, 18, 28, BLACK, 0.16)
            draw_smooth(cv, b, x + smooth_width(a, 28, 0.16) + 3, 32, 14, BLACK, 0.16)
            glasses(cv, n, goal, 52, BLACK, (60, 150, 190))
            footer(cv, last_text(s["ago"]), BLACK)
            return cv
        header(cv, "WATER", ACCENT, "EVERY %dM" % s["mins"] if s["mins"] else "REMIND OFF")
        draw_smooth(cv, a, x, 13, 28, SYS_GREEN if done else LABEL, 0.16)
        draw_smooth(cv, b, x + smooth_width(a, 28, 0.16) + 3, 27, 14, LABEL2, 0.16)
        glasses(cv, n, goal, 46, SYS_GREEN if done else ACCENT, GRAY5)
        csmooth(cv, last_text(s["ago"]), 63, 7, LABEL2, 0.15)
        if s["hint"] == 1:
            footer(cv, "F9 GLASS  F10 UNDO" if n else "F9 GLASS  F10 GOAL")
        elif s["hint"]:
            footer(cv, "F11 REMINDER TIME")
        elif s["status"] == "wait":
            footer(cv, "REMINDER IN %d MIN" % s["wait"], GRAY2)
        else:
            text = {"goal": "GOAL REACHED", "off": "REMINDER OFF", "quiet": "QUIET UNTIL 07:00"}[s["status"]]
            footer(cv, text, SYS_GREEN if done else GRAY2)
        return cv

    class FakeNow:
        """The date and time, the monotonic clock and a silent beep for previews and checks."""
        def __init__(self, hour=9, minute=0):
            self.dt, self.m, self.beeps = datetime.datetime(2026, 12, 2, hour, minute), 1000.0, 0
        def now(self): return self.dt
        def mono(self): return self.m
        def sound(self, *tones):
            self.beeps += 1
        def go(self, secs):
            self.dt += datetime.timedelta(seconds=secs); self.m += secs
        def to(self, hour, minute=0, second=0):
            self.go((self.dt.replace(hour=hour, minute=minute, second=second) - self.dt).total_seconds())
        def app(self, saved=None):
            return App(self.now, self.mono, self.sound, persist=False, saved=saved)

    def previews():
        f = FakeNow(14, 32)
        day, hm = f.dt.toordinal(), lambda h, m: h * 3600 + m * 60
        a = f.app({"day": day, "goal": 8, "step": 3, "first": hm(8, 40), "since": -1,
                   "times": [hm(8, 45), hm(10, 5), hm(11, 30), hm(12, 40), hm(13, 50)]})
        a.hint_until = 0
        one = a.snapshot()
        f.to(15, 5)
        b = f.app({"day": day, "goal": 8, "step": 3, "first": hm(8, 40), "since": -1, "times": [hm(9, 10), hm(11, 20), hm(14, 4)]})
        b.hint_until = 0
        two = b.snapshot()                                         # an hour and a minute without a glass: the reminder
        f.to(19, 20)
        c = f.app({"day": day, "goal": 10, "step": 4, "first": hm(8, 0), "since": -1, "times": [hm(8 + i, 15) for i in range(10)]})
        c.hint_until = 0
        three = c.snapshot()
        return [("1_today.png", one), ("2_reminder.png", two), ("3_goal_reached.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        f = FakeNow(9, 0); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["count"], s["goal"], s["mins"], s["ago"], s["status"], s["wait"], s["alert"], s["hint"]),
              (0, 8, 60, -1, "wait", 60, False, 1))
        f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
        f.go(3); check("then no hint", a.snapshot()["hint"], 0)
        a.on_key("F9"); f.go(42 * 60 + 30)
        s = a.snapshot()
        check("a glass, 42 minutes ago", (s["count"], s["ago"], s["wait"], attention(s)), (1, 42, 18, False))
        # the reminder: more than 60 minutes, for 20 seconds, one beep
        f.go(17 * 60 + 30)
        check("exactly an hour is not yet more than an hour", (a.snapshot()["alert"], f.beeps), (False, 0))
        f.go(1)
        s = a.snapshot()
        check("the reminder", (s["alert"], attention(s), f.beeps, s["ago"], s["wait"]), (True, True, 1, 60, 60))
        f.go(19); a.snapshot()
        check("it lasts 20 seconds", (attention(a.snapshot()), f.beeps), (True, 1))
        f.go(1)
        check("and then ends", (attention(a.snapshot()), f.beeps), (False, 1))
        f.go(59 * 60 + 39)
        check("nothing more within the same interval", (attention(a.snapshot()), f.beeps), (False, 1))
        f.go(2)
        check("once per interval: again an hour later", (attention(a.snapshot()), f.beeps, a.snapshot()["ago"]), (True, 2, 120))
        a.on_key("F9")
        s = a.snapshot()
        check("a glass answers it", (s["alert"], s["count"], s["ago"], s["wait"]), (False, 2, 0, 60))
        f.go(61 * 60); a.snapshot(); a.on_key("F11")
        s = a.snapshot()
        check("so does any other key", (attention(s), f.beeps, s["mins"], s["hint"]), (False, 3, 90, 2))
        b = f.app(json.loads(json.dumps(a.state())))
        check("what is saved comes back", b.state(), a.state())
        f.go(100)
        b = f.app(json.loads(json.dumps(a.state())))
        for _ in range(100):
            f.go(1); b.snapshot()
        check("a restart does not repeat the reminder", f.beeps, 3)
        # undo and the goal
        f = FakeNow(9, 0); a = f.app()
        a.on_key("F9"); f.go(600); a.on_key("F9"); f.go(300); a.on_key("F10")
        s = a.snapshot()
        check("undo takes the last glass back", (s["count"], s["ago"], s["wait"]), (1, 15, 45))
        a.on_key("F10"); a.on_key("F10")
        check("undo stops at none and then sets the goal", (a.snapshot()["count"], a.snapshot()["goal"]), (0, 9))
        for _ in range(3): a.on_key("F10")
        check("the goal goes up to 12", a.goal, GOAL_MAX)
        a.on_key("F10")
        check("and wraps to 4", (a.goal, a.snapshot()["count"]), (GOAL_MIN, 0))
        for _ in range(TOP + 5): a.on_key("F9")
        check("the count is capped", a.snapshot()["count"], TOP)
        render(a.snapshot())
        # the interval, OFF, the goal
        f = FakeNow(9, 0); a = f.app()
        seen = []
        for _ in range(len(STEPS)):
            a.on_key("F11"); seen.append(a.snapshot()["mins"])
        check("F11 goes through the intervals", seen, [90, 120, 0, 30, 45, 60])
        a.on_key("F11"); a.on_key("F11"); a.on_key("F11")
        check("OFF", (a.snapshot()["mins"], a.snapshot()["status"]), (0, "off"))
        f.go(5 * 3600); a.snapshot()
        check("OFF never reminds", (f.beeps, a.snapshot()["alert"]), (0, False))
        a.on_key("F11")
        s = a.snapshot()
        check("switched on after a long time: the wait starts now", (s["alert"], s["wait"], f.beeps), (False, 30, 0))
        f.go(30 * 60 + 1)
        check("30 minutes", (a.snapshot()["alert"], f.beeps), (True, 1))
        for _ in range(4): a.on_key("F9")
        a.on_key("F10"); a.on_key("F10"); a.on_key("F10"); a.on_key("F10")      # back to none ...
        for _ in range(5): a.on_key("F10")                                      # ... and the goal from 8 over 12 to 4
        for _ in range(4): a.on_key("F9")
        f.go(3 * 3600)
        s = a.snapshot()
        check("goal reached: no more reminders", (s["count"], s["goal"], s["status"], s["alert"], f.beeps),
              (4, 4, "goal", False, 1))
        a.on_key("F10"); f.go(1)
        check("back under the goal: it reminds again", (a.snapshot()["alert"], f.beeps), (True, 2))
        # quiet hours
        f = FakeNow(20, 30); a = f.app(); a.on_key("F9")
        check("a reminder before 22:00 is still due", (a.snapshot()["status"], a.snapshot()["wait"]), ("wait", 60))
        f.to(21, 30, 1)
        check("21:30", (a.snapshot()["alert"], f.beeps), (True, 1))
        check("the next one would fall into the night", a.snapshot()["status"], "quiet")
        f.to(23, 59, 50)
        check("nothing at night", (a.snapshot()["alert"], a.snapshot()["status"], f.beeps), (False, "quiet", 1))
        f.go(20)
        s = a.snapshot()
        check("a new day starts at zero", (s["count"], s["ago"], s["status"], a.day), (0, -1, "quiet", f.dt.toordinal()))
        for hour in range(1, 7):
            f.to(hour); a.snapshot()
        f.to(7, 59, 59); a.snapshot()
        check("no reminder before 07:00, and the wait starts at 07:00", (f.beeps, a.snapshot()["status"], a.snapshot()["wait"]),
              (1, "wait", 1))
        f.to(8, 0, 1)
        check("08:00", (a.snapshot()["alert"], f.beeps), (True, 2))
        f = FakeNow(21, 30); a = f.app(); f.go(40 * 60)
        s = a.snapshot()
        check("a wait that ends after 22:00 is dropped", (s["alert"], s["status"], f.beeps), (False, "quiet", 0))
        f = FakeNow(20, 0); a = f.app(); a.snapshot(); f.to(22, 30)            # the PC slept through 21:00
        s = a.snapshot()
        check("a reminder missed before 22:00 does not come at night", (s["alert"], s["status"], f.beeps), (False, "quiet", 0))
        f = FakeNow(23, 0)
        a = f.app({"day": f.dt.toordinal() - 1, "times": [100, 200], "goal": 6, "step": 1, "first": 50, "since": 300})
        check("yesterday's glasses do not count; the settings stay", (a.snapshot()["count"], a.goal, a.step, a.first, a.since),
              (0, 6, 1, 23 * 3600, -1))
        f = FakeNow(9, 0); a = f.app(); a.on_key("F9"); f.go(-1800)
        check("the clock set back: no negative time", (a.snapshot()["ago"], a.snapshot()["alert"]), (0, False))
        # save data
        base = (0, [], 8, 3, 0, -1)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], "x", {}, {"day": "x", "times": [1, 2], "first": 5, "since": 7},
                                  {"times": "x", "goal": 99, "step": -1}, {"day": True, "goal": 8.0, "step": "3"})], [base] * 7)
        check("bad values are repaired one by one",
              [clean({"day": 700000, "times": t, "goal": 12, "step": 0, "first": 99999, "since": 60})
               for t in ([5, 86400], [1.5], list(range(TOP + 1)), [10, 20])],
              [(700000, [], 12, 0, 0, 60)] * 3 + [(700000, [10, 20], 12, 0, 0, 60)])
        d = App(persist=False)
        check("without arguments", (d.snapshot()["count"], d.snapshot()["alert"]), (0, False))
        render(d.snapshot())
        for st in ("goal", "off", "quiet", "wait"):
            for hint in (0, 1, 2):
                render(dict(s, status=st, hint=hint, wait=120, ago=125, count=3, goal=12, alert=False))
        render(dict(s, count=TOP, goal=12, ago=0)); render(dict(s, count=0, goal=4, ago=-1, hint=1))
        for _, sn in previews():
            render(sn)
        print("water sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_tally():
    APP = "tally"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79, 0x7A)
    LABELS = ("COUNT", "COFFEE", "WATER", "WINS", "LAPS", "REPS", "BUGS", "CALLS", "PAGES", "GOALS", "TEA", "TASKS",
              "STEPS", "ITEMS", "POINTS", "VISITS", "SALES", "ERRORS")      # six characters at most: three share a row
    SLOTS, TOP = 4, 99999
    REPEAT_S, NEW_PRESS = 0.15, 0.6        # F11 this soon after an F11 / after one that did something is the held key

    def clean(d):
        """Saved data -> (counts, label numbers, selected counter). Whatever is malformed falls back to its default."""
        d = d if isinstance(d, dict) else {}
        counts, labels, sel = d.get("counts"), d.get("labels"), d.get("sel")
        if not (isinstance(counts, list) and len(counts) == SLOTS):
            counts = [0] * SLOTS
        counts = [max(0, min(TOP, c)) if type(c) is int else 0 for c in counts]
        if not (isinstance(labels, list) and len(labels) == SLOTS):
            labels = list(range(SLOTS))
        out = []
        for n in labels:                                           # every counter needs a label of its own
            if type(n) is not int or not 0 <= n < len(LABELS) or n in out:
                n = next(k for k in range(len(LABELS)) if k not in out and k not in labels)
            out.append(n)
        return counts, out, sel if type(sel) is int and 0 <= sel < SLOTS else 0

    class App:
        def __init__(self, mono=time.monotonic, persist=True, saved=None):
            self.mono, self.persist = mono, persist
            d = {"counts": [], "labels": [], "sel": 0}
            self.counts, self.labels, self.sel = clean(saved if saved is not None else load_settings(d) if persist else d)
            self.f11_seen = self.f11_done = -1e9                   # when F11 last arrived / last changed something
            self.dirty = False
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self):
            self._save()
        def state(self):
            return {"counts": list(self.counts), "labels": list(self.labels), "sel": self.sel}
        def _save(self):
            if self.dirty and self.persist:
                save_settings(self.state())
            self.dirty = False
        def on_key(self, key):
            now, i = self.mono(), self.sel
            if key == "F9":
                self.sel = (i + 1) % SLOTS
            elif key == "F10":
                self.counts[i] = min(TOP, self.counts[i] + 1)
            elif key == "F11":
                held = now - self.f11_seen < REPEAT_S or now - self.f11_done < NEW_PRESS
                self.f11_seen = now
                if self.counts[i] > 0:
                    self.counts[i] -= 1
                    self.f11_done = now
                elif not held:                                     # a held key stops at 0: only a new press renames
                    n = self.labels[i]
                    while True:
                        n = (n + 1) % len(LABELS)
                        if n not in self.labels:
                            break
                    self.labels[i], self.f11_done = n, now
            self.hint_until = now + 5
            self.dirty = True                                      # written once per frame, not once per repeated key
        def snapshot(self):
            self._save()
            i = self.sel
            order = [(i + k) % SLOTS for k in range(1, SLOTS)]     # the counter F9 goes to next comes first
            return dict(sel=i, label=LABELS[self.labels[i]], count=self.counts[i], total=sum(self.counts),
                        others=[(j, LABELS[self.labels[j]], self.counts[j]) for j in order],
                        hint=self.mono() < self.hint_until)

    SLOT_COL = (SYS_CYAN, SYS_GREEN, SYS_ORANGE, SYS_PINK)        # one colour per counter, so it can be followed
    BIG = (32, 28, 26)                                             # sizes for the big number: five digits need the last

    def render(s):
        cv = Canvas()
        header(cv, s["label"], SLOT_COL[s["sel"]], "F9 NEXT" if s["hint"] else "%d/%d" % (s["sel"] + 1, SLOTS))
        num = str(s["count"])
        size = fit_size(num, R - L + 1, BIG, 0.16)
        csmooth(cv, num, 13 + (32 - size) // 2, size, LABEL, 0.16)
        for k, (slot, label, count) in enumerate(s["others"]):     # the other counters, each on a small card
            x = X0 + k * 40
            cv.rrect(x, 49, 39, 25, 5, GRAY6)
            csmooth(cv, label, 52, 7, SLOT_COL[slot], 0.16, x + 19.5)
            csmooth(cv, str(count), 62, 9, LABEL, 0.16, x + 19.5)
        if s["hint"]:
            footer(cv, "F10 +   F11 -" if s["count"] else "F10 +   F11 LABEL")
        else:
            footer(cv, "TOTAL %d" % s["total"], LABEL2)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def previews():
        c = FakeClock()
        a = App(c, persist=False, saved={"counts": [128, 3, 5, 12], "labels": [0, 1, 2, 3], "sel": 1})
        a.hint_until = 0
        one = a.snapshot()
        b = App(c, persist=False, saved={"counts": [7, 0, 41, 24817], "labels": [6, 7, 8, 4], "sel": 3})
        b.hint_until = 0
        two = b.snapshot()
        b.on_key("F9"); b.on_key("F9"); c.t += 2; b.on_key("F11")  # the empty counter: F11 gives it the next label
        three = b.snapshot()
        return [("1_counter.png", one), ("2_big_number.png", two), ("3_new_label.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        c = FakeClock(); a = App(c, persist=False)
        def press(key, n=1, gap=1.0):
            for _ in range(n):
                c.t += gap; a.on_key(key)
        s = a.snapshot()
        check("fresh start", (s["label"], s["count"], s["others"], s["total"], s["hint"]),
              ("COUNT", 0, [(1, "COFFEE", 0), (2, "WATER", 0), (3, "WINS", 0)], 0, True))
        c.t += 8.1
        check("the hint goes away", a.snapshot()["hint"], False)
        press("F10", 3)
        check("F10 counts up", (a.counts, a.snapshot()["hint"]), ([3, 0, 0, 0], True))
        press("F9"); press("F10", 2)
        check("F9 selects the next counter", (a.sel, a.counts), (1, [3, 2, 0, 0]))
        s = a.snapshot()
        check("the others follow in order", (s["label"], s["others"], s["total"]),
              ("COFFEE", [(2, "WATER", 0), (3, "WINS", 0), (0, "COUNT", 3)], 5))
        press("F9", 3)
        check("the selection wraps", a.sel, 0)
        press("F11", 2)
        check("F11 counts down, the label stays", (a.counts[0], a.labels[0]), (1, 0))
        press("F11")
        check("down to 0, the label still stays", (a.counts[0], a.labels[0]), (0, 0))
        press("F11")
        check("a new press at 0 gives the next label that is not in use", (a.counts[0], LABELS[a.labels[0]]), (0, "LAPS"))
        press("F10", 5)
        press("F11", 40, gap=0.03)                                 # the key held down: 5 steps to 0, then it only repeats
        check("holding F11 stops at 0 and leaves the label alone", (a.counts[0], LABELS[a.labels[0]]), (0, "LAPS"))
        press("F11")
        check("then a new press changes it", LABELS[a.labels[0]], "REPS")
        c.t += 0.5; a.on_key("F11")                                # still down: the first repeat, then the fast ones
        press("F11", 30, gap=0.03)
        check("and the held key does not run through the list", LABELS[a.labels[0]], "REPS")
        press("F11"); press("F11", 3, gap=0.25)
        check("quick taps: BUGS, then only the third tap counts", LABELS[a.labels[0]], "CALLS")
        press("F10"); press("F11"); c.t += 0.5; a.on_key("F11"); press("F11", 20, gap=0.03)
        check("held from 1: down to 0 and no further", (a.counts[0], LABELS[a.labels[0]]), (0, "CALLS"))
        a.labels[0] = len(LABELS) - 1
        press("F11")
        check("the list wraps past the labels in use", LABELS[a.labels[0]], "COUNT")
        a.counts[0] = TOP - 1
        press("F10", 3, gap=0.03)
        check("capped", a.counts[0], TOP)
        top = str(TOP)
        check("five digits fit the screen", smooth_width(top, fit_size(top, R - L + 1, BIG, 0.16), 0.16) <= R - L + 1, True)
        check("the labels fit their column", [x for x in LABELS if len(x) > 6 or LABELS.count(x) > 1], [])
        render(a.snapshot())
        b = App(c, persist=False, saved=json.loads(json.dumps(a.state())))
        check("what is saved comes back", (b.counts, b.labels, b.sel), (a.counts, a.labels, a.sel))
        base = ([0, 0, 0, 0], [0, 1, 2, 3], 0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], "x", {}, {"counts": "9", "labels": 7, "sel": "1"}, {"counts": [1, 2], "sel": 9},
                                  {"labels": [0, 1, 2], "sel": -1}, {"sel": True})], [base] * 8)
        check("bad values are repaired one by one",
              clean({"counts": [5, -3, 10 ** 9, "7"], "labels": [2, 2, 99, None], "sel": 3}), ([5, 0, TOP, 0], [2, 0, 1, 3], 3))
        check("a count that is not a whole number is dropped", clean({"counts": [1.5, True, None, 4]})[0], [0, 0, 0, 4])
        d = App(persist=False)
        check("without arguments", (d.counts, d.labels, d.sel), ([0, 0, 0, 0], [0, 1, 2, 3], 0))
        render(d.snapshot())
        for _, sn in previews():
            render(sn)
        print("tally sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_dice():
    APP = "dice"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    MODES = ("1 DIE", "2 DICE", "3 DICE", "D20", "COIN", "1-100")
    COIN, KEEP = 4, 5

    class App:
        def __init__(self, rng=None, mono=time.monotonic, persist=True, saved=None):
            self.rng, self.mono, self.persist = rng or random.Random(), mono, persist
            d = saved if saved is not None else load_settings({"mode": 0}) if persist else {}
            m = d.get("mode") if isinstance(d, dict) else None
            self.mode = m if type(m) is int and 0 <= m < len(MODES) else 0
            n = len(MODES)
            self.vals = [None] * n                 # per mode: what the latest roll shows (the dice, the number, 1 = heads)
            self.hist = [[] for _ in range(n)]     # per mode: the latest results, newest first
            self.count, self.total = [0] * n, [0] * n
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self): pass
        def roll(self):
            m, r = self.mode, self.rng
            if m <= 2: vals = [r.randint(1, 6) for _ in range(m + 1)]
            elif m == 3: vals = [r.randint(1, 20)]
            elif m == COIN: vals = [r.randint(0, 1)]
            else: vals = [r.randint(1, 100)]
            res = sum(vals)
            self.vals[m] = vals
            self.hist[m] = [res] + self.hist[m][:KEEP - 1]
            self.count[m] += 1
            self.total[m] += res
            return res
        def on_key(self, key):
            if key == "F9":
                self.roll()
            elif key in ("F10", "F11"):
                self.mode = (self.mode + (1 if key == "F10" else -1)) % len(MODES)
                if self.persist:
                    save_settings({"mode": self.mode})
            self.hint_until = self.mono() + 5
        def snapshot(self):
            m = self.mode
            n, total = self.count[m], self.total[m]
            if not n:
                stat = ""
            elif m == COIN:
                stat = "HEADS %d  TAILS %d" % (total, n - total)
                stat = stat if len(stat) <= 19 else "H %d  T %d" % (total, n - total)
            else:
                stat = "AVERAGE %.1f" % (total / n)
            hist = ["HT"[1 - v] if m == COIN else str(v) for v in self.hist[m]]
            return dict(mode=m, vals=self.vals[m], hist=hist, n=n, stat=stat, hint=self.mono() < self.hint_until)

    ACCENT, GOLD, SILVER = SYS_PURPLE, SYS_YELLOW, (200, 206, 218)
    SPOTS = {1: ((1, 1),), 2: ((0, 0), (2, 2)), 3: ((0, 0), (1, 1), (2, 2)), 4: ((0, 0), (2, 0), (0, 2), (2, 2)),
             5: ((0, 0), (2, 0), (1, 1), (0, 2), (2, 2)), 6: ((0, 0), (2, 0), (0, 1), (2, 1), (0, 2), (2, 2))}

    def die(cv, x, y, sz, n):
        """A die face sz pixels square with n pips: a dark rounded face with a light rim, so that no large bright block
    stays on the screen. 1 and 4 are red, as on the dice used in Taiwan. n = 0 draws an empty, dim face."""
        cv.rrect(x, y, sz, sz, sz * 0.22, GRAY6)
        cv.rframe(x, y, sz, sz, sz * 0.22, GRAY1 if n else GRAY4, 1.5)
        off, r = sz * 0.26, sz * 0.07 + 0.3
        pos = (off, sz / 2.0, sz - off)
        for px, py in SPOTS.get(n, ()):
            cv.dot(x + pos[px], y + pos[py], r * (1.5 if n == 1 else 1), SYS_RED if n in (1, 4) else LABEL)

    def coin(cv, cx, cy, side):
        """A coin: 1 heads (gold), 0 tails (silver), None not flipped yet."""
        col = GRAY3 if side is None else GOLD if side else SILVER
        cv.dot(cx, cy, 21, tuple(c // 5 for c in col))
        cv.ring(cx, cy, 19.5, 2.5, col)
        csmooth(cv, "?" if side is None else "TH"[side], int(cy) - 9, 18, col, 0.17, cx)

    def render(s):
        cv = Canvas()
        m, vals = s["mode"], s["vals"]
        header(cv, MODES[m], ACCENT, "#%d" % s["n"] if s["n"] else "")    # the number of the roll shows that F9 did something
        if m == 0:
            die(cv, CX - 23, 13, 46, vals[0] if vals else 0)
        elif m <= 2:
            gap = 10 if m == 1 else 6
            x = CX - ((m + 1) * 30 + m * gap) // 2
            for i in range(m + 1):
                die(cv, x + i * (30 + gap), 13, 30, vals[i] if vals else 0)
            if vals:
                total = str(sum(vals))
                x = CX - (smooth_width("SUM", 8, 0.15) + 5 + smooth_width(total, 13, 0.16)) // 2
                draw_smooth(cv, "SUM", x, 51, 8, LABEL2, 0.15)
                draw_smooth(cv, total, x + smooth_width("SUM", 8, 0.15) + 5, 46, 13, LABEL, 0.16)
        elif m == COIN:
            coin(cv, L + 24.5, 36.5, vals[0] if vals else None)
            if vals:
                word = "HEADS" if vals[0] else "TAILS"
                size = fit_size(word, R - L - 55, (14, 12, 10), 0.16)
                draw_smooth(cv, word, L + 56, 37 - size // 2, size, GOLD if vals[0] else SILVER, 0.16)
        else:
            txt = str(vals[0]) if vals else "--"
            top = 20 if m == 3 else 100
            col = GRAY3 if not vals else SYS_GREEN if vals[0] == top else SYS_RED if vals[0] == 1 else LABEL
            csmooth(cv, txt, 17, 38, col, 0.16)
        if s["hist"]:                                              # the newest first and brightest, each on a small card
            for i, v in enumerate(s["hist"]):
                x = L + i * 23 + (0 if i < 3 else 1)
                cv.rrect(x, 62, 22, 12, 4, GRAY4 if i == 0 else GRAY6)
                csmooth(cv, v, 65, 7, LABEL if i == 0 else LABEL2, 0.16, x + 11)
        else:
            csmooth(cv, "F9 TO FLIP" if m == COIN else "F9 TO ROLL", 64, 8, LABEL2, 0.15)
        if s["hint"]:
            footer(cv, "F9 FLIP  F10/F11 MODE" if m == COIN else "F9 ROLL  F10/F11 MODE")
        else:
            footer(cv, s["stat"], LABEL2)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def previews():
        out = []
        for name, mode, seed, rolls in (("1_three_dice.png", 2, 21, 9), ("2_coin.png", COIN, 3, 7), ("3_d20.png", 3, 19, 12)):
            a = App(random.Random(seed), FakeClock(), persist=False, saved={"mode": mode})
            for _ in range(rolls):
                a.on_key("F9")
            a.hint_until = 0
            out.append((name, a.snapshot()))
        return out

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        c = FakeClock(); a = App(random.Random(2026), c, persist=False)
        s = a.snapshot()
        check("fresh start", (s["mode"], s["vals"], s["hist"], s["n"], s["stat"], s["hint"]), (0, None, [], 0, "", True))
        render(s)
        c.t += 8.1
        check("the hint goes away", a.snapshot()["hint"], False)
        a.on_key("F9")
        check("and comes back with a key", a.snapshot()["hint"], True)
        # every mode: the right number of dice, every face turns up, nothing outside the range
        want = ((1, 1, 6), (2, 1, 6), (3, 1, 6), (1, 1, 20), (1, 0, 1), (1, 1, 100))
        for m, (dice, lo, hi) in enumerate(want):
            a = App(random.Random(2026 + m), c, persist=False, saved={"mode": m})
            faces, sums, bad = set(), set(), 0
            for i in range(3000):
                a.on_key("F9")
                s = a.snapshot()
                faces.update(s["vals"]); sums.add(sum(s["vals"]))
                bad += len(s["vals"]) != dice or s["hist"][0] != ("HT"[1 - s["vals"][0]] if m == COIN else str(sum(s["vals"])))
                bad += s["n"] != i + 1 or len(s["hist"]) != min(i + 1, KEEP)
            check("%s: faces" % MODES[m], faces, set(range(lo, hi + 1)))
            check("%s: sums" % MODES[m], sums, set(range(dice * lo, dice * hi + 1)))
            check("%s: the result is the sum, the list holds the last five" % MODES[m], bad, 0)
            render(s)
        # the list of results
        a = App(random.Random(1), c, persist=False, saved={"mode": 1})
        got = []
        for _ in range(8):
            got.insert(0, a.roll())
        s = a.snapshot()
        check("newest first, five kept", (s["hist"], s["n"]), ([str(v) for v in got[:5]], 8))
        check("the average", s["stat"], "AVERAGE %.1f" % (sum(got) / 8))
        check("the sum on screen", sum(s["vals"]), got[0])
        a.on_key("F10")
        s = a.snapshot()
        check("every mode has its own results", (s["mode"], s["vals"], s["hist"], s["n"]), (2, None, [], 0))
        a.on_key("F11")
        check("and they are still there on the way back", a.snapshot()["hist"], [str(v) for v in got[:5]])
        a.on_key("F11"); a.on_key("F11")
        check("F11 wraps to the last mode", a.mode, len(MODES) - 1)
        a.on_key("F10")
        check("F10 wraps to the first", a.mode, 0)
        seen = []
        for _ in MODES:
            seen.append(a.mode); a.on_key("F10")
        check("F10 visits every mode", (seen, a.mode), (list(range(len(MODES))), 0))
        b = App(random.Random(4), c, persist=False, saved={"mode": COIN})
        for _ in range(40): b.on_key("F9")
        s = b.snapshot()
        heads = b.total[COIN]
        check("the coin counts heads and tails", (s["stat"], 0 < heads < 40, set(s["hist"]) <= {"H", "T"}),
              ("HEADS %d  TAILS %d" % (heads, 40 - heads), True, True))
        b.count[COIN], b.total[COIN] = 30000, 14000
        check("big counts still fit the line", (b.snapshot()["stat"], len(b.snapshot()["stat"]) <= 19), ("H 14000  T 16000", True))
        check("the same seed gives the same rolls",
              [App(random.Random(9), c, persist=False).roll() for _ in range(3)], [random.Random(9).randint(1, 6)] * 3)
        check("malformed save data: the first mode",
              [App(random.Random(1), c, persist=False, saved=x).mode for x in (None, [], "x", {}, {"mode": 6}, {"mode": -1},
                                                                               {"mode": "2"}, {"mode": True}, {"mode": 5})],
              [0] * 8 + [5])
        d = App(persist=False)
        d.on_key("F9")
        check("without arguments", (d.snapshot()["n"], 1 <= d.snapshot()["vals"][0] <= 6), (1, True))
        for m in range(len(MODES)):                                # every screen, before and after the first roll
            e = App(random.Random(m), c, persist=False, saved={"mode": m})
            render(e.snapshot()); e.on_key("F9"); render(e.snapshot())
            e.hint_until = 0
            render(e.snapshot())
        for v in (1, 20):
            render(dict(e.snapshot(), mode=3, vals=[v]))
        for _, sn in previews():
            render(sn)
        print("dice sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_messageboard():
    APP = "messageboard"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    NAME = "message.txt"
    SIZES = ((19, 8, 1, 9), (9, 4, 2, 18))         # small and large: columns, lines, text scale, line pitch
    AUTO = (0, 5, 10)                              # seconds per screen; 0 = turn with F9 only
    MAX_CHARS = 4000
    MAX_BYTES = 4 * MAX_CHARS + 4                  # a UTF-8 character takes up to four bytes
    ALIAS = {"\u2018": "'", "\u2019": "'", "`": "'", "\u00b4": "'", '"': "'", "\u201c": "'", "\u201d": "'", "\u300c": "'",
             "\u300d": "'", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2010": "-", "~": "-", "\u3002": ".", "\u3001": ",",
             "\u00d7": "*", "\u00f8": "O", "\u00d8": "O", "\u0111": "D", "\u0142": "L", "\u00e6": "AE", "\u00c6": "AE"}
    HELP = {"nofile": "PUT MESSAGE.TXT IN THE APP'S DATA FOLDER. ITS TEXT IS SHOWN HERE.",
            "nochars": "MESSAGE.TXT HAS NO TEXT THIS SCREEN CAN SHOW. USE A-Z, 0-9 AND SIMPLE SIGNS."}

    def decode(raw, ansi="mbcs"):
        """The bytes of the file -> text. UTF-8 with or without a byte order mark; UTF-16 if it starts with that mark;
    otherwise the Windows code page (`mbcs`, so that a Big5 file does not turn into random letters), and Latin-1
    where that is missing or does not fit."""
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw[:len(raw) // 2 * 2].decode("utf-16", "replace")
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            if len(raw) >= MAX_BYTES and e.start >= len(raw) - 3:      # the read limit cut the last character in two
                return raw[:e.start].decode("utf-8-sig", "replace")
        try:
            return raw.decode(ansi)
        except (LookupError, UnicodeDecodeError):
            return raw.decode("latin-1")

    def plain(text):
        """Text -> what the screen's font can draw: upper case, accents dropped, full-width forms made narrow, and a
    space for every character that is left over. Line breaks stay."""
        out = []
        for ch in text[:MAX_CHARS].replace("\r\n", "\n").replace("\r", "\n"):
            if ch == "\n":
                out.append(ch)
                continue
            for c in unicodedata.normalize("NFKD", ALIAS.get(ch, ch)).upper():
                if not unicodedata.combining(c):
                    c = ALIAS.get(c, c)
                    out.append(c if c in FONT else " ")
        return "".join(out)

    def layout(text, cols, rows):
        """Drawable text -> screens, each a list of at most `rows` lines of at most `cols` characters. Every line of the
    file is wrapped on its own. An empty line stays as a paragraph break (several count as one), except at the
    top or the bottom of a screen."""
        lines = []
        for raw in text.split("\n"):
            part = wrap_text(raw, cols)
            if part:
                lines += part
            elif lines and lines[-1]:
                lines.append("")
        pages, cur = [], []
        for ln in lines:
            if ln or cur:
                cur.append(ln)
            if len(cur) == rows:
                pages.append(cur); cur = []
        pages.append(cur)
        for p in pages:
            while p and not p[-1]:
                p.pop()
        return [p for p in pages if p]

    def folder_text(path):
        """The folder of the file as far as the font can show it: its last 38 characters, two lines of small text."""
        s = os.path.dirname(os.path.abspath(path)).replace("\\", "/").upper()
        s = "".join(c if c in FONT or c == " " else "?" for c in s)
        return "..." + s[-35:] if len(s) > 38 else s

    class App:
        def __init__(self, path=None, mono=time.monotonic, persist=True, saved=None, text=None):
            """path: the file to show (default: message.txt in the data folder; without `persist` no file at all).
        text: a fixed text instead of a file, for the sample screens."""
            self.mono, self.persist = mono, persist
            if text is not None:
                path = None
            elif path is None and persist:
                path = os.path.join(os.path.dirname(SAVE), NAME)
            self.path = path
            self.where = folder_text(path) if path else ""
            d = {"big": False, "auto": 0}
            d = saved if saved is not None else load_settings(d) if persist else d
            d = d if isinstance(d, dict) else {}
            self.big = d.get("big") is True
            self.auto = d["auto"] if type(d.get("auto")) is int and 0 <= d["auto"] < len(AUTO) else 0
            self.sig = None                        # time stamp and size of the file when it was last read
            self.text, self.empty = "", "nofile"
            self.pages, self.page = [], 0
            now = mono()
            self.next_check, self.turn_at = now, now + AUTO[self.auto]
            self.hint_until, self.hint_key = now + 8, ""
            if text is not None:
                self._set(text)
        def start(self): pass
        def stop(self): pass
        def _set(self, text):
            """A new text: lay it out and start at its first screen."""
            self.text = plain(text)
            self.empty = "" if self.text.strip() else "nochars" if text.strip() else "nofile"
            self.pages, self.page = layout(self.text, *SIZES[self.big][:2]), 0
            self.turn_at = self.mono() + AUTO[self.auto]
        def _check(self):
            """Read the file again when its time stamp or size has changed; forget the text when the file is gone."""
            try:
                st = os.stat(self.path)
                sig = (st.st_mtime, st.st_size)
            except OSError:
                sig = None
            if sig == self.sig:
                return
            raw = b""
            if sig:
                try:
                    with open(self.path, "rb") as f:
                        raw = f.read(MAX_BYTES)
                except OSError:
                    return                         # locked while it is being saved: keep the old text and try again
            self.sig = sig
            self._set(decode(raw))
        def on_key(self, key):
            now, n = self.mono(), len(self.pages)
            if key == "F9":
                if n:
                    self.page = (self.page + 1) % n
            elif key == "F10":
                self.big = not self.big
                self.pages = layout(self.text, *SIZES[self.big][:2])
                self.page = self.page * len(self.pages) // n if n else 0       # about the same place in the text
            elif key == "F11":
                self.auto = (self.auto + 1) % len(AUTO)
            self.turn_at = now + AUTO[self.auto]                               # a key gives the screen its full time again
            self.hint_until, self.hint_key = now + 5, key
            if self.persist and key != "F9":
                save_settings({"big": self.big, "auto": self.auto})
        def snapshot(self):
            now = self.mono()
            if self.path and now >= self.next_check:                           # look at the file once a second at most
                self.next_check = now + 1.0
                self._check()
            n, secs = len(self.pages), AUTO[self.auto]
            if secs and n > 1 and now >= self.turn_at:
                self.page, self.turn_at = (self.page + 1) % n, now + secs
            left = self.hint_until - now                   # two hint lines in turn; after F11 its line comes at once
            return dict(big=self.big, lines=self.pages[self.page] if n else [], page=self.page + 1 if n else 0, pages=n,
                        auto=secs, empty=self.empty, where=self.where if self.empty == "nofile" else "",
                        hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

    ACCENT = SYS_YELLOW
    TYPE = ((10, 9, 8, 7), (18, 16, 14, 12, 11, 10, 9, 8, 7))     # sizes to try for small and for large text, largest first

    def block(lines, size):
        """(height, line pitch) of the lines at a size; an empty line, a paragraph break, takes half a line."""
        pitch = size + max(2, int(size * 0.3 + 0.5))
        return sum(pitch if ln else pitch // 2 for ln in lines) - (pitch - size), pitch

    def cut_px(s, width, size, rows):
        """A folder cut into at most `rows` lines of `width` pixels, broken after a slash where possible; if it is too
    long its start is dropped, folder by folder."""
        bits = s.split("/")
        parts = [b + "/" for b in bits[:-1]] + bits[-1:]
        while True:
            lines, cur = [], ""
            for part in parts:
                if cur and smooth_width(cur + part, size) > width:
                    lines.append(cur); cur = ""
                for ch in part:                                    # a name longer than a line is cut where the line ends
                    if cur and smooth_width(cur + ch, size) > width:
                        lines.append(cur); cur = ""
                    cur += ch
            lines.append(cur)
            if len(lines) <= rows or len(parts) < 3:
                return lines[-rows:]
            parts = [".../"] + parts[2 if parts[0] == ".../" else 1:]

    def wrap_px(s, width, size):
        """Words wrapped into lines of at most `width` pixels."""
        lines, cur = [], ""
        for word in s.split():
            if cur and smooth_width(cur + " " + word, size) > width:
                lines.append(cur); cur = word
            else:
                cur = cur + " " + word if cur else word
        return lines + [cur] if cur else lines

    def render(s):
        cv = Canvas()
        rows = SIZES[s["big"]][1]
        more = s["pages"] > 1
        auto = "AUTO %dS" % s["auto"] if s["auto"] else "AUTO OFF"
        pos = "%d/%d" % (s["page"], s["pages"]) if more else ""
        room = R - L + 1 - (smooth_width(pos, 7) + 6 if more else 0)   # pixels left of the screen number
        if s["hint"] == 1: left = ("F9 NEXT  F10 SIZE", "F9  F10 SIZE", "F10 SIZE")
        elif s["hint"]: left = ("F11 " + auto, auto)
        else: left = (auto if s["auto"] and more else "",)
        left = next((t for t in left if smooth_width(t, 7) <= room), "")
        foot = bool(left or more)
        if s["lines"]:
            lines = s["lines"][:rows]
            high = (73 if foot else 84) - 2                        # without a bottom line the text may use its room too
            for size in TYPE[s["big"]]:                            # as large as the widest line and the line count allow
                h, pitch = block(lines, size)
                if h <= high and max(smooth_width(ln, size) for ln in lines) <= R - L + 1:
                    break
            y = 2 if more else 2 + (high - h) // 2                 # a short note sits in the middle
            for ln in lines:
                if smooth_width(ln, size) <= R - L + 1:
                    draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
                else:                                              # a line of very wide letters: the narrow pixel font
                    draw_text(cv, ln[:19], L, y, 1, LABEL)
                y += pitch if ln else pitch // 2
        else:
            header(cv, "MESSAGE BOARD", ACCENT)
            y, size = 14, 7 if s["where"] else 8                   # larger when no folder has to be shown below
            for ln in wrap_px(HELP.get(s["empty"], HELP["nofile"]), R - L + 1, size)[:6]:
                draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
                y += size + 3
            if s["where"]:                                         # the folder, on a card of its own
                cv.rrect(X0, y, X1 - X0 + 1, 73 - y, 5, GRAY6)
                for i, ln in enumerate(cut_px(s["where"], R - L - 5, 7, 2)):
                    draw_smooth(cv, ln, L + 3, y + (73 - y - 17) // 2 + i * 10, 7, SYS_TEAL, 0.15)
        if foot:                                                   # the last line: keys or page turning, and where we are
            draw_smooth(cv, left, L, 77, 7, GRAY1, 0.15)
            rsmooth(cv, pos, R, 77, 7, LABEL2, 0.15)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    SAMPLE = ("Team notes - 2 Dec\n\nStand-up is at 10:30 today. Deploy freeze from Friday noon.\n\n"
              "Lunch order: reply by 11:00!\n\nGuest wifi code: AZOTH-2026. The printer on floor 3 works again.\n\n"
              "Next week: demo day on Thursday, bring your laptop.")

    def previews():
        c = FakeClock()
        a = App(mono=c, persist=False, text=SAMPLE)
        a.hint_until = 0
        one = a.snapshot()
        b = App(mono=c, persist=False, saved={"big": True, "auto": 1}, text="In a call\n\nBack at 15:30\n\nPlease knock first")
        b.hint_until = 0
        two = b.snapshot()
        three = App(mono=c, persist=False).snapshot()              # no file: what to do, and the key hint
        return [("1_small_text.png", one), ("2_large_text.png", two), ("3_no_file.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # text the font can draw
        check("upper case; what cannot be drawn becomes a space", plain("Hello, w\u00f6rld {x} [y] ~ 100% @home\tok"),
              "HELLO, WORLD  X   Y  - 100%  HOME OK")
        fancy = "caf\u00e9 \u201cna\u00efve\u201d \u2013 it\u2019s \uff21\uff22\uff23\uff01 25\u2103 \u00df"
        check("accents, quotes, dashes, full-width forms", plain(fancy), "CAFE 'NAIVE' - IT'S ABC! 25\u00b0C SS")
        check("Chinese has no glyphs here", plain("\u4f60\u597d ok \u3002"), "   OK .")
        check("line ends", plain("a\r\nb\rc\n\nd"), "A\nB\nC\n\nD")
        check("at most 4000 characters", len(plain("x" * 5000)), MAX_CHARS)
        check("every drawn character is in the font", [c for c in plain("".join(map(chr, range(1, 1500)))) if c not in FONT
                                                       and c not in " \n"], [])
        # bytes -> text
        check("UTF-8", decode("gr\u00fc\u00df dich".encode("utf-8")), "gr\u00fc\u00df dich")
        check("UTF-8 with a byte order mark", decode(b"\xef\xbb\xbfhi \xe4\xbd\xa0"), "hi \u4f60")
        check("not UTF-8: Latin-1", decode(b"caf\xe9 \xa35", ansi="no-such-codec"), "caf\u00e9 \u00a35")
        check("not UTF-8: the Windows code page when it fits", plain(decode("ok \u4f60\u597d 123".encode("cp950"), ansi="cp950")),
              "OK    123")
        check("UTF-16 with a mark", (decode("hi \u00e9".encode("utf-16")), decode(b"\xfe\xff\x00h\x00i\x00")), ("hi \u00e9", "hi"))
        cut = ("x" * (MAX_BYTES - 2) + "\u4f60").encode("utf-8")[:MAX_BYTES]
        check("a character cut in two by the read limit", decode(cut), "x" * (MAX_BYTES - 2))
        # wrapping and screens
        text = plain("one two three four five six seven\n\n\n\neight\nnine ten\n" + "abcdefghijklmnopqrstuvwxyz\n\n")
        check("small: wrapped at 19, blank lines kept once",
              layout(text, 19, 8),
              [["ONE TWO THREE FOUR", "FIVE SIX SEVEN", "", "EIGHT", "NINE TEN", "ABCDEFGHIJKLMNOPQRS", "TUVWXYZ"]])
        check("large: 9 by 4, no blank line at the top or bottom of a screen", layout(text, 9, 4),
              [["ONE TWO", "THREE", "FOUR FIVE", "SIX SEVEN"], ["EIGHT", "NINE TEN", "ABCDEFGHI", "JKLMNOPQR"], ["STUVWXYZ"]])
        check("nothing to show", [layout(plain(x), 19, 8) for x in ("", "\n\n \n", "\u4f60\u597d")], [[], [], []])
        long = layout(plain("word " * 800), 19, 8)
        check("a long text: full screens", (len(long), {len(p) for p in long}, max(len(ln) for p in long for ln in p)),
              (25, {8}, 19))
        check("4000 characters in large text", len(layout(plain("ab cd " * 700), 9, 4)), 112)
        # the app without a file
        c = FakeClock()
        a = App(mono=c, persist=False)
        s = a.snapshot()
        check("no path without persist: instructions, the disk is not touched",
              (a.path, s["lines"], s["pages"], s["page"], s["empty"], s["where"], s["hint"]), (None, [], 0, 0, "nofile", "", 1))
        a.on_key("F9"); a.on_key("F10"); a.on_key("F11")
        render(a.snapshot())
        b = App(mono=c, persist=False, text="\u4f60\u597d")
        check("text without a single drawable character", (b.snapshot()["empty"], b.snapshot()["lines"]), ("nochars", []))
        render(b.snapshot())
        # the app with a file
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, NAME)
            stamp = [1700000000]
            def write(data):
                with open(path, "wb") as f:
                    f.write(data)
                stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
                os.utime(path, (stamp[0], stamp[0]))
            a = App(path, c, persist=False)
            s = a.snapshot()
            check("no file yet", (s["empty"], s["lines"], s["where"] != ""), ("nofile", [], True))
            render(s)
            write(b"")
            c.t += 1; s = a.snapshot()
            check("an empty file", (s["empty"], s["pages"]), ("nofile", 0))
            write(("line %d\n" * 20 % tuple(range(1, 21))).encode())
            s = a.snapshot()
            check("the file is looked at once a second at most", s["pages"], 0)
            c.t += 1; s = a.snapshot()
            check("the file appears", (s["empty"], s["lines"][0], len(s["lines"]), s["page"], s["pages"]), ("", "LINE 1", 8, 1, 3))
            a.on_key("F9"); a.on_key("F9")
            s = a.snapshot()
            check("F9: next screen", (s["lines"], s["page"]), (["LINE 17", "LINE 18", "LINE 19", "LINE 20"], 3))
            a.on_key("F9")
            check("F9 wraps", a.snapshot()["page"], 1)
            a.on_key("F9"); a.on_key("F10")
            s = a.snapshot()
            check("F10: large text, about the same place", (s["big"], s["lines"], s["page"], s["pages"]),
                  (True, ["LINE 5", "LINE 6", "LINE 7", "LINE 8"], 2, 5))
            render(s)
            a.on_key("F10")
            check("F10 again: small text", (a.snapshot()["big"], a.snapshot()["page"], a.snapshot()["pages"]), (False, 1, 3))
            # turning by itself
            c.t += 60
            check("AUTO OFF: the screen stays", a.snapshot()["page"], 1)
            a.on_key("F11")
            s = a.snapshot()
            check("F11: every 5 s, and the hint says so at once", (s["auto"], s["page"], s["hint"]), (5, 1, 2))
            c.t += 4.9; check("not before 5 s", a.snapshot()["page"], 1)
            c.t += 0.2; check("after 5 s", a.snapshot()["page"], 2)
            c.t += 5; check("and again", a.snapshot()["page"], 3)
            c.t += 5; check("round to the first screen", a.snapshot()["page"], 1)
            c.t += 3; a.on_key("F9"); c.t += 4
            check("after F9 the screen gets its full time", a.snapshot()["page"], 2)
            c.t += 1.1; check("then it goes on", a.snapshot()["page"], 3)
            a.on_key("F11"); c.t += 9.9
            check("every 10 s", (a.snapshot()["auto"], a.snapshot()["page"]), (10, 3))
            c.t += 0.2; check("after 10 s", a.snapshot()["page"], 1)
            a.on_key("F11"); c.t += 100
            check("OFF again", (a.snapshot()["auto"], a.snapshot()["page"], a.snapshot()["hint"]), (0, 1, 0))
            # the file changes
            a.on_key("F9"); a.on_key("F11")
            write("\ufeffNew text: caf\u00e9 \u4f60\u597d\n\n2nd paragraph".encode("utf-8"))
            c.t += 1.5; s = a.snapshot()
            check("a changed file is read again, from its first screen", (s["lines"], s["page"], s["pages"]),
                  (["NEW TEXT: CAFE", "", "2ND PARAGRAPH"], 1, 1))
            c.t += 30
            check("a single screen does not turn", a.snapshot()["page"], 1)
            render(a.snapshot())
            write("\u4f60\u597d\n".encode("utf-8"))
            c.t += 1; s = a.snapshot()
            check("a file without drawable text", (s["empty"], s["lines"], s["where"]), ("nochars", [], ""))
            write(b"x" * 9000)
            c.t += 1; s = a.snapshot()
            check("only the first 4000 characters", (len(a.text), s["pages"]), (MAX_CHARS, 27))
            os.remove(path)
            c.t += 1; s = a.snapshot()
            check("the file is gone", (s["empty"], s["lines"], s["pages"]), ("nofile", [], 0))
            b = App(path, c, persist=False, saved={"big": True, "auto": 2})
            check("saved settings", (b.big, b.auto, b.snapshot()["auto"]), (True, 2, 10))
        check("malformed settings", [(x.big, x.auto) for x in (App(mono=c, persist=False, saved=v) for v in (
            None, [], "x", {}, {"big": 1, "auto": 3}, {"big": "yes", "auto": -1}, {"auto": True}, {"auto": 1.0}))],
              [(False, 0)] * 8)
        check("the folder as the font can show it", (folder_text(os.path.join(os.sep, "a b", "c_d", NAME)).endswith("/A B/C_D"),
                                                     len(folder_text(os.path.join(os.sep, "x" * 60, NAME)))), (True, 38))
        for hint in (0, 1, 2):
            for auto in (0, 5):
                render(dict(a.snapshot(), hint=hint, auto=auto, pages=134, page=100, lines=["W" * 19] * 8))
                render(dict(a.snapshot(), hint=hint, auto=auto, pages=2, page=1, lines=["W" * 9] * 4, big=True))
        for _, sn in previews():
            render(sn)
        print("messageboard sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_quotes():
    APP = "quotes"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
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
            footer(cv, "F9> F10< F11 TODAY")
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
    return locals()

def _page_wordofday():
    APP = "wordofday"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    BACK_S = 120                   # browsing ends by itself after this many seconds without a key
    COLS, MAX_DEF = 19, 54         # a definition is at most 54 characters and wraps to three lines of 19
    POS = {"N": "NOUN", "V": "VERB", "A": "ADJECTIVE"}
    WD = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    # word | N noun, V verb, A adjective | definition (written for this app)
    WORD_TEXT = """
SERENDIPITY|N|A HAPPY DISCOVERY MADE BY PURE CHANCE
EPHEMERAL|A|LASTING ONLY A VERY SHORT TIME
PRAGMATIC|A|GUIDED BY WHAT WORKS IN PRACTICE
RESILIENT|A|ABLE TO RECOVER QUICKLY FROM SETBACKS
ELOQUENT|A|FLUENT, CLEAR AND MOVING IN SPEECH
CANDID|A|FRANK AND HONEST, WITHOUT PRETENCE
TENACIOUS|A|HOLDING ON FIRMLY, NOT GIVING UP
LUCID|A|CLEAR AND EASY TO UNDERSTAND
NUANCE|N|A SMALL, SUBTLE SHADE OF MEANING
ZENITH|N|THE HIGHEST POINT, THE PEAK
NADIR|N|THE LOWEST POINT OF ANYTHING
CATALYST|N|SOMETHING THAT SPEEDS UP A CHANGE
PARADOX|N|A TRUE STATEMENT THAT SEEMS TO DENY ITSELF
AMBIGUOUS|A|OPEN TO MORE THAN ONE MEANING
METICULOUS|A|VERY CAREFUL ABOUT SMALL DETAILS
FRUGAL|A|CAREFUL NOT TO WASTE MONEY OR GOODS
GREGARIOUS|A|FOND OF COMPANY, SOCIABLE
STOIC|A|BEARING HARDSHIP WITHOUT COMPLAINT
WANDERLUST|N|A STRONG WISH TO TRAVEL AND EXPLORE
NOSTALGIA|N|A FOND LONGING FOR TIMES GONE BY
EUPHORIA|N|A FEELING OF INTENSE JOY
SOLITUDE|N|THE STATE OF BEING PEACEFULLY ALONE
EMPATHY|N|FEELING WHAT ANOTHER PERSON FEELS
INTEGRITY|N|HONESTY AND FIRM MORAL PRINCIPLES
HUMILITY|N|A MODEST VIEW OF ONE'S OWN WORTH
DILIGENT|A|STEADY AND CAREFUL IN ONE'S WORK
ASTUTE|A|SHREWD, QUICK TO SEE WHAT REALLY MATTERS
BENEVOLENT|A|KIND AND WISHING OTHERS WELL
CONCISE|A|SAYING MUCH IN FEW WORDS
VERBOSE|A|USING MORE WORDS THAN NEEDED
OBSOLETE|A|NO LONGER IN USE, OUT OF DATE
UBIQUITOUS|A|SEEMING TO BE EVERYWHERE AT ONCE
INEVITABLE|A|CERTAIN TO HAPPEN, UNAVOIDABLE
PLAUSIBLE|A|SEEMING REASONABLE OR LIKELY
TANGIBLE|A|REAL ENOUGH TO BE TOUCHED
ABSTRACT|A|EXISTING AS AN IDEA, NOT A THING
ARBITRARY|A|BASED ON WHIM RATHER THAN REASON
COHERENT|A|LOGICAL AND FITTING TOGETHER WELL
EMPIRICAL|A|BASED ON OBSERVATION, NOT THEORY
IMPLICIT|A|SUGGESTED BUT NOT STATED DIRECTLY
EXPLICIT|A|STATED CLEARLY, LEAVING NO DOUBT
INTRINSIC|A|BELONGING TO THE NATURE OF A THING
REDUNDANT|A|NO LONGER NEEDED, SUPERFLUOUS
TRIVIAL|A|OF LITTLE VALUE OR IMPORTANCE
VIABLE|A|ABLE TO WORK OR SUCCEED
VOLATILE|A|LIKELY TO CHANGE FAST AND WITHOUT WARNING
DORMANT|A|ASLEEP OR INACTIVE FOR A TIME
PRISTINE|A|FRESH AND CLEAN, AS IF NEW
OPAQUE|A|NOT LETTING LIGHT THROUGH, HARD TO GRASP
RADIANT|A|SHINING BRIGHTLY, GLOWING WITH JOY
SERENE|A|CALM, PEACEFUL AND UNTROUBLED
VIVID|A|BRIGHT, STRONG AND FULL OF LIFE
AUSTERE|A|PLAIN AND STRICT, WITHOUT COMFORTS
ROBUST|A|STRONG, STURDY AND HARD TO BREAK
NIMBLE|A|QUICK AND LIGHT IN MOVEMENT OR THOUGHT
AGILE|A|ABLE TO MOVE AND ADAPT QUICKLY
PRUDENT|A|ACTING WITH CARE FOR THE FUTURE
ZEALOUS|A|FULL OF ENERGY FOR A CAUSE
VIGILANT|A|KEEPING CAREFUL WATCH FOR DANGER
WHIMSICAL|A|PLAYFULLY ODD OR FANCIFUL
QUIRKY|A|UNUSUAL IN AN APPEALING WAY
JOVIAL|A|CHEERFUL AND FRIENDLY
EARNEST|A|SERIOUS AND SINCERE IN INTENT
PENSIVE|A|DEEP IN QUIET, SERIOUS THOUGHT
WISTFUL|A|FULL OF GENTLE, SAD LONGING
AMIABLE|A|FRIENDLY AND PLEASANT TO BE WITH
CORDIAL|A|WARM AND POLITE
DISCREET|A|CAREFUL NOT TO REVEAL TOO MUCH
ADEPT|A|VERY SKILLED AT SOMETHING
NOVICE|N|A BEGINNER, NEW TO A SKILL
MENTOR|N|A TRUSTED AND EXPERIENCED ADVISER
PIONEER|N|ONE OF THE FIRST TO EXPLORE A FIELD
ARTISAN|N|A WORKER SKILLED IN A CRAFT
NOMAD|N|A WANDERER WITH NO FIXED HOME
MAVERICK|N|AN INDEPENDENT, UNORTHODOX THINKER
POLYMATH|N|A PERSON LEARNED IN MANY FIELDS
ALTRUISM|N|SELFLESS CARE FOR THE GOOD OF OTHERS
ANOMALY|N|SOMETHING THAT DEPARTS FROM THE NORM
ANALOGY|N|A COMPARISON THAT EXPLAINS AN IDEA
AXIOM|N|A STATEMENT ACCEPTED AS SELF-EVIDENT
CAVEAT|N|A WARNING OR CONDITION TO KEEP IN MIND
DILEMMA|N|A HARD CHOICE BETWEEN TWO OPTIONS
ENIGMA|N|A PUZZLING PERSON OR THING
EPIPHANY|N|A SUDDEN MOMENT OF INSIGHT
EPITOME|N|A PERFECT EXAMPLE OF A QUALITY
FACADE|N|THE FRONT OF A BUILDING, A FALSE SHOW
FALLACY|N|A MISTAKEN BELIEF OR FAULTY ARGUMENT
HIERARCHY|N|A SYSTEM OF RANKS, ONE ABOVE ANOTHER
HYPOTHESIS|N|AN IDEA PUT FORWARD TO BE TESTED
IRONY|N|SAYING ONE THING AND MEANING THE OPPOSITE
METAPHOR|N|DESCRIBING ONE THING AS IF IT WERE ANOTHER
MOMENTUM|N|THE FORCE THAT KEEPS A THING MOVING
PARADIGM|N|A MODEL OR PATTERN OF THINKING
PARITY|N|THE STATE OF BEING EQUAL
PINNACLE|N|THE HIGHEST OR MOST SUCCESSFUL POINT
PRECEDENT|N|AN EARLIER CASE TAKEN AS A GUIDE
QUANDARY|N|A STATE OF DOUBT ABOUT WHAT TO DO
RAPPORT|N|A CLOSE, EASY UNDERSTANDING BETWEEN PEOPLE
SYNERGY|N|JOINT EFFORT WORTH MORE THAN ITS PARTS
SYMMETRY|N|EXACT BALANCE BETWEEN TWO HALVES
THRESHOLD|N|A DOORSILL, THE POINT WHERE CHANGE BEGINS
TRAJECTORY|N|THE PATH OF A MOVING OBJECT
UTOPIA|N|AN IMAGINED PERFECT PLACE
VERTIGO|N|A DIZZY FEELING OF WHIRLING
VORTEX|N|A WHIRLING MASS OF AIR OR WATER
ZEITGEIST|N|THE SPIRIT AND MOOD OF AN ERA
ARCHIVE|N|A STORE OF HISTORICAL RECORDS
ARTIFACT|N|AN OBJECT MADE BY PEOPLE LONG AGO
CADENCE|N|THE RHYTHM AND FLOW OF SOUND
CIPHER|N|A SECRET CODE FOR WRITING
COMPASS|N|A TOOL THAT SHOWS WHERE NORTH LIES
ECLIPSE|N|THE HIDING OF ONE SKY BODY BY ANOTHER
EQUINOX|N|A DAY WHEN DAY AND NIGHT ARE EQUAL
SOLSTICE|N|THE LONGEST OR SHORTEST DAY OF THE YEAR
HORIZON|N|THE LINE WHERE EARTH AND SKY MEET
LABYRINTH|N|A MAZE OF WINDING PATHS
MIRAGE|N|AN IMAGE OF WATER THAT IS NOT THERE
MOSAIC|N|A PICTURE MADE OF SMALL COLOURED PIECES
OASIS|N|A GREEN, WATERED SPOT IN A DESERT
ODYSSEY|N|A LONG JOURNEY FULL OF ADVENTURE
PANORAMA|N|A WIDE, UNBROKEN VIEW ALL AROUND
PRISM|N|GLASS THAT SPLITS LIGHT INTO COLOURS
QUASAR|N|A VERY BRIGHT AND DISTANT GALAXY CORE
NEBULA|N|A CLOUD OF GAS AND DUST IN SPACE
SILHOUETTE|N|A DARK SHAPE SEEN AGAINST LIGHT
TAPESTRY|N|A HEAVY CLOTH WITH WOVEN PICTURES
TWILIGHT|N|THE SOFT LIGHT JUST AFTER SUNSET
AURORA|N|COLOURED LIGHTS IN THE POLAR NIGHT SKY
CASCADE|N|A SMALL WATERFALL, A FLOWING SERIES
EMBER|N|A GLOWING PIECE OF A DYING FIRE
GLACIER|N|A SLOW RIVER OF ICE
LAGOON|N|SHALLOW WATER CUT OFF FROM THE SEA
MERIDIAN|N|A LINE OF LONGITUDE FROM POLE TO POLE
MONSOON|N|A SEASONAL WIND THAT BRINGS HEAVY RAIN
PLATEAU|N|A STRETCH OF HIGH, FLAT LAND
TUNDRA|N|A COLD, TREELESS ARCTIC PLAIN
ZEPHYR|N|A SOFT, GENTLE BREEZE
ADAPT|V|TO CHANGE TO SUIT NEW CONDITIONS
ADVOCATE|V|TO SPEAK UP IN SUPPORT OF A CAUSE
ALLEVIATE|V|TO MAKE PAIN OR A PROBLEM LESS SEVERE
AMPLIFY|V|TO MAKE LOUDER OR STRONGER
CULTIVATE|V|TO GROW OR DEVELOP WITH CARE
DECIPHER|V|TO WORK OUT THE MEANING OF A CODE
DELEGATE|V|TO HAND A TASK TO SOMEONE ELSE
DEVIATE|V|TO TURN AWAY FROM THE USUAL COURSE
DISCERN|V|TO SEE OR UNDERSTAND WITH EFFORT
ELABORATE|V|TO EXPLAIN IN MORE DETAIL
EMULATE|V|TO TRY TO EQUAL BY IMITATING
ENDEAVOUR|V|TO TRY HARD TO ACHIEVE SOMETHING
ENHANCE|V|TO IMPROVE THE QUALITY OF
EVOKE|V|TO CALL UP A FEELING OR MEMORY
FATHOM|V|TO UNDERSTAND AFTER MUCH THOUGHT
FLOURISH|V|TO GROW WELL AND THRIVE
FOSTER|V|TO HELP SOMETHING GROW OR DEVELOP
GALVANIZE|V|TO SHOCK OR STIR INTO ACTION
ILLUMINATE|V|TO LIGHT UP, TO MAKE CLEAR
IMPROVISE|V|TO MAKE UP ON THE SPOT
INFER|V|TO REACH A CONCLUSION FROM EVIDENCE
INNOVATE|V|TO BRING IN NEW IDEAS OR METHODS
MEANDER|V|TO WANDER ALONG A WINDING PATH
MITIGATE|V|TO MAKE LESS HARSH OR SERIOUS
NAVIGATE|V|TO FIND AND STEER A WAY THROUGH
NURTURE|V|TO CARE FOR AND HELP TO GROW
PERSEVERE|V|TO KEEP GOING DESPITE DIFFICULTY
PONDER|V|TO THINK ABOUT CAREFULLY AND AT LENGTH
RECONCILE|V|TO BRING BACK INTO AGREEMENT
REFINE|V|TO IMPROVE BY SMALL CHANGES
REITERATE|V|TO SAY AGAIN FOR EMPHASIS
RESONATE|V|TO ECHO, TO STRIKE A CHORD WITH SOMEONE
SAVOUR|V|TO ENJOY SLOWLY AND FULLY
SCRUTINIZE|V|TO EXAMINE CLOSELY AND CRITICALLY
SPECULATE|V|TO GUESS WITHOUT FIRM EVIDENCE
STREAMLINE|V|TO MAKE SIMPLER AND MORE EFFICIENT
SYNTHESIZE|V|TO COMBINE PARTS INTO A WHOLE
THRIVE|V|TO GROW STRONG AND DO WELL
TRANSCEND|V|TO RISE ABOVE THE USUAL LIMITS
UNRAVEL|V|TO UNTANGLE, TO SOLVE A MYSTERY
VALIDATE|V|TO CONFIRM THAT SOMETHING IS SOUND
VENTURE|V|TO DARE TO GO SOMEWHERE RISKY
WANDER|V|TO ROAM WITHOUT A FIXED AIM
ACUMEN|N|SHARP, QUICK JUDGEMENT
AMBIENCE|N|THE MOOD OR FEEL OF A PLACE
BREVITY|N|SHORTNESS OF SPEECH OR TIME
CANDOUR|N|OPEN AND HONEST SPEECH
CLARITY|N|THE QUALITY OF BEING CLEAR
COURAGE|N|STRENGTH TO FACE FEAR OR DANGER
FINESSE|N|DELICATE SKILL IN HANDLING THINGS
FORTITUDE|N|COURAGE IN PAIN OR ADVERSITY
GRATITUDE|N|THE FEELING OF BEING THANKFUL
HARMONY|N|A PLEASING BLEND OF PARTS OR SOUNDS
INGENUITY|N|CLEVERNESS IN INVENTING THINGS
INSIGHT|N|A DEEP AND CLEAR UNDERSTANDING
PATIENCE|N|CALM ENDURANCE OF DELAY OR TROUBLE
PROWESS|N|GREAT SKILL OR BRAVERY
RESOLVE|N|FIRM DETERMINATION TO DO SOMETHING
TENACITY|N|THE HABIT OF NEVER LETTING GO
VERACITY|N|TRUTHFULNESS AND ACCURACY
WISDOM|N|GOOD JUDGEMENT BORN OF EXPERIENCE
ZEAL|N|GREAT ENERGY IN PURSUIT OF A GOAL
ALACRITY|N|CHEERFUL READINESS AND SPEED
AESTHETIC|A|CONCERNED WITH BEAUTY AND TASTE
AUTHENTIC|A|GENUINE, NOT A COPY
ECLECTIC|A|DRAWN FROM MANY DIFFERENT SOURCES
ELUSIVE|A|HARD TO FIND, CATCH OR REMEMBER
FEASIBLE|A|POSSIBLE TO DO WITHOUT GREAT TROUBLE
IMMINENT|A|ABOUT TO HAPPEN VERY SOON
INTREPID|A|FEARLESS AND ADVENTUROUS
LATENT|A|PRESENT BUT NOT YET VISIBLE
MUNDANE|A|ORDINARY AND RATHER DULL
OMINOUS|A|HINTING THAT SOMETHING BAD IS COMING
POIGNANT|A|TOUCHING THE HEART WITH SADNESS
PROFOUND|A|VERY DEEP IN FEELING OR MEANING
RUSTIC|A|SIMPLE AND OF THE COUNTRYSIDE
SUBLIME|A|SO GRAND IT INSPIRES AWE
SUBTLE|A|SO FINE IT IS HARD TO NOTICE
TACIT|A|UNDERSTOOD WITHOUT BEING SAID
TRANQUIL|A|FREE FROM NOISE AND DISTURBANCE
VERSATILE|A|ABLE TO DO MANY DIFFERENT THINGS
VIBRANT|A|FULL OF ENERGY AND COLOUR
LUMINOUS|A|GIVING OFF LIGHT, SHINING
"""
    WORDS = [tuple(ln.split("|")) for ln in WORD_TEXT.split("\n") if ln]

    def shuffled(n, seed):
        """A fixed order of 0..n-1, the same on every PC and every Python version: Fisher-Yates driven by a 64-bit LCG."""
        order, x = list(range(n)), seed
        for i in range(n - 1, 0, -1):
            x = (x * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
            j = (x >> 33) % (i + 1)
            order[i], order[j] = order[j], order[i]
        return order

    ORDER = shuffled(len(WORDS), 20261)

    def daily(ordinal):
        """Index into WORDS of the word for a date given as its ordinal (datetime.date.toordinal)."""
        return ORDER[ordinal % len(ORDER)]

    def big_fits(word):
        """True when the word can be drawn at scale 2 inside the safe area (10 letters at most)."""
        return text_width(word, 2) <= X1 - X0 + 1

    class App:
        def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
            self.today, self.clock, self.persist = today, clock, persist    # nothing to save: the word follows the date
            self.off = 0                                           # days ahead of today, counted round the whole list
            self.back_at = 0.0
            self.hint_until = clock() + 8
        def start(self): pass
        def stop(self): pass
        def on_key(self, key):
            n = len(WORDS)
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
                self.off = 0                                       # back to today's word after a while without a key
            d, n = self.today(), len(WORDS)
            word, pos, text = WORDS[daily(d.toordinal() + self.off)]
            return dict(word=word, pos=POS[pos], lines=wrap_text(text, COLS),
                        off=self.off if self.off <= n // 2 else self.off - n,
                        date="%s %d %s %d" % (WD[d.weekday()], d.day, MON[d.month - 1], d.year), hint=now < self.hint_until)

    ACCENT = SYS_YELLOW
    WORD_SIZES = (20, 18, 16, 14, 12, 11, 10, 9, 8)               # the word itself, as large as its length allows

    def when(off):
        """The bottom line while browsing: how far the word shown is from today's."""
        if off in (1, -1):
            return "TOMORROW'S WORD" if off > 0 else "YESTERDAY'S WORD"
        return "IN %d DAYS" % off if off > 0 else "%d DAYS AGO" % -off

    def wrap_px(text, width, size, weight=0.15):
        """Words wrapped into lines of at most `width` pixels."""
        lines, cur = [], ""
        for word in text.split():
            if cur and smooth_width(cur + " " + word, size, weight) > width:
                lines.append(cur); cur = word
            else:
                cur = cur + " " + word if cur else word
        return lines + [cur] if cur else lines

    def render(s):
        cv = Canvas()
        today = s["off"] == 0
        header(cv, "WORD OF THE DAY", ACCENT if today else LABEL2)
        word = s["word"]
        size = fit_size(word, R - L + 1, WORD_SIZES, 0.17)
        csmooth(cv, word, 13 + (20 - size) // 2, size, LABEL, 0.17)
        w = int(smooth_width(s["pos"], 7, 0.16)) + 12              # the part of speech on a small capsule
        cv.rrect(CX - w // 2, 35, w, 11, 5.5, GRAY5)
        csmooth(cv, s["pos"], 37, 7, SYS_CYAN, 0.16, CX - w // 2 + w / 2.0)
        text = " ".join(s["lines"])
        for size in (9, 8, 7):                                     # the definition: two lines large, or three small
            lines = wrap_px(text, R - L + 1, size)
            pitch = size + (3 if size > 7 else 2)
            if len(lines) * pitch - (pitch - size) <= 25:
                break
        y = 49 + (25 - (len(lines[:3]) * pitch - (pitch - size))) // 2
        for i, ln in enumerate(lines[:3]):
            csmooth(cv, ln, y + i * pitch, size, LABEL, 0.15)
        if s["hint"]:
            footer(cv, "F9> F10< F11 TODAY")
        else:
            footer(cv, s["date"] if today else when(s["off"]), GRAY2 if today else SYS_CYAN)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def day_of(word, start=datetime.date(2026, 12, 2)):
        """The first date from `start` on which `word` is the word of the day (for the sample screens and the checks)."""
        o = next(o for o in range(start.toordinal(), start.toordinal() + len(WORDS)) if WORDS[daily(o)][0] == word)
        return datetime.date.fromordinal(o)

    def previews():
        c = FakeClock()
        a = App(lambda: day_of("EPHEMERAL"), c, persist=False)
        c.t += 60
        one = a.snapshot()
        d = day_of("SERENDIPITY") - datetime.timedelta(days=1)
        b = App(lambda: d, c, persist=False)
        b.on_key("F9"); c.t += 60
        two = b.snapshot()
        e = App(lambda: day_of("WANDERLUST"), c, persist=False)
        three = e.snapshot()
        return [("1_today.png", one), ("2_long_word.png", two), ("3_keys.png", three)]

    def sim():
        D, ok = datetime.date, True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        n = len(WORDS)
        check("at least 180 words", n >= 180, True)
        check("three fields each, known part of speech", [w for w in WORDS if len(w) != 3 or w[1] not in POS], [])
        check("no duplicates", len({w[0] for w in WORDS}), n)
        check("words are letters only and fit one line", [w[0] for w in WORDS if not w[0].isalpha() or len(w[0]) > COLS
                                                          or w[0] != w[0].upper()], [])
        check("only characters the screen can draw", [w[0] for w in WORDS if any(ch != " " and ch not in FONT for ch in w[2])],
              [])
        check("definitions are short", [w[0] for w in WORDS if not 0 < len(w[2]) <= MAX_DEF], [])
        check("definitions wrap to three lines", [w[0] for w in WORDS if len(wrap_text(w[2], COLS)) > 3
                                                  or any(len(ln) > COLS for ln in wrap_text(w[2], COLS))], [])
        check("every word fits the screen", [w[0] for w in WORDS if text_width(w[0], 2 if big_fits(w[0]) else 1) > X1 - X0 + 1],
              [])
        check("the fixed order is a permutation", sorted(ORDER), list(range(n)))
        check("the order is the same everywhere", shuffled(10, 20261), [7, 3, 9, 0, 1, 5, 2, 8, 6, 4])
        day = [D(2026, 12, 2)]
        c = FakeClock(); a = App(lambda: day[0], c, persist=False)
        first = a.snapshot()
        check("stable within a day", a.snapshot(), first)
        check("the daily word", first["word"], WORDS[daily(D(2026, 12, 2).toordinal())][0])
        check("starts with the key hint, on today's word", (first["hint"], first["off"], first["date"]),
              (True, 0, "WED 2 DEC 2026"))
        c.t += 9
        check("the hint goes away", a.snapshot()["hint"], False)
        day[0] = D(2026, 12, 3)
        second = a.snapshot()
        check("changes with the date", (second["word"] != first["word"], second["date"]), (True, "THU 3 DEC 2026"))
        check("a full cycle shows every word once", len({WORDS[daily(o)][0] for o in range(730000, 730000 + n)}), n)
        check("and then repeats", daily(730000 + n), daily(730000))
        a.on_key("F10")
        s = a.snapshot()
        check("F10 is yesterday's word", (s["word"], s["off"], s["hint"]), (first["word"], -1, True))
        a.on_key("F9"); a.on_key("F9")
        check("F9 goes forward", (a.snapshot()["off"], a.snapshot()["word"]), (1, WORDS[daily(day[0].toordinal() + 1)][0]))
        a.on_key("F11")
        check("F11 returns to today", (a.snapshot()["off"], a.snapshot()["word"]), (0, second["word"]))
        for _ in range(n):
            a.on_key("F9")
        check("browsing forward wraps round the list", (a.off, a.snapshot()["word"]), (0, second["word"]))
        a.on_key("F10")
        check("browsing backward wraps too", (a.off, a.snapshot()["off"]), (n - 1, -1))
        c.t += BACK_S - 1
        check("still browsing", a.snapshot()["off"], -1)
        c.t += 2
        check("returns to today by itself", a.snapshot()["off"], 0)
        check("bottom line", [when(x) for x in (1, -1, 5, -30)],
              ["TOMORROW'S WORD", "YESTERDAY'S WORD", "IN 5 DAYS", "30 DAYS AGO"])
        for w in WORDS:                                            # every entry draws without leaving the safe area
            cv = render(dict(word=w[0], pos=POS[w[1]], lines=wrap_text(w[2], COLS), off=0, date="WED 2 DEC 2026", hint=False))
            for y in range(H):
                row = cv.px[y * W * 3:(y + 1) * W * 3]
                if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                    check("inside the safe area: " + w[0], False, True)
                    break
        for _, sn in previews() + [("", s), ("", first)]:
            render(sn)
        print("wordofday sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_slideshow():
    APP = "slideshow"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    FX, FW, FH = X0, X1 - X0 + 1, H        # where a picture goes: the safe area, so the strips beside it stay black
    EXTS = (".png", ".bmp")
    FITS = ("fill", "fit")
    MAX_SIDE, MAX_PIXELS, MAX_BYTES = 4096, 16000000, 80 << 20
    SAMPLES = 4                            # at most 4 x 4 pixels of the picture are averaged for one pixel of the screen
    INTERVAL_MIN, INTERVAL_MAX = 2, 3600
    SCAN_S, OVERLAY_S, HINT_S, KEEP = 5, 2, 6, 6
    PNG_MAGIC = bytes((137, 80, 78, 71, 13, 10, 26, 10))
    PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}                  # colour type -> values per pixel
    PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}

    # ---------------------------------------------------------------- reading pictures
    # A reader returns (width, height, rows, pick): `rows` yields the lines of the picture from the top, in the file's
    # own pixel format, and pick(row, x) gives (red, green, blue) of one pixel. Only the pixels that are needed for the
    # small screen are ever picked. Anything wrong with a file raises an exception; the caller skips that file.
    def check_size(w, h):
        if w < 1 or h < 1:
            raise ValueError("no pixels")
        if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
            raise ValueError("too large")

    def add_bytes(a, b):
        """Two byte strings of the same length added byte by byte (modulo 256), all at once as two huge numbers."""
        n = len(a)
        low, high = int.from_bytes(bytes((127,)) * n, "little"), int.from_bytes(bytes((128,)) * n, "little")
        x, y = int.from_bytes(a, "little"), int.from_bytes(b, "little")
        return (((x & low) + (y & low)) ^ ((x ^ y) & high)).to_bytes(n, "little")

    def unfilter(kind, row, prev, bpp):
        """One line of a PNG without its filter. prev is the line above (already restored), bpp the bytes per pixel."""
        if kind == 0:
            return bytes(row)
        if kind == 2:                                              # Up
            return add_bytes(row, prev)
        n = len(row)
        out = bytearray(row)
        if kind == 1:                                              # Sub: a running sum along the line, channel by channel
            for c in range(bpp):
                out[c::bpp] = bytes(map((255).__and__, itertools.accumulate(row[c::bpp])))
        elif kind == 3:                                            # Average
            for i in range(min(bpp, n)):
                out[i] = (row[i] + (prev[i] >> 1)) & 255
            for i in range(bpp, n):
                out[i] = (row[i] + ((out[i - bpp] + prev[i]) >> 1)) & 255
        elif kind == 4:                                            # Paeth
            for i in range(min(bpp, n)):
                out[i] = (row[i] + prev[i]) & 255
            for i in range(bpp, n):
                a, b, c = out[i - bpp], prev[i], prev[i - bpp]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
                out[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        else:
            raise ValueError("unknown filter")
        return bytes(out)

    def png_head(data):
        """The first bytes of a PNG file -> (width, height, bit depth, colour type), or ValueError if it cannot be shown."""
        if data[:8] != PNG_MAGIC or data[12:16] != b"IHDR" or len(data) < 33:
            raise ValueError("not a PNG")
        w, h, depth, ctype, comp, filt, lace = struct.unpack(">IIBBBBB", data[16:29])
        check_size(w, h)
        if depth not in PNG_DEPTHS.get(ctype, ()) or comp or filt:
            raise ValueError("unknown kind of PNG")
        if lace:
            raise ValueError("interlaced")
        return w, h, depth, ctype

    def png_open(data):
        w, h, depth, ctype = png_head(data)
        chunks, pos = [], 8
        while pos + 12 <= len(data):
            n, kind = struct.unpack(">I4s", data[pos:pos + 8])
            chunks.append((kind, pos + 8, n))
            pos += 12 + n
        part = {kind: data[at:at + n] for kind, at, n in chunks if kind in (b"PLTE", b"tRNS")}
        step = max(1, depth // 8)                                  # bytes per value (of 16 bits the high byte is used)
        bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
        stride = (w * PNG_CHANNELS[ctype] * depth + 7) // 8
        def rows():
            z, buf, prev = zlib.decompressobj(), bytearray(), bytes(stride)
            for kind, at, n in chunks:
                if kind != b"IDAT":
                    continue
                piece = data[at:at + n]
                while piece:                                       # a little at a time: a large picture never unpacks at once
                    buf += z.decompress(piece, 1 << 16)
                    piece = z.unconsumed_tail
                    o = 0
                    while len(buf) - o > stride:
                        prev = unfilter(buf[o], buf[o + 1:o + 1 + stride], prev, bpp)
                        o += stride + 1
                        yield prev
                    del buf[:o]
        if ctype in (0, 3):                                        # one value per pixel: grey, or a number in the palette
            top = (1 << min(depth, 8)) - 1
            if ctype == 0:
                table = [(v * 255 // top,) * 3 for v in range(top + 1)]
            else:
                pal, alpha = part.get(b"PLTE", b""), part.get(b"tRNS", b"")
                table = [tuple(pal[i * 3:i * 3 + 3]) for i in range(len(pal) // 3)]
                table = [tuple(v * alpha[i] // 255 for v in c) if i < len(alpha) else c for i, c in enumerate(table)]
                table += [(0, 0, 0)] * (256 - len(table))
            if depth >= 8:
                pick = lambda row, x: table[row[x * step]]
            else:
                pick = lambda row, x: table[row[x * depth >> 3] >> (8 - depth - (x * depth & 7)) & top]
        elif ctype == 2:
            pick = lambda row, x: (row[x * 3 * step], row[x * 3 * step + step], row[x * 3 * step + 2 * step])
        elif ctype == 4:                                           # grey with alpha: over black
            def pick(row, x):
                v = row[x * 2 * step] * row[x * 2 * step + step] // 255
                return v, v, v
        else:                                                      # red, green, blue, alpha: over black
            def pick(row, x):
                i = x * 4 * step
                a = row[i + 3 * step]
                return row[i] * a // 255, row[i + step] * a // 255, row[i + 2 * step] * a // 255
        return w, h, rows(), pick

    def bmp_head(data, size):
        """The first bytes of a BMP file of `size` bytes -> (width, height, bottom-up?, bytes per pixel, offset, stride)."""
        if data[:2] != b"BM" or len(data) < 54:
            raise ValueError("not a BMP")
        off, hsize, w, h, planes, bits, comp = struct.unpack("<IIiiHHI", data[10:34])
        if hsize < 40:
            raise ValueError("old kind of BMP")
        check_size(w, abs(h))
        if bits not in (24, 32) or comp not in (0, 3) or (comp == 3 and bits != 32):
            raise ValueError("unknown kind of BMP")
        if comp == 3 and struct.unpack("<III", data[54:66].ljust(12, bytes(1))) != (0xFF0000, 0xFF00, 0xFF):
            raise ValueError("unusual colour order")
        step = bits // 8
        stride = (w * step + 3) & ~3
        if off < 54 or off + stride * (abs(h) - 1) + w * step > size:
            raise ValueError("cut short")
        return w, abs(h), h > 0, step, off, stride

    def bmp_open(data):
        w, h, flip, step, off, stride = bmp_head(data, len(data))
        def rows():
            for y in range(h):
                at = off + (h - 1 - y if flip else y) * stride
                yield data[at:at + w * step]
        return w, h, rows(), lambda row, x: (row[x * step + 2], row[x * step + 1], row[x * step])

    def probe(path, size):
        """A quick look at the start of a file: raises unless it is a picture this page can read."""
        with open(path, "rb") as f:
            data = f.read(66)
        if size > MAX_BYTES:
            raise ValueError("too large")
        if data[:8] == PNG_MAGIC:
            png_head(data)
        else:
            bmp_head(data, size)

    # ---------------------------------------------------------------- scaling
    def placement(w, h, mode):
        """Where a picture of w x h goes: (the part of it that is used: x, y, w, h), (where on the frame: x, y, w, h).
    "fill" cuts off what does not fit the shape of the screen, "fit" keeps everything and leaves black bars."""
        wide = w * FH >= h * FW
        if mode == "fit":
            dw, dh = (FW, max(1, (h * FW + w // 2) // w)) if wide else (max(1, (w * FH + h // 2) // h), FH)
            return (0, 0, w, h), ((FW - dw) // 2, (FH - dh) // 2, dw, dh)
        if wide:
            cw = max(1, (h * FW + FH // 2) // FH)
            return ((w - cw) // 2, 0, cw, h), (0, 0, FW, FH)
        ch = max(1, (w * FH + FW // 2) // FW)
        return (0, (h - ch) // 2, w, ch), (0, 0, FW, FH)

    def spans(start, length, n):
        """`length` picture pixels from `start` on, shared out over n screen pixels: for each, the positions to average.
    A screen pixel covers a box of the picture; of a box wider than SAMPLES only that many positions are taken."""
        out = []
        for i in range(n):
            lo = start + i * length // n
            hi = max(lo, start + ((i + 1) * length + n - 1) // n - 1)
            k = hi - lo + 1
            out.append(tuple(lo + (2 * j + 1) * k // (2 * SAMPLES) for j in range(SAMPLES)) if k > SAMPLES
                       else tuple(range(lo, hi + 1)))
        return out

    def scale(w, h, rows, pick, mode="fill"):
        """A picture from a reader -> a frame: FW x FH pixels of 3 bytes in the canvas's order (blue, green, red)."""
        (sx, sy, sw, sh), (dx, dy, dw, dh) = placement(w, h, mode)
        cols, lines = spans(sx, sw, dw), spans(sy, sh, dh)
        need = {}                                                  # line of the picture -> lines of the frame it goes into
        for oy, ys in enumerate(lines):
            for y in ys:
                need.setdefault(y, []).append(oy)
        last, got, sums = max(need), 0, [None] * dh
        for y, row in enumerate(rows):
            if y in need:
                line = []
                for xs in cols:
                    r = g = b = 0
                    for x in xs:
                        p = pick(row, x)
                        r += p[0]; g += p[1]; b += p[2]
                    line += (b, g, r)
                for oy in need[y]:
                    sums[oy] = line if sums[oy] is None else [u + v for u, v in zip(sums[oy], line)]
                got += 1
            if y >= last:
                break
        if got < len(need):
            raise ValueError("the picture ends early")
        out = bytearray(FW * FH * 3)
        for oy in range(dh):
            at, k, ny, acc = ((dy + oy) * FW + dx) * 3, 0, len(lines[oy]), sums[oy]
            for xs in cols:
                d = ny * len(xs)
                out[at], out[at + 1], out[at + 2] = (acc[k] + d // 2) // d, (acc[k + 1] + d // 2) // d, (acc[k + 2] + d // 2) // d
                at += 3; k += 3
        return bytes(out)

    def frame_of(data, mode="fill"):
        """The bytes of a PNG or BMP file -> a frame. The kind is told from the first bytes, not from the file's name."""
        return scale(*((png_open if data[:8] == PNG_MAGIC else bmp_open)(data) + (mode,)))

    def natural(name):
        """Sort key for file names: letters without case, and numbers by their value (2.png before 10.png)."""
        stem, ext = os.path.splitext(name.lower())
        return [int(t) if t.isdigit() else t for t in re.split("([0-9]+)", stem)], ext

    def folder_label(path):
        """A folder as the typeface can show it: capitals, forward slashes, a ? for every other character."""
        s = path.replace(chr(92), "/").upper()
        return "".join(c if c in GLYPHS else "-" if c == "~" else "?" for c in s)

    # ---------------------------------------------------------------- the page
    class App:
        def __init__(self, folder=None, clock=time.monotonic, persist=True, interval=None, fit=None, frames=None):
            """folder, interval, fit: fixed values instead of the saved settings (for the checks).
        frames: ready-made frames to show instead of a folder (for the sample screens)."""
            self.clock, self.persist = clock, persist
            self.fixed = (folder, interval, fit)
            self.default = os.path.join(os.path.dirname(SAVE), "slideshow") if persist else ""
            self.lock = threading.Lock()
            self.folder, self.fit, self.interval, self.label = None, "fill", 10, ""
            self.names, self.sigs, self.cache, self.bad = [], {}, {}, {}   # playlist; file -> (time, size); frames; failures
            self.pos, self.frame, self.paused, self.scanned = 0, None, False, False
            self.thread, self.stopping = None, threading.Event()
            now = clock()
            self.since, self.next_scan, self.overlay_until, self.hint_until = now, now, 0.0, now + HINT_S
            self.ready = frames is not None
            self._configure(first=True)
            if self.ready:                                         # nothing to read: every "file" has its frame already
                self.names = ["%03d" % i for i in range(len(frames))]
                self.cache = {n: (None, f) for n, f in zip(self.names, frames)}
                self.scanned = True
        def _configure(self, first=False):
            """Take the settings (again): they are read from the file whenever the folder is looked at, so a change made
        there works without a restart. A new folder or way of fitting starts the show afresh."""
            d = {"folder": "", "interval": 10, "fit": "fill"}
            s = load_settings(d) if self.persist else d
            folder, interval, fit = self.fixed
            folder = folder if folder is not None else s["folder"].strip() or self.default
            fit = fit if fit is not None else s["fit"].strip().lower()
            self.interval = max(INTERVAL_MIN, min(INTERVAL_MAX, interval if interval is not None else s["interval"]))
            fit = fit if fit in FITS else "fill"
            if (folder, fit) != (self.folder, self.fit):
                with self.lock:
                    self.folder, self.fit, self.label = folder, fit, folder_label(folder)
                    self.names, self.sigs, self.cache, self.bad, self.pos = [], {}, {}, {}, 0
            if first and self.persist:
                if folder == self.default:
                    try:
                        os.makedirs(folder, exist_ok=True)
                    except OSError:
                        pass
                save_settings(s)                                   # so that there is a file with the three settings to edit
        def start(self):
            if self.thread is None and not self.ready:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
        def stop(self):
            self.stopping.set()
        def _run(self):
            while not self.stopping.is_set():
                try:
                    busy = self.work()
                except Exception:
                    busy = False
                if not busy:
                    self.stopping.wait(0.25)
        def scan(self):
            """Look at the folder: the playlist is its PNG and BMP files in the order of their names, without those that
        cannot be read. A file is tried again when its time stamp or size changes."""
            found = {}
            try:
                for e in os.scandir(self.folder) if self.folder else ():
                    if e.name.lower().endswith(EXTS) and e.is_file():
                        st = e.stat()
                        found[e.name] = (st.st_mtime, st.st_size)
            except OSError:
                found = {}
            bad = {n: g for n, g in self.bad.items() if found.get(n) == g}
            for n, g in found.items():
                if n not in bad and self.sigs.get(n) != g:         # new or changed: is it a picture at all?
                    try:
                        probe(os.path.join(self.folder, n), g[1])
                    except Exception:
                        bad[n] = g
            with self.lock:
                cur = self.names[self.pos] if self.names else None
                self.bad, self.sigs = bad, found
                self.cache = {n: v for n, v in self.cache.items() if found.get(n) == v[0]}
                self.names = sorted((n for n in found if n not in bad), key=natural)
                self.pos = self.names.index(cur) if cur in self.names else min(self.pos, max(0, len(self.names) - 1))
                self.scanned = True
        def work(self):
            """One piece of work for the background: look at the folder when it is time, then read one picture that will
        be wanted soon (the one on show, the next, the one before). False when there was nothing to read."""
            if self.ready:
                return False
            now = self.clock()
            if now >= self.next_scan:
                self.next_scan = now + SCAN_S
                if self.persist:
                    self._configure()
                self.scan()
            with self.lock:
                n, folder, fit = len(self.names), self.folder, self.fit
                want = [self.names[(self.pos + k) % n] for k in (0, 1, -1)] if n else []
                name = next((x for x in want if x not in self.cache), None)
                sig = self.sigs.get(name)
                for old in [x for x in self.cache if x not in want][:max(0, len(self.cache) - KEEP)]:
                    del self.cache[old]
            if name is None:
                return False
            try:
                with open(os.path.join(folder, name), "rb") as f:
                    frame = frame_of(f.read(MAX_BYTES + 1), fit)
            except Exception:                                      # whatever is wrong with it: this file is left out
                frame = None
            with self.lock:
                if (folder, fit) != (self.folder, self.fit) or self.sigs.get(name) != sig:
                    return True                                    # the settings or the file changed meanwhile
                if frame is not None:
                    self.cache[name] = (sig, frame)
                else:
                    self.bad[name] = sig
                    if name in self.names:
                        i = self.names.index(name)
                        self.names.remove(name)
                        self.pos = (self.pos - (i < self.pos)) % max(1, len(self.names))
            return True
        def on_key(self, key):
            now = self.clock()
            with self.lock:
                n = len(self.names)
                if key == "F9" and n:
                    self.pos = (self.pos - 1) % n
                elif key == "F10" and n:
                    self.pos = (self.pos + 1) % n
                elif key == "F11":
                    self.paused = not self.paused
            self.since, self.overlay_until, self.hint_until = now, now + OVERLAY_S, 0.0    # each picture gets its full time
        def snapshot(self):
            now = self.clock()
            if self.thread is None:                                # no background thread (checks): one step per look
                self.work()
            with self.lock:
                n = len(self.names)
                if n > 1 and not self.paused and now - self.since >= self.interval:
                    nxt = (self.pos + 1) % n
                    if self.names[nxt] in self.cache:              # still being read: stay rather than show a gap
                        self.pos, self.since = nxt, now
                hit = self.cache.get(self.names[self.pos]) if n else None
                if hit:
                    self.frame = hit[1]
                elif not n:
                    self.frame = None
                state = "show" if self.frame is not None else "empty" if self.scanned and not n else "wait"
                return dict(state=state, frame=self.frame, pos=self.pos + 1 if n else 0, count=n, paused=self.paused,
                            overlay=now < self.overlay_until, hint=now < self.hint_until, label=self.label,
                            skipped=len(self.bad))

    ACCENT = SYS_PINK
    VEIL = 0.62                            # how dark the capsules over a picture are

    def cut_px(s, width, size, rows):
        """A folder cut into at most `rows` lines of `width` pixels, broken after a slash where possible; if it is too
    long its start is dropped, folder by folder."""
        bits = s.split("/")
        parts = [b + "/" for b in bits[:-1]] + bits[-1:]
        while True:
            lines, cur = [], ""
            for part in parts:
                if cur and smooth_width(cur + part, size) > width:
                    lines.append(cur); cur = ""
                for ch in part:                                    # a name longer than a line is cut where the line ends
                    if cur and smooth_width(cur + ch, size) > width:
                        lines.append(cur); cur = ""
                    cur += ch
            lines.append(cur)
            if len(lines) <= rows or len(parts) < 3:
                return lines[-rows:]
            parts = [".../"] + parts[2 if parts[0] == ".../" else 1:]

    def icon(cv, x, y, c):
        """A small framed picture: two hills and a sun."""
        cv.rframe(x, y, 30, 23, 5, c, 1.6)
        cv.polyline([(x + 5.5, y + 17.5), (x + 11.5, y + 10.5), (x + 15.5, y + 14.5), (x + 19.5, y + 9.5), (x + 24.5, y + 17.5)],
                    1.6, c)
        cv.dot(x + 9.0, y + 7.0, 2.0, c)

    def render(s):
        cv = Canvas()
        keys = "F9< F10> F11 %s" % ("GO ON" if s["paused"] else "PAUSE")
        if s["frame"] is None:                                     # no picture: say where pictures go
            wait = s["state"] == "wait"
            header(cv, "SLIDESHOW", ACCENT, "READING" if wait else "")
            icon(cv, L, 16, ACCENT if wait else GRAY1)
            for i, text in enumerate(("ONE MOMENT", "PLEASE") if wait else ("PUT PNG OR", "BMP FILES IN")):
                draw_smooth(cv, text, L + 37, 18 + i * 12, fit_size(text, R - L - 36, (8, 7)), LABEL, 0.15)
            cv.rrect(X0, 44, X1 - X0 + 1, 28, 5, GRAY6)
            lines = cut_px(s["label"], R - L - 7, 7, 2) if s["label"] else ["NO FOLDER IS SET"]
            y = 44 + (28 - len(lines) * 10 + 3) // 2
            for i, ln in enumerate(lines):
                draw_smooth(cv, ln, L + 4, y + i * 10, 7, SYS_CYAN if s["label"] else LABEL2, 0.15)
            if s["hint"] or s["overlay"]:
                footer(cv, keys)
            elif s["skipped"]:
                footer(cv, "%d UNREADABLE FILE%s" % (min(s["skipped"], 999), "S" if s["skipped"] > 1 else ""), SYS_ORANGE)
            else:
                footer(cv, "JPEG CANNOT BE READ", GRAY2)
            return cv
        f, n = s["frame"], FW * 3
        for y in range(FH):
            i = (y * W + FX) * 3
            cv.px[i:i + n] = f[y * n:(y + 1) * n]
        if s["overlay"] and s["count"]:                            # after a key: which picture of how many
            text = "%d/%d" % (s["pos"], s["count"])
            w = int(smooth_width(text, 7, 0.16)) + 11
            cv.rrect(X0 + 3, 3, w, 11, 5.5, BLACK, VEIL)
            draw_smooth(cv, text, X0 + 8, 5, 7, LABEL, 0.16)
        if s["paused"]:                                            # two bars in the corner for as long as it is paused
            cv.rrect(X1 - 17, 3, 15, 11, 5.5, BLACK, VEIL)
            cv.rrect(X1 - 13, 5, 2, 7, 1, LABEL); cv.rrect(X1 - 8, 5, 2, 7, 1, LABEL)
        if s["hint"]:
            w = int(smooth_width(keys, 7, 0.15)) + 12
            cv.rrect(CX - w // 2, 73, w, 11, 5.5, BLACK, VEIL)
            csmooth(cv, keys, 75, 7, LABEL, 0.15, CX - w // 2 + w / 2.0)
        return cv

    # ---------------------------------------------------------------- sample pictures and checks
    def blend(a, b, f):
        f = max(0.0, min(1.0, f))
        return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

    def evening(u, v):
        """The colour at (u, v), each 0..1, of a sunset behind two ridges, mirrored in a lake."""
        shore = 0.64
        far = 0.47 + 0.06 * math.sin(u * 7 + 1) + 0.025 * math.sin(u * 19)
        near = 0.57 + 0.04 * math.sin(u * 5 + 4) + 0.02 * math.sin(u * 23 + 2)
        d = math.hypot((u - 0.63) * 1.38, v - 0.43)                # how far from the sun
        if v >= shore:                                             # water: the sky's colours fading, and a path of light
            c = blend((214, 96, 72), (16, 14, 52), (v - shore) / (1 - shore) * 1.3)
            if abs(u - 0.63) < 0.03 + 0.12 * (v - shore) and int(v * 86) % 2:
                c = blend(c, (255, 206, 130), 0.55)
            return c
        if v >= near:
            return (26, 16, 46)
        if v >= far:
            return (78, 40, 92)
        if d < 0.105:
            return (255, 236, 170)
        return blend(blend((38, 26, 96), (255, 122, 66), (v / shore) ** 1.4), (255, 190, 110), 0.9 - d * 3.2)

    def summer(u, v):
        """The colour at (u, v) of a summer day: sun, two clouds and green hills."""
        far = 0.60 + 0.07 * math.sin(u * 4 + 0.5)
        near = 0.76 + 0.06 * math.sin(u * 6 + 2.5)
        if v >= near:
            return blend((60, 196, 84), (22, 120, 60), (v - near) * 3.2)
        if v >= far:
            return blend((36, 150, 96), (30, 128, 84), (v - far) * 4)
        c = blend((30, 118, 232), (160, 214, 255), v / 0.62)
        if math.hypot((u - 0.36) * 1.38, v - 0.36) < 0.09:
            return (255, 222, 60)
        for cx, cy, rx, ry in ((0.62, 0.22, 0.17, 0.06), (0.74, 0.27, 0.13, 0.05), (0.16, 0.44, 0.12, 0.04)):
            c = blend(c, (255, 255, 255), (1 - ((u - cx) / rx) ** 2 - ((v - cy) / ry) ** 2) * 2.5)
        return c

    def painted(colour, w=FW * 2, h=FH * 2, mode="fill"):
        """A frame of a picture made in code: colour(u, v) is asked for every pixel, as if it were a file of w x h."""
        rows = (b"".join(bytes(colour(x / (w - 1.0), y / (h - 1.0))) for x in range(w)) for y in range(h))
        return scale(w, h, rows, lambda row, x: tuple(row[3 * x:3 * x + 3]), mode)

    def png_bytes(w, h, lines, ctype=2, depth=8, filters=(0,), extra=(), lace=0, pieces=1):
        """A PNG file made in memory. lines: the pixel bytes of each line in the file's format; filters are used in turn;
    extra: (kind, data) chunks before the picture data, which is cut into `pieces` chunks."""
        bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
        raw, prev = b"", bytes(len(lines[0]))
        for y, row in enumerate(lines):
            kind = filters[y % len(filters)]
            out = bytearray()
            for i, v in enumerate(row):
                a, b, c = (row[i - bpp] if i >= bpp else 0), prev[i], (prev[i - bpp] if i >= bpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
                guess = (0, a, b, (a + b) >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[kind]
                out.append((v - guess) & 255)
            raw += bytes((kind,)) + bytes(out)
            prev = row
        def chunk(kind, d):
            return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
        z = zlib.compress(raw)
        cut = [len(z) * i // pieces for i in range(pieces + 1)]
        return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, lace))
                + b"".join(chunk(k, d) for k, d in extra) + b"".join(chunk(b"IDAT", z[a:b]) for a, b in zip(cut, cut[1:]))
                + chunk(b"IEND", b""))

    def bmp_bytes(w, h, pixels, bits=24, top_down=False, comp=0):
        """A BMP file made in memory. pixels: lines from the top, each a list of (red, green, blue)."""
        step = bits // 8
        body = b""
        for row in (pixels if top_down else pixels[::-1]):
            line = b"".join(bytes((b, g, r, 255)[:step]) for r, g, b in row)
            body += line + bytes(-len(line) % 4)
        masks = struct.pack("<III", 0xFF0000, 0xFF00, 0xFF) if comp == 3 else b""
        off = 54 + len(masks)
        return (b"BM" + struct.pack("<IHHI", off + len(body), 0, 0, off)
                + struct.pack("<IiiHHIIiiII", 40, w, -h if top_down else h, 1, bits, comp, len(body), 2835, 2835, 0, 0)
                + masks + body)

    def solid_png(colour, w=4, h=3):
        return png_bytes(w, h, [bytes(colour) * w] * h)

    def pixel(frame, x, y):
        """(red, green, blue) of the frame at column x, line y."""
        i = (y * FW + x) * 3
        return frame[i + 2], frame[i + 1], frame[i]

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def previews():
        c = FakeClock()
        frames = [painted(evening), painted(summer)]
        a = App(clock=c, persist=False, frames=frames * 6)
        a.hint_until = 0.0
        one = a.snapshot()                                         # a picture on its own, as it is most of the time
        b = App(clock=c, persist=False, frames=frames * 6)
        b.on_key("F10"); b.on_key("F11")
        two = b.snapshot()                                         # just after a key: 2/12, and paused
        three = dict(App(clock=c, persist=False).snapshot(), hint=False,
                     label=folder_label("C:/Users/You/AppData/Roaming/Azoth/carousel/slideshow"))
        return [("1_picture.png", one), ("2_paused.png", two), ("3_no_pictures.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        def fails(make):
            try:
                make()
            except Exception as e:
                return True
            return False
        def read(data):
            """Every pixel of a picture file, through the reader the page uses."""
            w, h, rows, pick = png_open(data) if data[:8] == PNG_MAGIC else bmp_open(data)
            return [[pick(row, x) for x in range(w)] for row in rows]
        # PNG: filters and pixel formats
        noise = [bytes((x * 37 + y * 91 + (x * y) % 7 * 29) & 255 for x in range(15)) for y in range(6)]
        for bpp in (1, 3, 4):
            lines = [r[:15 // bpp * bpp] for r in noise]
            data = png_bytes(15 // bpp, 6, lines, {1: 0, 3: 2, 4: 6}[bpp], filters=(0, 1, 2, 3, 4, 4))
            check("every filter is undone, %d bytes per pixel" % bpp, list(png_open(data)[2]), lines)
        check("adding bytes wraps at 256", add_bytes(bytes((250, 3, 128, 255)), bytes((10, 4, 128, 255))), bytes((4, 7, 0, 254)))
        rgb = [[(x * 60, y * 80, 255 - x * 60) for x in range(5)] for y in range(4)]
        flat = [b"".join(bytes(p) for p in row) for row in rgb]
        check("PNG, red green blue", read(png_bytes(5, 4, flat, filters=(4, 3, 1, 2), pieces=3)), rgb)
        deep = [bytes(v for b in r for v in (b, 7)) for r in flat]
        check("PNG, 16 bits: the high bytes", read(png_bytes(5, 4, deep, depth=16)), rgb)
        rgba = [bytes((200, 100, 50, 255, 200, 100, 50, 0, 200, 100, 50, 51))]
        check("PNG with alpha: over black", read(png_bytes(3, 1, rgba, 6)), [[(200, 100, 50), (0, 0, 0), (40, 20, 10)]])
        check("PNG, grey", read(png_bytes(3, 1, [bytes((0, 128, 255))], 0)), [[(0, 0, 0), (128, 128, 128), (255, 255, 255)]])
        check("PNG, grey with alpha", read(png_bytes(2, 1, [bytes((200, 255, 200, 0))], 4)), [[(200, 200, 200), (0, 0, 0)]])
        check("PNG, grey of 1 bit", read(png_bytes(10, 1, [bytes((0b10110000, 0b01000000))], 0, 1)),
              [[(255,) * 3 if b == "1" else (0,) * 3 for b in "1011000001"]])
        pal = [(b"PLTE", bytes((255, 0, 0, 0, 255, 0, 0, 0, 255))), (b"tRNS", bytes((255, 0)))]
        check("PNG with a palette", read(png_bytes(4, 1, [bytes((0, 1, 2, 9))], 3, extra=pal)),
              [[(255, 0, 0), (0, 0, 0), (0, 0, 255), (0, 0, 0)]])
        check("PNG with a palette of 2 bits", read(png_bytes(4, 1, [bytes((0b00011011,))], 3, 2, extra=pal[:1])),
              [[(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)]])
        good = png_bytes(5, 4, flat)
        huge = PNG_MAGIC + struct.pack(">I4sIIBBBBB", 13, b"IHDR", 5000, 5000, 8, 2, 0, 0, 0) + bytes(40)
        junk = good[:33] + struct.pack(">I4s", 9, b"IDAT") + b"not zlib!" + bytes(4)
        check("PNG that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
            png_bytes(5, 4, flat, lace=1), huge, good[:60], junk, b"PNG" + good[3:],
            png_bytes(5, 4, flat, depth=4), png_bytes(0, 4, flat))], [True] * 7)
        check("a picture that ends early", fails(lambda: frame_of(png_bytes(5, 4, flat[:2]))), True)
        # BMP
        check("BMP, 24 bits, lines padded and bottom-up", read(bmp_bytes(5, 4, rgb)), rgb)
        check("BMP, 32 bits, top-down", read(bmp_bytes(5, 4, rgb, 32, True)), rgb)
        check("BMP, 32 bits with the usual masks", read(bmp_bytes(5, 4, rgb, 32, comp=3)), rgb)
        bmp = bmp_bytes(5, 4, rgb)
        check("BMP that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
            bmp[:-9], bmp[:28] + struct.pack("<H", 8) + bmp[30:], bmp[:30] + struct.pack("<I", 1) + bmp[34:], b"BM" + bytes(20),
            bmp_bytes(5000, 1, [[(1, 2, 3)] * 5000]), b"GIF89a" + bytes(80))], [True] * 6)
        # scaling
        check("fill: a wide picture loses its sides, a tall one its top and bottom",
              (placement(400, 86, "fill"), placement(119, 200, "fill"), placement(238, 172, "fill")),
              (((140, 0, 119, 86), (0, 0, FW, FH)), ((0, 57, 119, 86), (0, 0, FW, FH)), ((0, 0, 238, 172), (0, 0, FW, FH))))
        check("fit: all of it, with bars", (placement(400, 100, "fit"), placement(100, 400, "fit"), placement(1, 4000, "fit")),
              (((0, 0, 400, 100), (0, 28, 119, 30)), ((0, 0, 100, 400), (48, 0, 22, 86)), ((0, 0, 1, 4000), (59, 0, 1, 86))))
        check("boxes: every pixel once when shrinking by a whole number", spans(10, 12, 4),
              [(10, 11, 12), (13, 14, 15), (16, 17, 18), (19, 20, 21)])
        check("a wide box is sampled, a small picture is repeated", (spans(0, 40, 2), spans(0, 2, 5)),
              ([(2, 7, 12, 17), (22, 27, 32, 37)], [(0,), (0,), (0, 1), (1,), (1,)]))
        four = ((0, 0, 0), (100, 40, 8), (200, 80, 16), (100, 40, 8))
        f = frame_of(bmp_bytes(238, 172, [[four[(x % 2) + 2 * (y % 2)] for x in range(238)] for y in range(172)]))
        check("2 x 2 pixels are averaged into one", (len(f), set(f[0::3]), set(f[1::3]), set(f[2::3])),
              (FW * FH * 3, {8}, {40}, {100}))
        half = [[(255, 0, 0)] * 100 + [(0, 0, 255)] * 100 for _ in range(50)]
        f = frame_of(bmp_bytes(200, 50, half), "fit")
        check("fit: black bars above and below", [pixel(f, x, y) for x, y in ((10, 27), (10, 28), (110, 57), (110, 58), (50, 40))],
              [(0, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 0), (255, 0, 0)])
        f = frame_of(bmp_bytes(200, 50, half), "fill")
        check("fill: the middle of it, no bars", [pixel(f, x, y) for x, y in ((0, 0), (58, 85), (62, 0), (118, 85))],
              [(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)])
        f = frame_of(png_bytes(2, 2, [bytes((255, 0, 0, 0, 255, 0)), bytes((0, 0, 255, 255, 255, 255))]), "fit")
        spots = ((15, 0), (16, 0), (101, 0), (16, 85), (101, 85), (102, 85))
        check("a tiny picture is enlarged", [pixel(f, x, y) for x, y in spots],
              [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)])
        big = png_bytes(595, 430, [bytes((9, 90, 200)) * 595] * 430, filters=(1, 2))
        f = frame_of(big)
        check("a large picture, sampled", set(pixel(f, x, y) for x in range(0, FW, 7) for y in range(0, FH, 5)), {(9, 90, 200)})
        check("file names in natural order", sorted(["b.png", "10.png", "A.bmp", "2.png", "a2.png", "a10.png"], key=natural),
              ["2.png", "10.png", "A.bmp", "a2.png", "a10.png", "b.png"])
        check("the folder as the typeface can show it", folder_label("C:" + chr(92) + "Users" + chr(92) + "me~1/My pics"),
              "C:/USERS/ME-1/MY PICS")
        check("a long folder is cut to two lines that fit",
              [len(x) == 2 and x[0].startswith("...") and all(smooth_width(ln, 7) <= R - L - 7 for ln in x)
               for x in (cut_px("C:/USERS/SOMEBODY/APPDATA/ROAMING/AZOTH/DATA/CAROUSEL/SLIDESHOW", R - L - 7, 7, 2),)], [True])
        # the page without a folder
        c = FakeClock()
        a = App(clock=c, persist=False)
        s = a.snapshot()
        check("no folder without persist: the empty state, the disk is not touched",
              (a.folder, s["state"], s["frame"], s["pos"], s["count"], s["hint"]), ("", "empty", None, 0, 0, True))
        for key in ("F9", "F10", "F11"):
            a.on_key(key); render(a.snapshot())
        check("pausing an empty show does no harm", (a.snapshot()["paused"], a.snapshot()["state"]), (True, "empty"))
        check("the interval is kept within bounds, an unknown fit is fill",
              [(x.interval, x.fit) for x in (App(persist=False, interval=0, fit="stretch"),
                                             App(persist=False, interval=99999, fit="fit"))],
              [(INTERVAL_MIN, "fill"), (INTERVAL_MAX, "fit")])
        # the page with a folder
        colours = {"2.png": (200, 0, 0), "10.png": (0, 200, 0), "a.bmp": (0, 0, 200), "b.png": (200, 200, 0),
                   "Z.PNG": (0, 200, 200)}
        def shown(snap):
            """The name of the picture on show, told from its colour."""
            return {v: k for k, v in colours.items()}.get(pixel(snap["frame"], 60, 40)) if snap["frame"] else None
        with tempfile.TemporaryDirectory() as tmp:
            stamp = [1700000000]
            def write(name, data):
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(data)
                stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
                os.utime(os.path.join(tmp, name), (stamp[0], stamp[0]))
            def settle(app):
                while app.work():
                    pass
                return app.snapshot()
            a = App(tmp, c, persist=False, interval=10)
            s = settle(a)
            check("an empty folder", (s["state"], s["count"], s["label"] != ""), ("empty", 0, True))
            render(s)
            for name, col in colours.items():
                write(name, bmp_bytes(4, 3, [[col] * 4] * 3) if name.endswith("bmp") else solid_png(col))
            write("broken.png", b"this is not a picture at all")
            write("cut.bmp", bmp_bytes(40, 30, [[(1, 2, 3)] * 40] * 30)[:500])
            write("photo.jpg", bytes((255, 216, 255, 224)) + bytes(100))
            write("notes.txt", b"hello")
            write("b2.png", png_bytes(5, 4, flat[:2]))            # a PNG that starts well and ends early
            os.mkdir(os.path.join(tmp, "folder.png"))
            check("the folder is looked at every few seconds, not more often", settle(a)["count"], 0)
            c.t += SCAN_S
            s = settle(a)
            check("the pictures in the order of their names; what is no picture is left out",
                  (a.names, s["count"], s["pos"], s["state"], shown(s)),
                  (["2.png", "10.png", "a.bmp", "b.png", "b2.png", "Z.PNG"], 6, 1, "show", "2.png"))
            check("files that failed the first look", sorted(a.bad), ["broken.png", "cut.bmp"])
            check("only the pictures around the one on show are read", sorted(a.cache), ["10.png", "2.png", "Z.PNG"])
            seen = []
            for _ in range(3):
                a.on_key("F10"); seen.append(shown(settle(a)))
            check("F10: the next picture", seen, ["10.png", "a.bmp", "b.png"])
            check("the damaged file was found on the way and dropped", (a.names, sorted(a.bad), a.snapshot()["skipped"]),
                  (["2.png", "10.png", "a.bmp", "b.png", "Z.PNG"], ["b2.png", "broken.png", "cut.bmp"], 3))
            a.on_key("F10"); a.on_key("F10")
            s = settle(a)
            check("F10 wraps round", (shown(s), s["pos"], s["count"], s["overlay"]), ("2.png", 1, 5, True))
            a.on_key("F9")
            check("F9: the one before, round the start", (shown(settle(a)), a.snapshot()["pos"]), ("Z.PNG", 5))
            c.t += OVERLAY_S + 0.1
            check("the number goes away after two seconds", a.snapshot()["overlay"], False)
            c.t += 7.8
            check("not before its ten seconds", shown(settle(a)), "Z.PNG")
            c.t += 0.2
            check("then the next one by itself", (shown(settle(a)), a.snapshot()["pos"]), ("2.png", 1))
            c.t += 10.5
            check("and the one after", shown(settle(a)), "10.png")
            a.on_key("F11"); c.t += 500
            s = settle(a)
            check("F11 pauses", (shown(s), s["paused"], s["overlay"]), ("10.png", True, False))
            a.on_key("F10")
            check("the keys still work while it is paused", shown(settle(a)), "a.bmp")
            a.on_key("F11"); c.t += 9.9
            check("F11 again: on it goes, with the full time", (shown(settle(a)), a.snapshot()["paused"]), ("a.bmp", False))
            c.t += 0.2
            check("to the next", shown(settle(a)), "b.png")
            check("few frames are kept", len(a.cache) <= KEEP, True)
            # the folder changes (paused, so that the picture on show only moves for that reason)
            a.on_key("F11")
            colours["a5.png"] = (90, 90, 90)
            write("a5.png", solid_png(colours["a5.png"]))
            os.remove(os.path.join(tmp, "2.png"))
            c.t += SCAN_S
            s = settle(a)
            check("a new file and a removed one: the picture on show stays", (a.names, shown(s), s["pos"], s["count"]),
                  (["10.png", "a.bmp", "a5.png", "b.png", "Z.PNG"], "b.png", 4, 5))
            colours["b.png"] = (10, 20, 30)
            write("b.png", solid_png(colours["b.png"], 7, 5))
            c.t += SCAN_S
            check("a changed file is read again", pixel(settle(a)["frame"], 5, 5), (10, 20, 30))
            write("b2.png", solid_png((1, 1, 1)))
            colours["b2.png"] = (1, 1, 1)
            c.t += SCAN_S; settle(a); a.on_key("F10")
            check("a repaired file joins in", (shown(settle(a)), a.snapshot()["count"], a.snapshot()["skipped"]), ("b2.png", 6, 2))
            os.remove(os.path.join(tmp, "b2.png"))
            c.t += SCAN_S
            s = settle(a)
            check("the picture on show is removed: the one that follows", (shown(s), s["pos"], s["count"]), ("Z.PNG", 5, 5))
            wide = App(tmp, c, persist=False, fit="fit")
            write("0.bmp", bmp_bytes(200, 50, half))
            f = settle(wide)["frame"]
            check("the fit setting reaches the reader", (pixel(f, 10, 5), pixel(f, 10, 40)), ((0, 0, 0), (255, 0, 0)))
            live = App(tmp, persist=False)                         # the real thing: a thread reads, snapshot() only looks
            live.start()
            end = time.time() + 20
            while live.snapshot()["state"] != "show" and time.time() < end:
                time.sleep(0.02)
            live.stop()
            check("the background thread reads the pictures", (live.snapshot()["state"], live.snapshot()["count"]), ("show", 6))
            for name in os.listdir(tmp):
                if os.path.isfile(os.path.join(tmp, name)):
                    os.remove(os.path.join(tmp, name))
            c.t += SCAN_S
            s = settle(a)
            check("all pictures gone", (s["state"], s["frame"], s["count"], s["pos"]), ("empty", None, 0, 0))
            render(s)
        c.t += SCAN_S
        check("the folder itself gone", settle(a)["state"], "empty")
        # sample pictures and drawing
        shots = previews()
        check("three sample screens: two pictures and the empty state", [(sn["state"], sn["pos"], sn["count"], sn["paused"])
                                                                         for _, sn in shots],
              [("show", 1, 12, False), ("show", 2, 12, True), ("empty", 0, 0, False)])
        white = bytes((255,)) * (FW * FH * 3)
        extra = [dict(shots[1][1], frame=white, hint=True), dict(shots[2][1], state="wait", label=""),
                 dict(shots[2][1], skipped=3), dict(shots[2][1], hint=True, paused=True, label="X" * 90)]
        for _, sn in shots + [("", x) for x in extra]:
            cv = render(sn)
            for y in range(H):
                row = cv.px[y * W * 3:(y + 1) * W * 3]
                if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                    check("inside the safe area", False, True)
                    break
        print("slideshow sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_fishtank():
    APP = "fishtank"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    MAX_FISH, FEED_S = 6, 12
    # where fish may be: inside the glass, below the title line (y 0..10) and above the gravel
    XMIN, XMAX, YMIN, YMAX = X0 + 2, X1 - 1, 12, 76

    # fish facing right: B body, b belly, T tail and fins, S stripe, e eye
    SHAPES = (
        ("....BBBB...", "T..BBBBBB..", "TT.BBBBBeB.", "TTTBBBBBBBB", "TT.bbbbbbb.", "T..bbbbbb..", "....bbbb..."),
        ("T...BBBBBB..", "TT.BBBBBBeB.", "TTTSSSSSSSSB", "TT.bbbbbbbb.", "T...bbbbbb.."),
        ("....T....", "...TT....", "..TBB....", "T.BBBB...", "TTBBBBeB.", "TTBSBSBBB", "TTBBBBBB.", "T.bbbb...", "..Tbb....",
         "...TT....", "....T...."),
        ("...BBB..", "T.BBBBB.", "TTBBBeBB", "TTBBBBBB", "TTbbbbbB", "T.bbbbb.", "...bbb.."),
    )
    # colours: body, belly, tail, stripe
    COATS = ((SYS_ORANGE, (255, 206, 120), SYS_RED, LABEL),
             (SYS_BLUE, SYS_CYAN, (8, 84, 200), SYS_YELLOW),
             (SYS_YELLOW, (255, 238, 160), GRAY2, GRAY3),
             (SYS_PINK, (255, 150, 170), (196, 36, 80), LABEL),
             (SYS_GREEN, (170, 240, 186), (24, 140, 70), LABEL),
             (SYS_PURPLE, (226, 184, 250), SYS_INDIGO, SYS_ORANGE))

    def mix(*values):
        """A small hash of whole numbers, the same on every PC: it stands in for a random source."""
        x = 2166136261
        for v in values:
            x = ((x ^ (v & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
            x ^= x >> 15
        return (x * 2246822519 & 0xFFFFFFFF) >> 7

    def bounce(v, span):
        """v folded into 0..span, there and back: (position, direction)."""
        v %= 2 * span
        return (v, 1) if v < span else (2 * span - v, -1)

    def food_spot(seed, feed_t):
        """Where the pellets of a feeding fall in: the x of the middle of the group."""
        return 46 + mix(seed, feed_t, 9) % 68

    def pellets_at(t, seed, feed_t):
        """The pellets still sinking at second t: they drop in one after another and are eaten after a few seconds."""
        if feed_t is None or not 0 <= t - feed_t < FEED_S:
            return []
        out, fx = [], food_spot(seed, feed_t)
        for j, (dx, delay) in enumerate(((-9, 0), (-3, 1), (2, 0), (7, 2), (11, 1))):
            age = t - feed_t - delay
            if 0 <= age <= 4 + j % 3:
                out.append((fx + dx, 11 + 4 * age))
        return out

    def fish_at(i, t, seed, feed_t=None):
        """Fish number i at whole second t: (x, y, direction, shape, coat), x and y being the top left corner.
    Its normal path is a pure function of the time; during a feeding it is pulled towards the pellets and let go again."""
        kind = (i + mix(seed, 3)) % len(SHAPES)
        w, h = len(SHAPES[kind][0]), len(SHAPES[kind])
        span = XMAX - w - XMIN
        speed = 2 + mix(seed, i, 1) % 3 + (1 if kind == 1 else 0)
        x, d = bounce(mix(seed, i, 2) % (2 * span) + t * speed, span)
        x += XMIN
        lanes = YMAX - YMIN - 14
        lane = YMIN + ((i * 5 + mix(seed, 4)) % MAX_FISH) * lanes // (MAX_FISH - 1)
        amp = 3 + mix(seed, i, 5) % 4
        y = lane + bounce(t + mix(seed, i, 6) % 64, amp * 2)[0] // 2
        if feed_t is not None and 0 <= t - feed_t < FEED_S:
            dt = t - feed_t
            k = min(dt, 3, FEED_S - dt) / 3.0                      # pulled in for 3 s, held, let go over the last 3 s
            fx = food_spot(seed, feed_t)
            tx = fx + (i * 13) % 31 - 15 - w // 2
            ty = 14 + 3 * min(dt, 6) + (i * 7) % 13 - 6
            x, y = int(round(x + (tx - x) * k)), int(round(y + (ty - y) * k))
            if dt < FEED_S - 3 and abs(fx - x - w // 2) > 2:
                d = 1 if fx > x + w // 2 else -1                   # looking at the food
        return max(XMIN, min(XMAX - w, x)), max(YMIN, min(YMAX - h, y)), d, kind, i % len(COATS)

    class App:
        def __init__(self, clock=time.time, seed=None, persist=True):
            self.clock, self.persist = clock, persist
            d = {"fish": 3, "light": True, "seed": 0}
            self.s = load_settings(d) if persist else d
            self.s["fish"] = max(1, min(MAX_FISH, self.s["fish"]))
            if seed is None:                                       # every tank gets its own number once, and keeps it
                if self.s["seed"] <= 0:
                    self.s["seed"] = int(clock()) % 99991 + 1
                    self._save()
                seed = self.s["seed"]
            self.seed, self.feed_at = seed, None
            self.hint_until = int(clock()) + 8
        def start(self): pass
        def stop(self): pass
        def _save(self):
            if self.persist:
                save_settings(self.s)
        def on_key(self, key):
            t = int(self.clock())
            if key == "F9":
                if self.feed_at is None or t - self.feed_at >= FEED_S:
                    self.feed_at = t                               # one feeding at a time
            elif key == "F10":
                self.s["fish"] = self.s["fish"] % MAX_FISH + 1
            elif key == "F11":
                self.s["light"] = not self.s["light"]
            self.hint_until = t + 5
            if key in ("F10", "F11"):
                self._save()
        def snapshot(self):
            t = int(self.clock())                                  # everything follows the whole second: one picture a second
            if self.feed_at is not None and not 0 <= t - self.feed_at < FEED_S:
                self.feed_at = None
            return dict(t=t, fish=[fish_at(i, t, self.seed, self.feed_at) for i in range(self.s["fish"])],
                        pellets=pellets_at(t, self.seed, self.feed_at), feeding=self.feed_at is not None,
                        light=self.s["light"], hint=t < self.hint_until)

    # ---- the picture: a round-cornered tank under the title line; the fish stay pixel sprites, the rest is soft shapes
    TANK_Y, TANK_R = 11, 6
    SAND = ((150, 124, 88), (120, 98, 68), (176, 150, 108), (96, 80, 58))
    GRAVEL = [(x, y, mix(x, y) % 4) for x in range(X0, X1 + 1) for y in range(77, H) if y > 77 or mix(x // 2, 5) % 3]
    WEED = ((28, 5, 44), (33, 0, 56), (38, 3, 34), (125, 2, 40), (130, 5, 26))        # x, phase, height of each strand
    FERN = ("....g....", "g...g...g", ".g..G..g.", ".g.gGg.g.", "..ggGgg..", "g..gGg..g", ".g.gGg.g.", ".ggGGGgg.", "..gGGGg..",
            "...gGg...")
    CORAL = ("r...r..r.", "r.r.r.r..", ".rRr.rR.r", ".rRRrRRr.", "..rRRRr..", "...rRr...")
    PLANT_INK = {"g": (26, 132, 62), "G": SYS_GREEN, "r": (190, 40, 78), "R": SYS_PINK}
    BUBBLE = (190, 228, 255)

    def night(c):
        return (c[0] * 3 // 10, c[1] * 7 // 20, c[2] // 2)

    def round_off(cv, x, y, w, h, r):
        """Blacken what lies outside the round corners of a box, so that whatever was drawn in it gets them."""
        for cy, ys in ((y + r, range(y, y + r)), (y + h - r, range(y + h - r, y + h))):
            for cx, xs in ((x + r, range(x, x + r)), (x + w - r, range(x + w - r, x + w))):
                for yy in ys:
                    for xx in xs:
                        cv.blend(xx, yy, BLACK, min(1.0, ((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2) ** 0.5 - r + 0.5))

    def render(s):
        cv = Canvas()
        t, lit = s["t"], s["light"]
        tone = (lambda c: c) if lit else night
        if s["hint"]: right, ink = "F9 FEED", LABEL2
        elif s["feeding"]: right, ink = "FEEDING", SYS_ORANGE
        else: right, ink = "%d FISH" % len(s["fish"]), LABEL2
        header(cv, "FISH TANK", SYS_CYAN if lit else SYS_INDIGO, right, ink)
        top, deep = ((10, 64, 118), (2, 16, 46)) if lit else ((3, 14, 34), (0, 3, 10))
        for y in range(TANK_Y, 77):                                # water, darker towards the bottom
            f = (y - TANK_Y) / (76.0 - TANK_Y)
            cv.rect(X0, y, X1 - X0 + 1, 1, tuple(int(top[i] + (deep[i] - top[i]) * f) for i in range(3)))
        ink = {k: tone(v) for k, v in PLANT_INK.items()}
        cv.dot(93.0, 73.0, 7.5, tone(GRAY3)); cv.dot(104.0, 71.0, 9.5, tone(GRAY2)); cv.dot(99.0, 68.0, 3.0, tone(GRAY1), 0.5)
        for n, (x, phase, height) in enumerate(WEED):              # seaweed swaying slowly
            pts = [(x + 1 + (0, 1.2, 1.2, 0, -1.2, -1.2)[(k // 4 + phase + t // 2) % 6] * (k > 3), 78.0 - k)
                   for k in range(0, height + 1, 4)]
            cv.polyline(pts, 2.2, ink["G" if n % 2 else "g"])
        cv.sprite(FERN, 58, 58, ink, 2)
        cv.sprite(CORAL, 104, 66, ink, 2)
        for k in range(5):                                         # bubbles rise from behind the rock, growing on the way
            rise = (t * 5 + k * 14) % 70
            bx, by = 80.5 + (0, 1, 0, -1)[(t + k) % 4], 74.5 - rise
            if by > TANK_Y + 3:
                if rise > 24:
                    cv.ring(bx, by, 1.6, 1.0, tone(BUBBLE), 1.0, -90.0, 0.9)
                else:
                    cv.dot(bx, by, 1.0, tone(BUBBLE), 0.9)
        for x, y, d, kind, coat in s["fish"]:
            body, belly, tail, stripe = COATS[coat]
            fink = {"B": tone(body), "b": tone(belly), "T": tone(tail), "S": tone(stripe), "e": (10, 10, 20)}
            rows = SHAPES[kind]
            cv.sprite(rows if d > 0 else [r[::-1] for r in rows], x, y, fink)
        for x, y in s["pellets"]:
            cv.dot(x + 1.0, y + 1.0, 1.3, tone(SYS_ORANGE))
        for x, y, c in GRAVEL:
            cv.pset(x, y, tone(SAND[c]))
        round_off(cv, X0, TANK_Y, X1 - X0 + 1, H - TANK_Y, TANK_R)
        if s["hint"]:                                              # the other keys on a dark capsule over the gravel
            cv.rrect(X0 + 5, 74, X1 - X0 - 9, 11, 5.5, BLACK, 0.88)
            footer(cv, "F10 +1 FISH  F11 %s" % ("NIGHT" if lit else "LIGHT"), LABEL)
        return cv

    class FakeClock:
        def __init__(self, t=1796221920.0): self.t = t
        def __call__(self): return self.t

    def previews():
        c = FakeClock(); a = App(c, seed=7, persist=False)
        a.s["fish"] = 4; c.t += 60
        one = a.snapshot()
        c = FakeClock(); a = App(c, seed=21, persist=False)
        a.s["fish"] = 6; c.t += 100
        a.on_key("F9"); c.t += 4
        two = a.snapshot()
        c = FakeClock(); a = App(c, seed=5, persist=False)
        a.s.update(fish=3, light=False); c.t += 200
        three = a.snapshot()
        return [("1_tank.png", one), ("2_feeding.png", two), ("3_night.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        def size(kind):
            return len(SHAPES[kind][0]), len(SHAPES[kind])
        def inside(f):
            w, h = size(f[3])
            return XMIN <= f[0] and f[0] + w <= XMAX and YMIN <= f[1] and f[1] + h <= YMAX
        check("sprites are rectangles", [k for k, rows in enumerate(SHAPES) if len({len(r) for r in rows}) != 1], [])
        check("the fish zone is clear of the lid text and of the gravel", (YMIN > 8, YMAX <= 77, XMIN > X0, XMAX <= X1),
              (True, True, True, True))
        out = [(seed, i, t) for seed in (1, 7, 99990) for i in range(MAX_FISH) for t in range(1796000000, 1796000000 + 3000)
               if not inside(fish_at(i, t, seed))]
        check("fish stay inside the tank for a long run", out[:3], [])
        out = []
        for seed in (3, 8):
            for feed in range(5000, 9000, 37):
                for t in range(feed, feed + FEED_S + 2):
                    out += [(seed, i, t) for i in range(MAX_FISH) if not inside(fish_at(i, t, seed, feed))]
                    out += [(seed, t, p) for p in pellets_at(t, seed, feed) if not (XMIN <= p[0] < XMAX - 1 and 9 < p[1] < YMAX)]
        check("also while they are fed, and so do the pellets", out[:3], [])
        f = [fish_at(0, t, 7) for t in range(1000, 1200)]
        steps = {abs(b[0] - a[0]) for a, b in zip(f, f[1:]) if a[2] == b[2]}
        check("a step each second, always the same size", (len(steps), 2 <= min(steps) <= 5), (1, True))
        turns = [(a[0], b[0]) for a, b in zip(f, f[1:]) if a[2] != b[2]]
        w = size(f[0][3])[0]
        check("it turns at the glass", (len(turns) >= 2, all(min(a, b) <= XMIN + 5 or max(a, b) >= XMAX - w - 5 for a, b in turns)),
              (True, True))
        check("it reaches both ends", (min(p[0] for p in f) <= XMIN + 4, max(p[0] for p in f) >= XMAX - w - 4), (True, True))
        check("all six swim at their own height", len({fish_at(i, 0, 7)[1] // 9 for i in range(MAX_FISH)}) >= 5, True)
        check("the same time and tank give the same fish", [fish_at(i, 123456, 42) for i in range(6)],
              [fish_at(i, 123456, 42) for i in range(6)])
        check("another tank is different",
              [fish_at(i, 123456, 42) for i in range(6)] != [fish_at(i, 123456, 43) for i in range(6)], True)
        check("the hash is the same everywhere", (mix(1), mix(7, 3), mix(42, 5, 1)), (7410499, 3332208, 25590474))
        c = FakeClock(); a = App(c, seed=7, persist=False)
        b = App(FakeClock(), seed=7, persist=False)
        first = a.snapshot()
        check("two apps, same clock and tank: the same picture", first, b.snapshot())
        check("starts with three fish, the light on and the key hint", (len(first["fish"]), first["light"], first["hint"]),
              (3, True, True))
        changes, last = 0, first
        for _ in range(300):                                       # 30 seconds in steps of a tenth, with a feeding in between
            c.t += 0.1
            if _ == 95:
                a.on_key("F9"); last = a.snapshot()
            s = a.snapshot()
            changes += s != last
            last = s
        check("the picture changes at most once a second", changes <= 30, True)
        c.t = float(int(c.t)) + 0.05
        s0 = a.snapshot(); c.t += 0.9
        check("and never within a second", a.snapshot(), s0)
        c.t = 5000.0
        a.on_key("F9")
        s = a.snapshot()
        check("feeding starts", (s["feeding"], len(s["pellets"]) > 0, s["hint"]), (True, True, True))
        fx = food_spot(7, 5000)
        def spread(snap):
            return max(abs(f[0] + size(f[3])[0] // 2 - fx) for f in snap["fish"])
        a.s["fish"] = 6
        far = spread(dict(fish=[fish_at(i, 5004, 7) for i in range(6)]))
        c.t = 5004.0
        near = a.snapshot()
        check("the fish gather at the pellets", (spread(near) <= 16, far > 30), (True, True))
        check("and look at them", [f for f in near["fish"] if abs(fx - f[0] - size(f[3])[0] // 2) > 2
                                    and (f[2] > 0) != (fx > f[0] + size(f[3])[0] // 2)], [])
        a.on_key("F9")
        check("a second helping has to wait", a.feed_at, 5000)
        c.t = 5000.0 + FEED_S - 1
        check("still feeding", a.snapshot()["feeding"], True)
        c.t += 1
        s = a.snapshot()
        check("feeding ends", (s["feeding"], s["pellets"], a.feed_at), (False, [], None))
        check("and everyone is back on course", s["fish"], [fish_at(i, int(c.t), 7) for i in range(6)])
        jumps = [abs(fish_at(i, t + 1, 7, 5000)[0] - fish_at(i, t, 7, 5000)[0]) for i in range(6) for t in range(4990, 5020)]
        check("no fish leaps across the tank", max(jumps) <= 45, True)
        a.on_key("F9")
        check("then they can be fed again", a.feed_at, int(c.t))
        counts = []
        for _ in range(MAX_FISH + 1):
            a.on_key("F10"); counts.append(len(a.snapshot()["fish"]))
        check("F10 adds a fish and wraps from six to one", counts, [1, 2, 3, 4, 5, 6, 1])
        a.on_key("F11")
        check("F11 night", a.snapshot()["light"], False)
        a.on_key("F11")
        check("F11 light", a.snapshot()["light"], True)
        c.t += 6
        check("the hint goes away", a.snapshot()["hint"], False)
        check("a tank without a number takes one from the clock", App(FakeClock(1234.0), persist=False).seed, 1235)
        for _, sn in previews() + [("", first), ("", near), ("", dict(near, light=False, hint=True)), ("", a.snapshot())]:
            cv = render(sn)
            for y in range(H):
                row = cv.px[y * W * 3:(y + 1) * W * 3]
                if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                    check("inside the safe area", False, True)
                    break
        print("fishtank sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_plant():
    APP = "plant"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    WILT_DAYS, LOSE_DAYS = 2, 5    # dry days until it wilts; dry days that cost one stage (again every five days)
    CONFIRM_S, RAIN_S, NOTE_S = 5, 3, 3
    TOP = 7                        # the last stage

    # name, stem height, leaves as (row on the stem, side -1 left / 1 right, size 0-2), what grows at the tip,
    # side branches as (row, side); rows and sizes are in 2 x 2 pixel units
    STAGES = (
        ("SEED", 0, (), "seed", ()),
        ("SPROUT", 2, (), "sprout", ()),
        ("SEEDLING", 5, ((2, -1, 0), (3, 1, 0)), "pair", ()),
        ("YOUNG", 9, ((2, 1, 0), (4, -1, 1), (6, 1, 1)), "pair", ()),
        ("LEAFY", 13, ((2, -1, 1), (4, 1, 2), (7, -1, 2), (10, 1, 1)), "pair", ()),
        ("BUDDING", 17, ((2, 1, 1), (4, -1, 2), (7, 1, 2), (10, -1, 1), (13, 1, 1)), "bud", ()),
        ("BLOOMING", 20, ((2, -1, 1), (4, 1, 2), (7, -1, 2), (10, 1, 2), (13, -1, 1), (16, 1, 0)), "flower", ()),
        ("FLOWERING", 23, ((2, 1, 1), (4, -1, 2), (7, 1, 2), (10, -1, 2), (19, 1, 0)), "flower", ((12, 1), (15, -1))),
    )
    POTS = (("CLAY", (255, 190, 110), SYS_ORANGE, (176, 96, 0)), ("BLUE", SYS_CYAN, SYS_BLUE, (4, 76, 170)),
            ("CREAM", (250, 240, 214), (216, 200, 164), (160, 144, 112)), ("SUN", (255, 236, 130), SYS_YELLOW, (176, 140, 0)),
            ("PLUM", (224, 160, 250), SYS_PURPLE, (120, 46, 160)), ("MINT", (190, 246, 240), SYS_MINT, (40, 150, 146)))

    def clean(d, today):
        """Saved values -> a state that makes sense on the day `today` (an ordinal): ranges checked, no dates in the future.
    A plant that was never planted (planted 0) becomes a fresh seed, last watered the day before."""
        stage, pot = max(0, min(TOP, d["stage"])), d["pot"] % len(POTS)
        planted = d["planted"]
        if not 0 < planted <= today:
            return dict(stage=0 if planted <= 0 else stage, pot=pot, planted=today, watered=today - 1, seen=today)
        watered = max(planted - 1, min(today, d["watered"]))
        return dict(stage=stage, pot=pot, planted=planted, watered=watered, seen=max(watered, min(today, d["seen"])))

    class App:
        def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
            self.today, self.clock, self.persist = today, clock, persist
            d = {"stage": 0, "planted": 0, "watered": 0, "seen": 0, "pot": 0}
            self.s = clean(load_settings(d) if persist else d, today().toordinal())
            self.confirm_until = self.rain_until = self.note_until = 0.0
            self.hint_until = clock() + 8
            self._catch_up()
        def start(self): pass
        def stop(self): pass
        def _save(self):
            if self.persist:
                save_settings(self.s)
        def _catch_up(self):
            """Apply the days that passed since the plant was last looked at: one stage lost for every five dry days."""
            s, t = self.s, self.today().toordinal()
            if t > s["seen"]:
                lost = (t - s["watered"]) // LOSE_DAYS - (s["seen"] - s["watered"]) // LOSE_DAYS
                s["stage"] = max(0, s["stage"] - lost)
                s["seen"] = t
                self._save()
            elif t < s["seen"]:                                    # the PC's date was set back
                self.s = clean(s, t)
                self._save()
            return t
        def on_key(self, key):
            now, t, s = self.clock(), self._catch_up(), self.s
            if key == "F9":
                if s["watered"] == t:
                    self.note_until = now + NOTE_S                 # only the first watering of a day counts
                else:
                    if t - s["watered"] < WILT_DAYS and s["stage"] < TOP:
                        s["stage"] += 1                            # a wilted plant only recovers today
                    s["watered"] = t
                    self.rain_until = now + RAIN_S
            elif key == "F10":
                if now < self.confirm_until:
                    self.s = dict(stage=0, pot=s["pot"], planted=t, watered=t - 1, seen=t)
                    self.confirm_until = 0.0
                else:
                    self.confirm_until = now + CONFIRM_S
            elif key == "F11":
                s["pot"] = (s["pot"] + 1) % len(POTS)
            if key != "F10":
                self.confirm_until = 0.0
            self.hint_until = now + 5
            self._save()
        def snapshot(self):
            now, t, s = self.clock(), self._catch_up(), self.s
            dry = t - s["watered"]
            wilt = dry >= WILT_DAYS and s["stage"] > 0
            if now < self.confirm_until:
                status, tone = ("NEW SEED?", "F10 = YES"), "ask"
            elif now < self.note_until:
                status, tone = ("ENOUGH", "FOR TODAY"), "ok"
            elif dry <= 0:
                status, tone = ("WATERED", "TODAY"), "ok"
            else:
                days = "%d DAYS DRY" % dry if dry < 10 else "DRY %dD" % dry
                status, tone = (("WILTING" if wilt else "THIRSTY"), days if dry >= WILT_DAYS else ""), ("bad" if wilt else "warn")
            rain = 1 + int(self.rain_until - now) % 2 if now < self.rain_until else 0
            return dict(stage=s["stage"], day=max(1, t - s["planted"] + 1), wilt=wilt, wet=dry <= 0, drops=max(0, LOSE_DAYS - dry),
                        status=status, tone=tone, pot=s["pot"], rain=rain, confirm=now < self.confirm_until,
                        hint=now < self.hint_until)

    # ---- the picture. Everything of the plant is drawn in 2 x 2 pixel units from the middle of the soil upwards.
    PX, SOIL_Y, TX = 48, 66, 79    # the stem's x, the top of the soil, the left edge of the text column
    INK = {"g": (26, 132, 62), "G": SYS_GREEN, "s": (36, 150, 70), "p": SYS_PINK, "P": (255, 140, 165),
           "y": SYS_YELLOW, "e": (196, 160, 104)}
    DRY = {"g": (120, 112, 44), "G": (196, 182, 84), "s": (112, 118, 54), "p": (150, 76, 96), "P": (204, 140, 146),
           "y": (180, 150, 70), "e": (196, 160, 104)}
    # leaves pointing right, in three sizes (the left ones are mirrored; a wilted plant hangs them upside down)
    LEAF = (("..ggg", ".gGGg", "gggg."), ("...gggg", "..gGGGg", ".gGGGg.", "gggg..."),
            (".....gggg", "...ggGGGg", "..gGGGGg.", ".gGGGgg..", "gggg....."))
    PAIR = ("gg...gg", "gGg.gGg", ".gGgGg.", "..ggg..")
    SPROUT = ("gg.gg", ".ggg.")
    BUD = (".p.", "pPp", "pPp", "ggg")
    FLOWER = (".pp.pp.", "pPPpPPp", "pPPyPPp", ".pyyyp.", "pPPyPPp", "pPPpPPp", ".pp.pp.")
    BLOSSOM = (".p.p.", "pPyPp", ".yyy.", "pPyPp", ".p.p.")
    FLOWER_DRY = ("..ggg..", ".pPPPp.", "pPPyPPp", "pP.p.Pp", "p.....p")       # hanging head down
    BLOSSOM_DRY = (".g.", "pPp", "pyp", "p.p")
    HOOK = ((1, 1), (1, 0), (1, -1))                               # how the top of a wilted stem bends over
    DROP = ("...#...", "...#...", "..###..", "..###..", ".#####.", "#######", "#######", ".#####.")
    RAIN = (((-13, 14), (-6, 30), (2, 8), (9, 24), (15, 40), (-18, 46), (5, 52), (-2, 44)),
            ((-10, 24), (-3, 12), (6, 36), (12, 12), (17, 28), (-15, 34), (0, 58), (-8, 50)))

    def mirror(rows):
        return tuple(r[::-1] for r in rows)

    def hook_len(height):
        return min(len(HOOK), height // 3)

    def stem_path(height, wilt):
        """The stem as (x, row) steps from the soil up. The top of a wilted stem bends over to the right."""
        k = hook_len(height) if wilt else 0
        pts = [(1 if 7 <= r < 15 else 0, r) for r in range(1, height - k + 1)]
        x, y = pts[-1] if pts else (0, 0)
        for dx, dy in HOOK[len(HOOK) - k:]:
            x, y = x + dx, y + dy
            pts.append((x, y))
        return pts

    def draw_plant(cv, stage, wilt, ink):
        name, height, leaves, tip, branches = STAGES[stage]
        def at(rows, bx, row_top):                                 # a sprite with its left edge at bx and its top at row_top
            cv.sprite(rows, PX + bx * 2, SOIL_Y - row_top * 2, ink, 2)
        if tip == "seed":
            cv.sprite((".ee.", "eeee"), PX - 3, SOIL_Y - 3, ink, 2)
            return
        pts = stem_path(height, wilt)
        straight = height - (hook_len(height) if wilt else 0)
        for x, row in pts:
            at(("s",), x, row)
        for row, side, size in leaves:
            if row > straight:
                continue                                           # no leaves on the bent part
            x, y = pts[row - 1]
            leaf = LEAF[size] if side > 0 else mirror(LEAF[size])
            bx = x + 1 if side > 0 else x - len(leaf[0])
            if wilt:
                at(leaf[::-1], bx, y)                              # hanging down from where it is attached
            else:
                at(leaf, bx, y + len(leaf) - 1)
        for row, side in branches:
            x, y = pts[row - 1]
            if wilt:
                at(("s",), x + side, y); at(("s",), x + side * 2, y - 1)
                at(BLOSSOM_DRY, x + side * 2 - 1, y - 2)
            else:
                for k in (1, 2, 3):
                    at(("s",), x + side * k, y + k)
                at(BLOSSOM, x + side * 4 - 2, y + 7)
        x, y = pts[-1]
        if tip == "sprout":
            at(SPROUT[::-1] if wilt else SPROUT, x - 2, y + 2)
        elif tip == "pair":
            at(PAIR[::-1] if wilt else PAIR, x - 3, y if wilt else y + 4)
        elif tip == "bud":
            at(BUD[::-1] if wilt else BUD, x - 1, y - 1 if wilt else y + 4)
        elif tip == "flower":
            at(FLOWER_DRY if wilt else FLOWER, x - 3, y - 1 if wilt else y + 7)
            if wilt:
                cv.dot(PX + 22.0, SOIL_Y + 19.0, 1.8, ink["P"])      # a petal has dropped beside the pot

    ACCENT, WILTED = SYS_GREEN, (170, 160, 70)
    TONES = {"ok": SYS_CYAN, "warn": SYS_ORANGE, "bad": SYS_RED, "ask": SYS_ORANGE}

    def pot(cv, light, mid, dark, wet):
        """The pot in soft shapes: soil, a round rim, a body that narrows towards the foot, and a saucer."""
        cv.rrect(PX - 10, SOIL_Y, 22, 4, 1.5, (58, 38, 26) if wet else (112, 82, 52))   # darker when watered today
        for i in range(13):                                        # the body, each row a little narrower
            inset = 2.0 + i * 0.36
            x0, x1, y = PX - 14 + inset, PX + 16 - inset, SOIL_Y + 6 + i
            c = dark if i == 0 else mid                            # the rim's shadow
            cv.rect(int(x0) + 1, y, int(x1) - int(x0) - 1, 1, c)
            cv.blend(int(x0), y, c, 1 - x0 % 1); cv.blend(int(x1), y, c, x1 % 1)
            if i > 1:
                cv.blend(int(x0) + 3, y, light, 0.8); cv.rect(int(x1) - 4, y, 3, 1, dark)   # a highlight and a shaded side
        cv.rrect(PX - 14, SOIL_Y + 2, 30, 5, 2.5, light)
        cv.rrect(PX - 13, SOIL_Y + 18, 28, 3, 1.5, dark)

    def render(s):
        cv = Canvas()
        name, light, mid, dark = POTS[s["pot"]]
        pot(cv, light, mid, dark, s["wet"])
        draw_plant(cv, s["stage"], s["wilt"], DRY if s["wilt"] else INK)
        if s["rain"]:
            for dx, y in RAIN[s["rain"] - 1]:
                cv.polyline([(PX + dx + 1.0, y + 0.5), (PX + dx + 1.0, y + 3.5)], 2.0, SYS_CYAN)
        # the text column
        live = WILTED if s["wilt"] else ACCENT
        num = str(min(s["day"], 99999))
        size = fit_size(num, R - TX - 20, (16, 12, 9), 0.16)
        draw_smooth(cv, "DAY", TX, 2 + 16 - 7, 7, LABEL2, 0.15)
        rsmooth(cv, num, R, 2 + 16 - size, size, LABEL, 0.16)
        stage = STAGES[s["stage"]][0]
        draw_smooth(cv, stage, TX, 22, fit_size(stage, R - TX + 1, (8, 7), 0.17), live, 0.17)
        bar(cv, TX, 33, R - TX + 1, 4, (s["stage"] + 1) / (TOP + 1.0), live)       # how far it has grown
        tone = TONES[s["tone"]]
        for i, text in enumerate(s["status"]):
            ink = tone if i == 0 or s["tone"] in ("ok", "ask") else LABEL2
            draw_smooth(cv, text, TX, 40 + i * 9, fit_size(text, R - TX + 1, (8, 7) if i == 0 else (7,)), ink, 0.15)
        if s["hint"]:
            for i, line in enumerate(("F9 WATER", "F10 NEW", "F11 POT")):
                draw_smooth(cv, line, TX, 59 + i * 9, 7, GRAY1, 0.15)
        else:                                                      # how much water is left: one drop goes each dry day
            for i in range(LOSE_DAYS):
                x, c = TX + 4.0 + i * 11.5, SYS_BLUE if i < s["drops"] else GRAY5
                cv.polyline([(x, 66.0), (x, 70.0)], 1.6, c)
                cv.dot(x, 72.5, 3.4, c)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    class FakeDate:
        def __init__(self, y=2026, m=12, d=2): self.d = datetime.date(y, m, d)
        def __call__(self): return self.d
        def step(self, days=1): self.d += datetime.timedelta(days=days)

    def grown(days, pot=0, skip=0):
        """An app whose plant was watered on `days` days in a row and then left alone for `skip` days."""
        day, c = FakeDate(), FakeClock()
        a = App(day, c, persist=False)
        a.s["pot"] = pot
        for i in range(days):
            a.on_key("F9")
            if i < days - 1:
                day.step()
        day.step(skip); c.t += 60
        return a, day, c

    def previews():
        one = grown(8, 0)[0].snapshot()
        a, day, c = grown(4, 1, skip=1)
        a.on_key("F9")                                             # just watered: drops are falling, the keys are shown
        two = a.snapshot()
        three = grown(6, 3, skip=3)[0].snapshot()
        return [("1_flowering.png", one), ("2_watered.png", two), ("3_wilting.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        day, c = FakeDate(), FakeClock()
        a = App(day, c, persist=False)
        s = a.snapshot()
        check("a new seed", (s["stage"], s["day"], s["status"], s["wilt"], s["hint"], s["drops"]),
              (0, 1, ("THIRSTY", ""), False, True, 4))
        a.on_key("F9")
        s = a.snapshot()
        check("watered: one stage", (s["stage"], s["status"], s["wet"], s["rain"] > 0, s["drops"]),
              (1, ("WATERED", "TODAY"), True, True, 5))
        a.on_key("F9")
        check("twice in a day counts once", (a.snapshot()["stage"], a.snapshot()["status"]), (1, ("ENOUGH", "FOR TODAY")))
        c.t += 4
        check("the note and the drops go away", (a.snapshot()["status"], a.snapshot()["rain"]), (("WATERED", "TODAY"), 0))
        for want in range(2, TOP + 1):
            day.step(); a.on_key("F9")
            check("day %d: stage %d" % (want, want), (a.snapshot()["stage"], a.snapshot()["day"]), (want, want))
        check("in full flower after eight days", (STAGES[a.s["stage"]][0], a.snapshot()["day"]), ("FLOWERING", 7))
        day.step(); a.on_key("F9"); day.step(); a.on_key("F9")
        check("the last stage stays", (a.snapshot()["stage"], a.snapshot()["day"]), (TOP, 9))
        day.step()
        s = a.snapshot()
        check("one day without water: thirsty", (s["status"], s["wilt"], s["stage"], s["drops"]), (("THIRSTY", ""), False, TOP, 4))
        day.step()
        s = a.snapshot()
        check("two days: wilting", (s["status"], s["wilt"], s["stage"]), (("WILTING", "2 DAYS DRY"), True, TOP))
        day.step(2)
        check("four days: still the same stage", (a.snapshot()["stage"], a.snapshot()["drops"]), (TOP, 1))
        day.step()
        s = a.snapshot()
        check("five days: back one stage", (s["stage"], s["status"], s["drops"]), (TOP - 1, ("WILTING", "5 DAYS DRY"), 0))
        check("looking again the same day changes nothing", a.snapshot()["stage"], TOP - 1)
        a.on_key("F9")
        s = a.snapshot()
        check("watering a wilted plant revives it without growth", (s["stage"], s["wilt"], s["status"]),
              (TOP - 1, False, ("WATERED", "TODAY")))
        day.step(); a.on_key("F9")
        check("and the next day it grows again", a.snapshot()["stage"], TOP)
        day.step(12)
        s = a.snapshot()
        check("twelve days away, applied at once: two stages", (s["stage"], s["status"]), (TOP - 2, ("WILTING", "DRY 12D")))
        b, bday, _ = grown(8)
        for _ in range(12):
            bday.step(); b.snapshot()
        check("the same as looking every day", b.snapshot()["stage"], TOP - 2)
        day.step(100)
        check("a long absence ends at the seed, never below", (a.snapshot()["stage"], a.snapshot()["wilt"]), (0, False))
        check("a dry seed is only thirsty", a.snapshot()["status"][0], "THIRSTY")
        a.on_key("F9")
        check("after so long the first watering only wets the soil", a.snapshot()["stage"], 0)
        day.step(); a.on_key("F9")
        check("then it grows", a.snapshot()["stage"], 1)
        # starting over
        a, day, c = grown(4)
        a.on_key("F10")
        s = a.snapshot()
        check("F10 asks first", (s["confirm"], s["status"], s["stage"]), (True, ("NEW SEED?", "F10 = YES"), 4))
        c.t += CONFIRM_S + 0.5
        check("the question times out", (a.snapshot()["confirm"], a.snapshot()["stage"]), (False, 4))
        a.on_key("F10"); c.t += 2; a.on_key("F11")
        check("another key withdraws it", (a.snapshot()["confirm"], a.s["pot"]), (False, 1))
        a.on_key("F10")
        check("so the next F10 asks again", (a.snapshot()["confirm"], a.snapshot()["stage"]), (True, 4))
        c.t += CONFIRM_S - 1; a.on_key("F10")
        s = a.snapshot()
        check("a second F10 in time plants a new seed", (s["confirm"], s["stage"], s["day"], s["status"], s["pot"]),
              (False, 0, 1, ("THIRSTY", ""), 1))
        for i in range(len(POTS)):
            a.on_key("F11")
        check("F11 goes round the pot colours", a.s["pot"], 1)
        # dates
        a, day, c = grown(3)
        day.d = datetime.date(2026, 11, 1)
        s = a.snapshot()
        check("the date set back before planting: day 1 again, the plant is kept", (s["day"], s["stage"], s["status"][0]),
              (1, 3, "THIRSTY"))
        t = datetime.date(2026, 12, 2).toordinal()
        check("saved values are checked", [clean(d, t) for d in (
            dict(stage=99, planted=t - 5, watered=t + 40, seen=t + 3, pot=-1),
            dict(stage=3, planted=t + 9, watered=0, seen=0, pot=2),
            dict(stage=5, planted=0, watered=0, seen=0, pot=7),
            dict(stage=2, planted=t - 9, watered=t - 30, seen=t - 20, pot=0))],
            [dict(stage=TOP, pot=len(POTS) - 1, planted=t - 5, watered=t, seen=t),
             dict(stage=3, pot=2, planted=t, watered=t - 1, seen=t),
             dict(stage=0, pot=1, planted=t, watered=t - 1, seen=t),
             dict(stage=2, pot=0, planted=t - 9, watered=t - 10, seen=t - 10)])
        check("stage names fit the text column", [n[0] for n in STAGES if len(n[0]) > 9], [])
        for stage in range(TOP + 1):                               # every stage, fresh and wilted, stays left of the text
            for wilt in (False, True):
                for rain in (0, 1, 2):
                    cv = render(dict(a.snapshot(), stage=stage, wilt=wilt, rain=rain, status=("", ""), day=1, hint=True))
                    cols = [x for x in range(W) for y in range(H - 28) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                    if min(cols) < X0 or [x for x in cols if TX - 2 <= x < TX] or max(cols) > X1:
                        check("stage %d wilt %s keeps to its side" % (stage, wilt), (min(cols), max(cols)), "inside")
        c.t += 1
        for _, sn in previews() + [("", a.snapshot()), ("", s), ("", dict(s, day=123456, tone="bad", confirm=True))]:
            render(sn)
        print("plant sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_life():
    APP = "life"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    GW, GH, CELL = 59, 43, 2       # 59 x 43 cells of 2 x 2 pixels: 118 x 86, the safe area
    MASK = (1 << GW) - 1
    MAX_CATCH = 4                  # after a pause (PC asleep, busy) do at most this many generations at once
    CALM_GENS = 10                 # empty, still or blinking with period 2 for this long: start again
    CYCLE, STEADY_GENS = 12, 150   # the population repeating every 12 generations for this long (gliders, pulsars) too
    PATTERNS = ("RANDOM", "GLIDERS", "R-PENTOMINO", "ACORN", "PULSARS")
    GLIDER = ((1, 0), (2, 1), (0, 2), (1, 2), (2, 2))
    R_PENTOMINO = ((1, 0), (2, 0), (0, 1), (1, 1), (1, 2))
    ACORN = ((1, 0), (3, 1), (0, 2), (1, 2), (4, 2), (5, 2), (6, 2))
    PULSAR = tuple((x, y) for y in (0, 5, 7, 12) for x in (2, 3, 4, 8, 9, 10)) + \
        tuple((x, y) for x in (0, 5, 7, 12) for y in (2, 3, 4, 8, 9, 10))

    # The board is a list of GH whole numbers; bit x of row y is the cell in column x.
    def board(cells):
        rows = [0] * GH
        for x, y in cells:
            rows[y % GH] |= 1 << (x % GW)
        return rows

    def cells_of(rows):
        return {(x, y) for y, r in enumerate(rows) for x in range(GW) if r >> x & 1}

    def population(rows):
        return sum(bin(r).count("1") for r in rows)

    def step(rows):
        """The next generation. All cells of a row are handled at once: the eight neighbour rows are added up bit by
    bit into a small counter (ones, twos, fours-or-more) made of three whole numbers."""
        out = []
        for y in range(GH):
            a, b, c = rows[y - 1], rows[y], rows[(y + 1) % GH]
            ones = twos = more = 0
            for i, r in enumerate((a, b, c)):
                left = (r << 1 | r >> (GW - 1)) & MASK             # each cell's left neighbour, wrapping round the edge
                right = r >> 1 | (r & 1) << (GW - 1)
                for n in ((left, right) if i == 1 else (left, r, right)):
                    carry = ones & n
                    ones ^= n
                    more |= twos & carry
                    twos ^= carry
            out.append(twos & ~more & (ones | b))                  # three neighbours, or two and alive already
        return out

    def placed(shape, x, y, flip_x=False, flip_y=False, turn=False):
        """The cells of a shape moved to (x, y), optionally mirrored or turned over its diagonal."""
        w, h = max(c[0] for c in shape), max(c[1] for c in shape)
        out = []
        for cx, cy in shape:
            cx, cy = (w - cx if flip_x else cx), (h - cy if flip_y else cy)
            out.append((x + cy, y + cx) if turn else (x + cx, y + cy))
        return out

    def seed(pattern, rng):
        """A fresh board for a start pattern; `rng` decides the soup and where and which way round the shapes go."""
        name = PATTERNS[pattern]
        if name == "RANDOM":                                       # about every fourth cell alive
            return [rng.getrandbits(GW) & rng.getrandbits(GW) for _ in range(GH)]
        flips = lambda: (rng.random() < 0.5, rng.random() < 0.5, rng.random() < 0.5)
        cells = []
        if name == "GLIDERS":                                      # one glider in each field of a 4 x 2 grid, minus one
            fields = [(fx, fy) for fy in range(2) for fx in range(4)]
            fields.pop(rng.randrange(len(fields)))
            for fx, fy in fields:
                cells += placed(GLIDER, fx * 15 + rng.randrange(1, 11), fy * 21 + rng.randrange(1, 17), *flips())
        elif name == "PULSARS":                                    # six of them, three by two
            for i in range(6):
                cells += placed(PULSAR, 3 + (i % 3) * 20, 4 + (i // 3) * 22)
        else:
            shape = R_PENTOMINO if name == "R-PENTOMINO" else ACORN
            cells = placed(shape, GW // 2 - 3 + rng.randrange(-8, 9), GH // 2 - 2 + rng.randrange(-6, 7), *flips())
        return board(cells)

    class App:
        def __init__(self, clock=time.monotonic, rng=None, persist=True):
            self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
            d = {"pattern": 0, "theme": 0}
            self.s = load_settings(d) if persist else d
            self.s["pattern"] %= len(PATTERNS)
            self.s["theme"] %= len(THEMES)
            self.paused = False
            self.hint_until = clock() + 8
            self._new_board()
            self.t0, self.done = clock(), 0                        # generations are counted in whole seconds since t0
        def start(self): pass
        def stop(self): pass
        def _new_board(self):
            self.rows = seed(self.s["pattern"], self.rng)
            self.prev = self.prev2 = None
            self.gen, self.calm, self.steady, self.pops = 0, 0, 0, []
        def _step(self):
            new = step(self.rows)
            self.prev2, self.prev, self.rows = self.prev, self.rows, new
            self.gen += 1
            pop = population(new)
            self.calm = self.calm + 1 if (pop == 0 or new == self.prev or new == self.prev2) else 0
            self.pops.append(pop)
            if len(self.pops) > CYCLE:
                self.steady = self.steady + 1 if pop == self.pops.pop(0) else 0
            if self.calm >= CALM_GENS or self.steady >= STEADY_GENS:
                self._new_board()                                  # nothing new will happen: start again
        def on_key(self, key):
            now = self.clock()
            if key == "F9":
                self.s["pattern"] = (self.s["pattern"] + 1) % len(PATTERNS)
                self._new_board()
                self.t0, self.done = now, 0
            elif key == "F10":
                self.paused = not self.paused
                self.t0, self.done = now, 0                        # resuming continues from here, without catching up
            elif key == "F11":
                self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
            self.hint_until = now + 5
            if self.persist and key in ("F9", "F11"):
                save_settings(self.s)
        def snapshot(self):
            now = self.clock()
            if not self.paused:
                due = int(now - self.t0) - self.done
                if due > 0:
                    n = min(due, MAX_CATCH)
                    for _ in range(n):
                        self._step()
                    self.done += n
                    if due > n:                                    # far behind (the PC slept): forget the backlog
                        self.t0 = now - self.done
            return dict(rows=self.rows, old=self.prev or self.rows, gen=self.gen, name=PATTERNS[self.s["pattern"]],
                        theme=self.s["theme"], paused=self.paused, hint=now < self.hint_until)

    # colour themes: name, settled cells, cells born in the last generation (None: a gradient down the screen)
    THEMES = (("GREEN", (30, 150, 62), SYS_GREEN), ("AMBER", (190, 112, 8), SYS_YELLOW),
              ("ICE", (8, 100, 200), SYS_CYAN), ("PINK", (190, 40, 96), (255, 130, 160)),
              ("MONO", GRAY2, LABEL), ("SUNSET", None, None))

    def sunset(y):
        """The colour of row y in the SUNSET theme: yellow at the top through red to purple at the bottom."""
        stops = (SYS_YELLOW, SYS_RED, SYS_PURPLE)
        f = y / (GH - 1) * 2
        a, b, f = (stops[0], stops[1], f) if f < 1 else (stops[1], stops[2], f - 1)
        return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

    def render(s):
        cv = Canvas()
        name, base, fresh = THEMES[s["theme"]]
        for y, row in enumerate(s["rows"]):
            if base is None:
                c1 = sunset(y)
                c0 = tuple(v * 2 // 3 for v in c1)
            else:
                c0, c1 = base, fresh
            old = s["old"][y]
            while row:
                low = row & -row
                cv.rect(X0 + (low.bit_length() - 1) * CELL, y * CELL, CELL, CELL, c0 if old & low else c1)
                row ^= low
        accent = fresh or sunset(0)
        tag, ink = ("PAUSED", SYS_ORANGE) if s["paused"] else (str(s["gen"]), LABEL2)
        if s["hint"]:                                              # for a few seconds: what is running, and the keys
            cv.rrect(X0, 0, X1 - X0 + 1, 12, 5, BLACK, 0.82)
            header(cv, s["name"], accent, tag, ink)
            cv.rrect(X0, 64, X1 - X0 + 1, H - 64, 5, BLACK, 0.82)
            csmooth(cv, "F9 NEXT   F10 %s" % ("RUN" if s["paused"] else "PAUSE"), 67, 7, GRAY1, 0.15)
            footer(cv, "F11 COLOUR: " + name)
        else:                                                      # otherwise only a small counter in the corner
            w = int(smooth_width(tag, 7, 0.15)) + 9
            cv.rrect(X1 - w, H - 12, w, 11, 5.5, BLACK, 0.82)
            rsmooth(cv, tag, X1 - 5, H - 10, 7, ink if s["paused"] else GRAY1, 0.15)
        return cv

    class FakeClock:
        def __init__(self): self.t = 1000.0
        def __call__(self): return self.t

    def run(a, c, seconds):
        """Let `seconds` pass one at a time, as the main loop would, and return the last snapshot."""
        s = a.snapshot()
        for _ in range(seconds):
            c.t += 1
            s = a.snapshot()
        return s

    def previews():
        c = FakeClock(); a = App(c, random.Random(7), persist=False)
        c.t += 9
        one = run(a, c, 46)
        c = FakeClock(); a = App(c, random.Random(3), persist=False)
        a.s.update(pattern=PATTERNS.index("PULSARS"), theme=2); a._new_board()
        two = run(a, c, 10)
        c = FakeClock(); a = App(c, random.Random(11), persist=False)
        a.s.update(pattern=PATTERNS.index("R-PENTOMINO"), theme=5); a._new_board()
        run(a, c, 180)
        for _ in range(len(THEMES)):                               # all the way round: the same theme, and the key hint
            a.on_key("F11")
        three = a.snapshot()
        return [("1_random.png", one), ("2_pulsars.png", two), ("3_keys.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        def after(cells, n):
            rows = board(cells)
            for _ in range(n):
                rows = step(rows)
            return cells_of(rows)
        blinker = [(10, 5), (11, 5), (12, 5)]
        check("blinker turns", after(blinker, 1), {(11, 4), (11, 5), (11, 6)})
        check("and turns back", after(blinker, 2), set(blinker))
        block = [(20, 20), (21, 20), (20, 21), (21, 21)]
        check("block stays", after(block, 5), set(block))
        check("also in the first columns", after([(1, 1), (2, 1), (1, 2), (2, 2)], 3), {(1, 1), (2, 1), (1, 2), (2, 2)})
        check("a lonely cell dies, three in a corner make a block", (after([(5, 5)], 1), after([(5, 5), (6, 5), (5, 6)], 1)),
              (set(), {(5, 5), (6, 5), (5, 6), (6, 6)}))
        check("a crowded cell dies", (2, 2) in after([(1, 1), (2, 1), (3, 1), (1, 2), (2, 2)], 1), False)
        glider = placed(GLIDER, 10, 10)
        check("glider: one cell diagonally every 4 generations", after(glider, 4), set(placed(GLIDER, 11, 11)))
        check("glider after 40", after(glider, 40), set(placed(GLIDER, 20, 20)))
        check("wraps round the corner", after(placed(GLIDER, GW - 4, GH - 4), 16),
              {(x % GW, y % GH) for x, y in placed(GLIDER, GW, GH)})
        check("a full lap of the board", after(glider, 4 * GW * GH), set(glider))
        check("blinker across the left and right edge", after([(GW - 1, 7), (0, 7), (1, 7)], 1), {(0, 6), (0, 7), (0, 8)})
        check("blinker across the top and bottom edge", after([(30, GH - 1), (30, 0), (30, 1)], 1), {(29, 0), (30, 0), (31, 0)})
        check("pulsar has period 3", (after(PULSAR, 3) == set(PULSAR), after(PULSAR, 1) == set(PULSAR)), (True, False))
        check("board and back", (cells_of(board(glider)) == set(glider), population(board(PULSAR))), (True, 48))
        check("mirrored and turned shapes",
              (sorted(placed(R_PENTOMINO, 0, 0, flip_x=True)), sorted(placed(GLIDER, 5, 5, turn=True))),
              ([(0, 0), (1, 0), (1, 1), (1, 2), (2, 1)], [(5, 6), (6, 7), (7, 5), (7, 6), (7, 7)]))
        pops = [population(seed(i, random.Random(1))) for i in range(len(PATTERNS))]
        check("start patterns", (400 < pops[0] < 900, pops[1:]), (True, [35, 5, 7, 288]))
        check("same random source, same soup", seed(0, random.Random(4)), seed(0, random.Random(4)))
        c = FakeClock(); a = App(c, random.Random(2), persist=False)
        first = a.snapshot()
        check("starts at generation 0 with the key hint", (first["gen"], first["hint"], first["name"], first["paused"]),
              (0, True, "RANDOM", False))
        c.t += 0.9
        check("nothing within the first second", a.snapshot()["gen"], 0)
        c.t += 0.2
        check("one generation per second", (a.snapshot()["gen"], a.snapshot()["rows"] == step(first["rows"])), (1, True))
        check("the generation before is kept for the colours", a.snapshot()["old"], first["rows"])
        c.t += 2
        check("two more", a.snapshot()["gen"], 3)
        c.t += 5000
        check("after a long sleep only a few generations at once", a.snapshot()["gen"], 3 + MAX_CATCH)
        c.t += 1
        check("and no backlog afterwards", a.snapshot()["gen"], 4 + MAX_CATCH)
        a.on_key("F10"); c.t += 30
        s = a.snapshot()
        check("paused", (s["gen"], s["paused"]), (4 + MAX_CATCH, True))
        a.on_key("F10"); c.t += 2.5
        check("runs again from where it stopped", (a.snapshot()["gen"], a.snapshot()["paused"]), (6 + MAX_CATCH, False))
        c.t += 20
        check("the hint goes away", a.snapshot()["hint"], False)
        for i in range(1, len(PATTERNS) + 1):
            a.on_key("F9")
            check("F9 pattern %d, restarted" % i, (a.s["pattern"], a.snapshot()["gen"], a.snapshot()["name"]),
                  (i % len(PATTERNS), 0, PATTERNS[i % len(PATTERNS)]))
        for i in range(1, len(THEMES) + 1):
            a.on_key("F11")
            check("F11 theme %d" % i, a.s["theme"], i % len(THEMES))
            render(a.snapshot())
        # starting again by itself
        def lone(cells, pattern="R-PENTOMINO"):
            c = FakeClock(); b = App(c, random.Random(5), persist=False)
            b.s["pattern"] = PATTERNS.index(pattern)
            b.rows = board(cells)
            return b, c
        b, c = lone([])
        check("a dead board waits a while", (run(b, c, CALM_GENS - 1)["gen"], population(b.rows)), (CALM_GENS - 1, 0))
        check("then a new start is seeded", (run(b, c, 1)["gen"], population(b.rows)), (0, 5))
        b, c = lone(block)
        run(b, c, CALM_GENS - 1)
        check("a still board waits too", cells_of(b.rows), set(block))
        check("and is replaced", (run(b, c, 1)["gen"], cells_of(b.rows) == set(block)), (0, False))
        b, c = lone(blinker)
        check("so is one that only blinks", (run(b, c, CALM_GENS + 1)["gen"], population(b.rows)), (0, 5))
        b, c = lone(glider)
        check("a glider alone flies on for a while", run(b, c, CYCLE + STEADY_GENS - 1)["gen"], CYCLE + STEADY_GENS - 1)
        check("but not for ever", (run(b, c, 1)["gen"], population(b.rows)), (0, 5))
        b, c = lone(placed(R_PENTOMINO, 28, 20))
        check("a board that is still changing is left alone", run(b, c, 300)["gen"], 300)
        b, c = lone(PULSAR, "PULSARS")
        check("pulsars start again after their time, as six", (run(b, c, CYCLE + STEADY_GENS)["gen"], population(b.rows)), (0, 288))
        c1 = FakeClock(); a1 = App(c1, random.Random(9), persist=False)
        c2 = FakeClock(); a2 = App(c2, random.Random(9), persist=False)
        check("the same clock and random source give the same board", run(a1, c1, 60), run(a2, c2, 60))
        hinted = dict(first, paused=True)
        for _, sn in previews() + [("", first), ("", hinted), ("", s), ("", dict(s, hint=False)), ("", a.snapshot())]:
            cv = render(sn)
            for y in range(H):
                row = cv.px[y * W * 3:(y + 1) * W * 3]
                if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                    check("inside the safe area", False, True)
                    break
        print("life sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

PAGE_META = [
    {'id': 'clock', 'name': {'zh': '世界時鐘', 'en': 'World Clock'}, 'group': 'time', 'default': True},
    {'id': 'calendar', 'name': {'zh': '月曆', 'en': 'Calendar'}, 'group': 'time', 'default': True},
    {'id': 'weathernow', 'name': {'zh': '即時天氣', 'en': 'Weather Now'}, 'group': 'weather', 'default': True},
    {'id': 'sysmon',
     'name': {'zh': '電腦狀態', 'en': 'PC Monitor'},
     'group': 'system',
     'default': True,
     'alert': {'zh': 'CPU 持續滿載十秒', 'en': 'CPU at 90 % or more for ten seconds', 'on': False}},
    {'id': 'timer',
     'name': {'zh': '碼錶計時器', 'en': 'Timer'},
     'group': 'time',
     'default': False,
     'alert': {'zh': '計時器時間到', 'en': 'The timer ends', 'on': True}},
    {'id': 'countdown',
     'name': {'zh': '倒數日', 'en': 'Countdown'},
     'group': 'time',
     'default': False,
     'alert': {'zh': '倒數日到期', 'en': 'A countdown reaches zero', 'on': True}},
    {'id': 'crypto', 'name': {'zh': '加密貨幣行情', 'en': 'Crypto Ticker'}, 'group': 'finance', 'default': False},
    {'id': 'market', 'name': {'zh': '全球股市看盤', 'en': 'Market Watch'}, 'group': 'finance', 'default': False},
    {'id': 'fx', 'name': {'zh': '匯率看板', 'en': 'FX Rates'}, 'group': 'finance', 'default': False},
    {'id': 'clockfaces', 'name': {'zh': '時鐘錶面', 'en': 'Clock Faces'}, 'group': 'time', 'default': False},
    {'id': 'wordclock', 'name': {'zh': '文字時鐘', 'en': 'Word Clock'}, 'group': 'time', 'default': False},
    {'id': 'alarm',
     'name': {'zh': '鬧鐘', 'en': 'Alarm'},
     'group': 'time',
     'default': False,
     'alert': {'zh': '鬧鐘響起時（最長 60 秒，或按 F9–F11 任一鍵停止）',
               'en': 'An alarm rings (for up to 60 seconds, or until F9-F11 is pressed)',
               'on': True}},
    {'id': 'moonphase', 'name': {'zh': '月相', 'en': 'Moon Phase'}, 'group': 'weather', 'default': False},
    {'id': 'suntimes', 'name': {'zh': '日出日落', 'en': 'Sun Times'}, 'group': 'weather', 'default': False},
    {'id': 'worktimer', 'name': {'zh': '工時計時', 'en': 'Work Timer'}, 'group': 'focus', 'default': False},
    {'id': 'habits', 'name': {'zh': '習慣打卡', 'en': 'Habits'}, 'group': 'focus', 'default': False},
    {'id': 'water',
     'name': {'zh': '喝水提醒', 'en': 'Water Reminder'},
     'group': 'focus',
     'default': False,
     'alert': {'zh': '超過設定的時間沒喝水（07:00–22:00，未達目標時）',
               'en': 'No glass of water for longer than the set interval (07:00-22:00, goal not reached)',
               'on': True}},
    {'id': 'tally', 'name': {'zh': '計數器', 'en': 'Tally Counter'}, 'group': 'tools', 'default': False},
    {'id': 'dice', 'name': {'zh': '骰子與硬幣', 'en': 'Dice & Coin'}, 'group': 'tools', 'default': False},
    {'id': 'messageboard', 'name': {'zh': '留言板', 'en': 'Message Board'}, 'group': 'info', 'default': False},
    {'id': 'quotes', 'name': {'zh': '每日名言', 'en': 'Daily Quote'}, 'group': 'info', 'default': False},
    {'id': 'wordofday', 'name': {'zh': '每日一字', 'en': 'Word of the Day'}, 'group': 'info', 'default': False},
    {'id': 'slideshow', 'name': {'zh': '相片輪播', 'en': 'Slideshow'}, 'group': 'tools', 'default': False},
    {'id': 'fishtank', 'name': {'zh': '水族箱', 'en': 'Fish Tank'}, 'group': 'pets', 'default': False},
    {'id': 'plant', 'name': {'zh': '桌上盆栽', 'en': 'Desk Plant'}, 'group': 'pets', 'default': False},
    {'id': 'life', 'name': {'zh': '生命遊戲', 'en': 'Game of Life'}, 'group': 'pets', 'default': False},
]
PAGE_FUNCS = {
    "clock": _page_clock,
    "calendar": _page_calendar,
    "weathernow": _page_weathernow,
    "sysmon": _page_sysmon,
    "timer": _page_timer,
    "countdown": _page_countdown,
    "crypto": _page_crypto,
    "market": _page_market,
    "fx": _page_fx,
    "clockfaces": _page_clockfaces,
    "wordclock": _page_wordclock,
    "alarm": _page_alarm,
    "moonphase": _page_moonphase,
    "suntimes": _page_suntimes,
    "worktimer": _page_worktimer,
    "habits": _page_habits,
    "water": _page_water,
    "tally": _page_tally,
    "dice": _page_dice,
    "messageboard": _page_messageboard,
    "quotes": _page_quotes,
    "wordofday": _page_wordofday,
    "slideshow": _page_slideshow,
    "fishtank": _page_fishtank,
    "plant": _page_plant,
    "life": _page_life,
}

# ---------------------------------------------------------------- the app
KEYS = {0x75: "F6", 0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79, 0x7A)                    # the page on screen decides whether a held key repeats (see on_key)
VK = {name: vk for vk, name in KEYS.items()}
HOLD_S, TOAST_S, TICK_S = 30, 2.0, 1.0
PAGE_IDS = [m["id"] for m in PAGE_META]
META = {m["id"]: m for m in PAGE_META}
CONFIG = os.path.join(os.path.dirname(SAVE), "config.json")     # written by the store launcher

def page_store(pid):
    """load_settings / save_settings for one page: each page keeps its own file next to the carousel's."""
    path = os.path.join(os.path.dirname(SAVE), "azoth_%s_save.json" % pid)
    def load(defaults):
        out = dict(defaults)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            for k, v in defaults.items():
                if type(d.get(k)) is type(v):
                    out[k] = d[k]
        except (OSError, ValueError, AttributeError):
            pass
        return out
    def save(d):
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    return load, save

_spaces = {}
def page_ns(pid):
    """The namespace of a page (its App, render, KEYS ...), built the first time it is needed."""
    if pid not in _spaces:
        _spaces[pid] = PAGE_FUNCS[pid]()
    return _spaces[pid]

# ---- keys seen by the hook: when the keyboard was last used, and which presses are new (not auto-repeat)
last_key = [time.monotonic()]
fresh_q = queue.SimpleQueue()
watchers = []                                  # watch_key functions of running pages

def watch_key(vk):
    last_key[0] = time.monotonic()
    fresh_q.put(vk)
    for w in watchers:
        w(vk)

# ---- settings made on the store page
def hhmm(s):
    h, m = str(s).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(s)
    return h * 60 + m

def default_config():
    return {"v": 1, "mode": "auto", "secs": 10,
            "pages": [{"id": m["id"], "on": bool(m.get("default")), "secs": 0} for m in PAGE_META],
            "schedules": [],
            "alerts": {m["id"]: bool(m["alert"].get("on", True)) for m in PAGE_META if m.get("alert")},
            "idle": {"on": False, "mins": 5, "page": PAGE_IDS[0]}}

def clean_config(raw):
    """Whatever config.json held -> settings this app can rely on. Unknown pages are dropped; pages that an update
    added appear switched off; anything malformed falls back to its default."""
    c = default_config()
    if not isinstance(raw, dict):
        return c
    if raw.get("mode") in ("auto", "manual"):
        c["mode"] = raw["mode"]
    if type(raw.get("secs")) is int:
        c["secs"] = max(3, min(3600, raw["secs"]))
    pages, seen = [], set()
    for p in raw["pages"] if isinstance(raw.get("pages"), list) else []:
        if isinstance(p, dict) and p.get("id") in META and p["id"] not in seen:
            seen.add(p["id"])
            secs = p["secs"] if type(p.get("secs")) is int else 0
            pages.append({"id": p["id"], "on": bool(p.get("on")), "secs": max(0, min(3600, secs))})
    if any(p["on"] for p in pages):
        c["pages"] = pages + [{"id": i, "on": False, "secs": 0} for i in PAGE_IDS if i not in seen]
    for s in raw["schedules"] if isinstance(raw.get("schedules"), list) else []:
        try:
            days = sorted({d for d in s.get("days", range(7)) if type(d) is int and 0 <= d <= 6})
            ids = [i for i in s["pages"] if i in META]
            if days and ids and len(c["schedules"]) < 12:
                c["schedules"].append({"days": days, "from": hhmm(s["from"]), "to": hhmm(s["to"]), "pages": ids})
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    if isinstance(raw.get("alerts"), dict):
        c["alerts"] = {i: bool(raw["alerts"].get(i, on)) for i, on in c["alerts"].items()}
    idle = raw.get("idle")
    if isinstance(idle, dict) and idle.get("page") in META:
        mins = idle["mins"] if type(idle.get("mins")) is int else 5
        c["idle"] = {"on": bool(idle.get("on")), "mins": max(1, min(240, mins)), "page": idle["page"]}
    return c

def scheduled(cfg, wall):
    """The pages of the first time-of-day rule that covers `wall` (a datetime), or None. A rule whose end is not
    after its start runs past midnight and belongs to the day it starts on."""
    now, day = wall.hour * 60 + wall.minute, wall.weekday()
    for s in cfg["schedules"]:
        a, b = s["from"], s["to"]
        if a < b:
            hit = day in s["days"] and a <= now < b
        else:
            hit = (day in s["days"] and now >= a) or ((day - 1) % 7 in s["days"] and now < b)
        if hit:
            return s["pages"]
    return None

class Rotor:
    """Decides which page is on screen. Pure logic: every call is given the time and the facts it needs."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.cur, self.since = None, 0.0
        self.pinned, self.hold_until = False, 0.0
        self.dismissed = set()                 # pages whose present alert the user skipped
        self.why, self.back = "rotate", None   # why the page is shown (rotate / alert / idle) and where to return to
    def playlist(self, wall):
        return scheduled(self.cfg, wall) or [p["id"] for p in self.cfg["pages"] if p["on"]]
    def secs(self, pid):
        for p in self.cfg["pages"]:
            if p["id"] == pid and p["secs"]:
                return p["secs"]
        return self.cfg["secs"]
    def _show(self, pid, mono):
        self.cur, self.since = pid, mono
    def _resume(self, ids, mono):
        self.why = "rotate"
        self._show(self.back if self.back in ids else (ids[0] if ids else None), mono)
        self.back = None
    def step(self, d, mono, wall, ok):
        """F7 / F8: one page back or forward in the current list. Also skips an alert that is on screen."""
        ids = [p for p in self.playlist(wall) if ok(p)]
        if self.why == "alert":
            self.dismissed.add(self.cur)
        self.why, self.back = "rotate", None
        if ids:
            i = ids.index(self.cur) if self.cur in ids else (-1 if d > 0 else 0)
            self._show(ids[(i + d) % len(ids)], mono)
        self.hold_until = mono + HOLD_S
    def touch(self, mono):
        self.hold_until = mono + HOLD_S
    def update(self, mono, wall, alerting, idle_s, ok):
        """The page to show now. alerting: pages asking for attention; idle_s: seconds since the last key press;
        ok(page): whether a page can be shown."""
        ids = [p for p in self.playlist(wall) if ok(p)]
        self.dismissed &= set(alerting)
        if self.pinned and self.cur and ok(self.cur):
            return self.cur
        want = [p for p in PAGE_IDS if p in alerting and self.cfg["alerts"].get(p) and p not in self.dismissed and ok(p)]
        if want:
            if self.why != "alert":
                self.back = self.back if self.why == "idle" else self.cur
                self.why = "alert"
            if self.cur not in want:
                self._show(want[0], mono)
            return self.cur
        if self.why == "alert":
            self._resume(ids, mono)
        idle = self.cfg["idle"]
        if idle["on"] and idle_s >= idle["mins"] * 60 and ok(idle["page"]):
            if self.why != "idle":
                self.back, self.why = self.cur, "idle"
                self._show(idle["page"], mono)
            return self.cur
        if self.why == "idle":
            self._resume(ids, mono)
        if not ids:
            self.cur = None
        elif self.cur not in ids:
            self._show(ids[0], mono)
        elif mono >= self.hold_until and self.cfg["mode"] == "auto" and len(ids) > 1 \
                and mono - self.since >= self.secs(self.cur):
            self._show(ids[(ids.index(self.cur) + 1) % len(ids)], mono)
        return self.cur

class App:
    def __init__(self, persist=True, cfg=None, mono=time.monotonic, wall=datetime.datetime.now, idle=None):
        self.persist, self.mono, self.wall = persist, mono, wall
        self.idle = idle or (lambda: time.monotonic() - last_key[0])
        self.pages, self.broken, self.live = {}, {}, False
        self.cfg_mtime = None
        self.rotor = Rotor(clean_config(cfg) if cfg is not None else self._read_cfg())
        self.alerting, self.fresh = [], []
        self.toast_until, self.next_tick = 0.0, 0.0
    def start(self):
        self.live = True
    def stop(self):
        for p in list(self.pages.values()):
            try: p["app"].stop()
            except Exception: pass
    def _read_cfg(self):
        self.cfg_mtime = None
        if self.persist:
            try:
                self.cfg_mtime = os.stat(CONFIG).st_mtime
                with open(CONFIG, encoding="utf-8") as f:
                    return clean_config(json.load(f))
            except (OSError, ValueError):
                pass
        return default_config()
    def _reload_cfg(self):
        """Pick up settings saved from the store page while the app runs."""
        if not self.persist:
            return
        try: m = os.stat(CONFIG).st_mtime
        except OSError: m = None
        if m != self.cfg_mtime:
            self.rotor.cfg = self._read_cfg()
    def _fail(self, pid, e):
        self.broken[pid] = type(e).__name__
        self.pages.pop(pid, None)
    def page(self, pid):
        """The running page, created on first use. None when it cannot be used; the reason is kept in self.broken."""
        if pid in self.broken or pid not in META:
            return None
        try:
            p = self.pages.get(pid)
            if p is None:
                ns = page_ns(pid)
                p = self.pages[pid] = {"ns": ns, "app": ns["App"](persist=self.persist), "started": False, "snap": None}
            if self.live and not p["started"]:
                p["started"] = True
                p["app"].start()
                if p["ns"].get("watch_key"):
                    watchers.append(p["ns"]["watch_key"])
            return p
        except Exception as e:
            self._fail(pid, e)
            return None
    def usable(self, pid):
        return self.page(pid) is not None
    def wanted(self):
        """Pages that must be running: all that can come on screen, plus those whose alert is switched on."""
        c = self.rotor.cfg
        ids = {p["id"] for p in c["pages"] if p["on"]} | {i for s in c["schedules"] for i in s["pages"]}
        ids |= {i for i, on in c["alerts"].items() if on}
        if c["idle"]["on"]:
            ids.add(c["idle"]["page"])
        return ids
    def _tick(self):
        """Once a second: let every running page do its work, and collect the pages that ask for attention."""
        out = []
        for pid in PAGE_IDS:
            p = self.page(pid) if pid in self.wanted() else None
            if not p:
                continue
            try:
                p["snap"] = p["app"].snapshot()
                want = p["ns"].get("attention")
                if want and want(p["snap"]):
                    out.append(pid)
            except Exception as e:
                self._fail(pid, e)
        return out
    def on_key(self, key):
        now, vk = self.mono(), VK[key]
        while True:
            try: self.fresh.append(fresh_q.get_nowait())
            except queue.Empty: break
        fresh = vk in self.fresh                               # a new press, as opposed to auto-repeat
        if fresh:
            self.fresh.remove(vk)
        del self.fresh[:-16]
        if key in ("F6", "F7", "F8"):
            if fresh:
                if key == "F6":
                    self.rotor.pinned = not self.rotor.pinned
                else:
                    self.rotor.step(-1 if key == "F7" else 1, now, self.wall(), self.usable)
                self.toast_until = now + TOAST_S
            return
        p = self.page(self.rotor.cur) if self.rotor.cur else None
        if p and vk in p["ns"].get("KEYS", {}) and (fresh or vk in p["ns"].get("REPEAT", ())):
            try:
                p["app"].on_key(p["ns"]["KEYS"][vk])
            except Exception as e:
                self._fail(self.rotor.cur, e)
            self.rotor.touch(now)
    def snapshot(self):
        now = self.mono()
        if now >= self.next_tick:
            self.next_tick = now + TICK_S
            self._reload_cfg()
            self.alerting = self._tick()
        cur = self.rotor.update(now, self.wall(), self.alerting, self.idle(), self.usable)
        p = self.page(cur) if cur else None
        if not p:
            return dict(page="", s=None, toast=None, err=", ".join(sorted(self.broken))[:19])
        try:
            s = p["app"].snapshot()
        except Exception as e:
            self._fail(cur, e)
            return dict(page="", s=None, toast=None, err=cur.upper() + " FAILED")
        toast = None
        if now < self.toast_until:
            ids = self.rotor.playlist(self.wall())
            pos = "%d/%d" % (ids.index(cur) + 1, len(ids)) if cur in ids else ""
            toast = (META[cur]["name"]["en"].upper(), pos, self.rotor.pinned)
        return dict(page=cur, s=s, toast=toast, err="")

def render(s):
    if not s["page"]:
        cv = Canvas()
        csmooth(cv, "CAROUSEL", 14, 14, SYS_BLUE, 0.17)
        csmooth(cv, s["err"] or "NO PAGES", 40, 8, LABEL2)
        csmooth(cv, "CHOOSE PAGES ON", 58, 7, GRAY2)
        csmooth(cv, "THE STORE PAGE", 68, 7, GRAY2)
        return cv
    try:
        cv = page_ns(s["page"])["render"](s["s"])
    except Exception as e:                                     # a page that cannot draw must not stop the others
        cv = Canvas()
        csmooth(cv, s["page"].upper()[:16], 24, 9, SYS_ORANGE, 0.17)
        csmooth(cv, type(e).__name__[:20], 42, 7, LABEL2)
    if s["toast"]:                                             # after F6/F7/F8: which page this is, on a small banner
        name, pos, pinned = s["toast"]
        cv.rect(X0, 0, X1 - X0 + 1, 14, BLACK)
        cv.rrect(X0 + 1, 0, X1 - X0 - 1, 13, 6, GRAY5)
        tail = (pos + " PIN").strip() if pinned else pos
        while smooth_width(name, 8, 0.17) > R - L - 8 - smooth_width(tail, 8) - 4 and len(name) > 1:
            name = name[:-1]
        draw_smooth(cv, name, L + 3, 3, 8, LABEL, 0.17)
        rsmooth(cv, tail, R - 3, 3, 8, SYS_ORANGE if pinned else LABEL2, 0.15)
    return cv

def _first(pid, i=0):
    return page_ns(pid)["previews"]()[i][1]

def previews():
    """Three screens for the store, then one thumbnail per page for the settings on the store page."""
    out = [("1_clock.png", dict(page="clock", s=_first("clock"), toast=None, err="")),
           ("2_switch.png", dict(page="weathernow", s=_first("weathernow"), toast=("WEATHER NOW", "3/4", False), err="")),
           ("3_alert.png", dict(page="timer", s=_first("timer", 2), toast=None, err=""))]
    return out + [("page_%s.png" % pid, dict(page=pid, s=_first(pid), toast=None, err="")) for pid in PAGE_IDS]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # every page works inside the carousel: its own checks pass, it starts without arguments, it draws
    for pid in PAGE_IDS:
        ns, buf = page_ns(pid), io.StringIO()
        with contextlib.redirect_stdout(buf):
            good = ns["sim"]()
        check("page %s: its own checks" % pid, bool(good), True)
        if not good:
            print(buf.getvalue()[-600:])
        a = ns["App"](persist=False)
        s = a.snapshot()
        ns["render"](s)
        check("page %s: three previews" % pid, len(ns["previews"]()), 3)
        if ns.get("attention"):
            check("page %s: attention answers yes or no" % pid, ns["attention"](s) in (True, False), True)
        check("page %s: keys are function keys" % pid, [k for k in ns["KEYS"] if not 0x78 <= k <= 0x7A], [])
    # settings
    base = default_config()
    check("defaults", ([p["id"] for p in base["pages"] if p["on"]], base["mode"], base["secs"], base["idle"]["on"]),
          ([m["id"] for m in PAGE_META if m.get("default")], "auto", 10, False))
    check("garbage becomes the defaults", [clean_config(x) == base for x in (None, 7, [], {}, {"pages": "x", "mode": 3})],
          [True] * 5)
    c = clean_config({"mode": "manual", "secs": 1, "pages": [{"id": "timer", "on": True, "secs": 99999},
                      {"id": "nosuch", "on": True}, {"id": "timer", "on": False}, {"id": "clock", "on": 0}],
                      "schedules": [{"days": [0, 9, "x"], "from": "22:30", "to": "06:00", "pages": ["clock", "bogus"]},
                                    {"from": "25:00", "to": "06:00", "pages": ["clock"]}, {"pages": []}, "junk"],
                      "alerts": {"timer": False, "bogus": True}, "idle": {"on": 1, "mins": 0, "page": "calendar"}})
    check("cleaned pages", (c["mode"], c["secs"], c["pages"][:2], len(c["pages"])),
          ("manual", 3, [{"id": "timer", "on": True, "secs": 3600}, {"id": "clock", "on": False, "secs": 0}], len(PAGE_IDS)))
    check("cleaned rules", (c["schedules"], c["alerts"]["timer"], c["idle"]),
          ([{"days": [0], "from": 1350, "to": 360, "pages": ["clock"]}], False, {"on": True, "mins": 1, "page": "calendar"}))
    check("no page switched on keeps the default list", clean_config({"pages": [{"id": "clock", "on": False}]})["pages"],
          base["pages"])
    # time-of-day rules; 2026-12-07 is a Monday
    sc = {"schedules": [{"days": [0, 1, 2, 3, 4], "from": 540, "to": 1080, "pages": ["market"]},
                        {"days": [4], "from": 1320, "to": 120, "pages": ["clock"]}]}
    check("office hours", [scheduled(sc, D(2026, 12, 7, 9, 0)), scheduled(sc, D(2026, 12, 7, 8, 59)),
                           scheduled(sc, D(2026, 12, 7, 18, 0)), scheduled(sc, D(2026, 12, 12, 10, 0))],
          [["market"], None, None, None])
    check("past midnight belongs to the day it starts on",
          [scheduled(sc, D(2026, 12, 11, 22, 0)), scheduled(sc, D(2026, 12, 12, 1, 59)), scheduled(sc, D(2026, 12, 12, 2, 0)),
           scheduled(sc, D(2026, 12, 11, 1, 0))], [["clock"], ["clock"], None, None])
    # the rotation
    cfg = clean_config({"pages": [{"id": "clock", "on": True}, {"id": "timer", "on": True, "secs": 4},
                                  {"id": "sysmon", "on": True}, {"id": "calendar", "on": False}],
                        "alerts": {"timer": True, "sysmon": True, "countdown": True},
                        "idle": {"on": True, "mins": 2, "page": "calendar"}})
    r, yes, noon = Rotor(cfg), (lambda p: True), D(2026, 12, 7, 12, 0)
    def at(t, alerting=(), idle_s=0, ok_fn=yes, wall=noon):
        return r.update(float(t), wall, list(alerting), idle_s, ok_fn)
    check("starts on the first page", at(0), "clock")
    check("default seconds, then the page's own", [at(9.9), at(10), at(13.9), at(14), at(23.9), at(24)],
          ["clock", "timer", "timer", "sysmon", "sysmon", "clock"])
    check("an alert comes to the front", at(25, ["timer"]), "timer")
    check("and stays while it lasts", at(90, ["timer"]), "timer")
    check("then the rotation picks up where it was", (at(91), r.why), ("clock", "rotate"))
    at(92, ["sysmon", "timer"])
    first = next(p for p in PAGE_IDS if p in ("sysmon", "timer"))
    other = "timer" if first == "sysmon" else "sysmon"
    check("several alerts: the first in page order, and no flipping", (r.cur, at(93, ["sysmon", "timer"])), (first, first))
    r.step(1, 94.0, noon, yes)
    check("F8 skips that alert and shows the next one", (r.dismissed, at(94.5, ["sysmon", "timer"])), ({first}, other))
    r.step(1, 95.0, noon, yes)
    check("both skipped: back in the rotation, held for a while", (at(96, ["sysmon", "timer"]), at(124.9, ["sysmon", "timer"])),
          (r.cur, r.cur))
    at(126); at(127, ["timer"])
    check("a skipped alert may come again after it has ended", r.cur, "timer")
    at(128)
    r.hold_until = 0.0
    check("idle keyboard: the chosen page", (at(200, idle_s=119), at(201, idle_s=120), r.why), (r.back or "clock", "calendar", "idle"))
    check("an alert beats the idle page, and idle resumes after it", (at(202, ["timer"], idle_s=130), at(203, idle_s=131)),
          ("timer", "calendar"))
    back = r.back
    check("a key press ends idle", (at(204, idle_s=0), r.why), (back, "rotate"))
    r.pinned = True
    check("pinned: nothing moves it", [at(900), at(901, ["timer"]), at(902, idle_s=999)], [back] * 3)
    r.pinned = False
    r2 = Rotor(clean_config({"mode": "manual", "pages": [{"id": "clock", "on": True}, {"id": "fx", "on": True}]}))
    check("manual mode never advances by itself", [r2.update(0.0, noon, [], 0, yes), r2.update(9999.0, noon, [], 0, yes)],
          ["clock", "clock"])
    r2.step(-1, 10000.0, noon, yes)
    check("F7 wraps around", r2.cur, "fx")
    check("a page that cannot be used is left out", r2.update(10001.0, noon, [], 0, lambda p: p != "fx"), "clock")
    check("no usable page at all", r2.update(10002.0, noon, [], 0, lambda p: False), None)
    r3 = Rotor(clean_config({"pages": [{"id": "clock", "on": True}],
                             "schedules": [{"days": [0], "from": "09:00", "to": "18:00", "pages": ["market", "fx"]}]}))
    check("the time-of-day set replaces the list, then gives it back",
          [r3.update(0.0, noon, [], 0, yes), r3.update(10.0, noon, [], 0, yes), r3.update(11.0, D(2026, 12, 7, 18, 0), [], 0, yes)],
          ["market", "fx", "clock"])
    # the app: keys, isolation of a failing page
    t = [1000.0]
    a = App(persist=False, cfg={"pages": [{"id": "timer", "on": True}, {"id": "clock", "on": True}],
                                "alerts": {"timer": True}}, mono=lambda: t[0], wall=lambda: noon, idle=lambda: 0.0)
    def press(key, new=True):
        if new:
            fresh_q.put(VK[key])
        a.on_key(key)
    s = a.snapshot()
    check("first page", (s["page"], s["toast"]), ("timer", None))
    press("F9")
    check("F9 reaches the page on screen", a.pages["timer"]["app"].running, True)
    press("F10", new=False); press("F9", new=False)
    check("auto-repeat only for keys the page allows (the timer allows F10, not F9)",
          (len(a.pages["timer"]["app"].laps), a.pages["timer"]["app"].running), (1, True))
    t[0] += 20
    check("the page stays after a key press", a.snapshot()["page"], "timer")
    press("F8")
    s = a.snapshot()
    check("F8 next page, with its name shown", (s["page"], s["toast"]), ("clock", ("WORLD CLOCK", "2/2", False)))
    press("F8", new=False)
    check("holding F8 does not race through the pages", a.snapshot()["page"], "clock")
    press("F6")
    t[0] += 500
    check("F6 pins", (a.rotor.pinned, a.snapshot()["page"], a.snapshot()["toast"]), (True, "clock", None))
    press("F6")
    check("wanted pages include those with an alert switched on", a.wanted(),
          {"timer", "clock"} | {m["id"] for m in PAGE_META if m.get("alert", {}).get("on") and m["id"] != "timer"})
    a.pages["clock"]["app"].snapshot = lambda: 1 / 0
    t[0] += 500
    a.snapshot(); a.snapshot()
    check("a failing page is dropped and the rest goes on", (a.broken, a.snapshot()["page"]), ({"clock": "ZeroDivisionError"}, "timer"))
    a.pages["timer"]["app"].snapshot = lambda: 1 / 0
    t[0] += 5
    a.snapshot()
    check("nothing left to show", (a.snapshot()["page"], sorted(a.broken)), ("", ["clock", "timer"]))
    for _, sn in previews() + [("", s), ("", a.snapshot()), ("", dict(page="clock", s={"bad": 1}, toast=None, err=""))]:
        render(sn)
    print("carousel sim:", "ok" if ok else "FAILED")
    return ok

# ---------------------------------------------------------------- keyboard (low-level hook)
keys_q = queue.SimpleQueue()
quit_flag = threading.Event()
typing_paused = threading.Event()              # while set, only function keys are swallowed (letters reach other programs)

def start_hook(swallow, repeat=(), watch=None):
    """Swallow only the keys in `swallow` (vk -> name) and queue their names; every other key passes through untouched.
    F12 or Ctrl+Alt+Q quits. While Ctrl or Alt is held nothing is swallowed, so shortcuts keep working everywhere.
    `watch(vk)`, if given, is called for every key press (not for auto-repeat) and must return at once."""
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

    def proc(n, wparam, lparam):
        if n >= 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
            vk = k.vkCode
            if not (k.flags & 0x10):                                   # ignore injected keys
                if wparam in (0x100, 0x104):                           # key down
                    if watch is not None and vk not in seen:
                        seen.add(vk)
                        watch(vk)
                    ctrl = user32.GetAsyncKeyState(0x11) & 0x8000
                    alt = user32.GetAsyncKeyState(0x12) & 0x8000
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
        sys.exit(0 if sim() else 1)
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
        start_hook(KEYS, REPEAT, globals().get("watch_key"))
        print("Running. F12 or Ctrl+Alt+Q quits.")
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
