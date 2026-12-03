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
import argparse, base64, contextlib, datetime, email.utils, io, json, math, os, queue, re, struct, subprocess, sys, tempfile
import threading, time, unicodedata, urllib.request, xml.etree.ElementTree, zlib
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
APP = "board_news"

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

def _page_worldnews():
    APP = "worldnews"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+SPACE": "F11",
                "INS+ENTER": "F11", "INS+BACKSPACE": None}                     # used when it runs on its own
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

    def hint():
        """The key hint, shortened until it fits the line (inside the carousel the chords are wider)."""
        a, b = ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)
        for h in ("%s NEXT  %s PAUSE" % (a, b), "%s NEXT %s PAUSE" % (a, b), "%s NEXT %s STOP" % (a, b), "%s NEXT" % a):
            if smooth_width(h, 7) <= R - L + 1:
                return h
        return a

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
            footer(cv, hint())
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
                         smooth_width(hint(), 7) <= R - L + 1), ("NO DATA: X", True, "", True))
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
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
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
        hint = "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
        footer(cv, hint if s["hint"] else s["ago"], GRAY1)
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
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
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

    def fit_hint(*options):
        """The first of the hints that fits the footer line (the last one if none does)."""
        return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

    def hint_text():
        """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
        nxt, back, land = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
        return fit_hint("%s> %s< %s COUNTRY" % (nxt, back, land), "%s> %s COUNTRY" % (nxt, land))

    def render(s):
        cv = Canvas()
        if s["wait"]:
            csmooth(cv, "HOLIDAYS", 10, 12, ACCENT, 0.17)
            land = s["land"] or s["cc"]
            csmooth(cv, land, 32, fit_size(land, R - L, (12, 10, 8)), LABEL)
            note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
            csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
            footer(cv, hint_text() if s["hint"] else "DATE.NAGER.AT", GRAY1 if s["hint"] else GRAY2)
            return cv
        warn = s["old"] or s["err"]
        right = "OLD" if s["old"] else "%s %d/%d" % (s["cc"], s["i"], s["n"]) if s["n"] else s["cc"]
        header(cv, "HOLIDAYS", ACCENT, right, SYS_ORANGE if warn else LABEL2)
        if not s["n"]:                                       # a country the service has nothing for
            csmooth(cv, "NO HOLIDAYS", 26, 11, LABEL)
            csmooth(cv, "LISTED FOR " + s["cc"], 44, 8, LABEL2)
            footer(cv, hint_text() if s["hint"] else ins_label("F11", INS_KEYS) + " NEXT COUNTRY")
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
            footer(cv, hint_text())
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
        check("the hint fits the line", smooth_width(hint_text(), 7) <= R - L + 1, True)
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

def _page_earthquakes():
    APP = "earthquakes"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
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
            footer(cv, ins_label("F9") + " KM / MILES")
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
    return locals()

def _page_livescores():
    APP = "livescores"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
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

    def hint_text():
        """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later).
    The longest that fits the line: with the key for the previous game if there is room."""
        nxt, back, league = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
        options = ("%s> %s< %s LEAGUE" % (nxt, back, league), "%s NEXT  %s LEAGUE" % (nxt, league), "%s> %s LEAGUE" % (nxt, league))
        return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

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
        hint = hint_text()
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

def _page_f1():
    APP = "f1"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10"}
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
        view = ins_label("F9", INS_KEYS) + " VIEW"
        hint = "%s  %s %s" % (view, ins_label("F10", INS_KEYS), "PAGE" if s["view"] else "SESSION")
        if smooth_width(hint, 7) > R - L + 1:          # INS+1/2 inside the carousel
            hint = hint.replace("SESSION", "NEXT")
        if s["wait"]:
            header(cv, TITLES[s["view"]], ACCENT)
            if s["err"]:
                message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
            else:
                message(cv, "LOADING", LABEL2, [("API.JOLPI.CA", GRAY2)])
            if s["hint"]:
                footer(cv, view)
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
                    ([("%s: %s STANDINGS" % (ins_label("F9", INS_KEYS), s["season"]), GRAY2)] if s["season"] else []))
            if s["hint"]:
                footer(cv, view)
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

def _page_standings():
    APP = "standings"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
                "INS+BACKSPACE": None}                                           # used when it runs on its own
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
    def hint():
        """The key hint (F10, page back, does not fit the line)."""
        return "%s PG %s LEAGUE" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))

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
                footer(cv, hint())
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
        footer(cv, hint() if s["hint"] else s["caption"], GRAY1 if s["hint"] else GRAY2)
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

def _page_steam():
    APP = "steam"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+UP": "F10", "INS+RIGHT": "F9", "INS+LEFT": "F10",
                "INS+3": "F11", "INS+ENTER": "F11", "INS+BACKSPACE": None}      # used when it runs on its own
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
    def hint(what="LIST"):
        return "%s GAME  %s %s" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS), what)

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
                footer(cv, hint("ONE"))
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
            waiting(cv, s["err"], "STEAM PLAYERS IN GAME", hint())
            return cv
        big_number(cv, s["count"])
        change_pill(cv, s["chg"], "OLD" if s["old"] else "SINCE START" if s["chg"] is not None else "PLAYERS NOW",
                    SYS_ORANGE if s["old"] else LABEL2)
        if len(s["ys"]) >= 2:                                      # the dotted line is the count when the page started
            draw_chart(cv, s["ys"], s["level"], trend(s["chg"], GRAY1))
        else:
            csmooth(cv, "TREND AFTER THE NEXT POLL", 59, 7, GRAY2)
        if s["hint"]:
            footer(cv, hint())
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

PAGE_META = [
    {'id': 'worldnews', 'name': {'zh': 'BBC 國際新聞', 'en': 'World News'}, 'group': 'info', 'default': True},
    {'id': 'onthisday', 'name': {'zh': '歷史上的今天', 'en': 'On This Day'}, 'group': 'info', 'default': True},
    {'id': 'holidays', 'name': {'zh': '國定假日', 'en': 'Public Holidays'}, 'group': 'time', 'default': True},
    {'id': 'earthquakes',
     'name': {'zh': '全球地震', 'en': 'Earthquakes'},
     'group': 'info',
     'default': True,
     'alert': {'zh': '出現新的規模 6 以上地震', 'en': 'A new earthquake of magnitude 6 or more is reported', 'on': True}},
    {'id': 'iss', 'name': {'zh': '國際太空站位置', 'en': 'ISS Tracker'}, 'group': 'info', 'default': True},
    {'id': 'launches',
     'name': {'zh': '火箭發射倒數', 'en': 'Rocket Launches'},
     'group': 'info',
     'default': True,
     'alert': {'zh': '已確認的火箭發射前最後 60 秒', 'en': 'The last 60 seconds before a confirmed rocket launch', 'on': False}},
    {'id': 'livescores', 'name': {'zh': '即時比分', 'en': 'Live Scores'}, 'group': 'info', 'default': True},
    {'id': 'f1', 'name': {'zh': 'F1 賽程與積分', 'en': 'Formula 1'}, 'group': 'info', 'default': True},
    {'id': 'standings', 'name': {'zh': '聯賽排名', 'en': 'League Standings'}, 'group': 'info', 'default': True},
    {'id': 'steam', 'name': {'zh': 'Steam 線上人數', 'en': 'Steam Players'}, 'group': 'info', 'default': True},
]
PAGE_FUNCS = {
    "worldnews": _page_worldnews,
    "onthisday": _page_onthisday,
    "holidays": _page_holidays,
    "earthquakes": _page_earthquakes,
    "iss": _page_iss,
    "launches": _page_launches,
    "livescores": _page_livescores,
    "f1": _page_f1,
    "standings": _page_standings,
    "steam": _page_steam,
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
