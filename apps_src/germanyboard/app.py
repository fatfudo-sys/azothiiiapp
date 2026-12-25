"""ROG AZOTH II Deutschland Board (German life dashboard).

Four cards that take turns on the keyboard screen: the DWD pollen index of one region, the civil protection warnings
(BBK NINA) of one district, the day-ahead electricity exchange price for Germany, and the calendar week with the next
public holiday of one federal state. Screen text is German. It is not a warning system: for your safety use the
official NINA app and follow the authorities.
Keys: hold INS (only INS chords are used, no ordinary key is ever taken):
  INS or INS+RIGHT next card   INS+LEFT previous   INS+ENTER stop / resume rotating   INS+DOWN more on this card
  INS+ESC quit. F8-F12 are not used and stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: Deutscher Wetterdienst open data (opendata.dwd.de, pollen index, every 3 hours); Bundesamt fuer
Bevoelkerungsschutz und Katastrophenhilfe (warnung.bund.de, every 5 minutes, only with a region key); aWATTar
(api.awattar.de, EPEX Spot day-ahead prices, at most 6 requests a day). Calendar week and holidays are computed here.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata
import urllib.error, urllib.request, zlib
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
APP = "germanyboard"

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
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}     # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+DOWN": "F16",
            "INS+UP": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
OPTIONS = {"pollen_region": 50, "ars": "", "state": "BE", "rotate": 15,
           "show_pollen": True, "show_warn": True, "show_price": True, "show_cal": True}
CARDS = ("pollen", "warn", "price", "cal")
ROTATE = (0, 10, 15, 20, 30)
HOLD_S, HINT_S = 30, 5                      # a card chosen with the keys stays at least this long; key hint time
POLLEN_URL = "https://opendata.dwd.de/climate_environment/health/alerts/s31fg.json"
NINA_URL = "https://warnung.bund.de/api31/dashboard/%s.json"
PRICE_URL = "https://api.awattar.de/v1/marketdata?start=%d&end=%d"
POLLEN_S, WARN_S = 3 * 3600, 300
POLLEN_OLD_S, WARN_OLD_S = 36 * 3600, 20 * 60
PRICE_PER_DAY, PRICE_GAP_S = 6, 3600        # aWATTar: never more than this many requests a day, at least this far apart
WEEKDAYS = ("MO", "DI", "MI", "DO", "FR", "SA", "SO")
FAR = 4102444800                            # 2100-01-01: a later time from a server is nonsense
NO_TITLE = "Meldung ohne Titel"

# DWD pollen regions: the partregion id, or the region id where a region has no parts
REGIONS = {
    11: "Inseln und Marschen", 12: "Geest SH/Hamburg", 20: "Meckl.-Vorpommern", 31: "West-Niedersachsen",
    32: "Ost-Niedersachsen", 41: "NRW-Tiefland", 42: "Ostwestfalen", 43: "NRW-Mittelgebirge",
    50: "Berlin/Brandenburg", 61: "Tiefland Sa.-Anhalt", 62: "Harz", 71: "Tiefland Thüringen",
    72: "Bergland Thüringen", 81: "Tiefland Sachsen", 82: "Bergland Sachsen", 91: "Nordhessen",
    92: "Rhein-Main", 101: "Rhein/Pfalz/Mosel", 102: "Bergland Rh.-Pfalz", 103: "Saarland",
    111: "Oberrhein/Neckar", 112: "Neckar/Oberschwaben", 113: "Bergland Ba-Wü", 121: "Allgäu/Oberbayern",
    122: "Donauniederungen", 123: "Nordbayern", 124: "Mainfranken"}
POLLEN = (("Hasel", "Hasel"), ("Erle", "Erle"), ("Esche", "Esche"), ("Birke", "Birke"),
          ("Graeser", "Gräser"), ("Roggen", "Roggen"), ("Beifuss", "Beifuss"), ("Ambrosia", "Ambrosia"))
STATES = {"BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen",
          "HH": "Hamburg", "HE": "Hessen", "MV": "Meckl.-Vorpommern", "NI": "Niedersachsen",
          "NW": "Nordrhein-Westfalen", "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen",
          "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein", "TH": "Thüringen"}
# CAP severity -> (German word, colour, rank)
SEVERITY = {"extreme": ("EXTREM", SYS_PURPLE, 4), "severe": ("SCHWER", SYS_RED, 3),
            "moderate": ("MÄSSIG", SYS_ORANGE, 2), "minor": ("GERING", SYS_YELLOW, 1)}
UNKNOWN_SEVERITY = ("HINWEIS", GRAY1, 0)
ACCENTS = {"pollen": SYS_GREEN, "warn": SYS_ORANGE, "price": SYS_YELLOW, "cal": SYS_CYAN}
TITLES = {"pollen": "POLLEN", "warn": "WARNUNG", "price": "STROM", "cal": "KALENDER"}

# ---------------------------------------------------------------- holidays and calendar week (computed, no network)
def easter(year):
    """Easter Sunday of the Gregorian calendar."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return datetime.date(year, month, day + 1)

def holidays(year, state):
    """[(date, name, only_in_parts)] of the public holidays of a federal state, in date order."""
    D, e = datetime.date, easter(year)
    at = lambda days: e + datetime.timedelta(days)
    out = [(D(year, 1, 1), "Neujahr", False), (at(-2), "Karfreitag", False), (at(1), "Ostermontag", False),
           (D(year, 5, 1), "Tag der Arbeit", False), (at(39), "Christi Himmelfahrt", False),
           (at(50), "Pfingstmontag", False), (D(year, 10, 3), "Tag der Einheit", False),
           (D(year, 12, 25), "1. Weihnachtstag", False), (D(year, 12, 26), "2. Weihnachtstag", False)]
    def add(states, date, name, parts=False):
        if state in states.split():
            out.append((date, name, parts))
    add("BW BY ST", D(year, 1, 6), "Heilige Drei Könige")
    if year >= 2019:
        add("BE", D(year, 3, 8), "Frauentag")
        add("TH", D(year, 9, 20), "Weltkindertag")
    if year >= 2023:
        add("MV", D(year, 3, 8), "Frauentag")
    add("BB", at(0), "Ostersonntag")
    add("BB", at(49), "Pfingstsonntag")
    add("BW BY HE NW RP SL", at(60), "Fronleichnam")
    add("SL", D(year, 8, 15), "Mariä Himmelfahrt")
    add("BY", D(year, 8, 15), "Mariä Himmelfahrt", True)
    add("BB MV SN ST TH" + (" HB HH NI SH" if year >= 2018 else ""), D(year, 10, 31), "Reformationstag")
    add("BW BY NW RP SL", D(year, 11, 1), "Allerheiligen")
    nov23 = D(year, 11, 23)                                   # the Wednesday before 23 November
    add("SN", nov23 - datetime.timedelta((nov23.weekday() - 2) % 7 or 7), "Buß- und Bettag")
    if year == 2028:
        add("BE", D(2028, 6, 17), "17. Juni (einmalig)")      # once, by Berlin law
    return sorted(out)

def next_holidays(today, state, n):
    found = [h for y in (today.year, today.year + 1) for h in holidays(y, state) if h[0] >= today]
    return found[:n]

def day_word(days):
    return "HEUTE" if days == 0 else "MORGEN" if days == 1 else "IN %d TAGEN" % days

def short_date(d):
    return "%s %02d.%02d." % (WEEKDAYS[d.weekday()], d.day, d.month)

# ---------------------------------------------------------------- reading the answers
def fetch_json(url, timeout=15, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-germanyboard/1.0 (keyboard screen app)",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("response too large")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return json.loads(text)

def clean(v, limit=200):
    return " ".join(v.split())[:limit] if isinstance(v, str) else ""

def pollen_level(v):
    """"2-3" -> 2.5, "0" -> 0.0; anything else (the DWD writes "-1" for no value) -> None."""
    parts = v.split("-") if isinstance(v, str) else []
    if not 1 <= len(parts) <= 2 or not all(p in ("0", "1", "2", "3") for p in parts):
        return None
    return sum(map(int, parts)) / len(parts)

def parse_pollen(j):
    """-> {"issued": "YYYY-MM-DD", "regions": {"50": {pollen key: [today, tomorrow, day after]}}}"""
    regions = {}
    for c in j["content"]:
        rid = c.get("partregion_id")
        if not isinstance(rid, int) or rid <= 0:
            rid = c.get("region_id")
        pl = c.get("Pollen")
        if isinstance(rid, int) and isinstance(pl, dict):
            regions[str(rid)] = {k: [pollen_level((pl.get(k) or {}).get(d)) for d in ("today", "tomorrow", "dayafter_to")]
                                 for k, _ in POLLEN}
    issued = str(j.get("last_update", ""))[:10]
    datetime.date.fromisoformat(issued)
    if not regions:
        raise ValueError("no regions")
    return {"issued": issued, "regions": regions}

def iso_time(v):
    """ISO 8601 with offset -> epoch seconds, or 0."""
    try:
        d = datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        t = int(d.timestamp()) if d.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        return 0
    return t if 0 < t < FAR else 0                            # localtime() on Windows fails on a year 1 or year 9999

def obj(v):
    return v if isinstance(v, dict) else {}

def parse_warnings(j, now):
    """The dashboard list -> warnings, the most severe and newest first. Raises when it is not the expected list."""
    if not isinstance(j, list):
        raise ValueError("not a list")
    out = []
    for w in j:                                               # all of them: the worst one may come last
        if not isinstance(w, dict):
            continue
        end = iso_time(w.get("expires"))
        if end and end < now:
            continue
        data = obj(obj(w.get("payload")).get("data"))          # an odd part never drops a warning that is in force
        title = clean(obj(w.get("i18nTitle")).get("de")) or clean(data.get("headline"))
        sev = clean(data.get("severity"), 20).lower()
        out.append({"id": clean(w.get("id"), 100), "title": title or NO_TITLE,
                    "sev": sev if sev in SEVERITY else "", "cancel": clean(data.get("msgType"), 20).lower() == "cancel",
                    "provider": clean(data.get("provider"), 20), "sent": iso_time(w.get("sent"))})
    if not out and not all(isinstance(w, dict) for w in j):
        raise ValueError("no readable warning")               # an unknown format must not read as "no warnings"
    out.sort(key=lambda w: (not w["cancel"], SEVERITY.get(w["sev"], UNKNOWN_SEVERITY)[2], w["sent"]), reverse=True)
    return out[:50]

def district_key(s):
    """A Regionalschluessel or Gemeindeschluessel of 8-12 digits -> the district key NINA answers for, or ""."""
    s = "".join(ch for ch in str(s) if ch not in " -.")
    if not (8 <= len(s) <= 12 and all(ch in "0123456789" for ch in s) and 1 <= int(s[:2]) <= 16):
        return ""
    return s[:5] + "0000000"

def parse_price(j):
    """aWATTar -> [[start s, end s, EUR/MWh]] in time order."""
    out = []
    for r in j["data"]:
        if str(r.get("unit", "")).lower() != "eur/mwh":
            raise ValueError("unknown unit")
        a, b, p = r["start_timestamp"] // 1000, r["end_timestamp"] // 1000, r["marketprice"]
        # times outside 2000..2099 or longer than a day would make hourly() run for ever or break localtime()
        if 946684800 <= a < FAR and 0 < b - a <= 86400 and isinstance(p, (int, float)) and abs(p) < 1e6:
            out.append([int(a), int(b), float(p)])
    if not out:
        raise ValueError("no prices")
    return sorted(out)[:400]

def hourly(rows):
    """[(hour start, ct/kWh)]: entries shorter than an hour (15-minute market) are averaged by their length."""
    acc = {}
    for a, b, p in rows:
        t = a
        while t < b:
            h = t - t % 3600
            step = min(b, h + 3600) - t
            s = acc.setdefault(h, [0.0, 0])
            s[0] += p * step
            s[1] += step
            t += step
    return [(h, s / n / 10.0) for h, (s, n) in sorted(acc.items())]

def ct(v):
    """ct/kWh with one decimal and a German comma."""
    s = "%.1f" % v
    return ("0.0" if s == "-0.0" else s).replace(".", ",")

def error_word(e):
    if isinstance(e, urllib.error.HTTPError):
        return "HTTP %d" % e.code
    if isinstance(e, (urllib.error.URLError, OSError)):
        return "OFFLINE"
    return "FORMAT"

# ---------------------------------------------------------------- fetching, politely
class Feeds:
    """The three sources. tick() asks for whatever is due; it runs on one background thread. A failure keeps the old
    data. The price has its own rule: only when data is missing, and never more than PRICE_PER_DAY a day."""
    def __init__(self, fetch=fetch_json, localtime=time.localtime, mktime=time.mktime, price=None):
        self.fetch, self.localtime, self.mktime = fetch, localtime, mktime
        self.lock = threading.Lock()
        blank = lambda: {"data": None, "at": 0.0, "tried": 0.0, "err": "", "fails": 0}
        self.blank = blank
        self.pollen, self.warn, self.price, self.ars = blank(), blank(), blank(), ""
        self.day, self.count, self.ver = "", 0, 0             # price requests made on this day
        self.restore(price or {})
    def restore(self, c):
        try:
            rows = [[int(a), int(b), float(p)] for a, b, p in c.get("rows", [])]
            self.price.update(data=rows or None, at=float(c.get("at", 0)), tried=float(c.get("tried", 0)),
                              fails=int(c.get("fails", 0)))
            self.day, self.count = str(c.get("day", "")), int(c.get("count", 0))
        except (TypeError, ValueError, AttributeError):
            pass
    def cache(self):
        with self.lock:
            p = self.price
            return {"rows": p["data"] or [], "at": p["at"], "tried": p["tried"], "fails": p["fails"],
                    "day": self.day, "count": self.count}
    def get(self):
        with self.lock:
            return dict(self.pollen), dict(self.warn, ars=self.ars), dict(self.price)
    def due(self, s, now, every, retry, cap):
        if not s["tried"] or now < s["tried"]:
            return True
        return now - s["tried"] >= (min(cap, retry * s["fails"]) if s["fails"] else every)
    def midnight(self, now):
        t = self.localtime(now)
        return int(self.mktime((t[0], t[1], t[2], 0, 0, 0, 0, 0, -1)))
    def price_due(self, now):
        t = self.localtime(now)
        day = "%04d-%02d-%02d" % (t[0], t[1], t[2])
        if day != self.day:
            self.day, self.count = day, 0
        p, rows = self.price, self.price["data"] or []
        now_ok = any(a <= now < b for a, b, _ in rows)
        # tomorrow's prices come out in the early afternoon
        tomorrow_ok = bool(rows) and rows[-1][1] >= self.midnight(now) + 44 * 3600
        if now_ok and (t[3] < 14 or tomorrow_ok):
            return False
        if self.count >= PRICE_PER_DAY:
            return False
        gap = min(2 * PRICE_GAP_S, 300 << min(p["fails"] - 1, 6)) if p["fails"] else PRICE_GAP_S
        return not p["tried"] or now < p["tried"] or now - p["tried"] >= gap
    def run(self, s, now, url, parse):
        """One request into the state s; returns whether it may have reached the server."""
        reached = True
        try:
            d = parse(self.fetch(url))
            with self.lock:
                s.update(data=d, at=now, tried=now, err="", fails=0)
                self.ver += 1
        except Exception as e:
            # urlopen wraps what failed before the request was out (DNS, connect, TLS) in URLError; a timeout or a
            # reset while waiting for the answer comes through bare, and the server has had that request
            reached = isinstance(e, urllib.error.HTTPError) or not isinstance(e, urllib.error.URLError)
            with self.lock:
                s.update(tried=now, err=error_word(e), fails=s["fails"] + 1)
                self.ver += 1
        return reached
    def tick(self, now, ars, want):
        """want: the cards switched on."""
        with self.lock:
            if ars != self.ars:                               # another district: its warnings are not these
                self.ars, self.warn = ars, self.blank()
                self.ver += 1
            warn = self.warn
        if "pollen" in want and self.due(self.pollen, now, POLLEN_S, 300, 3600):
            self.run(self.pollen, now, POLLEN_URL, parse_pollen)
        if "warn" in want and ars and self.due(warn, now, WARN_S, 60, 600):
            self.run(warn, now, NINA_URL % ars, lambda j: parse_warnings(j, now))
        if "price" in want and self.price_due(now):
            start = self.midnight(now)
            if self.run(self.price, now, PRICE_URL % (start * 1000, (start + 48 * 3600) * 1000), parse_price):
                with self.lock:
                    self.count += 1                           # requests that never left this PC do not count

# ---------------------------------------------------------------- text (kit typeface; umlauts through Windows GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_°▲▼")
TRANSLIT = {ord(k): v for k, v in {"Ä": "AE", "Ö": "OE", "Ü": "UE", "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                                   "ẞ": "SS", "–": "-", "—": "-", ";": ",", "„": "'", "“": "'", "”": "'", '"': "'",
                                   "‘": "'", "’": "'", "‚": "'", "…": "..", "·": "-", "|": "/", "*": " ",
                                   "[": "(", "]": ")"}.items()}
PX = {7: 10, 8: 11, 9: 13}                   # kit capital height -> GDI font height of about the same look

def ascii_de(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(TRANSLIT)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def utf16_len(s):
    """The length Windows wants: a character outside the first 65536 takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black), read back as rows of coverage digits 0-f."""
    WB, HB = 256, 24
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
    def _size(self, s, px):
        if px not in self.fonts:                              # semibold, DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz
    def width(self, s, px):
        return self._size(s, px).cx
    def raster(self, s, px):
        sz = self._size(s, px)
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish drawing before reading
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused
        return None

def break_lines(text, fits, maxlines):
    """Words into at most maxlines lines (a long compound word is cut); ".." marks text that did not fit."""
    words, lines, cur = text.split(), [], ""
    while words:
        w = words.pop(0)
        cand = (cur + " " + w) if cur else w
        if fits(cand):
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ""
            words.insert(0, w)
        else:
            n = len(w)
            while n > 1 and not fits(w[:n]):
                n -= 1
            lines.append(w[:n])
            if w[n:]:
                words.insert(0, w[n:])
        if len(lines) == maxlines:
            break
    if cur and len(lines) < maxlines:
        lines.append(cur)
    elif (words or cur) and lines:
        last = lines[-1]
        while last and not fits(last + ".."):
            last = last[:-1]
        lines[-1] = last.rstrip() + ".."
    return lines

class Text:
    """Turns German strings into drawable items: ("S", text, size) in the kit typeface, or ("R", width, rows, px)
    drawn by Windows for letters the kit typeface does not have. gdi=False: never Windows (previews).
    Results are kept: snapshot() asks many times a second."""
    def __init__(self, gdi=None):
        self.gdi, self.ready, self.cache = gdi or None, gdi is not None, {}
    def engine(self):
        if not self.ready:
            self.gdi, self.ready = windows_text(), True
        return self.gdi
    def fail(self):
        self.gdi, self.cache = None, {}
    def keep(self, key, make):
        if key not in self.cache:
            if len(self.cache) > 1500:                        # 50 long warnings fit: less would redraw them all
                self.cache.clear()
            self.cache[key] = make()
        return self.cache[key]
    def raster(self, s, px):
        return self.keep(("r", s, px), lambda: ("R",) + self.gdi.raster(s, px) + (px,))
    def wants_windows(self, s):
        return any(ord(c) > 127 and c.isalpha() for c in s) and self.engine() is not None
    def item(self, s, size, width=R - L + 1):
        """One line in capitals, cut to `width`."""
        return self.keep(("i", s, size, width), lambda: self._item(s, size, width))
    def _item(self, s, size, width):
        if self.wants_windows(s):
            try:
                px = PX[size]
                return self.raster(break_lines(s.upper(), lambda t: self.gdi.width(t, px) <= width, 1)[0], px)
            except Exception:
                self.fail()
        a = ascii_de(s)
        if smooth_width(a, size) > width:
            while a and smooth_width(a + "..", size) > width:
                a = a[:-1]
            a = a.rstrip() + ".."
        return ("S", a, size)
    def fit(self, s, sizes, width=R - L + 1):
        """One line at the first of `sizes` at which it is not cut."""
        for size in sizes[:-1]:
            try:
                w = self.gdi.width(s.upper(), PX[size]) if self.wants_windows(s) else smooth_width(ascii_de(s), size)
            except Exception:
                self.fail()
                w = smooth_width(ascii_de(s), size)
            if w <= width:
                return self.item(s, size, width)
        return self.item(s, sizes[-1], width)
    def block(self, s, width=R - L + 1):
        """A headline as lines: mixed case through Windows, else capitals in the kit typeface."""
        return self.keep(("b", s, width), lambda: self._block(s, width))
    def _block(self, s, width):
        if self.engine():
            try:
                lines = break_lines(s, lambda t: self.gdi.width(t, PX[7]) <= width, 12)
                return [self.raster(ln, PX[7]) for ln in lines]
            except Exception:
                self.fail()
        return [("S", ln, 7) for ln in break_lines(ascii_de(s), lambda t: smooth_width(t, 7) <= width, 12)]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, localtime=time.localtime, mktime=time.mktime, fetch=fetch_json,
                 options=None, gdi=None):
        self.persist, self.now, self.localtime = persist, now, localtime
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.s = load_settings({"paused": False, "card": "pollen", "price": {}}) if persist else \
            {"paused": False, "card": "pollen", "price": {}}
        self.feeds = Feeds(fetch, localtime, mktime, self.s["price"])
        self.text = Text(gdi)
        self.stopping, self.wake = threading.Event(), threading.Event()
        self.opt, self.opt_at = dict(OPTIONS), -1e18
        t = now()
        self.card = self.s["card"] if self.s["card"] in CARDS else "pollen"
        self.switch_at, self.manual_until, self.hint_until = t, 0.0, t + HINT_S
        self.more, self.seen, self.saved_price = 0, set(), self.price_mark()
        self.reload(t)
    def price_mark(self):
        """Changes when a price request was made or counted."""
        return self.feeds.price["tried"], self.feeds.count
    def reload(self, now):
        o = self.options()
        if o["pollen_region"] not in REGIONS:
            o["pollen_region"] = OPTIONS["pollen_region"]
        o["state"] = o["state"].strip().upper()
        if o["state"] not in STATES:
            o["state"] = OPTIONS["state"]
        if o["rotate"] not in ROTATE:
            o["rotate"] = OPTIONS["rotate"]
        o["key"] = district_key(o["ars"])
        if o != self.opt:
            self.wake.set()
        self.opt, self.opt_at = o, now
        if self.card not in self.cards():
            self.card, self.more = self.cards()[0], 0
    def cards(self):
        return [c for c in CARDS if self.opt["show_" + c]] or ["cal"]
    def rotation(self):
        """The cards that take turns on their own: a warning card without a key has nothing to show."""
        return [c for c in self.cards() if c != "warn" or self.opt["ars"].strip()] or self.cards()
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def _run(self):
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                self.feeds.tick(self.now(), self.opt["key"], self.cards())
            except Exception:                                  # never let the thread die: the next round tries again
                pass
            self.wake.wait(20)
    def stop(self):
        self.stopping.set()
        self.wake.set()
        self.save()
    def save(self):
        if self.persist:
            self.s.update(card=self.card, price=self.feeds.cache())
            save_settings(self.s)
    def step(self, order, by):
        if self.card in order:
            self.card = order[(order.index(self.card) + by) % len(order)]
        else:
            every = list(CARDS)
            i = every.index(self.card)
            self.card = next((c for c in (every[(i + by * n) % 4] for n in range(1, 5)) if c in order), order[0])
        self.more = 0
    def on_key(self, key):
        now = self.now()
        self.hint_until = now + HINT_S
        self.switch_at, self.manual_until = now, now + HOLD_S
        if key == "F13":
            self.step(self.cards(), 1)
        elif key == "F14":
            self.step(self.cards(), -1)
        elif key == "F15":
            self.s["paused"] = not self.s["paused"]
            if not self.s["paused"]:
                self.manual_until = 0.0
        elif key == "F16":
            self.more += 1
        self.save()
    def rotate(self, now):
        every = self.opt["rotate"]
        if now < self.switch_at:                               # the clock was set back
            self.switch_at, self.manual_until = now, 0.0
        if every and not self.s["paused"] and now >= self.manual_until and now - self.switch_at >= every:
            self.step(self.rotation(), 1)
            self.switch_at = now
    def alert(self, now, warn):
        """A new severe or extreme warning brings its card to the front once."""
        new = [w for w in warn["data"] or [] if w["id"] not in self.seen]
        self.seen.update(w["id"] for w in new)
        if any(not w["cancel"] and SEVERITY.get(w["sev"], UNKNOWN_SEVERITY)[2] >= 3 for w in new) \
                and "warn" in self.cards() and not self.s["paused"] and now >= self.manual_until:
            self.card, self.more, self.switch_at = "warn", 0, now
    # ------------------------------------------------------------ what each card shows
    def msg(self, a, b=""):
        """The two lines of a state screen."""
        return (self.text.item(a, 8), self.text.item(b, 7) if b else None)
    def view_pollen(self, now, today, src):
        reg, day = self.opt["pollen_region"], self.more % 3
        v = {"foot": self.text.item(REGIONS[reg], 7), "tag": ("HEUTE", "MORGEN", "+2 TAGE")[day], "rows": None}
        d = src["data"]
        if d is None:
            return dict(v, msg=self.wait_words(src))
        offset = max(0, (today - datetime.date.fromisoformat(d["issued"])).days)     # "today" counts from the issue
        region = d["regions"].get(str(reg))
        if region is None:
            return dict(v, msg=self.msg("Keine Daten", "Region fehlt"))
        if offset + day > 2:
            old = now - src["at"] > POLLEN_OLD_S or offset > 2
            return dict(v, msg=self.msg("Veraltet" if old else "Noch keine", "Prognose"))
        rows = [(self.text.item(name, 7, 54), region[key][offset + day]) for key, name in POLLEN]
        return dict(v, rows=rows, msg=None, old=bool(src["err"]) and now - src["at"] > POLLEN_OLD_S)
    def wait_words(self, src):
        return self.msg("Keine Daten", src["err"]) if src["err"] else self.msg("Lade Daten")
    def view_warn(self, now, src):
        key = self.opt["key"]
        v = {"tag": "", "kind": "msg", "foot": self.text.item("Quelle: BBK NINA", 7),
             "safety": (self.text.item("Für Ihre Sicherheit:", 7), self.text.item("Amtliche NINA-App", 8))}
        if not self.opt["ars"].strip():
            return dict(v, msg=self.msg("Schlüssel fehlt", "im Store eintragen"))
        if not key:
            return dict(v, msg=self.msg("Schlüssel falsch", "8 bis 12 Ziffern"))
        if src["ars"] == key and src["data"] is None and src["err"] == "HTTP 404":
            return dict(v, msg=self.msg("Kreis unbekannt", "Schlüssel prüfen"))     # NINA's answer for no such district
        if src["ars"] != key or src["data"] is None:
            return dict(v, msg=self.wait_words(src) if src["ars"] == key else self.msg("Lade Daten"))
        old = now - src["at"] > WARN_OLD_S
        t = self.localtime(src["at"])
        stamp = "STAND %02d:%02d" % (t[3], t[4])
        items = src["data"]
        if not items:
            if old:                                            # stale: never claim there is nothing
                return dict(v, msg=self.msg("Veraltet", stamp))
            return dict(v, kind="none", msg=self.msg("Keine Meldung", stamp))
        pages = []                                             # INS+DOWN: on through the headline, then the next warning
        for n, w in enumerate(items):
            # a headline with no letter the kit can draw (and no Windows) would otherwise leave no page at all
            lines = self.text.block(w["title"]) or self.text.block(NO_TITLE)
            pages += [(n, lines[k:k + 4], k + 4 < len(lines)) for k in range(0, len(lines), 4)]
        i, lines, more = pages[self.more % len(pages)]
        w = items[i]
        word, color, _ = SEVERITY.get(w["sev"], UNKNOWN_SEVERITY)
        if w["cancel"]:
            word, color = "AUFGEHOBEN", GRAY1
        sent = ""
        if w["sent"]:
            s = self.localtime(w["sent"])
            sent = "%02d.%02d. %02d:%02d" % (s[2], s[1], s[3], s[4])
        who = stamp + " VERALTET" if old else "BBK NINA " + ascii_de(w["provider"])
        tag = "%d/%d%s" % (i + 1, len(items), " ▼" if more else "")
        return dict(v, kind="warn", tag=tag, level=self.text.item(word, 7, 66), color=color,
                    sent=sent, lines=lines, foot=self.text.item(who, 7), old=old,
                    safety=(self.text.item("Sicherheit: NINA-App", 7),))
    def view_price(self, now, today, src):
        v = {"tag": "", "foot": self.text.item("ohne Steuern u. Abg.", 7), "bars": None}
        hours = hourly(src["data"] or [])
        this = int(now) - int(now) % 3600
        ahead = [(h, p) for h, p in hours if h >= this]
        if not ahead or ahead[0][0] != this:
            return dict(v, msg=self.wait_words(src) if src["err"] or src["data"] is None
                        else self.msg("Kein Preis", "für jetzt"))
        hour = lambda h: self.localtime(h)[3]
        def when(h):
            t = self.localtime(h)
            days = (datetime.date(t[0], t[1], t[2]) - today).days
            day = "HEUTE" if days == 0 else "MORGEN" if days == 1 else WEEKDAYS[(today.weekday() + days) % 7]
            return "%s %02d-%02d" % (day, t[3], (t[3] + 1) % 24)
        cheap = sorted(ahead, key=lambda x: (x[1], x[0]))[:3]
        v.update(tag=self.text.item("Börse", 7, 36), msg=None)
        if self.more % 2:
            return dict(v, title=self.text.item("Günstigste Stunden", 7), list=[(when(h), ct(p)) for h, p in cheap])
        shown = ahead[:24]
        best = min(shown, key=lambda x: (x[1], x[0]))
        low = {h for h, _ in sorted(shown, key=lambda x: (x[1], x[0]))[:3]}
        return dict(v, price=ct(ahead[0][1]), negative=ahead[0][1] < 0,
                    now="JETZT %02d-%02d" % (hour(this), (hour(this) + 1) % 24),
                    best=self.best_line(when(best[0]), ct(best[1])),
                    bars=[(round(p, 1), h == this, h in low, hour(h)) for h, p in shown])
    def best_line(self, when, price):
        """The cheapest hour with its day; the leading word goes when a long day and price do not fit."""
        line = "MIN %s: %s" % (when, price)
        return line if smooth_width(line, 7) <= R - L + 1 else line[4:]
    def view_cal(self, today):
        state = self.opt["state"]
        v = {"tag": "", "foot": self.text.item(STATES[state], 7), "msg": None}
        found = next_holidays(today, state, 6)
        if self.more % 2:
            rows = [(short_date(d) + (" (TEILS)" if parts else ""), self.text.fit(n, (8, 7))) for d, n, parts in found[:3]]
            return dict(v, list=rows)
        date, name, parts = found[0]
        days = (date - today).days
        label = "Heute ist Feiertag" if days == 0 else "Nächster Feiertag"
        if days == 0:
            sub = "DANACH: " + short_date(found[1][0])
        else:
            sub = "%s - %s" % (short_date(date), day_word(days))
        if parts:
            label = "Nur teilweise frei"
        return dict(v, week="KW %d" % today.isocalendar()[1], date=short_date(today), year=str(today.year),
                    label=self.text.item(label, 7), name=self.text.fit(name, (9, 8, 7)), sub=sub, today=days == 0)
    def snapshot(self):
        now = self.now()
        if now - self.opt_at >= 5 or now < self.opt_at:
            self.reload(now)
        pollen, warn, price = self.feeds.get()
        if warn["ars"] == self.opt["key"]:
            self.alert(now, warn)
        self.rotate(now)
        if self.price_mark() != self.saved_price:             # keep the price (and the request count) across restarts
            self.saved_price = self.price_mark()
            self.save()
        t = self.localtime(now)
        today = datetime.date(t[0], t[1], t[2])
        card = self.card
        view = (self.view_pollen(now, today, pollen) if card == "pollen" else
                self.view_warn(now, warn) if card == "warn" else
                self.view_price(now, today, price) if card == "price" else self.view_cal(today))
        cards = self.cards()
        hint = now < self.hint_until
        return dict(view, card=card, n=len(cards), pos=cards.index(card), paused=self.s["paused"], hint=hint,
                    phase=int(now - self.hint_until + HINT_S) // 3 % 2 if hint else 0)

# ---------------------------------------------------------------- drawing
def draw_item(cv, it, x, y, color):
    """A text item with its capitals' top at y. Windows glyphs sit lower in their box than the kit's."""
    if it[0] == "S":
        draw_smooth(cv, it[1], x, y, it[2], color)
        return
    top = y - int(it[3] * 0.38 + 0.5)
    for dy, row in enumerate(it[2]):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(int(x) + dx, top + dy, color, int(ch, 16) / 15.0)

def item_width(it):
    return smooth_width(it[1], it[2]) if it[0] == "S" else it[1]

def centre(cv, it, y, color):
    draw_item(cv, it, max(L, CX - item_width(it) // 2), y, color)

def draw_header(cv, s):
    card = s["card"]
    draw_smooth(cv, TITLES[card], L, 2, 8, ACCENTS[card], 0.17)
    x = R - 1.5
    for i in range(s["n"] - 1, -1, -1):                       # one dot per card, the current one lit
        cv.dot(x, 6, 1.6, ACCENTS[card] if i == s["pos"] else GRAY3)
        x -= 5
    x = int(x)
    if s["paused"]:
        cv.rect(x - 4, 3, 2, 6, LABEL2)
        cv.rect(x - 1, 3, 2, 6, LABEL2)
        x -= 7
    tag = s["tag"]
    if tag:
        if isinstance(tag, str):
            tag = ("S", tag, 7)
        draw_item(cv, tag, x - item_width(tag), 3, LABEL2)

def level_colour(v):
    return SYS_GREEN if v <= 1 else SYS_ORANGE if v <= 2 else SYS_RED

def draw_pollen(cv, s):
    for i, (name, level) in enumerate(s["rows"]):
        x, y = L + 58 * (i // 4), 14 + 15 * (i % 4)
        draw_item(cv, name, x, y, LABEL if level else LABEL2)
        for k in range(3):                                    # three steps, half steps allowed
            cv.rect(x + k * 13, y + 10, 12, 3, GRAY5)
            fill = 0 if level is None else max(0.0, min(1.0, level - k))
            if fill:
                cv.rect(x + k * 13, y + 10, int(12 * fill + 0.5), 3, level_colour(level))
        value = "--" if level is None else ("%d" % level if level == int(level) else "%d-%d" % (level, level + 1))
        draw_smooth(cv, value, x + 40, y + 8, 7, level_colour(level) if level else GRAY2)    # beside its own bar

def sent_text(s):
    """Date and time of a warning; only the time when a long severity word leaves no room for both."""
    room = R - (L + item_width(s["level"]) + 8) - 2
    return s["sent"] if smooth_width(s["sent"], 7) <= room else s["sent"][-5:]

def draw_warn(cv, s):
    if s["kind"] != "warn":
        a, b = s["msg"]
        centre(cv, a, 24, LABEL if s["kind"] == "none" else SYS_ORANGE)
        if b:
            centre(cv, b, 39, LABEL2)
        centre(cv, s["safety"][0], 55, LABEL2)
        centre(cv, s["safety"][1], 65, LABEL)
        return
    cv.rrect(L, 11, item_width(s["level"]) + 8, 11, 5.5, s["color"])
    draw_item(cv, s["level"], L + 4, 13, BLACK)
    if s["sent"]:
        rsmooth(cv, sent_text(s), R, 13, 7, LABEL2)
    for i, ln in enumerate(s["lines"]):
        draw_item(cv, ln, L, 26 + 10 * i, LABEL)
    centre(cv, s["safety"][0], 67, SYS_ORANGE)

def price_size(s):
    """The big price stays left of "JETZT hh-hh", also with a minus sign."""
    return fit_size(s["price"], R - smooth_width(s["now"], 7) - L - 2, (18, 14, 11, 9), 0.17)

def draw_price(cv, s):
    if "list" in s:
        centre(cv, s["title"], 14, LABEL2)
        for i, (when, price) in enumerate(s["list"]):
            y = 26 + 15 * i
            cv.rrect(L - 1, y - 3, R - L + 3, 13, 4, GRAY6)
            draw_smooth(cv, when, L + 2, y, 7, LABEL)
            rsmooth(cv, price + " CT", R - 2, y, 7, SYS_GREEN, 0.17)
        return
    color = SYS_GREEN if s["negative"] else LABEL
    size = price_size(s)
    draw_smooth(cv, s["price"], L, 13, size, color, 0.17)
    rsmooth(cv, "CT/KWH", R, 13, 7, SYS_YELLOW)
    rsmooth(cv, s["now"], R, 24, 7, LABEL2)
    csmooth(cv, s["best"], 35, 7, SYS_GREEN)
    values = [b[0] for b in s["bars"]]
    top, bottom = max(values + [0.0]), min(values + [0.0])
    span = max(top - bottom, 1.0)
    y0, h = 44, 22
    zero = y0 + int(h * top / span + 0.5)
    for i, (p, current, low, hour) in enumerate(s["bars"]):
        x, nx = L + i * (R - L + 1) // 24, L + (i + 1) * (R - L + 1) // 24
        length = max(1, int(h * abs(p) / span + 0.5))
        c = LABEL if current else SYS_GREEN if low else SYS_YELLOW
        cv.rect(x, zero - length if p >= 0 else zero, nx - x - 1, length, c)     # always one dark column between bars
        if hour % 6 == 0:
            draw_smooth(cv, "%02d" % hour, min(x, R - 10), 68, 7, LABEL2)

def draw_cal(cv, s):
    if "list" in s:
        for i, (date, name) in enumerate(s["list"]):
            y = 14 + 21 * i
            draw_smooth(cv, date, L, y, 7, SYS_CYAN)
            draw_item(cv, name, L, y + 10, LABEL)
        return
    draw_smooth(cv, s["week"], L, 13, 17, LABEL, 0.17)
    rsmooth(cv, s["date"], R, 14, 7, LABEL2)
    rsmooth(cv, s["year"], R, 24, 7, GRAY1)
    cv.rrect(X0, 34, X1 - X0 + 1, 41, 5, GRAY6)
    draw_item(cv, s["label"], L + 1, 38, SYS_CYAN)
    draw_item(cv, s["name"], L + 1, 50, LABEL)
    draw_smooth(cv, s["sub"], L + 1, 64, 7, SYS_ORANGE if s["today"] else LABEL2)

def hint_text(phase):
    return "INS+ENTER HALT" if phase else "INS WEITER INS+▼ MEHR"

def render(s):
    cv = Canvas()
    draw_header(cv, s)
    card = s["card"]
    if card == "warn":
        draw_warn(cv, s)
    elif s["msg"]:
        a, b = s["msg"]
        centre(cv, a, 30, LABEL2)
        if b:
            centre(cv, b, 46, GRAY1)
    elif card == "pollen":
        draw_pollen(cv, s)
    elif card == "price":
        draw_price(cv, s)
    else:
        draw_cal(cv, s)
    if s["hint"]:
        footer(cv, hint_text(s["phase"]))
    else:
        centre(cv, s["foot"], 77, SYS_ORANGE if s.get("old") else GRAY1)
    return cv

# ---------------------------------------------------------------- samples, previews, checks
CET = 3600
def cet_local(t):
    return time.gmtime(t + CET)                               # winter time, the same on every machine

def cet_mktime(t):
    return calendar.timegm(tuple(t[:6]) + (0, 0, 0)) - CET

def cet(y, m, d, hh=0, mm=0):
    return calendar.timegm((y, m, d, hh, mm, 0, 0, 0, 0)) - CET

def sample_pollen(issued="2026-03-18"):
    def lv(a, b, c):
        return {"today": a, "tomorrow": b, "dayafter_to": c}
    pl = {"Hasel": lv("2", "1-2", "1"), "Erle": lv("2-3", "3", "2"), "Esche": lv("0-1", "1", "1-2"),
          "Birke": lv("0", "0", "0-1"), "Graeser": lv("0", "0", "0"), "Roggen": lv("0", "0", "0"),
          "Beifuss": lv("0", "0", "0"), "Ambrosia": lv("-1", "0", "0")}
    return {"last_update": issued + " 11:00 Uhr", "next_update": "", "legend": {}, "content": [
        {"region_id": 50, "partregion_id": -1, "region_name": "Brandenburg und Berlin", "partregion_name": "",
         "Pollen": pl},
        {"region_id": 90, "partregion_id": 92, "region_name": "Hessen", "partregion_name": "Rhein-Main", "Pollen": pl}]}

def sample_warning(i, sev, title, msg="Alert", sent="2026-12-25T09:40:00+01:00", provider="DWD"):
    return {"id": i, "payload": {"version": 1, "type": "ALERT", "id": i, "data": {
        "headline": title, "provider": provider, "severity": sev, "msgType": msg}},
        "i18nTitle": {"de": title}, "sent": sent}

def sample_price(day, hours=48):
    """Made-up prices for the previews and checks: EUR/MWh by hour of the day."""
    shape = (72, 65, 60, 58, 62, 80, 110, 135, 120, 85, 55, 30, 18, 12, 25, 60, 100, 150, 175, 160, 130, 110, 95, 85)
    return {"object": "list", "data": [
        {"start_timestamp": (day + i * 3600) * 1000, "end_timestamp": (day + (i + 1) * 3600) * 1000,
         "marketprice": shape[i % 24] + (i // 24) * 4.0, "unit": "Eur/MWh"} for i in range(hours)]}

class FakeClock:
    def __init__(self, t):
        self.t = t
    def __call__(self):
        return self.t

def sample_app(t, card, opts=None, answers=None):
    clock = FakeClock(t)
    day = cet_mktime(cet_local(t)[:3] + (0, 0, 0))
    ans = {"dwd": sample_pollen(), "bund": [], "awattar": sample_price(day)}
    ans.update(answers or {})
    def fetch(url):
        got = ans["dwd" if "dwd.de" in url else "bund" if "bund.de" in url else "awattar"]
        if isinstance(got, Exception):
            raise got
        return got
    o = dict(OPTIONS, **(opts or {}))
    app = App(persist=False, now=clock, localtime=cet_local, mktime=cet_mktime, fetch=fetch,
              options=lambda: dict(o), gdi=False)
    app.card, app.hint_until = card if card in app.cards() else app.cards()[0], t - 1
    app.clock, app.answers, app.opts = clock, ans, o
    app.feeds.tick(t, app.opt["key"], app.cards())
    return app

def previews():
    a = sample_app(cet(2026, 3, 18, 12, 20), "pollen")
    b = sample_app(cet(2026, 3, 18, 10, 20), "price")
    c = sample_app(cet(2026, 11, 14, 10, 0), "cal", {"state": "SN"})
    return [("1_pollen.png", a.snapshot()), ("2_strom.png", b.snapshot()), ("3_kalender.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    drawn = []
    def draw(name, s):
        cv = render(s)
        out = any(any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]) for y in range(H) for x in range(W) if x < X0 or x > X1)
        drawn.append(name)
        check("inside x 21..139: " + name, out, False)
        fixed = [s.get("foot"), s.get("title")] + list(s.get("msg") or ()) + list(s.get("safety") or ())
        for it in fixed:
            if isinstance(it, tuple) and it[0] == "S":
                check("label not cut: " + name, (it[1], it[1].endswith("..")), (it[1], False))
        check("cheapest line fits: " + name, smooth_width(s.get("best", ""), 7) <= R - L + 1, True)
        return s
    # keys: chord-only names, F12 left alone
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E, 0x7F])
    check("quit key", QUIT_KEY, False)
    check("ins table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14",
                                                   "INS+ENTER": "F15", "INS+DOWN": "F16", "INS+ESC": "QUIT"})
    # holidays
    D = datetime.date
    check("easter", [easter(y) for y in (2025, 2026, 2027, 2038)],
          [D(2025, 4, 20), D(2026, 4, 5), D(2027, 3, 28), D(2038, 4, 25)])
    names = lambda y, st: {n: d for d, n, _ in holidays(y, st)}
    check("buss und bettag", [names(y, "SN")["Buß- und Bettag"] for y in (2022, 2026, 2027)],
          [D(2022, 11, 16), D(2026, 11, 18), D(2027, 11, 17)])
    check("SN only", "Buß- und Bettag" in names(2026, "BY"), False)
    check("BY", [names(2026, "BY").get(n) for n in ("Fronleichnam", "Allerheiligen", "Heilige Drei Könige")],
          [D(2026, 6, 4), D(2026, 11, 1), D(2026, 1, 6)])
    check("counts 2026", {s: len(holidays(2026, s)) for s in ("BE", "BW", "BY", "BB", "HH", "NW", "SN", "TH", "SL")},
          {"BE": 10, "BW": 12, "BY": 13, "BB": 12, "HH": 10, "NW": 11, "SN": 11, "TH": 11, "SL": 12})
    check("BE one-off", D(2028, 6, 17) in [h[0] for h in holidays(2028, "BE")], True)
    check("over the year end", next_holidays(D(2026, 12, 27), "BE", 1)[0][:2], (D(2027, 1, 1), "Neujahr"))
    check("KW 53", sample_app(cet(2027, 1, 1, 9), "cal").snapshot()["week"], "KW 53")
    # parsing
    check("levels", [pollen_level(v) for v in ("0", "1-2", "3", "-1", "x", None)], [0.0, 1.5, 3.0, None, None, None])
    p = parse_pollen(sample_pollen())
    check("pollen", (p["issued"], sorted(p["regions"])), ("2026-03-18", ["50", "92"]))
    check("pollen values", p["regions"]["50"]["Erle"], [2.5, 3.0, 2.0])
    check("district", [district_key(v) for v in ("09162000", "091620000000", "11 000 000 0000", "123", "99162000", "")],
          ["091620000000", "091620000000", "110000000000", "", "", ""])
    now = cet(2026, 12, 25, 10)
    w = parse_warnings([sample_warning("a", "Minor", "Frost"), sample_warning("b", "Severe", "Glätte"),
                        sample_warning("c", "Extreme", "Ende", "Cancel")], now)
    check("warning order", [x["id"] for x in w], ["b", "a", "c"])
    check("no warnings", parse_warnings([], now), [])
    for bad in ({"error": 1}, ["x"]):
        try:
            parse_warnings(bad, now)
            check("bad warnings", "accepted", bad)
        except ValueError:
            pass
    check("quarter hours", hourly([[0, 900, 100.0], [900, 1800, 200.0], [1800, 3600, 300.0]]), [(0, 22.5)])
    check("ct", (ct(84.0 / 10), ct(-0.04), ct(-1.25)), ("8,4", "0,0", "-1,2"))
    check("ascii", ascii_de("Gräser – „Buß“; Ärger"), "GRAESER - 'BUSS', AERGER")
    check("long word", break_lines("abcdefghij", lambda t: len(t) <= 4, 3), ["abcd", "efgh", "ij"])
    check("cut", break_lines("aaaa bbbb cccc", lambda t: len(t) <= 6, 2), ["aaaa", "bbbb.."])
    # an odd part of a warning never turns it into "no warnings"; the worst one may be last in a long list
    odd = {"expires": "2030-01-01T00:00:00+01:00", "i18nTitle": "Evakuierung", "payload": {"data": {"severity": "Extreme"}}}
    check("odd warning kept", [(x["title"], x["sev"]) for x in parse_warnings([odd], now)], [(NO_TITLE, "extreme")])
    check("odd payload kept", len(parse_warnings([dict(odd, payload="x")], now)), 1)
    many = [sample_warning(str(i), "Minor", "Frost") for i in range(60)] + [sample_warning("s", "Extreme", "Flut")]
    got = parse_warnings(many, now)
    check("worst of many", (got[0]["id"], len(got)), ("s", 50))
    s = draw("no letters", sample_app(now, "warn", {"ars": "09162000"}, {"bund": [
        sample_warning("a", "Minor", "\u0422\u0440\u0435\u0432\u043e\u0433\u0430")]}).snapshot())
    check("headline without letters", " ".join(ln[1] for ln in s["lines"]), NO_TITLE.upper())
    check("zero and endless dates", [iso_time(v) for v in ("0001-01-01T00:00:00+00:00", "9999-12-31T00:00:00+00:00")], [0, 0])
    # prices with impossible times are left out: hourly() runs on the screen loop
    def row(a, b):
        return {"start_timestamp": a * 1000, "end_timestamp": b * 1000, "marketprice": -5.0, "unit": "Eur/MWh"}
    check("impossible times", parse_price({"data": [row(now, now + 3600), row(0, 10 ** 10), row(now, now + 10 ** 7),
                                                    row(10 ** 20, 10 ** 20 + 3600)]}), [[now, now + 3600, -5.0]])
    # the request counter also counts a request that was sent and then timed out or was cut off
    for exc in (TimeoutError("timed out"), ConnectionResetError("reset")):
        sent = []
        def slow(url):
            sent.append(url)
            raise exc
        f = Feeds(slow, cet_local, cet_mktime)
        for minute in range(0, 24 * 60):
            f.tick(cet(2026, 3, 18) + minute * 60, "", ["price"])
        check("unanswered requests count", (len(sent), f.count), (PRICE_PER_DAY, PRICE_PER_DAY))
    # Windows drawing: lengths in UTF-16 units, the drawing finished before the bits are read
    log = []
    class Gdi:
        def __getattr__(self, name):
            def call(*args):
                log.append((name, args[-1] if name == "TextOutW" else args[2] if name == "GetTextExtentPoint32W" else 0))
                return 1
            return call
    g = GdiText.__new__(GdiText)
    mem = (ctypes.c_ubyte * (GdiText.WB * GdiText.HB * 4))()
    g.g, g.fonts, g.dc, g.buf, g.bits = Gdi(), {}, 0, mem, ctypes.c_void_p(ctypes.addressof(mem))
    g.raster("a\U0001F600b", 10)
    check("gdi calls", [c for c in log if c[0] in ("GetTextExtentPoint32W", "TextOutW", "GdiFlush")],
          [("GetTextExtentPoint32W", 4), ("TextOutW", 4), ("GdiFlush", 0)])
    # a price with a minus sign stays left of the hour; a cancelled warning keeps its whole word beside the time
    for v in (-124.0, -1240.0, 244.0, 1880.0):
        x = sample_app(cet(2026, 3, 18, 0, 10), "price", answers={"awattar": {"data": [
            dict(row(cet(2026, 3, 18), cet(2026, 3, 18, 1)), marketprice=v)]}})
        s = draw("big price %d" % v, x.snapshot())
        check("price beside the hour %d" % v,
              L + smooth_width(s["price"], price_size(s), 0.17) < R - smooth_width(s["now"], 7), True)
    s = draw("cancelled", sample_app(now, "warn", {"ars": "09162000"},
                                     {"bund": [sample_warning("c", "Severe", "Entwarnung", "Cancel")]}).snapshot())
    check("cancelled word", (s["level"][1], sent_text(s)), ("AUFGEHOBEN", "09:40"))
    check("time beside the word", L + item_width(s["level"]) + 8 < R - smooth_width(sent_text(s), 7), True)
    # pollen card: days, the issue date and old data
    a = sample_app(cet(2026, 3, 18, 12), "pollen")
    s = draw("pollen", a.snapshot())
    check("pollen today", [r[1] for r in s["rows"]][:3], [2.0, 2.5, 0.5])
    check("umlaut fallback", s["rows"][4][0][1], "GRAESER")
    a.on_key("F16")
    check("pollen tomorrow", draw("pollen 2", a.snapshot())["rows"][0][1], 1.5)
    a.clock.t, a.more, a.s["paused"] = cet(2026, 3, 19, 8), 0, True
    check("yesterday's file", draw("pollen y", a.snapshot())["rows"][0][1], 1.5)
    a.clock.t = cet(2026, 3, 25, 8)
    check("old file", draw("pollen old", a.snapshot())["msg"][0][1], "VERALTET")
    off = OSError("x")
    s = draw("pollen offline", sample_app(now, "pollen", answers={"dwd": off}).snapshot())
    check("offline", [m[1] for m in s["msg"]], ["KEINE DATEN", "OFFLINE"])
    s = draw("pollen format", sample_app(now, "pollen", answers={"dwd": {"x": 1}}).snapshot())
    check("format", [m[1] for m in s["msg"]], ["KEINE DATEN", "FORMAT"])
    # warning card
    s = draw("warn unset", sample_app(now, "warn").snapshot())
    check("unset", s["msg"][0][1], "SCHLUESSEL FEHLT")
    s = draw("warn bad", sample_app(now, "warn", {"ars": "12"}).snapshot())
    check("bad key", s["msg"][0][1], "SCHLUESSEL FALSCH")
    a = sample_app(now, "warn", {"ars": "09162000"})
    s = draw("warn none", a.snapshot())
    check("none", (s["kind"], s["msg"][0][1]), ("none", "KEINE MELDUNG"))
    a.answers["bund"] = off
    a.clock.t += WARN_OLD_S + 1
    a.feeds.tick(a.clock.t, a.opt["key"], a.cards())
    a.card, a.s["paused"] = "warn", True
    check("stale is not 'none'", draw("warn stale", a.snapshot())["msg"][0][1], "VERALTET")
    long = "Amtliche WARNUNG vor markantem Wetter mit Schneeverwehungen und Überschwemmungsgefahr im Landkreis München"
    a = sample_app(now, "pollen", {"ars": "09162000"},
                   {"bund": [sample_warning("b", "Severe", long), sample_warning("a", "Minor", "Frost")]})
    s = draw("warn new", a.snapshot())
    check("severe comes first", (s["card"], s["tag"], s["level"][1], len(s["lines"])), ("warn", "1/2 ▼", "SCHWER", 4))
    a.on_key("F16")
    s2 = draw("warn page 2", a.snapshot())
    check("rest of the headline", s2["tag"], "1/2")
    check("nothing lost", " ".join(ln[1] for ln in s["lines"] + s2["lines"]).replace(" ", ""), ascii_de(long).replace(" ", ""))
    a.on_key("F16")
    check("next warning", draw("warn 2", a.snapshot())["tag"], "2/2")
    a.on_key("F13")
    check("only once", a.snapshot()["card"], "price")
    # the shapes the services sent on 25.12.2026, cut down and reworded
    real = {"name": "Pollenflug", "sender": "DWD", "legend": {"id1": "0"}, "next_update": "2026-12-25 11:00 Uhr",
            "last_update": "2026-12-24 11:00 Uhr", "content": [
                {"region_id": 10, "partregion_id": 11, "region_name": "A", "partregion_name": "B",
                 "Pollen": {k: {"today": "0", "tomorrow": "0-1", "dayafter_to": "0"} for k, _ in POLLEN}},
                {"region_id": 20, "partregion_id": -1, "region_name": "C", "partregion_name": "",
                 "Pollen": {k: {"today": "0", "tomorrow": "0", "dayafter_to": "0"} for k, _ in POLLEN}}]}
    a = sample_app(cet(2026, 12, 25, 6), "pollen", {"pollen_region": 11}, {"dwd": real})
    s = draw("yesterday's issue", a.snapshot())
    check("real pollen", (s["tag"], [r[1] for r in s["rows"]][:2]), ("HEUTE", [0.5, 0.5]))
    a.on_key("F16")
    a.on_key("F16")
    check("no third day yet", draw("pollen +2", a.snapshot())["msg"][0][1], "NOCH KEINE")
    check("region without parts", sorted(parse_pollen(real)["regions"]), ["11", "20"])
    def dash(i, provider, sev, title, sent, expires):
        return {"id": i, "payload": {"version": 23, "type": "ALERT", "id": i, "hash": "0", "data": {
            "headline": title, "provider": provider, "severity": sev, "urgency": "Immediate", "msgType": "Alert",
            "area": {"type": "ZGEM", "data": "1,2+3"}, "valid": True}}, "i18nTitle": {"de": title, "en": "x"},
            "sent": sent, "onset": sent, "expires": expires, "effective": sent}
    w = parse_warnings([dash("lhp.1", "LHP", "Unknown", "Vorwarnung", "2026-12-24T12:39:01+01:00",
                             "2026-12-25T12:00:00+01:00"),
                        dash("dwd.1", "DWD", "Moderate", "Dauerregen", "2026-12-23T13:59:00+01:00",
                             "2026-12-26T00:00:00+01:00")], cet(2026, 12, 25, 6))
    check("real dashboard", [(x["provider"], x["sev"], x["sent"]) for x in w],
          [("DWD", "moderate", cet(2026, 12, 23, 13, 59)), ("LHP", "", cet(2026, 12, 24, 12, 39) + 1)])
    gone = urllib.error.HTTPError("u", 404, "not found", None, None)
    s = draw("no such district", sample_app(now, "warn", {"ars": "16999000"}, {"bund": gone}).snapshot())
    check("404 is the key", [m[1] for m in s["msg"]], ["KREIS UNBEKANNT", "SCHLUESSEL PRUEFEN"])
    j = {"object": "list", "url": "/de/v1/marketdata", "data": [
        {"start_timestamp": 1798153200000, "end_timestamp": 1798156800000, "marketprice": 117.37, "unit": "Eur/MWh"}]}
    check("real price", hourly(parse_price(j)), [(cet(2026, 12, 25), 11.737)])
    # price card
    day = cet(2026, 3, 18)
    a = sample_app(day + 13 * 3600 + 1200, "price")
    s = draw("price", a.snapshot())
    check("price now", (s["price"], s["now"], s["best"]), ("1,2", "JETZT 13-14", "MIN HEUTE 13-14: 1,2"))
    a.on_key("F16")
    check("cheapest", draw("price list", a.snapshot())["list"][:2], [("HEUTE 13-14", "1,2"), ("MORGEN 13-14", "1,6")])
    neg = {"data": [{"start_timestamp": day * 1000, "end_timestamp": (day + 3600) * 1000, "marketprice": -12.0,
                     "unit": "Eur/MWh"}]}
    check("negative", draw("price neg", sample_app(day + 60, "price", answers={"awattar": neg}).snapshot())["price"], "-1,2")
    # at most a few requests a day: today only, tomorrow never appears
    calls = []
    def fetch(url):
        calls.append(url)
        return sample_price(day, 24)
    f = Feeds(fetch, cet_local, cet_mktime)
    for minute in range(0, 24 * 60, 5):
        f.tick(day + minute * 60, "", ["price"])
    check("price requests a day", len(calls), PRICE_PER_DAY)
    f = Feeds(lambda url: sample_price(day), cet_local, cet_mktime)
    for minute in range(0, 24 * 60, 5):
        f.tick(day + minute * 60, "", ["price"])
    check("complete data: one request", f.count, 1)
    g = Feeds(None, cet_local, cet_mktime, f.cache())
    check("cache kept", (g.count, g.price_due(day + 15 * 3600)), (1, False))
    def refuse(url):
        raise urllib.error.URLError("offline")
    f = Feeds(refuse, cet_local, cet_mktime)
    for minute in range(0, 6 * 60):
        f.tick(day + minute * 60, "", ["price"])
    check("offline does not use up the day", f.count, 0)
    calls = []
    def http_error(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 429, "slow down", None, None)
    f = Feeds(http_error, cet_local, cet_mktime)
    for minute in range(0, 24 * 60):
        f.tick(day + minute * 60, "", ["price"])
    check("refused: still only a few a day", (len(calls), f.price["err"]), (PRICE_PER_DAY, "HTTP 429"))
    # calendar card
    a = sample_app(cet(2026, 12, 25, 10), "cal")
    s = draw("cal today", a.snapshot())
    check("today holiday", (s["today"], s["sub"], s["name"][1]), (True, "DANACH: SA 26.12.", "1. WEIHNACHTSTAG"))
    a.on_key("F16")
    check("holiday list", [d for d, _ in draw("cal list", a.snapshot())["list"]], ["FR 25.12.", "SA 26.12.", "FR 01.01."])
    for st in STATES:
        for d in (D(2026, 1, 1), D(2026, 3, 9), D(2026, 8, 1), D(2026, 11, 17)):
            x = sample_app(cet(d.year, d.month, d.day, 12), "cal", {"state": st})
            draw("cal " + st, x.snapshot())
    plain = Text(False)
    for st in STATES:
        for y in (2026, 2028):
            for _, n, _parts in holidays(y, st):
                check("name uncut " + n, plain.fit(n, (9, 8, 7))[1], ascii_de(n))
    for label in ("Heute ist Feiertag", "Nächster Feiertag", "Nur teilweise frei"):
        check("label uncut", plain.item(label, 7)[1], ascii_de(label))
    a = sample_app(cet(2026, 8, 10, 9), "cal", {"state": "BY"})
    check("partly", draw("cal partly", a.snapshot())["label"][1], "NUR TEILWEISE FREI")
    class Boxes:                                               # stands in for Windows: one block per letter
        def width(self, s, px):
            return len(s) * px // 2
        def raster(self, s, px):
            return self.width(s, px), ("f" * self.width(s, px),) * 4
    a = sample_app(now, "warn", {"ars": "09162000"}, {"bund": [sample_warning("b", "Severe", long)]})
    a.text = Text(Boxes())
    a.card = "warn"
    check("windows path", draw("warn gdi", a.snapshot())["lines"][0][0], "R")
    drawn_by_windows = []
    class Counting(Boxes):
        def raster(self, s, px):
            drawn_by_windows.append(s)
            return Boxes.raster(self, s, px)
    a = sample_app(now, "warn", {"ars": "09162000"},
                   {"bund": [sample_warning(str(i), "Minor", " ".join("%d%s" % (i, w) for w in long.split()))
                             for i in range(50)]})
    a.text, a.card = Text(Counting()), "warn"
    a.snapshot()
    before = len(drawn_by_windows)
    a.snapshot()
    check("50 warnings are drawn once", len(drawn_by_windows) - before, 0)
    for reg in REGIONS:
        draw("region %d" % reg, sample_app(now, "pollen", {"pollen_region": reg}).snapshot())
    # options are clamped
    a = sample_app(now, "cal", {"pollen_region": 7, "state": "xx", "rotate": 3})
    check("clamp", (a.opt["pollen_region"], a.opt["state"], a.opt["rotate"]), (50, "BE", 15))
    a = sample_app(now, "pollen", {"show_pollen": False, "show_warn": False, "show_price": False, "show_cal": False})
    check("never empty", (a.cards(), a.snapshot()["card"]), (["cal"], "cal"))
    # rotation: every 15 s, without the unset warning card; keys hold a card; INS+ENTER stops
    a = sample_app(now, "pollen")
    seen = [a.snapshot()["card"]]
    for _ in range(3):
        a.clock.t += 15
        seen.append(a.snapshot()["card"])
    check("rotation", seen, ["pollen", "price", "cal", "pollen"])
    a.on_key("F13")
    check("next reaches warnings", a.snapshot()["card"], "warn")
    a.clock.t += HOLD_S - 1
    check("held", a.snapshot()["card"], "warn")
    a.clock.t += 2
    check("goes on", a.snapshot()["card"], "price")
    a.on_key("F14")
    a.on_key("F15")
    a.clock.t += 600
    s = draw("paused", a.snapshot())
    check("paused", (s["card"], s["paused"]), ("warn", True))
    a.on_key("F15")
    a.clock.t += 15
    check("resumed", a.snapshot()["card"], "price")
    for phase in (0, 1):
        s = draw("hint %d" % phase, dict(a.snapshot(), hint=True, phase=phase))
        check("hint fits", smooth_width(hint_text(phase), 7) <= R - L + 1, True)
    check("long cheapest line", a.best_line("MORGEN 13-14", "-123,4"), "MORGEN 13-14: -123,4")
    for card in CARDS:
        a.card = card
        s = draw("card " + card, a.snapshot())
        check("footer fits " + card, item_width(s["foot"]) <= R - L + 1, True)
    print("germanyboard sim:", "ok" if ok else "FAILED")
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
