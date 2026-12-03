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
import unicodedata, urllib.request, zlib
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
APP = "board_desk"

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

def _page_calendar():
    APP = "calendar"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F9", "INS+ENTER": "F11", "INS+BACKSPACE": None}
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
    HINT = "INS+< >  INS+3 TODAY"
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
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F11", "INS+ENTER": "F10", "INS+BACKSPACE": None}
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
                header(cv, "INS WEEK", LABEL2, "INS+> CITY")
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
                footer(cv, "INS NOW  INS+ENTER C/F")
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

def _page_timer():
    APP = "timer"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x79,)
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+UP": "F10", "INS+BACKSPACE": "F11"}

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
            hint = "INS GO  INS+BKSP MODE" if s["ready"] else "INS STOP  INS+UP LAP" if s["running"] else \
                "INS GO  INS+BKSP RESET"
        else:
            big_time(cv, "+" + t if s.get("done") else t, 12, 34, fg, sub)
            bar(cv, L, 50, R - L + 1, 6, s["frac"], col, BLACK if s["flash"] else tuple(v // 5 for v in col))
            draw_smooth(cv, "OF " + fmt(s["total"]), L, 61, 8, sub, 0.15)
            rsmooth(cv, "%d%%" % int(s["frac"] * 100), R, 61, 8, sub, 0.15)
            hint = "INS GO  INS+UP +1 MIN" if s["ready"] else "INS+BKSP RESET" if s.get("done") else \
                "INS STOP  INS+UP +1 MIN" if s["running"] else "INS GO  INS+BKSP RESET"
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

def _page_sprout():
    APP = "sprout"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
    GOALS, EVERY = (6, 8, 10, 12), (30, 45, 60, 90)
    DAY_START, DAY_END = 7 * 3600, 22 * 3600       # reminders and drooping only from 07:00 to 22:00
    ALERT_S, UNDO_S, NOTE_S, VIEW_S = 60, 600, 3, 30
    TOP = 30                                       # glasses counted per day at most
    DEAD_AT = 3                                    # days under the goal in a row that kill the plant
    CATCH_UP = 400                                 # days settled at most after a long absence
    KEEP_LOG, KEEP_MET, KEEP_HOUSE = 60, 400, 999
    VIEWS = ("main", "stats", "house", "settings")
    STAGE_NAMES = ("SEED", "SPROUT", "SEEDLING", "YOUNG", "BLOOM", "FRUIT")
    FRUIT = len(STAGE_NAMES) - 1

    # ---------------------------------------------------------------- the six species, one sprite per stage (2 x 2 px cells)
    SPECIES = (
        ("SUCCULENT", (
            (".T.", "tTt"),
            ("T...T", "tT.Tt", ".tTt."),
            ("...T...", "T.tTt.T", "tTtTtTt", ".ttttt."),
            (".....T.....", "....tTt....", "..T.tTt.T..", "T.tTtTtTt.T", "tT.tTTTt.Tt", "tTttTTTttTt", ".ttttttttt."),
            ("....p.p....", "...ppypp...", "....ppp....", ".....g.....", ".....g.....", ".....g.....",
             "....tTt....", "..T.tTt.T..", "T.tTtTtTt.T", "tT.tTTTt.Tt", "tTttTTTttTt", ".ttttttttt."),
            ("......p.p......", ".....pTTTp.....", "...p..tTt..p...", "...Tt.tTt.tT...", ".p.tTttTttTt.p.",
             ".TttTtTTTtTttT.", "tTt.tTTTTTt.tTt", "tTTttTTTTTttTTt", ".tTtttTTTtttTt.", ".pT.ttttttt.Tp.",
             "tTTt.ttttt.tTTt"))),
        ("SUNFLOWER", (
            (".k.", "kBk", ".k."),
            ("GG.GG", ".GsG.", "..s.."),
            ("GG...GG", ".GGsGG.", "...s...", "...sGG.", ".GGs...", "...s..."),
            ("....gGg....", "....GgG....", ".....s.....", ".....sGGG..", "..GGGsGGGG.", ".GGGGs.....", ".....s.....",
             ".....sGGG..", "...GGsGGGG.", ".GGGGs.....", ".....s....."),
            ("....y.y.y....", "..yyyyyyyyy..", ".yyykkkkkyyy.", "yyykkbkbkkyyy", ".yykbkbkbkyy.", "yyykkbkbkkyyy",
             ".yyykkkkkyyy.", "..yyyyyyyyy..", "....y.s.y....", "......s......", "......sGGGG..", "..GGGGsGGGGG.",
             ".GGGG.s......", "......s......", "......sGGG...", "..GGGGs......", "......s......"),
            ("...o..o..o...", ".o.ooooooo.o.", "..okkkkkkko..", ".okkBkBkBkko.", "ookBkBkBkBkoo", ".okkBkBkBkko.",
             "ookBkBkBkBkoo", ".okkBkBkBkko.", "..okkkkkkko..", ".o.ooooooo.o.", "...o..s..o...", "......s......",
             "......sgGGG..", "..GGGgsGGGGg.", ".GGGG.s......", "......sGGGg..", ".gGGGGs......", "......s......"))),
        ("CACTUS", (
            (".x.", "cCc", "ccc"),
            (".x.x.", "xcCcx", ".cCc.", ".ccc."),
            ("..x..", ".cCc.", "xcCcx", ".cCc.", "xcCcx", ".cCc.", ".cCc."),
            ("....x....", "...cCc...", "..xcCcx..", "...cCc.x.", "..xcCc.c.", "...cCc.C.", "..xcCccc.", "...cCc...",
             "..xcCcx..", "...cCc...", "...cCc..."),
            ("....ppp....", "....pyp....", "...ccCcc...", "..xcCCCcx..", "...cCCCc.p.", "..xcCCCcxc.", ".p.cCCCc.C.",
             ".c.cCCCc.Cx", "xC.cCCCccc.", ".C.cCCCc.x.", ".cccCCCc...", "..xcCCCcx..", "...cCCCc...", "..xcCCCcx..",
             "...cCCCc..."),
            ("...rr.rr...", "...ccCcc...", "..xcCCCcxrr", "...cCCCc.cc", "rr.cCCCcxcC", "cc.cCCCc.Cc", "cCxcCCCc.cC",
             "Cc.cCCCcxcc", "cC.cCCCcccc", "cCxcCCCc...", "ccccCCCc...", "..xcCCCcx..", "...cCCCc...", "..xcCCCcx..",
             "...cCCCc...", "..xcCCCcx..", "...cCCCc..."))),
        ("MINT", (
            ("k.k", ".k."),
            ("ll.ll", ".lsl.", "..s.."),
            ("..lGl..", "lGlslGl", "...s...", ".lGsGl.", "...s..."),
            ("....lGl....", "...lGGGl...", ".lGl.s.lGl.", "lGGGlslGGGl", ".l.s.s.s.l.", "..lGlslGl..", ".lGGGsGGGl.",
             "...s.s.s...", "....sss...."),
            ("..v...v...v..", "..v...v...v..", ".vvv.vvv.vvv.", "..s...s...s..", ".lGl.lGl.lGl.", "lGGGlGGGlGGGl",
             ".lsl.lsl.lsl.", "lGGGl.s.lGGGl", ".l.s..s..s.l.", "..lGlssslGl..", ".lGGGsssGGGl.", "....s.s.s....",
             ".....sss....."),
            ("...b...b...b...", "..lGl.lGl.lGl..", ".lGGGlGGGlGGGl.", "lGGlGGlslGGlGGl", ".lGl.lGsGl.lGl.",
             "lGGGl.lsl.lGGGl", ".lsGGl.s.lGGsl.", "lGGGlGGsGGlGGGl", ".l.s.lGsGl.s.l.", "..lGlGGsGGlGl..",
             ".lGGGl.s.lGGGl.", "...s.s.s.s.s...", "....s.s.s.s....", ".....sssss.....", "......sss......"))),
        ("TOMATO", (
            (".B.", "BwB"),
            ("gG.Gg", ".GsG.", "..s..", "..s.."),
            ("..GgG..", "...s...", "gGGsGGg", "G..s..G", "...sGg.", ".gGs...", "...s..."),
            ("....GgG...B", ".....s....B", "..gGGsGGg.B", ".G...s...GB", ".....sGGg.B", ".gGGGs..G.B", ".G...s....B",
             ".....sGGGgB", "..gGGs...GB", ".G...s....B", ".....s....B", ".....s....B"),
            ("......y.....B", ".....yyy....B", "......s.....B", "..gGGGsGGGg.B", ".G..y.s.y..GB", "...yyys.yyy.B",
             ".....ss.....B", ".gGGGGsGGGGgB", ".G...s.....GB", "..y..s..y...B", ".yyy.sGyyy..B", "..gGGs.....gB",
             ".G...s......B", ".....s......B", ".....s......B", ".....s......B"),
            (".....gGg....B", "......s.....B", "..gGGGsGGGg.B", ".G.or.s.or.GB", "...rr.s.rr..B", ".or..ss..or.B",
             ".rr.gGsGg.rrB", "..gGGGsGGGGgB", ".G...s.....GB", "..or.s..or..B", "..rr.s..rr..B", ".or.gsGg.or.B",
             ".rr.Gs...rr.B", ".....s......B", "..gGGs......B", ".....s......B", ".....s......B"))),
        ("LEMON TREE", (
            (".B.", "bBb", ".b."),
            ("...GG", "GG.G.", ".Gb..", "..b.."),
            ("..gGg..", ".gGGGg.", "..gbg..", "G..b...", "Gg.b.gG", "..bb...", "...b..."),
            ("....gGg....", "..gGGGGGg..", ".gGGlGGGGg.", ".gGlGGGGGg.", ".gGGGGGGGg.", "..gGGbGGg..", "....gbg....",
             ".....b.....", ".....b.....", ".....b.....", ".....bk....", "....bbbk..."),
            (".....gGGGg.....", "...gGGwGGGGg...", "..gGlGGGGwGGg..", ".gGwGGGGGGGGGg.", ".gGGGGlGwGGGGg.",
             "gGGGGwGGGGGwGGg", "gGlGGGGGGGGGGGg", ".gGGwGGGGGwGGg.", ".gGGGGGGGGGGGg.", "..gGGGGbGGwGg..",
             "....gGgbgGg....", "......bb.......", ".......b.......", ".......b.......", ".......b.......",
             ".......bk......", "......bbbk....."),
            (".....gGGGg.....", "...gGGGGGGGg...", "..gGLLGGGGGGg..", ".gGGLLGGGGLLGg.", ".gGGGGGGGGLLGg.",
             "gGLLGGGlGGGGGGg", "gGLLGGGGGLLGGGg", ".gGGGGGGGLLGGg.", ".gGGLLGGGGGGGg.", "..gGLLGbGGGLLg.",
             "....gGgbgGgLL..", "......bb.......", ".......b.......", ".......b.......", ".......b.......",
             ".......b.......", ".......bk......", "......bbbk....."))),
    )
    INK = {"t": (34, 150, 128), "T": (112, 226, 200), "p": (255, 132, 180), "y": SYS_YELLOW, "g": (24, 112, 54),
           "G": SYS_GREEN, "l": (150, 236, 128), "s": (36, 150, 70), "k": (84, 52, 30), "b": (150, 100, 56),
           "B": (206, 160, 104), "o": SYS_ORANGE, "c": (28, 132, 76), "C": (72, 198, 110), "x": (236, 236, 204),
           "v": (184, 136, 252), "r": SYS_RED, "w": (250, 250, 244), "L": (255, 234, 80)}
    BLOOMS = "pyovrwL"                             # flower and fruit colours: they fade first on a dead plant
    STRAW, DUST = (178, 150, 70), (112, 92, 64)
    POTS = (((255, 190, 120), (214, 116, 60), (140, 66, 30)), ((120, 190, 255), (40, 110, 210), (16, 60, 130)),
            ((246, 232, 200), (210, 190, 150), (150, 130, 96)), ((200, 246, 236), (90, 200, 186), (34, 126, 116)),
            ((200, 200, 208), (128, 128, 140), (76, 76, 86)), ((214, 190, 255), (140, 100, 230), (80, 50, 150)))

    def iso(day):
        return datetime.date.fromordinal(day).isoformat()

    def ordinal(text):
        """An ISO date -> its ordinal, 0 when it is not one."""
        try:
            return datetime.date.fromisoformat(text).toordinal() if isinstance(text, str) and len(text) == 10 else 0
        except ValueError:
            return 0

    def new_plant(sp):
        return {"sp": sp % len(SPECIES), "stage": 0, "wilt": 0, "dead": False, "grew": "", "was": 0, "up": False}

    def clean(d):
        """Saved data -> a complete, sane state. Anything missing, of the wrong type or out of range gets its default."""
        d = d if isinstance(d, dict) else {}
        def num(v, lo, hi, default):
            return v if type(v) is int and lo <= v <= hi else default
        day = ordinal(d.get("day"))
        times = d.get("times")
        if not (day and isinstance(times, list) and len(times) <= TOP and all(type(v) is int and 0 <= v < 86400 for v in times)):
            times = []
        log = d.get("log") if isinstance(d.get("log"), dict) else {}
        log = {k: v for k, v in log.items() if ordinal(k) and type(v) is int and 0 <= v <= TOP}
        log = dict(sorted(log.items())[-KEEP_LOG:])
        met = d.get("met") if isinstance(d.get("met"), list) else []
        met = sorted(set(k for k in met if ordinal(k)))[-KEEP_MET:]
        house = d.get("house") if isinstance(d.get("house"), list) else []
        house = [v for v in house if type(v) is int and 0 <= v < len(SPECIES)][-KEEP_HOUSE:]
        p = d.get("plant") if isinstance(d.get("plant"), dict) else {}
        plant = new_plant(num(p.get("sp"), 0, len(SPECIES) - 1, len(house) % len(SPECIES)))
        plant.update(stage=num(p.get("stage"), 0, FRUIT, 0), wilt=min(DEAD_AT, num(p.get("wilt"), 0, 99, 0)),
                     dead=p.get("dead") is True, was=num(p.get("was"), 0, DEAD_AT, 0), up=p.get("up") is True,
                     grew=p["grew"] if ordinal(p.get("grew")) else "")
        if plant["wilt"] >= DEAD_AT:
            plant["dead"] = True
        if plant["dead"]:
            plant["wilt"] = DEAD_AT
        goal, every = d.get("goal"), d.get("every")
        last = d.get("last") if isinstance(d.get("last"), str) and len(d.get("last")) <= 32 else ""
        return {"day": iso(day) if day else "", "times": sorted(times), "first": num(d.get("first"), 0, 86399, 0) if day else 0,
                "since": num(d.get("since"), -1, 86399, -1) if day else -1, "log": log, "met": met, "plant": plant,
                "house": house, "goal": goal if goal in GOALS and type(goal) is int else 8,
                "every": every if every in EVERY and type(every) is int else 60, "last": last}

    DEFAULTS = clean({})

    class App:
        def __init__(self, now=datetime.datetime.now, mono=time.monotonic, sound=beep, persist=True, saved=None):
            self.now, self.mono, self.sound, self.persist = now, mono, sound, persist
            try:
                raw = saved if saved is not None else load_settings(DEFAULTS) if persist else DEFAULTS
            except Exception:
                raw = DEFAULTS
            self.d = clean(json.loads(json.dumps(raw)) if isinstance(raw, dict) else raw)
            self.view, self.field = "main", 0
            self.alert_at = None                   # second of the day at which the reminder on screen began
            self.note, self.note_until = "", 0.0
            self.hint_until, self.key_at = mono() + 8, mono()
            self._clock()
        def start(self): pass
        def stop(self): pass
        def _save(self):
            if self.persist:
                save_settings(self.d)
        # ---- days
        def _clock(self):
            """(today's ordinal, second of the day). A new day settles the days that ended, then starts empty."""
            n = self.now()
            t, sod = n.toordinal(), n.hour * 3600 + n.minute * 60 + n.second
            d, day = self.d, ordinal(self.d["day"])
            if day != t:
                if day and t > day:
                    for k in range(min(t - day, CATCH_UP)):
                        self._settle(day + k)
                d.update(day=iso(t), times=[], first=sod, since=-1)
                self.alert_at = None
                self._save()
            return t, sod
        def _settle(self, day):
            """The end of one day: a fruiting plant goes to the greenhouse, a day under the goal wilts the plant."""
            p, d = self.d["plant"], self.d
            if p["dead"]:
                return
            if p["stage"] >= FRUIT:
                d["house"] = (d["house"] + [p["sp"]])[-KEEP_HOUSE:]
                d["plant"] = new_plant(p["sp"] + 1)                  # the next species in turn
            elif iso(day) not in d["met"] and p["stage"] > 0:      # a seed in the soil waits; a growing plant wilts
                p["wilt"] += 1
                if p["wilt"] >= DEAD_AT:
                    p["dead"], p["wilt"] = True, DEAD_AT
        def _count_changed(self, t):
            """Keep the log, the days at goal and the plant in step with today's count."""
            d, p, today = self.d, self.d["plant"], iso(t)
            n = len(d["times"])
            d["log"][today] = n
            d["log"] = dict(sorted(d["log"].items())[-KEEP_LOG:])
            if n >= d["goal"]:
                if today not in d["met"]:
                    d["met"] = sorted(d["met"] + [today])[-KEEP_MET:]
                if not p["dead"] and p["grew"] != today:
                    p.update(was=p["wilt"], up=p["stage"] < FRUIT, wilt=0, grew=today)
                    if p["up"]:
                        p["stage"] += 1
                    self._tell("GREW: " + STAGE_NAMES[p["stage"]] if p["stage"] < FRUIT else "IT BEARS FRUIT!")
                    self.sound((660, 90), (880, 90), (1320, 160))
            elif today in d["met"]:                                   # an undo took the goal back
                d["met"].remove(today)
                if p["grew"] == today:
                    if p["up"]:
                        p["stage"] -= 1
                    p.update(wilt=p["was"], grew="", up=False)
        def _tell(self, text):
            self.note, self.note_until = text, self.mono() + NOTE_S
        # ---- reminders
        def _waited_from(self):
            """The wait for the next glass starts at the last glass, the day's first use or 07:00, whichever is latest."""
            d = self.d
            return max([d["first"], DAY_START] + d["times"][-1:])
        def _next(self):
            """Second of the day after which the next reminder is due, or None if none will come today."""
            d = self.d
            if len(d["times"]) >= d["goal"]:
                return None
            at = max(self._waited_from(), d["since"]) + d["every"] * 60
            return at if at < DAY_END else None
        # ---- keys
        def _drink(self, t, sod):
            d, p = self.d, self.d["plant"]
            if p["dead"]:                                             # the press that replants also counts the glass
                d["plant"] = new_plant(p["sp"])
                self._tell("NEW SEED PLANTED")
            if len(d["times"]) >= TOP:
                self._tell("THAT IS A LOT!")
                return
            d["times"].append(sod)
            d["last"] = self.now().replace(microsecond=0).isoformat()
            if self.note_until <= self.mono():
                self._tell("GLUG! %d/%d" % (len(d["times"]), d["goal"]))
            self._count_changed(t)
        def _undo(self, t, sod):
            d = self.d
            if not d["times"]:
                self._tell("NOTHING TO UNDO")
            elif not 0 <= sod - d["times"][-1] <= UNDO_S:
                self._tell("UNDO ONLY IN 10 MIN")
            else:
                d["times"].pop()
                self._tell("GLASS TAKEN BACK")
                self._count_changed(t)
        def on_key(self, key):
            t, sod = self._clock()
            self.alert_at = None                                      # any key answers the reminder
            m = self.mono()
            self.key_at, self.hint_until = m, m + 5
            if self.view == "settings":
                if key == "F9":
                    self.field = 1 - self.field
                elif key == "F11":
                    d = self.d
                    if self.field == 0:
                        d["goal"] = GOALS[(GOALS.index(d["goal"]) + 1) % len(GOALS)]
                        if len(d["times"]):
                            self._count_changed(t)                    # a lower goal may be reached already
                    else:
                        d["every"] = EVERY[(EVERY.index(d["every"]) + 1) % len(EVERY)]
                        d["since"] = sod                              # the wait starts again with the new interval
            elif key == "F9":
                self.view = "main"
                self._drink(t, sod)
            elif key == "F11":
                if self.view == "main":
                    self._undo(t, sod)
                else:
                    self.view = "main"
            if key == "F10":
                self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
                self.field = 0
            self._save()
        # ---- the picture's data
        def week(self, t):
            d = self.d
            return [(d["log"].get(iso(t - k), 0), iso(t - k) in d["met"], datetime.date.fromordinal(t - k).weekday())
                    for k in range(6, -1, -1)]
        def streak(self, t):
            met, k = set(self.d["met"]), 0
            start = t if iso(t) in met else t - 1
            while iso(start - k) in met and k < KEEP_MET:
                k += 1
            return k
        def snapshot(self):
            t, sod = self._clock()
            d, p, m = self.d, self.d["plant"], self.mono()
            at = self._next()
            if at is not None and at < sod < DAY_END:
                d["since"] = self.alert_at = sod                      # once per interval: the next wait starts here
                self.sound((880, 160), (1175, 240))
                self._save()
                at = self._next()
            if self.view != "main" and m - self.key_at > VIEW_S:
                self.view = "main"
            n = len(d["times"])
            alert = self.alert_at is not None and 0 <= sod - self.alert_at < ALERT_S
            waking = DAY_START <= sod < DAY_END
            thirsty = n < d["goal"] and waking and sod - self._waited_from() > d["every"] * 60
            if p["dead"]: status = "dead"
            elif n >= d["goal"]: status = "goal"
            elif not waking or at is None: status = "quiet"
            elif thirsty: status = "thirsty"
            else: status = "wait"
            left = self.hint_until - m
            hint = 0 if left <= 0 else 2 if left <= 2.5 else 1
            house = [d["house"].count(i) for i in range(len(SPECIES))]
            return dict(view=self.view, count=n, goal=d["goal"], every=d["every"], sp=p["sp"], stage=p["stage"],
                        wilt=p["wilt"], dead=p["dead"], droop=thirsty or alert, alert=alert, status=status,
                        wait=max(1, (at - sod + 59) // 60) if status == "wait" and at is not None else 0,
                        note=self.note if m < self.note_until else "", hint=hint, tick=int(m) // 3 % 2,
                        field=self.field, streak=self.streak(t), week=self.week(t), house=house,
                        grown=len(d["house"]), late=sod >= DAY_END)

    def attention(s):
        """Inside the carousel: come to the front for at most a minute when the next glass is due."""
        return bool(s.get("alert"))

    # ---------------------------------------------------------------- drawing
    ACCENT, PX, SOIL_Y, TX = SYS_CYAN, 42, 56, 68      # water colour, the pot's centre, top of the soil, text column

    def mix(c, to, k):
        return tuple(int(a + (b - a) * k) for a, b in zip(c, to))

    def plant_ink(wilt, dead):
        """The sprite colours: greens turn to straw as the plant wilts; a withered plant is all dust."""
        if dead:
            return {ch: mix(c, DUST, 0.85 if ch in BLOOMS else 0.7) for ch, c in INK.items()}
        k = 0.28 * wilt
        return {ch: mix(c, STRAW, k) for ch, c in INK.items()} if k else INK

    def droop_of(s):
        return 4 if s["dead"] else min(4, s["wilt"] + (3 if s["droop"] else 0))

    def draw_sprite(cv, rows, cx, base, ink, sc=2, droop=0):
        """A sprite standing on `base` (its bottom row ends there), centred on cx. Drooping shears the top over to the
    right, more the higher a row is, and sinks the top rows a little."""
        h, w = len(rows), len(rows[0])
        x0 = int(cx - w * sc / 2.0 + 0.5)
        for r, row in enumerate(rows):
            up = (h - 1 - r) / float(max(1, h - 1))           # 1 at the top, 0 at the bottom
            dx = int(round(droop * up * up))
            dy = int(round(droop * 0.5 * up * up * up))
            y = base - (h - r) * sc + dy * sc
            for c, ch in enumerate(row):
                col = ink.get(ch)
                if col:
                    cv.rect(x0 + (c + dx) * sc, y, sc, sc, col)

    def pot(cv, sp, cx, top, dry):
        light, mid, dark = POTS[sp % len(POTS)]
        cv.rrect(cx - 11, top, 22, 4, 1.5, (120, 92, 60) if dry else (64, 42, 28))      # damp soil is darker
        for i in range(11):                                        # the body, each row a little narrower
            inset = 2.0 + i * 0.4
            x0, x1, y = cx - 14 + inset, cx + 15 - inset, top + 6 + i
            c = dark if i == 0 else mid
            cv.rect(int(x0) + 1, y, int(x1) - int(x0) - 1, 1, c)
            cv.blend(int(x0), y, c, 1 - x0 % 1); cv.blend(int(x1), y, c, x1 % 1)
            if i > 1:
                cv.blend(int(x0) + 3, y, light, 0.7); cv.rect(int(x1) - 4, y, 3, 1, dark)
        cv.rrect(cx - 14, top + 2, 30, 5, 2.5, light)
        cv.rrect(cx - 12, top + 16, 26, 3, 1.5, dark)

    def potted(cv, s, cx=PX, top=SOIL_Y):
        rows = SPECIES[s["sp"]][1][s["stage"]]
        pot(cv, s["sp"], cx, top, s["droop"] or s["wilt"] > 0 or s["dead"])
        draw_sprite(cv, rows, cx, top + 1, plant_ink(s["wilt"], s["dead"]), 2, droop_of(s))

    def cups(cv, n, goal, x, y, right, full, empty):
        """One small rounded cup per glass of the goal, the ones drunk filled with water."""
        pitch = min(9, (right - x + 3) // goal)
        for i in range(goal):
            cx = x + i * pitch
            w = pitch - 2
            cv.rrect(cx, y, w, 10, 2.0, empty)
            if i < n:
                cv.rrect(cx, y + 2, w, 8, 2.0, full)

    def count_text(cv, s, x, y, ink, ink2, big=24):
        a, b = str(s["count"]), "/%d" % s["goal"]
        draw_smooth(cv, a, x, y, big, ink, 0.17)
        draw_smooth(cv, b, x + smooth_width(a, big, 0.17) + 2, y + big - big // 2, big // 2, ink2, 0.16)

    STATUS = {"goal": ("GOAL REACHED", SYS_GREEN), "quiet": ("QUIET UNTIL 07:00", GRAY2),
              "thirsty": ("THIRSTY - DRINK UP", SYS_ORANGE), "dead": ("INS TO REPLANT", SYS_RED)}
    DAYS = "MTWTFSS"

    def bottom(cv, s, hints):
        """The footer: a note after a key, else the key hint, else the page's own caption (passed as hints[2])."""
        if s["note"]:
            footer(cv, s["note"], LABEL)
        elif s["hint"]:
            footer(cv, hints[s["hint"] - 1])
        else:
            footer(cv, hints[2][0], hints[2][1])

    def render_main(cv, s):
        name = SPECIES[s["sp"]][0]
        tone = SYS_RED if s["dead"] else SYS_ORANGE if s["wilt"] else SYS_GREEN
        header(cv, name, tone)
        potted(cv, s)
        done = s["count"] >= s["goal"]
        count_text(cv, s, TX, 14, SYS_GREEN if done else LABEL, LABEL2)
        cups(cv, s["count"], s["goal"], TX, 42, R, SYS_GREEN if done else ACCENT, GRAY5)
        stage = "WITHERED" if s["dead"] else STAGE_NAMES[s["stage"]]
        draw_smooth(cv, stage, TX, 57, 8, tone, 0.17)
        if s["dead"]:
            draw_smooth(cv, "%d DRY DAYS" % DEAD_AT, TX, 68, 7, LABEL2, 0.15)
        elif s["wilt"]:
            draw_smooth(cv, "WILTING %d/%d" % (s["wilt"], DEAD_AT), TX, 68, 7, SYS_ORANGE, 0.15)
        else:
            for i in range(FRUIT + 1):                             # how far this plant has come
                cv.dot(TX + 3.5 + i * 7, 71.0, 2.4, SYS_GREEN if i <= s["stage"] else GRAY5)
        if s["status"] == "wait":
            cap = ("NEXT GLASS IN %dM" % s["wait"] if s["wait"] < 60 else "NEXT GLASS IN %dH %02dM" % divmod(s["wait"], 60), GRAY1)
        else:
            cap = STATUS[s["status"]]
            if s["status"] == "quiet" and not s["late"]:
                cap = ("REMINDERS DONE TODAY", GRAY2)
        bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE UNDO", cap))

    def render_alert(cv, s):
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        cv.rrect(X0 + 3, 12, 46, 70, 6, BLACK)
        potted(cv, s, X0 + 26, 58)
        csmooth(cv, "THIRSTY!", 4, 8, BLACK, 0.17, cx=(X0 + 52 + R) // 2 + 1)
        csmooth(cv, "TIME FOR", 22, 8, BLACK, 0.16, cx=(X0 + 52 + R) // 2 + 1)
        csmooth(cv, "A GLASS", 33, 8, BLACK, 0.16, cx=(X0 + 52 + R) // 2 + 1)
        a, b = str(s["count"]), "/%d" % s["goal"]
        w = smooth_width(a, 16, 0.17) + 2 + smooth_width(b, 9, 0.16)
        x = (X0 + 52 + R) // 2 + 1 - w / 2.0
        draw_smooth(cv, a, x, 48, 16, BLACK, 0.17)
        draw_smooth(cv, b, x + smooth_width(a, 16, 0.17) + 2, 55, 9, BLACK, 0.16)
        csmooth(cv, "INS DRINK", 72, 7, BLACK, 0.17, cx=(X0 + 52 + R) // 2 + 1)

    def render_stats(cv, s):
        header(cv, "HISTORY", ACCENT, "STREAK %d" % s["streak"])
        draw_smooth(cv, "TODAY %d/%d" % (s["count"], s["goal"]), L, 14, 8, LABEL, 0.15)
        days = [c for c, _, _ in s["week"][:-1] if c]
        if days:
            rsmooth(cv, "AVG %.1f" % (sum(days) / float(len(days))), R, 14, 8, LABEL2, 0.15)
        top, base, pitch, bw = 36, 66, 17, 11
        scale = float(max([s["goal"]] + [c for c, _, _ in s["week"]]))
        x0 = CX - (7 * pitch - (pitch - bw)) // 2
        gy = int(base - (base - top) * s["goal"] / scale + 0.5)
        for x in range(x0 - 1, x0 + 7 * pitch - (pitch - bw) + 1, 3):  # the goal as a dotted line
            cv.rect(x, gy, 1, 1, GRAY3)
        for i, (c, met, wd) in enumerate(s["week"]):
            x = x0 + i * pitch
            h = int((base - top) * c / scale + 0.5)
            if c:
                cv.rrect(x, base - max(h, 4), bw, max(h, 4), 3, SYS_GREEN if met else ACCENT)
                csmooth(cv, str(c), base - max(h, 4) - 9, 7, LABEL if i == 6 else LABEL2, 0.15, cx=x + bw / 2.0)
            else:
                cv.rrect(x, base - 3, bw, 3, 1.5, GRAY5)
            csmooth(cv, DAYS[wd], 69, 7, LABEL if i == 6 else GRAY2, 0.15, cx=x + bw / 2.0)
        if s["note"] or s["hint"]:
            bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE MAIN", ("", GRAY1)))

    def render_house(cv, s):
        header(cv, "GREENHOUSE", SYS_GREEN, str(s["grown"]))
        for i, (name, stages) in enumerate(SPECIES):
            x, y = L + (i % 3) * 39, 13 + (i // 3) * 30
            cur, n = i == s["sp"], s["house"][i]
            cv.rrect(x, y, 36, 28, 5, GRAY6)
            if cur:
                cv.rframe(x, y, 36, 28, 5, SYS_GREEN, 1.0)
            if n:
                draw_sprite(cv, stages[FRUIT], x + 12, y + 25, INK, 1)
                rsmooth(cv, str(n), x + 33, y + 4, 9 if n < 100 else 7, LABEL, 0.16)
            elif cur:                                               # growing now: its current stage
                draw_sprite(cv, stages[s["stage"]], x + 12, y + 25, plant_ink(s["wilt"], s["dead"]), 1)
                rsmooth(cv, "NOW", x + 33, y + 4, 7, SYS_GREEN, 0.15)
            else:                                                   # still to come: only its outline
                draw_sprite(cv, stages[FRUIT], x + 12, y + 25, {ch: GRAY4 for ch in INK}, 1)
                rsmooth(cv, "?", x + 33, y + 4, 9, GRAY2, 0.16)
        found = "%d OF %d KINDS FOUND" % (sum(1 for n in s["house"] if n), len(SPECIES))
        bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE MAIN", (found, GRAY2)))

    def options(cv, values, current, y, selected, unit):
        w, pitch = 25, 29
        x0 = CX - (len(values) * pitch - (pitch - w)) // 2
        for i, v in enumerate(values):
            x, on = x0 + i * pitch, v == current
            cv.rrect(x, y, w, 13, 6.5, (ACCENT if selected else GRAY3) if on else GRAY6)
            csmooth(cv, str(v), y + 3, 7, BLACK if on and selected else LABEL if on else LABEL2, 0.16, cx=x + w / 2.0)

    def render_settings(cv, s):
        header(cv, "SETTINGS", ACCENT)
        for i, (label, unit, values, cur) in enumerate((("DAILY GOAL", "GLASSES", GOALS, s["goal"]),
                                                        ("REMIND EVERY", "MINUTES", EVERY, s["every"]))):
            y, sel = 14 + i * 30, s["field"] == i
            draw_smooth(cv, ("> " if sel else "") + label, L, y, 7, ACCENT if sel else LABEL2, 0.16)
            rsmooth(cv, unit, R, y, 7, GRAY2, 0.15)
            options(cv, values, cur, y + 10, sel, unit)
        if s["note"]:
            footer(cv, s["note"], LABEL)
        else:
            footer(cv, ("INS NEXT FIELD", "INS+BACKSPACE CHANGE")[s["tick"]])

    def render(s):
        cv = Canvas()
        if s["alert"]:
            render_alert(cv, s)
        else:
            {"main": render_main, "stats": render_stats, "house": render_house,
             "settings": render_settings}.get(s["view"], render_main)(cv, s)
        return cv

    # ---------------------------------------------------------------- previews and checks
    class FakeNow:
        """The date and time, the monotonic clock and a silent beep for previews and checks."""
        def __init__(self, hour=9, minute=0, day=2):
            self.dt, self.m, self.beeps = datetime.datetime(2026, 12, day, hour, minute), 1000.0, 0
        def now(self): return self.dt
        def mono(self): return self.m
        def sound(self, *tones):
            self.beeps += 1
        def go(self, secs):
            self.dt += datetime.timedelta(seconds=secs); self.m += secs
        def to(self, hour, minute=0, second=0):
            self.go((self.dt.replace(hour=hour, minute=minute, second=second) - self.dt).total_seconds())
        def next_day(self, hour=9):
            self.go(86400); self.to(hour)
        def app(self, saved=None):
            return App(self.now, self.mono, self.sound, persist=False, saved=saved)

    def sample(f, sp, stage, glasses, house=(), wilt=0, every=60, goal=8, ago=37):
        """A saved state for the day of `f`: the plant, the greenhouse and a week of history."""
        t = f.dt.toordinal()
        hm = lambda h, m: h * 3600 + m * 60
        week = (8, 9, 6, 8, 10, 8)
        log = {iso(t - 6 + i): c for i, c in enumerate(week)}
        log[iso(t)] = glasses
        met = [k for k, v in log.items() if v >= goal]
        now = f.dt.hour * 3600 + f.dt.minute * 60
        times = sorted(max(hm(7, 0) + i, now - ago * 60 - i * 4500) for i in range(glasses))
        return {"day": iso(t), "times": times, "first": hm(8, 0), "since": -1, "log": log,
                "met": met, "goal": goal, "every": every, "house": list(house),
                "plant": {"sp": sp, "stage": stage, "wilt": wilt, "dead": False, "grew": iso(t if glasses >= goal else t - 1)}}

    def previews():
        f = FakeNow(14, 37)
        a = f.app(sample(f, 1, 3, 5, house=[0]))
        a.hint_until = 0
        one = a.snapshot()
        f = FakeNow(15, 50)
        b = f.app(sample(f, 3, 4, 3, house=[0, 1, 2], wilt=1, ago=64))
        b.hint_until = 0
        two = b.snapshot()                                         # more than an hour since the last glass: the reminder
        f = FakeNow(19, 12)
        c = f.app(sample(f, 4, 2, 8, house=[0, 1, 2, 3, 0, 1, 2, 3, 0]))
        c.view, c.hint_until = "house", 0
        three = c.snapshot()
        return [("1_today.png", one), ("2_thirsty.png", two), ("3_greenhouse.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # glasses, the goal and growth
        f = FakeNow(9, 0); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["count"], s["goal"], s["every"], s["sp"], s["stage"], s["status"], s["wait"], s["hint"]),
              (0, 8, 60, 0, 0, "wait", 60, 1))
        f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
        f.go(3); check("then no hint", a.snapshot()["hint"], 0)
        for _ in range(7):
            a.on_key("F9"); f.go(600)
        s = a.snapshot()
        check("seven glasses", (s["count"], s["stage"], a.d["log"][iso(f.dt.toordinal())], s["status"]), (7, 0, 7, "wait"))
        a.on_key("F9")
        s = a.snapshot()
        check("the goal grows the plant", (s["count"], s["stage"], s["status"], s["note"], f.beeps, s["streak"]),
              (8, 1, "goal", "GREW: SPROUT", 1, 1))
        a.on_key("F9")
        check("more glasses do not grow it twice", (a.snapshot()["count"], a.snapshot()["stage"], f.beeps), (9, 1, 1))
        # undo
        f.go(300); a.on_key("F11"); a.on_key("F11")
        s = a.snapshot()
        check("undo within ten minutes, below the goal again", (s["count"], s["stage"], s["status"], s["streak"]),
              (7, 0, "wait", 0))
        a.on_key("F9")
        check("back to the goal: grown again", (a.snapshot()["stage"], a.d["plant"]["grew"]), (1, iso(f.dt.toordinal())))
        f.go(UNDO_S + 1); a.on_key("F11")
        check("too late to undo", (a.snapshot()["count"], a.snapshot()["note"]), (8, "UNDO ONLY IN 10 MIN"))
        b = f.app(); b.on_key("F11")
        check("nothing to undo", (b.snapshot()["count"], b.snapshot()["note"]), (0, "NOTHING TO UNDO"))
        # the stages up to fruit, the greenhouse and the next species
        for stage in range(2, FRUIT + 1):
            f.next_day()
            for _ in range(8): a.on_key("F9")
            check("day %d: %s" % (stage, STAGE_NAMES[stage]), (a.snapshot()["stage"], a.snapshot()["streak"]), (stage, stage))
        check("the fruit note", a.snapshot()["note"], "IT BEARS FRUIT!")
        f.next_day()
        s = a.snapshot()
        check("a fruiting plant goes to the greenhouse", (s["house"], s["grown"], s["sp"], s["stage"], s["wilt"]),
              ([1, 0, 0, 0, 0, 0], 1, 1, 0, 0))
        f.next_day(); f.next_day()
        check("a seed waits in the soil", (a.snapshot()["stage"], a.snapshot()["wilt"], a.snapshot()["dead"]), (0, 0, False))
        # wilting and death, day by day
        for _ in range(8): a.on_key("F9")
        f.next_day()
        for _ in range(5): a.on_key("F9")
        f.next_day()
        s = a.snapshot()
        check("a day under the goal wilts it", (s["stage"], s["wilt"], s["dead"], s["streak"]), (1, 1, False, 0))
        for _ in range(8): a.on_key("F9")
        check("the goal revives and grows it", (a.snapshot()["stage"], a.snapshot()["wilt"]), (2, 0))
        a.on_key("F11")
        check("undo also brings the wilt back", (a.snapshot()["stage"], a.snapshot()["wilt"]), (1, 1))
        a.on_key("F9")
        f.next_day(); f.next_day()
        check("wilt 1", (a.snapshot()["wilt"], a.snapshot()["dead"]), (1, False))
        f.next_day()
        check("wilt 2", (a.snapshot()["wilt"], a.snapshot()["dead"]), (2, False))
        f.next_day()
        s = a.snapshot()
        check("three days under the goal: withered", (s["wilt"], s["dead"], s["status"], s["stage"]), (3, True, "dead", 2))
        f.next_day(); f.next_day()
        check("a withered plant stays so", (a.snapshot()["dead"], a.snapshot()["house"]), (True, [1, 0, 0, 0, 0, 0]))
        a2 = f.app(json.loads(json.dumps(a.d)))
        check("withered after a restart too", (a2.snapshot()["dead"], a2.snapshot()["status"]), (True, "dead"))
        a2.on_key("F9")
        s = a2.snapshot()
        check("INS replants the same species and counts the glass", (s["dead"], s["sp"], s["stage"], s["wilt"], s["count"],
              s["note"]), (False, 1, 0, 0, 1, "NEW SEED PLANTED"))
        for _ in range(7): a2.on_key("F9")
        check("and the new seed grows", (a2.snapshot()["stage"], a2.snapshot()["note"]), (1, "GREW: SPROUT"))
        # days missed while the PC was off
        f = FakeNow(21, 0); a = f.app(sample(f, 2, 3, 8))
        a.d["plant"]["grew"] = iso(f.dt.toordinal())
        saved = json.loads(json.dumps(a.d))
        f.go(86400 + 3 * 3600)
        b = f.app(json.loads(json.dumps(saved)))
        check("one day off after a good day: wilt 1", (b.snapshot()["wilt"], b.snapshot()["stage"]), (1, 3))
        f.go(86400)
        b = f.app(json.loads(json.dumps(saved)))
        check("two days off: wilt 2", (b.snapshot()["wilt"], b.snapshot()["dead"]), (2, False))
        f.go(86400 * 500)
        b = f.app(json.loads(json.dumps(saved)))
        check("a long time off: withered, no hang", (b.snapshot()["dead"], b.snapshot()["count"]), (True, 0))
        f = FakeNow(21, 0); a = f.app(sample(f, 4, FRUIT, 8))
        f.go(86400 * 4)
        b = f.app(json.loads(json.dumps(a.d)))
        check("a fruiting plant is harvested even when the PC was off", (b.snapshot()["house"][4], b.snapshot()["sp"],
              b.snapshot()["stage"], b.snapshot()["wilt"]), (1, 5, 0, 0))
        f = FakeNow(9, 0); a = f.app(sample(f, 2, 3, 2))
        f.go(-86400 * 3)
        s = a.snapshot()
        check("the date set back: a new empty day, nothing settled", (s["count"], s["wilt"], s["stage"]), (0, 0, 3))
        # reminders: 07:00-22:00, under the goal, once per interval, attention for at most a minute
        f = FakeNow(6, 0); a = f.app()
        f.to(7, 59, 59); a.snapshot()
        check("waiting starts at 07:00", (f.beeps, a.snapshot()["status"], a.snapshot()["droop"]), (0, "wait", False))
        f.to(8, 0, 1)
        s = a.snapshot()
        check("the reminder", (s["alert"], attention(s), s["droop"], f.beeps, s["status"]), (True, True, True, 1, "thirsty"))
        f.go(ALERT_S - 2)
        check("it lasts", attention(a.snapshot()), True)
        f.go(2)
        s = a.snapshot()
        check("at most a minute, the plant still droops", (attention(s), s["droop"], s["status"], f.beeps),
              (False, True, "thirsty", 1))
        f.to(9, 0, 0)
        check("nothing more within the same interval", (attention(a.snapshot()), f.beeps), (False, 1))
        f.to(9, 0, 2)
        check("again an interval later", (attention(a.snapshot()), f.beeps), (True, 2))
        a.on_key("F10")
        s = a.snapshot()
        check("any key answers it", (attention(s), s["droop"], s["view"]), (False, True, "stats"))
        a.on_key("F9")
        s = a.snapshot()
        check("a glass from another view: back to the plant, no droop", (s["view"], s["count"], s["droop"], s["wait"]),
              ("main", 1, False, 60))
        f.to(21, 30, 1); a.snapshot()
        check("21:30 still reminds", (attention(a.snapshot()), f.beeps), (True, 3))
        f.to(22, 0, 0)
        s = a.snapshot()
        check("after 22:00 quiet, no droop", (s["alert"], s["droop"], s["status"], s["late"], f.beeps), (False, False, "quiet",
              True, 3))
        f = FakeNow(21, 30); a = f.app(); f.go(40 * 60)
        check("a wait ending after 22:00 is dropped", (a.snapshot()["alert"], f.beeps, a.snapshot()["status"]), (False, 0, "quiet"))
        f = FakeNow(10, 0); a = f.app(sample(f, 0, 2, 8))
        f.go(5 * 3600)
        check("no reminder once the goal is reached", (a.snapshot()["alert"], a.snapshot()["droop"], f.beeps), (False, False, 0))
        b = f.app(json.loads(json.dumps(a.d)))
        check("a restart does not repeat a reminder", (b.snapshot()["alert"], f.beeps), (False, 0))
        # settings
        f = FakeNow(10, 0); a = f.app()
        for _ in range(3): a.on_key("F10")
        check("F10 goes round the views", a.snapshot()["view"], "settings")
        a.on_key("F11")
        check("F11 changes the goal", (a.snapshot()["goal"], a.snapshot()["field"]), (10, 0))
        a.on_key("F9"); a.on_key("F11")
        check("F9 moves to the interval", (a.snapshot()["every"], a.snapshot()["field"], a.snapshot()["count"]), (90, 1, 0))
        for _ in range(3): a.on_key("F11")
        check("the interval goes round", a.snapshot()["every"], 60)
        a.on_key("F10")
        check("and F10 returns to the plant", a.snapshot()["view"], "main")
        for _ in range(6): a.on_key("F9")
        for _ in range(3): a.on_key("F10")
        a.on_key("F11"); a.on_key("F11")
        check("lowering the goal to the count grows the plant", (a.snapshot()["goal"], a.snapshot()["stage"]), (6, 1))
        a.on_key("F10"); a.on_key("F10")
        f.go(VIEW_S + 1)
        check("a view left alone returns to the plant", a.snapshot()["view"], "main")
        a.view = "house"; a.on_key("F11")
        check("F11 elsewhere returns to the plant", a.snapshot()["view"], "main")
        for _ in range(TOP + 5): a.on_key("F9")
        check("the count is capped", a.snapshot()["count"], TOP)
        # saved data
        check("what is saved comes back", clean(json.loads(json.dumps(a.d))), a.d)
        for bad in (None, [], "x", 5, {"day": "2026-13-45", "times": [1, 2], "goal": 7, "every": "60"},
                    {"plant": [], "log": {"x": 3, "2026-12-01": -1, "2026-12-02": 4.5}, "met": [1, "2026-02-30"], "house": "x"},
                    {"plant": {"sp": 9, "stage": -1, "wilt": 7}, "house": [0, 9, -1, True, 2], "goal": True, "last": 7}):
            c = clean(bad)
            check("corrupt save is repaired %r" % (bad,)[:40], (c["goal"], c["every"], c["times"], c["log"], c["met"],
                  c["plant"]["stage"], c["plant"]["sp"] < len(SPECIES)), (8, 60, [], {}, [], 0, True))
        c = clean({"plant": {"sp": 9, "stage": -1, "wilt": 7}, "house": [0, 9, -1, True, 2]})
        check("bad greenhouse entries are dropped, a wilt of 7 is withered", (c["house"], c["plant"]["dead"], c["plant"]["wilt"]),
              ([0, 2], True, DEAD_AT))
        f = FakeNow(9, 0)
        a = f.app({"goal": 12, "every": 45})
        check("an old save without the newer fields", (a.d["goal"], a.d["every"], a.snapshot()["count"], a.d["plant"]["sp"]),
              (12, 45, 0, 0))
        d = App(persist=False)
        check("without arguments", (d.snapshot()["view"], attention(d.snapshot())), ("main", False))
        t = ins_table(KEYS, INS_KEYS)
        check("INS chords", [t.get(k) for k in ("INS", "INS+RIGHT", "INS+ENTER", "INS+BACKSPACE", "INS+1", "INS+2", "INS+3",
              "INS+ESC")], ["F9", "F10", "F10", "F11", "F9", "F10", "F11", "QUIT"])
        # every sprite is a rectangle and the plant keeps left of the text, drooping or not
        for name, stages in SPECIES:
            check(name + " has six stages", len(stages), FRUIT + 1)
            for k, rows in enumerate(stages):
                if len(set(len(r) for r in rows)) != 1 or len(rows[0]) > 15 or len(rows) > 18:
                    check("%s stage %d rows" % (name, k), [len(r) for r in rows], "equal, <= 15 wide, <= 18 high")
        base = d.snapshot()
        for sp in range(len(SPECIES)):
            for stage in range(FRUIT + 1):
                for wilt, dead, droop in ((0, False, False), (0, False, True), (2, False, True), (3, True, False)):
                    cv = Canvas()
                    potted(cv, dict(base, sp=sp, stage=stage, wilt=wilt, dead=dead, droop=droop))
                    cols = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                    rows = [y for y in range(H) for x in range(X0, TX) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                    if min(cols) < X0 or max(cols) > TX - 2 or min(rows) < 12:
                        check("%s %d %s keeps to its place" % (SPECIES[sp][0], stage, (wilt, droop)),
                              (min(cols), max(cols), min(rows)), "inside")
        for view in VIEWS:
            for st in ("wait", "goal", "quiet", "thirsty", "dead"):
                for hint in (0, 1, 2):
                    render(dict(base, view=view, status=st, hint=hint, wait=75, count=12, goal=12, dead=st == "dead"))
            render(dict(base, view=view, note="GLUG! 3/8", alert=True, count=30, goal=6))
        render(dict(base, view="house", house=[150, 3, 0, 0, 1, 0], grown=154, sp=2, stage=4, wilt=2))
        render(dict(base, view="stats", week=[(30, True, 0)] + [(0, False, k) for k in range(1, 7)]))
        for _, sn in previews():
            render(sn)
            check("previews answer attention", attention(sn) in (True, False), True)
        print("sprout sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_water():
    APP = "water"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS+2": "F10", "INS+BACKSPACE": "F10", "INS+3": "F11", "INS+ENTER": "F11"}   # on its own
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
            footer(cv, "%s GLASS %s %s" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), "UNDO" if n else "GOAL"))
        elif s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + " REMINDER TIME")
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

def _page_deskyoga():
    APP = "deskyoga"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    # hold INS (see the kit README). Inside the carousel the carousel owns INS: INS+ENTER and INS+1/2/3 reach F9/F10/F11.
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+DOWN": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": "F11"}
    EVERY = (0, 30, 45, 50, 60)            # reminder interval in minutes of keyboard time; 0 = off
    ALERT_S, CONFIRM_S, DONE_S, NEXT_S = 60, 5, 300, 5
    ACTIVE_S, AWAY_S, GAP_S, KEEP_DAYS, DAY_MIN_S = 120, 600, 30, 60, 30
    SEEN = [0]                             # key presses seen by the hook: a count only

    def watch_key(vk):
        SEEN[0] += 1

    ACCENT = SYS_MINT
    ACC_DIM = (52, 130, 128)
    FAR = (124, 124, 130)
    SIDES = ("LEFT", "RIGHT")

    # ---------------------------------------------------------------- the moves
    # title, cue ("{S}" = LEFT/RIGHT, or one cue per pose), sides, beat (seconds per pose), mode: "rep" cycles the poses,
    # "phase" shows them one after another over the move. The poses are drawn by the functions further down.
    MOVES = {
        "neck":    ("NECK TILT", "TILT HEAD {S}", 2, 2, "rep"),
        "turn":    ("HEAD TURN", "TURN HEAD {S}", 2, 2, "rep"),
        "shrug":   ("SHRUG & DROP", ["SHOULDERS TO EARS", "LET THEM DROP"], 1, 2, "rep"),
        "rolls":   ("SHOULDER ROLLS", "ROLL SHOULDERS BACK", 1, 1, "rep"),
        "chest":   ("CHEST OPENER", ["HANDS BEHIND HEAD", "OPEN ELBOWS WIDE"], 1, 2, "rep"),
        "twist":   ("SEATED TWIST", "TWIST TO THE {S}", 2, 3, "rep"),
        "wrist":   ("WRIST STRETCH", ["{S} FINGERS UP", "{S} FINGERS DOWN"], 2, 1, "phase"),
        "fingers": ("FINGER SPREAD", ["SOFT FIST", "SPREAD FINGERS WIDE"], 1, 2, "rep"),
        "ankle":   ("ANKLE CIRCLES", "CIRCLE {S} FOOT", 2, 1, "rep"),
        "fold":    ("FORWARD FOLD", ["SIT TALL", "FOLD, ARMS HANG"], 1, 3, "rep"),
        "four":    ("FIGURE FOUR", "{S} ANKLE ON KNEE", 2, 3, "rep"),
        "catcow":  ("SEATED CAT-COW", ["ROUND YOUR BACK", "ARCH, CHEST UP"], 1, 2, "rep"),
        "reach":   ("OVERHEAD REACH", ["HANDS UP", "REACH UP TALL"], 1, 2, "rep"),
        "hug":     ("KNEE HUG", "HUG {S} KNEE IN", 2, 3, "rep"),
        "pushup":  ("DESK PUSH-UPS", ["LOWER TO DESK", "PUSH AWAY"], 1, 2, "rep"),
        "bend":    ("SIDE BEND", "REACH OVER TO {S}", 2, 3, "rep"),
        "calf":    ("CALF RAISES", ["HEELS DOWN", "UP ON YOUR TOES"], 1, 1, "rep"),
        "quad":    ("QUAD STRETCH", "HOLD {S} ANKLE", 2, 3, "rep"),
        "dog":     ("DESK DOWN DOG", ["HANDS ON DESK", "WALK BACK, HIPS BACK"], 1, 3, "rep"),
        "march":   ("MARCH IN PLACE", "KNEES UP, SWING ARMS", 1, 1, "rep"),
        "far":     ("20-20-20", "LOOK 20 FEET AWAY", 1, 2, "rep"),
        "palm":    ("PALMING", ["RUB HANDS WARM", "CUP PALMS ON EYES", "CUP PALMS ON EYES"], 1, 1, "phase"),
        "look":    ("LOOK AROUND", ["LOOK UP", "LOOK RIGHT", "LOOK DOWN", "LOOK LEFT"], 1, 2, "rep"),
        "box":     ("BOX BREATHING", ["BREATHE IN", "HOLD", "BREATHE OUT", "HOLD"], 1, 4, "box"),
    }
    # name, [(move, seconds per side), ...]
    ROUTINES = (
        ("QUICK BREAK", [("reach", 20), ("neck", 10), ("rolls", 20)]),
        ("NECK & SHOULDERS", [("neck", 20), ("turn", 15), ("shrug", 30), ("rolls", 30), ("chest", 30), ("twist", 20),
                              ("reach", 30), ("box", 48)]),
        ("BACK & HIPS", [("catcow", 40), ("twist", 20), ("fold", 30), ("four", 30), ("hug", 20), ("bend", 20),
                         ("dog", 40)]),
        ("WRISTS & EYES", [("wrist", 20), ("fingers", 20), ("rolls", 20), ("chest", 20), ("far", 20), ("look", 24),
                           ("palm", 30)]),
        ("STAND UP", [("march", 40), ("calf", 30), ("quad", 25), ("bend", 20), ("pushup", 30), ("dog", 40),
                      ("march", 30), ("ankle", 15)]),
    )

    def steps_of(r):
        """The timeline of a routine: [(move number, move id, side or None, seconds, start second)]."""
        out, t = [], 0
        for k, (mid, secs) in enumerate(ROUTINES[r][1]):
            for side in ((0, 1) if MOVES[mid][2] == 2 else (None,)):
                out.append((k, mid, side, secs, t))
                t += secs
        return out

    STEPS = [steps_of(r) for r in range(len(ROUTINES))]
    TOTAL = [st[-1][4] + st[-1][3] for st in STEPS]

    def n_poses(mid):
        c = MOVES[mid][1]
        return len(c) if isinstance(c, list) else 2 if mid not in ("rolls", "ankle") else 3

    def pose_at(mid, el, secs):
        """Which pose shows `el` whole seconds into a move of `secs` seconds."""
        n, beat, mode = n_poses(mid), MOVES[mid][3], MOVES[mid][4]
        if mode == "phase":
            return min(n - 1, el * n // max(1, secs))
        return (el // beat) % n

    def cue_of(mid, pose, side):
        c = MOVES[mid][1]
        c = c[pose % len(c)] if isinstance(c, list) else c
        return c.replace("{S}", SIDES[side] if side is not None else "").strip()

    # ---------------------------------------------------------------- the figure
    # Local coordinates: x to the right, y up is negative, (0, 0) on the floor under the middle of the figure.
    TORSO, NECK, UARM, FARM, THIGH, SHIN, FOOT = 14, 7.5, 8, 7.5, 10.5, 11.5, 4

    def _v(a, l):
        """A vector of length l at angle a in degrees: 0 points up, 90 forward (right), 180 down."""
        r = math.radians(a)
        return (math.sin(r) * l, -math.cos(r) * l)

    def _p(p, a, l):
        v = _v(a, l)
        return (p[0] + v[0], p[1] + v[1])

    def _ik(a, b, l1, l2, bend):
        """(middle joint, end) of a two-part limb from a reaching for b; bend +1 or -1 picks the side of the joint."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = max(1e-6, math.hypot(dx, dy))
        ux, uy = dx / d, dy / d
        d = min(d, l1 + l2 - 1e-3)
        x = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        h = math.sqrt(max(0.0, l1 * l1 - x * x)) * bend
        return (a[0] + ux * x - uy * h, a[1] + uy * x + ux * h), (a[0] + ux * d, a[1] + uy * d)

    def A(a1, a2, foot=90):                   # a limb by its two angles
        return ("a", a1, a2, foot)

    def T(x, y, bend=1, foot=90):             # a limb reaching for a point
        return ("t", x, y, bend, foot)

    def P(mx, my, ex, ey, foot=90):           # a limb through two given points
        return ("p", (mx, my), (ex, ey), foot)

    def _limb(s, spec, l1, l2):
        if spec[0] == "a":
            mid = _p(s, spec[1], l1)
            return [s, mid, _p(mid, spec[2], l2)]
        if spec[0] == "t":
            mid, end = _ik(s, (spec[1], spec[2]), l1, l2, spec[3])
            return [s, mid, end]
        return [s, spec[1], spec[2]]

    class Fig:
        """Strokes, dots and rounded boxes in local coordinates, each with a tone; painted mirrored or not."""
        def __init__(self):
            self.items = []
        def line(self, pts, t, tone):
            self.items.append(("l", [(float(x), float(y)) for x, y in pts], t, tone))
        def dot(self, p, r, tone):
            self.items.append(("d", (float(p[0]), float(p[1])), r, tone))
        def box(self, x, y, w, h, r, tone):
            self.items.append(("r", (x, y, w, h), r, tone))
        def arc(self, c, rx, ry, a0, a1, t, tone, head=True):
            """An arc (angles: 0 right, 90 down) with an arrow head at its end: a hint of motion."""
            pts = [(c[0] + rx * math.cos(math.radians(a0 + (a1 - a0) * i / 12.0)),
                    c[1] + ry * math.sin(math.radians(a0 + (a1 - a0) * i / 12.0))) for i in range(13)]
            self.line(pts, t, tone)
            if head:
                self.arrow_head(pts[-2], pts[-1], tone)
        def arrow_head(self, a, b, tone, size=2.8):
            ang = math.atan2(b[1] - a[1], b[0] - a[0])
            for d in (2.5, -2.5):
                self.line([b, (b[0] - size * math.cos(ang + d / 2.0), b[1] - size * math.sin(ang + d / 2.0))], 1.4, tone)
        def where(self, ox, oy, mirror, sc=1.0):
            def tx(x):
                return ox - x * sc if mirror else ox + x * sc
            k = 1 + (sc - 1) * 0.6                        # strokes grow a little less than the figure
            for kind, g, r, tone in self.items:
                if kind == "l":
                    yield kind, [(tx(x), oy + y * sc) for x, y in g], r * k, tone
                elif kind == "d":
                    yield kind, (tx(g[0]), oy + g[1] * sc), r * sc, tone
                else:
                    x, y, w, h = g
                    x0 = ox - (x + w) * sc if mirror else ox + x * sc
                    yield kind, (int(round(x0)), int(round(oy + y * sc)), int(round(w * sc)), int(round(h * sc))), r * sc, tone
        def paint(self, cv, ox, oy, mirror=False, ink=None, sc=1.0):
            ink = ink or INK
            for kind, g, r, tone in self.where(ox, oy, mirror, sc):
                c = ink.get(tone, LABEL)
                if kind == "l":
                    cv.polyline(g, r, c)
                elif kind == "d":
                    cv.dot(g[0], g[1], r, c)
                else:
                    cv.rrect(g[0], g[1], g[2], g[3], r, c)
        def bounds(self, ox, oy, mirror=False, sc=1.0):
            xs, ys = [], []
            for kind, g, r, tone in self.where(ox, oy, mirror, sc):
                if kind == "l":
                    xs += [x - r / 2.0 for x, _ in g] + [x + r / 2.0 for x, _ in g]
                    ys += [y - r / 2.0 for _, y in g] + [y + r / 2.0 for _, y in g]
                elif kind == "d":
                    xs += [g[0] - r, g[0] + r]; ys += [g[1] - r, g[1] + r]
                else:
                    xs += [g[0], g[0] + g[2]]; ys += [g[1], g[1] + g[3]]
            return min(xs), max(xs), min(ys), max(ys)

    INK = {"b": LABEL, "f": FAR, "a": ACCENT, "af": ACC_DIM, "p": GRAY3, "q": GRAY5, "k": BLACK, "m": ACCENT}
    INK_ALERT = {"b": BLACK, "f": (24, 92, 90), "a": BLACK, "af": (24, 92, 90), "p": (40, 140, 136), "q": (60, 170, 166),
                 "k": ACCENT, "m": BLACK}

    def chair_side(f):
        f.box(-14, -13, 17, 3, 1.5, "p")
        f.line([(-13, -12), (-14.5, -30)], 2.4, "p")
        f.line([(-12, -11), (-12, 0)], 1.6, "p")
        f.line([(1.5, -11), (1.5, 0)], 1.6, "p")

    def desk_side(f, x0=14, top=-23):
        f.box(x0, top, 30 - x0, 3, 1.5, "p")
        f.line([(28, top + 2), (28, 0)], 1.8, "p")

    def chair_front(f):
        f.line([(-9.5, -13), (-9.5, -27), (9.5, -27), (9.5, -13)], 1.6, "q")
        f.box(-10, -14, 20, 3, 1.5, "p")
        f.line([(-9, -12), (-9.5, 0)], 1.6, "p")
        f.line([(9, -12), (9.5, 0)], 1.6, "p")

    def floor(f, x0=-28, x1=28):
        f.line([(x0, 0.5), (x1, 0.5)], 1.0, "q")

    ARM_LAP = A(165, 105)
    SIT = A(90, 180)
    SIT_FAR = A(86, 178)

    def tone(hl, tag, far=False):
        return ("af" if far else "a") if tag in hl else ("f" if far else "b")

    def side(f, hip=(-4, -14), t=0.0, head=0.0, arms=None, legs=None, hl="", curve=0.0, sh=(0, 0), seat=True,
             desk=None, ground=False):
        """A figure seen from its left side, facing right. arms/legs: (near, far). hl: parts drawn in the accent:
    h head, t torso, A/a near/far arm, L/l near/far leg."""
        arms, legs = arms or (ARM_LAP, ARM_LAP), legs or (SIT, SIT_FAR)
        if ground:
            floor(f)
        if seat:
            chair_side(f)
        if desk is not None:
            desk_side(f, *desk)
        top = _p(hip, t, TORSO)
        s = (top[0] + sh[0], top[1] + sh[1])
        def leg(spec, tn):
            pts = _limb(hip, spec, THIGH, SHIN)
            f.line(pts, 2.6, tn)
            f.line([pts[2], _p(pts[2], spec[-1], FOOT)], 2.2, tn)
        def arm(spec, tn):
            pts = _limb(s, spec, UARM, FARM)
            f.line(pts, 2.3, tn)
            f.dot(pts[2], 1.5, tn)
        arm(arms[1], tone(hl, "a", True))
        leg(legs[1], tone(hl, "l", True))
        mid = ((hip[0] + s[0]) / 2.0, (hip[1] + s[1]) / 2.0)
        if curve:
            dx, dy = s[0] - hip[0], s[1] - hip[1]
            d = math.hypot(dx, dy) or 1.0
            mid = (mid[0] + dy / d * curve, mid[1] - dx / d * curve)
        f.line([hip, mid, s], 3.4, tone(hl, "t"))
        leg(legs[0], tone(hl, "L"))
        a = t + head
        f.line([s, _p(s, a, 4)], 2.4, tone(hl, "t"))
        hc = _p(s, a, NECK)
        f.dot(hc, 4.0, tone(hl, "h"))
        e = _p(_p(hc, a + 90, 1.9), a, 0.5)
        f.dot(e, 0.8, "k")
        arm(arms[0], tone(hl, "A"))
        return s, hc

    def front(f, hip=(0, -14), t=0.0, head=0.0, turn=0.0, arms=None, legs=None, hl="", sw=5.5, shrug=(0, 0), tl=1.0,
              seat=True, stand=False, hands_over=False, far_l=False):
        """A figure facing you. arms/legs: (the one on the right of the screen, the one on the left).
    hl: h head, t torso, s shoulders, A/a right/left arm, L/l right/left leg."""
        if stand:
            hip = (hip[0], -24)
            legs = legs or (P(3.8, -13.2, 4.5, -2.5, 100), P(-3.8, -13.2, -4.5, -2.5, -100))
            floor(f)
        else:
            legs = legs or (P(6, -12, 6.5, -2.5, 100), P(-6, -12, -6.5, -2.5, -100))
        arms = arms or (P(8.5, -21, 6.5, -14.5), P(-8.5, -21, -6.5, -14.5))
        if seat and not stand:
            chair_front(f)
        top = _p(hip, t, TORSO * tl)
        c, sn = math.cos(math.radians(t)), math.sin(math.radians(t))
        rs = (top[0] + c * sw, top[1] + sn * sw - shrug[0])
        ls = (top[0] - c * sw, top[1] - sn * sw - shrug[1])
        hr, hl_ = (hip[0] + c * 3, hip[1] + sn * 3), (hip[0] - c * 3, hip[1] - sn * 3)
        for spec, h0, tn in ((legs[0], hr, tone(hl, "L")), (legs[1], hl_, tone(hl, "l"))):
            pts = _limb(h0, spec, THIGH, SHIN + 0.5)
            f.line(pts, 2.6, tn)
            f.line([pts[2], _p(pts[2], spec[-1], 2.6)], 2.2, tn)
        if far_l:                                          # the left arm reaches behind the body
            pts = _limb(ls, arms[1], UARM, FARM)
            f.line(pts, 2.3, "f")
            f.dot(pts[2], 1.5, "f")
        f.line([hl_, hr], 2.6, tone(hl, "t"))
        f.line([hip, top], 3.4, tone(hl, "t"))
        f.line([ls, top, rs], 2.6, "a" if "s" in hl else tone(hl, "t"))
        hands = []
        for spec, s0, tn in ((arms[0], rs, tone(hl, "A")), (arms[1], ls, tone(hl, "a")))[:1 if far_l else 2]:
            pts = _limb(s0, spec, UARM, FARM)
            f.line(pts, 2.3, tn)
            hands.append((pts[2], tn))
        if not hands_over:
            for p, tn in hands:
                f.dot(p, 1.5, tn)
        a = t + head
        f.line([top, _p(top, a, 4)], 2.4, tone(hl, "t"))
        hc = _p(top, a, NECK)
        f.dot(hc, 4.0, tone(hl, "h"))
        if not hands_over:
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            for ex in ((-1.6, 1.6) if abs(turn) < 0.5 else (2.0 * turn,)):
                x, y = ex + turn * 1.4, -0.4
                f.dot((hc[0] + x * ca - y * sa, hc[1] + x * sa + y * ca), 0.75, "k")
            if abs(turn) >= 0.5:
                f.dot((hc[0] + turn * 3.9 * ca, hc[1] + turn * 3.9 * sa + 0.6), 1.3, tone(hl, "h"))
        else:
            for p, tn in hands:
                f.dot(p, 2.6, tn)
        return top, hc

    # one function per move: draw pose i of it (the "LEFT" side; the right side is drawn mirrored)
    def d_neck(f, i):
        _, hc = front(f, head=(0, -42)[i], hl="h")
        if i:
            f.arc((0, -28), 11, 11, -100, -150, 1.4, "m")

    def d_turn(f, i):
        _, hc = front(f, turn=(0, -1)[i], hl="h")
        if i:
            a, b = (hc[0] - 6.5, hc[1] + 0.5), (hc[0] - 12.0, hc[1] + 0.5)
            f.line([a, b], 1.4, "m")
            f.arrow_head(a, b, "m")

    def d_shrug(f, i):
        up = (4.0, -0.5)[i]
        top, _ = front(f, shrug=(up, up), hl="s", arms=(A(172, 178), A(-172, -178)))
        for sx in (-1, 1):
            x = sx * 12.5
            if i == 0:
                f.line([(x, -27), (x, -34)], 1.4, "m"); f.arrow_head((x, -27), (x, -34.5), "m")
            else:
                f.line([(x, -33), (x, -26)], 1.4, "m"); f.arrow_head((x, -33), (x, -25.5), "m")

    def d_rolls(f, i):
        off = ((1.0, -2.4), (-2.4, -0.4), (0.6, 1.8))[i]
        s, _ = side(f, sh=off)
        base = (s[0] - off[0] - 0.5, s[1] - off[1] + 0.5)
        f.arc(base, 5.0, 5.0, 70 - i * 15, -200 - i * 15, 1.4, "m")
        f.dot(s, 2.2, "a")

    def d_chest(f, i):
        if i == 0:
            arms = (P(6.5, -36.0, 1.5, -37.5), P(-6.5, -36.0, -1.5, -37.5))
        else:
            arms = (P(13.0, -35.5, 3.0, -38.0), P(-13.0, -35.5, -3.0, -38.0))
        front(f, arms=arms, hl="Aa" if i else "")

    def d_twist(f, i):
        if i == 0:
            front(f)
            return
        front(f, turn=-1, sw=3.5, t=-3, arms=(P(2.0, -21.0, -6.0, -15.0), P(-9.0, -22.5, -9.5, -16.5)), far_l=True)
        f.arc((0, -20), 11, 3.5, 10, 170, 1.6, "m")

    def d_wrist(f, i):
        near = A(90, 90)
        s, _ = side(f, arms=(near, T(9.0, -28.5 + (-4.0 if i == 0 else 4.0), -1)), hl="A")
        w = (s[0] + UARM + FARM, s[1])
        tip = (w[0] + 1.0, w[1] + (-6.0 if i == 0 else 6.0))
        f.line([w, tip], 2.6, "a")
        f.arc(w, 7.5, 7.5, 10 if i == 0 else -10, -50 if i == 0 else 50, 1.3, "m")

    def hand(f, cx, cy, spread, flip):
        """A hand seen from the back, fingers up: a soft fist or spread fingers. flip mirrors the thumb."""
        tn = "a" if spread else "b"
        f.box(cx - 5, cy - 4, 10, 11, 3.5, tn)
        if not spread:
            f.box(cx - 5.5, cy - 4, 11, 11.5, 3.5, tn)
        if spread:
            for k, a in enumerate((-24, -8, 8, 24)):
                base = (cx - 3.6 + k * 2.4, cy - 3)
                f.line([base, _p(base, a, (6.5, 8.0, 7.5, 6.0)[k])], 2.0, tn)
            b = (cx + 4.5 * flip, cy + 2)
            f.line([b, _p(b, 62 * flip, 6.0)], 2.2, tn)
        else:
            f.box(cx - 5.5, cy - 9, 11, 7, 3, tn)
            for k in range(1, 4):
                f.line([(cx - 5.5 + k * 2.75, cy - 8), (cx - 5.5 + k * 2.75, cy - 4.5)], 0.8, "k")
            f.line([(cx + 4.5 * flip, cy + 1), (cx + 1.0 * flip, cy - 1.5)], 2.0, tn)

    def d_fingers(f, i):
        hand(f, -11, -24, i == 1, -1)
        hand(f, 11, -24, i == 1, 1)

    def d_ankle(f, i):
        foot = (35, 100, 160)[i]
        side(f, legs=(A(90, 128, foot), SIT_FAR), hl="L")
        ank = _p(_p((-4, -14), 90, THIGH), 128, SHIN)
        f.arc(ank, 7, 7, 200, -100, 1.3, "m")

    def d_fold(f, i):
        if i == 0:
            side(f)
        else:
            side(f, t=68, head=40, arms=(A(160, 168), A(156, 165)), hl="t")

    def d_four(f, i):
        legs = (P(6, -12, 6.5, -2.5, 100), P(-12.0, -16.0, 5.5, -15.0, 110))
        arms = (P(8.5, -21, 4.5, -17.5), P(-9.5, -21, -10.5, -18.0))
        if i == 0:
            front(f, legs=legs, arms=arms, hl="l")
        else:
            front(f, legs=legs, arms=(P(8.0, -19, 3.5, -17.5), P(-9.0, -19, -10.5, -18.0)), tl=0.72, head=0, hl="l")

    def d_catcow(f, i):
        knees = (T(6.5, -16, -1), T(6.0, -16.5, -1))
        if i == 0:
            side(f, t=12, head=45, curve=3.2, arms=knees, hl="t")
        else:
            side(f, t=4, head=-18, curve=-2.6, arms=knees, hl="t")

    def d_reach(f, i):
        if i == 0:
            arms = (P(10.5, -32.5, 2.5, -40.5), P(-10.5, -32.5, -2.5, -40.5))
        else:
            arms = (T(1.5, -43.5, 1), T(-1.5, -43.5, -1))
        front(f, arms=arms, hl="Aa")

    def d_hug(f, i):
        if i == 0:
            side(f, legs=(A(55, 175), SIT_FAR), arms=(T(5.0, -19.0, 1), T(4.0, -19.0, 1)), hl="L")
        else:
            side(f, t=6, legs=(A(18, 172), SIT_FAR), arms=(T(2.5, -18.0, 1), T(1.5, -18.5, 1)), hl="L")

    def d_pushup(f, i):
        ank, hnd = (-15.5, -3.0), (12.0, -24.0)
        sh = ((6.0, -31.0), (1.5, -34.5))[i]                # shoulder: near the desk (arms bent) or away (straight)
        a = math.degrees(math.atan2(sh[0] - ank[0], ank[1] - sh[1]))
        hip = _p(ank, a, THIGH + SHIN - 0.5)
        side(f, hip=hip, t=a, head=-10, seat=False, desk=(10, -23), ground=True,
             legs=(T(ank[0], ank[1], -1, 125), T(ank[0] + 1, ank[1], -1, 125)),
             arms=(T(hnd[0], hnd[1], -1), T(hnd[0] - 1, hnd[1], -1)), hl="Aa")

    def d_bend(f, i):
        if i == 0:
            front(f, stand=True, arms=(A(55, 30), A(-170, -178)), hl="A")
        else:
            front(f, stand=True, t=-20, head=-6, arms=(A(-16, -66), A(-162, -172)), hl="tA")

    def d_calf(f, i):
        lift = (0.0, 2.0)[i]
        ank, foot = (-5.0, -2.5 - lift), (90, 148)[i]
        side(f, hip=(-5, -24 - lift), seat=False, desk=(1, -22), ground=True,
             legs=(T(ank[0], ank[1], 1, foot), T(ank[0] + 1, ank[1], 1, foot)),
             arms=(T(2.5, -23.5, -1), A(185, 178)), hl="Ll")
        if i:
            f.line([(-11, -2), (-11, -9)], 1.4, "m")
            f.arrow_head((-11, -2), (-11, -9.5), "m")

    def d_quad(f, i):
        shin = (-95, -22)[i]
        knee = _p((-4, -24), 184, THIGH)
        ank = _p(knee, shin, SHIN)
        side(f, hip=(-4, -24), seat=False, desk=(1, -22), ground=True,
             legs=(A(184, shin, shin - 90), T(-3.0, -2.5, 1)),
             arms=(T(ank[0] - 0.5, ank[1], 1), T(2.0, -23.5, -1)), hl="L")

    def d_dog(f, i):
        if i == 0:
            side(f, hip=(-12, -24), t=58, head=-20, seat=False, desk=(10, -22), ground=True,
                 legs=(T(-16, -2.5, 1), T(-15, -2.5, 1)), arms=(T(13, -23.5, -1), T(12, -23.5, -1)), hl="t")
        else:
            side(f, hip=(-16, -24), t=96, head=20, seat=False, desk=(10, -22), ground=True,
                 legs=(T(-16, -2.5, 1), T(-15, -2.5, 1)), arms=(T(13, -23.5, 1), T(12, -23.5, 1)), hl="t")

    def d_march(f, i):
        up, down = A(96, 180, 100), T(-1, -2.5, 1)
        if i == 0:
            side(f, hip=(-2, -24), seat=False, ground=True, legs=(up, down), arms=(A(205, 190), A(155, 110)), hl="L")
        else:
            side(f, hip=(-2, -24), seat=False, ground=True, legs=(T(-2, -2.5, 1), A(96, 180, 100)),
                 arms=(A(150, 105), A(205, 190)), hl="l")

    def eye(f, cx, cy, rx, ry, px, py, ir):
        f.line([(cx + rx * math.cos(math.radians(a)), cy - ry * math.sin(math.radians(a))) for a in range(0, 181, 12)],
               1.8, "b")
        f.line([(cx + rx * math.cos(math.radians(a)), cy + ry * 0.8 * math.sin(math.radians(a))) for a in range(0, 181, 12)],
               1.8, "b")
        f.dot((cx + px, cy + py), ir, "a")
        f.dot((cx + px, cy + py), ir * 0.45, "k")
        f.dot((cx + px - ir * 0.35, cy + py - ir * 0.4), ir * 0.22, "b")

    def d_far(f, i):
        eye(f, -18, -30, 9, 6.5, 2.5, 0, 3.4)
        f.line([(10, -16), (18, -30), (23, -23), (26, -27), (30, -16)], 1.8, "p")
        f.dot((22, -37), 2.6, "p")
        for k in range(4):
            x = -6 + k * 4.5 + (2.2 if i else 0)
            f.dot((x, -30 + k * 0.6), 0.9, "m")
        f.line([(-28, -16), (30, -16)], 1.0, "q")

    def d_palm(f, i):
        if i == 0:
            _, hc = front(f, arms=(P(9.5, -19.5, 1.5, -23.0), P(-9.5, -19.5, -1.5, -23.0)), hl="Aa")
            for sx in (-1, 1):
                f.line([(sx * 4.5, -27), (sx * 6.5, -29), (sx * 5.0, -31)], 1.0, "m")
        else:
            front(f, arms=(P(10.0, -25.0, 2.4, -35.0), P(-10.0, -25.0, -2.4, -35.0)), hands_over=True, hl="Aa")

    def d_look(f, i):
        px, py = ((0, -4.0), (8.0, 0), (0, 3.5), (-8.0, 0))[i]
        eye(f, 0, -30, 20, 12, px, py, 5.6)

    def d_box(f, i):
        q = (0.55, 1.0, 0.55, 0.15)[i % 4]
        h = 8 + 14 * q
        f.box(-22, -47, 44, 44, 6, "q")
        f.box(int(-h), int(-25 - h), int(2 * h), int(2 * h), 4, "a")

    DRAW = {"neck": d_neck, "turn": d_turn, "shrug": d_shrug, "rolls": d_rolls, "chest": d_chest, "twist": d_twist,
            "wrist": d_wrist, "fingers": d_fingers, "ankle": d_ankle, "fold": d_fold, "four": d_four, "catcow": d_catcow,
            "reach": d_reach, "hug": d_hug, "pushup": d_pushup, "bend": d_bend, "calf": d_calf, "quad": d_quad,
            "dog": d_dog, "march": d_march, "far": d_far, "palm": d_palm, "look": d_look, "box": d_box}
    FIG_X, FIG_Y = 52, 62                    # where the figure's floor point sits on the screen
    # seated moves are drawn larger: the figure is shorter than a standing one
    SCALE = dict({m: 1.22 for m in MOVES}, reach=1.08, pushup=1.0, bend=1.0, calf=1.0, quad=1.0, dog=1.0, march=1.0,
                 fingers=1.3, far=1.0, look=1.0, box=1.0)

    def figure(mid, pose):
        f = Fig()
        DRAW[mid](f, pose)
        return f

    # ---------------------------------------------------------------- days
    def local_day(t):
        try:
            return datetime.date.fromtimestamp(t)
        except (OverflowError, OSError, ValueError):
            return datetime.date(1970, 1, 1)

    def clean_log(v):
        """Saved seconds per day -> {iso day: seconds}, the newest KEEP_DAYS days only."""
        out = {}
        if isinstance(v, dict):
            for k, s in v.items():
                try:
                    datetime.date.fromisoformat(k)
                except (TypeError, ValueError):
                    continue
                if type(s) in (int, float) and 0 <= s <= 86400:
                    out[k] = float(s)
        return dict(sorted(out.items())[-KEEP_DAYS:])

    def clean(d):
        """Saved data -> (routine, interval, log, active seconds, when saved)."""
        d = d if isinstance(d, dict) else {}
        sel = d["sel"] if type(d.get("sel")) is int and 0 <= d["sel"] < len(ROUTINES) else 0
        every = d["every"] if type(d.get("every")) is int and d["every"] in EVERY else 50
        acc = d.get("acc")
        acc = float(acc) if type(acc) in (int, float) and 0 <= acc <= 3600 * 2 else 0.0
        at = d.get("at")
        at = float(at) if type(at) in (int, float) and 1 <= at <= 1e11 else 0.0
        return sel, every, clean_log(d.get("log")), acc, at

    def streak(log, today):
        """Days in a row with at least half a minute of stretching, ending today (or yesterday, if today has none yet)."""
        d = today if log.get(today.isoformat(), 0) >= DAY_MIN_S else today - datetime.timedelta(days=1)
        n = 0
        while log.get(d.isoformat(), 0) >= DAY_MIN_S and n < 9999:
            n += 1
            d -= datetime.timedelta(days=1)
        return n

    def week(log, today):
        """Minutes of the last seven days (oldest first) and their weekday letters."""
        days = [today - datetime.timedelta(days=6 - k) for k in range(7)]
        return [int(log.get(d.isoformat(), 0) // 60) for d in days], "".join("MTWTFSS"[d.weekday()] for d in days)

    # ---------------------------------------------------------------- the app
    class App:
        def __init__(self, now=time.time, mono=time.monotonic, keys=None, day=local_day, persist=True, saved=None,
                     sound=None, host=None):
            self.now, self.mono, self.day, self.persist, self.sound = now, mono, day, persist, sound
            self.keys = keys or (lambda: SEEN[0])
            self.host = ("PAGE_FUNCS" in globals()) if host is None else host     # running as a page of the carousel
            d = {"sel": 0, "every": 50, "log": {}, "acc": 0.0, "at": 0.0}
            self.sel, self.every, self.log, self.acc, at = clean(saved if saved is not None else
                                                                 load_settings(d) if persist else d)
            if not 0 <= now() - at < AWAY_S:              # saved long ago: that pause was a break
                self.acc = 0.0
            m = mono()
            self.view, self.run, self.pos, self.spent, self.paused = "list", None, 0.0, 0.0, False
            self.done, self.done_until, self.remind_until, self.armed_until = None, 0.0, 0.0, 0.0
            self.last, self.saved_at, self.seen_n, self.key_at = m, m, self.keys(), None
            self.hint_until = m + 8
            self._tick()
        def start(self):
            if self.sound is None:
                self.sound = beep
        def stop(self):
            self._save()
        def state(self):
            return {"sel": self.sel, "every": self.every, "log": {k: round(v, 1) for k, v in self.log.items()},
                    "acc": round(self.acc, 1), "at": float(self.now())}
        def _save(self):
            self.saved_at = self.mono()
            if self.persist:
                save_settings(self.state())
        def _beep(self, *tones):
            try:
                if self.sound:
                    self.sound(*tones)
            except Exception:
                pass
        # -- the routine
        def _step(self):
            st = STEPS[self.run]
            for k in range(len(st) - 1, -1, -1):
                if self.pos >= st[k][4]:
                    return k
            return 0
        def _begin(self, r):
            self.run, self.pos, self.spent, self.paused = r, 0.0, 0.0, False
            self.done, self.remind_until, self.armed_until = None, 0.0, 0.0
        def _finish(self):
            m = self.mono()
            self.done = {"r": self.run, "spent": int(self.spent + 0.5)}
            self.run, self.view, self.acc, self.done_until = None, "list", 0.0, m + DONE_S
            self._save()
        def _advance(self, dt, t):
            old = self._step()
            self.pos += dt
            self.spent += dt
            k = self.day(t - dt).isoformat()             # the day the second began in
            self.log[k] = min(86400.0, self.log.get(k, 0.0) + dt)
            if len(self.log) > KEEP_DAYS:
                self.log = dict(sorted(self.log.items())[-KEEP_DAYS:])
            if self.pos >= TOTAL[self.run] - 1e-6:
                self._beep((660, 120), (880, 120), (1320, 260))
                self._finish()
                return
            new = self._step()
            if new != old:
                st = STEPS[self.run]
                if st[new][0] != st[old][0]:
                    self._beep((880, 110), (1175, 160))    # the next move
                else:
                    self._beep((740, 160))                 # the other side
        def _tick(self):
            m, t = self.mono(), self.now()
            dt, self.last = m - self.last, m
            n = self.keys()
            if n != self.seen_n:
                self.seen_n, self.key_at = n, m
            gap = not 0 <= dt <= GAP_S                      # the PC slept, or the clock jumped
            if self.run is not None:
                if gap:
                    self.paused = True
                elif not self.paused:
                    self._advance(dt, t)
            elif self.every and m >= self.remind_until:
                idle = m - self.key_at if self.key_at is not None else 0.0
                if gap:
                    if dt >= AWAY_S:
                        self.acc = 0.0
                elif idle >= AWAY_S:
                    self.acc = 0.0
                elif idle < ACTIVE_S:
                    self.acc += dt
                if self.acc >= self.every * 60:
                    self.acc, self.remind_until = 0.0, m + ALERT_S
                    self._beep((660, 150), (990, 220))
                    self._save()
            if self.done and m >= self.done_until:
                self.done = None
            if m - self.saved_at >= 60:
                self._save()
        def on_key(self, key):
            self._tick()
            m = self.mono()
            armed, self.armed_until = m < self.armed_until, 0.0
            self.hint_until = m + 6
            if m < self.remind_until:                       # the reminder: INS (F9) stretches, any other key: later
                self.remind_until = 0.0
                if key == "F9":
                    self._begin(0)
            elif self.run is not None:
                if key == "F9":
                    self.paused = not self.paused
                elif key == "F10":
                    st, k = STEPS[self.run], self._step()
                    nxt = [s for s in st if s[0] > st[k][0]]
                    if nxt:
                        self.pos = float(nxt[0][4])
                    else:
                        self._finish()
                elif key == "F11":
                    if armed:
                        self._finish()
                    else:
                        self.armed_until = m + CONFIRM_S
            elif self.done:                                 # any key puts the finished screen away
                self.done = None
            elif key == "F9":
                self._begin(self.sel)
            elif key == "F10":
                if self.view == "remind":
                    self.every = EVERY[(EVERY.index(self.every) + 1) % len(EVERY)]
                    if self.every:                         # a shorter interval never fires at once
                        self.acc = min(self.acc, self.every * 60.0 - 60)
                else:
                    self.view, self.sel = "list", (self.sel + 1) % len(ROUTINES)
            elif key == "F11":
                self.view = {"list": "today", "today": "remind"}.get(self.view, "list")
            self._save()
        def snapshot(self):
            self._tick()
            m = self.mono()
            today = self.day(self.now())
            mins, letters = week(self.log, today)
            s = dict(host=self.host, hint=m < self.hint_until, hs=int(m // 3) % 2 if m < self.hint_until else 0,
                     today=mins[-1], streak=streak(self.log, today), week=mins, days=letters, sel=self.sel,
                     every=self.every, alert=False)
            if m < self.remind_until:
                s.update(view="alert", alert=True, mins=self.every)
            elif self.run is not None:
                st, k = STEPS[self.run], self._step()
                mv, mid, side, secs, start = st[k]
                el = max(0, int(self.pos - start))
                left = max(1, int(math.ceil(start + secs - self.pos - 1e-6)))
                pose = pose_at(mid, el, secs)
                nxt = ""
                if left <= NEXT_S:
                    if k + 1 < len(st):
                        nxt = "NEXT: " + (SIDES[1] + " SIDE" if st[k + 1][0] == mv else MOVES[st[k + 1][1]][0])
                    else:
                        nxt = "LAST ONE, ALMOST DONE"
                s.update(view="run", r=self.run, k=mv + 1, n=len(ROUTINES[self.run][1]), mid=mid, side=side, left=left,
                         secs=secs, el=el, pose=pose, cue=cue_of(mid, pose, side), nxt=nxt, paused=self.paused,
                         armed=m < self.armed_until, pct=int(100 * self.pos / TOTAL[self.run]))
            elif self.done:
                s.update(view="done", spent=self.done["spent"], r=self.done["r"])
            else:
                s.update(view=self.view, next_in=int(math.ceil((self.every * 60 - self.acc) / 60.0)) if self.every else 0)
            return s

    def attention(s):
        """Inside the carousel: come to the front when it is time to move, for at most a minute or until a key."""
        return bool(s.get("alert"))

    # ---------------------------------------------------------------- drawing the screens
    def keys_of(s):
        return ("INS+1", "INS+2", "INS+3") if s.get("host") else ("INS", "INS+>", "INS+BKSP")

    def hint_of(s):
        k0, k1, k2 = keys_of(s)
        v = s["view"]
        if v == "run":
            return [k0 + (" GO  " if s["paused"] else " PAUSE  ") + k1 + " SKIP", k2 + " TWICE: END"]
        if v == "list":
            return [k0 + " GO  " + k1 + " NEXT", k2 + " MORE VIEWS"]
        if v == "today":
            return [k0 + " START " + ROUTINES[s["sel"]][0], k2 + " REMINDER"]
        if v == "remind":
            return [k1 + " CHANGE", k2 + " ROUTINES"]
        return ["ANY KEY: OK"]

    def mmss(secs):
        return "%d:%02d" % divmod(max(0, int(secs)), 60)

    def draw_box(cv, s, ox, oy):
        """Box breathing: the square grows while you breathe in, stays, shrinks while you breathe out, stays."""
        el = s["el"]
        phase, inner = (el // 4) % 4, el % 4
        q = ((inner + 1) / 4.0, 1.0, 1 - (inner + 1) / 4.0, 0.0)[phase]
        h = int(round(8 + 14 * q))
        cy = oy - 25
        cv.rframe(ox - 22, cy - 22, 44, 44, 6, GRAY5, 1.0)
        cv.rframe(ox - h, cy - h, 2 * h, 2 * h, 4 if h > 10 else 3, ACCENT, 2.0)
        side = (inner + 1) / 4.0                            # a dot runs once round the outer square per breath
        corners = ((ox - 22, cy + 22), (ox - 22, cy - 22), (ox + 22, cy - 22), (ox + 22, cy + 22))
        a, b = corners[phase], corners[(phase + 1) % 4]
        cv.dot(a[0] + (b[0] - a[0]) * side, a[1] + (b[1] - a[1]) * side, 2.4, LABEL)
        csmooth(cv, "%d" % (4 - inner), cy - 6, 12, LABEL, 0.17, ox)

    def render_run(cv, s):
        mid, paused = s["mid"], s["paused"]
        title = MOVES[mid][0]
        draw_smooth(cv, title, L, 2, fit_size(title, 84, (8, 7), 0.17), LABEL2 if paused else ACCENT, 0.17)
        rsmooth(cv, "%d/%d" % (s["k"], s["n"]), R, 2, 8, LABEL2, 0.14)
        if mid == "box":
            draw_box(cv, s, FIG_X, FIG_Y)
            cue = MOVES[mid][1][(s["el"] // 4) % 4]
        else:
            figure(mid, s["pose"]).paint(cv, FIG_X, FIG_Y, s["side"] == 1, None, SCALE[mid])
            cue = s["cue"]
        rx, ry = 111, 31
        col = GRAY2 if paused else ACCENT
        cv.ring(rx, ry, 16, 4, tuple(v // 5 for v in ACCENT))
        cv.ring(rx, ry, 16, 4, col, s["left"] / float(max(1, s["secs"])))
        csmooth(cv, "%d" % s["left"], ry - 6, 12, LABEL2 if paused else LABEL, 0.17, rx)
        if paused:
            csmooth(cv, "PAUSED", 52, 7, SYS_ORANGE, 0.16, rx)
        elif s["side"] is not None:
            csmooth(cv, SIDES[s["side"]] + " SIDE", 52, 7, LABEL2, 0.15, rx)
        csmooth(cv, cue, 66, fit_size(cue, R - L + 1, (8, 7), 0.15), LABEL, 0.15)
        if s["armed"]:
            footer(cv, "END? " + keys_of(s)[2] + " AGAIN", SYS_ORANGE)
        elif s["hint"]:
            footer(cv, hint_of(s)[s["hs"] % 2])
        elif s["nxt"]:
            footer(cv, s["nxt"], ACCENT)
        else:
            bar(cv, CX - 30, 79, 60, 3, s["pct"] / 100.0, GRAY2, GRAY5)

    def render_alert(cv, s):
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        csmooth(cv, "TIME TO MOVE", 5, 12, BLACK, 0.19)
        figure("bend", 0).paint(cv, 50, 74, False, INK_ALERT, 0.85)
        rx = 101
        csmooth(cv, "%d MIN" % s["mins"], 26, 11, BLACK, 0.18, rx)
        csmooth(cv, "AT THE DESK", 41, 7, BLACK, 0.16, rx)
        csmooth(cv, keys_of(s)[0] + ": 1 MIN", 55, 7, BLACK, 0.18, rx)
        csmooth(cv, "STRETCH", 65, 7, BLACK, 0.18, rx)
        footer(cv, "ANY OTHER KEY: LATER", (20, 80, 78))

    def render_list(cv, s):
        header(cv, "DESK STRETCH", ACCENT, "MIN", GRAY2)
        for i, (name, moves) in enumerate(ROUTINES):
            y = 13 + i * 12
            on = i == s["sel"]
            if on:
                cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 5, GRAY6)
                cv.dot(L + 3, y + 5.5, 2, ACCENT)
            draw_smooth(cv, name, L + 9, y + 2, 7, LABEL if on else LABEL2, 0.16 if on else 0.15)
            rsmooth(cv, "%d" % max(1, int(TOTAL[i] / 60.0 + 0.5)), R - 3, y + 2, 7, ACCENT if on else GRAY2, 0.16)
        if s["hint"]:
            footer(cv, hint_of(s)[s["hs"] % 2])
        elif s["every"]:
            footer(cv, "TIME TO MOVE IN %d MIN" % s["next_in"], GRAY2)
        else:
            footer(cv, "REMINDER OFF", GRAY2)

    def render_today(cv, s):
        header(cv, "TODAY", ACCENT, "LAST 7 DAYS")
        cx = 48
        csmooth(cv, "%d" % s["today"], 15, 20, LABEL if s["today"] else GRAY2, 0.17, cx)
        csmooth(cv, "MIN TODAY", 39, 7, LABEL2, 0.15, cx)
        n = s["streak"]
        csmooth(cv, "%d DAY%s" % (n, "" if n == 1 else "S"), 50, 9, ACCENT if n else GRAY2, 0.17, cx)
        csmooth(cv, "IN A ROW", 63, 7, LABEL2, 0.15, cx)
        top = max(10, max(s["week"]))
        for k, v in enumerate(s["week"]):
            x = 82 + k * 8
            cv.rrect(x, 18, 5, 44, 2.5, GRAY6)
            if v:
                h = max(5, int(44 * min(v, top) / float(top) + 0.5))
                cv.rrect(x, 62 - h, 5, h, 2.5, ACCENT if k == 6 else ACC_DIM)
            csmooth(cv, s["days"][k], 66, 7, LABEL if k == 6 else GRAY2, 0.15, x + 2.5)
        if s["hint"]:
            footer(cv, hint_of(s)[s["hs"] % 2])
        else:
            footer(cv, "WEEK: %d MIN" % sum(s["week"]), GRAY2)

    def render_remind(cv, s):
        on = s["every"] > 0
        header(cv, "REMINDER", ACCENT, "ON" if on else "OFF", LABEL2 if on else GRAY2)
        if on:
            csmooth(cv, "%d" % s["every"], 15, 20, LABEL, 0.17)
            csmooth(cv, "MIN AT THE KEYBOARD", 40, 7, LABEL2, 0.15)
        else:
            csmooth(cv, "OFF", 17, 16, GRAY2, 0.17)
            csmooth(cv, "NO REMINDERS", 40, 7, LABEL2, 0.15)
        for k, v in enumerate(EVERY):
            x = X0 + 3 + k * 23
            sel = v == s["every"]
            if sel:
                cv.rrect(x, 52, 21, 12, 6, ACCENT)
            else:
                cv.rframe(x, 52, 21, 12, 6, GRAY4, 1.0)
            csmooth(cv, "OFF" if not v else "%d" % v, 55, 7, BLACK if sel else LABEL2, 0.16, x + 10.5)
        if s["hint"]:
            footer(cv, hint_of(s)[s["hs"] % 2])
        else:
            footer(cv, "THEN 1 MIN TO STRETCH" if on else "STRETCH WHEN YOU LIKE", GRAY2)

    def render_done(cv, s):
        header(cv, ROUTINES[s["r"]][0] if s["r"] is not None else "DESK STRETCH", ACCENT)
        csmooth(cv, "WELL DONE", 16, 11, ACCENT, 0.18)
        csmooth(cv, mmss(s["spent"]), 33, 18, LABEL, 0.17)
        csmooth(cv, "STRETCHED", 55, 7, LABEL2, 0.15)
        tail = "TODAY %d MIN" % s["today"] + ("   STREAK %d" % s["streak"] if s["streak"] else "")
        csmooth(cv, tail, 66, 7, LABEL2, 0.15)
        footer(cv, "ANY KEY: OK")

    def render(s):
        cv = Canvas()
        {"run": render_run, "alert": render_alert, "list": render_list, "today": render_today, "remind": render_remind,
         "done": render_done}.get(s.get("view"), render_list)(cv, s)
        return cv

    # ---------------------------------------------------------------- previews and checks
    class Fake:
        """Clocks and a key counter for previews and checks; days are UTC days so the checks do not depend on a zone."""
        def __init__(self, hour=9.0):
            self.t = (datetime.date(2026, 12, 2) - datetime.date(1970, 1, 1)).days * 86400.0 + hour * 3600
            self.m, self.n, self.beeps, self.a = 500.0, 0, [], None
        def day(self, t):
            return datetime.date(1970, 1, 1) + datetime.timedelta(days=int(t // 86400))
        def go(self, secs, step=1.0, typing=False):
            """Let time pass in steps, as the once-a-second snapshot would; return the app's last snapshot."""
            s = None
            while secs > 1e-9:
                d = min(step, secs)
                self.t += d; self.m += d; secs -= d
                if typing:
                    self.n += 1
                if self.a:
                    s = self.a.snapshot()
            return s
        def app(self, saved=None, host=False):
            self.a = App(lambda: self.t, lambda: self.m, lambda: self.n, self.day, persist=False, saved=saved,
                         sound=lambda *x: self.beeps.append(x), host=host)
            return self.a

    def sample_log(f):
        today = f.day(f.t)
        return {(today - datetime.timedelta(days=k)).isoformat(): v for k, v in
                enumerate((240.0, 300.0, 0.0, 480.0, 600.0, 180.0, 300.0))}

    def previews():
        f = Fake(10.5)
        a = f.app({"sel": 1, "every": 50, "log": sample_log(f), "acc": 0.0, "at": f.t})
        a.on_key("F9")
        f.go(133)                                           # 3 s into the chest opener: elbows wide
        a.hint_until = 0
        one = a.snapshot()
        g = Fake(15.0)
        b = g.app({"sel": 3, "every": 50, "log": sample_log(g), "acc": 600.0, "at": g.t})
        b.hint_until = 0
        two = b.snapshot()
        h = Fake(16.0)
        c = h.app({"sel": 0, "every": 50, "log": sample_log(h), "acc": 50 * 60 - 5.0, "at": h.t})
        three = h.go(6, typing=True)
        return [("1_stretch.png", one), ("2_routines.png", two), ("3_reminder.png", three)]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        # the moves and routines themselves
        check("24 moves, all drawn", (len(MOVES), set(DRAW) == set(MOVES)), (24, True))
        check("every move is in a routine", set(MOVES) - {m for _, r in ROUTINES for m, _ in r}, set())
        check("routine lengths in seconds", TOTAL, [60, 278, 290, 174, 290])
        for mid, mv in MOVES.items():
            n = n_poses(mid)
            if not 2 <= n <= 4:
                ok = False; print("FAIL poses of", mid, n)
            for p in range(n):
                for side in ((0, 1) if mv[2] == 2 else (None,)):
                    cue = cue_of(mid, p, side)
                    if smooth_width(cue, 7, 0.15) > R - L + 1 or "{" in cue:
                        ok = False; print("FAIL cue too long", cue)
                    f = figure(mid, p)
                    for mirror in (False, True):
                        x0, x1, y0, y1 = f.bounds(FIG_X, FIG_Y, mirror, SCALE[mid])
                        if x0 < X0 or x1 > 92 or y0 < 10.5 or y1 > 64:
                            ok = False; print("FAIL pose outside its box", mid, p, mirror, (x0, x1, y0, y1))
                    cv = Canvas()
                    f.paint(cv, FIG_X, FIG_Y, side == 1, None, SCALE[mid])
                    if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] != b"\0\0\0" for y in range(H) for x in
                           list(range(X0)) + list(range(X1 + 1, W))):
                        ok = False; print("FAIL drawn outside the safe area", mid, p)
            if smooth_width("NEXT: " + mv[0], 7, 0.15) > R - L + 1:
                ok = False; print("FAIL title too long", mv[0])
        check("poses: rep cycles, phase runs once", ([pose_at("neck", e, 20) for e in range(0, 9, 2)],
                                                     [pose_at("wrist", e, 20) for e in (0, 9, 10, 19)],
                                                     [pose_at("palm", e, 30) for e in (0, 9, 10, 29)]),
              ([0, 1, 0, 1, 0], [0, 0, 1, 1], [0, 0, 1, 2]))
        check("cues", (cue_of("neck", 1, 0), cue_of("neck", 0, 1), cue_of("shrug", 1, None), cue_of("wrist", 0, 1)),
              ("TILT HEAD LEFT", "TILT HEAD RIGHT", "LET THEM DROP", "RIGHT FINGERS UP"))
        # a whole routine on the clock: QUICK BREAK = reach 20, neck 10 + 10, rolls 20
        f = Fake(); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["view"], s["sel"], s["every"], s["today"], s["streak"], s["hint"], attention(s)),
              ("list", 0, 50, 0, 0, True, False))
        a.on_key("F9")
        s = a.snapshot()
        check("F9 starts the routine", (s["view"], s["mid"], s["k"], s["n"], s["left"], s["side"], s["cue"]),
              ("run", "reach", 1, 3, 20, None, "HANDS UP"))
        s = f.go(15)
        check("five seconds left: the next move is named", (s["left"], s["nxt"]), (5, "NEXT: NECK TILT"))
        check("no sound yet", f.beeps, [])
        s = f.go(5)
        check("next move, left side", (s["mid"], s["side"], s["left"], s["cue"], s["k"]), ("neck", 0, 10, "TILT HEAD LEFT", 2))
        check("with the next-move sound", f.beeps, [((880, 110), (1175, 160))])
        s = f.go(6)
        check("before the switch", (s["left"], s["nxt"]), (4, "NEXT: RIGHT SIDE"))
        s = f.go(4)
        check("the other side", (s["mid"], s["side"], s["left"], s["cue"]), ("neck", 1, 10, "TILT HEAD RIGHT"))
        check("with the side sound", f.beeps[-1], ((740, 160),))
        s = f.go(10)
        check("the last move", (s["mid"], s["k"], s["left"]), ("rolls", 3, 20))
        s = f.go(16)
        check("the last seconds", s["nxt"], "LAST ONE, ALMOST DONE")
        s = f.go(4)
        check("done: one minute stretched", (s["view"], s["spent"], s["today"], s["streak"], s["r"]), ("done", 60, 1, 1, 0))
        check("the sounds: next, side, next, done", [len(b) for b in f.beeps], [2, 1, 2, 3])
        s = f.go(DONE_S - 1)
        check("the finished screen stays a while", s["view"], "done")
        s = f.go(1)
        check("then the list again", s["view"], "list")
        a.on_key("F9"); a.on_key("F10")
        check("a key put the done screen away... F9 started, F10 skipped", (a.snapshot()["mid"], a.snapshot()["view"]),
              ("neck", "run"))
        a.on_key("F11"); a.on_key("F11")
        check("the end twice", a.snapshot()["view"], "done")
        # pause, skip, end
        f = Fake(); a = f.app(); a.on_key("F10"); a.on_key("F9")
        s = a.snapshot()
        check("F10 picked the next routine", (s["mid"], s["n"], s["r"]), ("neck", 8, 1))
        f.go(7); a.on_key("F9")
        s = f.go(100)
        check("paused: time stands still", (s["paused"], s["left"], s["mid"], a.spent), (True, 13, "neck", 7.0))
        a.on_key("F9")
        s = f.go(3)
        check("resumed", (s["paused"], s["left"]), (False, 10))
        a.on_key("F10")
        s = a.snapshot()
        check("F10 skips the rest of the move, both sides", (s["mid"], s["side"], s["left"], s["k"]), ("turn", 0, 15, 2))
        check("a skip makes no sound", f.beeps, [])
        a.on_key("F11")
        s = a.snapshot()
        check("F11 asks first", (s["view"], s["armed"]), ("run", True))
        f.go(CONFIRM_S + 1)
        a.on_key("F11")
        check("the question times out, so this F11 only asks again", (a.snapshot()["view"], a.snapshot()["armed"]),
              ("run", True))
        a.on_key("F9"); a.on_key("F11")
        check("another key calls it off (and pauses)", (a.snapshot()["armed"], a.snapshot()["paused"]), (True, True))
        a.on_key("F11")
        s = a.snapshot()
        check("the second F11 ends it: the time done is kept", (s["view"], s["spent"], s["today"]), ("done", 16, 0))
        check("seconds in the log", round(a.log[f.day(f.t).isoformat()], 1), 16.0)
        a.on_key("F10")
        check("a key puts the done screen away and does nothing else", (a.snapshot()["view"], a.sel), ("list", 1))
        a.on_key("F9")
        for _ in range(len(ROUTINES[1][1])):
            a.on_key("F10")
        check("skipping past the last move finishes", a.snapshot()["view"], "done")
        g = Fake(); b = g.app(); b.on_key("F9"); g.go(5); g.t += 3600; g.m += 3600
        s = b.snapshot()
        check("the PC slept during a routine: it pauses", (s["view"], s["paused"], s["left"]), ("run", True, 15))
        # views
        f = Fake(); a = f.app()
        seq = []
        for _ in range(3):
            a.on_key("F11"); seq.append(a.snapshot()["view"])
        check("F11 cycles the views", seq, ["today", "remind", "list"])
        a.on_key("F11"); a.on_key("F11")
        seq = []
        for _ in range(5):
            a.on_key("F10"); seq.append(a.snapshot()["every"])
        check("F10 in the reminder view changes the interval", seq, [60, 0, 30, 45, 50])
        a.on_key("F11"); a.on_key("F10")
        check("F10 elsewhere picks the next routine", (a.snapshot()["view"], a.sel), ("list", 1))
        a.on_key("F11"); a.on_key("F10")
        check("from TODAY too, and shows the list", (a.snapshot()["view"], a.sel), ("list", 2))
        # the reminder
        f = Fake(); a = f.app()
        s = f.go(49 * 60, 10)
        check("no key information: all time counts", (s["view"], s["next_in"], attention(s)), ("list", 1, False))
        s = f.go(60, 10)
        check("50 minutes: time to move", (s["view"], attention(s), s["mins"]), ("alert", True, 50))
        check("with a sound", f.beeps[-1], ((660, 150), (990, 220)))
        s = f.go(ALERT_S - 10, 10)
        check("it asks for a while", attention(s), True)
        s = f.go(10, 10)
        check("but at most a minute, then silently waits for the next interval", (s["view"], attention(s), s["next_in"]),
              ("list", False, 50))
        f.go(50 * 60, 10)
        a.on_key("F10")
        s = a.snapshot()
        check("any other key answers it", (s["view"], attention(s), a.sel), ("list", False, 0))
        f.go(50 * 60, 10)
        check("again", a.snapshot()["view"], "alert")
        a.on_key("F9")
        s = a.snapshot()
        check("F9 on the reminder starts the quick stretch", (s["view"], s["r"], s["mid"], attention(s)),
              ("run", 0, "reach", False))
        s = f.go(30)
        check("stretching: no call", (s["view"], attention(s)), ("run", False))
        s = f.go(30)
        check("done: no call", (s["view"], attention(s), a.acc), ("done", False, 0.0))
        f = Fake(); a = f.app({"every": 30}); f.n = 1
        s = f.go(25 * 60, 10, typing=True)
        check("typing counts", s["next_in"], 5)
        s = f.go(100, 10)
        check("no key for under two minutes still counts", s["next_in"], 4)
        s = f.go(240, 10)
        check("over two minutes without a key does not", (s["next_in"], a.acc), (4, 1610.0))
        s = f.go(300, 10)
        check("ten minutes away counts as a break", s["next_in"], 30)
        s = f.go(30 * 60, 10, typing=True)
        check("the 30 minute interval", s["view"], "alert")
        f.go(60)
        f.t += 7200; f.m += 7200
        check("a sleeping PC is a break too", a.snapshot()["next_in"], 30)
        f = Fake(); a = f.app({"every": 0})
        s = f.go(5 * 3600, 30, typing=True)
        check("OFF: never", (s["view"], attention(s), s["next_in"], f.beeps), ("list", False, 0, []))
        f = Fake(); a = f.app({"every": 60, "acc": 3000.0, "at": f.t})
        a.on_key("F11"); a.on_key("F11"); a.on_key("F10"); a.on_key("F10")
        s = a.snapshot()
        check("a shorter interval leaves a minute, it does not fire at once", (s["every"], s["view"], s["next_in"]),
              (30, "remind", 1))
        # days, streak, week, midnight
        f = Fake(23 + 59.5 / 60); a = f.app({"log": {(f.day(f.t) - datetime.timedelta(days=1)).isoformat(): 120.0}})
        s = a.snapshot()
        check("yesterday keeps the streak alive", (s["streak"], s["today"]), (1, 0))
        a.on_key("F9"); s = f.go(60)
        d1, d2 = f.day(f.t - 86400).isoformat(), f.day(f.t).isoformat()
        check("a stretch across midnight is split between the days", (round(a.log[d1]), round(a.log[d2])), (30, 30))
        check("both days count: a streak of three", (s["streak"], s["today"], s["week"][-3:]), (3, 0, [2, 0, 0]))
        check("week letters", week({}, datetime.date(2026, 12, 2))[1], "TFSSMTW")
        lg = {(datetime.date(2026, 12, 2) - datetime.timedelta(days=k)).isoformat(): 60.0 for k in (0, 1, 2, 4, 5)}
        check("streak counts back to a gap", streak(lg, datetime.date(2026, 12, 2)), 3)
        check("too little is not a day", streak({"2026-12-02": 20.0}, datetime.date(2026, 12, 2)), 0)
        big = {(datetime.date(2026, 1, 1) + datetime.timedelta(days=k)).isoformat(): 61.0 for k in range(100)}
        check("only 60 days are kept", (len(clean_log(big)), min(clean_log(big))), (60, "2026-02-10"))
        # saved data
        st = json.loads(json.dumps(a.state()))
        check("saved state", (st["sel"], st["every"], len(st["log"])), (0, 50, 3))
        b = f.app(st)
        check("read back", (b.log == a.log, b.snapshot()["streak"]), (True, 3))
        base = (0, 50, {}, 0.0, 0.0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], {}, {"sel": 9, "every": 40, "log": [1], "acc": "x", "at": None},
                                  {"sel": True, "every": 50.0, "log": {"x": 5, "2026-13-40": 9, "2026-12-01": -1,
                                                                        "2026-12-02": "7", 5: 1},
                                   "acc": float("nan"), "at": float("inf")})], [base] * 5)
        check("a good save is kept", clean({"sel": 4, "every": 0, "log": {"2026-12-02": 90}, "acc": 61.5, "at": 9.0}),
              (4, 0, {"2026-12-02": 90.0}, 61.5, 9.0))
        f = Fake(); c = f.app({"acc": 900.0, "at": f.t - 60, "every": 30})
        check("a quick restart keeps the active time", c.snapshot()["next_in"], 15)
        c = f.app({"acc": 900.0, "at": f.t - 3600, "every": 30})
        check("a restart after a long pause starts again", c.snapshot()["next_in"], 30)
        check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), datetime.date(2026, 12, 2))
        def boom():
            raise OSError("speaker")
        f = Fake(); a = App(lambda: f.t, lambda: f.m, lambda: 0, f.day, persist=False, sound=boom)
        a.on_key("F9"); f.go(25); a.snapshot()
        check("a failing sound is survived", a.snapshot()["view"], "run")
        watch_key(0x41)
        check("the hook only counts", SEEN[0] > 0, True)
        e = App(persist=False)
        check("without arguments", (e.snapshot()["view"], attention(e.snapshot()), e.host), ("list", False, "PAGE_FUNCS" in globals()))
        # every screen draws, the hints fit, in the app and in the carousel
        f = Fake(); a = f.app({"log": sample_log(f)})
        snaps = [a.snapshot()]
        for host in (False, True):
            a.host = host
            for v in ("list", "today", "remind"):
                a.view = v
                for ev in (0, 30, 50):
                    a.every = ev
                    snaps += [a.snapshot(), dict(a.snapshot(), hint=False), dict(a.snapshot(), hs=1)]
            for r in range(len(ROUTINES)):
                a.sel = r
                a.run, a.pos = None, 0.0
                a._begin(r)
                for k, stp in enumerate(STEPS[r]):
                    a.pos = stp[4] + 0.5
                    for extra in ({}, {"hint": False}, {"hint": False, "nxt": "NEXT: DESK DOWN DOG"}, {"paused": True},
                                  {"armed": True}, {"hs": 1}):
                        snaps.append(dict(a.snapshot(), **extra))
                for el in range(48):
                    snaps.append(dict(snaps[-1], mid="box", el=el, side=None))
            a.run = None
            a.done = {"r": 2, "spent": 290}
            snaps.append(a.snapshot())
            snaps.append(dict(a.snapshot(), r=None, streak=0))
            a.done = None
            a.remind_until = f.m + 30
            snaps += [a.snapshot(), dict(a.snapshot(), mins=120)]
            a.remind_until = 0.0
        edge = bytes(X0 * 3)
        for sn in snaps:
            cv = render(sn)
            if any(cv.px[y * W * 3:(y * W + X0) * 3] != edge or cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3] != edge[:-3]
                   for y in range(H)):
                ok = False; print("FAIL drawn outside the safe area", sn["view"], sn.get("mid"))
            if attention(sn) not in (True, False):
                ok = False; print("FAIL attention", sn["view"])
            for h in hint_of(sn) + ["END? " + keys_of(sn)[2] + " AGAIN"]:
                if smooth_width(h, 7, 0.15) > R - L + 1:
                    ok = False; print("FAIL hint too long", h)
        for _, sn in previews():
            render(sn)
        print("deskyoga sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_breakreminder():
    APP = "breakreminder"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+T": "F10", "INS+L": "F11"}      # T: work time, L: later (snooze)
    WORKS = (20, 25, 30, 45, 50, 60)
    SNOOZE_S, ALERT_S = 300, 60    # F11 puts the break off this long; the page asks for attention at most this long
    ACTIVE_S, AWAY_S, GAP_S = 60, 180, 30   # input within 60 s = active; 180 s without = away; a longer tick = PC slept
    SEEN = [0]                     # key presses seen by the hook: a count only, written there and read by the app

    def watch_key(vk):
        SEEN[0] += 1

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]

    class Idle:
        """Seconds since the last keyboard or mouse input anywhere in Windows; None where that cannot be read."""
        def __init__(self):
            self.u = self.k = None
            self.tried = False
        def _load(self):
            self.tried = True
            if os.name != "nt":
                return
            try:
                u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
                u.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
                u.GetLastInputInfo.restype = ctypes.c_int
                k.GetTickCount.argtypes = []
                k.GetTickCount.restype = ctypes.c_uint32
                self.u, self.k = u, k
            except Exception:
                pass
        def seconds(self):
            if not self.tried:
                self._load()
            if not self.u:
                return None
            try:
                info = LASTINPUTINFO()
                info.cbSize = ctypes.sizeof(info)
                if not self.u.GetLastInputInfo(ctypes.byref(info)):
                    return None
                return ((self.k.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0    # both wrap after 49.7 days
            except Exception:
                return None

    def day_of(t):
        try:
            return datetime.date.fromtimestamp(t).isoformat()
        except (OverflowError, OSError, ValueError):
            return "1970-01-01"

    def break_secs(work, break_min):
        """The 20-minute setting is the 20-20-20 eye rule: a 20-second look into the distance."""
        return 20 if work == 20 else break_min * 60

    def clean(d):
        """Saved data -> (work minutes, break minutes, day, breaks today, active seconds so far, when that was saved)."""
        d = d if isinstance(d, dict) else {}
        def num(v, lo, hi):
            return type(v) in (int, float) and lo <= v <= hi           # not a number (NaN) fails every comparison
        work = d.get("work") if d.get("work") in WORKS and type(d.get("work")) is int else 50
        brk = d["break_min"] if type(d.get("break_min")) is int and 1 <= d["break_min"] <= 30 else 5
        day = d["day"] if isinstance(d.get("day"), str) else ""
        n = d["breaks"] if type(d.get("breaks")) is int and 0 <= d["breaks"] < 1000 else 0
        acc = float(d["acc"]) if num(d.get("acc"), 0, work * 60) else 0.0
        return work, brk, day, n, acc, float(d["at"]) if num(d.get("at"), 1, 1e11) else 0.0

    class App:
        def __init__(self, now=time.time, mono=time.monotonic, idle=None, keys=None, day=day_of, persist=True, saved=None,
                     sound=None):
            self.now, self.mono, self.day, self.persist = now, mono, day, persist
            self.idle, self.keys = idle or Idle().seconds, keys or (lambda: SEEN[0])
            self.sound = sound                                     # set in start(): previews and checks stay silent
            d = {"work": 50, "break_min": 5, "day": "", "breaks": 0, "acc": 0.0, "at": 0.0}
            self.work, self.break_min, self.today, self.breaks, self.acc, at = clean(
                saved if saved is not None else load_settings(d) if persist else d)
            t, m = now(), mono()
            if not 0 <= t - at < AWAY_S:                           # saved long ago: that pause was a break
                self.acc = 0.0
            self.mode, self.break_end, self.alert_until = "work", 0.0, 0.0
            self.last, self.saved_at, self.seen_n, self.key_at, self.away = m, m, self.keys(), None, False
            self.hint_until = m + 8
            self._tick()
        def start(self):
            if self.sound is None:
                self.sound = beep
        def stop(self):
            self._save()
        def state(self):
            return {"work": self.work, "break_min": self.break_min, "day": self.today, "breaks": self.breaks,
                    "acc": round(self.acc, 1), "at": float(self.now())}
        def _save(self):
            self.saved_at = self.mono()
            if self.persist:
                save_settings(self.state())
        def _beep(self, *tones):
            if self.sound:
                self.sound(*tones)
        def _idle(self, m):
            """Seconds without input: from Windows, else from the key presses seen, else 0 (always active)."""
            n = self.keys()
            if n != self.seen_n:
                self.seen_n, self.key_at = n, m
            try:
                v = self.idle()
            except Exception:
                v = None
            if v is None:
                v = m - self.key_at if self.key_at is not None else 0.0
            return max(0.0, v)
        def _begin(self, m):
            secs = break_secs(self.work, self.break_min)
            self.mode, self.break_end, self.alert_until = "break", m + secs, m + min(ALERT_S, secs)
            self._beep((660, 150), (880, 250))
        def _tick(self):
            m = self.mono()
            dt, self.last = m - self.last, m
            idle = self._idle(m)
            self.away = idle >= ACTIVE_S
            today = self.day(self.now())
            if today != self.today:
                self.today, self.breaks = today, 0
                self._save()
            if self.mode == "work":
                rest = max(AWAY_S, break_secs(self.work, self.break_min))
                if not 0 <= dt <= GAP_S:                           # the PC slept, or the clock jumped
                    idle = max(idle, dt)
                elif not self.away:
                    self.acc += dt
                if idle >= rest and self.acc:                      # away long enough: that was a break of your own
                    self.acc = 0.0
                    self._save()
                if self.acc >= self.work * 60:
                    self._begin(m)
            elif m >= self.break_end:                              # the break is over: count it, start the next stretch
                self.mode, self.acc, self.breaks = "work", 0.0, self.breaks + 1
                self._beep((880, 150), (660, 250))
                self._save()
            if m - self.saved_at >= 60:
                self._save()
        def on_key(self, key):
            self._tick()
            m = self.mono()
            self.alert_until = 0.0                                 # any key answers the reminder
            if self.mode == "break":
                if key == "F9":                                    # skipped: it does not count as a break
                    self.mode, self.acc = "work", 0.0
                elif key == "F11":
                    self.mode, self.acc = "work", max(0.0, self.work * 60.0 - SNOOZE_S)
            elif key == "F9":
                self._begin(m)
                self.alert_until = 0.0                             # asked for: no need to call for attention
            elif key == "F10":
                self.work = WORKS[(WORKS.index(self.work) + 1) % len(WORKS)]
                self.acc = min(self.acc, self.work * 60.0 - 60)    # a shorter length never fires at once
            self.hint_until = m + 5
            self._save()
        def snapshot(self):
            self._tick()
            m = self.mono()
            total, on = self.work * 60.0, self.mode == "break"
            left = max(0.0, self.break_end - m) if on else max(0.0, total - self.acc)
            return dict(mode=self.mode, work=self.work, brk=break_secs(self.work, self.break_min),
                        left=int(math.ceil(left)) if on else int(math.ceil(left / 60.0)),
                        pct=0 if on else int(100 * self.acc / total), breaks=self.breaks, away=self.away and not on,
                        alert=on and m < self.alert_until, hint=m < self.hint_until)

    def attention(s):
        """Inside the carousel: come to the front when a break is due, for at most a minute or until a key answers."""
        return bool(s.get("alert"))

    ACCENT = SYS_TEAL

    def brk_text(secs):
        return "%d S" % secs if secs < 60 else "%d MIN" % (secs // 60)

    def render(s):
        cv = Canvas()
        eyes = s["work"] == 20
        if s["mode"] == "break":
            ink = BLACK if s["alert"] else ACCENT
            if s["alert"]:
                cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            title = "LOOK FAR AWAY" if eyes else "TAKE A BREAK"
            csmooth(cv, title, 7, fit_size(title, 108, (13, 12, 11, 10), 0.18), ink, 0.18)
            left = s["left"]
            csmooth(cv, "%d" % left if s["brk"] < 60 else "%d:%02d" % divmod(left, 60), 26, 28, ink if s["alert"] else LABEL,
                    0.16)
            csmooth(cv, "RELAX YOUR EYES" if eyes else "STAND UP AND STRETCH", 60, 7, ink if s["alert"] else LABEL2, 0.16)
            keys = "%s SKIP  %s LATER" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
            csmooth(cv, keys, 73, 7, ink if s["alert"] else GRAY1, 0.16)
            return cv
        header(cv, "BREAK", ACCENT, "20-20-20" if eyes else "%d MIN" % s["work"])
        cx, cy = 51, 43
        cv.ring(cx, cy, 25, 5, tuple(v // 5 for v in ACCENT))
        cv.ring(cx, cy, 25, 5, GRAY2 if s["away"] else ACCENT, s["pct"] / 100.0)
        csmooth(cv, "%d" % s["left"], cy - 11, 16, GRAY1 if s["away"] else LABEL, 0.17, cx)
        csmooth(cv, "MIN", cy + 9, 7, LABEL2, 0.16, cx)
        rx = 110
        csmooth(cv, "BREAKS", 17, 7, LABEL2, 0.16, rx)
        csmooth(cv, "%d" % s["breaks"], 28, 18, ACCENT if s["breaks"] else GRAY2, 0.17, rx)
        csmooth(cv, "TODAY", 50, 7, LABEL2, 0.16, rx)
        csmooth(cv, "AWAY" if s["away"] else "ACTIVE", 63, 7, GRAY2 if s["away"] else SYS_GREEN, 0.16, rx)
        if s["hint"]:
            footer(cv, "%s BREAK  %s TIME" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
        else:
            footer(cv, "THEN LOOK AWAY 20 S" if eyes else "THEN A %s BREAK" % brk_text(s["brk"]), GRAY2)
        return cv

    class Fake:
        """Clocks, idle time and key counter for previews and checks; days are cut at multiples of 86400 s."""
        def __init__(self, hour=9.0):
            self.t, self.m, self.idle, self.n, self.beeps = 20789 * 86400 + hour * 3600, 500.0, 0.0, 0, []
        def go(self, secs, step=10.0):
            """Let time pass in steps, as the page's once-a-second snapshot would, and return the app's last snapshot."""
            while secs > 1e-9:
                d = min(step, secs)
                self.t += d; self.m += d; secs -= d
                if self.a:
                    self.s = self.a.snapshot()
            return self.s
        a = s = None
        def app(self, saved=None, idle=True):
            self.a = App(lambda: self.t, lambda: self.m, (lambda: self.idle) if idle else (lambda: None), lambda: self.n,
                         lambda t: "D%d" % (t // 86400), persist=False, saved=saved, sound=lambda *x: self.beeps.append(x))
            self.s = self.a.snapshot()
            return self.a

    def previews():
        f = Fake(14.0)
        a = f.app({"work": 50, "break_min": 5, "day": "D20789", "breaks": 3, "acc": 1620.0, "at": f.t})
        a.hint_until = 0
        one = a.snapshot()
        f.go(23 * 60 + 28)                                         # the 50 minutes are up; 28 s into the break
        two = f.s
        g = Fake(16.0)
        b = g.app({"work": 20, "break_min": 5, "day": "D20789", "breaks": 7, "acc": 1195.0, "at": g.t})
        g.go(8); b.on_key("F10")                                   # 20-20-20: a key answered it, so the dark version
        return [("1_working.png", one), ("2_break_due.png", two), ("3_eye_rule.png", g.go(1, 1))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        f = Fake(); a = f.app()
        s = a.snapshot()
        check("fresh start", (s["mode"], s["work"], s["brk"], s["left"], s["pct"], s["breaks"], s["alert"], s["hint"]),
              ("work", 50, 300, 50, 0, 0, False, True))
        s = f.go(600)
        check("ten active minutes", (s["left"], s["pct"], s["away"], s["hint"]), (40, 20, False, False))
        f.idle = 90.0
        s = f.go(120)
        check("no input for over a minute: the count stands still", (s["left"], s["away"]), (40, True))
        f.idle = 0.0
        s = f.go(39 * 60 + 50)
        check("just before the break", (s["mode"], s["left"], attention(s)), ("work", 1, False))
        s = f.go(10)
        check("50 active minutes: break due, asking for attention", (s["mode"], s["left"], s["alert"], attention(s)),
              ("break", 300, True, True))
        check("with a sound", f.beeps, [((660, 150), (880, 250))])
        s = f.go(59)
        check("attention lasts", (s["alert"], s["left"]), (True, 241))
        s = f.go(2)
        check("but at most a minute", (s["alert"], s["mode"]), (False, "break"))
        s = f.go(238)
        check("the last second of the break", (s["mode"], s["left"], s["breaks"]), ("break", 1, 0))
        s = f.go(1)
        check("break over: counted, the ring starts again", (s["mode"], s["breaks"], s["left"], s["pct"]), ("work", 1, 50, 0))
        check("and a second sound", len(f.beeps), 2)
        # keys
        a.on_key("F9")
        s = a.snapshot()
        check("F9 starts a break now, without calling for attention", (s["mode"], s["left"], s["alert"]), ("break", 300, False))
        a.on_key("F9")
        s = a.snapshot()
        check("F9 again skips it: not counted", (s["mode"], s["breaks"], s["left"]), ("work", 1, 50))
        s = f.go(3000)
        check("due again", (s["mode"], s["alert"]), ("break", True))
        a.on_key("F10")
        s = a.snapshot()
        check("any key answers the reminder, the break goes on", (s["mode"], s["alert"], s["work"]), ("break", False, 50))
        a.on_key("F11")
        s = a.snapshot()
        check("F11 snoozes for five minutes", (s["mode"], s["left"], s["pct"]), ("work", 5, 90))
        s = f.go(SNOOZE_S)
        check("then it is back", (s["mode"], s["alert"]), ("break", True))
        s = f.go(300)
        check("taken this time", (s["mode"], s["breaks"]), ("work", 2))
        # work length and the eye rule
        seq = []
        for _ in range(6):
            a.on_key("F10"); seq.append((a.work, a.snapshot()["brk"]))
        check("F10 cycles the work length; 20 means a 20 s break",
              seq, [(60, 300), (20, 20), (25, 300), (30, 300), (45, 300), (50, 300)])
        f.go(40 * 60); a.on_key("F10"); a.on_key("F10")            # 40 minutes in, then down to 20
        s = a.snapshot()
        check("a shorter length leaves a minute, it does not fire at once", (s["work"], s["mode"], s["left"]), (20, "work", 1))
        s = f.go(60)
        check("20-20-20: a 20 second break", (s["mode"], s["left"], s["alert"]), ("break", 20, True))
        s = f.go(19)
        check("attention for the whole short break", (s["alert"], s["left"]), (True, 1))
        s = f.go(1)
        check("and done", (s["mode"], s["breaks"], s["alert"]), ("work", 3, False))
        # a break of your own, sleep, midnight
        f.go(600); f.idle = 170.0
        s = f.go(10)
        check("away, but not yet for three minutes", (s["left"], s["away"]), (10, True))
        f.idle = 181.0
        s = f.go(10)
        check("three minutes without input: the ring starts again, nothing counted", (s["left"], s["pct"], s["breaks"]), (20, 0, 3))
        f.idle = 0.0
        f.go(300); f.t += 3600; f.m += 3600
        s = a.snapshot()
        check("the PC slept for an hour: that was a break too", (s["left"], s["mode"]), (20, "work"))
        f.go(300); f.t += 20; f.m += 20
        check("a short stall is neither work nor a break", a.snapshot()["left"], 15)
        f.idle = 1000.0
        f.go(86400 - 4000, 600)
        check("a new day starts the count of breaks again", (a.snapshot()["breaks"], a.today), (0, "D20790"))
        # no idle reading: go by the keys seen, and with no keys at all count everything
        f = Fake(); a = f.app(idle=False)
        s = f.go(300)
        check("nothing to go by: all time counts", (s["left"], s["away"]), (45, False))
        f.n += 1
        s = f.go(50)
        check("a key was seen: still active", (s["left"], s["away"]), (45, False))
        s = f.go(100)
        check("then no key for over a minute: away", (s["left"], s["away"]), (44, True))
        watch_key(0x41)
        check("the hook only counts", SEEN[0] > 0, True)
        def boom():
            raise OSError("no reading")
        b = App(lambda: f.t, lambda: f.m, boom, lambda: 0, persist=False)
        check("a failing idle reader is survived", b.snapshot()["mode"], "work")
        # save data
        f = Fake(); a = f.app(); f.go(900); a.on_key("F10")
        st = json.loads(json.dumps(a.state()))
        check("saved state", (st["work"], st["acc"], st["breaks"], st["day"]), (60, 900.0, 0, "D20789"))
        f.go(100, 100); a2 = f.app(st)
        check("a quick restart keeps the active time", a2.snapshot()["left"], 45)
        f.t += 1000; a3 = f.app(st)
        check("a restart after a long pause starts again", a3.snapshot()["left"], 60)
        base = (50, 5, "", 0, 0.0, 0.0)
        check("malformed save data becomes the defaults",
              [clean(x) for x in (None, [], {}, {"work": 33, "break_min": 0, "day": 5, "breaks": -1, "acc": "x", "at": None},
                                  {"work": True, "break_min": 99, "acc": float("nan"), "at": float("inf")})], [base] * 5)
        check("a good save is kept", clean({"work": 25, "break_min": 10, "day": "D1", "breaks": 4, "acc": 61.5, "at": 9.0}),
              (25, 10, "D1", 4, 61.5, 9.0))
        check("break lengths", (break_secs(20, 5), break_secs(50, 5), break_secs(25, 10), brk_text(20), brk_text(600)),
              (20, 300, 600, "20 S", "10 MIN"))
        check("idle time away from Windows", Idle().seconds() if os.name != "nt" else None, None)
        check("day names", day_of(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), "2026-12-02")
        d = App(persist=False)
        check("without arguments", (d.snapshot()["mode"], attention(d.snapshot())), ("work", False))
        render(d.snapshot())
        for sn in (s, dict(s, away=True), dict(s, hint=True), dict(s, work=20, brk=20, hint=False), dict(s, breaks=12, left=60)):
            render(sn)
        for alert in (True, False):
            render(dict(s, mode="break", left=300, alert=alert))
            render(dict(s, mode="break", work=20, brk=20, left=7, alert=alert))
        for _, sn in previews():
            render(sn)
        print("breakreminder sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_quotes():
    APP = "quotes"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = (0x78, 0x79)
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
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
            nxt, back, today = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
            options = ("%s> %s< %s TODAY" % (nxt, back, today), "%s> %s< %s NOW" % (nxt, back, today),
                       "%s> %s TODAY" % (nxt, today))
            footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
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
    INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
                "INS+BACKSPACE": None}                                           # used when it runs on its own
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
            footer(cv, "%s NEXT %s TODAY" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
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

PAGE_META = [
    {'id': 'clock', 'name': {'zh': '世界時鐘', 'en': 'World Clock'}, 'group': 'time', 'default': True},
    {'id': 'calendar', 'name': {'zh': '月曆', 'en': 'Calendar'}, 'group': 'time', 'default': True},
    {'id': 'weathernow', 'name': {'zh': '即時天氣', 'en': 'Weather Now'}, 'group': 'weather', 'default': True},
    {'id': 'timer',
     'name': {'zh': '碼錶計時器', 'en': 'Timer'},
     'group': 'time',
     'default': True,
     'alert': {'zh': '計時器時間到', 'en': 'The timer ends', 'on': True}},
    {'id': 'sprout',
     'name': {'zh': '水芽', 'en': 'Water Sprout'},
     'group': 'focus',
     'default': True,
     'alert': {'zh': '超過提醒間隔沒喝水、盆栽垂頭時（07:00–22:00，最多 60 秒）',
               'en': 'No glass for longer than the reminder interval (07:00-22:00, up to 60 seconds)',
               'on': True}},
    {'id': 'water',
     'name': {'zh': '喝水提醒', 'en': 'Water Reminder'},
     'group': 'focus',
     'default': True,
     'alert': {'zh': '超過設定的時間沒喝水（07:00–22:00，未達目標時）',
               'en': 'No glass of water for longer than the set interval (07:00-22:00, goal not reached)',
               'on': True}},
    {'id': 'deskyoga',
     'name': {'zh': '桌前伸展', 'en': 'Desk Stretch'},
     'group': 'focus',
     'default': True,
     'alert': {'zh': '在鍵盤前累積到設定時間（預設 50 分鐘），提醒起身伸展（最多 60 秒）',
               'en': 'Time to move after the set keyboard time (50 minutes by default; up to 60 seconds)',
               'on': True}},
    {'id': 'breakreminder',
     'name': {'zh': '休息提醒', 'en': 'Break Reminder'},
     'group': 'focus',
     'default': True,
     'alert': {'zh': '該休息時（最多 60 秒）', 'en': 'A break is due (for up to 60 seconds)', 'on': True}},
    {'id': 'quotes', 'name': {'zh': '每日名言', 'en': 'Daily Quote'}, 'group': 'info', 'default': True},
    {'id': 'wordofday', 'name': {'zh': '每日一字', 'en': 'Word of the Day'}, 'group': 'info', 'default': True},
]
PAGE_FUNCS = {
    "clock": _page_clock,
    "calendar": _page_calendar,
    "weathernow": _page_weathernow,
    "timer": _page_timer,
    "sprout": _page_sprout,
    "water": _page_water,
    "deskyoga": _page_deskyoga,
    "breakreminder": _page_breakreminder,
    "quotes": _page_quotes,
    "wordofday": _page_wordofday,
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
