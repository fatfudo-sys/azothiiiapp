"""ROG AZOTH II stock ticker -- TAIEX, 0050 and ASUS (2357): live price, best bid / ask and a K-line chart.

Price, change since the previous close, best ASK (sell price) and BID (buy price), volume in lots, and a chart of
15-minute candles (K-line) whose newest candle follows the live price. Taiwan colours: red = up, green = down.
Keys (only these are swallowed, normal typing is untouched):
  INS next symbol   INS+RIGHT / INS+LEFT next / previous symbol   INS+BACKSPACE back to 0050
  spare keys: F9 next   F10 previous   F11 0050   F12 quit
Data: the TWSE public real-time feed (mis.twse.com.tw) for price, bid / ask and volume, every 5 s while the market
is open (every minute when it is shut); Yahoo Finance chart data (unofficial, no guarantee) for the candles, every
60 s (10 minutes when shut), and for the price when TWSE does not answer. Only the ticker symbol is sent.
Informational only -- not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, ssl, struct, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request, zlib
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
APP = "stock"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): tap = next symbol, INS+RIGHT / LEFT = next / previous, INS+BACKSPACE = 0050
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": None}
# label, TWSE code, market, Yahoo symbol, is_index
SYMS = [("TAIEX", "t00", "tse", "^TWII", True), ("0050", "0050", "tse", "0050.TW", False),
        ("ASUS 2357", "2357", "tse", "2357.TW", False)]
HOME = 1                                       # 0050, where the first version started
N_CANDLES = 29                                 # 4 px each
QUOTE_S, QUOTE_SHUT_S, CANDLE_S, CANDLE_SHUT_S = 5, 60, 60, 600
UP, DOWN = SYS_RED, SYS_GREEN                  # Taiwan: red up, green down
ACCENT = SYS_BLUE
TOP, BOT = 50, 73                              # chart rows

def market_open(t):
    """Is the Taiwan stock market in its regular session (Mon-Fri 9:00-13:30 Taipei time, holidays not known)?"""
    g = time.gmtime(t + 8 * 3600)
    return g.tm_wday < 5 and 9 * 60 <= g.tm_hour * 60 + g.tm_min < 13 * 60 + 30

def _num(s):
    try:
        v = float(s)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None

def get_json(url, timeout=15):
    # TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under VERIFY_X509_STRICT.
    # Keep full chain + hostname verification, just drop that one strictness flag.
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

def parse_quote(j, last_trade, code):
    """TWSE getStockInfo JSON -> dict(price, prev, bid, ask, vol, time). `last_trade` keeps the last traded price per
    code, because z is '-' in a tick without a trade."""
    m = j["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        last_trade[code] = z
    price = last_trade.get(code) or _num(m.get("o")) or _num(m.get("y"))
    if not price:
        raise ValueError("no price")
    first = lambda k: _num((m.get(k) or "").split("_")[0])
    return dict(price=price, prev=_num(m.get("y")) or price, bid=first("b"), ask=first("a"),
                vol=int(_num(m.get("v")) or 0), time=str(m.get("t", ""))[:5])

def parse_candles(j):
    """Yahoo chart JSON -> (last N_CANDLES candles (open, high, low, close), the price from its header or None)."""
    r = j["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    cs = [(o, h, l, c) for o, h, l, c in zip(q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]
    m = r.get("meta") or {}
    price, prev = _num(m.get("regularMarketPrice")), _num(m.get("previousClose") or m.get("chartPreviousClose"))
    t = m.get("regularMarketTime")
    head = None
    if price:
        head = dict(price=price, prev=prev or price, bid=None, ask=None, vol=int(m.get("regularMarketVolume") or 0) // 1000,
                    time=time.strftime("%H:%M", time.gmtime(t + 8 * 3600)) if isinstance(t, int) else "")
    return cs[-N_CANDLES:], head

def fetch_quote(i, last_trade):
    _, code, market, _, _ = SYMS[i]
    url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=%s_%s.tw&json=1&delay=0" % (market, code)
    return parse_quote(get_json(url, 10), last_trade, code)

def fetch_candles(i):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=5d" % urllib.parse.quote(SYMS[i][3])
    return parse_candles(get_json(url))

def due(now, next_at, is_open):
    """Which requests are due for the symbol on screen: ['quote', 'candles'] in that order."""
    return [k for k in ("quote", "candles") if now >= next_at.get(k, 0.0)]

class Feed:
    """Background thread for the symbol on screen: TWSE quote and Yahoo candles, each at its own pace, slower after
    errors and while the market is shut. Data of the other symbols is kept, so switching back is instant."""
    def __init__(self, sel, clock=time.time, quote=fetch_quote, candles=fetch_candles):
        self.clock, self.quote, self.candles = clock, quote, candles
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.sel, self.err = sel, ""                           # err: the last failure while any source is failing
        self.q, self.c, self.head = {}, {}, {}                 # symbol -> (data, fetched at)
        self.next_at, self.fails, self.last_trade = {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
            self.next_at, self.fails, self.err = {}, {}, ""   # the new symbol: ask at once
        self.wake.set()
    def step(self):
        """One round: make the requests that are due. Returns how long to wait before the next round."""
        now = self.clock()
        with self.lock:
            sel, plan = self.sel, due(now, self.next_at, market_open(now))
        shut = not market_open(now)
        for job in plan:
            try:
                if job == "quote":
                    d = self.quote(sel, self.last_trade)
                else:
                    cs, head = self.candles(sel)
                with self.lock:
                    if sel != self.sel:
                        return 0.1                             # switched meanwhile: drop it, start over
                    if job == "quote":
                        self.q[sel] = (d, now)
                    else:
                        self.c[sel] = (cs, now)
                        if head:
                            self.head[sel] = (head, now)
                    self.fails[job] = 0
                    if not any(self.fails.values()):
                        self.err = ""
                    self.next_at[job] = now + ((QUOTE_SHUT_S if shut else QUOTE_S) if job == "quote" else
                                               (CANDLE_SHUT_S if shut else CANDLE_S))
            except Exception as e:
                with self.lock:
                    self.err = type(e).__name__
                    n = self.fails[job] = self.fails.get(job, 0) + 1
                    self.next_at[job] = now + min(600, 30 * n)
        return 1.0
    def _run(self):
        while True:
            self.wake.clear()
            try:
                pause = self.step()
            except Exception:
                pause = 30
            self.wake.wait(pause)
    def get(self):
        with self.lock:
            return dict(q=dict(self.q), c=dict(self.c), head=dict(self.head), err=self.err)

def fmt_price(p, is_index):
    if is_index:
        return "{:,.2f}".format(p)
    return "%.2f" % p if p < 100 else "%.1f" % p

def candle_rows(cs, price, prev):
    """Candles -> pixel rows [(high, low, open, close, up)] between TOP and BOT, and the row of the previous close
    (None when it is outside the range). The newest candle follows the live price."""
    cs = list(cs)
    if not cs:
        return [], None
    o, h, l, c = cs[-1]
    cs[-1] = (o, max(h, price), min(l, price), price)
    hi, lo = max(x[1] for x in cs), min(x[2] for x in cs)
    span = (hi - lo) or 1.0
    y = lambda v: BOT - int(round((v - lo) / span * (BOT - TOP)))
    rows = [(y(h), y(l), y(o), y(c), c >= o) for o, h, l, c in cs]
    return rows, (y(prev) if lo <= prev <= hi else None)

class App:
    def __init__(self, persist=True, saved=None, mono=time.monotonic, clock=time.time):
        self.persist, self.mono, self.clock = persist, mono, clock
        d = {"sel": HOME}
        s = saved if saved is not None else load_settings(d) if persist else d
        self.s = {"sel": s["sel"] % len(SYMS) if type(s.get("sel")) is int else HOME}
        self.feed = Feed(self.s["sel"], clock)
        self.hint_until = mono() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        i = self.s["sel"]
        if key in ("F9", "F10"):
            self.s["sel"] = (i + (1 if key == "F9" else -1)) % len(SYMS)
        elif key == "F11":
            self.s["sel"] = HOME
        if self.s["sel"] != i:
            self.feed.select(self.s["sel"])
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, data, now):
        sel = self.s["sel"]
        label, _, _, _, is_index = SYMS[sel]
        base = dict(name=label, pos=sel, index=is_index, hint=self.mono() < self.hint_until, err=data["err"])
        q, head = data["q"].get(sel), data["head"].get(sel)
        is_open = market_open(now)
        if q and head and now - q[1] > 300 and head[1] > q[1]:  # TWSE has gone quiet: Yahoo's newer price
            q = None
        got, src = (q, "TWSE") if q else (head, "YAHOO") if head else (None, "")
        if not got:
            return dict(base, wait=True)
        d, at = got
        chg = d["price"] - d["prev"]
        pct = chg / d["prev"] * 100 if d["prev"] else 0.0
        cs = data["c"].get(sel)
        rows, level = candle_rows(cs[0], d["price"], d["prev"]) if cs else ([], None)
        return dict(base, wait=False, src=src, price=fmt_price(d["price"], is_index), dir=(chg > 0) - (chg < 0),
                    chg=("%+.2f" if d["price"] < 1000 else "%+.1f") % chg, pct="%+.2f%%" % (pct + 0.0),
                    bid=None if is_index or not d["bid"] else fmt_price(d["bid"], False),
                    ask=None if is_index or not d["ask"] else fmt_price(d["ask"], False),
                    vol=None if is_index else d["vol"], time=d["time"], shut=not is_open,
                    old=now - at > (180 if is_open else 1800), rows=rows, level=level)
    def snapshot(self):
        return self.view(self.feed.get(), self.clock())

def dir_color(d, flat=LABEL2):
    return UP if d > 0 else DOWN if d < 0 else flat

def render(s):
    cv = Canvas()
    hint = "INS NEXT  INS+< BACK"
    if s["wait"]:
        header(cv, s["name"], ACCENT)
        if s["err"]:
            csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
            csmooth(cv, s["err"].upper()[:18], 42, 8, LABEL2)
            csmooth(cv, "RETRYING", 56, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, "TWSE / YAHOO", 50, 7, GRAY2)
        footer(cv, hint)
        return cv
    warn = s["old"] or s["err"]
    header(cv, s["name"], ACCENT, "OLD" if s["old"] else s["time"], SYS_ORANGE if warn else LABEL2)
    col = dir_color(s["dir"])
    width = R - L + 1 if s["index"] else 60
    size = fit_size(s["price"], width, range(20, 9, -1), 0.17)
    draw_smooth(cv, s["price"], L, 31 - size, size, LABEL, 0.17)
    pill = smooth_width(s["pct"], 8, 0.17) + 10
    cv.rrect(L, 35, pill, 12, 6, GRAY5 if not s["dir"] else col)
    draw_smooth(cv, s["pct"], L + 5, 37, 8, LABEL2 if not s["dir"] else BLACK, 0.17)
    draw_smooth(cv, s["chg"], L + pill + 4, 37, 8, col, 0.16)
    if not s["index"]:                                         # best ask (sell price) above best bid (buy price)
        for row, (name, v, c) in enumerate((("ASK", s["ask"], DOWN), ("BID", s["bid"], UP))):
            y = 12 + row * 11
            draw_smooth(cv, name, 86, y + 1, 7, GRAY1, 0.15)
            size = fit_size(v or "--", R - 104, (8, 7), 0.16)
            rsmooth(cv, v or "--", R, y + 8 - size, size, c if v else GRAY2, 0.16)
    if s["rows"]:
        if s["level"] is not None:
            for x in range(X0, X1 + 1, 4):
                cv.rect(x, s["level"], 2, 1, GRAY3)            # previous-close reference line
        x = X1 - len(s["rows"]) * 4 + 1
        for yh, yl, yo, yc, up in s["rows"]:
            c = UP if up else DOWN
            cv.rect(x + 1, yh, 1, max(1, yl - yh + 1), c)      # wick
            b0, b1 = sorted((yo, yc))
            cv.rect(x, b0, 3, max(1, b1 - b0 + 1), c)          # body
            x += 4
    else:
        csmooth(cv, "NO CHART", 59, 7, GRAY2)
    if s["hint"]:
        footer(cv, hint)
    else:
        draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
        for k in range(len(SYMS)):
            cv.dot(CX - 6 + 6 * k, 80.5, 1.6, LABEL if k == s["pos"] else GRAY3)
        if s["vol"] is not None:
            rsmooth(cv, "V {:,}".format(s["vol"]), R, 77, 7, GRAY1)
        elif s["shut"]:
            rsmooth(cv, "CLOSED", R, 77, 7, GRAY1)
    return cv

# trimmed real answers: a TWSE getStockInfo line and a Yahoo chart (0050.TW, 2 Dec 2026)
TWSE_0050 = {"msgArray": [{"a": "97.35_97.40_97.45_97.50_97.55_", "b": "97.30_97.25_97.20_97.15_97.10_", "c": "0050",
                           "d": "20261202", "ex": "tse", "h": "100.20", "l": "96.75", "n": "元大台灣50",
                           "o": "99.00", "t": "13:30:00", "v": "131764", "y": "97.90", "z": "97.30"}],
             "rtcode": "0000", "rtmessage": "OK"}
TWSE_NO_TRADE = {"msgArray": [dict(TWSE_0050["msgArray"][0], z="-", a="-", b="-", t="13:31:05")]}
TWSE_INDEX = {"msgArray": [{"c": "t00", "ex": "tse", "n": "發行量加權股價指數",
                            "o": "41150.20", "h": "41330.41", "l": "41055.88", "t": "13:30:00", "v": "512345",
                            "y": "41119.60", "z": "41252.01"}]}

def _yahoo(price, prev, closes, vol=131764389, t=1796189401):
    opens = [closes[0]] + closes[:-1]
    return {"chart": {"result": [{"meta": {"currency": "TWD", "symbol": "0050.TW", "regularMarketPrice": price,
                                           "previousClose": prev, "chartPreviousClose": 92.85,
                                           "regularMarketVolume": vol, "regularMarketTime": t},
                                  "timestamp": list(range(len(closes))),
                                  "indicators": {"quote": [{"open": opens, "close": closes,
                                                            "high": [None if None in (a, b) else max(a, b) + 0.15
                                                                     for a, b in zip(opens, closes)],
                                                            "low": [None if None in (a, b) else min(a, b) - 0.15
                                                                    for a, b in zip(opens, closes)],
                                                            "volume": [1] * len(closes)}]}}], "error": None}}

WAVE = [97.9 + 1.6 * math.sin(i / 4.0) - 0.04 * i + 0.3 * ((i * 7) % 5 - 2) / 2 for i in range(40)]
OPEN_T = 1796173200.0 + 2.5 * 3600                          # Wed 2 Dec 2026, 11:30 in Taipei
SHUT_T = 1796173200.0 + 7.5 * 3600                          # the same day, 16:30

class FakeMono:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def _app(sel=HOME, now=OPEN_T):
    a = App(persist=False, saved={"sel": sel}, mono=FakeMono(), clock=lambda: now)
    a.hint_until = 0
    return a

def _data(sel, quote=None, candles=None, at=OPEN_T, err=""):
    lt = {}
    d = dict(q={}, c={}, head={}, err=err)
    if quote:
        d["q"][sel] = (parse_quote(quote, lt, SYMS[sel][1]), at)
    if candles:
        cs, head = parse_candles(candles)
        d["c"][sel] = (cs, at)
        if head:
            d["head"][sel] = (head, at)
    return d

def previews():
    one = _app().view(_data(1, TWSE_0050, _yahoo(97.3, 97.9, WAVE)), OPEN_T)
    idx = [41119 + 60 * math.sin(i / 5.0) + 3.1 * i + 25 * ((i * 7) % 5 - 2) for i in range(40)]
    two = _app(0, SHUT_T).view(_data(0, TWSE_INDEX, _yahoo(41252.01, 41119.6, idx), at=SHUT_T - 60), SHUT_T)
    up = [790 + 6 * math.sin(i / 3.0) + 0.5 * i for i in range(40)]
    three = _app(2).view(_data(2, None, _yahoo(813.0, 807.0, up, 4821000), at=OPEN_T - 40, err="URLError"), OPEN_T)
    return [("1_0050.png", one), ("2_taiex_closed.png", two), ("3_asus_yahoo.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    lt = {}
    q = parse_quote(TWSE_0050, lt, "0050")
    check("quote", q, dict(price=97.3, prev=97.9, bid=97.3, ask=97.35, vol=131764, time="13:30"))
    q = parse_quote(TWSE_NO_TRADE, lt, "0050")
    check("a tick without a trade keeps the last price", (q["price"], q["bid"], q["ask"], q["time"]),
          (97.3, None, None, "13:31"))
    check("no trade yet today: the open", parse_quote(TWSE_NO_TRADE, {}, "0050")["price"], 99.0)
    try:
        parse_quote({"msgArray": []}, {}, "x"); check("empty answer is refused", "accepted", "error")
    except (IndexError, KeyError, ValueError):
        pass
    cs, head = parse_candles(_yahoo(97.3, 97.9, WAVE + [None]))
    check("candles: last 29, gaps dropped", (len(cs), cs[-1][3], head["price"], head["prev"], head["vol"], head["time"]),
          (29, WAVE[-1], 97.3, 97.9, 131764, "13:30"))
    rows, level = candle_rows([(1.0, 3.0, 1.0, 2.0), (2.0, 2.5, 1.5, 2.0)], 2.4, 2.0)
    check("chart rows, newest follows the price", (rows[0][:2], rows[1][3], level), ((TOP, BOT), 57, 61))
    check("previous close outside the range", candle_rows([(1, 2, 1, 2)], 2, 5)[1], None)
    check("prices", [fmt_price(97.35, False), fmt_price(621.0, False), fmt_price(41252.01, True)],
          ["97.35", "621.0", "41,252.01"])
    check("market hours", [market_open(t) for t in (OPEN_T, SHUT_T, OPEN_T - 3 * 3600, OPEN_T + 3 * 86400)],
          [True, False, False, False])
    v = _app().view(_data(1, TWSE_0050, _yahoo(97.3, 97.9, WAVE)), OPEN_T)
    check("card", (v["name"], v["price"], v["chg"], v["pct"], v["dir"], v["ask"], v["bid"], v["vol"], v["src"], v["old"]),
          ("0050", "97.30", "-0.60", "-0.61%", -1, "97.35", "97.30", 131764, "TWSE", False))
    v2 = _app(0).view(_data(0, TWSE_INDEX), OPEN_T)
    check("index: no bid / ask / volume, no chart yet", (v2["bid"], v2["vol"], v2["dir"], v2["rows"]), (None, None, 1, []))
    v3 = _app(2).view(_data(2, None, _yahoo(621.0, 605.0, WAVE)), OPEN_T)
    check("TWSE silent: Yahoo's price", (v3["src"], v3["price"], v3["vol"]), ("YAHOO", "621.0", 131764))
    check("old quote flagged", _app().view(_data(1, TWSE_0050, at=OPEN_T - 200), OPEN_T)["old"], True)
    check("nothing yet", _app().view(_data(1, err="URLError"), OPEN_T)["wait"], True)
    # the feed: a fake clock and fake sources
    t = [OPEN_T]
    calls = []
    def quote(i, lt):
        calls.append(("q", i))
        if i == 2:
            raise OSError("down")
        return parse_quote(TWSE_0050, lt, "0050")
    def candles(i):
        calls.append(("c", i))
        return parse_candles(_yahoo(97.3, 97.9, WAVE))
    f = Feed(1, lambda: t[0], quote, candles)
    f.step()
    check("first round asks for both", calls, [("q", 1), ("c", 1)])
    t[0] += 3; f.step(); t[0] += 2; f.step()
    check("quote every 5 s, candles every 60 s", calls[2:], [("q", 1)])
    f.select(2); f.step()
    check("a new symbol at once; errors recorded", (calls[3:], f.get()["err"], f.next_at["quote"] - t[0]),
          ([("q", 2), ("c", 2)], "OSError", 30))
    check("the other symbol's data is kept", sorted(f.get()["q"]), [1])
    t[0] = SHUT_T; f.select(1); f.step(); n = len(calls)
    t[0] += 30; f.step()
    check("slower while the market is shut", len(calls), n)
    a = _app()
    a.on_key("F9")
    check("next symbol", (a.s["sel"], a.feed.sel), (2, 2))
    a.on_key("F9"); a.on_key("F9")
    check("wraps", a.s["sel"], 1)
    a.on_key("F10"); a.on_key("F11")
    check("previous, then home", a.s["sel"], HOME)
    check("saved symbol", (App(persist=False, saved={"sel": 2}).s["sel"], App(persist=False, saved={"sel": 5}).s["sel"],
                           App(persist=False, saved={"sel": "x"}).s["sel"]), (2, 2, HOME))
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10",
           "INS+3": "F11", "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", v), ("", v2), ("", v3), ("", dict(v, hint=True, old=True, err="X")),
                               ("", _app().view(_data(1, err="URLError"), OPEN_T)), ("", _app().view(_data(1), OPEN_T)),
                               ("", dict(v, price="1,234,567.00", chg="+12345.6", pct="+10.00%"))]:
        render(sn)
    print("stock sim:", "ok" if ok else "FAILED")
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
