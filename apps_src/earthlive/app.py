"""ROG AZOTH II Live Earth.

Recent pictures of the whole Earth from space, refreshed by themselves: NASA's EPIC camera on DSCOVR (the sunlit side,
a dozen or so pictures a day, so you can watch the Earth turn), Japan's Himawari-9 over East Asia and Taiwan (every
10 minutes), and NOAA's GOES-19 and GOES-18 full disks over the Americas and the Pacific (every 10 minutes).
The corners name the source, the time the picture was taken (UTC) and how old it is.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / LEFT next / previous EPIC picture of the day (other views: next / previous view)
  INS+ENTER play today's EPIC pictures one after another (and stop)   INS+ESC quit
  Spare keys: F9 next view   F11 next picture   F8 previous picture   F10 play / stop   F12 quit
Sources (free, no key): epic.gsfc.nasa.gov (NASA EPIC team, "natural colour" thumbnails), himawari8-dl.nict.go.jp
(NICT's real-time Himawari-9 true-colour pictures, data from the Japan Meteorological Agency), cdn.star.nesdis.noaa.gov
(NOAA/NESDIS STAR GeoColor). Only the view on show and the next one are fetched, each at most every 10 to 60 minutes
(store page option), at most 3 MB a picture; only the small scaled frames are kept.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, calendar, datetime, email.utils, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading
import time, urllib.error, urllib.request, zlib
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
APP = "earthlive"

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

# ---------------------------------------------------------------- the app
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F11", "INS+LEFT": "F8", "INS+ENTER": "F10", "INS+SPACE": "F10",
            "INS+BACKSPACE": None}
FW, FH = X1 - X0 + 1, H                # a picture covers the safe area, full height
ACCENT = SYS_CYAN
MAX_BYTES, TIMEOUT = 3000000, 20
MIN_GAP = 120                          # seconds: no source is asked more often than this, whatever happens
MAX_GAP = 1800                         # the longest wait after failures
EPIC_MIN = 30                          # EPIC publishes a few batches a day: its list is read at most every 30 min
FRAME_GAP = 1.0                        # seconds between two EPIC frame downloads (stepping / playing)
FRAME_RETRY = 600                      # a frame that failed is tried again after this
ANIM_S = 0.6                           # one EPIC picture per sent frame (about 1.8 frames a second)
ANIM_MAX_S = 600                       # playing stops by itself after 10 minutes
HINT_S, OVERLAY_S, OPTS_S = 6, 2.5, 10
EVERY = (10, 30, 60)
OPTION_DEFAULTS = {"views": [], "every": 30, "fit": "fit"}
EPIC_API = "https://epic.gsfc.nasa.gov/api/natural"
EPIC_IMG = "https://epic.gsfc.nasa.gov/archive/natural/%04d/%02d/%02d/%s/%s.%s"
HIMA_LATEST = "https://himawari8-dl.nict.go.jp/himawari8/img/D531106/latest.json"
# level 2d = the full disk as 2 x 2 tiles of 550 px; tile 0_0 (top left) is East Asia: China, Korea, Japan, Taiwan
HIMA_TILE = "https://himawari8-dl.nict.go.jp/himawari8/img/D531106/2d/550/%04d/%02d/%02d/%02d%02d%02d_0_0.png"
_STAR = "https://cdn.star.nesdis.noaa.gov/%s/ABI/FD/GEOCOLOR/"
# id, name in the corner, credit, kind, picture URLs (tried in order: the smallest that looks good first)
VIEWS = [
    ("epic", "EPIC", "NASA", "epic", ()),
    ("himawari", "HIMAWARI-9", "NICT/JMA", "himawari", ()),
    ("goes", "GOES-19", "NOAA", "plain", (_STAR % "GOES19" + "678x678.jpg", _STAR % "GOES19" + "1808x1808.jpg")),
    ("goeswest", "GOES-18", "NOAA", "plain", (_STAR % "GOES18" + "678x678.jpg", _STAR % "GOES18" + "1808x1808.jpg")),
]
VIEW_IDS = [v[0] for v in VIEWS]
NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    every = o["every"]
    o["every"] = int(every) if type(every) in (int, float) and int(every) in EVERY else OPTION_DEFAULTS["every"]
    o["fit"] = o["fit"] if o["fit"] in ("fill", "fit") else "fit"
    want = []
    for x in o["views"] if isinstance(o["views"], list) else []:
        k = str(x).strip().lower()
        if k in VIEW_IDS and k not in want:
            want.append(k)
    o["views"] = want or list(VIEW_IDS)
    return o

# ---------------------------------------------------------------- the sources' answers
def utc_epoch(text):
    """"2025-12-02 03:12:45" (UTC) -> epoch seconds, or None."""
    try:
        t = datetime.datetime.strptime(str(text).strip()[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None
    return calendar.timegm(t.timetuple())

def parse_epic(js):
    """EPIC's list of the latest day's pictures -> [(image name, epoch, longitude under the camera)], oldest first.
    Entries with an odd name or date are left out."""
    out = []
    for e in js if isinstance(js, list) else []:
        if not isinstance(e, dict):
            continue
        name, when = e.get("image"), utc_epoch(e.get("date"))
        if not isinstance(name, str) or not NAME_RE.match(name) or when is None:
            continue
        c = e.get("centroid_coordinates")
        lon = c.get("lon") if isinstance(c, dict) else None
        out.append((name, when, float(lon) if isinstance(lon, (int, float)) and not isinstance(lon, bool) else None))
    out.sort(key=lambda x: x[1])
    return out

def epic_url(name, when, kind="thumbs"):
    """The archive's address of one picture: "thumbs" (small JPEG), "jpg" (2048 px JPEG)."""
    t = time.gmtime(when)
    return EPIC_IMG % (t.tm_year, t.tm_mon, t.tm_mday, kind, name, "jpg")

def parse_himawari(js):
    """NICT's latest.json ({"date": "2025-12-02 03:20:00", "file": ...}) -> epoch of the newest picture, or None."""
    return utc_epoch(js.get("date")) if isinstance(js, dict) else None

def himawari_url(when):
    t = time.gmtime(when)
    return HIMA_TILE % (t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)

def hhmm(when):
    t = time.gmtime(when)
    return "%02d:%02d UTC" % (t.tm_hour, t.tm_min)

def age_text(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return "NOW"
    if s < 3600:
        return "%dM AGO" % (s // 60)
    if s < 86400 * 2:
        return "%dH AGO" % (s // 3600)
    return "%dD AGO" % min(999, s // 86400)

def lon_text(lon):
    if lon is None:
        return ""
    lon = (lon + 180) % 360 - 180
    return "%d°%s" % (abs(round(lon)), "E" if lon >= 0 else "W")

# ---------------------------------------------------------------- fetching
def http_date(value):
    try:
        d = email.utils.parsedate_to_datetime(value)
        return d.timestamp() if d.tzinfo else None
    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def fetch_image(url, since=None, limit=MAX_BYTES, timeout=TIMEOUT):
    """(bytes, Last-Modified epoch or None). With `since`, asks If-Modified-Since: (None, since) when unchanged."""
    headers = {"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "image/*"}
    if since:
        headers["If-Modified-Since"] = email.utils.formatdate(since, usegmt=True)
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
            modified = r.headers.get("Last-Modified") if r.headers else None
    except urllib.error.HTTPError as e:
        if e.code == 304 and since:
            return None, since
        raise
    if len(data) > limit:
        raise ValueError("too large")
    return data, http_date(modified) if modified else None

def error_kind(e):
    """"net" when the internet could not be reached, "bad" when the source answered with nothing usable."""
    if isinstance(e, urllib.error.HTTPError):
        return "bad"
    if isinstance(e, (urllib.error.URLError, OSError)):
        return "net"
    return "bad"

class Feed:
    """What is known about one view: its picture(s), when it was taken, and when to ask again."""
    def __init__(self):
        self.frame, self.taken, self.fails, self.next_try, self.err = None, 0.0, 0, 0.0, ""
        self.url, self.modified = "", None
        self.items, self.frames, self.idx, self.lost = [], {}, -1, {}   # EPIC: the day's pictures
    def due(self, now):
        return now >= self.next_try
    def ok(self, now, every_s):
        self.fails, self.err = 0, ""
        self.next_try = now + max(MIN_GAP, every_s)
    def fail(self, now, kind):
        self.fails += 1
        self.err = kind
        self.next_try = now + min(MAX_GAP, MIN_GAP * 2 ** (self.fails - 1))
    def failed(self):
        return self.frame is None and not self.frames and self.fails > 0

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, clock=time.time, fetch=fetch_image, fetch_json=None, decode=None, options=None):
        """clock: wall time in seconds; fetch(url, since) -> (bytes or None, time or None); fetch_json(url) -> data;
        decode(bytes, fit) -> frame or None; options() -> the store page's options (for the checks)."""
        self.clock, self.fetch = clock, fetch
        self.fetch_json = fetch_json or http_json
        self.decode = decode or (lambda data, fit: load_frame(data, FW, FH, fit))
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.views, self.feeds, self.pos = [], {}, 0
        self.every, self.fit, self.net_fails = 30, "fit", 0
        self.anim, self.anim_at, self.next_frame_at = False, 0.0, 0.0
        now = clock()
        self.next_opts, self.hint_until, self.overlay_until = 0.0, now + HINT_S, 0.0
        self._configure(now)
    def _configure(self, now):
        """Take the store page's options (again): read every few seconds, so a change works without a restart."""
        self.next_opts = now + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = clean_options({})
        with self.lock:
            if o["fit"] != self.fit:
                self.feeds = {}                                # frames were made for the other way of fitting
            self.every, self.fit = o["every"], o["fit"]
            views = [v for v in VIEWS if v[0] in o["views"]]
            views.sort(key=lambda v: o["views"].index(v[0]))
            if [v[0] for v in views] != [v[0] for v in self.views]:
                cur = self.views[self.pos][0] if self.views else None
                self.views = views
                ids = [v[0] for v in views]
                self.pos = ids.index(cur) if cur in ids else 0
                self.anim = self.anim and cur in ids
    def start(self):
        if self.thread is None:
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
            self.stopping.wait(0.2 if busy else 1.0)
    def every_s(self, view):
        return max(self.every, EPIC_MIN) * 60 if view[3] == "epic" else self.every * 60
    def wanted(self):
        """The views worth fetching now: the one on show and the next."""
        with self.lock:
            n = len(self.views)
            return [self.views[(self.pos + k) % n] for k in range(min(2, n))]
    def work(self):
        """One piece of background work (at most one or two requests). False when there was nothing to do."""
        now = self.clock()
        if now >= self.next_opts:
            self._configure(now)
        for view in self.wanted():
            with self.lock:
                feed = self.feeds.setdefault(view[0], Feed())
                if not feed.due(now):
                    continue
                feed.next_try = now + MIN_GAP                  # also while this fetch runs: never twice at once
                fit = self.fit
            try:
                self.refresh(view, feed, fit)
                kind = ""
            except Exception as e:
                kind = error_kind(e)
            done = self.clock()
            with self.lock:
                if self.feeds.get(view[0]) is not feed:
                    return True                                # the options changed meanwhile
                if kind:
                    feed.fail(done, kind)
                    self.net_fails = self.net_fails + 1 if kind == "net" else 0
                else:
                    feed.ok(done, self.every_s(view))
                    self.net_fails = 0
            return True
        return self.epic_frame_work(now)
    def picture(self, urls, since, fit):
        """The first of the URLs that gives a picture -> (frame or None when unchanged, its time or None)."""
        err = None
        for url in urls:
            try:
                data, taken = self.fetch(url, since)
                if data is None:
                    return None, taken
                frame = self.decode(data, fit)
                if frame is not None:
                    return frame, taken
                err = ValueError("unreadable picture")
            except Exception as e:
                err = e
        raise err or ValueError("no picture")
    def refresh(self, view, feed, fit):
        """Ask one source for news. Raises on failure (the caller backs off)."""
        now = self.clock()
        kind = view[3]
        if kind == "epic":
            items = parse_epic(self.fetch_json(EPIC_API))
            if not items:
                raise ValueError("no pictures listed")
            name, when, _ = items[-1]
            have = name in feed.frames
            frame = None if have else self.picture([epic_url(name, when), epic_url(name, when, "jpg")], None, fit)[0]
            with self.lock:
                names = {i[0] for i in items}
                shown = feed.items[feed.idx][0] if 0 <= feed.idx < len(feed.items) else None
                follow = shown is None or (feed.items and shown == feed.items[-1][0])   # was on the newest
                feed.frames = {k: v for k, v in feed.frames.items() if k in names}
                if frame is not None:
                    feed.frames[name] = frame
                feed.items = items
                ids = [i[0] for i in items]
                feed.idx = len(items) - 1 if follow or shown not in ids else ids.index(shown)
                feed.lost = {k: v for k, v in feed.lost.items() if k in names}
                feed.taken = when
            return
        if kind == "himawari":
            when = parse_himawari(self.fetch_json(HIMA_LATEST))
            if when is None or not (now - 7 * 86400 <= when <= now + 3600):
                raise ValueError("no usable time")
            if feed.frame is not None and when == feed.taken:
                return                                         # nothing new: no picture is fetched
            frame, _ = self.picture([himawari_url(when)], None, fit)
            with self.lock:
                feed.frame, feed.taken = frame, when
            return
        since = feed.modified if feed.frame is not None else None
        frame, modified = self.picture(view[4], since, fit)
        if frame is None:
            return                                             # 304: the same picture as before
        with self.lock:
            feed.frame, feed.modified = frame, modified
            feed.taken = modified if modified and now - 7 * 86400 <= modified <= now + 60 else now
    def missing_frame(self, feed, now):
        """The EPIC picture to download next: the one on show, then (while playing) the others in order."""
        n = len(feed.items)
        order = [feed.idx] + ([(feed.idx + k) % n for k in range(1, n)] if self.anim else [])
        for i in order:
            if 0 <= i < n:
                name = feed.items[i][0]
                if name not in feed.frames and now >= feed.lost.get(name, 0):
                    return feed.items[i]
        return None
    def epic_frame_work(self, now):
        with self.lock:
            if not self.views or self.views[self.pos][3] != "epic" or now < self.next_frame_at:
                return False
            feed = self.feeds.get(self.views[self.pos][0])
            item = self.missing_frame(feed, now) if feed else None
            if item is None:
                return False
            self.next_frame_at = now + FRAME_GAP
            fit = self.fit
        name, when, _ = item
        try:
            frame = self.picture([epic_url(name, when), epic_url(name, when, "jpg")], None, fit)[0]
        except Exception:
            frame = None
        with self.lock:
            if self.feeds.get(self.views[self.pos][0]) is feed:
                if frame is not None:
                    feed.frames[name] = frame
                else:
                    feed.lost[name] = self.clock() + FRAME_RETRY
        return True
    # ---- keys
    def _view(self, k):
        n = len(self.views)
        if n:
            self.pos = (self.pos + k) % n
        self.anim = False
    def _frame(self, k):
        """Step through the day's EPIC pictures; on other views, step through the views."""
        feed = self.feeds.get(self.views[self.pos][0]) if self.views else None
        if self.views and self.views[self.pos][3] == "epic" and feed and feed.items:
            feed.idx = (feed.idx + k) % len(feed.items)
            self.anim = False
        else:
            self._view(k)
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            if key == "F9":
                self._view(1)
            elif key == "F11":
                self._frame(1)
            elif key == "F8":
                self._frame(-1)
            elif key == "F10":
                if self.anim:
                    self.anim = False
                else:
                    if self.views and self.views[self.pos][3] != "epic":    # play is about EPIC: go there
                        ids = [v[3] for v in self.views]
                        if "epic" in ids:
                            self.pos = ids.index("epic")
                    feed = self.feeds.get(self.views[self.pos][0]) if self.views else None
                    self.anim = bool(feed and self.views[self.pos][3] == "epic")
                    self.anim_at, self.next_frame_at = now, 0.0
            self.overlay_until, self.hint_until = now + OVERLAY_S, 0.0
    # ---- what to show
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            if not self.views:
                return dict(state="loading", frame=None, name="", credit="", time="", age="", old=False, pos="", lon="",
                            anim=False, overlay=False, hint=now < self.hint_until, view=0, views=0, phase=0)
            view = self.views[self.pos]
            feed = self.feeds.get(view[0]) or Feed()
            frame, taken, pos, lon = feed.frame, feed.taken, "", ""
            if view[3] == "epic" and feed.items:
                n = len(feed.items)
                if self.anim:
                    if now - self.anim_at > ANIM_MAX_S:
                        self.anim = False
                    else:                                      # on to the next picture that is here already
                        steps = int((now - self.anim_at) / ANIM_S)
                        if steps:
                            self.anim_at += steps * ANIM_S
                            for k in range(1, n + 1):
                                if feed.items[(feed.idx + k) % n][0] in feed.frames:
                                    steps -= 1
                                    if steps <= 0:
                                        feed.idx = (feed.idx + k) % n
                                        break
                item = feed.items[feed.idx]
                frame, taken, pos, lon = feed.frames.get(item[0]), item[1], "%d/%d" % (feed.idx + 1, n), lon_text(item[2])
            if frame is not None:
                state = "show"
            elif feed.items and not feed.failed() and feed.idx >= 0:
                state = "loading"
            elif self.net_fails >= 2:
                state = "offline"
            elif feed.failed():
                state = "failed"
            else:
                state = "loading"
            old = frame is not None and now - taken > (2 * 86400 if view[3] == "epic" else 3 * self.every_s(view))
            return dict(state=state, frame=frame, name=view[1], credit=view[2],
                        time=hhmm(taken) if frame is not None else "", age=age_text(now - taken) if frame is not None else "",
                        old=old, pos=pos, lon=lon, anim=self.anim, overlay=now < self.overlay_until,
                        hint=now < self.hint_until, view=self.pos + 1, views=len(self.views),
                        phase=int(now) // 3 % 2 if now < self.hint_until else 0)

# ---------------------------------------------------------------- drawing
VEIL = 0.6

def keys_hint(phase=0):
    if phase:
        return "%s PLAY EPIC" % ins_label("F10", INS_KEYS)
    return "%s VIEW  %s %s STEP" % (ins_label("F9", INS_KEYS), ins_label("F8", INS_KEYS), ins_label("F11", INS_KEYS)[4:])

def pill(cv, text, x, y, colour, right=False):
    """Small text on a dark rounded veil, anchored at its left (or right) edge."""
    w = int(smooth_width(text, 7, 0.16)) + 8
    x = x - w if right else x
    cv.rrect(x, y, w, 11, 5.5, BLACK, VEIL)
    draw_smooth(cv, text, x + 4, y + 2, 7, colour, 0.16)
    return w

def globe(cv, cx, cy, r, c):
    """A small globe: a circle, the equator and two meridians."""
    cv.ring(cx, cy, r, 1.6, c)
    cv.polyline([(cx - r, cy), (cx + r, cy)], 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, -90, 90, 10), 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, 90, 270, 10), 1.2, c)

def render(s):
    cv = Canvas()
    if s["frame"] is None:
        colour, title, line = {"loading": (ACCENT, "LOADING", "FROM SPACE..."),
                               "failed": (SYS_ORANGE, "NO PICTURE", "TRYING AGAIN LATER"),
                               "offline": (SYS_RED, "OFFLINE", "TRYING AGAIN SOON")}.get(s["state"], (ACCENT, "", ""))
        header(cv, "LIVE EARTH", ACCENT, "%d/%d" % (s["view"], s["views"]) if s["views"] else "")
        globe(cv, L + 14, 33, 12, colour)
        draw_smooth(cv, title, L + 33, 22, fit_size(title, R - L - 33, (9, 8, 7)), colour, 0.17)
        draw_smooth(cv, s["name"], L + 33, 36, fit_size(s["name"], R - L - 33, (8, 7)), LABEL, 0.15)
        csmooth(cv, line, 57, 7, LABEL2, 0.15)
        footer(cv, keys_hint(s["phase"]) if s["hint"] or s["overlay"] else s["credit"], GRAY1)
        return cv
    f, n = s["frame"], FW * 3
    for y in range(FH):
        i = (y * W + X0) * 3
        cv.px[i:i + n] = f[y * n:(y + 1) * n]
    pill(cv, s["name"], X0 + 1, 1, LABEL)
    if s["anim"]:                                              # playing: a play sign and which picture
        w = pill(cv, "  " + s["pos"], X1, 1, LABEL, True)
        x0 = X1 - w + 4
        for r in range(7):
            k = max(1, int(5 * (1 - abs((r + 0.5) / 7 * 2 - 1)) + 0.5))
            cv.rect(x0, 3 + r, k, 1, ACCENT)
    elif s["overlay"] and s["pos"]:
        pill(cv, s["pos"], X1, 1, LABEL, True)
    elif s["overlay"]:
        pill(cv, "%d/%d" % (s["view"], s["views"]), X1, 1, LABEL, True)
    elif s["lon"]:
        pill(cv, s["lon"], X1, 1, LABEL2, True)
    else:
        pill(cv, s["credit"], X1, 1, LABEL2, True)
    if s["hint"]:
        text = keys_hint(s["phase"])
        w = int(smooth_width(text, 7, 0.16)) + 8
        cv.rrect(int(CX - w / 2), 74, w, 11, 5.5, BLACK, VEIL)
        csmooth(cv, text, 76, 7, SYS_YELLOW, 0.16)
    else:
        pill(cv, s["time"], X0 + 1, 74, ACCENT)
        pill(cv, s["age"], X1, 74, SYS_ORANGE if s["old"] else LABEL2, True)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def mix(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

# land of the Earth on a 1-degree grid (Natural Earth 1:110m, public domain): 180 rows from 90N, 360 bits
# a row from 180W, zlib, base64; only for the sample pictures
LAND = (
    "eNrtmU9r3UYQwEeW8XNax/KtgRjLpYceawjUKXEsQw/5Cj0U4tIv4P6BOMRYCy3kmGsPpYZ+gh57KK1CDr4EnGNvlptS5xDIui54Tdaa7mq1/7Sr12d6zYLN"
    "e3o/jWZmZ2dnRwBvRnwUWAMgkknYEhH5PfFvAnaEZnjXt2Jwblgqvt0Vd7Q3JTzC3hQwK1q4AkjRMGUdsEvFg1f4m5IsLExa8Uq9QHS2Dr/mTWZg2GX6p2Q3"
    "8MTZHcQmRa0GLKrL4r6vpEZp5cDv4XFrWKklK5tZa3cjnoxW86RZh0Nkcl5ceKmdKcml51Z0go9PEQ87/5nL27DRmnHCEmq1SLE5xlKIlL8Z6wXxoNULedIa"
    "UkNCJIwnWAilLTxLBNxZjFzosiGtLPAFfPQQ8a7wMpFz3ihHiAfvpK9tDNCpVIYZPpIIPhdOk3CtrJB2OiziaVPr+OHl6RFWiXaG0OeoLtEfPLGfn+9JJWkX"
    "23jxCvvjof1ICjmH1dz3XXCPG6+/wZ/FcyCXFuJxE/KPnJg/wxcy2jIZC3gQEQcn5uPBVk5B+GJUS/siejQihPSopNcKFQMljyltlx6H682GhjEG15BZOG0W"
    "IFchV4bmZWICZvDgioFvmsXAiwD+UVz/oFZR3AiNuoBLyX2e+yi5tt4uSAoquMRca7jOWNlzhEoM+QaoKadJF3AwquapD3PByF+kNHVlX6+orMp6QcRUsuli"
    "v52VLjwhp1k/FJaTRq+qQktW2eI2C32c6ESSqFR0bGAewBRMLsisbnLcwHGwcepKt9iD8VOYbhuV16aKcbAWRbHLOcF4AU5GUuPEgxsHXg7hi3m9FbXWWm0a"
    "d7Mw8WLhA6wtzDZDmIGF98vK8dzXgRrNpmbPDpDktQPzANZXxIZxjKORVaN5zELJRou5c8Q9mtu89SyAmdke5qRQ5sBVYKC+UtC5/NRx3RmFMTCb5SLbUg3/"
    "yRLS2+TtzpPTVXbfkdzwt4lXPXjwAa58ITQ18FpGgl2emAKhgSVnZdE1DGFw4FkHZreaoNjgzq1enLIRdeFU1xnaAkqd5cJHrueUmNqBz9HZqXgKY+FePvKH"
    "uPQH9b3uZbpe6cVM6aRNez0suYYve8v3AntrQo9bAr7nFW1iuZZOOeYXajV82Id1iP7TgxcFPOMlM7GrsE77lz14prQ6dwILbDr4qcFmNWwycAfviUlXWs/Z"
    "kq6biPp2Trw5ORRwIVWns3bySAfv6AgotORGfKQmQbRw1a277bTx1DgQk5FhVXLXc92mIwKxq1FzvR9x4UUomno+LJ9pOuvBx2LmWhgCGKzrO/i5LCek2mQp"
    "gG/Y9dpVW+LCiMEqksUATgxc2GBLpSYkVAP6kmWwCTjFKgvhjLzlw08ELKuAaq4KjxOk9OG8rV3TvHonhFPSZY6RcwSRMKxG4IseLCdU6DwPn29GLOwSWOrA"
    "ohj6Fj4OTx/CoyrpJs46/VRo11Z6gR56I3XgRUhqeBKHldKFqupYuzQW64RuxOFW6XVV9KjQXKJpRLCFuzWrmIxm1cAhjzjZQMEjerdeiMO1A6sbU1Y+/SR+"
    "IqwcWJ9WEL+Lw9zqrDMDLQ+vV/GzpoV17mTlXvpXHGZGDZ07efHL1VfVSgzmJkVreD3/YRfZYnDuNpomTqJdm9qDQ74YPR8TDet5y+E6vM9PY5I75zmSxQoX"
    "x4ij3kE/i8Myq6UIdQwmfRiKXTo6JddiDYAQBnGA/axejMFmK7R71BUC79YzYYjqSfZgSNhWLJ5d2O4OaQgnzm4qZ9Amz9XLwCXdAVgJEocbG7ajgLyFSX8K"
    "mYUb+8hGwAtpMCsWPuKO5fLGmcDRFibcuT4OluqDW2CFDaORneRSbNzMNZxANQZG06ZIVTDWg4mjcOAu46yEMAzCoc58CGYRmBqYGyUngNlAoRqBcwdOo3Bm"
    "4WwS2OpJo6HrwZWB6/+WTAxQ+5JZBLa2Egem4+EUvUqkCOpRAZvF4fbckr+FJwVcBdVrbNSqBbfZg+lAazOR8FbYRR2AhQ7rE8Jtd6MH88EW65T425kUvirc"
    "/rt/pHg5CItjW+LPS8mGO70EEt/P5aB9kMrmy6SwLeEng9cHqtHoWOvB9SWa5iFcjYFJGG8wLgAmVyO9hNJlQiaHi0uwkF/Gddll4Dfjf4xLzUp1Cbi3crbV"
    "a5lpUZhEYD8jpfLrNWgbppFcRXs9j0OSDfRDAKbdjDQjuaqIv3KS9pmHLdxRBfI+eu+cPLh72LTpIe17nWKb+Z6JNdj47cm2ExF795XRZSib/rsxjMDZznJm"
    "v+dxltu+UW4dNADTXo+JDvSITck+k/haJThG5ZH7PgGmocAxks/s10rmmcH3LTJ8t50HpSKRIo71nJ2j8iGSoRc6rG/QOZSDL394tJU3NIRFyxPDHNx3NW/G"
    "v2y5fSI="
)
_LAND_BITS = {}

def is_land(lat, lon):
    """True on land, from the 1-degree grid (decoded once)."""
    if "b" not in _LAND_BITS:
        _LAND_BITS["b"] = zlib.decompress(base64.b64decode("".join(LAND)))
    b = _LAND_BITS["b"]
    row, col = min(179, max(0, int(90 - lat))), int(lon + 180) % 360
    return b[row * 45 + col // 8] >> (7 - col % 8) & 1 == 1

def earth(nx, ny, lon0, lat0=0.0):
    """The colour of the Earth seen from far away (orthographic, centred on lat0, lon0) at (nx, ny) on a disk of
    radius 1, y downwards; None off the disk. Land from the grid, made-up clouds: only for the sample pictures."""
    d2 = nx * nx + ny * ny
    if d2 >= 1:
        return None
    rho, x, y = math.sqrt(d2), nx, -ny
    p0 = math.radians(lat0)
    if rho < 1e-9:
        lat, lon = p0, math.radians(lon0)
    else:
        c = math.asin(rho)
        lat = math.asin(math.cos(c) * math.sin(p0) + y * math.sin(c) * math.cos(p0) / rho)
        lon = math.radians(lon0) + math.atan2(x * math.sin(c),
                                              rho * math.cos(c) * math.cos(p0) - y * math.sin(c) * math.sin(p0))
    dlat, dlon = math.degrees(lat), (math.degrees(lon) + 180) % 360 - 180
    if dlat < -62 or (dlat > 60 and -60 < dlon < -18):
        col = (232, 236, 242)                                  # Antarctica, Greenland
    elif is_land(dlat, dlon):
        dry = max(0.0, 1 - abs(abs(dlat) - 24) / 12.0)
        col = mix((58, 96, 46), (192, 160, 112), dry + 0.15 * math.sin(dlon * 0.4))
        if abs(dlat) > 55:
            col = mix(col, (120, 116, 104), (abs(dlat) - 55) / 15.0)
    else:
        col = mix((10, 36, 96), (22, 70, 140), 0.5 + 0.4 * math.sin(lat * 5 + lon * 2))
    w = lon + 0.5 * math.sin(lat * 6)
    cloud = (math.sin(4 * w + 3 * math.sin(3 * lat)) * math.cos(7 * lat + math.sin(5 * w))
             + 0.5 * math.sin(13 * lat + 6 * w) + (0.6 if abs(dlat) < 8 else 0.0)
             + (0.45 if 40 < abs(dlat) < 62 else -0.2))
    col = mix(col, (240, 243, 248), (cloud - 0.45) * 1.4)
    col = mix(col, (120, 170, 235), max(0.0, d2 - 0.75) * 2.4)    # the blue edge of the atmosphere
    return mix(col, (0, 0, 0), max(0.0, d2 - 0.92) * 5)

def painted_disk(lon0, lat0=0.0):
    """A frame as the decoder makes it with fit="fit": the disk, 86 px, in the middle of black bars."""
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            c = earth((x + 0.5 - FW / 2.0) / 42.5, (y + 0.5 - FH / 2.0) / 42.5, lon0, lat0) or (0, 0, 0)
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

def painted_quadrant():
    """Himawari's top-left tile with fill: the disk's north-west quarter, its edge arc against black space."""
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            u, v = (x + 0.5) / FW, 0.5 + (y + 0.5 - FH / 2.0) / FW
            c = earth((u * 0.5 - 0.5) / 0.49, (v * 0.5 - 0.5) / 0.49, 140.7) or (0, 0, 0)
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

T0 = 1796184000.0                       # 2026-12-02 04:00 UTC
EPIC_SAMPLE = [{"identifier": "20261201%02d%02d00" % (h, m), "image": "epic_1b_20261201%02d%02d00" % (h, m),
                "caption": "This image was taken by NASA's EPIC camera onboard the NOAA DSCOVR spacecraft",
                "version": "03", "date": "2026-12-01 %02d:%02d:00" % (h, m),
                "centroid_coordinates": {"lat": -20.1, "lon": 180.0 - h * 15 - m / 4.0}}
               for h, m in ((0, 31), (1, 50), (3, 9), (4, 28), (5, 46), (7, 5), (8, 24), (9, 42), (11, 1), (12, 20),
                            (13, 38), (14, 57), (16, 16), (17, 34), (18, 53), (20, 12))]

class FakeClock:
    def __init__(self, t=T0): self.t = t
    def __call__(self): return self.t

def sample_app(c, views=None, json_answers=None, frames=None, **kw):
    """An app that answers from the samples: no network."""
    answers = json_answers or {EPIC_API: EPIC_SAMPLE, HIMA_LATEST: {"date": "2026-12-02 03:40:00", "file": "x.png"}}
    frames = frames or {}
    def fetch(url, since=None):
        return url.encode(), c.t - 900
    def decode(data, fit):
        u = data.decode()
        return frames.get("himawari") if "himawari" in u else frames.get("disk")
    def fetch_json(url):
        return answers[url]
    return App(persist=False, clock=c, fetch=fetch, fetch_json=fetch_json, decode=decode,
               options=lambda: dict(OPTION_DEFAULTS, views=views or [], **kw))

def previews():
    c = FakeClock()
    disk = painted_disk(-123.0, -20.0)                   # where the newest sample picture looks
    a = sample_app(c, ["epic"], frames={"disk": disk})
    a.snapshot(); a.hint_until = 0
    one = a.snapshot()
    b = sample_app(c, ["himawari"], frames={"himawari": painted_quadrant()}, fit="fill")
    b.snapshot(); b.hint_until = 0
    two = b.snapshot()
    d = sample_app(c, ["epic"], frames={"disk": painted_disk(113.0, -20.0)})
    d.snapshot()
    d.on_key("F10")
    for _ in range(6):
        d.next_frame_at = 0; d.work()
    c.t += ANIM_S * 4
    three = dict(d.snapshot(), hint=True)
    return [("1_epic.png", one), ("2_himawari.png", two), ("3_epic_play.png", three)]

def png_bytes(w, h, rows):
    """A PNG made in memory: rows of (red, green, blue)."""
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in r) for r in rows)
    def chunk(kind, d):
        return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # answers
    items = parse_epic(EPIC_SAMPLE[::-1] + [{"image": "../x", "date": "2026-12-01 00:00:00"}, {"image": "a", "date": "x"},
                                            "junk", {"date": "2026-12-01 00:00:00"}])
    check("EPIC list: 16 good, oldest first", (len(items), items[0][0], items[-1][0], items[0][1]),
          (16, "epic_1b_20261201003100", "epic_1b_20261201201200", 1796085060))
    check("EPIC bad answers", [parse_epic(x) for x in (None, {}, "x", [1, 2])], [[]] * 4)
    check("EPIC thumbnail address", epic_url(items[0][0], items[0][1]),
          "https://epic.gsfc.nasa.gov/archive/natural/2026/12/01/thumbs/epic_1b_20261201003100.jpg")
    check("EPIC full address", epic_url("abc", 1796085060, "jpg"),
          "https://epic.gsfc.nasa.gov/archive/natural/2026/12/01/jpg/abc.jpg")
    when = parse_himawari({"date": "2026-12-02 03:40:00", "file": "PI_H09_20261202_0340_TRC_FLDK_R10_PGPFD.png"})
    check("Himawari time and tile", (when, himawari_url(when)), (1796182800, "https://himawari8-dl.nict.go.jp/himawari8/img/"
                                                                 "D531106/2d/550/2026/12/02/034000_0_0.png"))
    check("Himawari bad answers", [parse_himawari(x) for x in (None, [], {"date": 5}, {"date": "soon"})], [None] * 4)
    check("times", (hhmm(1796182800), age_text(30), age_text(1500), age_text(18000), age_text(9e6)),
          ("03:40 UTC", "NOW", "25M AGO", "5H AGO", "104D AGO"))
    check("longitudes", [lon_text(x) for x in (None, 121.4, -75.2, 190, 0)], ["", "121°E", "75°W", "170°W", "0°E"])
    o = clean_options({"views": [" GOES ", "nope", "epic", "goes"], "every": 15, "fit": "zoom"})
    check("options: bad values fall back", (o["views"], o["every"], o["fit"]), (["goes", "epic"], 30, "fit"))
    check("options: no view means all", clean_options({"views": "x"})["views"], VIEW_IDS)
    # the image part: a PNG made here, decoded and scaled for the screen
    quad = [[(230, 30, 30) if x < 4 else (30, 200, 40) for x in range(8)] for y in range(8)]
    img = load_image(png_bytes(8, 8, quad), 4, 4)
    check("PNG decoded and scaled", (len(img), img[0][0], img[0][3]), (4, (230, 30, 30), (30, 200, 40)))
    fr = load_frame(png_bytes(8, 8, quad), FW, FH, "fit")
    check("fit: a square in black bars", (len(fr), fr[:3], fr[(43 * FW + 50) * 3 + 2]), (FW * FH * 3, b"\0\0\0", 230))
    check("unreadable pictures give None", [load_frame(x, FW, FH) for x in (b"", b"<html>", None)], [None] * 3)
    # fetching: what is asked, how often, and what is shown
    c = FakeClock()
    asked = []
    disk = painted_disk(100.0, 10.0)
    frames = {"disk": disk, "himawari": painted_quadrant()}
    a = sample_app(c, ["epic", "himawari"], frames=frames)
    real_fetch, real_json = a.fetch, a.fetch_json
    a.fetch = lambda url, since=None: asked.append(url) or real_fetch(url, since)
    a.fetch_json = lambda url: asked.append(url) or real_json(url)
    s = a.snapshot()
    check("first look: EPIC list + newest thumbnail", (asked, s["state"], s["name"], s["pos"], s["time"], s["lon"]),
          ([EPIC_API, epic_url(items[-1][0], items[-1][1])], "show", "EPIC", "16/16", "20:12 UTC", "123°W"))
    del asked[:]
    a.snapshot()
    check("then the next view is fetched ahead", asked, [HIMA_LATEST, himawari_url(when)])
    del asked[:]
    for _ in range(5):
        a.snapshot()
    check("then nothing for a while", asked, [])
    c.t += 30 * 60 + 1
    a.snapshot(); a.snapshot()
    check("after 30 min: Himawari unchanged -> no picture again", asked.count(HIMA_LATEST), 1)
    check("... and no new tile", asked.count(himawari_url(when)), 0)
    # stepping through EPIC pictures downloads only the one on show
    del asked[:]
    a.on_key("F8")
    s = a.snapshot()
    check("previous EPIC picture: loading, then fetched", (s["pos"], s["state"], len(asked)), ("15/16", "show", 1))
    a.on_key("F11"); a.on_key("F11")
    check("wraps around", a.snapshot()["pos"], "1/16")
    # playing
    del asked[:]
    c.t += 5
    a.on_key("F10")
    for _ in range(20):
        a.next_frame_at = 0
        a.work()
    check("play: the day's other pictures are fetched one by one", (len(asked), len(a.feeds["epic"].frames)), (14, 16))
    i0 = a.feeds["epic"].idx
    c.t += ANIM_S * 3 + 0.01
    check("and shown in turn", (a.snapshot()["anim"], (a.feeds["epic"].idx - i0) % 16), (True, 3))
    a.on_key("F10")
    check("stop", a.snapshot()["anim"], False)
    a.on_key("F10"); c.t += ANIM_MAX_S + 1
    check("playing stops by itself", a.snapshot()["anim"], False)
    # views
    a.on_key("F9")
    s = a.snapshot()
    check("next view", (s["name"], s["credit"], s["time"], s["pos"], s["view"], s["views"]),
          ("HIMAWARI-9", "NICT/JMA", "03:40 UTC", "", 2, 2))
    a.on_key("F11")
    check("next on a still view = next view", a.snapshot()["name"], "EPIC")
    a.on_key("F9"); a.on_key("F10")
    check("play from another view goes to EPIC", (a.snapshot()["name"], a.snapshot()["anim"]), ("EPIC", True))
    # GOES: Last-Modified, If-Modified-Since, 304, a size that does not decode falls back to the next address
    c2 = FakeClock()
    calls = []
    def fetch(url, since=None):
        calls.append((url.rsplit("/", 1)[-1], since))
        if since:
            return None, since
        return (b"bad" if "678" in url else b"good"), c2.t - 600
    g = App(persist=False, clock=c2, fetch=fetch, fetch_json=lambda u: 1 / 0,
            decode=lambda d, f: disk if d == b"good" else None, options=lambda: dict(OPTION_DEFAULTS, views=["goes"]))
    s = g.snapshot()
    check("GOES: the small size fails to decode, the next works", (calls, s["state"], s["age"]),
          ([("678x678.jpg", None), ("1808x1808.jpg", None)], "show", "10M AGO"))
    c2.t += 1801
    g.snapshot()
    check("then asks only whether it changed", calls[2:], [("678x678.jpg", c2.t - 1801 - 600)])
    check("unchanged: the same picture", (g.snapshot()["state"], g.snapshot()["age"]), ("show", "40M AGO"))
    # failures back off and say so
    c3 = FakeClock()
    def down(url, since=None):
        raise urllib.error.URLError("no route")
    def no_json(url):
        raise urllib.error.URLError("no route")
    f = App(persist=False, clock=c3, fetch=down, fetch_json=no_json, decode=lambda d, x: None,
            options=lambda: dict(OPTION_DEFAULTS, views=["himawari", "goes"]))
    f.snapshot(); f.snapshot()
    check("both down: offline", (f.snapshot()["state"], f.net_fails), ("offline", 2))
    waits = []
    for _ in range(6):
        fd = f.feeds["himawari"]
        c3.t = fd.next_try
        f.snapshot(); waits.append(fd.next_try - c3.t)
    check("waits grow and stop at 30 min", waits, [240, 480, 960, 1800, 1800, 1800])
    h = App(persist=False, clock=c3, fetch=lambda u, s=None: 1 / 0, fetch_json=lambda u: {"date": "garbage"},
            decode=lambda d, x: None, options=lambda: dict(OPTION_DEFAULTS, views=["himawari"]))
    check("a source that answers nonsense: no picture", h.snapshot()["state"], "failed")
    e = sample_app(FakeClock(), ["epic"], json_answers={EPIC_API: []})
    check("an empty EPIC list", e.snapshot()["state"], "failed")
    lost = sample_app(FakeClock(), ["epic"], frames={})
    check("EPIC listed but its picture unreadable", lost.snapshot()["state"], "failed")
    # options change while running
    opts = dict(OPTION_DEFAULTS, views=["epic", "goes"])
    c4 = FakeClock()
    k = sample_app(c4, frames={"disk": disk})
    k.options = lambda: opts
    c4.t += OPTS_S + 1
    k.snapshot()
    check("new options take effect", [v[0] for v in k.views], ["epic", "goes"])
    opts["fit"] = "fill"
    k._configure(c4.t)
    check("another fit: frames are made again", list(k.feeds), [])
    check("fetch_image refuses too large", _too_large(), True)
    check("INS keys", ({kk: v for kk, v in INS_KEYS.items() if v}, keys_hint()),
          ({"INS": "F9", "INS+RIGHT": "F11", "INS+LEFT": "F8", "INS+ENTER": "F10", "INS+SPACE": "F10"},
           "INS VIEW  INS+< > STEP"))
    check("hints fit", [smooth_width(keys_hint(p), 7, 0.16) + 8 <= FW for p in (0, 1)], [True, True])
    # drawing
    shots = previews()
    check("sample screens", [(sn["state"], sn["name"], sn["anim"]) for _, sn in shots],
          [("show", "EPIC", False), ("show", "HIMAWARI-9", False), ("show", "EPIC", True)])
    one = shots[0][1]
    extra = [dict(one, state="loading", frame=None), dict(one, state="failed", frame=None, hint=True),
             dict(one, state="offline", frame=None), dict(one, overlay=True), dict(one, old=True, age="999D AGO"),
             dict(shots[1][1], overlay=True), dict(one, lon="", credit="NICT/JMA", name="HIMAWARI-9"),
             dict(one, state="loading", frame=None, views=0, name="")]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], sn["name"], y), True)
                break
    print("earthlive sim:", "ok" if ok else "FAILED")
    return ok

def _too_large():
    tmp = tempfile.mkdtemp(prefix="azoth_earthlive_")
    try:
        big = os.path.join(tmp, "big.bin")
        with open(big, "wb") as f:
            f.write(bytes(MAX_BYTES + 10))
        try:
            fetch_image("file:" + big.replace(os.sep, "/"))
            return False
        except ValueError:
            return True
    finally:
        for name in os.listdir(tmp):
            os.remove(os.path.join(tmp, name))
        os.rmdir(tmp)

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
