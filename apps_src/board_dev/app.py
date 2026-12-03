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
  INS next page   INS+LEFT/RIGHT page back/forward   INS+UP pin / resume   INS+ENTER, INS+1/2/3 the page's keys
  (spare keys: F6 pin / resume   F7 previous page   F8 next page   F9-F11 the page's keys)
  F9 F10 F11 belong to the page on screen (see that page's own description)   F12 quit
After you press a key the page stays for 30 seconds before the rotation continues.
A page that fails is skipped; the others keep running.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, collections, contextlib, datetime, io, json, math, os, queue, re, struct, subprocess, sys, tempfile
import threading, time, unicodedata, urllib.error, urllib.parse, urllib.request, zlib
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
APP = "board_dev"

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

def _page_github():
    APP = "github"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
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
    def hint_text():
        return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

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
                footer(cv, hint_text())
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
        footer(cv, hint_text() if s["hint"] else s["pushed"] or "API.GITHUB.COM", GRAY1 if s["hint"] else LABEL2)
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
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11"}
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

    def move_hint(what):
        """The keys that move between repositories: INS+1/2 PICK inside the carousel, else the next key alone (INS NEXT)."""
        nxt, back = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
        return nxt + "/" + back[4:] + " PICK" if nxt[:4] == back[:4] == "INS+" else nxt + " " + what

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
                footer(cv, "%s  %s ONE" % (move_hint("NEXT"), ins_label("F11", INS_KEYS)))
            return cv
        hint = "%s  %s LIST" % (move_hint("NEXT"), ins_label("F11", INS_KEYS))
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
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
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

    def hint_text():
        """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
        return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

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
            footer(cv, hint_text() if s["hint"] else s["pos"])
            return cv
        size = fit_size(s["week"], R - L - smooth_width("DOWNLOADS", 7) - 5, range(20, 11, -1), 0.17)
        draw_smooth(cv, s["week"], L, 35 - size, size, LABEL, 0.17)
        rsmooth(cv, "OLD" if s["old"] else "DOWNLOADS", R, 18, 7, SYS_ORANGE if s["old"] else LABEL2)
        rsmooth(cv, "A WEEK", R, 28, 7, LABEL2)
        half = (X1 - X0 - 3) // 2
        _cell(cv, X0 + 1, half, "DAY", s["day"])
        _cell(cv, X1 - half, half, "MONTH", s["month"])
        if s["hint"]:
            footer(cv, hint_text())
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
    INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+UP": "F10", "INS+RIGHT": "F9", "INS+LEFT": "F10",
                "INS+3": "F11", "INS+ENTER": "F11", "INS+BACKSPACE": None}      # used when it runs on its own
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
                footer(cv, "%s SITE  %s LIST" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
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
            footer(cv, "%s SITE %s DETAIL" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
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

def _page_typingstats():
    APP = "typingstats"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS+3": "F11", "INS+BACKSPACE": "F11"}       # on its own; INS+3 first so the hint fits
    CONFIRM_S, KEEP = 5, 8
    TAPS = [0, 0]                  # [keys, typing characters] since the start: two counters, written only by the hook

    def kind(vk):
        """0 = not counted (modifiers, function keys), 1 = a key, 2 = a key that types a character."""
        if vk in (0x10, 0x11, 0x12, 0x14, 0x5B, 0x5C, 0x5D) or 0x70 <= vk <= 0x87 or 0xA0 <= vk <= 0xA5 or not 8 <= vk <= 0xFE:
            return 0
        return 2 if vk == 0x20 or 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A or 0x60 <= vk <= 0x6F or 0xBA <= vk <= 0xC0 \
            or 0xDB <= vk <= 0xDF or vk == 0xE2 else 1

    def watch_key(vk):
        """Called by the keyboard hook for every key press. Counts, and forgets the key."""
        k = kind(vk)
        if k:
            TAPS[0] += 1
            if k == 2:
                TAPS[1] += 1

    def local_day(t):
        try:
            return datetime.date.fromtimestamp(t).isoformat()
        except (OverflowError, OSError, ValueError):
            return "1970-01-01"

    def is_day(s):
        try:
            return isinstance(s, str) and datetime.date.fromisoformat(s).isoformat() == s
        except ValueError:
            return False

    def clean(d):
        """Saved data -> ({day: [keys, characters, peak wpm]}, view)."""
        d = d if isinstance(d, dict) else {}
        days = {}
        if isinstance(d.get("days"), dict):
            for k, v in d["days"].items():
                if is_day(k) and isinstance(v, list) and len(v) == 3 and all(type(n) is int and 0 <= n < 10 ** 8 for n in v):
                    days[k] = [v[0], min(v[1], v[0]), min(v[2], 400)]
        return days, 1 if d.get("view") == 1 else 0

    def week(days, today):
        """[(weekday letter, keys)] for the seven days ending today, oldest first."""
        d0 = datetime.date.fromisoformat(today)
        out = []
        for back in range(6, -1, -1):
            d = d0 - datetime.timedelta(days=back)
            out.append(("MTWTFSS"[d.weekday()], days.get(d.isoformat(), [0, 0, 0])[0]))
        return out

    class App:
        def __init__(self, now=time.time, mono=time.monotonic, taps=None, day=local_day, persist=True, saved=None):
            self.now, self.mono, self.day_of, self.persist = now, mono, day, persist
            self.taps = taps or (lambda: (TAPS[0], TAPS[1]))
            d = {"days": {}, "view": 0}
            self.days, self.view = clean(saved if saved is not None else load_settings(d) if persist else d)
            m = mono()
            self.base = tuple(self.taps())                         # only what is typed from now on counts
            self.buckets = collections.deque()                     # [second, characters typed in it], the last minute
            self.day, self.dirty, self.saved_at = "", False, m
            self.armed_until, self.hint_until = 0.0, m + 8
            self._tick()
        def start(self): pass
        def stop(self):
            self._save()
        def state(self):
            return {"days": {k: list(v) for k, v in self.days.items()}, "view": self.view}
        def _save(self):
            self.saved_at, self.dirty = self.mono(), False
            if self.persist:
                save_settings(self.state())
        def _speeds(self, sec):
            """(wpm over the last 10 s, wpm over the last 60 s); five characters make a word."""
            while self.buckets and self.buckets[0][0] <= sec - 60:
                self.buckets.popleft()
            c10 = sum(n for t, n in self.buckets if t > sec - 10)
            return int(c10 * 6 / 5.0 + 0.5), int(sum(n for _, n in self.buckets) / 5.0 + 0.5)
        def _tick(self):
            m = self.mono()
            day = self.day_of(self.now())
            if day != self.day and is_day(day):
                self.day = day
                lo = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP - 1)).isoformat()
                self.days = {k: v for k, v in self.days.items() if lo <= k <= day}
                self.dirty = True
            try:
                cur = tuple(self.taps())
            except Exception:
                cur = self.base
            dk, dc = cur[0] - self.base[0], cur[1] - self.base[1]
            self.base = cur
            sec = int(m)
            if dk > 0 and dc >= 0 and self.day:                    # a counter that went backwards is only a new baseline
                row = self.days.setdefault(self.day, [0, 0, 0])
                row[0] += dk; row[1] += dc
                if dc:
                    if self.buckets and self.buckets[-1][0] == sec:
                        self.buckets[-1][1] += dc
                    else:
                        self.buckets.append([sec, dc])
                self.dirty = True
            w10, w60 = self._speeds(sec)
            if self.day and w60 > self.days.get(self.day, [0, 0, 0])[2]:
                self.days.setdefault(self.day, [0, 0, 0])[2] = min(w60, 400)
                self.dirty = True
            if self.dirty and m - self.saved_at >= 30:
                self._save()
            return w10, w60
        def on_key(self, key):
            self._tick()
            m = self.mono()
            armed, self.armed_until = m < self.armed_until, 0.0    # any key but the confirming F11 calls the reset off
            if key == "F9":
                self.view = 1 - self.view
            elif key == "F11":
                if armed:
                    self.days.pop(self.day, None)
                    self.buckets.clear()
                else:
                    self.armed_until = m + CONFIRM_S
            self.hint_until = m + 5
            self._save()
        def snapshot(self):
            w10, w60 = self._tick()
            m = self.mono()
            keys, chars, peak = self.days.get(self.day, [0, 0, 0])
            wk = week(self.days, self.day) if self.day else [("-", 0)] * 7
            used = [v for _, v in wk if v > 0]
            return dict(view=self.view, wpm=w10, wpm60=w60, peak=peak, keys=keys, words=chars // 5, week=wk,
                        avg=sum(used) // len(used) if used else 0, armed=m < self.armed_until, hint=m < self.hint_until)

    ACCENT = SYS_ORANGE

    def num(n):
        return "{:,}".format(n) if n < 1000000 else "%.1fM" % (n / 1e6)

    def render(s):
        cv = Canvas()
        if s["view"] == 0:
            header(cv, "TYPING", ACCENT, "COUNTS ONLY", GRAY2)
            live = s["wpm"] > 0
            big = "%d" % s["wpm"]
            draw_smooth(cv, big, L + 1, 16, 28, LABEL if live else GRAY2, 0.16)
            draw_smooth(cv, "WPM", L + 5 + smooth_width(big, 28, 0.16), 37, 7, ACCENT if live else GRAY2, 0.17)
            for y, cap, v in ((13, "1 MIN", s["wpm60"]), (32, "PEAK", s["peak"])):
                rsmooth(cv, cap, R, y, 7, LABEL2, 0.15)
                rsmooth(cv, "%d" % v, R, y + 9, 8, LABEL if v else GRAY2, 0.17)
            cv.rrect(X0 + 1, 52, X1 - X0 - 1, 22, 5, GRAY6)
            for cx, cap, v in ((X0 + 31, "KEYS", s["keys"]), (X0 + 89, "WORDS", s["words"])):
                csmooth(cv, cap, 54, 7, LABEL2, 0.15, cx)
                csmooth(cv, num(v), 64, 8, LABEL, 0.17, cx)
        else:
            header(cv, "TYPING", ACCENT, "7 DAYS")
            draw_smooth(cv, "AVG " + num(s["avg"]), L, 14, 8, LABEL, 0.16)
            rsmooth(cv, "KEYS", R, 14, 8, LABEL2, 0.15)
            top = max([v for _, v in s["week"]] + [100])           # an empty week still has a scale
            y0, y1, x = 26, 64, CX - 54
            for i, (c, v) in enumerate(s["week"]):
                bx = x + i * 16
                cv.rrect(bx, y0, 12, y1 - y0, 3, GRAY6)
                if v > 0:
                    h = max(4, int((y1 - y0) * v / float(top) + 0.5))
                    cv.rrect(bx, y1 - h, 12, h, 3, ACCENT if i == 6 else GRAY2)
                csmooth(cv, c, 67, 7, LABEL if i == 6 else LABEL2, 0.16, bx + 6)
        if s["armed"]:
            footer(cv, "RESET TODAY? " + ins_label("F11", INS_KEYS), SYS_ORANGE)
        elif s["hint"]:
            footer(cv, "%s %s %s RESET" % (ins_label("F9", INS_KEYS), "WEEK" if s["view"] == 0 else "DAY", ins_label("F11", INS_KEYS)))
        elif s["view"] == 0:
            footer(cv, "NO TEXT IS RECORDED", GRAY2)
        return cv

    class Fake:
        """Clocks and a key counter for previews and checks; days are cut in UTC (day 20789 = 2026-12-02, a Wednesday)."""
        def __init__(self, hour=9.0):
            self.t, self.m, self.keys, self.chars, self.a = 20789 * 86400 + hour * 3600, 500.0, 0, 0, None
        def day(self, t):
            return datetime.date.fromordinal(719163 + int(t // 86400)).isoformat()
        def type(self, secs, cps, other=0):
            """Type cps characters (and `other` control keys) a second for secs seconds; the app looks once a second."""
            for _ in range(int(secs)):
                self.keys += cps + other; self.chars += cps
                self.t += 1; self.m += 1
                self.a.snapshot()
            return self.a.snapshot()
        def app(self, saved=None):
            self.a = App(lambda: self.t, lambda: self.m, lambda: (self.keys, self.chars), self.day, persist=False, saved=saved)
            return self.a

    SAMPLE = {"2026-11-26": [9120, 8100, 71], "2026-11-27": [14380, 12600, 84], "2026-11-28": [2210, 1900, 55],
              "2026-11-30": [11870, 10300, 77], "2026-12-01": [16240, 14100, 81], "2026-12-02": [12480, 10960, 78]}

    def previews():
        f = Fake(15.5)
        a = f.app({"days": {k: list(v) for k, v in SAMPLE.items()}, "view": 0})
        a.hint_until = 0
        f.type(40, 4); f.type(20, 6)                               # a minute of steady typing, faster at the end
        one = a.snapshot()
        a.on_key("F9"); a.hint_until = 0
        two = a.snapshot()
        a.on_key("F9"); f.type(70, 0); a.on_key("F11")             # a pause, then the reset question
        return [("1_typing.png", one), ("2_week.png", two), ("3_reset.png", a.snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # the hook: counting only
        before = list(TAPS)
        for vk in (0x41, 0x5A, 0x31, 0x20, 0xBC, 0x0D, 0x08, 0x10, 0xA0, 0x11, 0x78, 0x7B, 0x5B, 0x25, 0x14):
            watch_key(vk)
        check("letters, digit, space, comma type; Enter, Backspace, arrow are keys; modifiers and F-keys are not counted",
              (TAPS[0] - before[0], TAPS[1] - before[1]), (8, 5))
        check("nothing but two numbers is kept", (len(TAPS), [type(v) for v in TAPS]), (2, [int, int]))
        check("key classes", [kind(v) for v in (0x41, 0x0D, 0x10, 0x70, 0x00, 0xFF, 0x60, 0xDB)], [2, 1, 0, 0, 0, 0, 2, 2])
        f = Fake(); f.keys, f.chars = 5000, 4000                   # typed before the page started: not counted
        a = f.app()
        s = a.snapshot()
        check("fresh start", (s["keys"], s["words"], s["wpm"], s["wpm60"], s["peak"], s["view"], s["armed"], s["hint"]),
              (0, 0, 0, 0, 0, 0, False, True))
        s = f.type(10, 5)
        check("ten seconds at 5 characters a second: 60 wpm now", (s["wpm"], s["wpm60"], s["keys"], s["words"]), (60, 10, 50, 10))
        s = f.type(50, 5)
        check("a full minute: both windows agree, and that is the peak", (s["wpm"], s["wpm60"], s["peak"], s["keys"]),
              (60, 60, 60, 300))
        s = f.type(10, 10, other=2)
        check("a burst shows in the 10 s window first", (s["wpm"], s["wpm60"], s["peak"], s["keys"], s["words"]),
              (120, 70, 70, 420, 80))
        s = f.type(10, 0)
        check("ten seconds of silence: now 0", (s["wpm"], s["wpm60"], s["peak"]), (0, 60, 70))
        s = f.type(60, 0)
        check("a minute of silence: both 0, the peak stays", (s["wpm"], s["wpm60"], s["peak"], s["keys"]), (0, 0, 70, 420))
        s = f.type(5, 0, other=3)
        check("control keys count as keys, not as words", (s["keys"], s["words"], s["wpm"]), (435, 80, 0))
        f.keys, f.chars = 3, 1
        s = a.snapshot()
        check("a counter that starts again is a new baseline, not a negative count", (s["keys"], a.base), (435, (3, 1)))
        # keys
        a.on_key("F9")
        check("F9 shows the week", (a.snapshot()["view"], a.snapshot()["week"][-1]), (1, ("W", 435)))
        a.on_key("F9"); a.on_key("F11")
        s = a.snapshot()
        check("F11 asks first", (s["armed"], s["keys"]), (True, 435))
        a.on_key("F9")
        check("another key calls the reset off", (a.snapshot()["armed"], a.snapshot()["keys"]), (False, 435))
        a.on_key("F9"); a.on_key("F11"); f.type(6, 0); a.on_key("F11")
        check("the question times out, so this F11 only asks again", (a.snapshot()["armed"], a.snapshot()["keys"]), (True, 435))
        a.on_key("F11")
        s = a.snapshot()
        check("the second F11 clears today", (s["armed"], s["keys"], s["words"], s["peak"], s["wpm60"]), (False, 0, 0, 0, 0))
        # days
        f = Fake(23.99); a = f.app({"days": {"2026-12-01": [900, 800, 40], "2026-11-20": [5, 5, 5]}, "view": 0})
        check("old days are dropped on start", sorted(a.days), ["2026-12-01"])
        f.type(30, 5); s = f.type(30, 5)
        check("typing across midnight is split between the days",
              (a.days["2026-12-02"][:2], a.days["2026-12-03"][:2], a.day, s["keys"]), ([175, 175], [125, 125], "2026-12-03", 125))
        check("the week and its average", ([v for _, v in s["week"]][-3:], s["avg"]), ([900, 175, 125], 400))
        st = json.loads(json.dumps(a.state()))
        check("only numbers per day are saved", (sorted(st), sorted(st["days"]), all(len(v) == 3 for v in st["days"].values())),
              (["days", "view"], ["2026-12-01", "2026-12-02", "2026-12-03"], True))
        b = f.app(st)
        check("a restart keeps today's count", b.snapshot()["keys"], 125)
        f.t += 9 * 86400
        check("after more than a week nothing old is left", (b.snapshot()["keys"], sorted(b.days)), (0, []))
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], {}, {"days": 5, "view": "x"},
                                  {"days": {"x": [1, 1, 1], "2026-12-02": [1, 2], "2026-12-01": [1, -1, 0],
                                            "2026-11-30": [1.5, 1, 1], "2026-11-29": "abc"}})], [({}, 0)] * 5)
        check("a good save is kept, impossible values cut", clean({"days": {"2026-12-02": [10, 50, 999]}, "view": 1}),
              ({"2026-12-02": [10, 10, 400]}, 1))
        def boom():
            raise OSError("no counter")
        c = App(lambda: f.t, lambda: f.m, lambda: (0, 0), f.day, persist=False)
        c.taps = boom
        check("a failing counter is survived", c.snapshot()["keys"], 0)
        check("numbers", (num(0), num(12480), num(2500000)), ("0", "12,480", "2.5M"))
        check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
        d = App(persist=False)
        check("without arguments", (d.snapshot()["keys"], d.snapshot()["view"]), (0, 0))
        render(d.snapshot())
        for view in (0, 1):
            for sn in (s, dict(s, hint=True), dict(s, armed=True), dict(s, wpm=0, wpm60=0, peak=0, keys=0, words=0),
                       dict(s, wpm=240, wpm60=188, peak=400, keys=99999999, words=19999999, avg=99999999,
                            week=[("M", 99999999)] * 7), dict(s, week=[("-", 0)] * 7, avg=0)):
                render(dict(sn, view=view))
        for _, sn in previews():
            render(sn)
        print("typingstats sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_worktimer():
    APP = "worktimer"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F10", "INS+ENTER": "F10", "INS+RIGHT": "F9"}   # used when it runs on its own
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
            footer(cv, "RESET TODAY? " + ins_label("F11", INS_KEYS), SYS_ORANGE)
        elif s["hint"] == 1:
            footer(cv, "%s NEXT  %s %s" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), "STOP" if on else "START"))
        elif s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + (" RESET TODAY" if on or t else " NEXT LABEL"))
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

def _page_focustree():
    APP = "focustree"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+T": "F10", "INS+DEL": "F11"}    # T: session time, DEL (twice): give up
    LENGTHS = (15, 25, 45, 60)
    ALERT_S, CONFIRM_S, LATE_S, ROW = 60, 5, 120, 8   # LATE_S: a session that ended longer ago finishes without a call

    def local_day(t):
        try:
            return datetime.date.fromtimestamp(t).isoformat()
        except (OverflowError, OSError, ValueError):
            return "1970-01-01"

    def clean(d):
        """Saved data -> (length, day, trees today, trees in all, start of the running session, its minutes or 0)."""
        d = d if isinstance(d, dict) else {}
        def count(v):
            return v if type(v) is int and 0 <= v < 10 ** 6 else 0
        mins = d["len"] if type(d.get("len")) is int and d["len"] in LENGTHS else 25
        run = d["run"] if type(d.get("run")) is int and d["run"] in LENGTHS else 0
        t0 = float(d["t0"]) if type(d.get("t0")) in (int, float) and 1 <= d["t0"] <= 1e11 else 0.0
        if not t0 or not run:
            run, t0 = 0, 0.0
        today = count(d.get("today"))
        return mins, d["day"] if isinstance(d.get("day"), str) else "", today, max(today, count(d.get("total"))), t0, run

    class App:
        def __init__(self, now=time.time, mono=time.monotonic, day=local_day, persist=True, saved=None, sound=None):
            self.now, self.mono, self.day_of, self.persist, self.sound = now, mono, day, persist, sound
            d = {"len": 25, "day": "", "today": 0, "total": 0, "t0": 0.0, "run": 0}
            self.len, self.day, self.today, self.total, self.t0, self.run = clean(
                saved if saved is not None else load_settings(d) if persist else d)
            m = mono()
            self.show, self.show_until, self.alert_until = "", 0.0, 0.0    # "done" / "dead": the screen after a session
            self.lost, self.armed_until, self.hint_until = (0, 0), 0.0, m + 8
            self._tick()
        def start(self):
            if self.sound is None:
                self.sound = beep
        def stop(self): pass
        def state(self):
            return {"len": self.len, "day": self.day, "today": self.today, "total": self.total, "t0": float(self.t0),
                    "run": self.run}
        def _save(self):
            if self.persist:
                save_settings(self.state())
        def _tick(self):
            t, m = self.now(), self.mono()
            day = self.day_of(t)
            if day != self.day:
                self.day, self.today = day, 0
                self._save()
            if self.run:
                if t < self.t0:                                    # the clock was set back: the session starts over
                    self.t0 = t
                elif t >= self.t0 + self.run * 60:
                    late = t - (self.t0 + self.run * 60)
                    self.lost, self.run = (self.run, self.run), 0
                    self.today, self.total = self.today + 1, self.total + 1
                    if late < LATE_S:                              # finished just now: show it and ask for attention
                        self.show, self.show_until, self.alert_until = "done", m + ALERT_S, m + ALERT_S
                        if self.sound:
                            self.sound((660, 120), (880, 120), (1320, 260))
                    self._save()
            if self.show == "done" and m >= self.show_until:
                self.show = ""
        def on_key(self, key):
            self._tick()
            t, m = self.now(), self.mono()
            armed, self.armed_until = m < self.armed_until, 0.0    # any key but the confirming F11 calls it off
            self.alert_until = 0.0
            if self.show:                                          # any key puts the finished or withered tree away
                self.show = ""
            elif self.run:
                if key == "F11":
                    if armed:
                        self.lost, self.run = (int(t - self.t0) // 60, self.run), 0
                        self.show = "dead"
                    else:
                        self.armed_until = m + CONFIRM_S
            elif key == "F9":
                self.run, self.t0 = self.len, t
            elif key == "F10":
                self.len = LENGTHS[(LENGTHS.index(self.len) + 1) % len(LENGTHS)]
            self.hint_until = m + 5
            self._save()
        def snapshot(self):
            self._tick()
            t, m = self.now(), self.mono()
            view = self.show or ("grow" if self.run else "idle")
            mins = self.run if self.run else self.lost[1] if self.show else self.len
            left = max(0, int(math.ceil(self.t0 + self.run * 60 - t))) if self.run else 0
            gone = self.run * 60 - left if self.run else 0         # whole seconds, so that the stages change on the dot
            return dict(view=view, mins=mins, left=left, pct=gone * 100 // (mins * 60),
                        stage=5 if view == "done" else min(4, gone * 5 // (mins * 60)),
                        at=self.lost[0] if self.show == "dead" else 0, today=self.today, total=self.total,
                        armed=m < self.armed_until, alert=view == "done" and m < self.alert_until, hint=m < self.hint_until)

    def attention(s):
        """Inside the carousel: come to the front when a tree is fully grown, for at most a minute or until a key."""
        return bool(s.get("alert"))

    ACCENT = SYS_GREEN
    LEAF, LEAF2, BARK, SOIL = (48, 209, 88), (36, 150, 66), (150, 100, 60), (70, 50, 34)
    DEADLEAF, DEADBARK = (150, 116, 60), (140, 122, 104)

    def draw_tree(cv, cx, base, stage, dead=False):
        """The tree at one of six stages (0 seed .. 5 fully grown) standing on `base`; withered when dead."""
        bark, leaf, leaf2 = (DEADBARK, DEADLEAF, DEADLEAF) if dead else (BARK, LEAF, LEAF2)
        cv.rrect(cx - 17, base, 34, 3, 1.5, SOIL)
        if stage <= 0:
            cv.dot(cx, base - 1.5, 2.2, bark)
            return
        h = (0, 7, 14, 18, 22, 25)[stage]                          # trunk height
        r = (0, 0, 4.5, 7.5, 10.5, 12.5)[stage]                    # crown radius
        if dead:                                                   # a bent bare stem, a branch or two, leaves on the ground
            top = (cx + 4, base - h * 0.8)
            cv.polyline([(cx, base), (cx - 1, base - h * 0.45), top], 2.0 if stage > 2 else 1.5, bark)
            if stage > 1:
                cv.polyline([(cx - 1, base - h * 0.45), (cx - 6, base - h * 0.7)], 1.3, bark)
                cv.polyline([top, (cx + 9, top[1] - 3)], 1.3, bark)
            for dx in (-11, -5, 8, 13)[:stage + 1]:
                cv.dot(cx + dx, base - 1.2, 1.5, leaf)
            return
        if stage == 1:
            cv.polyline([(cx, base), (cx, base - h)], 1.5, leaf2)
            cv.dot(cx - 3, base - h - 1, 2.4, leaf); cv.dot(cx + 3, base - h - 2, 2.4, leaf)
            return
        w = (0, 0, 2, 4, 5, 6)[stage]
        cv.rrect(cx - w // 2, base - h, w, h + 1, 1.5, bark)
        cy = base - h - r * 0.45
        cv.dot(cx - r * 0.62, cy + r * 0.38, r * 0.72, leaf2); cv.dot(cx + r * 0.62, cy + r * 0.38, r * 0.72, leaf2)
        cv.dot(cx, cy, r, leaf)
        if stage >= 4:
            cv.dot(cx - r * 0.3, cy - r * 0.3, r * 0.42, (110, 232, 136))    # light on the crown
        if stage == 5:
            for dx, dy in ((-0.55, 0.35), (0.45, -0.1), (0.1, 0.6)):
                cv.dot(cx + r * dx, cy + r * dy, 1.6, SYS_RED)

    def small_tree(cv, cx, base, on):
        cv.rect(cx - 1, base - 6, 2, 6, BARK if on else GRAY5)
        cv.dot(cx, base - 10, 5.0, LEAF if on else GRAY6)

    def clock(secs):
        return "%d:%02d" % divmod(secs, 60)

    def render(s):
        cv = Canvas()
        view = s["view"]
        if view == "done" and s["alert"]:                          # the finished tree, as an alert
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            csmooth(cv, "TREE GROWN", 8, 13, BLACK, 0.18)
            csmooth(cv, "%d MIN" % s["mins"], 29, 22, BLACK, 0.17)
            csmooth(cv, "TODAY %d   TOTAL %d" % (s["today"], s["total"]), 60, 7, BLACK, 0.17)
            csmooth(cv, "ANY KEY: OK", 73, 7, BLACK, 0.16)
            return cv
        header(cv, "FOCUS TREE", ACCENT, "%d MIN" % s["mins"])
        if view == "idle":
            n = min(s["today"], ROW)
            for i in range(ROW):                                   # today's row of the forest
                small_tree(cv, CX - 49 + i * 14, 36, i < n)
            cv.rrect(CX - 56, 36, 112, 2, 1, SOIL)
            for x, cap, v in ((X0 + 1, "TODAY", s["today"]), (X0 + 61, "ALL TREES", s["total"])):
                cv.rrect(x, 45, 57, 28, 5, GRAY6)
                csmooth(cv, cap, 48, 7, LABEL2, 0.15, x + 28)
                csmooth(cv, "%d" % v, 59, 10, ACCENT if v else GRAY2, 0.17, x + 28)
            if s["hint"]:
                footer(cv, "%s PLANT  %s TIME" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
            return cv
        dead = view == "dead"
        draw_tree(cv, 50, 68, 4 if dead and s["stage"] > 4 else s["stage"], dead)
        rx = 106
        if view == "grow":
            csmooth(cv, clock(s["left"]), 20, 15, LABEL, 0.17, rx)
            bar(cv, rx - 26, 42, 52, 5, s["pct"] / 100.0, ACCENT, tuple(v // 5 for v in ACCENT))
            csmooth(cv, "GROWING", 53, 7, LABEL2, 0.15, rx)
            if s["armed"]:
                footer(cv, "GIVE UP? %s AGAIN" % ins_label("F11", INS_KEYS), SYS_ORANGE)
            elif s["hint"]:
                footer(cv, ins_label("F11", INS_KEYS) + " TWICE: GIVE UP")
            else:
                footer(cv, "STAY FOCUSED", GRAY2)
        elif dead:
            csmooth(cv, "WITHERED", 22, 9, SYS_ORANGE, 0.17, rx)
            csmooth(cv, "AFTER", 39, 7, LABEL2, 0.15, rx)
            csmooth(cv, "%d MIN" % s["at"], 50, 9, LABEL, 0.17, rx)
            footer(cv, "ANY KEY: NEW START")
        else:                                                      # finished, the alert already answered
            csmooth(cv, "GROWN", 22, 11, ACCENT, 0.17, rx)
            csmooth(cv, "TODAY", 41, 7, LABEL2, 0.15, rx)
            csmooth(cv, "%d" % s["today"], 51, 11, LABEL, 0.17, rx)
            footer(cv, "ANY KEY: OK")
        return cv

    class Fake:
        """Clocks for previews and checks; days are cut at multiples of 86400 s."""
        def __init__(self, hour=9.0):
            self.t, self.m, self.beeps = 20789 * 86400 + hour * 3600, 500.0, []
        def go(self, secs):
            self.t += secs; self.m += secs
        def app(self, saved=None):
            return App(lambda: self.t, lambda: self.m, lambda t: "D%d" % (t // 86400), persist=False, saved=saved,
                       sound=lambda *x: self.beeps.append(x))

    def previews():
        f = Fake(14.0)
        a = f.app({"len": 25, "day": "D20789", "today": 3, "total": 41, "t0": 0.0, "run": 0})
        a.hint_until = 0
        one = a.snapshot()
        a.on_key("F9"); f.go(16 * 60 + 36)
        two = a.snapshot()
        f.go(8 * 60 + 24)
        return [("1_forest.png", one), ("2_growing.png", two), ("3_grown.png", a.snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        f = Fake(); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["view"], s["mins"], s["today"], s["total"], s["alert"], s["hint"]), ("idle", 25, 0, 0, False, True))
        seq = []
        for _ in range(4):
            a.on_key("F10"); seq.append(a.snapshot()["mins"])
        check("F10 cycles the length", seq, [45, 60, 15, 25])
        a.on_key("F11")
        check("F11 with nothing planted does nothing", a.snapshot()["view"], "idle")
        a.on_key("F9")
        s = a.snapshot()
        check("F9 plants: a seed", (s["view"], s["left"], s["stage"], s["pct"], clock(s["left"])), ("grow", 1500, 0, 0, "25:00"))
        a.on_key("F10"); a.on_key("F9")
        check("length and planting are locked while it grows", (a.len, a.snapshot()["left"]), (25, 1500))
        stages = []
        for _ in range(5):
            stages.append(a.snapshot()["stage"]); f.go(300)
        check("it grows through the stages", stages, [0, 1, 2, 3, 4])
        f.go(-1)
        s = a.snapshot()
        check("one second to go", (s["view"], s["left"], s["stage"], s["pct"], attention(s)), ("grow", 1, 4, 99, False))
        f.go(1)
        s = a.snapshot()
        check("grown: counted, and asking for attention", (s["view"], s["stage"], s["today"], s["total"], s["alert"], attention(s)),
              ("done", 5, 1, 1, True, True))
        check("with a sound", len(f.beeps), 1)
        f.go(ALERT_S - 1)
        check("attention lasts", attention(a.snapshot()), True)
        f.go(1)
        s = a.snapshot()
        check("but at most a minute, then back to the forest", (s["view"], s["alert"], s["today"]), ("idle", False, 1))
        a.on_key("F9"); f.go(1500)
        check("the next tree", a.snapshot()["alert"], True)
        a.on_key("F9")
        s = a.snapshot()
        check("any key answers it, and does nothing else", (s["view"], s["alert"], s["today"], a.run), ("idle", False, 2, 0))
        # giving up
        a.on_key("F10"); a.on_key("F9"); f.go(12 * 60 + 30); a.on_key("F11")
        s = a.snapshot()
        check("F11 asks first", (s["view"], s["armed"], s["mins"]), ("grow", True, 45))
        f.go(CONFIRM_S + 1); a.on_key("F11")
        check("the question times out, so this F11 only asks again", (a.snapshot()["view"], a.snapshot()["armed"]), ("grow", True))
        a.on_key("F9"); a.on_key("F11")
        check("another key calls it off", (a.snapshot()["view"], a.snapshot()["armed"]), ("grow", True))
        a.on_key("F11")
        s = a.snapshot()
        check("the second F11 kills the sapling: nothing counted",
              (s["view"], s["at"], s["today"], s["total"], attention(s), s["mins"]),
              ("dead", 12, 2, 2, False, 45))
        f.go(3600)
        check("the withered tree stays", a.snapshot()["view"], "dead")
        a.on_key("F9")
        check("until a key puts it away", (a.snapshot()["view"], a.run), ("idle", 0))
        # the clock and restarts
        a.on_key("F9"); f.go(600)
        st = json.loads(json.dumps(a.state()))
        f.go(300); b = f.app(st)
        s = b.snapshot()
        check("a restart keeps the session", (s["view"], s["left"], s["mins"], s["today"]), ("grow", 1800, 45, 2))
        f.go(1800 + 30)
        s = b.snapshot()
        check("it finishes on time", (s["view"], s["today"], s["alert"]), ("done", 3, True))
        f.go(-30); c = f.app(st); f.go(86400)
        s = c.snapshot()
        check("ended while the PC was off: counted, no call, and the day starts at zero",
              (s["view"], s["today"], s["total"], s["alert"]),
              ("idle", 0, 3, False))
        g = Fake(); d = g.app(st); d.on_key("F9"); g.go(100); g.t -= 7200
        s = d.snapshot()
        check("the clock set back: the session starts over, never a negative time", (s["view"], s["left"], s["pct"]),
              ("grow", 2700, 0))
        f = Fake(23.9); a = f.app({"len": 15, "day": "D20789", "today": 4, "total": 9, "t0": 0.0, "run": 0})
        a.on_key("F9"); f.go(900)
        s = a.snapshot()
        check("a tree finished after midnight belongs to the new day", (s["view"], s["today"], s["total"]), ("done", 1, 10))
        base = (25, "", 0, 0, 0.0, 0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], {}, {"len": 20, "day": 3, "today": -1, "total": "x", "t0": "y", "run": 25},
                                  {"len": True, "run": 33, "t0": 5.0, "today": 2.5, "total": float("nan")})], [base] * 5)
        check("a good save is kept; the total is never below today",
              clean({"len": 60, "day": "D1", "today": 5, "total": 2, "t0": 1e9, "run": 15}), (60, "D1", 5, 5, 1e9, 15))
        check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
        e = App(persist=False)
        check("without arguments", (e.snapshot()["view"], attention(e.snapshot())), ("idle", False))
        render(e.snapshot())
        for view in ("idle", "grow", "done", "dead"):
            for stage in range(6):
                for extra in (dict(), dict(hint=True), dict(armed=True), dict(alert=view == "done"), dict(today=99, total=99999)):
                    render(dict(s, view=view, stage=stage, left=754, pct=20 * stage, at=7, **extra))
        for _, sn in previews():
            render(sn)
        print("focustree sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_clock():
    APP = "clock"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+DOWN": "F11"}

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
                header(cv, "INS VIEW", LABEL2, "INS+> CITY")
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
                csmooth(cv, "INS VIEW  INS+> 12/24H", 48, 7, LABEL2, 0.15)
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

PAGE_META = [
    {'id': 'github', 'name': {'zh': 'GitHub 星數', 'en': 'GitHub Stars'}, 'group': 'dev', 'default': True},
    {'id': 'cistatus',
     'name': {'zh': 'CI 狀態', 'en': 'CI Status'},
     'group': 'dev',
     'default': True,
     'alert': {'zh': '專案最新的 GitHub Actions 執行由成功變為失敗',
               'en': "A repository's latest GitHub Actions run goes from passing to failing",
               'on': True}},
    {'id': 'packages', 'name': {'zh': '套件下載量', 'en': 'Package Downloads'}, 'group': 'dev', 'default': True},
    {'id': 'sitemonitor',
     'name': {'zh': '網站監測', 'en': 'Site Monitor'},
     'group': 'dev',
     'default': True,
     'alert': {'zh': '原本正常的網站連續兩次檢查失敗', 'en': 'A site that was up fails two checks in a row', 'on': True}},
    {'id': 'typingstats', 'name': {'zh': '打字統計', 'en': 'Typing Stats'}, 'group': 'system', 'default': True},
    {'id': 'worktimer', 'name': {'zh': '工時計時', 'en': 'Work Timer'}, 'group': 'focus', 'default': True},
    {'id': 'focustree',
     'name': {'zh': '專注樹', 'en': 'Focus Tree'},
     'group': 'focus',
     'default': True,
     'alert': {'zh': '專注時段完成、樹長成時（最多 60 秒）', 'en': 'A focus session completes (for up to 60 seconds)', 'on': True}},
    {'id': 'clock', 'name': {'zh': '世界時鐘', 'en': 'World Clock'}, 'group': 'time', 'default': True},
]
PAGE_FUNCS = {
    "github": _page_github,
    "cistatus": _page_cistatus,
    "packages": _page_packages,
    "sitemonitor": _page_sitemonitor,
    "typingstats": _page_typingstats,
    "worktimer": _page_worktimer,
    "focustree": _page_focustree,
    "clock": _page_clock,
}

# ---------------------------------------------------------------- the app
KEYS = {0x75: "F6", 0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79, 0x7A)                    # the page on screen decides whether a held key repeats (see on_key)
# hold INS: tap = next page, INS+LEFT/RIGHT = page back/forward, INS+UP = pin, INS+ENTER or INS+1/2/3 = the page's F9/F10/F11
INS_KEYS = {"INS": "F8", "INS+RIGHT": "F8", "INS+LEFT": "F7", "INS+UP": "F6", "INS+ENTER": "F9",
            "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+BACKSPACE": None}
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
    """Three screens for the store, then one thumbnail per page for the settings on the store page. The full
    carousel shows the clock, a page switch and a timer alert; a themed carousel shows its own first pages."""
    if APP == "carousel":
        out = [("1_clock.png", dict(page="clock", s=_first("clock"), toast=None, err="")),
               ("2_switch.png", dict(page="weathernow", s=_first("weathernow"), toast=("WEATHER NOW", "3/4", False), err="")),
               ("3_alert.png", dict(page="timer", s=_first("timer", 2), toast=None, err=""))]
    else:
        a, b = PAGE_IDS[0], PAGE_IDS[1]
        c = next((m["id"] for m in PAGE_META if m.get("alert")), PAGE_IDS[-1])
        out = [("1_first.png", dict(page=a, s=_first(a), toast=None, err="")),
               ("2_switch.png", dict(page=b, s=_first(b), err="",
                                     toast=(META[b]["name"]["en"].upper(), "2/%d" % len(PAGE_IDS), False))),
               ("3_alert.png", dict(page=c, s=_first(c, 2), toast=None, err=""))]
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
    # the settings and the rotation are checked on a fixed set of pages, so every themed carousel gets the same checks
    real = (list(PAGE_META), list(PAGE_IDS), dict(META))
    fixture = [{"id": i, "name": {"zh": i, "en": i.upper()}, "group": "time", "default": i in ("clock", "timer", "sysmon")}
               for i in ("clock", "calendar", "timer", "sysmon", "market", "fx", "countdown")]
    for m in fixture:
        if m["id"] in ("timer", "countdown"):
            m["alert"] = {"zh": "", "en": "", "on": True}
        if m["id"] == "sysmon":
            m["alert"] = {"zh": "", "en": "", "on": False}
    PAGE_META[:] = fixture
    PAGE_IDS[:] = [m["id"] for m in fixture]
    META.clear(); META.update({m["id"]: m for m in fixture})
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
    PAGE_META[:] = real[0]; PAGE_IDS[:] = real[1]            # back to the pages this carousel really has
    META.clear(); META.update(real[2])
    # the app: keys, isolation of a failing page (the timer and the clock when they are there, else the first two pages)
    A = "timer" if "timer" in PAGE_IDS else PAGE_IDS[0]
    B = "clock" if "clock" in PAGE_IDS and A != "clock" else next(i for i in PAGE_IDS if i != A)
    t = [1000.0]
    a = App(persist=False, cfg={"pages": [{"id": A, "on": True}, {"id": B, "on": True}], "secs": 10 if A == "timer" else 3600,
                                "alerts": {A: True} if META[A].get("alert") else {}},
            mono=lambda: t[0], wall=lambda: noon, idle=lambda: 0.0)
    def press(key, new=True):
        if new:
            fresh_q.put(VK[key])
        a.on_key(key)
    s = a.snapshot()
    check("first page", (s["page"], s["toast"]), (A, None))
    if A == "timer":
        press("F9")
        check("F9 reaches the page on screen", a.pages["timer"]["app"].running, True)
        press("F10", new=False); press("F9", new=False)
        check("auto-repeat only for keys the page allows (the timer allows F10, not F9)",
              (len(a.pages["timer"]["app"].laps), a.pages["timer"]["app"].running), (1, True))
    t[0] += 20
    check("the page stays after a key press", a.snapshot()["page"], A)
    press("F8")
    s = a.snapshot()
    check("F8 next page, with its name shown", (s["page"], s["toast"]), (B, (META[B]["name"]["en"].upper(), "2/2", False)))
    press("F8", new=False)
    check("holding F8 does not race through the pages", a.snapshot()["page"], B)
    press("F6")
    t[0] += 500
    check("F6 pins", (a.rotor.pinned, a.snapshot()["page"], a.snapshot()["toast"]), (True, B, None))
    press("F6")
    check("wanted pages include those with an alert switched on", a.wanted(),
          {A, B} | {m["id"] for m in PAGE_META if m.get("alert", {}).get("on")})
    a.pages[B]["app"].snapshot = lambda: 1 / 0
    t[0] += 500
    a.snapshot(); a.snapshot()
    check("a failing page is dropped and the rest goes on", (a.broken, a.snapshot()["page"]), ({B: "ZeroDivisionError"}, A))
    a.pages[A]["app"].snapshot = lambda: 1 / 0
    t[0] += 5
    a.snapshot()
    check("nothing left to show", (a.snapshot()["page"], sorted(a.broken)), ("", sorted([A, B])))
    for _, sn in previews() + [("", s), ("", a.snapshot()), ("", dict(page=A, s={"bad": 1}, toast=None, err=""))]:
        render(sn)
    print("carousel sim:", "ok" if ok else "FAILED")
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
