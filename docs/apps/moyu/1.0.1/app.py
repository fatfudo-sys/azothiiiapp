"""ROG AZOTH II Off-work Countdown.

Countdown cards in Simplified Chinese for a working day in mainland China: time left until the end of the working day,
days to the weekend, to payday and to the next public holiday, and (only when a monthly salary is entered) an estimate
of what has been earned today. The cards rotate by themselves. A privacy mode shows nothing but an ordinary clock.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next card   INS+ENTER privacy mode on / off   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
No network. Hours, workdays, payday, salary and the holiday table are options on the store page. The holiday table has
to be checked against the State Council's notice for each year. Chinese text is drawn with a Windows font (GDI); where
that is not possible the cards are labelled in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, calendar, datetime, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time
import unicodedata, zlib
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
APP = "moyu"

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
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": "F14", "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

PAY_DAYS = 21.75                 # the official average number of paid days in a month, used for the estimate
OPT_EVERY = 3.0                  # the store page's options are read again this often
HINT_S = 6.0
MAX_SPAN = 40                    # longest holiday range accepted on one line, in days
DONE_KEEP = datetime.timedelta(hours=4)        # a night shift counts as "done" for this long after it ends

# Mainland China, days off and make-up workdays (+) as announced by the General Office of the State Council for
# 2026 (notice of November 2025) and 2027 (notice of November 2026).
HOLIDAYS = [
    "2026-01-01..2026-01-03 元旦", "+2026-01-04",
    "2026-02-15..2026-02-23 春节", "+2026-02-14", "+2026-02-28",
    "2026-04-04..2026-04-06 清明节",
    "2026-05-01..2026-05-05 劳动节", "+2026-05-09",
    "2026-06-19..2026-06-21 端午节",
    "2026-09-25..2026-09-27 中秋节",
    "2026-10-01..2026-10-07 国庆节", "+2026-09-20", "+2026-10-10",
    "2027-01-01..2027-01-03 元旦",
    "2027-02-05..2027-02-13 春节", "+2027-01-31", "+2027-02-14",
    "2027-04-03..2027-04-05 清明节",
    "2027-05-01..2027-05-05 劳动节", "+2027-05-08",
    "2027-06-09 端午节",
    "2027-09-15 中秋节",
    "2027-10-01..2027-10-07 国庆节", "+2027-09-26", "+2027-10-09",
]
DEFAULTS = {"start": "09:00", "end": "18:00", "workdays": "12345", "payday": 10, "payrule": "before", "salary": 0,
            "secs": 8, "holidays": HOLIDAYS}

# ---------------------------------------------------------------- options
_DATE = r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
_DASHES = r"[\u2010-\u2015\u2212\u301c-]+"                      # hyphen, the dashes, minus, wave dash
_SEP = r"(?:\.\.+|~+|至|到|" + _DASHES + r")"                        # between the two ends of a range
# the name may follow without a space, as is usual in Chinese, but then it cannot start with a digit
LINE = re.compile(r"^(\+?)\s*" + _DATE + r"(?:\s*" + _SEP + r"\s*" + _DATE + r")?(?:\s+(.*)|\s*([^\d\s].*))?$")
NOT_A_NAME = re.compile(_SEP + r"|\.|\d{1,4}\s*[-/.年月日号號]")      # what is left of a range that was not understood

def parse_holidays(lines):
    """Lines "2027-01-01..2027-01-03 元旦" (days off) and "+2027-02-20" (a make-up workday) ->
    ({date: name}, set of workdays, number of lines that could not be read). Empty and # lines are skipped."""
    off, work, bad = {}, set(), 0
    for raw in lines if isinstance(lines, list) else []:
        s = unicodedata.normalize("NFKC", str(raw)).strip()
        if not s or s.startswith("#"):
            continue
        m = LINE.match(s)
        name = (m.group(8) or m.group(9) or "").strip().lstrip(",:;、 ") if m else ""
        try:
            a = datetime.date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
            b = datetime.date(int(m.group(5)), int(m.group(6)), int(m.group(7))) if m.group(5) else a
        except (AttributeError, ValueError):
            bad += 1
            continue
        if b < a or (b - a).days >= MAX_SPAN or NOT_A_NAME.match(name):
            bad += 1
            continue
        name = name[:12] or "假期"
        for i in range((b - a).days + 1):
            d = a + datetime.timedelta(days=i)
            if m.group(1):
                work.add(d)
            else:
                off[d] = name
    return off, work, bad

def parse_time(text, default):
    """"09:00", "0900" or "9" -> a time of day, "24:00" being midnight; anything else gives the default."""
    s = unicodedata.normalize("NFKC", str(text)).strip()
    m = (re.match(r"^(\d{1,2})\s*[:.]\s*(\d{2})$", s) or re.match(r"^(\d{1,2}?)(\d{2})$", s)
         or re.match(r"^(\d{1,2})()$", s))
    if m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if (hour, minute) == (24, 0):
            hour = 0
        if hour < 24 and minute < 60:
            return datetime.time(hour, minute)
    return datetime.time(*map(int, default.split(":")))

def parse_days(text):
    """"12345", "1-6", "一二三四五" or "周一至周五" -> the set of ISO weekdays that are workdays (1 = Monday)."""
    s = unicodedata.normalize("NFKC", str(text))
    s = re.sub(r"星期|礼拜|禮拜|周|週", "", s)             # so that the two ends of a range touch the separator
    s = re.sub(_DASHES, "-", s)
    for i, ch in enumerate("一二三四五六日"):
        s = s.replace(ch, str(i + 1))
    s = s.replace("天", "7")
    days = set()
    for a, b in re.findall(r"([1-7])\s*(?:-|~|到|至)\s*([1-7])", s):
        days.update(range(int(a), int(b) + 1))
    days.update(int(c) for c in s if c in "1234567")
    return days or {1, 2, 3, 4, 5}

def number(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v)) if v == v else default

def clean(o):
    """The options as the app can use them; anything unreadable falls back to the default."""
    d = dict(DEFAULTS)
    d.update({k: v for k, v in o.items() if k in DEFAULTS})
    off, work, bad = parse_holidays(d["holidays"])
    secs = int(number(d["secs"], 0, 300, 8))
    return dict(start=parse_time(d["start"], "09:00"), end=parse_time(d["end"], "18:00"), days=parse_days(d["workdays"]),
                payday=int(number(d["payday"], 1, 31, 10)),
                payrule=d["payrule"] if d["payrule"] in ("before", "after", "none") else "before",
                salary=number(d["salary"], 0, 1e8, 0.0), secs=max(3, secs) if secs else 0, off=off, work=work, bad=bad)

# ---------------------------------------------------------------- the calendar
def plus(d, n):
    return d + datetime.timedelta(days=n)

def is_workday(d, c):
    if d in c["work"]:
        return True
    return d not in c["off"] and d.isoweekday() in c["days"]

def is_weekend(d, c):
    """A weekly rest day by the user's own week, unless it is a make-up workday."""
    return d.isoweekday() not in c["days"] and d not in c["work"]

def shift_of(d, c):
    a, b = datetime.datetime.combine(d, c["start"]), datetime.datetime.combine(d, c["end"])
    return a, b if b > a else b + datetime.timedelta(days=1)          # an end before the start: a night shift

def work_state(now, c):
    """("before" | "work" | "done" | "rest", start of the shift, end of the shift)."""
    today = now.date()
    for d in (plus(today, -1), today):                                # last night's shift may still be running
        if is_workday(d, c):
            a, b = shift_of(d, c)
            if a <= now < b:
                return "work", a, b
    last = plus(today, -1)
    if is_workday(last, c):                       # a night shift that ended this morning is still "done" for a while
        a, b = shift_of(last, c)
        if b.date() == today and b <= now < b + DONE_KEEP:
            return "done", a, b
    if not is_workday(today, c):
        return "rest", None, None
    a, b = shift_of(today, c)
    return ("before" if now < a else "done"), a, b

def next_day(d, test, limit=400):
    """The first day after d for which test(day) holds, or None."""
    for i in range(1, limit):
        if test(plus(d, i)):
            return plus(d, i)
    return None

def pay_date(year, month, c):
    d = datetime.date(year, month, min(c["payday"], calendar.monthrange(year, month)[1]))
    if c["payrule"] != "none":
        step = -1 if c["payrule"] == "before" else 1
        for _ in range(MAX_SPAN):
            if is_workday(d, c):
                break
            d = plus(d, step)
    return d

def next_payday(today, c):
    """The first payday on or after today (a moved one may fall in the month before or after its own)."""
    found = []
    for k in range(-1, 4):
        y, m = divmod(today.year * 12 + today.month - 1 + k, 12)
        d = pay_date(y, m + 1, c)
        if d >= today:
            found.append(d)
    return min(found) if found else None

def holiday_blocks(c):
    """Days off grouped into [first, last, name], in date order."""
    out = []
    for d in sorted(c["off"]):
        name = c["off"][d]
        if out and out[-1][2] == name and plus(out[-1][1], 1) == d:
            out[-1][1] = d
        else:
            out.append([d, d, name])
    return out

def next_holiday(today, c):
    return next((b for b in holiday_blocks(c) if b[1] >= today), None)

def has_makeups(year, c):
    return any(d.year == year for d in c["work"])

def day_share(now, c):
    """The share (0..1) of today's working hours that has passed; 0 on a day without work. Breaks are not left out."""
    st, a, b = work_state(now, c)
    if st == "work":
        return (now - a).total_seconds() / (b - a).total_seconds()
    return 1.0 if st == "done" else 0.0

def earned_today(now, c):
    return c["salary"] / PAY_DAYS * day_share(now, c)

def md(d):
    return "%d月%d日" % (d.month, d.day)

def wd(d):
    return "周" + "一二三四五六日"[d.weekday()]

def md_en(d):
    return "%s %d %s" % (("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")[d.weekday()], d.day,
                         ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")[d.month - 1])

def clock_text(seconds):
    s = max(0, int(seconds))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60)

LATIN_NAMES = (("元旦", "NEW YEAR"), ("春节", "SPRING FESTIVAL"), ("春節", "SPRING FESTIVAL"), ("清明", "QINGMING"),
               ("劳动", "LABOUR DAY"), ("勞動", "LABOUR DAY"), ("端午", "DRAGON BOAT"), ("中秋", "MID-AUTUMN"),
               ("国庆", "NATIONAL DAY"), ("國慶", "NATIONAL DAY"))

def latin_name(name):
    for zh, en in LATIN_NAMES:
        if zh in name:
            return en
    plain = unicodedata.normalize("NFKD", name).upper()
    plain = "".join(ch for ch in plain if ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -'").strip()
    return plain or "HOLIDAY"

# ---------------------------------------------------------------- Chinese text (GDI)
def units(s):
    """The length GDI wants: UTF-16 units, so an emoji counts as two."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English labels."""
    WB, HB = 256, 48
    def __init__(self):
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
                                                                 ctypes.POINTER(wt.SIZE)]),
                              ("GdiFlush", wt.BOOL, [])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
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
        """(width, rows) of the text, `px` pixels to the em."""
        if px not in self.fonts:                       # weight 400, DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft YaHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                              # required before reading a DIB section's bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows, width = [""] * h, 0
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            width += adv
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return width, tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                  # not Windows, or GDI refused: English labels
        return None

class Words:
    """Turns a (Chinese, English) pair into something render() can draw: ("R", width, rows, px) from the Windows
    font, cut to the height of a Chinese character, or ("S", english, px) for the kit typeface."""
    def __init__(self, text=None):
        self.text, self.ready = text, text is not None
        self.cache, self.boxes = {}, {}
    def _box(self, px):
        if px not in self.boxes:
            rows = self.text.raster("国", px)[1]
            ink = [i for i, r in enumerate(rows) if r.strip("0")]
            self.boxes[px] = (ink[0], ink[-1] + 2) if ink else (0, px + 2)
        return self.boxes[px]
    def __call__(self, zh, en, px, span=""):
        """span: dates to show after the text. A line that is too long loses the end of the text, never the dates."""
        if not self.ready:
            self.text, self.ready = windows_text(), True
        if self.text is not None:
            try:
                if (zh, px, span) not in self.cache:
                    if len(self.cache) > 200:
                        self.cache.clear()
                    top, bottom = self._box(px)
                    s, tail = zh, "  " + span if span else ""
                    w, rows = self.text.raster(s + tail, px)
                    while w > R - L + 1 and len(s) > 1:          # a long name of the user's own: cut it
                        s = s[:-1]
                        w, rows = self.text.raster(s + "…" + tail, px)
                    self.cache[(zh, px, span)] = ("R", w, rows[top:bottom], px)
                return self.cache[(zh, px, span)]
            except Exception:
                self.text = None                                 # GDI failed: English from now on
        if span:
            s = en
            while len(s) > 1 and smooth_width((s if s == en else s.rstrip() + "..") + " " + span, 7, 0.16) > R - L + 1:
                s = s[:-1]                                       # 7: the smallest size item_size() goes down to
            en = (s if s == en else s.rstrip() + "..") + " " + span
        return ("S", en, px)

# ---------------------------------------------------------------- the app
CARDS = ("off", "weekend", "payday", "holiday", "money")
ACCENTS = {"off": SYS_ORANGE, "weekend": SYS_CYAN, "payday": SYS_YELLOW, "holiday": SYS_PINK, "money": SYS_GREEN,
           "clock": LABEL}

class App:
    def __init__(self, persist=True, now=datetime.datetime.now, mono=time.monotonic, options=None, text=None):
        """now: wall clock; mono: timer for rotation and hints; options(defaults) -> the store page's settings;
        text: a GdiText-like object (None: made on Windows when first needed)."""
        self.persist, self.now, self.mono = persist, now, mono
        self.get_options = options or (load_options if persist else dict)
        self.words = Words(text)
        self.raw = self.get_options(DEFAULTS)
        self.c = clean(self.raw)
        self.private = load_settings({"private": False})["private"] if persist else False
        t = mono()
        self.index, self.since, self.hint_until, self.next_opt = 0, t, t + HINT_S, t + OPT_EVERY
    def start(self):
        t = self.mono()
        self.since, self.hint_until = t, t + HINT_S
    def stop(self):
        pass
    def cards(self):
        return CARDS if self.c["salary"] > 0 else CARDS[:-1]
    def on_key(self, key):
        t = self.mono()
        if key == "F14":
            self.private = not self.private
            if self.persist:
                save_settings({"private": self.private})
            self.since, self.hint_until = t, 0.0 if self.private else t + HINT_S
        elif key == "F13" and not self.private:
            self.index, self.since, self.hint_until = (self.index + 1) % len(self.cards()), t, t + HINT_S
    def tick(self, t):
        if t >= self.next_opt:
            self.next_opt = t + OPT_EVERY
            raw = self.get_options(DEFAULTS)
            if raw != self.raw:
                self.raw, self.c = raw, clean(raw)
        n = len(self.cards())
        self.index %= n
        if self.c["secs"] and t - self.since >= self.c["secs"]:
            self.index, self.since = (self.index + 1) % n, t
    def snapshot(self):
        t, now = self.mono(), self.now()
        self.tick(t)
        hm = now.strftime("%H:%M")
        if self.private:
            day = now.date()
            date = self.words("%s 星期%s" % (md(day), "一二三四五六日"[day.weekday()]), md_en(day), 13)
            return dict(card="clock", big=("N", hm), sub=date)
        cards = self.cards()
        name = cards[self.index]
        s = getattr(self, "card_" + name)(now)
        s.update(card=name, clock=hm, dot=self.index, dots=len(cards), hint=None)
        if t < self.hint_until:
            s["hint"] = self.words("INS 换卡  +回车 隐私", "INS NEXT  +ENTER HIDE", 11)
        return s
    # ---- the cards: title, big (("N", digits) or a word), unit beside it, sub line, progress, foot line
    def card(self, title, big, sub=None, unit=None, frac=-1.0, foot=None):
        return dict(title=title, big=big, sub=sub, unit=unit, frac=frac, foot=foot)
    def card_off(self, now):
        c, w = self.c, self.words
        st, a, b = work_state(now, c)
        frac = round(day_share(now, c), 3)
        if st == "work":
            return self.card(w("距离下班", "OFF WORK IN", 13), ("N", clock_text((b - now).total_seconds() + 0.999)),
                             w("%s 下班" % b.strftime("%H:%M"), "UNTIL %s" % b.strftime("%H:%M"), 12), frac=frac,
                             foot=w("今日进度 %d%%" % int(frac * 100), "%d%% DONE" % int(frac * 100), 11))
        if st == "before":
            return self.card(w("距离上班", "WORK STARTS IN", 13), ("N", clock_text((a - now).total_seconds() + 0.999)),
                             w("%s 上班" % a.strftime("%H:%M"), "AT %s" % a.strftime("%H:%M"), 12), frac=0.0)
        if st == "done":
            return self.card(w("今日工作", "TODAY", 13), w("下班啦", "DONE", 24),
                             w("好好休息", "ENJOY YOUR EVENING", 12), frac=1.0,
                             foot=w("%s 下班" % b.strftime("%H:%M"), "ENDED %s" % b.strftime("%H:%M"), 11))
        day = now.date()
        back = next_day(day, lambda d: is_workday(d, c))
        rest = c["off"].get(day)
        return self.card(w("今天休息", "DAY OFF", 13),
                         w(rest, latin_name(rest), 22) if rest else w("休息日", "REST DAY", 24),
                         w("%s %s上班" % (md(back), wd(back)), "BACK %s" % md_en(back), 12) if back else None)
    def card_weekend(self, now):
        c, w = self.c, self.words
        st, a, _ = work_state(now, c)
        day = a.date() if st == "work" else now.date()       # a night shift belongs to the day it began
        makeup = next((plus(day, i) for i in range(15) if plus(day, i) in c["work"]
                       and plus(day, i).isoweekday() not in c["days"]), None)
        foot = w("%s(%s)补班" % (md(makeup), wd(makeup)), "MAKE-UP %s" % md_en(makeup), 11) if makeup else None
        if is_weekend(day, c):
            return self.card(w("周末", "WEEKEND", 13), w("周末啦", "WEEKEND!", 24), w("好好休息", "ENJOY", 12), foot=foot)
        if day in c["off"]:
            return self.card(w("周末", "WEEKEND", 13), w("放假中", "HOLIDAY", 24), w("好好休息", "ENJOY", 12), foot=foot)
        end = next_day(day, lambda d: is_weekend(d, c))
        if end is None:
            return self.card(w("周末", "WEEKEND", 13), w("无固定周末", "NO WEEKEND", 16), foot=foot)
        n = (end - day).days
        left = sum(is_workday(plus(day, i), c) for i in range(n))
        if st == "done" and a.date() == day:                 # today's shift, not last night's
            left -= 1
        if not foot:
            foot = w("还要上%d天班" % left, "%d WORKDAYS LEFT" % left, 11) if left > 0 else None
        return self.card(w("距离周末", "WEEKEND IN", 13), ("N", str(n)), w("%s %s" % (md(end), wd(end)), md_en(end), 12),
                         unit=w("天", "DAYS" if n != 1 else "DAY", 14), foot=foot)
    def card_payday(self, now):
        c, w = self.c, self.words
        day = now.date()
        pay = next_payday(day, c)
        if pay is None:
            return self.card(w("发薪日", "PAYDAY", 13), ("N", "--"))
        usual = datetime.date(pay.year, pay.month, min(c["payday"], calendar.monthrange(pay.year, pay.month)[1]))
        if pay != usual:
            early = c["payrule"] == "before"
            foot = w("遇休息日%s" % ("提前" if early else "顺延"), "MOVED: REST DAY", 11)
        else:
            foot = w("每月%d号" % c["payday"], "DAY %d MONTHLY" % c["payday"], 11)
        if pay == day:
            return self.card(w("发薪日", "PAYDAY", 13), w("今天发薪", "TODAY", 22), w("记得查收", "CHECK YOUR ACCOUNT", 12),
                             foot=foot)
        n = (pay - day).days
        return self.card(w("距离发薪", "PAYDAY IN", 13), ("N", str(n)), w("%s %s" % (md(pay), wd(pay)), md_en(pay), 12),
                         unit=w("天", "DAYS" if n != 1 else "DAY", 14), foot=foot)
    def card_holiday(self, now):
        c, w = self.c, self.words
        day = now.date()
        block = next_holiday(day, c)
        bad = c["bad"]                                       # lines of the list that could not be read
        warn = w("假期表有%d行无法读取" % bad, "%d BAD LINE%s IN LIST" % (bad, "S" if bad != 1 else ""), 11) if bad else None
        if block is None:
            return self.card(w("下一个假期", "HOLIDAY", 13), w("请更新假期表", "UPDATE THE LIST", 15),
                             w("在商店页填写", "IN THE STORE OPTIONS", 12), foot=warn)
        first, last, name = block
        total = (last - first).days + 1
        span = "%d/%d" % (first.month, first.day)
        if last != first:
            span += "-%d/%d" % (last.month, last.day)
        sub = w(name, latin_name(name), 12, span)
        if warn:
            foot = warn
        elif has_makeups(first.year, c):
            foot = w("共放%d天" % total, "%d DAYS OFF" % total, 11)
        else:
            foot = w("未含调休 请核对官方", "CHECK OFFICIAL LIST", 11)
        if first <= day:
            return self.card(w("放假中", "ON HOLIDAY", 13), ("N", "%d/%d" % ((day - first).days + 1, total)), sub,
                             unit=w("天", "DAY", 14), frac=((day - first).days + 1) / total, foot=foot)
        n = (first - day).days
        return self.card(w("下一个假期", "HOLIDAY", 13), ("N", str(n)), sub,
                         unit=w("天后", "DAYS" if n != 1 else "DAY", 14), foot=foot)
    def card_money(self, now):
        c, w = self.c, self.words
        st = work_state(now, c)[0]
        v = earned_today(now, c)
        sub = {"work": ("进行中", "IN PROGRESS"), "before": ("还没开工", "NOT STARTED"),
               "done": ("今日已到手", "FULL DAY"), "rest": ("今天休息", "DAY OFF")}[st]
        return self.card(w("今日已赚", "EARNED", 13),
                         ("N", "\u00a5" + ("%.2f" % v if v < 10000 else "%d" % v)), w(sub[0], sub[1], 12),
                         frac=round(day_share(now, c), 3), foot=w("月薪÷21.75天估算", "ESTIMATE", 11))

# ---------------------------------------------------------------- drawing
GLYPHS["\u00a5"] = (0.62, [[(0.00, 0.00), (0.31, 0.50), (0.62, 0.00)], [(0.31, 0.50), (0.31, 1.00)],
                           [(0.08, 0.56), (0.54, 0.56)], [(0.08, 0.78), (0.54, 0.78)]])

def blit(cv, rows, x, y, color):
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

def trimmed(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def item_size(item, max_w):
    """(width, height) in pixels of a text item inside max_w."""
    if item[0] == "R":
        return item[1], item[3]
    cap = max(7, min(item[2] - 4, 16))
    size = fit_size(item[1], max_w, tuple(range(cap, 6, -1)), 0.16)
    return min(max_w, smooth_width(item[1], size, 0.16)), size

def put(cv, item, x, y, color, align="c"):
    """A text item whose line starts at y; x is its left edge, centre or right edge (align l, c, r)."""
    w, h = item_size(item, R - L + 1)
    x0 = int(x if align == "l" else x - w / 2.0 if align == "c" else x - w + 1)
    if item[0] == "R":
        blit(cv, item[2], max(X0, x0), y, color)
    else:
        draw_smooth(cv, trimmed(item[1], R - L + 1, h, 0.16), max(X0, x0), y + max(0, (item[2] - h) // 2), h,
                    color, 0.16)

def render(s):
    cv = Canvas()
    if s["card"] == "clock":
        digits = s["big"][1]
        csmooth(cv, digits, 20, fit_size(digits, 104, (32, 30, 28), 0.14), LABEL, 0.14)
        put(cv, s["sub"], CX, 61, LABEL2)
        return cv
    accent = ACCENTS[s["card"]]
    put(cv, s["title"], L, 2, accent, "l")
    rsmooth(cv, s["clock"], R, 4, 8, LABEL2, 0.15)
    big = s["big"]
    if big[0] == "N":
        unit = s["unit"]
        uw = item_size(unit, 36)[0] + 4 if unit else 0
        size = fit_size(big[1], R - L + 1 - uw, (28, 26, 24, 22, 20, 18, 16), 0.17)
        nw = smooth_width(big[1], size, 0.17)
        x = CX - (nw + uw) // 2
        y = 21 + (28 - size) // 2
        draw_smooth(cv, big[1], x, y, size, LABEL, 0.17)
        if unit:
            put(cv, unit, x + nw + 4, y + size - (unit[3] - 2 if unit[0] == "R" else 12), LABEL2, "l")
    else:
        h = item_size(big, R - L + 1)[1]
        put(cv, big, CX, 22 + max(0, (26 - h) // 2), LABEL)
    if s["sub"]:
        put(cv, s["sub"], CX, 53, LABEL2)
    if s["frac"] >= 0:
        bar(cv, L + 6, 68, R - L - 11, 4, s["frac"], accent)
    if s["hint"]:
        put(cv, s["hint"], CX, 73, GRAY1)
    elif s["foot"]:
        put(cv, s["foot"], CX, 73, GRAY1)
    else:
        n = s["dots"]
        for i in range(n):
            cv.dot(CX - (n - 1) * 4 + i * 8, 79, 2.0 if i == s["dot"] else 1.4, accent if i == s["dot"] else GRAY3)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample screens' Chinese (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese
# without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
    "J01rjq1HMO8fJb475Pnkyf8BjEH40w=="
)

def preview_text():
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))

class FakeClock:
    def __init__(self, *when):
        self.t, self.mono = datetime.datetime(*when), 1000.0
    def now(self):
        return self.t
    def timer(self):
        return self.mono
    def add(self, seconds):
        self.t += datetime.timedelta(seconds=seconds)
        self.mono += seconds

def sample_app(clock, text=None, **opts):
    o = dict(DEFAULTS, **opts)
    a = App(persist=False, now=clock.now, mono=clock.timer, options=lambda d: dict(o), text=text)
    a.hint_until = 0.0
    return a, o

def preview_snapshots(text):
    a, _ = sample_app(FakeClock(2026, 9, 18, 15, 12, 30), text)
    one = a.snapshot()
    b, _ = sample_app(FakeClock(2026, 9, 18, 15, 12), text)
    b.index = 3
    two = b.snapshot()
    d, _ = sample_app(FakeClock(2026, 9, 18, 16, 40), text, salary=12000)
    d.index = 4
    three = d.snapshot()
    return [("1_offwork.png", one), ("2_holiday.png", two), ("3_earned.png", three)]

def previews():
    return preview_snapshots(preview_text())

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    D, T = datetime.date, datetime.datetime
    # nothing but chord-only codes, F12 left alone
    check("keys are chord-only", sorted(KEYS), [0x7C, 0x7D])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ENTER": "F14", "INS+ESC": "QUIT"})
    # the holiday lines
    off, work, bad = parse_holidays(HOLIDAYS)
    check("the built-in table is readable", bad, 0)
    check("every make-up workday is a weekend day", [d for d in work if d.isoweekday() < 6], [])
    check("no day is both", sorted(set(off) & work), [])
    off, work, bad = parse_holidays(["2027-01-01..2027-01-03 元旦", "+2027-02-20", "＋2027/3/6 补班", "# note", "",
                                     "2027.5.1～2027.5.2 劳动节", "2027-02-30 x", "2027-01-05..2027-01-01 x",
                                     "2027-01-01..2028-01-01 x", "junk", 5, "2027-06-09"])
    check("parsed days", (len(off), sorted(work), bad), (6, [D(2027, 2, 20), D(2027, 3, 6)], 5))
    check("names", (off[D(2027, 1, 2)], off[D(2027, 5, 1)], off[D(2027, 6, 9)]), ("元旦", "劳动节", "假期"))
    check("not a list", parse_holidays("x"), ({}, set(), 0))
    three = [D(2027, 1, d) for d in (1, 2, 3)]
    for sep in ("..", " - ", "-", " 到 ", "到", " —— ", "——", " -- ", " 至 ", "～", " – ", "—"):
        off, _, bad = parse_holidays(["2027-01-01%s2027-01-03 元旦" % sep])
        check("range written with %r" % sep, (sorted(off), set(off.values()), bad), (three, {"元旦"}, 0))
    off, work, bad = parse_holidays(["2027-01-01..2027-01-03元旦", "+2027-02-20补班", "2027-04-05，清明节", "2027-10-01 70周年"])
    check("name without a space", (sorted(off)[:3], sorted(work), bad), (three, [D(2027, 2, 20)], 0))
    check("names without a space", [off.get(d) for d in (D(2027, 1, 1), D(2027, 4, 5), D(2027, 10, 1))],
          ["元旦", "清明节", "70周年"])
    lines = ["2027-01-01 至 01-03 元旦", "2027-01-01 - 1月3日", "2027-01-01 - 元旦", "2027年1月1日 元旦",
             "2027-01-01..2027-01-031", "2027-01-011", "2027-01-01 .. 2027-01-35"]
    check("half-understood lines are counted, not taken", parse_holidays(lines), ({}, set(), len(lines)))
    # options
    c = clean(DEFAULTS)
    check("defaults", (c["start"], c["end"], sorted(c["days"]), c["payday"], c["payrule"], c["salary"], c["secs"]),
          (datetime.time(9), datetime.time(18), [1, 2, 3, 4, 5], 10, "before", 0.0, 8))
    x = clean(dict(start="25:00", end="x", workdays="", payday=99, payrule="?", salary=-5, secs=1, holidays=None))
    check("bad options", (x["start"], x["end"], sorted(x["days"]), x["payday"], x["payrule"], x["salary"], x["secs"],
                          x["off"]), (datetime.time(9), datetime.time(18), [1, 2, 3, 4, 5], 31, "before", 0.0, 3, {}))
    check("odd values", (clean(dict(payday=None, salary="nan", secs=0))["payday"], clean(dict(salary="nan"))["salary"],
                         clean(dict(secs=0))["secs"], clean(dict(start="8：30"))["start"]),
          (10, 0.0, 0, datetime.time(8, 30)))
    check("workdays", [sorted(parse_days(s)) for s in ("1-6", "一二三四五六", "1234567", "2,4")],
          [[1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7], [2, 4]])
    for text, want in (("周一至周五", 5), ("週一到週五", 5), ("星期一至星期五", 5), ("周一-周五", 5), ("1–5", 5),
                       ("礼拜一～礼拜五", 5), ("周一至周六", 6), ("週一——週六", 6), ("星期一至星期天", 7), ("周一至五", 5)):
        check("workdays %s" % text, sorted(parse_days(text)), list(range(1, want + 1)))
    check("times", [parse_time(t, "18:00").strftime("%H:%M") for t in
                    ("24:00", "2400", "1800", "0930", "930", "18", "9", "00:00", "24:30", "25", "6pm", "1860", "")],
          ["00:00", "00:00", "18:00", "09:30", "09:30", "18:00", "09:00", "00:00", "18:00", "18:00", "18:00", "18:00", "18:00"])
    # workdays, holidays, make-up days
    check("make-up Sunday is a workday", is_workday(D(2026, 9, 20), c), True)
    check("holiday Friday is not", is_workday(D(2026, 9, 25), c), False)
    check("a plain Saturday is not", is_workday(D(2026, 9, 19), c), False)
    six = clean(dict(workdays="123456"))
    check("six-day week works Saturday, rests on holidays",
          (is_workday(D(2026, 9, 19), six), is_workday(D(2026, 10, 3), six)), (True, False))
    # the shift
    check("before", work_state(T(2026, 9, 18, 8, 0), c)[0], "before")
    check("start is work", work_state(T(2026, 9, 18, 9, 0), c)[0], "work")
    check("end is done", work_state(T(2026, 9, 18, 18, 0), c)[0], "done")
    check("rest", work_state(T(2026, 9, 19, 12, 0), c)[0], "rest")
    night = clean(dict(start="22:00", end="06:00"))
    st = work_state(T(2026, 9, 19, 3, 0), night)
    check("night shift runs past midnight into Saturday", (st[0], st[2]), ("work", T(2026, 9, 19, 6, 0)))
    check("night shift before", work_state(T(2026, 9, 18, 12, 0), night)[0], "before")
    paid = clean(dict(start="22:00", end="06:00", salary=21750))
    check("done as a night shift ends, also into Saturday",
          [(work_state(T(2026, 9, d, h, 0), paid)[0], earned_today(T(2026, 9, d, h, 0), paid))
           for d, h in ((17, 6), (19, 6), (19, 9))], [("done", 1000.0)] * 3)
    check("until four hours later", [work_state(T(2026, 9, d, h, 0), paid)[0] for d, h in ((17, 10), (19, 10), (13, 6))],
          ["before", "rest", "rest"])
    check("a day shift is not done the next morning", work_state(T(2026, 9, 18, 0, 30), c)[0], "before")
    late = clean(dict(start="16:00", end="24:00"))
    check("an end at 24:00", [work_state(T(2026, 9, d, h, 0), late)[0] for d, h in ((18, 23), (19, 0), (19, 4))],
          ["work", "done", "rest"])

    def weekend_card(when, cfg):
        a, _ = sample_app(FakeClock(*when), **cfg)
        a.words.ready = True
        return a.card_weekend(a.now())
    nights = dict(start="22:00", end="06:00")
    s = weekend_card((2026, 9, 19, 5, 59), nights)
    check("Friday's night shift still runs: not the weekend yet", (s["big"], s["foot"][1]), (("N", "1"), "MAKE-UP SUN 20 SEP"))
    check("weekend once it ends", weekend_card((2026, 9, 19, 6, 0), nights)["big"][1], "WEEKEND!")
    s = weekend_card((2026, 9, 15, 6, 0), dict(nights, holidays=[]))
    check("last night's shift is not taken off today's count", (s["big"], s["foot"][1]), (("N", "4"), "4 WORKDAYS LEFT"))
    # unreadable lines show on the holiday card; a long name is cut, not the dates
    for text in (preview_text(), None):
        a, _ = sample_app(FakeClock(2026, 9, 18, 12, 0), text, holidays=["2027年1月1日 元旦", "2026-10-01..2026-10-07 国庆节"])
        a.words.ready = True
        s = a.card_holiday(a.now())
        check("warning on the card", s["foot"][0] == "R" or s["foot"][1] == "1 BAD LINE IN LIST", True)
    a, _ = sample_app(FakeClock(2026, 9, 18, 12, 0), holidays=["junk", "more junk"])
    a.words.ready = True
    check("and when nothing is left", a.card_holiday(a.now())["foot"], ("S", "2 BAD LINES IN LIST", 11))
    for name, days, span in (("春节", "2027-02-05..2027-02-13", "2/5-2/13"), ("国庆节", "2026-10-01..2026-10-07", "10/1-10/7"),
                             ("VERY LONG HOLIDAY", "2026-12-28..2026-12-31", "12/28-12/31")):
        a, _ = sample_app(FakeClock(2026, 9, 18, 12, 0), holidays=["%s %s" % (days, name)])
        a.words.ready = True
        item = a.card_holiday(a.now())["sub"]
        w, h = item_size(item, R - L + 1)
        check("dates kept: %s" % name, trimmed(item[1], R - L + 1, h, 0.16).endswith(" " + span), True)

    class Ruler:                                                  # 6 pixels a character, to check the Chinese cut
        def raster(self, s, px):
            self.last = s
            return 6 * len(s), ("f" * 6 * len(s),) * (px + 2)
    ruler = Ruler()
    item = Words(ruler)("超长的自定义假期名称啊啊", "X", 12, "10/1-10/7")
    check("dates kept in Chinese", (item[1] <= R - L + 1, ruler.last.endswith("…  10/1-10/7")), (True, True))
    check("half a day", day_share(T(2026, 9, 18, 13, 30), c), 0.5)
    pay = clean(dict(salary=21750))
    check("earned at half the day", earned_today(T(2026, 9, 18, 13, 30), pay), 500.0)
    check("earned after work, before work, on a rest day",
          [earned_today(T(2026, 9, d, h, 0), pay) for d, h in ((18, 20), (18, 7), (19, 12))], [1000.0, 0.0, 0.0])
    # payday
    check("pay on a workday", next_payday(D(2026, 9, 1), c), D(2026, 9, 10))
    check("Saturday payday comes early", next_payday(D(2026, 10, 1), clean(dict(payday=17))), D(2026, 10, 16))
    check("or later", next_payday(D(2026, 10, 1), clean(dict(payday=17, payrule="after"))), D(2026, 10, 19))
    check("or stays", next_payday(D(2026, 10, 1), clean(dict(payday=17, payrule="none"))), D(2026, 10, 17))
    check("31 in a short month", next_payday(D(2027, 2, 1), clean(dict(payday=31, payrule="none"))), D(2027, 2, 28))
    check("paid early across the new year", next_payday(D(2026, 12, 25), clean(dict(payday=1))), D(2026, 12, 31))
    check("after payday the next month", next_payday(D(2026, 9, 11), c), D(2026, 10, 10))
    check("December to January", next_payday(D(2026, 12, 11), c), D(2027, 1, 8))
    # holidays
    check("next holiday", next_holiday(D(2026, 9, 18), c), [D(2026, 9, 25), D(2026, 9, 27), "中秋节"])
    check("in a holiday", next_holiday(D(2026, 10, 3), c), [D(2026, 10, 1), D(2026, 10, 7), "国庆节"])
    check("over the new year", next_holiday(D(2026, 12, 25), c), [D(2027, 1, 1), D(2027, 1, 3), "元旦"])
    check("past the table", next_holiday(D(2028, 1, 1), c), None)
    check("make-up days known", [has_makeups(y, c) for y in (2026, 2027, 2028)], [True, True, False])
    check("2027: days off and make-up days", (sum(d.year == 2027 for d in c["off"]), sum(d.year == 2027 for d in c["work"])),
          (29, 5))
    check("2027 Spring Festival", (next_holiday(D(2027, 1, 4), c), is_workday(D(2027, 1, 31), c)),
          ([D(2027, 2, 5), D(2027, 2, 13), "春节"], True))
    check("latin names", [latin_name(n) for n in ("国庆节", "Company Day", "年会")], ["NATIONAL DAY", "COMPANY DAY", "HOLIDAY"])
    check("countdown text", [clock_text(v) for v in (0, 59, 3600, 9 * 3600 + 61)],
          ["0:00:00", "0:00:59", "1:00:00", "9:01:01"])
    # the app, without Windows (English labels)
    k = FakeClock(2026, 9, 18, 17, 59, 58)
    a, o = sample_app(k)
    a.words.ready = True
    s = a.snapshot()
    check("four cards without a salary", (s["card"], s["dots"], s["big"]), ("off", 4, ("N", "0:00:02")))
    seen = [s["card"]]
    for _ in range(4):
        a.on_key("F13"); seen.append(a.snapshot()["card"])
    check("INS steps through the cards", seen, ["off", "weekend", "payday", "holiday", "off"])
    k.add(7.9)
    check("no turn before the time", a.snapshot()["card"], "off")
    k.add(0.2)
    check("then it turns by itself", a.snapshot()["card"], "weekend")
    o["salary"], o["secs"] = 10000, 0
    k.add(OPT_EVERY + 0.1)
    s = a.snapshot()
    k.add(100)
    check("a salary adds a card; 0 seconds stops the turning", (s["dots"], a.snapshot()["card"]), (5, s["card"]))
    a.index = 4
    check("money card", a.snapshot()["card"], "money")
    o["salary"] = 0
    k.add(OPT_EVERY + 0.1)
    check("salary removed: the card goes too", (a.snapshot()["card"] != "money", a.snapshot()["dots"]), (True, 4))
    a.on_key("F14")
    s = a.snapshot()
    check("privacy mode is only a clock", (sorted(s), s["card"]), (["big", "card", "sub"], "clock"))
    a.on_key("F13")
    check("INS does not leave privacy mode", a.snapshot()["card"], "clock")
    a.on_key("F14")
    check("INS+ENTER leaves it", a.snapshot()["card"] != "clock", True)
    check("hint after a key", a.snapshot()["hint"] is not None, True)
    k.add(HINT_S + 0.1)
    check("the hint goes", a.snapshot()["hint"], None)
    # every card in every situation, with Chinese glyphs and with English labels, inside the safe area
    whens = [(2026, 9, 18, 7, 0), (2026, 9, 18, 12, 0), (2026, 9, 18, 19, 0), (2026, 9, 19, 12, 0), (2026, 9, 20, 10, 0),
             (2026, 10, 1, 10, 0), (2026, 9, 10, 10, 0), (2026, 12, 25, 10, 0), (2028, 3, 1, 10, 0), (2027, 1, 2, 9, 0)]
    variants = [dict(salary=12000), dict(salary=1e8, payday=17, workdays="1234567", holidays=[]),
                dict(holidays=["2026-09-25..2026-09-27 " + "Very Long Holiday", "2028-04-01 超长的自定义假期名称"])]
    def outside(sn):
        cv = render(sn)
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    wrong = []
    for text in (preview_text(), None):
        for when in whens:
            for extra in variants:
                b, _ = sample_app(FakeClock(*when), text, secs=0, **extra)
                b.words.ready = True
                for i in range(len(b.cards())):
                    b.index, b.hint_until = i, 2000.0 if i == 1 else 0.0
                    if outside(b.snapshot()):
                        wrong.append((when, i))
                b.on_key("F14")
                if outside(b.snapshot()):
                    wrong.append((when, "clock"))
    check("inside the safe area", wrong[:3], [])
    table = preview_text().t
    check("every character of the sample screens has a glyph",
          sorted(p for p in glyph_needs() if p[1] not in table.get(str(p[0]), {})), [])
    print("moyu sim:", "ok" if ok else "FAILED")
    return ok

def glyph_needs():
    """(px, char) pairs that drawing the sample screens and the key hint asks for."""
    class Spy:
        def __init__(self): self.need = set()
        def raster(self, s, px):
            self.need.update((px, ch) for ch in s)
            return 10, tuple("f" * 10 for _ in range(px + 2))
    spy = Spy()
    preview_snapshots(spy)
    b, _ = sample_app(FakeClock(2026, 9, 18, 15, 0), spy)
    b.hint_until = 2000.0
    b.snapshot()
    return spy.need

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
