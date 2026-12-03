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
import argparse, collections, contextlib, datetime, io, json, math, os, queue, shutil, socket, struct, subprocess, sys, tempfile
import threading, time, urllib.error, urllib.parse, urllib.request, zlib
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
APP = "board_pc"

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

def _page_sysmon():
    APP = "sysmon"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    # hold INS (see the kit README): the chords this app answers to, on top of its F keys
    INS_KEYS = {"INS": "F9"}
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
                draw_smooth(cv, "INS BIG CPU", L, 67, 7, LABEL2, 0.15)
            else:
                draw_smooth(cv, "UP " + (s["up"] or "--"), L, 67, 7, LABEL2, 0.15)
                if s["bat"] is not None:
                    low = not s["plugged"] and s["bat"] <= 20
                    rsmooth(cv, "%s %d%%" % ("AC" if s["plugged"] else "BAT", s["bat"]), R, 67, 7,
                            SYS_RED if low else LABEL2, 0.15)
            history(cv, s["hist"], 77, 9)
        else:                                                      # one big ring for the CPU
            header(cv, "CPU", CPU_C, "INS OVERVIEW" if s["hint"] else ("RAM --" if s["mem"] is None else "RAM %d%%" % s["mem"]))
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

def _page_netspeed():
    APP = "netspeed"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10"}
    REPEAT = ()
    INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F10"}
    HISTORY = 60                                             # one sample a second
    IF_LOOPBACK, IF_TUNNEL, OPER_UP = 24, 131, 1             # MIB_IF_ROW2.Type and .OperStatus values
    FLAG_HARDWARE, FLAG_FILTER = 1, 2                        # bits of InterfaceAndOperStatusFlags

    # fixed-width types, so the layout is the same wherever this file is checked (wchar_t is 4 bytes away from Windows)
    U8, U16, U32, U64 = ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint64
    class MIB_IF_ROW2(ctypes.Structure):
        _fields_ = [("InterfaceLuid", U64), ("InterfaceIndex", U32), ("InterfaceGuid", U8 * 16), ("Alias", U16 * 257),
                    ("Description", U16 * 257), ("PhysicalAddressLength", U32), ("PhysicalAddress", U8 * 32),
                    ("PermanentPhysicalAddress", U8 * 32), ("Mtu", U32), ("Type", U32), ("TunnelType", U32),
                    ("MediaType", U32), ("PhysicalMediumType", U32), ("AccessType", U32), ("DirectionType", U32),
                    ("Flags", U8), ("OperStatus", U32), ("AdminStatus", U32), ("MediaConnectState", U32),
                    ("NetworkGuid", U8 * 16), ("ConnectionType", U32), ("TransmitLinkSpeed", U64),
                    ("ReceiveLinkSpeed", U64)] + [(n, U64) for n in (
                        "InOctets", "InUcastPkts", "InNUcastPkts", "InDiscards", "InErrors", "InUnknownProtos",
                        "InUcastOctets", "InMulticastOctets", "InBroadcastOctets", "OutOctets", "OutUcastPkts",
                        "OutNUcastPkts", "OutDiscards", "OutErrors", "OutUcastOctets", "OutMulticastOctets",
                        "OutBroadcastOctets", "OutQLen")]

    def pick(rows):
        """Rows of (id, type, oper status, flags, bytes in, bytes out) -> {id: (in, out)} of the adapters that count.
    Windows lists every filter layer of an adapter as its own row with the same counters: only real hardware that
    is up is kept (anything up that is not a filter, loopback or tunnel when no row says it is hardware)."""
        live = [r for r in rows if r[1] not in (IF_LOOPBACK, IF_TUNNEL) and r[2] == OPER_UP and not r[3] & FLAG_FILTER]
        hard = [r for r in live if r[3] & FLAG_HARDWARE]
        return {r[0]: (r[4], r[5]) for r in hard or live}

    def parse_proc(text):
        """/proc/net/dev -> {interface: (bytes in, bytes out)} without the loopback."""
        out = {}
        for line in text.splitlines()[2:]:
            name, _, rest = line.partition(":")
            f = rest.split()
            if name.strip() and name.strip() != "lo" and len(f) >= 9:
                out[name.strip()] = (int(f[0]), int(f[8]))
        return out

    class Counters:
        """Reads the byte counters. read() gives {adapter: (in, out)}, or None when they cannot be read."""
        def __init__(self):
            self.dll = None
        def _windows(self):
            if self.dll is None:
                d = ctypes.WinDLL("iphlpapi")
                d.GetIfTable2.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
                d.GetIfTable2.restype = U32
                d.FreeMibTable.argtypes = [ctypes.c_void_p]
                d.FreeMibTable.restype = None
                self.dll = d
            p = ctypes.c_void_p()
            if self.dll.GetIfTable2(ctypes.byref(p)) != 0 or not p.value:
                return None
            try:                                             # MIB_IF_TABLE2: ULONG NumEntries, then the rows at offset 8
                n = min(U32.from_address(p.value).value, 4096)
                rows = (MIB_IF_ROW2 * n).from_address(p.value + 8)
                return pick([(r.InterfaceLuid, r.Type, r.OperStatus, r.Flags, r.InOctets, r.OutOctets) for r in rows])
            finally:
                self.dll.FreeMibTable(p)
        def read(self):
            try:
                if os.name == "nt":
                    return self._windows()
                with open("/proc/net/dev", encoding="ascii", errors="replace") as f:
                    return parse_proc(f.read())
            except Exception:
                return None

    def deltas(prev, cur):
        """Bytes (in, out) moved between two readings. Only adapters present in both count, so one that appears with
    days of traffic on its counter is not taken for a burst; a counter that went backwards counts as nothing."""
        rx = tx = 0
        for k, (r, t) in cur.items():
            if k in prev:
                rx += max(0, r - prev[k][0])
                tx += max(0, t - prev[k][1])
        return rx, tx

    def fmt_rate(bps, bits):
        """(number, unit) for a rate in bytes per second: KB/S, MB/S, GB/S (1024) or KBPS, MBPS, GBPS (1000)."""
        units = ("KBPS", "MBPS", "GBPS") if bits else ("KB/S", "MB/S", "GB/S")
        if bps is None:
            return "--", units[1]
        v, step, i = (bps * 8 / 1000.0, 1000.0, 0) if bits else (bps / 1024.0, 1024.0, 0)
        while v >= 999.5 and i < 2:
            v, i = v / step, i + 1
        if i == 0:
            return "%d" % int(v + 0.5), units[0]
        return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v, units[i]

    def fmt_total(n):
        """An amount of bytes in a few characters: 0 KB, 512 KB, 12.3 MB, 340 MB, 1.23 GB, 2.1 TB."""
        v, i = n / 1024.0, 0
        while v >= 999.5 and i < 3:
            v, i = v / 1024.0, i + 1
        if i == 0:
            return "%d KB" % int(v + 0.5)
        return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + (" MB", " GB", " TB")[i - 1]

    class App:
        def __init__(self, persist=True, reader=None, mono=time.monotonic):
            self.persist, self.mono = persist, mono
            d = {"bits": 0}
            self.s = load_settings(d) if persist else d
            self.s["bits"] = 1 if self.s["bits"] else 0
            self.reader = reader or Counters().read
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.prev, self.prev_t = None, 0.0
            self.down = self.up = None
            self.total = [0, 0]
            self.hist = collections.deque(maxlen=HISTORY)
            self.hint_until = mono() + 8
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                try:
                    self.tick()
                except Exception:
                    pass
                self.quit.wait(1.0)
        def tick(self):
            cur, t = self.reader(), self.mono()
            with self.lock:
                if cur is None:
                    self.prev, self.down, self.up = None, None, None
                    return
                if self.prev is not None and t > self.prev_t:
                    rx, tx = deltas(self.prev, cur)
                    dt = t - self.prev_t
                    self.down, self.up = rx / dt, tx / dt
                    self.total[0] += rx
                    self.total[1] += tx
                    self.hist.append((int(self.down), int(self.up)))
                self.prev, self.prev_t = cur, t
        def on_key(self, key):
            if key == "F9":
                self.s["bits"] ^= 1
                if self.persist:
                    save_settings(self.s)
            elif key == "F10":
                with self.lock:
                    self.total = [0, 0]
            self.hint_until = self.mono() + 5
        def snapshot(self):
            with self.lock:
                down, up, hist, total = self.down, self.up, tuple(self.hist), tuple(self.total)
            return dict(bits=self.s["bits"], down=None if down is None else int(down), up=None if up is None else int(up),
                        hist=hist, total=(fmt_total(total[0]), fmt_total(total[1])), hint=self.mono() < self.hint_until)

    ACCENT, DOWN_C, UP_C = SYS_CYAN, SYS_CYAN, SYS_ORANGE
    CHART_Y, CHART_H, FLOOR = 51, 22, 20 * 1024              # the chart never zooms in further than 20 KB/s full height

    def arrow(cv, x, y, down, colour):
        """A round arrow 9 pixels wide and 13 high."""
        tip, tail = (y + 12, y) if down else (y, y + 12)
        k = -4 if down else 4
        cv.polyline([(x, tail + 1 if down else tail), (x, tip)], 2.0, colour)
        cv.polyline([(x - 4, tip + k), (x, tip), (x + 4, tip + k)], 2.0, colour)

    def rate_row(cv, y, name, bps, bits, down, colour):
        num, unit = fmt_rate(bps, bits)
        arrow(cv, L + 5, y + 1, down, colour if bps is not None else GRAY3)
        rsmooth(cv, num, 97, y, 15, LABEL if bps is not None else GRAY2, 0.17)
        draw_smooth(cv, name, 102, y, 7, colour, 0.17)
        draw_smooth(cv, unit, 102, y + 9, 7, LABEL2, 0.15)

    def chart(cv, hist):
        """Both rates over the last minute as two lines on one scale, the newest on the right."""
        hist = hist[-HISTORY:]
        if len(hist) < 2:
            return
        top = float(max(FLOOR, max(max(d, u) for d, u in hist)))
        step = (R - L) / float(HISTORY - 1)
        for k, colour in ((1, UP_C), (0, DOWN_C)):
            pts = [(R - (len(hist) - 1 - i) * step + 0.5, CHART_Y + CHART_H - 1 - (CHART_H - 2) * v[k] / top)
                   for i, v in enumerate(hist)]
            cv.polyline(pts, 1.3, colour)

    def render(s):
        cv = Canvas()
        header(cv, "NET SPEED", ACCENT, "" if s["down"] is not None or s["hist"] else "NO DATA")
        rate_row(cv, 14, "DOWN", s["down"], s["bits"], True, DOWN_C)
        rate_row(cv, 32, "UP", s["up"], s["bits"], False, UP_C)
        chart(cv, s["hist"])
        if s["hint"]:
            unit, reset = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
            options = ("%s %s  %s RESET" % (unit, "BYTES" if s["bits"] else "BITS", reset), "%s UNIT  %s RESET" % (unit, reset),
                       "%s UNIT %s RESET" % (unit, reset))                # the last may use the whole safe area
            footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
        else:
            csmooth(cv, "▼ " + s["total"][0], 77, 7, GRAY1, 0.15, L + 29)
            csmooth(cv, "▲ " + s["total"][1], 77, 7, GRAY1, 0.15, R - 28)
        return cv

    class FakeCounters:
        """Counters that grow by the given (in, out) bytes each time they are read."""
        def __init__(self, steps):
            self.steps, self.i, self.rx, self.tx = list(steps), 0, 10 ** 9, 10 ** 8
        def read(self):
            if self.i:
                d, u = self.steps[min(self.i, len(self.steps)) - 1]
                self.rx, self.tx = self.rx + d, self.tx + u
            self.i += 1
            return {"eth": (self.rx, self.tx)}

    def _demo(steps, bits=0):
        clock = [0.0]
        a = App(persist=False, reader=FakeCounters(steps).read, mono=lambda: clock[0])
        a.s["bits"] = bits
        for _ in range(len(steps) + 1):
            a.tick()
            clock[0] += 1.0
        clock[0] += 60                                       # the key hint is over
        return a

    def previews():
        stream = [(int(2.6e6 + 9e5 * math.sin(i / 4.0) + (i * 7919) % 400000), 60000 + (i * 104729) % 50000)
                  for i in range(60)]
        idle = [((i * 7919) % 9000 + (150000 if i % 23 == 5 else 0), (i * 104729) % 4000) for i in range(60)]
        big = [(int(88e6 + 2e7 * math.sin(i / 6.0)) if i > 14 else 300000, int(4.1e6 if 30 < i < 50 else 2e5))
               for i in range(60)]
        return [("1_download.png", _demo(stream).snapshot()), ("2_idle.png", _demo(idle).snapshot()),
                ("3_bits.png", _demo(big, bits=1).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("MIB_IF_ROW2 layout", (ctypes.sizeof(MIB_IF_ROW2), MIB_IF_ROW2.Alias.offset, MIB_IF_ROW2.Type.offset,
                                     MIB_IF_ROW2.Flags.offset, MIB_IF_ROW2.OperStatus.offset, MIB_IF_ROW2.InOctets.offset,
                                     MIB_IF_ROW2.OutOctets.offset), (1352, 28, 1128, 1152, 1156, 1208, 1280))
        rows = [(1, 24, 1, 0, 500, 500),                     # loopback
                (2, 6, 1, 1, 1000, 200),                     # Ethernet, hardware, up
                (3, 6, 1, 2, 1000, 200),                     # its filter layer: same counters, must not count twice
                (4, 71, 2, 1, 900, 900),                     # Wi-Fi, down
                (5, 131, 1, 0, 50, 50),                      # tunnel
                (6, 53, 1, 0, 70, 70)]                       # a virtual adapter
        check("hardware only", pick(rows), {2: (1000, 200)})
        check("no hardware flag anywhere", pick([r for r in rows if r[0] != 2]), {6: (70, 70)})
        proc = ("Inter-|   Receive                            |  Transmit\n face |bytes    packets errs drop fifo frame "
                "compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
                "    lo:  9000  10 0 0 0 0 0 0   9000  10 0 0 0 0 0 0\n  eth0: 123456 99 0 0 0 0 0 0  7890 55 0 0 0 0 0 0\n")
        check("/proc/net/dev", parse_proc(proc), {"eth0": (123456, 7890)})
        check("deltas", deltas({"a": (100, 10), "b": (5, 5)}, {"a": (400, 30), "b": (9, 5), "new": (10 ** 12, 10 ** 12)}),
              (304, 20))
        check("counter went backwards", deltas({"a": (500, 500)}, {"a": (20, 600)}), (0, 100))
        check("bytes", [fmt_rate(v, 0) for v in (None, 0, 1023, 1024 * 532, 1024 * 999.6, 1024 ** 2 * 2.5, 1024 ** 2 * 87.26,
                                                 1024 ** 2 * 640, 1024 ** 3 * 1.2)],
              [("--", "MB/S"), ("0", "KB/S"), ("1", "KB/S"), ("532", "KB/S"), ("0.98", "MB/S"), ("2.50", "MB/S"),
               ("87.3", "MB/S"), ("640", "MB/S"), ("1.20", "GB/S")])
        check("bits", [fmt_rate(v, 1) for v in (125, 125000, 12.5e6, 125e6 * 2.5)],
              [("1", "KBPS"), ("1.00", "MBPS"), ("100", "MBPS"), ("2.50", "GBPS")])
        check("totals", [fmt_total(v) for v in (0, 1024 * 512, 1024 ** 2 * 12.34, 1024 ** 2 * 340, 1024 ** 3 * 1.234,
                                                1024 ** 4 * 2.1)], ["0 KB", "512 KB", "12.3 MB", "340 MB", "1.23 GB", "2.10 TB"])
        clock = [100.0]
        feed = [{"a": (1000, 1000)}, {"a": (1000 + 2048, 1000 + 512)}, {"a": (1000 + 2048 + 4096, 1512)}, None,
                {"a": (50, 50)}, {"a": (1074, 50)}]
        a = App(persist=False, reader=lambda: feed.pop(0), mono=lambda: clock[0])
        a.tick()
        check("first reading: no rate yet", (a.snapshot()["down"], a.snapshot()["hist"]), (None, ()))
        clock[0] += 1.0; a.tick()
        check("rate over one second", (a.snapshot()["down"], a.snapshot()["up"]), (2048, 512))
        clock[0] += 2.0; a.tick()
        s = a.snapshot()
        check("rate over two seconds", (s["down"], s["up"], s["hist"], s["total"]),
              (2048, 0, ((2048, 512), (2048, 0)), ("6 KB", "1 KB")))
        clock[0] += 1.0; a.tick()
        check("reading failed", (a.snapshot()["down"], a.snapshot()["up"]), (None, None))
        render(a.snapshot())
        clock[0] += 1.0; a.tick()
        clock[0] += 1.0; a.tick()
        check("after a failure the old reading is not compared", (a.snapshot()["down"], len(a.snapshot()["hist"])), (1024, 3))
        a.on_key("F10")
        check("F10 resets the totals", a.snapshot()["total"], ("0 KB", "0 KB"))
        a.on_key("F9")
        check("F9 bits", (a.snapshot()["bits"], a.snapshot()["hint"]), (1, True))
        render(a.snapshot())
        a.on_key("F9")
        check("F9 back", a.snapshot()["bits"], 0)
        e = App(persist=False, reader=lambda: None)
        e.tick()
        render(e.snapshot())
        live = Counters().read()                              # the real counters of this machine, whatever it is
        check("live read is a dict or None", live is None or isinstance(live, dict), True)
        for _, sn in previews():
            render(sn)
        print("netspeed sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_ping():
    APP = "ping"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    HOSTS = ["1.1.1.1", "8.8.8.8"]
    HISTORY, EVERY_S, TIMEOUT_S = 60, 2.0, 1.0
    PAYLOAD = b"azoth-ping-0123456789abcdefghij!"                # 32 bytes, like the ping command

    U8, U16, U32 = ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32
    class ICMP_ECHO_REPLY(ctypes.Structure):                     # the nested IP_OPTION_INFORMATION is written out flat
        _fields_ = [("Address", U32), ("Status", U32), ("RoundTripTime", U32), ("DataSize", U16), ("Reserved", U16),
                    ("Data", ctypes.c_void_p), ("Ttl", U8), ("Tos", U8), ("Flags", U8), ("OptionsSize", U8),
                    ("OptionsData", ctypes.c_void_p)]

    def ip_to_addr(ip):
        """A dotted IPv4 address as the IPAddr value IcmpSendEcho wants: its four bytes in network order, read as the
    machine reads a 32-bit number."""
        return int.from_bytes(socket.inet_aton(ip), sys.byteorder)

    def win_icmp(ip, timeout=TIMEOUT_S):
        """One echo request to an IPv4 address: milliseconds, or None without an answer in time.
    Raises OSError / AttributeError where the Windows ICMP calls do not exist."""
        dll = ctypes.WinDLL("iphlpapi")
        dll.IcmpCreateFile.argtypes = []
        dll.IcmpCreateFile.restype = ctypes.c_void_p             # a handle: the default int would cut it to 32 bits
        dll.IcmpSendEcho.argtypes = [ctypes.c_void_p, U32, ctypes.c_void_p, U16, ctypes.c_void_p, ctypes.c_void_p, U32, U32]
        dll.IcmpSendEcho.restype = U32
        dll.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
        dll.IcmpCloseHandle.restype = ctypes.c_int
        h = dll.IcmpCreateFile()
        if not h or h == ctypes.c_void_p(-1).value:              # INVALID_HANDLE_VALUE
            raise OSError("IcmpCreateFile failed")
        try:
            data = ctypes.create_string_buffer(PAYLOAD, len(PAYLOAD))
            size = ctypes.sizeof(ICMP_ECHO_REPLY) + len(PAYLOAD) + 8
            buf = ctypes.create_string_buffer(size)
            n = dll.IcmpSendEcho(h, ip_to_addr(ip), data, len(PAYLOAD), None, buf, size, int(timeout * 1000))
            if not n:
                return None
            reply = ICMP_ECHO_REPLY.from_buffer(buf)
            return float(reply.RoundTripTime) if reply.Status == 0 else None
        finally:
            dll.IcmpCloseHandle(h)

    def tcp_ping(ip, timeout=TIMEOUT_S, port=443):
        """The time to open a TCP connection, in milliseconds; None when nothing answers in time.
    A refused connection is an answer too: the host is there."""
        t0 = time.perf_counter()
        try:
            socket.create_connection((ip, port), timeout=timeout).close()
        except ConnectionRefusedError:
            pass
        except OSError:
            return None
        return (time.perf_counter() - t0) * 1000.0

    class Prober:
        """Measures one host: ICMP where it works, otherwise TCP. probe() gives (milliseconds or None, method)."""
        def __init__(self, icmp=None, tcp=tcp_ping, resolve=socket.gethostbyname):
            self.icmp = icmp if icmp is not None else (win_icmp if os.name == "nt" else None)
            self.tcp, self.resolve = tcp, resolve
            self.answered = set()                                # hosts that have answered an echo request
        def probe(self, host):
            try:
                ip = self.resolve(host)
            except (OSError, UnicodeError):
                return None, "DNS"
            if self.icmp:
                try:
                    ms = self.icmp(ip)
                except Exception:
                    self.icmp, ms = None, None                   # no ICMP on this system: TCP from now on
                else:
                    if ms is not None:
                        self.answered.add(host)
                    if ms is not None or host in self.answered:
                        return ms, "ICMP"
            try:                                                 # a host that has never answered an echo may just block it
                return self.tcp(ip), "TCP"
            except Exception:
                return None, "TCP"

    def clean_hosts(v):
        """The `hosts` setting made safe: up to four names or addresses of sensible length, the defaults when none."""
        out = []
        for h in v if isinstance(v, list) else []:
            if isinstance(h, str) and 0 < len(h.strip()) <= 40 and h.strip() not in out:
                out.append(h.strip())
        return out[:4] or list(HOSTS)

    def stats(hist):
        """(min, avg, max, loss %) of a history of milliseconds with None for lost tries; None where nothing answered."""
        got = [v for v in hist if v is not None]
        loss = int(round(100.0 * (len(hist) - len(got)) / len(hist))) if hist else 0
        if not got:
            return None, None, None, loss
        return min(got), sum(got) / len(got), max(got), loss

    def quality(ms):
        """The colour of a latency: green below 50 ms, yellow below 100, orange below 200, red above and when lost."""
        if ms is None:
            return SYS_RED
        return SYS_GREEN if ms < 50 else SYS_YELLOW if ms < 100 else SYS_ORANGE if ms < 200 else SYS_RED

    def ms_text(ms):
        return "--" if ms is None else "<1" if ms < 0.5 else "%d" % int(ms + 0.5)

    class App:
        def __init__(self, persist=True, prober=None, mono=time.monotonic):
            self.persist, self.mono = persist, mono
            d = {"hosts": list(HOSTS), "host": 0}
            self.s = load_settings(d) if persist else d
            self.s["hosts"] = clean_hosts(self.s["hosts"])
            if not 0 <= self.s["host"] < len(self.s["hosts"]):
                self.s["host"] = 0
            self.prober = prober
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.hist = collections.deque(maxlen=HISTORY)
            self.method = ""
            self.hint_until = mono() + 8
        def host(self):
            return self.s["hosts"][self.s["host"]]
        def start(self):
            if self.prober is None:
                self.prober = Prober()
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                host = self.host()
                try:
                    ms, method = self.prober.probe(host)
                except Exception:
                    ms, method = None, ""
                self.add(host, ms, method)
                self.quit.wait(EVERY_S)
        def add(self, host, ms, method=""):
            """Take one result; one that arrives for a host no longer shown is dropped."""
            with self.lock:
                if host == self.host():
                    self.hist.append(ms)
                    self.method = method
        def on_key(self, key):
            if key == "F9":
                with self.lock:
                    self.s["host"] = (self.s["host"] + 1) % len(self.s["hosts"])
                    self.hist.clear()
                    self.method = ""
                if self.persist:
                    save_settings(self.s)
            self.hint_until = self.mono() + 5
        def snapshot(self):
            with self.lock:
                hist, method, host = tuple(self.hist), self.method, self.host()
            lo, avg, hi, loss = stats(hist)
            return dict(host=host.upper(), n=len(hist), ms=hist[-1] if hist else None, lo=ms_text(lo), avg=ms_text(avg),
                        hi=ms_text(hi), loss=loss, method=method, many=len(self.s["hosts"]) > 1,
                        hist=tuple(-1 if v is None else int(v + 0.5) for v in hist), hint=self.mono() < self.hint_until)

    ACCENT = SYS_TEAL
    BARS_Y, BARS_H, BARS = 47, 26, 57                            # the history: one bar per try, 2 pixels apart

    def short(text, room, size, weight):
        while text and smooth_width(text, size, weight) > room:
            text = text[:-1]
        return text

    def bars(cv, hist):
        hist = hist[-BARS:]
        top = float(max([50] + list(hist)))
        for i, v in enumerate(hist):
            x = R - 2 * (len(hist) - i) + 1
            if v < 0:
                cv.rect(x, BARS_Y, 1, BARS_H, SYS_RED)
            else:
                h = max(1, int(BARS_H * v / top + 0.5))
                cv.rect(x, BARS_Y + BARS_H - h, 1, h, quality(v))

    def render(s):
        cv = Canvas()
        header(cv, "PING", ACCENT, short(s["host"], 84, 8, 0.14))
        if not s["n"]:
            draw_smooth(cv, "--", L, 16, 22, GRAY2, 0.17)
        elif s["ms"] is None:
            draw_smooth(cv, "LOST", L, 18, 18, SYS_RED, 0.17)
        else:
            t = ms_text(s["ms"])
            size = fit_size(t, 50, (24, 20, 16), 0.17)
            draw_smooth(cv, t, L, 16 + (24 - size) // 2, size, quality(s["ms"]), 0.17)
            draw_smooth(cv, "MS", L + smooth_width(t, size, 0.17) + 4, 16 + (24 - size) // 2 + size - 8, 8, LABEL2, 0.15)
        for i, (name, v) in enumerate((("MIN", s["lo"]), ("AVG", s["avg"]), ("MAX", s["hi"]))):
            draw_smooth(cv, name, 96, 15 + i * 10, 7, GRAY1, 0.15)
            rsmooth(cv, v, R, 15 + i * 10, 7, LABEL if v != "--" else GRAY2, 0.16)
        bars(cv, s["hist"])
        if s["hint"] and s["many"]:
            footer(cv, ins_label("F9") + " NEXT HOST")
        elif not s["n"]:
            footer(cv, "MEASURING")
        else:
            draw_smooth(cv, "LOSS %d%%" % s["loss"], L, 77, 7, SYS_RED if s["loss"] else GRAY1, 0.15)
            rsmooth(cv, "%s %d/%d" % (s["method"], s["n"], HISTORY) if s["n"] < HISTORY else s["method"], R, 77, 7, GRAY1, 0.15)
        return cv

    def _demo(values, host=0, method="ICMP"):
        a = App(persist=False, mono=lambda: 100.0)
        a.s["host"] = host
        for v in values:
            a.add(a.host(), v, method)
        a.hint_until = 0
        return a

    def previews():
        good = [11 + (i * 7) % 6 + (9 if i % 13 == 4 else 0) for i in range(60)]
        rough = [None if i in (17, 18, 19, 41) else 60 + (i * 37) % 150 + (180 if i % 11 == 3 else 0) for i in range(59)] + [142]
        down = [28 + (i * 5) % 9 for i in range(40)] + [None] * 9
        return [("1_good.png", _demo(good).snapshot()), ("2_rough.png", _demo(rough, 1, "TCP").snapshot()),
                ("3_lost.png", _demo(down).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        want = (40, 16, 24, 32) if ctypes.sizeof(ctypes.c_void_p) == 8 else (28, 16, 20, 24)
        check("ICMP_ECHO_REPLY layout", (ctypes.sizeof(ICMP_ECHO_REPLY), ICMP_ECHO_REPLY.Data.offset, ICMP_ECHO_REPLY.Ttl.offset,
                                         ICMP_ECHO_REPLY.OptionsData.offset), want)
        check("payload", len(PAYLOAD), 32)
        check("address in memory order", ip_to_addr("1.2.3.4").to_bytes(4, sys.byteorder), bytes((1, 2, 3, 4)))
        check("stats", stats([10.0, None, 30.0, 20.0]), (10.0, 20.0, 30.0, 25))
        check("stats: all lost", stats([None, None]), (None, None, None, 100))
        check("stats: empty", stats([]), (None, None, None, 0))
        check("colours", [quality(v) for v in (0, 49.9, 50, 99, 100, 199, 200, None)],
              [SYS_GREEN, SYS_GREEN, SYS_YELLOW, SYS_YELLOW, SYS_ORANGE, SYS_ORANGE, SYS_RED, SYS_RED])
        check("text", [ms_text(v) for v in (None, 0.0, 0.4, 0.6, 12.4, 12.5, 1000)], ["--", "<1", "<1", "1", "12", "13", "1000"])
        check("hosts setting", [clean_hosts(v) for v in (["a.example ", "", 5, "a.example", "b", "c", "d", "e"], [], "x",
                                                         ["y" * 41])],
              [["a.example", "b", "c", "d"], HOSTS, HOSTS, HOSTS])
        # ICMP answers -> ICMP; a host that never answers ICMP is tried over TCP; one that did answer before is "lost"
        icmp = {"1.1.1.1": [12.0, None], "9.9.9.9": [None, None]}
        p = Prober(icmp=lambda ip: icmp[ip].pop(0), tcp=lambda ip: 33.0, resolve=lambda h: h)
        check("icmp answer", p.probe("1.1.1.1"), (12.0, "ICMP"))
        check("icmp lost after it worked", p.probe("1.1.1.1"), (None, "ICMP"))
        check("icmp never answered: tcp", p.probe("9.9.9.9"), (33.0, "TCP"))
        def broken(ip):
            raise OSError("no icmp here")
        p = Prober(icmp=broken, tcp=lambda ip: None, resolve=lambda h: h)
        check("icmp unusable: tcp", (p.probe("1.1.1.1"), p.icmp), ((None, "TCP"), None))
        def nxdomain(h):
            raise socket.gaierror("unknown")
        check("name not found", Prober(icmp=None, tcp=lambda ip: 5.0, resolve=nxdomain).probe("nowhere.invalid"), (None, "DNS"))
        check("no icmp given away from Windows", Prober().icmp is None, os.name != "nt")
        a = App(persist=False, mono=lambda: 0.0)
        s = a.snapshot()
        check("waiting", (s["n"], s["ms"], s["lo"], s["loss"], s["host"]), (0, None, "--", 0, "1.1.1.1"))
        render(s)
        for v in (20.4, None, 61.0):
            a.add("1.1.1.1", v, "ICMP")
        a.add("8.8.8.8", 500.0, "ICMP")                          # a late answer for another host
        s = a.snapshot()
        check("snapshot", (s["n"], s["ms"], s["lo"], s["avg"], s["hi"], s["loss"], s["hist"], s["method"]),
              (3, 61.0, "20", "41", "61", 33, (20, -1, 61), "ICMP"))
        render(s)
        a.add("1.1.1.1", None, "ICMP")
        render(a.snapshot())
        for _ in range(100):
            a.add("1.1.1.1", 5.0)
        check("history is bounded", a.snapshot()["n"], HISTORY)
        a.on_key("F9")
        s = a.snapshot()
        check("F9 next host starts afresh", (s["host"], s["n"]), ("8.8.8.8", 0))
        a.on_key("F9")
        check("F9 wraps", a.snapshot()["host"], "1.1.1.1")
        a.s["hosts"] = ["a-very-long-host-name.internal.example.com"]; a.s["host"] = 0
        a.add(a.host(), 1000.0, "TCP")
        render(a.snapshot())
        for _, sn in previews():
            render(sn)
        print("ping sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_diskspace():
    APP = "diskspace"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    PER_PAGE, EVERY_S = 4, 30.0
    DRIVE_FIXED = 3
    U32, U64 = ctypes.c_uint32, ctypes.c_uint64

    def win_drives():
        """[(name, total bytes, free bytes)] of the fixed drives, in letter order."""
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetLogicalDrives.argtypes = []
        k.GetLogicalDrives.restype = U32
        k.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        k.GetDriveTypeW.restype = U32
        k.GetDiskFreeSpaceExW.argtypes = [ctypes.c_wchar_p] + [ctypes.POINTER(U64)] * 3
        k.GetDiskFreeSpaceExW.restype = ctypes.c_int
        out, mask = [], k.GetLogicalDrives()
        for i in range(26):
            if mask >> i & 1:
                root = chr(65 + i) + ":\\"
                try:
                    if k.GetDriveTypeW(root) != DRIVE_FIXED:
                        continue
                    avail, total, free = U64(), U64(), U64()
                    if k.GetDiskFreeSpaceExW(root, ctypes.byref(avail), ctypes.byref(total), ctypes.byref(free)) and total.value:
                        out.append((root[:2], int(total.value), int(free.value)))
                except Exception:                                # one drive that cannot be read does not hide the others
                    pass
        return out

    def read_drives():
        """The drives of this machine, or None when they cannot be read. Away from Windows: the root file system."""
        try:
            if os.name == "nt":
                return win_drives()
            d = shutil.disk_usage("/")
            return [("/", int(d.total), int(d.free))] if d.total else []
        except Exception:
            return None

    def fmt_size(n):
        """Bytes in a few characters: 512 MB, 8.4 GB, 128 GB, 1.8 TB."""
        gb = n / 1024.0 ** 3
        if gb < 0.9995:
            return "%d MB" % int(n / 1024.0 ** 2 + 0.5)
        if gb < 999.5:
            return ("%.1f GB" if gb < 9.95 else "%.0f GB") % gb
        return ("%.2f TB" if gb < 10235 else "%.1f TB") % (gb / 1024.0)

    def fmt_short(n):
        """Bytes in four characters for the compact rows: 512M, 8.4G, 128G, 2.2T."""
        gb = n / 1024.0 ** 3
        if gb < 0.9995:
            return "%dM" % int(n / 1024.0 ** 2 + 0.5)
        if gb < 999.5:
            return ("%.1fG" if gb < 9.95 else "%.0fG") % gb
        return ("%.1fT" if gb < 10235 else "%.0fT") % (gb / 1024.0)

    def used_pct(total, free):
        return max(0, min(100, int(round(100.0 * (total - free) / total)))) if total > 0 else 0

    def fill_colour(pct):
        return SYS_RED if pct >= 90 else SYS_ORANGE if pct >= 75 else SYS_TEAL

    def pages_of(n):
        return max(1, (n + PER_PAGE - 1) // PER_PAGE)

    class App:
        def __init__(self, persist=True, reader=read_drives, mono=time.monotonic):
            self.persist, self.reader, self.mono = persist, reader, mono
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.drives, self.read_once = None, False
            self.page = 0
            self.hint_until = mono() + 8
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                self.tick()
                self.quit.wait(EVERY_S)
        def tick(self):
            try:
                d = self.reader()
            except Exception:
                d = None
            with self.lock:
                self.drives, self.read_once = d, True
        def on_key(self, key):
            with self.lock:
                n = pages_of(len(self.drives or []))
                if key == "F9":
                    self.page = (self.page + 1) % n
            self.hint_until = self.mono() + 5
        def snapshot(self):
            with self.lock:
                drives, done = self.drives, self.read_once
                n = pages_of(len(drives or []))
                self.page = page = min(self.page, n - 1)         # a drive may have gone away
            rows = [dict(name=name.upper(), pct=used_pct(total, free), free=fmt_size(free), size=fmt_size(total),
                         short=fmt_short(free))
                    for name, total, free in drives or []]
            return dict(wait=not done, failed=done and drives is None, count=len(rows), page=page, pages=n,
                        rows=rows[page * PER_PAGE:(page + 1) * PER_PAGE],
                        free=fmt_size(sum(d[2] for d in drives or [])), size=fmt_size(sum(d[1] for d in drives or [])),
                        hint=self.mono() < self.hint_until)

    ACCENT = SYS_TEAL

    def render(s):
        cv = Canvas()
        header(cv, "DISKS", ACCENT, "%d/%d" % (s["page"] + 1, s["pages"]) if s["pages"] > 1 else "")
        if s["wait"] or not s["rows"]:
            csmooth(cv, "--", 30, 18, GRAY2, 0.17)
            footer(cv, "READING" if s["wait"] else "NO DRIVES FOUND" if not s["failed"] else "CANNOT READ DRIVES")
            return cv
        if s["count"] == 1:                                      # one drive: the whole page
            d = s["rows"][0]
            col = fill_colour(d["pct"])
            draw_smooth(cv, d["name"], L, 20, 14, LABEL, 0.17)
            rsmooth(cv, "%d%%" % d["pct"], R, 14, 22, col, 0.17)
            bar(cv, L, 42, R - L + 1, 8, d["pct"] / 100.0, col)
            csmooth(cv, d["free"] + " FREE", 55, 9, LABEL, 0.16)
            csmooth(cv, "OF " + d["size"], 68, 7, LABEL2, 0.15)
        elif s["count"] == 2:                                    # large rows: name and percentage, bar, free of size
            for i, d in enumerate(s["rows"]):
                y = 14 + i * 32
                col = fill_colour(d["pct"])
                draw_smooth(cv, d["name"], L, y, 11, LABEL, 0.17)
                rsmooth(cv, "%d%%" % d["pct"], R, y, 11, col, 0.17)
                bar(cv, L, y + 13, R - L + 1, 6, d["pct"] / 100.0, col)
                csmooth(cv, "%s FREE OF %s" % (d["free"], d["size"]), y + 21, 7, LABEL2, 0.15)
        else:                                                    # compact rows: name, bar, percentage, free space
            for i, d in enumerate(s["rows"]):
                y = 14 + i * 15
                col = fill_colour(d["pct"])
                draw_smooth(cv, d["name"], L, y, 9, LABEL, 0.17)
                bar(cv, L + 17, y + 2, 34, 6, d["pct"] / 100.0, col)
                rsmooth(cv, "%d%%" % d["pct"], 101, y + 1, 8, col, 0.16)
                rsmooth(cv, d["short"], R, y + 1, 8, LABEL2, 0.14)
        if s["hint"] and s["pages"] > 1:
            footer(cv, ins_label("F9") + " NEXT PAGE")
        elif s["count"] > 2:
            footer(cv, "%s FREE OF %s" % (s["free"], s["size"]))
        return cv

    GB = 1024 ** 3

    def _demo(drives, page=0):
        a = App(persist=False, reader=lambda: drives, mono=lambda: 100.0)
        a.tick()
        a.page = page
        return a

    def previews():
        one = [("C:", 476 * GB, 163 * GB)]
        four = [("C:", 476 * GB, 41 * GB), ("D:", 1863 * GB, 912 * GB), ("E:", 3726 * GB, 2210 * GB), ("F:", 931 * GB, 122 * GB)]
        two = [("C:", 237 * GB, 14 * GB), ("D:", 931 * GB, 208 * GB)]
        return [("1_one.png", _demo(one).snapshot()), ("2_four.png", _demo(four).snapshot()), ("3_two.png", _demo(two).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("sizes", [fmt_size(v) for v in (0, 512 * 1024 ** 2, int(0.9999 * GB), GB, int(8.44 * GB), 128 * GB, 999 * GB,
                                              1000 * GB, 1863 * GB, 12000 * GB)],
              ["0 MB", "512 MB", "1.0 GB", "1.0 GB", "8.4 GB", "128 GB", "999 GB", "0.98 TB", "1.82 TB", "11.7 TB"])
        check("short sizes", [fmt_short(v) for v in (300 * 1024 ** 2, int(8.44 * GB), 128 * GB, 2210 * GB, 12000 * GB)],
              ["300M", "8.4G", "128G", "2.2T", "12T"])
        check("used", [used_pct(t, f) for t, f in ((100, 25), (100, 0), (100, 100), (0, 0), (100, 150), (1000, 4))],
              [75, 100, 0, 0, 0, 100])
        check("colours", [fill_colour(v) for v in (0, 74, 75, 89, 90, 100)],
              [SYS_TEAL, SYS_TEAL, SYS_ORANGE, SYS_ORANGE, SYS_RED, SYS_RED])
        check("pages", [pages_of(n) for n in (0, 1, 4, 5, 8, 9)], [1, 1, 1, 2, 2, 3])
        a = App(persist=False, reader=lambda: None, mono=lambda: 0.0)
        s = a.snapshot()
        check("before the first reading", (s["wait"], s["rows"]), (True, []))
        render(s)
        a.tick()
        s = a.snapshot()
        check("reading failed", (s["wait"], s["failed"], s["count"]), (False, True, 0))
        render(s)
        six = [(chr(67 + i) + ":", 100 * GB, (10 + 15 * i) * GB) for i in range(6)]
        a = _demo(six)
        s = a.snapshot()
        check("six drives: first page", (s["count"], s["pages"], s["page"], [d["name"] for d in s["rows"]], s["rows"][0]["pct"],
                                         s["rows"][0]["free"], s["free"], s["size"]),
              (6, 2, 0, ["C:", "D:", "E:", "F:"], 90, "10 GB", "285 GB", "600 GB"))
        render(s)
        a.on_key("F9")
        s = a.snapshot()
        check("F9: second page", (s["page"], [d["name"] for d in s["rows"]]), (1, ["G:", "H:"]))
        render(s)
        a.reader = lambda: six[:3]                               # two drives unplugged while page 2 is shown
        a.tick()
        check("page follows the drives", (a.snapshot()["page"], len(a.snapshot()["rows"])), (0, 3))
        a.on_key("F9")
        check("F9 with one page stays", a.snapshot()["page"], 0)
        def boom():
            raise OSError("gone")
        a.reader = boom
        a.tick()
        check("a reader that raises is a failed reading", a.snapshot()["failed"], True)
        e = App(persist=False, reader=lambda: [], mono=lambda: 0.0)
        e.tick()
        render(e.snapshot())
        live = read_drives()
        if os.name != "nt":
            check("root file system away from Windows", live is not None and len(live) == 1 and live[0][0] == "/"
                  and live[0][1] >= live[0][2] >= 0, True)
        else:
            check("fixed drives on Windows", bool(live) and all(t >= f >= 0 and len(n) == 2 for n, t, f in live), True)
        for _, sn in previews():
            render(sn)
        print("diskspace sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_topprocess():
    APP = "topprocess"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9"}
    REPEAT = ()
    ROWS, EVERY_S = 4, 2.0
    TH32CS_SNAPPROCESS, QUERY_LIMITED = 0x2, 0x1000              # PROCESS_QUERY_LIMITED_INFORMATION

    # fixed-width types, so the layouts are the same wherever this file is checked (wchar_t is 4 bytes away from Windows)
    U16, U32, I32, SIZE_T = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_int32, ctypes.c_size_t
    class FILETIME(ctypes.Structure):
        _fields_ = [("lo", U32), ("hi", U32)]
    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", U32), ("cntUsage", U32), ("th32ProcessID", U32), ("th32DefaultHeapID", SIZE_T),
                    ("th32ModuleID", U32), ("cntThreads", U32), ("th32ParentProcessID", U32), ("pcPriClassBase", I32),
                    ("dwFlags", U32), ("szExeFile", U16 * 260)]
    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [("cb", U32), ("PageFaultCount", U32)] + [(n, SIZE_T) for n in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    def wstr(arr):
        """The text in a zero-ended array of UTF-16 units."""
        return bytes(arr).decode("utf-16-le", "replace").split("\0", 1)[0]

    def _ft(f):
        return (f.hi << 32) | f.lo

    class WinProcs:
        """The process list from Windows. read() gives {(pid, start time): (name, cpu time in 100 ns, memory bytes)}."""
        def __init__(self):
            self.k = self.meminfo = None
        def _load(self):
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            P, H = ctypes.POINTER, ctypes.c_void_p              # handles are pointer-sized: never leave them as int
            k.CreateToolhelp32Snapshot.argtypes = [U32, U32]
            k.CreateToolhelp32Snapshot.restype = H
            for f in (k.Process32FirstW, k.Process32NextW):
                f.argtypes = [H, P(PROCESSENTRY32W)]
                f.restype = ctypes.c_int
            k.OpenProcess.argtypes = [U32, ctypes.c_int, U32]
            k.OpenProcess.restype = H
            k.GetProcessTimes.argtypes = [H] + [P(FILETIME)] * 4
            k.GetProcessTimes.restype = ctypes.c_int
            k.CloseHandle.argtypes = [H]
            k.CloseHandle.restype = ctypes.c_int
            try:
                mem = k.K32GetProcessMemoryInfo                  # Windows 7 and later
            except AttributeError:
                mem = ctypes.WinDLL("psapi").GetProcessMemoryInfo
            mem.argtypes = [H, P(PROCESS_MEMORY_COUNTERS), U32]
            mem.restype = ctypes.c_int
            self.k, self.meminfo = k, mem
        def _one(self, pid):
            """(start time, cpu time, memory) of one process, or None when Windows does not let us look."""
            k = self.k
            h = k.OpenProcess(QUERY_LIMITED, 0, pid)
            if not h:
                return None
            try:
                made, gone, kern, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                if not k.GetProcessTimes(h, ctypes.byref(made), ctypes.byref(gone), ctypes.byref(kern), ctypes.byref(user)):
                    return None
                pm = PROCESS_MEMORY_COUNTERS()
                pm.cb = ctypes.sizeof(pm)
                mem = int(pm.WorkingSetSize) if self.meminfo(h, ctypes.byref(pm), pm.cb) else 0
                return _ft(made), _ft(kern) + _ft(user), mem
            finally:
                k.CloseHandle(h)
        def read(self):
            if self.k is None:
                self._load()
            k = self.k
            snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if not snap or snap == ctypes.c_void_p(-1).value:    # INVALID_HANDLE_VALUE
                return None
            out = {}
            try:
                e = PROCESSENTRY32W()
                e.dwSize = ctypes.sizeof(e)                      # the call fails unless the size is filled in first
                more = k.Process32FirstW(snap, ctypes.byref(e))
                while more:
                    pid = int(e.th32ProcessID)
                    if pid:                                      # 0 is the idle "process"
                        try:
                            one = self._one(pid)
                        except Exception:
                            one = None
                        if one:
                            out[(pid, one[0])] = (wstr(e.szExeFile), one[1], one[2])
                    more = k.Process32NextW(snap, ctypes.byref(e))
            finally:
                k.CloseHandle(snap)
            return out

    def parse_stat(text, tick=100, page=4096):
        """One /proc/<pid>/stat -> (name, start time, cpu time in 100 ns, memory bytes). The name may hold spaces and
    brackets, so the numbers are taken from behind the last ')'."""
        a, b = text.index("("), text.rindex(")")
        f = text[b + 1:].split()                                 # f[0] is field 3 (state)
        cpu = (int(f[11]) + int(f[12])) * 10_000_000 // tick     # utime + stime, fields 14 and 15
        return text[a + 1:b], int(f[19]), cpu, int(f[21]) * page  # start time is field 22, resident pages field 24

    def proc_read(root="/proc"):
        """The process list from /proc (checks away from Windows)."""
        try:
            tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        except (AttributeError, ValueError, OSError):
            tick, page = 100, 4096
        out = {}
        for d in os.listdir(root):
            if d.isdigit():
                try:
                    with open(os.path.join(root, d, "stat"), encoding="utf-8", errors="replace") as f:
                        name, made, cpu, mem = parse_stat(f.read(), tick, page)
                    out[(int(d), made)] = (name, cpu, mem)
                except (OSError, ValueError, IndexError):        # the process ended while we were reading
                    pass
        return out

    class Reader:
        def __init__(self):
            self.win = None
        def read(self):
            try:
                if os.name == "nt":
                    if self.win is None:
                        self.win = WinProcs()
                    return self.win.read()
                return proc_read()
            except Exception:
                return None

    def clean_name(exe):
        """A process name as this screen can draw it: without .EXE, upper case, unknown letters dropped."""
        s = str(exe or "").upper()
        if s.endswith(".EXE"):
            s = s[:-4]
        s = "".join(ch for ch in s if ch in GLYPHS).strip()
        return s or "?"

    def usage(prev, cur, dt, ncpu):
        """Two process lists dt seconds apart -> [dict(name, cpu, mem, n)], one per program name.
    cpu is the share of all `ncpu` processors in per cent; a process that was not in the first list (or whose
    number was reused: the start time differs, so the key does) has no measured share yet."""
        span = dt * 10_000_000.0 * max(1, ncpu)
        out = {}
        for key, (name, cpu, mem) in cur.items():
            name = clean_name(name)
            row = out.setdefault(name, dict(name=name, cpu=0.0, mem=0, n=0))
            if prev is not None and key in prev and span > 0:
                row["cpu"] += max(0.0, 100.0 * (cpu - prev[key][1]) / span)
            row["mem"] += mem
            row["n"] += 1
        for row in out.values():
            row["cpu"] = min(100.0, row["cpu"])
        return list(out.values())

    def top(rows, by, n=ROWS):
        """The n rows with the most `by` ("cpu" or "mem"); equal values in name order so the list does not jump."""
        return sorted(rows, key=lambda r: (-r[by], r["name"]))[:n]

    def fmt_cpu(tenths):
        return "%d.%d%%" % (tenths // 10, tenths % 10) if tenths < 100 else "%d%%" % int(tenths / 10.0 + 0.5)

    def fmt_mem(n):
        mb = n / 1024.0 ** 2
        if mb < 999.5:
            return "%d MB" % int(mb + 0.5)
        return ("%.2f GB" if mb < 10235 else "%.1f GB") % (mb / 1024.0)

    class App:
        def __init__(self, persist=True, reader=None, mono=time.monotonic, ncpu=None):
            self.persist, self.mono = persist, mono
            d = {"mem": 0}
            self.s = load_settings(d) if persist else d
            self.s["mem"] = 1 if self.s["mem"] else 0
            self.reader = reader or Reader().read
            self.ncpu = ncpu or os.cpu_count() or 1
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.prev, self.prev_t = None, 0.0
            self.rows, self.state = [], "wait"                   # wait -> ok / failed
            self.cpu_known = False                               # shares need two readings
            self.hint_until = mono() + 8
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                try:
                    self.tick()
                except Exception:
                    pass
                self.quit.wait(EVERY_S)
        def tick(self):
            cur, t = self.reader(), self.mono()
            with self.lock:
                if cur is None:
                    self.prev, self.rows, self.state = None, [], "failed"
                    return
                self.rows = usage(self.prev, cur, t - self.prev_t, self.ncpu)
                self.cpu_known = self.prev is not None
                self.prev, self.prev_t, self.state = cur, t, "ok"
        def on_key(self, key):
            if key == "F9":
                self.s["mem"] ^= 1
                if self.persist:
                    save_settings(self.s)
            self.hint_until = self.mono() + 5
        def snapshot(self):
            with self.lock:
                rows, state = list(self.rows), self.state
                known = state == "ok" and self.cpu_known
            mem = self.s["mem"]
            if mem:
                best = top(rows, "mem")
                out = [(r["name"], fmt_mem(r["mem"]), r["mem"] >> 20) for r in best]
            else:
                best = top(rows, "cpu") if known else []
                out = [(r["name"], fmt_cpu(int(r["cpu"] * 10 + 0.5)), int(r["cpu"] * 10 + 0.5)) for r in best]
            return dict(mem=mem, state=state if mem or known or state != "ok" else "wait", rows=out,
                        total=min(100, int(sum(r["cpu"] for r in rows) + 0.5)) if known else None,
                        procs=sum(r["n"] for r in rows), hint=self.mono() < self.hint_until)

    CPU_C, MEM_C = SYS_PINK, SYS_GREEN

    def short(text, room, size, weight):
        while text and smooth_width(text, size, weight) > room:
            text = text[:-1]
        return text

    def render(s):
        cv = Canvas()
        col = MEM_C if s["mem"] else CPU_C
        right = "%d PROCS" % s["procs"] if s["mem"] else "" if s["total"] is None else "ALL %d%%" % s["total"]
        header(cv, "TOP RAM" if s["mem"] else "TOP CPU", col, right if s["state"] == "ok" else "")
        if s["state"] != "ok" or not s["rows"]:
            csmooth(cv, "--", 30, 18, GRAY2, 0.17)
            footer(cv, "MEASURING" if s["state"] == "wait" else "CANNOT READ PROCESSES" if s["state"] == "failed" else "NOTHING")
            return cv
        scale = float(max([1 if s["mem"] else 50] + [r[2] for r in s["rows"]]))   # CPU: a full bar is 5 % at least
        for i, (name, value, amount) in enumerate(s["rows"]):
            y = 14 + i * 15
            w = smooth_width(value, 8, 0.16)
            draw_smooth(cv, short(name, R - L - w - 6, 8, 0.15), L, y, 8, LABEL, 0.15)
            rsmooth(cv, value, R, y, 8, col, 0.16)
            bar(cv, L, y + 10, R - L + 1, 3, amount / scale, col)
        if s["hint"]:
            footer(cv, ins_label("F9") + (" CPU" if s["mem"] else " MEMORY"))
        return cv

    MB = 1024 ** 2
    SAMPLE = (("chrome.exe", 61, 2890), ("Code.exe", 143, 1630), ("MsMpEng.exe", 12, 412), ("explorer.exe", 4, 268),
              ("Discord.exe", 21, 540), ("steamwebhelper.exe", 9, 730), ("python.exe", 2, 96), ("dwm.exe", 31, 180))

    def _demo(procs, mem=0, ncpu=8, dt=2.0):
        """An app that has read `procs` (name, cpu use in per mille of the whole PC, memory in MB) twice, dt apart."""
        clock = [50.0]
        first = {(i + 100, 5): (name, 0, m * MB) for i, (name, c, m) in enumerate(procs)}
        second = {(i + 100, 5): (name, int(c / 1000.0 * dt * ncpu * 10_000_000), m * MB) for i, (name, c, m) in enumerate(procs)}
        feed = [first, second]
        a = App(persist=False, reader=lambda: feed.pop(0), mono=lambda: clock[0], ncpu=ncpu)
        a.tick()
        clock[0] += dt
        a.tick()
        a.s["mem"] = mem
        a.hint_until = 0
        return a

    def previews():
        busy = (("ffmpeg.exe", 612, 890), ("chrome.exe", 148, 3410), ("obs64.exe", 97, 1210), ("System Idle", 0, 0),
                ("RuntimeBroker.exe", 14, 77), ("AudioDG.exe", 31, 44))
        return [("1_cpu.png", _demo(SAMPLE).snapshot()), ("2_memory.png", _demo(SAMPLE, mem=1).snapshot()),
                ("3_busy.png", _demo(busy).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            check("64-bit layouts", (ctypes.sizeof(PROCESSENTRY32W), PROCESSENTRY32W.th32DefaultHeapID.offset,
                                     PROCESSENTRY32W.szExeFile.offset, ctypes.sizeof(PROCESS_MEMORY_COUNTERS),
                                     PROCESS_MEMORY_COUNTERS.WorkingSetSize.offset), (568, 16, 44, 72, 16))
        else:
            check("32-bit layouts", (ctypes.sizeof(PROCESSENTRY32W), PROCESSENTRY32W.szExeFile.offset,
                                     ctypes.sizeof(PROCESS_MEMORY_COUNTERS)), (556, 36, 40))
        e = PROCESSENTRY32W()
        for i, ch in enumerate("Code.exe"):
            e.szExeFile[i] = ord(ch)
        check("name from the entry", wstr(e.szExeFile), "Code.exe")
        check("names", [clean_name(v) for v in ("chrome.exe", "Code.EXE", "my app.exe", "記事本.exe", "", "a_b-1")],
              ["CHROME", "CODE", "MY APP", "?", "?", "A_B-1"])
        # 8 processors, 2 seconds: 16 s of processor time in all. 4 s used -> 25 %.
        prev = {(1, 9): ("a.exe", 1000, 50 * MB), (2, 9): ("b.exe", 0, 10 * MB), (3, 9): ("b.exe", 500, 20 * MB),
                (7, 1): ("old.exe", 99 * 10 ** 9, MB)}
        cur = {(1, 9): ("a.exe", 1000 + 40_000_000, 60 * MB), (2, 9): ("b.exe", 8_000_000, 10 * MB),
               (3, 9): ("b.exe", 500 + 8_000_000, 20 * MB), (7, 2): ("new.exe", 5, 3 * MB), (8, 3): ("idle.exe", 0, 900 * MB)}
        rows = {r["name"]: r for r in usage(prev, cur, 2.0, 8)}
        check("cpu share", (rows["A"]["cpu"], rows["B"]["cpu"], rows["B"]["mem"], rows["B"]["n"]), (25.0, 10.0, 30 * MB, 2))
        check("reused process number is a new process", rows["NEW"]["cpu"], 0.0)
        check("first reading: no shares", [r["cpu"] for r in usage(None, cur, 0.0, 8)], [0.0] * 4)
        check("time going backwards counts as nothing",
              usage({(1, 9): ("a", 500, 0)}, {(1, 9): ("a", 100, 0)}, 2.0, 1)[0]["cpu"], 0.0)
        check("never above 100", usage({(1, 9): ("a", 0, 0)}, {(1, 9): ("a", 10 ** 9, 0)}, 1.0, 1)[0]["cpu"], 100.0)
        check("top by cpu", [r["name"] for r in top(list(rows.values()), "cpu", 3)], ["A", "B", "IDLE"])
        check("top by memory", [r["name"] for r in top(list(rows.values()), "mem", 2)], ["IDLE", "A"])
        check("cpu text", [fmt_cpu(v) for v in (0, 4, 99, 100, 254, 255, 1000)],
              ["0.0%", "0.4%", "9.9%", "10%", "25%", "26%", "100%"])
        check("memory text", [fmt_mem(v) for v in (0, 412 * MB, 999 * MB, 1024 * MB, 2890 * MB, 20000 * MB)],
              ["0 MB", "412 MB", "999 MB", "1.00 GB", "2.82 GB", "19.5 GB"])
        stat = "4242 (Web Content (x) 1) S 1 4242 4242 0 -1 4194560 100 0 0 0 250 50 0 0 20 0 9 0 777 1000000 2048 184467 1 1 0"
        check("/proc stat", parse_stat(stat, 100, 4096), ("Web Content (x) 1", 777, 300 * 100_000, 2048 * 4096))
        a = App(persist=False, reader=lambda: None, mono=lambda: 0.0, ncpu=8)
        check("before the first reading", a.snapshot()["state"], "wait")
        render(a.snapshot())
        a.tick()
        check("reading failed", (a.snapshot()["state"], a.snapshot()["rows"]), ("failed", []))
        render(a.snapshot())
        a = _demo(SAMPLE)
        s = a.snapshot()
        check("cpu page", (s["state"], s["rows"], s["total"], s["procs"]),
              ("ok", [("CODE", "14%", 143), ("CHROME", "6.1%", 61), ("DWM", "3.1%", 31), ("DISCORD", "2.1%", 21)], 28, 8))
        render(s)
        a.on_key("F9")
        s = a.snapshot()
        check("F9: memory page", (s["mem"], [r[:2] for r in s["rows"]], s["hint"]),
              (1, [("CHROME", "2.82 GB"), ("CODE", "1.59 GB"), ("STEAMWEBHELPER", "730 MB"), ("DISCORD", "540 MB")], True))
        render(s)
        a.on_key("F9")
        check("F9 back", a.snapshot()["mem"], 0)
        one = [{(1, 1): ("only.exe", 0, MB)}]
        b = App(persist=False, reader=lambda: one[0], mono=lambda: 0.0, ncpu=4)
        b.tick()
        check("one reading: cpu still being measured, memory known", (b.snapshot()["state"], b.snapshot()["rows"]), ("wait", []))
        b.s["mem"] = 1
        check("memory after one reading", b.snapshot()["rows"], [("ONLY", "1 MB", 1)])
        render(b.snapshot())
        live = Reader().read()                                    # the real list of this machine, whatever it is
        check("live read", live is None or (isinstance(live, dict) and all(len(v) == 3 for v in live.values())), True)
        if os.name != "nt":
            check("/proc gives this process", any(k[0] == os.getpid() for k in live or {}), True)
        for _, sn in previews():
            render(sn)
        print("topprocess sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_battery():
    APP = "battery"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    LEVELS = (20, 10)                                            # warn when the charge falls to these
    ALERT_S, EVERY_S = 60, 5.0
    NONE = dict(present=False, pct=None, ac=True, charging=False, secs=None)

    U8, U32 = ctypes.c_uint8, ctypes.c_uint32
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", U8), ("BatteryFlag", U8), ("BatteryLifePercent", U8), ("SystemStatusFlag", U8),
                    ("BatteryLifeTime", U32), ("BatteryFullLifeTime", U32)]

    def decode(ac, flag, pct, secs):
        """The fields of a SYSTEM_POWER_STATUS as plain data. BatteryFlag: 8 = charging, 128 = no battery, 255 = unknown;
    a percentage of 255 is unknown; the time left is 0xFFFFFFFF when unknown and means nothing on mains."""
        if (flag != 255 and flag & 128) or pct > 100:
            return dict(NONE, ac=ac != 0)
        return dict(present=True, pct=int(pct), ac=ac == 1, charging=flag != 255 and bool(flag & 8),
                    secs=None if ac == 1 or secs >= 0xFFFFFFFF or secs <= 0 else int(secs))

    def win_power():
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
        k.GetSystemPowerStatus.restype = ctypes.c_int
        st = SYSTEM_POWER_STATUS()
        if not k.GetSystemPowerStatus(ctypes.byref(st)):
            return None
        return decode(st.ACLineStatus, st.BatteryFlag, st.BatteryLifePercent, st.BatteryLifeTime)

    def sys_power(root="/sys/class/power_supply"):
        """The same reading from Linux's power-supply files (checks away from Windows)."""
        for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            try:
                with open(os.path.join(root, name, "type")) as f:
                    if f.read().strip() != "Battery":
                        continue
                with open(os.path.join(root, name, "capacity")) as f:
                    pct = max(0, min(100, int(f.read().strip())))
                with open(os.path.join(root, name, "status")) as f:
                    status = f.read().strip()
                return dict(present=True, pct=pct, ac=status != "Discharging", charging=status == "Charging", secs=None)
            except (OSError, ValueError):
                pass
        return dict(NONE)

    def read_power():
        """dict(present, pct, ac, charging, secs), or None when the reading fails."""
        try:
            return win_power() if os.name == "nt" else sys_power()
        except Exception:
            return None

    def crossed(prev, cur):
        """The lowest warning level the charge has just fallen to (it was above, now it is at or below); 0 for none."""
        hit = [lv for lv in LEVELS if prev > lv >= cur]
        return min(hit) if hit else 0

    def fmt_left(secs):
        m = int(secs) // 60
        return "%dH %02dM LEFT" % (m // 60, m % 60) if m >= 60 else "%d MIN LEFT" % max(1, m)

    class App:
        def __init__(self, persist=True, reader=read_power, mono=time.monotonic):
            self.persist, self.reader, self.mono = persist, reader, mono
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.last, self.read_once = None, False
            self.alert_until, self.alert_level = 0.0, 0
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                self.tick()
                self.quit.wait(EVERY_S)
        def tick(self):
            try:
                r = self.reader()
            except Exception:
                r = None
            with self.lock:
                prev, self.read_once = self.last, True
                if r and r["present"]:
                    if r["ac"]:
                        self.alert_until = 0.0                   # plugged in: nothing left to warn about
                    elif prev and prev["present"]:
                        hit = crossed(prev["pct"], r["pct"])
                        if hit:
                            self.alert_until, self.alert_level = self.mono() + ALERT_S, hit
                if r is not None or prev is None:
                    self.last = r                                # one failed reading keeps the last good one
        def on_key(self, key):
            with self.lock:
                self.alert_until = 0.0                           # any key answers the warning
        def snapshot(self):
            with self.lock:
                r, done, until, level = self.last, self.read_once, self.alert_until, self.alert_level
            r = r or dict(NONE, ac=None)
            left = "" if r["secs"] is None else fmt_left(r["secs"])
            return dict(wait=not done, failed=done and self.last is None, present=r["present"], pct=r["pct"], ac=r["ac"],
                        charging=r["charging"], left=left, alert=level if self.mono() < until and r["present"] else 0)

    def attention(s):
        """Inside the carousel: come to the front for a minute when the battery falls to 20 % and to 10 %."""
        return bool(s.get("alert"))

    ACCENT = SYS_GREEN
    BX, BY, BW, BH = L + 1, 19, 48, 26                           # the battery drawing

    def level_colour(pct, ac):
        return SYS_GREEN if ac or pct > 20 else SYS_ORANGE if pct > 10 else SYS_RED

    def bolt(cv, cx, cy, colour, edge):
        pts = [(cx + 2.5, cy - 7), (cx - 3.5, cy + 1), (cx + 3.5, cy - 1), (cx - 2.5, cy + 7)]
        cv.polyline(pts, 5.0, edge)
        cv.polyline(pts, 2.2, colour)

    def cell(cv, pct, colour, shell=GRAY1):
        """A battery lying down, filled from the left by the charge."""
        cv.rframe(BX, BY, BW, BH, 7, shell, 2.0)
        cv.rrect(BX + BW + 1, BY + 8, 3, BH - 16, 1.5, shell)
        if pct:
            cv.rrect(BX + 4, BY + 4, max(6, int((BW - 8) * pct / 100.0 + 0.5)), BH - 8, 3.5, colour)

    def plug(cv, cx, cy, colour):
        """A mains plug: two pins, a round body and its cord."""
        cv.rrect(cx - 6, cy - 13, 3, 8, 1.5, colour)
        cv.rrect(cx + 3, cy - 13, 3, 8, 1.5, colour)
        cv.rrect(cx - 10, cy - 6, 20, 13, 6, colour)
        cv.polyline([(cx, cy + 7), (cx, cy + 14)], 3.0, colour)

    def render(s):
        cv = Canvas()
        if s["alert"]:                                           # the warning: the whole safe area in red
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
            csmooth(cv, "LOW BATTERY", 9, 10, BLACK, 0.19)
            csmooth(cv, "%d%%" % s["pct"], 27, 28, BLACK, 0.18)
            csmooth(cv, s["left"] or "PLUG IN SOON", 63, 8, BLACK, 0.18)
            csmooth(cv, ins_label("F9") + ": OK", 75, 7, BLACK, 0.17)
            return cv
        if s["wait"] or s["failed"]:
            header(cv, "BATTERY", ACCENT)
            cell(cv, 0, GRAY4, GRAY3)
            rsmooth(cv, "--", R, 21, 22, GRAY2, 0.17)
            footer(cv, "READING" if s["wait"] else "CANNOT READ POWER STATUS")
            return cv
        if not s["present"]:
            header(cv, "POWER", ACCENT, "AC" if s["ac"] else "")
            plug(cv, CX, 30, SYS_GREEN if s["ac"] else GRAY2)
            csmooth(cv, "NO BATTERY", 50, 10, LABEL, 0.17)
            csmooth(cv, "ON AC POWER" if s["ac"] else "POWER SOURCE UNKNOWN", 65, 8, LABEL2, 0.15)
            return cv
        col = level_colour(s["pct"], s["ac"])
        header(cv, "BATTERY", ACCENT, "AC" if s["ac"] else "")
        cell(cv, s["pct"], col)
        if s["charging"]:
            bolt(cv, BX + BW / 2.0, BY + BH / 2.0, LABEL, BLACK)
        t = "%d%%" % s["pct"]
        size = fit_size(t, R - (BX + BW + 9), (22, 20, 18, 16), 0.17)
        rsmooth(cv, t, R, BY + (BH - size) // 2, size, LABEL, 0.17)
        line = "CHARGING" if s["charging"] else "FULLY CHARGED" if s["ac"] and s["pct"] >= 99 else \
            "PLUGGED IN" if s["ac"] else s["left"] or "ON BATTERY"
        csmooth(cv, line, 54, 10, col if not s["ac"] and s["pct"] <= 20 else LABEL, 0.16)
        if not s["ac"] and s["pct"] <= 20:
            footer(cv, "LOW BATTERY: PLUG IN", col)
        elif s["charging"]:
            footer(cv, "%d%% TO GO" % (100 - s["pct"]))
        elif not s["ac"]:
            footer(cv, "ON BATTERY POWER" if s["left"] else "NO TIME ESTIMATE YET")
        return cv

    def _demo(*readings):
        clock = [0.0]
        feed = list(readings)
        a = App(persist=False, reader=lambda: feed.pop(0) if len(feed) > 1 else feed[0], mono=lambda: clock[0])
        for _ in readings:
            a.tick()
        a.clock = clock
        return a

    def _bat(pct, ac=False, charging=False, secs=None):
        return dict(present=True, pct=pct, ac=ac, charging=charging, secs=secs)

    def previews():
        return [("1_battery.png", _demo(_bat(76, secs=3 * 3600 + 40 * 60)).snapshot()),
                ("2_charging.png", _demo(_bat(43, True, True)).snapshot()),
                ("3_desktop.png", _demo(dict(NONE)).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("structure matches Windows", (ctypes.sizeof(SYSTEM_POWER_STATUS), SYSTEM_POWER_STATUS.BatteryLifePercent.offset,
                                            SYSTEM_POWER_STATUS.BatteryLifeTime.offset), (12, 2, 4))
        check("on battery", decode(0, 1, 76, 13200), _bat(76, secs=13200))
        check("charging", decode(1, 8 | 1, 43, 0xFFFFFFFF), _bat(43, True, True))
        check("full on mains", decode(1, 1, 100, 0xFFFFFFFF), _bat(100, True))
        check("no estimate yet", decode(0, 2, 18, 0xFFFFFFFF), _bat(18))
        check("desktop: no battery", decode(1, 128, 255, 0xFFFFFFFF), NONE)
        check("unknown percentage", decode(1, 0, 255, 0)["present"], False)
        check("unknown flag, known percentage", decode(0, 255, 50, 600), _bat(50, secs=600))
        check("unknown line status is not mains", decode(255, 1, 50, 0xFFFFFFFF)["ac"], False)
        check("crossing", [crossed(p, c) for p, c in ((21, 20), (20, 19), (25, 15), (11, 10), (25, 9), (10, 9), (15, 16),
                                                      (50, 49))],
              [20, 0, 20, 10, 10, 0, 0, 0])
        check("time left", [fmt_left(v) for v in (20, 59 * 60, 3600, 3 * 3600 + 40 * 60 + 59)],
              ["1 MIN LEFT", "59 MIN LEFT", "1H 00M LEFT", "3H 40M LEFT"])
        a = App(persist=False, reader=lambda: None, mono=lambda: 0.0)
        check("before the first reading", (a.snapshot()["wait"], attention(a.snapshot())), (True, False))
        render(a.snapshot())
        a.tick()
        check("reading failed", (a.snapshot()["failed"], a.snapshot()["present"]), (True, False))
        render(a.snapshot())
        # running down: starting at a low level is not news, falling to 20 % is, and so is 10 %
        a = _demo(_bat(15))
        check("already low at the start: no warning", attention(a.snapshot()), False)
        a = _demo(_bat(22), _bat(21))
        check("21 %: nothing yet", a.snapshot()["alert"], 0)
        a.reader = lambda: _bat(20, secs=1500)
        a.tick()
        s = a.snapshot()
        check("20 %: warning", (s["alert"], attention(s), s["left"]), (20, True, "25 MIN LEFT"))
        render(s)
        a.clock[0] += ALERT_S - 1
        check("still on after 59 s", attention(a.snapshot()), True)
        a.clock[0] += 1
        check("over after a minute", attention(a.snapshot()), False)
        a.reader = lambda: _bat(19)
        a.tick()
        check("19 %: no second warning for the same level", attention(a.snapshot()), False)
        a.reader = lambda: _bat(10)
        a.tick()
        check("10 %: warning again", a.snapshot()["alert"], 10)
        a.on_key("F10")
        check("a key cancels", attention(a.snapshot()), False)
        render(a.snapshot())
        b = _demo(_bat(21), _bat(20))
        b.reader = lambda: _bat(20, True, True)
        b.tick()
        check("plugging in cancels", attention(b.snapshot()), False)
        c = _demo(_bat(30, True, True), _bat(18, True, True))
        check("no warning while on mains", attention(c.snapshot()), False)
        d = _demo(_bat(21))
        d.reader = lambda: None
        d.tick()
        check("a failed reading keeps the last one", (d.snapshot()["pct"], d.snapshot()["failed"]), (21, False))
        d.reader = lambda: _bat(20)
        d.tick()
        check("and the fall is still noticed", d.snapshot()["alert"], 20)
        for r in (_bat(100, True), _bat(55, True), _bat(8), _bat(15, secs=600), _bat(100), dict(NONE), dict(NONE, ac=False)):
            render(_demo(r).snapshot())
        live = read_power()                                      # the real reading of this machine, whatever it is
        check("live reading", live is None or set(live) == set(NONE), True)
        for _, sn in previews():
            render(sn)
        print("battery sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_uptime():
    APP = "uptime"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x79: "F10"}
    REPEAT = ()
    INS_KEYS = {"INS+2": "F10", "INS+BACKSPACE": "F10", "INS+ENTER": None}   # on its own; INS+2 first: the hint fits
    SAVE_EVERY_S = 600                                           # a growing record is written this often at most
    WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    def win_uptime():
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetTickCount64.argtypes = []
        k.GetTickCount64.restype = ctypes.c_uint64               # the default (a 32-bit int) would cut the value off
        return int(k.GetTickCount64() // 1000)

    def read_uptime():
        """Seconds since this machine started, or None when that cannot be read."""
        try:
            if os.name == "nt":
                return win_uptime()
            with open("/proc/uptime") as f:
                return int(float(f.read().split()[0]))
        except Exception:
            return None

    def parts(secs):
        """Seconds -> the pieces shown: [(number, unit), ...] -- days only when there are any, never seconds."""
        m = max(0, int(secs)) // 60
        d, h, m = m // 1440, m % 1440 // 60, m % 60
        if d:
            return [(str(d), "D"), ("%02d" % h, "H"), ("%02d" % m, "M")]
        if h:
            return [(str(h), "H"), ("%02d" % m, "M")]
        return [(str(m), "M")]

    def brief(secs):
        """A duration in two units at most: 45M, 2H 05M, 12D 03H."""
        return " ".join(n + u for n, u in parts(secs)[:2])

    def stamp(t, local):
        """A moment as MON 30 NOV 08:14."""
        lt = local(t)
        return "%s %d %s %02d:%02d" % (WDAYS[lt.tm_wday], lt.tm_mday, MONTHS[lt.tm_mon - 1], lt.tm_hour, lt.tm_min)

    class App:
        def __init__(self, persist=True, reader=read_uptime, now=time.time, mono=time.monotonic, local=time.localtime):
            self.persist, self.reader, self.now, self.mono, self.local = persist, reader, now, mono, local
            d = {"longest": 0}
            self.s = load_settings(d) if persist else d
            self.s["longest"] = max(0, self.s["longest"])
            self.started = mono()
            self.boot = None                                     # when the PC started, as a clock time
            self.saved_at = None
            self.hint_until = mono() + 8
        def start(self): pass
        def stop(self):
            if self.persist:
                save_settings(self.s)
        def on_key(self, key):
            if key == "F10":
                self.s["longest"] = 0
                self.saved_at = None                             # snapshot() stores the fresh record
            self.hint_until = self.mono() + 5
        def snapshot(self):
            try:
                up = self.reader()
            except Exception:
                up = None
            mono = self.mono()
            base = dict(session=brief(mono - self.started), hint=mono < self.hint_until)
            if up is None:
                return dict(base, up=None, since="", record=brief(self.s["longest"]) if self.s["longest"] else "--", best=False)
            boot = self.now() - up
            if self.boot is None or abs(boot - self.boot) > 90:  # kept steady: recomputed only when the clock was set
                self.boot = boot
            best = up >= self.s["longest"]
            if best:
                self.s["longest"] = up
                if self.persist and (self.saved_at is None or mono - self.saved_at >= SAVE_EVERY_S):
                    self.saved_at = mono
                    save_settings(self.s)
            return dict(base, up=parts(up), since=stamp(self.boot, self.local), record=brief(self.s["longest"]), best=best)

    ACCENT = SYS_MINT

    def draw_parts(cv, pieces, y, size, cx=CX):
        """Numbers in white with their unit letters in the accent colour, centred as one line."""
        gap, space = max(1, int(size * 0.12 + 0.5)), int(size * 0.34)
        widths = [(smooth_width(n, size, 0.17), smooth_width(u, size, 0.17)) for n, u in pieces]
        total = sum(a + gap + b for a, b in widths) + space * (len(pieces) - 1)
        x = cx - total / 2.0
        for (n, u), (a, b) in zip(pieces, widths):
            draw_smooth(cv, n, x, y, size, LABEL, 0.17)
            draw_smooth(cv, u, x + a + gap, y, size, ACCENT, 0.17)
            x += a + gap + b + space
        return total

    def fit_parts(pieces, room, sizes):
        for size in sizes:
            gap, space = max(1, int(size * 0.12 + 0.5)), int(size * 0.34)
            if sum(smooth_width(n, size, 0.17) + gap + smooth_width(u, size, 0.17) for n, u in pieces) \
                    + space * (len(pieces) - 1) <= room:
                return size
        return sizes[-1]

    def render(s):
        cv = Canvas()
        header(cv, "UPTIME", ACCENT, ins_label("F10", INS_KEYS) + " CLEAR" if s["hint"] else "")
        if s["up"] is None:
            csmooth(cv, "--", 18, 20, GRAY2, 0.17)
            csmooth(cv, "CANNOT READ UPTIME", 44, 7, LABEL2, 0.15)
        else:
            pieces = [tuple(p) for p in s["up"]]
            size = fit_parts(pieces, R - L + 1, (24, 22, 20, 18, 16, 14))
            draw_parts(cv, pieces, 15 + (24 - size) // 2, size)
            csmooth(cv, "SINCE " + s["since"], 44, 7, LABEL2, 0.15)
        for cx, name, value, col in ((L + 28, "THIS PAGE", s["session"], LABEL),
                                     (R - 28, "RECORD", s["record"], ACCENT if s["best"] else LABEL)):
            cv.rrect(cx - 28, 55, 56, 28, 5, GRAY6)
            csmooth(cv, name, 59, 7, GRAY1, 0.15, cx)
            csmooth(cv, value, 70, 9, col, 0.16, cx)
        return cv

    def _demo(up, longest, session, now=1_796_200_000.0):
        clock = [0.0]
        a = App(persist=False, reader=lambda: up, now=lambda: now, mono=lambda: clock[0], local=time.gmtime)
        a.s["longest"] = longest
        clock[0] = session
        return a

    def previews():
        return [("1_days.png", _demo(3 * 86400 + 4 * 3600 + 12 * 60, 12 * 86400 + 3 * 3600, 2 * 3600 + 300).snapshot()),
                ("2_hours.png", _demo(5 * 3600 + 47 * 60, 9 * 86400 + 20 * 3600, 5 * 3600 + 41 * 60).snapshot()),
                ("3_record.png", _demo(21 * 86400 + 16 * 3600 + 5 * 60, 21 * 86400 + 16 * 3600, 6 * 86400 + 7200).snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        check("parts", [parts(v) for v in (0, 59, 60, 3599, 3600, 86399, 86400, 86400 * 12 + 3 * 3600 + 7 * 60 + 59)],
              [[("0", "M")], [("0", "M")], [("1", "M")], [("59", "M")], [("1", "H"), ("00", "M")], [("23", "H"), ("59", "M")],
               [("1", "D"), ("00", "H"), ("00", "M")], [("12", "D"), ("03", "H"), ("07", "M")]])
        check("brief", [brief(v) for v in (0, 45 * 60, 2 * 3600 + 300, 12 * 86400 + 3 * 3600 + 420)],
              ["0M", "45M", "2H 05M", "12D 03H"])
        check("stamp", stamp(1_796_200_000 - 274_320, time.gmtime), "SUN 29 NOV 04:14")
        clock, up, now = [0.0], [1000], [1_796_200_000.0]
        a = App(persist=False, reader=lambda: up[0], now=lambda: now[0], mono=lambda: clock[0], local=time.gmtime)
        s = a.snapshot()
        check("first", (s["up"], s["record"], s["best"], s["session"], s["since"]),
              ([("16", "M")], "16M", True, "0M", stamp(now[0] - 1000, time.gmtime)))
        clock[0], up[0], now[0] = 30.0, 1030, now[0] + 31.0      # the two clocks drift by a second: same start time
        check("start time stays put", a.snapshot()["since"], s["since"])
        now[0] += 7200.0                                         # the clock was set forward two hours
        check("start time follows a set clock", a.snapshot()["since"], stamp(now[0] - 1030, time.gmtime))
        a.s["longest"] = 5000
        s = a.snapshot()
        check("record not reached", (s["record"], s["best"], a.s["longest"]), ("1H 23M", False, 5000))
        up[0] = 5001
        check("record beaten", (a.snapshot()["best"], a.s["longest"]), (True, 5001))
        a.on_key("F10")
        check("F10 forgets the record: it starts again from now", (a.snapshot()["record"], a.s["longest"]), ("1H 23M", 5001))
        up[0] = 100                                              # after a restart the record stays
        s = a.snapshot()
        check("after a restart", (s["up"], s["record"], s["best"]), ([("1", "M")], "1H 23M", False))
        render(s)
        up[0] = None
        s = a.snapshot()
        check("reading failed", (s["up"], s["record"]), (None, "1H 23M"))
        render(s)
        def boom():
            raise OSError("no")
        b = App(persist=False, reader=boom)
        check("a reader that raises", (b.snapshot()["up"], b.snapshot()["record"]), (None, "--"))
        render(b.snapshot())
        render(_demo(999 * 86400 + 23 * 3600 + 59 * 60, 0, 0).snapshot())
        live = read_uptime()
        check("live uptime", live is not None and live >= 0, True)
        for _, sn in previews():
            render(sn)
        print("uptime sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_netinfo():
    APP = "netinfo"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x7A: "F11"}
    REPEAT = ()
    INS_KEYS = {"INS": "F11"}
    URL = "https://api.ipify.org?format=json"
    POLL_S, LOCAL_S = 1800, 30.0
    KINDS = {6: "ETHERNET", 71: "WI-FI", 23: "PPP", 243: "MOBILE", 244: "MOBILE"}     # IP_ADAPTER_INFO.Type
    ERROR_BUFFER_OVERFLOW = 111

    U8, U32, I32 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_int32
    class IP_ADDR_STRING(ctypes.Structure):
        _fields_ = [("Next", ctypes.c_void_p), ("IpAddress", ctypes.c_char * 16), ("IpMask", ctypes.c_char * 16),
                    ("Context", U32)]
    class IP_ADAPTER_INFO(ctypes.Structure):
        _fields_ = [("Next", ctypes.c_void_p), ("ComboIndex", U32), ("AdapterName", ctypes.c_char * 260),
                    ("Description", ctypes.c_char * 132), ("AddressLength", U32), ("Address", U8 * 8), ("Index", U32),
                    ("Type", U32), ("DhcpEnabled", U32), ("CurrentIpAddress", ctypes.c_void_p),
                    ("IpAddressList", IP_ADDR_STRING), ("GatewayList", IP_ADDR_STRING), ("DhcpServer", IP_ADDR_STRING),
                    ("HaveWins", I32), ("PrimaryWinsServer", IP_ADDR_STRING), ("SecondaryWinsServer", IP_ADDR_STRING),
                    ("LeaseObtained", ctypes.c_ssize_t), ("LeaseExpires", ctypes.c_ssize_t)]

    def _addresses(first):
        """The addresses in an IP_ADDR_STRING list: the first entry is part of the adapter, the rest hang off Next."""
        out, node = [], first
        while len(out) < 32:
            ip = node.IpAddress.decode("ascii", "replace")
            if ip and ip != "0.0.0.0":
                out.append(ip)
            if not node.Next:
                break
            node = IP_ADDR_STRING.from_address(node.Next)
        return out

    def win_adapters():
        """[dict(name, kind, ips, gateway)] from GetAdaptersInfo (IPv4 adapters)."""
        dll = ctypes.WinDLL("iphlpapi")
        dll.GetAdaptersInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(U32)]
        dll.GetAdaptersInfo.restype = U32
        size, buf, rc = U32(0), None, ERROR_BUFFER_OVERFLOW
        for _ in range(3):                                       # the list can grow between asking its size and reading it
            rc = dll.GetAdaptersInfo(buf, ctypes.byref(size))
            if rc != ERROR_BUFFER_OVERFLOW or not size.value:
                break
            buf = ctypes.create_string_buffer(size.value)
        if rc != 0 or buf is None:
            return []
        out, addr = [], ctypes.addressof(buf)                    # every Next pointer points into buf, which we still hold
        while addr and len(out) < 64:
            a = IP_ADAPTER_INFO.from_address(addr)
            gw = _addresses(a.GatewayList)
            out.append(dict(name=a.Description.decode("ascii", "replace"), kind=KINDS.get(int(a.Type), ""),
                            ips=_addresses(a.IpAddressList), gateway=gw[0] if gw else ""))
            addr = a.Next
        return out

    def parse_route(text):
        """/proc/net/route -> [dict(name, kind, ips, gateway)] with the adapter of the default route, or []."""
        for line in text.splitlines()[1:]:
            f = line.split()
            if len(f) >= 4 and f[1] == "00000000" and int(f[3], 16) & 2:        # destination 0.0.0.0, flag "gateway"
                gw = ".".join(str(b) for b in bytes.fromhex(f[2])[::-1])        # the address is stored low byte first
                return [dict(name=f[0], kind="", ips=[], gateway=gw)]
        return []

    def read_adapters():
        try:
            if os.name == "nt":
                return win_adapters()
            with open("/proc/net/route") as f:
                return parse_route(f.read())
        except Exception:
            return []

    def pick_adapter(adapters, ip):
        """The adapter that carries address `ip`; failing that the first one with a gateway; None when there is none."""
        for a in adapters:
            if ip and ip in a["ips"]:
                return a
        return next((a for a in adapters if a["gateway"]), None)

    def local_ip():
        """The address this PC uses towards the internet. Connecting a UDP socket only picks the route: nothing is sent."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except OSError:
            return ""
        finally:
            s.close()

    def read_local():
        """dict(name, ip, gateway, adapter, kind) of this machine; "" for what cannot be found."""
        try:
            name = socket.gethostname()
        except Exception:
            name = ""
        try:
            ip = local_ip()
        except Exception:
            ip = ""
        a = pick_adapter(read_adapters(), ip) or dict(name="", kind="", gateway="")
        return dict(name=name, ip=ip, gateway=a["gateway"], adapter=a["name"], kind=a["kind"])

    def parse_public(j):
        """The answer of api.ipify.org -> the address, checked to be an address (IPv4 or IPv6) and nothing else."""
        ip = j.get("ip") if isinstance(j, dict) else None
        if not isinstance(ip, str) or not 3 <= len(ip) <= 45 or any(ch not in "0123456789abcdefABCDEF.:" for ch in ip):
            raise ValueError("no address in the answer")
        return ip.upper()

    def clean(s):
        """Text in the letters this screen can draw (adapter names come with (R), lower case and worse)."""
        s = str(s or "").upper().replace("(R)", "").replace("(TM)", "")
        return " ".join("".join(ch if ch in GLYPHS else " " for ch in s).split())

    class App:
        def __init__(self, persist=True, reader=read_local, mono=time.monotonic, fetch=None):
            self.persist, self.reader, self.mono = persist, reader, mono
            self.poller = Poller(fetch or (lambda: parse_public(http_json(URL))), POLL_S)
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.local, self.shown = None, False                 # the public address is hidden again at every start
            self.live = self.polling = False
            self.hint_until = mono() + 8
        def start(self):
            self.live = True
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                self.tick()
                self.quit.wait(LOCAL_S)
        def tick(self):
            try:
                d = self.reader()
            except Exception:
                d = dict(name="", ip="", gateway="", adapter="", kind="")
            with self.lock:
                self.local = d
        def on_key(self, key):
            if key == "F11":
                self.shown = not self.shown
                if self.shown and self.live and not self.polling:
                    self.polling = True                          # the first request goes out only now
                    self.poller.start()
            self.hint_until = self.mono() + 5
        def view(self, public, err):
            """The snapshot for the given state of the public-address poller (previews and checks call it directly)."""
            with self.lock:
                d = self.local
            d = d or dict(name="", ip="", gateway="", adapter="", kind="")
            tap = "TAP " + ins_label("F11", INS_KEYS)                # the key as it is pressed here
            pub = tap if not self.shown else public if public else "NO ANSWER" if err else "ASKING"
            return dict(wait=self.local is None, name=clean(d["name"]), ip=d["ip"], gateway=d["gateway"],
                        adapter=clean(d["adapter"]), kind=d["kind"], public=pub, shown=self.shown,
                        hint=self.mono() < self.hint_until)
        def snapshot(self):
            public, _, err, _ = self.poller.get()
            return self.view(public, err)

    ACCENT = SYS_BLUE

    def short(text, room, size, weight):
        while text and smooth_width(text, size, weight) > room:
            text = text[:-1].rstrip()
        return text

    def render(s):
        cv = Canvas()
        header(cv, "NETWORK", ACCENT, s["kind"] if s["ip"] else "" if s["wait"] else "OFFLINE")
        rows = (("PC", s["name"], LABEL), ("IP", s["ip"], LABEL), ("ROUTER", s["gateway"], LABEL),
                ("PUBLIC", s["public"], LABEL if "." in s["public"] or ":" in s["public"] else GRAY1))
        for i, (name, value, col) in enumerate(rows):
            y = 15 + i * 15
            draw_smooth(cv, name, L, y + 1, 7, ACCENT if i == 3 else LABEL2, 0.16)
            room = R - L - smooth_width(name, 7, 0.16) - 6
            value = value or "--"
            size = fit_size(value, room, (9, 8, 7), 0.15)
            rsmooth(cv, short(value, room, size, 0.15), R, y + (9 - size) // 2, size, col if value != "--" else GRAY2, 0.15)
        if s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + (" HIDE PUBLIC IP" if s["shown"] else " SHOW PUBLIC IP"))
        elif s["adapter"]:
            footer(cv, short(s["adapter"], R - L, 7, 0.15))
        return cv

    HOME = dict(name="DESKTOP-7K2M9QF", ip="192.168.1.23", gateway="192.168.1.1",
                adapter="Intel(R) Wi-Fi 6 AX200 160MHz", kind="WI-FI")

    def _demo(local, shown=False):
        a = App(persist=False, reader=lambda: local, mono=lambda: 100.0)
        a.tick()
        a.shown = shown
        a.hint_until = 0
        return a

    def previews():
        wired = dict(name="studio-pc", ip="10.0.0.42", gateway="10.0.0.1", adapter="Realtek PCIe 2.5GbE Family Controller",
                     kind="ETHERNET")
        return [("1_hidden.png", _demo(HOME).view(None, "")), ("2_shown.png", _demo(wired, True).view("203.0.113.47", "")),
                ("3_offline.png", _demo(dict(name="DESKTOP-7K2M9QF", ip="", gateway="", adapter="", kind="")).view(None, ""))]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            check("64-bit layouts", (ctypes.sizeof(IP_ADDR_STRING), ctypes.sizeof(IP_ADAPTER_INFO),
                                     IP_ADAPTER_INFO.Description.offset,
                                     IP_ADAPTER_INFO.Type.offset, IP_ADAPTER_INFO.IpAddressList.offset,
                                     IP_ADAPTER_INFO.GatewayList.offset), (48, 704, 272, 420, 440, 488))
        else:
            check("32-bit layouts", (ctypes.sizeof(IP_ADDR_STRING), ctypes.sizeof(IP_ADAPTER_INFO)), (40, 640))
        # two adapters laid out in memory as GetAdaptersInfo does, the second with two addresses
        one, two, extra = IP_ADAPTER_INFO(), IP_ADAPTER_INFO(), IP_ADDR_STRING()
        one.Next, one.Description, one.Type = ctypes.addressof(two), b"Hyper-V Virtual Ethernet Adapter", 6
        one.IpAddressList.IpAddress, one.GatewayList.IpAddress = b"172.20.0.1", b"0.0.0.0"
        two.Description, two.Type = b"Intel(R) Wi-Fi 6 AX200 160MHz", 71
        two.IpAddressList.IpAddress, two.IpAddressList.Next = b"169.254.1.1", ctypes.addressof(extra)
        extra.IpAddress = b"192.168.1.23"
        two.GatewayList.IpAddress = b"192.168.1.1"
        check("address list", (_addresses(two.IpAddressList), _addresses(one.GatewayList)), (["169.254.1.1", "192.168.1.23"], []))
        ads = [dict(name="HYPER-V", kind="ETHERNET", ips=["172.20.0.1"], gateway=""),
               dict(name="VPN", kind="PPP", ips=["10.8.0.2"], gateway="10.8.0.1"),
               dict(name="WIFI", kind="WI-FI", ips=["169.254.1.1", "192.168.1.23"], gateway="192.168.1.1")]
        check("adapter by address", pick_adapter(ads, "192.168.1.23")["name"], "WIFI")
        check("adapter by gateway when the address is unknown", pick_adapter(ads, "")["name"], "VPN")
        check("no adapter", (pick_adapter([], "1.2.3.4"), pick_adapter(ads[:1], "")), (None, None))
        route = ("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
                 "eth0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n"
                 "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n")
        check("/proc/net/route", parse_route(route), [dict(name="eth0", kind="", ips=[], gateway="192.168.1.1")])
        check("no default route", parse_route(route.split("\n")[0] + "\n"), [])
        check("public answer", (parse_public({"ip": "203.0.113.47"}), parse_public({"ip": "2001:db8::8a2e:370:7334"})),
              ("203.0.113.47", "2001:DB8::8A2E:370:7334"))
        for bad in ({}, {"ip": 5}, {"ip": "<html>"}, {"ip": ""}, [], {"ip": "1" * 60}):
            try:
                parse_public(bad)
                check("bad answer refused", bad, "ValueError")
            except ValueError:
                pass
        check("clean", [clean(v) for v in ("Intel(R) Wi-Fi 6 AX200 160MHz", "Realtek® USB GbE [#2]", None)],
              ["INTEL WI-FI 6 AX200 160MHZ", "REALTEK USB GBE #2", ""])
        tap = "TAP " + ins_label("F11", INS_KEYS)
        asked = []
        a = App(persist=False, reader=lambda: HOME, mono=lambda: 0.0, fetch=lambda: asked.append(1) or "203.0.113.47")
        s = a.snapshot()
        check("before the first reading", (s["wait"], s["public"], s["ip"]), (True, tap, ""))
        render(s)
        a.tick()
        s = a.snapshot()
        check("local values", (s["name"], s["ip"], s["gateway"], s["adapter"], s["kind"], s["public"], s["shown"]),
              ("DESKTOP-7K2M9QF", "192.168.1.23", "192.168.1.1", "INTEL WI-FI 6 AX200 160MHZ", "WI-FI", tap, False))
        check("hidden even when the address is known", a.view("203.0.113.47", "")["public"], tap)
        render(s)
        a.on_key("F11")
        check("F11 shows", [a.view(p, e)["public"] for p, e in ((None, ""), (None, "URLError"), ("203.0.113.47", ""),
                                                               ("203.0.113.47", "URLError"))],
              ["ASKING", "NO ANSWER", "203.0.113.47", "203.0.113.47"])
        check("nothing is asked outside live mode", (asked, a.polling), ([], False))
        for p, e in ((None, ""), (None, "URLError"), ("203.0.113.47", ""), ("2001:DB8:85A3:8D3:1319:8A2E:370:7348", "")):
            render(a.view(p, e))
        a.on_key("F11")
        check("F11 hides again", a.snapshot()["public"], tap)
        def boom():
            raise OSError("no")
        b = App(persist=False, reader=boom, mono=lambda: 0.0)
        b.tick()
        check("a reader that raises", (b.snapshot()["wait"], b.snapshot()["ip"]), (False, ""))
        render(b.snapshot())
        render(_demo(dict(HOME, name="A-VERY-LONG-COMPUTER-NAME-INDEED-01")).snapshot())
        live = read_local()                                      # the real values of this machine, whatever they are
        check("live reading", sorted(live) == ["adapter", "gateway", "ip", "kind", "name"]
              and all(isinstance(v, str) for v in live.values()), True)
        for _, sn in previews():
            render(sn)
        print("netinfo sim:", "ok" if ok else "FAILED")
        return ok
    return locals()

def _page_online():
    APP = "online"
    load_settings, save_settings = page_store(APP)       # each page keeps its own settings file
    KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
    REPEAT = ()
    TARGETS = (("1.1.1.1", 443), ("8.8.8.8", 443))
    EVERY_S, TIMEOUT_S, FAILS, ALERT_S = 10.0, 2.0, 2, 60
    WINDOW, COLS = 180, 57                                       # 30 minutes of checks, drawn as 57 columns
    MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

    def reachable(targets=TARGETS, timeout=TIMEOUT_S, connect=socket.create_connection):
        """True when one of the targets accepts (or refuses) a TCP connection: either way the internet answered."""
        for target in targets:
            try:
                connect(target, timeout=timeout).close()
                return True
            except ConnectionRefusedError:
                return True
            except OSError:
                pass
        return False

    def strip(samples, cols=COLS, window=WINDOW):
        """The checks of the last half hour as one letter per column, oldest first: u = up, d = a failure in it,
    - = no check yet."""
        pad = [None] * (window - len(samples)) + list(samples)[-window:]
        out = ""
        for i in range(cols):
            part = pad[i * window // cols:(i + 1) * window // cols]
            out += "d" if False in part else "u" if True in part else "-"
        return out

    def fmt_for(secs):
        """How long a state has lasted: <1M, 12M, 3H 12M, 2D 05H."""
        m = max(0, int(secs)) // 60
        if m < 1:
            return "<1M"
        if m < 60:
            return "%dM" % m
        return "%dH %02dM" % (m // 60, m % 60) if m < 1440 else "%dD %02dH" % (m // 1440, m % 1440 // 60)

    def fmt_down(secs):
        """Downtime, to ten seconds: 20S, 4M 10S, 1H 05M."""
        s = max(0, int(secs)) // 10 * 10
        if s < 60:
            return "%dS" % s
        return "%dM %02dS" % (s // 60, s % 60) if s < 3600 else "%dH %02dM" % (s // 3600, s % 3600 // 60)

    def day_of(t, local):
        lt = local(t)
        return "%04d-%02d-%02d" % (lt.tm_year, lt.tm_mon, lt.tm_mday)

    class App:
        def __init__(self, persist=True, probe=reachable, now=time.time, mono=time.monotonic, local=time.localtime):
            self.persist, self.probe, self.now, self.mono, self.local = persist, probe, now, mono, local
            d = {"day": "", "count": 0, "down": 0, "last": 0}    # today's outages, their seconds, when the last one began
            self.s = load_settings(d) if persist else d
            self.s["count"], self.s["down"] = max(0, self.s["count"]), max(0, self.s["down"])
            self.lock, self.quit = threading.Lock(), threading.Event()
            self.state, self.since = None, mono()                # None = not known yet, True = online, False = offline
            self.fails, self.fail_wall, self.fail_mono = 0, 0.0, 0.0
            self.down_from = 0.0                                 # clock time from which the running outage is counted
            self.samples = collections.deque(maxlen=WINDOW)
            self.alert_until = 0.0
        def start(self):
            threading.Thread(target=self._run, daemon=True).start()
        def stop(self):
            self.quit.set()
        def _run(self):
            while not self.quit.is_set():
                try:
                    ok = bool(self.probe())
                except Exception:
                    ok = False
                self.feed(ok)
                self.quit.wait(EVERY_S)
        def _save(self):
            if self.persist:
                save_settings(self.s)
        def _roll(self, wall):
            """A new day starts its count afresh; an outage running over midnight counts for the new day from midnight."""
            day = day_of(wall, self.local)
            if day != self.s["day"]:
                self.s["day"], self.s["count"], self.s["down"] = day, 1 if self.state is False else 0, 0
                self.down_from = wall
                self._save()
        def feed(self, ok):
            """Take the result of one check."""
            wall, mono = self.now(), self.mono()
            with self.lock:
                self._roll(wall)
                self.samples.append(bool(ok))
                if ok:
                    self.fails = 0
                    if self.state is False:                      # back
                        self.s["down"] += int(max(0, wall - self.down_from))
                        self.state, self.since, self.alert_until = True, mono, mono + ALERT_S
                        self._save()
                    elif self.state is None:
                        self.state = True
                    return
                self.fails += 1
                if self.fails == 1:
                    self.fail_wall, self.fail_mono = wall, mono  # an outage is counted from its first failed check
                if self.fails >= FAILS and self.state is not False:
                    if self.state is True:                       # no notice for being offline when the page starts
                        self.alert_until = mono + ALERT_S
                    self.state, self.since, self.down_from = False, self.fail_mono, self.fail_wall
                    self.s["count"] += 1
                    self.s["last"] = int(self.fail_wall)
                    self._save()
        def on_key(self, key):
            with self.lock:
                self.alert_until = 0.0                           # any key answers the notice
        def snapshot(self):
            wall, mono = self.now(), self.mono()
            with self.lock:
                state, since, alert = self.state, self.since, mono < self.alert_until
                down = self.s["down"] + (int(max(0, wall - self.down_from)) if state is False else 0)
                count, last, row = self.s["count"], self.s["last"], strip(self.samples)
            if not last:
                when = ""
            else:
                lt = self.local(last)
                when = "%02d:%02d" % (lt.tm_hour, lt.tm_min)
                if day_of(last, self.local) != day_of(wall, self.local):
                    when = "%d %s %s" % (lt.tm_mday, MONTHS[lt.tm_mon - 1], when)
            return dict(state="wait" if state is None else "on" if state else "off", span=fmt_for(mono - since), count=count,
                        down=fmt_down(down) if count else "", last=when, strip=row, alert=alert and state is not None)

    def attention(s):
        """Inside the carousel: come to the front for a minute when the internet drops and when it is back."""
        return bool(s.get("alert"))

    STRIP_Y, STRIP_H = 64, 8

    def draw_strip(cv, row):
        x0 = CX - len(row)                                       # two pixels a column
        for i, ch in enumerate(row):
            col = SYS_RED if ch == "d" else (24, 104, 44) if ch == "u" else GRAY6
            cv.rect(x0 + i * 2, STRIP_Y + (2 if ch == "-" else 0), 2, STRIP_H - (4 if ch == "-" else 0), col)

    def render(s):
        cv = Canvas()
        on, wait = s["state"] == "on", s["state"] == "wait"
        col = GRAY1 if wait else SYS_GREEN if on else SYS_RED
        word = "CHECKING" if wait else "ONLINE" if on else "OFFLINE"
        if s["alert"]:                                           # the notice: the whole safe area in the state's colour
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
            csmooth(cv, "INTERNET", 10, 9, BLACK, 0.19)
            csmooth(cv, "IS BACK" if on else "IS DOWN", 28, 20, BLACK, 0.19)
            csmooth(cv, "ONLINE AGAIN" if on else "SINCE " + s["last"], 57, 8, BLACK, 0.18)
            csmooth(cv, ins_label("F9") + ": OK", 73, 7, BLACK, 0.17)      # F10 and F11 do it too
            return cv
        header(cv, "INTERNET", col if not wait else SYS_GREEN, "")
        size = fit_size(word, R - L - 16, (20, 18, 16), 0.18)
        w = smooth_width(word, size, 0.18)
        x = CX - (w + 14) / 2.0
        cv.dot(x + 5, 15 + 11, 5, col)
        if not wait and not on:
            cv.dot(x + 5, 15 + 11, 2.2, BLACK)
        draw_smooth(cv, word, x + 14, 16 + (20 - size) // 2, size, col, 0.18)
        if wait:
            csmooth(cv, "FIRST CHECK RUNNING", 44, 7, LABEL2, 0.15)
        else:
            csmooth(cv, "FOR " + s["span"], 41, 8, LABEL, 0.16)
            today = "NO OUTAGE TODAY" if not s["count"] else "%d %s  DOWN %s" % (
                s["count"], "OUTAGE" if s["count"] == 1 else "OUTAGES", s["down"])
            if smooth_width(today, 7, 0.15) > R - L:             # many outages and a long time: drop the word
                today = today.replace("DOWN ", "")
            csmooth(cv, today, 53, 7, SYS_RED if not on else LABEL2, 0.15)
        draw_strip(cv, s["strip"])
        if s["last"]:
            draw_smooth(cv, "LAST " + s["last"], L, 77, 7, GRAY1, 0.15)
            rsmooth(cv, "30 MIN", R, 77, 7, GRAY1, 0.15)
        else:
            footer(cv, "LAST 30 MINUTES")
        return cv

    BASE = 1_796_212_800.0                                       # a fixed noon (UTC) for previews and checks

    def _demo(results, step=10.0, start=BASE):
        """An app fed the given check results, one every `step` seconds; .clock moves both of its clocks."""
        clock = [0.0]
        a = App(persist=False, probe=lambda: True, now=lambda: start + clock[0], mono=lambda: clock[0], local=time.gmtime)
        a.clock = clock
        for i, r in enumerate(results):
            if i:
                clock[0] += step
            a.feed(r)
        return a

    def previews():
        calm = _demo([True] * 180)
        calm.since = calm.clock[0] - (3 * 3600 + 12 * 60)        # as if it had been watching all morning
        day = [True] * 40 + [False] * 14 + [True] * 70 + [False] * 5 + [True] * 51
        two = _demo(day)
        two.alert_until = 0.0
        off = _demo([True] * 150 + [False] * 21)
        off.alert_until = 0.0
        return [("1_online.png", calm.snapshot()), ("2_outages.png", two.snapshot()), ("3_offline.png", off.snapshot())]

    def sim():
        ok = True
        def check(name, got, want):
            nonlocal ok
            if got != want:
                ok = False; print("FAIL", name, "got", got, "want", want)
        class Sock:
            def close(self): pass
        def conn(answers):
            calls = []
            def connect(target, timeout=0):
                calls.append((target[0], timeout))
                r = answers[target[0]]
                if r is not True:
                    raise r
                return Sock()
            return connect, calls
        c, calls = conn({"1.1.1.1": True})
        check("first target answers", (reachable(connect=c), calls), (True, [("1.1.1.1", 2.0)]))
        c, calls = conn({"1.1.1.1": socket.timeout(), "8.8.8.8": True})
        check("second target answers", (reachable(connect=c), [x[0] for x in calls]), (True, ["1.1.1.1", "8.8.8.8"]))
        c, calls = conn({"1.1.1.1": OSError("unreachable"), "8.8.8.8": socket.timeout()})
        check("nothing answers", (reachable(connect=c), len(calls)), (False, 2))
        c, calls = conn({"1.1.1.1": ConnectionRefusedError()})
        check("refused is an answer", reachable(connect=c), True)
        check("strip", (strip([], 4, 8), strip([True, False, True], 4, 8), strip([False] + [True] * 8, 4, 8),
                        strip([True] * 180).count("u"), len(strip([True] * 500))), ("----", "--ud", "uuuu", 57, 57))
        check("for", [fmt_for(v) for v in (0, 59, 60, 3599, 3 * 3600 + 12 * 60, 2 * 86400 + 5 * 3600)],
              ["<1M", "<1M", "1M", "59M", "3H 12M", "2D 05H"])
        check("down", [fmt_down(v) for v in (0, 29, 250, 3599, 3900)], ["0S", "20S", "4M 10S", "59M 50S", "1H 05M"])
        a = _demo([])
        s = a.snapshot()
        check("before the first check", (s["state"], s["alert"], s["count"], s["last"]), ("wait", False, 0, ""))
        render(s)
        a = _demo([True, True, False])
        s = a.snapshot()
        check("one failure is not an outage", (s["state"], s["count"], attention(s)), ("on", 0, False))
        a.clock[0] += 10; a.feed(True); a.clock[0] += 10; a.feed(False)
        check("failures must be in a row", a.snapshot()["state"], "on")
        a.clock[0] += 10; a.feed(False)                          # the outage began at the first of the two: 10 s ago
        s = a.snapshot()
        check("two failures: offline, with a notice", (s["state"], s["count"], attention(s), s["span"], s["down"], s["last"]),
              ("off", 1, True, "<1M", "10S", "12:00"))
        render(s)
        a.clock[0] += ALERT_S
        check("the notice ends after a minute", attention(a.snapshot()), False)
        for _ in range(20):
            a.clock[0] += 10; a.feed(False)
        s = a.snapshot()
        check("still one outage", (s["count"], s["down"], s["span"]), (1, "4M 30S", "4M"))
        render(s)
        a.clock[0] += 10; a.feed(True)
        s = a.snapshot()
        check("back: online, with a notice", (s["state"], attention(s), s["down"], s["count"], s["span"]),
              ("on", True, "4M 40S", 1, "<1M"))
        render(s)
        a.on_key("F9")
        check("a key cancels", attention(a.snapshot()), False)
        a.clock[0] += 10; a.feed(False); a.clock[0] += 10; a.feed(False)
        a.on_key("F11")
        a.clock[0] += 10; a.feed(True)
        s = a.snapshot()
        check("second outage adds up", (s["count"], s["down"]), (2, "5M 00S"))
        b = _demo([False, False, False])
        s = b.snapshot()
        check("offline from the start: counted, but no notice", (s["state"], s["count"], attention(s)), ("off", 1, False))
        b.clock[0] += 10; b.feed(True)
        check("and a notice when it comes", attention(b.snapshot()), True)
        # an outage that runs over midnight: yesterday's numbers go, today starts with it
        m = _demo([True, False, False], start=BASE + 12 * 3600 - 25)     # 23:59:35, failing from 23:59:45
        m.clock[0] += 30; m.feed(False)                          # 00:00:25
        s = m.snapshot()
        check("over midnight", (m.s["day"], s["count"], s["down"]), (day_of(BASE + 86400, time.gmtime), 1, "0S"))
        check("yesterday's outage is dated", s["last"][-5:] == "23:59" and len(s["last"]) > 5, True)
        m.clock[0] += 60; m.feed(True)
        check("only the part after midnight counts for today", m.snapshot()["down"], "1M 00S")
        def boom():
            raise RuntimeError("probe broke")
        e = App(persist=False, probe=boom)
        render(e.snapshot())
        for _, sn in previews():
            render(sn)
            check("previews carry no notice", attention(sn), False)
        print("online sim:", "ok" if ok else "FAILED")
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

PAGE_META = [
    {'id': 'sysmon',
     'name': {'zh': '電腦狀態', 'en': 'PC Monitor'},
     'group': 'system',
     'default': True,
     'alert': {'zh': 'CPU 持續滿載十秒', 'en': 'CPU at 90 % or more for ten seconds', 'on': False}},
    {'id': 'netspeed', 'name': {'zh': '網路速度', 'en': 'Network Speed'}, 'group': 'system', 'default': True},
    {'id': 'ping', 'name': {'zh': 'Ping 延遲', 'en': 'Ping'}, 'group': 'system', 'default': True},
    {'id': 'diskspace', 'name': {'zh': '磁碟空間', 'en': 'Disk Space'}, 'group': 'system', 'default': True},
    {'id': 'topprocess', 'name': {'zh': '最耗資源的程式', 'en': 'Top Processes'}, 'group': 'system', 'default': True},
    {'id': 'battery',
     'name': {'zh': '電池', 'en': 'Battery'},
     'group': 'system',
     'default': True,
     'alert': {'zh': '使用電池時電量降到 20% 與 10%', 'en': 'The charge falls to 20% and to 10% while on battery', 'on': True}},
    {'id': 'uptime', 'name': {'zh': '開機時間', 'en': 'Uptime'}, 'group': 'system', 'default': True},
    {'id': 'netinfo', 'name': {'zh': '網路資訊', 'en': 'Network Info'}, 'group': 'system', 'default': True},
    {'id': 'online',
     'name': {'zh': '網路連線監測', 'en': 'Internet Monitor'},
     'group': 'system',
     'default': True,
     'alert': {'zh': '網路斷線與恢復連線時', 'en': 'The internet drops or comes back', 'on': True}},
    {'id': 'sitemonitor',
     'name': {'zh': '網站監測', 'en': 'Site Monitor'},
     'group': 'dev',
     'default': True,
     'alert': {'zh': '原本正常的網站連續兩次檢查失敗', 'en': 'A site that was up fails two checks in a row', 'on': True}},
]
PAGE_FUNCS = {
    "sysmon": _page_sysmon,
    "netspeed": _page_netspeed,
    "ping": _page_ping,
    "diskspace": _page_diskspace,
    "topprocess": _page_topprocess,
    "battery": _page_battery,
    "uptime": _page_uptime,
    "netinfo": _page_netinfo,
    "online": _page_online,
    "sitemonitor": _page_sitemonitor,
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
