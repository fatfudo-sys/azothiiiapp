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
import argparse, base64, calendar, collections, contextlib, datetime, email.utils, io, itertools, json, math, os, queue, random, re
import shutil, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree, zlib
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

def _page_rain():
    APP = "rain"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    POLL_S, GEO_MAX_AGE = 600, 7 * 86400
    SLOT, BARS = 900, 8                            # one bar is 15 minutes; eight of them are shown
    WET = 0.1                                      # millimetres in 15 minutes from which a slot counts as rain
    ALERT_S, REARM_S = 60, 3600                    # how long the page asks for attention; not again within the hour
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
           "&minutely_15=precipitation&forecast_minutely_15=16&hourly=precipitation&forecast_hours=5")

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

    def _series(block, span, off):
        """[(start, millimetres)] from one block of the answer. Open-Meteo stamps a sum with the END of its period."""
        block = block if isinstance(block, dict) else {}
        out = []
        for t, p in zip(block.get("time") or [], block.get("precipitation") or []):
            if isinstance(p, (int, float)) and not isinstance(p, bool):
                try:
                    out.append((stamp(t, off) - span, max(0.0, float(p))))
                except (ValueError, TypeError, OverflowError):
                    pass
        return out

    def parse(j):
        """Open-Meteo JSON -> dict(slots=[(start of a quarter hour, mm in it)], src="15" or "60")."""
        off = j.get("utc_offset_seconds")
        off = int(off) if isinstance(off, (int, float)) else 0
        slots, src = _series(j.get("minutely_15"), SLOT, off), "15"
        if not slots:                              # no 15-minute model here: spread each hour over four slots
            src = "60"
            for t, p in _series(j.get("hourly"), 3600, off):
                slots += [(t + k * SLOT, p / 4.0) for k in range(4)]
        if not slots:
            raise ValueError("no precipitation in the answer")
        return dict(slots=sorted(slots), src=src)

    def outlook(slots, now):
        """What the next two hours look like from `now`: state is "starts" (dry, rain coming), "stops" (raining, a
    dry slot coming), "dry", "raining" (all eight slots wet) or "none" (the forecast has run out)."""
        cur = [(t, p) for t, p in slots if t + SLOT > now][:BARS]
        if not cur or cur[0][0] > now + SLOT:
            return dict(state="none", secs=0, bars=[], event=0)
        bars = [p for _, p in cur]
        wet_now = bars[0] >= WET
        change = next((t for t, p in cur[1:] if (p >= WET) != wet_now), None)
        if change is None:
            return dict(state="raining" if wet_now else "dry", secs=0, bars=bars, event=0)
        return dict(state="stops" if wet_now else "starts", secs=max(0, int(change - now)), bars=bars, event=change)

    def minutes(secs):
        """Shown in steps of five, rounded up: never promises more dry time than there is... and never 0."""
        return max(5, -(-int(secs) // 300) * 5)

    def headline(state, mins):
        if state == "starts": return "RAIN IN %d MIN" % mins
        if state == "stops": return "RAIN STOPS IN %d MIN" % mins
        if state == "raining": return "RAIN FOR 2H+"
        if state == "dry": return "NO RAIN 2H"
        return "NO FORECAST"

    def amount(mm, unit):
        """A sum of rain as text in the chosen unit ("F" means inches)."""
        return "%.2f INCH" % (mm / 25.4) if unit == "F" else "%.1f MM" % mm

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"unit": "C", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
            self.s = load_settings(d) if persist else d
            if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
            if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
            self.poller = Poller(self._fetch, POLL_S)
            self.was_soon, self.alerted, self.alert_until = False, -1e18, 0.0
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
            if key == "F10":
                self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
            elif key == "F11":
                self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
                self.was_soon = True               # rain in a city just chosen by hand is not news
                self.poller.poke()
            self.alert_until = 0.0                 # any key answers the alert
            self.hint_until = self.mono() + 5
            self._save()
        def alert(self, o, mono):
            """True for at most ALERT_S seconds from the moment rain comes within 15 minutes while it is dry."""
            soon = o["state"] == "starts" and o["secs"] <= SLOT
            if soon and not self.was_soon and mono - self.alerted >= REARM_S:
                self.alerted, self.alert_until = mono, mono + ALERT_S
            if not soon:
                self.alert_until = 0.0
            self.was_soon = soon
            return mono < self.alert_until
        def view(self, data, at, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            u = self.s["unit"]
            base = dict(unit=u, hint=mono < self.hint_until, alert=False)
            if not data or data.get("loc") != self.s["loc"]:
                return dict(base, wait=self.s["loc"], err=err)
            o = outlook(data["slots"], now)
            old = now - at > 3 * POLL_S
            return dict(base, wait="", err=err, name=data["name"], state=o["state"], mins=minutes(o["secs"]),
                        bars=[int(round(p * 10)) for p in o["bars"]], total=amount(sum(o["bars"]), u),
                        old=int((now - at) // 60) if old else 0, alert=self.alert(o, mono))
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, self.now(), self.mono())

    def attention(s):
        """Inside the carousel: come to the front for a minute when rain is about to start."""
        return bool(s.get("alert"))

    ACCENT, DRY = SYS_BLUE, GRAY4
    BAR_W, BAR_GAP, BAR_Y, BAR_H = 12, 2, 37, 28   # the chart: eight capsules standing on y = BAR_Y + BAR_H

    def short(name, room, size=8, weight=0.14):
        """The name cut to fit `room` pixels."""
        while name and smooth_width(name, size, weight) > room:
            name = name[:-1].rstrip()
        return name

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "RAIN", 10, 12, ACCENT, 0.17)
            place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
            csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
            if s["err"]:
                csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
                csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
            else:
                csmooth(cv, "LOADING", 52, 8, LABEL2)
            footer(cv, "F11 CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
            return cv
        head = headline(s["state"], s["mins"])
        if s["alert"]:                             # the minute of attention: the accent fills the page
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            csmooth(cv, "RAIN IN", 12, 12, BLACK, 0.17)
            csmooth(cv, "%d MIN" % s["mins"], 31, 22, BLACK, 0.17)
            csmooth(cv, short(s["name"], R - L - 8, 8, 0.17), 64, 8, BLACK, 0.17)
            return cv
        header(cv, "RAIN", ACCENT, short(s["name"], R - L - 34))
        wet = s["state"] in ("stops", "raining")
        size = fit_size(head, R - L + 1, (12, 11, 10, 9), 0.17)
        if smooth_width(head, size, 0.17) <= R - L + 1:
            csmooth(cv, head, 13, size, LABEL, 0.17)
            sub = s["total"] + " IN 2H" if any(s["bars"]) else "DRY ALL THE WAY" if s["state"] == "dry" else ""
            csmooth(cv, sub, 27, 7, ACCENT if wet else LABEL2, 0.15)
        else:                                      # RAIN STOPS IN 40 MIN: two lines instead of small print
            cut = head.index(" IN ")
            csmooth(cv, head[:cut], 12, 10, LABEL, 0.17)
            csmooth(cv, head[cut + 1:], 24, 10, ACCENT, 0.17)
        x0 = CX - (BARS * (BAR_W + BAR_GAP) - BAR_GAP) // 2
        top = max(10, max(s["bars"] or [0]))       # a full-height bar is 1 mm in 15 minutes, or the wettest slot
        for i in range(BARS):
            x = x0 + i * (BAR_W + BAR_GAP)
            v = s["bars"][i] if i < len(s["bars"]) else None
            if v is None:                          # the forecast ends before the two hours do
                cv.dot(x + BAR_W / 2.0, BAR_Y + BAR_H - 1.5, 1.0, GRAY5)
            elif v < WET * 10:
                cv.rrect(x, BAR_Y + BAR_H - 3, BAR_W, 3, 1.5, DRY)
            else:
                h = max(5, int(round(BAR_H * min(1.0, v / float(top)))))
                cv.rrect(x, BAR_Y + BAR_H - h, BAR_W, h, 3, ACCENT)
        for i, label in ((0, "NOW"), (4, "+1H")):
            draw_smooth(cv, label, x0 + i * (BAR_W + BAR_GAP), 68, 7, LABEL2 if i == 0 else GRAY2, 0.15)
        rsmooth(cv, "+2H", x0 + BARS * (BAR_W + BAR_GAP) - BAR_GAP - 1, 68, 7, GRAY2, 0.15)
        if s["hint"]:
            footer(cv, "F10 MM/IN  F11 CITY")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        return cv

    def sample(t0, mm, off=0):
        """An answer in Open-Meteo's shape: 15-minute sums (stamped with the end of each period) from t0 on."""
        return {"utc_offset_seconds": off,
                "minutely_15": {"time": [t0 + (i + 1) * SLOT for i in range(len(mm))], "precipitation": list(mm)},
                "hourly": {"time": [t0 + (i + 1) * 3600 for i in range(len(mm) // 4)],
                           "precipitation": [round(sum(mm[i * 4:i * 4 + 4]), 2) for i in range(len(mm) // 4)]}}

    T0 = 1796192100                                # 2026-12-02 06:15 UTC, the start of a quarter hour
    SOON = (0.0, 0.0, 0.3, 0.9, 1.6, 1.1, 0.4, 0.2, 0.0, 0.0, 0.0, 0.0)
    STOPS = (1.4, 2.1, 0.8, 0.2, 0.0, 0.0, 0.0, 0.1, 0.0, 0.0, 0.0, 0.0)
    DRYDAY = (0.0,) * 12
    # the start of one real answer (London, a dry morning), as saved: ISO local times instead of numbers
    REAL = {"utc_offset_seconds": 0, "timezone": "Europe/London",
            "minutely_15": {"time": ["2026-12-02T06:15", "2026-12-02T06:30", "2026-12-02T06:45", "2026-12-02T07:00",
                                     "2026-12-02T07:15", "2026-12-02T07:30", "2026-12-02T07:45", "2026-12-02T08:00"],
                            "precipitation": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                            "precipitation_probability": [19, 21, 22, 23, 24, 26, 27, 28]}}

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(t=T0, **kw):
        f = FakeTime(t)
        a = App(persist=False, now=f.now, mono=f.mono)
        a.s.update(kw)
        a.hint_until = 0
        return a, f

    def _data(mm, name="LONDON", loc="AUTO", t0=T0):
        return dict(parse(sample(t0, mm)), name=name, loc=loc)

    def previews():
        a, f = _app()
        a.was_soon = True                          # a plain page, not the minute of attention
        one = a.view(_data(SOON), T0, "", T0 + 300, f.mono())
        b, f = _app(loc="TAIPEI")
        two = b.view(_data(STOPS, "TAIPEI", "TAIPEI"), T0, "", T0 + 1260, f.mono())
        c, f = _app(loc="MADRID")
        three = c.view(_data(DRYDAY, "MADRID", "MADRID"), T0, "", T0 + 40 * 60, f.mono())
        return [("1_soon.png", one), ("2_stops.png", two), ("3_dry_old.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(sample(T0, SOON))
        check("slots start where their period starts", (d["src"], len(d["slots"]), d["slots"][0], d["slots"][2]),
              ("15", 12, (T0, 0.0), (T0 + 1800, 0.3)))
        r = parse(REAL)
        check("ISO times with the zone offset", (r["slots"][0][0], len(r["slots"]), r["src"]), (T0 - SLOT, 8, "15"))
        check("offset east of Greenwich", stamp("2026-12-02T14:15", 8 * 3600), T0)
        h = parse({"utc_offset_seconds": 0, "hourly": {"time": [T0 + 3600, T0 + 7200], "precipitation": [2.0, None]}})
        check("hourly fallback: a quarter each", (h["src"], h["slots"]), ("60", [(T0 + k * SLOT, 0.5) for k in range(4)]))
        h = parse({"minutely_15": {"time": [T0], "precipitation": [None]},
                   "hourly": {"time": ["2026-12-02T07:15"], "precipitation": [0.4]}})
        check("15-minute values that are all missing count as absent", (h["src"], len(h["slots"])), ("60", 4))
        for bad in ({}, {"minutely_15": None, "hourly": {"time": []}}, {"minutely_15": {"time": ["x"], "precipitation": [1]}}):
            try:
                parse(bad); check("an empty answer is an error", "no error", "ValueError")
            except ValueError:
                pass
        def look(mm, after=0):
            o = outlook(parse(sample(T0, mm))["slots"], T0 + after)
            return o["state"], o["secs"], headline(o["state"], minutes(o["secs"]))
        check("rain in 25 minutes", look(SOON, 300), ("starts", 1500, "RAIN IN 25 MIN"))
        check("minutes round up to five", look(SOON, 301), ("starts", 1499, "RAIN IN 25 MIN"))
        check("almost there", look(SOON, 1790), ("starts", 10, "RAIN IN 5 MIN"))
        check("it rains: until when", look(SOON, 1800), ("stops", 5400, "RAIN STOPS IN 90 MIN"))
        check("stops in 40", look(STOPS, 1260), ("stops", 2340, "RAIN STOPS IN 40 MIN"))
        check("a trace does not count", look((0.0, 0.05, 0.09) + (0.0,) * 9), ("dry", 0, "NO RAIN 2H"))
        check("dry", look(DRYDAY), ("dry", 0, "NO RAIN 2H"))
        check("rain all the way", look((0.5,) * 12), ("raining", 0, "RAIN FOR 2H+"))
        check("only eight slots count", look((0.0,) * 8 + (2.0,) * 4), ("dry", 0, "NO RAIN 2H"))
        check("the same forecast an hour later", look((0.0,) * 8 + (2.0,) * 4, 3600), ("starts", 3600, "RAIN IN 60 MIN"))
        check("a forecast that has run out", look(SOON, 4 * 3600), ("none", 0, "NO FORECAST"))
        check("amounts", (amount(2.44, "C"), amount(2.54, "F"), amount(0.0, "C")), ("2.4 MM", "0.10 INCH", "0.0 MM"))
        check("age", [age_text(m) for m in (31, 59, 60, 150, 2880)],
              ["UPDATED 31M AGO", "UPDATED 59M AGO", "UPDATED 1H AGO", "UPDATED 2H AGO", "UPDATED 2D AGO"])
        # the app: attention once, for a minute, when rain is 15 minutes away
        a, f = _app()
        data = _data(SOON)
        def snap():
            return a.view(data, T0, "", f.now(), f.mono())
        v = a.view(None, 0.0, "URLError", f.now(), f.mono())
        check("nothing fetched yet", (v["wait"], v["err"], attention(v)), ("AUTO", "URLError", False))
        f.go(300); v = snap()
        check("25 minutes ahead: no alert", (v["state"], v["mins"], v["bars"][:4], v["total"], attention(v)),
              ("starts", 25, [0, 0, 3, 9], "4.5 MM", False))
        f.go(599); check("a second before the quarter hour", attention(snap()), False)
        f.go(1); v = snap()
        check("15 minutes ahead: attention", (v["mins"], v["alert"], attention(v)), (15, True, True))
        f.go(ALERT_S - 1); check("for a minute", attention(snap()), True)
        f.go(1); v = snap()
        check("then no longer", (attention(v), v["mins"]), (False, 15))
        f.go(600); check("not again for the same rain", attention(snap()), False)
        f.go(240); v = snap()
        check("now it rains", (v["state"], attention(v)), ("stops", False))
        data = _data((0.0, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), t0=f.now())
        check("a shower right after: not within the hour", (snap()["state"], attention(snap())), ("starts", False))
        f.go(1800); data = _data(DRYDAY, t0=f.now()); snap()
        f.go(REARM_S); data = _data((0.0, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), t0=f.now())
        check("an hour later a new one counts", attention(snap()), True)
        a.on_key("F10")
        check("a key answers it, and switches to inches", (attention(snap()), snap()["total"]), (False, "0.01 INCH"))
        b, f = _app()
        data2 = _data(SOON)
        f.go(900)
        check("rain already near at the first look", attention(b.view(data2, T0, "", f.now(), f.mono())), True)
        b.on_key("F11")
        v = b.view(data2, T0, "", f.now(), f.mono())
        check("another place waits for its own data", (b.s["loc"], v["wait"], attention(v)), ("NEW YORK", "NEW YORK", False))
        v = b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "", f.now(), f.mono())
        check("a city picked by hand does not interrupt", (v["state"], attention(v)), ("starts", False))
        v = b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "TimeoutError", T0 + 2400, f.mono())
        check("stale data is flagged", (v["old"], age_text(v["old"])), (40, "UPDATED 40M AGO"))
        check("fresh data is not", b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "", T0 + 1800, f.mono())["old"], 0)
        check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
        shots = [x[1] for x in previews()] + [v, snap(), a.view(None, 0.0, "", 0.0), a.view(None, 0.0, "URLError", 0.0, -1),
                                               dict(snap(), alert=True), dict(snap(), hint=True),
                                               a.view(_data(SOON), T0, "", T0 + 5 * 3600, 0.0)]
        for sn in shots:
            render(sn)
            check("attention answers yes or no", attention(sn) in (True, False), True)
        print("rain sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_tempgraph():
    APP = "tempgraph"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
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
            footer(cv, "F11 CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
            return cv
        unit = "%" if s["mode"] == 2 else "\u00b0"
        header(cv, title, accent, "F11 CITY" if s["hint"] else short(s["name"], R - L - smooth_width(title, 8, 0.17) - 6),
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
            footer(cv, "F9 VIEW  F10 C/F")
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
    return locals()

def _page_airquality():
    APP = "airquality"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x7A: "F11"}
    REPEAT = ()
    POLL_S, GEO_MAX_AGE = 1800, 7 * 86400
    CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
              ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
              ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
              ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
              ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
              ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
              ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
              ("AUCKLAND", -36.85, 174.76)]
    LOCS = ["AUTO"] + [c[0] for c in CITIES]
    URL = ("https://air-quality-api.open-meteo.com/v1/air-quality?latitude=%.2f&longitude=%.2f&timezone=auto"
           "&current=us_aqi,european_aqi,pm2_5,pm10,ozone,nitrogen_dioxide")
    MAROON = (190, 40, 70)
    # upper end of each band, its name, its colour; the last value is where the ring is full
    SCALES = {"US": (((50, "GOOD", SYS_GREEN), (100, "MODERATE", SYS_YELLOW), (150, "SENSITIVE GROUPS", SYS_ORANGE),
                      (200, "UNHEALTHY", SYS_RED), (300, "VERY UNHEALTHY", SYS_PURPLE), (10 ** 9, "HAZARDOUS", MAROON)), 300),
              "EU": (((20, "GOOD", SYS_CYAN), (40, "FAIR", SYS_GREEN), (60, "MODERATE", SYS_YELLOW), (80, "POOR", SYS_ORANGE),
                      (100, "VERY POOR", SYS_RED), (10 ** 9, "EXTREMELY POOR", SYS_PURPLE)), 120)}
    PARTS = (("pm25", "PM2.5"), ("pm10", "PM10"), ("o3", "O3"), ("no2", "NO2"))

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

    def age_text(minutes):
        if minutes < 60: return "UPDATED %dM AGO" % minutes
        if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
        return "UPDATED %dD AGO" % (minutes // 1440)

    def _num(v):
        """A whole number for the screen, or None when the value is missing or not a number."""
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None
        return int(round(max(0.0, min(9999.0, v))))

    def parse(j):
        """Open-Meteo air quality JSON -> dict(us, eu, pm25, pm10, o3, no2); a missing value is None."""
        c = j.get("current")
        c = c if isinstance(c, dict) else {}
        d = dict(us=_num(c.get("us_aqi")), eu=_num(c.get("european_aqi")), pm25=_num(c.get("pm2_5")),
                 pm10=_num(c.get("pm10")), o3=_num(c.get("ozone")), no2=_num(c.get("nitrogen_dioxide")))
        if d["us"] is None and d["eu"] is None:
            raise ValueError("no index in the answer")
        return d

    def category(aqi, scale):
        """Index of the band a value falls in (0 = the best)."""
        bands = SCALES[scale][0]
        return next(i for i, b in enumerate(bands) if aqi <= b[0])

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"scale": "US", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
            self.s = load_settings(d) if persist else d
            if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
            if self.s["scale"] not in SCALES: self.s["scale"] = "US"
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
                self.s["scale"] = "EU" if self.s["scale"] == "US" else "US"
            elif key == "F11":
                self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
                self.poller.poke()
            self.hint_until = self.mono() + 5
            self._save()
        def view(self, data, at, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            sc = self.s["scale"]
            base = dict(scale=sc, hint=mono < self.hint_until)
            if not data or data.get("loc") != self.s["loc"]:
                return dict(base, wait=self.s["loc"], err=err)
            aqi = data["us" if sc == "US" else "eu"]
            return dict(base, wait="", err=err, name=data["name"], aqi=aqi, cat=-1 if aqi is None else category(aqi, sc),
                        parts=[data[k] for k, _ in PARTS], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0)
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, self.now(), self.mono())

    ACCENT = SYS_GREEN

    def short(name, room, size=8, weight=0.14):
        """The name cut to fit `room` pixels."""
        while name and smooth_width(name, size, weight) > room:
            name = name[:-1].rstrip()
        return name

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "AIR QUALITY", 10, 12, ACCENT, 0.17)
            place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
            csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
            if s["err"]:
                csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
                csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
            else:
                csmooth(cv, "LOADING", 52, 8, LABEL2)
            footer(cv, "F11 CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
            return cv
        bands, full = SCALES[s["scale"]]
        header(cv, "AIR", ACCENT, short(s["name"], R - L - 26))
        cx, cy, rad = L + 21, 34, 18
        if s["cat"] < 0:                           # this index is missing from the answer (the other may be there)
            cv.ring(cx, cy, rad, 5, GRAY5)
            csmooth(cv, "--", cy - 6, 12, GRAY2, 0.17, cx)
            words, colour = ["NO INDEX"], LABEL2
        else:
            colour = bands[s["cat"]][2]
            cv.ring(cx, cy, rad, 5, tuple(v // 5 for v in colour))
            cv.ring(cx, cy, rad, 5, colour, max(0.03, min(1.0, s["aqi"] / float(full))))
            num = str(s["aqi"])
            size = fit_size(num, 25, (15, 13, 11, 9), 0.17)
            csmooth(cv, num, cy - size // 2, size, LABEL, 0.17, cx)
            words = bands[s["cat"]][1].split()
        x = L + 47
        size = min(fit_size(w, R - x + 1, (11, 10, 9, 8, 7), 0.17) for w in words)
        y = 15 if len(words) > 1 else 20
        for i, w in enumerate(words):
            draw_smooth(cv, w, x, y + i * (size + 3), size, colour, 0.17)
        draw_smooth(cv, "US AQI" if s["scale"] == "US" else "EUROPEAN AQI", x, y + len(words) * (size + 3) + 2, 7, LABEL2, 0.15)
        for i, ((_, label), v) in enumerate(zip(PARTS, s["parts"])):
            (x0, x1), y = ((L, CX - 5) if i % 2 == 0 else (CX + 5, R)), 57 + (i // 2) * 9
            draw_smooth(cv, label, x0, y, 7, LABEL2, 0.15)
            rsmooth(cv, "--" if v is None else str(v), x1, y, 7, LABEL if v is not None else GRAY2, 0.17)
        if s["hint"]:
            footer(cv, "F9 US/EU  F11 CITY")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        else:
            footer(cv, "MICROGRAMS PER M3", GRAY2)
        return cv

    # one real answer (London, a clean morning), trimmed; the others are the same shape with other numbers
    SAMPLE = {"latitude": 51.5, "longitude": -0.1, "utc_offset_seconds": 0, "timezone": "Europe/London",
              "current": {"time": "2026-12-02T06:00", "interval": 3600, "us_aqi": 31, "european_aqi": 25, "pm2_5": 3.3,
                          "pm10": 9.1, "ozone": 69.0, "nitrogen_dioxide": 7.6}}
    SMOG = {"current": {"us_aqi": 168, "european_aqi": 96, "pm2_5": 88.4, "pm10": 141.7, "ozone": 12.0,
                        "nitrogen_dioxide": 61.3}}
    HAZE = {"current": {"us_aqi": 112, "european_aqi": 67, "pm2_5": 39.6, "pm10": 58.2, "ozone": 104.0,
                        "nitrogen_dioxide": 33.8}}

    def _app(**kw):
        a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        one = _app().view(dict(parse(SAMPLE), name="LONDON", loc="AUTO"), 1000.0, "", 1000.0)
        two = _app(loc="DELHI").view(dict(parse(SMOG), name="DELHI", loc="DELHI"), 1000.0, "", 1000.0)
        three = _app(loc="BANGKOK", scale="EU").view(dict(parse(HAZE), name="BANGKOK", loc="BANGKOK"), 1000.0, "", 1000.0)
        return [("1_good.png", one), ("2_unhealthy.png", two), ("3_european.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(SAMPLE)
        check("a real answer", d, dict(us=31, eu=25, pm25=3, pm10=9, o3=69, no2=8))
        d2 = parse({"current": {"us_aqi": 40, "european_aqi": None, "pm2_5": "x", "pm10": float("nan"), "ozone": True}})
        check("odd and missing values become None", d2, dict(us=40, eu=None, pm25=None, pm10=None, o3=None, no2=None))
        for bad in ({}, {"current": None}, {"current": {"pm2_5": 3}}, {"current": [1]}):
            try:
                parse(bad); check("no index at all is an error", "no error", "ValueError")
            except ValueError:
                pass
        def names(scale, values):
            return [SCALES[scale][0][category(v, scale)][1] for v in values]
        check("US bands", names("US", (0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500, 9999)),
              ["GOOD", "GOOD", "MODERATE", "MODERATE", "SENSITIVE GROUPS", "SENSITIVE GROUPS", "UNHEALTHY", "UNHEALTHY",
               "VERY UNHEALTHY", "VERY UNHEALTHY", "HAZARDOUS", "HAZARDOUS", "HAZARDOUS"])
        check("European bands", names("EU", (0, 20, 21, 40, 41, 60, 61, 80, 81, 100, 101, 250)),
              ["GOOD", "GOOD", "FAIR", "FAIR", "MODERATE", "MODERATE", "POOR", "POOR", "VERY POOR", "VERY POOR",
               "EXTREMELY POOR", "EXTREMELY POOR"])
        a = _app()
        v = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
        data = dict(d, name="LONDON", loc="AUTO")
        v = a.view(data, 1000.0, "", 1000.0)
        check("US view", (v["aqi"], v["cat"], v["parts"], v["old"], v["scale"]), (31, 0, [3, 9, 69, 8], 0, "US"))
        a.on_key("F9")
        v = a.view(data, 1000.0, "", 1000.0)
        check("F9: European index, FAIR", (v["aqi"], v["cat"], v["scale"], a.s["scale"]), (25, 1, "EU", "EU"))
        v = a.view(dict(d2, name="X", loc="AUTO"), 1000.0, "", 1000.0)
        check("an index that is missing shows as such", (v["aqi"], v["cat"]), (None, -1))
        a.on_key("F9")
        old = a.view(data, 1000.0, "TimeoutError", 1000.0 + 3 * POLL_S + 60)
        check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(data, 1000.0, "", 1000.0 + POLL_S)["old"]),
              (91, "UPDATED 1H AGO", 0))
        a.on_key("F11")
        check("another place waits for its own data", (a.s["loc"], a.view(data, 1000.0, "", 1000.0)["wait"]),
              ("NEW YORK", "NEW YORK"))
        check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
        shots = [x[1] for x in previews()] + [v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                               a.view(None, 0.0, "URLError", 0.0, -1)]
        for scale in SCALES:
            for top, _, _ in SCALES[scale][0]:
                n = min(top, 500)
                shots.append(dict(old, scale=scale, aqi=n, cat=category(n, scale), old=0))
        for sn in shots:
            render(sn)
        print("airquality sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_uv():
    APP = "uv"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x7A: "F11"}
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
    URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&timeformat=unixtime"
           "&current=uv_index&hourly=uv_index&daily=uv_index_max&forecast_days=1")
    # a whole-number index up to this value, the category, its colour, what to do about it
    BANDS = ((2, "LOW", SYS_GREEN, "NO PROTECTION NEEDED"), (5, "MODERATE", SYS_YELLOW, "SUNSCREEN AT MIDDAY"),
             (7, "HIGH", SYS_ORANGE, "SUNSCREEN AND A HAT"), (10, "VERY HIGH", SYS_RED, "AVOID THE MIDDAY SUN"),
             (10 ** 9, "EXTREME", SYS_PURPLE, "STAY IN THE SHADE"))
    CHART_W = 115                                  # the curve spans L..R, one pixel for 12.5 minutes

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
        """Open-Meteo JSON -> dict(off, hours=[(time, uv)] in time order, cur, dmax); cur and dmax may be None."""
        off = j.get("utc_offset_seconds")
        off = int(off) if _real(off) else 0
        h = j.get("hourly") if isinstance(j.get("hourly"), dict) else {}
        hours = []
        for t, v in zip(h.get("time") or [], h.get("uv_index") or []):
            if _real(v):
                try:
                    hours.append((stamp(t, off), max(0.0, float(v))))
                except (ValueError, TypeError, OverflowError):
                    pass
        c = j.get("current") if isinstance(j.get("current"), dict) else {}
        cur = max(0.0, float(c["uv_index"])) if _real(c.get("uv_index")) else None
        d = j.get("daily") if isinstance(j.get("daily"), dict) else {}
        dm = (d.get("uv_index_max") or [None])[0]
        if not hours and cur is None:
            raise ValueError("no UV index in the answer")
        return dict(off=off, hours=sorted(hours), cur=cur, dmax=float(dm) if _real(dm) else None)

    def category(uv):
        """Index of the band of a UV value; the bands are defined on the rounded index (2.5 counts as 3)."""
        n = int(uv + 0.5)
        return next(i for i, b in enumerate(BANDS) if n <= b[0])

    def at_time(hours, now):
        """The curve read at `now` (straight between the hours), or None outside it."""
        for (t0, v0), (t1, v1) in zip(hours, hours[1:]):
            if t0 <= now <= t1 and t1 > t0:
                return v0 + (v1 - v0) * (now - t0) / float(t1 - t0)
        if hours and hours[-1][0] <= now < hours[-1][0] + 3600:
            return hours[-1][1]
        return None

    def summary(d, now):
        """What the page shows for parsed data at a moment: the value now, the day's peak and when, the curve."""
        hours, off = d["hours"], d["off"]
        uv = at_time(hours, now)
        if uv is None:                             # the day in the answer is over (or has not begun): no curve to trust
            uv = d["cur"] if d["cur"] is not None and not hours else None
        peak, peak_at = d["dmax"], ""
        if hours:
            t, v = max(hours, key=lambda x: (x[1], -x[0]))
            peak = v if peak is None else max(peak, v)
            if v > 0:
                peak_at = time.strftime("%H:%M", time.gmtime(t + off))
        span = float(hours[-1][0] - hours[0][0]) if len(hours) > 1 else 0.0
        pts = [(int(round((t - hours[0][0]) / span * (CHART_W - 1))), int(round(v * 10))) for t, v in hours] if span else []
        nowx = int(round((now - hours[0][0]) / span * (CHART_W - 1))) if span and hours[0][0] <= now <= hours[-1][0] else -1
        ticks = []
        for t, _ in hours:                         # labels at 06, 12 and 18 local time
            hh = (t + off) // 3600 % 24
            if span and hh in (6, 12, 18) and (t + off) % 3600 == 0:
                ticks.append((int(round((t - hours[0][0]) / span * (CHART_W - 1))), "%02d" % hh))
        return dict(uv=None if uv is None else int(round(uv * 10)), peak=None if peak is None else int(round(peak * 10)),
                    peak_at=peak_at, pts=pts, nowx=nowx, ticks=ticks)

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
            self.s = load_settings(d) if persist else d
            if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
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
            if key == "F11":
                self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
                self.poller.poke()
                self._save()
            self.hint_until = self.mono() + 5
        def view(self, data, at, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            base = dict(hint=mono < self.hint_until)
            if not data or data.get("loc") != self.s["loc"]:
                return dict(base, wait=self.s["loc"], err=err)
            return dict(base, wait="", err=err, name=data["name"], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0,
                        **summary(data, now))
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, self.now(), self.mono())

    ACCENT = SYS_YELLOW
    PLOT_Y, PLOT_H = 44, 21                        # the curve stands on y = PLOT_Y + PLOT_H

    def short(name, room, size=8, weight=0.14):
        """The name cut to fit `room` pixels."""
        while name and smooth_width(name, size, weight) > room:
            name = name[:-1].rstrip()
        return name

    def index_text(tenths):
        """A UV value as people say it: a whole number."""
        return str(int(tenths / 10.0 + 0.5))

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "UV INDEX", 10, 12, ACCENT, 0.17)
            place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
            csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
            if s["err"]:
                csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
                csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
            else:
                csmooth(cv, "LOADING", 52, 8, LABEL2)
            footer(cv, "F11 CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
            return cv
        header(cv, "UV", ACCENT, short(s["name"], R - L - 22))
        band = BANDS[category(s["uv"] / 10.0)] if s["uv"] is not None else None
        num = index_text(s["uv"]) if band else "--"
        draw_smooth(cv, num, L, 14, 24, band[2] if band else GRAY2, 0.16)
        x = L + smooth_width(num, 24, 0.16) + 7
        word = band[1] if band else "NO DATA NOW"
        draw_smooth(cv, word, x, 15, fit_size(word, R - x + 1, (11, 10, 9, 8, 7), 0.17), band[2] if band else LABEL2, 0.17)
        if s["peak"] is not None:
            peak = "MAX " + index_text(s["peak"])
            tails = (" AT " + s["peak_at"], " " + s["peak_at"], "") if s["peak_at"] else (" TODAY", "")
            peak += next(t for t in tails if smooth_width(peak + t, 7, 0.15) <= R - x + 1 or not t)
            draw_smooth(cv, peak, x, 30, 7, LABEL2, 0.15)
        base = PLOT_Y + PLOT_H
        cv.rect(L, base, CHART_W, 1, GRAY5)
        if len(s["pts"]) > 1:
            top = max(30, max(v for _, v in s["pts"]))         # at least 0..3, so that a winter day stays a low curve
            ys, (px, pv) = {}, s["pts"][0]
            for qx, qv in s["pts"][1:]:                        # the value under every pixel column
                for xx in range(px, qx + 1):
                    ys[xx] = pv + (qv - pv) * (xx - px) / float(max(1, qx - px))
                px, pv = qx, qv
            for xx, v in ys.items():                           # filled in the colour of each moment's category
                hgt = int(round(PLOT_H * v / float(top)))
                if hgt > 0:
                    cv.rect(L + xx, base - hgt, 1, hgt, tuple(c * 2 // 5 for c in BANDS[category(v / 10.0)][2]))
            cv.polyline([(L + xx + 0.5, base - PLOT_H * ys[xx] / float(top)) for xx in sorted(ys)[::3] + [max(ys)]],
                        1.3, LABEL2)
            if s["nowx"] in ys:
                ny = base - PLOT_H * ys[s["nowx"]] / float(top)
                for yy in range(PLOT_Y - 2, base, 2):
                    cv.pset(L + s["nowx"], yy, GRAY1)
                cv.dot(L + s["nowx"] + 0.5, ny, 3.0, BLACK)
                cv.dot(L + s["nowx"] + 0.5, ny, 2.0, LABEL)
        for xx, label in s["ticks"]:
            csmooth(cv, label, base + 3, 7, GRAY2, 0.15, L + xx)
        if s["hint"]:
            footer(cv, "F11 CITY")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        elif band:
            footer(cv, band[3], GRAY1)
        return cv

    def sample(day0, off, uv, cur=None):
        """An answer in Open-Meteo's shape for one local day starting at day0 (seconds since 1970, local midnight)."""
        return {"utc_offset_seconds": off, "current": {"time": day0, "interval": 900, "uv_index": cur},
                "hourly": {"time": [day0 + i * 3600 for i in range(len(uv))], "uv_index": list(uv)},
                "daily": {"time": [day0], "uv_index_max": [max(uv)]}}

    DAY0 = 1796169600                              # 2026-12-02 00:00 UTC
    SUMMER = (0, 0, 0, 0, 0, 0.1, 0.6, 1.5, 2.9, 4.6, 6.3, 7.6, 8.3, 8.2, 7.3, 5.9, 4.2, 2.6, 1.2, 0.3, 0, 0, 0, 0)
    TROPIC = (0, 0, 0, 0, 0, 0, 0.4, 1.9, 4.6, 7.8, 10.4, 12.1, 12.6, 11.5, 9.0, 6.1, 3.2, 1.0, 0.1, 0, 0, 0, 0, 0)
    WINTER = (0, 0, 0, 0, 0, 0, 0, 0, 0.05, 0.3, 0.6, 0.85, 0.9, 0.7, 0.4, 0.1, 0, 0, 0, 0, 0, 0, 0, 0)
    # the start of one real answer as saved (London in December, ISO local times, a 24-hour window from 06:00)
    REAL = {"utc_offset_seconds": 0, "current": {"time": "2026-12-02T06:15", "interval": 900, "uv_index": 0.0},
            "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(6, 13)], "uv_index": [0.0, 0.0, 0.0, 0.0, 0.0, 0.15, 0.0]},
            "daily": {"time": ["2026-12-02"], "uv_index_max": [0.15]}}

    def _app(**kw):
        a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def _data(uv, off=0, name="LONDON", loc="AUTO"):
        return dict(parse(sample(DAY0 - off, off, uv)), name=name, loc=loc)

    def previews():
        t = DAY0 + 10 * 3600 + 20 * 60                         # 10:20 local in each place
        one = _app(loc="SYDNEY").view(_data(SUMMER, 39600, "SYDNEY", "SYDNEY"), t - 39600, "", t - 39600)
        two = _app(loc="SINGAPORE").view(_data(TROPIC, 28800, "SINGAPORE", "SINGAPORE"), t - 28800 + 9000, "", t - 28800 + 9000)
        three = _app().view(_data(WINTER), t, "", t + 5 * 3600 + 1800)
        return [("1_high.png", one), ("2_extreme.png", two), ("3_winter_old.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("categories", [BANDS[category(v)][1] for v in (0, 2.4, 2.5, 5.4, 5.5, 7.4, 7.5, 10.4, 10.5, 14)],
              ["LOW", "LOW", "MODERATE", "MODERATE", "HIGH", "HIGH", "VERY HIGH", "VERY HIGH", "EXTREME", "EXTREME"])
        d = parse(sample(DAY0 - 39600, 39600, SUMMER, 6.5))
        check("parsed", (d["off"], len(d["hours"]), d["hours"][12], d["cur"], d["dmax"]),
              (39600, 24, (DAY0 - 39600 + 12 * 3600, 8.3), 6.5, 8.3))
        v = summary(d, DAY0 - 39600 + 10 * 3600 + 1200)
        check("10:20: a third of the way from 6.3 to 7.6", (v["uv"], BANDS[category(v["uv"] / 10.0)][1]), (67, "HIGH"))
        check("the peak and its local hour", (v["peak"], v["peak_at"]), (83, "12:00"))
        check("the now marker and the ticks", (v["nowx"], v["ticks"], v["pts"][0], v["pts"][-1], len(v["pts"])),
              (51, [(30, "06"), (59, "12"), (89, "18")], (0, 0), (114, 0), 24))
        check("before dawn", summary(d, DAY0 - 39600 + 3 * 3600)["uv"], 0)
        v = summary(d, DAY0 - 39600 + 30 * 3600)
        check("after the day in the answer: no value, no marker, the curve stays", (v["uv"], v["nowx"], len(v["pts"])),
              (None, -1, 24))
        r = parse(REAL)
        v = summary(r, 1796192100 + 300)
        check("a real answer with ISO times", (r["hours"][0], r["cur"], r["dmax"], v["uv"], v["peak"], v["peak_at"]),
              ((1796191200, 0.0), 0.0, 0.15, 0, 2, "11:00"))
        check("zero as people read it", (index_text(v["peak"]), index_text(67), index_text(125), index_text(24)),
              ("0", "7", "13", "2"))
        check("a dark day has no hour of maximum", summary(parse(sample(DAY0, 0, (0,) * 24)), DAY0 + 5000)["peak_at"], "")
        odd = parse({"current": {"uv_index": 3.4}, "hourly": {"time": [DAY0, "junk"], "uv_index": [None, 2]}, "daily": None})
        v = summary(odd, DAY0)
        check("only the current value", (odd["hours"], v["uv"], v["peak"], v["pts"], v["nowx"]), ([], 34, None, [], -1))
        for bad in ({}, {"hourly": {"time": [DAY0], "uv_index": [None]}}, {"current": [], "hourly": None}):
            try:
                parse(bad); check("nothing usable is an error", "no error", "ValueError")
            except ValueError:
                pass
        a = _app()
        w = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing fetched yet", (w["wait"], w["err"]), ("AUTO", "URLError"))
        data = _data(SUMMER)
        old = a.view(data, DAY0, "TimeoutError", DAY0 + 4 * POLL_S)
        check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(data, DAY0, "", DAY0 + POLL_S)["old"]),
              (60, "UPDATED 1H AGO", 0))
        check("the same minute gives the same picture", a.view(data, DAY0, "", DAY0 + 36000), a.view(data, DAY0, "", DAY0 + 36030))
        a.on_key("F9")
        check("a key that is not ours changes nothing", a.s["loc"], "AUTO")
        a.on_key("F11")
        check("another place waits for its own data", (a.s["loc"], a.view(data, DAY0, "", DAY0)["wait"]), ("NEW YORK", "NEW YORK"))
        check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
        b = _app()
        shots = [x[1] for x in previews()] + [w, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                               b.view(dict(odd, name="X", loc="AUTO"), DAY0, "", DAY0),
                                               b.view(data, DAY0, "", DAY0 + 30 * 3600),
                                               b.view(_data((0,) * 24), DAY0, "", DAY0 + 40000)]
        for sn in shots:
            render(sn)
        print("uv sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_earthquakes():
    APP = "earthquakes"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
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
                footer(cv, "F11 MAGNITUDE")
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
            footer(cv, "F9/F10 LIST  F11 MAG")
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
    return locals()

def _page_worldnews():
    APP = "worldnews"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    FEED = "https://feeds.bbci.co.uk/news/world/rss.xml"
    POLL_S, ROTATE_S, MAX_ITEMS = 900, 15, 20
    ACCENT = SYS_RED
    TYPE = (14, 12, 11, 10, 9, 8, 7)                         # sizes to try for a headline, largest first
    BOX_W, BOX_TOP, BOX_H = R - L + 1, 14, 59                # where the headline goes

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

    def wrap_px(text, width, size, weight=0.15, cut=False):
        """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
        lines, cur = [], ""
        for word in text.split():
            while smooth_width(word, size, weight) > width:
                if not cut:
                    return None
                n = len(word) - 1
                while n > 1 and smooth_width(word[:n], size, weight) > width:
                    n -= 1
                if cur:
                    lines.append(cur); cur = ""
                lines.append(word[:n]); word = word[n:]
            if cur and smooth_width(cur + " " + word, size, weight) > width:
                lines.append(cur); cur = word
            else:
                cur = cur + " " + word if cur else word
        return lines + [cur] if cur else lines

    def pitch_of(size):
        return size + max(2, int(size * 0.3 + 0.5))

    def fit_block(text, width, height, sizes, weight=0.15):
        """(size, lines, whole): the largest size at which the wrapped text fits the box. If none does, the smallest size
    with the text cut off and '...' at the end (whole is then False)."""
        for size in sizes:
            lines = wrap_px(text, width, size, weight)
            if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
                return size, lines, True
        size = sizes[-1]
        lines = wrap_px(text, width, size, weight, cut=True)
        rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
        if len(lines) <= rows:
            return size, lines, True
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
        return size, lines, False

    def clip(s, width, size, weight=0.15):
        """The text shortened until it is at most `width` pixels wide."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def fetch_feed():
        req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP,
                                                    "Accept": "application/rss+xml, application/xml, text/xml"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(1_000_001)
        if len(data) > 1_000_000:
            raise ValueError("response too large")
        return data

    def parse(feed, limit=MAX_ITEMS):
        """RSS (bytes or text) -> [(headline, published as seconds since 1970 or 0)], in the feed's order."""
        root = xml.etree.ElementTree.fromstring(feed)
        out, seen = [], set()
        for item in root.iter("item"):
            title = clean(item.findtext("title"))
            if not title or title in seen:
                continue
            seen.add(title)
            ts = 0
            try:
                tup = email.utils.parsedate_tz(item.findtext("pubDate") or "")
                if tup:
                    ts = int(email.utils.mktime_tz(tup))
            except (TypeError, ValueError, OverflowError):
                ts = 0
            out.append((title, ts))
            if len(out) >= limit:
                break
        if not out:
            raise ValueError("no headlines")
        return out

    def age(secs):
        """How long ago, in the shortest form: 12M AGO, 3H AGO, 2D AGO."""
        if secs < 60:
            return "JUST NOW"
        if secs < 3600:
            return "%dM AGO" % (secs // 60)
        if secs < 86400:
            return "%dH AGO" % (secs // 3600)
        return "%dD AGO" % (secs // 86400)

    class App:
        def __init__(self, now=time.time, mono=time.monotonic, persist=True):
            self.now, self.mono, self.persist = now, mono, persist       # nothing is saved: the page has no settings
            self.poller = Poller(lambda: parse(fetch_feed()), POLL_S, 120)
            self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
            self.shown, self.ver, self.n = "", -1, 0
            self.hint_until = mono() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def on_key(self, key):
            m = self.mono()
            n = self.n or 1                                  # how many headlines the last snapshot had
            if key == "F9":
                self.idx = (self.idx + 1) % n
            elif key == "F10":
                self.idx = (self.idx - 1) % n
            elif key == "F11":
                self.paused = not self.paused
            self.next_at = m + ROTATE_S                      # the headline just chosen stays for a full turn
            self.hint_until = m + 5
        def view(self, data, at, err, ver=0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            m, now = self.mono(), self.now()
            hint = m < self.hint_until
            if not data:
                return dict(wait=True, err=err, hint=hint)
            n = self.n = len(data)
            if ver != self.ver:                              # a new list: stay on the headline shown if it is still there
                self.ver = ver
                titles = [t for t, _ in data]
                self.idx = titles.index(self.shown) if self.shown in titles else 0
            if self.paused:
                self.next_at = m + ROTATE_S
            elif m >= self.next_at:
                steps = int((m - self.next_at) // ROTATE_S) + 1
                self.idx += steps; self.next_at += steps * ROTATE_S
            self.idx %= n
            title, ts = data[self.idx]
            self.shown = title
            return dict(wait=False, err=bool(err), hint=hint, title=title, i=self.idx + 1, n=n, paused=self.paused,
                        age=age(max(0, int(now - ts)) // 60 * 60) if ts else "", old=now - at > 3 * POLL_S)
        def snapshot(self):
            data, at, err, ver = self.poller.get()
            return self.view(data, at, err, ver)

    HINT = "F9> F10< F11 PAUSE"

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "BBC NEWS", 10, 12, ACCENT, 0.17)
            csmooth(cv, "WORLD", 32, 12, LABEL)
            note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
            csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, "FEEDS.BBCI.CO.UK", GRAY2)
            return cv
        warn = s["old"] or s["err"]
        header(cv, "BBC NEWS", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["n"]), SYS_ORANGE if warn else LABEL2)
        size, lines, _ = fit_block(s["title"], BOX_W, BOX_H, TYPE)
        pitch = pitch_of(size)
        y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
        for ln in lines:
            csmooth(cv, ln, y, size, LABEL, 0.15)
            y += pitch
        if s["hint"]:
            footer(cv, HINT)
        else:
            foot = "  ".join(x for x in (s["age"], "PAUSED" if s["paused"] else "") if x)
            footer(cv, foot, SYS_ORANGE if s["paused"] else GRAY1)
        return cv

    # the head of a real feed answer (trimmed), plus items that test the parser
    SAMPLE = """<?xml version="1.0" encoding="UTF-8"?><rss xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:atom="http://www.w3.org/2005/Atom" version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title><![CDATA[BBC News]]></title><description><![CDATA[BBC News - World]]></description>
<link>https://www.bbc.co.uk/news/world</link><lastBuildDate>Wed, 02 Dec 2026 06:16:41 GMT</lastBuildDate><ttl>15</ttl>
<item><title><![CDATA[Storm brings record snowfall to northern Japan]]></title>
<description><![CDATA[More than two metres fell in a day.]]></description>
<link>https://www.bbc.co.uk/news/articles/a1</link><pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate>
<media:thumbnail width="240" height="133" url="https://ichef.bbci.co.uk/a.png"/></item>
<item><title><![CDATA[Leaders agree ‘historic’ ocean treaty after decade of talks – what happens next?]]></title>
<pubDate>Wed, 02 Dec 2026 03:10:00 GMT</pubDate></item>
<item><title>Café owner wins £2m prize &amp; gives it away</title><pubDate>Mon, 30 Nov 2026 09:00:00 +0100</pubDate></item>
<item><title><![CDATA[Storm brings record snowfall to northern Japan]]></title>
<pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate></item>
<item><title>   </title><pubDate>Wed, 02 Dec 2026 06:04:41 GMT</pubDate></item>
<item><description>no title at all</description></item>
<item><title>Comet visible to naked eye this week</title><pubDate>not a date</pubDate></item>
<item><title>Watch: Rare white whale filmed off Iceland</title></item>
</channel></rss>"""
    SAMPLE_NOW = 1796192201.0                                # 2026-12-02 06:16:41 GMT, when the sample was built

    class FakeClock:
        def __init__(self, wall=SAMPLE_NOW):
            self.t, self.w0 = 1000.0, wall - 1000.0
        def mono(self): return self.t
        def wall(self): return self.w0 + self.t

    def _app():
        c = FakeClock()
        a = App(now=c.wall, mono=c.mono, persist=False)
        a.hint_until = 0
        return a, c

    def previews():
        data = parse(SAMPLE)
        a, c = _app()
        one = a.view(data, c.wall(), "", 1)
        c.t += ROTATE_S
        two = a.view(data, c.wall(), "", 1)
        a.on_key("F9"); a.on_key("F11"); a.hint_until = 0
        three = a.view(data, c.wall(), "", 1)
        return [("1_headline.png", one), ("2_long.png", two), ("3_paused.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        data = parse(SAMPLE)
        check("headlines in feed order, without repeats and empty ones", [t for t, _ in data],
              ["STORM BRINGS RECORD SNOWFALL TO NORTHERN JAPAN",
               "LEADERS AGREE 'HISTORIC' OCEAN TREATY AFTER DECADE OF TALKS - WHAT HAPPENS NEXT?",
               "CAFE OWNER WINS GBP 2M PRIZE & GIVES IT AWAY", "COMET VISIBLE TO NAKED EYE THIS WEEK",
               "WATCH: RARE WHITE WHALE FILMED OFF ICELAND"])
        check("dates, with a time zone, unreadable and missing", [ts for _, ts in data],
              [1796191481, 1796181000, 1796025600, 0, 0])
        check("bytes parse too, and the limit holds", [t for t, _ in parse(SAMPLE.encode("utf-8"), 2)], [t for t, _ in data[:2]])
        for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>", "<rss><channel><item>"):
            try:
                parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
            except Exception:
                pass
        check("clean()", [clean(x) for x in ("Zürich — “quoted”; 50% [live]", None, 12, "日本 a\tb\nc", "a|b ~ c")],
              ["ZURICH - 'QUOTED', 50% (LIVE)", "", "", "A B C", "A/B C"])
        check("clip()", (clip("NO DATA: " + "X" * 40, 60, 7)[:10], smooth_width(clip("W" * 40, 60, 7), 7) <= 60, clip("", 9, 7),
                         smooth_width(HINT, 7) <= R - L + 1), ("NO DATA: X", True, "", True))
        check("age()", [age(x) for x in (0, 59, 60, 3599, 3600, 86399, 86400, 200000)],
              ["JUST NOW", "JUST NOW", "1M AGO", "59M AGO", "1H AGO", "23H AGO", "1D AGO", "2D AGO"])
        size, lines, whole = fit_block("SHORT ONE", BOX_W, BOX_H, TYPE)
        check("a short headline is large", (size, lines, whole), (14, ["SHORT ONE"], True))
        for text in [t for t, _ in data] + ["A" * 70, "WORD " * 60, "SUPERCALIFRAGILISTICEXPIALIDOCIOUS " * 3, "X"]:
            size, lines, whole = fit_block(text, BOX_W, BOX_H, TYPE)
            check("block fits the box: " + text[:16],
                  (all(smooth_width(ln, size) <= BOX_W for ln in lines),
                   len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
        check("too long: cut with dots", (fit_block("WORD " * 60, BOX_W, BOX_H, TYPE)[2],
                                          fit_block("WORD " * 60, BOX_W, BOX_H, TYPE)[1][-1][-3:]), (False, "..."))
        check("a long word needs cutting", (wrap_px("A" * 70, BOX_W, 7), len(wrap_px("A" * 70, BOX_W, 7, cut=True)) > 1),
              (None, True))
        a, c = _app()
        v = a.view(None, 0.0, "URLError")
        check("nothing yet", (v["wait"], v["err"]), (True, "URLError"))
        v = a.view(data, c.wall(), "", 1)
        check("first headline", (v["i"], v["n"], v["age"], v["old"], v["paused"]), (1, 5, "12M AGO", False, False))
        c.t += ROTATE_S - 1
        check("stays for its turn", a.view(data, c.wall() - ROTATE_S, "", 1)["i"], 1)
        c.t += 1
        check("then the next", a.view(data, c.wall(), "", 1)["i"], 2)
        c.t += ROTATE_S * 4
        check("round the end, also after a long gap", a.view(data, c.wall(), "", 1)["i"], 1)
        a.on_key("F10")
        check("F10 goes back round the start", a.view(data, c.wall(), "", 1)["i"], 5)
        a.on_key("F9"); a.on_key("F9")
        c.t += ROTATE_S - 1
        v = a.view(data, c.wall(), "", 1)
        check("F9 goes on, and a chosen headline gets a full turn", (v["i"], v["hint"]), (2, False))
        a.on_key("F11"); c.t += ROTATE_S * 7
        v = a.view(data, c.wall(), "", 1)
        check("paused: it stays", (v["i"], v["paused"]), (2, True))
        a.on_key("F9")
        check("browsing works while paused", a.view(data, c.wall(), "", 1)["i"], 3)
        a.on_key("F11"); c.t += ROTATE_S
        v = a.view(data, c.wall(), "", 1)
        check("resumed", (v["i"], v["paused"]), (4, False))
        newer = [("FRESH STORY", 0)] + data
        check("a new list keeps the headline on screen", a.view(newer, c.wall(), "", 2)["i"], 5)
        check("unless it has gone", a.view(newer[:2], c.wall(), "", 3)["i"], 1)
        c.t += 3 * POLL_S + 1
        v = a.view(data, c.wall() - 3 * POLL_S - 1, "URLError", 4)
        check("old data is flagged", (v["old"], v["err"], v["wait"]), (True, True, False))
        b, c = _app()
        b.on_key("F9"); b.on_key("F10"); b.on_key("F11"); b.on_key("F5")
        v0 = b.view(None, 0.0, "")
        check("keys before any data do no harm", (b.idx, v0["wait"], v0["hint"]), (0, True, True))
        for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "")), ("", a.view(None, 0.0, "HTTPError")),
                                   ("", dict(v, hint=True)), ("", dict(v, title="A" * 300, age=""))]:
            render(sn)
        print("worldnews sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_onthisday():
    APP = "onthisday"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = (0x78, 0x79)
    URL = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/%02d/%02d"
    POLL_S, ROTATE_S, KEEP = 86400, 20, 8
    ACCENT = SYS_YELLOW
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    TYPE = (10, 9, 8, 7)                                     # sizes to try for the event, largest first
    BOX_W, BOX_TOP, BOX_H = R - L + 1, 22, 52                # where the event's text goes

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

    def wrap_px(text, width, size, weight=0.15, cut=False):
        """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
        lines, cur = [], ""
        for word in text.split():
            while smooth_width(word, size, weight) > width:
                if not cut:
                    return None
                n = len(word) - 1
                while n > 1 and smooth_width(word[:n], size, weight) > width:
                    n -= 1
                if cur:
                    lines.append(cur); cur = ""
                lines.append(word[:n]); word = word[n:]
            if cur and smooth_width(cur + " " + word, size, weight) > width:
                lines.append(cur); cur = word
            else:
                cur = cur + " " + word if cur else word
        return lines + [cur] if cur else lines

    def pitch_of(size):
        return size + max(2, int(size * 0.3 + 0.5))

    def fit_block(text, width, height, sizes, weight=0.15):
        """(size, lines, whole): the largest size at which the wrapped text fits the box. If none does, the smallest size
    with the text cut off and '...' at the end (whole is then False)."""
        for size in sizes:
            lines = wrap_px(text, width, size, weight)
            if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
                return size, lines, True
        size = sizes[-1]
        lines = wrap_px(text, width, size, weight, cut=True)
        rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
        if len(lines) <= rows:
            return size, lines, True
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
        return size, lines, False

    def clip(s, width, size, weight=0.15):
        """The text shortened until it is at most `width` pixels wide."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s
    def parse(j):
        """The feed's JSON -> [(year, text)] of every usable event (text cleaned for this screen)."""
        out, seen = [], set()
        events = j.get("events") if isinstance(j, dict) else None
        for e in events if isinstance(events, list) else ():
            if not isinstance(e, dict):
                continue
            year, text = e.get("year"), clean(e.get("text"))
            if type(year) is not int or not -9999 <= year <= 9999 or len(text) < 8 or (year, text) in seen:
                continue
            seen.add((year, text))
            out.append((year, text))
        return out

    def fits(text):
        return fit_block(text, BOX_W, BOX_H, TYPE)[2]

    def pick(events, keep=KEEP):
        """A handful for the day, oldest first: events short enough to be shown whole, spread over the years; if there
    are too few of those, the shortest of the others fill up (they are shown cut off)."""
        good = sorted(e for e in events if fits(e[1]))
        if len(good) > keep:                                 # evenly spaced through history, always with both ends
            good = [good[i * (len(good) - 1) // (keep - 1)] for i in range(keep)] if keep > 1 else good[:1]
        rest = sorted((e for e in events if e not in good and not fits(e[1])), key=lambda e: (len(e[1]), e))
        return sorted(good + rest[:max(0, keep - len(good))])

    def year_text(year):
        return "%d BC" % -year if year < 0 else str(year)

    def ago_text(years):
        return "THIS YEAR" if years <= 0 else "1 YEAR AGO" if years == 1 else "%d YEARS AGO" % years

    class App:
        def __init__(self, today=datetime.date.today, now=time.time, mono=time.monotonic, persist=True):
            self.today, self.now, self.mono, self.persist = today, now, mono, persist     # no settings: nothing is saved
            self.poller = Poller(self._fetch, POLL_S, 300)
            self.idx, self.next_at, self.n = 0, mono() + ROTATE_S, 0
            self.asked, self.ver = None, -1
            self.hint_until = mono() + 8
        def start(self):
            d = self.today()
            self.asked = (d.month, d.day)                    # the poller's first fetch is for this date
            self.poller.start()
        def stop(self): pass
        def _fetch(self):
            d = self.today()
            events = pick(parse(http_json(URL % (d.month, d.day), limit=4_000_000)))
            if not events:
                raise ValueError("no events")
            return dict(md=(d.month, d.day), events=events)
        def on_key(self, key):
            m, n = self.mono(), self.n or 1
            if key == "F9":
                self.idx = (self.idx + 1) % n
            elif key == "F10":
                self.idx = (self.idx - 1) % n
            self.next_at = m + ROTATE_S                      # the event just chosen stays for a full turn
            self.hint_until = m + 5
        def due(self):
            """True once for each new date: the day has changed, so the events must be fetched again."""
            d = self.today()
            md = (d.month, d.day)
            if self.asked is None or md == self.asked:
                return False
            self.asked = md
            return True
        def view(self, data, at, err, ver=0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            m, d = self.mono(), self.today()
            hint = m < self.hint_until
            if not data or not data.get("events"):
                return dict(wait=True, err=err, hint=hint, date="%02d %s" % (d.day, MONTHS[d.month - 1]))
            events = data["events"]
            n = self.n = len(events)
            if ver != self.ver:                              # another day's list starts at its first event
                self.ver, self.idx, self.next_at = ver, 0, m + ROTATE_S
            if m >= self.next_at:
                steps = int((m - self.next_at) // ROTATE_S) + 1
                self.idx += steps; self.next_at += steps * ROTATE_S
            self.idx %= n
            year, text = events[self.idx]
            mo, day = data["md"]
            return dict(wait=False, err=bool(err), hint=hint, year=year_text(year), ago=ago_text(d.year - year), text=text,
                        i=self.idx + 1, n=n, date="%02d %s" % (day, MONTHS[mo - 1]), old=(mo, day) != (d.month, d.day))
        def snapshot(self):
            if self.due():
                self.poller.poke()
            data, at, err, ver = self.poller.get()
            return self.view(data, at, err, ver)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "ON THIS DAY", 10, 12, ACCENT, 0.17)
            csmooth(cv, s["date"], 32, 12, LABEL)
            note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
            csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, "EN.WIKIPEDIA.ORG", GRAY2)
            return cv
        # top line: the year large on the left; the page's name and the date, small, on the right
        side = smooth_width("ON THIS DAY", 7, 0.15)
        ysize = fit_size(s["year"], R - L - side - 5, (15, 13, 11, 9), 0.17)
        draw_smooth(cv, s["year"], L, 2 + (15 - ysize) // 2, ysize, ACCENT, 0.17)
        rsmooth(cv, "ON THIS DAY", R, 2, 7, LABEL2, 0.15)
        warn = s["old"] or s["err"]
        rsmooth(cv, "%s  %d/%d" % (s["date"], s["i"], s["n"]), R, 11, 7, SYS_ORANGE if warn else GRAY1, 0.15)
        size, lines, _ = fit_block(s["text"], BOX_W, BOX_H, TYPE)
        pitch = pitch_of(size)
        y = BOX_TOP + min(4, (BOX_H - (len(lines) * pitch - (pitch - size))) // 2)
        for ln in lines:
            draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
            y += pitch
        footer(cv, "F9 NEXT  F10 BACK" if s["hint"] else s["ago"], GRAY1)
        return cv

    # part of a real answer for 2 December (each event trimmed to the fields that are read), plus entries that test the parser
    SAMPLE = {"events": [
        {"text": "Cannabis is removed from the list of most dangerous drugs of the international drug control treaty by "
                 "the UN Commission on Narcotic Drugs.", "year": 2020, "pages": []},
        {"text": "Enron files for Chapter 11 bankruptcy.", "year": 2001},
        {"text": "Colombian drug lord Pablo Escobar is shot and killed by police in Medellín.", "year": 1993},
        {"text": "Space Shuttle Columbia is launched on STS-35, carrying the ASTRO-1 spacelab observatory.", "year": 1990},
        {"text": "Fidel Castro becomes President of Cuba, replacing Osvaldo Dorticós Torrado.", "year": 1976},
        {"text": "Abu Dhabi, Ajman, Fujairah, Sharjah, Dubai, and Umm al-Quwain form the United Arab Emirates.", "year": 1971},
        {"text": "The United States Environmental Protection Agency begins operations.", "year": 1970},
        {"text": "In a nationally broadcast speech, Cuban leader Fidel Castro declares that he is a Marxist–Leninist "
                 "and that Cuba will adopt Communism.", "year": 1961},
        {"text": "New York City's LaGuardia Airport opens.", "year": 1939},
        {"text": "Puyi becomes Emperor of China at the age of two.", "year": 1908},
        {"text": "Louis-Napoléon Bonaparte becomes Emperor of the French as Napoleon III.", "year": 1852},
        {"text": "Franz Joseph I becomes Emperor of Austria.", "year": 1848},
        {"text": "At Notre Dame Cathedral in Paris, Napoleon Bonaparte crowns himself Emperor of the French.", "year": 1804},
        {"text": "The University of Leipzig opens.", "year": 1409},
        {"text": "Pope Innocent IV arrives at Lyon for the First Council of Lyon.", "year": 1244},
        {"text": "Enron files for Chapter 11 bankruptcy.", "year": 2001},
        {"text": "No year here.", "year": None}, {"text": "A year as text.", "year": "1900"}, {"year": 1950},
        {"text": "日本", "year": 1700}, "not an event", None]}

    class FakeClock:
        def __init__(self, day=datetime.date(2026, 12, 2)):
            self.t, self.day = 1000.0, day
        def mono(self): return self.t
        def today(self): return self.day

    def _app():
        c = FakeClock()
        a = App(today=c.today, now=c.mono, mono=c.mono, persist=False)
        a.hint_until = 0
        return a, c

    def previews():
        data = dict(md=(12, 2), events=pick(parse(SAMPLE)))
        a, c = _app()
        one = a.view(data, 0.0, "", 1)
        a.idx = max(range(len(data["events"])), key=lambda i: len(data["events"][i][1]))      # the longest of them
        two = a.view(data, 0.0, "", 1)
        a.idx = 2
        a.on_key("F9")
        three = a.view(data, 0.0, "", 1)
        return [("1_event.png", one), ("2_long.png", two), ("3_keys.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        ev = parse(SAMPLE)
        check("usable events: no repeats, no bad years, no empty text", (len(ev), ev[1], ev[2]),
              (15, (2001, "ENRON FILES FOR CHAPTER 11 BANKRUPTCY."),
               (1993, "COLOMBIAN DRUG LORD PABLO ESCOBAR IS SHOT AND KILLED BY POLICE IN MEDELLIN.")))
        check("odd answers give no events", [parse(x) for x in ({}, [], None, {"events": None}, {"events": "x"}, {"events": [1]})],
              [[]] * 6)
        chosen = pick(ev)
        check("a handful, oldest first, from both ends of history", (len(chosen), chosen[0][0], chosen[-1][0],
                                                                   chosen == sorted(chosen)), (KEEP, 1244, 2001, True))
        check("all of them can be shown whole", all(fits(t) for _, t in chosen), True)
        long1, long2 = (1500, "LONG " * 40 + "END"), (1600, "LONG " * 30 + "END")
        few = pick([ev[1], long1, long2, ev[9]], 3)
        check("too few short ones: the shortest long one fills up", few, [long2, ev[9], ev[1]])
        check("fewer events than wanted", (pick(ev[1:3]), pick([]), pick(ev, 1)),
              (sorted(ev[1:3]), [], [min(e for e in ev if fits(e[1]))]))
        check("clean()", clean("Marxist–Leninist “x”  café;"), "MARXIST-LENINIST 'X' CAFE,")
        check("years", [year_text(y) for y in (1961, 800, -44)], ["1961", "800", "44 BC"])
        check("ago", [ago_text(y) for y in (65, 1, 0, -2, 2070)],
              ["65 YEARS AGO", "1 YEAR AGO", "THIS YEAR", "THIS YEAR", "2070 YEARS AGO"])
        for text in [t for _, t in ev] + [long1[1], "A" * 90, "X"]:
            size, lines, whole = fit_block(text, BOX_W, BOX_H, TYPE)
            check("block fits the box: " + text[:16],
                  (all(smooth_width(ln, size) <= BOX_W for ln in lines),
                   len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
        check("a long one is cut with dots", fit_block(long1[1], BOX_W, BOX_H, TYPE)[1][-1][-3:], "...")
        a, c = _app()
        v = a.view(None, 0.0, "URLError")
        check("nothing yet", (v["wait"], v["err"], v["date"]), (True, "URLError", "02 DEC"))
        data = dict(md=(12, 2), events=chosen)
        v = a.view(data, 0.0, "", 1)
        check("first event", (v["year"], v["ago"], v["i"], v["n"], v["date"], v["old"]),
              ("1244", "782 YEARS AGO", 1, KEEP, "02 DEC", False))
        c.t += ROTATE_S - 1
        check("stays for its turn", a.view(data, 0.0, "", 1)["i"], 1)
        c.t += 1
        check("then the next", a.view(data, 0.0, "", 1)["i"], 2)
        c.t += ROTATE_S * (KEEP + 1)
        check("round the end after a long gap", a.view(data, 0.0, "", 1)["i"], 3)
        a.on_key("F10"); a.on_key("F10"); a.on_key("F10")
        check("F10 goes back round the start", a.view(data, 0.0, "", 1)["i"], KEEP)
        a.on_key("F9"); c.t += ROTATE_S - 1
        v = a.view(data, 0.0, "", 1)
        check("F9 goes on; the chosen one gets a full turn; the hint has ended", (v["i"], v["hint"]), (1, False))
        a.on_key("F11")
        check("F11 is not this page's key", (a.view(data, 0.0, "", 1)["i"], 0x7A in KEYS), (1, False))
        # the date changes
        a.asked = (12, 2)
        check("same day: nothing to fetch", a.due(), False)
        c.day = datetime.date(2026, 12, 3)
        check("a new day asks once", (a.due(), a.due()), (True, False))
        v = a.view(data, 0.0, "", 1)
        check("yesterday's list is marked until the new one arrives", (v["old"], v["date"]), (True, "02 DEC"))
        a.on_key("F9")
        v = a.view(dict(md=(12, 3), events=chosen[:3]), 0.0, "", 2)
        check("the new list starts at its first event", (v["old"], v["date"], v["i"], v["n"]), (False, "03 DEC", 1, 3))
        b, c = _app()
        check("before start nothing is asked", b.due(), False)
        b.on_key("F9"); b.on_key("F10")
        check("keys before any data do no harm", (b.idx, b.view({}, 0.0, "")["wait"]), (0, True))
        for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "")), ("", a.view(None, 0.0, "HTTPError")),
                                   ("", dict(v, old=True, year="1200 BC", text="A" * 300, hint=True))]:
            render(sn)
        print("onthisday sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_holidays():
    APP = "holidays"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    URL = "https://date.nager.at/api/v3/NextPublicHolidays/%s"
    POLL_S = 12 * 3600
    ACCENT = SYS_PINK
    COUNTRIES = (("US", "UNITED STATES"), ("GB", "UNITED KINGDOM"), ("CA", "CANADA"), ("AU", "AUSTRALIA"),
                 ("NZ", "NEW ZEALAND"), ("IE", "IRELAND"), ("DE", "GERMANY"), ("FR", "FRANCE"), ("ES", "SPAIN"),
                 ("IT", "ITALY"), ("NL", "NETHERLANDS"), ("SE", "SWEDEN"), ("PL", "POLAND"), ("JP", "JAPAN"),
                 ("KR", "SOUTH KOREA"), ("CN", "CHINA"), ("HK", "HONG KONG"), ("SG", "SINGAPORE"), ("BR", "BRAZIL"),
                 ("MX", "MEXICO"), ("ZA", "SOUTH AFRICA"))
    CODES = [c for c, _ in COUNTRIES]
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    TYPE = (14, 12, 11, 10, 9, 8, 7)                         # sizes to try for the holiday's name, largest first
    BOX_W, BOX_TOP, BOX_H = R - L + 1, 13, 30                # where the name goes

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

    def wrap_px(text, width, size, weight=0.15, cut=False):
        """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
        lines, cur = [], ""
        for word in text.split():
            while smooth_width(word, size, weight) > width:
                if not cut:
                    return None
                n = len(word) - 1
                while n > 1 and smooth_width(word[:n], size, weight) > width:
                    n -= 1
                if cur:
                    lines.append(cur); cur = ""
                lines.append(word[:n]); word = word[n:]
            if cur and smooth_width(cur + " " + word, size, weight) > width:
                lines.append(cur); cur = word
            else:
                cur = cur + " " + word if cur else word
        return lines + [cur] if cur else lines

    def pitch_of(size):
        return size + max(2, int(size * 0.3 + 0.5))

    def fit_block(text, width, height, sizes, weight=0.15):
        """(size, lines, whole): the largest size at which the wrapped text fits the box. If none does, the smallest size
    with the text cut off and '...' at the end (whole is then False)."""
        for size in sizes:
            lines = wrap_px(text, width, size, weight)
            if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
                return size, lines, True
        size = sizes[-1]
        lines = wrap_px(text, width, size, weight, cut=True)
        rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
        if len(lines) <= rows:
            return size, lines, True
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
        return size, lines, False

    def clip(s, width, size, weight=0.15):
        """The text shortened until it is at most `width` pixels wide."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s
    def valid_code(cc):
        """A saved country code as it is sent: two letters A-Z in upper case, or US for anything else."""
        cc = cc.strip().upper() if isinstance(cc, str) else ""
        return cc if len(cc) == 2 and cc.isascii() and cc.isalpha() else "US"

    def fetch(cc):
        """The answer for a country as parsed JSON; [] for a country the service does not know (it answers 204, empty)."""
        req = urllib.request.Request(URL % cc, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP,
                                                        "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(1_000_001)
        if len(data) > 1_000_000:
            raise ValueError("response too large")
        return json.loads(data.decode("utf-8")) if data.strip() else []

    def parse(j):
        """Nager.Date's list -> [(date as YYYY-MM-DD, name, True if only some regions keep it)], by date, no repeats."""
        out = set()
        for h in j if isinstance(j, list) else ():
            if not isinstance(h, dict):
                continue
            name = clean(h.get("name")) or clean(h.get("localName"))
            try:
                day = datetime.date.fromisoformat(h.get("date")).isoformat()
            except (TypeError, ValueError):
                continue
            if name:
                out.add((day, name, h.get("global") is False))
        return sorted(out)

    def left_text(days):
        return "TODAY" if days <= 0 else "TOMORROW" if days == 1 else "IN %d DAYS" % days

    class App:
        def __init__(self, today=datetime.date.today, now=time.time, mono=time.monotonic, persist=True):
            self.today, self.now, self.mono, self.persist = today, now, mono, persist
            d = {"country": "US"}
            self.s = load_settings(d) if persist else d
            self.s["country"] = valid_code(self.s["country"])
            self.poller = Poller(self._fetch, POLL_S, 300)
            self.idx, self.n = 0, 0
            self.hint_until = mono() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def _fetch(self):
            cc = self.s["country"]
            return dict(cc=cc, days=parse(fetch(cc)))
        def on_key(self, key):
            n = self.n or 1
            if key == "F9":
                self.idx = (self.idx + 1) % n
            elif key == "F10":
                self.idx = (self.idx - 1) % n
            elif key == "F11":                               # a code set by hand in the save file is left at the first key
                cc = self.s["country"]
                self.s["country"] = CODES[(CODES.index(cc) + 1) % len(CODES)] if cc in CODES else CODES[0]
                self.idx = 0
                if self.persist:
                    save_settings(self.s)
                self.poller.poke()
            self.hint_until = self.mono() + 5
        def view(self, data, at, err):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            cc, day = self.s["country"], self.today()
            base = dict(cc=cc, land=dict(COUNTRIES).get(cc, ""), hint=self.mono() < self.hint_until)
            if not data or data.get("cc") != cc:             # nothing yet for the chosen country
                self.n = 0
                return dict(base, wait=True, err=err)
            ahead = [h for h in data["days"] if h[0] >= day.isoformat()]      # what has passed since the fetch drops out
            n = self.n = len(ahead)
            base.update(wait=False, err=bool(err), old=self.now() - at > 3 * POLL_S, n=n)
            if not n:
                return dict(base, i=0)
            self.idx %= n
            iso, name, part = ahead[self.idx]
            d = datetime.date.fromisoformat(iso)
            return dict(base, i=self.idx + 1, name=name, part=part, left=(d - day).days,
                        date="%s %d %s %d" % (WDAYS[d.weekday()], d.day, MONTHS[d.month - 1], d.year))
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err)

    HINT = "F9> F10< F11 COUNTRY"

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "HOLIDAYS", 10, 12, ACCENT, 0.17)
            land = s["land"] or s["cc"]
            csmooth(cv, land, 32, fit_size(land, R - L, (12, 10, 8)), LABEL)
            note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
            csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, HINT if s["hint"] else "DATE.NAGER.AT", GRAY1 if s["hint"] else GRAY2)
            return cv
        warn = s["old"] or s["err"]
        right = "OLD" if s["old"] else "%s %d/%d" % (s["cc"], s["i"], s["n"]) if s["n"] else s["cc"]
        header(cv, "HOLIDAYS", ACCENT, right, SYS_ORANGE if warn else LABEL2)
        if not s["n"]:                                       # a country the service has nothing for
            csmooth(cv, "NO HOLIDAYS", 26, 11, LABEL)
            csmooth(cv, "LISTED FOR " + s["cc"], 44, 8, LABEL2)
            footer(cv, HINT if s["hint"] else "F11 NEXT COUNTRY")
            return cv
        size, lines, _ = fit_block(s["name"], BOX_W, BOX_H, TYPE, 0.16)
        pitch = pitch_of(size)
        y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
        for ln in lines:
            csmooth(cv, ln, y, size, LABEL, 0.16)
            y += pitch
        csmooth(cv, s["date"], 47, 8, LABEL2, 0.15)
        left = left_text(s["left"])
        if s["left"] <= 0:                                   # the day itself: a pill in the accent
            w = smooth_width(left, 11, 0.17) + 16
            cv.rrect(CX - w // 2, 58, w, 17, 8.5, ACCENT)
            csmooth(cv, left, 61, 11, BLACK, 0.17)
        else:
            csmooth(cv, left, 60, 11, ACCENT, 0.17)
        if s["hint"]:
            footer(cv, HINT)
        elif s["left"] > 0 or s["part"]:
            footer(cv, "IN PARTS OF " + s["cc"] if s["part"] else s["land"], GRAY1 if s["part"] else GRAY2)
        return cv

    # a real answer for US (trimmed to the fields that are read, the long lists of states shortened)
    SAMPLE = [
        {"date": "2026-12-25", "localName": "Christmas Day", "name": "Christmas Day", "countryCode": "US", "global": True,
         "counties": None, "types": ["Public", "Bank"]},
        {"date": "2027-01-01", "localName": "New Year's Day", "name": "New Year's Day", "countryCode": "US", "global": True},
        {"date": "2027-01-18", "localName": "Martin Luther King, Jr. Day", "name": "Martin Luther King, Jr. Day", "global": True},
        {"date": "2027-02-15", "localName": "Presidents Day", "name": "Presidents Day", "global": True, "counties": None},
        {"date": "2027-03-26", "localName": "Good Friday", "name": "Good Friday", "global": False, "counties": ["US-CT", "US-DE"]},
        {"date": "2027-05-31", "localName": "Memorial Day", "name": "Memorial Day", "global": True},
        {"date": "2027-06-18", "localName": "Juneteenth National Independence Day", "name": "Juneteenth National Independence Day",
         "global": True},
        {"date": "2027-07-05", "localName": "Independence Day", "name": "Independence Day", "global": True},
        {"date": "2027-09-06", "localName": "Labour Day", "name": "Labour Day", "global": True},
        {"date": "2027-10-11", "localName": "Columbus Day", "name": "Columbus Day", "global": False, "counties": ["US-AL"]},
        {"date": "2027-10-11", "localName": "Indigenous Peoples' Day", "name": "Indigenous Peoples' Day", "global": False},
        {"date": "2027-11-11", "localName": "Veterans Day", "name": "Veterans Day", "global": True},
        {"date": "2027-11-25", "localName": "Thanksgiving Day", "name": "Thanksgiving Day", "global": True}]

    class FakeClock:
        def __init__(self, day=datetime.date(2026, 12, 2)):
            self.t, self.day = 1000.0, day
        def mono(self): return self.t
        def today(self): return self.day

    def _app(cc="US"):
        c = FakeClock()
        a = App(today=c.today, now=c.mono, mono=c.mono, persist=False)
        a.s["country"] = cc
        a.hint_until = 0
        return a, c

    def previews():
        data = dict(cc="US", days=parse(SAMPLE))
        a, c = _app()
        one = a.view(data, 1000.0, "")
        a.idx = 6
        two = a.view(data, 1000.0, "")
        b, c = _app("JP")
        c.day = datetime.date(2027, 1, 1)
        jp = [{"date": "2027-01-01", "localName": "元日", "name": "New Year's Day", "global": True},
              {"date": "2027-01-11", "localName": "成人の日", "name": "Coming of Age Day", "global": True}]
        three = b.view(dict(cc="JP", days=parse(jp)), 1000.0, "")
        return [("1_next.png", one), ("2_browse.png", two), ("3_today.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        days = parse(SAMPLE)
        check("all thirteen, by date", (len(days), days[0], days[2]),
              (13, ("2026-12-25", "CHRISTMAS DAY", False), ("2027-01-18", "MARTIN LUTHER KING, JR. DAY", False)))
        check("regional ones are marked; two on one day both stay", [h for h in days if h[2]],
              [("2027-03-26", "GOOD FRIDAY", True), ("2027-10-11", "COLUMBUS DAY", True),
               ("2027-10-11", "INDIGENOUS PEOPLES' DAY", True)])
        odd = [{"date": "2027-02-30", "name": "No such day"}, {"date": None, "name": "No date"}, {"name": "Nothing"},
               {"date": "2027-05-01", "name": "", "localName": "Fête du Travail"}, {"date": "2027-05-01", "name": None},
               {"date": "2027-01-01", "name": "New Year"}, {"date": "2027-01-01", "name": "New Year"}, "x", None, 7,
               {"date": "2027-08-15", "name": "光復節", "localName": "光復節"}]
        check("odd entries: skipped, repeats merged, the local name as a fallback", parse(odd),
              [("2027-01-01", "NEW YEAR", False), ("2027-05-01", "FETE DU TRAVAIL", False)])
        check("odd answers", [parse(x) for x in (None, {}, "", [], {"status": 404})], [[]] * 5)
        check("country codes", [valid_code(x) for x in ("de", " gb ", "USA", "", "1x", None, "日本", "TW")],
              ["DE", "GB", "US", "US", "US", "US", "US", "TW"])
        check("every built-in country is a valid code with a drawable name",
              all(valid_code(c) == c and clean(n) == n for c, n in COUNTRIES) and len(set(CODES)) == len(CODES), True)
        check("left_text", [left_text(n) for n in (-1, 0, 1, 2, 23, 365)],
              ["TODAY", "TODAY", "TOMORROW", "IN 2 DAYS", "IN 23 DAYS", "IN 365 DAYS"])
        check("the hint fits the line", smooth_width(HINT, 7) <= R - L + 1, True)
        a, c = _app()
        v = a.view(None, 0.0, "URLError")
        check("nothing yet", (v["wait"], v["err"], v["cc"], v["land"]), (True, "URLError", "US", "UNITED STATES"))
        data = dict(cc="US", days=days)
        v = a.view(data, 1000.0, "")
        check("the next holiday", (v["i"], v["n"], v["name"], v["date"], v["left"], v["part"], v["old"]),
              (1, 13, "CHRISTMAS DAY", "FRI 25 DEC 2026", 23, False, False))
        a.on_key("F10")
        v = a.view(data, 1000.0, "")
        check("F10 goes back round the start", (v["i"], v["name"], v["left"]), (13, "THANKSGIVING DAY", 358))
        a.on_key("F9"); a.on_key("F9")
        v = a.view(data, 1000.0, "")
        check("F9 goes on", (v["i"], v["date"], v["left"], v["hint"]), (2, "FRI 1 JAN 2027", 30, True))
        c.day = datetime.date(2027, 1, 1); a.idx = 0
        v = a.view(data, 1000.0, "")
        check("days that have passed drop out without a new fetch", (v["n"], v["name"], v["left"]), (12, "NEW YEAR'S DAY", 0))
        c.day = datetime.date(2027, 11, 25); a.idx = 5
        v = a.view(data, 1000.0, "")
        check("the cursor stays inside a list that got shorter", (v["i"], v["n"], v["name"]), (1, 1, "THANKSGIVING DAY"))
        c.day = datetime.date(2027, 11, 26)
        v = a.view(data, 1000.0, "")
        check("all passed: nothing listed", (v["n"], v["i"], v["wait"]), (0, 0, False))
        a.on_key("F9"); a.on_key("F10")
        check("keys on an empty list do no harm", a.idx, 0)
        c.day = datetime.date(2026, 12, 2)
        c.t += 3 * POLL_S + 1
        v = a.view(data, 1000.0, "URLError")
        check("old data is flagged", (v["old"], v["err"], v["name"]), (True, True, "CHRISTMAS DAY"))
        a.idx = 3; a.on_key("F11")
        v = a.view(data, 1000.0, "")
        check("F11: next country, which waits for its own data", (a.s["country"], a.idx, v["wait"], v["land"]),
              ("GB", 0, True, "UNITED KINGDOM"))
        v = a.view(dict(cc="GB", days=[]), c.t, "")
        check("a country with nothing listed", (v["wait"], v["n"]), (False, 0))
        for _ in range(len(CODES) - 1):
            a.on_key("F11")
        check("the countries go round", a.s["country"], "US")
        b, c = _app("TW")
        check("a code from the save file is kept", b.view(None, 0.0, "")["cc"], "TW")
        b.on_key("F11")
        check("and F11 leaves it for the list", b.s["country"], "US")
        for name in [h[1] for h in days] + ["A" * 60, "DAY OF THE " + "VERY " * 30 + "LONG NAME"]:
            size, lines, whole = fit_block(name, BOX_W, BOX_H, TYPE, 0.16)
            check("name fits its box: " + name[:16],
                  (all(smooth_width(ln, size, 0.16) <= BOX_W for ln in lines),
                   len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
        shots = [x[1] for x in previews()] + [v, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"), b.view(None, 0.0, "")]
        one = previews()[0][1]
        shots += [dict(one, hint=True), dict(one, part=True), dict(one, left=1), dict(one, name="A" * 200, old=True),
                  dict(v, hint=True)]
        for sn in shots:
            render(sn)
        print("holidays sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_iss():
    APP = "iss"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    URL = "https://api.wheretheiss.at/v1/satellites/25544"
    POLL_S, STALE_S = 20, 120
    INCLINATION, PERIOD, SIDEREAL = math.radians(51.64), 5570.0, 86164.1      # the orbit; seconds per round; per Earth turn
    TRAIL_MIN, PATH_MIN, STEP_MIN = 10, 46, 2      # minutes of path behind and ahead, and between its points
    MILE = 1.609344
    # land mask, equirectangular: MAP_W x MAP_H pixels, longitude -180..180, latitude MAP_N..MAP_S, one bit per pixel,
    # rows from the north, packed, zlib, base64 (from Natural Earth 1:110m land)
    MAP_W, MAP_H, MAP_N, MAP_S = 115, 42, 78.0, -60.0
    MAP = ("eNp1kT1KxFAUhU8SmBdEyFjZBF/AwnZKi4FxKQNuYHaQiNazCTfgBsSghY2gK9A3tYIZLRKYmOt5942ghY+Q5Lvn/pybAHlmxcVIkz4BYF6f"
           "bA+M9qRbwL4PL3cDjNsXkU3LW17mkehpSpFLE6FVGjKRlSswVXpGUYoFTm88jdhV2g4Hoa4CSvkCQp0fKTJHpkiN8RqmXZLeSPSGaFU+iqxJiXQM"
           "nVP7mBNnwlDH0mGiYr3t6uDF1Cdciy8Be4AzNmudCOQX4B6DnSlFzqe2Z/e3ikY91ZPpieJhTcN9HKVK6L2IoqqUrCM6HAcy7F52SBYhlaN95GgZ"
           "UrkerxhqL5EGtgHGOyrOehricxdBrFA+sN9VEBtkn7QZvBv+n4HrhzXBoOV0G0RbI2p8AxUNX6dQT8F6OFlI3RLqwo+stpTqnu5HjPVz4feJ/hDG"
           "+Od8Aw72wHM=")
    _cache = {}

    def land_bits():
        """The mask as bytes, unpacked once."""
        if "bits" not in _cache:
            try:
                _cache["bits"] = zlib.decompress(base64.b64decode(MAP))
            except Exception:
                _cache["bits"] = b""
        return _cache["bits"]

    def is_land(x, y):
        i, bits = y * MAP_W + x, land_bits()
        return 0 <= x < MAP_W and 0 <= y < MAP_H and (i >> 3) < len(bits) and bool(bits[i >> 3] & (0x80 >> (i & 7)))

    def to_xy(lat, lon):
        """Map pixel of a place (clamped to the map: the station never leaves latitudes 52 N..52 S anyway)."""
        x = int((lon + 180.0) % 360.0 * MAP_W / 360.0)
        y = int((MAP_N - lat) * MAP_H / (MAP_N - MAP_S))
        return max(0, min(MAP_W - 1, x)), max(0, min(MAP_H - 1, y))

    def _real(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

    def parse(j):
        """wheretheiss.at JSON -> dict(lat, lon, alt km, vel km/h, vis, ts); alt, vel and ts may be None, vis empty."""
        lat, lon = j.get("latitude"), j.get("longitude")
        if not (_real(lat) and _real(lon) and -90 <= lat <= 90 and -360 <= lon <= 360):
            raise ValueError("no position in the answer")
        vis = unicodedata.normalize("NFKD", j.get("visibility") if isinstance(j.get("visibility"), str) else "")
        vis = "".join(ch for ch in vis if ch.isascii() and (ch.isalpha() or ch == " ")).strip().lower()
        alt, vel = j.get("altitude"), j.get("velocity")
        if j.get("units") == "miles":                          # we never ask for miles, but an answer may say so
            alt, vel = (alt * MILE if _real(alt) else alt), (vel * MILE if _real(vel) else vel)
        ts = j.get("timestamp")
        return dict(lat=float(lat), lon=(float(lon) + 180.0) % 360.0 - 180.0, alt=float(alt) if _real(alt) else None,
                    vel=float(vel) if _real(vel) else None, vis=vis, ts=float(ts) if _real(ts) else None)

    def heading(prev, cur):
        """Is the station flying north (True) or south (False)? Told from two fixes; None when there is only one."""
        if not prev:
            return None
        dt = (cur.get("ts") or 0) - (prev.get("ts") or 0)
        if 0 < dt < 900 and abs(cur["lat"] - prev["lat"]) > 0.005:
            return cur["lat"] > prev["lat"]
        return prev.get("asc")                                 # at the turning point, or odd clocks: keep what was known

    def along(lat, lon, north, secs):
        """(lat, lon) `secs` seconds later (or earlier, if negative) on a circular orbit over the turning Earth."""
        s = max(-1.0, min(1.0, math.sin(math.radians(lat)) / math.sin(INCLINATION)))
        u = math.asin(s) if north else math.pi - math.asin(s)      # angle flown since crossing the equator northwards
        u2 = u + 2.0 * math.pi * secs / PERIOD
        def east(a):                                               # longitude on the orbit, from that crossing
            return math.atan2(math.cos(INCLINATION) * math.sin(a), math.cos(a))
        lon2 = lon + math.degrees(east(u2) - east(u)) - 360.0 * secs / SIDEREAL
        return math.degrees(math.asin(math.sin(INCLINATION) * math.sin(u2))), (lon2 + 180.0) % 360.0 - 180.0

    def track(lat, lon, north, minutes_from, minutes_to):
        """Map pixels along the orbit between two offsets in minutes, without repeats and without the fix itself."""
        here, out = to_xy(lat, lon), []
        for m in range(minutes_from, minutes_to + 1, STEP_MIN):
            p = to_xy(*along(lat, lon, north, m * 60.0))
            if m and p != here and p not in out:
                out.append(p)
        return out

    def coord(v, pos, neg):
        return "%.1f\u00b0%s" % (abs(v), pos if v >= 0 else neg)

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"unit": "KM"}
            self.s = load_settings(d) if persist else d
            if self.s["unit"] not in ("KM", "MI"): self.s["unit"] = "KM"
            self.last = None
            self.poller = Poller(self._fetch, POLL_S)
            self.hint_until = mono() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def _fetch(self):
            d = parse(http_json(URL))
            if d["ts"] is None:
                d["ts"] = time.time()
            d["asc"] = heading(self.last, d)
            self.last = d
            return d
        def on_key(self, key):
            if key == "F9":
                self.s["unit"] = "MI" if self.s["unit"] == "KM" else "KM"
                if self.persist:
                    save_settings(self.s)
            self.hint_until = self.mono() + 5
        def view(self, d, at, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            u = self.s["unit"]
            base = dict(unit=u, hint=mono < self.hint_until)
            if not d:
                return dict(base, wait=True, err=err)
            k = MILE if u == "MI" else 1.0
            x, y = to_xy(d["lat"], d["lon"])
            known = d.get("asc") is not None
            return dict(base, wait=False, err=err, lat=coord(d["lat"], "N", "S"), lon=coord(d["lon"], "E", "W"), x=x, y=y,
                        alt=None if d["alt"] is None else int(round(d["alt"] / k)),
                        vel=None if d["vel"] is None else int(round(d["vel"] / k / 10.0)) * 10, vis=d["vis"],
                        over="LAND" if is_land(x, y) else "OCEAN",
                        trail=track(d["lat"], d["lon"], d["asc"], -TRAIL_MIN, 0) if known else [],
                        path=track(d["lat"], d["lon"], d["asc"], 0, PATH_MIN) if known else [],
                        old=max(1, int((now - at) // 60)) if now - at > STALE_S else 0)
        def snapshot(self):
            d, at, err, _ = self.poller.get()
            return self.view(d, at, err, self.now(), self.mono())

    ACCENT, LAND = SYS_MINT, (46, 54, 60)
    MAP_X, MAP_Y = L, 12                           # the map's top left corner on the screen
    SKY = {"daylight": ("IN SUNLIGHT", SYS_YELLOW), "eclipsed": ("IN SHADOW", LABEL2), "visible": ("VISIBLE", SYS_YELLOW)}

    def age_text(minutes):
        if minutes < 60: return "UPDATED %dM AGO" % minutes
        if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
        return "UPDATED %dD AGO" % (minutes // 1440)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "ISS", 10, 14, ACCENT, 0.17)
            csmooth(cv, "SPACE STATION", 32, 8, LABEL, 0.15)
            if s["err"]:
                csmooth(cv, "OFFLINE", 48, 8, SYS_ORANGE, 0.17)
                csmooth(cv, s["err"].upper()[:20], 60, 7, GRAY1)
            else:
                csmooth(cv, "LOADING", 50, 8, LABEL2)
            footer(cv, "WHERETHEISS.AT", GRAY2)
            return cv
        sky, colour = SKY.get(s["vis"], (s["vis"].upper()[:12], LABEL2))
        header(cv, "ISS", ACCENT, sky, colour)
        for y in range(MAP_H):
            for x in range(MAP_W):
                if is_land(x, y):
                    cv.pset(MAP_X + x, MAP_Y + y, LAND)
        for x, y in s["trail"]:
            cv.blend(MAP_X + x, MAP_Y + y, GRAY1, 0.8)
        for x, y in s["path"]:
            cv.blend(MAP_X + x, MAP_Y + y, ACCENT, 0.85)
        dot = GRAY1 if s["old"] else ACCENT        # a position minutes old is no longer where the station is
        cv.dot(MAP_X + s["x"] + 0.5, MAP_Y + s["y"] + 0.5, 3.6, BLACK)
        cv.dot(MAP_X + s["x"] + 0.5, MAP_Y + s["y"] + 0.5, 2.5, dot)
        draw_smooth(cv, s["lat"] + " " + s["lon"], L, 57, 7, LABEL, 0.17)
        rsmooth(cv, s["over"], R, 57, 7, ACCENT if s["over"] == "LAND" else LABEL2, 0.15)
        unit = "MI" if s["unit"] == "MI" else "KM"
        draw_smooth(cv, "\u25b2 " + ("--" if s["alt"] is None else str(s["alt"])) + " " + unit, L, 67, 7, LABEL2, 0.15)
        if s["vel"] is not None:
            rsmooth(cv, "%d %s" % (s["vel"], "MPH" if unit == "MI" else "KM/H"), R, 67, 7, LABEL2, 0.15)
        if s["hint"]:
            footer(cv, "F9 KM / MILES")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        return cv

    # one real answer
    SAMPLE = {"name": "iss", "id": 25544, "latitude": 11.413804206659, "longitude": -166.12673639273,
              "altitude": 416.58461075743, "velocity": 27590.318059711, "visibility": "eclipsed", "footprint": 4490.0465164422,
              "timestamp": 1796192202, "daynum": 2461376.7615972, "solar_lat": -21.958044747278,
              "solar_lon": 83.14846912943, "units": "kilometers"}

    def _app(**kw):
        a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def _fix(lat, lon, north, vis="daylight", alt=418.2, vel=27571.0):
        return dict(lat=lat, lon=lon, alt=alt, vel=vel, vis=vis, ts=1000.0, asc=north)

    def previews():
        one = _app().view(dict(parse(SAMPLE), asc=True), 1000.0, "", 1000.0)
        two = _app(unit="MI").view(_fix(47.3, 8.5, False), 1000.0, "", 1010.0)
        three = _app().view(_fix(-33.9, -58.4, True, "eclipsed"), 1000.0, "URLError", 1000.0 + 260)
        return [("1_pacific.png", one), ("2_europe_miles.png", two), ("3_old.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(SAMPLE)
        check("a real answer", (round(d["lat"], 3), round(d["lon"], 3), round(d["alt"]), round(d["vel"]), d["vis"], d["ts"]),
              (11.414, -166.127, 417, 27590, "eclipsed", 1796192202.0))
        m = parse({"latitude": 0, "longitude": 190.0, "altitude": 260.0, "velocity": "fast", "units": "miles", "visibility": 5})
        check("odd fields", (m["lon"], round(m["alt"], 1), m["vel"], m["vis"], m["ts"]), (-170.0, 418.4, None, "", None))
        for bad in ({}, {"latitude": "x", "longitude": 3}, {"latitude": 95, "longitude": 3}, {"latitude": None}):
            try:
                parse(bad); check("no position is an error", "no error", "ValueError")
            except ValueError:
                pass
        # the mask: a few places everybody knows
        check("mask size", len(land_bits()), (MAP_W * MAP_H + 7) // 8)
        spots = (("Sahara", 23, 10), ("Amazon", -5, -62), ("Siberia", 60, 100), ("Australia", -25, 134), ("Kansas", 38, -98),
                 ("mid Pacific", 0, -150), ("mid Atlantic", 30, -40), ("Indian Ocean", -30, 80), ("Southern Ocean", -55, 0))
        check("land and ocean", [is_land(*to_xy(la, lo)) for _, la, lo in spots], [True] * 5 + [False] * 4)
        check("map corners", (to_xy(78, -180), to_xy(-60, 179.9), to_xy(90, 180), to_xy(-90, 540), to_xy(0, 0)),
              ((0, 0), (114, 41), (0, 0), (0, 41), (57, 23)))
        # the orbit
        lat, lon = along(0.0, 0.0, True, PERIOD / 4.0)
        check("a quarter round after the equator: the northern turning point", (round(lat, 2), round(lon, 1)), (51.64, 84.2))
        lat, lon = along(11.4, -166.1, True, PERIOD)
        check("one round later: the same latitude, 23 degrees further west", (round(lat, 2), round(lon, 1)), (11.4, 170.6))
        lat, lon = along(11.4, -166.1, False, 600.0)
        check("flying south for ten minutes", (lat < -15, -150 < lon < -130), (True, True))
        back = along(*along(30.0, 20.0, True, 300.0), True, -300.0)
        check("there and back", (round(back[0], 4), round(back[1], 4)), (30.0, 20.0))
        check("never beyond the turning latitude",
              max(abs(along(51.0, 0.0, True, t)[0]) for t in range(0, 6000, 60)) <= 51.65, True)
        check("heading from two fixes", [heading(p, c) for p, c in (
            (None, dict(lat=1.0, ts=20.0)), (dict(lat=1.0, ts=0.0), dict(lat=2.0, ts=20.0)),
            (dict(lat=1.0, ts=0.0), dict(lat=0.2, ts=20.0)), (dict(lat=51.6, ts=0.0, asc=True), dict(lat=51.6, ts=20.0)),
            (dict(lat=1.0, ts=0.0, asc=False), dict(lat=9.0, ts=5000.0)))], [None, True, False, True, False])
        tr, pa = track(11.4, -166.1, True, -TRAIL_MIN, 0), track(11.4, -166.1, True, 0, PATH_MIN)
        here = to_xy(11.4, -166.1)
        check("the path leads east and north, the trail lies behind",
              (pa[0][0] > here[0], pa[0][1] <= here[1], tr[-1][0] <= here[0], here in tr + pa, len(pa) > 15, len(tr) >= 3),
              (True, True, True, False, True, True))
        check("every point is on the map", all(0 <= x < MAP_W and 0 <= y < MAP_H for x, y in tr + pa), True)
        check("coordinates", (coord(11.41, "N", "S"), coord(-166.13, "E", "W"), coord(-0.04, "N", "S")),
              ("11.4\u00b0N", "166.1\u00b0W", "0.0\u00b0S"))
        a = _app()
        w = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing fetched yet", (w["wait"], w["err"]), (True, "URLError"))
        v = a.view(dict(d, asc=None), 1000.0, "", 1000.0)
        check("the first fix: a dot, no path yet",
              (v["lat"], v["lon"], v["alt"], v["vel"], v["over"], v["path"], v["trail"], v["old"]),
              ("11.4\u00b0N", "166.1\u00b0W", 417, 27590, "OCEAN", [], [], 0))
        v = a.view(dict(d, asc=True), 1000.0, "", 1000.0 + STALE_S)
        check("with a heading: the path", (len(v["path"]) > 15, v["old"]), (True, 0))
        a.on_key("F9")
        v = a.view(dict(d, asc=True), 1000.0, "", 1000.0)
        check("F9: miles", (v["unit"], v["alt"], v["vel"]), ("MI", 259, 17140))
        a.on_key("F10"); a.on_key("F9")
        check("and back; other keys do nothing", a.s["unit"], "KM")
        old = a.view(dict(d, asc=True), 1000.0, "TimeoutError", 1000.0 + STALE_S + 1)
        check("stale after two minutes", (old["old"], age_text(old["old"]), age_text(75)), (2, "UPDATED 2M AGO", "UPDATED 1H AGO"))
        b = _app()
        b.last = None
        got = []
        for fix in ({"latitude": 10.0, "longitude": 5.0, "timestamp": 100}, {"latitude": 11.0, "longitude": 6.0, "timestamp": 120}):
            f = parse(fix); f["asc"] = heading(b.last, f); b.last = f; got.append(f["asc"])     # what _fetch does
        check("the second fix gives the heading", got, [None, True])
        shots = [x[1] for x in previews()] + [w, v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                               a.view(dict(m, asc=False), 1000.0, "", 1000.0),
                                               a.view(_fix(51.6, 179.9, True, "a very odd visibility word"), 1000.0, "", 1000.0),
                                               a.view(_fix(-51.6, -180.0, False, "", None, None), 1000.0, "", 1000.0)]
        for sn in shots:
            render(sn)
        print("iss sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_launches():
    APP = "launches"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = (0x78, 0x79)
    URL = "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=10&mode=list"
    POLL_S, ALERT_S, BACK_S = 1800, 60, 120
    LEAD_S, AFTER_S = 120, 900                               # after lift-off a launch leads, then stays listed, this long
    ACCENT = SYS_ORANGE
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    HINT = "F9 NEXT  F10 BACK"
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
        footer(cv, HINT if s["hint"] else s["date"], GRAY1 if s["hint"] else GRAY2)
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
        check("the hint fits", smooth_width(HINT, 7) <= R - L + 1, True)
        one = previews()[0][1]
        shots = [x[1] for x in previews()] + [v, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"), dict(one, hint=True),
                                              dict(one, status="", who="W" * 40, rocket="R" * 60, mission="M" * 60, old=True),
                                              dict(one, status="HOLD", count="12D 23H 59M"), dict(one, status="PARTIAL F")]
        for sn in shots:
            render(sn)
            check("attention answers yes or no", attention(sn) in (True, False), True)
        print("launches sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_flights():
    APP = "flights"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78,)
    POLL_S, GAP_S, GEO_MAX_AGE, KEEP = 300, 20, 7 * 86400, 12   # GAP_S: never two requests closer together than this
    BOX_DEG = 1.0                                               # the box asked for reaches this far north and south
    URL = "https://opensky-network.org/api/states/all?lamin=%.2f&lomin=%.2f&lamax=%.2f&lomax=%.2f"
    ACCENT = SYS_BLUE
    HINT = "F9> F10 UNIT F11 CITY"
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

    def note_of(err):
        return "QUOTA USED UP" if err == "RateLimited" else clip("NO DATA: " + err.upper(), R - L, 7)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "FLIGHTS", 10, 12, ACCENT, 0.17)
            place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
            csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
            csmooth(cv, note_of(s["err"]) if s["err"] else "LOADING", 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, HINT if s["hint"] else "OPENSKY NETWORK", GRAY1 if s["hint"] else GRAY2)
            return cv
        warn = s["old"] or s["err"]
        header(cv, "FLIGHTS", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["count"]) if s["n"] else "",
               SYS_ORANGE if warn else LABEL2)
        over = clip("%d OVER %s" % (s["count"], s["name"]), R - L + 1, 7)
        if not s["n"]:
            csmooth(cv, "CLEAR SKY", 24, 12, LABEL, 0.16)
            csmooth(cv, "NO AIRCRAFT NEAR", 44, 7, LABEL2)
            csmooth(cv, clip(s["name"], R - L, 8, 0.16), 55, 8, ACCENT, 0.16)
            footer(cv, HINT if s["hint"] else note_of(s["err"]) if s["err"] else "OPENSKY NETWORK",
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
        footer(cv, HINT if s["hint"] else note_of(s["err"]) if s["err"] and not s["old"] else over,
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
        check("the hint fits", smooth_width(HINT, 7) <= R - L + 1, True)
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
    return locals()

def _page_commodities():
    APP = "commodities"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # name, Yahoo symbol, what one price is for, short name for the board
    ITEMS = [("GOLD", "GC=F", "$/OZ", "GOLD"), ("SILVER", "SI=F", "$/OZ", "SILVER"), ("WTI OIL", "CL=F", "$/BBL", "WTI"),
             ("BRENT", "BZ=F", "$/BBL", "BRENT"), ("NAT GAS", "NG=F", "$/MMBTU", "GAS"), ("COPPER", "HG=F", "$/LB", "COPPER")]
    POLL_S, RETRY_S, TICK_S, OLD_S = 300, 120, 4, 1800       # per item; after a failure; between requests; marked OLD
    SP_H = 28

    def parse_chart(j, now):
        """Yahoo chart JSON -> dict(price, prev, chg, hist, closed). Raises on an answer without a usable price."""
        r = j["chart"]["result"][0]
        m = r["meta"]
        price = float(m["regularMarketPrice"])
        if not (price == price and abs(price) < 1e12):
            raise ValueError("bad price")
        try:
            prev = float(m.get("chartPreviousClose") or m.get("previousClose") or 0)
        except (TypeError, ValueError):
            prev = 0.0
        quote = (r.get("indicators") or {}).get("quote") or [{}]
        hist = [float(c) for c in (quote[0] or {}).get("close") or [] if isinstance(c, (int, float)) and c == c]
        reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
        try:
            closed = bool(reg) and not (reg.get("start", 0) <= now < reg.get("end", 0))
        except TypeError:
            closed = False
        return dict(price=price, prev=prev if prev > 0 else None, hist=hist, closed=closed,
                    chg=(price - prev) / prev * 100 if prev > 0 else None)

    def fetch(symbol):
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=1d" % urllib.parse.quote(symbol)
        return parse_chart(http_json(url), time.time())

    def pick(now, ats, tried, sel):
        """Which item to request now: one that is due (never loaded or older than POLL_S) and did not just fail;
    the stalest first, the one on screen before others of the same age. None when nothing is due."""
        due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S]
        return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

    class Feed:
        """Background thread: one entry per item, one request per tick, slower after errors."""
        def __init__(self):
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.err, self.sel = {}, "", 0
            self.tried = [0.0] * len(ITEMS)
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
        def _run(self):
            fails = 0
            while True:
                self.wake.clear()
                now = time.time()
                with self.lock:
                    ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(ITEMS))]
                    t = pick(now, ats, self.tried, self.sel)
                if t is not None:
                    try:
                        d = fetch(ITEMS[t][1])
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

    def fmt_price(p, short=False):
        a = abs(p)
        if a >= (1000 if short else 10000): return "{:,.0f}".format(p)
        if a >= 1000: return "{:,.1f}".format(p)
        if a >= 10: return "%.2f" % p
        return "%.3f" % p

    def chart_ys(vals, level):
        """Pixel rows (0 = top) for the prices, and for `level` (the previous close) when there is one."""
        if len(vals) < 2:
            return [], None
        lo, hi = (min(vals + [level]), max(vals + [level])) if level else (min(vals), max(vals))
        span = (hi - lo) or 1.0
        f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / span)))
        return [f(v) for v in vals], (f(level) if level else None)

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"sel": 0, "board": True}
            self.s = load_settings(d) if persist else d
            self.s["sel"] %= len(ITEMS)
            self.feed = Feed()
            self.feed.sel = self.s["sel"]
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            step = 0
            if key == "F9":
                if self.s["board"]:
                    self.s["board"] = False
                else:
                    step = -1
            elif key == "F10":
                step = 1
            elif key == "F11":
                self.s["board"] = not self.s["board"]
            if step:
                self.s["sel"] = (self.s["sel"] + step) % len(ITEMS)
                self.feed.select(self.s["sel"])
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, err, now):
            sel = self.s["sel"]
            hint = time.monotonic() < self.hint_until
            if self.s["board"]:
                rows = []
                for i in range(len(ITEMS)):
                    d = data.get(i)
                    rows.append((ITEMS[i][3], fmt_price(d["price"], True) if d else "--",
                                 None if not d or d["chg"] is None else round(d["chg"], 2), i == sel))
                state = ("" if data and all(now - d["at"] <= OLD_S for d in data.values()) else "OLD" if data
                         else "NO DATA" if err else "LOADING")
                return dict(board=True, rows=rows, state=state, hint=hint)
            d = data.get(sel)
            base = dict(board=False, name=ITEMS[sel][0], unit=ITEMS[sel][2], pos=sel + 1, err=err, hint=hint)
            if not d:
                return dict(base, wait=True)
            ys, level = chart_ys(d["hist"], d["prev"])
            return dict(base, wait=False, price=fmt_price(d["price"]), ys=ys, level=level, closed=d["closed"],
                        chg=None if d["chg"] is None else round(d["chg"], 2), old=now - d["at"] > OLD_S)
        def snapshot(self):
            data, err = self.feed.get()
            return self.view(data, err, time.time())

    ACCENT = SYS_YELLOW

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

    def render(s):
        cv = Canvas()
        if s["board"]:                                             # six rows, each on its own rounded card
            for i, (name, price, chg, sel) in enumerate(s["rows"]):
                y, weight = 2 + i * 12, 0.17 if sel else 0.15
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
                draw_smooth(cv, name, L + 3, y + 2, 8, LABEL if sel else LABEL2, weight)
                rsmooth(cv, price, R - 39, y + 2, 8, LABEL if sel else LABEL2, 0.15)
                rsmooth(cv, pct(chg), R - 3, y + 3, 7, trend(chg, GRAY2), 0.16)
            if s["hint"]:
                footer(cv, "F9 OPEN  F10 NEXT")
            elif s["state"]:
                footer(cv, s["state"] + (" - YAHOO FINANCE" if s["state"] != "OLD" else " DATA"),
                       GRAY2 if s["state"] == "LOADING" else SYS_ORANGE)
            else:
                footer(cv, "YAHOO FINANCE", GRAY2)
            return cv
        hint = "F9/F10 MOVE  F11 BOARD"
        header(cv, s["name"], ACCENT, s["unit"])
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
            rsmooth(cv, "%d/%d" % (s["pos"], len(ITEMS)), R, 77, 7, GRAY2)
        return cv

    # the shape of a real answer (trimmed), used by the previews and the checks
    def _sample(symbol, price, prev, closes, start=100, end=200):
        return {"chart": {"result": [{"meta": {
            "currency": "USD", "symbol": symbol, "instrumentType": "FUTURE", "regularMarketPrice": price,
            "chartPreviousClose": prev, "previousClose": prev, "regularMarketTime": 150,
            "currentTradingPeriod": {"regular": {"timezone": "EST", "start": start, "end": end, "gmtoffset": -18000}}},
            "timestamp": list(range(len(closes))), "indicators": {"quote": [{"close": closes}]}}], "error": None}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def _canned():
        gold = [3628 + 0.9 * i + 5 * ((i * 5) % 7 - 3) for i in range(40)]
        oil = [59.4 - 0.022 * i + 0.12 * ((i * 3) % 5 - 2) for i in range(44)]
        data = {0: parse_chart(_sample("GC=F", 3652.0, 3627.7, gold), 150),
                1: parse_chart(_sample("SI=F", 41.385, 41.02, [41.0, 41.2, 41.385]), 150),
                2: parse_chart(_sample("CL=F", 58.41, 59.32, oil + [None]), 250),
                3: parse_chart(_sample("BZ=F", 62.07, 62.95, [62.9, 62.4, 62.07]), 150),
                4: parse_chart(_sample("NG=F", 4.612, 4.495, [4.5, 4.58, 4.612]), 150),
                5: parse_chart(_sample("HG=F", 5.1235, 5.127, [5.12, 5.13, 5.1235]), 150)}
        return {i: dict(d, at=1000.0) for i, d in data.items()}

    def previews():
        data = _canned()
        return [("1_board.png", _app().view(data, "", 1000.0)),
                ("2_gold.png", _app(board=False).view(data, "", 1000.0)),
                ("3_oil_closed.png", _app(board=False, sel=2).view(data, "", 1000.0))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse_chart(_sample("GC=F", 3652.0, 3627.7, [3630.5, None, 3641.0, 3652.0]), 150)
        check("quote", (d["price"], d["prev"], round(d["chg"], 3), d["hist"], d["closed"]),
              (3652.0, 3627.7, 0.67, [3630.5, 3641.0, 3652.0], False))
        check("market closed outside the session", parse_chart(_sample("CL=F", 1, 1, [1, 1]), 250)["closed"], True)
        odd = _sample("NG=F", "4.5", None, ["x", 4.4, None])
        del odd["chart"]["result"][0]["meta"]["currentTradingPeriod"]
        d2 = parse_chart(odd, 150)
        check("odd fields", (d2["price"], d2["prev"], d2["chg"], d2["hist"], d2["closed"]), (4.5, None, None, [4.4], False))
        bare = {"chart": {"result": [{"meta": {"regularMarketPrice": 9}}]}}
        check("only a price", parse_chart(bare, 0)["hist"], [])
        for name, bad in (("no result", {"chart": {"result": None, "error": {"code": "Not Found"}}}), ("empty", {}),
                          ("no price", {"chart": {"result": [{"meta": {}}]}}),
                          ("nan", _sample("GC=F", float("nan"), 1, []))):
            try:
                parse_chart(bad, 0); check(name + " raises", False, True)
            except (TypeError, KeyError, IndexError, ValueError):
                pass
        check("price formats", [fmt_price(3652.0), fmt_price(41.385), fmt_price(4.612), fmt_price(12345.6), fmt_price(58.41)],
              ["3,652.0", "41.38", "4.612", "12,346", "58.41"])
        check("change text", [pct(0.674), pct(-1.5), pct(-0.0), pct(None)], ["+0.67%", "-1.50%", "+0.00%", "--"])
        n = len(ITEMS)
        check("on-screen item first", pick(1e6, [0.0] * n, [0.0] * n, 3), 3)
        ats = [1e6 - 10] * n; ats[5] = 1e6 - 400; ats[2] = 1e6 - 900
        check("then the stalest due one", pick(1e6, ats, [0.0] * n, 3), 2)
        tried = [0.0] * n; tried[2] = 1e6 - 30
        check("one that just failed waits", pick(1e6, ats, tried, 3), 5)
        check("nothing due within five minutes", pick(1e6, [1e6 - 299] * n, [0.0] * n, 0), None)
        check("chart rows with the previous close", chart_ys([2.0, 3.0], 1.0), ([14, 0], 27))
        check("chart needs two points", chart_ys([2.0], 1.0), ([], None))
        data = _canned()
        a = _app()
        b = a.view(data, "", 1000.0)
        check("board", (b["board"], len(b["rows"]), b["rows"][0], b["rows"][2], b["state"]),
              (True, 6, ("GOLD", "3,652", 0.67, True), ("WTI", "58.41", -1.53, False), ""))
        a.on_key("F10")
        check("F10 next on the board", (a.s["sel"], a.s["board"], a.feed.sel), (1, True, 1))
        a.on_key("F9")
        v = a.view(data, "", 1000.0)
        check("F9 opens the card", (v["board"], v["name"], v["unit"], v["price"], v["chg"], v["wait"], v["old"]),
              (False, "SILVER", "$/OZ", "41.38", 0.89, False, False))
        a.on_key("F9"); a.on_key("F9")
        check("F9 on the card goes back and wraps", a.s["sel"], n - 1)
        a.on_key("F10")
        check("F10 wraps forward", a.s["sel"], 0)
        a.on_key("F11")
        check("F11 back to the board", a.s["board"], True)
        a.on_key("F8")
        check("other keys change nothing", (a.s["sel"], a.s["board"]), (0, True))
        check("old quote is flagged", _app(board=False).view(data, "", 1000.0 + OLD_S + 1)["old"], True)
        check("board states", [_app().view({}, "", 0.0)["state"], _app().view({}, "URLError", 0.0)["state"],
                               _app().view(data, "URLError", 1000.0 + OLD_S + 1)["state"]], ["LOADING", "NO DATA", "OLD"])
        part = _app().view({4: data[4]}, "", 1000.0)
        check("rows without data", (part["rows"][0][1:3], part["rows"][4][1]), (("--", None), "4.612"))
        w = _app(board=False, sel=3).view({4: data[4]}, "HTTPError", 0.0)
        check("card waits for its own quote", (w["wait"], w["err"]), (True, "HTTPError"))
        for _, sn in previews() + [("", b), ("", v), ("", dict(v, hint=True, old=True, chg=None, ys=[])), ("", dict(b, hint=True)),
                                   ("", part), ("", w), ("", dict(w, err="")), ("", _app().view({}, "URLError", 0.0)),
                                   ("", _app().view(data, "", 9e9))]:
            render(sn)
        print("commodities sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_feargreed():
    APP = "feargreed"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    URL = "https://api.alternative.me/fng/?limit=30"
    POLL_S, OLD_S = 3600, 6 * 3600
    BANDS = ((24, "EXTREME FEAR"), (46, "FEAR"), (54, "NEUTRAL"), (75, "GREED"), (100, "EXTREME GREED"))
    STOPS = ((0, SYS_RED), (30, SYS_ORANGE), (52, SYS_YELLOW), (100, SYS_GREEN))

    def band(v):
        """The word for a value, by the index's own bands."""
        return next(name for top, name in BANDS if v <= top)

    def _value(e):
        """One entry's value as an int 0..100, None when it is missing or not a number (values arrive as strings)."""
        try:
            v = float(e.get("value"))
        except (TypeError, ValueError, AttributeError):
            return None
        return int(round(v)) if 0 <= v <= 100 else None

    def parse(j):
        """API answer -> dict(vals=[today, yesterday, ...], word). Raises when today's value is unusable."""
        rows = j.get("data") if isinstance(j, dict) else None
        if not isinstance(rows, list) or not rows:
            raise ValueError("no data")
        first = _value(rows[0])
        if first is None:
            raise ValueError("no value")
        vals = [first]
        for e in rows[1:60]:
            v = _value(e)
            vals.append(vals[-1] if v is None else v)             # a broken day repeats its neighbour: positions stay days
        word = rows[0].get("value_classification")
        word = "".join(c for c in word.upper() if c.isalpha() or c == " ").strip() if isinstance(word, str) else ""
        return dict(vals=vals, word=word[:16] or band(first))

    def fetch():
        return parse(http_json(URL))

    def ago(vals, days):
        """The value `days` days back, None when the history is shorter."""
        return vals[days] if len(vals) > days else None

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"chart": False}
            self.s = load_settings(d) if persist else d
            self.poller = Poller(fetch, POLL_S)
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def on_key(self, key):
            if key == "F9":
                self.s["chart"] = not self.s["chart"]
                if self.persist:
                    save_settings(self.s)
            self.hint_until = time.monotonic() + 5
        def view(self, data, at, err, now):
            base = dict(chart=self.s["chart"], err=err, hint=time.monotonic() < self.hint_until)
            if not data:
                return dict(base, wait=True)
            vals = data["vals"]
            hist = vals[:30][::-1]                                 # oldest first, for drawing
            return dict(base, wait=False, value=vals[0], word=data["word"], d1=ago(vals, 1), d7=ago(vals, 7),
                        d30=ago(vals, 29) if len(vals) >= 30 else None, hist=hist, lo=min(hist), hi=max(hist),
                        avg=int(round(sum(hist) / float(len(hist)))), old=now - at > OLD_S)
        def snapshot(self):
            data, at, err, _ = self.poller.get()
            return self.view(data, at, err, time.time())

    ACCENT = SYS_ORANGE
    HINT = "F9 GAUGE / CHART"

    def colour(v):
        """Red at 0 through orange and yellow to green at 100."""
        v = max(0.0, min(100.0, float(v)))
        for (a, ca), (b, cb) in zip(STOPS, STOPS[1:]):
            if v <= b:
                k = (v - a) / float(b - a)
                return tuple(int(ca[i] + (cb[i] - ca[i]) * k) for i in range(3))
        return STOPS[-1][1]

    def draw_gauge(cv, cx, cy, r, t, value):
        """The upper half of a ring, coloured red to green from left to right: bright up to the value, dim after it,
    with round ends and a white marker at the value."""
        h = t / 2.0
        for yy in range(int(cy - r - h - 1), int(cy + h + 2)):
            for xx in range(int(cx - r - h - 1), int(cx + r + h + 2)):
                dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
                if dy <= 0:
                    cov = h - abs((dx * dx + dy * dy) ** 0.5 - r) + 0.5
                    pos = math.atan2(-dy, -dx) / math.pi * 100
                else:                                              # below the diameter only the round ends remain
                    ex = cx - r if dx < 0 else cx + r
                    cov = h - ((xx + 0.5 - ex) ** 2 + dy * dy) ** 0.5 + 0.5
                    pos = 0 if dx < 0 else 100
                if cov > 0:
                    c = colour(pos)
                    cv.blend(xx, yy, c if pos <= value else tuple(v // 5 for v in c), min(1.0, cov))
        a = math.pi * (1 - max(0, min(100, value)) / 100.0)
        mx, my = cx + r * math.cos(a), cy - r * math.sin(a)
        cv.dot(mx, my, h + 1.5, BLACK)
        cv.dot(mx, my, h, LABEL)

    def spark(cv, vals, x0, x1, y0, y1, col, t=1.5, lo=0, hi=100):
        """Values as a line between rows y0 (hi) and y1 (lo), with a dot on the newest."""
        if len(vals) < 2:
            return
        span = float(hi - lo) or 1.0
        pts = [(x0 + (x1 - x0) * i / (len(vals) - 1.0), y1 - (y1 - y0) * (v - lo) / span) for i, v in enumerate(vals)]
        cv.polyline(pts, t, col)
        cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

    def waiting(cv, err):
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
            ln = wrap_text(words, 19)[0] if words else ""
            csmooth(cv, ln, 42, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
            csmooth(cv, "RETRYING", 56, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, "ALTERNATIVE.ME", 50, 7, GRAY2)

    def _past(cv, label, v, y):
        draw_smooth(cv, label, 90, y + 2, 7, GRAY1)
        rsmooth(cv, "--" if v is None else str(v), R, y, 9, GRAY2 if v is None else colour(v), 0.17)

    def render(s):
        cv = Canvas()
        if s["wait"]:
            header(cv, "FEAR & GREED", ACCENT)
            waiting(cv, s["err"])
            footer(cv, HINT if s["hint"] else "")
            return cv
        col = colour(s["value"])
        tag = "OLD" if s["old"] else ""
        if s["chart"]:
            header(cv, "LAST 30 DAYS", ACCENT, tag, SYS_ORANGE)
            cv.rrect(X0 + 1, 13, X1 - X0 - 1, 40, 5, GRAY6)
            for v in (25, 50, 75):                                 # faint guide lines at a quarter, half, three quarters
                for x in range(L + 2, R - 1, 4):
                    cv.rect(x, int(49 - 32 * v / 100.0), 2, 1, GRAY4)
            spark(cv, s["hist"], L + 3, R - 5, 17, 49, col)
            for i, (label, v) in enumerate((("LOW", s["lo"]), ("AVG", s["avg"]), ("HIGH", s["hi"]))):
                cx = L + 19 + i * 38
                csmooth(cv, label, 56, 7, GRAY1, 0.15, cx)
                csmooth(cv, str(v), 65, 9, colour(v), 0.17, cx)
        else:
            header(cv, "FEAR & GREED", ACCENT, tag, SYS_ORANGE)
            draw_gauge(cv, 54, 46, 27, 6, s["value"])
            csmooth(cv, str(s["value"]), 29, 17, LABEL, 0.17, 54)
            _past(cv, "1D", s["d1"], 15)
            _past(cv, "7D", s["d7"], 27)
            _past(cv, "30D", s["d30"], 39)
            size = fit_size(s["word"], R - L + 1, (10, 9, 8, 7), 0.17)
            draw_smooth(cv, s["word"], L, 72 - size, size, col, 0.17)
            spark(cv, s["hist"], 92, R - 3, 51, 58, GRAY1, 1.3, s["lo"], s["hi"])
        if s["hint"]:
            footer(cv, HINT)
        else:
            footer(cv, "ALTERNATIVE.ME", GRAY2)
        return cv

    # the shape of a real answer (trimmed), used by the previews and the checks
    def _sample(values, word="Extreme Fear"):
        rows = [{"value": str(v), "value_classification": word if i == 0 else "Fear", "timestamp": str(1796169600 - 86400 * i)}
                for i, v in enumerate(values)]
        rows[0]["time_until_update"] = "63793"
        return {"name": "Fear and Greed Index", "data": rows, "metadata": {"error": None}}

    FEAR = [12, 12, 19, 11, 10, 12, 11, 13, 15, 14, 16, 20, 22, 21, 24, 23, 26, 29, 27, 25, 28, 31, 30, 33, 32, 29, 27, 26, 25, 25]
    GREED = [72, 69, 71, 66, 64, 67, 61, 58, 60, 55, 57, 52, 54, 49, 51, 47, 44, 46, 48, 43, 41, 44, 40, 38, 41, 37, 39, 36, 34, 35]

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def previews():
        return [("1_extreme_fear.png", _app().view(parse(_sample(FEAR)), 1000.0, "", 1000.0)),
                ("2_greed.png", _app().view(parse(_sample(GREED, "Greed")), 1000.0, "", 1000.0)),
                ("3_month.png", _app(chart=True).view(parse(_sample(GREED, "Greed")), 1000.0, "", 1000.0))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        d = parse(_sample(FEAR))
        check("values are strings in the answer", (d["vals"][:4], len(d["vals"]), d["word"]),
              ([12, 12, 19, 11], 30, "EXTREME FEAR"))
        odd = _sample([55, 40, 30])
        odd["data"][1]["value"] = "n/a"; del odd["data"][2]["value"]; odd["data"][0]["value_classification"] = None
        odd["data"].append("junk")
        check("odd entries repeat their neighbour, word from the bands", parse(odd), dict(vals=[55, 55, 55, 55], word="GREED"))
        check("numbers and odd words", parse({"data": [{"value": 46.4, "value_classification": "Fear!? 2"}]}),
              dict(vals=[46], word="FEAR"))
        for name, bad in (("empty", {}), ("no rows", {"data": []}), ("not a list", {"data": "x"}), ("a list", []),
                          ("bad today", {"data": [{"value": "?"}]}), ("out of range", {"data": [{"value": "250"}]}),
                          ("row not a dict", {"data": [7]})):
            try:
                parse(bad); check(name + " raises", False, True)
            except ValueError:
                pass
        check("bands", [band(v) for v in (0, 24, 25, 46, 47, 54, 55, 75, 76, 100)],
              ["EXTREME FEAR", "EXTREME FEAR", "FEAR", "FEAR", "NEUTRAL", "NEUTRAL", "GREED", "GREED", "EXTREME GREED",
               "EXTREME GREED"])
        check("colours run red to green", (colour(0), colour(100), colour(-5), colour(400), colour(30)),
              (SYS_RED, SYS_GREEN, SYS_RED, SYS_GREEN, SYS_ORANGE))
        a = _app()
        v = a.view(d, 1000.0, "", 1000.0)
        check("gauge view", (v["value"], v["word"], v["d1"], v["d7"], v["d30"], v["hist"][-1], v["hist"][0], v["old"], v["wait"]),
              (12, "EXTREME FEAR", 12, 13, 25, 12, 25, False, False))
        check("month numbers", (v["lo"], v["hi"], v["avg"]), (10, 33, 22))
        short = a.view(parse(_sample([50, 60])), 1000.0, "", 1000.0)
        check("short history", (short["d1"], short["d7"], short["d30"], short["hist"]), (60, None, None, [60, 50]))
        one = a.view(parse(_sample([50])), 1000.0, "", 1000.0)
        check("a single day", (one["d1"], one["hist"], one["avg"]), (None, [50], 50))
        check("old after six hours", a.view(d, 1000.0, "URLError", 1000.0 + OLD_S + 1)["old"], True)
        w = a.view(None, 0.0, "URLError", 1000.0)
        check("nothing yet", (w["wait"], w["err"]), (True, "URLError"))
        a.on_key("F9")
        c = a.view(d, 1000.0, "", 1000.0)
        check("F9 shows the chart", c["chart"], True)
        a.on_key("F10")
        check("other keys change nothing", a.s["chart"], True)
        a.on_key("F9")
        check("F9 again goes back", a.s["chart"], False)
        edge = dict(v, value=100, word="EXTREME GREED", d1=None, d7=0, d30=100)
        for _, sn in previews() + [("", v), ("", c), ("", short), ("", dict(short, chart=True)), ("", one),
                                   ("", dict(one, chart=True)), ("", w), ("", dict(w, err="", hint=True)), ("", edge),
                                   ("", dict(edge, value=0, old=True, hint=True)), ("", dict(c, old=True, hint=True))]:
            render(sn)
        print("feargreed sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_livescores():
    APP = "livescores"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    URL = "https://site.api.espn.com/apis/site/v2/sports/%s/%s/scoreboard"
    LEAGUES = [("NBA", "basketball", "nba"), ("NFL", "football", "nfl"), ("MLB", "baseball", "mlb"), ("NHL", "hockey", "nhl"),
               ("EPL", "soccer", "eng.1"), ("LA LIGA", "soccer", "esp.1"), ("UCL", "soccer", "uefa.champions")]
    LIVE_S, IDLE_S = 60, 600                       # seconds between two requests: a game in play / none
    BROWSE_S = 120                                 # seconds until a page left on some game shows the first one again
    DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

    def clean(s):
        """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
        s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
        s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                    if not unicodedata.combining(ch)).upper()
        return " ".join(s.split())

    def iso_time(s):
        """'2026-12-02T00:00Z' or '2026-12-02T00:00:00Z' -> seconds since 1970, None when it is not such a text."""
        try:
            d = datetime.datetime.strptime(str(s)[:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            return None
        return d.replace(tzinfo=datetime.timezone.utc).timestamp()

    def _dict(v):
        return v if isinstance(v, dict) else {}

    def live_text(sport, status):
        """What to print after LIVE: Q3 5:42, P2 11:05, 67', TOP 5TH, HALFTIME ..."""
        kind = _dict(status.get("type"))
        short = clean(kind.get("shortDetail"))
        period, clock = status.get("period"), clean(status.get("displayClock"))
        if not isinstance(period, int) or isinstance(period, bool) or period < 1:
            return short
        running = kind.get("name") in ("STATUS_IN_PROGRESS", "STATUS_FIRST_HALF", "STATUS_SECOND_HALF", "STATUS_OVERTIME")
        if sport == "soccer":
            return clock if running and clock and clock != "0'" else short
        if not running or not clock or sport not in ("basketball", "football", "hockey"):
            return short                               # baseball (TOP 5TH), HALFTIME, END OF 3RD, DELAYED
        if sport == "hockey":
            part = "P%d" % period if period <= 3 else "OT" if period == 4 else "SO"
        else:
            part = "Q%d" % period if period <= 4 else "OT" if period == 5 else "%dOT" % (period - 4)
        return part if part == "SO" else "%s %s" % (part, clock)

    def _score(v):
        s = "".join(ch for ch in str(v) if ch.isdigit()) if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
        return s[:3] or "-"

    def parse(j, sport):
        """ESPN scoreboard -> games in the order they are shown: in play, finished (latest first), still to start.
    A game is dict(id, t, state in/post/pre, a, b, sa, sb, win, text). Team a is on the left: the visiting team
    in the American leagues (A AT B), the home team in soccer (A V B). Events without two teams are left out."""
        out = []
        for n, ev in enumerate(j.get("events") or [] if isinstance(j, dict) else []):
            comp = _dict(ev.get("competitions")[0]) if isinstance(_dict(ev).get("competitions"), list) and ev["competitions"] \
                else {}
            teams = [c for c in comp.get("competitors") or [] if isinstance(c, dict)] \
                if isinstance(comp.get("competitors"), list) else []
            if len(teams) != 2:
                continue
            first = "home" if sport == "soccer" else "away"
            teams.sort(key=lambda c: c.get("homeAway") != first)       # stable: an odd answer keeps its own order
            names = [(clean(_dict(c.get("team")).get("abbreviation")) or clean(_dict(c.get("team")).get("shortDisplayName"))
                      or "?")[:5].strip() for c in teams]
            status = _dict(comp.get("status")) or _dict(ev.get("status"))
            kind = _dict(status.get("type"))
            state = kind.get("state") if kind.get("state") in ("in", "post") else "pre"
            g = dict(id=str(ev.get("id") or n), t=iso_time(ev.get("date") or comp.get("date")), state=state,
                     a=names[0], b=names[1], sa="", sb="", win="", text="")
            if state != "pre":
                g["sa"], g["sb"] = _score(teams[0].get("score")), _score(teams[1].get("score"))
                g["text"] = live_text(sport, status) if state == "in" else clean(kind.get("shortDetail")) or "FINAL"
            elif kind.get("name") not in (None, "STATUS_SCHEDULED"):
                g["text"] = clean(kind.get("shortDetail"))             # POSTPONED, CANCELED, TBD
            if state == "post":
                g["win"] = "a" if teams[0].get("winner") is True else "b" if teams[1].get("winner") is True else ""
            out.append(g)
        order = {"in": 0, "post": 1, "pre": 2}
        out.sort(key=lambda g: (order[g["state"]], -(g["t"] or 0) if g["state"] == "post" else (g["t"] or 9e12)))
        return out

    def next_poll(games, now):
        """Seconds until the next request: a minute while a game is in play or should have just begun, the time left
    until the next start when that is sooner than the usual ten minutes."""
        if any(g["state"] == "in" for g in games):
            return LIVE_S
        starts = [g["t"] - now for g in games if g["state"] == "pre" and g["t"] is not None and not g["text"]]
        if any(-1800 < s <= 0 for s in starts):
            return LIVE_S
        return int(max(LIVE_S, min([IDLE_S] + [s for s in starts if s > 0])))

    def when_text(t, now, local=time.localtime):
        """(clock, day) of a start time in local time: ('19:30', 'TODAY'), ('03:00', 'TOMORROW'), ('20:10', 'FRI 19/2')."""
        if t is None:
            return "--:--", "TIME NOT SET"
        try:
            lt, today, tomorrow = local(t), local(now), local(now + 86400)
        except (OverflowError, OSError, ValueError):
            return "--:--", "TIME NOT SET"
        day = "TODAY" if lt[:3] == today[:3] else "TOMORROW" if lt[:3] == tomorrow[:3] else \
            "%s %d/%d" % (DAYS[lt.tm_wday], lt.tm_mday, lt.tm_mon)
        return "%02d:%02d" % (lt.tm_hour, lt.tm_min), day

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime, fetch=None):
            self.persist, self.now, self.mono, self.local = persist, now, mono, local
            d = {"league": 0}
            self.s = load_settings(d) if persist else d
            if not 0 <= self.s["league"] < len(LEAGUES): self.s["league"] = 0
            self.get_json = fetch or http_json
            self.cache = {}                            # league -> its last answer, so that F11 does not ask again at once
            self.poller = Poller(self.fetch, IDLE_S)
            self.sel, self.browse_until = None, 0.0    # id of the game being looked at; None = the first
            self.hint_until = mono() + 8
        def fetch(self):
            """One request for the league on screen (none if it was read less than a minute ago)."""
            i, now = self.s["league"], self.now()
            d = self.cache.get(i)
            if not d or now - d["at"] >= LIVE_S - 5:
                name, sport, league = LEAGUES[i]
                d = dict(league=i, games=parse(self.get_json(URL % (sport, league)), sport), at=now)
                self.cache[i] = d
            self.poller.every = next_poll(d["games"], now)
            return d
        def start(self):
            self.poller.start()
        def stop(self): pass
        def on_key(self, key, data=None):
            if data is None:
                data = self.poller.get()[0]
            games = data["games"] if data and data["league"] == self.s["league"] else []
            if key in ("F9", "F10") and games:
                self.sel = games[(self.pos(games) + (1 if key == "F9" else -1)) % len(games)]["id"]
            elif key == "F11":
                self.s["league"] = (self.s["league"] + 1) % len(LEAGUES)
                self.sel = None
                self.poller.poke()
                if self.persist:
                    save_settings(self.s)
            self.browse_until, self.hint_until = self.mono() + BROWSE_S, self.mono() + 5
        def pos(self, games):
            return next((i for i, g in enumerate(games) if g["id"] == self.sel), 0)
        def view(self, data, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            base = dict(league=LEAGUES[self.s["league"]][0], soccer=LEAGUES[self.s["league"]][1] == "soccer",
                        hint=mono < self.hint_until)
            if not data or data["league"] != self.s["league"]:
                return dict(base, wait=True, err=err)
            if self.sel is not None and mono >= self.browse_until:
                self.sel = None
            games = data["games"]
            live = any(g["state"] == "in" for g in games)
            base.update(wait=False, n=len(games), old=now - data["at"] > (5 * LIVE_S if live else 3 * IDLE_S))
            if not games:
                return base
            i = self.pos(games)
            g = games[i]
            clock, day = when_text(g["t"], now, self.local) if g["state"] == "pre" else ("", "")
            return dict(base, i=i, state=g["state"], a=g["a"], b=g["b"], sa=g["sa"], sb=g["sb"], win=g["win"], text=g["text"],
                        clock=clock, day=day, lives=sum(1 for x in games if x["state"] == "in"))
        def snapshot(self):
            data, at, err, ver = self.poller.get()
            return self.view(data, err, self.now(), self.mono())

    ACCENT = SYS_ORANGE
    HINT = "F9 NEXT  F11 LEAGUE"                   # F10 (previous) does not fit the line

    def clip(s, width, size, weight=0.15):
        """The text cut at the right until it fits the width."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def err_words(err):
        """'URLError' -> 'URL ERROR'."""
        return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                       for i, c in enumerate(err)).upper()

    def message(cv, title, color, lines):
        """A state without a game: a word in the middle and up to two small lines under it."""
        size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
        csmooth(cv, title, 26, size, color, 0.17)
        for i, (text, col) in enumerate(lines):
            csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

    def middle(cv, s, cx, y, width, sizes, color, weight=0.15):
        """Text centred on cx at the largest of the sizes that fits; y is its top at the largest size."""
        size = fit_size(s, width, sizes, weight)
        csmooth(cv, clip(s, width, size, weight), y + (sizes[0] - size) // 2, size, color, weight, cx)

    def render(s):
        cv = Canvas()
        hint = HINT
        if s["wait"]:
            header(cv, s["league"], ACCENT)
            if s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
            if s["hint"]:
                footer(cv, hint)
            return cv
        right = "OLD" if s["old"] else "%d/%d" % (s["i"] + 1, s["n"]) if s["n"] else ""
        header(cv, s["league"], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
        if not s["n"]:
            message(cv, "NO GAMES TODAY", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
            if s["hint"]:
                footer(cv, hint)
            return cv
        xa, xb, state = L + 27, R - 27, s["state"]
        dim = lambda side: LABEL2 if s["win"] and s["win"] != side else LABEL
        middle(cv, s["a"], xa, 15, 46, (11, 10, 9, 8), dim("a"), 0.17)
        middle(cv, s["b"], xb, 15, 46, (11, 10, 9, 8), dim("b"), 0.17)
        csmooth(cv, "V" if s["soccer"] else "AT", 18, 7, GRAY2)
        if state == "pre":
            csmooth(cv, s["clock"], 32, 19, LABEL, 0.17)
            day = s["text"] or s["day"]
            csmooth(cv, clip(day, R - L + 1, 9), 59, 9, SYS_ORANGE if s["text"] else LABEL2, 0.16)
        else:
            middle(cv, s["sa"], xa, 31, 52, (22, 20, 18), dim("a"), 0.17)
            middle(cv, s["sb"], xb, 31, 52, (22, 20, 18), dim("b"), 0.17)
            if state == "in":                          # red capsule: the game is in play
                text = clip(("LIVE " + s["text"]).strip(), R - L - 13, 8, 0.17)
                w = smooth_width(text, 8, 0.17) + 14
                cv.rrect(CX - w // 2, 58, w, 14, 7, SYS_RED)
                csmooth(cv, text, 61, 8, BLACK, 0.17)
            else:
                csmooth(cv, clip(s["text"], R - L + 1, 9, 0.16), 60, 9, LABEL2, 0.16)
        if s["hint"]:
            footer(cv, hint)
        elif 1 < s["n"] <= 16:                         # one dot per game, red for those in play
            for k in range(s["n"]):
                col = LABEL if k == s["i"] else SYS_RED if k < s["lives"] else GRAY3
                cv.dot(CX + 0.5 - 3 * (s["n"] - 1) + 6 * k, 80.5, 1.6, col)
        return cv

    # the shape of a real answer (trimmed to what the page reads, plus a little it must ignore)
    def _team(abbr, score, home, winner=None):
        d = {"id": "1", "homeAway": "home" if home else "away", "score": score,
             "team": {"abbreviation": abbr, "displayName": abbr.title(), "shortDisplayName": abbr.title()}}
        if winner is not None:
            d["winner"] = winner
        return d

    def _event(eid, date, away, home, state="pre", name=None, short="", period=0, clock="0:00"):
        """away / home: (abbreviation, score) or (abbreviation, score, winner)."""
        name = name or {"pre": "STATUS_SCHEDULED", "in": "STATUS_IN_PROGRESS", "post": "STATUS_FINAL"}[state]
        status = {"clock": 0.0, "displayClock": clock, "period": period,
                  "type": {"id": "1", "name": name, "state": state, "completed": state == "post", "shortDetail": short}}
        return {"id": eid, "date": date, "name": "x at y", "shortName": "%s @ %s" % (away[0], home[0]), "status": status,
                "competitions": [{"id": eid, "date": date, "status": status,
                                  "competitors": [_team(*home[:2], True, *home[2:]), _team(*away[:2], False, *away[2:])]}]}

    T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
    NBA = {"leagues": [{"abbreviation": "NBA"}], "day": {"date": "2026-12-01"}, "events": [
        _event("401910068", "2026-12-02T00:00Z", ("IND", "124", True), ("CLE", "107", False), "post", short="Final", period=4),
        _event("401910072", "2026-12-02T01:30Z", ("TOR", "114", False), ("HOU", "119", True), "post", short="Final/OT",
               period=5),
        _event("401910074", "2026-12-02T03:00Z", ("UTAH", "114", True), ("GS", "110", False), "post", short="Final", period=4),
        _event("401910075", "2026-12-02T04:00Z", ("MIN", "103"), ("POR", "92"), "in", short="5:33 - 4th", period=4,
               clock="5:33"),
        _event("401910080", "2026-12-03T00:30Z", ("BOS", "0"), ("NY", "0"), short="12/2 - 7:30 PM EST")]}
    EPL = {"events": [
        _event("740901", "2026-12-02T19:30Z", ("CRY", "0"), ("CHE", "0"), short="Scheduled", clock="0'"),
        _event("740902", "2026-12-02T20:15Z", ("BHA", "0"), ("BOU", "0"), short="Scheduled", clock="0'"),
        _event("740899", "2026-12-01T20:00Z", ("TOT", "1", False), ("ARS", "3", True), "post", "STATUS_FULL_TIME", "FT", 2,
               "90'+6'")]}

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(answer=None, **kw):
        f = FakeTime()
        asked = []
        def fetch(url):
            asked.append(url)
            if isinstance(answer, Exception):
                raise answer
            return answer
        a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime, fetch=fetch)
        a.s.update(kw)
        a.hint_until = 0
        return a, f, asked

    def previews():
        a, f, _ = _app(NBA)
        one = a.view(a.fetch(), "", f.now(), f.mono())
        a.on_key("F9", a.fetch()); a.on_key("F9", a.fetch()); a.hint_until = 0
        two = a.view(a.fetch(), "", f.now(), f.mono())
        b, f, _ = _app(EPL, league=4)
        b.on_key("F9", b.fetch()); b.hint_until = 0
        three = b.view(b.fetch(), "", f.now(), f.mono())
        return [("1_live.png", one), ("2_final.png", two), ("3_upcoming.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        g = parse(NBA, "basketball")
        check("live first, then the finished ones from the latest, then those to come",
              [(x["a"], x["b"], x["state"]) for x in g],
              [("MIN", "POR", "in"), ("UTAH", "GS", "post"), ("TOR", "HOU", "post"), ("IND", "CLE", "post"), ("BOS", "NY", "pre")])
        check("live game", (g[0]["sa"], g[0]["sb"], g[0]["text"], g[0]["win"], g[0]["t"]), ("103", "92", "Q4 5:33", "", T0 - 14400))
        check("finished games", [(x["sa"], x["sb"], x["text"], x["win"]) for x in g[1:4]],
              [("114", "110", "FINAL", "a"), ("114", "119", "FINAL/OT", "b"), ("124", "107", "FINAL", "a")])
        check("game to come has no score", (g[4]["sa"], g[4]["sb"], g[4]["text"]), ("", "", ""))
        e = parse(EPL, "soccer")
        check("soccer: home team on the left", [(x["a"], x["b"], x["state"], x["sa"], x["sb"], x["text"], x["win"]) for x in e],
              [("ARS", "TOT", "post", "3", "1", "FT", "a"), ("CHE", "CRY", "pre", "", "", "", ""),
               ("BOU", "BHA", "pre", "", "", "", "")])
        st = lambda name, period, clock, short="": {"period": period, "displayClock": clock,
                                                    "type": {"name": name, "state": "in", "shortDetail": short}}
        IP = "STATUS_IN_PROGRESS"
        cases = [("basketball", IP, 3, "5:42", ""), ("basketball", IP, 5, "2:10", ""), ("basketball", IP, 6, "0:40", ""),
                 ("football", "STATUS_HALFTIME", 2, "0:00", "Halftime"), ("football", "STATUS_END_PERIOD", 3, "0:00", "End of 3rd"),
                 ("hockey", IP, 2, "11:05", ""), ("hockey", IP, 4, "3:20", ""), ("hockey", IP, 5, "0:00", ""),
                 ("soccer", "STATUS_SECOND_HALF", 2, "67'", ""), ("soccer", "STATUS_FIRST_HALF", 1, "45'+2'", ""),
                 ("soccer", "STATUS_HALFTIME", 1, "45'", "HT"), ("baseball", IP, 5, "0:00", "Top 5th"),
                 ("basketball", IP, None, None, "2nd Qtr"), ("basketball", IP, True, "1:00", "")]
        check("what follows LIVE", [live_text(c[0], st(*c[1:])) for c in cases] + [live_text("basketball", {})],
              ["Q3 5:42", "OT 2:10", "2OT 0:40", "HALFTIME", "END OF 3RD", "P2 11:05", "OT 3:20", "SO", "67'", "45'+2'", "HT",
               "TOP 5TH", "2ND QTR", "", ""])
        odd = {"events": [None, 5, {}, {"id": "a", "competitions": []}, {"id": "b", "competitions": [{"competitors": [{}]}]},
                          {"id": "c", "competitions": [{"competitors": [{"team": None, "score": None}, {"score": 7.5}]}]},
                          {"id": "d", "date": "soon", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [
                              {"homeAway": "home", "team": {"abbreviation": "S\u00e3o Paulo FC"}, "score": "12345"},
                              {"homeAway": "away", "team": {"shortDisplayName": "\u00d6rebro"}, "score": {"value": 2}}]}]},
                          _event("e", "2026-12-02T23:00Z", ("AAA", "0"), ("BBB", "0"), "pre", "STATUS_POSTPONED", "Postponed")]}
        o = parse(odd, "hockey")
        check("odd entries", [(x["id"], x["state"], x["a"], x["b"], x["sa"], x["sb"], x["text"], x["t"] is None) for x in o],
              [("d", "in", "OREBR", "SAO P", "-", "123", "", True), ("e", "pre", "AAA", "BBB", "", "", "POSTPONED", False),
               ("c", "pre", "?", "?", "", "", "", True)])
        check("not a scoreboard", [parse(x, "soccer") for x in ({}, [], None, "x", {"events": None}, {"events": {}})], [[]] * 6)
        check("poll: live", next_poll(g, T0), LIVE_S)
        check("poll: nothing on", (next_poll(e, T0), next_poll([], T0), next_poll(g[1:4], T0)), (IDLE_S, IDLE_S, IDLE_S))
        kick = e[1]["t"]
        check("poll: at the next start, and every minute once it should have begun",
              (next_poll(e, kick - 200), next_poll(e, kick - 20), next_poll(e, kick + 300), next_poll(e, kick + 9000)),
              (200, LIVE_S, LIVE_S, IDLE_S))
        check("poll: a postponed game is not waited for", next_poll(o[1:2], o[1]["t"] + 60), IDLE_S)
        check("start time", (when_text(T0 + 3600, T0, time.gmtime), when_text(T0 + 19 * 3600, T0, time.gmtime),
                             when_text(T0 + 80 * 86400, T0, time.gmtime), when_text(None, T0), when_text(1e30, T0)),
              (("09:00", "TODAY"), ("03:00", "TOMORROW"), ("08:00", "SAT 20/2"), ("--:--", "TIME NOT SET"),
               ("--:--", "TIME NOT SET")))
        # the page
        a, f, asked = _app(NBA)
        w = a.view(None, "", f.now(), f.mono())
        check("nothing yet", (w["wait"], w["err"], w["league"]), (True, "", "NBA"))
        w2 = a.view(None, "URLError", f.now(), f.mono())
        d = a.fetch()
        check("one request, for the league on screen", asked, [URL % ("basketball", "nba")])
        check("a minute until the next one", a.poller.every, LIVE_S)
        v = a.view(d, "", f.now(), f.mono())
        check("first game", (v["i"], v["n"], v["a"], v["b"], v["sa"], v["sb"], v["state"], v["text"], v["lives"], v["old"]),
              (0, 5, "MIN", "POR", "103", "92", "in", "Q4 5:33", 1, False))
        a.on_key("F10", d); p = a.view(d, "", f.now(), f.mono())
        check("previous wraps to the game to come", (p["i"], p["state"], p["clock"], p["day"], p["hint"]),
              (4, "pre", "00:30", "TOMORROW", True))
        a.on_key("F9", d); a.on_key("F9", d)
        check("next", a.view(d, "", f.now(), f.mono())["i"], 1)
        f.go(BROWSE_S - 1); check("stays for two minutes", a.view(d, "", f.now(), f.mono())["i"], 1)
        f.go(1); check("then back to the first", (a.view(d, "", f.now(), f.mono())["i"], a.view(d, "", f.now(), f.mono())["hint"]),
                       (0, False))
        f.go(5 * LIVE_S)
        check("a live score that stopped arriving is old", a.view(d, "TimeoutError", f.now(), f.mono())["old"], True)
        a.on_key("F11", d); w3 = a.view(d, "", f.now(), f.mono())
        check("next league waits for its own answer", (a.s["league"], w3["league"], w3["wait"]), (1, "NFL", True))
        a.fetch(); check("and asks for it", asked[-1], URL % ("football", "nfl"))
        for _ in range(len(LEAGUES) - 1):
            a.on_key("F11", d)
        a.fetch(); n = len(asked); a.fetch()
        check("league wraps, a fresh answer is not asked for again", (a.s["league"], len(asked)), (0, n))
        f.go(LIVE_S); a.fetch(); check("but after a minute it is", len(asked), n + 1)
        b, f, _ = _app({"events": []})
        v0 = b.view(b.fetch(), "", f.now(), f.mono())
        check("no games", (v0["wait"], v0["n"], b.poller.every), (False, 0, IDLE_S))
        b.on_key("F9", b.fetch()); check("keys without games", b.view(b.fetch(), "", f.now(), f.mono())["n"], 0)
        c, f, _ = _app(OSError("offline"))
        try:
            c.fetch(); check("a failed request raises for the poller", True, False)
        except OSError:
            pass
        s, f, _ = _app(EPL, league=4)
        sv = s.view(s.fetch(), "", f.now(), f.mono())
        check("soccer card", (sv["soccer"], sv["a"], sv["b"], sv["sa"], sv["sb"], sv["text"], sv["win"]),
              (True, "ARS", "TOT", "3", "1", "FT", "a"))
        f.go(3 * IDLE_S + 1); check("old after half an hour", s.view(s.cache[4], "", f.now(), f.mono())["old"], True)
        shots = [x[1] for x in previews()] + [w, w2, w3, v, p, v0, sv, dict(v, hint=True, old=True), dict(v0, hint=True),
                                              dict(w2, hint=True), dict(v, n=40, i=30), dict(sv, text="FT (4-3 PENS)")]
        for x in o:
            k, f, _ = _app()
            k.sel = x["id"]; k.browse_until = 1e9
            shots.append(k.view(dict(league=0, games=o, at=f.now()), "", f.now(), f.mono()))
        shots.append(dict(shots[-3], text="DELAYED - RAIN, RESUMES 21:30 LOCAL TIME"))
        for sn in shots:
            render(sn)
        print("livescores sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_standings():
    APP = "standings"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    URL = "https://site.api.espn.com/apis/v2/sports/%s/%s/standings"
    LEAGUES = [("NBA", "basketball", "nba"), ("NFL", "football", "nfl"), ("MLB", "baseball", "mlb"), ("NHL", "hockey", "nhl"),
               ("EPL", "soccer", "eng.1"), ("LA LIGA", "soccer", "esp.1"), ("UCL", "soccer", "uefa.champions")]
    POLL_S, ROWS = 3600, 5
    CAPTIONS = {"soccer": "PLAYED / POINTS", "hockey": "W-L-OTL / POINTS"}     # what the two columns are; else:
    CAPTION = "WON-LOST / WIN PCT"

    def clean(s):
        """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
        s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
        s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                    if not unicodedata.combining(ch)).upper()
        return " ".join(s.split())

    def _dict(v):
        return v if isinstance(v, dict) else {}

    def _list(v):
        return v if isinstance(v, list) else []

    def _whole(stats, *names):
        """The first of the named statistics that is a whole number >= 0, else None."""
        for name in names:
            v = stats.get(name)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e6:
                return int(round(v))
        return None

    def _n(v):
        return "-" if v is None else str(v)

    def row(entry, sport):
        """One entry of a standings list -> dict(rank, team, rec, val) with the two columns as text, or None when it
    names no team. Statistics that are missing show as -."""
        entry = _dict(entry)
        team = _dict(entry.get("team"))
        name = (clean(team.get("abbreviation")) or clean(team.get("shortDisplayName")) or clean(team.get("displayName")))[:5]
        if not name.strip():
            return None
        stats = {}
        for st in _list(entry.get("stats")):
            if isinstance(st, dict) and isinstance(st.get("name"), str):
                stats[st["name"]] = st.get("value")
        w, lo, t, pts = _whole(stats, "wins"), _whole(stats, "losses"), _whole(stats, "ties"), _whole(stats, "points")
        if sport == "soccer":
            gp = _whole(stats, "gamesPlayed")
            if gp is None and None not in (w, lo, t):
                gp = w + lo + t
            rec, val = "P" + _n(gp), _n(pts)
        elif sport == "hockey":
            rec, val = "%s-%s-%s" % (_n(w), _n(lo), _n(_whole(stats, "otLosses", "overtimeLosses"))), _n(pts)
        else:
            rec = "%s-%s" % (_n(w), _n(lo)) + ("-%d" % t if t else "")
            pct = stats.get("winPercent")
            if not (isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 <= pct <= 1):
                pct = (w + 0.5 * (t or 0)) / (w + lo + (t or 0)) if None not in (w, lo) and w + lo + (t or 0) else None
            val = "-" if pct is None else "1.000" if pct >= 0.9995 else ("%.3f" % pct)[1:]
        return dict(rank=_whole(stats, "rank", "playoffSeed"), team=name.strip(), rec=rec, val=val)

    def parse(j, sport):
        """ESPN standings -> [(group name, rows)], one group per conference (or one nameless group for a single table).
    Rows are in table order with ranks 1..n: ESPN's own rank when every team has one, else the order it sent."""
        groups = []
        def walk(node, depth):
            node = _dict(node)
            entries = _list(_dict(node.get("standings")).get("entries"))
            rows = [r for r in (row(e, sport) for e in entries) if r]
            if rows:
                if all(r["rank"] for r in rows):
                    rows.sort(key=lambda r: r["rank"])             # stable: equal ranks keep ESPN's order
                for i, r in enumerate(rows):
                    r["rank"] = i + 1
                groups.append((clean(node.get("abbreviation")) or clean(node.get("name")), rows))
            if depth < 4:
                for child in _list(node.get("children")):
                    walk(child, depth + 1)
        walk(j, 0)
        return [("", groups[0][1])] if len(groups) == 1 else groups

    def pages_of(groups):
        """The table cut into screens: [(group name, five rows at most)]."""
        return [(name, rows[i:i + ROWS]) for name, rows in groups for i in range(0, len(rows), ROWS)]

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"league": 0}
            self.s = load_settings(d) if persist else d
            if not 0 <= self.s["league"] < len(LEAGUES): self.s["league"] = 0
            self.get_json = fetch or http_json
            self.cache = {}                            # league -> its last answer, so that F11 does not ask again at once
            self.poller = Poller(self.fetch, POLL_S)
            self.page = 0
            self.hint_until = mono() + 8
        def fetch(self):
            """One request for the league on screen (none if it was read less than an hour ago)."""
            i, now = self.s["league"], self.now()
            d = self.cache.get(i)
            if not d or now - d["at"] >= POLL_S - 60:
                name, sport, league = LEAGUES[i]
                d = dict(league=i, groups=parse(self.get_json(URL % (sport, league), limit=3_000_000), sport), at=now)
                self.cache[i] = d
            return d
        def start(self):
            self.poller.start()
        def stop(self): pass
        def on_key(self, key, data=None):
            if data is None:
                data = self.poller.get()[0]
            n = len(pages_of(data["groups"])) if data and data["league"] == self.s["league"] else 0
            if key in ("F9", "F10") and n:
                self.page = (min(self.page, n - 1) + (1 if key == "F9" else -1)) % n
            elif key == "F11":
                self.s["league"] = (self.s["league"] + 1) % len(LEAGUES)
                self.page = 0
                self.poller.poke()
                if self.persist:
                    save_settings(self.s)
            self.hint_until = self.mono() + 5
        def view(self, data, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            name, sport, _ = LEAGUES[self.s["league"]]
            base = dict(league=name, caption=CAPTIONS.get(sport, CAPTION), hint=mono < self.hint_until)
            if not data or data["league"] != self.s["league"]:
                return dict(base, wait=True, err=err)
            pages = pages_of(data["groups"])
            base.update(wait=False, pages=len(pages), old=now - data["at"] > 3 * POLL_S)
            if not pages:
                return base
            self.page = min(self.page, len(pages) - 1)
            group, rows = pages[self.page]
            return dict(base, page=self.page + 1, group=group, rows=[(str(r["rank"]), r["team"], r["rec"], r["val"]) for r in rows])
        def snapshot(self):
            data, at, err, ver = self.poller.get()
            return self.view(data, err, self.now(), self.mono())

    ACCENT = SYS_MINT
    HINT = "F9 PAGE  F11 LEAGUE"                   # F10 (page back) does not fit the line

    def clip(s, width, size, weight=0.15):
        """The text cut at the right until it fits the width."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def err_words(err):
        """'URLError' -> 'URL ERROR'."""
        return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                       for i, c in enumerate(err)).upper()

    def message(cv, title, color, lines):
        """A state without a table: a word in the middle and up to two small lines under it."""
        size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
        csmooth(cv, title, 26, size, color, 0.17)
        for i, (text, col) in enumerate(lines):
            csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

    def render(s):
        cv = Canvas()
        if s["wait"] or not s["pages"]:
            header(cv, s["league"], ACCENT)
            if not s["wait"]:
                message(cv, "NO TABLE", LABEL2, [("NOTHING PUBLISHED YET", GRAY2)])
            elif s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("ESPN STANDINGS", GRAY2)])
            if s["hint"]:
                footer(cv, HINT)
            return cv
        count = "%d/%d" % (s["page"], s["pages"])
        room = R - L - 8 - smooth_width(s["league"], 8, 0.17) - smooth_width(count, 8, 0.14)
        right = "OLD" if s["old"] else (clip(s["group"], room, 8, 0.14) + " " + count).strip()
        header(cv, s["league"], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
        wide = max([smooth_width(r[3], 8, 0.16) for r in s["rows"]] + [smooth_width("00", 8, 0.16)])
        for i, (rank, team, rec, val) in enumerate(s["rows"]):
            y, lead = 13 + i * 12, rank == "1"
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY5 if lead else GRAY6)
            rsmooth(cv, rank, L + 13, y + 2, 8, ACCENT if lead else GRAY1, 0.16)
            draw_smooth(cv, clip(team, 34, 8, 0.17), L + 18, y + 2, 8, LABEL, 0.17 if lead else 0.15)
            rsmooth(cv, val, R - 3, y + 2, 8, LABEL, 0.16)
            size = fit_size(rec, R - L - 62 - wide, (8, 7))
            rsmooth(cv, clip(rec, R - L - 62 - wide, size), R - 9 - wide, y + 10 - size, size, LABEL2)
        footer(cv, HINT if s["hint"] else s["caption"], GRAY1 if s["hint"] else GRAY2)
        return cv

    # the shape of a real answer (trimmed to what the page reads, plus a little it must ignore)
    def _entry(abbr, **stats):
        return {"team": {"id": "1", "abbreviation": abbr, "displayName": abbr.title(), "shortDisplayName": abbr.title(),
                         "logos": [{"href": "https://example.invalid/x.png"}]},
                "stats": [{"name": k, "type": k.lower(), "value": v, "displayValue": str(v)} for k, v in stats.items()] +
                         [{"name": "overall", "displayValue": "1-1"}]}

    def _soccer(*rows):
        """rows: (abbreviation, played, wins, draws, losses, points), in table order."""
        return {"name": "English Premier League", "abbreviation": "Premier League", "children": [{
            "name": "2026-27 English Premier League", "abbreviation": "2026-2027", "standings": {"name": "overall", "entries": [
                _entry(a, gamesPlayed=float(p), wins=float(w), ties=float(d), losses=float(lo), points=float(pts),
                       rank=float(i + 1))
                for i, (a, p, w, d, lo, pts) in enumerate(rows)]}}]}

    def _conf(name, abbr, rows):
        """rows: (abbreviation, wins, losses, seed), in the scrambled order ESPN sends them."""
        return {"name": name, "abbreviation": abbr, "standings": {"entries": [
            _entry(a, wins=float(w), losses=float(lo), winPercent=w / float(w + lo), playoffSeed=float(seed), gamesBehind=0.0)
            for a, w, lo, seed in rows]}}

    EPL = _soccer(("ARS", 12, 9, 2, 1, 29), ("MNC", 12, 8, 2, 2, 26), ("BHA", 12, 7, 3, 2, 24), ("LIV", 12, 7, 2, 3, 23),
                  ("BOU", 12, 6, 4, 2, 22), ("CHE", 12, 6, 3, 3, 21), ("AVL", 12, 6, 2, 4, 20), ("NEW", 12, 5, 4, 3, 19),
                  ("TOT", 12, 5, 3, 4, 18), ("MAN", 12, 5, 2, 5, 17), ("WOL", 12, 0, 3, 9, 3))
    NBA = {"name": "National Basketball Association", "abbreviation": "NBA", "children": [
        _conf("Eastern Conference", "East", [("MIL", 4, 18, 15), ("BKN", 5, 16, 14), ("DET", 18, 4, 1), ("NY", 15, 6, 3),
                                             ("CLE", 16, 6, 2), ("BOS", 14, 8, 4), ("ORL", 13, 9, 5), ("MIA", 12, 9, 6)]),
        _conf("Western Conference", "West", [("OKC", 21, 1, 1), ("LAL", 15, 5, 3), ("DEN", 16, 5, 2), ("HOU", 14, 6, 4),
                                             ("SA", 14, 7, 5), ("UTAH", 6, 15, 6)])]}
    NHL = {"children": [{"name": "Eastern Conference", "abbreviation": "East", "standings": {"entries": [
        _entry("CAR", wins=21.0, losses=3.0, otLosses=3.0, points=45.0, playoffSeed=1.0, gamesPlayed=27.0),
        _entry("NJ", wins=18.0, losses=5.0, otLosses=4.0, points=40.0, playoffSeed=2.0, gamesPlayed=27.0),
        _entry("OTT", wins=18.0, losses=6.0, otLosses=3.0, points=39.0, playoffSeed=3.0, gamesPlayed=27.0),
        _entry("FLA", wins=16.0, losses=8.0, otLosses=3.0, points=35.0, playoffSeed=4.0, gamesPlayed=27.0),
        _entry("TB", wins=15.0, losses=8.0, otLosses=4.0, points=34.0, playoffSeed=5.0, gamesPlayed=27.0)]}}]}
    T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(answer=None, **kw):
        f = FakeTime()
        asked = []
        def fetch(url, limit=0):
            asked.append(url)
            if isinstance(answer, Exception):
                raise answer
            return answer
        a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
        a.s.update(kw)
        a.hint_until = 0
        return a, f, asked

    def previews():
        a, f, _ = _app(EPL, league=4)
        one = a.view(a.fetch(), "", f.now(), f.mono())
        b, f, _ = _app(NBA)
        two = b.view(b.fetch(), "", f.now(), f.mono())
        c, f, _ = _app(NHL, league=3)
        three = c.view(c.fetch(), "", f.now(), f.mono())
        return [("1_soccer.png", one), ("2_conference.png", two), ("3_hockey.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        e = parse(EPL, "soccer")
        check("one table has no group name", (len(e), e[0][0], len(e[0][1])), (1, "", 11))
        check("soccer rows: played and points", (e[0][1][0], e[0][1][10]),
              (dict(rank=1, team="ARS", rec="P12", val="29"), dict(rank=11, team="WOL", rec="P12", val="3")))
        n = parse(NBA, "basketball")
        check("conferences", [(g, len(rows)) for g, rows in n], [("EAST", 8), ("WEST", 6)])
        check("sorted by seed although ESPN sends them mixed", [r["team"] for r in n[0][1]],
              ["DET", "CLE", "NY", "BOS", "ORL", "MIA", "BKN", "MIL"])
        check("ranks count from 1 within the list sent", [r["rank"] for r in n[0][1]], list(range(1, 9)))
        check("won-lost and share", (n[0][1][0], n[1][1][0]["val"], n[0][1][7]["val"]),
              (dict(rank=1, team="DET", rec="18-4", val=".818"), ".955", ".182"))
        h = parse(NHL, "hockey")
        check("hockey rows", h[0][1][0], dict(rank=1, team="CAR", rec="21-3-3", val="45"))
        check("football with a tie", (row(_entry("BUF", wins=10.0, losses=1.0, ties=1.0), "football"),
                                      row(_entry("NYJ", wins=0.0, losses=0.0, ties=0.0), "football"),
                                      row(_entry("KC", wins=12.0, losses=0.0, winPercent=1.0), "football")["val"]),
              (dict(rank=None, team="BUF", rec="10-1-1", val=".875"), dict(rank=None, team="NYJ", rec="0-0", val="-"), "1.000"))
        check("missing statistics", (row({"team": {"abbreviation": "abc"}}, "soccer"), row({"team": {"abbreviation": "abc"},
              "stats": [None, {"name": "wins", "value": "9"}, {"name": 5}, {"name": "losses", "value": 2.0}]}, "basketball"),
              row(_entry("X", wins=1.0, losses=1.0, ties=1.0), "soccer")["rec"], row({"team": {"abbreviation": "x"}}, "hockey")),
              (dict(rank=None, team="ABC", rec="P-", val="-"), dict(rank=None, team="ABC", rec="--2", val="-"), "P3",
               dict(rank=None, team="X", rec="-----", val="-")))
        check("no team, no row", [row(x, "soccer") for x in (None, {}, {"team": None}, {"team": {"abbreviation": "\u4e2d"}}, 7)],
              [None] * 5)
        check("names", (row({"team": {"shortDisplayName": "\u00c5lesund FK"}}, "soccer")["team"],
                        row({"team": {"abbreviation": "", "displayName": "Real Madrid"}}, "soccer")["team"]), ("ALESU", "REAL"))
        mixed = {"children": [{"abbreviation": "A", "standings": {"entries": [
            _entry("TWO", wins=1.0, losses=1.0, rank=2.0), _entry("NIL", wins=1.0, losses=1.0), _entry("ONE", wins=1.0, losses=1.0,
                                                                                                   rank=1.0)]}},
            {"name": "Empty", "standings": {"entries": []}}, None,
            {"name": "Group B", "children": [{"name": "Deep", "standings": {"entries": [_entry("DD", wins=3.0, losses=0.0)]}}]}]}
        m = parse(mixed, "basketball")
        check("a rank missing: the order sent; empty groups dropped; nested groups found",
              [(g, [(r["rank"], r["team"]) for r in rows]) for g, rows in m],
              [("A", [(1, "TWO"), (2, "NIL"), (3, "ONE")]), ("DEEP", [(1, "DD")])])
        check("not a table", [parse(x, "soccer") for x in ({}, [], None, "x", {"children": None}, {"standings": {"entries": 5}})],
              [[]] * 6)
        check("pages", [(g, len(rows)) for g, rows in pages_of(n)], [("EAST", 5), ("EAST", 3), ("WEST", 5), ("WEST", 1)])
        # the page
        a, f, asked = _app(NBA)
        w = a.view(None, "", f.now(), f.mono())
        w2 = a.view(None, "URLError", f.now(), f.mono())
        check("nothing yet", (w["wait"], w["err"], w["league"], w2["err"]), (True, "", "NBA", "URLError"))
        d = a.fetch()
        check("one request, for the league on screen", asked, [URL % ("basketball", "nba")])
        snap = lambda: a.view(d, "", f.now(), f.mono())
        v = snap()
        check("first page", (v["page"], v["pages"], v["group"], v["rows"][0], len(v["rows"]), v["caption"], v["old"]),
              (1, 4, "EAST", ("1", "DET", "18-4", ".818"), 5, CAPTION, False))
        a.on_key("F9", d); p2 = snap()
        check("F9: the rest of the conference", (p2["page"], p2["group"], [r[0] for r in p2["rows"]], p2["hint"]),
              (2, "EAST", ["6", "7", "8"], True))
        a.on_key("F9", d); p3 = snap()
        check("then the next conference from rank 1", (p3["page"], p3["group"], p3["rows"][0][:2]), (3, "WEST", ("1", "OKC")))
        a.on_key("F9", d); a.on_key("F9", d); check("wraps", snap()["page"], 1)
        a.on_key("F10", d); check("F10 goes back and wraps", (snap()["page"], snap()["group"]), (4, "WEST"))
        f.go(6); check("the hint goes away", snap()["hint"], False)
        a.fetch(); f.go(POLL_S - 120); a.fetch(); check("no second request within the hour", len(asked), 1)
        f.go(120); d = a.fetch(); check("then one", len(asked), 2)
        f.go(3 * POLL_S + 1); check("old after three hours without an answer", snap()["old"], True)
        a.on_key("F11", d); w3 = snap()
        check("F11: next league, first page, waits for its answer", (a.s["league"], a.page, w3["league"], w3["wait"]),
              (1, 0, "NFL", True))
        a.fetch(); check("and asks for it", asked[-1], URL % ("football", "nfl"))
        for _ in range(len(LEAGUES) - 1):
            a.on_key("F11", d)
        check("league wraps", a.s["league"], 0)
        a.on_key("F9", None); check("keys without data", a.page, 0)
        b, f, _ = _app({"children": []}, league=2)
        v0 = b.view(b.fetch(), "", f.now(), f.mono())
        check("no table", (v0["wait"], v0["pages"]), (False, 0))
        b.on_key("F9", b.fetch()); b.on_key("F10", b.fetch())
        c, f, _ = _app(OSError("offline"))
        try:
            c.fetch(); check("a failed request raises for the poller", True, False)
        except OSError:
            pass
        s, f, _ = _app(EPL, league=4)
        s.page = 99
        sv = s.view(s.fetch(), "", f.now(), f.mono())
        check("soccer page, a page number past the end is pulled back",
              (sv["page"], sv["pages"], sv["group"], sv["rows"], sv["caption"]),
              (3, 3, "", [("11", "WOL", "P12", "3")], "PLAYED / POINTS"))
        k, f, _ = _app(NHL, league=3)
        hv = k.view(k.fetch(), "", f.now(), f.mono())
        check("hockey page", (hv["rows"][1], hv["caption"]), (("2", "NJ", "18-5-4", "40"), "W-L-OTL / POINTS"))
        wide = dict(v, group="AMERICAN FOOTBALL CONFERENCE", page=12, pages=12,
                    rows=[("36", "WWWWW", "123-123-12", "1.000")] * 5, league="LA LIGA")
        for sn in [x[1] for x in previews()] + [w, w2, w3, v, p2, p3, v0, sv, hv, wide, dict(wide, hint=True, old=True),
                                               dict(v0, hint=True), dict(w2, hint=True), dict(v, rows=[])]:
            render(sn)
        print("standings sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_f1():
    APP = "f1"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    HOST = "https://api.jolpi.ca/ergast/f1/current/"
    PATHS = ("next.json", "driverstandings.json", "constructorstandings.json")
    POLL_S, ROWS = 3600, 5
    RACE_S = 3 * 3600                              # how long after its start a race counts as going on
    SESSIONS = (("FirstPractice", "PRACTICE 1"), ("SecondPractice", "PRACTICE 2"), ("ThirdPractice", "PRACTICE 3"),
                ("SprintQualifying", "SPRINT QUALI"), ("SprintShootout", "SPRINT QUALI"), ("Sprint", "SPRINT"),
                ("Qualifying", "QUALIFYING"))
    DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    def clean(s):
        """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
        s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
        s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                    if not unicodedata.combining(ch)).upper()
        return " ".join(s.split())

    def _dict(v):
        return v if isinstance(v, dict) else {}

    def _list(v):
        return v if isinstance(v, list) else []

    def start_time(d):
        """{'date': '2026-12-06', 'time': '13:00:00Z'} -> (seconds since 1970, True); a date alone -> (its midnight
    UTC, False); anything else -> (None, False)."""
        d = _dict(d)
        try:
            day = datetime.datetime.strptime(str(d.get("date"))[:10], "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            return None, False
        try:
            h = datetime.datetime.strptime(str(d.get("time"))[:5], "%H:%M")
        except ValueError:
            return day.timestamp(), False
        return day.timestamp() + h.hour * 3600 + h.minute * 60, True

    def parse_next(j):
        """The answer of current/next.json -> dict(name, place, round, sessions) or None between seasons.
    sessions: [(label, time, has a clock time)] in the order they happen, the race among them."""
        table = _dict(_dict(_dict(j).get("MRData")).get("RaceTable"))
        races = [r for r in _list(table.get("Races")) if isinstance(r, dict)]
        if not races:
            return None
        r = races[0]
        t, clock = start_time(r)
        if t is None:
            return None
        loc = _dict(_dict(r.get("Circuit")).get("Location"))
        place = ", ".join(x for x in (clean(loc.get("locality")), clean(loc.get("country"))) if x)
        sessions = [("RACE", t, clock)]
        for key, label in SESSIONS:
            st, sc = start_time(r.get(key))
            if st is not None:
                sessions.append((label, st, sc))
        sessions.sort(key=lambda x: x[1])
        return dict(name=clean(r.get("raceName")) or "GRAND PRIX", place=place, round=clean(str(r.get("round") or "")),
                    sessions=sessions)

    def parse_table(j, drivers):
        """The answer of current/driverstandings.json or constructorstandings.json -> dict(season, round, rows);
    a row is (position, name, points). Rows without a name are left out."""
        table = _dict(_dict(_dict(j).get("MRData")).get("StandingsTable"))
        first = _dict((_list(table.get("StandingsLists")) or [None])[0])
        rows = []
        for e in _list(first.get("DriverStandings" if drivers else "ConstructorStandings")):
            e = _dict(e)
            if drivers:
                who = _dict(e.get("Driver"))
                name = clean(who.get("familyName")) or clean(who.get("code")) or clean(who.get("driverId"))
            else:
                name = clean(_dict(e.get("Constructor")).get("name"))
            if not name:
                continue
            pos = clean(str(e.get("position") or e.get("positionText") or "-"))[:2]
            pts = clean(str(e.get("points") if e.get("points") is not None else "-"))[:6]
            rows.append((pos, name, pts[:-2] if pts.endswith(".0") else pts))
        return dict(season=clean(str(first.get("season") or table.get("season") or "")),
                    round=clean(str(first.get("round") or table.get("round") or "")), rows=rows)

    def parse(answers):
        """The three answers (next race, drivers, constructors) -> what the page keeps."""
        return dict(next=parse_next(answers[0]), drivers=parse_table(answers[1], True), teams=parse_table(answers[2], False))

    def countdown(secs):
        """4D 5H, 5H 12M, 12M: two units at most, rounded down."""
        secs = max(0, int(secs))
        if secs >= 86400: return "%dD %dH" % (secs // 86400, secs % 86400 // 3600)
        if secs >= 3600: return "%dH %dM" % (secs // 3600, secs % 3600 // 60)
        return "%dM" % (secs // 60)

    def local_text(t, clock, local=time.localtime):
        """SUN 6 DEC 13:00 in local time; without a clock time only the date (of the UTC day, which is all we know)."""
        try:
            lt = local(t) if clock else time.gmtime(t)
        except (OverflowError, OSError, ValueError):
            return ""
        day = "%s %d %s" % (DAYS[lt.tm_wday], lt.tm_mday, MONTHS[lt.tm_mon - 1])
        return "%s %02d:%02d" % (day, lt.tm_hour, lt.tm_min) if clock else day

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime, fetch=None):
            self.persist, self.now, self.mono, self.local = persist, now, mono, local
            d = {"view": 0}
            self.s = load_settings(d) if persist else d
            if not 0 <= self.s["view"] <= 2: self.s["view"] = 0
            self.get_json = fetch or http_json
            self.poller = Poller(lambda: parse([self.get_json(HOST + p) for p in PATHS]), POLL_S)
            self.page, self.session = 0, None          # page of a table; session of the weekend (None = the race)
            self.hint_until = mono() + 8
        def start(self):
            self.poller.start()
        def stop(self): pass
        def on_key(self, key, data=None):
            if data is None:
                data = self.poller.get()[0]
            if key == "F9":
                self.s["view"] = (self.s["view"] + 1) % 3
                self.page, self.session = 0, None
                if self.persist:
                    save_settings(self.s)
            elif key == "F10" and data:
                if self.s["view"] == 0:
                    labels = [x[0] for x in (data["next"] or {}).get("sessions", [])]
                    if labels:
                        i = labels.index(self.session) if self.session in labels else labels.index("RACE")
                        self.session = labels[(i + 1) % len(labels)]
                else:
                    rows = data["drivers" if self.s["view"] == 1 else "teams"]["rows"]
                    self.page = (self.page + 1) % max(1, -(-len(rows) // ROWS))
            self.hint_until = self.mono() + 5
        def view(self, data, at, err, now, mono=0.0):
            """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
            base = dict(view=self.s["view"], hint=mono < self.hint_until)
            if data is None:
                return dict(base, wait=True, err=err)
            base.update(wait=False, old=now - at > 3 * POLL_S)
            if self.s["view"]:
                t = data["drivers" if self.s["view"] == 1 else "teams"]
                pages = max(1, -(-len(t["rows"]) // ROWS))
                page = self.page = min(self.page, pages - 1)
                return dict(base, rows=t["rows"][page * ROWS:(page + 1) * ROWS], page=page + 1, pages=pages,
                            season=t["season"], round=t["round"])
            n = data["next"]
            if not n:
                return dict(base, off=True, season=data["drivers"]["season"])
            label, t, clock = next((x for x in n["sessions"] if x[0] == self.session), None) or \
                next(x for x in n["sessions"] if x[0] == "RACE")
            left = t - now
            if not clock:                              # only the day is known: count whole days
                state, count = ("soon", "%dD" % (left // 86400 + 1)) if left > 0 else ("now", "TODAY") if left > -86400 \
                    else ("over", "")
            else:
                state = "soon" if left > 0 else "now" if left > -(RACE_S if label == "RACE" else 3600) else "over"
                count = countdown(left) if left > 0 else ""
            return dict(base, off=False, name=n["name"], place=n["place"], round=n["round"], label=label, state=state,
                        count=count, when=local_text(t, clock, self.local))
        def snapshot(self):
            data, at, err, ver = self.poller.get()
            return self.view(data, at, err, self.now(), self.mono())

    ACCENT = SYS_RED
    TITLES = ("F1", "F1 DRIVERS", "F1 TEAMS")

    def clip(s, width, size, weight=0.15):
        """The text cut at the right until it fits the width."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
        """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
        size = fit_size(s, width, sizes, weight)
        draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

    def err_words(err):
        """'URLError' -> 'URL ERROR'."""
        return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                       for i, c in enumerate(err)).upper()

    def message(cv, title, color, lines):
        """A state without data: a word in the middle and up to two small lines under it."""
        size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
        csmooth(cv, title, 26, size, color, 0.17)
        for i, (text, col) in enumerate(lines):
            csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

    def render(s):
        cv = Canvas()
        hint = "F9 VIEW  F10 PAGE" if s["view"] else "F9 VIEW  F10 SESSION"
        if s["wait"]:
            header(cv, TITLES[s["view"]], ACCENT)
            if s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("API.JOLPI.CA", GRAY2)])
            if s["hint"]:
                footer(cv, "F9 VIEW")
            return cv
        if s["view"]:                                  # a championship table: five rows on rounded cards
            right = "OLD" if s["old"] else "%d/%d" % (s["page"], s["pages"])
            header(cv, TITLES[s["view"]], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
            for i, (pos, name, pts) in enumerate(s["rows"]):
                y, lead = 13 + i * 12, pos == "1"
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY5 if lead else GRAY6)
                rsmooth(cv, pos, L + 12, y + 2, 8, ACCENT if lead else GRAY1, 0.16)
                rsmooth(cv, pts, R - 3, y + 2, 8, LABEL, 0.16)
                fitted(cv, name, L + 17, y + 2, R - L - 25 - smooth_width(pts, 8, 0.16), (8, 7), LABEL if lead else LABEL2,
                       0.17 if lead else 0.15)
            if not s["rows"]:
                message(cv, "NO STANDINGS", LABEL2, [("NOTHING PUBLISHED YET", GRAY2)])
            if s["hint"]:
                footer(cv, hint)
            elif s["season"]:
                footer(cv, "%s AFTER ROUND %s" % (s["season"], s["round"]) if s["round"] else "SEASON %s" % s["season"], GRAY2)
            return cv
        if s["off"]:
            header(cv, "F1", ACCENT, "OLD" if s["old"] else "", SYS_ORANGE)
            message(cv, "OFF SEASON", LABEL, [("NO RACE ON THE CALENDAR", LABEL2)] +
                    ([("F9: FINAL %s STANDINGS" % s["season"], GRAY2)] if s["season"] else []))
            if s["hint"]:
                footer(cv, "F9 VIEW")
            return cv
        right = "OLD" if s["old"] else "ROUND %s" % s["round"] if s["round"] else ""
        header(cv, "F1", ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
        fitted(cv, s["name"], L, 14, R - L + 1, (10, 9, 8, 7), LABEL, 0.16)
        draw_smooth(cv, clip(s["place"], R - L + 1, 7), L, 27, 7, LABEL2)
        if s["state"] == "soon":
            draw_smooth(cv, s["label"] + " IN", L, 39, 7, ACCENT)
            fitted(cv, s["count"], L, 48, R - L + 1, (16, 14, 12), LABEL, 0.17)
        else:
            draw_smooth(cv, s["label"], L, 39, 7, ACCENT)
            word = "UNDER WAY" if s["state"] == "now" and s["count"] != "TODAY" else "TODAY" if s["state"] == "now" else "FINISHED"
            fitted(cv, word, L, 48, R - L + 1, (16, 14, 12), SYS_GREEN if s["state"] == "now" else LABEL2, 0.17)
        if s["hint"]:
            footer(cv, hint)
        else:
            draw_smooth(cv, clip(s["when"], R - L + 1, 8), L, 68, 8, LABEL2)
        return cv

    # real answers, trimmed to what the page reads plus a little it must ignore
    NEXT = {"MRData": {"series": "f1", "total": "1", "RaceTable": {"season": "2026", "round": "23", "Races": [{
        "season": "2026", "round": "23", "raceName": "Abu Dhabi Grand Prix",
        "Circuit": {"circuitId": "yas_marina", "circuitName": "Yas Marina Circuit",
                    "Location": {"lat": "24.4672", "long": "54.6031", "locality": "Abu Dhabi", "country": "UAE"}},
        "date": "2026-12-06", "time": "13:00:00Z", "FirstPractice": {"date": "2026-12-04", "time": "09:30:00Z"},
        "SecondPractice": {"date": "2026-12-04", "time": "13:00:00Z"}, "ThirdPractice": {"date": "2026-12-05", "time": "10:30:00Z"},
        "Qualifying": {"date": "2026-12-05", "time": "14:00:00Z"}}]}}}

    def _drivers(*rows):
        return {"MRData": {"total": str(len(rows)), "StandingsTable": {"season": "2026", "round": "22", "StandingsLists": [{
            "season": "2026", "round": "22", "DriverStandings": [
                {"position": str(i + 1), "positionText": str(i + 1), "points": pts, "wins": "0",
                 "Driver": {"driverId": name.lower(), "code": name[:3].upper(), "givenName": "X", "familyName": name},
                 "Constructors": [{"constructorId": "t", "name": "Team"}]} for i, (name, pts) in enumerate(rows)]}]}}}

    def _teams(*rows):
        return {"MRData": {"total": str(len(rows)), "StandingsTable": {"season": "2026", "round": "22", "StandingsLists": [{
            "season": "2026", "round": "22", "ConstructorStandings": [
                {"position": str(i + 1), "positionText": str(i + 1), "points": pts, "wins": "0",
                 "Constructor": {"constructorId": name.lower(), "name": name}} for i, (name, pts) in enumerate(rows)]}]}}}

    DRIVERS = _drivers(("Antonelli", "427"), ("Verstappen", "316"), ("Russell", "282"), ("Hamilton", "275"), ("Leclerc", "256"),
                       ("Norris", "201"), ("Piastri", "187.5"), ("H\u00fclkenberg", "44"), ("P\u00e9rez", "12"),
                       ("Bortoleto", "6"), ("Lindblad", "0"))
    TEAMS = _teams(("Mercedes", "709"), ("Ferrari", "531"), ("Red Bull", "456"), ("McLaren", "388"), ("Aston Martin", "143"),
                   ("Williams", "97"), ("Racing Bulls", "71"), ("Haas F1 Team", "66"), ("Alpine F1 Team", "40"), ("Audi", "38"),
                   ("Cadillac F1 Team", "9"))
    T0 = 1796198400.0                              # 2026-12-02 08:00 UTC, a Wednesday

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(**kw):
        f = FakeTime()
        a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime)
        a.s.update(kw)
        a.hint_until = 0
        return a, f

    def previews():
        data = parse([NEXT, DRIVERS, TEAMS])
        a, f = _app()
        one = a.view(data, T0, "", f.now(), f.mono())
        b, f = _app(view=1)
        two = b.view(data, T0, "", f.now(), f.mono())
        c, f = _app(view=2)
        three = c.view(data, T0, "", f.now(), f.mono())
        return [("1_next_race.png", one), ("2_drivers.png", two), ("3_teams.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        race = 1796562000.0                                    # 2026-12-06 13:00 UTC
        n = parse_next(NEXT)
        check("next race", (n["name"], n["place"], n["round"]), ("ABU DHABI GRAND PRIX", "ABU DHABI, UAE", "23"))
        check("its sessions in order", n["sessions"], [
            ("PRACTICE 1", race - 185400, True), ("PRACTICE 2", race - 172800, True), ("PRACTICE 3", race - 95400, True),
            ("QUALIFYING", race - 82800, True), ("RACE", race, True)])
        off = {"MRData": {"RaceTable": {"season": "2026", "Races": []}}}
        check("between seasons", [parse_next(x) for x in (off, {}, None, [], {"MRData": None}, {"MRData": {"RaceTable": {
            "Races": [{"raceName": "No date"}]}}})], [None] * 6)
        bare = parse_next({"MRData": {"RaceTable": {"Races": [{"date": "2027-03-07", "Circuit": None, "Sprint": {"date": "x"},
                                                               "Qualifying": {"date": "2027-03-06"}}]}}})
        check("a race with a date only", (bare["name"], bare["place"], bare["round"], [x[0] for x in bare["sessions"]],
                                          bare["sessions"][1][2]), ("GRAND PRIX", "", "", ["QUALIFYING", "RACE"], False))
        check("start time", (start_time({"date": "1970-01-02", "time": "01:30:00Z"}), start_time({"date": "1970-01-02"}),
                             start_time({"date": "soon"}), start_time(None), start_time({"date": "1970-01-02", "time": 7})),
              ((91800.0, True), (86400.0, False), (None, False), (None, False), (86400.0, False)))
        d = parse_table(DRIVERS, True)
        check("drivers", (d["season"], d["round"], len(d["rows"]), d["rows"][0], d["rows"][6], d["rows"][7], d["rows"][8]),
              ("2026", "22", 11, ("1", "ANTONELLI", "427"), ("7", "PIASTRI", "187.5"), ("8", "HULKENBERG", "44"),
               ("9", "PEREZ", "12")))
        t = parse_table(TEAMS, False)
        check("constructors", (len(t["rows"]), t["rows"][2], t["rows"][10]),
              (11, ("3", "RED BULL", "456"), ("11", "CADILLAC F1 TEAM", "9")))
        odd = {"MRData": {"StandingsTable": {"season": 2026, "StandingsLists": [{"DriverStandings": [
            None, {}, {"Driver": {}}, {"positionText": "-", "points": 12.0, "Driver": {"code": "abc"}},
            {"position": "2", "Driver": {"driverId": "max_verstappen", "familyName": None}},
            {"position": "3", "points": "1234567.5", "Driver": {"familyName": "\u5468"}}]}]}}}
        check("odd rows", parse_table(odd, True),
              dict(season="2026", round="", rows=[("-", "ABC", "12"), ("2", "MAX_VERSTAPPEN", "-")]))
        check("no table", [parse_table(x, False)["rows"] for x in ({}, None, {"MRData": {"StandingsTable": {"StandingsLists": []}}},
                                                                    DRIVERS)], [[]] * 4)
        check("countdown", [countdown(x) for x in (-5, 59, 60, 3599, 3600, 86399, 86400, 4 * 86400 + 5 * 3600 + 59)],
              ["0M", "0M", "1M", "59M", "1H 0M", "23H 59M", "1D 0H", "4D 5H"])
        check("local time", (local_text(race, True, time.gmtime), local_text(race, False, time.gmtime),
                             local_text(race, True, lambda x: time.gmtime(x + 8 * 3600)), local_text(1e30, True)),
              ("SUN 6 DEC 13:00", "SUN 6 DEC", "SUN 6 DEC 21:00", ""))
        data = parse([NEXT, DRIVERS, TEAMS])
        a, f = _app()
        w = a.view(None, 0.0, "", f.now(), f.mono())
        w2 = a.view(None, 0.0, "URLError", f.now(), f.mono())
        check("nothing yet", (w["wait"], w["err"], w2["err"]), (True, "", "URLError"))
        snap = lambda: a.view(data, T0, "", f.now(), f.mono())
        v = snap()
        check("race view", (v["name"], v["place"], v["round"], v["label"], v["state"], v["count"], v["when"], v["old"]),
              ("ABU DHABI GRAND PRIX", "ABU DHABI, UAE", "23", "RACE", "soon", "4D 5H", "SUN 6 DEC 13:00", False))
        a.on_key("F10", data); q = snap()
        check("F10: the next session wraps to the first practice", (q["label"], q["count"], q["when"], q["hint"]),
              ("PRACTICE 1", "2D 1H", "FRI 4 DEC 09:30", True))
        for _ in range(3):
            a.on_key("F10", data)
        check("on to qualifying", (snap()["label"], snap()["when"]), ("QUALIFYING", "SAT 5 DEC 14:00"))
        a.on_key("F10", data); check("and the race again", snap()["label"], "RACE")
        f.go(race - T0 - 61); check("a minute before the start", (snap()["state"], snap()["count"]), ("soon", "1M"))
        f.go(61); check("the race is on", (snap()["state"], snap()["count"]), ("now", ""))
        f.go(RACE_S); r3 = snap(); check("three hours later it is over", r3["state"], "over")
        f.go(3 * POLL_S); check("and the data is old", snap()["old"], True)
        a.on_key("F9", data); dv = snap()
        check("F9: drivers", (dv["view"], dv["rows"][0], len(dv["rows"]), dv["page"], dv["pages"], dv["season"], dv["round"]),
              (1, ("1", "ANTONELLI", "427"), 5, 1, 3, "2026", "22"))
        a.on_key("F10", data); a.on_key("F10", data); d3 = snap()
        check("F10: third page", (d3["page"], d3["rows"]), (3, [("11", "LINDBLAD", "0")]))
        a.on_key("F10", data); check("pages wrap", snap()["page"], 1)
        a.on_key("F10", data); a.on_key("F9", data); tv = snap()
        check("F9: constructors from the top", (tv["view"], tv["page"], tv["rows"][0]), (2, 1, ("1", "MERCEDES", "709")))
        a.on_key("F9", data); check("F9 wraps to the race", snap()["view"], 0)
        a.on_key("F11", data); a.on_key("F10", None); check("other keys and keys without data change nothing", snap()["view"], 0)
        b, f = _app()
        idle = parse([off, DRIVERS, TEAMS])
        ov = b.view(idle, T0, "", f.now(), f.mono())
        check("off season", (ov["off"], ov["season"]), (True, "2026"))
        b.on_key("F10", idle); b.on_key("F9", idle)
        check("off season still has the tables", b.view(idle, T0, "", f.now(), f.mono())["rows"][0], ("1", "ANTONELLI", "427"))
        c, f = _app(view=1)
        c.page = 2
        ev = c.view(parse([{}, {}, {}]), T0, "", f.now(), f.mono())
        check("empty answers", (ev["rows"], ev["page"], ev["pages"], ev["season"]), ([], 1, 1, ""))
        e, f = _app()
        day = e.view(dict(data, next=bare), T0, "", f.now(), f.mono())
        check("a date without a clock time counts days", (day["state"], day["count"], day["when"]), ("soon", "95D", "SUN 7 MAR"))
        long = dict(v, name="SOME EXTREMELY LONG GRAND PRIX NAME OF THE YEAR", place="A VERY LONG TOWN NAME, A LONG COUNTRY NAME",
                    label="SPRINT QUALI", count="123D 23H", round="123", when="WED 30 SEP 23:59 AND MORE TEXT")
        lt = dict(tv, rows=[("11", "A VERY LONG CONSTRUCTOR NAME INDEED", "1234.5")] * 5)
        for sn in [x[1] for x in previews()] + [w, w2, v, q, r3, dv, d3, tv, ov, ev, day, long, lt, dict(long, hint=True, old=True),
                                               dict(lt, hint=True, old=True), dict(ov, hint=True, old=True, season=""),
                                               dict(w2, hint=True), dict(v, state="now", count=""),
                                               dict(day, state="now", count="TODAY"),
                                               dict(dv, season="", round=""), dict(dv, round="")]:
            render(sn)
        print("f1 sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_steam():
    APP = "steam"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=%d"
    DEFAULT_GAMES = [[730, "CS2"], [570, "Dota 2"], [578080, "PUBG"], [1172470, "Apex Legends"],
                     [252490, "Rust"], [271590, "GTA V"]]
    MAX_GAMES, ROWS, KEEP = 18, 6, 40                             # games kept; rows per list page; polls kept per game
    POLL_S, RETRY_S, TICK_S, OLD_S = 300, 300, 5, 1800            # per game; after a failure; between requests; marked OLD
    SP_H = 28
    DRAWABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=()#&_"

    def clean_games(raw):
        """The `games` setting -> [(appid, NAME), ...]: bad entries are dropped, the defaults stand in for an empty list."""
        out, seen = [], set()
        for e in raw if isinstance(raw, list) else []:
            if not (isinstance(e, (list, tuple)) and e and isinstance(e[0], int) and not isinstance(e[0], bool)):
                continue
            appid = e[0]
            if not 0 < appid < 2 ** 31 or appid in seen:
                continue
            name = e[1] if len(e) > 1 and isinstance(e[1], str) else ""
            name = " ".join("".join(c for c in name.upper() if c in DRAWABLE).split())[:24]
            seen.add(appid)
            out.append((appid, name or "APP %d" % appid))
            if len(out) == MAX_GAMES:
                break
        return out or clean_games(DEFAULT_GAMES)

    def parse_players(j):
        """API answer -> player count. Raises when the answer is not a success with a sensible number."""
        r = j["response"]
        if r.get("result") != 1:
            raise ValueError("result %r" % (r.get("result"),))
        n = r["player_count"]
        if isinstance(n, bool) or not isinstance(n, (int, float, str)):
            raise ValueError("bad count")
        n = int(float(n))
        if n < 0:
            raise ValueError("negative count")
        return n

    def fetch(appid):
        return parse_players(http_json(URL % appid))

    def add_poll(entry, n, now):
        """A game's record after one more poll: the count, when, the first count, lowest, highest and the last polls."""
        if not entry:
            return dict(count=n, at=now, first=n, lo=n, hi=n, hist=[n])
        return dict(count=n, at=now, first=entry["first"], lo=min(entry["lo"], n), hi=max(entry["hi"], n),
                    hist=(entry["hist"] + [n])[-KEEP:])

    def pick(now, ats, tried, sel):
        """Which game to ask now: one that is due (never loaded or older than POLL_S) and did not just fail;
    the stalest first, the one on screen before others of the same age. None when nothing is due."""
        due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S]
        return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

    class Feed:
        """Background thread: one record per game, one request per tick, slower after errors."""
        def __init__(self, games):
            self.games = games
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.err, self.sel = {}, "", 0
            self.tried = [0.0] * len(games)
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
        def _run(self):
            fails = 0
            while True:
                self.wake.clear()
                now = time.time()
                with self.lock:
                    ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(self.games))]
                    t = pick(now, ats, self.tried, self.sel)
                if t is not None:
                    try:
                        n = fetch(self.games[t][0])
                        with self.lock:
                            self.data[t] = add_poll(self.data.get(t), n, time.time()); self.err = ""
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

    def full(n):
        """465427 -> 465,427"""
        return "{:,}".format(int(n))

    def compact(n):
        """465427 -> 465K, 1234567 -> 1.23M: three digits and a unit."""
        n = float(n)
        if n < 1000:
            return str(int(n))
        for div, unit in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
            v = n / div
            if v < 999.5 or unit == "T":
                return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + unit

    def chart_ys(vals, level):
        """Pixel rows (0 = top) for the counts, and for `level` (the first count) when there is one."""
        if len(vals) < 2:
            return [], None
        lo, hi = (min(vals + [level]), max(vals + [level])) if level is not None else (min(vals), max(vals))
        span = (hi - lo) or 1.0
        f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / float(span))))
        return [f(v) for v in vals], (f(level) if level is not None else None)

    class App:
        def __init__(self, persist=True):
            self.persist = persist
            d = {"sel": 0, "list": False, "games": DEFAULT_GAMES}
            self.s = load_settings(d) if persist else dict(d)
            self.games = clean_games(self.s["games"])
            self.s["sel"] %= len(self.games)
            self.feed = Feed(self.games)
            self.feed.sel = self.s["sel"]
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.games)
                self.feed.select(self.s["sel"])
            elif key == "F11":
                self.s["list"] = not self.s["list"]
            self.hint_until = time.monotonic() + 5
            if self.persist:
                save_settings(self.s)
        def view(self, data, err, now):
            sel, n = self.s["sel"], len(self.games)
            hint = time.monotonic() < self.hint_until
            if self.s["list"]:
                first = sel // ROWS * ROWS
                rows = [(self.games[i][1], compact(data[i]["count"]) if i in data else "--", i == sel)
                        for i in range(first, min(first + ROWS, n))]
                return dict(list=True, rows=rows, page=sel // ROWS + 1, pages=-(-n // ROWS), hint=hint)
            d = data.get(sel)
            base = dict(list=False, name=self.games[sel][1], pos="%d/%d" % (sel + 1, n), err=err, hint=hint)
            if not d:
                return dict(base, wait=True)
            ys, level = chart_ys(d["hist"], d["first"])
            chg = round((d["count"] - d["first"]) * 100.0 / d["first"], 2) if len(d["hist"]) > 1 and d["first"] > 0 else None
            return dict(base, wait=False, count=full(d["count"]), chg=chg, ys=ys, level=level, lo=compact(d["lo"]),
                        hi=compact(d["hi"]), old=now - d["at"] > OLD_S)
        def snapshot(self):
            data, err = self.feed.get()
            return self.view(data, err, time.time())

    ACCENT = SYS_CYAN
    HINT = "F9/F10 GAME  F11 LIST"

    def trend(chg, unknown):
        """Green for up, red for down, the given gray when the change is not known."""
        return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

    def pct(chg, unit="%"):
        """The change with its sign, -- when it is not known."""
        return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

    def short(s, width, size, weight=0.15):
        """The text cut to at most `width` pixels."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def waiting(cv, err, source, hint):
        """Until the first count arrives: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            lines = wrap_text(words, 19)[:2]
            y = 24 if len(lines) < 2 else 18
            csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
            for i, ln in enumerate(lines):
                csmooth(cv, short(ln, R - L + 1, 7), y + 18 + i * 11, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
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
        w = smooth_width(t, 8, 0.17) + 10
        cv.rrect(L, 37, w, 12, 6, trend(chg, GRAY5))
        draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
        size = fit_size(tag, R - L - w - 4, (8, 7), 0.14)
        rsmooth(cv, tag, R, 47 - size, size, tag_color, 0.14)

    def draw_chart(cv, ys, level, col):
        """The polls so far as a smooth line with a dot at its end; a dotted line marks the row `level` (the first poll)."""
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
        if s["list"]:                                              # six games, each on its own rounded card
            for i, (name, count, sel) in enumerate(s["rows"]):
                y, weight = 2 + i * 12, 0.17 if sel else 0.15
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
                wc = smooth_width(count, 8, 0.16)
                size = fit_size(name, R - L - 12 - wc, (8, 7), weight)
                draw_smooth(cv, short(name, R - L - 12 - wc, size, weight), L + 3, y + 10 - size, size,
                            LABEL if sel else LABEL2, weight)
                rsmooth(cv, count, R - 3, y + 2, 8, ACCENT if count != "--" else GRAY2, 0.16)
            if s["hint"]:
                footer(cv, "F9/F10 MOVE  F11 ONE")
            elif s["pages"] > 1:
                page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
            else:
                footer(cv, "STEAM PLAYERS IN GAME", GRAY2)
            return cv
        room = R - L - smooth_width(s["pos"], 8, 0.14) - 5
        size = fit_size(s["name"], room, (8, 7), 0.17)
        draw_smooth(cv, short(s["name"], room, size, 0.17), L, 10 - size, size, ACCENT, 0.17)
        rsmooth(cv, s["pos"], R, 2, 8, LABEL2, 0.14)
        if s["wait"]:
            waiting(cv, s["err"], "STEAM PLAYERS IN GAME", HINT)
            return cv
        big_number(cv, s["count"])
        change_pill(cv, s["chg"], "OLD" if s["old"] else "SINCE START" if s["chg"] is not None else "PLAYERS NOW",
                    SYS_ORANGE if s["old"] else LABEL2)
        if len(s["ys"]) >= 2:                                      # the dotted line is the count when the page started
            draw_chart(cv, s["ys"], s["level"], trend(s["chg"], GRAY1))
        else:
            csmooth(cv, "TREND AFTER THE NEXT POLL", 59, 7, GRAY2)
        if s["hint"]:
            footer(cv, HINT)
        else:
            draw_smooth(cv, "LOW " + s["lo"], L, 77, 7, GRAY1)
            rsmooth(cv, "HIGH " + s["hi"], R, 77, 7, GRAY1)
        return cv

    # the shape of a real answer, used by the previews and the checks
    def _sample(n):
        return {"response": {"player_count": n, "result": 1}}

    def _app(**kw):
        a = App(persist=False)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def _canned():
        data = {}
        cs = [1213400 + 2300 * i + 5200 * ((i * 5) % 7 - 3) for i in range(30)] + [1287654]
        dota = [489257 - 900 * i + 1800 * ((i * 3) % 5 - 2) for i in range(24)] + [465427]
        for i, counts in enumerate((cs, dota, [612345], [98765, 101234], [87410, 86950, 88120], [9432, 9500])):
            e = None
            for k, n in enumerate(counts):
                e = add_poll(e, parse_players(_sample(n)), 1000.0 - POLL_S * (len(counts) - 1 - k))
            data[i] = e
        return data

    def previews():
        data = _canned()
        return [("1_game.png", _app().view(data, "", 1000.0)),
                ("2_falling.png", _app(sel=1).view(data, "", 1000.0)),
                ("3_list.png", _app(sel=2, list=True).view(data, "", 1000.0))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("answer", parse_players({"response": {"player_count": 465427, "result": 1}}), 465427)
        check("count as text", parse_players({"response": {"player_count": "1200", "result": 1}}), 1200)
        for name, bad in (("unknown app", {"response": {"result": 42}}), ("empty", {}), ("no count", {"response": {"result": 1}}),
                          ("negative", _sample(-5)), ("not a number", _sample("many")), ("null", _sample(None)),
                          ("a list", [1]), ("true", _sample(True))):
            try:
                parse_players(bad); check(name + " raises", False, True)
            except (KeyError, ValueError, TypeError, AttributeError):
                pass
        check("thousands", [full(0), full(999), full(465427), full(1287654)], ["0", "999", "465,427", "1,287,654"])
        check("compact", [compact(v) for v in (0, 999, 1000, 9432, 98765, 465427, 999499, 999600, 1234567, 252477519,
                                               1489038863)],
              ["0", "999", "1.00K", "9.43K", "98.8K", "465K", "999K", "1.00M", "1.23M", "252M", "1.49B"])
        check("games setting", clean_games([[730, "Counter-Strike 2"], [730, "again"], ["570", "Dota"], [0, "zero"], 5, None,
                                            [10], [20, 7], [30, "\u65e5\u672c"], [40, "  a  b\u00e9 "], [True, "x"], [-3, "neg"]]),
              [(730, "COUNTER-STRIKE 2"), (10, "APP 10"), (20, "APP 20"), (30, "APP 30"), (40, "A B")])
        check("bad setting falls back to the defaults", (clean_games("x")[0], len(clean_games([])), len(clean_games(None))),
              ((730, "CS2"), 6, 6))
        check("at most 18 games", len(clean_games([[i, "G"] for i in range(1, 60)])), MAX_GAMES)
        e = add_poll(None, 100, 1.0)
        check("first poll", e, dict(count=100, at=1.0, first=100, lo=100, hi=100, hist=[100]))
        e = add_poll(add_poll(e, 140, 2.0), 90, 3.0)
        check("session high and low", (e["count"], e["first"], e["lo"], e["hi"], e["hist"], e["at"]),
              (90, 100, 90, 140, [100, 140, 90], 3.0))
        for i in range(60):
            e = add_poll(e, 95, 4.0 + i)
        check("only the last polls are kept", (len(e["hist"]), e["hi"], e["first"]), (KEEP, 140, 100))
        check("on-screen game first", pick(1e6, [0.0] * 6, [0.0] * 6, 4), 4)
        ats = [1e6 - 10] * 6; ats[1] = 1e6 - 400; ats[5] = 1e6 - 700
        check("then the stalest due one", pick(1e6, ats, [0.0] * 6, 0), 5)
        tried = [0.0] * 6; tried[5] = 1e6 - 60
        check("one that just failed waits", pick(1e6, ats, tried, 0), 1)
        check("nothing due within five minutes", pick(1e6, [1e6 - 299] * 6, [0.0] * 6, 0), None)
        check("chart rows", chart_ys([100, 200], 100), ([27, 0], 27))
        check("flat chart", chart_ys([5, 5, 5], 5), ([27, 27, 27], 27))
        data = _canned()
        a = _app()
        v = a.view(data, "", 1000.0)
        check("card", (v["name"], v["pos"], v["count"], v["chg"], v["lo"], v["hi"], v["old"], v["wait"], len(v["ys"])),
              ("CS2", "1/6", "1,287,654", 7.5, "1.20M", "1.29M", False, False, 31))
        one = _app(sel=2).view(data, "", 1000.0)
        check("one poll: no change, no chart yet", (one["chg"], one["ys"], one["lo"], one["hi"]), (None, [], "612K", "612K"))
        a.on_key("F10")
        check("F10 goes back and wraps", (a.s["sel"], a.feed.sel), (5, 5))
        a.on_key("F9"); a.on_key("F9")
        check("F9 next", a.s["sel"], 1)
        check("falling game", a.view(data, "", 1000.0)["chg"], -4.17)
        a.on_key("F11")
        b = a.view(data, "", 1000.0)
        check("F11 list", (b["list"], len(b["rows"]), b["rows"][0], b["rows"][1], b["page"], b["pages"]),
              (True, 6, ("CS2", "1.29M", False), ("DOTA 2", "465K", True), 1, 1))
        a.on_key("F7")
        check("other keys change nothing", (a.s["sel"], a.s["list"]), (1, True))
        part = _app(list=True).view({1: data[1]}, "URLError", 1000.0)
        check("rows without data", [r[1] for r in part["rows"]], ["--", "465K", "--", "--", "--", "--"])
        w = _app(sel=3).view({1: data[1]}, "HTTPError", 1000.0)
        check("card waits for its own count", (w["wait"], w["err"]), (True, "HTTPError"))
        check("old count is flagged", _app().view(data, "", 1000.0 + OLD_S + 1)["old"], True)
        many = _app()
        many.games = clean_games([[i, "GAME NUMBER %d WITH A LONG NAME" % i] for i in range(1, 15)])
        many.s["sel"] = 13; many.s["list"] = True
        m = many.view({}, "", 0.0)
        check("second and third list pages", (m["page"], m["pages"], len(m["rows"]), m["rows"][1][2]), (3, 3, 2, True))
        many.s["list"] = False
        for _, sn in previews() + [("", v), ("", one), ("", b), ("", part), ("", w), ("", dict(w, err="")), ("", m),
                                   ("", many.view({13: data[0]}, "", 9e9)), ("", dict(v, hint=True, old=True)),
                                   ("", dict(b, hint=True)), ("", dict(m, hint=True))]:
            render(sn)
        print("steam sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_github():
    APP = "github"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    API = "https://api.github.com/repos/%s"
    DEFAULT = ["python/cpython", "microsoft/vscode", "torvalds/linux"]
    MAX_REPOS = 8                                  # 8 repositories every 30 minutes = 16 of the 60 requests an hour
    POLL_S, RETRY_S, TICK_S = 1800, 300, 20        # age at which a repository is read again; after an error; thread tick
    LIMIT_S, GONE_S = 900, 6 * 3600                # pause after "rate limited" without a reset time; after "not found"

    def valid_repos(v):
        """The usable "owner/name" entries of a setting, without repeats; the default list when none is usable."""
        out = []
        for r in v if isinstance(v, list) else []:
            p = r.strip().strip("/").split("/") if isinstance(r, str) else []
            if len(p) == 2 and all(x and all(c.isascii() and (c.isalnum() or c in "-_.") for c in x) for x in p):
                if "/".join(p) not in out:
                    out.append("/".join(p))
        return out[:MAX_REPOS] or list(DEFAULT)

    def iso_time(s):
        """'2026-12-01T10:00:00Z' -> seconds since 1970, None when it is not such a text."""
        try:
            d = datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
        return d.replace(tzinfo=datetime.timezone.utc).timestamp()

    def _count(v):
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e12 else None

    def parse(j):
        """The repository answer -> dict(stars, forks, issues, watch, pushed); numbers that are missing are None.
    An answer without a star count is not a repository: ValueError."""
        if not isinstance(j, dict) or _count(j.get("stargazers_count")) is None:
            raise ValueError("not a repository")
        return dict(stars=_count(j.get("stargazers_count")), forks=_count(j.get("forks_count")),
                    issues=_count(j.get("open_issues_count")), watch=_count(j.get("subscribers_count")),
                    pushed=iso_time(j.get("pushed_at")))

    def compact(n):
        """12345 -> 12.3K, 1234567 -> 1.2M; small numbers as they are, -- for unknown."""
        if n is None: return "--"
        if n < 1000: return str(n)
        if n < 999950: return "%.1fK" % (n / 1e3)
        if n < 99950000: return "%.1fM" % (n / 1e6)
        return "%dM" % round(n / 1e6)

    def ago(secs):
        secs = max(0, int(secs))
        if secs < 3600: return "%dM" % (secs // 60)
        if secs < 2 * 86400: return "%dH" % (secs // 3600)
        if secs < 730 * 86400: return "%dD" % (secs // 86400)
        return "%dY" % (secs // (365 * 86400))

    def limit_wait(e, now):
        """Seconds to stay quiet after a 403/429: what GitHub asks for, between one minute and one hour."""
        try:
            h = e.headers or {}
            wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
        except (TypeError, ValueError, AttributeError):
            wait = 0
        return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

    class Feed:
        """One entry per repository, read one at a time and never more often than POLL_S each."""
        def __init__(self, repos, fetch=None):
            self.repos, self.fetch = repos, fetch or (lambda name: http_json(API % name))
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.tried, self.gone = {}, {}, {}
            self.err, self.limited_until, self.sel = "", 0.0, 0
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
            self.wake.set()
        def target(self, now):
            """The repository to read now: the one on screen if it has nothing yet, else the stalest one that is due."""
            def due(name):
                if now - self.tried.get(name, -1e9) < RETRY_S or now - self.gone.get(name, -1e9) < GONE_S:
                    return False
                return name not in self.data or now - self.data[name]["at"] >= POLL_S
            if now < self.limited_until:
                return None
            names = [n for n in self.repos if due(n)]
            if not names:
                return None
            shown = self.repos[self.sel % len(self.repos)]
            if shown in names and shown not in self.data:
                return shown
            return min(names, key=lambda n: self.data[n]["at"] if n in self.data else 0.0)
        def step(self, now):
            """At most one request. Returns the repository asked for, or None."""
            with self.lock:
                name = self.target(now)
            if name is None:
                return None
            try:
                d = dict(parse(self.fetch(name)), at=now)
                with self.lock:
                    self.data[name] = d; self.err = ""
                    self.gone.pop(name, None)
            except urllib.error.HTTPError as e:
                with self.lock:
                    if e.code in (403, 429):
                        self.limited_until, self.err = now + limit_wait(e, now), "RATE"
                    elif e.code == 404:
                        self.gone[name] = now
                    else:
                        self.tried[name], self.err = now, "HTTP %d" % e.code
            except Exception as e:
                with self.lock:
                    self.tried[name], self.err = now, type(e).__name__
            return name
        def _run(self):
            while True:
                self.wake.clear()
                self.step(time.time())
                self.wake.wait(TICK_S)
        def get(self):
            with self.lock:
                return dict(data=dict(self.data), err=self.err, limited_until=self.limited_until, gone=set(self.gone))

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"repos": list(DEFAULT), "sel": 0, "base": {}}
            self.s = load_settings(d) if persist else d
            self.set_repos(self.s["repos"])
            self.feed = Feed(self.repos, fetch)
            self.feed.sel = self.s["sel"]
            self.hint_until = mono() + 8
        def set_repos(self, v):
            self.repos = valid_repos(v)
            self.s["sel"] = self.s["sel"] % len(self.repos) if 0 <= self.s["sel"] < 10 ** 6 else 0
            self.s["base"] = {k: n for k, n in self.s["base"].items() if k in self.repos and _count(n) is not None}
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.repos)
                self.feed.select(self.s["sel"])
                if self.persist:
                    save_settings(self.s)
            self.hint_until = self.mono() + 5
        def view(self, st, now, mono=0.0):
            """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
            name = self.repos[self.s["sel"]]
            d = st["data"].get(name)
            left = st["limited_until"] - now
            base = dict(name=name.upper(), pos=self.s["sel"] + 1, n=len(self.repos), hint=mono < self.hint_until,
                        limited=int(-(-left // 60)) if left > 0 else 0)
            if not d:
                return dict(base, wait=True, err=st["err"], gone=name in st["gone"])
            if name not in self.s["base"]:             # the first sight of this repository: gains count from here
                self.s["base"][name] = d["stars"]
                if self.persist:
                    save_settings(self.s)
            return dict(base, wait=False, stars=compact(d["stars"]), gain=d["stars"] - self.s["base"][name],
                        forks=compact(d["forks"]), issues=compact(d["issues"]), watch=compact(d["watch"]),
                        pushed="" if d["pushed"] is None else "PUSHED %s AGO" % ago(now - d["pushed"]),
                        old=now - d["at"] > 3 * POLL_S)
        def snapshot(self):
            return self.view(self.feed.get(), self.now(), self.mono())

    ACCENT = SYS_PURPLE
    HINT = "F9 NEXT  F10 BACK"

    def clip(s, width, size, weight=0.15):
        """The text cut at the right until it fits the width."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
        """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
        size = fit_size(s, width, sizes, weight)
        draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

    def err_words(err):
        """'URLError' -> 'URL ERROR'."""
        return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                       for i, c in enumerate(err)).upper()

    def message(cv, title, color, lines):
        """A state without data: a word in the middle and up to two small lines under it."""
        size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
        csmooth(cv, title, 29, size, color, 0.17)
        for i, (text, col) in enumerate(lines):
            csmooth(cv, clip(text, R - L + 1, 7), 48 + i * 11, 7, col)

    def render(s):
        cv = Canvas()
        header(cv, "GITHUB", ACCENT, "%d/%d" % (s["pos"], s["n"]))
        if s["wait"]:
            fitted(cv, s["name"], L, 14, R - L + 1, (9, 8, 7), LABEL2)
            if s["limited"]:
                message(cv, "RATE LIMITED", SYS_ORANGE, [("60 REQUESTS AN HOUR", LABEL2),
                                                         ("NEXT TRY IN %dM" % s["limited"], GRAY2)])
            elif s["gone"]:
                message(cv, "NOT FOUND", SYS_ORANGE, [("CHECK THE REPOS SETTING", LABEL2)])
            elif s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("API.GITHUB.COM", GRAY2)])
            if s["hint"]:
                footer(cv, HINT)
            return cv
        if s["old"]:
            cv.rect(R - 40, 0, 41, 12, BLACK)
            rsmooth(cv, "LIMITED" if s["limited"] else "OLD", R, 2, 8, SYS_ORANGE, 0.14)
        fitted(cv, s["name"], L, 14, R - L + 1, (10, 9, 8, 7), LABEL, 0.16)
        gain = ("%+d" % s["gain"]) if abs(s["gain"]) < 10000 else ("+" if s["gain"] > 0 else "-") + compact(abs(s["gain"]))
        side = max(smooth_width("STARS", 7), smooth_width(gain, 9, 0.16)) + 8
        size = fit_size(s["stars"], R - L + 1 - side, range(19, 11, -1), 0.17)
        draw_smooth(cv, s["stars"], L, 29 + 19 - size, size, LABEL, 0.17)
        rsmooth(cv, "STARS", R, 29, 7, ACCENT)
        if s["gain"]:
            rsmooth(cv, gain, R, 39, 9, SYS_GREEN if s["gain"] > 0 else SYS_RED, 0.16)
        else:
            rsmooth(cv, "+0", R, 39, 9, GRAY2, 0.16)
        for i, (cap, val) in enumerate((("FORKS", s["forks"]), ("ISSUES", s["issues"]), ("WATCH", s["watch"]))):
            x = L + i * 40
            draw_smooth(cv, cap, x, 53, 7, GRAY1)
            fitted(cv, val, x, 63, 37, (9, 8, 7), LABEL, 0.16)
        footer(cv, HINT if s["hint"] else s["pushed"] or "API.GITHUB.COM", GRAY1 if s["hint"] else LABEL2)
        return cv

    # the documented shape of an answer (trimmed); api.github.com fields that the page does not read are left out
    def _repo(stars, forks=0, issues=0, watch=0, pushed="2026-12-02T05:00:00Z", **more):
        return dict({"id": 1, "full_name": "x/y", "stargazers_count": stars, "forks_count": forks,
                     "open_issues_count": issues, "subscribers_count": watch, "pushed_at": pushed}, **more)

    T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
    SAMPLE = {"python/cpython": _repo(72345, 34122, 9012, 1571, "2026-12-02T07:48:10Z"),
              "microsoft/vscode": _repo(189402, 40117, 12893, 3402, "2026-12-02T04:40:00Z"),
              "torvalds/linux": _repo(231870, 63204, 3, 8410, "2026-12-01T22:10:00Z")}

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(answers=None, **kw):
        """An app whose requests are answered from `answers` (name -> JSON, or an exception to raise)."""
        f = FakeTime()
        asked = []
        def fetch(name):
            asked.append(name)
            v = (SAMPLE if answers is None else answers).get(name)
            if isinstance(v, Exception):
                raise v
            return v
        a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
        a.s.update(kw)
        a.set_repos(a.s["repos"])
        a.feed.repos, a.feed.sel = a.repos, a.s["sel"]
        a.hint_until = 0
        return a, f, asked

    def _http(code, headers=None):
        return urllib.error.HTTPError("https://api.github.com/", code, "x", headers or {}, None)

    def previews():
        a, f, _ = _app(base={"python/cpython": 72307})
        for _ in range(3):
            a.feed.step(f.now())
        one = a.snapshot()
        b, f, _ = _app(sel=2, base={"torvalds/linux": 219450})
        b.feed.step(f.now())
        f.go(4 * POLL_S)
        two = b.snapshot()
        c, f, _ = _app({"microsoft/vscode": _http(403)}, sel=1)
        c.feed.step(f.now())
        three = c.snapshot()
        return [("1_repo.png", one), ("2_old.png", two), ("3_rate_limited.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("repos setting", valid_repos(["a/b", " a/b ", "bad", "x/y/z", 5, "A-1/b_c.d", "sp ace/x", "/x", ""]),
              ["a/b", "A-1/b_c.d"])
        check("no usable entry: the default list", (valid_repos([]), valid_repos("a/b"), len(valid_repos(["a/b%d" % i for i in
              range(20)]))), (DEFAULT, DEFAULT, MAX_REPOS))
        d = parse(SAMPLE["python/cpython"])
        check("parse", (d["stars"], d["forks"], d["issues"], d["watch"], d["pushed"]), (72345, 34122, 9012, 1571, T0 - 710))
        d = parse({"stargazers_count": 5, "forks_count": "many", "open_issues_count": None, "pushed_at": "yesterday"})
        check("missing and odd fields", (d["stars"], d["forks"], d["issues"], d["watch"], d["pushed"]), (5, None, None, None, None))
        for bad in ({}, [], None, {"message": "Not Found"}, {"stargazers_count": "9"}, {"stargazers_count": -1},
                    {"stargazers_count": True}):
            try:
                parse(bad); check("not a repository raises", bad, "ValueError")
            except ValueError:
                pass
        check("compact", [compact(n) for n in (None, 0, 999, 1000, 12345, 999949, 999950, 1234567, 123456789)],
              ["--", "0", "999", "1.0K", "12.3K", "999.9K", "1.0M", "1.2M", "123M"])
        check("ago", [ago(x) for x in (-5, 59, 3599, 3600, 3 * 3600, 47 * 3600, 48 * 3600, 400 * 86400, 800 * 86400)],
              ["0M", "0M", "59M", "1H", "3H", "47H", "2D", "400D", "2Y"])
        check("iso time", (iso_time("1970-01-01T00:01:00Z"), iso_time(None), iso_time("2026-13-40T00:00:00Z")), (60.0, None, None))
        # the feed: one request per step, the repository on screen first, then nothing for 30 minutes
        a, f, asked = _app(sel=1)
        w = a.snapshot()
        check("nothing yet", (w["wait"], w["err"], w["limited"], w["name"], w["pos"], w["n"]),
              (True, "", 0, "MICROSOFT/VSCODE", 2, 3))
        for _ in range(5):
            a.feed.step(f.now()); f.go(TICK_S)
        check("on-screen first, each one once", asked, ["microsoft/vscode", "python/cpython", "torvalds/linux"])
        f.go(POLL_S - 6 * TICK_S); a.feed.step(f.now())
        check("not before 30 minutes", len(asked), 3)
        f.go(2 * TICK_S); a.feed.step(f.now())
        check("then the stalest", asked[3:], ["microsoft/vscode"])
        for _ in range(170):                                   # nearly an hour of ticks
            a.feed.step(f.now()); f.go(TICK_S)
        check("far below 60 requests an hour", len(asked) <= 4 + 2 * 3, True)
        v = a.snapshot()
        check("card", (v["wait"], v["stars"], v["gain"], v["forks"], v["issues"], v["watch"], v["old"]),
              (False, "189.4K", 0, "40.1K", "12.9K", "3.4K", False))
        check("pushed", v["pushed"][:7], "PUSHED ")
        # star gain since the first sight
        b, f, asked = _app(repos=["python/cpython"])
        b.feed.step(f.now()); v0 = b.snapshot()
        b.feed.fetch = lambda name: _repo(72345 + 61, 1, 1, 1, "2026-12-02T08:20:00Z")
        f.go(POLL_S); b.feed.step(f.now()); v1 = b.snapshot()
        check("gain", (v0["gain"], v1["gain"], v1["stars"], v1["pushed"], b.s["base"]),
              (0, 61, "72.4K", "PUSHED 10M AGO", {"python/cpython": 72345}))
        b, f, asked = _app()
        b.on_key("F9"); check("next", (b.s["sel"], b.feed.sel, b.snapshot()["wait"], b.snapshot()["hint"]), (1, 1, True, True))
        b.on_key("F10"); b.on_key("F10"); check("previous wraps", (b.s["sel"], b.snapshot()["name"]), (2, "TORVALDS/LINUX"))
        b.on_key("F11"); check("other keys change nothing", b.s["sel"], 2)
        f.go(6); check("the hint goes away", b.snapshot()["hint"], False)
        # rate limit: 403/429 stops every request until the time GitHub names
        c, f, asked = _app(dict(SAMPLE, **{"python/cpython": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))})}))
        c.feed.step(f.now()); w = c.snapshot()
        check("rate limited", (w["wait"], w["err"], w["limited"], asked), (True, "RATE", 20, ["python/cpython"]))
        f.go(600); c.feed.step(f.now()); c.on_key("F9"); c.feed.step(f.now())
        check("no request while limited", (len(asked), c.snapshot()["limited"]), (1, 10))
        f.go(601); c.feed.step(f.now())
        check("asks again afterwards", (asked[1:], c.snapshot()["limited"], c.snapshot()["wait"]), (["microsoft/vscode"], 0, False))
        check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(429, {"Retry-After": "120"}), T0),
                        limit_wait(_http(403, {"X-RateLimit-Reset": "junk"}), T0), limit_wait(_http(403), T0),
                        limit_wait(_http(403, {"X-RateLimit-Reset": str(T0 + 99999)}), T0)), (60.0, 120.0, 900.0, 900.0, 3600.0))
        # limited later on: the numbers stay, marked when they get old
        c, f, asked = _app()
        c.feed.step(f.now()); c.feed.fetch = lambda name: (_ for _ in ()).throw(_http(429))
        f.go(POLL_S); c.feed.step(f.now()); v = c.snapshot()
        check("old numbers stay while limited", (v["wait"], v["stars"], v["old"], v["limited"]), (False, "72.3K", False, 15))
        f.go(3 * POLL_S); check("and are marked old", c.snapshot()["old"], True)
        # other failures
        e, f, asked = _app({"python/cpython": _http(404), "microsoft/vscode": OSError("down"), "torvalds/linux": {"x": 1}})
        e.feed.step(f.now()); w = e.snapshot()
        check("not found", (w["wait"], w["gone"], w["err"]), (True, True, ""))
        e.on_key("F9"); e.feed.step(f.now()); w2 = e.snapshot()
        check("offline", (w2["wait"], w2["gone"], w2["err"]), (True, False, "OSError"))
        e.on_key("F9"); e.feed.step(f.now()); w3 = e.snapshot()
        check("bad answer", (w3["wait"], w3["err"]), (True, "ValueError"))
        f.go(RETRY_S - 1); n = len(asked); e.feed.step(f.now())
        check("a failed one rests five minutes", len(asked), n)
        g, f, asked = _app({"python/cpython": _http(500)})
        g.feed.step(f.now()); check("server error", g.snapshot()["err"], "HTTP 500")
        long, f, _ = _app({"some-very-long-owner/a-very-long-repository-name": _repo(1234567890, 123456, 0, None, None)},
                          repos=["some-very-long-owner/a-very-long-repository-name"], sel=7)
        long.feed.step(f.now()); lv = long.snapshot()
        check("one long repository", (lv["pos"], lv["n"], lv["stars"], lv["watch"], lv["pushed"]), (1, 1, "1235M", "--", ""))
        for sn in [x[1] for x in previews()] + [v, v0, v1, w, w2, w3, lv, dict(lv, hint=True), dict(v1, hint=True, old=True),
                                               dict(v1, gain=-123456), dict(v1, gain=7654321), dict(w, hint=True),
                                               dict(v, old=True), g.snapshot(), dict(lv, wait=True, err="", gone=False)]:
            render(sn)
        print("github sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_cistatus():
    APP = "cistatus"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    API = "https://api.github.com/repos/%s/actions/runs?per_page=1"
    DEFAULT = ["python/cpython", "microsoft/vscode", "rust-lang/rust"]
    MAX_REPOS = 5                                  # 5 repositories every 10 minutes = 30 of the 60 requests an hour
    POLL_S, RETRY_S, TICK_S = 600, 300, 20         # age at which a repository is read again; after an error; thread tick
    LIMIT_S, GONE_S, ALERT_S = 900, 6 * 3600, 60
    FAILED = ("failure", "timed_out", "startup_failure")
    WORDS = {"pass": "PASSING", "fail": "FAILING", "run": "RUNNING", "none": "NO RUNS"}
    SHORT = {"pass": "PASS", "fail": "FAIL", "run": "RUN", "none": "NONE"}

    def valid_repos(v):
        """The usable "owner/name" entries of a setting, without repeats; the default list when none is usable."""
        out = []
        for r in v if isinstance(v, list) else []:
            p = r.strip().strip("/").split("/") if isinstance(r, str) else []
            if len(p) == 2 and all(x and all(c.isascii() and (c.isalnum() or c in "-_.") for c in x) for x in p):
                if "/".join(p) not in out:
                    out.append("/".join(p))
        return out[:MAX_REPOS] or list(DEFAULT)

    def clean(s):
        """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
        s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
        s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                    if not unicodedata.combining(ch)).upper()
        return " ".join(s.split())

    def iso_time(s):
        """'2026-12-01T10:00:00Z' -> seconds since 1970, None when it is not such a text."""
        try:
            d = datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
        return d.replace(tzinfo=datetime.timezone.utc).timestamp()

    def parse(j):
        """The answer of /actions/runs?per_page=1 -> dict(state, word, wf, branch, num, at, event).
    state: pass, fail, run (queued or in progress), other (cancelled, skipped, ...: `word` says which) or none."""
        runs = j.get("workflow_runs") if isinstance(j, dict) else None
        if not isinstance(runs, list):
            raise ValueError("not a list of runs")
        r = runs[0] if runs and isinstance(runs[0], dict) else None
        if r is None:
            return dict(state="none", word=WORDS["none"], wf="", branch="", num=None, at=None, event="")
        status, concl = r.get("status"), r.get("conclusion")
        if status == "completed" or (status is None and concl):
            state = "pass" if concl == "success" else "fail" if concl in FAILED else "other"
        else:
            state = "run"
        num = r.get("run_number")
        return dict(state=state, word=WORDS.get(state) or clean(str(concl or "unknown").replace("_", " ")) or "UNKNOWN",
                    wf=clean(r.get("name")), branch=clean(r.get("head_branch")), at=iso_time(r.get("updated_at")),
                    num=num if isinstance(num, int) and not isinstance(num, bool) and num >= 0 else None,
                    event=clean(str(r.get("event") or "").replace("_", " ")))

    def ago(secs):
        secs = max(0, int(secs))
        if secs < 3600: return "%dM" % (secs // 60)
        if secs < 2 * 86400: return "%dH" % (secs // 3600)
        return "%dD" % (secs // 86400)

    def limit_wait(e, now):
        """Seconds to stay quiet after a 403/429: what GitHub asks for, between one minute and one hour."""
        try:
            h = e.headers or {}
            wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
        except (TypeError, ValueError, AttributeError):
            wait = 0
        return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

    class Feed:
        """One entry per repository, read one at a time and never more often than POLL_S each. It also remembers
    how each repository's last finished run ended, to notice the step from passing to failing."""
        def __init__(self, repos, fetch=None):
            self.repos, self.fetch = repos, fetch or (lambda name: http_json(API % name))
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.tried, self.gone, self.done = {}, {}, {}, {}
            self.err, self.limited_until, self.sel = "", 0.0, 0
            self.broke, self.serial = "", 0            # the repository that went from passing to failing, and a count
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
            self.wake.set()
        def target(self, now):
            """The repository to read now: the one on screen if it has nothing yet, else the stalest one that is due."""
            def due(name):
                if now - self.tried.get(name, -1e9) < RETRY_S or now - self.gone.get(name, -1e9) < GONE_S:
                    return False
                return name not in self.data or now - self.data[name]["got"] >= POLL_S
            if now < self.limited_until:
                return None
            names = [n for n in self.repos if due(n)]
            if not names:
                return None
            shown = self.repos[self.sel % len(self.repos)]
            if shown in names and shown not in self.data:
                return shown
            return min(names, key=lambda n: self.data[n]["got"] if n in self.data else 0.0)
        def step(self, now):
            """At most one request. Returns the repository asked for, or None."""
            with self.lock:
                name = self.target(now)
            if name is None:
                return None
            try:
                d = dict(parse(self.fetch(name)), got=now)
                with self.lock:
                    self.data[name] = d; self.err = ""
                    self.gone.pop(name, None)
                    if d["state"] in ("pass", "fail"):     # a run in progress or a cancelled one says nothing new
                        if self.done.get(name) == "pass" and d["state"] == "fail":
                            self.broke = name; self.serial += 1
                        self.done[name] = d["state"]
            except urllib.error.HTTPError as e:
                with self.lock:
                    if e.code in (403, 429):
                        self.limited_until, self.err = now + limit_wait(e, now), "RATE"
                    elif e.code == 404:
                        self.gone[name] = now
                    else:
                        self.tried[name], self.err = now, "HTTP %d" % e.code
            except Exception as e:
                with self.lock:
                    self.tried[name], self.err = now, type(e).__name__
            return name
        def _run(self):
            while True:
                self.wake.clear()
                self.step(time.time())
                self.wake.wait(TICK_S)
        def get(self):
            with self.lock:
                return dict(data=dict(self.data), err=self.err, limited_until=self.limited_until, gone=set(self.gone),
                            broke=self.broke, serial=self.serial)

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
            self.persist, self.now, self.mono = persist, now, mono
            d = {"repos": list(DEFAULT), "sel": 0, "board": False}
            self.s = load_settings(d) if persist else d
            self.set_repos(self.s["repos"])
            self.feed = Feed(self.repos, fetch)
            self.feed.sel = self.s["sel"]
            self.serial, self.alert_until, self.alert_repo = 0, 0.0, ""
            self.hint_until = mono() + 8
        def set_repos(self, v):
            self.repos = valid_repos(v)
            self.s["sel"] = self.s["sel"] % len(self.repos) if 0 <= self.s["sel"] < 10 ** 6 else 0
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.repos)
                self.feed.select(self.s["sel"])
            elif key == "F11":
                self.s["board"] = not self.s["board"]
            self.alert_until = 0.0                     # any key answers the alert
            self.hint_until = self.mono() + 5
            if self.persist and key in KEYS.values():
                save_settings(self.s)
        def view(self, st, now, mono=0.0):
            """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
            if st["serial"] != self.serial:            # a repository broke: show it, in red, for a minute
                self.serial = st["serial"]
                if st["broke"] in self.repos:
                    self.alert_until, self.alert_repo = mono + ALERT_S, st["broke"]
                    self.s["sel"] = self.repos.index(st["broke"])
                    self.feed.select(self.s["sel"])
            name = self.repos[self.s["sel"]]
            d = st["data"].get(name)
            left = st["limited_until"] - now
            hint = mono < self.hint_until
            alert = (mono < self.alert_until and name == self.alert_repo and bool(d) and d["state"] == "fail")
            if self.s["board"] and not alert:
                rows = [(r.split("/")[1].upper(), st["data"][r]["state"] if r in st["data"] else "",
                         SHORT.get(st["data"][r]["state"], st["data"][r]["word"][:6]) if r in st["data"] else "--",
                         r == name) for r in self.repos]
                return dict(board=True, rows=rows, hint=hint, alert=False)
            base = dict(board=False, name=name.upper(), pos=self.s["sel"] + 1, n=len(self.repos), hint=hint, alert=alert,
                        limited=int(-(-left // 60)) if left > 0 else 0)
            if not d:
                return dict(base, wait=True, err=st["err"], gone=name in st["gone"])
            return dict(base, wait=False, state=d["state"], word=d["word"], wf=d["wf"], branch=d["branch"],
                        num="" if d["num"] is None else "#%d" % d["num"], event=d["event"],
                        when="" if d["at"] is None else "%s AGO" % ago(now - d["at"]), old=now - d["got"] > 3 * POLL_S)
        def snapshot(self):
            return self.view(self.feed.get(), self.now(), self.mono())

    def attention(s):
        """Inside the carousel: come to the front for a minute when a repository that passed now fails."""
        return bool(s.get("alert"))

    ACCENT = SYS_TEAL
    COLOURS = {"pass": SYS_GREEN, "fail": SYS_RED, "run": SYS_YELLOW, "none": GRAY1, "other": GRAY1, "": GRAY3}

    def clip(s, width, size, weight=0.15):
        """The text cut at the right until it fits the width."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
        """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
        size = fit_size(s, width, sizes, weight)
        draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

    def err_words(err):
        """'URLError' -> 'URL ERROR'."""
        return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                       for i, c in enumerate(err)).upper()

    def message(cv, title, color, lines):
        """A state without data: a word in the middle and up to two small lines under it."""
        size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
        csmooth(cv, title, 29, size, color, 0.17)
        for i, (text, col) in enumerate(lines):
            csmooth(cv, clip(text, R - L + 1, 7), 48 + i * 11, 7, col)

    def render(s):
        cv = Canvas()
        if s["board"]:                                 # every repository on its own rounded card, with its dot
            header(cv, "CI STATUS", ACCENT)
            for i, (name, state, word, sel) in enumerate(s["rows"]):
                y, col = 13 + i * 12, COLOURS.get(state, GRAY1)
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
                cv.dot(L + 6.5, y + 5.5, 2.6, col)
                word = clip(word, 50, 7, 0.16)
                rsmooth(cv, word, R - 3, y + 2, 7, col if state else GRAY2, 0.16)
                fitted(cv, name, L + 13, y + 2, R - L - 21 - smooth_width(word, 7, 0.16), (8, 7), LABEL if sel else LABEL2,
                       0.17 if sel else 0.15)
            if s["hint"]:
                footer(cv, "F9/F10 MOVE  F11 ONE")
            return cv
        hint = "F9/F10 NEXT  F11 LIST"
        if s["alert"]:                                 # the minute of attention: red fills the page
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
            csmooth(cv, "CI FAILED", 8, 15, BLACK, 0.18)
            size = fit_size(s["name"], R - L - 7, (10, 9, 8, 7), 0.17)
            csmooth(cv, clip(s["name"], R - L - 7, size, 0.17), 32, size, BLACK, 0.17)
            csmooth(cv, clip(s["wf"] or "WORKFLOW", R - L - 7, 8, 0.16), 48, 8, BLACK, 0.16)
            csmooth(cv, clip(" ".join(x for x in (s["branch"], s["num"]) if x), R - L - 7, 8, 0.16), 61, 8, BLACK, 0.16)
            return cv
        header(cv, "CI STATUS", ACCENT, "%d/%d" % (s["pos"], s["n"]))
        fitted(cv, s["name"], L, 14, R - L + 1, (9, 8, 7), LABEL2)
        if s["wait"]:
            if s["limited"]:
                message(cv, "RATE LIMITED", SYS_ORANGE, [("60 REQUESTS AN HOUR", LABEL2),
                                                         ("NEXT TRY IN %dM" % s["limited"], GRAY2)])
            elif s["gone"]:
                message(cv, "NOT FOUND", SYS_ORANGE, [("CHECK THE REPOS SETTING", LABEL2)])
            elif s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("API.GITHUB.COM", GRAY2)])
            if s["hint"]:
                footer(cv, hint)
            return cv
        if s["old"]:
            cv.rect(R - 44, 0, 45, 12, BLACK)
            rsmooth(cv, "LIMITED" if s["limited"] else "OLD", R, 2, 8, SYS_ORANGE, 0.14)
        col = COLOURS.get(s["state"], GRAY1)
        size = fit_size(s["word"], R - L - 14, range(16, 8, -1), 0.17)
        word = clip(s["word"], R - L - 14, size, 0.17)
        cv.dot(L + 5.5, 37, 4.5, col)
        draw_smooth(cv, word, L + 15, 37 - size // 2, size, col, 0.17)
        if s["state"] == "none":
            draw_smooth(cv, "NO WORKFLOW HAS RUN", L, 52, 7, GRAY1)
        else:
            fitted(cv, s["wf"] or "WORKFLOW", L, 50, R - L + 1, (8, 7), LABEL, 0.16)
            w = smooth_width(s["num"], 8)
            rsmooth(cv, s["num"], R, 63, 8, LABEL2)
            fitted(cv, s["branch"], L, 63, R - L - 4 - w, (8, 7), LABEL2)
        footer(cv, hint if s["hint"] else clip(" ".join(x for x in (s["when"], s["event"]) if x), R - L + 1, 7),
               GRAY1 if s["hint"] else LABEL2)
        return cv

    # the documented shape of an answer (trimmed to the fields the page reads, plus a few it must ignore)
    def _run(concl="success", status="completed", name="Tests", branch="main", num=48211, at="2026-12-02T07:46:00Z",
             event="push", **more):
        return dict({"id": 99, "name": name, "head_branch": branch, "run_number": num, "event": event, "status": status,
                     "conclusion": concl, "updated_at": at, "html_url": "https://github.com/x/y/actions/runs/99"}, **more)

    def _runs(*runs):
        return {"total_count": len(runs), "workflow_runs": list(runs)}

    T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
    SAMPLE = {"python/cpython": _runs(_run()),
              "microsoft/vscode": _runs(_run(None, "in_progress", "Code OSS CI", "release/1.108", 91530,
                                             "2026-12-02T07:58:30Z", "pull_request")),
              "rust-lang/rust": _runs(_run("failure", name="CI", branch="auto", num=160233, at="2026-12-02T05:10:00Z"))}

    class FakeTime:
        def __init__(self, t=T0):
            self.t, self.m = float(t), 1000.0
        def now(self): return self.t
        def mono(self): return self.m
        def go(self, secs):
            self.t += secs; self.m += secs

    def _app(answers=None, **kw):
        """An app whose requests are answered from `answers` (name -> JSON, or an exception to raise)."""
        f = FakeTime()
        asked = []
        answers = dict(SAMPLE) if answers is None else answers
        def fetch(name):
            asked.append(name)
            v = answers.get(name)
            if isinstance(v, Exception):
                raise v
            return v
        a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
        a.s.update(kw)
        a.set_repos(a.s["repos"])
        a.feed.repos, a.feed.sel = a.repos, a.s["sel"]
        a.hint_until = 0
        return a, f, answers

    def _http(code, headers=None):
        return urllib.error.HTTPError("https://api.github.com/", code, "x", headers or {}, None)

    def _load(a, f, n=3):
        for _ in range(n):
            a.feed.step(f.now())

    def previews():
        a, f, _ = _app()
        _load(a, f)
        one = a.snapshot()
        b, f, _ = _app(board=True, sel=1, repos=DEFAULT + ["torvalds/linux", "golang/go"])
        b.feed.fetch = lambda name: SAMPLE.get(name) or (_runs() if name == "torvalds/linux" else _runs(_run("cancelled")))
        _load(b, f, 5)
        two = b.snapshot()
        c, f, answers = _app()
        _load(c, f)
        c.snapshot()
        answers["python/cpython"] = _runs(_run("failure", num=48212, at="2026-12-02T08:09:00Z"))
        f.go(POLL_S); _load(c, f)
        three = c.snapshot()
        return [("1_passing.png", one), ("2_list.png", two), ("3_alert.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("repos setting", valid_repos(["a/b", " a/b ", "bad", "x/y/z", 5, "A-1/b_c.d", "sp ace/x", "/x", ""]),
              ["a/b", "A-1/b_c.d"])
        check("no usable entry: the default list", (valid_repos(None), len(valid_repos(["a/b%d" % i for i in range(20)]))),
              (DEFAULT, MAX_REPOS))
        d = parse(SAMPLE["python/cpython"])
        check("parse", (d["state"], d["word"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
              ("pass", "PASSING", "TESTS", "MAIN", 48211, T0 - 840, "PUSH"))
        states = [parse(_runs(_run(c, st)))["state"] for c, st in (
            ("success", "completed"), ("failure", "completed"), ("timed_out", "completed"), ("startup_failure", "completed"),
            ("cancelled", "completed"), ("skipped", "completed"), (None, "queued"), (None, "in_progress"), (None, "waiting"),
            (None, "completed"), ("success", None), (None, None))]
        check("states", states, ["pass", "fail", "fail", "fail", "other", "other", "run", "run", "run", "other", "pass", "run"])
        check("words", [parse(_runs(_run(c)))["word"] for c in ("cancelled", "action_required", None, 7)],
              ["CANCELLED", "ACTION REQUIRED", "UNKNOWN", "7"])
        check("no runs", (parse(_runs())["state"], parse({"workflow_runs": [None]})["state"], parse(_runs())["word"]),
              ("none", "none", "NO RUNS"))
        d = parse(_runs({"name": "D\u00e9ploiement \u2714 [prod]", "head_branch": None, "run_number": "12", "updated_at": 5}))
        check("odd and missing fields", (d["state"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
              ("run", "DEPLOIEMENT PROD", "", None, None, ""))
        for bad in ({}, [], None, {"message": "Not Found"}, {"workflow_runs": {}}, "x"):
            try:
                parse(bad); check("not a run list raises", bad, "ValueError")
            except ValueError:
                pass
        check("ago", [ago(x) for x in (-5, 59, 3599, 3600, 47 * 3600, 48 * 3600)], ["0M", "0M", "59M", "1H", "47H", "2D"])
        # the feed: one request per step, the repository on screen first, then nothing for ten minutes
        a, f, answers = _app(sel=2)
        asked = []
        inner = a.feed.fetch
        a.feed.fetch = lambda name: (asked.append(name), inner(name))[1]
        w = a.snapshot()
        check("nothing yet", (w["wait"], w["err"], w["name"], w["pos"], w["n"], attention(w)),
              (True, "", "RUST-LANG/RUST", 3, 3, False))
        for _ in range(5):
            a.feed.step(f.now()); f.go(TICK_S)
        check("on-screen first, each one once", asked, ["rust-lang/rust", "python/cpython", "microsoft/vscode"])
        v = a.snapshot()
        check("card", (v["state"], v["word"], v["wf"], v["branch"], v["num"], v["when"], v["event"], v["old"], v["alert"]),
              ("fail", "FAILING", "CI", "AUTO", "#160233", "2H AGO", "PUSH", False, False))
        check("failing at the first load is no alert", attention(v), False)
        for _ in range(175):                                   # nearly an hour of ticks
            a.feed.step(f.now()); f.go(TICK_S)
        check("at most six requests an hour per repository", len(asked) <= 3 + 6 * 3, True)
        # attention: only the step from passing to failing, for a minute, and a key answers it
        a, f, answers = _app()
        _load(a, f); a.snapshot()
        answers["python/cpython"] = _runs(_run(None, "in_progress", num=48212))
        f.go(POLL_S); _load(a, f)
        v = a.snapshot()
        check("a run in progress", (v["state"], v["word"], attention(v)), ("run", "RUNNING", False))
        answers["python/cpython"] = _runs(_run("failure", num=48212))
        answers["microsoft/vscode"] = _runs(_run("failure", num=91530))
        a.on_key("F9"); a.on_key("F11"); a.hint_until = 0
        f.go(POLL_S); _load(a, f)
        v = a.snapshot()
        check("passing, running, failing: attention, and it is the one shown, even from the list",
              (v["board"], v["name"], v["state"], attention(v)), (False, "PYTHON/CPYTHON", "fail", True))
        check("the one that only ran before does not count", a.feed.serial, 1)
        f.go(ALERT_S - 1); check("for a minute", attention(a.snapshot()), True)
        f.go(1); v = a.snapshot(); check("then no longer, back in the list", (attention(v), v["board"]), (False, True))
        f.go(POLL_S); _load(a, f); check("not again while it keeps failing", attention(a.snapshot()), False)
        answers["python/cpython"] = _runs(_run("cancelled", num=48213))
        f.go(POLL_S); _load(a, f)
        answers["python/cpython"] = _runs(_run("success", num=48214))
        f.go(POLL_S); _load(a, f); check("fixed: no alert", attention(a.snapshot()), False)
        answers["python/cpython"] = _runs(_run("timed_out", num=48215))
        f.go(POLL_S); _load(a, f); check("broken again: alert", attention(a.snapshot()), True)
        a.on_key("F10"); check("a key answers the alert", attention(a.snapshot()), False)
        # keys
        k, f, _ = _app()
        _load(k, f)
        k.on_key("F9"); check("next", (k.s["sel"], k.feed.sel, k.snapshot()["name"], k.snapshot()["hint"]),
                              (1, 1, "MICROSOFT/VSCODE", True))
        k.on_key("F10"); k.on_key("F10"); check("previous wraps", k.s["sel"], 2)
        k.on_key("F11"); b = k.snapshot()
        check("list", (b["board"], b["rows"]), (True, [("CPYTHON", "pass", "PASS", False), ("VSCODE", "run", "RUN", False),
                                                      ("RUST", "fail", "FAIL", True)]))
        f.go(6); check("the hint goes away", k.snapshot()["hint"], False)
        k.on_key("F11"); check("and back", k.snapshot()["board"], False)
        # rate limit and other failures
        c, f, _ = _app({"python/cpython": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))})})
        c.feed.step(f.now()); w1 = c.snapshot()
        check("rate limited", (w1["wait"], w1["err"], w1["limited"]), (True, "RATE", 20))
        f.go(600); check("no request while limited", (c.feed.step(f.now()), c.snapshot()["limited"]), (None, 10))
        check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(403), T0),
                        limit_wait(_http(403, {"X-RateLimit-Reset": str(T0 + 99999)}), T0)), (60.0, 900.0, 3600.0))
        c, f, answers = _app()
        _load(c, f)
        for r in DEFAULT:
            answers[r] = _http(429)
        f.go(POLL_S); _load(c, f); v2 = c.snapshot()
        check("old status stays while limited", (v2["wait"], v2["word"], v2["old"], v2["limited"]), (False, "PASSING", False, 15))
        f.go(3 * POLL_S); v2 = c.snapshot(); check("and is marked old", (v2["old"], attention(v2)), (True, False))
        e, f, _ = _app({"python/cpython": _http(404), "microsoft/vscode": OSError("down"), "rust-lang/rust": {"x": 1}})
        e.feed.step(f.now()); w2 = e.snapshot()
        check("not found", (w2["wait"], w2["gone"], w2["err"]), (True, True, ""))
        e.on_key("F9"); e.feed.step(f.now()); w3 = e.snapshot()
        check("offline", (w3["wait"], w3["gone"], w3["err"]), (True, False, "OSError"))
        e.on_key("F9"); e.feed.step(f.now()); w4 = e.snapshot()
        check("bad answer", (w4["wait"], w4["err"]), (True, "ValueError"))
        e.on_key("F11"); eb = e.snapshot()
        check("list without data", [r[1:3] for r in eb["rows"]], [("", "--")] * 3)
        long, f, _ = _app({"some-very-long-owner/a-very-long-repository-name": _runs(_run(
            "action_required", name="Build, test and publish the nightly packages", branch="dependabot/npm/very-long-branch",
            num=1234567, event="workflow_dispatch"))}, repos=["some-very-long-owner/a-very-long-repository-name"])
        long.feed.step(f.now()); lv = long.snapshot()
        long.on_key("F11"); lb = long.snapshot()
        n = parse(_runs())
        nv = dict(v2, state="none", word=n["word"], wf="", branch="", num="", when="", event="")
        for sn in [x[1] for x in previews()] + [v, v2, w, w1, w2, w3, w4, b, eb, lv, lb, nv, dict(lv, hint=True, old=True),
                                               dict(lv, alert=True), dict(lv, alert=True, wf="", branch="", num=""),
                                               dict(b, hint=True), dict(w1, hint=True), dict(v2, limited=3)]:
            render(sn)
            check("attention answers yes or no", attention(sn) in (True, False), True)
        print("cistatus sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_packages():
    APP = "packages"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    NPM_URL = "https://api.npmjs.org/downloads/point/last-%s/%s"
    PYPI_URL = "https://pypistats.org/api/packages/%s/recent"
    DEFAULT = ["npm:react", "npm:typescript", "npm:vue", "pypi:requests", "pypi:numpy", "pypi:django"]
    MAX_PACKAGES = 12
    POLL_S, RETRY_S, TICK_S, OLD_S = 6 * 3600, 900, 10, 36 * 3600   # per package; after a failure; between requests; OLD
    LIMIT_S = 1800                                                  # a registry that answered 429 is left alone this long
    NAME_RE = re.compile(r"^(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
    TAGS = {"npm": ("NPM", SYS_RED, "API.NPMJS.ORG"), "pypi": ("PYPI", SYS_BLUE, "PYPISTATS.ORG")}

    def clean_packages(raw):
        """The `packages` setting -> [(registry, name), ...]: bad entries are dropped, the defaults stand in for none."""
        out = []
        for e in raw if isinstance(raw, list) else []:
            if not isinstance(e, str) or ":" not in e:
                continue
            reg, name = e.strip().split(":", 1)
            reg, name = reg.strip().lower(), name.strip().lower()
            if reg not in TAGS or len(name) > 80 or not NAME_RE.match(name) or (reg == "pypi" and "/" in name):
                continue
            if (reg, name) not in out:
                out.append((reg, name))
            if len(out) == MAX_PACKAGES:
                break
        return out or clean_packages(DEFAULT)

    def _count(v):
        """A download count as an int, None when it is missing or not a sensible number."""
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e15:
            return None
        return int(v)

    def parse_npm(j):
        """npm point answer -> downloads. Raises on an error answer."""
        n = _count(j.get("downloads")) if isinstance(j, dict) else None
        if n is None:
            raise ValueError("no downloads")
        return n

    def parse_pypi(j):
        """pypistats recent answer -> (week, day, month); day and month may be None. Raises without the week."""
        d = j.get("data") if isinstance(j, dict) else None
        if not isinstance(d, dict) or _count(d.get("last_week")) is None:
            raise ValueError("no downloads")
        return _count(d["last_week"]), _count(d.get("last_day")), _count(d.get("last_month"))

    def fetch(reg, name):
        """(week, day, month) for one package. Network."""
        if reg == "pypi":
            return parse_pypi(http_json(PYPI_URL % urllib.parse.quote(name, safe="")))
        q = urllib.parse.quote(name, safe="@/")
        week = parse_npm(http_json(NPM_URL % ("week", q)))
        extra = []
        for span in ("day", "month"):                              # nice to have: the week alone is enough
            try:
                extra.append(parse_npm(http_json(NPM_URL % (span, q))))
            except Exception:
                extra.append(None)
        return week, extra[0], extra[1]

    def pick(now, ats, tried, held, sel):
        """Which package to ask now: one that is due (never loaded or older than POLL_S), did not just fail and whose
    registry is not resting (`held[i]` is the time until which it rests). The stalest first, the one on screen
    before others of the same age. None when nothing is due."""
        due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S and now >= held[i]]
        return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

    def rest_seconds(err):
        """How long to leave a registry alone after this error: 0 unless it is HTTP 429 (then Retry-After, within limits)."""
        if getattr(err, "code", None) != 429:
            return 0
        try:
            wait = int((getattr(err, "headers", None) or {}).get("Retry-After") or 0)
        except (TypeError, ValueError, AttributeError):
            wait = 0
        return max(LIMIT_S, min(wait, POLL_S))

    def load_cache(raw, pkgs, now):
        """The remembered answers from the save file -> {index: entry}; anything odd is ignored."""
        out = {}
        for i, (reg, name) in enumerate(pkgs):
            e = raw.get("%s:%s" % (reg, name)) if isinstance(raw, dict) else None
            if isinstance(e, list) and len(e) == 4 and _count(e[0]) is not None and isinstance(e[3], (int, float)) \
                    and not isinstance(e[3], bool) and 0 < e[3] <= now:
                out[i] = dict(week=_count(e[0]), day=_count(e[1]), month=_count(e[2]), at=float(e[3]))
        return out

    class Feed:
        """Background thread: one entry per package, one request per tick, slower after errors, quiet after a 429."""
        def __init__(self, pkgs, data):
            self.pkgs = pkgs
            self.lock, self.wake = threading.Lock(), threading.Event()
            self.data, self.err, self.sel, self.ver = dict(data), "", 0, 0
            self.tried = [0.0] * len(pkgs)
            self.rest = {}                                         # registry -> time until which it is left alone
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def select(self, i):
            with self.lock:
                self.sel = i
        def _run(self):
            fails = 0
            while True:
                self.wake.clear()
                now = time.time()
                with self.lock:
                    ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(self.pkgs))]
                    t = pick(now, ats, self.tried, [self.rest.get(p[0], 0.0) for p in self.pkgs], self.sel)
                if t is not None:
                    try:
                        week, day, month = fetch(*self.pkgs[t])
                        with self.lock:
                            self.data[t] = dict(week=week, day=day, month=month, at=time.time())
                            self.err = ""; self.ver += 1
                        fails = 0
                    except Exception as e:
                        fails += 1
                        with self.lock:
                            self.err = "RateLimited" if getattr(e, "code", None) == 429 else type(e).__name__
                            self.tried[t] = time.time()
                            if rest_seconds(e):
                                self.rest[self.pkgs[t][0]] = time.time() + rest_seconds(e)
                self.wake.wait(min(900, TICK_S * (1 + fails * fails)))
        def get(self):
            with self.lock:
                return {i: dict(d) for i, d in self.data.items()}, self.err, self.ver

    def compact(n):
        """252477519 -> 252M, 1489038863 -> 1.49B: three digits and a unit. None -> --"""
        if n is None:
            return "--"
        n = float(n)
        if n < 1000:
            return str(int(n))
        for div, unit in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
            v = n / div
            if v < 999.5 or unit == "T":
                return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + unit

    class App:
        def __init__(self, persist=True, now=time.time):
            self.persist, self.now = persist, now
            d = {"sel": 0, "packages": DEFAULT, "cache": {}}
            self.s = load_settings(d) if persist else dict(d)
            self.pkgs = clean_packages(self.s["packages"])
            self.s["sel"] %= len(self.pkgs)
            self.feed = Feed(self.pkgs, load_cache(self.s["cache"], self.pkgs, now()))
            self.feed.sel = self.s["sel"]
            self.saved_ver = 0
            self.hint_until = time.monotonic() + 8
        def start(self):
            self.feed.start()
        def stop(self): pass
        def on_key(self, key):
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.pkgs)
                self.feed.select(self.s["sel"])
                if self.persist:
                    save_settings(self.s)
            self.hint_until = time.monotonic() + 5
        def remember(self, data):
            """Put the answers into the settings so that the next start does not have to ask again at once."""
            self.s["cache"] = {"%s:%s" % self.pkgs[i]: [d["week"], d["day"], d["month"], d["at"]] for i, d in data.items()}
        def view(self, data, err, now):
            sel = self.s["sel"]
            reg, name = self.pkgs[sel]
            base = dict(name=name.upper(), reg=reg, pos="%d/%d" % (sel + 1, len(self.pkgs)), err=err,
                        hint=time.monotonic() < self.hint_until)
            d = data.get(sel)
            if not d:
                return dict(base, wait=True)
            return dict(base, wait=False, week=compact(d["week"]), day=compact(d["day"]), month=compact(d["month"]),
                        old=now - d["at"] > OLD_S)
        def snapshot(self):
            data, err, ver = self.feed.get()
            if ver != self.saved_ver:                              # new numbers arrived: keep them (main loop only)
                self.saved_ver = ver
                self.remember(data)
                if self.persist:
                    save_settings(self.s)
            return self.view(data, err, self.now())

    ACCENT = SYS_PURPLE
    HINT = "F9 NEXT  F10 PREVIOUS"

    def short(s, width, size, weight=0.15):
        """The text cut to at most `width` pixels."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def capsule(cv, reg):
        """The registry tag at the right end of the top line; returns its width."""
        text, col, _ = TAGS[reg]
        w = smooth_width(text, 7, 0.19) + 9
        cv.rrect(R - w + 1, 0, w, 11, 5.5, col)
        draw_smooth(cv, text, R - w + 6, 2, 7, LABEL, 0.19)
        return w

    def waiting(cv, err):
        if err:
            words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                            for i, c in enumerate(err)).upper()
            csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
            ln = wrap_text(words, 19)[0] if words else ""
            csmooth(cv, short(ln, R - L + 1, 7), 42, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
            csmooth(cv, "RETRYING LATER", 56, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, "DOWNLOAD COUNTS", 50, 7, GRAY2)

    def _cell(cv, x, w, label, value):
        cv.rrect(x, 40, w, 30, 5, GRAY6)
        draw_smooth(cv, label, x + 5, 44, 7, GRAY1)
        size = fit_size(value, w - 10, (11, 10, 9, 8), 0.17)
        draw_smooth(cv, value, x + 5, 66 - size, size, LABEL if value != "--" else GRAY2, 0.17)

    def render(s):
        cv = Canvas()
        room = R - L - capsule(cv, s["reg"]) - 4
        size = fit_size(s["name"], room, (8, 7), 0.17)
        draw_smooth(cv, short(s["name"], room, size, 0.17), L, 10 - size, size, ACCENT, 0.17)
        if s["wait"]:
            waiting(cv, s["err"])
            footer(cv, HINT if s["hint"] else s["pos"])
            return cv
        size = fit_size(s["week"], R - L - smooth_width("DOWNLOADS", 7) - 5, range(20, 11, -1), 0.17)
        draw_smooth(cv, s["week"], L, 35 - size, size, LABEL, 0.17)
        rsmooth(cv, "OLD" if s["old"] else "DOWNLOADS", R, 18, 7, SYS_ORANGE if s["old"] else LABEL2)
        rsmooth(cv, "A WEEK", R, 28, 7, LABEL2)
        half = (X1 - X0 - 3) // 2
        _cell(cv, X0 + 1, half, "DAY", s["day"])
        _cell(cv, X1 - half, half, "MONTH", s["month"])
        if s["hint"]:
            footer(cv, HINT)
        else:
            draw_smooth(cv, TAGS[s["reg"]][2], L, 77, 7, GRAY2)
            rsmooth(cv, s["pos"], R, 77, 7, GRAY2)
        return cv

    # real answers (the npm one for each of last-day / last-week / last-month), used by the previews and the checks
    NPM_SAMPLE = {"downloads": 252477519, "start": "2026-11-24", "end": "2026-11-30", "package": "react"}
    PYPI_SAMPLE = {"data": {"last_day": 56777693, "last_month": 1489038863, "last_week": 328568139}, "package": "requests",
                   "type": "recent_downloads"}

    def _app(**kw):
        a = App(persist=False, now=lambda: 1000.0)
        a.s.update(kw)
        a.hint_until = 0
        return a

    def _canned():
        week, day, month = parse_pypi(PYPI_SAMPLE)
        return {0: dict(week=parse_npm(NPM_SAMPLE), day=41236480, month=1061383920, at=1000.0),
                1: dict(week=131240977, day=None, month=None, at=1000.0),
                3: dict(week=week, day=day, month=month, at=1000.0)}

    def previews():
        data = _canned()
        return [("1_npm.png", _app().view(data, "", 1000.0)),
                ("2_pypi.png", _app(sel=3).view(data, "", 1000.0)),
                ("3_rate_limited.png", _app(sel=4).view(data, "RateLimited", 1000.0))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("npm answer", parse_npm(NPM_SAMPLE), 252477519)
        check("pypi answer", parse_pypi(PYPI_SAMPLE), (328568139, 56777693, 1489038863))
        check("pypi without day and month", parse_pypi({"data": {"last_week": 5.0, "last_day": "7", "last_month": None}}),
              (5, None, None))
        for name, fn, bad in (("npm error", parse_npm, {"error": "package x not found"}),
                              ("npm text", parse_npm, {"downloads": "9"}),
                              ("npm negative", parse_npm, {"downloads": -1}), ("npm list", parse_npm, [1]),
                              ("npm true", parse_npm, {"downloads": True}), ("pypi empty", parse_pypi, {}),
                              ("pypi no week", parse_pypi, {"data": {"last_day": 3}}), ("pypi list", parse_pypi, {"data": [1]}),
                              ("pypi none", parse_pypi, None)):
            try:
                fn(bad); check(name + " raises", False, True)
            except ValueError:
                pass
        check("compact", [compact(v) for v in (None, 0, 7, 999, 1000, 45210, 252477519, 328568139, 999500, 999500000,
                                               1489038863, 2.5e13)],
              ["--", "0", "7", "999", "1.00K", "45.2K", "252M", "329M", "1.00M", "1.00B", "1.49B", "25.0T"])
        check("packages setting", clean_packages(["npm:React", " pypi: requests ", "npm:@types/node", "npm:react", "gem:rails",
                                                  "pypi:a/b", "npm:../../etc", "npm:", "npm:a b", "nocolon", 5, None,
                                                  "npm:x?y=1", "pypi:scikit-learn", "npm:@/x"]),
              [("npm", "react"), ("pypi", "requests"), ("npm", "@types/node"), ("pypi", "scikit-learn")])
        check("bad setting falls back to the defaults", (clean_packages("npm:react") == clean_packages(DEFAULT),
                                                         len(clean_packages([])), clean_packages(None)[3]),
              (True, 6, ("pypi", "requests")))
        check("at most 12 packages", len(clean_packages(["npm:p%d" % i for i in range(40)])), MAX_PACKAGES)
        n, far = 6, 1e9
        check("on-screen package first", pick(far, [0.0] * n, [0.0] * n, [0.0] * n, 4), 4)
        ats = [far - 10] * n; ats[1] = far - POLL_S - 5; ats[5] = far - POLL_S - 900
        check("then the stalest due one", pick(far, ats, [0.0] * n, [0.0] * n, 0), 5)
        tried = [0.0] * n; tried[5] = far - 60
        check("one that just failed waits", pick(far, ats, tried, [0.0] * n, 0), 1)
        held = [0.0] * n; held[1] = held[5] = far + 100
        check("a rate-limited registry rests", pick(far, ats, [0.0] * n, held, 0), None)
        check("nothing due within six hours", pick(far, [far - POLL_S + 1] * n, [0.0] * n, [0.0] * n, 0), None)
        class Err(Exception):
            def __init__(self, code, headers=None):
                self.code, self.headers = code, headers
        check("429 rests the registry", [rest_seconds(Err(429)), rest_seconds(Err(429, {"Retry-After": "7200"})),
                                         rest_seconds(Err(429, {"Retry-After": "soon"})),
                                         rest_seconds(Err(429, {"Retry-After": "9"})),
                                         rest_seconds(Err(429, {"Retry-After": "999999"})), rest_seconds(Err(500)),
                                         rest_seconds(ValueError("x"))], [1800, 7200, 1800, 1800, POLL_S, 0, 0])
        a = _app()
        data = _canned()
        v = a.view(data, "", 1000.0)
        check("npm card", (v["name"], v["reg"], v["pos"], v["week"], v["day"], v["month"], v["old"], v["wait"]),
              ("REACT", "npm", "1/6", "252M", "41.2M", "1.06B", False, False))
        a.on_key("F9")
        v2 = a.view(data, "", 1000.0)
        check("F9 next, week only", (v2["name"], v2["week"], v2["day"], v2["month"], a.feed.sel),
              ("TYPESCRIPT", "131M", "--", "--", 1))
        a.on_key("F10"); a.on_key("F10")
        w = a.view(data, "RateLimited", 1000.0)
        check("F10 wraps to the last, which waits", (a.s["sel"], w["name"], w["reg"], w["wait"], w["err"]),
              (5, "DJANGO", "pypi", True, "RateLimited"))
        a.on_key("F11")
        check("other keys change nothing", a.s["sel"], 5)
        check("old after a day and a half", _app().view(data, "", 1000.0 + OLD_S + 1)["old"], True)
        a.remember(data)
        check("answers are remembered by name", (sorted(a.s["cache"]), a.s["cache"]["pypi:requests"]),
              (["npm:react", "npm:typescript", "pypi:requests"], [328568139, 56777693, 1489038863, 1000.0]))
        back = load_cache(a.s["cache"], a.pkgs, 2000.0)
        check("and read back", (sorted(back), back[1]), ([0, 1, 3], dict(week=131240977, day=None, month=None, at=1000.0)))
        odd = {"npm:react": [1, 2, 3], "npm:typescript": ["9", 1, 1, 5.0], "npm:vue": [5, "x", None, 5.0],
               "pypi:requests": [5, 1, 1, 9e12], "pypi:numpy": "junk", "pypi:django": [5, 1, 1, True]}
        check("odd remembered answers are ignored", load_cache(odd, a.pkgs, 2000.0),
              {2: dict(week=5, day=None, month=None, at=5.0)})
        check("no remembered answers", (load_cache(None, a.pkgs, 1.0), load_cache([], a.pkgs, 1.0)), ({}, {}))
        a.snapshot()
        long = _app()
        long.pkgs = clean_packages(["npm:@babel/plugin-transform-runtime-and-more", "pypi:a"])
        for _, sn in previews() + [("", v), ("", v2), ("", w), ("", dict(w, err="", hint=True)), ("", dict(v, hint=True, old=True)),
                                   ("", dict(w, err="HTTPError")), ("", long.view({0: data[0]}, "", 1000.0)),
                                   ("", long.view({}, "", 1000.0)), ("", dict(v, week="999M", day="1.00T", month="1.00T"))]:
            render(sn)
        print("packages sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_sitemonitor():
    APP = "sitemonitor"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    DEFAULT_SITES = ["https://example.com", "https://www.wikipedia.org"]
    MAX_SITES, ROWS, KEEP = 10, 5, 30                 # sites kept; rows per list page; results kept per site
    TIMEOUT, MIN_EVERY, MAX_EVERY = 8, 30, 3600
    FAILS_DOWN, ALERT_S = 2, 60                       # failures in a row that mean DOWN; seconds of attention
    DRAWABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-./_"

    def clean_sites(raw):
        """The `sites` setting -> [(url, HOST), ...]. Only http and https, no addresses with a password in them;
    an address without a scheme gets https. Bad entries are dropped, the defaults stand in for none."""
        out, seen = [], set()
        for e in raw if isinstance(raw, list) else []:
            if not isinstance(e, str):
                continue
            e = e.strip()
            if not e or len(e) > 300 or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in e):
                continue
            if "://" not in e:
                e = "https://" + e
            try:
                p = urllib.parse.urlsplit(e)
                host, port = p.hostname, p.port
            except ValueError:
                continue
            if p.scheme.lower() not in ("http", "https") or not host or p.username is not None or p.password is not None:
                continue
            name = "".join(c for c in host.upper() if c in DRAWABLE)
            if name.startswith("WWW.") and len(name) > 4:
                name = name[4:]
            if port:
                name += ":%d" % port
            if not name or e in seen:
                continue
            seen.add(e)
            out.append((e, name))
            if len(out) == MAX_SITES:
                break
        return out or clean_sites(DEFAULT_SITES)

    def is_up(code):
        """A status that means the site is alive: success, a redirect, or a request for a login."""
        return isinstance(code, int) and (200 <= code < 400 or code in (401, 403))

    def error_word(e):
        """A failed request in one short word for the screen."""
        r = getattr(e, "reason", None)
        low = (type(e).__name__ + " " + (r if isinstance(r, str) else type(r).__name__ + " " + str(r))).lower()
        for key, word in (("timeout", "TIMEOUT"), ("timed out", "TIMEOUT"), ("gaierror", "NO DNS"), ("getaddrinfo", "NO DNS"),
                          ("cert", "BAD TLS"), ("ssl", "BAD TLS"), ("refused", "REFUSED"), ("reset", "RESET")):
            if key in low:
                return word
        return "ERROR"

    class _Redirects(urllib.request.HTTPRedirectHandler):
        """Follow redirects to http and https only (never to a file or another scheme)."""
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not str(newurl).lower().startswith(("http://", "https://")):
                return None
            return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)

    def probe(url, timeout=TIMEOUT):
        """One check -> (ok, status code or 0, milliseconds, error word). Runs on the checking thread only; never raises."""
        code, err, ms = 0, "ERROR", 0
        try:
            opener = urllib.request.build_opener(_Redirects)
            for method in ("HEAD", "GET"):
                t0 = time.monotonic()
                try:
                    req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 (azoth-sitemonitor)",
                                                                               "Accept": "*/*"})
                    with opener.open(req, timeout=timeout) as r:
                        code, err = int(r.status), ""
                        if method == "GET":
                            r.read(1)
                except urllib.error.HTTPError as e:
                    code, err = int(e.code), ""
                ms = int((time.monotonic() - t0) * 1000)
                if is_up(code) or method == "GET":                 # a site that refuses HEAD gets one GET
                    break
        except Exception as e:
            code, err = 0, error_word(e)
        return is_up(code), code, max(0, min(ms, 99999)), err

    def new_track():
        """What is known about one site. state: None until the first verdict, then True (up) or False (down)."""
        return dict(res=[], total=0, good=0, state=None, fails=0, code=0, err="", ms=0, changed=0.0)

    def record(t, ok, code, ms, err, now):
        """Add one check to a site's record. Returns True when a site that was up has just been found down:
    that takes FAILS_DOWN failures in a row, so a single blip changes nothing."""
        t["res"] = (t["res"] + [ms if ok else -1])[-KEEP:]
        t["total"] += 1
        t["code"], t["err"], t["ms"] = code, err, ms
        if ok:
            t["good"] += 1
            t["fails"] = 0
            if t["state"] is not True:
                t["state"], t["changed"] = True, now
            return False
        t["fails"] += 1
        if t["state"] is not False and t["fails"] >= FAILS_DOWN:
            was_up = t["state"] is True
            t["state"], t["changed"] = False, now
            return was_up
        return False

    class Monitor:
        """The records of all sites, and the thread that checks them in turn every `every` seconds."""
        def __init__(self, sites, every):
            self.sites, self.every = sites, every
            self.lock, self.halt = threading.Lock(), threading.Event()
            self.tracks = [new_track() for _ in sites]
            self.alert_until, self.alert_site = 0.0, 0
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def note(self, i, result, now, mono):
            ok, code, ms, err = result
            with self.lock:
                if record(self.tracks[i], ok, code, ms, err, now):
                    self.alert_until, self.alert_site = mono + ALERT_S, i
                elif ok and self.alert_site == i:
                    self.alert_until = 0.0                         # it came back: nothing to look at any more
        def cancel(self):
            with self.lock:
                was = self.alert_until
                self.alert_until = 0.0
            return was
        def _run(self):
            while not self.halt.is_set():
                for i, (url, _) in enumerate(self.sites):
                    if self.halt.is_set():
                        return
                    try:
                        self.note(i, probe(url), time.time(), time.monotonic())
                    except Exception:
                        pass
                self.halt.wait(self.every)
        def get(self):
            with self.lock:
                return [dict(t) for t in self.tracks], self.alert_until, self.alert_site

    def uptime(good, total):
        if not total:
            return "--"
        if good == total:
            return "100%"
        return "%.1f%%" % min(99.9, 100.0 * good / total)

    def clamp_every(sec):
        """The `interval` setting within its limits (at least 30 seconds, at most an hour)."""
        return max(MIN_EVERY, min(MAX_EVERY, int(sec)))

    def every_text(sec):
        return "EVERY %d MIN" % (sec // 60) if sec % 60 == 0 else "EVERY %d S" % sec

    def status_of(t):
        """(kind, text) for a list row: up with its time, down, warn after a single failure, wait before the first check."""
        if not t["total"]:
            return "wait", "--"
        if t["res"][-1] >= 0:
            return "up", "%d" % t["ms"]
        return ("down", "DOWN") if t["state"] is False else ("warn", "CHECK")

    def why(t):
        return "HTTP %d" % t["code"] if t["code"] else (t["err"] or "ERROR") if t["total"] else "--"

    def bars(res):
        """The last results as bar heights 3..12 by response time, -1 for a failure."""
        top = max([r for r in res if r >= 0] + [1])
        return [-1 if r < 0 else 3 + int(round(9.0 * r / top)) for r in res]

    class App:
        def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime):
            self.persist, self.now, self.mono, self.local = persist, now, mono, local
            d = {"sel": 0, "detail": False, "sites": DEFAULT_SITES, "interval": 120}
            self.s = load_settings(d) if persist else dict(d)
            self.sites = clean_sites(self.s["sites"])
            self.every = clamp_every(self.s["interval"])
            self.s["sel"] %= len(self.sites)
            self.mon = Monitor(self.sites, self.every)
            self.hint_until = mono() + 8
        def start(self):
            self.mon.start()
        def stop(self):
            self.mon.halt.set()
        def on_key(self, key):
            self.hint_until = self.mono() + 5
            if self.mon.cancel() > self.mono():                    # the key that ends an alert does nothing else
                return
            if key in ("F9", "F10"):
                self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.sites)
            elif key == "F11":
                self.s["detail"] = not self.s["detail"]
            else:
                return
            if self.persist:
                save_settings(self.s)
        def clock(self, t):
            try:
                return time.strftime("%H:%M", self.local(t))
            except (ValueError, OSError, OverflowError):
                return "--:--"
        def view(self, tracks, alert_until, alert_site):
            sel, n, mono = self.s["sel"], len(self.sites), self.mono()
            hint = mono < self.hint_until
            if mono < alert_until and alert_site < n:
                t = tracks[alert_site]
                return dict(alert=True, host=self.sites[alert_site][1], why=why(t), since=self.clock(t["changed"]))
            if self.s["detail"]:
                t = tracks[sel]
                kind, text = status_of(t)
                since = "" if t["state"] is None else ("UP" if t["state"] else "DOWN") + " SINCE " + self.clock(t["changed"])
                return dict(alert=False, detail=True, host=self.sites[sel][1], kind=kind, uptime=uptime(t["good"], t["total"]),
                            total=t["total"], bars=bars(t["res"]), why=why(t), ms=text + " MS" if kind == "up" else "", since=since,
                            pos="%d/%d" % (sel + 1, n), hint=hint)
            first = sel // ROWS * ROWS
            rows = [(self.sites[i][1],) + status_of(tracks[i]) + (i == sel,) for i in range(first, min(first + ROWS, n))]
            checked = [t for t in tracks if t["total"]]
            return dict(alert=False, detail=False, rows=rows, page=sel // ROWS + 1, pages=-(-n // ROWS), n=n,
                        up=sum(1 for t in checked if t["state"] is not False and t["res"][-1] >= 0),
                        down=sum(1 for t in checked if t["state"] is False), every=every_text(self.every), hint=hint)
        def snapshot(self):
            tracks, alert_until, alert_site = self.mon.get()
            return self.view(tracks, alert_until, alert_site)

    def attention(s):
        """Inside the carousel: come to the front for a minute when a site that was up has gone down."""
        return bool(s.get("alert"))

    ACCENT = SYS_MINT
    COLOURS = {"up": SYS_GREEN, "down": SYS_RED, "warn": SYS_ORANGE, "wait": GRAY2}

    def short(s, width, size, weight=0.15):
        """The text cut to at most `width` pixels."""
        while s and smooth_width(s, size, weight) > width:
            s = s[:-1].rstrip()
        return s

    def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
        """Text at the largest of `sizes` that fits `width` (cut when even the smallest does not), bottom at y."""
        size = fit_size(s, width, sizes, weight)
        draw_smooth(cv, short(s, width, size, weight), x, y - size, size, color, weight)

    def page_dots(cv, page, pages, x, y):
        for i in range(pages):
            cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

    def render(s):
        cv = Canvas()
        if s["alert"]:                                             # the minute of attention: red fills the page
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
            csmooth(cv, "SITE DOWN", 8, 12, BLACK, 0.19)
            size = fit_size(s["host"], R - L - 6, (14, 12, 10, 9, 8, 7), 0.18)
            csmooth(cv, short(s["host"], R - L - 6, size, 0.18), 40 - size // 2 - 4, size, BLACK, 0.18)
            csmooth(cv, s["why"], 51, 9, BLACK, 0.18)
            csmooth(cv, "SINCE " + s["since"] + "  ANY KEY", 69, 7, BLACK, 0.17)
            return cv
        if s["detail"]:
            label = {"up": "UP", "down": "DOWN", "warn": "CHECK", "wait": "WAIT"}[s["kind"]]
            wl = smooth_width(label, 8, 0.17)
            fitted(cv, s["host"], L, 10, R - L - wl - 5, (8, 7), ACCENT, 0.17)
            rsmooth(cv, label, R, 2, 8, COLOURS[s["kind"]], 0.17)
            draw_smooth(cv, s["uptime"], L, 14, 16, LABEL if s["total"] else GRAY2, 0.17)
            rsmooth(cv, "UPTIME", R, 15, 7, GRAY1)
            rsmooth(cv, "%d CHECK%s" % (s["total"], "" if s["total"] == 1 else "S"), R, 24, 7, LABEL2)
            blank = KEEP - len(s["bars"])                          # the newest check is the bar at the right end
            for i in range(KEEP):
                h = 2 if i < blank else s["bars"][i - blank]
                col = GRAY5 if i < blank else SYS_RED if h < 0 else SYS_GREEN
                h = 12 if h < 0 else h
                cv.rect(X0 + 4 * i, 48 - h, 3, h, col)
            draw_smooth(cv, s["why"], L, 53, 8, LABEL2 if s["kind"] in ("up", "wait") else COLOURS[s["kind"]], 0.16)
            rsmooth(cv, s["ms"], R, 53, 8, LABEL, 0.16)
            draw_smooth(cv, s["since"] or "FIRST CHECK COMING", L, 65, 7, GRAY1)
            if s["hint"]:
                footer(cv, "F9/F10 SITE  F11 LIST")
            else:
                footer(cv, "LAST %d CHECKS   %s" % (KEEP, s["pos"]), GRAY2)
            return cv
        right = "%d DOWN" % s["down"] if s["down"] else "%d/%d UP" % (s["up"], s["n"])
        header(cv, "SITES", ACCENT, right, SYS_RED if s["down"] else SYS_GREEN if s["up"] == s["n"] else LABEL2)
        for i, (host, kind, text, sel) in enumerate(s["rows"]):
            y, weight = 13 + i * 12, 0.17 if sel else 0.15
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            cv.dot(L + 6, y + 5.5, 2.6, COLOURS[kind])
            wt = smooth_width(text, 7, 0.16)
            fitted(cv, host, L + 12, y + 10, R - L - 19 - wt, (8, 7), LABEL if sel else LABEL2, weight)
            rsmooth(cv, text, R - 3, y + 3, 7, COLOURS[kind] if kind != "up" else LABEL if sel else LABEL2, 0.16)
        if s["hint"]:
            footer(cv, "F9/F10 SITE  F11 DETAIL")
        elif s["pages"] > 1:
            page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
        else:
            footer(cv, "MS  -  " + s["every"], GRAY2)
        return cv

    T0 = 1796169600.0                                              # a fixed moment for the previews and the checks

    class _Fake:
        """A clock the checks can move."""
        def __init__(self):
            self.t = 0.0
        def now(self): return T0 + self.t
        def mono(self): return 1000.0 + self.t

    def _app(sites=None, **kw):
        f = _Fake()
        a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime)
        if sites is not None:
            a.sites = clean_sites(sites)
            a.mon = Monitor(a.sites, a.every)
        a.s.update(kw)
        a.hint_until = 0
        return a, f

    def _feed(a, f, i, results, step=120):
        """Feed check results to site i, one per interval. A number is a response time, a tuple (code, error) a failure."""
        for r in results:
            f.t += step
            a.mon.note(i, (True, 200, r, "") if isinstance(r, int) else (False, r[0], 0, r[1]), f.now(), f.mono())

    def _canned(**kw):
        a, f = _app(["https://example.com", "https://www.wikipedia.org", "https://shop.test", "blog.test",
                     "http://nas.local"], **kw)
        for i, base in enumerate((88, 142, 310, 61)):
            f.t = 0.0
            _feed(a, f, i, [base + (k * 37 + i * 11) % 60 for k in range(34)])
        f.t = 0.0
        _feed(a, f, 2, [(503, "")] * 2 + [301, 296, 344])
        f.t = 34 * 120
        _feed(a, f, 4, [(0, "NO DNS")] * 2, 0)
        return a, f

    def previews():
        a, f = _canned()
        one = a.snapshot()
        b, g = _canned(detail=True, sel=2)
        two = b.snapshot()
        c, h = _canned()
        h.t = 34 * 120
        _feed(c, h, 1, [(503, ""), (503, "")])
        three = c.snapshot()
        return [("1_list.png", one), ("2_detail.png", two), ("3_alert.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("sites setting", clean_sites(["https://example.com", " http://www.Example.org/path?q=1 ", "example.net:8080",
                                            "ftp://example.com", "file:///etc/passwd", "javascript:alert(1)", "https://",
                                            "https://user:pw" + "@example.com", "http://[::1", "https://a b.com", 7, None, "",
                                            "https://example.com", "http://exa\tmple.com", "https://ex.com:99999",
                                            "https://b\u00fccher.example", "HTTPS://UPPER.EXAMPLE", "www.", "x" * 400]),
              [("https://example.com", "EXAMPLE.COM"), ("http://www.Example.org/path?q=1", "EXAMPLE.ORG"),
               ("https://example.net:8080", "EXAMPLE.NET:8080"), ("HTTPS://UPPER.EXAMPLE", "UPPER.EXAMPLE"),
               ("https://www.", "WWW.")])
        check("bad setting falls back to the defaults", (clean_sites("https://x.com"), clean_sites([]) == clean_sites(None),
                                                         len(clean_sites(["https://s%d.example" % i for i in range(40)]))),
              ([("https://example.com", "EXAMPLE.COM"), ("https://www.wikipedia.org", "WIKIPEDIA.ORG")], True, MAX_SITES))
        check("what counts as up", [is_up(c) for c in (200, 204, 301, 399, 400, 401, 403, 404, 500, 503, 0, None, "200")],
              [True, True, True, True, False, True, True, False, False, False, False, False, False])
        class Fail(Exception):
            def __init__(self, reason=None):
                self.reason = reason
        check("error words", [error_word(TimeoutError()), error_word(Fail(TimeoutError("timed out"))),
                              error_word(Fail("[Errno 11001] getaddrinfo failed")), error_word(ConnectionRefusedError()),
                              error_word(Fail("CERTIFICATE_VERIFY_FAILED")), error_word(ConnectionResetError()),
                              error_word(ValueError("odd")), error_word(Fail())],
              ["TIMEOUT", "TIMEOUT", "NO DNS", "REFUSED", "BAD TLS", "RESET", "ERROR", "ERROR"])
        for bad in ("", "nonsense", "http://", "file:///etc/hosts", "http://[::1", "https://exa mple.com", "mailto:a" + "@b.c"):
            r = probe(bad, 0.01)
            check("probe never raises: %r" % bad, (r[0], r[1], isinstance(r[3], str) and r[3] != ""), (False, 0, True))
        check("uptime text", [uptime(0, 0), uptime(5, 5), uptime(199, 200), uptime(9999, 10000), uptime(1, 3), uptime(0, 4)],
              ["--", "100%", "99.5%", "99.9%", "33.3%", "0.0%"])
        check("interval text", [every_text(120), every_text(30), every_text(90), every_text(3600)],
              ["EVERY 2 MIN", "EVERY 30 S", "EVERY 90 S", "EVERY 60 MIN"])
        check("bar heights", bars([100, 50, -1, 0]), [12, 7, -1, 3])
        check("no bars yet", (bars([]), bars([-1, -1])), ([], [-1, -1]))
        # the rule for going down
        t = new_track()
        check("first failure: no verdict", (record(t, False, 0, 0, "TIMEOUT", 1.0), t["state"], status_of(t)),
              (False, None, ("warn", "CHECK")))
        check("second failure: down, but it was never up, so no alert", (record(t, False, 0, 0, "TIMEOUT", 2.0), t["state"],
                                                                          t["changed"], status_of(t)),
              (False, False, 2.0, ("down", "DOWN")))
        check("it comes up", (record(t, True, 200, 87, "", 3.0), t["state"], t["changed"], status_of(t)),
              (False, True, 3.0, ("up", "87")))
        check("a single blip does not alert", (record(t, False, 502, 0, "", 4.0), t["state"], t["changed"], status_of(t), why(t)),
              (False, True, 3.0, ("warn", "CHECK"), "HTTP 502"))
        check("and is forgotten", (record(t, True, 200, 90, "", 5.0), t["fails"], t["changed"]), (False, 0, 3.0))
        record(t, False, 0, 0, "NO DNS", 6.0)
        check("two failures in a row alert", (record(t, False, 0, 0, "NO DNS", 7.0), t["state"], t["changed"], why(t)),
              (True, False, 7.0, "NO DNS"))
        check("staying down does not alert again", (record(t, False, 0, 0, "NO DNS", 8.0), t["changed"]), (False, 7.0))
        check("counts", (t["total"], t["good"], t["res"], uptime(t["good"], t["total"])),
              (8, 2, [-1, -1, 87, -1, 90, -1, -1, -1], "25.0%"))
        for i in range(50):
            record(t, True, 200, i, "", 9.0 + i)
        check("only the last 30 results are kept", (len(t["res"]), t["res"][-1], t["total"]), (KEEP, 49, 58))
        check("nothing checked yet", (status_of(new_track()), why(new_track())), (("wait", "--"), "--"))
        # the app: list, selection, detail
        a, f = _canned()
        v = a.snapshot()
        check("list", (v["detail"], v["alert"], len(v["rows"]), v["rows"][0], v["rows"][4], v["up"], v["down"], v["n"], v["every"],
                       v["pages"]),
              (False, False, 5, ("EXAMPLE.COM", "up", "109", True), ("NAS.LOCAL", "down", "DOWN", False), 4, 1, 5,
               "EVERY 2 MIN", 1))
        check("never up, so no attention", attention(v), False)
        a.on_key("F10")
        check("F10 wraps to the last site", a.s["sel"], 4)
        a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F11")
        d = a.snapshot()
        check("F11 detail", (d["detail"], d["host"], d["kind"], d["uptime"], d["total"], len(d["bars"]), d["bars"][-5:-3],
                             d["why"], d["ms"], d["since"], d["pos"]),
              (True, "SHOP.TEST", "up", "94.9%", 39, 30, [-1, -1], "HTTP 200", "344 MS", "UP SINCE 00:06", "3/5"))
        a.on_key("F8")
        check("other keys change nothing", (a.s["sel"], a.s["detail"]), (2, True))
        # attention
        f.t = 5000
        _feed(a, f, 1, [(503, "")])
        check("one failure: no attention", (attention(a.snapshot()), a.snapshot()["detail"]), (False, True))
        _feed(a, f, 1, [(503, "")])
        al = a.snapshot()
        check("second failure: attention", (attention(al), al["host"], al["why"], al["since"]),
              (True, "WIKIPEDIA.ORG", "HTTP 503", "01:27"))
        f.t += ALERT_S - 1
        check("still there just under a minute later", attention(a.snapshot()), True)
        f.t += 2
        check("gone after a minute", attention(a.snapshot()), False)
        _feed(a, f, 1, [(503, "")])
        check("no second alert while it stays down", attention(a.snapshot()), False)
        _feed(a, f, 1, [150, (0, "TIMEOUT"), (0, "TIMEOUT")])
        check("up and down again alerts again", (attention(a.snapshot()), a.snapshot()["why"]), (True, "TIMEOUT"))
        a.on_key("F9")
        check("any key cancels and does nothing else", (attention(a.snapshot()), a.s["sel"], a.s["detail"]), (False, 2, True))
        a.on_key("F9")
        check("the next key works again", a.s["sel"], 3)
        _feed(a, f, 0, [(500, ""), (500, "")])
        check("another site alerts", (attention(a.snapshot()), a.snapshot()["host"]), (True, "EXAMPLE.COM"))
        _feed(a, f, 0, [95])
        check("recovery ends the alert", attention(a.snapshot()), False)
        b, g = _app(["https://s%d.example" % i for i in range(7)], sel=6)
        m = b.snapshot()
        check("second list page, nothing checked", (m["page"], m["pages"], m["rows"], m["up"], m["down"]),
              (2, 2, [("S5.EXAMPLE", "wait", "--", False), ("S6.EXAMPLE", "wait", "--", True)], 0, 0))
        check("interval limits", (App(persist=False).every, clamp_every(5), clamp_every(10 ** 6), clamp_every(300)),
              (120, 30, 3600, 300))
        b.s["detail"] = True
        w = b.snapshot()
        check("detail before the first check", (w["kind"], w["uptime"], w["bars"], w["since"], w["why"]),
              ("wait", "--", [], "", "--"))
        check("odd times do not crash the clock", a.clock(1e30), "--:--")
        long, _ = _app(["https://a-very-long-subdomain.of-a-very-long-domain-name.example.com:8443"])
        for _, sn in previews() + [("", v), ("", d), ("", al), ("", m), ("", w), ("", dict(v, hint=True)), ("", dict(d, hint=True)),
                                   ("", dict(m, hint=True)), ("", dict(d, kind="down", why="BAD TLS", ms="")),
                                   ("", dict(d, kind="warn")), ("", long.snapshot()), ("", dict(al, host=long.sites[0][1])),
                                   ("", dict(long.snapshot(), up=1))]:
            render(sn)
        long.s["detail"] = True
        render(long.snapshot())
        print("sitemonitor sim:", "ok" if ok else "FAILED")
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
    {'id': 'rain',
     'name': {'zh': '降雨預報', 'en': 'Rain Next 2 Hours'},
     'group': 'weather',
     'default': False,
     'alert': {'zh': '目前沒下雨，但 15 分鐘內即將下雨', 'en': 'It is dry now and rain starts within 15 minutes', 'on': True}},
    {'id': 'tempgraph', 'name': {'zh': '24 小時溫度曲線', 'en': '24-Hour Temperature'}, 'group': 'weather', 'default': False},
    {'id': 'airquality', 'name': {'zh': '空氣品質', 'en': 'Air Quality'}, 'group': 'weather', 'default': False},
    {'id': 'uv', 'name': {'zh': '紫外線指數', 'en': 'UV Index'}, 'group': 'weather', 'default': False},
    {'id': 'earthquakes',
     'name': {'zh': '全球地震', 'en': 'Earthquakes'},
     'group': 'info',
     'default': False,
     'alert': {'zh': '出現新的規模 6 以上地震', 'en': 'A new earthquake of magnitude 6 or more is reported', 'on': True}},
    {'id': 'worldnews', 'name': {'zh': 'BBC 國際新聞', 'en': 'World News'}, 'group': 'info', 'default': False},
    {'id': 'onthisday', 'name': {'zh': '歷史上的今天', 'en': 'On This Day'}, 'group': 'info', 'default': False},
    {'id': 'holidays', 'name': {'zh': '國定假日', 'en': 'Public Holidays'}, 'group': 'time', 'default': False},
    {'id': 'iss', 'name': {'zh': '國際太空站位置', 'en': 'ISS Tracker'}, 'group': 'info', 'default': False},
    {'id': 'launches',
     'name': {'zh': '火箭發射倒數', 'en': 'Rocket Launches'},
     'group': 'info',
     'default': False,
     'alert': {'zh': '已確認的火箭發射前最後 60 秒', 'en': 'The last 60 seconds before a confirmed rocket launch', 'on': False}},
    {'id': 'flights', 'name': {'zh': '頭頂航班', 'en': 'Flights Overhead'}, 'group': 'info', 'default': False},
    {'id': 'commodities', 'name': {'zh': '原物料行情', 'en': 'Commodities'}, 'group': 'finance', 'default': False},
    {'id': 'feargreed', 'name': {'zh': '加密貨幣恐懼貪婪指數', 'en': 'Crypto Fear & Greed'}, 'group': 'finance', 'default': False},
    {'id': 'livescores', 'name': {'zh': '即時比分', 'en': 'Live Scores'}, 'group': 'info', 'default': False},
    {'id': 'standings', 'name': {'zh': '聯賽排名', 'en': 'League Standings'}, 'group': 'info', 'default': False},
    {'id': 'f1', 'name': {'zh': 'F1 賽程與積分', 'en': 'Formula 1'}, 'group': 'info', 'default': False},
    {'id': 'steam', 'name': {'zh': 'Steam 線上人數', 'en': 'Steam Players'}, 'group': 'info', 'default': False},
    {'id': 'github', 'name': {'zh': 'GitHub 星數', 'en': 'GitHub Stars'}, 'group': 'dev', 'default': False},
    {'id': 'cistatus',
     'name': {'zh': 'CI 狀態', 'en': 'CI Status'},
     'group': 'dev',
     'default': False,
     'alert': {'zh': '專案最新的 GitHub Actions 執行由成功變為失敗',
               'en': "A repository's latest GitHub Actions run goes from passing to failing",
               'on': True}},
    {'id': 'packages', 'name': {'zh': '套件下載量', 'en': 'Package Downloads'}, 'group': 'dev', 'default': False},
    {'id': 'sitemonitor',
     'name': {'zh': '網站監測', 'en': 'Site Monitor'},
     'group': 'dev',
     'default': False,
     'alert': {'zh': '原本正常的網站連續兩次檢查失敗', 'en': 'A site that was up fails two checks in a row', 'on': True}},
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
    "rain": _page_rain,
    "tempgraph": _page_tempgraph,
    "airquality": _page_airquality,
    "uv": _page_uv,
    "earthquakes": _page_earthquakes,
    "worldnews": _page_worldnews,
    "onthisday": _page_onthisday,
    "holidays": _page_holidays,
    "iss": _page_iss,
    "launches": _page_launches,
    "flights": _page_flights,
    "commodities": _page_commodities,
    "feargreed": _page_feargreed,
    "livescores": _page_livescores,
    "standings": _page_standings,
    "f1": _page_f1,
    "steam": _page_steam,
    "github": _page_github,
    "cistatus": _page_cistatus,
    "packages": _page_packages,
    "sitemonitor": _page_sitemonitor,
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
