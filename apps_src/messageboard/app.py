"""ROG AZOTH II message board.

Shows the text of a file named message.txt that you put in the app's data folder: a note to yourself, a list,
a notice for whoever walks past. Small text is 19 characters by 8 lines, large text 9 by 4; a longer text is
split into screens. The file is read again whenever it is saved. The screen has capital letters, digits and a
few signs only: lower case is shown as upper case and anything else as a space.
Keys (only these are swallowed, normal typing is untouched):
  F9 next screen   F10 small / large text   F11 turn the screens by itself: OFF / every 5 s / every 10 s   F12 quit
The first 4000 characters are used. UTF-8 (with or without a byte order mark) is expected; UTF-16 with a mark and
the Windows code page are understood too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "messageboard"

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

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9"}
NAME = "message.txt"
SIZES = ((19, 8, 1, 9), (9, 4, 2, 18))         # small and large: columns, lines, text scale, line pitch
AUTO = (0, 5, 10)                              # seconds per screen; 0 = turn with F9 only
MAX_CHARS = 4000
MAX_BYTES = 4 * MAX_CHARS + 4                  # a UTF-8 character takes up to four bytes
ALIAS = {"\u2018": "'", "\u2019": "'", "`": "'", "\u00b4": "'", '"': "'", "\u201c": "'", "\u201d": "'", "\u300c": "'",
         "\u300d": "'", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2010": "-", "~": "-", "\u3002": ".", "\u3001": ",",
         "\u00d7": "*", "\u00f8": "O", "\u00d8": "O", "\u0111": "D", "\u0142": "L", "\u00e6": "AE", "\u00c6": "AE"}
HELP = {"nofile": "PUT MESSAGE.TXT IN THE APP'S DATA FOLDER. ITS TEXT IS SHOWN HERE.",
        "nochars": "MESSAGE.TXT HAS NO TEXT THIS SCREEN CAN SHOW. USE A-Z, 0-9 AND SIMPLE SIGNS."}

def decode(raw, ansi="mbcs"):
    """The bytes of the file -> text. UTF-8 with or without a byte order mark; UTF-16 if it starts with that mark;
    otherwise the Windows code page (`mbcs`, so that a Big5 file does not turn into random letters), and Latin-1
    where that is missing or does not fit."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw[:len(raw) // 2 * 2].decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        if len(raw) >= MAX_BYTES and e.start >= len(raw) - 3:      # the read limit cut the last character in two
            return raw[:e.start].decode("utf-8-sig", "replace")
    try:
        return raw.decode(ansi)
    except (LookupError, UnicodeDecodeError):
        return raw.decode("latin-1")

def plain(text):
    """Text -> what the screen's font can draw: upper case, accents dropped, full-width forms made narrow, and a
    space for every character that is left over. Line breaks stay."""
    out = []
    for ch in text[:MAX_CHARS].replace("\r\n", "\n").replace("\r", "\n"):
        if ch == "\n":
            out.append(ch)
            continue
        for c in unicodedata.normalize("NFKD", ALIAS.get(ch, ch)).upper():
            if not unicodedata.combining(c):
                c = ALIAS.get(c, c)
                out.append(c if c in FONT else " ")
    return "".join(out)

def layout(text, cols, rows):
    """Drawable text -> screens, each a list of at most `rows` lines of at most `cols` characters. Every line of the
    file is wrapped on its own. An empty line stays as a paragraph break (several count as one), except at the
    top or the bottom of a screen."""
    lines = []
    for raw in text.split("\n"):
        part = wrap_text(raw, cols)
        if part:
            lines += part
        elif lines and lines[-1]:
            lines.append("")
    pages, cur = [], []
    for ln in lines:
        if ln or cur:
            cur.append(ln)
        if len(cur) == rows:
            pages.append(cur); cur = []
    pages.append(cur)
    for p in pages:
        while p and not p[-1]:
            p.pop()
    return [p for p in pages if p]

def folder_text(path):
    """The folder of the file as far as the font can show it: its last 38 characters, two lines of small text."""
    s = os.path.dirname(os.path.abspath(path)).replace("\\", "/").upper()
    s = "".join(c if c in FONT or c == " " else "?" for c in s)
    return "..." + s[-35:] if len(s) > 38 else s

class App:
    def __init__(self, path=None, mono=time.monotonic, persist=True, saved=None, text=None):
        """path: the file to show (default: message.txt in the data folder; without `persist` no file at all).
        text: a fixed text instead of a file, for the sample screens."""
        self.mono, self.persist = mono, persist
        if text is not None:
            path = None
        elif path is None and persist:
            path = os.path.join(os.path.dirname(SAVE), NAME)
        self.path = path
        self.where = folder_text(path) if path else ""
        d = {"big": False, "auto": 0}
        d = saved if saved is not None else load_settings(d) if persist else d
        d = d if isinstance(d, dict) else {}
        self.big = d.get("big") is True
        self.auto = d["auto"] if type(d.get("auto")) is int and 0 <= d["auto"] < len(AUTO) else 0
        self.sig = None                        # time stamp and size of the file when it was last read
        self.text, self.empty = "", "nofile"
        self.pages, self.page = [], 0
        now = mono()
        self.next_check, self.turn_at = now, now + AUTO[self.auto]
        self.hint_until, self.hint_key = now + 8, ""
        if text is not None:
            self._set(text)
    def start(self): pass
    def stop(self): pass
    def _set(self, text):
        """A new text: lay it out and start at its first screen."""
        self.text = plain(text)
        self.empty = "" if self.text.strip() else "nochars" if text.strip() else "nofile"
        self.pages, self.page = layout(self.text, *SIZES[self.big][:2]), 0
        self.turn_at = self.mono() + AUTO[self.auto]
    def _check(self):
        """Read the file again when its time stamp or size has changed; forget the text when the file is gone."""
        try:
            st = os.stat(self.path)
            sig = (st.st_mtime, st.st_size)
        except OSError:
            sig = None
        if sig == self.sig:
            return
        raw = b""
        if sig:
            try:
                with open(self.path, "rb") as f:
                    raw = f.read(MAX_BYTES)
            except OSError:
                return                         # locked while it is being saved: keep the old text and try again
        self.sig = sig
        self._set(decode(raw))
    def on_key(self, key):
        now, n = self.mono(), len(self.pages)
        if key == "F9":
            if n:
                self.page = (self.page + 1) % n
        elif key == "F10":
            self.big = not self.big
            self.pages = layout(self.text, *SIZES[self.big][:2])
            self.page = self.page * len(self.pages) // n if n else 0       # about the same place in the text
        elif key == "F11":
            self.auto = (self.auto + 1) % len(AUTO)
        self.turn_at = now + AUTO[self.auto]                               # a key gives the screen its full time again
        self.hint_until, self.hint_key = now + 5, key
        if self.persist and key != "F9":
            save_settings({"big": self.big, "auto": self.auto})
    def snapshot(self):
        now = self.mono()
        if self.path and now >= self.next_check:                           # look at the file once a second at most
            self.next_check = now + 1.0
            self._check()
        n, secs = len(self.pages), AUTO[self.auto]
        if secs and n > 1 and now >= self.turn_at:
            self.page, self.turn_at = (self.page + 1) % n, now + secs
        left = self.hint_until - now                   # two hint lines in turn; after F11 its line comes at once
        return dict(big=self.big, lines=self.pages[self.page] if n else [], page=self.page + 1 if n else 0, pages=n,
                    auto=secs, empty=self.empty, where=self.where if self.empty == "nofile" else "",
                    hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

ACCENT = SYS_YELLOW
TYPE = ((10, 9, 8, 7), (18, 16, 14, 12, 11, 10, 9, 8, 7))     # sizes to try for small and for large text, largest first

def block(lines, size):
    """(height, line pitch) of the lines at a size; an empty line, a paragraph break, takes half a line."""
    pitch = size + max(2, int(size * 0.3 + 0.5))
    return sum(pitch if ln else pitch // 2 for ln in lines) - (pitch - size), pitch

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

def wrap_px(s, width, size):
    """Words wrapped into lines of at most `width` pixels."""
    lines, cur = [], ""
    for word in s.split():
        if cur and smooth_width(cur + " " + word, size) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def render(s):
    cv = Canvas()
    rows = SIZES[s["big"]][1]
    more = s["pages"] > 1
    auto = "AUTO %dS" % s["auto"] if s["auto"] else "AUTO OFF"
    pos = "%d/%d" % (s["page"], s["pages"]) if more else ""
    room = R - L + 1 - (smooth_width(pos, 7) + 6 if more else 0)   # pixels left of the screen number
    nxt, grow, turn = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    if s["hint"] == 1: left = ("%s NEXT  %s SIZE" % (nxt, grow), "%s  %s SIZE" % (nxt, grow), grow + " SIZE")
    elif s["hint"]: left = (turn + " " + auto, auto)
    else: left = (auto if s["auto"] and more else "",)
    left = next((t for t in left if smooth_width(t, 7) <= room), "")
    foot = bool(left or more)
    if s["lines"]:
        lines = s["lines"][:rows]
        high = (73 if foot else 84) - 2                        # without a bottom line the text may use its room too
        for size in TYPE[s["big"]]:                            # as large as the widest line and the line count allow
            h, pitch = block(lines, size)
            if h <= high and max(smooth_width(ln, size) for ln in lines) <= R - L + 1:
                break
        y = 2 if more else 2 + (high - h) // 2                 # a short note sits in the middle
        for ln in lines:
            if smooth_width(ln, size) <= R - L + 1:
                draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
            else:                                              # a line of very wide letters: the narrow pixel font
                draw_text(cv, ln[:19], L, y, 1, LABEL)
            y += pitch if ln else pitch // 2
    else:
        header(cv, "MESSAGE BOARD", ACCENT)
        y, size = 14, 7 if s["where"] else 8                   # larger when no folder has to be shown below
        for ln in wrap_px(HELP.get(s["empty"], HELP["nofile"]), R - L + 1, size)[:6]:
            draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
            y += size + 3
        if s["where"]:                                         # the folder, on a card of its own
            cv.rrect(X0, y, X1 - X0 + 1, 73 - y, 5, GRAY6)
            for i, ln in enumerate(cut_px(s["where"], R - L - 5, 7, 2)):
                draw_smooth(cv, ln, L + 3, y + (73 - y - 17) // 2 + i * 10, 7, SYS_TEAL, 0.15)
    if foot:                                                   # the last line: keys or page turning, and where we are
        draw_smooth(cv, left, L, 77, 7, GRAY1, 0.15)
        rsmooth(cv, pos, R, 77, 7, LABEL2, 0.15)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

SAMPLE = ("Team notes - 2 Dec\n\nStand-up is at 10:30 today. Deploy freeze from Friday noon.\n\n"
          "Lunch order: reply by 11:00!\n\nGuest wifi code: AZOTH-2026. The printer on floor 3 works again.\n\n"
          "Next week: demo day on Thursday, bring your laptop.")

def previews():
    c = FakeClock()
    a = App(mono=c, persist=False, text=SAMPLE)
    a.hint_until = 0
    one = a.snapshot()
    b = App(mono=c, persist=False, saved={"big": True, "auto": 1}, text="In a call\n\nBack at 15:30\n\nPlease knock first")
    b.hint_until = 0
    two = b.snapshot()
    three = App(mono=c, persist=False).snapshot()              # no file: what to do, and the key hint
    return [("1_small_text.png", one), ("2_large_text.png", two), ("3_no_file.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # text the font can draw
    check("upper case; what cannot be drawn becomes a space", plain("Hello, w\u00f6rld {x} [y] ~ 100% @home\tok"),
          "HELLO, WORLD  X   Y  - 100%  HOME OK")
    fancy = "caf\u00e9 \u201cna\u00efve\u201d \u2013 it\u2019s \uff21\uff22\uff23\uff01 25\u2103 \u00df"
    check("accents, quotes, dashes, full-width forms", plain(fancy), "CAFE 'NAIVE' - IT'S ABC! 25\u00b0C SS")
    check("Chinese has no glyphs here", plain("\u4f60\u597d ok \u3002"), "   OK .")
    check("line ends", plain("a\r\nb\rc\n\nd"), "A\nB\nC\n\nD")
    check("at most 4000 characters", len(plain("x" * 5000)), MAX_CHARS)
    check("every drawn character is in the font", [c for c in plain("".join(map(chr, range(1, 1500)))) if c not in FONT
                                                   and c not in " \n"], [])
    # bytes -> text
    check("UTF-8", decode("gr\u00fc\u00df dich".encode("utf-8")), "gr\u00fc\u00df dich")
    check("UTF-8 with a byte order mark", decode(b"\xef\xbb\xbfhi \xe4\xbd\xa0"), "hi \u4f60")
    check("not UTF-8: Latin-1", decode(b"caf\xe9 \xa35", ansi="no-such-codec"), "caf\u00e9 \u00a35")
    check("not UTF-8: the Windows code page when it fits", plain(decode("ok \u4f60\u597d 123".encode("cp950"), ansi="cp950")),
          "OK    123")
    check("UTF-16 with a mark", (decode("hi \u00e9".encode("utf-16")), decode(b"\xfe\xff\x00h\x00i\x00")), ("hi \u00e9", "hi"))
    cut = ("x" * (MAX_BYTES - 2) + "\u4f60").encode("utf-8")[:MAX_BYTES]
    check("a character cut in two by the read limit", decode(cut), "x" * (MAX_BYTES - 2))
    # wrapping and screens
    text = plain("one two three four five six seven\n\n\n\neight\nnine ten\n" + "abcdefghijklmnopqrstuvwxyz\n\n")
    check("small: wrapped at 19, blank lines kept once",
          layout(text, 19, 8),
          [["ONE TWO THREE FOUR", "FIVE SIX SEVEN", "", "EIGHT", "NINE TEN", "ABCDEFGHIJKLMNOPQRS", "TUVWXYZ"]])
    check("large: 9 by 4, no blank line at the top or bottom of a screen", layout(text, 9, 4),
          [["ONE TWO", "THREE", "FOUR FIVE", "SIX SEVEN"], ["EIGHT", "NINE TEN", "ABCDEFGHI", "JKLMNOPQR"], ["STUVWXYZ"]])
    check("nothing to show", [layout(plain(x), 19, 8) for x in ("", "\n\n \n", "\u4f60\u597d")], [[], [], []])
    long = layout(plain("word " * 800), 19, 8)
    check("a long text: full screens", (len(long), {len(p) for p in long}, max(len(ln) for p in long for ln in p)),
          (25, {8}, 19))
    check("4000 characters in large text", len(layout(plain("ab cd " * 700), 9, 4)), 112)
    # the app without a file
    c = FakeClock()
    a = App(mono=c, persist=False)
    s = a.snapshot()
    check("no path without persist: instructions, the disk is not touched",
          (a.path, s["lines"], s["pages"], s["page"], s["empty"], s["where"], s["hint"]), (None, [], 0, 0, "nofile", "", 1))
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11")
    render(a.snapshot())
    b = App(mono=c, persist=False, text="\u4f60\u597d")
    check("text without a single drawable character", (b.snapshot()["empty"], b.snapshot()["lines"]), ("nochars", []))
    render(b.snapshot())
    # the app with a file
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, NAME)
        stamp = [1700000000]
        def write(data):
            with open(path, "wb") as f:
                f.write(data)
            stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
            os.utime(path, (stamp[0], stamp[0]))
        a = App(path, c, persist=False)
        s = a.snapshot()
        check("no file yet", (s["empty"], s["lines"], s["where"] != ""), ("nofile", [], True))
        render(s)
        write(b"")
        c.t += 1; s = a.snapshot()
        check("an empty file", (s["empty"], s["pages"]), ("nofile", 0))
        write(("line %d\n" * 20 % tuple(range(1, 21))).encode())
        s = a.snapshot()
        check("the file is looked at once a second at most", s["pages"], 0)
        c.t += 1; s = a.snapshot()
        check("the file appears", (s["empty"], s["lines"][0], len(s["lines"]), s["page"], s["pages"]), ("", "LINE 1", 8, 1, 3))
        a.on_key("F9"); a.on_key("F9")
        s = a.snapshot()
        check("F9: next screen", (s["lines"], s["page"]), (["LINE 17", "LINE 18", "LINE 19", "LINE 20"], 3))
        a.on_key("F9")
        check("F9 wraps", a.snapshot()["page"], 1)
        a.on_key("F9"); a.on_key("F10")
        s = a.snapshot()
        check("F10: large text, about the same place", (s["big"], s["lines"], s["page"], s["pages"]),
              (True, ["LINE 5", "LINE 6", "LINE 7", "LINE 8"], 2, 5))
        render(s)
        a.on_key("F10")
        check("F10 again: small text", (a.snapshot()["big"], a.snapshot()["page"], a.snapshot()["pages"]), (False, 1, 3))
        # turning by itself
        c.t += 60
        check("AUTO OFF: the screen stays", a.snapshot()["page"], 1)
        a.on_key("F11")
        s = a.snapshot()
        check("F11: every 5 s, and the hint says so at once", (s["auto"], s["page"], s["hint"]), (5, 1, 2))
        c.t += 4.9; check("not before 5 s", a.snapshot()["page"], 1)
        c.t += 0.2; check("after 5 s", a.snapshot()["page"], 2)
        c.t += 5; check("and again", a.snapshot()["page"], 3)
        c.t += 5; check("round to the first screen", a.snapshot()["page"], 1)
        c.t += 3; a.on_key("F9"); c.t += 4
        check("after F9 the screen gets its full time", a.snapshot()["page"], 2)
        c.t += 1.1; check("then it goes on", a.snapshot()["page"], 3)
        a.on_key("F11"); c.t += 9.9
        check("every 10 s", (a.snapshot()["auto"], a.snapshot()["page"]), (10, 3))
        c.t += 0.2; check("after 10 s", a.snapshot()["page"], 1)
        a.on_key("F11"); c.t += 100
        check("OFF again", (a.snapshot()["auto"], a.snapshot()["page"], a.snapshot()["hint"]), (0, 1, 0))
        # the file changes
        a.on_key("F9"); a.on_key("F11")
        write("\ufeffNew text: caf\u00e9 \u4f60\u597d\n\n2nd paragraph".encode("utf-8"))
        c.t += 1.5; s = a.snapshot()
        check("a changed file is read again, from its first screen", (s["lines"], s["page"], s["pages"]),
              (["NEW TEXT: CAFE", "", "2ND PARAGRAPH"], 1, 1))
        c.t += 30
        check("a single screen does not turn", a.snapshot()["page"], 1)
        render(a.snapshot())
        write("\u4f60\u597d\n".encode("utf-8"))
        c.t += 1; s = a.snapshot()
        check("a file without drawable text", (s["empty"], s["lines"], s["where"]), ("nochars", [], ""))
        write(b"x" * 9000)
        c.t += 1; s = a.snapshot()
        check("only the first 4000 characters", (len(a.text), s["pages"]), (MAX_CHARS, 27))
        os.remove(path)
        c.t += 1; s = a.snapshot()
        check("the file is gone", (s["empty"], s["lines"], s["pages"]), ("nofile", [], 0))
        b = App(path, c, persist=False, saved={"big": True, "auto": 2})
        check("saved settings", (b.big, b.auto, b.snapshot()["auto"]), (True, 2, 10))
    check("malformed settings", [(x.big, x.auto) for x in (App(mono=c, persist=False, saved=v) for v in (
        None, [], "x", {}, {"big": 1, "auto": 3}, {"big": "yes", "auto": -1}, {"auto": True}, {"auto": 1.0}))],
          [(False, 0)] * 8)
    check("the folder as the font can show it", (folder_text(os.path.join(os.sep, "a b", "c_d", NAME)).endswith("/A B/C_D"),
                                                 len(folder_text(os.path.join(os.sep, "x" * 60, NAME)))), (True, 38))
    for hint in (0, 1, 2):
        for auto in (0, 5):
            render(dict(a.snapshot(), hint=hint, auto=auto, pages=134, page=100, lines=["W" * 19] * 8))
            render(dict(a.snapshot(), hint=hint, auto=auto, pages=2, page=1, lines=["W" * 9] * 4, big=True))
    for _, sn in previews():
        render(sn)
    print("messageboard sim:", "ok" if ok else "FAILED")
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
