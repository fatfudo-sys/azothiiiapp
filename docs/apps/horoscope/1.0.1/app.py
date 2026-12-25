"""ROG AZOTH II Daily Horoscope.

A light-hearted horoscope for your sign, new every day: overall stars, stars for love, work, money and health,
a short message, a lucky colour, number and best-matching sign, and a peek at tomorrow. It is for fun only:
every reading is put together on this PC from phrases written for this app, chosen by the date and the sign,
so the same day always gives the same reading. Pick your sign and the language on the store page.
Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI); without it the app shows English.
Keys (only these are swallowed, normal typing is untouched):
  INS next screen   INS+RIGHT next sign (a peek at the others)   INS+ENTER back to my sign and today
  spare keys: F9 next screen   F10 next sign   F11 back   F12 quit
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
APP = "horoscope"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79,)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
SCREENS = ("today", "detail", "message", "lucky", "tomorrow")
BACK_S, OPT_S, HINT_S = 90, 5, 5        # back to my sign after this long without a key; options re-read every 5 s
NAME_PX, TEXT_PX = 13, 12               # Chinese font heights in pixels
OPT_DEFAULTS = {"sign": "aries", "lang": "zh"}
FIRE, EARTH, AIR, WATER = SYS_ORANGE, SYS_GREEN, SYS_YELLOW, SYS_CYAN
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
WD = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# key, English name, Chinese name, dates, element colour
SIGNS = (
    ("aries", "ARIES", "牡羊座", "3/21 - 4/19", FIRE),
    ("taurus", "TAURUS", "金牛座", "4/20 - 5/20", EARTH),
    ("gemini", "GEMINI", "雙子座", "5/21 - 6/20", AIR),
    ("cancer", "CANCER", "巨蟹座", "6/21 - 7/22", WATER),
    ("leo", "LEO", "獅子座", "7/23 - 8/22", FIRE),
    ("virgo", "VIRGO", "處女座", "8/23 - 9/22", EARTH),
    ("libra", "LIBRA", "天秤座", "9/23 - 10/22", AIR),
    ("scorpio", "SCORPIO", "天蠍座", "10/23 - 11/21", WATER),
    ("sagittarius", "SAGITTARIUS", "射手座", "11/22 - 12/21", FIRE),
    ("capricorn", "CAPRICORN", "摩羯座", "12/22 - 1/19", EARTH),
    ("aquarius", "AQUARIUS", "水瓶座", "1/20 - 2/18", AIR),
    ("pisces", "PISCES", "雙魚座", "2/19 - 3/20", WATER),
)
SIGN_KEYS = tuple(s[0] for s in SIGNS)

# the twelve symbols, drawn by this app as strokes in a unit box (x right, y down)
ZODIAC = (
    [[(0.5, 0.98), (0.5, 0.42)] + _arc(0.3, 0.34, 0.2, 0.22, 0, -205, 10),
     [(0.5, 0.42)] + _arc(0.7, 0.34, 0.2, 0.22, 180, 385, 10)],                                     # aries
    [_arc(0.5, 0.08, 0.4, 0.32, 180, 0, 12), _arc(0.5, 0.68, 0.27, 0.27, 0, 360, 18)],              # taurus
    [[(0.08, 0.06), (0.3, 0.17), (0.5, 0.2), (0.7, 0.17), (0.92, 0.06)],
     [(0.08, 0.94), (0.3, 0.83), (0.5, 0.8), (0.7, 0.83), (0.92, 0.94)],
     [(0.34, 0.18), (0.34, 0.82)], [(0.66, 0.18), (0.66, 0.82)]],                                     # gemini
    [_arc(0.27, 0.34, 0.14, 0.14, 0, 360, 12), [(0.27, 0.2), (0.5, 0.12), (0.72, 0.15), (0.94, 0.28)],
     _arc(0.73, 0.66, 0.14, 0.14, 0, 360, 12), [(0.73, 0.8), (0.5, 0.88), (0.28, 0.85), (0.06, 0.72)]],  # cancer
    [_arc(0.25, 0.68, 0.15, 0.15, 0, 360, 12),
     [(0.36, 0.58), (0.34, 0.36)] + _arc(0.55, 0.32, 0.21, 0.24, 180, 360, 10)
     + [(0.74, 0.5), (0.7, 0.72), (0.76, 0.9), (0.86, 0.92), (0.95, 0.82)]],                         # leo
    [[(0.06, 0.18), (0.06, 0.86)], [(0.06, 0.36)] + _arc(0.2, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.34, 0.86)],
     [(0.34, 0.36)] + _arc(0.48, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.62, 0.7), (0.66, 0.84), (0.7, 0.98)],
     [(0.62, 0.62), (0.76, 0.46), (0.9, 0.5), (0.88, 0.68), (0.66, 0.88)]],                           # virgo
    [[(0.04, 0.86), (0.96, 0.86)],
     [(0.04, 0.66), (0.3, 0.66)] + _arc(0.5, 0.47, 0.21, 0.21, 145, 395, 12) + [(0.7, 0.66), (0.96, 0.66)]],  # libra
    [[(0.04, 0.18), (0.04, 0.84)], [(0.04, 0.36)] + _arc(0.18, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.32, 0.84)],
     [(0.32, 0.36)] + _arc(0.46, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.6, 0.78), (0.68, 0.88), (0.92, 0.88)],
     [(0.82, 0.76), (0.94, 0.88), (0.82, 0.98)]],                                                     # scorpio
    [[(0.08, 0.92), (0.9, 0.1)], [(0.48, 0.1), (0.9, 0.1), (0.9, 0.52)], [(0.24, 0.44), (0.56, 0.76)]],  # sagittarius
    [[(0.04, 0.24), (0.18, 0.18), (0.3, 0.8), (0.46, 0.22), (0.56, 0.62)] + _arc(0.74, 0.64, 0.17, 0.17, 180, 520, 14)
     + [(0.62, 0.9), (0.44, 0.98)]],                                                                  # capricorn
    [[(0.04, 0.42), (0.24, 0.26), (0.42, 0.42), (0.6, 0.26), (0.78, 0.42), (0.96, 0.26)],
     [(0.04, 0.74), (0.24, 0.58), (0.42, 0.74), (0.6, 0.58), (0.78, 0.74), (0.96, 0.58)]],           # aquarius
    [_arc(-0.02, 0.5, 0.3, 0.46, -75, 75, 10), _arc(1.02, 0.5, 0.3, 0.46, 105, 255, 10),
     [(0.14, 0.5), (0.86, 0.5)]],                                                                     # pisces
)

# lucky colours: English, Chinese, the swatch
COLOURS = (("RED", "紅色", (255, 69, 58)), ("ORANGE", "橙色", SYS_ORANGE), ("GOLD", "金色", (255, 200, 60)),
           ("GREEN", "綠色", SYS_GREEN), ("MINT", "薄荷綠", SYS_MINT), ("TEAL", "藍綠色", SYS_TEAL),
           ("SKY", "天空藍", SYS_CYAN), ("BLUE", "藍色", SYS_BLUE), ("PURPLE", "紫色", SYS_PURPLE),
           ("PINK", "粉紅色", SYS_PINK), ("WHITE", "白色", (240, 240, 240)), ("SILVER", "銀色", (170, 176, 188)))
CATS = (("LOVE", "愛情"), ("WORK", "工作"), ("MONEY", "財運"), ("HEALTH", "健康"))
MOODS = (("TAKE IT EASY", "放慢腳步"), ("QUIET DAY", "平淡的一天"), ("STEADY DAY", "穩穩前進"),
         ("GOOD DAY", "順利的一天"), ("GREAT DAY", "超棒的一天"))
LUCKY = (("COLOUR", "幸運色"), ("NUMBER", "幸運數"), ("MATCH", "最速配"))

# The message of the day is one opener and one piece of advice; both lists are written for this app.
# The same line number is the same thought in both languages.
OPENERS = (
    ("A QUIET MORNING SETS A GOOD PACE.", "安靜的早晨替今天定下好節奏。"),
    ("SMALL WINS ADD UP FASTER THAN YOU THINK.", "小小的進展累積得比想像中快。"),
    ("YOUR CURIOSITY OPENS AN UNEXPECTED DOOR.", "好奇心替你打開一扇意外的門。"),
    ("A FRIENDLY WORD COMES AT THE RIGHT TIME.", "一句友善的話會在對的時刻出現。"),
    ("TODAY REWARDS PATIENCE OVER SPEED.", "今天耐心比速度更有回報。"),
    ("AN OLD IDEA LOOKS NEW IN FRESH LIGHT.", "舊點子換個角度看又有新意。"),
    ("YOUR ENERGY IS STEADY AND CLEAR.", "你今天的精神穩定又清楚。"),
    ("SOMEONE NOTICES YOUR CAREFUL WORK.", "有人注意到你細心的付出。"),
    ("A SLOW START TURNS INTO A STRONG FINISH.", "慢慢起步，最後衝得漂亮。"),
    ("PLANS SHIFT, BUT IN YOUR FAVOUR.", "計畫有變，但變得對你有利。"),
    ("THE DAY FEELS LIGHTER THAN EXPECTED.", "今天比預期中輕鬆一些。"),
    ("A SMALL SURPRISE BRIGHTENS THE AFTERNOON.", "午後有個小驚喜讓人開心。"),
    ("YOUR INSTINCTS ARE SHARP TODAY.", "今天你的直覺特別準。"),
    ("A CONVERSATION CLEARS UP A DOUBT.", "一段對話解開心中的疑問。"),
    ("TIME IS ON YOUR SIDE TODAY.", "時間今天站在你這邊。"),
    ("GOOD NEWS IS ON ITS WAY TO YOU.", "好消息正朝你走來。"),
    ("YOUR KINDNESS COMES BACK TO YOU.", "你的善意會繞一圈回到身邊。"),
    ("A TIDY DESK MAKES A TIDY MIND.", "桌面整齊，思緒也跟著清楚。"),
    ("TODAY IS MADE FOR FINISHING THINGS.", "今天很適合把事情做完。"),
    ("A NEW HABIT STARTS TO PAY OFF.", "新的習慣開始看到成果。"),
    ("LAUGHTER MAKES A HARD TASK EASIER.", "笑一笑，難事也變簡單。"),
    ("YOUR FOCUS IS YOUR SUPERPOWER TODAY.", "專注是你今天的超能力。"),
    ("A LITTLE RISK BRINGS A NICE REWARD.", "小小冒險會帶來不錯的收穫。"),
    ("THE STARS FAVOUR HONEST TALK TODAY.", "星星今天偏愛坦誠的對話。"),
    ("AN EARLY BREAK GIVES A BETTER AFTERNOON.", "早點休息一下，下午會更順。"),
    ("YOU SEE THE BIG PICTURE CLEARLY.", "你看得清楚事情的全貌。"),
    ("A HELPING HAND APPEARS WHEN NEEDED.", "需要幫忙時，自然有人伸手。"),
    ("YOUR GOOD MOOD LIFTS THE WHOLE ROOM.", "你的好心情感染了身邊的人。"),
    ("DETAILS MATTER MORE THAN USUAL TODAY.", "今天細節比平常更重要。"),
    ("A CALM MIND SOLVES A TRICKY PUZZLE.", "冷靜的頭腦解開棘手的難題。"),
    ("FRESH AIR BRINGS FRESH IDEAS.", "新鮮空氣帶來新鮮點子。"),
    ("A LONG WAIT IS NEARLY OVER.", "等了好久的事快有結果了。"),
    ("TEAMWORK BEATS GOING SOLO TODAY.", "今天團隊合作勝過單打獨鬥。"),
    ("YOUR CREATIVE SIDE WANTS TO PLAY.", "你的創意想出來玩一玩。"),
    ("A GENTLE PUSH MOVES THINGS FORWARD.", "輕輕推一把，事情就往前走。"),
    ("THE EVENING HOLDS A PLEASANT MOMENT.", "傍晚會有個愉快的片刻。"),
    ("YOU ARE READY FOR A SMALL CHALLENGE.", "你已經準備好接受小挑戰。"),
    ("A MESSAGE YOU WAITED FOR ARRIVES.", "等待中的訊息終於到了。"),
    ("STEADY STEPS BEAT BIG LEAPS TODAY.", "穩穩前進勝過一次大跳躍。"),
    ("YOUR GOOD HUMOUR IS CATCHING.", "你的幽默感很有感染力。"),
    ("SOMETHING LOST TURNS UP AGAIN.", "找不到的東西會再出現。"),
    ("TODAY HAS ROOM FOR SOMETHING NEW.", "今天還有空間嘗試新事物。"),
    ("AN HONEST ANSWER SAVES TIME.", "誠實的回答省下不少時間。"),
)
ADVICE = (
    ("DRINK WATER AND TAKE ONE STEP AT A TIME.", "多喝水，一步一步慢慢來。"),
    ("WRITE THE IDEA DOWN BEFORE IT FLOATS AWAY.", "有點子先寫下來，免得溜走。"),
    ("SAY THANK YOU TO SOMEONE WHO HELPED.", "向幫過你的人說聲謝謝。"),
    ("TAKE A SHORT WALK AFTER LUNCH.", "午餐後去散步一小段。"),
    ("FINISH ONE TASK BEFORE THE NEXT.", "做完一件事再開始下一件。"),
    ("LISTEN MORE THAN YOU SPEAK.", "今天多聽少說。"),
    ("TRY A NEW ROUTE OR A NEW SNACK.", "試試新的路線或新的點心。"),
    ("LEAVE SOME SPACE IN YOUR SCHEDULE.", "行程裡留一點空白。"),
    ("SEND THE MESSAGE YOU KEEP PUTTING OFF.", "把拖了很久的訊息傳出去。"),
    ("KEEP YOUR SPENDING SIMPLE TODAY.", "今天花錢保持簡單。"),
    ("STRETCH YOUR SHOULDERS EVERY HOUR.", "每小時伸展一下肩膀。"),
    ("ASK THE QUESTION, EVEN A SIMPLE ONE.", "有疑問就問，簡單的也好。"),
    ("TIDY ONE DRAWER OR ONE FOLDER.", "整理一個抽屜或一個資料夾。"),
    ("GO TO BED A LITTLE EARLIER TONIGHT.", "今晚早一點上床睡覺。"),
    ("SHARE A SMALL JOY WITH A FRIEND.", "和朋友分享一件小確幸。"),
    ("CHECK THE DETAILS TWICE BEFORE SENDING.", "送出前把細節再檢查一次。"),
    ("LET A SMALL ANNOYANCE GO.", "放下一件小小的煩心事。"),
    ("PLAN TOMORROW BEFORE YOU LOG OFF.", "下班前先想好明天的計畫。"),
    ("LOOK AWAY FROM THE SCREEN NOW AND THEN.", "偶爾讓眼睛離開螢幕。"),
    ("SAY YES TO A SMALL ADVENTURE.", "答應一個小小的冒險。"),
    ("KEEP A PROMISE, EVEN A TINY ONE.", "守住一個承諾，再小都算。"),
    ("PLAY A SONG THAT LIFTS YOUR MOOD.", "放一首讓心情變好的歌。"),
    ("PUT A LITTLE ASIDE FOR LATER.", "存一點起來留給以後。"),
    ("BE GENTLE WITH YOURSELF TODAY.", "今天對自己溫柔一點。"),
    ("START WITH THE HARDEST TASK.", "先處理最難的那件事。"),
    ("GIVE SOMEONE A SINCERE COMPLIMENT.", "真心稱讚身邊的一個人。"),
    ("TAKE THREE SLOW, DEEP BREATHS.", "慢慢深呼吸三次。"),
    ("LEARN ONE NEW WORD OR ONE NEW FACT.", "學一個新單字或新知識。"),
    ("CALL SOMEONE YOU HAVE MISSED.", "打給一位好久不見的人。"),
    ("CHOOSE QUALITY OVER QUANTITY.", "重質不重量。"),
    ("EAT SOMETHING GREEN TODAY.", "今天吃點綠色蔬菜。"),
    ("TRUST YOUR FIRST CLEAR THOUGHT.", "相信第一個清楚的念頭。"),
    ("KEEP ONE QUIET HOUR FOR YOURSELF.", "留一個安靜的小時給自己。"),
    ("NOTE THREE GOOD THINGS BEFORE BED.", "睡前寫下三件好事。"),
    ("OFFER HELP BEFORE YOU ARE ASKED.", "別人開口前先伸出援手。"),
    ("KEEP YOUR ANSWERS SHORT AND KIND.", "回答簡短又親切。"),
    ("SPEND TEN MINUTES ON A HOBBY.", "花十分鐘在興趣上。"),
    ("OPEN A WINDOW AND LET IN FRESH AIR.", "打開窗戶讓新鮮空氣進來。"),
    ("LET SOMEONE ELSE LEAD FOR ONCE.", "這次讓別人帶頭試試。"),
    ("CELEBRATE SOMETHING SMALL TONIGHT.", "今晚為一件小事慶祝。"),
    ("SORT OUT ONE THING YOU HAVE PUT OFF.", "處理一件拖延已久的小事。"),
)

def reading(sign, day):
    """The reading of one sign (0-11) for one day (a date ordinal): plain data, the same on every PC.
    The message parts step through their lists, so a sign does not see the same opener again for 43 days
    and the same opener with the same advice not for years."""
    rng = random.Random(day * 1009 + sign * 7919 + 17)
    cats = [rng.choice((1, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5)) for _ in range(4)]
    overall = max(1, min(5, int(sum(cats) / 4.0 + rng.choice((-0.5, 0.0, 0.0, 0.5)) + 0.5)))
    return {"overall": overall, "cats": cats,
            "opener": (sign * 5 + day * 17) % len(OPENERS),
            "advice": (sign * 11 + day * 23 + day // len(OPENERS)) % len(ADVICE),
            "colour": rng.randrange(len(COLOURS)), "number": rng.randint(1, 99),
            "match": (sign + rng.choice((2, 4, 6, 8, 10))) % 12}

def day_label(day, weekday=True):
    d = datetime.date.fromordinal(day)
    return ("%s %s %d" % (WD[d.weekday()], MON[d.month - 1], d.day)) if weekday else "%s %d" % (MON[d.month - 1], d.day)

# ---------------------------------------------------------------- Chinese text (the same approach as the news app)
PUNCT = "，。、！？：；）」"

def wrap_px(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels: Chinese between any two characters (never before a
    punctuation mark), other text at spaces. More than `maxlines` lines: the rest is left out."""
    toks, word = [], ""
    for ch in text:
        if ch == " " or ord(ch) > 0x2E7F:
            if word:
                toks.append(word); word = ""
            toks.append(ch)
        else:
            word += ch
    if word:
        toks.append(word)
    lines, cur = [], ""
    for tk in toks:
        if tk == " ":
            cur += " " if cur else ""
        elif cur.strip() and measure(cur + tk) > width:
            if tk in PUNCT and len(cur.rstrip()) > 1:         # take the last character down with the mark
                lines.append(cur.rstrip()[:-1]); cur = cur.rstrip()[-1] + tk
            else:
                lines.append(cur.rstrip()); cur = tk
        else:
            cur += tk
    if cur.strip():
        lines.append(cur.rstrip())
    return lines[:maxlines]

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English."""
    WB, HB = 256, 24
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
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
        self.g, self.face, self.fonts = gdi32, face, {}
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
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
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
        self.t, self.missing = table, set()
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add(ch)
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: English instead
        return None

class Zh:
    """Chinese text for snapshots: rasters from GDI (Windows) or from a glyph table (previews), or None."""
    def __init__(self, text=None):
        self.text, self.ready, self.cache = text, text is not None, {}
    def ok(self):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        return self.text is not None
    def raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 400:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:                                  # GDI failed: English from now on
                self.text = None
                return None
        return self.cache[key]
    def lines(self, s, px, width, maxlines):
        try:
            parts = wrap_px(lambda t: self.text.width(t, px), s, width, maxlines)
        except Exception:
            self.text = None
            return None
        out = tuple(self.raster(p, px) for p in parts)
        return None if None in out else out

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(int(x) + dx, y + dy, color, int(ch, 16) / 15.0)

def cblit(cv, r, cx, y, color):
    blit(cv, r, int(cx - r[0] / 2.0 + 0.5), y, color)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, today=datetime.date.today, mono=time.monotonic, text=None, options=None, persist=True):
        self.today, self.mono, self.persist = today, mono, persist       # nothing is saved: settings are options
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        self.zh = Zh(text)
        self.screen, self.peek = 0, None
        self.sign, self.lang, self.opt_at = 0, "zh", -1e9
        m = mono()
        self.key_at, self.hint_until = m, m + 8
    def start(self): pass
    def stop(self): pass
    def _opts(self):
        m = self.mono()
        if m < self.opt_at:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
            o = o if isinstance(o, dict) else {}
        except Exception:
            o = {}
        sign, lang = o.get("sign"), o.get("lang")
        self.sign = SIGN_KEYS.index(sign) if sign in SIGN_KEYS else 0
        self.lang = lang if lang in ("zh", "en") else "zh"
    def on_key(self, key):
        self._opts()
        if key == "F9":
            self.screen = (self.screen + 1) % len(SCREENS)
        elif key == "F10":
            nxt = ((self.sign if self.peek is None else self.peek) + 1) % len(SIGNS)
            self.peek = None if nxt == self.sign else nxt
        elif key == "F11":
            self.peek, self.screen = None, 0
        m = self.mono()
        self.key_at, self.hint_until = m, m + HINT_S
    def _zh_parts(self, screen, sign, r, t):
        """The Chinese pieces the screen needs, as rasters; None as soon as one cannot be drawn."""
        z = self.zh
        if screen == "today":
            out = {"name": z.raster(SIGNS[sign][2], NAME_PX), "mood": z.raster(MOODS[r["overall"] - 1][1], TEXT_PX)}
        elif screen == "detail":
            out = {"cats": tuple(z.raster(c[1], TEXT_PX) for c in CATS), "name": z.raster(SIGNS[sign][2], TEXT_PX)}
        elif screen == "message":
            out = {"opener": z.lines(OPENERS[r["opener"]][1], TEXT_PX, R - L + 1, 2),
                   "advice": z.lines(ADVICE[r["advice"]][1], TEXT_PX, R - L + 1, 2)}
        elif screen == "lucky":
            out = {"labels": tuple(z.raster(c[1], TEXT_PX) for c in LUCKY),
                   "colour": z.raster(COLOURS[r["colour"]][1], TEXT_PX),
                   "match": z.raster(SIGNS[r["match"]][2], TEXT_PX)}
        else:
            out = {"mood": z.raster(MOODS[t["overall"] - 1][1], TEXT_PX), "cats": tuple(z.raster(c[1], TEXT_PX) for c in CATS)}
        return None if any(v is None or None in v for v in out.values()) else out
    def snapshot(self):
        self._opts()
        m = self.mono()
        if m - self.key_at > BACK_S and (self.peek is not None or self.screen):
            self.peek, self.screen = None, 0
        day = self.today().toordinal()
        sign = self.sign if self.peek is None else self.peek
        screen = SCREENS[self.screen]
        r, t = reading(sign, day), reading(sign, day + 1)
        z = self._zh_parts(screen, sign, r, t) if self.lang == "zh" and self.zh.ok() else None
        return dict(screen=screen, sign=sign, mine=self.peek is None, date=day_label(day), tdate=day_label(day + 1, False),
                    r=r, t=t, zh=z, hint=m < self.hint_until)

# ---------------------------------------------------------------- drawing
_stars = {}

def star(cv, cx, cy, r, color):
    """A filled five-pointed star centred on a pixel centre, edges smoothed by 4x4 samples (the mask is kept)."""
    mask = _stars.get(r)
    if mask is None:
        pts = [(r * (1 if i % 2 == 0 else 0.45) * math.cos(math.radians(-90 + 36 * i)),
                r * (1 if i % 2 == 0 else 0.45) * math.sin(math.radians(-90 + 36 * i))) for i in range(10)]
        def inside(px, py):
            c = False
            for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                    c = not c
            return c
        mask, k = [], int(r) + 1
        for dy in range(-k, k + 1):
            for dx in range(-k, k + 1):
                n = sum(inside(dx - 0.375 + sx * 0.25, dy - 0.375 + sy * 0.25) for sx in range(4) for sy in range(4))
                if n:
                    mask.append((dx, dy, n / 16.0))
        _stars[r] = mask
    for dx, dy, v in mask:
        cv.blend(cx + dx, cy + dy, color, v)

def stars(cv, n, x, cy, r, pitch, color, off=GRAY4):
    for i in range(5):
        star(cv, x + int(r) + i * pitch, cy, r, color if i < n else off)

def zodiac(cv, sign, cx, cy, size, color, t=2.0):
    for stroke in ZODIAC[sign]:
        cv.polyline([(cx + (x - 0.5) * size, cy + (y - 0.5) * size) for x, y in stroke], t, color)

def hint_text(s):
    return "%s NEXT  %s SIGNS" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def bottom(cv, s, caption="", color=GRAY2):
    if s["hint"]:
        footer(cv, hint_text(s))
    elif not s["mine"]:
        footer(cv, "%s BACK TO MINE" % ins_label("F11", INS_KEYS), SYS_ORANGE)
    elif caption:
        footer(cv, caption, color)

def render_today(cv, s, acc):
    sg, r, z = SIGNS[s["sign"]], s["r"], s["zh"]
    header(cv, "TODAY" if s["mine"] else "PEEK", acc, s["date"])
    cv.ring(43.0, 43.0, 19.0, 1.6, tuple(v // 4 for v in acc))
    zodiac(cv, s["sign"], 43.0, 43.0, 22.0, acc, 2.2)
    x = 70
    if z:
        blit(cv, z["name"], x, 12, LABEL)
    else:
        draw_smooth(cv, sg[1], x, 15, fit_size(sg[1], R - x, (10, 9, 8, 7), 0.17), LABEL, 0.17)
    draw_smooth(cv, sg[3], x, 30, 7, LABEL2, 0.15)
    stars(cv, r["overall"], x, 47, 4.6, 13, acc)
    if z:
        blit(cv, z["mood"], x, 55, acc)
    else:
        draw_smooth(cv, MOODS[r["overall"] - 1][0], x, 58, 7, acc, 0.16)
    bottom(cv, s, "FOR FUN ONLY")

def render_detail(cv, s, acc):
    sg, r, z = SIGNS[s["sign"]], s["r"], s["zh"]
    header(cv, "DETAIL", acc, s["date"])
    for i, n in enumerate(r["cats"]):
        y = 18 + i * 14
        if z:
            blit(cv, z["cats"][i], L, y - 8, LABEL2)
        else:
            draw_smooth(cv, CATS[i][0], L, y - 3, 7, LABEL2, 0.15)
        stars(cv, n, 66, y, 4.6, 13, acc)
    if s["hint"] or not s["mine"]:
        bottom(cv, s)
    else:
        footer(cv, sg[1], GRAY2)

def render_message(cv, s, acc):
    r, z = s["r"], s["zh"]
    header(cv, "MESSAGE", acc, s["date"])
    if z:
        y = 13 + (4 - len(z["opener"]) - len(z["advice"])) * 7
        for ln in z["opener"]:
            blit(cv, ln, L, y, LABEL); y += 14
        y += 3
        for ln in z["advice"]:
            blit(cv, ln, L, y, acc); y += 14
    else:
        size, a, b = en_message(r)
        pitch = size + 3
        y = 14 + ((5 if size == 8 else 6) - len(a) - len(b)) * pitch // 2
        for ln in a:
            draw_smooth(cv, ln, L, y, size, LABEL, 0.15); y += pitch
        y += 3
        for ln in b:
            draw_smooth(cv, ln, L, y, size, acc, 0.15); y += pitch
    bottom(cv, s, SIGNS[s["sign"]][1])

def en_message(r):
    """(text size, opener lines, advice lines): size 8 when it fits in five lines, else 7."""
    for size in (8, 7):
        a = wrap_px(lambda t: smooth_width(t, size), OPENERS[r["opener"]][0], R - L + 1, 9)
        b = wrap_px(lambda t: smooth_width(t, size), ADVICE[r["advice"]][0], R - L + 1, 9)
        if len(a) + len(b) <= (5 if size == 8 else 6):
            return size, a, b
    return 7, a[:3], b[:3]

def render_lucky(cv, s, acc):
    r, z = s["r"], s["zh"]
    header(cv, "LUCKY", acc, s["date"])
    rows = (16, 36, 56)
    for i, y in enumerate(rows):
        if z:
            blit(cv, z["labels"][i], L, y - 3, LABEL2)
        else:
            draw_smooth(cv, LUCKY[i][0], L, y, 7, LABEL2, 0.15)
    name, _, rgb = COLOURS[r["colour"]]
    cv.dot(70.5, rows[0] + 3.5, 5.0, rgb)
    if z:
        blit(cv, z["colour"], 79, rows[0] - 4, LABEL)
    else:
        draw_smooth(cv, name, 79, rows[0], 8, LABEL, 0.15)
    draw_smooth(cv, str(r["number"]), 78, rows[1] - 5, 16, acc, 0.17)
    m = r["match"]
    zodiac(cv, m, 70.5, rows[2] + 3.5, 11.0, SIGNS[m][4], 1.5)
    if z:
        blit(cv, z["match"], 79, rows[2] - 4, LABEL)
    else:
        draw_smooth(cv, SIGNS[m][1], 79, rows[2], fit_size(SIGNS[m][1], X1 - 79, (8, 7)), LABEL, 0.15)
    bottom(cv, s)

def render_tomorrow(cv, s, acc):
    t, z = s["t"], s["zh"]
    header(cv, "TOMORROW", acc, s["tdate"])
    stars(cv, t["overall"], CX - 31, 19, 5.6, 14, acc)
    if z:
        cblit(cv, z["mood"], CX, 27, LABEL)
    else:
        csmooth(cv, MOODS[t["overall"] - 1][0], 30, 8, LABEL, 0.16)
    for i, n in enumerate(t["cats"]):                        # label, a star and the number of stars
        x, y = L + (i % 2) * 60, 50 + (i // 2) * 13
        if z:
            blit(cv, z["cats"][i], x, y - 8, LABEL2)
            w = z["cats"][i][0]
        else:
            draw_smooth(cv, CATS[i][0], x, y - 3, 7, LABEL2, 0.15)
            w = smooth_width(CATS[i][0], 7)
        star(cv, x + w + 6, y, 3.6, acc)
        draw_smooth(cv, str(n), x + w + 12, y - 3, 7, LABEL, 0.16)
    bottom(cv, s)

DRAW = {"today": render_today, "detail": render_detail, "message": render_message, "lucky": render_lucky,
        "tomorrow": render_tomorrow}

def render(s):
    cv = Canvas()
    DRAW[s["screen"]](cv, s, SIGNS[s["sign"]][4])
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNrNWMuqHUUU/ZczzqB2vSu/EjKoV/9ECIQ8hCgBwZkg0YFICCI4ELkS/BhNYv7CvXdVd1cfb2J3O7HJae7KruquVfu1qh9cQF7uPrj88ejx5e49kHfuXcRw"
    "Xe78b6BNZoQF8ghDjueefP/+ncufvz4/R77kdpV4gl6fbP/z1vh5GbmoM+S/OEU+0gunRmG21u3ga1jtBsqcYDPY54/PPQLdfvI3n50ir+Ytj6M1JLlCXa7Y"
    "nufzKWiqPx32N5/0PGxhWaANeFW6BSAr9ECYIznxYO077INNgzGlNOEvtH2kq/BP0pPpqvzT4+By2zL+CWU94vmbA56/2uNpA2EL5bRxtZ7MCH0MIyxQRmdG"
    "Yf0CgWImqw6B4wmKZmhaLgmZufQENa9Y7SL/2y+7yZuZPkMVEdQFem1C80FbooiFQqGVw5RlFos1uuzUCkFkyOzdzK4WeXHnXrgug91u9nr+zbe7yWMOjM6s"
    "IAZ3qSSMX2HSAgkhpdauJmGDsMJZTplS0dULAUdet7JIM/cC+lcAn98hb6vtbQV7Hc/N0K0w7kWlkAs7yb99/mIveUfMo1zYFkrlbkWaNWVKzQTjXLX0xUk0"
    "ZzNkdiskazliNQN03OjzuGZf7D7y3785KXIiroBrVXeIFGCMaW3f4j6g40TovUAmCnt2EAeCNWGASXrjOe4dwSoLDFadqhggBdQA8Q0eFhh5IwzXvD3kf3p9"
    "oNpHt8BpURfc57PU0YOU0jKUIUghcS+gBYLP2atENBq0rcTPJc17SVeHsrYnV55rCz1VBww6KhA2mCKzjpohFRfjAGdGHqy7GsxxF/nfn3yCvNrCFLYPynaA"
    "HhcCQ0XgItyg9C0rU+t8vkNRDEEs5g3KSnzmyiiFJj66w1VBlE0gYIzjlU/1+XdPnu0M+1bN4gyzkM656pxpEAQAsgeuUiFn0dqzZrbZakyJiD/iQylA3Zvi"
    "tz0Kp9PsFVKvXyELqrpaO/vZOsDCCkMUv4/805eHcl6ZTS3RztsGOQ3QBXO7UshUO9mt2aBFBW9m6HDZpVcpSGytVnLoBos76LNK0XLUaAycjAEQVbPKQCEZ"
    "s+kuaUITTmj7dy+/2kkeIjp3VSaA6+8HLFJpVWEzn/IcjVJZrHJrcAaAaBEmhs4D1aSE8cGPgh5RrfOlLulSmkVbrqxx2mBXVIbUS1ogbUudEn3NkmHW9rCH"
    "/Puvnx7y/JrVMrZev4gc/K8yF/+JOrwPqFGX/qRavZ9hCXaGNBiDXg5WVsYj3MwdIL+I3pxO5Pz7b747Qh6U8ZzGoqYqY8rBQM+9pKjUY8luvaBiMXe2KOhW"
    "ibGu85yoyfsaY/WmD76yXkHrUgzJyWWwMLqvKoqgUffnK32xk/yrVwf7PDA9aVzyOVFT4nijppaNdz4uqtPhippDjJ2s1toGrZmAQQ3Wj4RMrwbQdLEzNR1t"
    "OeoZRswtgKDdqmcj7ouB4jr0lD/FmNY1j5D/6+b1fvIQR5GTK1JPYtWkYwcqvPx6bVXjx4zJ59FaMwcRq2KsH5PYnI7X3qaxus0vkq4ktb43emqumg+5O8h/"
    "ePTzAc87WHI+k65i3dZEmxceIxKLfR+salkkt4816EpVbN2LPAhy/Iut8DEr6sWUWqdw2YNav+QYVIDU6Es4kfMfHn9+JOxXVUNBMJU8d1SLYVlLoSJOWcAF"
    "3FvXziraFJs5UPoSszdJy6TTHMnOhmQDLCljC41dIKmnXgKQPIoHOeslJB8x6GuOh8k/xHUq+o759scvaQ/U1R5cT7kd886XOpnRLvncvWBV9Wb+pLbPW78F"
    "hLJ8ISvmFvseDHL77cd/5AvHv2NWwTc/HNocalzr8Zayv9Jdz8fOfuaej6GonKrQdsEY4nzrGKZEt/mLWfUuBLr1wKlUeOjWKgpWyNiUQoskPkT1T1+csHqD"
    "TbKLsnCnNuf9i2eHNkcOXwMBRTwe1/H1fETXybuCp9ilePrMx3tdNdcTwAhHbH3VLCIiiamcrSm99euJPxAsOAeJz1swCmdF87ENN4xndcRaldDrFT5/fD+L"
    "NT0cJJXg7Qz7Nufhw78B9IZCUQ=="
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE_DAY = datetime.date(2026, 12, 2)

def _app(sign="leo", lang="zh", text="glyphs", day=SAMPLE_DAY):
    """An app on a fake clock and a fixed day. text: "glyphs" (the preview table), a text object, or None."""
    c, d, o = FakeClock(), [day], {"sign": sign, "lang": lang}
    a = App(today=lambda: d[0], mono=c, text=preview_text() if text == "glyphs" else text,
            options=lambda: dict(o), persist=False)
    return a, c, d, o

def previews(text=None):
    text = text or preview_text()
    a, c, _, _ = _app("leo", "zh", text)
    c.t += 20
    one = a.snapshot()
    a, c, _, _ = _app("scorpio", "en")
    a.on_key("F9"); c.t += 20
    two = a.snapshot()
    a, c, _, _ = _app("leo", "zh", text)
    a.on_key("F9"); a.on_key("F9"); c.t += 20
    three = a.snapshot()
    return [("1_today.png", one), ("2_detail.png", two), ("3_message.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else 7 px."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    day0 = SAMPLE_DAY.toordinal()
    check("enough openers and advice", (len(OPENERS) >= 40, len(ADVICE) >= 40), (True, True))
    drawable = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?")
    bad = [e for e, _ in OPENERS + ADVICE + MOODS + CATS + LUCKY if set(e) - drawable]
    check("English uses only what the typeface draws", bad, [])
    bad = [z for _, z in OPENERS + ADVICE if len(z) > 18 or any(ord(ch) < 0x2E80 for ch in z)]
    check("Chinese lines are short and all full-width", bad, [])
    check("no phrase twice", (len({e for e, _ in OPENERS + ADVICE}), len({z for _, z in OPENERS + ADVICE})),
          (len(OPENERS) + len(ADVICE),) * 2)
    for i in range(len(OPENERS)):
        for k in range(len(ADVICE)):
            size, a, b = en_message({"opener": i, "advice": k})
            if len(a) + len(b) > 6 or any(smooth_width(ln, size) > R - L + 1 for ln in a + b):
                check("English message %d/%d fits" % (i, k), False, True)
    box = Zh(BoxText())
    long_ = [z for _, z in OPENERS + ADVICE if len(wrap_px(lambda t: box.text.width(t, TEXT_PX), z, R - L + 1, 9)) > 2]
    check("Chinese parts fit two lines", long_, [])
    check("wrap: Chinese anywhere", wrap_px(lambda t: len(t) * 10, "一二三四五", 30, 9), ["一二三", "四五"])
    check("wrap: English at spaces", wrap_px(lambda t: len(t) * 5, "AB CD EF", 25, 9), ["AB CD", "EF"])
    check("same day, same sign: same reading", reading(4, day0), reading(4, day0))
    rs = [reading(s, d) for s in range(12) for d in range(day0, day0 + 400)]
    check("values in range", all(1 <= r["overall"] <= 5 and all(1 <= c <= 5 for c in r["cats"]) and 1 <= r["number"] <= 99
                                 and 0 <= r["colour"] < len(COLOURS) for r in rs), True)
    check("best match is another sign", [s for s in range(12) for d in range(day0, day0 + 60)
                                         if reading(s, d)["match"] == s], [])
    check("every star count and colour turns up", ({r["overall"] for r in rs}, len({r["colour"] for r in rs})),
          ({1, 2, 3, 4, 5}, len(COLOURS)))
    check("signs differ on the same day", len({reading(s, day0)["opener"] for s in range(12)}), 12)
    check("and their stars too", len({tuple(reading(s, day0)["cats"]) for s in range(12)}) >= 8, True)
    for s in range(12):
        ops = [reading(s, d)["opener"] for d in range(day0, day0 + len(OPENERS))]
        pairs = [(reading(s, d)["opener"], reading(s, d)["advice"]) for d in range(day0, day0 + 730)]
        if len(set(ops)) != len(OPENERS) or len(set(pairs)) != 730:
            check("sign %d: no repeated message for weeks" % s, False, True)
    check("tomorrow is another reading", reading(0, day0) != reading(0, day0 + 1), True)
    a, c, d, o = _app("leo", "en", None)
    a.zh.ready = True                                          # as if there were no Chinese font
    v = a.snapshot()
    check("my sign, today, English", (v["sign"], v["screen"], v["mine"], v["zh"], v["date"], v["tdate"]),
          (4, "today", True, None, "WED DEC 2", "DEC 3"))
    check("the reading shown is the day's", (v["r"], v["t"]), (reading(4, day0), reading(4, day0 + 1)))
    screens = []
    for _ in range(6):
        screens.append(a.snapshot()["screen"]); a.on_key("F9")
    check("INS walks the screens and wraps", screens, list(SCREENS) + ["today"])
    a.on_key("F10")
    check("INS+> peeks at the next sign", (a.snapshot()["sign"], a.snapshot()["mine"]), (5, False))
    for _ in range(10):
        a.on_key("F10")
    check("round the zodiac", a.snapshot()["sign"], 3)
    a.on_key("F10")
    check("back on my sign by going round", (a.snapshot()["sign"], a.snapshot()["mine"]), (4, True))
    a.on_key("F10"); a.on_key("F9"); a.on_key("F11")
    check("INS+ENTER: my sign, today", (a.snapshot()["sign"], a.snapshot()["screen"]), (4, "today"))
    a.on_key("F10"); a.on_key("F9")
    c.t += BACK_S + 1
    check("after a while without keys it comes home", (a.snapshot()["sign"], a.snapshot()["screen"]), (4, "today"))
    d[0] = SAMPLE_DAY + datetime.timedelta(days=1)
    check("a new day, a new reading", (a.snapshot()["r"], a.snapshot()["date"]), (reading(4, day0 + 1), "THU DEC 3"))
    o["sign"] = "pisces"
    check("an option change waits for the next read", a.snapshot()["sign"], 4)
    c.t += OPT_S
    check("then my sign is the new one", a.snapshot()["sign"], 11)
    o.update(sign="ophiuchus", lang="klingon")
    c.t += OPT_S
    check("unknown options fall back", (a.snapshot()["sign"], a.lang), (0, "zh"))
    check("defaults without options", (App(persist=False, text=None).sign, App(persist=False).lang), (0, "zh"))
    def broken():
        raise OSError("disk")
    check("a failing option file is survived", App(options=broken, persist=False, text=None).snapshot()["sign"], 0)
    check("zh without a Chinese font shows English", (a.snapshot()["zh"], a.lang), (None, "zh"))
    b, cb, _, _ = _app("virgo", "zh", BoxText())
    for _ in SCREENS:
        check("Chinese parts for " + SCREENS[b.screen], b.snapshot()["zh"] is not None, True); b.on_key("F9")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    e, ce, _, _ = _app("virgo", "zh", Broken())
    e.on_key("F9"); e.on_key("F9")
    check("a failing GDI falls back to English", (e.snapshot()["zh"], e.zh.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("hint fits", smooth_width(hint_text({}), 7) <= R - L + 1, True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11",
                                                    "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    g = preview_text()
    previews(g)
    check("the glyph table covers the previews", sorted(g.missing), [])
    snaps = [p for _, p in previews()]
    for lang, text in (("zh", "glyphs"), ("en", None), ("zh", BoxText())):
        for sg in range(12):
            f, cf, _, _ = _app(SIGN_KEYS[sg], lang, text)
            f.zh.ready = True
            for k in range(len(SCREENS)):
                snaps.append(f.snapshot()); f.on_key("F9")
            cf.t += 30
            snaps.append(f.snapshot())
            f.on_key("F10"); cf.t += 30
            snaps.append(f.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s %s" % (sn["screen"], SIGN_KEYS[sn["sign"]]), False, True)
                break
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("horoscope sim:", "ok" if ok else "FAILED")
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
