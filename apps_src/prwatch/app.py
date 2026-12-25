"""ROG AZOTH II Pull Requests to Review (待審 PR).

The pull requests waiting for your review, as order tickets on a kitchen rail: one ticket each, coloured by how
long ago it was opened, with the newest titles written on the chalkboard below, and how many of your own are open.
Keys (only these are swallowed, normal typing is untouched):
  INS next ticket   INS+LEFT previous   INS+ENTER check now   INS+ESC quit   (spares: F13, F14, F15)
Data: the GitHub search API (api.github.com/search/issues) with a token of your own, entered on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.error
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
APP = "prwatch"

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

# ---------------------------------------------------------------- visual styles (parts/viz.py, "# uses: viz")
# Distinct looks for the 160x86 screen: LCD, split flaps, neon, terminal, ink wash, blueprint, dials, charts, isometric
# blocks, skies, particles, comics, tickets, sprites. Pure functions of their arguments: anything that moves takes a time
# `t` in seconds (t = i * 0.5 gives the frames of a demo), so previews and demos come out the same every run.
# Backgrounds, particles and polygons stay inside the safe area X0..X1; call viz_clip(cv) after anything you push
# to an edge yourself. Render times in the docstrings: one typical call on the Linux build machine
# (`viz_gallery.py --times`; up to twice that when it is busy, and the first call of a text look builds its glyphs).
# Every name starts with viz_ / VIZ_ / _viz_ so that a body's own names never collide with these.

VIZ_W = X1 - X0 + 1                                           # width of the safe area

# ---- colour, noise and shape helpers
def viz_rand(i, seed=0):
    """A repeatable number in [0, 1) for (i, seed): the same on every run and every PC. Render: <0.1 ms."""
    h = (int(i) * 374761393 + int(seed) * 668265263 + 1013904223) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFF) / 16777216.0

def viz_noise(x, seed=0):
    """Smooth repeatable noise in [0, 1): viz_rand at whole numbers, eased in between. Render: <0.1 ms."""
    i = int(math.floor(x))
    f = x - i
    f = f * f * (3 - 2 * f)
    return viz_rand(i, seed) * (1 - f) + viz_rand(i + 1, seed) * f

def viz_mix(a, b, f):
    """The colour between a (f=0) and b (f=1). Render: <0.1 ms."""
    f = max(0.0, min(1.0, f))
    return (int(a[0] + (b[0] - a[0]) * f), int(a[1] + (b[1] - a[1]) * f), int(a[2] + (b[2] - a[2]) * f))

def viz_ramp(colors, f):
    """A colour at position f (0..1) along a list of colours. Render: <0.1 ms."""
    n = len(colors) - 1
    p = max(0.0, min(1.0, f)) * n
    i = min(int(p), n - 1) if n else 0
    return viz_mix(colors[i], colors[min(i + 1, n)], p - i)

def viz_clip(cv):
    """Blank the two strips beside the safe area (they are not part of the screen). Render: <0.1 ms."""
    cv.rect(0, 0, X0, H, BLACK)
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)

def viz_vgrad(cv, colors, y=0, h=H, x=X0, w=VIZ_W):
    """Vertical gradient through a list of colours, top to bottom. Render: <0.1 ms."""
    for i in range(h):
        cv.rect(x, y + i, w, 1, viz_ramp(colors, i / max(1.0, h - 1.0)))

_viz_tables = {}
def viz_shade(cv, k, rows=range(H), x0=X0, x1=X1):
    """Multiply the brightness of whole pixel rows by k (0.6 = darker, 1.3 = lighter): scanlines, dimming. Render: <0.1 ms."""
    k = round(max(0.0, min(16.0, k)), 2)                      # steps of 0.01: an animated k cannot fill the cache for ever
    x0, x1 = max(0, x0), min(W - 1, x1)                       # or the slice would reach into the neighbouring lines
    if x1 < x0:
        return
    table = _viz_tables.get(k)
    if table is None:
        table = _viz_tables[k] = bytes(min(255, int(v * k)) for v in range(256))
    for y in rows:
        if 0 <= y < H:
            i, j = (y * W + x0) * 3, (y * W + x1 + 1) * 3
            cv.px[i:j] = cv.px[i:j].translate(table)

def viz_poly(cv, pts, color, a=1.0):
    """Filled polygon through (x, y) points (even-odd rule), smooth left and right edges, clipped to the safe
    area. Render: <0.1 ms."""
    if not pts:
        return
    ys, n = [p[1] for p in pts], len(pts)
    for yy in range(max(0, int(math.floor(min(ys)))), min(H, int(math.ceil(max(ys))))):
        cy, xs = yy + 0.5, []
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
            if ay <= cy < by or by <= cy < ay:
                xs.append(ax + (cy - ay) * (bx - ax) / float(by - ay))
        xs.sort()
        for xa, xb in zip(xs[::2], xs[1::2]):
            xa, xb = max(xa, float(X0)), min(xb, float(X1 + 1))
            if xb <= xa:
                continue
            ia, ib = int(math.ceil(xa)), int(math.floor(xb))
            if ia > ib:                                       # thinner than one pixel
                cv.blend(ib, yy, color, a * (xb - xa))
                continue
            if a >= 1:
                cv.rect(ia, yy, ib - ia, 1, color)
            else:
                for xx in range(ia, ib):
                    cv.blend(xx, yy, color, a)
            if ia > xa:
                cv.blend(ia - 1, yy, color, a * (ia - xa))
            if xb > ib:
                cv.blend(ib, yy, color, a * (xb - ib))

def _viz_px(cv, x, y, c, a=1.0):
    if X0 <= x <= X1:
        cv.blend(x, y, c, a)

def _viz_trim(s, max_w, size, weight):
    """s cut short until it is at most max_w pixels wide in the smooth typeface."""
    while s and smooth_width(s, size, weight) > max_w:
        s = s[:-1]
    return s

def viz_dash(cv, x0, y0, x1, y1, color, on=3, off=2):
    """Dashed straight line. Render: <0.1 ms."""
    n = max(abs(x1 - x0), abs(y1 - y0), 1)
    for i in range(n + 1):
        if i % (on + off) < on:
            _viz_px(cv, x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n, color)

# ---- seven-segment LCD / LED / VFD
VIZ_LCD = {"lcd": ((158, 174, 136), (22, 30, 18), (143, 159, 123)), "led": ((22, 4, 4), (255, 52, 36), (56, 11, 9)),
           "vfd": ((4, 20, 22), (110, 255, 226), (13, 52, 50)), "amber": ((24, 15, 2), (255, 178, 10), (58, 37, 5)),
           "ice": ((150, 196, 222), (10, 26, 48), (134, 180, 208))}       # theme -> (panel, lit, unlit)
_VIZ_SEG = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
            "8": "abcdefg", "9": "abfgcd", "-": "g", " ": "", "A": "abcefg", "B": "cdefg", "C": "adef", "D": "bcdeg",
            "E": "adefg", "F": "aefg", "H": "bcefg", "L": "def", "N": "ceg", "O": "cdeg", "P": "abefg", "U": "bcdef"}

def _viz_lcd_metrics(h):
    return int(h * 0.56 + 0.5), max(2.0, h / 7.5), max(2, int(h / 10.0 + 0.5))   # digit width, stroke, gap

def viz_lcd_width(s, h=24):
    """Width in pixels of viz_lcd text. Render: <0.1 ms."""
    s = str(s)
    w, t, gap = _viz_lcd_metrics(h)
    return sum((int(t + 0.5) if ch in ":." else w) + gap for ch in s) - gap if s else 0

def viz_lcd(cv, s, x, y, h=24, theme="lcd", ghost=True, slant=0.08, blink=False):
    """Seven-segment readout (digits, ':' '.' '-' and A b C d E F H L n o P U) h pixels tall, unlit segments faintly
    visible like a real panel. x=None centres it (five characters fit up to h=38). theme is a key of VIZ_LCD;
    blink=True hides the colons. Returns the width. Draw the panel first with viz_lcd_panel. Render: 0.8 ms."""
    panel, lit, dim = VIZ_LCD[theme]
    w, t, gap = _viz_lcd_metrics(h)
    s = str(s)
    x = CX - viz_lcd_width(s, h) // 2 if x is None else x
    x0, half = x, t / 2.0
    def lean(px, py):
        return (px + (y + h / 2.0 - py) * slant, py)
    def horiz(cy, on):
        a, b = x + 0.6, x + w - 0.6
        viz_poly(cv, [lean(*p) for p in ((a, cy), (a + half, cy - half), (b - half, cy - half), (b, cy),
                                         (b - half, cy + half), (a + half, cy + half))], lit if on else dim)
    def vert(cx, a, b, on):
        a, b = a + 0.6, b - 0.6
        viz_poly(cv, [lean(*p) for p in ((cx, a), (cx + half, a + half), (cx + half, b - half), (cx, b),
                                         (cx - half, b - half), (cx - half, a + half))], lit if on else dim)
    for ch in s:
        if ch in ":.":
            r = int(t + 0.5)
            for py in ((h * 0.28, h * 0.66) if ch == ":" else (h - r,)):
                col = dim if (blink and ch == ":") else lit
                viz_poly(cv, [lean(*p) for p in ((x, y + py), (x + r, y + py), (x + r, y + py + r), (x, y + py + r))], col)
            x += r + gap
            continue
        on = _VIZ_SEG.get(ch.upper(), "")
        mid, top, bot, lx, rx = y + h / 2.0, y + half, y + h - half, x + half, x + w - half
        for name, cy in (("a", top), ("g", mid), ("d", bot)):
            if ghost or name in on:
                horiz(cy, name in on)
        for name, cx, a, b in (("f", lx, top, mid), ("b", rx, top, mid), ("e", lx, mid, bot), ("c", rx, mid, bot)):
            if ghost or name in on:
                vert(cx, a, b, name in on)
        x += w + gap
    return max(0, x - x0 - gap)

def viz_lcd_panel(cv, theme="lcd", x=X0 + 2, y=2, w=VIZ_W - 4, h=H - 4):
    """The glass an LCD sits in: bezel, panel colour, a soft reflection. Returns the lit colour. Render: 0.3 ms."""
    panel, lit, dim = VIZ_LCD[theme]
    cv.rrect(x, y, w, h, 7, GRAY5)
    cv.rrect(x + 2, y + 2, w - 4, h - 4, 5, panel)
    viz_shade(cv, 1.07, range(y + 3, y + h // 3), x + 4, x + w - 5)
    return lit

# ---- split-flap board and flip clock
def viz_flaps(cv, text, y, x=None, cw=None, ch=18, fg=LABEL, bg=(46, 46, 52), progress=1.0, seed=0):
    """One row of an airport split-flap board (up to 11 characters). progress < 1 is the board still turning: tiles
    settle from the left, the others show passing letters with a flap half way. Returns the tile width. Render: 0.4 ms."""
    text = str(text).upper()[:11]
    n = max(1, len(text))
    cw = cw or max(9, min(13, (VIZ_W + 1) // n - 1))
    x = CX - (n * (cw + 1) - 1) // 2 if x is None else x
    size = min(ch - 7, int(cw * 0.93))
    low = viz_mix(bg, BLACK, 0.28)
    for i, c in enumerate(text):
        tx = x + i * (cw + 1)
        turning = progress < (i + 1.0) / n
        if turning:
            c = "ABCDEFGHKNPRSTVXYZ0123456789"[int(viz_rand(i * 97 + int(progress * 60), seed) * 28)]
        cv.rrect(tx, y, cw, ch, 2, bg)
        cv.rect(tx, y + ch // 2, cw, ch - ch // 2 - 1, low)
        gw = smooth_width(c, size, 0.17)
        draw_smooth(cv, c, tx + (cw - gw) // 2, y + (ch - size) // 2, size, fg, 0.17)
        viz_shade(cv, 0.86, range(y + ch // 2, y + ch), tx, tx + cw - 1)
        for xx in range(tx, tx + cw):                         # the hinge: faint across the letter, black at the sides
            cv.blend(xx, y + ch // 2, BLACK, 1.0 if xx in (tx, tx + cw - 1) else 0.45)
        if turning:                                           # a leaf on its way down
            k = 2 + int(viz_rand(i + int(progress * 40), seed + 5) * (ch // 2 - 3))
            cv.rect(tx, y + ch // 2 - k, cw, k, viz_mix(bg, LABEL, 0.10))
            cv.rect(tx, y + ch // 2 - k, cw, 1, viz_mix(bg, LABEL, 0.4))
    return cw

def _viz_card(cv, x, y, w, h, text, fg, bg):
    cv.rrect(x, y, w, h, 6, bg)
    viz_shade(cv, 0.72, range(y + h // 2, y + h), x, x + w - 1)
    size = fit_size(text, w - 8, (36, 32, 28, 24, 20, 16), 0.17)
    draw_smooth(cv, text, x + (w - smooth_width(text, size, 0.17)) // 2, y + (h - size) // 2, size, fg, 0.17)
    viz_shade(cv, 0.86, range(y + h // 2, y + h), x, x + w - 1)

def viz_flip_card(cv, x, y, w, h, text, old=None, flip=1.0, fg=(238, 238, 232), bg=(48, 48, 54)):
    """One card of a flip clock. With old and 0 <= flip < 1 the leaf is falling from `old` to `text`: its top half
    folds down to the hinge, then the new bottom half opens. Render: 0.7 ms."""
    mid = y + h // 2
    if old is None or flip >= 1 or old == text:
        _viz_card(cv, x, y, w, h, text, fg, bg)
    else:
        new_cv, old_cv = Canvas(), Canvas()
        _viz_card(new_cv, x, y, w, h, text, fg, bg)
        _viz_card(old_cv, x, y, w, h, old, fg, bg)
        xa, xb = max(x, 0), min(x + w, W)                     # a card partly off the canvas is cut at its edge
        def copy(src, src_y, dst_y, k=1.0):
            if xa < xb and 0 <= src_y < H and 0 <= dst_y < H:
                i, j, n = (src_y * W + xa) * 3, (dst_y * W + xa) * 3, (xb - xa) * 3
                cv.px[j:j + n] = src.px[i:i + n]
                if k != 1.0:
                    viz_shade(cv, k, (dst_y,), xa, xb - 1)
        half = h // 2
        for yy in range(y, mid):
            copy(new_cv, yy, yy)
        for yy in range(mid, y + h):
            copy(old_cv, yy, yy)
        f = max(0.0, flip)
        if f < 0.5:                                           # old top half, squashed towards the hinge
            fh = int(half * (1 - 2 * f) + 0.5)
            for i in range(fh):
                copy(old_cv, y + i * half // fh, mid - fh + i, 1.0 - 0.5 * f)
            if fh:
                cv.rect(x + 2, mid - fh, w - 4, 1, viz_mix(bg, LABEL, 0.35))
        else:                                                 # new bottom half, opening below the hinge
            fh = int(half * (2 * f - 1) + 0.5)
            for i in range(fh):
                copy(new_cv, mid + i * (h - half) // fh, mid + i, 0.6 + 0.4 * f)
            if fh:
                cv.rect(x + 2, mid + fh - 1, w - 4, 1, viz_mix(bg, LABEL, 0.35))
    cv.rect(x, mid, w, 1, BLACK)
    for px in (x, x + w - 2):                                 # the axle pins
        cv.rect(px, mid - 3, 2, 7, BLACK)

def viz_flip_clock(cv, hh, mm, y=12, h=58, old=None, flip=1.0, fg=(238, 238, 232), bg=(48, 48, 54)):
    """Two big flip cards, hours and minutes (strings, or whole numbers shown with two digits). old=(hh, mm) with
    flip 0..1 animates the change. Render: 1.0 ms."""
    w = 55
    two = lambda v: "%02d" % v if isinstance(v, int) else v
    hh, mm, old = two(hh), two(mm), old and (two(old[0]), two(old[1]))
    for i, (text, x) in enumerate(((hh, X0 + 2), (mm, X1 - 1 - w))):
        viz_flip_card(cv, x, y, w, h, text, old[i] if old else None, flip, fg, bg)

# ---- neon tubes
def _viz_strokes(s, x, y, size, weight):
    """The centre lines of a string in the smooth typeface, as polylines."""
    out = []
    t = max(1.0, size * weight)
    k = size - t
    for ch in s:
        for pts in GLYPHS.get(ch, GLYPHS[" "])[1]:
            out.append([(x + t / 2.0 + px * k, y + t / 2.0 + py * k) for px, py in pts])
        x += _glyph(ch, size, weight)[0]
    return out

def viz_neon_path(cv, paths, color, width=1.8, glow=5.0, on=True):
    """Glowing tube along polylines (each a list of (x, y)); on=False is the tube switched off.
    Render: 3.8 ms."""
    near, hw = {}, width / 2.0
    glow = max(0.6, glow)                                     # glow=0: just the tube, with a soft edge
    reach = hw + (glow if on else 1.0)
    for pts in filter(None, paths):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]) if len(pts) > 1 else [(pts[0], pts[0])]:
            dx, dy = x1 - x0, y1 - y0
            n = dx * dx + dy * dy
            for yy in range(max(0, int(min(y0, y1) - reach)), min(H, int(max(y0, y1) + reach) + 1)):
                for xx in range(max(X0, int(min(x0, x1) - reach)), min(X1, int(max(x0, x1) + reach)) + 1):
                    px, py = xx + 0.5 - x0, yy + 0.5 - y0
                    u = 0.0 if n == 0 else max(0.0, min(1.0, (px * dx + py * dy) / n))
                    d = ((px - u * dx) ** 2 + (py - u * dy) ** 2) ** 0.5
                    if d < near.get((xx, yy), reach):
                        near[(xx, yy)] = d
    hot, off = viz_mix(color, LABEL, 0.7), viz_mix(BLACK, color, 0.26)
    for (xx, yy), d in near.items():
        core = _cov(hw - d)
        if not on:
            cv.blend(xx, yy, off, core)
            continue
        f = 1.0 - max(0.0, d - hw) / glow
        cv.blend(xx, yy, color, 0.8 * f * f * f if core < 1 else 1.0)
        if core > 0:
            cv.blend(xx, yy, hot, core * _cov(hw - d * 1.5 + 0.3))

def viz_neon_text(cv, s, y, size, color, x=None, glow=5.0, on=True, weight=0.11):
    """Text as a neon sign, centred unless x is given. Returns (x, width). Render: 5.7 ms."""
    s = str(s)
    wd = smooth_width(s, size, weight)
    x = CX - wd // 2 if x is None else x
    viz_neon_path(cv, _viz_strokes(s, x, y, size, weight), color, max(1.4, size * weight * 0.85), glow, on)
    return x, wd

def viz_neon_frame(cv, x, y, w, h, color, r=8, glow=4.0, on=True):
    """A neon rounded rectangle. Render: 4.7 ms."""
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        pts += _arc(cx, cy, r, r, a0, a0 + 90, 4)
    viz_neon_path(cv, [pts + pts[:1]], color, 1.6, glow, on)

# ---- CRT terminal
def viz_scanlines(cv, k=0.62, step=2):
    """Darken every step-th row, like an old tube. Render: <0.1 ms."""
    viz_shade(cv, k, range(1, H, step))

def viz_crt(cv, lines, t=0.0, color=(70, 255, 120), cursor=True, typed=None):
    """A terminal: up to 7 lines of 18 characters in phosphor colour with bloom, a blinking cursor, scanlines and a
    bright band rolling down with t. typed = number of characters shown so far (a typing effect). Render: 1.0 ms."""
    cv.rect(X0, 0, VIZ_W, H, viz_mix(BLACK, color, 0.09))
    halo = viz_mix(BLACK, color, 0.34)
    left, shown, last = X0 + 6, int(typed) if typed is not None else 10 ** 6, (X0 + 6, 6)
    for i, line in enumerate(lines[:7]):
        line = str(line)
        s = line.upper()[:18][:max(0, shown)]
        shown -= len(line)
        y = 6 + i * 11
        draw_text(cv, s, left + 1, y, 1, halo)
        draw_text(cv, s, left, y + 1, 1, halo)
        draw_text(cv, s, left, y, 1, color)
        last = (left + len(s) * 6, y)
        if shown <= 0:
            break
    if cursor and int(t * 2) % 2 == 0:
        cv.rect(min(last[0], X1 - 7), last[1], 5, 7, color)
    viz_scanlines(cv, 0.6)
    band = int(t * 26) % (H + 30) - 15
    viz_shade(cv, 1.35, range(band, band + 7))
    for y, dx in enumerate((7, 4, 3, 2, 1, 1, 1)):            # the rounded corners of the tube
        for yy in (y, H - 1 - y):
            cv.rect(X0, yy, dx, 1, BLACK)
            cv.rect(X1 + 1 - dx, yy, dx, 1, BLACK)

# ---- paper and ink
def viz_paper(cv, tone=(236, 228, 208), seed=1):
    """Grainy paper over the safe area, with a few fibres. Render: 1.4 ms."""
    bank = []
    for k in range(12):
        row = bytearray()
        for i in range(VIZ_W):
            d = int(viz_rand(i + k * 500, seed) * 13) - 7
            row += bytes(max(0, min(255, tone[c] + d)) for c in (2, 1, 0))
        bank.append(bytes(row))
    for y in range(H):
        row = bank[int(viz_rand(y, seed + 1) * 12)]
        cut = int(viz_rand(y, seed + 2) * VIZ_W) * 3
        i = (y * W + X0) * 3
        cv.px[i:i + VIZ_W * 3] = row[cut:] + row[:cut]
    for k in range(26):
        x, y = X0 + int(viz_rand(k, seed + 3) * (VIZ_W - 4)), int(viz_rand(k, seed + 4) * H)
        for i in range(2 + int(viz_rand(k, seed + 5) * 3)):
            cv.blend(x + i, y, (120, 100, 70), 0.22)

def viz_inkwash(cv, t=0.0, seed=3, sun=True, birds=True):
    """Ink-wash mountains in three layers of mist, a red sun and drifting birds. Draw viz_paper first.
    Render: 6.3 ms."""
    if sun:
        cv.dot(X1 - 24, 17, 8.5, (198, 62, 42), 0.92)
    for n, (base, amp, ink, strength, fade, speed) in enumerate((
            (48, 30, (96, 112, 124), 0.62, 20, 0.4), (62, 27, (62, 72, 80), 0.80, 18, 0.8),
            (83, 24, (24, 28, 34), 0.94, 24, 1.4))):
        for x in range(X0, X1 + 1):
            p = x + t * speed
            v = 0.72 * viz_noise(p / 19.0, seed + n * 7) + 0.28 * viz_noise(p / 6.0, seed + n * 7 + 1)
            top = base - amp * v * v * 1.25
            y0 = int(top)
            cv.blend(x, y0, ink, strength * (1 - (top - y0)))
            for yy in range(y0 + 1, min(H, y0 + fade)):
                f = 1 - (yy - top) / fade
                cv.blend(x, yy, ink, strength * f * (0.86 + 0.28 * viz_rand(x * 131 + yy, seed)))
    if birds:
        for i in range(3):
            x = X0 + 44 + (int(viz_rand(i, seed + 9) * 40) + int(t * 4) + i * 9) % (VIZ_W - 52)
            y = 21 + i * 5 % 11
            up = (int(t * 2) + i) % 2
            cv.polyline([(x, y + up), (x + 3, y + 2), (x + 6, y + up)], 1.0, (40, 36, 34))

def viz_seal(cv, x, y, text, size=15, color=(178, 44, 32)):
    """A red name seal (chop) with one or two letters cut out of it. Render: 0.1 ms."""
    cv.rrect(x, y, size, size, 2, color)
    s = str(text)[:2]
    if len(s) == 1:                                           # one letter leaves room for the carved border
        cv.rframe(x + 2, y + 2, size - 4, size - 4, 1, (240, 228, 204), 1.0, 0.8)
    room = size - (6 if len(s) == 1 else 3)
    h = fit_size(s, room, tuple(range(max(5, size - 7), 4, -1)), 0.17)
    csmooth(cv, s, y + (size - h) // 2, h, (246, 236, 214), 0.17, x + size / 2.0)

# ---- blueprint
def viz_blueprint(cv, t=0.0, bg=(16, 50, 108), line=(170, 214, 255)):
    """Blueprint paper: fine and heavy grid lines, a frame, a cursor line sweeping with t. Render: 0.2 ms."""
    cv.rect(X0, 0, VIZ_W, H, bg)
    fine, heavy = viz_mix(bg, line, 0.13), viz_mix(bg, line, 0.30)
    for i, x in enumerate(range(X0 + 3, X1, 8)):
        cv.rect(x, 0, 1, H, heavy if i % 4 == 0 else fine)
    for i, y in enumerate(range(3, H, 8)):
        cv.rect(X0, y, VIZ_W, 1, heavy if i % 4 == 0 else fine)
    cv.frame(X0 + 2, 2, VIZ_W - 4, H - 4, viz_mix(bg, line, 0.75))
    if t:
        x = X0 + 3 + int(t * 14) % (VIZ_W - 6)
        viz_dash(cv, x, 3, x, H - 4, viz_mix(bg, line, 0.6), 2, 2)

def viz_dimension(cv, x0, x1, y, label="", color=(235, 244, 255)):
    """A drawing's dimension line with arrow heads, end ticks and its measure above. Render: <0.1 ms."""
    cv.rect(x0, y, x1 - x0 + 1, 1, color)
    for x, d in ((x0, 1), (x1, -1)):
        cv.rect(x, y - 3, 1, 7, color)
        for i in (1, 2, 3):
            cv.rect(x + d * i, y - i // 2 - (i > 2), 1, 1 + 2 * (i // 2 + (i > 2)), color)
    if label:
        ctext(cv, label, y - 9, 1, color, (x0 + x1 + 1) // 2)

# ---- analog dial
def viz_gauge(cv, cx, cy, r, frac, label="", unit="", lo=0, hi=100,
              zones=((0.6, SYS_GREEN), (0.85, SYS_ORANGE), (1.0, SYS_RED)), needle=LABEL):
    """A speedometer: 270 degree scale with coloured zones, ticks, end numbers, a tapered needle at frac (0..1) and a
    reading underneath (`label`, by default the value between lo and hi). r about 24..38. Render: 17 ms."""
    frac = max(0.0, min(1.0, frac))
    prev = 0.0
    for upto, col in zones:
        cv.ring(cx, cy, r, 3.0, viz_mix(BLACK, col, 0.95 if frac > prev else 0.35), 0.75 * (upto - prev) - 0.004,
                135 + 270 * prev)
        prev = upto
    for i in range(21):
        a = math.radians(135 + 13.5 * i)
        inner = r - (8 if i % 5 == 0 else 5)
        cv.polyline([(cx + inner * math.cos(a), cy + inner * math.sin(a)),
                     (cx + (r - 3) * math.cos(a), cy + (r - 3) * math.sin(a))], 1.0, LABEL2 if i % 5 == 0 else GRAY2)
    end = int(cy + r * 0.707)
    draw_big(cv, str(int(lo)), int(cx - r * 0.707) - 3, min(H - 6, end + 3), 1, LABEL3)
    draw_big(cv, str(int(hi)), int(cx + r * 0.707) - big_width(str(int(hi)), 1) + 4, min(H - 6, end + 3), 1, LABEL3)
    a = math.radians(135 + 270 * frac)
    c, s = math.cos(a), math.sin(a)
    viz_poly(cv, [(cx + (r - 6) * c, cy + (r - 6) * s), (cx - 2.6 * s, cy + 2.6 * c), (cx - 6 * c, cy - 6 * s),
                  (cx + 2.6 * s, cy - 2.6 * c)], SYS_RED if needle is None else needle)
    cv.polyline([(cx, cy), (cx + (r - 6) * c, cy + (r - 6) * s)], 1.2, SYS_RED)
    cv.dot(cx, cy, 3.6, GRAY3)
    cv.dot(cx, cy, 1.6, SYS_RED)
    text = str(label or int(round(lo + (hi - lo) * frac)))
    room = max(0, min(VIZ_W, 2 * min(cx - X0, X1 - cx)))      # what fits on the screen centred under the dial
    size = fit_size(text, int(r * 1.3), (13, 11, 9, 8), 0.17)
    text = _viz_trim(text, room, size, 0.17)
    ty = min(H - size - (8 if unit else 1), int(cy + r * 0.36))
    csmooth(cv, text, ty, size, LABEL, 0.17, cx)
    if unit:
        csmooth(cv, _viz_trim(str(unit), room, 6, 0.16), ty + size + 2, 6, LABEL2, 0.16, cx)

# ---- radar
def viz_radar(cv, cx, cy, r, t, blips=(), color=(48, 240, 110), speed=80.0):
    """A radar scope: rings, cross hairs, a sweep with its fading trail (speed degrees per second) and blips
    [(bearing in degrees from the top, distance 0..1; farther ones are left out)] that light up as the sweep passes.
    Render: 6.8 ms."""
    sweep = (t * speed) % 360.0
    bg, deg = viz_mix(BLACK, color, 0.10), 180.0 / math.pi
    for yy in range(max(0, cy - r), min(H, cy + r + 1)):
        for xx in range(max(X0, cx - r), min(X1, cx + r) + 1):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            edge = _cov(r - (dx * dx + dy * dy) ** 0.5)
            if edge > 0:
                behind = (sweep - math.atan2(dx, -dy) * deg) % 360.0
                cv.blend(xx, yy, viz_mix(bg, color, 0.7 * (1 - behind / 100.0) ** 2) if behind < 100 else bg, edge)
    faint = viz_mix(BLACK, color, 0.42)
    for k in (1.0, 0.66, 0.33):
        cv.ring(cx, cy, r * k - 0.5, 1.0, faint)
    cv.rect(cx - r, cy, 2 * r, 1, faint)
    cv.rect(cx, cy - r, 1, 2 * r, faint)
    a = math.radians(sweep - 90)
    cv.polyline([(cx, cy), (cx + (r - 1) * math.cos(a), cy + (r - 1) * math.sin(a))], 1.4, viz_mix(color, LABEL, 0.4))
    for bearing, dist in blips:
        if not 0 <= dist <= 1:
            continue
        age = ((sweep - bearing) % 360.0) / 360.0
        a = math.radians(bearing - 90)
        x, y = cx + r * dist * math.cos(a), cy + r * dist * math.sin(a)
        cv.dot(x, y, 3.4, color, 0.35 * (1 - age))
        cv.dot(x, y, 1.8, viz_mix(color, LABEL, 0.7 * (1 - age)), max(0.22, 1 - age))
    viz_clip(cv)                                              # a blip at the rim of a big scope glows past it

# ---- rings, charts
def viz_rings(cv, values, cx=57, cy=43, r=33, thick=6, gap=1):
    """Concentric progress rings, outside in: values = [(fraction, colour), ...], at most 4. Render: 13 ms."""
    for i, (frac, col) in enumerate(values[:4]):
        rr = r - i * (thick + gap)
        cv.ring(cx, cy, rr, thick, viz_mix(BLACK, col, 0.22))
        cv.ring(cx, cy, rr, thick, col, frac)

VIZ_HEAT = {"green": (GRAY6, (14, 68, 41), (0, 109, 50), (38, 166, 65), (86, 230, 100)),
            "fire": (GRAY6, (90, 26, 12), (176, 50, 20), (255, 122, 26), (255, 214, 80)),
            "ice": (GRAY6, (18, 48, 90), (24, 96, 168), (60, 170, 230), (190, 236, 255)),
            "sakura": (GRAY6, (90, 34, 62), (160, 56, 104), (236, 106, 156), (255, 196, 216))}

def viz_heatmap(cv, cols, x, y, cell=6, gap=1, ramp="green", mark=None):
    """A grid of rounded cells, cols = list of columns, each a list of values 0..1 (None leaves a hole).
    mark=(column, row) gets a white outline. Render: 1.2 ms."""
    colors = VIZ_HEAT[ramp]
    for i, col in enumerate(cols):
        for j, v in enumerate(col):
            if v is not None:
                step = 0 if v <= 0 else min(4, 1 + int(v * 3.999))
                cv.rrect(x + i * (cell + gap), y + j * (cell + gap), cell, cell, 1.5, colors[step])
    if mark:
        cv.rframe(x + mark[0] * (cell + gap), y + mark[1] * (cell + gap), cell, cell, 1.5, LABEL)

def viz_area(cv, values, x, y, w, h, color=SYS_CYAN, lo=None, hi=None, grid=True, dot=True):
    """A smooth line chart with a fading fill underneath and the latest point marked. Render: 2.5 ms."""
    if len(values) < 2:
        return
    lo = min(values) if lo is None else lo
    hi = max(values) if hi is None else hi
    span = float(hi - lo) or 1.0
    pts = [(x + i * (w - 1.0) / (len(values) - 1), y + (h - 1) * (1 - max(0.0, min(1.0, (v - lo) / span))))
           for i, v in enumerate(values)]
    if grid:
        for k in (0, 1, 2):
            viz_dash(cv, x, y + k * (h - 1) // 2, x + w - 1, y + k * (h - 1) // 2, GRAY5, 1, 2)
    seg = 0
    for xx in range(x, x + w):
        while seg < len(pts) - 2 and xx + 0.5 > pts[seg + 1][0]:
            seg += 1
        (ax, ay), (bx, by) = pts[seg], pts[seg + 1]
        top = ay + (by - ay) * max(0.0, min(1.0, (xx - ax) / (bx - ax or 1.0)))
        for yy in range(int(top) + 1, y + h):
            cv.blend(xx, yy, color, 0.5 * (1 - (yy - top) / (y + h - top)) + 0.04)
    cv.polyline(pts, 1.6, color)
    if dot:
        cv.dot(pts[-1][0], pts[-1][1], 3.2, color, 0.45)
        cv.dot(pts[-1][0], pts[-1][1], 1.8, LABEL)
        viz_clip(cv)

def viz_bars(cv, values, x, y, w, h, color=SYS_BLUE, hi=None, labels=None, mark=None):
    """Column chart with rounded tops; mark = index to light up, labels = one short string per bar. Render: 0.4 ms."""
    n = len(values)
    if not n:
        return
    hi = float(hi or max(values) or 1)
    hi = hi if hi > 0 else 1.0                                # all negative: empty columns, not full ones
    step = w / float(n)
    bw = max(2, int(step) - 2)
    base = y + h - (8 if labels else 0)
    for i, v in enumerate(values):
        bx = x + int(i * step + (step - bw) / 2)
        bh = max(2, int((base - y) * max(0.0, min(1.0, v / hi)) + 0.5))
        col = color if mark is None or i == mark else viz_mix(BLACK, color, 0.45)
        cv.rrect(bx, base - bh, bw, bh, min(3, bw // 2), col)
        cv.rect(bx, base - min(bh, 2), bw, min(bh, 2), col)      # square at the foot
        if labels and i < len(labels):
            ctext(cv, str(labels[i]), base + 2, 1, LABEL if i == mark else LABEL3, bx + bw // 2)
    cv.rect(x, base, w, 1, GRAY4)

def viz_donut(cv, cx, cy, r, parts, thick=9):
    """A ring cut into shares: parts = [(value, colour), ...], clockwise from the top with thin gaps. Write the
    headline number in the hole yourself. Render: 2.6 ms."""
    if not parts:
        return
    total = float(sum(p[0] for p in parts)) or 1.0
    ends, acc = [], 0.0
    for v, col in parts:
        acc += v / total
        ends.append((acc, col))
    lim, mid = int(r + 2), r - thick / 2.0
    for yy in range(cy - lim, cy + lim + 1):
        for xx in range(cx - lim, cx + lim + 1):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            d = (dx * dx + dy * dy) ** 0.5
            cov = _cov(thick / 2.0 - abs(d - mid))
            if cov <= 0:
                continue
            f, prev = (math.atan2(dx, -dy) / (2 * math.pi)) % 1.0, 0.0
            for end, col in ends:
                if f <= end:
                    break
                prev = end
            edge = min(f - prev, end - f) * 2 * math.pi * d
            _viz_px(cv, xx, yy, col, cov * (1.0 if len(parts) == 1 else max(0.0, min(1.0, edge))))

# ---- isometric blocks
def viz_iso_block(cv, x, y, w, h, color, edge=True):
    """One isometric block: w wide, h tall, (x, y) the front corner of its base. Render: 0.2 ms."""
    a, b = w / 2.0, w / 4.0
    top = [(x, y - h), (x + a, y - b - h), (x, y - 2 * b - h), (x - a, y - b - h)]
    viz_poly(cv, [(x - a, y - b - h), (x, y - h), (x, y), (x - a, y - b)], viz_mix(BLACK, color, 0.45))
    viz_poly(cv, [(x, y - h), (x + a, y - b - h), (x + a, y - b), (x, y)], viz_mix(BLACK, color, 0.68))
    viz_poly(cv, top, color)
    if edge:
        cv.polyline([top[3], top[0], top[1]], 1.0, LABEL, 0.45)

def viz_iso(cv, heights, color=SYS_TEAL, cx=CX, y=78, w=18, colors=None):
    """A little city: heights[row][col] in pixels on an isometric grid whose front corner is (cx, y), drawn back to
    front. colors[row][col] overrides the colour per block; height 0 is a flat tile. Render: 4.7 ms."""
    if not heights:
        return
    rows, cols = len(heights), len(heights[0])
    for depth in range(rows + cols - 1):
        for i in range(rows):
            j = depth - i
            if 0 <= j < cols:
                di, dj = rows - 1 - i, cols - 1 - j
                bx, by = cx + (dj - di) * w / 2.0, y - (di + dj) * w / 4.0
                c = colors[i][j] if colors else color
                if heights[i][j] > 0:
                    viz_iso_block(cv, bx, by, w - 1, heights[i][j], c)
                else:
                    viz_poly(cv, [(bx, by), (bx + w / 2.0 - 1, by - w / 4.0), (bx, by - w / 2.0 + 1),
                                  (bx - w / 2.0 + 1, by - w / 4.0)], viz_mix(BLACK, c, 0.25))

# ---- sky and landscape
VIZ_SKY = ((0, (3, 5, 18), (16, 24, 52)), (4.5, (10, 14, 42), (40, 36, 78)), (6.2, (46, 66, 132), (250, 138, 100)),
           (8.5, (52, 122, 222), (170, 214, 250)), (16, (40, 108, 210), (186, 220, 246)), (18.2, (52, 46, 118), (255, 122, 64)),
           (19.8, (14, 16, 50), (80, 46, 96)), (24, (3, 5, 18), (16, 24, 52)))     # hour, top colour, horizon colour

def viz_sky(cv, hour, t=0.0, body=True):
    """The sky at an hour of the day (0..24, fractions welcome): gradient, the sun on its arc by day, moon and stars
    by night. Render: 0.6 ms."""
    hour %= 24.0
    for (h0, top0, low0), (h1, top1, low1) in zip(VIZ_SKY, VIZ_SKY[1:]):
        if h0 <= hour <= h1:
            f = (hour - h0) / float(h1 - h0)
            viz_vgrad(cv, (viz_mix(top0, top1, f), viz_mix(low0, low1, f)))
            break
    day = 6.0 <= hour < 18.0
    if hour < 5.5 or hour >= 19.0:
        viz_stars(cv, t, 34, area=(X0, 0, VIZ_W, 52))
    if body:
        f = ((hour - 6.0) % 12.0) / 12.0
        x, y = X0 + 12 + f * (VIZ_W - 24), 58 - 44 * math.sin(math.pi * f)
        if day:
            low = 1 - math.sin(math.pi * f)
            sun = viz_mix((255, 236, 150), (255, 120, 60), low * low)
            cv.dot(x, y, 12, sun, 0.22)
            cv.dot(x, y, 7, sun)
        else:
            i = (int(y - 2) * W + int(x + 3)) * 3
            behind = (cv.px[i + 2], cv.px[i + 1], cv.px[i])
            cv.dot(x, y, 10, (210, 220, 255), 0.12)
            cv.dot(x, y, 6, (232, 236, 246))
            cv.dot(x + 3, y - 2, 5, behind)

def viz_hills(cv, t=0.0, colors=((74, 112, 132), (38, 84, 78), (14, 44, 40)), base=58, seed=2, trees=True):
    """Parallax hills scrolling with t: far layers slowly, the near one fastest, with little pines. Render: 2.0 ms."""
    n = len(colors)
    for k, col in enumerate(colors):
        top0 = base + k * ((H - base - 4) // n)
        amp, speed = 17 - 4 * k, 2.0 + 5.0 * k
        for x in range(X0, X1 + 1):
            p = x + t * speed
            top = top0 - amp * viz_noise(p / (30.0 - 6 * k), seed + k) + 4
            y = int(top)
            cv.blend(x, y, col, 1 - (top - y))
            cv.rect(x, y + 1, 1, H - y - 1, col)
        if trees and k == n - 1:
            dark = viz_mix(col, BLACK, 0.3)
            shift = t * speed
            for i in range(int((X0 + shift) // 17), int((X1 + shift) // 17) + 2):
                px = int(i * 17 + viz_rand(i, seed + 8) * 9 - shift)
                foot = int(top0 - amp * viz_noise((px + shift) / (30.0 - 6 * k), seed + k) + 6)
                tall = 7 + int(viz_rand(i, seed + 9) * 6)
                viz_poly(cv, [(px, foot - tall), (px + 4.5, foot), (px - 4.5, foot)], dark)

def viz_synthwave(cv, t=0.0, horizon=50, sun=True):
    """Retro sunset: banded sun over a neon grid floor that rushes towards you with t. Render: 18 ms."""
    viz_vgrad(cv, ((14, 6, 40), (70, 14, 84), (196, 42, 112), (255, 118, 80)), 0, horizon)
    viz_stars(cv, t, 16, area=(X0, 0, VIZ_W, 22))
    if sun:
        r, cy = 21, horizon - 9
        for y in range(cy - r, horizon):
            d = y - cy
            if d > -4 and (d + 4 - int(t * 4)) % 6 < 1 + (d > 4) + (d > 9):
                continue
            half = (r * r - d * d) ** 0.5 if abs(d) < r else 0
            viz_poly(cv, [(CX - half, y), (CX + half, y), (CX + half, y + 1), (CX - half, y + 1)],
                     viz_ramp(((255, 236, 110), (255, 148, 60), (255, 52, 124)), (d + r) / (r + 13.0)))
    cv.rect(X0, horizon, VIZ_W, H - horizon, (16, 4, 34))
    grid = (236, 50, 200)
    for k in range(-6, 7):
        cv.polyline([(CX + k * 5, horizon), (CX + k * 26, H + 2)], 1.0, grid, 0.75)
    for k in range(6):
        f = (k + (t * 1.1) % 1.0) / 6.0
        y = horizon + int((H - horizon) * f * f)
        for x in range(X0, X1 + 1):
            cv.blend(x, y, grid, 0.35 + 0.65 * f)
    cv.rect(X0, horizon, VIZ_W, 1, (120, 240, 255))
    viz_clip(cv)

# ---- particles: every position follows from t, so the same t always gives the same picture
_VIZ_AREA = (X0, 0, VIZ_W, H)

def viz_rain(cv, t, n=55, color=(130, 180, 255), seed=1, area=_VIZ_AREA, splash=True):
    """Slanted rain streaks with splashes on the ground line. Render: 0.2 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        depth = 0.35 + 0.65 * viz_rand(i, seed)
        length = 2 + int(depth * 6)
        y = (viz_rand(i, seed + 1) * (h + 16) + t * (55 + 70 * depth)) % (h + 16) - 8
        x = x0 + (viz_rand(i, seed + 2) * w - y * 0.25) % w
        for k in range(length):
            _viz_px(cv, int(x - k * 0.25), int(y0 + y + k), color, depth * (0.25 + 0.75 * k / length))
    if splash:
        for i in range(7):
            x = x0 + 2 + int(viz_rand(i + int(t * 2) * 13, seed + 3) * (w - 4))
            for dx, dy in ((-2, 0), (-1, -1), (1, -1), (2, 0)):
                _viz_px(cv, x + dx, y0 + h - 2 + dy, color, 0.6)

def viz_snow(cv, t, n=60, color=(236, 244, 255), seed=2, area=_VIZ_AREA, ground=True):
    """Snow in three depths, swaying as it falls, with a drift on the ground. Render: 0.7 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        depth = viz_rand(i, seed)
        y = (viz_rand(i, seed + 1) * (h + 8) + t * (5 + 12 * depth)) % (h + 8) - 4
        x = x0 + (viz_rand(i, seed + 2) * w + 3 * math.sin(t * 0.9 + i)) % w
        if depth > 0.75:
            cv.dot(x, y0 + y, 1.5, color, 0.95)
        else:
            _viz_px(cv, int(x), int(y0 + y), color, 0.35 + 0.6 * depth)
    if ground:
        for x in range(x0, x0 + w):
            y = int(y0 + h - 3 - 4 * viz_noise(x / 14.0, seed + 3))
            cv.rect(x, y, 1, y0 + h - y, viz_mix(color, (120, 150, 190), 0.25))
    viz_clip(cv)

def viz_stars(cv, t, n=60, color=(255, 255, 255), seed=3, area=_VIZ_AREA, shooting=False):
    """A twinkling star field, the brightest with little rays; shooting=True adds a meteor now and then. Render: 0.2 ms."""
    x0, y0, w, h = area
    for i in range(n):
        x, y = x0 + int(viz_rand(i, seed) * w), y0 + int(viz_rand(i, seed + 1) * h)
        size = viz_rand(i, seed + 2)
        a = 0.2 + 0.55 * size + 0.25 * math.sin(t * (1.5 + 2 * viz_rand(i, seed + 3)) + i)
        col = viz_mix(color, ((255, 214, 160), (170, 200, 255))[i % 2], viz_rand(i, seed + 4) * 0.7)
        _viz_px(cv, x, y, col, a)
        if size > 0.91:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _viz_px(cv, x + dx, y + dy, col, a * 0.5)
    if shooting:
        phase = t % 6.0
        if phase < 1.5:
            k = int(t // 6)
            hx = x0 + viz_rand(k, seed + 5) * w * 0.6 + 16 + phase * 34
            hy = y0 + 6 + viz_rand(k, seed + 6) * h * 0.3 + phase * 17
            for i in range(14):
                _viz_px(cv, int(hx - i), int(hy - i * 0.5), color, 1 - i / 14.0)

def viz_embers(cv, t, n=40, seed=4, area=_VIZ_AREA, fire=True):
    """Sparks rising from a fire bed, cooling from yellow to red as they climb. Render: 2.5 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    if fire:
        for x in range(x0, x0 + w):
            tall = 4 + 12 * viz_noise(x / 5.0 + t * 1.7, seed) * viz_noise(x / 13.0 - t, seed + 1)
            for k in range(int(tall) + 1):
                f = k / tall
                cv.blend(x, y0 + h - 1 - k, viz_ramp(((255, 230, 120), (255, 120, 20), (150, 22, 8)), f), 1.0 - 0.6 * f)
    for i in range(n):
        speed = 9 + 20 * viz_rand(i, seed + 2)
        age = ((viz_rand(i, seed + 3) * h + t * speed) % h) / float(h)
        x = x0 + (viz_rand(i, seed + 4) * w + 5 * math.sin(t * 1.3 + i * 2.1) * age) % w
        col = viz_ramp(((255, 244, 180), (255, 150, 30), (190, 36, 10)), age)
        y = y0 + h - 5 - age * (h - 6)
        cv.dot(x, y, 2.2, col, 0.22 * (1 - age))
        cv.dot(x, y, 0.9, col, 1 - age * 0.8)
    viz_clip(cv)

def viz_confetti(cv, t, n=46, seed=5, area=_VIZ_AREA,
                 colors=(SYS_RED, SYS_YELLOW, SYS_GREEN, SYS_CYAN, SYS_PURPLE, SYS_PINK, SYS_ORANGE)):
    """Paper confetti tumbling down: each piece narrows and widens as it turns. Render: 0.7 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        y = (viz_rand(i, seed) * (h + 10) + t * (9 + 18 * viz_rand(i, seed + 1))) % (h + 10) - 5
        x = x0 + (viz_rand(i, seed + 2) * w + 4 * math.sin(t * 2 + i)) % w
        turn = math.sin(t * (2 + 3 * viz_rand(i, seed + 3)) + i)
        a, col = t * 1.4 + i, colors[i % len(colors)]
        c, s = math.cos(a), math.sin(a)
        lx, ly, sx, sy = 2.8 * c, 2.8 * s, -s * 1.6 * turn, c * 1.6 * turn
        viz_poly(cv, [(x - lx - sx, y0 + y - ly - sy), (x + lx - sx, y0 + y + ly - sy), (x + lx + sx, y0 + y + ly + sy),
                      (x - lx + sx, y0 + y - ly + sy)], col if turn > 0 else viz_mix(col, BLACK, 0.35))

# ---- LED dot matrix
def viz_dot_width(s):
    """Width of a viz_dotmatrix string in LED columns (39 fit on the screen). Render: <0.1 ms."""
    return len(s) * 6 - 1 if s else 0

def viz_dotmatrix(cv, s, y, color=SYS_ORANGE, scroll=None, pitch=3):
    """A row of an LED sign (5x7 letters, unlit LEDs showing), 21 px tall at pitch 3. Centred, or a marquee when
    scroll is given: the number of columns moved so far (try int(t * 12)). Render: 0.2 ms."""
    cols = VIZ_W // pitch
    left = X0 + (VIZ_W - cols * pitch + 1) // 2
    off, led = viz_mix(BLACK, color, 0.14), max(1, pitch - 1)
    s = str(s).upper()
    start = -((cols - viz_dot_width(s)) // 2) if scroll is None else None
    total = (len(s) + 3) * 6
    for c in range(cols):
        p = start + c if scroll is None else (c + int(scroll)) % total
        bits = FONT.get(s[p // 6]) if 0 <= p // 6 < len(s) and 0 <= p and p % 6 < 5 else None
        for r in range(7):
            on = bits is not None and bits[r * 5 + p % 6] == "1"
            cv.rect(left + c * pitch, y + r * pitch, led, led, color if on else off)
            if on and led > 1:
                cv.blend(left + c * pitch, y + r * pitch, LABEL, 0.45)

# ---- speech bubble, ticket, comic
def viz_bubble(cv, text, x=X0 + 3, y=4, w=VIZ_W - 6, h=50, tail="left", fill=(250, 250, 252), ink=(20, 20, 26), size=9):
    """A speech bubble with wrapped, centred text; tail = "left", "right" or "none" points down at a speaker.
    A word too long for the bubble is cut. Render: 0.7 ms."""
    text = str(text)
    cv.rrect(x, y, w, h, 11, fill)
    if tail != "none":
        d, bx = (1, x + 16) if tail == "left" else (-1, x + w - 16)
        viz_poly(cv, [(bx, y + h - 1), (bx + d * 11, y + h - 1), (bx - d * 4, y + h + 10)], fill)
    while True:
        lines, cur = [], ""
        for word in text.upper().split():
            trial = (cur + " " + word).strip()
            if cur and smooth_width(trial, size, 0.15) > w - 12:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
        fits = len(lines) * (size + 4) - 4 <= h - 8 and all(smooth_width(s, size, 0.15) <= w - 8 for s in lines)
        if fits or size <= 7:
            break
        size -= 1
    lines = lines[:max(1, (h - 4) // (size + 4))]
    top = y + (h - len(lines) * (size + 4) + 4) // 2
    for i, s in enumerate(lines):
        csmooth(cv, _viz_trim(s, w - 8, size, 0.15), top + i * (size + 4), size, ink, 0.15, x + w / 2.0)

def viz_barcode(cv, x, y, w, h, seed=7, color=(30, 28, 26)):
    """Bars of a made-up barcode (it does not scan). Render: <0.1 ms."""
    px, i = x, 0
    while px < x + w:
        bw = 1 + int(viz_rand(i, seed) * 2.3)
        cv.rect(px, y, min(bw, x + w - px), h, color)
        px += bw + 1 + int(viz_rand(i, seed + 1) * 1.7)
        i += 1

def viz_ticket(cv, title, rows, total=("", ""), seed=7, paper=(244, 240, 228)):
    """A printed receipt: title, up to 4 (label, value) rows, a total line and a barcode, torn top and bottom.
    Render: 0.8 ms."""
    ink, faint = (34, 30, 28), (150, 142, 128)
    x, w = X0 + 7, VIZ_W - 14
    cv.rect(x, 2, w, H - 4, paper)
    for i in range(x, x + w, 6):                              # the torn edges
        viz_poly(cv, [(i, 2), (i + 6, 2), (i + 3, 5)], BLACK)
        viz_poly(cv, [(i, H - 2), (i + 6, H - 2), (i + 3, H - 5)], BLACK)
    ctext(cv, str(title).upper()[:14], 8, 1, ink, x + w // 2)
    viz_dash(cv, x + 4, 18, x + w - 5, 18, faint, 2, 2)
    y = 22
    for label, value in rows[:4]:
        value = str(value).upper()[:9]
        draw_text(cv, str(label).upper()[:max(0, (w - 12 - text_width(value)) // 6)], x + 5, y, 1, ink)
        rtext(cv, value, x + w - 6, y, 1, ink)
        y += 9
    name, amount = str(total[0]).upper(), str(total[1]).upper()
    if name or amount:
        viz_dash(cv, x + 4, 57, x + w - 5, 57, faint, 2, 2)
        amount = _viz_trim(amount, w - 10, 10, 0.18)
        name = _viz_trim(name, w - 14 - (smooth_width(amount, 10, 0.18) if amount else 0), 8, 0.18)
        draw_smooth(cv, name, x + 5, 62, 8, ink, 0.18)
        rsmooth(cv, amount, x + w - 6, 61, 10, ink, 0.18)
    viz_barcode(cv, x + 9, 73, w - 18, 7, seed, ink)

def viz_halftone(cv, x, y, w, h, color, pitch=5, grow="down", a=1.0):
    """Comic screen tone: a staggered grid of dots that grow towards one side ("down", "up", "left", "right").
    Render: 2.8 ms."""
    if w <= 0 or h <= 0:
        return
    for j in range(h // pitch + 1):
        for i in range(w // pitch + 1):
            px, py = x + i * pitch + (j % 2) * pitch / 2.0, y + j * pitch
            f = {"down": (py - y) / float(h), "up": 1 - (py - y) / float(h),
                 "right": (px - x) / float(w), "left": 1 - (px - x) / float(w)}[grow]
            r = pitch * 0.52 * max(0.0, min(1.0, f))
            if r > 0.35 and X0 + r <= px <= X1 - r and r <= py <= H - r:
                cv.dot(px, py, r, color, a)

def viz_speedlines(cv, t=0.0, cx=CX, cy=43, hole=30, color=(16, 14, 18), n=44, seed=9):
    """Manga focus lines bursting from (cx, cy), redrawn differently every half second; hole = clear radius.
    Draw over a light background, then put the word in the middle. Render: 1.2 ms."""
    k = int(t * 2) * 101
    for i in range(n):
        a = (i + viz_rand(i + k, seed) * 0.8) * 2 * math.pi / n
        near = hole * (1.0 + 0.55 * viz_rand(i + k, seed + 1))
        half = 0.012 + 0.04 * viz_rand(i + k, seed + 2)
        viz_poly(cv, [(cx + near * 1.45 * math.cos(a), cy + near * 0.9 * math.sin(a)),
                      (cx + 110 * math.cos(a - half), cy + 110 * math.sin(a - half)),
                      (cx + 110 * math.cos(a + half), cy + 110 * math.sin(a + half))], color)

# ---- game HUD
def viz_slant(cv, x, y, w, h, color, skew=6, a=1.0):
    """A leaning panel (parallelogram), the building block of game HUDs; skew > 0 leans like "/". Render: <0.1 ms."""
    viz_poly(cv, [(x + skew, y), (x + w + skew, y), (x + w, y + h), (x, y + h)], color, a)

def viz_chevrons(cv, x, y, n, color, t=0.0, right=True, size=4):
    """A row of arrow heads that light up one after another. Render: <0.1 ms."""
    if n <= 0:
        return
    d = 1 if right else -1
    lit = int(t * 4) % n
    for i in range(n):
        px = x + i * (size + 2) * d
        k = 1.0 if (i == lit) else 0.35
        viz_poly(cv, [(px, y), (px + 2.5 * d, y), (px + (2.5 + size * 0.8) * d, y + size), (px + 2.5 * d, y + 2 * size),
                      (px, y + 2 * size), (px + size * 0.8 * d, y + size)], viz_mix(BLACK, color, k))

def viz_scoreboard(cv, left, right, info="", sub="", t=0.0, colors=(SYS_CYAN, SYS_ORANGE)):
    """An esports scoreboard: left and right = (name, score), a caption on top and a line below. Render: 4.5 ms."""
    cv.rect(X0, 0, VIZ_W, H, (10, 12, 20))
    for i in range(-2, 16):
        viz_slant(cv, X0 + i * 11, 0, 3, H, (26, 30, 46), 34, 0.55)
    viz_slant(cv, X0 - 6, 15, 58, 15, colors[0], 7)
    viz_slant(cv, CX + 2, 15, 68, 15, colors[1], 7)
    for (name, _), x0, x1 in ((left, X0 + 3, CX - 7), (right, CX + 9, X1 - 2)):
        name = str(name).upper()
        size = fit_size(name, x1 - x0, (9, 8, 7), 0.19)
        while smooth_width(name, size, 0.19) > x1 - x0 and len(name) > 1:
            name = name[:-1]
        csmooth(cv, name, 15 + (15 - size) // 2, size, (8, 10, 16), 0.19, (x0 + x1) / 2.0)
    for (_, score), cx, col in ((left, X0 + 27, colors[0]), (right, X1 - 27, colors[1])):
        s = str(score)
        size = fit_size(s, 46, (30, 24, 18), 0.17)
        csmooth(cv, s, 37 + (30 - size) // 2, size, viz_mix(col, LABEL, 0.75), 0.17, cx)
    cv.rrect(CX - 2, 46, 5, 5, 1, GRAY1)
    cv.rrect(CX - 2, 56, 5, 5, 1, GRAY1)
    if info:
        csmooth(cv, str(info).upper(), 4, 7, LABEL, 0.17)
    viz_slant(cv, X0 + 14, 72, VIZ_W - 34, 12, (34, 40, 62), 5)
    csmooth(cv, str(sub).upper(), 74, 7, LABEL2, 0.16)
    viz_chevrons(cv, X0 + 14, 73, 2, colors[0], t, False)
    viz_chevrons(cv, X1 - 14, 73, 2, colors[1], t, True)
    viz_clip(cv)

# ---- pixel sprites: characters of a sprite name roles, a palette gives the roles colours
# k outline   w white / shine   m main   s shade   a accent   . nothing
VIZ_PALETTES = {
    "candy": {"k": (48, 20, 48), "w": (255, 250, 252), "m": (255, 92, 138), "s": (196, 48, 108), "a": (255, 214, 82)},
    "sky": {"k": (16, 28, 62), "w": (240, 250, 255), "m": (76, 188, 255), "s": (34, 112, 204), "a": (255, 226, 110)},
    "leaf": {"k": (14, 40, 26), "w": (240, 255, 232), "m": (96, 216, 106), "s": (38, 144, 82), "a": (255, 168, 76)},
    "gold": {"k": (86, 46, 6), "w": (255, 250, 214), "m": (255, 200, 48), "s": (206, 132, 16), "a": (255, 116, 62)},
    "ghost": {"k": (34, 22, 70), "w": (255, 255, 255), "m": (168, 140, 255), "s": (112, 84, 210), "a": (255, 140, 190)},
    "gameboy": {"k": (15, 56, 15), "w": (155, 188, 15), "m": (48, 98, 48), "s": (15, 56, 15), "a": (139, 172, 15)},
    "mono": {"k": (60, 40, 0), "w": (255, 226, 150), "m": (255, 176, 0), "s": (166, 108, 0), "a": (255, 210, 90)},
}
VIZ_SPRITES = {
    "heart": (".kk...kk.", "kwwk.kmmk", "kwmmkmmmk", "kmmmmmmmk", "kmmmmmmsk", ".kmmmmsk.", "..kmmsk..", "...ksk...",
              "....k...."),
    "star": ("....k....", "...kmk...", "...kmk...", "kkkmwmkkk", "kmmwmmmmk", ".kmmmmmk.", "..kmmmk..", ".kmmkmmk.",
             ".kkk.kkk."),
    "coin": ("..kkkkk..", ".kmwwmmk.", "kmwmmmmsk", "kwmmssmsk", "kwmmsmmsk", "kmmmsmmsk", "kmmssmmsk", ".kmmmmsk.",
             "..kkkkk.."),
    "ghost": ("...kkkkk...", "..kmmmmmk..", ".kmmmmmmmk.", "kmwwmmmwwmk", "kwwkkmwwkkm", "kmwwmmmwwmk", "kmmmmmmmmmk",
              "kmmmmmmmmsk", "kmmmmmmmssk", "kmkmmkmmksk", "k.k.kk.k.kk"),
    "slime": ("....kkk....", "..kkmmmkk..", ".kmwwmmmmk.", "kmwmmmmmmmk", "kmmkmmmkmmk", "kmmkmmmkmmk", "kmaammmaamk",
              "ksmmmkmmmsk", "kssmmmmmssk", ".kkkkkkkkk."),
    "cat": ("kk.......kk", "kmk.....kmk", "kmakkkkkamk", "kmmmmmmmmmk", "kmkwmmmkwmk", "kmkkmmmkkmk", "kmmmmammmmk",
            "kwwmkwkmwwk", ".kwwwwwwwk.", "..kkkkkkk.."),
    "sword": (".......kkk", "......kwwk", ".....kwwk.", "....kwwk..", ".k.kwwk...", ".kakwk....", "..kaak....",
              ".kskaak...", "kssk.kk...", "kkk......."),
    "potion": ("...kkkk...", "...kaak...", "....kk....", "...kwwk...", "..kwkkwk..", ".kmwmmmmk.", "kmwmmmmmmk",
               "kmmmmmmssk", ".kmmmmssk.", "..kkkkkk.."),
}

def viz_sprite_size(name, sc=1):
    """(width, height) of a sprite (a VIZ_SPRITES name or a list of rows) at a scale. Render: <0.1 ms."""
    rows = VIZ_SPRITES[name] if isinstance(name, str) else name
    return max((len(r) for r in rows), default=0) * sc, len(rows) * sc

def viz_sprite(cv, name, x, y, palette="candy", sc=2, flip=False, shadow=False, silhouette=None):
    """A pixel sprite: a VIZ_SPRITES name or your own rows, coloured by a VIZ_PALETTES name or a dict. flip mirrors it,
    shadow draws an oval under it, silhouette paints it all one colour (hit flash, locked item). Render: 0.1 ms."""
    rows = VIZ_SPRITES[name] if isinstance(name, str) else name
    ink = VIZ_PALETTES[palette] if isinstance(palette, str) else palette
    if silhouette:
        ink = {k: silhouette for k in ink}
    w, h = viz_sprite_size(rows, sc)
    if shadow:
        for i, k in enumerate((0.30, 0.42, 0.30)):
            cv.rrect(x + w // 8, y + h + i - 1, w * 3 // 4, 1, 0, BLACK, k)
    if flip:                                                  # short rows are filled up first, or they would shift
        rows = [r.ljust(w // sc if sc else 0, ".")[::-1] for r in rows]
    cv.sprite(rows, x, y, ink, sc)

# ---------------------------------------------------------------- the app
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+RIGHT": "F13", "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"token": "", "direct": False, "drafts": False, "mine": True, "private": False, "every": 5, "sound": False}
API = "https://api.github.com/search/issues?"
SHOWN, SLOTS, CYCLE_S, HOLD_S, ARRIVE_S = 10, 6, 8, 30, 10
AUTH_WAIT, RETRY_S, AGAIN_S, OLD_S = 1800, 90, 30, 2700
LIMIT_BYTES = 1_500_000

# ---------------------------------------------------------------- GitHub
class ApiError(Exception):
    """A failure in a few fixed words; `wait` = seconds GitHub asks for."""
    def __init__(self, words, wait=0):
        super().__init__(words)
        self.wait = wait

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect must not carry the token somewhere else: it is treated as an error."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def clean_token(t):
    t = str(t if isinstance(t, str) else "").strip()
    return t if re.match(r"^[A-Za-z0-9_]{20,255}$", t) else ""

def queries(opt):
    """(search for what waits for you, search for your own open ones or "")."""
    who = "user-review-requested" if opt.get("direct") else "review-requested"
    q = "is:open is:pr archived:false %s:@me" % who
    if not opt.get("drafts"):
        q += " draft:false"
    return q, "is:open is:pr archived:false author:@me" if opt.get("mine", True) else ""

def url_of(q, n):
    return API + urllib.parse.urlencode({"q": q, "sort": "created", "order": "desc", "per_page": n})

def error_of(code, headers, now):
    """What an HTTP error status means."""
    def head(name):
        try:
            return float((headers or {}).get(name))
        except (TypeError, ValueError):
            return None
    if code == 401:
        return ApiError("TOKEN REFUSED", AUTH_WAIT)
    if code in (403, 429):
        after, left, reset = head("Retry-After"), head("X-RateLimit-Remaining"), head("X-RateLimit-Reset")
        if code == 429 or after or left == 0:
            wait = after or (reset - now if reset else 0)
            return ApiError("RATE LIMITED", min(3600, max(60, wait)))
        return ApiError("NOT ALLOWED", AUTH_WAIT)
    if code == 422:
        return ApiError("SEARCH REFUSED", AUTH_WAIT)
    return ApiError("GITHUB %d" % code)

def github_get(url, token):
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-prwatch", "Accept": "application/vnd.github+json",
                                               "Authorization": "Bearer " + token, "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as r:
            data, end = b"", time.monotonic() + 25
            while len(data) <= LIMIT_BYTES:
                piece = r.read1(65536)
                if not piece:
                    break
                data += piece
                if time.monotonic() > end:
                    raise ApiError("TOO SLOW")
        if len(data) > LIMIT_BYTES:
            raise ApiError("ANSWER TOO LARGE")
        return json.loads(data.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise error_of(e.code, e.headers, time.time())
    except ApiError:
        raise
    except ValueError:
        raise ApiError("BAD ANSWER")
    except Exception:
        raise ApiError("NO CONNECTION")

def iso_time(s):
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z", str(s))
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0)) if m else 0

def text_of(v, n):
    return " ".join("".join(c if c >= " " else " " for c in v).split())[:n] if isinstance(v, str) else ""

def parse(j):
    """A search answer -> (total, pull requests newest first). ValueError when it is not a search answer."""
    if not isinstance(j, dict) or type(j.get("total_count")) is not int or not isinstance(j.get("items"), list):
        raise ValueError("not a search answer")
    out = []
    for it in j["items"][:SHOWN]:
        if not isinstance(it, dict) or type(it.get("number")) is not int:
            continue
        user = it.get("user") if isinstance(it.get("user"), dict) else {}
        repo = text_of(it.get("repository_url"), 300).rstrip("/").split("/")
        out.append(dict(num=it["number"], title=text_of(it.get("title"), 160) or "(no title)",
                        repo=repo[-1] if repo else "", author=text_of(user.get("login"), 40),
                        at=iso_time(it.get("created_at"))))
    if not out and (j["total_count"] > 0 or j.get("incomplete_results") is True):
        raise ValueError("an empty answer that does not mean none")            # never a false ALL CLEAR
    out.sort(key=lambda p: -p["at"])
    return max(0, j["total_count"]), out

def fetch_all(opt, token, get=github_get):
    q, mine = queries(opt)
    try:
        total, items = parse(get(url_of(q, SHOWN), token))
        own = parse(get(url_of(mine, 1), token))[0] if mine else None
    except ValueError:
        raise ApiError("BAD ANSWER")
    return dict(total=total, items=items, mine=own)

def age_text(sec):
    sec = max(0, int(sec))
    if sec < 3600:
        return "%dM" % (sec // 60)
    if sec < 86400:
        return "%dH" % (sec // 3600)
    days = sec // 86400                                       # three characters fit on a ticket
    return "%dD" % days if days < 100 else "%dW" % (days // 7) if days < 700 else "%dY" % min(99, days // 365)

# ---------------------------------------------------------------- titles: the kit typeface, or a Windows font for CJK
def needs_font(s):
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s))

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s).upper().replace("[", "(").replace("]", ")")
    return " ".join("".join(ch for ch in s if ch in GLYPHS).split())

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI and read back as rows of coverage digits 0-f (as in Next Meeting)."""
    WB, HB = 256, 24
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g = gdi32
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SelectObject(self.dc, gdi32.CreateFontW(-11, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei"))
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def raster(self, s):
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()
        b = bytes(self.buf)
        return tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))
    def width(self, s):
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx

def trim(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_words(s, width, size, maxlines):
    words, lines, cur = s.split(), [], ""
    for i, w in enumerate(words):
        cand = (cur + " " + w).strip()
        if smooth_width(cand, size) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == maxlines - 1:
                cur = " ".join(words[i:])
                break
    lines.append(cur)
    return [trim(ln, width, size) for ln in lines[:maxlines]]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None, text=None):
        self.now, self.mono, self.fetch = now, mono, fetch or fetch_all
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.text, self.text_tried, self.cache = text, text is not None, {}
        self.lock, self.wake, self.stopping = threading.Lock(), threading.Event(), threading.Event()
        self.opt, self.key, self.data, self.err, self.at, self.next = dict(DEFAULTS), None, None, "", 0.0, 0.0
        self.tried, self.seen, self.arrived, self.new, self.looked = -1e9, None, -1e9, (), False
        self.sel, self.moved = 0, -1e9
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stopping.set()
        self.wake.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                self.err = "ERROR"
            self.wake.wait(2.0)
            self.wake.clear()
    def tick(self):
        opt = self.options()
        token = clean_token(opt.get("token"))
        key = (token, bool(opt.get("direct")), bool(opt.get("drafts")), bool(opt.get("mine", True)))
        with self.lock:
            self.opt, self.looked = opt, True
            if key != self.key:
                self.key, self.data, self.err, self.next, self.tried = key, None, "", 0.0, -1e9
                self.seen, self.arrived, self.sel = None, -1e9, 0
            if not token or self.now() < self.next:
                return
            self.tried = self.now()
        data, err, wait = None, "", 0
        try:
            data = self.fetch(opt, token)
        except ApiError as e:
            err, wait = str(e), e.wait
        every = opt.get("every")
        every = 60 * (every if type(every) in (int, float) and 1 <= every <= 120 else 5)
        with self.lock:
            now = self.now()
            if data is None:
                self.err, self.next = err, now + (wait or RETRY_S)
                return
            ids = {(p["repo"], p["num"]) for p in data["items"]}
            if self.data is None:                              # the newest first, then each in turn
                self.sel, self.moved = 0, self.mono() - (HOLD_S - CYCLE_S)
            if self.seen is not None:
                fresh = [i for i, p in enumerate(data["items"]) if (p["repo"], p["num"]) not in self.seen]
                before = (self.data or {}).get("total", 0)     # with all of them listed, an unseen one is new
                if fresh and (data["total"] > before or max(data["total"], before) <= SHOWN):
                    self.arrived, self.new, self.sel = now, tuple(fresh), fresh[0]
                    self.moved = self.mono()
                    if opt.get("sound"):
                        beep((1568, 80), (2093, 200))
            self.seen = (self.seen or set()) | ids
            self.data, self.err, self.at, self.next = data, "", now, now + every
    def count(self):
        with self.lock:
            return min(SHOWN, len(self.data["items"])) if self.data else 0
    def on_key(self, key):
        n = self.count()
        if key in ("F13", "F14") and n:
            self.sel = (self.shown_sel() + (1 if key == "F13" else -1)) % n
            self.moved = self.mono()
        elif key == "F15":
            with self.lock:
                if self.now() - self.tried >= AGAIN_S and not self.err == "RATE LIMITED":
                    self.next = 0.0
            self.wake.set()
    def shown_sel(self):
        """The ticket on the chalkboard: the chosen one for a while after a key, then each in turn, newest first."""
        n = self.count()
        if not n:
            return 0
        idle = self.mono() - self.moved - HOLD_S
        return self.sel % n if idle < 0 else (self.sel + 1 + int(idle // CYCLE_S)) % n
    def title_lines(self, title):
        """("S", lines) in the kit typeface or ("R", rasters) through a Windows font; at most two lines."""
        if title in self.cache:
            return self.cache[title]
        out = None
        if needs_font(title):
            if not self.text_tried:
                self.text_tried = True
                try:
                    self.text = GdiText()
                except Exception:
                    self.text = None
            if self.text is not None:
                try:
                    lines, cur = [], ""
                    for ch in title:
                        if cur and self.text.width(cur + ch) > R - L and len(lines) < 1:
                            lines.append(cur)
                            cur = ""
                        cur += ch
                    while len(cur) > 1 and self.text.width(cur) > R - L:
                        cur = cur[:-2] + "\u2026"
                    out = ("R", tuple(self.text.raster(x) for x in lines + [cur]))
                except Exception:
                    self.text = None
        if out is None:
            a = ascii_only(title) or "?"
            size = 9 if smooth_width(a, 9) <= R - L else 8
            out = ("S", tuple(wrap_words(a, R - L, size, 2)), size)
        if len(self.cache) > 100:
            self.cache.clear()
        self.cache[title] = out
        return out
    def snapshot(self):
        with self.lock:
            now, opt = self.now(), self.opt
            data, err, at, arrived, new = self.data, self.err, self.at, self.arrived, self.new
            has_token, looked = bool(self.key and self.key[0]), self.looked
        s = dict(state="ok", t=int(now), total=0, mine=None, err=err, old=False, ages=(), sel=0, card=None, arrive=-1, new=())
        if not has_token:
            s.update(state="setup" if looked else "loading", t=0)
            if looked and str(opt.get("token") or "").strip():
                s["err"] = "TOKEN LOOKS WRONG"
            return s
        if data is None:
            s.update(state="error" if err else "loading")
            if err:
                s["t"] = 0
            return s
        items = data["items"]
        s.update(total=data["total"], mine=data["mine"], old=now - at > OLD_S,
                 ages=tuple((age_text(now - p["at"]), int(max(0, now - p["at"]) // 86400)) if p["at"] else ("?", 0)
                            for p in items[:SHOWN]))
        if items:
            i = self.shown_sel()
            p, private = items[i], bool(opt.get("private"))
            room = R - L - 4 - smooth_width("#%d" % p["num"], 7, 0.16)
            s.update(sel=i, card=dict(
                where="PRIVATE" if private else trim(ascii_only(p["repo"]) or "REPO", room, 7, 0.16),
                num="#%d" % p["num"], who="" if private else ascii_only(p["author"]),
                age=age_text(now - p["at"]) if p["at"] else "?",
                title=("S", ("TITLE HIDDEN",), 9) if private else self.title_lines(p["title"])))
        if now - arrived < ARRIVE_S:
            s.update(arrive=int(now - arrived), new=new)
        return s

# ---------------------------------------------------------------- drawing: a chalkboard and a ticket rail
BOARD, CHALK, CHALK2 = (24, 48, 38), (234, 240, 228), (142, 170, 150)
YELLOW, INK = (250, 214, 100), (48, 34, 26)

def board(cv):
    cv.rect(X0, 0, VIZ_W, H, BOARD)
    for i in range(70):                                        # chalk dust
        cv.blend(X0 + int(viz_rand(i, 11) * 119), int(viz_rand(i, 12) * 86), CHALK, 0.10 + 0.12 * viz_rand(i, 13))

def rail(cv, y=15):
    cv.rect(X0, y, VIZ_W, 3, (168, 176, 190))
    cv.rect(X0, y, VIZ_W, 1, (224, 230, 240))
    cv.rect(X0, y + 3, VIZ_W, 1, (60, 68, 80))

def ticket(cv, x, y, h, sway, color, label, chosen):
    """One order ticket hanging from the rail, its lower end swinging, with a torn edge."""
    w = 16
    pts = [(x, y), (x + w, y), (x + w + sway, y + h)]
    for k in range(1, 5):
        pts.append((x + w - k * 4 + sway, y + h - (2.5 if k % 2 else 0)))
    viz_poly(cv, [(px + 1.5, py + 1.5) for px, py in pts], (10, 22, 18), 0.7)
    viz_poly(cv, pts, color)
    cv.rect(x + 5, y - 4, 6, 6, (70, 76, 90))
    cv.rect(x + 6, y - 3, 4, 1, (180, 188, 200))
    off = int(round(sway * 0.5))
    csmooth(cv, label, y + 5, fit_size(label, 15, (8, 7)), INK, 0.17, x + 8 + off)
    for k in range(2 if h < 26 else 3):
        cv.rect(x + 3 + off, y + 16 + k * 3, 10 - k * 3, 1, viz_mix(color, INK, 0.5))
    if chosen:
        cv.polyline([(x + 4 + off, y + h + 3), (x + 8 + off, y + h + 1), (x + 12 + off, y + h + 3)], 1.6, YELLOW)

def age_color(days):
    return (240, 232, 204) if days < 1 else (250, 198, 74) if days < 3 else (244, 122, 92)

def bell(cv, x, y, swing):
    cv.dot(x + swing, y + 4, 4.0, YELLOW)
    cv.rect(int(x + swing) - 4, y + 4, 9, 4, YELLOW)
    cv.rect(int(x + swing) - 6, y + 8, 13, 2, YELLOW)
    cv.dot(x - swing, y + 11, 1.6, YELLOW)

def rail_view(cv, s):
    board(cv)
    t, total = s["t"], s["total"]
    draw_smooth(cv, "REVIEW", L, 3, 8, CHALK, 0.17)
    x = L + smooth_width("REVIEW", 8, 0.17) + 5
    draw_smooth(cv, str(min(total, 999)), x, 1, 12, YELLOW, 0.18)
    if s["arrive"] >= 0:
        bell(cv, 128, 1, (-2, 2)[s["arrive"] % 2] if s["arrive"] < 6 else 0)
        rsmooth(cv, "NEW!", 118, 3, 8, YELLOW, 0.18)
    elif s["err"] or s["old"]:
        word = s["err"] or "OLD"
        if smooth_width(word, 7, 0.16) > 56:
            word = {"NO CONNECTION": "NO LINK", "TOKEN REFUSED": "TOKEN?", "RATE LIMITED": "LIMITED"}.get(word, "ERROR")
        rsmooth(cv, word, R, 3, 7, (244, 150, 92), 0.16)
    elif s["mine"] is not None:
        mine = "MINE %s" % (s["mine"] if s["mine"] < 100 else "99+")
        rsmooth(cv, mine, R, 3, 8 if x + smooth_width(str(min(total, 999)), 12, 0.18) + 4
                <= R - smooth_width(mine, 8, 0.16) else 7, CHALK2, 0.16)
    rail(cv)
    n = len(s["ages"])
    more = total - (SLOTS - 1) if total > SLOTS else 0
    visible = min(n, SLOTS - 1 if more else SLOTS)             # GitHub may list fewer than it counts
    first = max(0, min(s["sel"] - visible + 1, n - visible))
    for k in range(visible):
        i = first + k
        label, days = s["ages"][i]
        chosen = i == s["sel"]
        x = 24 + k * 19
        if i in s["new"] and 0 <= s["arrive"] < 4:              # a new ticket slides in along the rail
            x -= (3 - s["arrive"]) * 15                        # from the left, where the newest hang
        sway = math.sin(t * 1.9 + i * 1.7) * 1.4
        ticket(cv, x, 19, 27 if chosen else 22, sway, age_color(days), label, chosen)
    if more:
        cv.rframe(118, 20, 20, 20, 3, CHALK2, 1.0)
        csmooth(cv, "+%d" % min(more, 99), 27, fit_size("+%d" % min(more, 99), 16, (8, 7)), CHALK, 0.17, 128)
    c = s["card"]
    cv.rect(X0 + 2, 51, VIZ_W - 4, 1, (70, 100, 84))
    draw_smooth(cv, c["where"], L, 54, 7, YELLOW, 0.16)
    rsmooth(cv, c["num"], R, 54, 7, YELLOW, 0.16)
    title = c["title"]
    if title[0] == "S":
        lines, size = title[1], title[2]
        for i, ln in enumerate(lines):
            draw_smooth(cv, ln, L, (64 if len(lines) == 1 else 63) + i * (size + 3), size, CHALK, 0.16)
    else:
        for i, rows in enumerate(title[1]):
            for dy, row in enumerate(rows):
                for dx, ch in enumerate(row[:R - L]):
                    if ch != "0":
                        cv.blend(L + dx, 62 + i * 12 + dy, CHALK, int(ch, 16) / 15.0)
    if title[0] == "S" and len(title[1]) == 1:
        foot = ("BY %s  " % c["who"] if c["who"] else "") + (c["age"] + " AGO" if c["age"] != "?" else "")
        draw_smooth(cv, trim(foot, R - L, 7), L, 77, 7, CHALK2, 0.15)

def empty_view(cv, s):
    board(cv)
    rail(cv)
    t = s["t"]
    for x in (34, 62, 90, 118):
        cv.rect(x, 11, 6, 7, (70, 76, 90))
    bell(cv, 80, 22, 0)
    csmooth(cv, "ALL CLEAR", 42, 13, CHALK, 0.17)
    csmooth(cv, "NOTHING TO REVIEW", 61, 8, CHALK2, 0.16)
    if s["mine"] is not None:
        csmooth(cv, "%d OF YOURS OPEN" % min(s["mine"], 999), 74, 7, YELLOW, 0.16)
    for i, (x, y) in enumerate(((40, 30), (120, 28), (55, 34), (108, 36))):      # chalk sparkles
        r = 2.0 + 1.5 * math.sin(t * 1.3 + i * 2.1)
        cv.polyline([(x - r, y), (x + r, y)], 1.0, CHALK)
        cv.polyline([(x, y - r), (x, y + r)], 1.0, CHALK)

def notice(cv, s, title, lines, color):
    board(cv)
    rail(cv)
    for k in range(3):
        ticket(cv, 46 + k * 26, 19, 21, math.sin(s["t"] * 1.9 + k * 2), (150, 170, 150), "?", False)
    csmooth(cv, title, 47, fit_size(title, R - L, (11, 10, 9, 8, 7), 0.17), color, 0.17)
    for i, ln in enumerate(lines):
        csmooth(cv, ln, 63 + i * 11, fit_size(ln, R - L, (8, 7)), CHALK2, 0.15)

def render(s):
    cv = Canvas()
    state = s["state"]
    if state == "setup":
        notice(cv, s, s["err"] or "ADD YOUR TOKEN", ["GITHUB TOKEN GOES IN", "THE STORE SETTINGS"], YELLOW)
    elif state == "loading":
        notice(cv, s, "LOADING" + "." * (s["t"] % 4), ["ASKING GITHUB"], CHALK)
    elif state == "error":
        hint = {"TOKEN REFUSED": "CHECK THE TOKEN", "NOT ALLOWED": "CHECK TOKEN RIGHTS"}.get(s["err"], "WILL TRY AGAIN")
        notice(cv, s, s["err"], [hint], (244, 150, 92))
    elif not s["card"]:
        empty_view(cv, s)
    else:
        rail_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (invented pull requests)
SAMPLE = (("web-shop", 482, "mira", "Fix cart total rounding", 2), ("api", 1210, "leo", "Add retry with backoff to uploads", 5),
          ("docs", 77, "june", "Update install guide for Windows", 26),
           ("mobile", 356, "arlo", "Dark mode for settings page", 50),
          ("api", 1187, "noor", "Cache user permissions per request", 80),
          ("infra", 93, "theo", "Speed up CI by caching modules", 130),
          ("web-shop", 455, "ivy", "Refactor checkout form validation", 200))
SAMPLE_NOW = 1_800_000_000

def sample_data(k=4, skip=0, mine=2):
    items = [dict(repo=r, num=n, author=a, title=t, at=SAMPLE_NOW - h * 3600) for r, n, a, t, h in SAMPLE[skip:skip + k]]
    return dict(total=k, items=items, mine=mine)

def sample_app(data, clock=None, **opt):
    clock = clock or {"t": SAMPLE_NOW}
    a = App(persist=False, now=lambda: clock["t"], mono=lambda: clock["t"], fetch=lambda o, t: data["v"],
            options=lambda: dict(DEFAULTS, token="ghp_" + "x" * 36, **opt))
    a.clock = clock
    return a

def previews():
    shots = []
    for name, data, sel in (("1_rail.png", sample_data(4, 1), 0), ("2_busy.png", sample_data(7), 3),
                            ("3_clear.png", sample_data(0), 0)):
        a = sample_app({"v": data})
        a.tick()
        a.sel, a.moved = sel, a.mono()
        shots.append((name, a.snapshot()))
    return shots

def demo():
    data = {"v": sample_data(3, 2)}
    a = sample_app(data)
    a.tick()
    a.sel, a.moved = 0, a.mono()
    out = []
    def shot(dt=0.5):
        out.append(dict(a.snapshot(), t=len(out) * 0.5))
        a.clock["t"] += dt
    for i in range(12):
        if i % 4 == 3:
            a.on_key("F13")
        shot()
    data["v"] = sample_data(5, 0)                              # two new ones arrive
    a.next = 0
    a.tick()
    for i in range(11):
        shot(1.0)
    data["v"] = sample_data(0)                                 # and at the end all are reviewed
    a.next = 0
    a.tick()
    for i in range(5):
        shot()
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    answer = {"total_count": 3, "incomplete_results": False, "items": [
        {"number": 5, "title": "Old one", "repository_url": "https://api.github.com/repos/o/alpha",
         "user": {"login": "a"}, "created_at": "2026-12-01T00:00:00Z"},
        {"number": 9, "title": "New\none", "repository_url": "https://api.github.com/repos/o/beta",
         "user": None, "created_at": "2026-12-03T00:00:00Z"}, {"bad": 1}]}
    total, items = parse(answer)
    check("parse", (total, [(p["repo"], p["num"], p["title"]) for p in items]),
          (3, [("beta", 9, "New one"), ("alpha", 5, "Old one")]))
    for bad in (None, {}, {"message": "Bad credentials"}, {"total_count": "1", "items": []}):
        try:
            parse(bad)
            check("bad answer", "accepted", bad)
        except ValueError:
            pass
    check("queries", queries(DEFAULTS), ("is:open is:pr archived:false review-requested:@me draft:false",
                                         "is:open is:pr archived:false author:@me"))
    check("direct", queries({"direct": True, "drafts": True, "mine": False}),
          ("is:open is:pr archived:false user-review-requested:@me", ""))
    urls = []
    def get(url, token):
        urls.append(url)
        return answer
    check("fetch", fetch_all(DEFAULTS, "t", get)["mine"], 3)
    check("only the GitHub search", all(u.startswith(API) for u in urls), True)
    check("token shape", (clean_token(" ghp_" + "a" * 36 + " "), clean_token("x y"), clean_token("a\r\nb" * 9)),
          ("ghp_" + "a" * 36, "", ""))
    check("401", str(error_of(401, {}, 0)), "TOKEN REFUSED")
    e = error_of(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1300"}, 1000)
    check("rate", (str(e), e.wait), ("RATE LIMITED", 300))
    check("403", str(error_of(403, {}, 0)), "NOT ALLOWED")
    check("no redirect", NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere"), None)
    check("ages", (age_text(120), age_text(7200), age_text(200000)), ("2M", "2H", "2D"))
    data = {"v": sample_data(3, 1)}
    a = sample_app(data)
    a.tick()
    s = a.snapshot()
    check("ok", (s["total"], s["sel"], s["arrive"], s["card"]["num"]), (3, 0, -1, "#1210"))
    check("token never in a snapshot", "ghp_" in repr(s), False)
    a.on_key("F14")
    check("previous wraps", a.snapshot()["sel"], 2)
    a.clock["t"] += HOLD_S + 1
    check("then turns", a.snapshot()["sel"], 0)
    data["v"] = sample_data(4, 0)
    a.next = 0
    a.tick()
    s = a.snapshot()
    check("arrival", (s["new"], s["arrive"], s["card"]["num"]), ((0,), 0, "#482"))
    swap = {"v": sample_data(3, 1)}
    b = sample_app(swap)
    b.tick()
    swap["v"], b.next = sample_data(3, 2), 0                   # one reviewed, another requested: same total
    b.tick()
    check("one in, one out", (b.snapshot()["arrive"], b.snapshot()["new"]), (0, (2,)))
    short = dict(sample_data(2), total=40)
    b = sample_app({"v": short})
    b.tick()
    render(b.snapshot())                                       # fewer listed than counted must still draw
    for bad in ({"total_count": 3, "items": []}, {"total_count": 0, "items": [], "incomplete_results": True}):
        try:
            parse(bad)
            check("no false all clear", "accepted", bad)
        except ValueError:
            pass
    check("long waits", (age_text(99 * 86400), age_text(400 * 86400), age_text(4000 * 86400)), ("99D", "57W", "10Y"))
    def boom(o, t):
        raise ApiError("RATE LIMITED", 600)
    a.fetch, a.next = boom, 0
    a.tick()
    s = a.snapshot()
    check("kept on error", (s["total"], s["err"], a.next - a.now()), (4, "RATE LIMITED", 600))
    a.on_key("F15")
    check("a limit is waited out", a.next > a.now(), True)
    p = sample_app({"v": sample_data(2)}, private=True)
    p.tick()
    s = p.snapshot()
    check("private", (s["card"]["where"], s["card"]["who"], s["card"]["title"][1]), ("PRIVATE", "", ("TITLE HIDDEN",)))
    empty = App(persist=False)
    check("loading", empty.snapshot()["state"], "loading")
    empty.tick()
    check("setup", empty.snapshot()["state"], "setup")
    class Font:
        def width(self, s): return len(s) * 11
        def raster(self, s): return ("f" * min(256, len(s) * 11),) * 15
    f = App(persist=False, text=Font())
    got = f.title_lines("\u4fee\u6b63\u8cfc\u7269\u8eca\u91d1\u984d" * 6)
    check("cjk title", (got[0], len(got[1]), all(len(r[0]) <= R - L for r in got[1])), ("R", 2, True))
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    base = empty.snapshot()
    shots += [dict(base, state="loading"), dict(base, state="error", err="TOKEN REFUSED"), dict(base, err="TOKEN LOOKS WRONG"),
              dict(previews()[1][1], card=dict(previews()[1][1]["card"], title=got), total=500, err="NO CONNECTION")]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("prwatch sim:", "ok" if ok else "FAILED")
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
# F11 and F12 are chord keys only for an app whose table has "INS+F11" / "INS+F12" (audiodev): everywhere else INS+F12
# is not taken by the layer, so F12 keeps quitting exactly as before.
INS_FN = {"INS+F11": (0x7A, "F11"), "INS+F12": (0x7B, "F12")}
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
        self.names = dict(INS_NAMES)
        self.names.update({vk: n for c, (vk, n) in INS_FN.items() if c in table})
    def key_down(self, vk, mods=False):
        if vk == INS_VK:
            if self.down:
                return True, None, False                       # INS auto-repeat
            if mods:
                return False, None, False                      # Ctrl/Shift/Alt+Ins (copy, paste ...) are left alone
            self.down, self.used = True, False
            return True, None, False
        if self.down and vk in self.names and not mods:
            fresh = vk not in self.held
            self.held.add(vk)
            self.used = True
            return True, self.table.get("INS+" + self.names[vk]), fresh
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
    # F11 / F12 are chord keys only when the table names them: INS+F12 is then taken (never quits), F12 alone is not
    want(L.names, INS_NAMES, "an app without INS+F11/F12 chords has the old key set")
    want(L.key_down(INS_VK), (True, None, False), "INS down (no Fn chords)")
    want(L.key_down(0x7B), (False, None, False), "INS+F12 is left to the F12 quit when the app has no such chord")
    want(L.key_down(0x7A), (False, None, False), "INS+F11 is left alone when the app has no such chord")
    L.key_up(INS_VK)
    F = InsLayer({"INS+F11": "A", "INS+F12": "B", "INS+ESC": "QUIT"})
    want(F.key_down(0x7B), (False, None, False), "F12 alone is not taken by the layer (it quits)")
    F.key_down(INS_VK)
    want(F.key_down(0x7A), (True, "A", True), "INS+F11")
    want(F.key_down(0x7B), (True, "B", True), "INS+F12 is taken and named")
    want(F.key_down(0x7B), (True, "B", False), "INS+F12 repeat")
    want(F.key_up(0x7B), (True, None, False), "F12 up after INS+F12 is swallowed")
    want(F.key_up(INS_VK), (True, None, True), "INS up after Fn chords")
    want(F.key_down(0x7B), (False, None, False), "F12 alone again")
    G = InsLayer({"INS+F11": "A"})
    G.key_down(INS_VK)
    want((G.key_down(0x7A)[1], G.key_down(0x7B)), ("A", (False, None, False)), "only the chords the table names")
    want(F.names.keys() - INS_NAMES.keys(), {0x7A, 0x7B}, "layer names")
    own_t = ins_table(keys, own)
    OL = InsLayer(own_t)
    OL.key_down(INS_VK)
    for fk, vk in (("INS+F11", 0x7A), ("INS+F12", 0x7B)):
        if fk in own_t:
            want(OL.key_down(vk)[:2], (True, own_t[fk]), "this app's " + fk)
    return ok

def start_hook(swallow, repeat=(), watch=None, ins=None, quit_key=True):
    """Swallow only the keys in `swallow` (vk -> name) and queue their names; every other key passes through untouched.
    F12 or Ctrl+Alt+Q quits. While Ctrl or Alt is held nothing is swallowed, so shortcuts keep working everywhere.
    `watch(vk)`, if given, is called for every key press (not for auto-repeat) and must return at once.
    `ins` (from ins_table) turns INS chords into the app's own key names; see InsLayer. `ins=None` (an app with no keys at
    all) creates no INS layer: INS and every other key pass through untouched; only F12 and Ctrl+Alt+Q act."""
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
    layer = InsLayer(ins) if ins is not None else None         # an app without keys has no INS layer: INS types as usual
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
                    take, name, fresh = layer.key_down(vk, bool(ctrl or alt or shift)) if layer else (False, None, False)
                    if take:                                           # INS and INS chords are not typing: no watch(vk)
                        hand_on(name, fresh)
                        return 1
                    if watch is not None and vk not in seen:
                        seen.add(vk)
                        watch(vk)
                    if vk == 0x51 and ctrl and alt:
                        quit_flag.set()                                # Ctrl+Alt+Q, passed on
                    elif ((vk == 0x7B and quit_key) or vk in swallow) and not ctrl and not alt and \
                            (0x70 <= vk <= 0x87 or not typing_paused.is_set()):
                        if vk not in held or vk in repeat:
                            if vk == 0x7B and quit_key:
                                quit_flag.set()                        # F12
                            else:
                                keys_q.put(swallow[vk])                # the main loop handles it: keep the hook fast
                        held.add(vk)
                        return 1
                elif wparam in (0x101, 0x105):                         # key up
                    seen.discard(vk)
                    take, name, fresh = layer.key_up(vk) if layer else (False, None, False)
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

def demo_frames():
    """The snapshots of the app's demo(), or [] without one. demo() takes no parameters: a helper that happens to be
    called demo but needs or accepts arguments is not it."""
    f = globals().get("demo")
    c = getattr(f, "__code__", None)
    if c is None or c.co_argcount or c.co_kwonlyargcount or c.co_flags & 0x0C:         # 0x0C: *args / **kwargs
        return []
    return list(f())

def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--preview", metavar="DIR", help="write PNGs of sample screens to DIR and exit (no keyboard needed)")
    ap.add_argument("--sim", action="store_true", help="run the built-in logic checks and exit")
    ap.add_argument("--demo", metavar="DIR", help="write the frames of demo() as PNGs to DIR (nothing without one) and exit")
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
    if a.demo:
        for i, s in enumerate(demo_frames()):
            os.makedirs(a.demo, exist_ok=True)
            render(s).save_png(os.path.join(a.demo, "demo_%02d.png" % i), 2)
        return
    app = App()
    frame = os.path.join(tempfile.mkdtemp(prefix="azoth_%s_" % APP), "frame.bmp")
    link = Link()
    app.start()
    if not a.selftest:
        keyless = not KEYS and not globals().get("INS_KEYS")          # no keys: no INS layer, F12 / Ctrl+Alt+Q only
        quit_key = globals().get("QUIT_KEY", True)                    # False: F12 stays with the other programs
        start_hook(KEYS, REPEAT, globals().get("watch_key"),
                   None if keyless else ins_table(KEYS, globals().get("INS_KEYS")), quit_key)
        how = ["F12"] * quit_key + ["INS+Esc"] * (not keyless) + ["Ctrl+Alt+Q"]
        print("Running. %s quits." % (", ".join(how[:-1]) + " or " + how[-1] if how[1:] else how[0]))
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
