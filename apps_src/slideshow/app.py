"""ROG AZOTH II Slideshow.

Shows the pictures of a folder one after another. Put JPEG, PNG or BMP files in the folder named slideshow inside the
app's data folder (it is made on the first start): each picture fills the screen for ten seconds, in the order of
the file names. The folder is looked at every few seconds, so new pictures join in by themselves.
Keys (only these are swallowed, normal typing is untouched):
  F9 previous picture   F10 next picture   F11 pause / go on   F12 quit
Settings, in the page's settings file: "folder" (another folder; empty = the one above), "interval" (seconds per
picture, 2 to 3600) and "fit" ("fill" crops the picture to fill the screen, "fit" shows all of it with black bars).
JPEG is read with Windows GDI+ (any kind), elsewhere baseline JPEG with the standard library. PNG (not interlaced) and
BMP (24 or 32 bits, no compression) are read with the standard library. A file that cannot be read is left out;
PNG and BMP pictures larger than 4096 pixels a side are too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "slideshow"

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

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+LEFT": "F9", "INS+3": "F11", "INS+SPACE": "F11",
            "INS+ENTER": "F11", "INS+BACKSPACE": None}                     # used when it runs on its own
FX, FW, FH = X0, X1 - X0 + 1, H        # where a picture goes: the safe area, so the strips beside it stay black
EXTS = (".png", ".bmp", ".jpg", ".jpeg")
FITS = ("fill", "fit")
MAX_SIDE, MAX_PIXELS, MAX_BYTES = 4096, 16000000, 80 << 20
INTERVAL_MIN, INTERVAL_MAX = 2, 3600
SCAN_S, OVERLAY_S, HINT_S, KEEP = 5, 2, 6, 6
# ---------------------------------------------------------------- reading pictures
# The readers (PNG, BMP and baseline JPEG) and the box scaling are the kit's image part (`# uses: image`); this page
# keeps its own size limits and asks for frames of the safe area's size.
def probe(path, size):
    """A quick look at the start of a file: raises unless it is a picture this page can read. A JPEG is only fully
    checked when it is read."""
    with open(path, "rb") as f:
        data = f.read(66)
    if size > MAX_BYTES:
        raise ValueError("too large")
    if data[:8] == PNG_MAGIC:
        png_head(data, MAX_SIDE, MAX_PIXELS)
    elif img_kind(data) == "jpeg":
        if len(data) < 6 or struct.unpack(">H", data[4:6])[0] < 2:
            raise ValueError("not a JPEG")                     # the first segment after the start must have a length
    else:
        bmp_head(data, size, MAX_SIDE, MAX_PIXELS)

# ---------------------------------------------------------------- scaling
def placement(w, h, mode):
    """Where a picture of w x h goes on the frame (see img_place)."""
    return img_place(w, h, FW, FH, mode)

def spans(start, length, n):
    return img_spans(start, length, n)

def scale(w, h, rows, pick, mode="fill"):
    """A picture from a reader -> a frame: FW x FH pixels of 3 bytes in the canvas's order (blue, green, red)."""
    return img_scale(w, h, rows, pick, FW, FH, mode)

def frame_of(data, mode="fill"):
    """The bytes of a PNG, BMP or JPEG file -> a frame. The kind is told from the first bytes, not from the file's name.
    JPEG goes through load_frame: GDI+ on Windows (any JPEG), the standard library elsewhere (baseline JPEG)."""
    if img_kind(data) == "jpeg":
        frame = load_frame(data, FW, FH, mode)
        if frame is None:
            raise ValueError("unreadable JPEG")
        return frame
    return img_frame(data, FW, FH, mode, MAX_SIDE, MAX_PIXELS)

def natural(name):
    """Sort key for file names: letters without case, and numbers by their value (2.png before 10.png)."""
    stem, ext = os.path.splitext(name.lower())
    return [int(t) if t.isdigit() else t for t in re.split("([0-9]+)", stem)], ext

def folder_label(path):
    """A folder as the typeface can show it: capitals, forward slashes, a ? for every other character."""
    s = path.replace(chr(92), "/").upper()
    return "".join(c if c in GLYPHS else "-" if c == "~" else "?" for c in s)

# ---------------------------------------------------------------- the page
class App:
    def __init__(self, folder=None, clock=time.monotonic, persist=True, interval=None, fit=None, frames=None):
        """folder, interval, fit: fixed values instead of the saved settings (for the checks).
        frames: ready-made frames to show instead of a folder (for the sample screens)."""
        self.clock, self.persist = clock, persist
        self.fixed = (folder, interval, fit)
        self.default = os.path.join(os.path.dirname(SAVE), "slideshow") if persist else ""
        self.lock = threading.Lock()
        self.folder, self.fit, self.interval, self.label = None, "fill", 10, ""
        self.names, self.sigs, self.cache, self.bad = [], {}, {}, {}   # playlist; file -> (time, size); frames; failures
        self.pos, self.frame, self.paused, self.scanned = 0, None, False, False
        self.thread, self.stopping = None, threading.Event()
        now = clock()
        self.since, self.next_scan, self.overlay_until, self.hint_until = now, now, 0.0, now + HINT_S
        self.ready = frames is not None
        self._configure(first=True)
        if self.ready:                                         # nothing to read: every "file" has its frame already
            self.names = ["%03d" % i for i in range(len(frames))]
            self.cache = {n: (None, f) for n, f in zip(self.names, frames)}
            self.scanned = True
    def _configure(self, first=False):
        """Take the settings (again): they are read from the file whenever the folder is looked at, so a change made
        there works without a restart. A new folder or way of fitting starts the show afresh."""
        d = {"folder": "", "interval": 10, "fit": "fill"}
        s = load_settings(d) if self.persist else d
        folder, interval, fit = self.fixed
        folder = folder if folder is not None else s["folder"].strip() or self.default
        fit = fit if fit is not None else s["fit"].strip().lower()
        self.interval = max(INTERVAL_MIN, min(INTERVAL_MAX, interval if interval is not None else s["interval"]))
        fit = fit if fit in FITS else "fill"
        if (folder, fit) != (self.folder, self.fit):
            with self.lock:
                self.folder, self.fit, self.label = folder, fit, folder_label(folder)
                self.names, self.sigs, self.cache, self.bad, self.pos = [], {}, {}, {}, 0
        if first and self.persist:
            if folder == self.default:
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError:
                    pass
            save_settings(s)                                   # so that there is a file with the three settings to edit
    def start(self):
        if self.thread is None and not self.ready:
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
            if not busy:
                self.stopping.wait(0.25)
    def scan(self):
        """Look at the folder: the playlist is its PNG and BMP files in the order of their names, without those that
        cannot be read. A file is tried again when its time stamp or size changes."""
        found = {}
        try:
            for e in os.scandir(self.folder) if self.folder else ():
                if e.name.lower().endswith(EXTS) and e.is_file():
                    st = e.stat()
                    found[e.name] = (st.st_mtime, st.st_size)
        except OSError:
            found = {}
        bad = {n: g for n, g in self.bad.items() if found.get(n) == g}
        for n, g in found.items():
            if n not in bad and self.sigs.get(n) != g:         # new or changed: is it a picture at all?
                try:
                    probe(os.path.join(self.folder, n), g[1])
                except Exception:
                    bad[n] = g
        with self.lock:
            cur = self.names[self.pos] if self.names else None
            self.bad, self.sigs = bad, found
            self.cache = {n: v for n, v in self.cache.items() if found.get(n) == v[0]}
            self.names = sorted((n for n in found if n not in bad), key=natural)
            self.pos = self.names.index(cur) if cur in self.names else min(self.pos, max(0, len(self.names) - 1))
            self.scanned = True
    def work(self):
        """One piece of work for the background: look at the folder when it is time, then read one picture that will
        be wanted soon (the one on show, the next, the one before). False when there was nothing to read."""
        if self.ready:
            return False
        now = self.clock()
        if now >= self.next_scan:
            self.next_scan = now + SCAN_S
            if self.persist:
                self._configure()
            self.scan()
        with self.lock:
            n, folder, fit = len(self.names), self.folder, self.fit
            want = [self.names[(self.pos + k) % n] for k in (0, 1, -1)] if n else []
            name = next((x for x in want if x not in self.cache), None)
            sig = self.sigs.get(name)
            for old in [x for x in self.cache if x not in want][:max(0, len(self.cache) - KEEP)]:
                del self.cache[old]
        if name is None:
            return False
        try:
            with open(os.path.join(folder, name), "rb") as f:
                frame = frame_of(f.read(MAX_BYTES + 1), fit)
        except Exception:                                      # whatever is wrong with it: this file is left out
            frame = None
        with self.lock:
            if (folder, fit) != (self.folder, self.fit) or self.sigs.get(name) != sig:
                return True                                    # the settings or the file changed meanwhile
            if frame is not None:
                self.cache[name] = (sig, frame)
            else:
                self.bad[name] = sig
                if name in self.names:
                    i = self.names.index(name)
                    self.names.remove(name)
                    self.pos = (self.pos - (i < self.pos)) % max(1, len(self.names))
        return True
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            n = len(self.names)
            if key == "F9" and n:
                self.pos = (self.pos - 1) % n
            elif key == "F10" and n:
                self.pos = (self.pos + 1) % n
            elif key == "F11":
                self.paused = not self.paused
        self.since, self.overlay_until, self.hint_until = now, now + OVERLAY_S, 0.0    # each picture gets its full time
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            n = len(self.names)
            if n > 1 and not self.paused and now - self.since >= self.interval:
                nxt = (self.pos + 1) % n
                if self.names[nxt] in self.cache:              # still being read: stay rather than show a gap
                    self.pos, self.since = nxt, now
            hit = self.cache.get(self.names[self.pos]) if n else None
            if hit:
                self.frame = hit[1]
            elif not n:
                self.frame = None
            state = "show" if self.frame is not None else "empty" if self.scanned and not n else "wait"
            return dict(state=state, frame=self.frame, pos=self.pos + 1 if n else 0, count=n, paused=self.paused,
                        overlay=now < self.overlay_until, hint=now < self.hint_until, label=self.label,
                        skipped=len(self.bad))

ACCENT = SYS_PINK
VEIL = 0.62                            # how dark the capsules over a picture are

def cut_px(s, width, size, rows):
    """A folder cut into at most `rows` lines of `width` pixels, broken after a slash where possible; if it is too
    long its start is dropped, folder by folder."""
    bits = s.split("/")
    parts = [b + "/" for b in bits[:-1]] + bits[-1:]
    while True:
        lines, cur = [], ""
        for part in parts:
            if cur and smooth_width(cur + part, size) > width:
                lines.append(cur); cur = ""
            for ch in part:                                    # a name longer than a line is cut where the line ends
                if cur and smooth_width(cur + ch, size) > width:
                    lines.append(cur); cur = ""
                cur += ch
        lines.append(cur)
        if len(lines) <= rows or len(parts) < 3:
            return lines[-rows:]
        parts = [".../"] + parts[2 if parts[0] == ".../" else 1:]

def icon(cv, x, y, c):
    """A small framed picture: two hills and a sun."""
    cv.rframe(x, y, 30, 23, 5, c, 1.6)
    cv.polyline([(x + 5.5, y + 17.5), (x + 11.5, y + 10.5), (x + 15.5, y + 14.5), (x + 19.5, y + 9.5), (x + 24.5, y + 17.5)],
                1.6, c)
    cv.dot(x + 9.0, y + 7.0, 2.0, c)

def render(s):
    cv = Canvas()
    keys = "%s NEXT %s %s" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS), "GO ON" if s["paused"] else "PAUSE")
    if s["frame"] is None:                                     # no picture: say where pictures go
        wait = s["state"] == "wait"
        header(cv, "SLIDESHOW", ACCENT, "READING" if wait else "")
        icon(cv, L, 16, ACCENT if wait else GRAY1)
        for i, text in enumerate(("ONE MOMENT", "PLEASE") if wait else ("PUT JPEG, PNG", "OR BMP FILES IN")):
            draw_smooth(cv, text, L + 37, 18 + i * 12, fit_size(text, R - L - 36, (8, 7)), LABEL, 0.15)
        cv.rrect(X0, 44, X1 - X0 + 1, 28, 5, GRAY6)
        lines = cut_px(s["label"], R - L - 7, 7, 2) if s["label"] else ["NO FOLDER IS SET"]
        y = 44 + (28 - len(lines) * 10 + 3) // 2
        for i, ln in enumerate(lines):
            draw_smooth(cv, ln, L + 4, y + i * 10, 7, SYS_CYAN if s["label"] else LABEL2, 0.15)
        if s["hint"] or s["overlay"]:
            footer(cv, keys)
        elif s["skipped"]:
            footer(cv, "%d UNREADABLE FILE%s" % (min(s["skipped"], 999), "S" if s["skipped"] > 1 else ""), SYS_ORANGE)
        else:
            footer(cv, "JPEG  PNG  BMP", GRAY2)
        return cv
    f, n = s["frame"], FW * 3
    for y in range(FH):
        i = (y * W + FX) * 3
        cv.px[i:i + n] = f[y * n:(y + 1) * n]
    if s["overlay"] and s["count"]:                            # after a key: which picture of how many
        text = "%d/%d" % (s["pos"], s["count"])
        w = int(smooth_width(text, 7, 0.16)) + 11
        cv.rrect(X0 + 3, 3, w, 11, 5.5, BLACK, VEIL)
        draw_smooth(cv, text, X0 + 8, 5, 7, LABEL, 0.16)
    if s["paused"]:                                            # two bars in the corner for as long as it is paused
        cv.rrect(X1 - 17, 3, 15, 11, 5.5, BLACK, VEIL)
        cv.rrect(X1 - 13, 5, 2, 7, 1, LABEL); cv.rrect(X1 - 8, 5, 2, 7, 1, LABEL)
    if s["hint"]:
        w = int(smooth_width(keys, 7, 0.15)) + 12
        cv.rrect(CX - w // 2, 73, w, 11, 5.5, BLACK, VEIL)
        csmooth(cv, keys, 75, 7, LABEL, 0.15, CX - w // 2 + w / 2.0)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def blend(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

def evening(u, v):
    """The colour at (u, v), each 0..1, of a sunset behind two ridges, mirrored in a lake."""
    shore = 0.64
    far = 0.47 + 0.06 * math.sin(u * 7 + 1) + 0.025 * math.sin(u * 19)
    near = 0.57 + 0.04 * math.sin(u * 5 + 4) + 0.02 * math.sin(u * 23 + 2)
    d = math.hypot((u - 0.63) * 1.38, v - 0.43)                # how far from the sun
    if v >= shore:                                             # water: the sky's colours fading, and a path of light
        c = blend((214, 96, 72), (16, 14, 52), (v - shore) / (1 - shore) * 1.3)
        if abs(u - 0.63) < 0.03 + 0.12 * (v - shore) and int(v * 86) % 2:
            c = blend(c, (255, 206, 130), 0.55)
        return c
    if v >= near:
        return (26, 16, 46)
    if v >= far:
        return (78, 40, 92)
    if d < 0.105:
        return (255, 236, 170)
    return blend(blend((38, 26, 96), (255, 122, 66), (v / shore) ** 1.4), (255, 190, 110), 0.9 - d * 3.2)

def summer(u, v):
    """The colour at (u, v) of a summer day: sun, two clouds and green hills."""
    far = 0.60 + 0.07 * math.sin(u * 4 + 0.5)
    near = 0.76 + 0.06 * math.sin(u * 6 + 2.5)
    if v >= near:
        return blend((60, 196, 84), (22, 120, 60), (v - near) * 3.2)
    if v >= far:
        return blend((36, 150, 96), (30, 128, 84), (v - far) * 4)
    c = blend((30, 118, 232), (160, 214, 255), v / 0.62)
    if math.hypot((u - 0.36) * 1.38, v - 0.36) < 0.09:
        return (255, 222, 60)
    for cx, cy, rx, ry in ((0.62, 0.22, 0.17, 0.06), (0.74, 0.27, 0.13, 0.05), (0.16, 0.44, 0.12, 0.04)):
        c = blend(c, (255, 255, 255), (1 - ((u - cx) / rx) ** 2 - ((v - cy) / ry) ** 2) * 2.5)
    return c

def painted(colour, w=FW * 2, h=FH * 2, mode="fill"):
    """A frame of a picture made in code: colour(u, v) is asked for every pixel, as if it were a file of w x h."""
    rows = (b"".join(bytes(colour(x / (w - 1.0), y / (h - 1.0))) for x in range(w)) for y in range(h))
    return scale(w, h, rows, lambda row, x: tuple(row[3 * x:3 * x + 3]), mode)

def png_bytes(w, h, lines, ctype=2, depth=8, filters=(0,), extra=(), lace=0, pieces=1):
    """A PNG file made in memory. lines: the pixel bytes of each line in the file's format; filters are used in turn;
    extra: (kind, data) chunks before the picture data, which is cut into `pieces` chunks."""
    bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
    raw, prev = b"", bytes(len(lines[0]))
    for y, row in enumerate(lines):
        kind = filters[y % len(filters)]
        out = bytearray()
        for i, v in enumerate(row):
            a, b, c = (row[i - bpp] if i >= bpp else 0), prev[i], (prev[i - bpp] if i >= bpp else 0)
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
            guess = (0, a, b, (a + b) >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[kind]
            out.append((v - guess) & 255)
        raw += bytes((kind,)) + bytes(out)
        prev = row
    def chunk(kind, d):
        return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
    z = zlib.compress(raw)
    cut = [len(z) * i // pieces for i in range(pieces + 1)]
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, lace))
            + b"".join(chunk(k, d) for k, d in extra) + b"".join(chunk(b"IDAT", z[a:b]) for a, b in zip(cut, cut[1:]))
            + chunk(b"IEND", b""))

def bmp_bytes(w, h, pixels, bits=24, top_down=False, comp=0):
    """A BMP file made in memory. pixels: lines from the top, each a list of (red, green, blue)."""
    step = bits // 8
    body = b""
    for row in (pixels if top_down else pixels[::-1]):
        line = b"".join(bytes((b, g, r, 255)[:step]) for r, g, b in row)
        body += line + bytes(-len(line) % 4)
    masks = struct.pack("<III", 0xFF0000, 0xFF00, 0xFF) if comp == 3 else b""
    off = 54 + len(masks)
    return (b"BM" + struct.pack("<IHHI", off + len(body), 0, 0, off)
            + struct.pack("<IiiHHIIiiII", 40, w, -h if top_down else h, 1, bits, comp, len(body), 2835, 2835, 0, 0)
            + masks + body)

# A real baseline JPEG of 32 x 32 (4:2:0, a restart marker after every block row, EXIF orientation 6 = turn right):
# red | green over blue | white before it is turned upright.
JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
               "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
               "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
               "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
               "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
               "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

def solid_png(colour, w=4, h=3):
    return png_bytes(w, h, [bytes(colour) * w] * h)

def pixel(frame, x, y):
    """(red, green, blue) of the frame at column x, line y."""
    i = (y * FW + x) * 3
    return frame[i + 2], frame[i + 1], frame[i]

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    frames = [painted(evening), painted(summer)]
    a = App(clock=c, persist=False, frames=frames * 6)
    a.hint_until = 0.0
    one = a.snapshot()                                         # a picture on its own, as it is most of the time
    b = App(clock=c, persist=False, frames=frames * 6)
    b.on_key("F10"); b.on_key("F11")
    two = b.snapshot()                                         # just after a key: 2/12, and paused
    three = dict(App(clock=c, persist=False).snapshot(), hint=False,
                 label=folder_label("C:/Users/You/AppData/Roaming/Azoth/carousel/slideshow"))
    return [("1_picture.png", one), ("2_paused.png", two), ("3_no_pictures.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def fails(make):
        try:
            make()
        except Exception as e:
            return True
        return False
    def read(data):
        """Every pixel of a picture file, through the reader the page uses."""
        w, h, rows, pick = png_open(data) if data[:8] == PNG_MAGIC else bmp_open(data)
        return [[pick(row, x) for x in range(w)] for row in rows]
    # PNG: filters and pixel formats
    noise = [bytes((x * 37 + y * 91 + (x * y) % 7 * 29) & 255 for x in range(15)) for y in range(6)]
    for bpp in (1, 3, 4):
        lines = [r[:15 // bpp * bpp] for r in noise]
        data = png_bytes(15 // bpp, 6, lines, {1: 0, 3: 2, 4: 6}[bpp], filters=(0, 1, 2, 3, 4, 4))
        check("every filter is undone, %d bytes per pixel" % bpp, list(png_open(data)[2]), lines)
    check("adding bytes wraps at 256", add_bytes(bytes((250, 3, 128, 255)), bytes((10, 4, 128, 255))), bytes((4, 7, 0, 254)))
    rgb = [[(x * 60, y * 80, 255 - x * 60) for x in range(5)] for y in range(4)]
    flat = [b"".join(bytes(p) for p in row) for row in rgb]
    check("PNG, red green blue", read(png_bytes(5, 4, flat, filters=(4, 3, 1, 2), pieces=3)), rgb)
    deep = [bytes(v for b in r for v in (b, 7)) for r in flat]
    check("PNG, 16 bits: the high bytes", read(png_bytes(5, 4, deep, depth=16)), rgb)
    rgba = [bytes((200, 100, 50, 255, 200, 100, 50, 0, 200, 100, 50, 51))]
    check("PNG with alpha: over black", read(png_bytes(3, 1, rgba, 6)), [[(200, 100, 50), (0, 0, 0), (40, 20, 10)]])
    check("PNG, grey", read(png_bytes(3, 1, [bytes((0, 128, 255))], 0)), [[(0, 0, 0), (128, 128, 128), (255, 255, 255)]])
    check("PNG, grey with alpha", read(png_bytes(2, 1, [bytes((200, 255, 200, 0))], 4)), [[(200, 200, 200), (0, 0, 0)]])
    check("PNG, grey of 1 bit", read(png_bytes(10, 1, [bytes((0b10110000, 0b01000000))], 0, 1)),
          [[(255,) * 3 if b == "1" else (0,) * 3 for b in "1011000001"]])
    pal = [(b"PLTE", bytes((255, 0, 0, 0, 255, 0, 0, 0, 255))), (b"tRNS", bytes((255, 0)))]
    check("PNG with a palette", read(png_bytes(4, 1, [bytes((0, 1, 2, 9))], 3, extra=pal)),
          [[(255, 0, 0), (0, 0, 0), (0, 0, 255), (0, 0, 0)]])
    check("PNG with a palette of 2 bits", read(png_bytes(4, 1, [bytes((0b00011011,))], 3, 2, extra=pal[:1])),
          [[(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)]])
    good = png_bytes(5, 4, flat)
    huge = PNG_MAGIC + struct.pack(">I4sIIBBBBB", 13, b"IHDR", 5000, 5000, 8, 2, 0, 0, 0) + bytes(40)
    junk = good[:33] + struct.pack(">I4s", 9, b"IDAT") + b"not zlib!" + bytes(4)
    check("PNG that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
        png_bytes(5, 4, flat, lace=1), huge, good[:60], junk, b"PNG" + good[3:],
        png_bytes(5, 4, flat, depth=4), png_bytes(0, 4, flat))], [True] * 7)
    check("a picture that ends early", fails(lambda: frame_of(png_bytes(5, 4, flat[:2]))), True)
    # BMP
    check("BMP, 24 bits, lines padded and bottom-up", read(bmp_bytes(5, 4, rgb)), rgb)
    check("BMP, 32 bits, top-down", read(bmp_bytes(5, 4, rgb, 32, True)), rgb)
    check("BMP, 32 bits with the usual masks", read(bmp_bytes(5, 4, rgb, 32, comp=3)), rgb)
    bmp = bmp_bytes(5, 4, rgb)
    check("BMP that cannot be shown", [fails(lambda d=d: frame_of(d)) for d in (
        bmp[:-9], bmp[:28] + struct.pack("<H", 8) + bmp[30:], bmp[:30] + struct.pack("<I", 1) + bmp[34:], b"BM" + bytes(20),
        bmp_bytes(5000, 1, [[(1, 2, 3)] * 5000]), b"GIF89a" + bytes(80))], [True] * 6)
    # scaling
    check("fill: a wide picture loses its sides, a tall one its top and bottom",
          (placement(400, 86, "fill"), placement(119, 200, "fill"), placement(238, 172, "fill")),
          (((140, 0, 119, 86), (0, 0, FW, FH)), ((0, 57, 119, 86), (0, 0, FW, FH)), ((0, 0, 238, 172), (0, 0, FW, FH))))
    check("fit: all of it, with bars", (placement(400, 100, "fit"), placement(100, 400, "fit"), placement(1, 4000, "fit")),
          (((0, 0, 400, 100), (0, 28, 119, 30)), ((0, 0, 100, 400), (48, 0, 22, 86)), ((0, 0, 1, 4000), (59, 0, 1, 86))))
    check("boxes: every pixel once when shrinking by a whole number", spans(10, 12, 4),
          [(10, 11, 12), (13, 14, 15), (16, 17, 18), (19, 20, 21)])
    check("a wide box is sampled, a small picture is repeated", (spans(0, 40, 2), spans(0, 2, 5)),
          ([(2, 7, 12, 17), (22, 27, 32, 37)], [(0,), (0,), (0, 1), (1,), (1,)]))
    four = ((0, 0, 0), (100, 40, 8), (200, 80, 16), (100, 40, 8))
    f = frame_of(bmp_bytes(238, 172, [[four[(x % 2) + 2 * (y % 2)] for x in range(238)] for y in range(172)]))
    check("2 x 2 pixels are averaged into one", (len(f), set(f[0::3]), set(f[1::3]), set(f[2::3])),
          (FW * FH * 3, {8}, {40}, {100}))
    half = [[(255, 0, 0)] * 100 + [(0, 0, 255)] * 100 for _ in range(50)]
    f = frame_of(bmp_bytes(200, 50, half), "fit")
    check("fit: black bars above and below", [pixel(f, x, y) for x, y in ((10, 27), (10, 28), (110, 57), (110, 58), (50, 40))],
          [(0, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 0), (255, 0, 0)])
    f = frame_of(bmp_bytes(200, 50, half), "fill")
    check("fill: the middle of it, no bars", [pixel(f, x, y) for x, y in ((0, 0), (58, 85), (62, 0), (118, 85))],
          [(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)])
    f = frame_of(png_bytes(2, 2, [bytes((255, 0, 0, 0, 255, 0)), bytes((0, 0, 255, 255, 255, 255))]), "fit")
    spots = ((15, 0), (16, 0), (101, 0), (16, 85), (101, 85), (102, 85))
    check("a tiny picture is enlarged", [pixel(f, x, y) for x, y in spots],
          [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)])
    big = png_bytes(595, 430, [bytes((9, 90, 200)) * 595] * 430, filters=(1, 2))
    f = frame_of(big)
    check("a large picture, sampled", set(pixel(f, x, y) for x in range(0, FW, 7) for y in range(0, FH, 5)), {(9, 90, 200)})
    jpg = base64.b64decode(JPEG_SAMPLE)
    f = frame_of(jpg, "fit")
    near = lambda a, b: all(abs(u - v) <= 14 for u, v in zip(a, b))
    check("JPEG, turned upright: blue red / white green", [near(pixel(f, x, y), c) for x, y, c in (
        (30, 20, (30, 60, 220)), (88, 20, (230, 30, 30)), (30, 66, (250, 250, 250)), (88, 66, (30, 200, 40)))], [True] * 4)
    check("JPEG, fit: a square with bars", (pixel(f, 10, 40), pixel(f, 110, 40)), ((0, 0, 0), (0, 0, 0)))
    check("JPEG that cannot be read here", [fails(lambda d=d: img_frame(d, FW, FH)) for d in (       # GDI+ may read more
        jpg[:300], jpg[:2] + bytes(len(jpg) - 2), jpg.replace(bytes((255, 192)), bytes((255, 194))))], [True] * 3)
    check("file names in natural order", sorted(["b.png", "10.png", "A.bmp", "2.png", "a2.png", "a10.png"], key=natural),
          ["2.png", "10.png", "A.bmp", "a2.png", "a10.png", "b.png"])
    check("the folder as the typeface can show it", folder_label("C:" + chr(92) + "Users" + chr(92) + "me~1/My pics"),
          "C:/USERS/ME-1/MY PICS")
    check("a long folder is cut to two lines that fit",
          [len(x) == 2 and x[0].startswith("...") and all(smooth_width(ln, 7) <= R - L - 7 for ln in x)
           for x in (cut_px("C:/USERS/SOMEBODY/APPDATA/ROAMING/AZOTH/DATA/CAROUSEL/SLIDESHOW", R - L - 7, 7, 2),)], [True])
    # the page without a folder
    c = FakeClock()
    a = App(clock=c, persist=False)
    s = a.snapshot()
    check("no folder without persist: the empty state, the disk is not touched",
          (a.folder, s["state"], s["frame"], s["pos"], s["count"], s["hint"]), ("", "empty", None, 0, 0, True))
    for key in ("F9", "F10", "F11"):
        a.on_key(key); render(a.snapshot())
    check("pausing an empty show does no harm", (a.snapshot()["paused"], a.snapshot()["state"]), (True, "empty"))
    check("the interval is kept within bounds, an unknown fit is fill",
          [(x.interval, x.fit) for x in (App(persist=False, interval=0, fit="stretch"),
                                         App(persist=False, interval=99999, fit="fit"))],
          [(INTERVAL_MIN, "fill"), (INTERVAL_MAX, "fit")])
    # the page with a folder
    colours = {"2.png": (200, 0, 0), "10.png": (0, 200, 0), "a.bmp": (0, 0, 200), "b.png": (200, 200, 0),
               "Z.PNG": (0, 200, 200)}
    def shown(snap):
        """The name of the picture on show, told from its colour."""
        return {v: k for k, v in colours.items()}.get(pixel(snap["frame"], 60, 40)) if snap["frame"] else None
    with tempfile.TemporaryDirectory() as tmp:
        stamp = [1700000000]
        def write(name, data):
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(data)
            stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
            os.utime(os.path.join(tmp, name), (stamp[0], stamp[0]))
        def settle(app):
            while app.work():
                pass
            return app.snapshot()
        a = App(tmp, c, persist=False, interval=10)
        s = settle(a)
        check("an empty folder", (s["state"], s["count"], s["label"] != ""), ("empty", 0, True))
        render(s)
        for name, col in colours.items():
            write(name, bmp_bytes(4, 3, [[col] * 4] * 3) if name.endswith("bmp") else solid_png(col))
        write("broken.png", b"this is not a picture at all")
        write("cut.bmp", bmp_bytes(40, 30, [[(1, 2, 3)] * 40] * 30)[:500])
        write("photo.jpg", bytes((255, 216, 255, 224)) + bytes(100))        # starts like a JPEG, is none
        write("notes.txt", b"hello")
        write("b2.png", png_bytes(5, 4, flat[:2]))            # a PNG that starts well and ends early
        os.mkdir(os.path.join(tmp, "folder.png"))
        check("the folder is looked at every few seconds, not more often", settle(a)["count"], 0)
        c.t += SCAN_S
        s = settle(a)
        check("the pictures in the order of their names; what is no picture is left out",
              (a.names, s["count"], s["pos"], s["state"], shown(s)),
              (["2.png", "10.png", "a.bmp", "b.png", "b2.png", "Z.PNG"], 6, 1, "show", "2.png"))
        check("files that failed the first look", sorted(a.bad), ["broken.png", "cut.bmp", "photo.jpg"])
        check("only the pictures around the one on show are read", sorted(a.cache), ["10.png", "2.png", "Z.PNG"])
        seen = []
        for _ in range(3):
            a.on_key("F10"); seen.append(shown(settle(a)))
        check("F10: the next picture", seen, ["10.png", "a.bmp", "b.png"])
        check("the damaged file was found on the way and dropped", (a.names, sorted(a.bad), a.snapshot()["skipped"]),
              (["2.png", "10.png", "a.bmp", "b.png", "Z.PNG"], ["b2.png", "broken.png", "cut.bmp", "photo.jpg"], 4))
        a.on_key("F10"); a.on_key("F10")
        s = settle(a)
        check("F10 wraps round", (shown(s), s["pos"], s["count"], s["overlay"]), ("2.png", 1, 5, True))
        a.on_key("F9")
        check("F9: the one before, round the start", (shown(settle(a)), a.snapshot()["pos"]), ("Z.PNG", 5))
        c.t += OVERLAY_S + 0.1
        check("the number goes away after two seconds", a.snapshot()["overlay"], False)
        c.t += 7.8
        check("not before its ten seconds", shown(settle(a)), "Z.PNG")
        c.t += 0.2
        check("then the next one by itself", (shown(settle(a)), a.snapshot()["pos"]), ("2.png", 1))
        c.t += 10.5
        check("and the one after", shown(settle(a)), "10.png")
        a.on_key("F11"); c.t += 500
        s = settle(a)
        check("F11 pauses", (shown(s), s["paused"], s["overlay"]), ("10.png", True, False))
        a.on_key("F10")
        check("the keys still work while it is paused", shown(settle(a)), "a.bmp")
        a.on_key("F11"); c.t += 9.9
        check("F11 again: on it goes, with the full time", (shown(settle(a)), a.snapshot()["paused"]), ("a.bmp", False))
        c.t += 0.2
        check("to the next", shown(settle(a)), "b.png")
        check("few frames are kept", len(a.cache) <= KEEP, True)
        # the folder changes (paused, so that the picture on show only moves for that reason)
        a.on_key("F11")
        colours["a5.png"] = (90, 90, 90)
        write("a5.png", solid_png(colours["a5.png"]))
        os.remove(os.path.join(tmp, "2.png"))
        c.t += SCAN_S
        s = settle(a)
        check("a new file and a removed one: the picture on show stays", (a.names, shown(s), s["pos"], s["count"]),
              (["10.png", "a.bmp", "a5.png", "b.png", "Z.PNG"], "b.png", 4, 5))
        colours["b.png"] = (10, 20, 30)
        write("b.png", solid_png(colours["b.png"], 7, 5))
        c.t += SCAN_S
        check("a changed file is read again", pixel(settle(a)["frame"], 5, 5), (10, 20, 30))
        write("b2.png", solid_png((1, 1, 1)))
        colours["b2.png"] = (1, 1, 1)
        c.t += SCAN_S; settle(a); a.on_key("F10")
        check("a repaired file joins in", (shown(settle(a)), a.snapshot()["count"], a.snapshot()["skipped"]), ("b2.png", 6, 3))
        os.remove(os.path.join(tmp, "b2.png"))
        c.t += SCAN_S
        s = settle(a)
        check("the picture on show is removed: the one that follows", (shown(s), s["pos"], s["count"]), ("Z.PNG", 5, 5))
        wide = App(tmp, c, persist=False, fit="fit")
        write("0.bmp", bmp_bytes(200, 50, half))
        f = settle(wide)["frame"]
        check("the fit setting reaches the reader", (pixel(f, 10, 5), pixel(f, 10, 40)), ((0, 0, 0), (255, 0, 0)))
        live = App(tmp, persist=False)                         # the real thing: a thread reads, snapshot() only looks
        live.start()
        end = time.time() + 20
        while live.snapshot()["state"] != "show" and time.time() < end:
            time.sleep(0.02)
        live.stop()
        check("the background thread reads the pictures", (live.snapshot()["state"], live.snapshot()["count"]), ("show", 6))
        for name in os.listdir(tmp):
            if os.path.isfile(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
        c.t += SCAN_S
        s = settle(a)
        check("all pictures gone", (s["state"], s["frame"], s["count"], s["pos"]), ("empty", None, 0, 0))
        render(s)
    c.t += SCAN_S
    check("the folder itself gone", settle(a)["state"], "empty")
    # sample pictures and drawing
    shots = previews()
    check("three sample screens: two pictures and the empty state", [(sn["state"], sn["pos"], sn["count"], sn["paused"])
                                                                     for _, sn in shots],
          [("show", 1, 12, False), ("show", 2, 12, True), ("empty", 0, 0, False)])
    white = bytes((255,)) * (FW * FH * 3)
    extra = [dict(shots[1][1], frame=white, hint=True), dict(shots[2][1], state="wait", label=""),
             dict(shots[2][1], skipped=3), dict(shots[2][1], hint=True, paused=True, label="X" * 90)]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("slideshow sim:", "ok" if ok else "FAILED")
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
