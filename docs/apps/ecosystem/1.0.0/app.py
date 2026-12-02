"""ROG AZOTH II Tiny Ecosystem.

A little world that lives by itself: grass spreads and grows back, rabbits eat it, wander and have young when well
fed, foxes hunt the rabbits, and everyone starves when food runs short. Days turn to nights, seasons change (grass
grows fast in spring and hardly at all in winter) and rain makes it grow faster. Populations rise and fall over
minutes and hours. The world goes on while the app is closed: up to 90 minutes are caught up in fast steps when it
starts again. When a species dies out, newcomers wander in after a while, so the world never ends for good.
Keys (only these are swallowed, normal typing is untouched):
  INS info card / graph of the last day / off   INS+RIGHT speed 1x, 4x, 16x   INS+ENTER drop grass seeds where it
  is bare   INS+BACKSPACE twice: a new world
  spare keys: F9 info   F10 speed   F11 seeds   F8 new world (twice)   F12 quit
Keeps azoth_ecosystem_save.json: the whole world, saved every minute and on exit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "ecosystem"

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
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": "F8"}
GW, GH, CELL = 39, 24, 3                 # the world: 39 x 24 cells of 3 x 3 pixels
WX, WY = X0 + 1, 12                      # its top left pixel
TICK_S = 2.0                             # one step of the world every 2 seconds at 1x
SPEEDS = (1, 4, 16)
DAY_TICKS = 300                          # a day and night: 10 minutes at 1x
SEASON_DAYS = 5
SEASONS = ("SPRING", "SUMMER", "AUTUMN", "WINTER")
SEASON_GROW = (1.6, 1.0, 0.6, 0.2)
SEASON_RAIN = (0.35, 0.2, 0.3, 0.25)
CATCHUP = 2700                           # steps made up at most after the app was closed (90 minutes)
SAVE_S, NOTE_S, HINT_S, AGAIN_S = 60, 3, 6, 5
HIST_EVERY, HIST_KEEP = DAY_TICKS // 60, 60      # the graph: 60 samples over the last day
GROW_TRIES = 36                          # cells looked at per step for growing grass
R_MAX, F_MAX = 48, 6                     # population caps
R_FULL, R_BREED, R_LIFE, R_BITE = 60, 36, 2400, 9
F_FULL, F_BREED, F_LIFE, F_MEAL, F_HUNT = 240, 170, 6000, 80, 200
R_ALONE, F_ALONE = 150, 450              # steps without rabbits / foxes before newcomers arrive
NEAR = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
WATER, TREE = -1, -2

# ---------------------------------------------------------------- the world as plain data
def terrain(seed):
    """(cell kinds, tree positions) of a world: a pond and four trees placed by the seed. -1 water, -2 trunk, 0 land."""
    rng = random.Random(seed * 7 + 3)
    kind = [0] * (GW * GH)
    px, py = rng.randint(8, GW - 9), rng.randint(6, GH - 7)
    rx, ry = rng.uniform(4.0, 6.5), rng.uniform(2.6, 3.8)
    for y in range(GH):
        for x in range(GW):
            if ((x - px) / rx) ** 2 + ((y - py) / ry) ** 2 <= 1.0:
                kind[y * GW + x] = WATER
    trees = []
    while len(trees) < 4:
        x, y = rng.randint(2, GW - 3), rng.randint(3, GH - 2)
        if all(kind[(y + dy) * GW + x + dx] == 0 for dx in (-2, 0, 2) for dy in (-2, 0, 1)) \
                and all(abs(x - a) + abs(y - b) > 7 for a, b in trees):
            trees.append((x, y))
            kind[y * GW + x] = TREE
    return kind, trees

def new_world(seed, now=0.0):
    kind, _ = terrain(seed)
    rng = random.Random(seed)
    grass = [k if k < 0 else rng.choice((0, 1, 1, 2, 2, 3, 3, 3)) for k in kind]
    land = [i for i, k in enumerate(kind) if k == 0]
    spots = rng.sample(land, 8)
    rabbits = [[i % GW, i // GW, 30, rng.randint(0, 600), 0, 1] for i in spots[:6]]
    foxes = [[i % GW, i // GW, 160, rng.randint(0, 900), 200, -1] for i in spots[6:]]
    return {"v": 1, "seed": seed, "tick": DAY_TICKS // 4, "grass": grass, "rabbits": rabbits, "foxes": foxes,
            "weather": "clear", "wleft": 60, "norab": 0, "nofox": 0, "hist": [], "born": 0, "eaten": 0, "starved": 0,
            "saved_at": now}

def clean(w):
    """Saved data -> a world, or None when it is not a sane one (then a new world is made)."""
    try:
        seed, tick = w["seed"], w["tick"]
        if type(seed) is not int or type(tick) is not int or tick < 0 or not 0 < seed < 10 ** 9:
            return None
        kind, _ = terrain(seed)
        g = w["grass"]
        if not (isinstance(g, list) and len(g) == GW * GH and all(type(v) is int for v in g)):
            return None
        grass = [k if k < 0 else max(0, min(3, v)) for k, v in zip(kind, g)]
        def animals(lst, cap):
            out = []
            for a in lst if isinstance(lst, list) else []:
                if isinstance(a, list) and len(a) == 6 and all(type(v) is int for v in a) and 0 <= a[0] < GW \
                        and 0 <= a[1] < GH and kind[a[1] * GW + a[0]] == 0 and a[2] > 0:
                    out.append(list(a))
            return out[:cap]
        hist = [list(h) for h in w.get("hist", []) if isinstance(h, list) and len(h) == 3
                and all(type(v) is int for v in h)][-HIST_KEEP:]
        num = lambda k: w.get(k) if type(w.get(k)) is int and w.get(k) >= 0 else 0
        return {"v": 1, "seed": seed, "tick": tick, "grass": grass, "rabbits": animals(w.get("rabbits"), R_MAX),
                "foxes": animals(w.get("foxes"), F_MAX),
                "weather": w.get("weather") if w.get("weather") in ("clear", "cloudy", "rain") else "clear",
                "wleft": num("wleft"), "norab": num("norab"), "nofox": num("nofox"), "hist": hist,
                "born": num("born"), "eaten": num("eaten"), "starved": num("starved"),
                "saved_at": float(w.get("saved_at")) if type(w.get("saved_at")) in (int, float) else 0.0}
    except (KeyError, TypeError, AttributeError, ValueError):
        return None

def season_of(tick):
    return (tick // DAY_TICKS // SEASON_DAYS) % 4

def night_of(tick):
    """0 by day, up to 1 deep in the night (dusk and dawn in between): the last third of a day is night."""
    p = (tick % DAY_TICKS) / float(DAY_TICKS)
    if p < 0.62:
        return 0.0
    if p < 0.70:
        return (p - 0.62) / 0.08
    if p < 0.94:
        return 1.0
    return 1.0 - (p - 0.94) / 0.06

def grass_share(w):
    land = [v for v in w["grass"] if v >= 0]
    return int(round(100.0 * sum(land) / (3 * len(land)))) if land else 0

class World:
    """The rules. One step() is one tick; everything random comes from rng, so a seed gives the same history."""
    def __init__(self, w, rng):
        self.w, self.rng = w, rng
        self.kind, self.trees = terrain(w["seed"])
        self.notes = []
    def free(self, x, y):
        return 0 <= x < GW and 0 <= y < GH and self.kind[y * GW + x] == 0
    def step(self):
        w, rng = self.w, self.rng
        w["tick"] += 1
        season, night = season_of(w["tick"]), night_of(w["tick"])
        self._weather(season)
        self._grow(season, night)
        self._rabbits(night)
        self._foxes(night)
        self._newcomers()
        if w["tick"] % HIST_EVERY == 0:
            w["hist"] = (w["hist"] + [[grass_share(w), len(w["rabbits"]), len(w["foxes"])]])[-HIST_KEEP:]
    def _weather(self, season):
        w = self.w
        w["wleft"] -= 1
        if w["wleft"] <= 0:
            r = self.rng.random()
            w["weather"] = "rain" if r < SEASON_RAIN[season] else "cloudy" if r < SEASON_RAIN[season] + 0.2 else "clear"
            w["wleft"] = self.rng.randint(40, 160)
    def _grow(self, season, night):
        w, rng, g = self.w, self.rng, self.w["grass"]
        p = 0.3 * SEASON_GROW[season] * (2.2 if w["weather"] == "rain" else 0.9 if w["weather"] == "cloudy" else 1.0)
        p *= 1.0 - 0.5 * night
        for _ in range(GROW_TRIES):
            i = rng.randrange(GW * GH)
            v = g[i]
            if v < 0:
                continue
            if v > 0:
                if v < 3 and rng.random() < p:
                    g[i] = v + 1
            else:
                x, y = i % GW, i // GW
                near = sum(1 for dx, dy in NEAR[1::2] if 0 <= x + dx < GW and 0 <= y + dy < GH and g[i + dy * GW + dx] >= 2)
                if (near and rng.random() < p * 0.6 * near) or rng.random() < 0.002:
                    g[i] = 1
    def _away(self, x, y, fx, fy):
        """The free neighbouring cell furthest from (fx, fy)."""
        best = max(((max(abs(x + dx - fx), abs(y + dy - fy)), self.rng.random(), dx, dy) for dx, dy in NEAR
                    if self.free(x + dx, y + dy)), default=None)
        return (x + best[2], y + best[3]) if best else (x, y)
    def _rabbits(self, night):
        w, rng, g = self.w, self.rng, self.w["grass"]
        foxes = w["foxes"]
        born = []
        alive = []
        for r in w["rabbits"]:
            x, y, e, age, cool, d = r
            age += 1
            e -= 1
            cool = max(0, cool - 1)
            if e <= 0 or age > R_LIFE + (x * 37 + y * 11) % 400:
                w["starved"] += e <= 0
                continue
            fox = min(((max(abs(fx - x), abs(fy - y)), fx, fy) for fx, fy, *_ in foxes), default=None)
            i = y * GW + x
            if fox and fox[0] <= 3:                            # run
                nx, ny = self._away(x, y, fox[1], fox[2])
            elif (g[i] > 1 or g[i] == 1 and e < 15) and e < R_FULL:     # eat, leaving the roots unless starving
                g[i] -= 1
                e = min(R_FULL, e + R_BITE)
                nx, ny = x, y
            elif rng.random() < (0.35 if night > 0.5 else 0.8):
                opts = [(min(2, g[(y + dy) * GW + x + dx]) if e < R_FULL else 0, rng.random(), dx, dy) for dx, dy in NEAR
                        if self.free(x + dx, y + dy)]
                if opts:
                    _, _, dx, dy = max(opts)
                    nx, ny = x + dx, y + dy
                else:
                    nx, ny = x, y
            else:
                nx, ny = x, y
            if nx != x:
                d = 1 if nx > x else -1
            if e >= R_BREED and cool == 0 and len(w["rabbits"]) + len(born) < R_MAX and rng.random() < 0.05:
                spots = [(nx + dx, ny + dy) for dx, dy in NEAR if self.free(nx + dx, ny + dy)]
                if spots:
                    bx, by = rng.choice(spots)
                    born.append([bx, by, 20, 0, 160, d])
                    e -= 16
                    cool = 160
                    w["born"] += 1
            alive.append([nx, ny, e, age, cool, d])
        w["rabbits"] = alive + born
    def _foxes(self, night):
        w, rng = self.w, self.rng
        born, alive = [], []
        rest = night == 0 and w["tick"] % 3 != 0                # foxes doze by day and burn less
        for f in w["foxes"]:
            x, y, e, age, cool, d = f
            age += 1
            e -= 0 if rest else 1
            cool = max(0, cool - 1)
            if e <= 0 or age > F_LIFE + (x * 13 + y * 29) % 900:
                w["starved"] += e <= 0
                continue
            prey = min(((max(abs(rx - x), abs(ry - y)), k) for k, (rx, ry, *_) in enumerate(w["rabbits"])), default=None)
            nx, ny = x, y
            if prey and prey[0] <= 7 and e < F_HUNT:               # only a hungry fox hunts
                rx, ry = w["rabbits"][prey[1]][:2]
                if prey[0] <= 1 and rng.random() < (0.65 if night > 0.5 else 0.45):
                    w["rabbits"].pop(prey[1])
                    w["eaten"] += 1
                    e = min(F_FULL, e + F_MEAL)
                    nx, ny = rx, ry
                else:
                    for _ in range(2 if rng.random() < 0.35 else 1):     # a dash now and then
                        sx, sy = (rx > nx) - (rx < nx), (ry > ny) - (ry < ny)
                        for dx, dy in ((sx, sy), (sx, 0), (0, sy)):
                            if (dx or dy) and self.free(nx + dx, ny + dy):
                                nx, ny = nx + dx, ny + dy
                                break
            elif rng.random() < 0.6:
                dx, dy = rng.choice(NEAR)
                if self.free(x + dx, y + dy):
                    nx, ny = x + dx, y + dy
            if nx != x:
                d = 1 if nx > x else -1
            if e >= F_BREED and cool == 0 and len(w["foxes"]) + len(born) < F_MAX and rng.random() < 0.03:
                spots = [(nx + dx, ny + dy) for dx, dy in NEAR if self.free(nx + dx, ny + dy)]
                if spots:
                    bx, by = rng.choice(spots)
                    born.append([bx, by, 90, 0, 700, d])
                    e -= 80
                    cool = 700
                    w["born"] += 1
            alive.append([nx, ny, e, age, cool, d])
        w["foxes"] = alive + born
    def _edge(self):
        """A free cell at the edge of the world, where newcomers walk in."""
        for _ in range(200):
            x, y = self.rng.choice(((0, self.rng.randrange(GH)), (GW - 1, self.rng.randrange(GH)),
                                    (self.rng.randrange(GW), 0), (self.rng.randrange(GW), GH - 1)))
            if self.free(x, y):
                return x, y
        return next((i % GW, i // GW) for i, k in enumerate(self.kind) if k == 0)
    def _newcomers(self):
        w = self.w
        w["norab"] = 0 if w["rabbits"] else w["norab"] + 1
        if w["norab"] >= R_ALONE:
            for _ in range(2):
                x, y = self._edge()
                w["rabbits"].append([x, y, 30, 0, 60, 1 if x < GW // 2 else -1])
            w["norab"] = 0
            self.notes.append("NEW RABBITS ARRIVED")
        w["nofox"] = 0 if w["foxes"] or len(w["rabbits"]) < 8 else w["nofox"] + 1
        if w["nofox"] >= F_ALONE:
            x, y = self._edge()
            w["foxes"].append([x, y, 160, 0, 300, 1 if x < GW // 2 else -1])
            w["nofox"] = 0
            self.notes.append("A FOX MOVED IN")
    def seed_bare(self):
        """Seeds on the barest 7 x 7 patch: bare land there turns to young grass. Returns the patch's centre."""
        g = self.w["grass"]
        best = None
        for cy in range(3, GH - 3, 2):
            for cx in range(3, GW - 3, 2):
                cells = [g[(cy + dy) * GW + cx + dx] for dy in range(-3, 4) for dx in range(-3, 4)]
                land = [v for v in cells if v >= 0]
                if len(land) >= 30:
                    score = (sum(land) / float(len(land)), self.rng.random())
                    if best is None or score < best[0]:
                        best = (score, cx, cy)
        _, cx, cy = best or (None, GW // 2, GH // 2)
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                i = (cy + dy) * GW + cx + dx
                if 0 <= i < len(g) and g[i] == 0 and self.rng.random() < 0.7:
                    g[i] = 1
        return cx, cy

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, clock=time.time, seed=None, persist=True, saved=None, mono=None):
        self.clock, self.persist = clock, persist
        self.mono = mono or clock
        now = clock()
        try:
            raw = saved if saved is not None else load_settings({"world": {}})["world"] if persist else {}
            w = clean(json.loads(json.dumps(raw))) if raw else None
        except Exception:
            w = None
        self.caught = 0
        if w is None:
            w = new_world(seed if seed else int(now * 1000) % 999999937 + 1, now)
        self.world = World(w, random.Random(w["seed"] * 1000003 + w["tick"]))
        if w["saved_at"] and now > w["saved_at"]:                # the time the app was closed, in fast steps
            self.caught = min(CATCHUP, int((now - w["saved_at"]) / TICK_S))
            for _ in range(self.caught):
                self.world.step()
            self.world.notes = []
        self.speed, self.overlay, self.carry, self.t_last = 1, 0, 0.0, now
        self.again_until, self.seeded, self.seed_until = -1e9, None, -1e9
        m = self.mono()
        self.note, self.note_until = "", -1e9
        if self.caught >= 30:
            self._tell("CAUGHT UP %s" % span(self.caught * TICK_S))
        self.hint_until, self.saved_at = m + 8, m
        self._snap, self._key = None, None
        self._save()
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            self.world.w["saved_at"] = self.clock()
            save_settings({"world": self.world.w})
    def _tell(self, text):
        self.note, self.note_until = text, self.mono() + NOTE_S
    def advance(self):
        """Make the steps that are due since the last call (more of them at a higher speed)."""
        now = self.clock()
        dt = now - self.t_last
        self.t_last = now
        if dt < 0 or dt > 3600:                                # the clock jumped: do not race through it
            dt = 0.0
        ticks = self.carry + dt * self.speed / TICK_S
        n = int(ticks)
        self.carry = ticks - n
        for _ in range(min(n, CATCHUP)):
            self.world.step()
        if self.world.notes:
            self._tell(self.world.notes[-1])
            self.world.notes = []
        m = self.mono()
        if m - self.saved_at >= SAVE_S:
            self.saved_at = m
            self._save()
        return n
    def on_key(self, key):
        self.advance()
        m = self.mono()
        self.hint_until = m + HINT_S
        if key == "F9":
            self.overlay = (self.overlay + 1) % 3
        elif key == "F10":
            self.speed = SPEEDS[(SPEEDS.index(self.speed) + 1) % len(SPEEDS)]
            self._tell("SPEED %dX" % self.speed)
        elif key == "F11":
            self.seeded = self.world.seed_bare()
            self.seed_until = m + 4
            self._tell("SEEDS DROPPED")
        elif key == "F8":
            if m < self.again_until:
                self.world = World(new_world(int(self.clock() * 1000) % 999999937 + 1 + self.world.w["seed"] % 7,
                                             self.clock()), random.Random(int(self.clock())))
                self.again_until, self.overlay, self.seeded = -1e9, 0, None
                self._tell("A NEW WORLD BEGINS")
                self._save()
            else:
                self.again_until = m + AGAIN_S
                self._tell("AGAIN FOR A NEW WORLD")
                self.hint_until = m
    def snapshot(self):
        self.advance()
        m = self.mono()
        w = self.world.w
        left = self.hint_until - m
        key = (w["tick"], self.overlay, self.speed, 0 if left <= 0 else 1 if left > HINT_S / 2.0 else 2,
               self.note if m < self.note_until else "", self.seeded if m < self.seed_until else None)
        if key != self._key:
            self._key = key
            t = w["tick"]
            self._snap = dict(
                tick=t, day=t // DAY_TICKS + 1, season=season_of(t), night=int(night_of(t) * 4 + 0.5),
                weather=w["weather"], seed=w["seed"], grass="".join("~" if v == WATER else "T" if v == TREE else str(v)
                                                                    for v in w["grass"]),
                rabbits=[(r[0], r[1], r[5]) for r in w["rabbits"]], foxes=[(f[0], f[1], f[5]) for f in w["foxes"]],
                share=grass_share(w), overlay=self.overlay, speed=self.speed, hint=key[3], note=key[4], seeded=key[5],
                hist=[tuple(h) for h in w["hist"]] if self.overlay == 2 else [],
                stats=(w["born"], w["eaten"], w["starved"]) if self.overlay == 1 else ())
        return self._snap

def span(seconds):
    m = int(seconds // 60)
    return "%dH %02dM" % divmod(m, 60) if m >= 60 else "%d MIN" % max(1, m)

# ---------------------------------------------------------------- drawing
ACCENTS = (SYS_PINK, SYS_GREEN, SYS_ORANGE, SYS_CYAN)
SOIL = (74, 56, 38)
GREENS = ((112, 140, 62), (62, 156, 70), (36, 128, 58))
TINT = ((None, 0.0), (None, 0.0), ((196, 150, 60), 0.45), ((214, 222, 232), 0.55))     # autumn gold, winter frost
NIGHT_SKY = (6, 10, 30)
RABBIT = ("..w.w", "..w.w", ".wwwk", "wwwww", ".w.w.")
FOX = ("....o.o", "t.ooooo", "ttoooo.", "..o..o.")
CANOPY = ((22, 92, 40), (214, 120, 30), (178, 190, 198))

def mix(c, to, k):
    return tuple(int(a + (b - a) * k) for a, b in zip(c, to))

def cell_hash(i):
    return (i * 2654435761 >> 7) & 0xFF

def round_off(cv, x, y, w, h, r):
    """Blacken what lies outside the round corners of a box, so that whatever was drawn in it gets them."""
    for cy, ys in ((y + r, range(y, y + r)), (y + h - r, range(y + h - r, y + h))):
        for cx, xs in ((x + r, range(x, x + r)), (x + w - r, range(x + w - r, x + w))):
            for yy in ys:
                for xx in xs:
                    cv.blend(xx, yy, BLACK, min(1.0, ((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2) ** 0.5 - r + 0.5))

def draw_world(cv, s):
    season, dark = s["season"], s["night"] / 4.0 * 0.62
    tone = lambda c: mix(c, NIGHT_SKY, dark) if dark else c
    tint, k = TINT[season]
    shades = [SOIL if season != 3 else (96, 88, 84)] + [mix(g, tint, k) if tint else g for g in GREENS]
    shades = [tone(c) for c in shades]
    blade = tone(mix((150, 210, 110), tint, k) if tint else (150, 210, 110))
    flowers = (tone(SYS_PINK), tone(SYS_YELLOW))
    water = tone((150, 196, 226) if season == 3 else (36, 104, 196))
    ripple = tone((210, 232, 246) if season == 3 else (90, 160, 236))
    g = s["grass"]
    for i, ch in enumerate(g):
        x, y = WX + (i % GW) * CELL, WY + (i // GW) * CELL
        if ch == "~":
            cv.rect(x, y, CELL, CELL, water)
            if (cell_hash(i) + s["tick"]) % 23 == 0:
                cv.rect(x, y + 1, 2, 1, ripple)
        else:
            v = 0 if ch == "T" else int(ch)
            cv.rect(x, y, CELL, CELL, shades[v])
            h = cell_hash(i)
            if v == 3 and h % 3 == 0:
                cv.pset(x + h % 2, y + (h >> 2) % 2, blade)
                if season == 0 and h % 29 == 0:
                    cv.pset(x + 1, y + 1, flowers[h % 2])
            elif v == 2 and h % 5 == 0:
                cv.pset(x + 1, y, blade)
    if s["seeded"]:
        cx, cy = s["seeded"]
        for k2 in range(12):
            h = cell_hash(k2 * 31 + cx)
            cv.pset(WX + (cx - 3) * CELL + h % 21, WY + (cy - 3) * CELL + (h >> 3) % 21, tone((236, 214, 150)))
    critters = [(y, 0, x, d) for x, y, d in s["rabbits"]] + [(y, 1, x, d) for x, y, d in s["foxes"]]
    rink = {"w": tone((236, 234, 228)), "k": (20, 20, 20)}
    fink = {"o": tone((246, 132, 36)), "t": tone((244, 240, 232))}
    for y, kind, x, d in sorted(critters):                     # further back first
        rows = FOX if kind else RABBIT
        rows = rows if d > 0 else [r[::-1] for r in rows]
        px = WX + x * CELL + 1 - len(rows[0]) // 2
        cv.sprite(rows, px, WY + y * CELL + CELL - len(rows), fink if kind else rink)
    _, trees = terrain(s["seed"])
    for tx, ty in trees:
        x, y = WX + tx * CELL + 1.5, WY + ty * CELL + 1.5
        cv.dot(x + 1.0, y + 1.5, 4.0, BLACK, 0.3)                 # its shadow
        cv.rect(int(x) - 1, int(y) - 1, 3, 4, tone((110, 74, 44)))
        if season == 3:
            cv.dot(x, y - 4.5, 4.0, tone(CANOPY[2]))
        else:
            leaf = CANOPY[1] if season == 2 else CANOPY[0]
            cv.dot(x, y - 5.0, 5.2, tone(leaf))
            cv.ring(x, y - 5.0, 4.8, 1.0, tone(mix(leaf, BLACK, 0.35)))
            cv.dot(x - 1.5, y - 6.5, 2.2, tone(mix(leaf, (190, 255, 160), 0.45)))
    if s["weather"] == "rain":
        drop = tone((220, 230, 255) if season == 3 else (140, 190, 255))
        for k2 in range(16):
            h = cell_hash(k2 * 97 + s["tick"] * 13)
            x, y = WX + 2 + (h * 7 + k2 * 29) % 112, WY + (h + k2 * 17) % 66
            if season == 3:
                cv.dot(x + 0.5, y + 0.5, 0.9, drop)
            else:
                cv.line(x, y, x - 1, y + 2, drop)
    elif s["weather"] == "cloudy":
        for k2 in range(3):                                    # soft cloud shadows drifting across
            x = WX + (s["tick"] * 2 + k2 * 47) % 150 - 20
            cv.dot(x, WY + 10 + k2 * 22, 9.0, BLACK, 0.18)
    round_off(cv, X0, WY, X1 - X0 + 1, H - WY, 6)

def counts(cv, s):
    """The capsule top right: grass share, rabbits, foxes, each after a dot in its colour."""
    items = (("%d%%" % s["share"], SYS_GREEN), (str(len(s["rabbits"])), LABEL), (str(len(s["foxes"])), SYS_ORANGE))
    widths = [smooth_width(t, 7, 0.16) for t, _ in items]
    total = sum(widths) + len(items) * 7 + (len(items) - 1) * 4 + 8
    x = R + 2 - total
    cv.rrect(x, 0, total, 11, 5.5, GRAY6)
    x += 4
    for (t, col), wd in zip(items, widths):
        cv.dot(x + 2.5, 5.5, 2.3, col)
        draw_smooth(cv, t, x + 7, 2, 7, LABEL, 0.16)
        x += 7 + wd + 4

def card(cv):
    cv.rrect(X0 + 4, WY + 3, X1 - X0 - 7, 60, 6, BLACK, 0.9)

def draw_info(cv, s):
    card(cv)
    sky = "NIGHT" if s["night"] >= 3 else "DUSK" if s["night"] else "DAY"
    wx = {"clear": "CLEAR", "cloudy": "CLOUDY", "rain": "SNOW" if s["season"] == 3 else "RAIN"}[s["weather"]]
    rows = (("%s  DAY %d" % (SEASONS[s["season"]], s["day"]), ACCENTS[s["season"]]), ("%s, %s" % (sky, wx), LABEL),
            ("RABBITS %d   FOXES %d" % (len(s["rabbits"]), len(s["foxes"])), LABEL),
            ("BORN %d  EATEN %d" % s["stats"][:2], LABEL2), ("STARVED %d  SPEED %dX" % (s["stats"][2], s["speed"]), LABEL2))
    for i, (t, col) in enumerate(rows):
        csmooth(cv, t, WY + 8 + i * 11, 7, col, 0.16 if i else 0.17)

def draw_graph(cv, s):
    card(cv)
    legend = (("GRASS", SYS_GREEN), ("RABBITS", LABEL), ("FOX", SYS_ORANGE))
    x = CX - (sum(smooth_width(t, 7, 0.16) for t, _ in legend) + 12) / 2.0
    for word, col in legend:
        draw_smooth(cv, word, x, WY + 6, 7, col, 0.16)
        x += smooth_width(word, 7, 0.16) + 6
    h = s["hist"]
    x0, x1, top, base = L + 4, R - 4, WY + 17, WY + 57
    for y in (top, (top + base) // 2, base):
        for x in range(x0, x1 + 1, 4):
            cv.pset(x, y, GRAY4)
    if len(h) < 2:
        csmooth(cv, "THE LAST DAY SHOWS HERE", WY + 33, 7, GRAY1, 0.15)
        return
    rmax = float(max(8, max(r for _, r, _ in h)))
    fmax = float(max(3, max(f for _, _, f in h)))
    step = (x1 - x0) / float(HIST_KEEP - 1)
    start = x1 - step * (len(h) - 1)
    for idx, scale, col in ((0, 100.0, SYS_GREEN), (1, rmax, LABEL), (2, fmax, SYS_ORANGE)):
        pts = [(start + i * step, base - (base - top) * v[idx] / scale) for i, v in enumerate(h)]
        cv.polyline(pts, 1.4, col)

def hint_text(s):
    if s["hint"] == 1:
        return "%s INFO  %s SPEED" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
    return "%s SEEDS" % ins_label("F11", INS_KEYS)

def render(s):
    cv = Canvas()
    title = "DAY %d" % s["day"]
    header(cv, title, ACCENTS[s["season"]])
    if s["speed"] > 1:
        draw_smooth(cv, "%dX" % s["speed"], L + smooth_width(title, 8, 0.17) + 5, 2, 7, SYS_YELLOW, 0.16)
    counts(cv, s)
    draw_world(cv, s)
    if s["overlay"] == 1:
        draw_info(cv, s)
    elif s["overlay"] == 2:
        draw_graph(cv, s)
    text = s["note"] or (hint_text(s) if s["hint"] else "")
    if text:
        cv.rrect(X0 + 2, 75, X1 - X0 - 3, 11, 5.5, BLACK, 0.85)
        footer(cv, text, LABEL if s["note"] else GRAY1)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1796221920.0): self.t = t
    def __call__(self): return self.t

def _app(seed=11, saved=None, clock=None):
    c = clock or FakeClock()
    return App(clock=c, seed=seed, persist=False, saved=saved if saved is not None else {}), c

def _grown(seed, ticks):
    """A world after some steps, for the previews."""
    w = new_world(seed, 0.0)
    world = World(w, random.Random(seed))
    for _ in range(ticks):
        world.step()
    return w

def previews():
    c = FakeClock()
    w = _grown(5, 2 * DAY_TICKS + 60)
    w.update(saved_at=c.t, weather="clear", wleft=50)
    a, _ = _app(saved=w, clock=c)
    a.hint_until = 0
    one = a.snapshot()
    w = _grown(8, 6 * DAY_TICKS + 230)
    w["saved_at"] = c.t
    b, _ = _app(saved=w, clock=c)
    b.on_key("F9"); b.on_key("F9"); b.hint_until = 0
    two = b.snapshot()
    w = _grown(3, 16 * DAY_TICKS + 40)
    w["saved_at"] = c.t
    w.update(weather="rain", wleft=50)
    d, _ = _app(saved=w, clock=c)
    d.hint_until = 0
    three = d.snapshot()
    return [("1_meadow.png", one), ("2_graph.png", two), ("3_winter.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # ---- the terrain
    kind, trees = terrain(42)
    check("a pond and four trees", (kind.count(WATER) > 20, len(trees), kind.count(TREE)), (True, 4, 4))
    check("the same seed, the same land", terrain(42), (kind, trees))
    check("another seed, other land", terrain(43)[0] != kind, True)
    check("trees stand on the map", all(kind[y * GW + x] == TREE and 2 <= x < GW - 2 for x, y in trees), True)
    w = new_world(42)
    check("a new world", (len(w["rabbits"]), len(w["foxes"]), all(v == k for v, k in zip(w["grass"], kind) if k < 0)),
          (6, 2, True))
    # ---- single rules on a quiet world (no foxes, no weather changes)
    def quiet(seed=42):
        w = new_world(seed)
        w.update(rabbits=[], foxes=[], wleft=10 ** 6, tick=DAY_TICKS // 4)
        return w, World(w, random.Random(1))
    w, world = quiet()
    land = [i for i, k in enumerate(kind) if k == 0]
    i = land[100]
    x, y = i % GW, i // GW
    w["grass"][i] = 2
    w["rabbits"] = [[x, y, 10, 0, 50, 1]]
    world._rabbits(0.0)
    check("a hungry rabbit eats", (w["grass"][i], w["rabbits"][0][2], w["rabbits"][0][:2]), (1, 10 - 1 + R_BITE, [x, y]))
    w["grass"] = [v if v < 0 else 0 for v in w["grass"]]
    w["rabbits"] = [[x, y, 1, 0, 0, 1]]
    world._rabbits(0.0)
    check("one with nothing left starves", (w["rabbits"], w["starved"]), ([], 1))
    w["grass"] = [v if v < 0 else 3 for v in w["grass"]]
    w["rabbits"] = [[x, y, 50, 0, 0, 1]]
    for _ in range(80):
        world._rabbits(0.0)
    check("a well fed rabbit has young", (len(w["rabbits"]) >= 2, w["born"] >= 1), (True, True))
    w["rabbits"] = [[x, y, 50, 0, 0, 1] for _ in range(R_MAX)]
    for _ in range(50):
        world._rabbits(0.0)
    check("rabbits stop at the cap", len(w["rabbits"]), R_MAX)
    w, world = quiet()
    w["rabbits"] = [[x, y, 50, 0, 999, 1]]
    w["foxes"] = [[x + 1 if world.free(x + 1, y) else x - 1, y, 100, 0, 999, 1]]
    for _ in range(12):
        world._foxes(1.0)
        if not w["rabbits"]:
            break
    check("a fox catches the rabbit next to it", (w["rabbits"], w["eaten"], w["foxes"][0][2] > 100), ([], 1, True))
    w, world = quiet()
    fx, fy = land[300] % GW, land[300] // GW
    w["rabbits"] = [[fx, fy, 50, 0, 999, 1]]
    w["foxes"] = [[fx + 2 if world.free(fx + 2, fy) else fx - 2, fy, 100, 0, 999, 1]]
    d0 = max(abs(w["foxes"][0][0] - fx), abs(w["foxes"][0][1] - fy))
    world._rabbits(0.0)
    r = w["rabbits"][0]
    check("a rabbit runs from a fox", max(abs(w["foxes"][0][0] - r[0]), abs(w["foxes"][0][1] - r[1])) >= d0, True)
    w["foxes"] = [[fx, fy, 1, 0, 0, 1]]
    w["rabbits"] = []
    world._foxes(0.0)
    check("a fox without prey starves", w["foxes"], [])
    # ---- extinction and newcomers
    w, world = quiet()
    for _ in range(R_ALONE):
        world.step()
    check("rabbits move in after a while", (len(w["rabbits"]), world.notes[-1:]), (2, ["NEW RABBITS ARRIVED"]))
    check("at the edge", all(r[0] in (0, GW - 1) or r[1] in (0, GH - 1) for r in w["rabbits"]), True)
    w, world = quiet()
    w["grass"] = [v if v < 0 else 3 for v in w["grass"]]
    w["rabbits"] = [[l % GW, l // GW, 55, 0, 9999, 1] for l in land[:10]]
    for _ in range(F_ALONE):
        world.step()
    check("a fox moves in when there are rabbits", (len(w["foxes"]), "A FOX MOVED IN" in world.notes), (1, True))
    w, world = quiet()
    w["grass"] = [v if v < 0 else 0 for v in w["grass"]]
    for _ in range(3000):
        world.step()
    check("grass comes back on bare land", grass_share(w) > 0, True)
    # ---- seasons, nights, growth
    check("seasons in turn", [season_of(k * DAY_TICKS * SEASON_DAYS) for k in range(5)], [0, 1, 2, 3, 0])
    check("day, dusk, night, dawn", [round(night_of(int(DAY_TICKS * p)), 2) for p in (0.1, 0.66, 0.8, 0.97)],
          [0.0, 0.5, 1.0, 0.5])
    grown = []
    for season in (0, 3):
        w, world = quiet()
        w["tick"] = season * DAY_TICKS * SEASON_DAYS
        w["grass"] = [v if v < 0 else 1 for v in w["grass"]]
        for _ in range(100):
            world._grow(season, 0.0)
        grown.append(grass_share(w))
    check("spring grows far more than winter", grown[0] > grown[1] + 15, True)
    w, world = quiet()
    w["grass"] = [v if v < 0 else 1 for v in w["grass"]]
    w2, world2 = quiet()
    w2["grass"] = list(w["grass"]); w2["weather"] = "rain"
    for _ in range(60):
        world._grow(1, 0.0); world2._grow(1, 0.0)
    check("rain helps", grass_share(w2) > grass_share(w) + 5, True)
    # ---- long runs stay bounded and alive
    seen_r, seen_f, peak_r, peak_f, low_r = set(), set(), 0, 0, 99
    for seed in (1, 2, 3):
        w = new_world(seed)
        world = World(w, random.Random(seed))
        for k in range(15000):
            world.step()
            nr, nf = len(w["rabbits"]), len(w["foxes"])
            peak_r, peak_f, low_r = max(peak_r, nr), max(peak_f, nf), min(low_r, nr)
            if k % 50 == 0:
                seen_r.add(nr > 0); seen_f.add(nf > 0)
        check("seed %d: the history is kept for a day" % seed, len(w["hist"]), HIST_KEEP)
    check("populations stay under the caps", (peak_r <= R_MAX, peak_f <= F_MAX), (True, True))
    check("and really move", (peak_r >= 15, peak_f >= 2), (True, True))
    check("rabbits are around most of the time", True in seen_r, True)
    check("the same seed, the same history", _grown(9, 500), _grown(9, 500))
    # ---- the app: time, catch-up, saving, keys
    a, c = _app(7)
    t0 = a.world.w["tick"]
    c.t += 10 * TICK_S
    a.snapshot()
    check("1x: a step every 2 s", a.world.w["tick"] - t0, 10)
    a.on_key("F10")
    check("INS+> speed 4x", a.speed, 4)
    t0 = a.world.w["tick"]
    c.t += 10 * TICK_S
    a.snapshot()
    check("4x: four times as many", a.world.w["tick"] - t0, 40)
    a.on_key("F10"); a.on_key("F10")
    check("16x, then 1x again", a.speed, 1)
    c.t -= 500
    t0 = a.world.w["tick"]
    a.snapshot()
    check("a clock going back does nothing", a.world.w["tick"], t0)
    saved = json.loads(json.dumps(a.world.w))
    saved["saved_at"] = c.t
    b, cb = _app(1, saved, FakeClock(c.t))
    check("a saved world comes back", (b.world.w["tick"], b.world.w["rabbits"], b.world.w["grass"], b.caught),
          (saved["tick"], saved["rabbits"], saved["grass"], 0))
    b2, _ = _app(1, saved, FakeClock(c.t + 60))
    check("a minute closed: 30 steps caught up", (b2.caught, b2.world.w["tick"] - saved["tick"]), (30, 30))
    b3, _ = _app(1, saved, FakeClock(c.t + 10 * 3600))
    check("ten hours closed: capped at 90 minutes", (b3.caught, b3.world.w["tick"] - saved["tick"], b3.note),
          (CATCHUP, CATCHUP, "CAUGHT UP 1H 30M"))
    started = time.time()
    _app(1, saved, FakeClock(c.t + 10 * 3600))
    check("the catch-up is quick", time.time() - started < 8, True)
    check("broken saves give a new world", (clean({"seed": "x"}), clean({}), clean({"seed": 5, "tick": 1, "grass": [1]})),
          (None, None, None))
    bad = dict(saved, rabbits=[[999, 0, 5, 0, 0, 1], [1, 1, 5]], foxes="no", weather="hail")
    cw = clean(bad)
    check("bad animals are dropped", (cw["rabbits"], cw["foxes"], cw["weather"]), ([], [], "clear"))
    n, cn = _app(5, {"world": "nonsense"})
    check("nonsense saves are survived", n.world.w["seed"], 5)
    a.on_key("F9")
    check("INS: info card", a.snapshot()["overlay"], 1)
    a.on_key("F9")
    s = a.snapshot()
    check("INS again: graph with history", (s["overlay"], len(s["hist"]) > 0), (2, True))
    a.on_key("F9")
    check("INS again: off", a.snapshot()["overlay"], 0)
    g = a.world.w["grass"]
    for k in range(len(g)):
        if g[k] >= 0 and (k % GW) < 10:
            g[k] = 0
    before = grass_share(a.world.w)
    a.on_key("F11")
    s = a.snapshot()
    check("INS+ENTER: seeds on the bare side", (grass_share(a.world.w) > before, s["seeded"][0] < 10, s["note"]),
          (True, True, "SEEDS DROPPED"))
    seed0 = a.world.w["seed"]
    a.on_key("F8")
    check("INS+BACKSPACE once only asks", (a.world.w["seed"], a.snapshot()["note"]), (seed0, "AGAIN FOR A NEW WORLD"))
    c.t += AGAIN_S + 1
    a.on_key("F8")
    check("too late: asks again", a.world.w["seed"], seed0)
    a.on_key("F8")
    check("twice: a new world", (a.world.w["seed"] != seed0, a.world.w["tick"], a.snapshot()["note"]),
          (True, DAY_TICKS // 4, "A NEW WORLD BEGINS"))
    s1 = a.snapshot()
    check("snapshots are cached between steps", a.snapshot() is s1, True)
    c.t += TICK_S
    check("and change with a step", a.snapshot()["tick"], s1["tick"] + 1)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": "F8",
                                                    "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    check("hints fit", [smooth_width(hint_text({"hint": k}), 7) <= X1 - X0 - 7 for k in (1, 2)], [True, True])
    # ---- every kind of picture inside the safe area
    snaps = [p for _, p in previews()]
    for seed in (1, 2, 3, 4):
        w = _grown(seed, seed * 1700)
        w["saved_at"] = c.t
        for over in (0, 1, 2):
            for wx in ("clear", "cloudy", "rain"):
                e, ce = _app(saved=dict(w, weather=wx, wleft=99), clock=FakeClock(c.t))
                e.overlay = over
                e.on_key("F10")
                snaps.append(e.snapshot())
        e.on_key("F11")
        snaps.append(e.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: day %d overlay %d" % (sn["day"], sn["overlay"]), False, True)
                break
    print("ecosystem sim:", "ok" if ok else "FAILED")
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
