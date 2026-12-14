"""ROG AZOTH II Street Walk.

Drops you at a random place in Google Street View and walks slowly forward on its own: a step every few seconds, now
and then a turn at a corner, a look around, and after a few minutes a jump to somewhere else. No keys at all.
It needs no API key: a real Edge or Chrome runs hidden, opens the ordinary Google Maps page, presses the arrow keys in
it and sends small screenshots of the picture to the keyboard. Sign in to your own Google account once with the
"show window" switch on the store page (the sign-in is kept in a profile folder inside the app's data folder).
Automated use of the Google Maps website is outside Google's terms of service, can break whenever Google changes the
page, and may bring up a "verify you are not a robot" page (the app then pauses and asks for the window).
Keys: none. Nothing is swallowed and INS is not touched; F12 or Ctrl+Alt+Q quits.
Where the places come from: a built-in list of cities with Street View coverage in 24 regions (the store page sets how
likely each region is), or one start place of your own (a name, looked up once on OpenStreetMap Nominatim, or lat,lon).
Needs Windows + Edge or Chrome + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, collections, json, math, os, queue, random, re, shutil, struct, subprocess, sys, tempfile, threading, time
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
APP = "streetwalk"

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
# ---------------------------------------------------------------- a browser driven over the DevTools protocol (parts/cdp.py)
# Edge or Chrome is started as a child process and driven through its DevTools endpoint on 127.0.0.1 (never any other
# address): a hand-written WebSocket client, then Browser.goto / key / hold / click / eval / screenshot / inject_css.
# Everything here may raise (CdpError and its children, OSError): the app wraps calls in try/except and restarts the
# browser with a back-off. Nothing is ever deleted: the profile folder belongs to the app.
# If the parent process dies the browser must not stay behind: on Linux the child gets PR_SET_PDEATHSIG, on Windows it is
# put in a job object that kills it when the parent's handle closes; elsewhere atexit and stop() are all there is.
import socket as _socket, base64 as _b64, hashlib as _hashlib, random as _random, re as _re, shutil as _shutil
import atexit as _atexit, weakref as _weakref, http.client as _httpc

CDP_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"        # fixed by RFC 6455
CDP_MAX_MESSAGE = 64 << 20                               # a screenshot is ~300 KB; refuse absurd frames
CDP_KEYS = {"ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}   # key and code names -> virtual key

class CdpError(Exception):
    """Anything that went wrong while talking to the browser."""

class CdpTimeout(CdpError):
    """The browser did not answer in time (a hung page)."""

class CdpClosed(CdpError):
    """The connection or the browser is gone."""

class WebSocket:
    """A minimal client: text frames in and out, fragmentation, ping/pong, close, large payloads, deadlines."""
    def __init__(self):
        self.sock, self.buf, self.closed, self._partial = None, b"", False, False
    def connect(self, host, port, path, timeout=10.0):
        s = _socket.create_connection((host, port), timeout)
        self.sock = s
        key = _b64.b64encode(bytes(_random.getrandbits(8) for _ in range(16))).decode()
        s.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key)).encode())
        data = b""
        deadline = time.time() + timeout
        while b"\r\n\r\n" not in data:
            if len(data) > 65536:
                raise CdpError("handshake answer too long")
            s.settimeout(max(0.05, deadline - time.time()))
            chunk = s.recv(4096)
            if not chunk:
                raise CdpClosed("closed during the handshake")
            data += chunk
        head, _, self.buf = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        if len(lines[0].split()) < 2 or lines[0].split()[1] != "101":
            raise CdpError("WebSocket upgrade refused: " + lines[0][:80])
        hdr = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            hdr[k.strip().lower()] = v.strip()
        want = _b64.b64encode(_hashlib.sha1((key + CDP_GUID).encode()).digest()).decode()
        if hdr.get("sec-websocket-accept") != want:
            raise CdpError("bad Sec-WebSocket-Accept")
    def _frame(self, opcode, payload):
        n = len(payload)
        head = bytes((0x80 | opcode,))
        if n < 126:
            head += bytes((0x80 | n,))
        elif n < 65536:
            head += bytes((0x80 | 126,)) + struct.pack(">H", n)
        else:
            head += bytes((0x80 | 127,)) + struct.pack(">Q", n)
        mask = bytes(_random.getrandbits(8) for _ in range(4))
        if n:
            x = int.from_bytes(payload, "little") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "little")
            payload = x.to_bytes(n, "little")
        return head + mask + payload
    def send(self, text):
        if self.closed or self.sock is None:
            raise CdpClosed("not connected")
        try:
            self.sock.settimeout(15.0)
            self.sock.sendall(self._frame(1, text.encode("utf-8")))
        except OSError as e:
            self.closed = True
            raise CdpClosed("send failed: %s" % e)
    def _need(self, n, deadline):
        while len(self.buf) < n:
            left = deadline - time.time()
            if left <= 0:
                raise CdpTimeout("no answer")
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(max(65536, n - len(self.buf)))
            except _socket.timeout:
                raise CdpTimeout("no answer")
            except OSError as e:
                self.closed = True
                raise CdpClosed("receive failed: %s" % e)
            if not chunk:
                self.closed = True
                raise CdpClosed("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def recv(self, timeout):
        """The next complete text message (fragments joined, pings answered), within `timeout` seconds."""
        deadline = time.time() + timeout
        try:
            return self._message(deadline)
        except CdpTimeout:
            if self._partial:                                          # half a frame was consumed: the stream is lost
                self.closed = True
                raise CdpClosed("timed out inside a message")
            raise
    def _message(self, deadline):
        parts, total = [], 0
        while True:
            self._partial = bool(parts)
            b0, b1 = self._need(2, deadline)
            self._partial = True
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._need(2, deadline))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._need(8, deadline))[0]
            if n > CDP_MAX_MESSAGE:
                self.closed = True
                raise CdpError("message too large")
            mask = self._need(4, deadline) if b1 & 0x80 else b""
            data = self._need(n, deadline) if n else b""
            if mask and n:
                data = (int.from_bytes(data, "little") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "little")
                        ).to_bytes(n, "little")
            if op == 8:                                                # close
                self.closed = True
                try:
                    self.sock.sendall(self._frame(8, data[:2]))
                except OSError:
                    pass
                raise CdpClosed("closed by the browser")
            if op == 9:                                                # ping -> pong with the same payload
                try:
                    self.sock.sendall(self._frame(10, data))
                except OSError:
                    self.closed = True
                    raise CdpClosed("pong failed")
                continue
            if op == 10:
                continue
            if op in (1, 2, 0):                                        # text, binary, continuation
                parts.append(data)
                total += len(data)
                if total > CDP_MAX_MESSAGE:
                    self.closed = True
                    raise CdpError("message too large")
                if fin:
                    self._partial = False
                    return b"".join(parts).decode("utf-8", "replace")
            self._partial = bool(parts)
    def close(self):
        s, self.sock, self.closed = self.sock, None, True
        if s is not None:
            try:
                s.sendall(self._frame(8, struct.pack(">H", 1000)))
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

class CdpConnection:
    """One WebSocket to one DevTools target: call(method, params) -> result. Only one request is in flight at a time;
    replies are matched by id, events are ignored (except the two that say the page is gone) and stale replies of
    requests that timed out are dropped."""
    def __init__(self, host, port, path, timeout=10.0):
        self.ws, self.lock, self.next_id, self.gone = WebSocket(), threading.Lock(), 0, ""
        self.ws.connect(host, port, path, timeout)
    def call(self, method, params=None, timeout=15.0):
        with self.lock:
            if self.ws.closed:
                raise CdpClosed("connection closed")
            self.next_id += 1
            mid = self.next_id
            self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            deadline = time.time() + timeout
            while True:
                try:
                    msg = json.loads(self.ws.recv(max(0.01, deadline - time.time())))
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("id") == mid:
                    if "error" in msg:
                        e = msg["error"] if isinstance(msg["error"], dict) else {}
                        raise CdpError("%s: %s" % (method, e.get("message", msg["error"])))
                    r = msg.get("result")
                    return r if isinstance(r, dict) else {}
                if msg.get("method") in ("Inspector.targetCrashed", "Inspector.detached"):
                    self.gone = msg["method"]
                    raise CdpClosed("the page is gone (%s)" % self.gone)
    def close(self):
        self.ws.close()

def find_browser(prefer="auto"):
    """Path of Edge or Chrome, or None. prefer: "auto" (Edge first: it comes with Windows), "edge" or "chrome"; the other
    one is the fallback. AZOTH_BROWSER (a path) wins, for tests."""
    env = os.environ.get("AZOTH_BROWSER")
    if env:
        if os.path.isdir(env):
            env = os.path.join(env, "chrome")
        if os.path.isfile(env):
            return env
    found = {"edge": [], "chrome": []}
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        roots = [r for r in roots if r] or [r"C:\Program Files", r"C:\Program Files (x86)"]
        for r in roots:
            found["edge"].append(os.path.join(r, "Microsoft", "Edge", "Application", "msedge.exe"))
            found["chrome"].append(os.path.join(r, "Google", "Chrome", "Application", "chrome.exe"))
    else:
        for name in ("microsoft-edge", "microsoft-edge-stable"):
            found["edge"].append(_shutil.which(name) or "")
        found["edge"].append("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
            found["chrome"].append(_shutil.which(name) or "")
        found["chrome"].append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    order = ["chrome", "edge"] if prefer == "chrome" else ["edge", "chrome"]
    for kind in order:
        for p in found[kind]:
            if p and os.path.isfile(p):
                return p
    return None

_cdp_live = _weakref.WeakSet()

def _cdp_cleanup():
    for b in list(_cdp_live):
        try:
            b.stop()
        except Exception:
            pass
_atexit.register(_cdp_cleanup)

def _cdp_job():
    """Windows only: a job object that kills its processes when our handle closes (i.e. when we die). None elsewhere."""
    if os.name != "nt":
        return None
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        job = k.CreateJobObjectW(None, None)
        if not job:
            return None
        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wt.DWORD), ("c", ctypes.c_size_t),
                        ("d", ctypes.c_size_t), ("e", wt.DWORD), ("f", ctypes.c_size_t), ("g", wt.DWORD), ("h", wt.DWORD)]
        class Io(ctypes.Structure):
            _fields_ = [("x%d" % i, ctypes.c_uint64) for i in range(6)]
        class Ext(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", Io), ("p", ctypes.c_size_t), ("j", ctypes.c_size_t),
                        ("pm", ctypes.c_size_t), ("pk", ctypes.c_size_t)]
        info = Ext()
        info.basic.flags = 0x2000                                  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        if not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return (k, job)
    except Exception:
        return None

def _cdp_pdeathsig():
    """preexec_fn on Linux: the child gets SIGKILL when the parent dies."""
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, 9)       # PR_SET_PDEATHSIG, SIGKILL
    except Exception:
        pass

class Browser:
    """Edge or Chrome on a profile folder, driven over DevTools. See the module comment for what may raise."""
    def __init__(self, path=None, prefer="auto"):
        self.path = path or find_browser(prefer)
        self.proc, self.cdp, self.port, self.profile = None, None, 0, ""
        self.size, self.visible, self._job, self._stopped = (960, 540), False, None, True
        self.browser_ws = ""
        _cdp_live.add(self)
    def start(self, profile_dir, visible=False, url="about:blank", size=(960, 540), extra_args=(), gpu=False, timeout=25.0):
        """Launch and attach. gpu=False adds --disable-gpu (stable headless); gpu=True lets the browser use the GPU."""
        if not self.path:
            raise CdpError("no browser found")
        self.stop()
        os.makedirs(profile_dir, exist_ok=True)
        self.profile, self.size, self.visible, self._stopped = profile_dir, tuple(size), bool(visible), False
        stale = os.path.join(profile_dir, "DevToolsActivePort")
        try:
            os.remove(stale)                                       # a leftover from a crash would name a dead port
        except OSError:
            pass
        args = [self.path, "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                "--user-data-dir=" + profile_dir, "--window-size=%d,%d" % self.size, "--no-first-run",
                "--no-default-browser-check", "--mute-audio", "--disable-extensions", "--lang=en-US",
                "--hide-scrollbars", "--disable-infobars", "--disable-features=Translate"]
        if not gpu:
            args.append("--disable-gpu")
        if not visible:
            args.append("--headless=new")
        args += list(extra_args) + [url]
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kw["creationflags"] = 0 if visible else 0x08000000     # CREATE_NO_WINDOW for headless
        else:
            kw["start_new_session"] = True                         # its own process group: stop() can kill the tree
            if sys.platform.startswith("linux"):
                kw["preexec_fn"] = _cdp_pdeathsig
        self.proc = subprocess.Popen(args, **kw)
        self._job = _cdp_job()
        if self._job:
            try:
                self._job[0].OpenProcess.restype = ctypes.c_void_p
                h = self._job[0].OpenProcess(0x1F0FFF, False, self.proc.pid)
                self._job[0].AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                if h:
                    self._job[0].AssignProcessToJobObject(self._job[1], ctypes.c_void_p(h))
                    self._job[0].CloseHandle.argtypes = [ctypes.c_void_p]
                    self._job[0].CloseHandle(ctypes.c_void_p(h))
            except Exception:
                pass
        try:
            self._attach(stale, timeout)
        except BaseException:
            self.stop()
            raise
    def _attach(self, port_file, timeout):
        deadline = time.time() + timeout
        port = 0
        while port == 0:
            if self.proc.poll() is not None:
                raise CdpError("the browser exited at once (code %s)" % self.proc.returncode)
            if time.time() > deadline:
                raise CdpTimeout("the browser did not open its DevTools port")
            try:
                with open(port_file, encoding="utf-8") as f:
                    lines = f.read().split("\n")
                if len(lines) >= 2 and lines[0].strip().isdigit() and lines[1].strip():
                    port = int(lines[0].strip())
                    self.browser_ws = lines[1].strip()
            except OSError:
                pass
            if port == 0:
                time.sleep(0.1)
        self.port = port
        page = None
        while page is None:
            try:
                for t in self._http("GET", "/json/list"):
                    if (t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                            and not t.get("url", "").startswith("devtools:")):
                        page = t
                        break
                if page is None:
                    try:
                        page = self._http("PUT", "/json/new?about:blank")
                    except CdpError:
                        pass
            except CdpError:
                pass
            if page is None:
                if self.proc.poll() is not None or time.time() > deadline:
                    raise CdpError("no page to attach to")
                time.sleep(0.15)
        m = _re.match(r"wss?://[^/]+(/.*)$", page["webSocketDebuggerUrl"])
        if not m:
            raise CdpError("odd DevTools address")
        self.cdp = CdpConnection("127.0.0.1", port, m.group(1), 10.0)
        self.cdp.call("Inspector.enable")
        self.cdp.call("Page.enable")
        try:                                                       # a headless browser tells sites it is "HeadlessChrome"
            ua = self.cdp.call("Browser.getVersion")["userAgent"]
            if "Headless" in ua:
                self.cdp.call("Emulation.setUserAgentOverride", {"userAgent": ua.replace("HeadlessChrome", "Chrome")})
        except CdpError:
            pass
        if not self.visible:                                       # a fixed, known viewport (a real window keeps its own)
            self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": self.size[0], "height": self.size[1],
                                                                 "deviceScaleFactor": 1, "mobile": False})
    def _http(self, method, path, timeout=5.0):
        c = _httpc.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path)
            r = c.getresponse()
            body = r.read(4 << 20)
            if r.status != 200:
                raise CdpError("DevTools HTTP %s" % r.status)
            return json.loads(body.decode("utf-8", "replace"))
        except (OSError, ValueError, _httpc.HTTPException) as e:
            raise CdpError("DevTools HTTP failed: %s" % e)
        finally:
            c.close()
    def _target(self):
        """The page's entry in /json/list: its url and title, answered by the browser process even when the page hangs."""
        for t in self._http("GET", "/json/list"):
            if t.get("type") == "page" and not t.get("url", "").startswith("devtools:"):
                return t
        raise CdpClosed("the page is gone")
    def _c(self):
        if self.cdp is None or self._stopped:
            raise CdpClosed("the browser is not running")
        return self.cdp
    # ---- the page
    def goto(self, url, timeout=20.0):
        r = self._c().call("Page.navigate", {"url": url}, timeout)
        if r.get("errorText"):
            raise CdpError("navigate: " + str(r["errorText"]))
    def key(self, name, down_ms=60):
        """Press and release an arrow key (ArrowUp / ArrowDown / ArrowLeft / ArrowRight), down for down_ms milliseconds."""
        self._key_event("rawKeyDown", name, False)
        time.sleep(max(0, down_ms) / 1000.0)
        self._key_event("keyUp", name, False)
    def hold(self, name, ms):
        """Keep a key down for ms milliseconds, with auto-repeat key-downs every 40 ms like a real keyboard."""
        self._key_event("rawKeyDown", name, False)
        end = time.time() + max(0, ms) / 1000.0
        while True:
            left = end - time.time()
            if left <= 0:
                break
            time.sleep(min(0.04, left))
            if end - time.time() > 0.02:
                self._key_event("rawKeyDown", name, True)
        self._key_event("keyUp", name, False)
    def _key_event(self, kind, name, repeat):
        vk = CDP_KEYS.get(name)
        if vk is None:
            raise CdpError("unknown key " + str(name))
        self._c().call("Input.dispatchKeyEvent", {
            "type": kind, "key": name, "code": name, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
            "autoRepeat": bool(repeat), "location": 0, "modifiers": 0}, 10.0)
    def click(self, x, y):
        c = self._c()
        base = {"x": x, "y": y, "button": "left", "clickCount": 1}
        c.call("Input.dispatchMouseEvent", dict(base, type="mouseMoved", button="none", clickCount=0), 10.0)
        c.call("Input.dispatchMouseEvent", dict(base, type="mousePressed"), 10.0)
        c.call("Input.dispatchMouseEvent", dict(base, type="mouseReleased"), 10.0)
    def eval(self, js, timeout=10.0):
        r = self._c().call("Runtime.evaluate", {"expression": js, "returnByValue": True}, timeout)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise CdpError("script error: " + str((d.get("exception") or {}).get("description") or d.get("text")))
        return (r.get("result") or {}).get("value")
    def url(self):
        return str(self._target().get("url", ""))
    def title(self):
        return str(self._target().get("title", ""))
    def text(self, limit=4000):
        """The visible text of the page (document.body.innerText), cut to `limit` characters."""
        v = self.eval("(document.body ? document.body.innerText : '').slice(0, %d)" % int(limit), 8.0)
        return v if isinstance(v, str) else ""
    def viewport(self):
        v = self.eval("[window.innerWidth, window.innerHeight]", 5.0)
        return (int(v[0]), int(v[1])) if isinstance(v, list) and len(v) == 2 else self.size
    def screenshot(self, w, h, quality=60, clip=None):
        """JPEG bytes of the page scaled to w x h (about: the scale is w / the clipped width). clip = (x, y, width, height)
        in page pixels, default the whole viewport."""
        if clip is None:
            vw, vh = self.viewport()
            clip = (0, 0, vw, vh)
        cx, cy, cw, ch = clip
        scale = max(0.05, float(w) / max(1, cw))
        r = self._c().call("Page.captureScreenshot", {
            "format": "jpeg", "quality": int(quality), "fromSurface": True, "captureBeyondViewport": False,
            "clip": {"x": cx, "y": cy, "width": cw, "height": ch, "scale": scale}}, 20.0)
        return _b64.b64decode(r.get("data", ""))
    def inject_css(self, css):
        """Add a <style> to every page that loads from now on, and to the one on show."""
        js = ("(function(){var s=document.createElement('style');s.textContent=%s;"
              "(document.head||document.documentElement).appendChild(s);})();" % json.dumps(css))
        c = self._c()
        c.call("Page.addScriptToEvaluateOnNewDocument", {"source": "document.addEventListener('DOMContentLoaded',function(){"
               + js + "});" + js}, 10.0)
        try:
            self.eval(js, 5.0)
        except CdpError:
            pass
    # ---- life
    def alive(self, deep=False):
        """False when the process has exited, the connection is closed or the page crashed. deep=True also asks the page."""
        if self._stopped or self.proc is None or self.proc.poll() is not None or self.cdp is None:
            return False
        if self.cdp.ws.closed or self.cdp.gone:
            return False
        if deep:
            try:
                return self.eval("1", 3.0) == 1
            except CdpError:
                return False
        return True
    def stop(self):
        """Close the browser (politely first, so the profile is saved), then kill whatever is left. Safe to call twice."""
        if self._stopped and self.proc is None:
            return
        self._stopped = True
        proc, cdp, self.proc, self.cdp = self.proc, self.cdp, None, None
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
        if proc is None:
            return
        try:
            if proc.poll() is None and self.browser_ws:
                m = _re.match(r"(/.*)$", self.browser_ws)
                if m and self.port:
                    b = CdpConnection("127.0.0.1", self.port, m.group(1), 2.0)
                    try:
                        b.call("Browser.close", {}, 2.0)
                    except CdpError:
                        pass
                    b.close()
                    t0 = time.time()
                    while proc.poll() is None and time.time() - t0 < 4.0:
                        time.sleep(0.05)
        except Exception:
            pass
        self._kill(proc)
        if self._job:
            try:
                self._job[0].CloseHandle.argtypes = [ctypes.c_void_p]
                self._job[0].CloseHandle(self._job[1])
            except Exception:
                pass
            self._job = None
    @staticmethod
    def _kill(proc):
        """Terminate the process and everything it started."""
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=0x08000000, timeout=10)
            else:
                import signal as _signal
                try:
                    os.killpg(proc.pid, _signal.SIGTERM)
                except OSError:
                    pass
                for _ in range(20):
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                try:
                    os.killpg(proc.pid, _signal.SIGKILL)               # stragglers (renderers outlive a dead parent briefly)
                except OSError:
                    pass
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass

# ---------------------------------------------------------------- the app
KEYS = {}                              # no keys at all: the kit then installs no INS layer either
REPEAT = ()
ACCENT = SYS_CYAN
FW, FH = X1 - X0 + 1, H                # the picture covers the safe area, full height
VIEW = (960, 540)                      # the hidden browser's viewport (16:9)
# The part of the page that is sent to the keyboard: the middle of the viewport, which cuts away the search box, layer
# buttons and footer of Google Maps; the aspect is 119:86 like the screen so "fill" crops nothing more.
CLIP = (134, 20, 692, 500)
SHOT = (238, 172)                      # screenshot size: twice the screen's, so the JPEG decoder can halve it
SHOT_EVERY = 0.55                      # seconds between screenshots (the screen takes ~1.8 frames a second anyway)
SHOT_QUALITY = 55
FRESH_S = 25                           # a picture older than this is not shown any more
INTRO_S, OPTS_S = 6.0, 4.0
VEIL = 0.6
# --- walking. Every number here is a guess that cannot be checked without the real Google page.
DEG_PER_S = 60.0                       # UNVERIFIED: how fast Street View turns while an arrow key is held (degrees / second)
SPEEDS = {"slow": 6.0, "normal": 4.0, "fast": 2.5}          # seconds between forward steps
TURN_RATES = {"low": 0.15, "normal": 0.30, "high": 0.50}    # chance of turning before a step
JITTER = 0.25                          # every wait is the nominal time x (1 +- 25 %)
PRESS_MS, SETTLE_S = 80, 1.2           # how long ArrowUp is held, and how long to wait before reading the new URL
SMALL_TURN, CORNER, CORNER_SHARE = (20, 45), 90, 0.25       # degrees; a quarter of the turns are corners
LOOK_EVERY, LOOK_DEG, LOOK_CHUNK = (8, 15), (60, 120), 30   # a look around every 8-15 steps, in pieces of 30 degrees
BLOCK_TURN, BLOCK_LIMIT = (90, 180), 3                      # after a blocked step turn this much; 3 in a row: jump
LOAD_S, POLL_S, VERIFY_POLL_S, OFFLINE_S = 20.0, 0.5, 3.0, 15.0
HOP_MAX = 60
OPTION_DEFAULTS = None                 # filled below, once the regions are known
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")
NOMINATIM = "https://nominatim.openstreetmap.org/search?q=%s&format=jsonv2&limit=1"
AGENT = "azoth-streetwalk/1.0 (ROG AZOTH II keyboard app; one lookup of a start place the user typed)"
# Opened in the visible window for the one-time sign-in (UNVERIFIED address; Google may redirect it).
SIGNIN_URL = "https://accounts.google.com/ServiceLogin?service=local&continue=https%3A%2F%2Fwww.google.com%2Fmaps"
# UNVERIFIED GUESSES at the parts of the Google Maps page that sit on top of the picture; they are hidden by injected CSS
# and the screenshot is cropped (CLIP) as a second line of defence. Google renames these things from time to time.
HIDE_SELECTORS = [
    "#searchbox", "#omnibox-container", ".searchbox-container", "#minimap", ".minimap", "#layer-switcher",
    "#zoom", ".widget-zoom", "#compass", ".compass", "#watermark", "#scene-footer", ".scene-footer", "#fineprint",
    "#titlecard", ".widget-titlecard", "#image-header", "#runway-expand-button", "#assistive-chips", "#vasquette",
    ".app-viewcard-strip", "#minimap-container", "header", "footer", "[aria-label*='Report a problem']",
]
HIDE_CSS = (", ".join(HIDE_SELECTORS) + " { display: none !important; }\n"
            "html, body { overflow: hidden !important; cursor: none !important; }")
VERIFY_WORDS = ("unusual traffic", "not a robot", "captcha", "verify it's you", "verify it’s you")
NOPANO_WORDS = ("no imagery", "street view is not available", "streetview is not available", "no street view")

# ---------------------------------------------------------------- the places
# region id: (default weight, [(label, latitude, longitude, radius in km), ...]). Cities with Street View coverage; the
# radius keeps the random point inside the dense part of the city (a point with no road nearby just gets "no imagery").
REGIONS = {
    "japan": (5, [("TOKYO, JAPAN", 35.681, 139.767, 8), ("OSAKA, JAPAN", 34.693, 135.502, 5), ("KYOTO, JAPAN", 35.011,
        135.768, 4),
                  ("SAPPORO, JAPAN", 43.062, 141.354, 4), ("FUKUOKA, JAPAN", 33.590, 130.402, 4),
                  ("NAGOYA, JAPAN", 35.181, 136.906, 4), ("YOKOHAMA, JAPAN", 35.444, 139.638, 4),
                  ("KOBE, JAPAN", 34.690, 135.196, 3), ("SENDAI, JAPAN", 38.268, 140.869, 3),
                  ("HIROSHIMA, JAPAN", 34.385, 132.455, 3), ("NAHA, JAPAN", 26.212, 127.679, 3)]),
    "taiwan": (5, [("TAIPEI, TAIWAN", 25.034, 121.565, 6), ("TAICHUNG, TAIWAN", 24.147, 120.674, 4),
                   ("KAOHSIUNG, TAIWAN", 22.627, 120.301, 5), ("TAINAN, TAIWAN", 22.999, 120.227, 4),
                   ("HUALIEN, TAIWAN", 23.977, 121.607, 3), ("HSINCHU, TAIWAN", 24.804, 120.968, 3),
                   ("TAOYUAN, TAIWAN", 24.993, 121.301, 3)]),
    "korea": (1, [("SEOUL, KOREA", 37.566, 126.978, 7), ("BUSAN, KOREA", 35.180, 129.076, 5), ("DAEGU, KOREA", 35.871,
        128.601, 4),
                  ("JEJU, KOREA", 33.499, 126.531, 3), ("INCHEON, KOREA", 37.456, 126.705, 3)]),
    "southeast_asia": (1, [("SINGAPORE", 1.352, 103.820, 8), ("BANGKOK, THAILAND", 13.756, 100.502, 6),
                           ("KUALA LUMPUR, MALAYSIA", 3.139, 101.687, 5), ("CHIANG MAI, THAILAND", 18.788, 98.985, 3),
                           ("GEORGE TOWN, MALAYSIA", 5.414, 100.329, 3), ("JAKARTA, INDONESIA", -6.200, 106.845, 5),
                           ("MANILA, PHILIPPINES", 14.599, 120.984, 4)]),
    "hongkong_macau": (1, [("HONG KONG", 22.300, 114.170, 5), ("HONG KONG ISLAND", 22.282, 114.158, 3),
                           ("MACAU", 22.198, 113.544, 2.5)]),
    "usa_west": (2, [("LOS ANGELES, USA", 34.052, -118.244, 10), ("SAN FRANCISCO, USA", 37.774, -122.419, 5),
                     ("SEATTLE, USA", 47.606, -122.332, 5), ("PORTLAND, USA", 45.515, -122.679, 5),
                     ("SAN DIEGO, USA", 32.716, -117.161, 6), ("LAS VEGAS, USA", 36.114, -115.173, 6),
                     ("PHOENIX, USA", 33.448, -112.074, 7)]),
    "usa_east": (2, [("NEW YORK, USA", 40.758, -73.985, 8), ("BOSTON, USA", 42.360, -71.058, 4),
                     ("WASHINGTON, USA", 38.907, -77.037, 5), ("PHILADELPHIA, USA", 39.952, -75.165, 5),
                     ("MIAMI, USA", 25.762, -80.192, 6), ("ATLANTA, USA", 33.749, -84.388, 6)]),
    "usa_central": (2, [("CHICAGO, USA", 41.878, -87.630, 8), ("HOUSTON, USA", 29.760, -95.370, 8),
                        ("DALLAS, USA", 32.777, -96.797, 7), ("DENVER, USA", 39.739, -104.990, 6),
                        ("NEW ORLEANS, USA", 29.951, -90.072, 4), ("MINNEAPOLIS, USA", 44.978, -93.265, 5),
                        ("AUSTIN, USA", 30.267, -97.743, 5), ("NASHVILLE, USA", 36.163, -86.781, 5)]),
    "canada": (1, [("TORONTO, CANADA", 43.653, -79.383, 7), ("VANCOUVER, CANADA", 49.283, -123.121, 5),
                   ("MONTREAL, CANADA", 45.502, -73.567, 6), ("CALGARY, CANADA", 51.045, -114.057, 6),
                   ("OTTAWA, CANADA", 45.421, -75.697, 5), ("QUEBEC, CANADA", 46.813, -71.208, 3)]),
    "mexico": (1, [("MEXICO CITY, MEXICO", 19.433, -99.133, 8), ("GUADALAJARA, MEXICO", 20.659, -103.349, 5),
                   ("MONTERREY, MEXICO", 25.686, -100.316, 5), ("CANCUN, MEXICO", 21.161, -86.851, 4)]),
    "southamerica": (1, [("SAO PAULO, BRAZIL", -23.551, -46.633, 8), ("RIO DE JANEIRO, BRAZIL", -22.907, -43.173, 6),
                         ("BUENOS AIRES, ARGENTINA", -34.604, -58.382, 8), ("SANTIAGO, CHILE", -33.449, -70.669, 6),
                         ("LIMA, PERU", -12.046, -77.043, 5), ("BOGOTA, COLOMBIA", 4.711, -74.072, 5),
                         ("MONTEVIDEO, URUGUAY", -34.901, -56.164, 4)]),
    "uk_ireland": (2, [("LONDON, UK", 51.507, -0.128, 8), ("EDINBURGH, UK", 55.953, -3.189, 3), ("MANCHESTER, UK", 53.481,
        -2.243, 4),
                       ("DUBLIN, IRELAND", 53.350, -6.260, 4), ("BIRMINGHAM, UK", 52.486, -1.890, 4),
                       ("GLASGOW, UK", 55.864, -4.252, 4), ("CARDIFF, UK", 51.482, -3.179, 3)]),
    "france": (2, [("PARIS, FRANCE", 48.857, 2.352, 6), ("LYON, FRANCE", 45.764, 4.836, 4), ("MARSEILLE, FRANCE", 43.296,
        5.370, 4),
                   ("BORDEAUX, FRANCE", 44.838, -0.579, 3), ("NICE, FRANCE", 43.710, 7.262, 3),
                   ("TOULOUSE, FRANCE", 43.604, 1.444, 3), ("STRASBOURG, FRANCE", 48.573, 7.752, 3)]),
    "germany": (2, [("BERLIN, GERMANY", 52.520, 13.405, 7), ("MUNICH, GERMANY", 48.135, 11.582, 5),
                    ("HAMBURG, GERMANY", 53.551, 9.994, 5), ("COLOGNE, GERMANY", 50.938, 6.960, 4),
                    ("FRANKFURT, GERMANY", 50.110, 8.682, 4), ("STUTTGART, GERMANY", 48.775, 9.182, 4)]),
    "italy": (2, [("ROME, ITALY", 41.903, 12.496, 6), ("MILAN, ITALY", 45.464, 9.190, 5), ("FLORENCE, ITALY", 43.769,
        11.255, 3),
                  ("VENICE, ITALY", 45.440, 12.316, 2), ("NAPLES, ITALY", 40.852, 14.268, 4), ("TURIN, ITALY", 45.070,
                  7.687, 4),
                  ("BOLOGNA, ITALY", 44.494, 11.343, 3)]),
    "spain_portugal": (2, [("MADRID, SPAIN", 40.417, -3.704, 6), ("BARCELONA, SPAIN", 41.385, 2.173, 5),
                           ("SEVILLE, SPAIN", 37.389, -5.984, 4), ("VALENCIA, SPAIN", 39.470, -0.376, 4),
                           ("LISBON, PORTUGAL", 38.722, -9.139, 5), ("PORTO, PORTUGAL", 41.150, -8.611, 3)]),
    "nordics": (2, [("STOCKHOLM, SWEDEN", 59.329, 18.069, 5), ("OSLO, NORWAY", 59.914, 10.752, 5),
                    ("COPENHAGEN, DENMARK", 55.676, 12.568, 5), ("HELSINKI, FINLAND", 60.170, 24.938, 5),
                    ("GOTHENBURG, SWEDEN", 57.709, 11.975, 4), ("BERGEN, NORWAY", 60.392, 5.324, 3),
                    ("REYKJAVIK, ICELAND", 64.147, -21.942, 3)]),
    "benelux": (2, [("AMSTERDAM, NETHERLANDS", 52.370, 4.895, 5), ("ROTTERDAM, NETHERLANDS", 51.924, 4.477, 4),
                    ("BRUSSELS, BELGIUM", 50.850, 4.352, 5), ("ANTWERP, BELGIUM", 51.220, 4.400, 3),
                    ("LUXEMBOURG", 49.612, 6.130, 3), ("UTRECHT, NETHERLANDS", 52.091, 5.122, 3)]),
    "eastern_europe": (2, [("WARSAW, POLAND", 52.230, 21.012, 5), ("PRAGUE, CZECHIA", 50.075, 14.438, 5),
                           ("BUDAPEST, HUNGARY", 47.498, 19.040, 5), ("KRAKOW, POLAND", 50.065, 19.945, 3),
                           ("VIENNA, AUSTRIA", 48.208, 16.373, 5), ("BUCHAREST, ROMANIA", 44.427, 26.103, 5),
                           ("SOFIA, BULGARIA", 42.698, 23.322, 4), ("ATHENS, GREECE", 37.984, 23.728, 5),
                           ("TALLINN, ESTONIA", 59.437, 24.754, 3), ("RIGA, LATVIA", 56.950, 24.105, 3)]),
    "australia": (1, [("SYDNEY, AUSTRALIA", -33.869, 151.209, 7), ("MELBOURNE, AUSTRALIA", -37.814, 144.963, 7),
                      ("BRISBANE, AUSTRALIA", -27.470, 153.026, 5), ("PERTH, AUSTRALIA", -31.953, 115.857, 5),
                      ("ADELAIDE, AUSTRALIA", -34.929, 138.601, 4)]),
    "new_zealand": (1, [("AUCKLAND, NEW ZEALAND", -36.849, 174.763, 5), ("WELLINGTON, NEW ZEALAND", -41.289, 174.777, 3),
                        ("CHRISTCHURCH, NEW ZEALAND", -43.532, 172.636, 4), ("QUEENSTOWN, NEW ZEALAND", -45.031, 168.663, 2)]),
    "middle_east": (1, [("DUBAI, UAE", 25.205, 55.271, 8), ("ISTANBUL, TURKEY", 41.008, 28.978, 6),
                        ("ABU DHABI, UAE", 24.454, 54.377, 5), ("TEL AVIV, ISRAEL", 32.085, 34.782, 4),
                        ("AMMAN, JORDAN", 31.953, 35.910, 4)]),
    "southern_africa": (1, [("CAPE TOWN, SOUTH AFRICA", -33.925, 18.424, 6), ("JOHANNESBURG, SOUTH AFRICA", -26.205, 28.047, 7),
                            ("DURBAN, SOUTH AFRICA", -29.858, 31.021, 5), ("PRETORIA, SOUTH AFRICA", -25.747, 28.188, 5)]),
    "india": (1, [("MUMBAI, INDIA", 19.076, 72.878, 6), ("DELHI, INDIA", 28.614, 77.209, 7), ("BANGALORE, INDIA", 12.972,
        77.594, 6),
                  ("CHENNAI, INDIA", 13.083, 80.270, 5), ("KOLKATA, INDIA", 22.573, 88.364, 5),
                  ("HYDERABAD, INDIA", 17.385, 78.487, 5)]),
}
REGION_IDS = list(REGIONS)
DEFAULT_REGION_LINES = ["%s=%d" % (k, REGIONS[k][0]) for k in REGION_IDS]
OPTION_DEFAULTS = {"regions": DEFAULT_REGION_LINES, "start": "", "speed": "normal", "turn_rate": "normal", "hop_minutes": 5,
                   "browser": "auto", "show_window": False, "show_name": True, "clear_login": False}

def clean(s, n=24):
    """Text as the typeface can show it: capitals, the allowed signs, single spaces, at most n characters."""
    t = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(t.split())[:n]

def region_key(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")

def parse_regions(lines):
    """The "regions" option (lines of name=weight) -> ({region id: weight}, [problems as short upper-case text]).
    Unknown names and weights that are not numbers from 0 to 100 are ignored and reported; a bare name counts as weight 1.
    Nothing valid (or nothing at all, or only zeros) means every region equally likely."""
    weights, problems = {}, []
    rows = [str(x).strip() for x in lines if str(x).strip()] if isinstance(lines, (list, tuple)) else []
    for row in rows:
        name, sep, val = row.partition("=")
        key = region_key(name)
        if key not in REGIONS:
            problems.append("UNKNOWN " + (clean(name, 16) or "?"))
            continue
        try:
            w = float(val.strip()) if sep else 1.0
        except ValueError:
            w = -1.0
        if not (0.0 <= w <= 100.0) or not math.isfinite(w):
            problems.append("BAD WEIGHT " + key.upper().replace("_", " ")[:14])
            continue
        weights[key] = w
    if not weights or sum(weights.values()) <= 0:
        if rows:
            problems.append("USING ALL EQUALLY")
        weights = {k: 1.0 for k in REGION_IDS}
    return weights, problems

def region_label(key):
    return key.upper().replace("_", " ")

def pick_place(rng, weights, recent=None):
    """A random place: a region by weight, a city of it uniformly, then a point uniformly in a disc of the city's radius.
    `recent` (a deque of city labels) makes a city that was just visited unlikely to come up again. -> (label, lat, lon)."""
    ws = {k: weights[k] for k in REGION_IDS if weights.get(k, 0) > 0} or {k: 1.0 for k in REGION_IDS}
    ids, total, city = list(ws), sum(ws.values()), None
    for attempt in range(6):
        x, acc, rid = rng.random() * total, 0.0, ids[-1]
        for k in ids:
            acc += ws[k]
            if x < acc:
                rid = k
                break
        city = rng.choice(REGIONS[rid][1])
        if recent is None or city[0] not in recent:
            break
    label, lat, lon, km = city
    r, a = km * math.sqrt(rng.random()), rng.random() * 2 * math.pi
    lat2 = lat + r * math.sin(a) / 111.32
    lon2 = lon + r * math.cos(a) / (111.32 * math.cos(math.radians(lat)))
    if recent is not None:
        recent.append(label)
    return label, round(lat2, 6), round(lon2, 6)

def distance_km(lat1, lon1, lat2, lon2):
    dx = (lon2 - lon1) * 111.32 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, (lat2 - lat1) * 111.32)

def parse_latlon(text):
    """"35.68,139.76" -> (35.68, 139.76), or None when the text is not a coordinate pair."""
    m = re.match(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$", str(text))
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None

def nominatim(text, timeout=12):
    """One lookup of a place name on OpenStreetMap Nominatim -> (lat, lon) or None. Used once per name, then cached."""
    req = urllib.request.Request(NOMINATIM % urllib.parse.quote(text), headers={"User-Agent": AGENT,
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read(200000).decode("utf-8"))
    if isinstance(data, list) and data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    o["regions"] = [str(x) for x in o["regions"]] if isinstance(o["regions"], list) else list(DEFAULT_REGION_LINES)
    o["start"] = " ".join(str(o["start"]).split())[:60]
    o["speed"] = o["speed"] if o["speed"] in SPEEDS else "normal"
    o["turn_rate"] = o["turn_rate"] if o["turn_rate"] in TURN_RATES else "normal"
    hop = o["hop_minutes"]
    ok = type(hop) in (int, float) and math.isfinite(hop)
    o["hop_minutes"] = int(max(0, min(HOP_MAX, hop))) if ok else 5
    o["browser"] = o["browser"] if o["browser"] in ("auto", "edge", "chrome") else "auto"
    for k in ("show_window", "show_name", "clear_login"):
        o[k] = bool(o[k]) if type(o[k]) is bool else OPTION_DEFAULTS[k]
    return o

# ---------------------------------------------------------------- the Google Maps page
def build_url(lat, lon, heading=None):
    """The public Maps URL that opens the Street View panorama nearest to a point (no key needed)."""
    u = "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=%.6f,%.6f" % (lat, lon)
    if heading is not None:
        u += "&heading=%d&pitch=0&fov=90" % (int(heading) % 360)
    return u

def parse_url(url):
    """What the address of a Maps page says: {"pano": id or "", "heading": degrees or None, "lat", "lng"} (None when
    absent). Written defensively: Google's data part changes shape, so only the pieces needed are looked for."""
    out = {"pano": "", "heading": None, "lat": None, "lng": None}
    url = str(url)
    m = re.search(r"/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", url)
    if m:
        out["lat"], out["lng"] = float(m.group(1)), float(m.group(2))
    m = re.search(r"@[-\d.]+,[-\d.]+,\d+(?:\.\d+)?a,[\d.]+y,(-?\d+(?:\.\d+)?)h",
        url) or re.search(r",(-?\d+(?:\.\d+)?)h(?:,|/|$)", url)
    if m:
        out["heading"] = float(m.group(1)) % 360
    streetview = re.search(r",\d+(?:\.\d+)?a,", url) or "!3m" in url
    if streetview:
        for m in re.finditer(r"!1s([A-Za-z0-9_%\-]{8,})(?=!|/|\?|&|$)", url):    # not a place id (0x...:0x...)
            if not m.group(1).startswith("0x"):
                out["pano"] = m.group(1)
                break
    return out

def classify(url, text=""):
    """What kind of page this is: "ok", "verify" (captcha / unusual traffic), "consent", "signin" or "nopano"."""
    u, t = str(url).lower(), str(text).lower()
    if "/sorry/" in u or any(w in t for w in VERIFY_WORDS):
        return "verify"
    if "consent.google" in u or "consent.youtube" in u:
        return "consent"
    if "accounts.google." in u:
        return "signin"
    if any(w in t for w in NOPANO_WORDS):
        return "nopano"
    return "ok"

def focus_page(b, click=False):
    """UNVERIFIED: give the page keyboard focus so that arrow keys reach Street View. Normally the page is focused once
    it has loaded; this makes sure (focus the canvas, else the body). `click=True` is the last resort after repeated blocked
    steps: one click on a far-left point of the viewport that is most likely empty; it is never aimed at the panorama's
    middle, where a click could start a drag or follow a link."""
    try:
        b.eval("window.focus();var c=document.querySelector('canvas');"
               "if(c){c.setAttribute('tabindex','0');c.focus();}else if(document.body){document.body.focus();}")
        if click:
            b.click(6, VIEW[1] // 2)
    except Exception:
        pass

# ---------------------------------------------------------------- the walking logic
class Walk:
    """Decides what to do next and does it through a browser object (goto, key, hold, url, text, eval, click). It never
    sleeps on its own account: it gets `sleep` and `clock` from outside, so the checks can run it on a fake clock.
    tick() does at most one thing (a jump or a step) and says what; errors from the browser are left to the caller."""
    def __init__(self, rng, clock, sleep, pick, start_source=None, url_builder=build_url):
        self.rng, self.clock, self.sleep, self.pick = rng, clock, sleep, pick
        self.start_source, self.build = start_source or (lambda: None), url_builder
        self.b, self.hold = None, False
        self.speed, self.turn_rate, self.hop = SPEEDS["normal"], TURN_RATES["normal"], 5
        self.state, self.place, self.pano, self.heading = "idle", "", "", None
        self.next_at = self.hop_at = self.recheck_at = 0.0
        self.blocked, self.steps, self.look_at, self.clicked = 0, 0, rng.randint(*LOOK_EVERY), False
        self.abort = lambda: False
        self.log, self.total = collections.deque(maxlen=500), 0   # what happened, newest last (for the checks)
    def configure(self, speed, turn_rate, hop):
        self.speed, self.turn_rate, self.hop = SPEEDS[speed], TURN_RATES[turn_rate], hop
        if hop and self.state == "walking":
            self.hop_at = min(self.hop_at, self.clock() + hop * 60.0)
    def attach(self, b, hold=False):
        """A (new) browser: start by jumping to a place, or, in `hold` mode (the sign-in window), do nothing at all."""
        self.b, self.hold = b, hold
        self.state = "hold" if hold else "idle"
        self.blocked, self.steps = 0, 0
    def note(self, ev):
        self.log.append(ev)
        self.total += 1
        return ev
    def interval(self):
        return self.speed * self.rng.uniform(1 - JITTER, 1 + JITTER)
    def set_offline(self):
        self.state, self.next_at = "offline", self.clock() + OFFLINE_S
        return self.note("offline")
    def tick(self):
        now = self.clock()
        if self.b is None or self.hold:
            return "wait"
        if self.state == "verify":
            return self.recover(now)
        if self.state in ("nopano", "offline"):
            return "wait" if now < self.next_at else self.jump("retry")
        if self.state == "idle":
            return self.jump("first")
        if self.hop and now >= self.hop_at:
            return self.jump("hop")
        if now < self.next_at:
            return "wait"
        return self.step()
    # ---- jumping to a place
    def jump(self, reason):
        first = self.start_source()
        label, lat, lon = first or self.pick()
        self.note("jump:" + ("start" if first else reason))
        self.state, self.place, self.pano, self.heading = "loading", label, "", None
        self.b.goto(self.build(lat, lon, self.rng.randint(0, 359)))
        t0, polls = self.clock(), 0
        while self.clock() - t0 < LOAD_S:
            if self.abort():
                return "wait"
            self.sleep(POLL_S)
            polls += 1
            url = self.b.url()
            kind = classify(url)
            if kind != "ok" and kind != "nopano":
                return self.verify(kind)
            p = parse_url(url)
            if p["pano"]:
                return self.arrived(p)
            if polls % 4 == 0 and classify(url, self.b.text(1500)) == "nopano":
                break
        self.state, self.next_at = "nopano", self.clock() + 2.5
        return self.note("nopano")
    def arrived(self, p):
        now = self.clock()
        self.state, self.pano, self.heading = "walking", p["pano"], p["heading"]
        self.hop_at = now + self.hop * 60.0 if self.hop else float("inf")
        self.next_at = now + 1.5 + self.interval() / 2
        self.blocked, self.clicked = 0, False
        focus_page(self.b)
        return self.note("jumped")
    def verify(self, kind):
        self.state, self.recheck_at = "verify", self.clock() + VERIFY_POLL_S
        return self.note("verify:" + kind)
    def recover(self, now):
        """Paused on a Google page that wants a person. Look at the address now and then (never at the page itself)."""
        if now < self.recheck_at:
            return "wait"
        self.recheck_at = now + VERIFY_POLL_S
        url = self.b.url()
        if classify(url) not in ("ok", "nopano"):
            return "wait"
        p = parse_url(url)
        if p["pano"]:
            self.arrived(p)
            return self.note("resume")
        return self.jump("after verify")
    # ---- walking
    def hold_key(self, name, degrees):
        self.b.hold(name, int(abs(degrees) / DEG_PER_S * 1000))
    def turn(self, degrees):
        """Turn by `degrees` (positive: right). Held ArrowRight / ArrowLeft for as long as the angle needs."""
        if abs(degrees) >= 1:
            self.hold_key("ArrowRight" if degrees > 0 else "ArrowLeft", degrees)
            self.note("turn:%d" % int(degrees))
    def look_around(self):
        """Stand still and sweep 60-120 degrees in small pieces, with a pause after each so the sweep can be watched."""
        total = self.rng.uniform(*LOOK_DEG) * self.rng.choice((-1, 1))
        left = abs(total)
        while left > 0:
            piece = min(LOOK_CHUNK, left)
            self.hold_key("ArrowRight" if total > 0 else "ArrowLeft", piece)
            self.sleep(0.5)
            left -= piece
        self.note("look:%d" % int(total))
    def step(self):
        self.steps += 1
        if self.steps >= self.look_at:
            self.steps, self.look_at = 0, self.rng.randint(*LOOK_EVERY)
            self.look_around()
        elif self.rng.random() < self.turn_rate:
            deg = CORNER if self.rng.random() < CORNER_SHARE else self.rng.uniform(*SMALL_TURN)
            self.turn(deg * self.rng.choice((-1, 1)))
        return self.forward()
    def forward(self):
        before = self.pano
        self.b.key("ArrowUp", PRESS_MS)
        self.sleep(SETTLE_S)
        url = self.b.url()
        kind = classify(url)
        if kind not in ("ok", "nopano"):
            return self.verify(kind)
        p = parse_url(url)
        if p["pano"] and p["pano"] != before:
            self.pano, self.heading, self.blocked = p["pano"], p["heading"], 0
            self.next_at = self.clock() + self.interval()
            return self.note("moved")
        self.blocked += 1                                       # the picture did not change: a wall, a dead end or no focus
        self.note("blocked")
        if self.blocked >= 2 and not self.clicked:
            self.clicked = True
            focus_page(self.b, click=True)                      # maybe the page never had the keyboard focus
        if self.blocked >= BLOCK_LIMIT:
            return self.jump("blocked")
        self.turn(self.rng.uniform(*BLOCK_TURN) * self.rng.choice((-1, 1)))
        self.next_at = self.clock() + 0.8
        return "blocked"

# ---------------------------------------------------------------- the app
def is_offline(e):
    return any(w in str(e) for w in ("ERR_INTERNET_DISCONNECTED", "ERR_NAME_NOT_RESOLVED", "ERR_CONNECTION", "ERR_NETWORK",
                                     "ERR_PROXY", "ERR_ADDRESS_UNREACHABLE", "ERR_TIMED_OUT"))

def backoff(fails):
    return min(60.0, 2.0 ** max(1, fails))

class App:
    def __init__(self, persist=True, clock=time.time, rng=None, sleep=None, make_browser=None, find=None, options=None,
                 geocode=None, profile=None, url_builder=build_url, browser_args=()):
        """Everything that touches the outside is a parameter: make_browser(path) -> a cdp.Browser look-alike, find(prefer)
        -> browser path or None, options() -> the store page's options, geocode(text) -> (lat, lon) or None."""
        self.clock, self.persist = clock, persist
        self.rng = rng or random.Random()
        self.stopping = threading.Event()
        self.sleep = sleep or (lambda s: self.stopping.wait(s))
        self.make_browser = make_browser or (lambda path: Browser(path))
        self.find = find or find_browser
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.geocode = geocode or nominatim
        self.profile = profile or os.path.join(os.path.dirname(SAVE), "streetwalk_profile")
        self.browser_args = tuple(browser_args)
        self.lock, self.threads = threading.RLock(), []
        self.recent = collections.deque(maxlen=5)
        self.weights, self.problems = parse_regions(OPTION_DEFAULTS["regions"])
        self.opts = clean_options({})
        self.walk = Walk(self.rng, clock, self.sleep, self.pick, self.take_start, url_builder)
        self.walk.abort = self.stopping.is_set
        self.browser, self.launched_at, self.visible = None, 0.0, False
        self.fails, self.retry_at, self.no_browser, self.cleared = 0, 0.0, False, False
        self.frame, self.frame_at, self.last_shot = None, 0.0, 0
        self.t0, self.next_opts = clock(), 0.0
        self.start_text, self.start_pending = "", False
        self.geo = dict(load_settings({"geo": {}}).get("geo", {})) if persist else {}
        self.errors = collections.deque(maxlen=20)
        self.configure(self.t0)
    # ---- options
    def configure(self, now):
        """Take the store page's options (again). A change of window or browser restarts the browser; the rest is live."""
        self.next_opts = now + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = clean_options({})
        with self.lock:
            old, self.opts = self.opts, o
            if o["regions"] != old["regions"]:
                self.weights, self.problems = parse_regions(o["regions"])
            if o["start"] != self.start_text:
                self.start_text, self.start_pending = o["start"], bool(o["start"])
            self.walk.configure(o["speed"], o["turn_rate"], o["hop_minutes"])
            restart = self.browser is not None and (o["show_window"] != self.visible or o["browser"] != old["browser"])
        if restart:                                              # outside the lock: closing a browser takes a moment
            self.drop_browser(now, planned=True)
    def pick(self):
        with self.lock:
            return pick_place(self.rng, self.weights, self.recent)
    def take_start(self):
        """The user's own start place, once (and again when the text is changed): (label, lat, lon), or None."""
        with self.lock:
            if not self.start_pending:
                return None
            self.start_pending, text = False, self.start_text
        label = clean(text, 24)
        ll = parse_latlon(text)
        if ll is None:
            key = text.lower()
            ll = self.geo.get(key)
            if ll is None:
                try:
                    ll = self.geocode(text)
                except Exception as e:
                    self.errors.append("geocode: %s" % type(e).__name__)
                    ll = None
                if ll is not None:
                    self.geo[key] = list(ll)
                    if self.persist:
                        save_settings({"geo": dict(list(self.geo.items())[-50:])})
        if ll is None:
            return None
        return label or "START", float(ll[0]), float(ll[1])
    def on_key(self, key):
        pass                                                     # the kit's loop calls it; this app has no keys
    # ---- life
    def start(self):
        if not self.threads:
            for fn in (self._run, self._capture):
                t = threading.Thread(target=fn, daemon=True)
                t.start()
                self.threads.append(t)
    def stop(self):
        self.stopping.set()
        for t in self.threads:
            t.join(timeout=3)
        self.drop_browser(self.clock(), planned=True)
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception as e:
                self.errors.append("tick: %s" % type(e).__name__)
            self.stopping.wait(0.15)
    def _capture(self):
        while not self.stopping.is_set():
            try:
                self.capture_once()
            except Exception:
                pass
            self.stopping.wait(SHOT_EVERY)
    def drop_browser(self, now, planned=False):
        """Close the browser. Unplanned (it died, or hung): the next start waits 2, 4, 8 ... 60 seconds."""
        b, self.browser = self.browser, None
        if b is not None:
            try:
                b.stop()
            except Exception:
                pass
        self.walk.b = None
        self.walk.state = "idle"
        if not planned:
            self.fails += 1
            self.retry_at = now + backoff(self.fails)
        else:
            self.retry_at = 0.0
    def launch(self, now):
        path = self.find(self.opts["browser"])
        self.no_browser = path is None
        if path is None:
            self.retry_at = now + 10.0                          # look again: the person may install one
            return
        if self.opts["clear_login"] and not self.cleared:
            self.cleared = True
            shutil.rmtree(self.profile, ignore_errors=True)     # an option, not a habit: it clears at every start while on
        visible = self.opts["show_window"]
        b = self.make_browser(path)
        try:
            args = tuple(self.browser_args) + ("--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
                "--force-device-scale-factor=1")
            b.start(self.profile, visible=visible, url="about:blank", size=VIEW, extra_args=args, gpu=True)
            if not visible:
                b.inject_css(HIDE_CSS)
            if visible:
                b.goto(SIGNIN_URL)
        except Exception as e:
            self.errors.append("launch: %s" % type(e).__name__)
            try:
                b.stop()
            except Exception:
                pass
            self.fails += 1
            self.retry_at = now + backoff(self.fails)
            return
        self.browser, self.visible, self.launched_at = b, visible, now
        self.walk.attach(b, hold=visible)
    def tick(self):
        """One round of the background work (the thread calls it every 0.15 s; the checks call it on a fake clock)."""
        now = self.clock()
        if now >= self.next_opts:
            self.configure(now)
        if self.browser is None:
            if now >= self.retry_at:
                self.launch(now)
            return
        if not self.browser.alive():
            self.errors.append("browser died")
            self.drop_browser(now)
            return
        try:
            ev = self.walk.tick()
        except Exception as e:
            self.errors.append("walk: %s" % type(e).__name__)
            if is_offline(e):
                self.walk.set_offline()
            else:
                self.drop_browser(now)
            return
        if ev in ("jumped", "moved") and now - self.launched_at >= 60:
            self.fails = 0                                       # it has been running well: forget the earlier failures
    def capture_once(self):
        """One screenshot of the picture -> the latest frame. Only while walking; never raises."""
        b = self.browser
        if b is None or self.walk.state != "walking" or self.visible:
            return
        try:
            jpg = b.screenshot(SHOT[0], SHOT[1], SHOT_QUALITY, CLIP)
            key = hash(jpg)
            if key == self.last_shot and self.frame is not None:
                with self.lock:
                    self.frame_at = self.clock()               # nothing moved: the old frame is still right
                return
            frame = load_frame(jpg, FW, FH, "fill")
            if frame is not None:
                with self.lock:
                    self.frame, self.frame_at, self.last_shot = frame, self.clock(), key
        except Exception:
            pass
    # ---- what the screen shows
    def snapshot(self):
        now = self.clock()
        with self.lock:
            o, w = self.opts, self.walk
            fresh = self.frame is not None and now - self.frame_at < FRESH_S
            frame, name, dot = None, "", "load"
            if now - self.t0 < INTRO_S:
                state = "intro"
            elif self.no_browser and self.browser is None:
                state = "nobrowser"
            elif self.browser is not None and w.hold:
                state = "signin"
            elif w.state == "verify":
                state = "verify"
            elif w.state == "offline":
                state = "offline"
            elif w.state == "nopano":
                state = "nopano"
            elif fresh and w.state in ("walking", "loading"):
                state, frame, name = "walking", self.frame, w.place
                dot = "walk" if w.state == "walking" and now - self.frame_at < 4 else "load"
            else:
                state = "loading"
            top = sorted(self.weights.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
            return dict(state=state, frame=frame, place=name, dot=dot, show_name=o["show_name"], window=o["show_window"],
                        top=["%s %g" % (region_label(k), v) for k, v in top], problems=list(self.problems[:2]),
                        count=len(self.problems), place_now=w.place, equal=len(set(self.weights.values())) == 1)

# ---------------------------------------------------------------- drawing
def wrap_px(text, width, size, weight=0.15):
    """Words of `text` in lines no wider than `width` pixels (a word that is too wide gets a line of its own)."""
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and smooth_width(trial, size, weight) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])

def road_icon(cv, cx, cy, c, s=1.0):
    """A little road running into the distance."""
    cv.polyline([(cx - 11 * s, cy + 10 * s), (cx - 2.2 * s, cy - 10 * s)], 1.6, c)
    cv.polyline([(cx + 11 * s, cy + 10 * s), (cx + 2.2 * s, cy - 10 * s)], 1.6, c)
    for i, (y0, y1) in enumerate(((6, 9), (0, 3), (-5, -3))):
        cv.polyline([(cx, cy + y0 * s), (cx, cy + y1 * s)], 1.2 + 0.2 * (2 - i), c)

def dot_colour(dot):
    return {"walk": SYS_GREEN, "pause": SYS_ORANGE}.get(dot, SYS_YELLOW)

def short(text, width, size=7, weight=0.15):
    """A place name that fits `width` pixels: whole, else the part before the comma, else cut."""
    if smooth_width(text, size, weight) > width:
        text = text.split(",")[0]
    while len(text) > 3 and smooth_width(text, size, weight) > width:
        text = text[:-1]
    return text

def message(cv, colour, title, text, foot="", icon=True):
    """A page with a short title and a few lines of explanation, in the common layout."""
    header(cv, "STREET WALK", ACCENT)
    y = 14
    if icon:
        road_icon(cv, CX, 25, colour, 0.9)
        y = 40
    size = fit_size(title, R - L, (10, 9, 8, 7), 0.17)
    csmooth(cv, title, y, size, colour, 0.17)
    y += size + 5
    for line in wrap_px(text, R - L, 7)[:(4 if icon else 6)]:
        csmooth(cv, line, y, 7, LABEL, 0.15)
        y += 10
    if foot:
        footer(cv, short(foot, R - L), GRAY1)

def render(s):
    cv = Canvas()
    st = s["state"]
    if st == "walking" and s["frame"] is not None:
        f, n = s["frame"], FW * 3
        for y in range(FH):
            i = (y * W + X0) * 3
            cv.px[i:i + n] = f[y * n:(y + 1) * n]
        c = dot_colour(s["dot"])
        if s["show_name"] and s["place"]:
            cv.rrect(X0 + 2, 66, FW - 4, 16, 8, BLACK, VEIL)
            size = fit_size(s["place"], FW - 28, (8, 7), 0.16)
            name = short(s["place"], FW - 28, size, 0.16)
            draw_smooth(cv, name, X0 + 8, 66 + (16 - size) // 2, size, LABEL, 0.16)
            cv.dot(X1 - 9, 74, 2.4, c)
        else:
            cv.dot(X1 - 6, 6, 5, BLACK, VEIL)
            cv.dot(X1 - 6, 6, 2.4, c)
        return cv
    if st == "intro":
        header(cv, "STREET WALK", ACCENT)
        road_icon(cv, L + 12, 33, ACCENT, 1.0)
        csmooth(cv, "RANDOM PLACES", 14, 8, LABEL, 0.17, CX + 10)
        rows = s["top"] if not s["equal"] else ["ALL EQUAL"]
        for i, t in enumerate(rows[:3]):
            draw_smooth(cv, t, L + 30, 26 + i * 10, 7, LABEL2, 0.15)
        if s["problems"]:
            draw_smooth(cv, "IGNORED: %d" % s["count"], L + 30, 58, 7, SYS_ORANGE, 0.15)
            footer(cv, short(s["problems"][0], R - L), SYS_ORANGE)
        else:
            footer(cv, "NO KEYS NEEDED", GRAY1)
        return cv
    if st == "nobrowser":
        message(cv, SYS_ORANGE, "NO BROWSER", "INSTALL EDGE OR CHROME")
    elif st == "signin":
        message(cv, SYS_YELLOW, "SIGN IN", "SIGN IN IN THE WINDOW, THEN TURN OFF 'SHOW WINDOW'")
    elif st == "verify":
        text = ("GOOGLE WANTS TO VERIFY. SOLVE IT IN THE WINDOW, THEN WALKING GOES ON" if s["window"]
                else "GOOGLE WANTS TO VERIFY. TURN ON 'SHOW WINDOW' IN THE STORE SETTINGS")
        message(cv, SYS_ORANGE, "VERIFY", text, "PAUSED", icon=False)
    elif st == "nopano":
        message(cv, SYS_ORANGE, "NO STREET VIEW HERE", "JUMPING TO ANOTHER PLACE", s["place_now"])
    elif st == "offline":
        message(cv, SYS_RED, "OFFLINE", "NO CONNECTION. TRYING AGAIN SOON", "")
    else:
        where = short(s["place_now"], R - L - 40) if s["place_now"] else ""
        message(cv, ACCENT, "LOADING", "GOING TO " + where if where else "STARTING THE BROWSER")
    return cv

# ---------------------------------------------------------------- sample pictures (made in code) and checks
def hash01(a, b=0, c=0):
    return ((a * 73856093 ^ b * 19349663 ^ c * 83492791) & 0xFFFF) / 65535.0

def mixc(a, b, f):
    f = max(0.0, min(1.0, f))
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)

SCENES = {
    "day": dict(sky=((70, 130, 225), (205, 228, 250)), haze=(205, 222, 240), vx=59.0, lit=0.0, asphalt=(78, 80, 86),
                walls=((205, 190, 165), (160, 172, 184), (186, 148, 126), (128, 140, 160)), glass=(84, 116, 150)),
    "dusk": dict(sky=((30, 34, 92), (255, 150, 92)), haze=(170, 112, 110), vx=68.0, lit=0.55, asphalt=(46, 46, 58),
                 walls=((92, 80, 90), (70, 76, 98), (104, 76, 74), (62, 68, 88)), glass=(46, 58, 86)),
}

def scene_pixel(x, y, k):
    vx, hy, f, camh, side_d = k["vx"], 33.0, 62.0, 1.6, 7.0
    px, dy = x + 0.5 - vx, y + 0.5 - 33.0
    zmax = 150.0
    sky = mixc(k["sky"][0], k["sky"][1], (y / hy) ** 1.4 if y < hy else 1.0)
    if dy > 0:
        z = camh * f / dy
        lat = px * z / f
        al = abs(lat)
        if al < side_d:
            fog = min(1.0, z / 120.0) ** 0.8
            if al < 4.3:
                c = k["asphalt"]
                if al < 0.12 and int(z / 4.0) % 2 == 0:
                    c = (235, 215, 110)
                elif 3.7 < al < 3.9:
                    c = (225, 225, 225)
            elif al < 6.0:
                c = (176, 170, 164) if al > 4.45 else (120, 116, 112)
            else:
                c = (112, 104, 98)
            return mixc(c, k["haze"], fog)
    zw = side_d * f / max(abs(px), 0.35)
    if zw > zmax:
        return mixc(sky, k["haze"], 0.7) if dy <= 0 else k["haze"]
    h = camh - dy * zw / f
    blk, side = int(zw // 16), 1 if px > 0 else 0
    bh = 8 + 18 * hash01(blk, side)
    if 0 <= h <= bh:
        wz = zw % 16
        base = k["walls"][(blk * 3 + side) % 4]
        if wz < 1.1:
            c = tuple(v * 0.45 for v in base)                   # the gap between two houses
        elif h < 3.0:
            c = (70, 74, 82) if int(wz / 2.4) % 2 else (150, 60, 56)    # shop fronts and awnings
        else:
            wx, wy = (wz % 3.2) / 3.2, (h % 3.0) / 3.0
            c = base
            if 0.22 < wx < 0.78 and 0.28 < wy < 0.82:
                lit = hash01(blk, int(wz // 3.2), int(h // 3.0) + 7 * side) < k["lit"]
                c = (255, 212, 130) if lit else k["glass"]
        return mixc(c, k["haze"], min(1.0, zw / 150.0) ** 1.2)
    return sky

def scene_frame(kind):
    """A synthetic street scene of FW x FH pixels in the canvas's byte order (blue, green, red): a road running to the
    vanishing point between rows of houses, in daylight or at dusk. No network, no browser."""
    k = SCENES[kind]
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            r, g, b = scene_pixel(x, y, k)
            out += bytes((int(b), int(g), int(r)))
    return bytes(out)

def sample(state, **kw):
    s = dict(state=state, frame=None, place="", dot="walk", show_name=True, window=False, top=["JAPAN 5", "TAIWAN 5",
        "USA WEST 2"],
             problems=[], count=0, place_now="", equal=False)
    s.update(kw)
    return s

def previews():
    day, dusk = scene_frame("day"), scene_frame("dusk")
    return [("1_tokyo.png", sample("walking", frame=day, place="TOKYO, JAPAN")),
            ("2_taipei_dusk.png", sample("walking", frame=dusk, place="TAIPEI, TAIWAN", dot="load")),
            ("3_signin.png", sample("signin"))]

JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
               "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
               "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
               "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
               "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
               "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t
    def sleep(self, s): self.t += s

class FakeBrowser:
    """Stands in for cdp.Browser: a corridor of panoramas, with dead ends, "no imagery" places, a captcha and a sudden death."""
    made = []
    def __init__(self, clock, **kw):
        self.clock, self.kw, self.calls, self.running, self.visible = clock, kw, [], False, None
        self.n, self.idx, self.pano, self.mode, self.nopano = 0, 0, "", "ok", False
        self.dead_at, self.nopano_next, self.lat, self.lng, self.heading, self.css = None, 0, 0.0, 0.0, 90.0, ""
        self.alive_flag, self.fail_start = True, kw.get("fail_start", 0)
        FakeBrowser.made.append(self)
    def start(self, profile_dir, visible=False, url="about:blank", size=(960, 540), extra_args=(), gpu=False, timeout=25.0):
        if FakeBrowser.fail_starts > 0:
            FakeBrowser.fail_starts -= 1
            raise CdpError("no start")
        self.running, self.visible, self.profile, self.extra = True, visible, profile_dir, extra_args
    fail_starts = 0
    def inject_css(self, css): self.css = css
    def goto(self, url):
        self.calls.append(("goto", url))
        m = re.search(r"viewpoint=(-?[\d.]+),(-?[\d.]+)", url)
        if m:
            self.lat, self.lng = float(m.group(1)), float(m.group(2))
            self.nopano = self.nopano_next > 0
            self.nopano_next -= 1 if self.nopano else 0
            self.new_pano()
            self.idx, self.dead_at = 0, self.dead_after
    dead_after = None
    def new_pano(self):
        self.n += 1
        self.pano = "AF1QipFake%012d" % self.n
    def key(self, name, ms=60):
        self.calls.append(("key", name))
        if name == "ArrowUp" and self.mode == "ok" and not self.nopano and self.idx != self.dead_at:
            self.idx += 1
            self.new_pano()
    def hold(self, name, ms):
        self.calls.append(("hold", name, ms))
        self.heading = (self.heading + (1 if name == "ArrowRight" else -1) * ms * DEG_PER_S / 1000.0) % 360
    def click(self, x, y): self.calls.append(("click", x, y))
    def eval(self, js, timeout=10.0): self.calls.append(("eval",))
    def url(self):
        if self.mode == "captcha":
            return "https://www.google.com/sorry/index?continue=https://www.google.com/maps&q=EgQ"
        if self.mode == "consent":
            return "https://consent.google.com/m?continue=https://www.google.com/maps"
        if self.nopano:
            return "https://www.google.com/maps/@%.7f,%.7f,17z" % (self.lat, self.lng)
        return ("https://www.google.com/maps/@%.7f,%.7f,3a,75y,%.2fh,90t/data=!3m7!1e1!3m5!1s%s!2e0!7i16384!8i8192"
                % (self.lat, self.lng, self.heading, self.pano))
    def text(self, limit=4000):
        return "Street View is not available here" if self.nopano else ("Before you continue" if self.mode == "consent" else "")
    def title(self): return "Google Maps"
    def screenshot(self, w, h, quality=60, clip=None):
        self.calls.append(("shot", w, h, clip))
        return base64.b64decode(JPEG_SAMPLE)
    def alive(self, deep=False): return self.running and self.alive_flag
    def stop(self): self.running = False

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def close(a, b, tol):
        return abs(a - b) <= tol
    all_cities = [c for v in REGIONS.values() for c in v[1]]
    check("no keys declared", (KEYS, "INS_KEYS" in globals(), "watch_key" in globals()), ({}, False, False))
    check("24 regions, each with cities", len(REGIONS) == 24 and all(len(v[1]) >= 3 for v in REGIONS.values()), True)
    check("every city is on Earth", all(-90 <= c[1] <= 90 and -180 <= c[2] <= 180 and 0 < c[3] <= 12 for c in all_cities), True)
    check("city labels are drawable", all(clean(c[0], 40) == c[0] for c in all_cities), True)
    check("city labels are unique", len(set(c[0] for c in all_cities)), len(all_cities))
    # ---- region weights
    w, p = parse_regions(DEFAULT_REGION_LINES)
    check("default weights parse", (len(w), p, w["japan"], w["taiwan"], w["france"], w["canada"], w["usa_east"]),
          (len(REGIONS), [], 5.0, 5.0, 2.0, 1.0, 2.0))
    w, p = parse_regions(["Japan = 30", "taiwan=abc", "mars=5", "korea=-1", "india=101", "hongkong macau=2", "canada", "",
                          "uk ireland=0"])
    check("weights: bad ones ignored and reported", (w, p), ({"japan": 30.0, "hongkong_macau": 2.0, "canada": 1.0,
        "uk_ireland": 0.0},
          ["BAD WEIGHT TAIWAN", "UNKNOWN MARS", "BAD WEIGHT KOREA", "BAD WEIGHT INDIA"]))
    w, p = parse_regions([])
    check("weights: empty means all equal", (len(w), set(w.values()), p), (len(REGIONS), {1.0}, []))
    w, p = parse_regions(["nothing=1", "zzz"])
    check("weights: nothing valid means all equal, reported", (len(w), p),
          (len(REGIONS), ["UNKNOWN NOTHING", "UNKNOWN ZZZ", "USING ALL EQUALLY"]))
    w, p = parse_regions(["japan=0", "taiwan=0"])
    check("weights: all zero means all equal", (len(w), p[-1]), (len(REGIONS), "USING ALL EQUALLY"))
    check("weights: not a list", parse_regions("japan=5")[0] == {k: 1.0 for k in REGIONS}, True)
    w, _ = parse_regions(["japan=3", "taiwan=1", "korea=0"])
    rng, seen, n = random.Random(7), collections.Counter(), 6000
    inside = True
    for _ in range(n):
        lab, lat, lon = pick_place(rng, w)
        city = next(c for c in all_cities if c[0] == lab)
        inside = inside and distance_km(lat, lon, city[1], city[2]) <= city[3] + 0.05
        seen["japan" if lab.endswith("JAPAN") else "taiwan" if lab.endswith("TAIWAN") else "other"] += 1
    check("region draw follows weights 3:1 and never picks weight 0",
          (close(seen["japan"] / n, 0.75, 0.03), close(seen["taiwan"] / n, 0.25, 0.03), seen["other"]), (True, True, 0))
    check("random points stay inside the city's radius", inside, True)
    wd, _ = parse_regions(DEFAULT_REGION_LINES)
    tot, jp = sum(wd.values()), 0
    for _ in range(8000):
        jp += pick_place(rng, wd)[0].endswith("JAPAN")
    check("default mix: Japan gets its share", close(jp / 8000, wd["japan"] / tot, 0.02), True)
    dist, rr = [], random.Random(5)
    while len(dist) < 1500:
        lab, lat, lon = pick_place(rr, {"japan": 1})
        if lab == "TOKYO, JAPAN":
            dist.append(distance_km(35.681, 139.767, lat, lon))
    check("points fill the disc (mean distance 2/3 of the radius, none beyond it)",
          (close(sum(dist) / len(dist), 8 * 2 / 3.0, 0.4), max(dist) <= 8.05, min(dist) < 1.0), (True, True, True))
    rec, rr, labs = collections.deque(maxlen=5), random.Random(3), []
    for _ in range(300):
        labs.append(pick_place(rr, {"japan": 1, "taiwan": 1}, rec)[0])
    rep = sum(1 for i in range(1, len(labs)) if any(labs[i] == labs[j] for j in range(max(0, i - 5), i)))
    check("history keeps recent cities from coming back", rep, 0)
    small = collections.deque([c[0] for c in REGIONS["hongkong_macau"][1]], maxlen=5)
    check("history cannot lock up a tiny pool", len(pick_place(random.Random(1), {"hongkong_macau": 1}, small)), 3)
    # ---- URLs and pages
    check("url building", build_url(35.68, 139.76, 123.4),
          "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=35.680000,139.760000&heading=123&pitch=0&fov=90")
    check("url building without heading", build_url(-33.5, -70.25),
          "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=-33.500000,-70.250000")
    maps = "https://www.google.com/maps/"
    shapes = [
        (maps + "@35.6813,139.7671,3a,75y,212.5h,90t/data=!3m7!1e1!3m5!1sAF1QipOabcdefghijklmnopqrstuv!2e10!7i16384!8i8192",
         ("AF1QipOabcdefghijklmnopqrstuv", 212.5, 35.6813, 139.7671)),
        (maps + "@35.681300,139.767100,3a,90y,45.00h,85.5t/data=!3m6!1e1!3m4!1sCAoSLEFGMVFpcE5xZ2hpams!2e0!7i13312!8i6656"
         "?entry=ttu",
         ("CAoSLEFGMVFpcE5xZ2hpams", 45.0, 35.6813, 139.7671)),
        (maps + "@-33.8688,151.2093,3a,75y,0h,90t/data=!3m6!1e1!3m4!1sabcdEFGH_-12345678901!2e0!7i16384!8i8192",
         ("abcdEFGH_-12345678901", 0.0, -33.8688, 151.2093)),
        (maps + "@?api=1&map_action=pano&viewpoint=35.68,139.76", ("", None, None, None)),
        (maps + "place/Tokyo/@35.68,139.76,14z/data=!3m1!4b1!4m6!3m5!1s0x60188bfbd89f700b:0x277c49ba34ed38"
         "!8m2!3d35.68!4d139.76",
         ("", None, 35.68, 139.76)),
        (maps + "@35.1,139.2,3a,75y,359.99h,90t/data=!3m8!1e1!3m6!1sXyZ_-abcdefghijklmnop!2e0",
         ("XyZ_-abcdefghijklmnop", 359.99, 35.1, 139.2)),
        ("", ("", None, None, None)),
        ("about:blank", ("", None, None, None)),
    ]
    for url, want in shapes:
        d = parse_url(url)
        check("parse " + url[28:72], (d["pano"], d["heading"], d["lat"], d["lng"]), want)
    check("classify: normal page", classify(maps + "@1,2,3a,75y,1h,90t/data=!3m1!1sAF1QipOabcdefghij", "Tokyo"), "ok")
    check("classify: sorry page", classify("https://www.google.com/sorry/index?continue=x"), "verify")
    check("classify: unusual traffic", classify(maps, "Our systems have detected unusual traffic"), "verify")
    check("classify: consent", classify("https://consent.google.com/m?continue=x"), "consent")
    check("classify: sign-in", classify("https://accounts.google.com/v3/signin"), "signin")
    check("classify: no imagery", classify(maps + "@1,2,15z", "Sorry, we have no imagery here."), "nopano")
    check("classify: no street view", classify(maps + "@1,2,15z", "Street View is not available at this location"), "nopano")
    check("lat,lon text", (parse_latlon("35.68, 139.76"), parse_latlon("-33.8 151.2"), parse_latlon("Tokyo"),
        parse_latlon("95,10")),
          ((35.68, 139.76), (-33.8, 151.2), None, None))
    # ---- options
    o = clean_options({"speed": "warp", "turn_rate": 3, "hop_minutes": 99, "browser": "ie", "show_window": 1, "regions": "x",
                       "start": "  Taipei   101 "})
    check("options fall back", (o["speed"], o["turn_rate"], o["hop_minutes"], o["browser"], o["show_window"], o["regions"],
        o["start"]),
          ("normal", "normal", 60, "auto", False, DEFAULT_REGION_LINES, "Taipei 101"))
    check("hop 0 and a float", (clean_options({"hop_minutes": 0})["hop_minutes"],
        clean_options({"hop_minutes": 7.9})["hop_minutes"]), (0, 7))
    check("the defaults are clean", clean_options({}), OPTION_DEFAULTS)
    # ---- walking on a fake browser and a fake clock
    def make(seed=1, opts=None, **kw):
        c = FakeClock()
        FakeBrowser.made, FakeBrowser.dead_after = [], kw.pop("dead_after", None)
        FakeBrowser.fail_starts = kw.pop("fail_starts", 0)
        op = dict(OPTION_DEFAULTS, hop_minutes=0)
        op.update(opts or {})
        holder = dict(opts=op, find="/fake/chrome")
        prof = kw.pop("profile", None) or os.path.join(tempfile.gettempdir(), "sw_never_made")
        a = App(persist=False, clock=c, rng=random.Random(seed), sleep=c.sleep, make_browser=lambda path: FakeBrowser(c),
                find=lambda pref: holder["find"], options=lambda: holder["opts"], profile=prof, **kw)
        a.holder = holder
        return a, c
    def run(a, c, n, until=None):
        """Tick until n steps (moved or blocked) happened, or until(a); the clock moves 0.2 s whenever nothing happened."""
        evs, steps = [], 0
        for _ in range(600000):
            t0 = a.walk.total
            a.tick()
            new = a.walk.total - t0
            if new:
                evs += list(a.walk.log)[-new:]
                stamps.extend((e, c.t) for e in list(a.walk.log)[-new:])
            else:
                c.t += 0.2
            steps = sum(1 for e in evs if e in ("moved", "blocked"))
            if (until and until(a)) or (not until and steps >= n):
                break
        return evs
    stamps = []
    a, c = make()
    a.tick()
    check("first tick starts the browser", (len(FakeBrowser.made), a.browser is not None, a.browser.visible,
        a.browser.css == HIDE_CSS),
          (1, True, False, True))
    check("gpu fallbacks are passed on", "--enable-unsafe-swiftshader" in a.browser.extra, True)
    a.tick()
    b = a.browser
    check("jumped to a place and is walking", (a.walk.state, a.walk.pano != "", a.walk.place in [x[0] for x in all_cities]),
          ("walking", True, True))
    check("goto used the pano URL", b.calls[0][1].startswith("https://www.google.com/maps/@?api=1&map_action=pano&view"), True)
    evs = run(a, c, 400)
    check("walks forward without blocks in a free corridor", (sum(1 for e in evs if e == "moved") >= 400, "blocked" in evs),
        (True, False))
    check("forward is ArrowUp only", set(x[1] for x in b.calls if x[0] == "key"), {"ArrowUp"})
    check("turns hold only ArrowLeft / ArrowRight", set(x[1] for x in b.calls if x[0] == "hold") <= {"ArrowLeft",
        "ArrowRight"}, True)
    for rate_name, rate in TURN_RATES.items():
        a, c = make(seed=11, opts={"turn_rate": rate_name, "speed": "fast"})
        evs = run(a, c, 3000)
        turns, looks = sum(1 for e in evs if e.startswith("turn")), sum(1 for e in evs if e.startswith("look"))
        mv = sum(1 for e in evs if e == "moved")
        check("turn share at %s is about %.2f" % (rate_name, rate), close(turns / max(1, mv - looks), rate, 0.04), True)
        check("look-arounds every 8-15 steps at %s" % rate_name, mv / 15.0 - 3 <= looks <= mv / 8.0 + 3, True)
    a, c = make(seed=5)
    evs = run(a, c, 1500)
    gaps, cur = [], 0
    for e in evs:
        if e == "moved":
            cur += 1
        elif e.startswith("look"):
            gaps.append(cur)
            cur = 0
    check("each look-around follows 8 to 15 steps", (all(8 <= g <= 15 for g in gaps[1:]), len(gaps) > 80), (True, True))
    degs = [abs(int(e.split(":")[1])) for e in evs if e.startswith("turn")]
    check("turns are 20-45 degrees or a 90 degree corner", all(20 <= d <= 45 or d == 90 for d in degs), True)
    check("about a quarter of the turns are corners", close(sum(1 for d in degs if d == 90) / len(degs), CORNER_SHARE,
        0.05), True)
    check("look-arounds are 60-120 degrees",
        all(60 <= abs(int(e.split(":")[1])) <= 120 for e in evs if e.startswith("look")), True)
    check("a 90 degree corner holds the key 1500 ms", any(x[0] == "hold" and x[2] == 1500 for x in a.browser.calls), True)
    check("both turn directions are used", {x[1] for x in a.browser.calls if x[0] == "hold"}, {"ArrowLeft", "ArrowRight"})
    # step timing: slow = 6 s +-25 %, plus the time to settle
    a, c = make(seed=2, opts={"speed": "slow"})
    stamps[:] = []
    run(a, c, 200)
    t = [x[1] for x in stamps if x[0] == "moved"]
    gaps = [t[i + 1] - t[i] for i in range(len(t) - 1)]
    check("slow steps are 6 s +-25 % plus settling", (min(gaps) >= 4.5 + SETTLE_S - 0.01, close(sum(gaps) / len(gaps),
        6.0 + SETTLE_S, 1.0)), (True, True))
    # blocked -> rotate -> retry -> jump
    a, c = make(seed=4, dead_after=3)
    a.tick(); a.tick()
    b = a.browser
    gotos = lambda: sum(1 for x in b.calls if x[0] == "goto")
    evs = run(a, c, 0, until=lambda ap: gotos() >= 2)
    kinds = [e for e in evs if e in ("moved", "blocked") or e.startswith("jump:")]
    check("dead end: 3 moves, 3 blocked, then a jump", kinds[:7], ["moved", "moved", "moved", "blocked", "blocked",
        "blocked", "jump:blocked"])
    check("blocked steps rotate 90-180 degrees (key held 1.5-3 s)",
          sum(1 for i, e in enumerate(evs) if e.startswith("turn") and 90 <= abs(int(e.split(":")[1])) <= 180), 2)
    check("a click on the empty edge was tried once", b.calls.count(("click", 6, VIEW[1] // 2)), 1)
    # hop timer
    a, c = make(seed=6, opts={"hop_minutes": 5})
    a.tick(); a.tick()
    t_start, b = c.t, a.browser
    run(a, c, 0, until=lambda ap: sum(1 for x in b.calls if x[0] == "goto") >= 2)
    check("hop after 5 minutes", (close(c.t - t_start, 300, 12), "jump:hop" in a.walk.log), (True, True))
    a, c = make(seed=6, opts={"hop_minutes": 0})
    a.tick(); a.tick(); b = a.browser
    t0 = c.t
    while c.t - t0 < 3600:
        a.tick(); c.t += 0.5
    check("hop 0 never jumps", sum(1 for x in b.calls if x[0] == "goto"), 1)
    # no imagery: a jump that lands nowhere is followed by another
    a, c = make(seed=8)
    a.tick()
    a.browser.nopano_next = 2
    a.tick()
    check("no street view at the first point", (a.walk.state, a.walk.log[-1]), ("nopano", "nopano"))
    check("the intro screen comes first", a.snapshot()["state"], "intro")
    c.t += 7
    check("then the NO STREET VIEW screen", a.snapshot()["state"], "nopano")
    a.tick()
    check("second try: nothing again", a.walk.state, "nopano")
    c.t += 3
    a.tick()
    check("third try works", (a.walk.state, a.walk.log[-1]), ("walking", "jumped"))
    # verify / captcha: pause and resume
    a, c = make(seed=9)
    a.tick(); a.tick(); b = a.browser
    for _ in range(5):
        a.tick(); c.t += 5
    b.mode = "captcha"
    run(a, c, 0, until=lambda ap: ap.walk.state == "verify")
    check("captcha page pauses the walk", (a.walk.state, a.walk.log[-1]), ("verify", "verify:verify"))
    c.t += 7
    sn = a.snapshot()
    check("snapshot says verify", (sn["state"], sn["window"]), ("verify", False))
    nk = len([x for x in b.calls if x[0] in ("key", "hold")])
    for _ in range(50):
        a.tick(); c.t += 2
    check("no keys are sent while paused", len([x for x in b.calls if x[0] in ("key", "hold")]), nk)
    b.mode = "ok"
    for _ in range(10):
        a.tick(); c.t += 2
        if a.walk.state == "walking":
            break
    check("walking resumes once the page is normal", (a.walk.state, a.walk.log[-1]), ("walking", "resume"))
    b.mode = "consent"
    run(a, c, 0, until=lambda ap: ap.walk.state == "verify")
    check("a consent page also pauses", a.walk.log[-1], "verify:consent")
    # browser death and back-off
    a, c = make(seed=10, fail_starts=3)
    times = []
    for _ in range(400):
        n0 = len(FakeBrowser.made)
        a.tick()
        if len(FakeBrowser.made) != n0:
            times.append(c.t - 1000.0)
        if a.browser is not None:
            break
        c.t += 0.5
    check("failing starts back off 2, 4, 8 s", ([round(times[i + 1] - times[i]) for i in range(len(times) - 1)],
        a.browser is not None),
          ([2, 4, 8], True))
    a.tick(); a.tick()
    b1 = a.browser
    b1.alive_flag = False
    a.tick()
    check("a dead browser is dropped", (a.browser, b1.running), (None, False))
    c.t += 1
    a.tick()
    check("... not restarted at once", a.browser, None)
    c.t += backoff(a.fails)
    a.tick()
    check("... restarted after the back-off", (a.browser is not None and a.browser is not b1), True)
    a.tick()
    check("... and walks again", a.walk.state, "walking")
    check("back-off grows and is capped at 60 s", (backoff(1), backoff(3), backoff(20)), (2.0, 8.0, 60.0))
    # offline, and a hung page
    a, c = make(seed=12)
    a.tick(); a.tick(); b = a.browser
    def boom(url): raise CdpError("navigate: net::ERR_INTERNET_DISCONNECTED")
    b.goto = boom
    a.walk.hop, a.walk.hop_at = 1, 0.0
    a.tick()
    check("no network: OFFLINE and the browser stays", (a.walk.state, a.browser is b), ("offline", True))
    c.t += 7
    check("offline screen", a.snapshot()["state"], "offline")
    del b.goto
    c.t += 16
    a.tick()
    check("back online: jumps again", a.walk.state, "walking")
    a.walk.hop = 0
    def hang(*x, **y): raise CdpTimeout("no answer")
    b.key = hang
    a.walk.next_at = 0.0
    a.tick()
    check("a hung page restarts the browser", (a.browser, a.fails), (None, 1))
    # options: show_window, browser, speed
    a, c = make(seed=13)
    a.tick(); a.tick(); b1 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], show_window=True, speed="fast")
    c.t += 5
    a.tick()
    check("show_window restarts the browser, visible", (a.browser is not b1, b1.running, a.browser.visible), (True, False,
        True))
    check("... in sign-in mode, without hiding CSS", (a.walk.hold, a.browser.css, a.walk.speed), (True, "", SPEEDS["fast"]))
    check("... it opens the sign-in page first", a.browser.calls[0], ("goto", SIGNIN_URL))
    c.t += 7
    check("sign-in screen", a.snapshot()["state"], "signin")
    for _ in range(30):
        a.tick(); c.t += 3
    check("no walking while the window is shown", [x for x in a.browser.calls if x[0] in ("key", "hold")], [])
    b2 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], show_window=False)
    c.t += 5
    a.tick(); a.tick(); a.tick()
    check("hidden again: a headless browser walks", (a.browser is not b2, a.browser.visible, a.walk.state), (True, False,
        "walking"))
    b3 = a.browser
    a.holder["opts"] = dict(a.holder["opts"], browser="chrome")
    c.t += 5
    a.tick()
    check("a different browser choice restarts it", (a.browser is not b3, b3.running), (True, False))
    a.holder["opts"] = dict(a.holder["opts"], speed="slow", turn_rate="high", hop_minutes=9)
    c.t += 5
    a.tick()
    check("speed, turn rate and hop apply live", (a.walk.speed, a.walk.turn_rate, a.walk.hop), (6.0, 0.5, 9))
    a.holder["opts"] = dict(a.holder["opts"], regions=["taiwan=1"])
    c.t += 5
    a.tick()
    check("regions apply live", set(a.weights), {"taiwan"})
    # no browser installed
    a, c = make(seed=14)
    a.holder["find"] = None
    a.tick()
    c.t += 7
    check("no browser", (a.browser, a.snapshot()["state"]), (None, "nobrowser"))
    a.holder["find"] = "/fake/edge"
    c.t += 11
    a.tick()
    check("a browser installed later is found", a.browser is not None, True)
    # clear_login
    d = tempfile.mkdtemp(prefix="sw_prof_")
    try:
        open(os.path.join(d, "Cookies"), "w").close()
        a, c = make(seed=15, opts={"clear_login": True}, profile=d)
        a.tick()
        check("clear_login removes the profile folder at the start", os.path.exists(d), False)
        os.makedirs(d)
        open(os.path.join(d, "Cookies"), "w").close()
        a.drop_browser(c.t, planned=True)
        a.tick()
        check("... but only once per start", os.path.exists(os.path.join(d, "Cookies")), True)
        a, c = make(seed=15, profile=d)
        a.tick()
        check("without the option the profile stays", os.path.exists(os.path.join(d, "Cookies")), True)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # start places
    looked = []
    def geo(text):
        looked.append(text)
        return {"taipei 101": (25.0339, 121.5645)}.get(text.lower())
    a, c = make(seed=16, opts={"start": "Taipei 101"}, geocode=geo)
    a.tick(); a.tick()
    g = [x for x in a.browser.calls if x[0] == "goto"][0][1]
    check("a start place by name goes first", ("viewpoint=25.033900,121.564500" in g, a.walk.place, looked), (True,
        "TAIPEI 101", ["Taipei 101"]))
    a.walk.hop, a.walk.hop_at = 1, 0.0
    a.tick()
    g2 = [x for x in a.browser.calls if x[0] == "goto"][1][1]
    check("the second place is random again", ("viewpoint=25.033900" in g2, a.walk.place != "TAIPEI 101", looked), (False,
        True, ["Taipei 101"]))
    a, c = make(seed=16, opts={"start": "35.6586, 139.7454"}, geocode=geo)
    a.tick(); a.tick()
    check("a start place as lat,lon needs no lookup", ("viewpoint=35.658600,139.745400" in a.browser.calls[0][1],
        a.walk.place, len(looked)),
          (True, "35.6586, 139.7454", 1))
    a, c = make(seed=16, opts={"start": "Nowhere Land"}, geocode=geo)
    a.tick(); a.tick()
    check("an unknown start place: a random one instead", (a.walk.state, a.walk.place != "NOWHERE LAND"), ("walking", True))
    def geo_fail(text): raise OSError("net down")
    a, c = make(seed=16, opts={"start": "Paris"}, geocode=geo_fail)
    a.tick(); a.tick()
    check("a failing lookup does not stop the walk", (a.walk.state, list(a.errors)), ("walking", ["geocode: OSError"]))
    a.geo["paris"] = [48.85, 2.35]
    a.start_pending = True
    check("cached lookups are reused", a.take_start(), ("PARIS", 48.85, 2.35))
    a.holder["opts"] = dict(a.holder["opts"], start="Tokyo Tower")
    c.t += 5
    a.configure(c.t)
    check("a changed start text is queued again", a.start_pending, True)
    # capture and rendering
    a, c = make(seed=17)
    a.tick(); a.tick()
    a.capture_once()
    check("capture gives a decoded frame", a.frame is not None and len(a.frame) == FW * FH * 3, True)
    shot = [x for x in a.browser.calls if x[0] == "shot"][0]
    check("screenshots ask for the clipped middle", (shot[1:3], shot[3]), (SHOT, CLIP))
    check("the clip keeps the screen's aspect", close(CLIP[2] / CLIP[3], FW / FH, 0.01), True)
    c.t += 7
    a.capture_once()
    s1 = a.snapshot()
    check("walking snapshot", (s1["state"], s1["place"] == a.walk.place, s1["dot"]), ("walking", True, "walk"))
    c.t += 30
    check("an old picture is not shown", a.snapshot()["state"], "loading")
    a.stop()
    check("stop closes the browser", a.browser, None)
    # drawing: every state stays inside the safe area
    frame = scene_frame("day")
    states = [sample("walking", frame=frame, place="TOKYO, JAPAN"),
              sample("walking", frame=frame, place="KUALA LUMPUR, MALAYSIA", dot="load"),
              sample("walking", frame=frame, place="X", show_name=False), sample("intro"), sample("intro", equal=True),
              sample("intro", problems=["UNKNOWN MARS", "BAD WEIGHT TAIWAN"], count=3), sample("nobrowser"), sample("signin"),
              sample("verify"), sample("verify", window=True), sample("nopano", place_now="HONG KONG ISLAND"),
                  sample("offline"),
              sample("loading"), sample("loading", place_now="JOHANNESBURG, SOUTH AFRICA"), sample("walking", frame=None)]
    for i, s in enumerate(states):
        cv = render(s)
        outside = any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1,
            W)) for k in range(3))
        check("state %d (%s) stays inside the safe area" % (i, s["state"]), outside, False)
    check("a snapshot is plain data", all(type(v) in (str, bool, int, float, list, bytes,
        type(None)) for v in states[0].values()), True)
    if ok:
        print("streetwalk sim: ok")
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
        keyless = not KEYS and not globals().get("INS_KEYS")          # no keys: no INS layer, F12 / Ctrl+Alt+Q only
        start_hook(KEYS, REPEAT, globals().get("watch_key"), None if keyless else ins_table(KEYS, globals().get("INS_KEYS")))
        print("Running. F12 or Ctrl+Alt+Q quits." if keyless else "Running. F12, INS+Esc or Ctrl+Alt+Q quits.")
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
