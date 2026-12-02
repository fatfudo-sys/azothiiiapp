"""ROG AZOTH II live scores -- today's games of one league, one game per screen.

The two teams' abbreviations and the score in large print, and under them the state of the game: LIVE with
the period and the clock in red, FINAL, or the start time in this PC's local time. Games in play come first,
then the finished ones, then those still to start. F11 walks through the leagues: NBA, NFL, MLB, NHL,
Premier League, La Liga and the Champions League.
Keys (only these are swallowed, normal typing is untouched):
  F9 next game   F10 previous game   F11 next league   F12 quit
Data: ESPN's public scoreboard (site.api.espn.com), an unofficial source without any guarantee; read every
minute while a game is in play, otherwise every 10 minutes. Text only: no logos or league artwork.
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
APP = "livescores"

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
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
URL = "https://site.api.espn.com/apis/site/v2/sports/%s/%s/scoreboard"
LEAGUES = [("NBA", "basketball", "nba"), ("NFL", "football", "nfl"), ("MLB", "baseball", "mlb"), ("NHL", "hockey", "nhl"),
           ("EPL", "soccer", "eng.1"), ("LA LIGA", "soccer", "esp.1"), ("UCL", "soccer", "uefa.champions")]
LIVE_S, IDLE_S = 60, 600                       # seconds between two requests: a game in play / none
BROWSE_S = 120                                 # seconds until a page left on some game shows the first one again
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def clean(s):
    """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                if not unicodedata.combining(ch)).upper()
    return " ".join(s.split())

def iso_time(s):
    """'2026-12-02T00:00Z' or '2026-12-02T00:00:00Z' -> seconds since 1970, None when it is not such a text."""
    try:
        d = datetime.datetime.strptime(str(s)[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return d.replace(tzinfo=datetime.timezone.utc).timestamp()

def _dict(v):
    return v if isinstance(v, dict) else {}

def live_text(sport, status):
    """What to print after LIVE: Q3 5:42, P2 11:05, 67', TOP 5TH, HALFTIME ..."""
    kind = _dict(status.get("type"))
    short = clean(kind.get("shortDetail"))
    period, clock = status.get("period"), clean(status.get("displayClock"))
    if not isinstance(period, int) or isinstance(period, bool) or period < 1:
        return short
    running = kind.get("name") in ("STATUS_IN_PROGRESS", "STATUS_FIRST_HALF", "STATUS_SECOND_HALF", "STATUS_OVERTIME")
    if sport == "soccer":
        return clock if running and clock and clock != "0'" else short
    if not running or not clock or sport not in ("basketball", "football", "hockey"):
        return short                               # baseball (TOP 5TH), HALFTIME, END OF 3RD, DELAYED
    if sport == "hockey":
        part = "P%d" % period if period <= 3 else "OT" if period == 4 else "SO"
    else:
        part = "Q%d" % period if period <= 4 else "OT" if period == 5 else "%dOT" % (period - 4)
    return part if part == "SO" else "%s %s" % (part, clock)

def _score(v):
    s = "".join(ch for ch in str(v) if ch.isdigit()) if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
    return s[:3] or "-"

def parse(j, sport):
    """ESPN scoreboard -> games in the order they are shown: in play, finished (latest first), still to start.
    A game is dict(id, t, state in/post/pre, a, b, sa, sb, win, text). Team a is on the left: the visiting team
    in the American leagues (A AT B), the home team in soccer (A V B). Events without two teams are left out."""
    out = []
    for n, ev in enumerate(j.get("events") or [] if isinstance(j, dict) else []):
        comp = _dict(ev.get("competitions")[0]) if isinstance(_dict(ev).get("competitions"), list) and ev["competitions"] \
            else {}
        teams = [c for c in comp.get("competitors") or [] if isinstance(c, dict)] \
            if isinstance(comp.get("competitors"), list) else []
        if len(teams) != 2:
            continue
        first = "home" if sport == "soccer" else "away"
        teams.sort(key=lambda c: c.get("homeAway") != first)       # stable: an odd answer keeps its own order
        names = [(clean(_dict(c.get("team")).get("abbreviation")) or clean(_dict(c.get("team")).get("shortDisplayName"))
                  or "?")[:5].strip() for c in teams]
        status = _dict(comp.get("status")) or _dict(ev.get("status"))
        kind = _dict(status.get("type"))
        state = kind.get("state") if kind.get("state") in ("in", "post") else "pre"
        g = dict(id=str(ev.get("id") or n), t=iso_time(ev.get("date") or comp.get("date")), state=state,
                 a=names[0], b=names[1], sa="", sb="", win="", text="")
        if state != "pre":
            g["sa"], g["sb"] = _score(teams[0].get("score")), _score(teams[1].get("score"))
            g["text"] = live_text(sport, status) if state == "in" else clean(kind.get("shortDetail")) or "FINAL"
        elif kind.get("name") not in (None, "STATUS_SCHEDULED"):
            g["text"] = clean(kind.get("shortDetail"))             # POSTPONED, CANCELED, TBD
        if state == "post":
            g["win"] = "a" if teams[0].get("winner") is True else "b" if teams[1].get("winner") is True else ""
        out.append(g)
    order = {"in": 0, "post": 1, "pre": 2}
    out.sort(key=lambda g: (order[g["state"]], -(g["t"] or 0) if g["state"] == "post" else (g["t"] or 9e12)))
    return out

def next_poll(games, now):
    """Seconds until the next request: a minute while a game is in play or should have just begun, the time left
    until the next start when that is sooner than the usual ten minutes."""
    if any(g["state"] == "in" for g in games):
        return LIVE_S
    starts = [g["t"] - now for g in games if g["state"] == "pre" and g["t"] is not None and not g["text"]]
    if any(-1800 < s <= 0 for s in starts):
        return LIVE_S
    return int(max(LIVE_S, min([IDLE_S] + [s for s in starts if s > 0])))

def when_text(t, now, local=time.localtime):
    """(clock, day) of a start time in local time: ('19:30', 'TODAY'), ('03:00', 'TOMORROW'), ('20:10', 'FRI 19/2')."""
    if t is None:
        return "--:--", "TIME NOT SET"
    try:
        lt, today, tomorrow = local(t), local(now), local(now + 86400)
    except (OverflowError, OSError, ValueError):
        return "--:--", "TIME NOT SET"
    day = "TODAY" if lt[:3] == today[:3] else "TOMORROW" if lt[:3] == tomorrow[:3] else \
        "%s %d/%d" % (DAYS[lt.tm_wday], lt.tm_mday, lt.tm_mon)
    return "%02d:%02d" % (lt.tm_hour, lt.tm_min), day

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime, fetch=None):
        self.persist, self.now, self.mono, self.local = persist, now, mono, local
        d = {"league": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["league"] < len(LEAGUES): self.s["league"] = 0
        self.get_json = fetch or http_json
        self.cache = {}                            # league -> its last answer, so that F11 does not ask again at once
        self.poller = Poller(self.fetch, IDLE_S)
        self.sel, self.browse_until = None, 0.0    # id of the game being looked at; None = the first
        self.hint_until = mono() + 8
    def fetch(self):
        """One request for the league on screen (none if it was read less than a minute ago)."""
        i, now = self.s["league"], self.now()
        d = self.cache.get(i)
        if not d or now - d["at"] >= LIVE_S - 5:
            name, sport, league = LEAGUES[i]
            d = dict(league=i, games=parse(self.get_json(URL % (sport, league)), sport), at=now)
            self.cache[i] = d
        self.poller.every = next_poll(d["games"], now)
        return d
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key, data=None):
        if data is None:
            data = self.poller.get()[0]
        games = data["games"] if data and data["league"] == self.s["league"] else []
        if key in ("F9", "F10") and games:
            self.sel = games[(self.pos(games) + (1 if key == "F9" else -1)) % len(games)]["id"]
        elif key == "F11":
            self.s["league"] = (self.s["league"] + 1) % len(LEAGUES)
            self.sel = None
            self.poller.poke()
            if self.persist:
                save_settings(self.s)
        self.browse_until, self.hint_until = self.mono() + BROWSE_S, self.mono() + 5
    def pos(self, games):
        return next((i for i, g in enumerate(games) if g["id"] == self.sel), 0)
    def view(self, data, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(league=LEAGUES[self.s["league"]][0], soccer=LEAGUES[self.s["league"]][1] == "soccer",
                    hint=mono < self.hint_until)
        if not data or data["league"] != self.s["league"]:
            return dict(base, wait=True, err=err)
        if self.sel is not None and mono >= self.browse_until:
            self.sel = None
        games = data["games"]
        live = any(g["state"] == "in" for g in games)
        base.update(wait=False, n=len(games), old=now - data["at"] > (5 * LIVE_S if live else 3 * IDLE_S))
        if not games:
            return base
        i = self.pos(games)
        g = games[i]
        clock, day = when_text(g["t"], now, self.local) if g["state"] == "pre" else ("", "")
        return dict(base, i=i, state=g["state"], a=g["a"], b=g["b"], sa=g["sa"], sb=g["sb"], win=g["win"], text=g["text"],
                    clock=clock, day=day, lives=sum(1 for x in games if x["state"] == "in"))
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, err, self.now(), self.mono())

ACCENT = SYS_ORANGE

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later).
    The longest that fits the line: with the key for the previous game if there is room."""
    nxt, back, league = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    options = ("%s> %s< %s LEAGUE" % (nxt, back, league), "%s NEXT  %s LEAGUE" % (nxt, league), "%s> %s LEAGUE" % (nxt, league))
    return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

def clip(s, width, size, weight=0.15):
    """The text cut at the right until it fits the width."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def err_words(err):
    """'URLError' -> 'URL ERROR'."""
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def message(cv, title, color, lines):
    """A state without a game: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 26, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

def middle(cv, s, cx, y, width, sizes, color, weight=0.15):
    """Text centred on cx at the largest of the sizes that fits; y is its top at the largest size."""
    size = fit_size(s, width, sizes, weight)
    csmooth(cv, clip(s, width, size, weight), y + (sizes[0] - size) // 2, size, color, weight, cx)

def render(s):
    cv = Canvas()
    hint = hint_text()
    if s["wait"]:
        header(cv, s["league"], ACCENT)
        if s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        return cv
    right = "OLD" if s["old"] else "%d/%d" % (s["i"] + 1, s["n"]) if s["n"] else ""
    header(cv, s["league"], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
    if not s["n"]:
        message(cv, "NO GAMES TODAY", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        return cv
    xa, xb, state = L + 27, R - 27, s["state"]
    dim = lambda side: LABEL2 if s["win"] and s["win"] != side else LABEL
    middle(cv, s["a"], xa, 15, 46, (11, 10, 9, 8), dim("a"), 0.17)
    middle(cv, s["b"], xb, 15, 46, (11, 10, 9, 8), dim("b"), 0.17)
    csmooth(cv, "V" if s["soccer"] else "AT", 18, 7, GRAY2)
    if state == "pre":
        csmooth(cv, s["clock"], 32, 19, LABEL, 0.17)
        day = s["text"] or s["day"]
        csmooth(cv, clip(day, R - L + 1, 9), 59, 9, SYS_ORANGE if s["text"] else LABEL2, 0.16)
    else:
        middle(cv, s["sa"], xa, 31, 52, (22, 20, 18), dim("a"), 0.17)
        middle(cv, s["sb"], xb, 31, 52, (22, 20, 18), dim("b"), 0.17)
        if state == "in":                          # red capsule: the game is in play
            text = clip(("LIVE " + s["text"]).strip(), R - L - 13, 8, 0.17)
            w = smooth_width(text, 8, 0.17) + 14
            cv.rrect(CX - w // 2, 58, w, 14, 7, SYS_RED)
            csmooth(cv, text, 61, 8, BLACK, 0.17)
        else:
            csmooth(cv, clip(s["text"], R - L + 1, 9, 0.16), 60, 9, LABEL2, 0.16)
    if s["hint"]:
        footer(cv, hint)
    elif 1 < s["n"] <= 16:                         # one dot per game, red for those in play
        for k in range(s["n"]):
            col = LABEL if k == s["i"] else SYS_RED if k < s["lives"] else GRAY3
            cv.dot(CX + 0.5 - 3 * (s["n"] - 1) + 6 * k, 80.5, 1.6, col)
    return cv

# the shape of a real answer (trimmed to what the page reads, plus a little it must ignore)
def _team(abbr, score, home, winner=None):
    d = {"id": "1", "homeAway": "home" if home else "away", "score": score,
         "team": {"abbreviation": abbr, "displayName": abbr.title(), "shortDisplayName": abbr.title()}}
    if winner is not None:
        d["winner"] = winner
    return d

def _event(eid, date, away, home, state="pre", name=None, short="", period=0, clock="0:00"):
    """away / home: (abbreviation, score) or (abbreviation, score, winner)."""
    name = name or {"pre": "STATUS_SCHEDULED", "in": "STATUS_IN_PROGRESS", "post": "STATUS_FINAL"}[state]
    status = {"clock": 0.0, "displayClock": clock, "period": period,
              "type": {"id": "1", "name": name, "state": state, "completed": state == "post", "shortDetail": short}}
    return {"id": eid, "date": date, "name": "x at y", "shortName": "%s @ %s" % (away[0], home[0]), "status": status,
            "competitions": [{"id": eid, "date": date, "status": status,
                              "competitors": [_team(*home[:2], True, *home[2:]), _team(*away[:2], False, *away[2:])]}]}

T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
NBA = {"leagues": [{"abbreviation": "NBA"}], "day": {"date": "2026-12-01"}, "events": [
    _event("401910068", "2026-12-02T00:00Z", ("IND", "124", True), ("CLE", "107", False), "post", short="Final", period=4),
    _event("401910072", "2026-12-02T01:30Z", ("TOR", "114", False), ("HOU", "119", True), "post", short="Final/OT",
           period=5),
    _event("401910074", "2026-12-02T03:00Z", ("UTAH", "114", True), ("GS", "110", False), "post", short="Final", period=4),
    _event("401910075", "2026-12-02T04:00Z", ("MIN", "103"), ("POR", "92"), "in", short="5:33 - 4th", period=4,
           clock="5:33"),
    _event("401910080", "2026-12-03T00:30Z", ("BOS", "0"), ("NY", "0"), short="12/2 - 7:30 PM EST")]}
EPL = {"events": [
    _event("740901", "2026-12-02T19:30Z", ("CRY", "0"), ("CHE", "0"), short="Scheduled", clock="0'"),
    _event("740902", "2026-12-02T20:15Z", ("BHA", "0"), ("BOU", "0"), short="Scheduled", clock="0'"),
    _event("740899", "2026-12-01T20:00Z", ("TOT", "1", False), ("ARS", "3", True), "post", "STATUS_FULL_TIME", "FT", 2,
           "90'+6'")]}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(answer=None, **kw):
    f = FakeTime()
    asked = []
    def fetch(url):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer
    a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime, fetch=fetch)
    a.s.update(kw)
    a.hint_until = 0
    return a, f, asked

def previews():
    a, f, _ = _app(NBA)
    one = a.view(a.fetch(), "", f.now(), f.mono())
    a.on_key("F9", a.fetch()); a.on_key("F9", a.fetch()); a.hint_until = 0
    two = a.view(a.fetch(), "", f.now(), f.mono())
    b, f, _ = _app(EPL, league=4)
    b.on_key("F9", b.fetch()); b.hint_until = 0
    three = b.view(b.fetch(), "", f.now(), f.mono())
    return [("1_live.png", one), ("2_final.png", two), ("3_upcoming.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    g = parse(NBA, "basketball")
    check("live first, then the finished ones from the latest, then those to come",
          [(x["a"], x["b"], x["state"]) for x in g],
          [("MIN", "POR", "in"), ("UTAH", "GS", "post"), ("TOR", "HOU", "post"), ("IND", "CLE", "post"), ("BOS", "NY", "pre")])
    check("live game", (g[0]["sa"], g[0]["sb"], g[0]["text"], g[0]["win"], g[0]["t"]), ("103", "92", "Q4 5:33", "", T0 - 14400))
    check("finished games", [(x["sa"], x["sb"], x["text"], x["win"]) for x in g[1:4]],
          [("114", "110", "FINAL", "a"), ("114", "119", "FINAL/OT", "b"), ("124", "107", "FINAL", "a")])
    check("game to come has no score", (g[4]["sa"], g[4]["sb"], g[4]["text"]), ("", "", ""))
    e = parse(EPL, "soccer")
    check("soccer: home team on the left", [(x["a"], x["b"], x["state"], x["sa"], x["sb"], x["text"], x["win"]) for x in e],
          [("ARS", "TOT", "post", "3", "1", "FT", "a"), ("CHE", "CRY", "pre", "", "", "", ""),
           ("BOU", "BHA", "pre", "", "", "", "")])
    st = lambda name, period, clock, short="": {"period": period, "displayClock": clock,
                                                "type": {"name": name, "state": "in", "shortDetail": short}}
    IP = "STATUS_IN_PROGRESS"
    cases = [("basketball", IP, 3, "5:42", ""), ("basketball", IP, 5, "2:10", ""), ("basketball", IP, 6, "0:40", ""),
             ("football", "STATUS_HALFTIME", 2, "0:00", "Halftime"), ("football", "STATUS_END_PERIOD", 3, "0:00", "End of 3rd"),
             ("hockey", IP, 2, "11:05", ""), ("hockey", IP, 4, "3:20", ""), ("hockey", IP, 5, "0:00", ""),
             ("soccer", "STATUS_SECOND_HALF", 2, "67'", ""), ("soccer", "STATUS_FIRST_HALF", 1, "45'+2'", ""),
             ("soccer", "STATUS_HALFTIME", 1, "45'", "HT"), ("baseball", IP, 5, "0:00", "Top 5th"),
             ("basketball", IP, None, None, "2nd Qtr"), ("basketball", IP, True, "1:00", "")]
    check("what follows LIVE", [live_text(c[0], st(*c[1:])) for c in cases] + [live_text("basketball", {})],
          ["Q3 5:42", "OT 2:10", "2OT 0:40", "HALFTIME", "END OF 3RD", "P2 11:05", "OT 3:20", "SO", "67'", "45'+2'", "HT",
           "TOP 5TH", "2ND QTR", "", ""])
    odd = {"events": [None, 5, {}, {"id": "a", "competitions": []}, {"id": "b", "competitions": [{"competitors": [{}]}]},
                      {"id": "c", "competitions": [{"competitors": [{"team": None, "score": None}, {"score": 7.5}]}]},
                      {"id": "d", "date": "soon", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [
                          {"homeAway": "home", "team": {"abbreviation": "S\u00e3o Paulo FC"}, "score": "12345"},
                          {"homeAway": "away", "team": {"shortDisplayName": "\u00d6rebro"}, "score": {"value": 2}}]}]},
                      _event("e", "2026-12-02T23:00Z", ("AAA", "0"), ("BBB", "0"), "pre", "STATUS_POSTPONED", "Postponed")]}
    o = parse(odd, "hockey")
    check("odd entries", [(x["id"], x["state"], x["a"], x["b"], x["sa"], x["sb"], x["text"], x["t"] is None) for x in o],
          [("d", "in", "OREBR", "SAO P", "-", "123", "", True), ("e", "pre", "AAA", "BBB", "", "", "POSTPONED", False),
           ("c", "pre", "?", "?", "", "", "", True)])
    check("not a scoreboard", [parse(x, "soccer") for x in ({}, [], None, "x", {"events": None}, {"events": {}})], [[]] * 6)
    check("poll: live", next_poll(g, T0), LIVE_S)
    check("poll: nothing on", (next_poll(e, T0), next_poll([], T0), next_poll(g[1:4], T0)), (IDLE_S, IDLE_S, IDLE_S))
    kick = e[1]["t"]
    check("poll: at the next start, and every minute once it should have begun",
          (next_poll(e, kick - 200), next_poll(e, kick - 20), next_poll(e, kick + 300), next_poll(e, kick + 9000)),
          (200, LIVE_S, LIVE_S, IDLE_S))
    check("poll: a postponed game is not waited for", next_poll(o[1:2], o[1]["t"] + 60), IDLE_S)
    check("start time", (when_text(T0 + 3600, T0, time.gmtime), when_text(T0 + 19 * 3600, T0, time.gmtime),
                         when_text(T0 + 80 * 86400, T0, time.gmtime), when_text(None, T0), when_text(1e30, T0)),
          (("09:00", "TODAY"), ("03:00", "TOMORROW"), ("08:00", "SAT 20/2"), ("--:--", "TIME NOT SET"),
           ("--:--", "TIME NOT SET")))
    # the page
    a, f, asked = _app(NBA)
    w = a.view(None, "", f.now(), f.mono())
    check("nothing yet", (w["wait"], w["err"], w["league"]), (True, "", "NBA"))
    w2 = a.view(None, "URLError", f.now(), f.mono())
    d = a.fetch()
    check("one request, for the league on screen", asked, [URL % ("basketball", "nba")])
    check("a minute until the next one", a.poller.every, LIVE_S)
    v = a.view(d, "", f.now(), f.mono())
    check("first game", (v["i"], v["n"], v["a"], v["b"], v["sa"], v["sb"], v["state"], v["text"], v["lives"], v["old"]),
          (0, 5, "MIN", "POR", "103", "92", "in", "Q4 5:33", 1, False))
    a.on_key("F10", d); p = a.view(d, "", f.now(), f.mono())
    check("previous wraps to the game to come", (p["i"], p["state"], p["clock"], p["day"], p["hint"]),
          (4, "pre", "00:30", "TOMORROW", True))
    a.on_key("F9", d); a.on_key("F9", d)
    check("next", a.view(d, "", f.now(), f.mono())["i"], 1)
    f.go(BROWSE_S - 1); check("stays for two minutes", a.view(d, "", f.now(), f.mono())["i"], 1)
    f.go(1); check("then back to the first", (a.view(d, "", f.now(), f.mono())["i"], a.view(d, "", f.now(), f.mono())["hint"]),
                   (0, False))
    f.go(5 * LIVE_S)
    check("a live score that stopped arriving is old", a.view(d, "TimeoutError", f.now(), f.mono())["old"], True)
    a.on_key("F11", d); w3 = a.view(d, "", f.now(), f.mono())
    check("next league waits for its own answer", (a.s["league"], w3["league"], w3["wait"]), (1, "NFL", True))
    a.fetch(); check("and asks for it", asked[-1], URL % ("football", "nfl"))
    for _ in range(len(LEAGUES) - 1):
        a.on_key("F11", d)
    a.fetch(); n = len(asked); a.fetch()
    check("league wraps, a fresh answer is not asked for again", (a.s["league"], len(asked)), (0, n))
    f.go(LIVE_S); a.fetch(); check("but after a minute it is", len(asked), n + 1)
    b, f, _ = _app({"events": []})
    v0 = b.view(b.fetch(), "", f.now(), f.mono())
    check("no games", (v0["wait"], v0["n"], b.poller.every), (False, 0, IDLE_S))
    b.on_key("F9", b.fetch()); check("keys without games", b.view(b.fetch(), "", f.now(), f.mono())["n"], 0)
    c, f, _ = _app(OSError("offline"))
    try:
        c.fetch(); check("a failed request raises for the poller", True, False)
    except OSError:
        pass
    s, f, _ = _app(EPL, league=4)
    sv = s.view(s.fetch(), "", f.now(), f.mono())
    check("soccer card", (sv["soccer"], sv["a"], sv["b"], sv["sa"], sv["sb"], sv["text"], sv["win"]),
          (True, "ARS", "TOT", "3", "1", "FT", "a"))
    f.go(3 * IDLE_S + 1); check("old after half an hour", s.view(s.cache[4], "", f.now(), f.mono())["old"], True)
    shots = [x[1] for x in previews()] + [w, w2, w3, v, p, v0, sv, dict(v, hint=True, old=True), dict(v0, hint=True),
                                          dict(w2, hint=True), dict(v, n=40, i=30), dict(sv, text="FT (4-3 PENS)")]
    for x in o:
        k, f, _ = _app()
        k.sel = x["id"]; k.browse_until = 1e9
        shots.append(k.view(dict(league=0, games=o, at=f.now()), "", f.now(), f.mono()))
    shots.append(dict(shots[-3], text="DELAYED - RAIN, RESUMES 21:30 LOCAL TIME"))
    for sn in shots:
        render(sn)
    print("livescores sim:", "ok" if ok else "FAILED")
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
