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
import argparse, calendar, contextlib, datetime, io, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time
import urllib.parse, urllib.request, zlib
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
APP = "board_market"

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

def _page_market():
    APP = "market"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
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
                footer(cv, "INS+< > MOVE  INS+3 ONE")
            else:
                page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
            return cv
        hint = "INS+< > NEXT  INS+3 LIST"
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

def _page_crypto():
    APP = "crypto"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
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
    HINT = "INS+< > COIN  INS+3 CUR"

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

def _page_fx():
    APP = "fx"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+UP": "F9", "INS+ENTER": "F11", "INS+BACKSPACE": None}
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
            waiting(cv, s["err"], "ECB RATES", "INS+1 BASE  INS PAGE")
            return cv
        # while the key hint shows, its first part takes the place of the date
        right, right_col = ("INS+1 BASE", LABEL2) if s["hint"] else ("OLD", SYS_ORANGE) if s["old"] else (s["date"], LABEL2)
        if s["chart"]:                                             # one pair: rate, change since the day before, chart
            header(cv, s["pair"], ACCENT, right, right_col)
            big_number(cv, s["rate"])
            change_pill(cv, s["chg"], "" if s["chg"] is None else "1 DAY")
            if s["days"] >= 2:                                     # dotted: where the chart starts; green when it ends higher
                draw_chart(cv, s["ys"], s["ys"][0], SYS_GREEN if s["ys"][-1] <= s["ys"][0] else SYS_RED)
            else:
                csmooth(cv, "NO HISTORY", 59, 7, GRAY2)
            if s["hint"]:
                footer(cv, "INS PAGE  INS+3 NEXT")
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
            footer(cv, "INS PAGE  INS+3 CHART")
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

def _page_commodities():
    APP = "commodities"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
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
                footer(cv, "%s NEXT  %s OPEN" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)))
            elif s["state"]:
                footer(cv, s["state"] + (" - YAHOO FINANCE" if s["state"] != "OLD" else " DATA"),
                       GRAY2 if s["state"] == "LOADING" else SYS_ORANGE)
            else:
                footer(cv, "YAHOO FINANCE", GRAY2)
            return cv
        hint = "%s NEXT  %s LIST" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS))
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
            footer(cv, ins_label("F9") + " GAUGE / CHART" if s["hint"] else "")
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
            footer(cv, ins_label("F9") + " GAUGE / CHART")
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
    {'id': 'market', 'name': {'zh': '全球股市看盤', 'en': 'Market Watch'}, 'group': 'finance', 'default': True},
    {'id': 'crypto', 'name': {'zh': '加密貨幣行情', 'en': 'Crypto Ticker'}, 'group': 'finance', 'default': True},
    {'id': 'fx', 'name': {'zh': '匯率看板', 'en': 'FX Rates'}, 'group': 'finance', 'default': True},
    {'id': 'commodities', 'name': {'zh': '原物料行情', 'en': 'Commodities'}, 'group': 'finance', 'default': True},
    {'id': 'feargreed', 'name': {'zh': '加密貨幣恐懼貪婪指數', 'en': 'Crypto Fear & Greed'}, 'group': 'finance', 'default': True},
    {'id': 'clock', 'name': {'zh': '世界時鐘', 'en': 'World Clock'}, 'group': 'time', 'default': True},
]
PAGE_FUNCS = {
    "market": _page_market,
    "crypto": _page_crypto,
    "fx": _page_fx,
    "commodities": _page_commodities,
    "feargreed": _page_feargreed,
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
