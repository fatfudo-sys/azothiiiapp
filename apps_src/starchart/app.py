"""ROG AZOTH II Live Star Chart -- the sky above you right now.

DOME: the whole sky as a round chart (zenith in the middle, the horizon as the rim, the direction you face at the
bottom): stars sized by brightness, constellation figures, the five naked-eye planets, the Sun and the Moon.
HORIZON: a strip of sky looking toward one direction, as you would see it standing outside.
INFO: sunrise and sunset, the Moon's phase, and which planets are up.
In daytime the sky is still drawn, dimmed blue, with the Sun, and the screen says DAYTIME.
Everything is computed on this PC (low-precision formulas, good to about a degree); nothing is fetched except,
for the AUTO place, a one-off city-level lookup of this PC's internet address.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / INS+LEFT turn 45 degrees   INS+ENTER time-lapse (10 minutes a frame) / back to now
  INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 next view   F10 / F8 turn right / left   F11 time-lapse   F12 quit
Star positions: Hipparcos (public domain), via the data files of d3-celestial; constellation figures from the
same files. Planets: JPL approximate Keplerian elements. Location lookup: ipwho.is, get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
import zlib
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
APP = "starchart"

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

# ---------------------------------------------------------------- the app
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x77, 0x79)
# hold INS (see the kit README): tap = next view, INS+< / > = turn, INS+ENTER = time-lapse
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F8", "INS+ENTER": "F11", "INS+BACKSPACE": None}
VIEWS = ("DOME", "HORIZON", "INFO")
DIRS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
CITIES = [("TAIPEI", 25.03, 121.56), ("NEW TAIPEI", 25.01, 121.46), ("TAOYUAN", 24.99, 121.30),
          ("HSINCHU", 24.80, 120.97), ("TAICHUNG", 24.15, 120.67), ("TAINAN", 22.99, 120.21),
          ("KAOHSIUNG", 22.63, 120.30), ("YILAN", 24.75, 121.75), ("HUALIEN", 23.98, 121.60), ("TAITUNG", 22.76, 121.14),
          ("HONG KONG", 22.32, 114.17), ("MACAU", 22.20, 113.54), ("SHANGHAI", 31.23, 121.47), ("BEIJING", 39.90, 116.40),
          ("TOKYO", 35.68, 139.69), ("OSAKA", 34.69, 135.50), ("SEOUL", 37.57, 126.98), ("MANILA", 14.60, 120.98),
          ("SINGAPORE", 1.35, 103.82), ("KUALA LUMPUR", 3.14, 101.69), ("BANGKOK", 13.76, 100.50),
          ("DELHI", 28.61, 77.21), ("DUBAI", 25.20, 55.27), ("SYDNEY", -33.87, 151.21), ("AUCKLAND", -36.85, 174.76),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("NEW YORK", 40.71, -74.01),
          ("LOS ANGELES", 34.05, -118.24), ("VANCOUVER", 49.28, -123.12), ("SAO PAULO", -23.55, -46.63)]
PLACES = ["AUTO"] + [c[0] for c in CITIES]
# this PC's UTC offset in hours -> the city a first run assumes until the AUTO lookup answers
TZ_CITY = {8.0: "TAIPEI", 9.0: "TOKYO", 7.0: "BANGKOK", 5.5: "DELHI", 4.0: "DUBAI", 10.0: "SYDNEY", 11.0: "SYDNEY",
           12.0: "AUCKLAND", 13.0: "AUCKLAND", 0.0: "LONDON", 1.0: "PARIS", 2.0: "BERLIN", -5.0: "NEW YORK",
           -4.0: "NEW YORK", -8.0: "LOS ANGELES", -7.0: "LOS ANGELES", -3.0: "SAO PAULO"}
GEO_MAX_AGE, GEO_RETRY = 7 * 86400, 600
ACCENT = SYS_TEAL

# ---------------------------------------------------------------- the catalogue
# 656 stars, brightest first: every star to magnitude 3.55 and every star of the figures below. Six characters a star
# in a 64-letter alphabet: right ascension (0.1 degree, two letters), declination + 90 (0.1 degree, two letters),
# (magnitude + 1.6) * 8, colour class 0 blue .. 4 red. J2000 positions from Hipparcos (public domain).
STARS = (
    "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"
)
FIGURES = (
    "And:A9A3DhA2,ItHMIbDhIcIOFF,IOHmF9,A3GNJMICE5,HmKA Aqr:F0JsCeCkGOFKHAFhIvFR,CeIP,CkHp,FKJy,GqIvJ1 Aql:B1ALFb"
    "DbGRD4CrALD4EN Ara:DqE8FtDEHFCOCN Ari:FAAxBoGT Aur:ApAFDOBvAbBqApFfAFC1FU Boo:JEBtACE1C3EaESBRACF1,C3HrKPHBH"
    "r Cnc:IDGmJhKO,GmEp CMa:AvAACzAlEYAWCy,BYAl,AAIkHVHNIk CMi:AHCZ Cap:IWC5JvHfHaFuCRFVILHOIW Car:DKABAcDlB4DoD"
    "9BCAnERAgAsBC,B4JaKHJTGiF2Do Cas:D0BsA/BHBK Cen:GaBjGcBABLBfEUEDA1BPDG,EDB7,AUBLAK,GcGvKF Cep:HyEFBZH7HsD/HK"
    "EfDVDZBZ,DZEf Cet:ETJ7IXIHJqBdETHPKNFlEXAzEyEQE9Fl Col:GJDCBpGP,DCGr CrA:J2H8HWHTJQJtKLJb CrB:HhFOBDF+JUHiKB"
    " Crv:G8C0BkCjBrC0 Crt:JoJzEzHQI6KGHGJrKJ,EzHG Cru:ASCB,AMAY Cyg:DUBbBGCTFoF6,ATBGGWC4 Del:G9FJFvKII0FJ Dra:F"
    "iBICCJ4FiC8H1DMB3G3DmFQGKGA,H1Ew,C8GE Eri:B+G4GjHCClI1EiFgGXH/I8HRFYIEH2F/GwEtHqJRIFCXHXIAE0FWAI Gem:DpCUC6I"
    "wAXAQHHEeG5ArD2,EeE4 Gru:HYEcA6HbAeA6,GxJxI9Cw Her:FmB/CFEWHuGdH9JX,CFGg,EWDJ,GQHnDJGgDFEJFZGF,CAB/ Hya:D6If"
    "IYI3HjD6C+GYGbAwHZFBGDC/EqIQCpDdIx Lac:IyFpIdJNJKJFIdJOIy,JKJGHk Leo:AVEVAyBgA+DyAV,AyEMGUCn Lep:JlFcEuBiDkD"
    "RCEE6Fq,IlDkIR Lib:DeB8BmGeE+FP,B8Ge Lup:GyJiE2DWBuBOEEIID5CDEIH3,DWCD Lyr:IeJVAEIeH4DfElIe Mon:GnImHoFrG2,H"
    "oJAIpI+Jj Mus:FIHIBxC2FCGGBx Oph:DvFnB9A7DSGBB2DXBeBW,DSBeISH5JBJS,B9BWDiIM Ori:IzIqJdI4HcAJAaJe,I/FdFSDQIgJ"
    "eHJJfJ0,AGD1BJAaD8AJAfA4,AfAdBJ Pav:AtEKExH6IhIaFDG6GzEKHz Peg:INChBXA2CJBcHvEGEnBS,BcBXEhG0FwHl Per:GHCMG1C"
    "cFxCxIZAiCfFyGkHEF4A8JYDsJnKMA8,IBHdGsCx,HEHUG7 Phe:BUDrEBGlGoDrGVBU Psc:JmJIJuJmJkFGIGGCJZI5J3KKIJI2G+HgIKK"
    "EFaJ9JDJ+Hg,FaJC PsA:HtARHwI7ITJHIiKCJHHt Pup:DKBzJgF7DzHxCKBBAg,DzIuGpJg Sge:IrFTEg,IsFT Sgr:C9AjB0CIGI,GtG"
    "uBlDNCI,HeInJpJWKDJ5A0DNB0CoAjBlDwA0FsCYJ8GhJL,FsEmJ6A0 Sco:CbBMBh,BMCdAPCHBNCvFHDuAoCqBTAZ Ser:FLJJHSGLFLF8"
    "BnFeB2,BWEsDvJwDYJc Tau:CmANEAFMFzEoAb,FMECFjGf,FjFEIU Tri:EHCsG/EH TrA:AqCLCVAq UMa:DtAkBQBVDtAhBFAm,BVFXEZ"
    "F5,FXCtC7,CtEO,AkFND3F3BQ,BQJPDLDD,E3DL UMi:IVJ/CuA5IVH0IjAu Vel:AsBaEkBwGME/BEAg Vir:HDE7GZB5IoAOHLGS,CQD+B"
    "5,IoD7H+Fk"
)
STAR_NAMES = {   # index in STARS of the stars the app may name
    "SIRIUS": 0, "CANOPUS": 1, "ARCTURUS": 2, "VEGA": 4, "CAPELLA": 5, "RIGEL": 6, "PROCYON": 7,
    "ACHERNAR": 8, "BETELGEUSE": 9, "HADAR": 10, "ALTAIR": 11, "ACRUX": 12, "ALDEBARAN": 13, "SPICA": 14,
    "ANTARES": 15, "POLLUX": 16, "FOMALHAUT": 17, "MIMOSA": 18, "DENEB": 19, "REGULUS": 21, "ADHARA": 22,
    "CASTOR": 23, "SHAULA": 25, "BELLATRIX": 26, "ALNILAM": 29, "ALIOTH": 33, "MIRFAK": 34, "DUBHE": 36,
    "POLARIS": 46, "ALPHARD": 48, "RASALHAGUE": 59, "ALGOL": 60}
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
STAR_RGB = ((170, 195, 255), (225, 232, 255), (255, 250, 235), (255, 214, 160), (255, 178, 130))
FULL = {"AND": "ANDROMEDA", "ORI": "ORION", "UMA": "BIG DIPPER", "SCO": "SCORPIUS", "CYG": "CYGNUS"}

def _num(s):
    v = 0
    for ch in s:
        v = v * 64 + B64.index(ch)
    return v

def load_catalogue():
    """(stars [(ra, dec, mag, colour class)], figures [(abbreviation, [[star index, ...], ...])])."""
    s, stars = "".join(STARS), []
    for i in range(0, len(s), 6):
        r = s[i:i + 6]
        stars.append((_num(r[0:2]) / 10.0, _num(r[2:4]) / 10.0 - 90.0, B64.index(r[4]) / 8.0 - 1.6, int(r[5])))
    figs = []
    for part in "".join(FIGURES).split():
        name, body = part.split(":")
        figs.append((name.upper(), [[_num(pl[k:k + 2]) for k in range(0, len(pl), 2)] for pl in body.split(",")]))
    return stars, figs

CAT, FIGS = load_catalogue()
_TRIG = [(math.radians(ra), math.sin(math.radians(dec)), math.cos(math.radians(dec))) for ra, dec, _, _ in CAT]

# ---------------------------------------------------------------- astronomy (low precision, degrees throughout)
rad, deg = math.radians, math.degrees

def jd_of(ts):
    """Julian day of a unix time (UT; the ~70 s between UT and dynamical time do not matter here)."""
    return ts / 86400.0 + 2440587.5

def gmst(jd):
    """Greenwich mean sidereal time in degrees (Meeus, Astronomical Algorithms, 12.4)."""
    d = jd - 2451545.0
    t = d / 36525.0
    return (280.46061837 + 360.98564736629 * d + t * t * (0.000387933 - t / 38710000.0)) % 360.0

def alt_az(ra, dec, lst, lat):
    """Equatorial -> horizontal: (altitude, azimuth measured from north through east)."""
    h, d, p = rad(lst - ra), rad(dec), rad(lat)
    sa = math.sin(p) * math.sin(d) + math.cos(p) * math.cos(d) * math.cos(h)
    az = math.atan2(-math.cos(d) * math.sin(h), math.sin(d) * math.cos(p) - math.cos(d) * math.cos(h) * math.sin(p))
    return deg(math.asin(max(-1.0, min(1.0, sa)))), deg(az) % 360.0

def ecl_to_eq(lam, beta, eps=23.4393):
    l, b, e = rad(lam), rad(beta), rad(eps)
    ra = math.atan2(math.sin(l) * math.cos(e) - math.tan(b) * math.sin(e), math.cos(l))
    dec = math.asin(math.sin(b) * math.cos(e) + math.cos(b) * math.sin(e) * math.sin(l))
    return deg(ra) % 360.0, deg(dec)

def sun_pos(jd):
    """(ra, dec, ecliptic longitude) of the Sun, good to about 0.01 degree (the Astronomical Almanac's formula)."""
    n = jd - 2451545.0
    g = rad(357.528 + 0.9856003 * n)
    lam = (280.460 + 0.9856474 * n + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360.0
    ra, dec = ecl_to_eq(lam, 0.0, 23.439 - 0.0000004 * n)
    return ra, dec, lam

def moon_pos(jd):
    """(ra, dec, ecliptic longitude) of the Moon from its six largest terms, good to about 0.3 degree."""
    t = (jd - 2451545.0) / 36525.0
    s = lambda a, b: math.sin(rad(a + b * t))
    lam = (218.32 + 481267.881 * t + 6.29 * s(134.9, 477198.85) - 1.27 * s(259.2, -413335.38)
           + 0.66 * s(235.7, 890534.23) + 0.21 * s(269.9, 954397.70) - 0.19 * s(357.5, 35999.05)
           - 0.11 * s(186.6, 966404.05)) % 360.0
    beta = 5.13 * s(93.3, 483202.03) + 0.28 * s(228.2, 960400.87) - 0.28 * s(318.3, 6003.18) - 0.17 * s(217.6, -407332.20)
    ra, dec = ecl_to_eq(lam, beta)
    return ra, dec, lam

# JPL "Approximate positions of the planets" (Standish), valid 1800-2050: a (AU), e, I, mean longitude L, longitude of
# perihelion, longitude of the ascending node, each with its rate per century.
ELEMENTS = {
    "MERCURY": ((0.38709927, 0.00000037), (0.20563593, 0.00001906), (7.00497902, -0.00594749),
                (252.25032350, 149472.67411175), (77.45779628, 0.16047689), (48.33076593, -0.12534081)),
    "VENUS": ((0.72333566, 0.00000390), (0.00677672, -0.00004107), (3.39467605, -0.00078890),
              (181.97909950, 58517.81538729), (131.60246718, 0.00268329), (76.67984255, -0.27769418)),
    "EARTH": ((1.00000261, 0.00000562), (0.01671123, -0.00004392), (-0.00001531, -0.01294668),
              (100.46457166, 35999.37244981), (102.93768193, 0.32327364), (0.0, 0.0)),
    "MARS": ((1.52371034, 0.00001847), (0.09339410, 0.00007882), (1.84969142, -0.00813131),
             (-4.55343205, 19140.30268499), (-23.94362959, 0.44441088), (49.55953891, -0.29257343)),
    "JUPITER": ((5.20288700, -0.00011607), (0.04838624, -0.00013253), (1.30439695, -0.00183714),
                (34.39644051, 3034.74612775), (14.72847983, 0.21252668), (100.47390909, 0.20469106)),
    "SATURN": ((9.53667594, -0.00125060), (0.05386179, -0.00050991), (2.48599187, 0.00193609),
               (49.95424423, 1222.49362201), (92.59887831, -0.41897216), (113.66242448, -0.28867794)),
}
PLANETS = ("MERCURY", "VENUS", "MARS", "JUPITER", "SATURN")
PLANET_RGB = {"MERCURY": (190, 186, 180), "VENUS": (255, 244, 205), "MARS": (255, 112, 72),
              "JUPITER": (245, 205, 150), "SATURN": (230, 205, 120)}
PLANET_TAG = {"MERCURY": "ME", "VENUS": "V", "MARS": "MA", "JUPITER": "J", "SATURN": "SA"}

def helio(name, t):
    """Heliocentric ecliptic x, y, z (AU, J2000) of a planet t centuries after J2000."""
    a, e, i, l, wb, om = (v + r * t for v, r in ELEMENTS[name])
    m = rad((l - wb + 180.0) % 360.0 - 180.0)
    big = m
    for _ in range(8):                                         # Kepler's equation by Newton's method
        big -= (big - e * math.sin(big) - m) / (1.0 - e * math.cos(big))
    xp, yp = a * (math.cos(big) - e), a * math.sqrt(1.0 - e * e) * math.sin(big)
    w, om, i = rad(wb - om), rad(om), rad(i)
    cw, sw, co, so, ci, si = math.cos(w), math.sin(w), math.cos(om), math.sin(om), math.cos(i), math.sin(i)
    return ((cw * co - sw * so * ci) * xp + (-sw * co - cw * so * ci) * yp,
            (cw * so + sw * co * ci) * xp + (-sw * so + cw * co * ci) * yp,
            sw * si * xp + cw * si * yp)

def planet_pos(name, jd):
    """Geocentric (ra, dec) of a planet, J2000, good to about a degree (light time ignored)."""
    t = (jd - 2451545.0) / 36525.0
    p, e = helio(name, t), helio("EARTH", t)
    x, y, z = p[0] - e[0], p[1] - e[1], p[2] - e[2]
    ob = rad(23.43928)
    ye, ze = y * math.cos(ob) - z * math.sin(ob), y * math.sin(ob) + z * math.cos(ob)
    return deg(math.atan2(ye, x)) % 360.0, deg(math.atan2(ze, math.hypot(x, ye)))

def sky_state(sun_alt):
    """DAY while any of the Sun is up, TWILIGHT down to 12 degrees below the horizon, then NIGHT."""
    return "DAY" if sun_alt > -0.833 else "TWILIGHT" if sun_alt > -12.0 else "NIGHT"

def moon_alt_topo(alt):
    """The Moon seen from the ground sits up to a degree lower than from the Earth's centre (parallax)."""
    return alt - 0.95 * math.cos(rad(alt))

def sky(ts, lat, lon):
    """Everything the views draw at instant ts: local sidereal time, the Sun, the Moon (with its phase 0..1, 0 new,
    0.5 full), the planets, each with altitude and azimuth."""
    jd = jd_of(ts)
    lst = (gmst(jd) + lon) % 360.0
    sra, sdec, slam = sun_pos(jd)
    mra, mdec, mlam = moon_pos(jd)
    salt, saz = alt_az(sra, sdec, lst, lat)
    malt, maz = alt_az(mra, mdec, lst, lat)
    planets = []
    for n in PLANETS:
        ra, dec = planet_pos(n, jd)
        a, z = alt_az(ra, dec, lst, lat)
        planets.append((n, a, z))
    return dict(lst=lst, sun=(salt, saz), moon=(moon_alt_topo(malt), maz), phase=((mlam - slam) % 360.0) / 360.0,
                planets=planets, state=sky_state(salt))

def crossings(f, t0, t1, level, step=600):
    """Instants between t0 and t1 where f(t) passes `level`: ([upwards], [downwards]), to about a second."""
    ups, downs = [], []
    a, fa = t0, f(t0) - level
    while a < t1:
        b = min(t1, a + step)
        fb = f(b) - level
        if (fa < 0) != (fb < 0):
            lo, hi, flo = a, b, fa
            for _ in range(10):
                mid = (lo + hi) / 2.0
                fm = f(mid) - level
                if (fm < 0) == (flo < 0):
                    lo, flo = mid, fm
                else:
                    hi = mid
            (ups if fa < 0 else downs).append(int(round((lo + hi) / 2.0)))
        a, fa = b, fb
    return ups, downs

def sun_alt_at(lat, lon):
    return lambda ts: alt_az(*sun_pos(jd_of(ts))[:2], (gmst(jd_of(ts)) + lon) % 360.0, lat)[0]

def moon_alt_at(lat, lon):
    return lambda ts: moon_alt_topo(alt_az(*moon_pos(jd_of(ts))[:2], (gmst(jd_of(ts)) + lon) % 360.0, lat)[0])

def day_events(ts, tz, lat, lon):
    """Sunrise and sunset of the local day of ts (or None), and the Moon's next rise or set within a day."""
    day0 = (ts + tz) // 86400 * 86400 - tz
    ups, downs = crossings(sun_alt_at(lat, lon), day0, day0 + 86400, -0.833)
    mu, md = crossings(moon_alt_at(lat, lon), ts, ts + 86400, -0.6)
    nxt = min([("RISE", x) for x in mu] + [("SET", x) for x in md], key=lambda e: e[1], default=None)
    return (ups[0] if ups else None), (downs[0] if downs else None), nxt

# ---------------------------------------------------------------- the app
def system_offset(ts):
    """This PC's UTC offset in seconds (east is positive) at instant ts; 0 when it cannot be found."""
    try:
        return int(datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).astimezone().utcoffset().total_seconds())
    except (OSError, OverflowError, ValueError, AttributeError):
        return 0

def guess_place(offset_s):
    """The city a first run assumes from this PC's time zone, until the AUTO lookup has answered."""
    name = TZ_CITY.get(round(offset_s / 1800.0) / 2.0)
    if name:
        return name
    want = offset_s / 240.0
    return min(CITIES, key=lambda c: abs((c[2] - want + 180.0) % 360.0 - 180.0))[0]

def ascii_name(s, fallback="HERE"):
    """A place name in the letters this screen can draw: accents folded away, upper case."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).strip().upper()
    return s or fallback

def locate():
    """(name, lat, lon) of this PC's internet address, city level."""
    try:
        j = http_json("https://ipwho.is/?fields=success,city,country_code,latitude,longitude")
        if j.get("success") and j.get("latitude") is not None:
            return ascii_name(j.get("city"), j.get("country_code") or "HERE"), float(j["latitude"]), float(j["longitude"])
    except Exception:
        pass
    j = http_json("https://get.geojs.io/v1/ip/geo.json")
    return ascii_name(j.get("city"), j.get("country_code") or "HERE"), float(j["latitude"]), float(j["longitude"])

OPTS = {"place": "AUTO", "lines": True, "names": False}
LAPSE_STEP, LAPSE_FRAME = 600, 0.55            # time-lapse: ten minutes of sky for every frame the screen shows

class App:
    def __init__(self, now=time.time, mono=time.monotonic, offset=system_offset, persist=True):
        self.now, self.mono, self.offset, self.persist = now, mono, offset, persist
        d = {"view": 0, "facing": -1, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["view"] < len(VIEWS):
            self.s["view"] = 0
        self.opts, self.opts_at = dict(OPTS), -1e9
        self.lapse_from = None
        self.halt = threading.Event()
        self.hint_until = mono() + 8
    def start(self):
        threading.Thread(target=self._geo_loop, daemon=True).start()
    def stop(self):
        self.halt.set()
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _options(self):
        m = self.mono()
        if self.persist and m - self.opts_at > 5:
            self.opts_at = m
            o = load_options(OPTS)
            if o["place"] not in PLACES:
                o["place"] = "AUTO"
            self.opts = o
        return self.opts
    def _geo_loop(self):
        """The AUTO place: look this PC up once (again after a week); retry every ten minutes while offline."""
        while not self.halt.is_set():
            wait = 60
            if self._options()["place"] == "AUTO" and (not self.s["geo_name"]
                                                       or time.time() - self.s["geo_ts"] > GEO_MAX_AGE):
                try:
                    name, lat, lon = locate()
                    self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=time.time())
                    self._save()
                except Exception:
                    wait = GEO_RETRY
            self.halt.wait(wait)
    def place(self, ts):
        """(name, lat, lon); a name ending in ? is a guess from the time zone while AUTO has no answer yet."""
        p = self._options()["place"]
        if p == "AUTO" and self.s["geo_name"]:
            return self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        name = p if p != "AUTO" else guess_place(self.offset(ts))
        c = next(c for c in CITIES if c[0] == name)
        return c[0] + ("?" if p == "AUTO" else ""), c[1], c[2]
    def facing(self, lat):
        """0..7 (N, NE, ... NW): the way the HORIZON view looks, at the bottom of the DOME. Default: toward the equator."""
        f = self.s["facing"]
        return f if 0 <= f < 8 else (4 if lat >= 0 else 0)
    def on_key(self, key):
        lat = self.place(self.now())[1]
        if key == "F9":
            self.s["view"] = (self.s["view"] + 1) % len(VIEWS)
        elif key in ("F10", "F8"):
            self.s["facing"] = (self.facing(lat) + (1 if key == "F10" else -1)) % 8
        elif key == "F11":
            self.lapse_from = None if self.lapse_from is not None else self.mono()
        self.hint_until = self.mono() + 5
        self._save()
    def snapshot(self):
        now = self.now()
        name, lat, lon = self.place(now)
        t, lapse = int(now // 60 * 60), 0
        if self.lapse_from is not None:
            lapse = (int((self.mono() - self.lapse_from) / LAPSE_FRAME) + 1) * LAPSE_STEP
        o = self.opts
        return dict(view=VIEWS[self.s["view"]], t=t + lapse, lapse=lapse if self.lapse_from is not None else -1,
                    tz=self.offset(t), place=name, lat=round(lat, 2), lon=round(lon, 2), facing=self.facing(lat),
                    lines=bool(o["lines"]), names=bool(o["names"]), hint=self.mono() < self.hint_until)

# ---------------------------------------------------------------- drawing
DOME_CX, DOME_CY, DOME_R = 80.0, 41.0, 40.0      # leaves the four corners room for a word
CORNER_TOP, CORNER_BOTTOM = 32, 40             # room beside the dome for the corner words
STRIP_Y, STRIP_K, STRIP_TOP = 70, 1.1, 11      # HORIZON: horizon row, pixels per degree, top of the sky
SKY_BG = {"DAY": (14, 34, 80), "TWILIGHT": (7, 15, 40), "NIGHT": (4, 6, 15)}
LINE_RGB, NAME_RGB = (40, 60, 100), (112, 136, 184)
MOON_LIT, MOON_DARK = (236, 228, 188), (52, 52, 60)
PHASES = ("NEW MOON", "WAX CRESCENT", "FIRST QUARTER", "WAX GIBBOUS", "FULL MOON", "WAN GIBBOUS", "LAST QUARTER",
          "WAN CRESCENT")

def phase_name(p):
    """By how much of the disc is lit (a quarter is 45-55 %), waxing before full and waning after."""
    lit = (1.0 - math.cos(2.0 * math.pi * p)) / 2.0
    k = 0 if lit < 0.03 else 4 if lit > 0.97 else 1 if lit < 0.45 else 2 if lit <= 0.55 else 3
    return PHASES[k if p < 0.5 or k in (0, 4) else 8 - k]
SHORT = {"MERCURY": "MER", "VENUS": "VEN", "MARS": "MAR", "JUPITER": "JUP", "SATURN": "SAT"}

def dome_xy(alt, az, top):
    """Stereographic projection of the sky seen from below: zenith in the middle, horizon on the rim, azimuth `top` up,
    east to the left of north as on any star chart."""
    k = DOME_R * math.tan(rad(90.0 - alt) / 2.0)
    a = rad(az - top)
    return DOME_CX - k * math.sin(a), DOME_CY - k * math.cos(a)

def strip_xy(alt, az, face):
    """The HORIZON view, a sinusoidal projection around the direction faced: the horizon is a straight line and the
    figures keep their shape (east is on the left when facing south)."""
    return CX + ((az - face + 180.0) % 360.0 - 180.0) * math.cos(rad(alt)) * STRIP_K, STRIP_Y - alt * STRIP_K

def star_altaz(lst, lat):
    """Altitude and azimuth of every catalogue star (None well below the horizon)."""
    sp, cp, l0 = math.sin(rad(lat)), math.cos(rad(lat)), rad(lst)
    out = []
    for ra, sd, cd in _TRIG:
        h = l0 - ra
        ch = math.cos(h)
        sa = sp * sd + cp * cd * ch
        if sa < -0.2:
            out.append(None)
            continue
        out.append((deg(math.asin(sa)), deg(math.atan2(-cd * math.sin(h), sd * cp - cd * ch * sp)) % 360.0))
    return out

def aa_line(cv, x0, y0, x1, y1, c, a, box):
    """A thin anti-aliased line (two pixels shared per step), only inside box = (x0, y0, x1, y1)."""
    bx0, by0, bx1, by1 = box
    steep = abs(y1 - y0) > abs(x1 - x0)
    if steep:
        x0, y0, x1, y1 = y0, x0, y1, x1
    if x0 > x1:
        x0, x1, y0, y1 = x1, x0, y1, y0
    g = (y1 - y0) / (x1 - x0) if x1 != x0 else 0.0
    for x in range(int(x0), int(x1) + 1):
        y = y0 + g * (x + 0.5 - x0) - 0.5
        yi = int(math.floor(y))
        f = y - yi
        for yy, v in ((yi, 1.0 - f), (yi + 1, f)):
            px, py = (yy, x) if steep else (x, yy)
            if bx0 <= px <= bx1 and by0 <= py <= by1:
                cv.blend(px, py, c, a * v)

def draw_star(cv, x, y, mag, col, dim):
    if mag < 0.6:
        cv.dot(x, y, 1.7, col, dim)
    elif mag < 1.6:
        cv.dot(x, y, 1.15, col, dim)
    elif mag < 2.5:
        cv.dot(x, y, 0.85, col, dim)
    else:
        cv.blend(int(x), int(y), col, dim * max(0.18, min(1.0, 1.25 - 0.24 * (mag - 2.5))))

def draw_moon(cv, cx, cy, r, p, south):
    """A small Moon: the dark disc, then the lit part sampled across the shadow line. Waxing is lit on the right as
    seen from the north; mirrored from the south."""
    cv.dot(cx, cy, r, MOON_DARK)
    c2 = math.cos(2.0 * math.pi * p)
    for yy in range(int(cy - r - 1), int(cy + r + 2)):
        for xx in range(int(cx - r - 1), int(cx + r + 2)):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            rim = _cov(r - math.hypot(dx, dy))
            if rim <= 0:
                continue
            edge = math.sqrt(max(0.0, r * r - dy * dy)) * c2
            share = 0
            for o in (-0.375, -0.125, 0.125, 0.375):
                x = -(dx + o) if south else dx + o
                share += (x >= edge) if p < 0.5 else (x <= -edge)
            if share:
                cv.blend(xx, yy, MOON_LIT, rim * share / 4.0)

def draw_sun(cv, x, y, r):
    cv.dot(x, y, r * 1.8, SYS_YELLOW, 0.25)
    cv.dot(x, y, r, SYS_YELLOW)

def clock(ts, tz):
    g = time.gmtime(ts + tz)
    return "%02d:%02d" % (g.tm_hour, g.tm_min)

def lapse_text(sec):
    h, m = sec // 3600, sec // 60 % 60
    return "+%dD%02d" % (h // 24, h % 24) if h >= 24 else "+%dH" % h if h >= 10 else "+%dH%02d" % (h, m)

def clip_text(s, width, size=7):
    while s and smooth_width(s, size) > width:
        s = s[:-1]
    return s.rstrip()

def label(cv, text, x, y, color, taken, inside, box):
    """Small text with its left edge at x (kept inside box), unless it would cover an earlier label or leave the sky."""
    w = smooth_width(text, 7)
    x = min(max(x, box[0]), box[2] - w)
    r = (x - 1, y - 1, x + w + 1, y + 8)
    if not (inside(r[0], r[1]) and inside(r[2], r[1]) and inside(r[0], r[3]) and inside(r[2], r[3])):
        return
    if any(r[0] < q[2] and q[0] < r[2] and r[1] < q[3] and q[1] < r[3] for q in taken):
        return
    taken.append(r)
    draw_smooth(cv, text, x, int(y), 7, color, 0.14)

MAJOR = set("ORI UMA UMI CAS SCO CYG LEO TAU GEM CRU LYR AQL CMA BOO VIR SGR PEG AND PER AUR CEN CAR CRV".split())

def draw_sky(cv, s, sk, proj, box, inside, size):
    """Figures, stars, planets, Moon and Sun through a projection; `inside(x, y)` says what may be drawn on."""
    dim = {"DAY": 0.4, "TWILIGHT": 0.75, "NIGHT": 1.0}[sk["state"]]
    aa = star_altaz(sk["lst"], s["lat"])
    pts = [None if p is None else proj(*p) for p in aa]
    up = [p is not None and p[0] > 0 and inside(*q) for p, q in zip(aa, pts)]
    faint = 6.5 if size > 1 else 4.6                           # the dome leaves out the faintest figure stars
    taken = []
    if s["lines"]:
        for abbr, polys in FIGS:
            for pl in polys:
                for i, j in zip(pl, pl[1:]):
                    if aa[i] and aa[j] and aa[i][0] > 0 and aa[j][0] > 0:
                        (x0, y0), (x1, y1) = pts[i], pts[j]
                        if abs(x1 - x0) + abs(y1 - y0) < 60:
                            aa_line(cv, x0, y0, x1, y1, LINE_RGB, (0.95 if size > 1 else 0.7) * dim, box)
    for k in range(len(CAT) - 1, -1, -1):                      # faint first, the brightest on top
        if up[k] and CAT[k][2] < faint:
            draw_star(cv, pts[k][0], pts[k][1], CAT[k][2], STAR_RGB[CAT[k][3]], dim)
    for name, alt, az in sk["planets"]:
        if alt > 0:
            x, y = proj(alt, az)
            if inside(x, y):
                cv.dot(x, y, 1.4 * size, PLANET_RGB[name])
                taken.append((x - 2, y - 2, x + 2, y + 2))
                tag = PLANET_TAG[name]
                w = smooth_width(tag, 7)
                label(cv, tag, x + 3 if x + 3 + w < box[2] else x - 3 - w, y - 8, PLANET_RGB[name], taken, inside, box)
    malt, maz = sk["moon"]
    if malt > 0 and inside(*proj(malt, maz)):
        draw_moon(cv, *proj(malt, maz), 2.6 * size, sk["phase"], s["lat"] < 0)
    salt, saz = sk["sun"]
    if salt > -0.5 and inside(*proj(max(0.0, salt), saz)):
        draw_sun(cv, *proj(max(0.0, salt), saz), 2.6 * size)
    if s["names"]:
        if size > 1:                                           # HORIZON: the brightest stars by name
            for nm, k in STAR_NAMES.items():
                if CAT[k][2] < 0.9 and up[k]:
                    label(cv, nm, pts[k][0] - smooth_width(nm, 7) / 2.0, pts[k][1] + 3, LABEL2, taken, inside, box)
        for abbr, polys in FIGS:
            if abbr in MAJOR:
                seen = [pts[i] for pl in polys for i in pl if up[i]]
                if len(seen) >= 3:                             # above the figure, so the label hides no star
                    x = sum(p[0] for p in seen) / len(seen)
                    y = min(p[1] for p in seen) - 10
                    label(cv, abbr, x - smooth_width(abbr, 7) / 2.0, max(y, box[1] + 1), NAME_RGB, taken, inside, box)

def render_dome(cv, s, sk):
    top = (s["facing"] * 45 + 180) % 360                       # the direction faced is at the bottom
    cv.dot(DOME_CX, DOME_CY, DOME_R + 0.5, SKY_BG[sk["state"]])
    r2 = (DOME_R - 0.5) ** 2
    draw_sky(cv, s, sk, lambda alt, az: dome_xy(alt, az, top), (X0, 0, X1, H - 1),
             lambda x, y: (x - DOME_CX) ** 2 + (y - DOME_CY) ** 2 <= r2, 1.0)
    cv.ring(DOME_CX, DOME_CY, DOME_R, 1.0, GRAY4)
    for i in (0, 2, 4, 6):
        x, y = dome_xy(6.5, i * 45, top)
        cv.dot(x, y + 0.5, 4.5, SKY_BG[sk["state"]], 0.8)          # keeps the letter readable over the stars
        csmooth(cv, DIRS[i], int(y - 3), 7, ACCENT if i == s["facing"] else LABEL2, 0.16, x)
    if s["hint"]:
        cv.rrect(X0 + 6, 74, X1 - X0 - 11, 11, 5.5, GRAY6)
        footer(cv, "INS VIEW  INS+< > TURN", LABEL2)
        return
    draw_smooth(cv, clock(s["t"], s["tz"]), L, 2, 8, LABEL, 0.16)
    if s["lapse"] >= 0:
        rsmooth(cv, lapse_text(s["lapse"]), R, 3, 7, SYS_ORANGE, 0.16)
    state = {"DAY": "DAYTIME", "TWILIGHT": "DUSK" if sk["sun"][1] > 180 else "DAWN", "NIGHT": "NIGHT"}[sk["state"]]
    draw_smooth(cv, state, L, 78, 7, SYS_YELLOW if sk["state"] == "DAY" else LABEL2, 0.15)
    rsmooth(cv, clip_text(s["place"], CORNER_BOTTOM), R, 78, 7, LABEL2, 0.15)

def render_strip(cv, s, sk):
    face = s["facing"] * 45
    state = sk["state"]
    if state != "NIGHT":
        cv.rect(X0, STRIP_TOP, X1 - X0 + 1, STRIP_Y - STRIP_TOP, SKY_BG[state])
    box = (X0, STRIP_TOP, X1, STRIP_Y - 1)
    draw_sky(cv, s, sk, lambda alt, az: strip_xy(alt, az, face), box,
             lambda x, y: X0 <= x <= X1 + 0.99 and STRIP_TOP <= y < STRIP_Y, 1.25)
    cv.rect(X0, STRIP_Y, X1 - X0 + 1, H - STRIP_Y, (16, 22, 16))
    cv.rect(X0, STRIP_Y, X1 - X0 + 1, 1, GRAY3)
    if s["hint"]:
        footer(cv, "INS+< > TURN 45\u00b0", LABEL2)
    else:
        for k in range(24):                                    # ticks every 15 degrees, a label every 45
            x = strip_xy(0, k * 15, face)[0]
            if X0 + 2 <= x <= X1 - 2:
                if k % 3:
                    cv.rect(int(x), STRIP_Y + 1, 1, 2, GRAY3)
                else:
                    csmooth(cv, DIRS[k // 3], STRIP_Y + 5, 7, ACCENT if k // 3 == s["facing"] else LABEL2, 0.16, x)
    header(cv, "LOOKING " + DIRS[s["facing"]], ACCENT)
    if s["lapse"] >= 0:
        rsmooth(cv, lapse_text(s["lapse"]), R, 2, 8, SYS_ORANGE, 0.16)
    elif state == "DAY":
        rsmooth(cv, "DAYTIME", R, 2, 8, SYS_YELLOW, 0.16)
    else:
        rsmooth(cv, clock(s["t"], s["tz"]), R, 2, 8, LABEL2, 0.14)

def render_info(cv, s, sk):
    header(cv, "SKY INFO", ACCENT, clip_text(s["place"], 60, 8))
    rise, sset, moon_next = day_events(s["t"], s["tz"], s["lat"], s["lon"])
    draw_sun(cv, L + 4.5, 18.5, 3.2)
    draw_smooth(cv, "\u25b2" + (clock(rise, s["tz"]) if rise else "--:--"), L + 12, 15, 8, LABEL, 0.15)
    rsmooth(cv, "\u25bc" + (clock(sset, s["tz"]) if sset else "--:--"), R, 15, 8, LABEL, 0.15)
    p = sk["phase"]
    draw_moon(cv, L + 4.5, 35.5, 4.5, p, s["lat"] < 0)
    lit = int(round((1.0 - math.cos(2.0 * math.pi * p)) / 2.0 * 100))
    draw_smooth(cv, phase_name(p), L + 12, 29, 8, LABEL, 0.15)
    draw_smooth(cv, "%d%% LIT" % lit, L + 12, 40, 7, LABEL2, 0.15)
    if moon_next:
        rsmooth(cv, "%s %s" % (moon_next[0], clock(moon_next[1], s["tz"])), R, 40, 7, LABEL2, 0.15)
    for i, (name, alt, az) in enumerate(sk["planets"]):
        x = X0 + 12 + i * 23.75
        up = alt > 0
        cv.dot(x, 54, 2.2, PLANET_RGB[name], 1.0 if up else 0.3)
        csmooth(cv, SHORT[name], 59, 7, LABEL if up else GRAY2, 0.15, x)
        csmooth(cv, DIRS[int((az + 22.5) % 360 // 45)] if up else "SET", 68, 7, PLANET_RGB[name] if up else GRAY2,
                0.15, x)
    if s["hint"]:
        footer(cv, "INS+ENTER TIME-LAPSE", LABEL2)
    else:
        state = {"DAY": "DAYTIME", "TWILIGHT": "TWILIGHT", "NIGHT": "NIGHT"}[sk["state"]]
        tail = lapse_text(s["lapse"]) if s["lapse"] >= 0 else clock(s["t"], s["tz"])
        footer(cv, state + "  " + tail, SYS_ORANGE if s["lapse"] >= 0 else GRAY1)

def render(s):
    cv = Canvas()
    sk = sky(s["t"], s["lat"], s["lon"])
    {"DOME": render_dome, "HORIZON": render_strip, "INFO": render_info}[s["view"]](cv, s, sk)
    return cv

# ---------------------------------------------------------------- previews and checks
SAMPLE_T = 1796223600            # 2026-12-02 15:00 UTC = 23:00 in Taipei: Orion high in the south-east
PREVIEW_T = SAMPLE_T - 5400      # 21:30: Orion halfway up, Jupiter rising, Saturn in the west

class FakeClock:
    def __init__(self, t=SAMPLE_T):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m

def _app(clock=None, **kw):
    c = clock or FakeClock()
    a = App(now=c.now, mono=c.mono, offset=lambda ts: 8 * 3600, persist=False)
    a.opts = dict(OPTS, place="TAIPEI")
    a.opts.update(kw)
    a.hint_until = 0
    return a, c

def previews():
    a, _ = _app(FakeClock(PREVIEW_T))
    one = a.snapshot()
    a.on_key("F9"); a.on_key("F8"); a.hint_until = 0
    a.opts["names"] = True                                     # Orion in the south-east, with names
    two = a.snapshot()
    a.on_key("F9"); a.hint_until = 0
    three = a.snapshot()
    return [("1_dome.png", one), ("2_horizon.png", two), ("3_info.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def near(name, got, want, tol):
        nonlocal ok
        if not all(abs((g - w + 180.0) % 360.0 - 180.0) <= tol for g, w in zip(got, want)):
            ok = False; print("FAIL", name, "got", got, "want", want)
    # Meeus, Astronomical Algorithms, examples 12.a / 12.b: mean sidereal time at Greenwich, 1987 April 10
    near("sidereal time 0h", (gmst(2446895.5),), (197.693195,), 0.00001)
    near("sidereal time 19:21", (gmst(2446896.30625),), (128.7378734,), 0.00001)
    near("unix time to julian day", (jd_of(946728000),), (2451545.0,), 1e-9)
    # example 13.b: Venus from Washington (77 03 56 W, 38 55 17 N) at 1987 April 10 19:21 UT; Meeus counts azimuth from
    # the south (68.0337), this app from the north
    lst = gmst(2446896.30625) - 77.065556
    near("altitude / azimuth", alt_az(347.3193375, -6.719892, lst, 38.921389), (15.1249, 248.0337), 0.01)
    near("a star on the meridian", alt_az(100.0, 10.0, 100.0, 25.0), (75.0, 180.0), 1e-6)
    near("the pole star stays at the latitude", (alt_az(37.95, 89.26, 0.0, 25.0)[0],), (25.0,), 0.8)
    # example 25.a: the Sun on 1992 October 13.0 TD; 47.a: the Moon on 1992 April 12.0 TD
    near("sun", sun_pos(2448908.5)[:2], (198.38083, -7.78507), 0.02)
    m = moon_pos(2448724.5)
    near("moon longitude", (m[2],), (133.162655,), 0.4)
    # planets against VSOP87 (PyEphem, astrometric J2000) on 2026-12-02 0h UT and 2000-01-01 12h UT
    for jd, want in ((2461376.5, {"MERCURY": (231.11, -17.17), "VENUS": (206.76, -9.35), "MARS": (154.78, 12.97),
                                  "JUPITER": (148.96, 13.46), "SATURN": (8.02, 0.65)}),
                     (2451545.0, {"MERCURY": (272.09, -24.42), "VENUS": (239.90, -18.45), "MARS": (330.52, -13.18),
                                  "JUPITER": (23.87, 8.60), "SATURN": (38.77, 12.62)})):
        for n, w in want.items():
            near("planet %s %.1f" % (n, jd), planet_pos(n, jd), w, 1.0)
    near("sun 2026-12-02 (of date against J2000: 0.37 degree of precession)", sun_pos(2461376.5)[:2], (247.76, -21.86), 0.5)
    near("moon 2026-12-02", moon_pos(2461376.5)[:2], (168.71, 2.51), 0.6)
    # sunrise and sunset in Taipei on 2026-12-02 (PyEphem: 06:20:54 and 17:04:59 local time)
    rise, sset, _ = day_events(SAMPLE_T, 8 * 3600, 25.03, 121.56)
    near("sunrise", (rise / 60.0,), ((SAMPLE_T - 15 * 3600 - 8 * 3600 + 6 * 3600 + 1254) / 60.0,), 2.0)
    near("sunset", (sset / 60.0,), ((SAMPLE_T - 15 * 3600 - 8 * 3600 + 17 * 3600 + 299) / 60.0,), 2.0)
    check("polar night has no sunrise", day_events(SAMPLE_T, 0, 78.2, 15.6)[:2], (None, None))
    check("day / night: 23:00, 15:00, 06:06, 16:00 in Taipei", [sky(SAMPLE_T + int(h * 3600), 25.03, 121.56)["state"]
                                                              for h in (0, -8, -16.9, -7)], ["NIGHT", "DAY", "TWILIGHT", "DAY"])
    check("twilight edges", [sky_state(a) for a in (0.0, -0.9, -11.9, -12.1)], ["DAY", "TWILIGHT", "TWILIGHT", "NIGHT"])
    sk = sky(SAMPLE_T, 25.03, 121.56)
    check("Saturn up in the west, Venus down", (sk["planets"][4][1] > 30, 200 < sk["planets"][4][2] < 300,
                                                 sk["planets"][1][1] < 0), (True, True, True))
    check("phase names", [phase_name(p) for p in (0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.797, 0.99)],
          ["NEW MOON", "WAX CRESCENT", "FIRST QUARTER", "WAX GIBBOUS", "FULL MOON", "WAN GIBBOUS", "LAST QUARTER",
           "WAN CRESCENT", "NEW MOON"])
    near("moon phase: a waning crescent-gibbous (elongation 73 degrees west)", (sk["phase"] * 360.0,), (360 - 73.2,), 3.0)
    # projection
    near("zenith in the middle", dome_xy(90.0, 123.0, 0.0), (DOME_CX, DOME_CY), 1e-9)
    near("east on the left when north is up", dome_xy(0.0, 90.0, 0.0), (DOME_CX - DOME_R, DOME_CY), 1e-9)
    near("south at the bottom", dome_xy(0.0, 180.0, 0.0), (DOME_CX, DOME_CY + DOME_R), 1e-9)
    near("stereographic radius", (dome_xy(45.0, 0.0, 0.0)[1],), (DOME_CY - DOME_R * math.tan(rad(22.5)),), 1e-9)
    near("turned: north at the bottom when the top is south", dome_xy(0.0, 0.0, 180.0), (DOME_CX, DOME_CY + DOME_R), 1e-9)
    near("strip: facing south, east is left", strip_xy(0.0, 90.0, 180.0), (CX - 90 * STRIP_K, STRIP_Y), 1e-9)
    near("strip: wraps through north", strip_xy(0.0, 350.0, 20.0), (CX - 30 * STRIP_K, STRIP_Y), 1e-9)
    near("strip: narrower higher up", strip_xy(60.0, 50.0, 20.0), (CX + 15 * STRIP_K, STRIP_Y - 60 * STRIP_K), 1e-9)
    # catalogue integrity
    check("stars", len(CAT), 656)
    check("brightest first", all(CAT[i][2] <= CAT[i + 1][2] for i in range(len(CAT) - 1)), True)
    check("star fields in range", all(0 <= ra < 360 and -90 <= de <= 90 and -1.6 <= mg <= 6.3 and 0 <= c <= 4
                                      for ra, de, mg, c in CAT), True)
    check("figure indices valid", all(0 <= i < len(CAT) for _, pls in FIGS for pl in pls for i in pl), True)
    major = {"ORI", "UMA", "CAS", "SCO", "CYG", "LEO", "TAU", "GEM", "CRU", "LYR"}
    check("figures", (len(FIGS), major <= {f[0] for f in FIGS}), (58, True))
    ori = [i for f in FIGS if f[0] == "ORI" for pl in f[1] for i in pl]
    check("Orion has Betelgeuse and Rigel", (STAR_NAMES["BETELGEUSE"] in ori, STAR_NAMES["RIGEL"] in ori), (True, True))
    near("Sirius", CAT[STAR_NAMES["SIRIUS"]][:3], (101.3, -16.7, -1.5), 0.2)
    near("Vega", CAT[STAR_NAMES["VEGA"]][:2], (279.2, 38.8), 0.1)
    near("Polaris", CAT[STAR_NAMES["POLARIS"]][:2], (37.95, 89.26), 0.1)
    # the app
    check("first run guesses the city from the time zone", (guess_place(8 * 3600), guess_place(9 * 3600),
                                                            guess_place(-5 * 3600), guess_place(6 * 3600)),
          ("TAIPEI", "TOKYO", "NEW YORK", "BANGKOK"))
    check("names", (ascii_name("Zhongzheng District"), ascii_name("Sao Paulo"), ascii_name(None)),
          ("ZHONGZHENG DISTRICT", "SAO PAULO", "HERE"))
    a, c = _app()
    sn = a.snapshot()
    check("snapshot", (sn["view"], sn["place"], sn["facing"], sn["t"], sn["lapse"]), ("DOME", "TAIPEI", 4, SAMPLE_T, -1))
    c.t += 25
    check("same minute, same picture", a.snapshot() == sn, True)
    a.opts["place"] = "AUTO"
    check("AUTO before the lookup: a guess", a.snapshot()["place"], "TAIPEI?")
    a.s.update(geo_name="ZHONGZHENG", geo_lat=25.03, geo_lon=121.52)
    check("AUTO after the lookup", a.snapshot()["place"], "ZHONGZHENG")
    a.opts["place"] = "SYDNEY"
    check("south of the equator the default view faces north", a.snapshot()["facing"], 0)
    a.opts["place"] = "TAIPEI"
    a.on_key("F10"); a.on_key("F10")
    check("turn right twice", a.snapshot()["facing"], 6)
    a.on_key("F8"); a.on_key("F8"); a.on_key("F8"); a.on_key("F8"); a.on_key("F8"); a.on_key("F8"); a.on_key("F8")
    check("turn left wraps", a.snapshot()["facing"], 7)
    for _ in range(3):
        a.on_key("F9")
    check("views wrap", a.snapshot()["view"], "DOME")
    a.on_key("F11")
    t0 = a.snapshot()
    c.m += LAPSE_FRAME * 2
    t1 = a.snapshot()
    check("time-lapse: ten minutes a frame", (t0["lapse"], t1["lapse"], t1["t"] - t0["t"]), (600, 1800, 1200))
    a.on_key("F11")
    check("again: back to now", (a.snapshot()["lapse"], a.snapshot()["t"]), (-1, int(c.t // 60 * 60)))
    check("lapse text", (lapse_text(600), lapse_text(3 * 3600 + 1200), lapse_text(27 * 3600)), ("+0H10", "+3H20", "+1D03"))
    check("lapse text, long", (lapse_text(14 * 3600 + 600), lapse_text(9 * 86400)), ("+14H", "+9D00"))
    check("INS chords", ins_table(KEYS, INS_KEYS)["INS+LEFT"], "F8")
    for txt in ("INS VIEW  INS+< > TURN", "INS+< > TURN 45\u00b0", "INS+ENTER TIME-LAPSE"):
        check("hint fits: " + txt, smooth_width(txt, 7) <= R - L, True)
    for w in ("DAYTIME", "NIGHT", "DAWN", "SYDNEY", "TAIPEI?"):
        check("bottom corner fits: " + w, smooth_width(w, 7) <= CORNER_BOTTOM, True)
    for w in ("+9H50", "+23H", "+9D23"):
        check("top corner fits: " + w, smooth_width(w, 7, 0.16) <= CORNER_TOP, True)
    check("top corner fits the clock", smooth_width("23:59", 8, 0.16) <= CORNER_TOP, True)
    for y0, y1, w in ((2, 9, CORNER_TOP), (78, 85, CORNER_BOTTOM)):    # the corner boxes stay clear of the dome
        y = y1 if y0 < DOME_CY else y0
        check("corner box %d" % y0, L + w <= DOME_CX - math.sqrt(DOME_R ** 2 - (y - DOME_CY) ** 2), True)
    for n in PHASES:
        check("phase name fits: " + n, smooth_width(n, 8) <= R - L - 12, True)
    shots = [sn for _, sn in previews()]
    day = dict(shots[0], t=SAMPLE_T - 8 * 3600)
    for sn in shots + [day, dict(day, view="HORIZON"), dict(day, view="INFO"), dict(shots[0], hint=True, names=True),
                       dict(shots[1], hint=True, lapse=4200), dict(shots[2], hint=True),
                       dict(shots[0], lat=-33.87, lon=151.21, place="SYDNEY", facing=0, lines=False),
                       dict(shots[0], lat=78.2, lon=15.6, place="LONGYEARBYEN"),
                       dict(shots[2], lat=78.2, lon=15.6, t=SAMPLE_T - 8 * 3600)]:
        render(sn)
    print("starchart sim:", "ok" if ok else "FAILED")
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
