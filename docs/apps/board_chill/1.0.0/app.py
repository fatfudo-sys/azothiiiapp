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
import argparse, base64, contextlib, datetime, io, json, math, os, queue, random, re, struct, subprocess, sys, tempfile, threading
import time, unicodedata, zlib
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
APP = "board_chill"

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

# ---------------------------------------------------------------- images (parts/image.py)
# load_image(src, w, h, fit) -> rows of (red, green, blue), or None. On Windows GDI+ reads the file (JPEG, PNG, GIF,
# BMP, TIFF); elsewhere, and whenever GDI+ fails, the standard library reads PNG, BMP and baseline JPEG.
import itertools as _itertools
IMG_MAX_SIDE, IMG_MAX_PIXELS, IMG_MAX_BYTES = 16384, 80000000, 40 << 20
IMG_SAMPLES = 4                        # at most 4 x 4 pixels of a picture are averaged for one pixel of the result
PNG_MAGIC = bytes((137, 80, 78, 71, 13, 10, 26, 10))
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}                  # colour type -> values per pixel
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}

# A reader returns (width, height, rows, pick): `rows` yields the lines of the picture from the top, in the file's
# own pixel format, and pick(row, x) gives (red, green, blue) of one pixel. Only the pixels that are needed for the
# small screen are ever picked. Anything wrong with a file raises an exception.
def check_size(w, h, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    if w < 1 or h < 1:
        raise ValueError("no pixels")
    if w > side or h > side or w * h > pixels:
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
            out[c::bpp] = bytes(map((255).__and__, _itertools.accumulate(row[c::bpp])))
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

def png_head(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The first bytes of a PNG file -> (width, height, bit depth, colour type), or ValueError if it cannot be shown."""
    if data[:8] != PNG_MAGIC or data[12:16] != b"IHDR" or len(data) < 33:
        raise ValueError("not a PNG")
    w, h, depth, ctype, comp, filt, lace = struct.unpack(">IIBBBBB", data[16:29])
    check_size(w, h, side, pixels)
    if depth not in PNG_DEPTHS.get(ctype, ()) or comp or filt:
        raise ValueError("unknown kind of PNG")
    if lace:
        raise ValueError("interlaced")
    return w, h, depth, ctype

def png_open(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    w, h, depth, ctype = png_head(data, side, pixels)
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

def bmp_head(data, size, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The first bytes of a BMP file of `size` bytes -> (width, height, bottom-up?, bytes per pixel, offset, stride)."""
    if data[:2] != b"BM" or len(data) < 54:
        raise ValueError("not a BMP")
    off, hsize, w, h, planes, bits, comp = struct.unpack("<IIiiHHI", data[10:34])
    if hsize < 40:
        raise ValueError("old kind of BMP")
    check_size(w, abs(h), side, pixels)
    if bits not in (24, 32) or comp not in (0, 3) or (comp == 3 and bits != 32):
        raise ValueError("unknown kind of BMP")
    if comp == 3 and struct.unpack("<III", data[54:66].ljust(12, bytes(1))) != (0xFF0000, 0xFF00, 0xFF):
        raise ValueError("unusual colour order")
    step = bits // 8
    stride = (w * step + 3) & ~3
    if off < 54 or off + stride * (abs(h) - 1) + w * step > size:
        raise ValueError("cut short")
    return w, abs(h), h > 0, step, off, stride

def bmp_open(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    w, h, flip, step, off, stride = bmp_head(data, len(data), side, pixels)
    def rows():
        for y in range(h):
            at = off + (h - 1 - y if flip else y) * stride
            yield data[at:at + w * step]
    return w, h, rows(), lambda row, x: (row[x * step + 2], row[x * step + 1], row[x * step])

# ---- JPEG (baseline): Huffman decoding, and an inverse DCT that only makes as many pixels as the screen needs
_ZZ = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
       35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55,
       62, 63)                                                 # zig-zag position -> place in the 8 x 8 block

def exif_tags(t):
    """The TIFF data of an EXIF block -> {"orientation": 1-8, "date": "YYYY:MM:DD HH:MM:SS"} (keys only when found).
    The date is DateTimeOriginal, else DateTimeDigitized, else DateTime. Never raises on odd data."""
    out = {}
    try:
        e = "<" if t[:2] == b"II" else ">" if t[:2] == b"MM" else ""
        if not e or struct.unpack(e + "H", t[2:4])[0] != 42:
            return out
        def entries(off):
            if off < 8 or off + 2 > len(t):
                return []
            n = min(struct.unpack(e + "H", t[off:off + 2])[0], 400)
            got = []
            for i in range(n):
                p = off + 2 + 12 * i
                if p + 12 > len(t):
                    break
                tag, typ, cnt = struct.unpack(e + "HHI", t[p:p + 8])
                got.append((tag, typ, cnt, t[p + 8:p + 12]))
            return got
        def text(typ, cnt, val):
            if typ != 2 or cnt < 19:
                return None
            at = struct.unpack(e + "I", val)[0]
            s = t[at:at + min(cnt, 40)] if cnt > 4 else val
            return s.split(b"\x00")[0].decode("latin-1").strip() or None
        dates = {}
        for tag, typ, cnt, val in entries(struct.unpack(e + "I", t[4:8])[0]):
            if tag == 0x0112 and typ == 3:
                v = struct.unpack(e + "H", val[:2])[0]
                if 1 <= v <= 8:
                    out["orientation"] = v
            elif tag == 0x0132:
                dates[3] = text(typ, cnt, val)
            elif tag == 0x8769 and typ in (4, 13):
                for tag2, typ2, cnt2, val2 in entries(struct.unpack(e + "I", val)[0]):
                    if tag2 in (0x9003, 0x9004):
                        dates[1 if tag2 == 0x9003 else 2] = text(typ2, cnt2, val2)
        best = [dates[k] for k in sorted(dates) if dates[k]]
        if best:
            out["date"] = best[0]
    except (struct.error, ValueError, IndexError):
        pass
    return out

def read_exif(data):
    """EXIF of a picture from the first bytes of its file (64 KB is plenty): JPEG APP1, or a PNG eXIf chunk. {} if none."""
    try:
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 4 <= len(data) and data[i] == 0xFF:
                m = data[i + 1]
                if m == 0xFF:
                    i += 1; continue
                if m == 0xDA or m == 0xD9:
                    break
                n = struct.unpack(">H", data[i + 2:i + 4])[0]
                if m == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
                    return exif_tags(data[i + 10:i + 2 + n])
                i += 2 + n
        elif data[:8] == PNG_MAGIC:
            pos = 8
            while pos + 12 <= len(data):
                n, kind = struct.unpack(">I4s", data[pos:pos + 8])
                if kind == b"eXIf":
                    return exif_tags(data[pos + 8:pos + 8 + n])
                if kind == b"IDAT":
                    break
                pos += 12 + n
    except (struct.error, IndexError):
        pass
    return {}

def _jpg_huff(counts, symbols):
    """A Huffman table as a list of 65536: the next 16 bits -> (code length << 8) | symbol; 0 is not a code."""
    tab, code, k = [0] * 65536, 0, 0
    for size in range(1, 17):
        for _ in range(counts[size - 1]):
            span, start = 1 << (16 - size), code << (16 - size)
            if k >= len(symbols) or start + span > 65536:
                raise ValueError("bad Huffman table")
            tab[start:start + span] = [(size << 8) | symbols[k]] * span
            code += 1; k += 1
        code <<= 1
    return tab

def _jpg_basis(n):
    """n x n weights of the inverse DCT that give n pixels per block side (the centres of 8 / n pixel groups)."""
    d = 8 // n
    return [[(0.5 ** 0.5 if u == 0 else 1.0) * math.cos((2 * (x * d + (d - 1) / 2.0) + 1) * u * math.pi / 16) / 2
             for u in range(n)] for x in range(n)]

def _jpg_scan(segs, comps, mcux, mcuy, ri, n):
    """Decode the entropy-coded data (one piece per restart interval) of an interleaved baseline scan into one plane of
    n x n pixels per block for each component. comps: [H, V, quant (zig-zag order), DC table, AC table, plane, width]."""
    keep = [-1] * 64                                           # zig-zag position -> index among the n x n kept ones
    for k in range(64):
        r, c = divmod(_ZZ[k], 8)
        if r < n and c < n:
            keep[k] = r * n + c
    basis = _jpg_basis(n)
    nn = n * n
    preds = [0] * len(comps)
    si, left = -1, 0
    data, pos, acc, nb, end = b"", 0, 0, 0, 0
    for my in range(mcuy):
        for mx in range(mcux):
            if left == 0:                                      # the next restart interval (or the only one)
                si += 1
                if si >= len(segs):
                    raise ValueError("data ends early")
                data, pos, acc, nb = segs[si] + bytes(8), 0, 0, 0
                end = len(data) - 4
                preds = [0] * len(comps)
                left = ri or (1 << 62)
            left -= 1
            for ci, (ch, cv, q, dct, act, plane, pw) in enumerate(comps):
                for by in range(cv):
                    for bx in range(ch):
                        if nb < 32:
                            if pos > end:
                                raise ValueError("data ends early")
                            acc = (acc << 32) | int.from_bytes(data[pos:pos + 4], "big"); pos += 4; nb += 32
                        e = dct[(acc >> (nb - 16)) & 0xFFFF]
                        if not e:
                            raise ValueError("bad code")
                        nb -= e >> 8
                        s = e & 255
                        if s:
                            v = (acc >> (nb - s)) & ((1 << s) - 1); nb -= s
                            if v < (1 << (s - 1)):
                                v -= (1 << s) - 1
                            preds[ci] += v
                        coef = None
                        k = 1
                        while k < 64:
                            if nb < 32:
                                if pos > end:
                                    raise ValueError("data ends early")
                                acc = (acc << 32) | int.from_bytes(data[pos:pos + 4], "big"); pos += 4; nb += 32
                            e = act[(acc >> (nb - 16)) & 0xFFFF]
                            if not e:
                                raise ValueError("bad code")
                            nb -= e >> 8
                            s = e & 15
                            if not s:
                                if e & 0xF0 != 0xF0:
                                    break                      # end of block
                                k += 16
                                continue
                            k += (e >> 4) & 15
                            if k < 64 and keep[k] >= 0:
                                v = (acc >> (nb - s)) & ((1 << s) - 1)
                                if v < (1 << (s - 1)):
                                    v -= (1 << s) - 1
                                if coef is None:
                                    coef = [0.0] * nn
                                coef[keep[k]] = v * q[k]
                            nb -= s
                            k += 1
                        acc &= (1 << nb) - 1
                        x0, y0 = (mx * ch + bx) * n, (my * cv + by) * n
                        dc = preds[ci] * q[0]
                        if coef is None:                       # a flat block: one value
                            val = int(dc / 8.0 + 128.5)
                            val = 0 if val < 0 else 255 if val > 255 else val
                            row = bytes((val,)) * n
                            for y in range(n):
                                at = (y0 + y) * pw + x0
                                plane[at:at + n] = row
                            continue
                        coef[0] = dc
                        tmp = [[sum(coef[v * n + u] * bx_[u] for u in range(n)) for bx_ in basis] for v in range(n)]
                        for y in range(n):
                            by_ = basis[y]
                            at = (y0 + y) * pw + x0
                            for x in range(n):
                                val = int(sum(by_[v] * tmp[v][x] for v in range(n)) + 128.5)
                                plane[at + x] = 0 if val < 0 else 255 if val > 255 else val

def jpeg_open(data, tw=0, th=0, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """A baseline JPEG -> (width, height, rows, pick) at the smallest of 1/8, 1/4, 1/2 or full size that still has at
    least tw x th pixels, already turned upright by its EXIF orientation. Progressive JPEG raises ValueError."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    qt, hts, comps, ri, orient, adobe = {}, {}, [], 0, 1, None
    w = h = 0
    i = 2
    while True:
        if i + 4 > len(data):
            raise ValueError("no picture data")
        if data[i] != 0xFF:
            raise ValueError("bad marker")
        m = data[i + 1]
        if m == 0xFF or m == 0x01 or 0xD0 <= m <= 0xD8:
            i += 1 if m == 0xFF else 2
            continue
        if m == 0xD9:
            raise ValueError("no picture data")
        n = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i + 4:i + 2 + n]
        if len(seg) != n - 2:
            raise ValueError("cut short")
        if m == 0xDB:                                          # quantisation tables
            p = 0
            while p < len(seg):
                prec, tq = seg[p] >> 4, seg[p] & 15
                if prec:
                    qt[tq] = list(struct.unpack(">64H", seg[p + 1:p + 129])); p += 129
                else:
                    qt[tq] = list(seg[p + 1:p + 65]); p += 65
                if len(qt[tq]) != 64:
                    raise ValueError("bad table")
        elif m == 0xC4:                                        # Huffman tables
            p = 0
            while p < len(seg):
                tc_th, counts = seg[p], seg[p + 1:p + 17]
                total = sum(counts)
                hts[tc_th >> 4, tc_th & 15] = _jpg_huff(counts, seg[p + 17:p + 17 + total])
                p += 17 + total
        elif m in (0xC0, 0xC1):                                # baseline / extended, 8 bits
            prec, h, w, nc = struct.unpack(">BHHB", seg[:6])
            if prec != 8 or nc not in (1, 3):
                raise ValueError("unsupported JPEG")
            check_size(w, h, side, pixels)
            comps = [list(seg[6 + 3 * k:9 + 3 * k]) for k in range(nc)]     # id, sampling, table
            if nc == 1:
                comps[0][1] = 0x11                             # one component: never sub-sampled
        elif 0xC2 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            raise ValueError("progressive or other unsupported JPEG")
        elif m == 0xDD:
            ri = struct.unpack(">H", seg[:2])[0]
        elif m == 0xE1 and seg[:6] == b"Exif\x00\x00":
            orient = exif_tags(seg[6:]).get("orientation", 1)
        elif m == 0xEE and seg[:5] == b"Adobe" and len(seg) >= 12:
            adobe = seg[11]
        elif m == 0xDA:
            break
        i += 2 + n
    if not comps:
        raise ValueError("no frame header")
    ns = seg[0]
    if ns != len(comps):
        raise ValueError("non-interleaved scan")
    sel = {seg[1 + 2 * k]: seg[2 + 2 * k] for k in range(ns)}
    hmax = max(c[1] >> 4 for c in comps)
    vmax = max(c[1] & 15 for c in comps)
    if not (1 <= hmax <= 4 and 1 <= vmax <= 4):
        raise ValueError("bad sampling")
    d = 1
    for dd in (8, 4, 2):
        if -(-w // dd) >= tw and -(-h // dd) >= th:
            d = dd
            break
    nb = 8 // d
    mcux, mcuy = -(-w // (8 * hmax)), -(-h // (8 * vmax))
    planes = []
    for cid, samp, tq in comps:
        ch, cv = samp >> 4, samp & 15
        if not (1 <= ch <= 4 and 1 <= cv <= 4) or cid not in sel or tq not in qt:
            raise ValueError("bad component")
        dc, ac = (0, sel[cid] >> 4), (1, sel[cid] & 15)
        if dc not in hts or ac not in hts:
            raise ValueError("missing Huffman table")
        pw = mcux * ch * nb
        planes.append([ch, cv, qt[tq], hts[dc], hts[ac], bytearray(pw * mcuy * cv * nb), pw])
    start = i + 2 + n
    segs, j, piece = [], start, start
    while True:                                                # cut the data at restart markers and at its end
        k = data.find(b"\xff", j)
        if k < 0 or k + 1 >= len(data):
            segs.append(data[piece:]); break
        nxt = data[k + 1]
        if nxt == 0 or nxt == 0xFF:
            j = k + (2 if nxt == 0 else 1)
        elif 0xD0 <= nxt <= 0xD7:
            segs.append(data[piece:k]); piece = j = k + 2
        else:
            segs.append(data[piece:k]); break
    segs = [s.replace(b"\xff\x00", b"\xff") for s in segs]
    _jpg_scan(segs, planes, mcux, mcuy, ri, nb)
    rw, rh = -(-w // d), -(-h // d)
    ycc = len(planes) == 3 and adobe != 0 and not (adobe is None and [c[0] for c in comps] == [82, 71, 66])
    lines = []
    for y in range(rh):
        if len(planes) == 1:
            p = planes[0]
            at = y * p[6]
            lines.append([(v, v, v) for v in p[5][at:at + rw]])
            continue
        rows3 = []
        for ch, cv, _, _, _, plane, pw in planes:
            at = (y * cv // vmax) * pw
            rows3.append([plane[at + x * ch // hmax] for x in range(rw)] if (ch, cv) != (hmax, vmax)
                         else plane[at:at + rw])
        if not ycc:                                            # Adobe transform 0: the three are red, green, blue
            lines.append(list(zip(*rows3)))
            continue
        line = []
        for yy, cb, cr in zip(*rows3):
            cb -= 128; cr -= 128
            r, g, b = int(yy + 1.402 * cr + 0.5), int(yy - 0.344136 * cb - 0.714136 * cr + 0.5), int(yy + 1.772 * cb + 0.5)
            line.append((0 if r < 0 else 255 if r > 255 else r, 0 if g < 0 else 255 if g > 255 else g,
                         0 if b < 0 else 255 if b > 255 else b))
        lines.append(line)
    lines = img_orient(lines, orient)
    return len(lines[0]), len(lines), iter(lines), lambda row, x: row[x]

def img_orient(rows, orient):
    """Rows of pixels turned upright for an EXIF orientation (1 upright, 3 upside down, 6 and 8 turned, 2/4/5/7 mirrored)."""
    if orient == 2:
        return [r[::-1] for r in rows]
    if orient == 3:
        return [r[::-1] for r in rows[::-1]]
    if orient == 4:
        return rows[::-1]
    if orient == 5:
        return [list(c) for c in zip(*rows)]
    if orient == 6:
        return [list(c) for c in zip(*rows[::-1])]
    if orient == 7:
        return [list(c)[::-1] for c in zip(*rows)][::-1]
    if orient == 8:
        return [list(c) for c in zip(*rows)][::-1]
    return rows

# ---- scaling: box averaging, at most IMG_SAMPLES x IMG_SAMPLES pixels of the picture per pixel of the result
def img_place(w, h, tw, th, mode):
    """Where a picture of w x h goes on tw x th: (the part of it that is used: x, y, w, h), (where: x, y, w, h).
    "fill" cuts off what does not fit the shape of the target, "fit" keeps everything and leaves black bars."""
    wide = w * th >= h * tw
    if mode == "fit":
        dw, dh = (tw, max(1, (h * tw + w // 2) // w)) if wide else (max(1, (w * th + h // 2) // h), th)
        return (0, 0, w, h), ((tw - dw) // 2, (th - dh) // 2, dw, dh)
    if wide:
        cw = max(1, (h * tw + th // 2) // th)
        return ((w - cw) // 2, 0, cw, h), (0, 0, tw, th)
    ch = max(1, (w * th + tw // 2) // tw)
    return (0, (h - ch) // 2, w, ch), (0, 0, tw, th)

def img_spans(start, length, n):
    """`length` picture pixels from `start` on, shared out over n target pixels: for each, the positions to average.
    A target pixel covers a box of the picture; of a box wider than IMG_SAMPLES only that many positions are taken."""
    out = []
    for i in range(n):
        lo = start + i * length // n
        hi = max(lo, start + ((i + 1) * length + n - 1) // n - 1)
        k = hi - lo + 1
        out.append(tuple(lo + (2 * j + 1) * k // (2 * IMG_SAMPLES) for j in range(IMG_SAMPLES)) if k > IMG_SAMPLES
                   else tuple(range(lo, hi + 1)))
    return out

def img_scale(w, h, rows, pick, tw, th, mode="fill"):
    """A picture from a reader -> tw x th pixels of 3 bytes in the canvas's order (blue, green, red)."""
    (sx, sy, sw, sh), (dx, dy, dw, dh) = img_place(w, h, tw, th, mode)
    cols, lines = img_spans(sx, sw, dw), img_spans(sy, sh, dh)
    need = {}                                                  # line of the picture -> lines of the result it goes into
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
    out = bytearray(tw * th * 3)
    for oy in range(dh):
        at, k, ny, acc = ((dy + oy) * tw + dx) * 3, 0, len(lines[oy]), sums[oy]
        for xs in cols:
            dd = ny * len(xs)
            half = dd // 2
            out[at], out[at + 1], out[at + 2] = (acc[k] + half) // dd, (acc[k + 1] + half) // dd, (acc[k + 2] + half) // dd
            at += 3; k += 3
    return bytes(out)

def img_kind(data):
    """"png", "bmp", "jpeg" or "" from the first bytes of a file (never from its name)."""
    return "png" if data[:8] == PNG_MAGIC else "bmp" if data[:2] == b"BM" else "jpeg" if data[:3] == b"\xff\xd8\xff" else ""

def img_frame(data, tw, th, mode="fill", side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The bytes of a PNG, BMP or baseline JPEG file -> tw x th pixels as blue, green, red bytes. Raises when unreadable."""
    kind = img_kind(data)
    if kind == "png":
        w, h, rows, pick = png_open(data, side, pixels)
    elif kind == "bmp":
        w, h, rows, pick = bmp_open(data, side, pixels)
    elif kind == "jpeg":
        w, h, rows, pick = jpeg_open(data, tw, th, side, pixels)
    else:
        raise ValueError("unknown kind of picture")
    return img_scale(w, h, rows, pick, tw, th, mode)

def img_rows(frame, tw, th):
    """Blue, green, red bytes -> rows of (red, green, blue)."""
    return [[(frame[i + 2], frame[i + 1], frame[i]) for i in range((y * tw) * 3, (y + 1) * tw * 3, 3)] for y in range(th)]

# ---- Windows: GDI+ reads every common format (JPEG of any kind, PNG, GIF, BMP, TIFF) quickly and scales it well
_IMG_GDIP = {}
_GDIP_FLIP = {2: 4, 3: 2, 4: 6, 5: 5, 6: 1, 7: 7, 8: 3}         # EXIF orientation -> GDI+ RotateFlipType

def _gdip():
    """(gdiplus, shlwapi) with every function used declared, GDI+ started once; None away from Windows or on failure."""
    if "dll" in _IMG_GDIP:
        return _IMG_GDIP["dll"]
    _IMG_GDIP["dll"] = None
    if os.name != "nt":
        return None
    try:
        g, shl = ctypes.WinDLL("gdiplus"), ctypes.WinDLL("shlwapi")
        P, U, I = ctypes.c_void_p, ctypes.c_uint, ctypes.c_int
        PP, PU = ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)
        for name, args in (("GdiplusStartup", [ctypes.POINTER(ctypes.c_size_t), P, P]),
                           ("GdipCreateBitmapFromFile", [ctypes.c_wchar_p, PP]),
                           ("GdipCreateBitmapFromStream", [P, PP]),
                           ("GdipGetImageWidth", [P, PU]), ("GdipGetImageHeight", [P, PU]),
                           ("GdipGetPropertyItemSize", [P, ctypes.c_ulong, PU]),
                           ("GdipGetPropertyItem", [P, ctypes.c_ulong, U, P]),
                           ("GdipImageRotateFlip", [P, I]),
                           ("GdipCreateBitmapFromScan0", [I, I, I, I, P, PP]),
                           ("GdipGetImageGraphicsContext", [P, PP]),
                           ("GdipSetInterpolationMode", [P, I]), ("GdipSetPixelOffsetMode", [P, I]),
                           ("GdipGraphicsClear", [P, ctypes.c_uint32]),
                           ("GdipCreateImageAttributes", [PP]),
                           ("GdipSetImageAttributesWrapMode", [P, I, ctypes.c_uint32, I]),
                           ("GdipDisposeImageAttributes", [P]),
                           ("GdipDrawImageRectRectI", [P, P, I, I, I, I, I, I, I, I, I, P, P, P]),
                           ("GdipBitmapLockBits", [P, P, U, I, P]), ("GdipBitmapUnlockBits", [P, P]),
                           ("GdipDeleteGraphics", [P]), ("GdipDisposeImage", [P])):
            f = getattr(g, name)
            f.argtypes, f.restype = args, ctypes.c_int
        shl.SHCreateMemStream.argtypes, shl.SHCreateMemStream.restype = [ctypes.c_char_p, ctypes.c_uint], ctypes.c_void_p
        class StartupInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]
        token, inp = ctypes.c_size_t(0), StartupInput(1, None, 0, 0)
        if g.GdiplusStartup(ctypes.byref(token), ctypes.byref(inp), None) == 0:
            _IMG_GDIP["dll"] = (g, shl)
    except Exception:
        pass
    return _IMG_GDIP["dll"]

def _gdip_orientation(g, img):
    """EXIF orientation (PropertyTagOrientation 0x0112) of a GDI+ image, 1 when it has none."""
    class PropItem(ctypes.Structure):
        _fields_ = [("id", ctypes.c_ulong), ("length", ctypes.c_ulong), ("type", ctypes.c_ushort), ("value", ctypes.c_void_p)]
    size = ctypes.c_uint(0)
    if g.GdipGetPropertyItemSize(img, 0x0112, ctypes.byref(size)) != 0 or size.value < ctypes.sizeof(PropItem):
        return 1
    buf = ctypes.create_string_buffer(size.value)
    if g.GdipGetPropertyItem(img, 0x0112, size.value, ctypes.byref(buf)) != 0:
        return 1
    item = ctypes.cast(buf, ctypes.POINTER(PropItem)).contents
    if item.type != 3 or item.length < 2 or not item.value:
        return 1
    return ctypes.cast(item.value, ctypes.POINTER(ctypes.c_ushort))[0]

def _com_release(p):
    """IUnknown::Release of a COM object (the third entry of its table of functions)."""
    table = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(p)

def _gdip_load(src, tw, th, mode):
    """A picture file or its bytes -> tw x th pixels as blue, green, red bytes, through GDI+; None if it cannot."""
    dll = _gdip()
    if dll is None:
        return None
    g, shl = dll
    class BitmapData(ctypes.Structure):
        _fields_ = [("w", ctypes.c_uint), ("h", ctypes.c_uint), ("stride", ctypes.c_int), ("fmt", ctypes.c_int),
                    ("scan0", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]
    img, out, gr, attr = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    stream, locked, bd = None, False, BitmapData()
    try:
        if isinstance(src, (bytes, bytearray)):
            stream = shl.SHCreateMemStream(bytes(src), len(src))
            if not stream or g.GdipCreateBitmapFromStream(stream, ctypes.byref(img)) != 0:
                return None
        elif g.GdipCreateBitmapFromFile(str(src), ctypes.byref(img)) != 0:
            return None
        if not img.value:
            return None
        turn = _GDIP_FLIP.get(_gdip_orientation(g, img))
        if turn is not None:
            g.GdipImageRotateFlip(img, turn)
        w, h = ctypes.c_uint(0), ctypes.c_uint(0)
        g.GdipGetImageWidth(img, ctypes.byref(w)); g.GdipGetImageHeight(img, ctypes.byref(h))
        if not w.value or not h.value:
            return None
        (sx, sy, sw, sh), (dx, dy, dw, dh) = img_place(w.value, h.value, tw, th, mode)
        if g.GdipCreateBitmapFromScan0(tw, th, 0, 0x26200A, None, ctypes.byref(out)) != 0 or not out.value:
            return None                                        # 0x26200A: 32 bits per pixel, ARGB
        if g.GdipGetImageGraphicsContext(out, ctypes.byref(gr)) != 0 or not gr.value:
            return None
        g.GdipGraphicsClear(gr, 0xFF000000)
        g.GdipSetInterpolationMode(gr, 7)                      # high quality bicubic
        g.GdipSetPixelOffsetMode(gr, 4)                        # half: no half-pixel shift
        if g.GdipCreateImageAttributes(ctypes.byref(attr)) == 0 and attr.value:
            g.GdipSetImageAttributesWrapMode(attr, 3, 0, 0)    # mirror at the edges: no dark border from the filter
        if g.GdipDrawImageRectRectI(gr, img, dx, dy, dw, dh, sx, sy, sw, sh, 2, attr, None, None) != 0:
            return None
        g.GdipDeleteGraphics(gr)
        gr = ctypes.c_void_p()
        rect = (ctypes.c_int * 4)(0, 0, tw, th)
        if g.GdipBitmapLockBits(out, ctypes.byref(rect), 1, 0x26200A, ctypes.byref(bd)) != 0 or not bd.scan0:
            return None
        locked = True
        frame = bytearray()
        for y in range(th):
            line = ctypes.string_at(bd.scan0 + y * bd.stride, tw * 4)
            row = bytearray(tw * 3)
            row[0::3], row[1::3], row[2::3] = line[0::4], line[1::4], line[2::4]
            frame += row
        return bytes(frame)
    except Exception:
        return None
    finally:
        try:
            if locked:
                g.GdipBitmapUnlockBits(out, ctypes.byref(bd))
            if gr.value:
                g.GdipDeleteGraphics(gr)
            if attr.value:
                g.GdipDisposeImageAttributes(attr)
            if out.value:
                g.GdipDisposeImage(out)
            if img.value:
                g.GdipDisposeImage(img)
            if stream:
                _com_release(stream)
        except Exception:
            pass

def load_frame(src, w, h, fit="fill"):
    """A picture (a file's path, or its bytes) scaled to w x h as blue, green, red bytes (the canvas's order), or None.
    fit: "fill" crops to fill, "fit" shows all of it on black. Turned upright by EXIF orientation. Never raises."""
    try:
        fit = fit if fit in ("fill", "fit") else "fill"
        if os.name == "nt":
            frame = _gdip_load(src, w, h, fit)
            if frame is not None:
                return frame
        if isinstance(src, (bytes, bytearray)):
            data = bytes(src)
        else:
            with open(src, "rb") as f:
                data = f.read(IMG_MAX_BYTES + 1)
        if len(data) > IMG_MAX_BYTES:
            return None
        return img_frame(data, w, h, fit)
    except Exception:
        return None

def load_image(src, w, h, fit="fill"):
    """A picture (a file's path, or its bytes) scaled to w x h as rows of (red, green, blue), or None. Never raises."""
    frame = load_frame(src, w, h, fit)
    return None if frame is None else img_rows(frame, w, h)

# ---------------------------------------------------------------- the pages
# Each page is the code of one small app, wrapped in a function so that it has its own namespace.

def _page_fishtank():
    APP = "fishtank"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+F": "F10", "INS+L": "F11"}      # F: one more fish, L: light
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
        if s["hint"]: right, ink = ins_label("F9", INS_KEYS) + " FEED", LABEL2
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
            cv.rrect(X0 + 1, 74, X1 - X0 - 1, 11, 5.5, BLACK, 0.88)
            footer(cv, "%s FISH  %s %s" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS), "NIGHT" if lit else "LIGHT"),
                   LABEL)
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
    INS_KEYS = {"INS": "F9", "INS+DEL": "F10", "INS+RIGHT": "F11"}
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

    def yes_text():
        """The answer to NEW SEED?: the key for F10 as it is pressed here, short enough for the text column."""
        yes = ins_label("F10", INS_KEYS) + " = YES"
        return yes if smooth_width(yes, 7) <= R - TX + 1 else yes.replace(" = ", " ")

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
                status, tone = ("NEW SEED?", yes_text()), "ask"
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
            for i, (key, word) in enumerate((("F9", " WATER"), ("F10", " NEW"), ("F11", " POT"))):
                line = ins_label(key, INS_KEYS) + word                 # a line a little too wide moves left a pixel or two
                draw_smooth(cv, line, min(TX, R + 1 - smooth_width(line, 7, 0.15)), 59 + i * 9, 7, GRAY1, 0.15)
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
        check("F10 asks first", (s["confirm"], s["status"], s["stage"]), (True, ("NEW SEED?", yes_text()), 4))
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
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F9", "INS+DOWN": "F11"}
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

    def fit_hint(*options):
        """The first of the hints that fits the line (the last one if none does)."""
        return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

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
            run, nxt, col = (ins_label(k, INS_KEYS) for k in ("F10", "F9", "F11"))
            act = "RUN" if s["paused"] else "PAUSE"
            csmooth(cv, fit_hint("%s %s  %s NEXT" % (run, act, nxt), "%s %s  %s NEW" % (run, act, nxt)), 67, 7, GRAY1, 0.15)
            footer(cv, fit_hint("%s COLOUR: %s" % (col, name), "%s %s" % (col, name)))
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

def _page_moonphase():
    APP = "moonphase"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79,)
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+UP": "F9"}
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
            day, now, side = (ins_label(k, INS_KEYS) for k in ("F10", "F11", "F9"))
            options = ("%s NEXT DAY  %s NOW" % (day, now), "%s DAY>  %s NOW" % (day, now)) if away else \
                      ("%s NEXT DAY  %s N/S" % (day, side), "%s DAY>  %s N/S" % (day, side))
            footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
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
    return locals()

def _page_wordclock():
    APP = "wordclock"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    INS_KEYS = {"INS+RIGHT": "F10"}                          # used when it runs on its own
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
            csmooth(cv, "%s LOOK %s THEME" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)), 2, 7, LABEL2, 0.15)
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

def _page_clockfaces():
    APP = "clockfaces"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+H": "F10", "INS+C": "F11"}      # H: 12/24 hour, C: colour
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
            draw_smooth(cv, ins_label("F9", INS_KEYS) + " FACE", L, 2, 7, LABEL2, 0.15)     # small: INS+1 is wider than F9
            rsmooth(cv, ins_label("F10", INS_KEYS) + " 12/24", R, 2, 7, LABEL2, 0.15)
            footer(cv, ins_label("F11", INS_KEYS) + " COLOUR")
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
                csmooth(cv, ins_label(key, INS_KEYS), 6 + i * 27, 7, LABEL2, 0.15, mid)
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

def _page_slideshow():
    APP = "slideshow"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F9", "INS+3": "F11", "INS+SPACE": "F11",
                "INS+ENTER": "F11", "INS+BACKSPACE": None}                     # used when it runs on its own
    FX, FW, FH = X0, X1 - X0 + 1, H        # where a picture goes: the safe area, so the strips beside it stay black
    EXTS = (".png", ".bmp", ".jpg", ".jpeg")
    FITS = ("fill", "fit")
    MAX_SIDE, MAX_PIXELS, MAX_BYTES = 4096, 16000000, 80 << 20
    INTERVAL_MIN, INTERVAL_MAX = 2, 3600
    SCAN_S, OVERLAY_S, HINT_S, KEEP = 5, 2, 6, 6
    # ---------------------------------------------------------------- reading pictures
    # The readers (PNG, BMP and baseline JPEG) and the box scaling are the kit's image part (`# uses: image`); this page
    # keeps its own size limits and asks for frames of the safe area's size.
    def probe(path, size):
        """A quick look at the start of a file: raises unless it is a picture this page can read. A JPEG is only fully
    checked when it is read."""
        with open(path, "rb") as f:
            data = f.read(66)
        if size > MAX_BYTES:
            raise ValueError("too large")
        if data[:8] == PNG_MAGIC:
            png_head(data, MAX_SIDE, MAX_PIXELS)
        elif img_kind(data) == "jpeg":
            if len(data) < 6 or struct.unpack(">H", data[4:6])[0] < 2:
                raise ValueError("not a JPEG")                     # the first segment after the start must have a length
        else:
            bmp_head(data, size, MAX_SIDE, MAX_PIXELS)

    # ---------------------------------------------------------------- scaling
    def placement(w, h, mode):
        """Where a picture of w x h goes on the frame (see img_place)."""
        return img_place(w, h, FW, FH, mode)

    def spans(start, length, n):
        return img_spans(start, length, n)

    def scale(w, h, rows, pick, mode="fill"):
        """A picture from a reader -> a frame: FW x FH pixels of 3 bytes in the canvas's order (blue, green, red)."""
        return img_scale(w, h, rows, pick, FW, FH, mode)

    def frame_of(data, mode="fill"):
        """The bytes of a PNG, BMP or JPEG file -> a frame. The kind is told from the first bytes, not from the file's name.
    JPEG goes through load_frame: GDI+ on Windows (any JPEG), the standard library elsewhere (baseline JPEG)."""
        if img_kind(data) == "jpeg":
            frame = load_frame(data, FW, FH, mode)
            if frame is None:
                raise ValueError("unreadable JPEG")
            return frame
        return img_frame(data, FW, FH, mode, MAX_SIDE, MAX_PIXELS)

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
        keys = "%s NEXT %s %s" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS), "GO ON" if s["paused"] else "PAUSE")
        if s["frame"] is None:                                     # no picture: say where pictures go
            wait = s["state"] == "wait"
            header(cv, "SLIDESHOW", ACCENT, "READING" if wait else "")
            icon(cv, L, 16, ACCENT if wait else GRAY1)
            for i, text in enumerate(("ONE MOMENT", "PLEASE") if wait else ("PUT JPEG, PNG", "OR BMP FILES IN")):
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
                footer(cv, "JPEG  PNG  BMP", GRAY2)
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

    # A real baseline JPEG of 32 x 32 (4:2:0, a restart marker after every block row, EXIF orientation 6 = turn right):
    # red | green over blue | white before it is turned upright.
    JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
                   "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
                   "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
                   "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
                   "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
                   "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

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
        jpg = base64.b64decode(JPEG_SAMPLE)
        f = frame_of(jpg, "fit")
        near = lambda a, b: all(abs(u - v) <= 14 for u, v in zip(a, b))
        check("JPEG, turned upright: blue red / white green", [near(pixel(f, x, y), c) for x, y, c in (
            (30, 20, (30, 60, 220)), (88, 20, (230, 30, 30)), (30, 66, (250, 250, 250)), (88, 66, (30, 200, 40)))], [True] * 4)
        check("JPEG, fit: a square with bars", (pixel(f, 10, 40), pixel(f, 110, 40)), ((0, 0, 0), (0, 0, 0)))
        check("JPEG that cannot be read here", [fails(lambda d=d: img_frame(d, FW, FH)) for d in (       # GDI+ may read more
            jpg[:300], jpg[:2] + bytes(len(jpg) - 2), jpg.replace(bytes((255, 192)), bytes((255, 194))))], [True] * 3)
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
            write("photo.jpg", bytes((255, 216, 255, 224)) + bytes(100))        # starts like a JPEG, is none
            write("notes.txt", b"hello")
            write("b2.png", png_bytes(5, 4, flat[:2]))            # a PNG that starts well and ends early
            os.mkdir(os.path.join(tmp, "folder.png"))
            check("the folder is looked at every few seconds, not more often", settle(a)["count"], 0)
            c.t += SCAN_S
            s = settle(a)
            check("the pictures in the order of their names; what is no picture is left out",
                  (a.names, s["count"], s["pos"], s["state"], shown(s)),
                  (["2.png", "10.png", "a.bmp", "b.png", "b2.png", "Z.PNG"], 6, 1, "show", "2.png"))
            check("files that failed the first look", sorted(a.bad), ["broken.png", "cut.bmp", "photo.jpg"])
            check("only the pictures around the one on show are read", sorted(a.cache), ["10.png", "2.png", "Z.PNG"])
            seen = []
            for _ in range(3):
                a.on_key("F10"); seen.append(shown(settle(a)))
            check("F10: the next picture", seen, ["10.png", "a.bmp", "b.png"])
            check("the damaged file was found on the way and dropped", (a.names, sorted(a.bad), a.snapshot()["skipped"]),
                  (["2.png", "10.png", "a.bmp", "b.png", "Z.PNG"], ["b2.png", "broken.png", "cut.bmp", "photo.jpg"], 4))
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
            check("a repaired file joins in", (shown(settle(a)), a.snapshot()["count"], a.snapshot()["skipped"]), ("b2.png", 6, 3))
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

def _page_messageboard():
    APP = "messageboard"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9"}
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
        nxt, grow, turn = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
        if s["hint"] == 1: left = ("%s NEXT  %s SIZE" % (nxt, grow), "%s  %s SIZE" % (nxt, grow), grow + " SIZE")
        elif s["hint"]: left = (turn + " " + auto, auto)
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

PAGE_META = [
    {'id': 'fishtank', 'name': {'zh': '水族箱', 'en': 'Fish Tank'}, 'group': 'pets', 'default': True},
    {'id': 'plant', 'name': {'zh': '桌上盆栽', 'en': 'Desk Plant'}, 'group': 'pets', 'default': True},
    {'id': 'life', 'name': {'zh': '生命遊戲', 'en': 'Game of Life'}, 'group': 'pets', 'default': True},
    {'id': 'moonphase', 'name': {'zh': '月相', 'en': 'Moon Phase'}, 'group': 'weather', 'default': True},
    {'id': 'suntimes', 'name': {'zh': '日出日落', 'en': 'Sun Times'}, 'group': 'weather', 'default': True},
    {'id': 'wordclock', 'name': {'zh': '文字時鐘', 'en': 'Word Clock'}, 'group': 'time', 'default': True},
    {'id': 'clockfaces', 'name': {'zh': '時鐘錶面', 'en': 'Clock Faces'}, 'group': 'time', 'default': True},
    {'id': 'slideshow', 'name': {'zh': '相片輪播', 'en': 'Slideshow'}, 'group': 'tools', 'default': True},
    {'id': 'messageboard', 'name': {'zh': '留言板', 'en': 'Message Board'}, 'group': 'info', 'default': True},
]
PAGE_FUNCS = {
    "fishtank": _page_fishtank,
    "plant": _page_plant,
    "life": _page_life,
    "moonphase": _page_moonphase,
    "suntimes": _page_suntimes,
    "wordclock": _page_wordclock,
    "clockfaces": _page_clockfaces,
    "slideshow": _page_slideshow,
    "messageboard": _page_messageboard,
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
