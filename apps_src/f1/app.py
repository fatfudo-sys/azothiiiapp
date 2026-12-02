"""ROG AZOTH II Formula 1 -- the next race and the championship tables.

Three views: the next Grand Prix (name, place, a countdown and the start in this PC's local time), the top of
the drivers' championship and the top of the constructors' championship, five rows a page. Between seasons the
first view says so and the tables keep the final standings.
Keys (only these are swallowed, normal typing is untouched):
  F9 next view   F10 next session of the weekend / next page of the table   F12 quit
Data: the Jolpica F1 API (api.jolpi.ca, the community successor of the Ergast API), read once an hour.
Unofficial; not associated with Formula 1. Text only: no logos or team artwork.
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
APP = "f1"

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
# what an INS chord means when the app does not say otherwise (an app's INS_KEYS overrides, None removes one)
INS_DEFAULT = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
               "INS+LEFT": "LEFT", "INS+RIGHT": "RIGHT", "INS+UP": "UP", "INS+DOWN": "DOWN", "INS+ESC": "QUIT"}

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
