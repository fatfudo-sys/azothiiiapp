"""ROG AZOTH II What to Eat.

For the daily "what shall we eat?": a conveyor-belt counter carrying your own list of dishes. INS sets the belt running
and the plate that stops under the frame is the answer; if it will not do, take it off for today and run it again.
Keys (only these INS chords are swallowed, normal typing is untouched):
  INS spin    INS+> not this one (leave it out for today and spin again)    INS+Esc quit
Data: none. The list of dishes is set on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "eatwhat"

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
KEYS = {0x7C: "F13", 0x7D: "F14"}
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULT_DISHES = ["滷肉飯", "牛肉麵", "便當", "火鍋", "義大利麵", "咖哩飯", "壽司", "水餃", "沙拉", "漢堡"]
DEFAULTS = {"dishes": DEFAULT_DISHES}
MAX_DISHES, MAX_LEN = 24, 8
SPIN_S, TRAVEL = 4.5, 18                                       # length of a run and the fewest plates that go past
PARTY_S = 6.0                                                  # how long a result flashes

def dishes_from(lines):
    out = []
    for x in lines if isinstance(lines, list) else []:
        x = " ".join(x.split())[:MAX_LEN] if isinstance(x, str) else ""
        if x and x not in out:
            out.append(x)
    return out[:MAX_DISHES] or list(DEFAULT_DISHES)

class App:
    def __init__(self, clock=time.monotonic, today=datetime.date.today, rng=None, persist=True):
        self.clock, self.today, self.persist = clock, today, persist
        self.rng = rng or random.Random()
        saved = load_settings({"last": "", "day": "", "off": []}) if persist else {"last": "", "day": "", "off": []}
        self.last, self.day = saved["last"][:MAX_LEN], saved["day"]
        self.off = [x for x in saved["off"] if isinstance(x, str)]
        self.opt_at, self.dishes = None, list(DEFAULT_DISHES)
        self.pos, self.spin, self.done_at = 0.0, None, None     # spin = (start time, from, to)
        self._options()
        if self.last in self.dishes:
            self.pos = float(self.dishes.index(self.last))
        else:
            self.last = ""
    def start(self):
        pass
    def stop(self):
        pass
    def _options(self):
        if self.persist and (self.opt_at is None or self.clock() - self.opt_at >= 3.0):
            self.opt_at = self.clock()
            dishes = dishes_from(load_options(DEFAULTS)["dishes"])
            if dishes != self.dishes and self.spin is None:
                self._use_list(dishes)
    def _use_list(self, dishes):
        self.dishes, self.done_at = dishes, None
        if self.last not in dishes:                            # a removed dish is no longer the answer on the board
            self.last = ""
        self.pos = float(dishes.index(self.last)) if self.last else 0.0
    def _new_day(self):
        day = self.today().isoformat()
        if day != self.day:
            self.day, self.off = day, []
    def _save(self):
        if self.persist:
            save_settings({"last": self.last, "day": self.day, "off": self.off})
    def current(self):
        return self.dishes[int(math.floor(self.pos + 0.5)) % len(self.dishes)]
    def roll(self):
        self._new_day()
        choices = [d for d in self.dishes if d not in self.off]
        if not choices:                                        # everything was turned down: start over
            self.off, choices = [], list(self.dishes)
        if len(choices) > 1 and self.last in choices:
            choices.remove(self.last)                          # never the same twice running
        pick = self.rng.choice(choices)
        start = float(int(math.floor(self.pos + 0.5)))
        goal = start + TRAVEL + (self.dishes.index(pick) - start - TRAVEL) % len(self.dishes)
        self.spin, self.done_at, self.last = (self.clock(), start, goal), None, pick
        self._save()
    def on_key(self, key):
        self._options()
        if self.spin is not None:
            return
        if key == "F13":
            self.roll()
        elif key == "F14" and self.done_at is not None and len(self.dishes) > 1:
            self._new_day()
            if self.last not in self.off:
                self.off.append(self.last)
            self.roll()
    def snapshot(self):
        self._options()
        self._new_day()                                        # yesterday's crossed-out plates come back by themselves
        t = self.clock()
        if self.spin is not None:
            began, a, b = self.spin
            u = (t - began) / SPIN_S
            if u >= 1:
                self.pos, self.spin, self.done_at = float(b % len(self.dishes)), None, t
            else:
                self.pos = a + (b - a) * (1 - (1 - max(0.0, u)) ** 3)
        state = "spin" if self.spin is not None else "done" if self.done_at is not None else "idle"
        party = state == "done" and t - self.done_at < PARTY_S
        off = [i for i, d in enumerate(self.dishes) if d in self.off]
        return {"state": state, "name": self.current() if state == "spin" or self.last else "",
                "number": int(math.floor(self.pos + 0.5)) % len(self.dishes), "dishes": list(self.dishes), "off": off,
                "pos": round(self.pos, 2), "blink": int(t - self.done_at) % 2 if party else 0, "party": party,
                "turn": int((t - self.done_at) // 3) % 2 if state == "done" else 0}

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
CURTAIN, CURTAIN_LO, WOODEN, GRAIN, PLAQUE = (30, 56, 118), (18, 36, 82), (130, 82, 42), (104, 62, 30), (246, 224, 176)
CREAM, INKY, TOMATO, BELT, SLAT = (252, 244, 224), (52, 26, 20), (200, 46, 36), (58, 60, 68), (92, 96, 106)
RIMS = ((224, 62, 48), (244, 180, 36), (40, 158, 96), (44, 118, 214), (170, 84, 176))
GAP = 41                                                       # pixels from one plate to the next

def latin(name, number):
    """What the kit typeface can show of a dish name, else its number in the list."""
    plain = "".join(c for c in name.upper() if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 &'-").strip()
    return plain or "DISH %d" % (number + 1)

def draw_plate(cv, x, name, number, off, chosen):
    rim = (96, 90, 90) if off else RIMS[number % len(RIMS)]
    cv.dot(x + 1.5, 39.5, 18.0, (0, 0, 0), 0.4)
    cv.dot(x, 38, 18.0, rim)
    cv.dot(x, 38, 14.0, (150, 144, 140) if off else CREAM)
    for i in range(8):                                         # little marks round the rim
        a = math.radians(i * 45 + 22)
        cv.dot(x + 16.0 * math.cos(a), 38 + 16.0 * math.sin(a), 1.1, CREAM, 0.8)
    if off:
        cv.polyline([(x - 7, 31), (x + 7, 45)], 3.0, (90, 84, 84))
        cv.polyline([(x + 7, 31), (x - 7, 45)], 3.0, (90, 84, 84))
    elif zh(cv, name[:1], int(math.floor(x + 0.5)), 38, (20,), TOMATO if chosen else INKY) is None:
        csmooth(cv, latin(name, number)[:1], 31, 15, TOMATO if chosen else INKY, 0.19, x)

def render(s):
    cv = Canvas()
    n, done, spin = len(s["dishes"]), s["state"] == "done", s["state"] == "spin"
    cv.rect(X0, 0, X1 - X0 + 1, H, WOODEN)
    for y in (64, 73, 82):
        cv.rect(X0, y, X1 - X0 + 1, 1, GRAIN)
    cv.rect(X0, 17, X1 - X0 + 1, 43, BELT)                     # the belt, its slats running with the plates
    for k in range(-1, 9):
        x = int(math.floor((k - s["pos"] * GAP / 16.0 % 1.0) * 16)) + X0
        if X0 <= x <= X1 - 1:
            cv.rect(x, 17, 2, 43, SLAT)
    first = int(math.floor(s["pos"])) - 2
    for k in range(first, first + 6):
        x = 80 + (k - s["pos"]) * GAP
        if -5 < x < 165:
            i = k % n
            draw_plate(cv, x, s["dishes"][i], i, i in s["off"], done and abs(k - s["pos"]) < 0.5)
    cv.rect(0, 17, X0, 43, BLACK)                              # plates slide out of sight at both ends
    cv.rect(X1 + 1, 17, W - X1 - 1, 43, BLACK)
    frame = (255, 214, 40) if done and s["blink"] == 0 else CREAM if not done else TOMATO
    cv.rframe(59, 17, 42, 43, 7, frame, 2.5)                   # the plate in the frame is the one
    cv.rect(X0, 0, X1 - X0 + 1, 17, CURTAIN)                   # a shop curtain with the words
    for x in (X0 + 9, X1 - 9):                                 # slits in the curtain, clear of the words
        cv.rect(x, 9, 1, 8, CURTAIN_LO)
    cv.rect(X0, 0, X1 - X0 + 1, 2, CURTAIN_LO)
    if done and s["turn"] and n > 1:
        word, plain, col = "INS＋→ 不要這個", "INS+> NOT THIS", CREAM
    elif done:
        word, plain, col = "就吃這個！", "LET'S EAT", (255, 220, 70)
    elif spin:
        word, plain, col = "轉轉轉…", "SPINNING", CREAM
    else:
        word, plain, col = "按 INS 開轉", "PRESS INS", CREAM
    if zh(cv, word, CX, 9, (12,), col) is None:
        csmooth(cv, plain, 5, 8, col, 0.18)
    cv.rrect(23, 61, 115, 24, 5, PLAQUE)                       # the wooden order board
    cv.dot(29, 73, 1.8, GRAIN)
    cv.dot(131, 73, 1.8, GRAIN)
    name = s["name"] or "今天吃什麼？"
    if zh(cv, name, CX, 73, (18, 15, 12), INKY, max_w=96) is None:
        plain = latin(s["name"], s["number"]) if s["name"] else "WHAT TO EAT?"
        size = fit_size(plain, 96, (13, 11, 9, 7), 0.18)
        csmooth(cv, plain, 73 - size // 2, size, INKY, 0.18)
    return cv

# ---------------------------------------------------------------- samples
def story(seed=3):
    """One lunch decision, half a second a frame: waiting, a spin, a result, "not this one", another result."""
    now = [0.0]
    app = App(clock=lambda: now[0], today=lambda: datetime.date(2026, 3, 14), rng=random.Random(seed), persist=False)
    frames = []
    def shoot(count):
        for _ in range(count):
            frames.append(app.snapshot())
            now[0] += 0.5
    shoot(2)
    app.on_key("F13")
    shoot(10)
    shoot(8)                                                   # long enough for the "not this one" hint
    app.on_key("F14")
    shoot(10)
    shoot(2)
    return frames

def previews():
    f = story()
    result = next(x for x in reversed(f) if x["state"] == "done" and x["blink"] == 0)
    return [("1_counter.png", f[0]), ("2_spin.png", f[5]), ("3_result.png", result)]

def demo():
    return story()

# ---------------------------------------------------------------- checks
def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("list cleaned", dishes_from([" a ", "a", "", 5, "b" * 20]), ["a", "b" * MAX_LEN])
    check("empty list", dishes_from([]), DEFAULT_DISHES)
    check("not a list", dishes_from("abc"), DEFAULT_DISHES)
    check("capped", len(dishes_from([str(i) for i in range(40)])), MAX_DISHES)
    now, day = [0.0], [datetime.date(2026, 3, 14)]
    def make(dishes, seed=1):
        a = App(clock=lambda: now[0], today=lambda: day[0], rng=random.Random(seed), persist=False)
        a.dishes = dishes
        return a
    for n in (1, 2, 3, 5, 10, 24):
        a = make(["d%d" % i for i in range(n)], n)
        seen, before = set(), ""
        for _ in range(12 * n + 20):
            a.on_key("F13")
            now[0] += 1.0
            check("spinning", a.snapshot()["state"], "spin")
            a.on_key("F13")                                    # ignored while it turns
            now[0] += SPIN_S
            s = a.snapshot()
            check("stops on the pick (%d)" % n, (s["state"], s["name"]), ("done", a.last))
            if n > 1:
                check("not twice running", a.last != before, True)
            before = a.last
            seen.add(a.last)
        check("all dishes come up", len(seen), n)
    a = make(["x", "y", "z"])
    a.last = "gone"
    a._use_list(["x", "y"])
    check("removed dish leaves the board", (a.last, a.snapshot()["name"]), ("", ""))
    a = make(["x", "y", "z"])
    a.on_key("F14")
    check("nothing to turn down yet", a.spin, None)
    a.on_key("F13")
    now[0] += SPIN_S
    a.snapshot()
    turned = []
    for _ in range(2):
        turned.append(a.last)
        a.on_key("F14")
        now[0] += SPIN_S
        s = a.snapshot()
        check("left out for today", a.last not in turned, True)
    check("plates crossed out", len(s["off"]), 2)
    a.on_key("F14")                                            # the last one too: the list starts over
    now[0] += SPIN_S
    check("starts over", (a.snapshot()["off"], a.last in ("x", "y", "z")), ([], True))
    a.on_key("F14")
    now[0] += SPIN_S
    a.snapshot()
    day[0] += datetime.timedelta(days=1)
    a.off = ["x"]
    check("new day, plates back without a key", a.snapshot()["off"], [])
    a.on_key("F13")
    check("new day, full list", a.off, [])
    now[0] += SPIN_S
    check("party", a.snapshot()["party"], True)
    now[0] += PARTY_S
    check("party over", (a.snapshot()["party"], a.snapshot()["blink"]), (False, 0))
    saved, ZH.text = ZH.text, GlyphText({})                    # no Chinese font: Latin fallbacks
    ZH.cache.clear()
    for s in [p[1] for p in previews()] + [a.snapshot()]:
        px = render(s).px
        check("inside the safe area", any(px[(y * W + x) * 3 + k] for y in range(H) for x in (X0 - 1, X1 + 1)
                                          for k in range(3)), False)
    ZH.text = saved
    ZH.cache.clear()
    t0 = time.perf_counter()
    for i in range(10):
        render(dict(previews()[0][1], pos=i * 0.3))
    check("frame under 100 ms", (time.perf_counter() - t0) / 10 < 0.1, True)
    check("demo repeats", story(), story())
    check("previews show three states", [p[1]["state"] for p in previews()], ["idle", "spin", "done"])
    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    print("eatwhat sim:", "ok" if ok else "FAILED")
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
