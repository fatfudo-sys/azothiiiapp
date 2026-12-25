"""ROG AZOTH II Steam price watch.

The games you list and what each costs on the Steam store of one country: the price, the discount badge, the price
before the discount and the lowest price this app itself has seen (not the all-time low). A list view shows several
games at once, and the screen flashes when a discount starts. Free games and games without a price (coming soon,
not sold on their own) are shown as such.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT/DOWN next game   INS+LEFT/UP previous   INS+ENTER list view / one game   INS+ESC quit
  Spare chord-only keys: F13 next   F14 previous   F15 list view.   Ctrl+Alt+Q quits too; F12 is not taken.
Data: store.steampowered.com/api/appdetails, the store's own public but undocumented interface (no key, no account;
it may change or be refused at any time). Prices are read every few hours, all games in one request; each name once
(once a day again while a game has no price, no name or is not out yet; also after a country change if it had none).
The app waits when the store answers 429 or 403. Not affiliated with Valve.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.error
import urllib.parse, urllib.request, zlib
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
APP = "steamprice"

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
QUIT_KEY = False                                   # F12 stays with the other programs
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}     # chord-only codes: no real key is ever swallowed
REPEAT = ()
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+DOWN": "F13", "INS+LEFT": "F14", "INS+UP": "F14", "INS+ENTER": "F15",
            "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
OPTIONS = {"apps": [], "country": "tw", "every": 6, "lang": "tchinese", "rotate_seconds": 15, "sound": False}
EVERY_CHOICES = (3, 6, 12)                         # hours between price reads, as offered on the store page
ROTATE_CHOICES = (0, 8, 15, 30)
LANGS = ("tchinese", "english", "japanese")
MAX_APPS, ROWS, KEEP = 15, 3, 120                  # games watched; rows per list page; saved records
TICK_S, GAP_S = 5, 5                               # at least GAP_S seconds between any two requests
RETRY_S, RETRY_MAX = 300, 3600                     # after a failure: 5 minutes, growing to an hour
BLOCK_S, BLOCK_MAX = 900, 6 * 3600                 # after 429 / 403: at least 15 minutes, growing to six hours
INFO_AGAIN_S = 86400                               # no price, or not out yet: the status is read again once a day
SINGLE_S = 86400                                   # if one request for all games is refused: one by one for a day
FLASH_S, KEY_PAUSE_S = 20, 30
BASE_URL = "https://store.steampowered.com/api/appdetails"
STATES = ("price", "none", "gone")

# ---------------------------------------------------------------- the list typed on the store page
STORE_RX = re.compile(r"^(?:https?://)?store\.steampowered\.com/(?:agecheck/)?app/(\d{1,10})(?:/([^/?#]*))?(?:[/?#].*)?$", re.I)
OTHER_RX = re.compile(r"^(?:https?://)?store\.steampowered\.com/(?:sub|bundle)/", re.I)
LABEL_RX = re.compile(r"^([^=]{1,40})=(.+)$")

def parse_entry(line):
    """One line ("620", a store address, or "name=" before either) -> dict(id, label, slug, err)."""
    raw = line.strip() if isinstance(line, str) else ""
    label = ""
    m = LABEL_RX.match(raw)
    if m and not ("." in m.group(1) and re.search(r"[/?#]", m.group(1))):     # "a.b/c?d=1" is an address, not a name
        label, raw = m.group(1).strip(), m.group(2).strip()
    out = dict(id=0, label=label, slug="", err="", raw=(label or raw)[:60])
    if OTHER_RX.match(raw):
        return dict(out, err="APPS ONLY")
    m = STORE_RX.match(raw)
    num = m.group(1) if m else raw if re.fullmatch(r"[0-9]{1,10}", raw) else ""
    if not num or not 0 < int(num) < 2 ** 31:
        return dict(out, err="BAD ENTRY")
    slug = urllib.parse.unquote(m.group(2) or "") if m else ""
    return dict(out, id=int(num), slug=" ".join(slug.replace("_", " ").split())[:60])

def apps_of(lines):
    """The store page's lines -> entries (blank lines, comments and repeats left out), at most MAX_APPS."""
    out, seen = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_entry(ln)
        key = e["id"] or e["raw"]
        if key not in seen:
            seen.add(key); out.append(e)
    return out[:MAX_APPS]

def country_of(v):
    """Two letters -> lower case; anything else -> "" (the screen says so and nothing is requested)."""
    s = v.strip() if isinstance(v, str) else ""
    return s.lower() if re.fullmatch(r"[A-Za-z]{2}", s) else ""

# ---------------------------------------------------------------- answers of the store
def price_url(ids, cc):
    return "%s?appids=%s&cc=%s&filters=price_overview" % (BASE_URL, ",".join("%d" % i for i in ids), cc)

def info_url(appid, cc, lang, plain=False):
    """The name (filters=basic). release_date is asked along to tell "coming soon" apart; `plain` leaves it out."""
    return "%s?appids=%d&cc=%s&l=%s&filters=%s" % (BASE_URL, appid, cc, lang, "basic" if plain else "basic,release_date")

def _int(v, top=10 ** 11):                        # hundredths: a billion, the widest price the card has room for
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= top else None

def parse_price(entry):
    """One game's part of a price answer -> dict(st, cur, init, final, pct); ValueError when it cannot be read.
    st is "price", "none" (no price listed: free, coming soon, not sold alone) or "gone" (success false)."""
    if not isinstance(entry, dict) or not isinstance(entry.get("success"), bool):
        raise ValueError("unexpected answer")
    if not entry["success"]:
        return dict(st="gone")
    data = entry.get("data")
    p = data.get("price_overview") if isinstance(data, dict) else None
    if p is None:
        return dict(st="none")
    if not isinstance(p, dict):
        raise ValueError("unexpected price")
    init, final, pct = _int(p.get("initial")), _int(p.get("final")), _int(p.get("discount_percent"), 100)
    cur = p.get("currency")
    if final is None or not isinstance(cur, str) or not re.fullmatch(r"[A-Z]{3}", cur):
        raise ValueError("unexpected price")
    return dict(st="price", cur=cur, init=final if init is None else init, final=final, pct=pct or 0)

def parse_prices(j, ids):
    """A price answer (one or many games) -> {id: price}. ValueError when it holds none of the games asked for."""
    out = {}
    for i in ids:
        try:
            out[i] = parse_price((j or {}).get(str(i)))
        except (ValueError, AttributeError):
            pass
    if not out:
        raise ValueError("no prices in the answer")
    return out

def parse_info(j, appid):
    """A filters=basic answer -> dict(name, free, soon, date); an unknown game gives an empty name."""
    e = (j or {}).get(str(appid)) if isinstance(j, dict) else None
    if not isinstance(e, dict) or not isinstance(e.get("success"), bool):
        raise ValueError("unexpected answer")
    if not e["success"]:
        return dict(name="", free=False, soon=False, date="")
    d = e.get("data")
    if not isinstance(d, dict) or not isinstance(d.get("name"), str) or not d["name"].strip():
        raise ValueError("no name")
    rel = d.get("release_date") if isinstance(d.get("release_date"), dict) else {}
    soon = rel.get("coming_soon") is True
    date = rel.get("date") if soon and isinstance(rel.get("date"), str) else ""
    return dict(name=" ".join(d["name"].split())[:80], free=d.get("is_free") is True, soon=soon, date=date.strip()[:30])

# ---------------------------------------------------------------- asking the store, politely
def block_wait(e, strikes):
    """Seconds to stay away after 429 / 403: what the store asks for if it says, else 15 minutes doubling."""
    try:
        asked = float((e.headers or {}).get("Retry-After") or 0)
    except (TypeError, ValueError, AttributeError):
        asked = 0.0
    return min(BLOCK_MAX, max(BLOCK_S * 2 ** min(strikes, 8), asked if asked == asked else 0.0))

class Feed:
    """Sends at most one request per step: prices first (all games in one), then the names still missing."""
    def __init__(self, fetch=None):
        self.fetch = fetch or (lambda url: http_json(url, limit=2_000_000))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.ids, self.cc, self.lang, self.every = [], "tw", "tchinese", 6 * 3600
        self.prices, self.info = {}, {}            # "cc:id" -> price record, "lang:id" -> name and status
        self.hold, self.fails, self.err = {}, {}, {}
        self.blocked, self.strikes, self.single_until, self.last, self.plain = 0.0, 0, 0.0, -1e18, set()
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def seed(self, prices, info, blocked):
        """What was saved by the last run, so that a restart does not ask again before its time."""
        with self.lock:
            self.prices, self.info, self.blocked = dict(prices), dict(info), blocked
    def setup(self, ids, cc, lang, every):
        with self.lock:
            changed = (ids, cc, lang, every) != (self.ids, self.cc, self.lang, self.every)
            self.ids, self.cc, self.lang, self.every = list(ids), cc, lang, every
        if changed:
            self.wake.set()
    def job(self, now):
        """The next thing to ask: ("p", ids), ("i", id) or None."""
        if now < self.blocked or 0 <= now - self.last < GAP_S or not self.cc:
            return None
        def free_to_ask(k):
            return now >= self.hold.get(k, 0)
        due = []
        for i in self.ids:
            r = self.prices.get("%s:%d" % (self.cc, i))
            if free_to_ask("p:%s:%d" % (self.cc, i)) and (r is None or not 0 <= now - r["at"] < self.every):
                due.append(i)
        if due:
            return ("p", due[:1] if now < self.single_until else list(self.ids))
        for i in self.ids:
            if not free_to_ask("i:%s:%d" % (self.lang, i)):
                continue
            n = self.info.get("%s:%d" % (self.lang, i))
            r = self.prices.get("%s:%d" % (self.cc, i))
            unsettled = n is not None and (n["soon"] or not n["name"] or (r is not None and r["st"] != "price"))
            moved = n is not None and not n["name"] and n.get("cc") != self.cc   # not sold where it was last looked up
            if n is None or moved or (unsettled and now - n["at"] >= INFO_AGAIN_S):
                return ("i", i)
        return None
    def _failed(self, keys, now, word):
        for k in keys:
            self.fails[k] = self.fails.get(k, 0) + 1
            self.hold[k] = now + min(RETRY_MAX, RETRY_S * 2 ** min(self.fails[k] - 1, 8))
            self.err[k] = word
    def step(self, now):
        """At most one request. Returns what was asked (see job), or None."""
        with self.lock:
            j = self.job(now)
            if j is None:
                return None
            cc, lang, self.last = self.cc, self.lang, now
        kind, what = j
        keys = ["p:%s:%d" % (cc, i) for i in what] if kind == "p" else ["i:%s:%d" % (lang, what)]
        try:
            if kind == "p":
                got = parse_prices(self.fetch(price_url(what, cc)), what)
            else:
                got = parse_info(self.fetch(info_url(what, cc, lang, what in self.plain)), what)
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.blocked = now + block_wait(e, self.strikes)
                    self.strikes += 1
                    for k in keys:
                        self.err[k] = "HTTP %d" % e.code
                elif e.code == 400 and kind == "p" and len(what) > 1:
                    self.single_until = now + SINGLE_S
                else:
                    self._failed(keys, now, "HTTP %d" % e.code)
        except ValueError as e:
            with self.lock:
                if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)):     # garbled (a Wi-Fi sign-in page ...):
                    self._failed(keys, now, "BAD ANSWER")                         # try the same request again later
                elif kind == "p" and len(what) > 1:        # the one-request-for-all form may not be on offer any more
                    self.single_until = now + SINGLE_S
                elif kind == "i" and what not in self.plain:  # next time without release_date
                    self.plain.add(what)
                else:
                    self._failed(keys, now, "BAD ANSWER")
        except Exception as e:
            with self.lock:
                self._failed(keys, now, "OFFLINE" if isinstance(e, OSError) else type(e).__name__)
        else:
            with self.lock:
                self.strikes = 0
                if kind == "p":
                    for i, k in zip(what, keys):
                        if i in got:
                            self.prices["%s:%d" % (cc, i)] = dict(got[i], at=now)
                            for d in (self.fails, self.hold, self.err):
                                d.pop(k, None)
                        else:
                            self._failed([k], now, "BAD ANSWER")
                else:
                    self.info["%s:%d" % (lang, what)] = dict(got, at=now, cc=cc)
                    for d in (self.fails, self.hold, self.err):
                        d.pop(keys[0], None)
        return j
    def _run(self):
        while True:
            self.wake.clear()
            try:
                self.step(time.time())
            except Exception:
                pass
            self.wake.wait(TICK_S)
    def get(self):
        with self.lock:
            return dict(prices=dict(self.prices), info=dict(self.info), err=dict(self.err), blocked=self.blocked)

# ---------------------------------------------------------------- what is remembered
def day_of(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))

def merge(old, new, day):
    """The saved record after a new answer -> (record, did a discount start?). The last real price, the lowest one
    seen and the first day are kept while the store lists no price. A discount "starts" when the game was seen
    before without one (or dearer) and now has one: never on the very first reading."""
    o = old or {}
    rec = dict(at=new["at"], st=new["st"], cur=o.get("cur", ""), init=o.get("init"), final=o.get("final"),
               pct=o.get("pct", 0), low=o.get("low"), since=o.get("since", ""))
    if new["st"] != "price":
        return rec, False
    same = o.get("cur") == new["cur"]
    rec.update(cur=new["cur"], init=new["init"], final=new["final"], pct=new["pct"])
    if not same or rec["low"] is None:                          # first price, or the store changed currency
        rec.update(low=new["final"], since=day)
    else:
        rec["low"] = min(rec["low"], new["final"])
    started = False
    if old and new["pct"] > 0:
        if old.get("st") == "none" and old.get("final") is None:            # first price at all, already reduced
            started = True
        elif same and old.get("final") is not None:
            started = not old.get("pct") or new["final"] < old["final"]
    return rec, started

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e11

def clean_prices(v):
    """The saved price records, keeping only well-formed ones (the newest KEEP)."""
    out = {}
    for k, r in (v.items() if isinstance(v, dict) else ()):
        if not (isinstance(k, str) and isinstance(r, dict) and _num(r.get("at")) and r.get("st") in STATES):
            continue
        if not all(r.get(f) is None or _int(r.get(f)) is not None for f in ("init", "final", "low")):
            continue
        if _int(r.get("pct", 0), 100) is None or (r["st"] == "price" and (r.get("final") is None or not r.get("cur"))):
            continue
        out[k] = dict(at=r["at"], st=r["st"], cur=str(r.get("cur", ""))[:3], init=r.get("init"), final=r.get("final"),
                      pct=r.get("pct", 0), low=r.get("low"), since=str(r.get("since", ""))[:10])
    return dict(sorted(out.items(), key=lambda kv: kv[1]["at"])[-KEEP:])

def clean_info(v):
    out = {}
    for k, r in (v.items() if isinstance(v, dict) else ()):
        if isinstance(k, str) and isinstance(r, dict) and _num(r.get("at")) and isinstance(r.get("name"), str):
            out[k] = dict(at=r["at"], name=r["name"][:80], free=r.get("free") is True, soon=r.get("soon") is True,
                          date=str(r.get("date", ""))[:30], cc=str(r.get("cc", ""))[:2])
    return dict(sorted(out.items(), key=lambda kv: kv[1]["at"])[-KEEP:])

# ---------------------------------------------------------------- prices as text
WHOLE = ("TWD", "JPY", "KRW", "VND", "IDR", "CLP", "COP", "CRC", "KZT", "INR", "RUB", "UAH", "UYU")

def money(cents, cur):
    """The store gives hundredths of the currency. Whole amounts of WHOLE currencies drop the ".00"."""
    if cents is None:
        return "--"
    if cents % 100 == 0 and cur in WHOLE:
        return "{:,}".format(cents // 100)
    return "{:,}.{:02d}".format(cents // 100, cents % 100)

# ---------------------------------------------------------------- text: Latin in the kit typeface, others through GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
MARKS = {0x2122: None, 0x00AE: None, 0x00A9: None, 0x2019: "'", 0x2018: "'", 0x2013: "-", 0x2014: "-"}

def ascii_only(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(MARKS)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", (s or "").translate(MARKS)))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def u16(s):
    """The length as Windows counts it: a character beyond U+FFFF (rare Han characters, emoji) takes two places."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f. Built only
    when needed and only on Windows; any failure leaves the app with the kit typeface."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # a private handle: argtypes stay ours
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
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, u16(s), ctypes.byref(sz))
        return sz
    def width(self, s, px):
        return self._size(s, px).cx
    def raster(self, s, px):
        sz = self._size(s, px)
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, u16(s))
        self.g.GdiFlush()                                      # GDI may batch: finish before the bits are read
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def item_width(it):
    return it[1] if it[0] == "R" else smooth_width(it[1], it[2])

def draw_item(cv, it, x, y, color):
    """One text item: ("S", text, size) in the kit typeface, or ("R", width, rows, px) rasterised by Windows (its glyphs
    sit a little lower in their box, so it is drawn 3 pixels higher)."""
    if it[0] == "S":
        draw_smooth(cv, it[1], x, y, it[2], color)
        return
    for dy, row in enumerate(it[2]):
        for dx, ch in enumerate(row[:max(0, X1 + 1 - x)]):
            if ch != "0" and x + dx >= X0:
                cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)

def marquee(cv, it, off, y, color):
    """A text item scrolled by `off` pixels inside the margins; the copy that wraps round follows after a gap."""
    w, tw = R - L + 1, item_width(it)
    tmp = Canvas()
    for sx in (L - off, L - off + tw + 28):
        draw_item(tmp, it, sx, y, color)
    for yy in range(max(0, y - 2), min(H, y + 11)):
        i = (yy * W + L) * 3
        cv.px[i:i + w * 3] = tmp.px[i:i + w * 3]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None, text=None, chime=None):
        self.persist, self.now, self.mono = persist, now, mono
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.chime = chime or (lambda: beep((880, 120), (1320, 180)))
        d = {"prices": {}, "info": {}, "sel": 0, "list": False, "blocked": 0.0}
        self.s = load_settings(d) if persist else d
        self.s["prices"], self.s["info"] = clean_prices(self.s["prices"]), clean_info(self.s["info"])
        self.feed = Feed(fetch)
        blocked = self.s["blocked"] if _num(self.s["blocked"]) else 0.0
        self.feed.seed(self.s["prices"], self.s["info"], min(blocked, now() + BLOCK_MAX))
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.apps, self.cc, self.lang, self.every, self.rotate, self.sound = [], "tw", "tchinese", 6 * 3600, 15, False
        self.opt_at, self.flashes, self.flash_at = -1e9, [], None
        self.reload(mono())
        self.rot_at, self.key_at = mono(), -1e9
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs). Values that are
        not on offer fall back to the defaults; a bad country code is shown, not guessed."""
        self.opt_at = m
        o = self.options()
        def pick(k, ok):
            v = o.get(k)
            return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v in ok else OPTIONS[k]
        self.apps = apps_of(o.get("apps"))
        self.cc = country_of(o.get("country", OPTIONS["country"]))
        self.lang = o.get("lang") if o.get("lang") in LANGS else OPTIONS["lang"]
        self.every = 3600 * pick("every", EVERY_CHOICES)
        self.rotate = pick("rotate_seconds", ROTATE_CHOICES)
        self.sound = o.get("sound") is True
        if not 0 <= self.s["sel"] < max(1, len(self.apps)):
            self.s["sel"] = 0
        self.feed.setup([a["id"] for a in self.apps if a["id"]], self.cc, self.lang, self.every)
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        m = self.mono()
        self.hint_until, self.key_at, self.rot_at = m + 6, m, m
        if key not in ("F13", "F14", "F15"):
            return
        if self.flashes:                                       # any key puts the notice away, keeping that game shown
            self.next_flash(m)
        elif key == "F15":
            self.s["list"] = not self.s["list"]
        elif self.apps:
            self.s["sel"] = (self.s["sel"] + (1 if key == "F13" else -1)) % len(self.apps)
        self.save()
    def next_flash(self, m):
        appid = self.flashes.pop(0)
        for i, a in enumerate(self.apps):
            if a["id"] == appid:
                self.s["sel"] = i
        self.flash_at = m if self.flashes else None
        self.rot_at = m                                        # that game stays for a full turn
    def take_in(self, st, now, m):
        """Move new answers into what is saved, noting the discounts that have just started."""
        changed, started = False, []
        for a in self.apps:
            if not a["id"]:
                continue
            k = "%s:%d" % (self.cc, a["id"])
            new, old = st["prices"].get(k), self.s["prices"].get(k)
            if new and (old is None or new["at"] != old["at"]):
                self.s["prices"][k], begun = merge(old, new, day_of(now))
                changed = True
                if begun:
                    started.append(a["id"])
            k = "%s:%d" % (self.lang, a["id"])
            new = st["info"].get(k)
            if new and new != self.s["info"].get(k):
                self.s["info"][k] = new
                changed = True
        if st["blocked"] != self.s["blocked"]:
            self.s["blocked"] = st["blocked"]
            changed = True
        if started:
            if not self.flashes:
                self.flash_at = m
            self.flashes += [i for i in started if i not in self.flashes]
            if self.sound:
                self.chime()
        if changed:
            if len(self.s["prices"]) > KEEP or len(self.s["info"]) > KEEP:
                self.s["prices"], self.s["info"] = clean_prices(self.s["prices"]), clean_info(self.s["info"])
            self.save()
    def item(self, s, px, size, width, long=False, plain=""):
        """A name as a drawable item fitted to `width` (`long`: not cut, for scrolling). `plain` is what to show when
        the name cannot be drawn without a Windows font."""
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                key = (s, px, width, long)
                if key not in self.cache:
                    if len(self.cache) > 100:
                        self.cache.clear()
                    try:
                        lim, t = 250 if long else width, s.strip()
                        while len(t) > 1 and self.text.width(t, px) > lim:
                            t = t[:-1].rstrip()
                        self.cache[key] = ("R",) + self.text.raster(t, px) + (px,)
                    except Exception:
                        self.text = None                       # GDI failed: the kit typeface from now on
                        return self.item(s, px, size, width, long, plain)
                return self.cache[key]
            a = ascii_only(s)
            a = a if sum(c.isalpha() for c in a) >= 3 else ascii_only(plain) or a
        else:
            a = ascii_only(s)
        a = a or ascii_only(plain) or "?"
        return ("S", a[:80] if long else clip(a, width, size), size)
    def name_of(self, a):
        """(the best name, a Latin stand-in) of an entry."""
        info = self.s["info"].get("%s:%d" % (self.lang, a["id"])) or {}
        spare = a["slug"] or ("APP %d" % a["id"] if a["id"] else a["raw"])
        return a["label"] or info.get("name") or spare, spare
    def card(self, a, st, now):
        """What one game shows."""
        name, spare = self.name_of(a)
        c = dict(name=name, spare=spare, kind="loading", note="", cur="", price="", was="", pct=0, low="", since="",
                 lownow=False, soon=False, date="", old=False, wait=0, cc=self.cc.upper())
        if a["err"]:
            return dict(c, kind="bad", note=a["err"])
        k = "%s:%d" % (self.cc, a["id"])
        rec = self.s["prices"].get(k)
        info = self.s["info"].get("%s:%d" % (self.lang, a["id"]))
        if rec is None:
            if st["blocked"] > now:
                return dict(c, kind="blocked", wait=int(-(-(st["blocked"] - now) // 60)))
            err = st["err"].get("p:" + k, "")
            return dict(c, kind="error", note=err) if err else c
        c["old"] = now - rec["at"] > 2 * self.every + 3600
        if rec["st"] == "gone":
            return dict(c, kind="gone")
        if rec["st"] == "price":
            c.update(kind="price" if rec["final"] else "free", cur=rec["cur"], price=money(rec["final"], rec["cur"]),
                     pct=rec["pct"], soon=bool(info and info["soon"]))
            if rec["pct"] > 0 and rec["init"] is not None and rec["init"] > rec["final"]:
                c["was"] = money(rec["init"], rec["cur"])
            if rec["low"] is not None:
                since = rec["since"][5:] if rec["since"][:4] == day_of(now)[:4] else rec["since"][:7]
                c.update(low=money(rec["low"], rec["cur"]) if rec["low"] else "FREE", since=since,
                         lownow=rec["pct"] > 0 and rec["final"] <= rec["low"])
            return c
        if info is None:                                       # no price: the name's answer says why
            err = st["err"].get("i:%s:%d" % (self.lang, a["id"]), "")
            return dict(c, kind="error", note=err) if err else c
        if info["free"]:
            return dict(c, kind="free")
        if info["soon"]:
            return dict(c, kind="soon", date=info["date"])
        return dict(c, kind="noprice")
    def shown_card(self, c, m):
        """A card with its name (and date) turned into drawable items."""
        long = self.item(c["name"], 11, 8, R - L + 1, long=True, plain=c["spare"])
        tw = item_width(long)
        off = 0 if tw <= R - L + 1 else (int(m) * 10) % (tw + 28)
        date = self.item(c["date"], 11, 8, R - L + 1, plain="DATE ON THE STORE") if c["date"] else None
        out = dict(c, name=long, off=off, date=date)
        del out["spare"]
        return out
    def view(self, st, now, m):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if m - self.opt_at >= 5:
            self.reload(m)
        base = dict(hint=m < self.hint_until, hint2=0 < self.hint_until - m < 3, n=len(self.apps))
        if not self.apps:
            return dict(base, mode="empty")
        if not self.cc:
            return dict(base, mode="badcc")
        self.take_in(st, now, m)
        self.flashes = [i for i in self.flashes if any(a["id"] == i for a in self.apps)]
        while self.flashes and m - self.flash_at >= FLASH_S:
            self.next_flash(m)
        if self.flashes:
            a = next(x for x in self.apps if x["id"] == self.flashes[0])
            c = self.card(a, st, now)
            if c["pct"] > 0:
                return dict(base, mode="flash", on=int(m - self.flash_at) % 2 == 0, pct=c["pct"], cur=c["cur"],
                            price=c["price"] if c["kind"] == "price" else "", more=len(self.flashes) - 1,
                            name=self.item(c["name"], 11, 8, R - L - 1, plain=c["spare"]))
            self.next_flash(m)
        n = len(self.apps)
        if self.rotate and n > 1 and not self.s["list"] and m - self.rot_at >= self.rotate and m - self.key_at >= KEY_PAUSE_S:
            self.rot_at = m
            self.s["sel"] = (self.s["sel"] + 1) % n
        sel = self.s["sel"] % n
        if not self.s["list"]:
            return dict(base, mode="card", pos=sel + 1, **self.shown_card(self.card(self.apps[sel], st, now), m))
        top = sel // ROWS * ROWS
        rows = []
        for a in self.apps[top:top + ROWS]:
            c = self.card(a, st, now)
            rows.append(dict(name=self.item(c["name"], 10, 7, R - L - 2, plain=c["spare"]), kind=c["kind"],
                             note=c["note"], price=c["price"], pct=c["pct"], was=c["was"], old=c["old"]))
        mine = (self.s["prices"].get("%s:%d" % (self.cc, a["id"])) for a in self.apps)
        cur = next((r["cur"] for r in mine if r and r["cur"]), "")
        return dict(base, mode="list", sel=sel, row=sel - top, rows=rows, cur=cur, cc=self.cc.upper())
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
TITLE = "PRICE WATCH"

def fits(*choices):
    """The first of the texts that fits between the margins at the small size."""
    return next((s for s in choices if smooth_width(s, 7) <= R - L + 1), clip(choices[-1], R - L + 1, 7))

def hint_text(listed, second=False):
    """The key hint: both keys when they fit, else "next" first and the view switch in the second half of its time."""
    a, c = ins_label("F13", INS_KEYS), ins_label("F15", INS_KEYS)
    view = "%s %s VIEW" % (c, "ONE" if listed else "LIST")
    both = "%s NEXT  %s" % (a, view)
    return both if smooth_width(both, 7) <= R - L + 1 else fits(view) if second else "%s NEXT" % a

def badge(cv, xr, y, pct, size=8, fill=SYS_GREEN, ink=BLACK):
    """The discount badge "-75%", right-aligned at xr; returns its width."""
    s = "-%d%%" % pct
    w = smooth_width(s, size, 0.18) + 8
    cv.rrect(xr - w + 1, y, w, size + 4, 4, fill)
    draw_smooth(cv, s, xr - w + 5, y + 2, size, ink, 0.18)
    return w

def struck(cv, s, x, y, size, color):
    """A price crossed out."""
    draw_smooth(cv, s, x, y, size, color)
    cv.rect(x - 1, y + size // 2, smooth_width(s, size) + 2, 1, color)

def words(cv, main, color, sub="", item=None):
    """A state without a price: a large line, and under it a small one (or a name-like item)."""
    size = fit_size(main, R - L + 1, (16, 14, 12, 10, 9, 8), 0.17)
    csmooth(cv, clip(main, R - L + 1, size, 0.17), 32 + (16 - size) // 2, size, color, 0.17)
    if item is not None:
        draw_item(cv, item, int(CX - item_width(item) / 2.0), 56, LABEL2)
    elif sub:
        csmooth(cv, fits(sub), 56, 7, LABEL2)

BAD_HELP = {"BAD ENTRY": "USE ID OR STORE URL", "APPS ONLY": "NO PACKS OR BUNDLES"}

def draw_card(cv, s):
    header(cv, TITLE, SYS_BLUE, "OLD" if s["old"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["old"] else LABEL2)
    if item_width(s["name"]) <= R - L + 1:
        draw_item(cv, s["name"], L, 14, LABEL)
    else:
        marquee(cv, s["name"], s["off"], 14, LABEL)
    kind, foot = s["kind"], "STORE %s" % s["cc"]
    if kind == "price" or (kind == "free" and s["price"]):
        big = s["price"] if kind == "price" else "FREE"
        bw = badge(cv, R, 27, s["pct"]) + 4 if s["pct"] > 0 else 0
        size = fit_size(big, R - L + 1 - bw, range(20, 9, -1), 0.17)
        draw_smooth(cv, big, L, 26 + 20 - size, size, SYS_GREEN if s["pct"] > 0 or kind == "free" else LABEL, 0.17)
        unit = s["cur"] + ("  PRE-ORDER" if s["soon"] else "")
        draw_smooth(cv, unit, L, 50, 7, SYS_ORANGE if s["soon"] else LABEL2)
        if s["was"]:
            x = R - smooth_width(s["was"], 8) - 1
            if x - smooth_width("WAS", 7) - 5 > L + smooth_width(unit, 7) + 3:
                draw_smooth(cv, "WAS", x - smooth_width("WAS", 7) - 5, 50, 7, GRAY1)
            struck(cv, s["was"], x, 49, 8, GRAY1)
        if s["low"]:
            cv.rrect(X0 + 1, 60, X1 - X0 - 1, 14, 5, GRAY6)
            room = lambda cap: R - L - 6 - smooth_width(cap, 7) - 5
            cap = next((t for t in ("LOWEST SEEN", "LOW SEEN") if smooth_width(s["low"], 7) <= room(t)), "LOW")
            vsize = fit_size(s["low"], room(cap), (8, 7))
            draw_smooth(cv, cap, L + 3, 64, 7, LABEL2)
            rsmooth(cv, s["low"], R - 3, 63 if vsize == 8 else 64, vsize, SYS_GREEN if s["lownow"] else LABEL)
            foot = fits("BY THIS APP SINCE " + s["since"], "THIS APP SINCE " + s["since"], "SINCE " + s["since"])
    elif kind == "free":
        words(cv, "FREE", SYS_GREEN, "FREE ON STEAM")
    elif kind == "soon":
        words(cv, "COMING SOON", SYS_TEAL, "NO PRICE YET", s["date"])
    elif kind == "noprice":
        words(cv, "NO PRICE", LABEL2, "NONE LISTED IN " + s["cc"])
    elif kind == "gone":
        words(cv, "NOT FOUND", SYS_ORANGE, "CHECK ID OR COUNTRY")
    elif kind == "blocked":
        words(cv, "PLEASE WAIT", SYS_ORANGE, "STORE LIMIT - %dM" % s["wait"])
    elif kind == "error":
        words(cv, "NO DATA", SYS_ORANGE, s["note"].upper() + " - RETRYING")
    elif kind == "bad":
        words(cv, s["note"], SYS_ORANGE, BAD_HELP.get(s["note"], "CHECK THE STORE PAGE"))
    else:
        words(cv, "LOADING", GRAY1)
    if s["hint"]:
        foot = hint_text(False, s["hint2"])
    footer(cv, foot)

ROW_WORDS = {"free": ("FREE", SYS_GREEN), "soon": ("COMING SOON", SYS_TEAL), "noprice": ("NO PRICE", LABEL2),
             "gone": ("NOT FOUND", SYS_ORANGE), "loading": ("LOADING", GRAY2), "blocked": ("PLEASE WAIT", SYS_ORANGE),
             "error": ("NO DATA", SYS_ORANGE)}

def draw_list(cv, s):
    header(cv, TITLE, SYS_BLUE, "%d/%d" % (s["sel"] + 1, s["n"]))
    for i, row in enumerate(s["rows"]):
        y = 12 + i * 21
        on = i == s["row"]
        if on:
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 20, 5, GRAY6)
        draw_item(cv, row["name"], L + 1, y + 2, LABEL if on else LABEL2)
        if row["kind"] == "price" or (row["kind"] == "free" and row["price"]):
            text = row["price"] if row["kind"] == "price" else "FREE"
            draw_smooth(cv, text, L + 1, y + 11, 7, SYS_GREEN if row["pct"] or row["kind"] == "free" else LABEL, 0.17)
            x = L + 1 + smooth_width(text, 7, 0.17) + 6
            if row["pct"] > 0:
                bw = badge(cv, R - 1, y + 9, row["pct"], 7)
                if row["was"] and x + smooth_width(row["was"], 7) < R - 1 - bw - 3:
                    struck(cv, row["was"], x, y + 11, 7, GRAY2)
        else:
            text, col = ROW_WORDS.get(row["kind"], (row["note"], SYS_ORANGE))
            draw_smooth(cv, clip(text, R - L - 1, 7), L + 1, y + 11, 7, col)
    footer(cv, hint_text(True, s["hint2"]) if s["hint"] else ("PRICES IN %s" % s["cur"] if s["cur"] else "STORE %s" % s["cc"]))

def draw_flash(cv, s):
    if s["on"]:
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_GREEN)
        ink, soft, fill, over = BLACK, BLACK, BLACK, SYS_GREEN
    else:
        cv.rframe(X0, 0, X1 - X0 + 1, H, 8, SYS_GREEN, 2.0)
        ink, soft, fill, over = LABEL, LABEL2, SYS_GREEN, BLACK
    csmooth(cv, "NEW DISCOUNT", 6, 9, ink, 0.18)
    draw_item(cv, s["name"], int(CX - item_width(s["name"]) / 2.0), 20, ink)
    text = "-%d%%" % s["pct"]
    size = fit_size(text, R - L - 8, (22, 18, 16), 0.18)
    w = smooth_width(text, size, 0.18) + 16
    cv.rrect(CX - w // 2, 31, w, size + 8, 7, fill)
    csmooth(cv, text, 35, size, over, 0.18)
    now = s["cur"] + " " + s["price"] if s["price"] else "FREE NOW"
    csmooth(cv, now, 66 if not s["more"] else 63, fit_size(now, R - L - 3, (10, 9, 8, 7), 0.17), ink, 0.17)
    if s["more"]:
        csmooth(cv, "+%d MORE" % s["more"], 75, 7, soft)

def render(s):
    cv = Canvas()
    mode = s["mode"]
    if mode in ("empty", "badcc"):
        header(cv, TITLE, SYS_BLUE)
        lines = ("ADD GAMES", "ON THE STORE PAGE") if mode == "empty" else ("COUNTRY CODE", "NOT VALID")
        for i, ln in enumerate(lines):
            csmooth(cv, ln, 22 + i * 13, 9, LABEL if mode == "empty" else SYS_ORANGE, 0.17)
        subs = ("APP ID OR STORE URL", "UP TO %d GAMES" % MAX_APPS) if mode == "empty" else ("TWO LETTERS", "E.G. TW US JP")
        for i, ln in enumerate(subs):
            csmooth(cv, ln, 53 + i * 11, 7, LABEL2)
        footer(cv, "STEAM PRICES", GRAY2)
    elif mode == "flash":
        draw_flash(cv, s)
    elif mode == "list":
        draw_list(cv, s)
    else:
        draw_card(cv, s)
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1798200000.0                              # late December 2026
DAY = 86400

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _price(final, init=None, cur="TWD"):
    """One game's part of a price answer in the store's shape (amounts in hundredths)."""
    init = final if init is None else init
    pct = int(round((init - final) * 100.0 / init)) if init else 0
    return {"success": True, "data": {"price_overview": {
        "currency": cur, "initial": init, "final": final, "discount_percent": pct,
        "initial_formatted": "", "final_formatted": "x"}}}

def _basic(appid, name, free=False, soon=False, date=""):
    return {str(appid): {"success": True, "data": {"type": "game", "name": name, "steam_appid": appid, "is_free": free,
                                                   "release_date": {"coming_soon": soon, "date": date}}}}

class FakeStore:
    """Answers the two kinds of request from small tables; `fail` (an exception) is raised instead when set."""
    def __init__(self, prices, names):
        self.prices, self.names, self.asked, self.fail = dict(prices), dict(names), [], None
    def __call__(self, url):
        self.asked.append(url)
        if self.fail is not None:
            raise self.fail
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        ids = [int(x) for x in q["appids"][0].split(",")]
        if q["filters"][0] == "price_overview":
            return {str(i): self.prices.get(i, {"success": False}) for i in ids}
        n = self.names.get(ids[0])
        return _basic(ids[0], *n) if n else {str(ids[0]): {"success": False}}

NONE = {"success": True, "data": []}
SAMPLE_PRICES = {1000001: _price(39800), 1000002: _price(59900), 1000003: NONE, 1000004: NONE, 1000005: _price(31800)}
SAMPLE_NAMES = {1000001: ("Pixel Farm",), 1000002: ("Star Courier",), 1000003: ("Cloud Kitchen", True),
                1000004: ("Moon Garden", False, True, "2027"), 1000005: ("Tiny Harbor",)}
SAMPLE = ["1000001", "https://store.steampowered.com/app/1000002/Star_Courier/", "1000003", "1000004", "1000005"]

def _app(lines=SAMPLE, prices=None, names=None, **opts):
    f = FakeTime()
    store = FakeStore(SAMPLE_PRICES if prices is None else prices, SAMPLE_NAMES if names is None else names)
    options = dict(OPTIONS, apps=list(lines), **opts)
    rang = []
    a = App(persist=False, now=f.now, mono=f.mono, fetch=store, options=lambda: options, chime=lambda: rang.append(1))
    a.hint_until = 0
    return a, f, store, options, rang

def _run(a, f, secs=100, step=GAP_S):
    for _ in range(int(secs // step)):
        a.feed.step(f.now()); f.go(step)

def previews():
    a, f, store, _, _ = _app(rotate_seconds=0)
    f.t -= 20 * DAY
    store.prices[1000002] = _price(29900, 59900)               # an earlier sale: the lowest this app has seen
    _run(a, f); a.snapshot()
    f.go(6 * DAY)
    store.prices[1000002] = _price(59900)
    _run(a, f); a.snapshot()
    f.go(14 * DAY)
    store.prices[1000002] = _price(35900, 59900)
    _run(a, f)
    flash = a.snapshot()
    a.on_key("F13"); a.hint_until = 0                          # puts the notice away
    card = a.snapshot()
    a.on_key("F14"); a.on_key("F15"); a.on_key("F13"); a.hint_until = 0
    listed = a.snapshot()
    return [("1_sale.png", card), ("2_list.png", listed), ("3_new_discount.png", flash)]

def inside(cv):
    """True when nothing is drawn in the strips left and right of the safe area."""
    for y in range(H):
        if any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]):
            return False
    return True

class FakeGdi:
    """Stands in for GdiText: every letter is 10 pixels wide and 12 high."""
    def width(self, s, px): return 10 * len(s)
    def raster(self, s, px): return 10 * len(s), tuple("f" * (10 * len(s)) for _ in range(12))

class FakeGdi32:
    """Stands in for gdi32 under GdiText itself: notes the lengths it is given and the order of drawing and flushing."""
    def __init__(self):
        self.lengths, self.calls = [], []
    def CreateFontW(self, *a): return 1
    def SelectObject(self, *a): return 1
    def GetTextExtentPoint32W(self, dc, s, n, ref):
        self.lengths.append(n); ref._obj.cx, ref._obj.cy = 8 * n, 12
    def TextOutW(self, dc, x, y, s, n):
        self.lengths.append(n); self.calls.append("draw")
    def GdiFlush(self): self.calls.append("flush")

def _http(code, retry=None):
    return urllib.error.HTTPError(BASE_URL, code, "x", {"Retry-After": retry} if retry else {}, None)

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def draw(s, name):
        check("inside " + name, inside(render(s)), True)
    # keys: chord-only codes, F12 left alone
    check("chord-only keys", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E], False))
    check("chords", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+RIGHT": "F13", "INS+DOWN": "F13", "INS+LEFT": "F14",
                                               "INS+UP": "F14", "INS+ENTER": "F15", "INS+ESC": "QUIT"})
    # what is typed on the store page
    e = [parse_entry(x) for x in ("620", " https://store.steampowered.com/app/620/Portal_2/?snr=1_7 ",
                                  "store.steampowered.com/app/620", "Mine=620",
                                  "https://store.steampowered.com/agecheck/app/620/")]
    check("ids", [x["id"] for x in e], [620] * 5)
    check("slug and label", (e[1]["slug"], e[3]["label"]), ("Portal 2", "Mine"))
    bad = ("abc", "0", "99999999999", "https://example.com/app/620", "https://store.steampowered.com.evil.org/app/620",
           "620&cc=us", "620,621")
    check("refused", [(parse_entry(x)["id"], parse_entry(x)["err"]) for x in bad], [(0, "BAD ENTRY")] * len(bad))
    check("packs", parse_entry("https://store.steampowered.com/sub/123/")["err"], "APPS ONLY")
    check("list", [x["id"] for x in apps_of(["620", "", "# 1", "620", 5, "440"])], [620, 440])
    check("list bounded", (len(apps_of([str(i) for i in range(1, 40)])), apps_of("620")), (MAX_APPS, []))
    check("country", [country_of(x) for x in ("TW", " jp ", "usa", "t1", "", None, 5)], ["tw", "jp", "", "", "", "", ""])
    check("urls", (price_url([1, 2], "tw"), info_url(1, "tw", "english", True)),
          (BASE_URL + "?appids=1,2&cc=tw&filters=price_overview", BASE_URL + "?appids=1&cc=tw&l=english&filters=basic"))
    # answers
    j = {"1": _price(19900, 99900), "2": NONE, "3": {"success": False}, "4": {"success": True, "data": {"price_overview": 5}}}
    got = parse_prices(j, [1, 2, 3, 4, 5])
    check("prices", got, {1: dict(st="price", cur="TWD", init=99900, final=19900, pct=80), 2: dict(st="none"),
                          3: dict(st="gone")})
    for name, junk in (("null", None), ("list", []), ("other", {"9": NONE}), ("odd", {"1": {"success": "yes"}})):
        try:
            parse_prices(junk, [1]); check("junk " + name, "accepted", "ValueError")
        except ValueError:
            pass
    for name, p in (("no currency", {"final": 1}), ("text price", {"currency": "USD", "final": "1"}),
                    ("negative", {"currency": "USD", "final": -1})):
        try:
            parse_price({"success": True, "data": {"price_overview": p}}); check(name, "accepted", "ValueError")
        except ValueError:
            pass
    # the live answers' shape: hundredths even where no decimals are shown ("¥ 9,240" is 924000), a free or unpriced
    # game as "data": [], an unknown id as success false, and many more keys beside the name ("required_age" as text)
    real = {"11": {"success": True, "data": {"price_overview": {"currency": "JPY", "initial": 924000, "final": 600600,
                   "discount_percent": 35, "initial_formatted": "\u00a5 9,240", "final_formatted": "\u00a5 6,006"}}},
            "12": {"success": True, "data": []}, "13": {"success": False}}
    got = parse_prices(real, [11, 12, 13])
    check("live price shape", (money(got[11]["final"], got[11]["cur"]), money(got[11]["init"], got[11]["cur"]),
                               got[12], got[13]), ("6,006", "9,240", dict(st="none"), dict(st="gone")))
    soon = {"11": {"success": True, "data": {"type": "game", "name": "Paper Kite", "steam_appid": 11, "required_age": "18",
                   "is_free": False, "dlc": [1], "release_date": {"coming_soon": True, "date": "\u5f85\u516c\u544a"}}}}
    check("live name shape", parse_info(soon, 11), dict(name="Paper Kite", free=False, soon=True, date="\u5f85\u516c\u544a"))
    check("info", parse_info(_basic(7, "A  Game", True), 7), dict(name="A Game", free=True, soon=False, date=""))
    check("info soon", parse_info(_basic(7, "A", False, True, "Q1 2027"), 7)["date"], "Q1 2027")
    check("info unknown", parse_info({"7": {"success": False}}, 7)["name"], "")
    check("money", [money(*x) for x in ((999, "USD"), (1000, "USD"), (179000, "TWD"), (880000, "JPY"), (123456700, "IDR"),
                                        (5, "EUR"), (None, "USD"), (49950, "TWD"))],
          ["9.99", "10.00", "1,790", "8,800", "1,234,567", "0.05", "--", "499.50"])
    # the lowest seen and when a discount starts
    full = dict(st="price", cur="TWD", init=1000, final=1000, pct=0)
    sale = dict(full, final=500, pct=50)
    r1, s1 = merge(None, dict(sale, at=1), "d1")
    check("first reading never flashes", (s1, r1["low"], r1["since"]), (False, 500, "d1"))
    r2, s2 = merge(r1, dict(full, at=2), "d2")
    r3, s3 = merge(r2, dict(sale, at=3), "d3")
    r4, s4 = merge(r3, dict(sale, at=4), "d4")
    r5, s5 = merge(r4, dict(sale, final=300, pct=70, at=5), "d5")
    r6, s6 = merge(r5, dict(st="none", at=6), "d6")
    r7, s7 = merge(r6, dict(sale, final=300, pct=70, at=7), "d7")
    check("discount starts", [s2, s3, s4, s5, s6, s7], [False, True, False, True, False, False])
    check("low kept", (r5["low"], r6["low"], r7["low"], r7["since"]), (300, 300, 300, "d1"))
    check("launch discount", merge(merge(None, dict(st="none", at=1), "d")[0], dict(sale, at=2), "d")[1], True)
    other, began = merge(r7, dict(sale, cur="USD", at=8), "d8")
    check("new currency starts over", (other["low"], other["since"], began), (500, "d8", False))
    check("saved junk", clean_prices({"a": 1, "b": {"at": "x", "st": "price"}, "c": {"at": 1, "st": "price"}, "d": r7}),
          {"d": r7})
    check("saved junk 2", (clean_prices([1]), clean_info({"a": {"at": 1}, "b": 2})), ({}, {}))
    # asking: one request for all prices, names one by one, spaced, not again before its time
    a, f, store, options, rang = _app(rotate_seconds=0)
    check("first", a.feed.step(f.now()), ("p", [1000001, 1000002, 1000003, 1000004, 1000005]))
    check("spaced", a.feed.step(f.now() + 1), None)
    _run(a, f, 100)
    check("requests", (len(store.asked), sum("price_overview" in u for u in store.asked)), (6, 1))
    s = a.snapshot()
    check("card", (s["mode"], s["kind"], s["price"], s["cur"], s["low"], s["pct"]), ("card", "price", "398", "TWD", "398", 0))
    draw(s, "card")
    kinds = []
    for _ in range(5):
        s = a.snapshot()
        kinds.append(s["kind"])
        draw(dict(s, hint=True), s["kind"]); draw(dict(s, hint=True, hint2=True), s["kind"])
        a.on_key("F13")
    check("kinds", kinds, ["price", "price", "free", "soon", "price"])
    check("hints", (hint_text(False), hint_text(False, True), hint_text(True, True)),
          ("INS NEXT", "INS+ENTER LIST VIEW", "INS+ENTER ONE VIEW"))
    a.on_key("F14"); check("back wraps", a.snapshot()["pos"], 5)
    n0 = len(store.asked)
    _run(a, f, 5 * 3600, 60)
    check("nothing before its time", len(store.asked), n0)
    store.prices[1000001] = _price(19900, 39800)
    _run(a, f, 3600 + 120, 60)
    check("one more request after six hours", len(store.asked), n0 + 1)
    check("silent unless asked for", (a.snapshot()["mode"], len(rang)), ("flash", 0))
    s = a.snapshot()
    check("flash", (s["pct"], s["price"], s["on"], s["more"]), (50, "199", True, 0))
    draw(s, "flash"); f.go(1); o = a.snapshot(); check("blinks", o["on"], False); draw(o, "flash off")
    draw(dict(o, more=3, pct=100, price="", cur="USD"), "flash free")
    a.on_key("F15")
    s = a.snapshot()
    check("a key puts it away, on that game", (s["mode"], s["pos"], s["price"], s["low"], s["lownow"], s["was"]),
          ("card", 1, "199", "199", True, "398"))
    draw(s, "sale card")
    a.on_key("F15")
    s = a.snapshot()
    check("list", (s["mode"], len(s["rows"]), s["cur"]), ("list", ROWS, "TWD"))
    draw(s, "list")
    a.on_key("F14"); s = a.snapshot()
    check("list page", (s["sel"], s["row"], len(s["rows"])), (4, 1, 2))
    draw(s, "list page 2")
    for kind in ("free", "soon", "noprice", "gone", "loading", "blocked", "error", "bad", "price"):
        row = dict(s["rows"][0], kind=kind, note="BAD ENTRY", price="1,234,567" if kind == "price" else "", pct=90,
                   was="9,999,999")
        draw(dict(s, rows=[row] * 3, hint=True), "row " + kind)
    a.on_key("F15")
    # a discount that ends by itself after FLASH_S, with the sound option
    a, f, store, options, rang = _app(sound=True)
    _run(a, f); a.snapshot()
    store.prices[1000002] = _price(100, 59900); store.prices[1000005] = _price(20000, 31800)
    f.go(6 * 3600); _run(a, f)
    check("two starts, one chime", (a.snapshot()["more"], len(rang)), (1, 1))
    f.go(FLASH_S); check("next one", (a.snapshot()["mode"], a.snapshot()["more"]), ("flash", 0))
    f.go(FLASH_S); s = a.snapshot(); check("then back, on the last one", (s["mode"], s["pos"]), ("card", 5))
    p0 = a.snapshot()["pos"]; f.go(16); check("rotates", a.snapshot()["pos"], p0 % 5 + 1)
    a.on_key("F13"); p0 = a.snapshot()["pos"]; f.go(16); check("waits after a key", a.snapshot()["pos"], p0)
    # 429 / 403: stay away, longer each time, and say so
    a, f, store, _, _ = _app(rotate_seconds=0)
    store.fail = _http(429)
    a.feed.step(f.now())
    s = a.snapshot()
    check("blocked", (s["kind"], s["wait"]), ("blocked", 15)); draw(s, "blocked")
    f.go(BLOCK_S - 1); check("still away", a.feed.step(f.now()), None)
    f.go(2); store.fail = _http(403); a.feed.step(f.now())
    check("longer", a.feed.blocked - f.now(), 2 * BLOCK_S)
    check("asked twice only", len(store.asked), 2)
    check("remembered", (a.snapshot()["kind"], a.s["blocked"]), ("blocked", a.feed.blocked))
    check("what the store asks", (block_wait(_http(429, "7200"), 0), block_wait(_http(429, "junk"), 0),
                                  block_wait(_http(429, "999999"), 0)), (7200, BLOCK_S, BLOCK_MAX))
    f.go(2 * BLOCK_S); store.fail = None; _run(a, f)
    check("recovers", (a.snapshot()["kind"], a.feed.strikes), ("price", 0))
    # no connection: error screen, retried later and later; old prices stay and turn old
    a, f, store, _, _ = _app(["1000001"])
    store.fail = OSError("down")
    _run(a, f, 1200)
    s = a.snapshot()
    check("offline", (s["kind"], s["note"], len(store.asked) <= 7), ("error", "OFFLINE", True)); draw(s, "offline")
    store.fail = None; _run(a, f, 3700)
    check("back", a.snapshot()["kind"], "price")
    store.fail = OSError("down"); _run(a, f, 20 * 3600, 60)
    s = a.snapshot(); check("old", (s["kind"], s["old"]), ("price", True)); draw(s, "old")
    # the all-in-one request refused: one game per request instead
    for trouble in (_http(400), ValueError("null")):
        a, f, store, _, _ = _app(SAMPLE[:3])
        store.fail = trouble; a.feed.step(f.now()); store.fail = None; f.go(GAP_S)
        check("falls back to one by one", a.feed.step(f.now()), ("p", [1000001]))
        _run(a, f)
        check("all read", sorted(a.feed.prices), ["tw:1000001", "tw:1000002", "tw:1000003"])
    # country: a history of its own; a bad code asks nothing
    a, f, store, options, _ = _app(["1000001"])
    _run(a, f); a.snapshot()
    options["country"] = "US"; store.prices[1000001] = _price(999, cur="USD"); f.go(10); a.snapshot(); _run(a, f)
    s = a.snapshot(); check("per country", (s["cc"], s["price"], sorted(a.s["prices"])),
                            ("US", "9.99", ["tw:1000001", "us:1000001"]))
    options["country"] = "Taiwan"; f.go(10)
    s = a.snapshot(); check("bad code", (s["mode"], a.feed.job(f.now() + 999999)), ("badcc", None)); draw(s, "badcc")
    options.update(country="tw", every=1, rotate_seconds="x", lang="xx", sound="yes"); f.go(10); a.snapshot()
    check("clamped", (a.every, a.rotate, a.lang, a.sound), (6 * 3600, 15, "tchinese", False))
    # nothing listed, bad lines, unknown game, preorder, giveaway
    a, f, _, _, _ = _app([]); s = a.snapshot(); check("empty", s["mode"], "empty"); draw(s, "empty"); a.on_key("F13")
    a, f, _, _, _ = _app(["nonsense", "https://store.steampowered.com/bundle/1/", "42"], rotate_seconds=0)
    s = a.snapshot(); check("bad line", (s["kind"], s["note"]), ("bad", "BAD ENTRY")); draw(s, "bad")
    a.on_key("F13"); draw(a.snapshot(), "apps only"); a.on_key("F13")
    s = a.snapshot(); check("loading", s["kind"], "loading"); draw(s, "loading")
    _run(a, f); s = a.snapshot(); check("unknown", s["kind"], "gone"); draw(s, "gone")
    a, f, _, _, _ = _app(["1", "2", "3"], prices={1: _price(12345678900, cur="IDR"), 2: _price(0, 5000, "USD"), 3: NONE},
                         names={1: ("A Very Long Game Name: The Complete Definitive Edition", False, True, "2027"),
                                2: ("Gift",), 3: ("Odd",)}, rotate_seconds=0)
    _run(a, f)
    s = a.snapshot(); check("preorder", (s["kind"], s["soon"], s["off"] >= 0), ("price", True, True)); draw(s, "preorder")
    f.go(3); draw(a.snapshot(), "scrolled")
    a.on_key("F13"); s = a.snapshot()
    check("giveaway", (s["kind"], s["pct"], s["low"]), ("free", 100, "FREE")); draw(s, "gift")
    a.on_key("F13"); s = a.snapshot(); check("no price", s["kind"], "noprice"); draw(s, "noprice")
    # a pre-order: its status is read again a day later, and the label goes once it is out
    a, f, store, _, _ = _app(["1"], prices={1: _price(500)}, names={1: ("Soon", False, True, "2027")})
    _run(a, f)
    check("pre-order", a.snapshot()["soon"], True)
    store.names[1] = ("Soon",)
    f.go(INFO_AGAIN_S); _run(a, f); a.snapshot(); _run(a, f)
    check("out now", a.snapshot()["soon"], False)
    # an answer without a name: asked once more at once with filters=basic alone, then left for a while
    a, f, store, _, _ = _app(["1"], prices={1: _price(500)}, names={1: ("",)})
    _run(a, f)
    check("plain retry", [u.rsplit("=", 1)[1] for u in store.asked], ["price_overview", "basic,release_date", "basic"])
    # names in other writing: the Windows font when there is one, Latin letters or the store slug when not
    a, f, _, _, _ = _app(["1"])
    a.text, a.text_ready = FakeGdi(), True
    it = a.item("\u661f\u969b\u90f5\u5dee", 11, 8, R - L + 1)
    cv = Canvas()
    draw_item(cv, it, L, 14, LABEL)
    check("font item", (it[0], it[1], inside(cv)), ("R", 40, True))
    long = a.item("\u661f" * 40, 11, 8, 100, long=True); cv = Canvas(); marquee(cv, long, 33, 14, LABEL)
    check("font scroll", (long[1] <= 250, inside(cv)), (True, True))
    a.text = None
    odd = (("\u661f\u969b\u90f5\u5dee", "Star Courier"), ("\u661f\u969b DELUXE", "x"), ("Caf\u00e9\u2122 \u2019s", "x"))
    check("fallback", [a.item(name, 11, 8, 100, plain=spare)[1] for name, spare in odd], ["STAR COURIER", "DELUXE", "CAFE 'S"])
    # a name in front may hold / ? # ; an address with "=" in it is still an address
    e = [parse_entry(x) for x in ("Fate/stay night=620", "Who?=620", "example.com/app/620?x=5")]
    check("label with slash", [(x["id"], x["label"]) for x in e], [(620, "Fate/stay night"), (620, "Who?"), (0, "")])
    # a garbled answer (a sign-in page) is retried as it was: no day of one-by-one, release_date still asked for
    garbled = json.JSONDecodeError("x", "<html>", 0)
    a, f, store, _, _ = _app(SAMPLE[:3])
    store.fail = garbled; a.feed.step(f.now()); store.fail = None
    check("garbled prices", (a.feed.single_until, a.feed.err.get("p:tw:1000001")), (0.0, "BAD ANSWER"))
    f.go(RETRY_S); check("all again", a.feed.step(f.now()), ("p", [1000001, 1000002, 1000003]))
    a, f, store, _, _ = _app(["1"], prices={1: _price(500)}, names={1: ("Soon", False, True, "2027")})
    a.feed.step(f.now()); f.go(GAP_S); store.fail = garbled; a.feed.step(f.now()); store.fail = None
    f.go(RETRY_S); a.feed.step(f.now())
    check("garbled name", (store.asked[-1].rsplit("=", 1)[1], a.snapshot()["soon"]), ("basic,release_date", True))
    # not sold in the first country: the name is read again in the next one, and once a day while there is none
    a, f, store, options, _ = _app(["7"], prices={}, names={}, rotate_seconds=0)
    _run(a, f); a.snapshot()
    n0 = len(store.asked); f.go(INFO_AGAIN_S); _run(a, f); a.snapshot()
    check("no name: daily", sum("basic" in u for u in store.asked[n0:]), 1)
    check("country kept", clean_info(a.s["info"])["tchinese:7"]["cc"], "tw")
    store.prices[7] = _price(999, cur="USD"); store.names[7] = ("Real Name",)
    options["country"] = "us"; f.go(10); a.snapshot(); _run(a, f)
    check("name after a country change", a.snapshot()["name"][1], "REAL NAME")
    a, f, store, _, _ = _app(["7"], prices={7: _price(500)}, names={}, rotate_seconds=0)
    _run(a, f); a.snapshot(); store.names[7] = ("Late Name",); f.go(INFO_AGAIN_S); _run(a, f)
    check("a price but no name: read again", a.snapshot()["name"][1], "LATE NAME")
    # absurd amounts are refused, and the largest accepted one stays inside the screen
    try:
        parse_price(_price(10 ** 11 + 1)); check("too large", "accepted", "ValueError")
    except ValueError:
        pass
    a, f, _, _, _ = _app(["1"], prices={1: _price(10 ** 11, cur="USD")}, names={1: ("x",)})
    _run(a, f); draw(dict(a.snapshot(), pct=100), "largest price")
    # Windows counts UTF-16 units, and the drawing is finished before the pixels are read
    g = object.__new__(GdiText)
    g.g, g.fonts, g.dc = FakeGdi32(), {}, 0
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.raster("\U00020BB7\u91ce\u5bb6", 11)
    check("utf-16 length and flush", (g.g.lengths, g.g.calls), ([4, 4], ["draw", "flush"]))
    for name, sn in previews():
        draw(sn, name)
    check("preview states", [sn["mode"] for _, sn in previews()], ["card", "list", "flash"])
    print("steamprice sim:", "ok" if ok else "FAILED")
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
