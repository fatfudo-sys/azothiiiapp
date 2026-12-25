"""ROG AZOTH II Lunar Calendar.

Today's date in the traditional lunar calendar on a tear-off calendar page, the 24 solar terms on a season wheel and a
list of what comes next. Everything is computed on this PC from astronomical formulas; nothing is downloaded.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS page    INS+> next day    INS+< previous day    INS+Esc quit
Data: none. New moons and solar terms follow J. Meeus, Astronomical Algorithms (truncated VSOP87), in UTC+8.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "lunar"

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

# ---------------------------------------------------------------- the app
QUIT_KEY = False
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = (0x7D, 0x7E)
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+UP": None, "INS+DOWN": None,
            "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
FIRST_YEAR, LAST_YEAR = 1950, 2099
PAGES = ("day", "wheel", "list")
BACK_AFTER = 90.0                                              # seconds without a key: back to today

# ---------------------------------------------------------------- astronomy (Meeus)
def delta_t(y):
    """TT - UT in seconds (Espenak and Meeus polynomials)."""
    if y < 1961:
        t = y - 1950
        return 29.07 + 0.407 * t - t * t / 233.0 + t ** 3 / 2547.0
    if y < 1986:
        t = y - 1975
        return 45.45 + 1.067 * t - t * t / 260.0 - t ** 3 / 718.0
    if y < 2005:
        t = y - 2000
        return 63.86 + 0.3345 * t - 0.060374 * t ** 2 + 0.0017275 * t ** 3 + 0.000651814 * t ** 4 + 0.00002373599 * t ** 5
    if y < 2050:
        t = y - 2000
        return 62.92 + 0.32217 * t + 0.005589 * t * t
    return -20 + 32 * ((y - 1820) / 100.0) ** 2 - 0.5628 * (2150 - y)

_NEW = ((-0.40720, 0, 0, 1, 0, 0), (0.17241, 1, 1, 0, 0, 0), (0.01608, 0, 0, 2, 0, 0), (0.01039, 0, 0, 0, 2, 0),
        (0.00739, 1, -1, 1, 0, 0), (-0.00514, 1, 1, 1, 0, 0), (0.00208, 2, 2, 0, 0, 0), (-0.00111, 0, 0, 1, -2, 0),
        (-0.00057, 0, 0, 1, 2, 0), (0.00056, 1, 1, 2, 0, 0), (-0.00042, 0, 0, 3, 0, 0), (0.00042, 1, 1, 0, 2, 0),
        (0.00038, 1, 1, 0, -2, 0), (-0.00024, 1, -1, 2, 0, 0), (-0.00017, 0, 0, 0, 0, 1), (-0.00007, 0, 2, 1, 0, 0),
        (0.00004, 0, 0, 2, -2, 0), (0.00004, 0, 3, 0, 0, 0), (0.00003, 0, 1, 1, -2, 0), (0.00003, 0, 0, 2, 2, 0),
        (-0.00003, 0, 1, 1, 2, 0), (0.00003, 0, -1, 1, 2, 0), (-0.00002, 0, -1, 1, -2, 0), (-0.00002, 0, 1, 3, 0, 0),
        (0.00002, 0, 0, 4, 0, 0))                              # (amplitude, power of E, M, M', F, Omega)
_PLANETS = ((299.77, 0.107408, 325), (251.88, 0.016321, 165), (251.83, 26.651886, 164), (349.42, 36.412478, 126),
            (84.66, 18.206239, 110), (141.74, 53.303771, 62), (207.14, 2.453732, 60), (154.84, 7.306860, 56),
            (34.52, 27.261239, 47), (207.19, 0.121824, 42), (291.34, 1.844379, 40), (161.72, 24.198154, 37),
            (239.56, 25.513099, 35), (331.55, 3.592518, 23))

def new_moon(k):
    """Julian day (terrestrial time) of new moon number k (0 = January 2000)."""
    t = k / 1236.85
    e = 1 - 0.002516 * t - 0.0000074 * t * t
    m = 2.5534 + 29.10535670 * k - 0.0000014 * t * t
    mp = 201.5643 + 385.81693528 * k + 0.0107582 * t * t + 0.00001238 * t ** 3
    f = 160.7108 + 390.67050284 * k - 0.0016118 * t * t - 0.00000227 * t ** 3
    om = 124.7746 - 1.56375588 * k + 0.0020672 * t * t
    jd = 2451550.09766 + 29.530588861 * k + 0.00015437 * t * t - 0.000000150 * t ** 3
    for amp, pe, a, b, c, d in _NEW:
        jd += amp * e ** pe * math.sin(math.radians(a * m + b * mp + c * f + d * om))
    for i, (base, rate, amp) in enumerate(_PLANETS):
        jd += amp * 1e-6 * math.sin(math.radians(base + rate * k - (0.009173 * t * t if i == 0 else 0)))
    return jd

# Earth's heliocentric longitude, VSOP87 (amplitude in 1e-8 rad, phase, rate per thousand years), largest terms
_L = (
    ((175347046, 0, 0), (3341656, 4.6692568, 6283.07585), (34894, 4.6261, 12566.1517), (3497, 2.7441, 5753.3849),
     (3418, 2.8289, 3.5231), (3136, 3.6277, 77713.7715), (2676, 4.4181, 7860.4194), (2343, 6.1352, 3930.2097),
     (1324, 0.7425, 11506.7698), (1273, 2.0371, 529.691), (1199, 1.1096, 1577.3435), (990, 5.233, 5884.927),
     (902, 2.045, 26.298), (857, 3.508, 398.149), (780, 1.179, 5223.694), (753, 2.533, 5507.553),
     (505, 4.583, 18849.228), (492, 4.205, 775.523), (357, 2.92, 0.067), (317, 5.849, 11790.629),
     (284, 1.899, 796.298), (271, 0.315, 10977.079), (243, 0.345, 5486.778), (206, 4.806, 2544.314),
     (205, 1.869, 5573.143), (202, 2.458, 6069.777), (156, 0.833, 213.299), (132, 3.411, 2942.463),
     (126, 1.083, 20.775), (115, 0.645, 0.98), (103, 0.636, 4694.003), (102, 0.976, 15720.839),
     (102, 4.267, 7.114), (99, 6.21, 2146.17), (98, 0.68, 155.42), (86, 5.98, 161000.69), (85, 1.3, 6275.96),
     (85, 3.67, 71430.7), (80, 1.81, 17260.15), (79, 3.04, 12036.46), (75, 1.76, 5088.63), (74, 3.5, 3154.69),
     (74, 4.68, 801.82), (70, 0.83, 9437.76), (62, 3.98, 8827.39), (61, 1.82, 7084.9), (57, 2.78, 6286.6),
     (56, 4.39, 14143.5), (56, 3.47, 6279.55), (52, 0.19, 12139.55)),
    ((628331966747, 0, 0), (206059, 2.678235, 6283.07585), (4303, 2.6351, 12566.1517), (425, 1.59, 3.523),
     (119, 5.796, 26.298), (109, 2.966, 1577.344), (93, 2.59, 18849.23), (72, 1.14, 529.69), (68, 1.87, 398.15),
     (67, 4.41, 5507.55), (59, 2.89, 5223.69), (56, 2.17, 155.42), (45, 0.4, 796.3), (36, 0.47, 775.52),
     (29, 2.65, 7.11), (21, 5.34, 0.98), (19, 1.85, 5486.78), (19, 4.97, 213.3), (17, 2.99, 6275.96),
     (16, 0.03, 2544.31), (16, 1.43, 2146.17), (15, 1.21, 10977.08)),
    ((52919, 0, 0), (8720, 1.0721, 6283.0758), (309, 0.867, 12566.152), (27, 0.05, 3.52), (16, 5.19, 26.3),
     (16, 3.68, 155.42), (10, 0.76, 18849.23), (9, 2.06, 77713.77), (7, 0.83, 775.52), (5, 4.66, 1577.34)),
    ((289, 5.844, 6283.076), (35, 0, 0), (17, 5.49, 12566.15), (3, 5.2, 155.42), (1, 4.72, 3.52)),
    ((114, 3.142, 0), (8, 4.13, 6283.08), (1, 3.84, 12566.15)))

def sun_longitude(jd):
    """Apparent geocentric ecliptic longitude of the Sun in degrees at a Julian day (terrestrial time)."""
    tau = (jd - 2451545.0) / 365250.0
    lon = 0.0
    for power, series in enumerate(_L):
        lon += sum(a * math.cos(b + c * tau) for a, b, c in series) * tau ** power
    t = tau * 10.0
    g = math.radians(357.52911 + 35999.05029 * t)
    r = 1.000140 - 0.016708 * math.cos(g) - 0.000141 * math.cos(2 * g)
    om = math.radians(125.04452 - 1934.136261 * t)
    ls, lm = math.radians(280.4665 + 36000.7698 * t), math.radians(218.3165 + 481267.8813 * t)
    nut = -17.20 * math.sin(om) - 1.32 * math.sin(2 * ls) - 0.23 * math.sin(2 * lm) + 0.21 * math.sin(2 * om)
    return (math.degrees(lon / 1e8) + 180.0 + (nut - 0.09033 - 20.4898 / r) / 3600.0) % 360.0

EPOCH = 1721425                                                # Julian day number - date.toordinal()

def china_date(jd):
    """The calendar date in UTC+8 of a terrestrial-time Julian day."""
    year = 2000 + (jd - 2451545.0) / 365.25
    ut = jd - delta_t(year) / 86400.0 + 8.0 / 24.0
    return datetime.date.fromordinal(int(math.floor(ut + 0.5)) - EPOCH)

# terms in calendar order; term i of a year is when the Sun reaches (285 + 15 i) degrees
TERMS = ("小寒", "大寒", "立春", "雨水", "驚蟄", "春分", "清明", "穀雨", "立夏", "小滿", "芒種", "夏至",
         "小暑", "大暑", "立秋", "處暑", "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至")
TERMS_EN = ("MINOR COLD", "MAJOR COLD", "SPRING BEGINS", "RAIN WATER", "INSECTS WAKE", "SPRING EQUINOX", "CLEAR BRIGHT",
            "GRAIN RAIN", "SUMMER BEGINS", "GRAIN FILLS", "GRAIN IN EAR", "SUMMER SOLSTICE", "MINOR HEAT", "MAJOR HEAT",
            "AUTUMN BEGINS", "HEAT ENDS", "WHITE DEW", "AUTUMN EQUINOX", "COLD DEW", "FROST FALLS", "WINTER BEGINS",
            "MINOR SNOW", "MAJOR SNOW", "WINTER SOLSTICE")
_cache = {}

def term_date(year, i):
    """The date (UTC+8) of term i (0 = Minor Cold, early January) of a Gregorian year."""
    key = ("t", year, i)
    if key not in _cache:
        target = (285 + 15 * i) % 360
        jd = datetime.date(year, 1, 1).toordinal() + EPOCH + 4.5 + 15.2184 * i
        for _ in range(8):
            diff = (target - sun_longitude(jd) + 180.0) % 360.0 - 180.0
            jd += diff * 365.2422 / 360.0
            if abs(diff) < 1e-6:
                break
        _cache[key] = china_date(jd)
    return _cache[key]

def moon_date(k):
    key = ("m", k)
    if key not in _cache:
        _cache[key] = china_date(new_moon(k))
    return _cache[key]

def month_start(d):
    """The number of the new moon that starts the lunar month containing date d."""
    k = int((d.toordinal() + EPOCH - 2451550.1) / 29.530588861)
    while moon_date(k) > d:
        k -= 1
    while moon_date(k + 1) <= d:
        k += 1
    return k

def sui(year):
    """The months from the 11th month before the winter solstice of year-1 to the next 11th month:
    [(start date, month number, leap?, lunar year)]."""
    key = ("s", year)
    if key not in _cache:
        k0, k1 = month_start(term_date(year - 1, 23)), month_start(term_date(year, 23))
        zhongqi = [term_date(y, i) for y in (year - 1, year) for i in range(1, 24, 2)]
        leap_at = None
        if k1 - k0 == 13:                                      # 13 months: the first without a major term is leap
            for j in range(1, 13):
                a, b = moon_date(k0 + j), moon_date(k0 + j + 1)
                if not any(a <= z < b for z in zhongqi):
                    leap_at = j
                    break
        out, num, lyear = [], 11, year - 1
        out.append((moon_date(k0), 11, False, lyear))
        for j in range(1, k1 - k0):
            leap = j == leap_at
            if not leap:
                num = num % 12 + 1
                if num == 1:
                    lyear = year
            out.append((moon_date(k0 + j), num, leap, lyear))
        out.append((moon_date(k1), None, False, None))         # end marker
        _cache[key] = out
    return _cache[key]

def lunar_of(d):
    """(lunar year, month, leap?, day, days in that month) of a date."""
    months = sui(d.year)
    if d >= months[-1][0]:
        months = sui(d.year + 1)
    for (a, num, leap, ly), (b, _, _, _) in zip(months, months[1:]):
        if a <= d < b:
            return ly, num, leap, (d - a).days + 1, (b - a).days
    raise ValueError("date outside its sui")

def term_around(d):
    """(index, date, year) of the latest term on or before d, and of the next one after d."""
    seq = [(i, term_date(y, i), y) for y in (d.year - 1, d.year, d.year + 1) for i in range(24)
           if (y == d.year) or (y < d.year and i >= 22) or (y > d.year and i < 6)]
    last = [x for x in seq if x[1] <= d][-1]
    return last, [x for x in seq if x[1] > d]

# ---------------------------------------------------------------- words
STEMS, BRANCHES, ZODIAC = "甲乙丙丁戊己庚辛壬癸", "子丑寅卯辰巳午未申酉戌亥", "鼠牛虎兔龍蛇馬羊猴雞狗豬"
NUM = "一二三四五六七八九十"
WEEK = "一二三四五六日"

def year_name(y):
    return STEMS[(y - 4) % 10] + BRANCHES[(y - 4) % 12] + "年"

def month_name(m, leap=False):
    base = "正月" if m == 1 else "臘月" if m == 12 else "十一月" if m == 11 else NUM[m - 1] + "月"
    return ("閏" if leap else "") + base

def day_name(n):
    if n <= 10:
        return "初" + NUM[n - 1]
    if n < 20:
        return "十" + NUM[n - 11]
    if n == 20:
        return "二十"
    if n < 30:
        return "廿" + NUM[n - 21]
    return "三十"

FESTIVALS = {(1, 1): ("春節", "NEW YEAR"), (1, 15): ("元宵節", "LANTERN"), (5, 5): ("端午節", "DRAGON BOAT"),
             (7, 7): ("七夕", "QIXI"), (8, 15): ("中秋節", "MID-AUTUMN"), (9, 9): ("重陽節", "DOUBLE NINTH"),
             (12, 8): ("臘八", "LABA")}

def festival(d):
    """(Chinese, English) name of a traditional festival on date d, or None."""
    _, m, leap, day, size = lunar_of(d)
    if m == 12 and not leap and day == size:
        return ("除夕", "NEW YEAR'S EVE")
    return None if leap else FESTIVALS.get((m, day))

def next_festival(d):
    for n in range(1, 420):
        x = d + datetime.timedelta(days=n)
        f = festival(x)
        if f:
            return n, x, f
    return None

# ---------------------------------------------------------------- the app
def clamp_date(d):
    return max(datetime.date(FIRST_YEAR, 1, 1), min(datetime.date(LAST_YEAR, 12, 31), d))

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist
        saved = load_settings({"page": "day"}) if persist else {"page": "day"}
        self.page = saved["page"] if saved["page"] in PAGES else "day"
        self.offset, self.touched = 0, 0.0
        self.made = (None, None)
    def start(self):
        self.touched = self.clock()
    def stop(self):
        pass
    def on_key(self, key):
        if key == "F13":
            self.page = PAGES[(PAGES.index(self.page) + 1) % len(PAGES)]
            if self.persist:
                save_settings({"page": self.page})
        elif key in ("F14", "F15"):
            self.offset += 1 if key == "F14" else -1
        self.touched = self.clock()
    def snapshot(self):
        if self.offset and self.clock() - self.touched > BACK_AFTER:
            self.offset = 0
        real = clamp_date(self.today())
        d = clamp_date(real + datetime.timedelta(days=self.offset))
        self.offset = (d - real).days
        if self.made[0] != (d, self.offset):
            self.made = ((d, self.offset), facts(d, self.offset))
        return dict(self.made[1], page=self.page)

def facts(d, offset):
    """Everything the pages show about one date, as plain data."""
    ly, m, leap, day, size = lunar_of(d)
    last, coming = term_around(d)
    nxt = coming[0]
    fest = festival(d)
    nf = next_festival(d)
    return {"y": d.year, "m": d.month, "d": d.day, "wd": d.weekday(), "offset": offset,
            "ly": ly, "lm": m, "leap": leap, "ld": day, "size": size,
            "term": last[0], "term_day": (d - last[1]).days, "next": nxt[0], "next_in": (nxt[1] - d).days,
            "coming": [(i, x.month, x.day, (x - d).days) for i, x, _ in coming[:3]],
            "fest": list(fest) if fest else None,
            "nfest": [nf[0], nf[1].month, nf[1].day, nf[2][0], nf[2][1]] if nf else None}

CJK_GLYPHS = (
    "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"
)

# ---------------------------------------------------------------- Chinese text: Windows GDI, baked glyphs elsewhere
def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 256, 48
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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
                              ("GdiFlush", wt.BOOL, []),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn)
            f.restype, f.argtypes = res, args
        self.g, self.fonts = gdi32, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def raster(self, s, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        if not all(ch in g for ch in s):
            return None                                        # not baked: the caller shows its Latin fallback
        h = max((len(g[ch][1]) for ch in s), default=px)
        rows = [""] * h
        for ch in s:
            adv, rr = g[ch]
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return sum(g[ch][0] for ch in s), tuple(rows)

class Zh:
    """Chinese text on the canvas. The provider is made on first use; any failure means "cannot draw" (None)."""
    def __init__(self):
        self.text, self.cache = None, {}
    def provider(self):
        if self.text is None:
            try:
                self.text = GdiText()
            except Exception:                                  # not Windows, or GDI refused
                blob = "".join(CJK_GLYPHS)
                self.text = GlyphText(json.loads(zlib.decompress(base64.b64decode(blob)).decode("utf-8")) if blob else {})
        return self.text
    def raster(self, s, px):
        """(width, rows of coverage) cut to the rows that hold ink, or None."""
        key = (s, px)
        if key not in self.cache:
            try:
                got = self.provider().raster(s, px)
            except Exception:
                got = None
            if got is not None:
                w, rows = got
                used = [i for i, r in enumerate(rows) if r.strip("0")]
                got = (w, rows[used[0]:used[-1] + 1]) if used else (w, ())
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[key] = got
        return self.cache[key]

ZH = Zh()

def zh_fit(s, max_w, sizes):
    """(raster, px) at the first of `sizes` that fits max_w, the last one cut short if none does; (None, 0) if undrawable."""
    for px in sizes:
        got = ZH.raster(s, px)
        if got is None:
            return None, 0
        if got[0] <= max_w:
            return got, px
    while len(s) > 1:
        s = s[:-1]
        got = ZH.raster(s, sizes[-1])
        if got is None or got[0] <= max_w:
            break
    return got, sizes[-1]

def zh(cv, s, x, cy, sizes, color, align="c", max_w=116):
    """Draw s with its ink centred vertically on cy; x is the centre ("c"), left ("l") or right ("r") end.
    Returns the width, or None when Chinese cannot be drawn here (the caller then draws a Latin fallback)."""
    got, _ = zh_fit(s, max_w, sizes)
    if got is None:
        return None
    w, rows = got
    x0 = int(x - w / 2.0 + 0.5) if align == "c" else x - w if align == "r" else x
    y0 = int(cy - len(rows) / 2.0 + 0.5)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x0 + dx <= X1:
                cv.blend(x0 + dx, y0 + dy, color, int(ch, 16) / 15.0)
    return w

# ---------------------------------------------------------------- drawing
PAPER, INK, RED_INK, FAINT = (232, 222, 200), (38, 30, 26), (176, 34, 30), (130, 112, 92)
SEASON = ((96, 208, 110), (255, 96, 70), (240, 164, 40), (96, 170, 255))      # spring summer autumn winter
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def season_of(i):
    return SEASON[((i - 2) % 24) // 6]                         # spring starts at Lichun (term 2)

def render_day(cv, s):
    cv.rrect(25, 3, 111, 82, 4, PAPER)
    cv.rrect(25, 3, 111, 19, 4, RED_INK)
    cv.rect(25, 16, 111, 6, RED_INK)
    for x in range(27, 133, 6):                                # the torn edge left by yesterday's page
        cv.rect(x, 22, 3, 1 + (x // 6) % 2, RED_INK)
    for x in (48, 112):                                        # binder rings
        cv.dot(x, 5, 3.2, (20, 16, 14))
        cv.rrect(x - 1, 0, 3, 6, 1.5, (188, 188, 196))
    zod = ZODIAC[(s["ly"] - 4) % 12]
    if zh(cv, year_name(s["ly"]) + " " + zod, 29, 13, (12,), PAPER, "l") is None:
        draw_text(cv, "LUNAR %d" % s["ly"], 29, 10, 1, PAPER)
    if zh(cv, "週" + WEEK[s["wd"]], 131, 13, (12,), PAPER, "r") is None:
        rtext(cv, DAYS[s["wd"]], 131, 10, 1, PAPER)
    big = day_name(s["ld"])
    month = month_name(s["lm"], s["leap"])
    greg = "%d/%d" % (s["m"], s["d"])                          # the western date and the days browsed, in the corners
    off = "%+dD" % s["offset"] if s["offset"] else ""
    small = 7 if len(month) > 3 else 8                         # the month keeps between them: 閏十一月 is wide
    left = 29 + smooth_width(greg, small, 0.17) + 2
    right = 131 - smooth_width(off, small, 0.19) - 2 if off else 133
    got, _ = zh_fit(month, right - left, (12, 11, 10, 9))
    if got is None:
        if s["leap"]:                                          # the corners of this line hold the western date
            csmooth(cv, "LEAP", 29, 7, INK, 0.17)
        csmooth(cv, "%d/%d" % (s["lm"], s["ld"]), 39, 22, RED_INK, 0.17)
    else:
        half = got[0] // 2
        zh(cv, month, max(left + half, min(CX, right - half)), 32, (12, 11, 10, 9), INK, max_w=right - left)
        zh(cv, big, CX, 51, (30,), RED_INK)
    cv.rect(31, 66, 99, 1, FAINT)
    if s["fest"]:
        label, en, col = s["fest"][0], s["fest"][1], RED_INK
    elif s["term_day"] == 0:
        label, en, col = "今日" + TERMS[s["term"]], TERMS_EN[s["term"]], RED_INK
    else:
        label = "%s %d 天後" % (TERMS[s["next"]], s["next_in"])
        en, col = "%s IN %dD" % (TERMS_EN[s["next"]], s["next_in"]), INK
    if zh(cv, label, CX, 76, (12,), col) is None:
        size = fit_size(en, 100, (8, 7), 0.16)
        csmooth(cv, en, 72, size, col, 0.16)
    draw_smooth(cv, greg, 29, 29, small, FAINT, 0.17)
    if off:
        rsmooth(cv, off, 131, 29, small, RED_INK, 0.19)

def render_wheel(cv, s):
    cx, cy, r = 60, 43, 33
    for i in range(24):
        a = math.radians(-90 + (i - 23) * 15)                  # the winter solstice at the top
        col = season_of(i)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if i == s["term"]:
            continue
        cv.dot(x, y, 2.3 if i % 6 != 5 else 3.0, col, 1.0 if i == s["next"] else 0.55)
    a0 = (s["term"] - 23) * 15
    span = s["term_day"] + s["next_in"]
    a = math.radians(-90 + a0 + 15.0 * s["term_day"] / span)   # how far we are towards the next term
    cv.ring(cx, cy, r - 6, 2.0, GRAY5)
    cv.ring(cx, cy, r - 6, 2.0, season_of(s["term"]), ((a0 + 15.0 * s["term_day"] / span) % 360) / 360.0 or 0.004)
    px, py = cx + r * math.cos(a), cy + r * math.sin(a)
    cv.dot(px, py, 5.0, LABEL)
    cv.dot(px, py, 3.0, season_of(s["term"]))
    name = TERMS[s["term"]]
    if zh(cv, name[0], cx, 33, (19,), LABEL) is None:
        csmooth(cv, "%d/24" % ((s["term"] - 2) % 24 + 1), 37, 11, LABEL, 0.17, cx)
    else:
        zh(cv, name[1], cx, 54, (19,), LABEL)
    if s["offset"]:                                            # browsing: say how far from today the wheel is
        draw_smooth(cv, "%+dD" % s["offset"], 23, 3, 7, LABEL2, 0.17)
    rx = 118
    if zh(cv, "下一個", rx, 14, (11,), LABEL2) is None:
        csmooth(cv, "NEXT", 10, 8, LABEL2, 0.15, rx)
    col = season_of(s["next"])
    if zh(cv, TERMS[s["next"]], rx, 30, (17, 15), col) is None:
        words = TERMS_EN[s["next"]].split()
        for n, w in enumerate(words[:2]):
            size = fit_size(w, 40, (8, 7, 6))                  # SOLSTICE is the widest word
            csmooth(cv, w, 23 + n * 10, size, col, 0.17, rx)
    _, mm, dd, left = s["coming"][0]
    csmooth(cv, "%d/%d" % (mm, dd), 45, 11, LABEL, 0.17, rx)
    cv.rrect(101, 62, 34, 18, 7, col)
    if zh(cv, "%d 天" % left, rx, 71, (13,), BLACK) is None:
        csmooth(cv, "%dD" % left, 67, 9, BLACK, 0.19, rx)

def render_list(cv, s):
    if zh(cv, "接下來", 23, 8, (13,), SYS_YELLOW, "l") is None:
        draw_smooth(cv, "COMING UP", 23, 3, 9, SYS_YELLOW, 0.17)
    rsmooth(cv, "%s %d" % (MONTHS[s["m"] - 1], s["d"]), R, 3, 8, LABEL2)
    rows = [(TERMS[i], TERMS_EN[i], mm, dd, left, season_of(i)) for i, mm, dd, left in s["coming"]]
    if s["nfest"]:
        left, mm, dd, name, en = s["nfest"]
        rows.append((name, en, mm, dd, left, (255, 72, 60)))
    for n, (name, en, mm, dd, left, col) in enumerate(sorted(rows, key=lambda r: r[4])[:4]):
        y = 16 + n * 17
        cv.rrect(22, y, 117, 15, 5, GRAY6)
        cv.rrect(25, y + 3, 3, 9, 1.5, col)
        date = "%d/%d" % (mm, dd)
        if zh(cv, name, 32, y + 8, (12,), LABEL, "l") is None:
            if smooth_width(en, 7, 0.15) > 56:                 # a long English name takes the date's column
                date = ""
            draw_smooth(cv, en, 30, y + 4, 7, LABEL, 0.15)
        if date:
            rsmooth(cv, date, 111, y + 4, 8, LABEL2, 0.16)
        rsmooth(cv, "%dD" % left, 136, y + 4, 8, col, 0.19)

def render(s):
    cv = Canvas()
    {"day": render_day, "wheel": render_wheel, "list": render_list}[s["page"]](cv, s)
    return cv

def sample(d, page, offset=0):
    return dict(facts(d, offset), page=page)

def previews():
    return [("1_day.png", sample(datetime.date(2026, 10, 5), "day")),
            ("2_wheel.png", sample(datetime.date(2027, 4, 9), "wheel")),
            ("3_list.png", sample(datetime.date(2027, 1, 20), "list"))]

def demo():
    """Days are turned over one by one (to the Mid-Autumn Festival), then the wheel and the list."""
    out = [sample(datetime.date(2026, 9, 20) + datetime.timedelta(days=i), "day", i) for i in range(8)]
    out += [sample(datetime.date(2026, 10, 1) + datetime.timedelta(days=i * 4), "wheel") for i in range(5)]
    out += [sample(datetime.date(2026, 10, d), "list") for d in (17, 19, 24)]
    return out

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    D = datetime.date
    for y, m, d in ((2000, 2, 5), (2020, 1, 25), (2021, 2, 12), (2022, 2, 1), (2023, 1, 22), (2024, 2, 10),
                    (2025, 1, 29), (2026, 2, 17), (2027, 2, 6), (2028, 1, 26), (2029, 2, 13), (2030, 2, 3),
                    (2033, 1, 31), (2034, 2, 19)):
        check("new year %d" % y, lunar_of(D(y, m, d))[:4], (y, 1, False, 1))
    for d, m in ((D(2020, 5, 23), 4), (D(2023, 3, 22), 2), (D(2025, 7, 25), 6), (D(2033, 12, 22), 11)):
        check("leap month from %s" % d, lunar_of(d)[1:4], (m, True, 1))
    check("mid autumn 2026", lunar_of(D(2026, 9, 25))[1:4], (8, False, 15))
    check("dragon boat 2026", festival(D(2026, 6, 19))[0], "端午節")
    check("eve 2027", festival(D(2027, 2, 5))[0], "除夕")
    for i, m, d in ((0, 1, 5), (2, 2, 4), (6, 4, 5), (11, 6, 21), (23, 12, 22)):
        check("term %d of 2026" % i, term_date(2026, i), D(2026, m, d))
    check("winter solstice 2025", term_date(2025, 23), D(2025, 12, 21))
    check("qingming 2024", term_date(2024, 6), D(2024, 4, 4))
    check("ganzhi 2026", year_name(2026), "丙午年")
    check("names", [day_name(n) for n in (1, 10, 11, 20, 21, 30)], ["初一", "初十", "十一", "二十", "廿一", "三十"])
    check("months", [month_name(1), month_name(12), month_name(6, True)], ["正月", "臘月", "閏六月"])
    for d in (D(FIRST_YEAR, 1, 1), D(LAST_YEAR, 12, 31)):
        check("range " + str(d), 1 <= lunar_of(d)[3] <= 30, True)
        facts(d, 0)
    day = D(2026, 1, 1)
    prev = lunar_of(day)
    for _ in range(800):                                       # every day follows the one before
        day += datetime.timedelta(days=1)
        cur = lunar_of(day)
        if not (cur[3] == prev[3] + 1 or (cur[3] == 1 and prev[3] == prev[4] and prev[4] in (29, 30))):
            check("sequence at %s" % day, cur, prev)
            break
        prev = cur
    now = [0.0]
    a = App(today=lambda: D(2026, 12, 25), clock=lambda: now[0], persist=False)
    check("today", (a.snapshot()["page"], a.snapshot()["offset"]), ("day", 0))
    a.on_key("F14"); a.on_key("F14"); a.on_key("F15")
    check("browse", (a.snapshot()["offset"], a.snapshot()["d"]), (1, 26))
    now[0] = BACK_AFTER + 1
    check("back to today", a.snapshot()["offset"], 0)
    for page in ("wheel", "list", "day"):
        a.on_key("F13")
        check("page", a.snapshot()["page"], page)
        render(a.snapshot())
    b = App(today=lambda: D(2150, 1, 1), persist=False)
    check("clamped", b.snapshot()["y"], LAST_YEAR)
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E])
    check("quit key", QUIT_KEY, False)
    saved, ZH.text = ZH.text, GlyphText({})                    # no Chinese font: the Latin fallbacks
    ZH.cache.clear()
    for _, s in previews():
        for page in PAGES:
            px = render(dict(s, page=page)).px
            check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                              for k in range(3)), False)
    for i in range(24):                                        # every term name, in Latin, stays on the screen
        px = render(dict(sample(D(2026, 12, 25), "wheel"), next=i)).px
        check("wheel name %d inside" % i, any(px[(y * W + X1 + 1) * 3 + k] for y in range(H) for k in range(3)), False)
    ZH.text = saved
    ZH.cache.clear()
    print("lunar sim:", "ok" if ok else "FAILED")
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
