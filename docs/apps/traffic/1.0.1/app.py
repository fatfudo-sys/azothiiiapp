"""ROG AZOTH II Nearby Traffic.

A small map of the roads around you (OpenStreetMap, darkened for the screen) with the freeways drawn in live
congestion colours from Taiwan's MOTC TDX open data platform: green flowing, yellow busy, orange slow, red jammed.
A second view lists the slowest freeway sections nearby ("國1 南向 台北-三重 23 KM/H"), a third explains the colours.
Live traffic needs a free TDX account: put its client ID and secret on the store page. Without them the map still shows.
Keys (only these are swallowed, normal typing is untouched):
  INS next view (MAP / SLOWEST / LEGEND)   INS+LEFT / INS+RIGHT pan west / east   INS+UP / INS+DOWN pan north / south
  INS+ENTER zoom (11 / 12 / 13 / 14)   INS+BACKSPACE back to my place
  spare keys: F9 next view   F10 zoom   F11 back   F12 quit
Map: OpenStreetMap tiles (tile.openstreetmap.org, (c) OpenStreetMap contributors, ODbL), at most 2 x 2 tiles for the
view, each kept on disk for at least 7 days. Traffic: MOTC TDX freeway live traffic, section names and shapes
(tdx.transportdata.tw), every 2-5 minutes. Location: the store page's choice, or AUTO (approximate, from this PC's
internet address via ipwho.is / geojs.io). The TDX token stays in memory and is never shown or written anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, math, os, queue, re, shutil, struct, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request, zlib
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
APP = "traffic"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}   # F13-F16: keys
REPEAT = (0x7C, 0x7D, 0x7E, 0x7F)                                                                # the keyboard lacks
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+LEFT": "F13", "INS+RIGHT": "F14",
            "INS+UP": "F15", "INS+DOWN": "F16"}
VIEWS = ("map", "slowest", "legend")
ZOOMS = (11, 12, 13, 14)                 # tile zoom; tiles are shown at half size, so the view is 16 / 8 / 4 / 2 km wide
EVERY_MIN = (2, 3, 5)
OPT_DEFAULTS = {"place": "auto", "latlon": "", "zoom": 12, "every": 3, "tdx_id": "", "tdx_secret": ""}
MAP_TOP, MAP_H = 11, 65                   # the map fills rows 11..75 of the safe area
VW = X1 - X0 + 1
HALF = 128                                # a 256 px tile shown at half size
PAN_X, PAN_Y = 40, 24                     # one pan step in screen pixels
PAN_MAX = 0.003                           # how far the view may wander from home, in world units (about 100 km)
OPT_S, HINT_S, WORK_S = 5.0, 6.0, 1.0
UA = "AzothNearbyTraffic/1.0 (ROG AZOTH II keyboard screen app; +https://fatfudo-sys.github.io/azothiiiapp/)"
TILE_URL = "https://tile.openstreetmap.org/%d/%d/%d.png"
TILE_DAYS, TILE_KEEP_DAYS, TILE_FILES = 7, 30, 400      # fresh for 7 days, deleted after 30 or beyond 400 files
TDX = "https://tdx.transportdata.tw"
TOKEN_URL = TDX + "/auth/realms/TDXConnect/protocol/openid-connect/token"
LIVE_URL = TDX + "/api/basic/v2/Road/Traffic/Live/Freeway?%24format=JSON"
SECTION_URL = TDX + "/api/basic/v2/Road/Traffic/Section/Freeway?%24format=JSON"
SHAPE_URL = TDX + "/api/basic/v2/Road/Traffic/SectionShape/Freeway?%24format=JSON"
STATIC_DAYS = 7                           # section names and shapes rarely change
NEAR_KM = 25                              # the SLOWEST list looks this far from the middle of the view
ROW_PX, ROW_W = 11, 98                    # its Chinese: text height and the width left of the speed
EARTH_KM = 40075.0
LEVEL_COLOUR = (GRAY2, SYS_GREEN, SYS_YELLOW, SYS_ORANGE, SYS_RED)
LEVEL_TEXT = (("NO DATA", ""), ("80+", "FLOWING"), ("60-79", "BUSY"), ("40-59", "SLOW"), ("UNDER 40", "JAMMED"))
EMPTY_PX = bytes((16, 14, 14))            # blue, green, red of map area without a tile
DIRS = {"N": "北向", "S": "南向", "E": "東向", "W": "西向"}
# key, Chinese, English, latitude, longitude (city centres and a few places near freeway interchanges)
PLACES = (("taipei", "台北車站", "TAIPEI", 25.0478, 121.5170), ("neihu", "台北內湖", "NEIHU", 25.0796, 121.5752),
          ("banqiao", "新北板橋", "BANQIAO", 25.0143, 121.4672), ("xizhi", "新北汐止", "XIZHI", 25.0632, 121.6420),
          ("linkou", "新北林口", "LINKOU", 25.0775, 121.3892), ("keelung", "基隆", "KEELUNG", 25.1283, 121.7419),
          ("taoyuan", "桃園", "TAOYUAN", 24.9936, 121.3010), ("zhongli", "中壢", "ZHONGLI", 24.9537, 121.2257),
          ("hsinchu", "新竹", "HSINCHU", 24.8039, 120.9647), ("zhubei", "竹北", "ZHUBEI", 24.8387, 121.0177),
          ("miaoli", "苗栗", "MIAOLI", 24.5602, 120.8214), ("taichung", "台中", "TAICHUNG", 24.1477, 120.6736),
          ("changhua", "彰化", "CHANGHUA", 24.0809, 120.5385), ("nantou", "南投", "NANTOU", 23.9157, 120.6839),
          ("douliu", "斗六", "DOULIU", 23.7092, 120.5434), ("chiayi", "嘉義", "CHIAYI", 23.4801, 120.4491),
          ("tainan", "台南", "TAINAN", 22.9997, 120.2270), ("kaohsiung", "高雄", "KAOHSIUNG", 22.6273, 120.3014),
          ("pingtung", "屏東", "PINGTUNG", 22.6762, 120.4929), ("yilan", "宜蘭", "YILAN", 24.7570, 121.7533),
          ("hualien", "花蓮", "HUALIEN", 23.9872, 121.6015), ("taitung", "台東", "TAITUNG", 22.7583, 121.1444))
PLACE_BY_KEY = {p[0]: p for p in PLACES}

# ---------------------------------------------------------------- map maths (Web Mercator, as the OSM tiles use)
def world(lat, lon):
    """(u, v) in 0..1: the whole world as one square, u east, v south."""
    lat = max(-85.05112878, min(85.05112878, lat))
    s = math.sin(math.radians(lat))
    return ((lon + 180.0) / 360.0) % 1.0, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)

def latlon(u, v):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v)))), u * 360.0 - 180.0

def tile_of(lat, lon, z):
    u, v = world(lat, lon)
    n = 2 ** z
    return min(n - 1, int(u * n)), min(n - 1, max(0, int(v * n)))

def view_box(u, v, z):
    """(left, top, scale): the view's top-left corner in half-size tile pixels, and pixels per world unit."""
    scale = HALF * 2 ** z
    return int(math.floor(u * scale - VW / 2.0)), int(math.floor(v * scale - MAP_H / 2.0)), scale

def view_tiles(left, top, z):
    """The tiles (z, x, y) under the view: never more than 2 x 2."""
    n = 2 ** z
    xs = range(left // HALF, (left + VW - 1) // HALF + 1)
    ys = range(max(0, top // HALF), min(n - 1, (top + MAP_H - 1) // HALF) + 1)
    return [(z, x % n, y) for y in ys for x in xs]

def compose(tiles, left, top, z):
    """The map area as bytes (MAP_H rows of VW pixels, blue-green-red) cut from half-size tiles {(z, x, y): frame}."""
    n, out = 2 ** z, bytearray()
    for r in range(MAP_H):
        yy = top + r
        ty, iy = yy // HALF, yy % HALF
        xx = left
        while xx < left + VW:
            tx, ix = xx // HALF, xx % HALF
            take = min(HALF - ix, left + VW - xx)
            f = tiles.get((z, tx % n, ty)) if 0 <= ty < n else None
            if f:
                i = (iy * HALF + ix) * 3
                out += f[i:i + take * 3]
            else:
                out += EMPTY_PX * take
            xx += take
    return bytes(out)

_dark = {}

def dark_rgb(r, g, b):
    """An OpenStreetMap colour turned into a dark map: pale land nearly black, white streets grey, coloured main roads
    a muted version of their colour, water and parks dark blue and green, dark labels light."""
    lum = (r * 299 + g * 587 + b * 114) // 1000
    hi, lo = max(r, g, b), min(r, g, b)
    if r == hi and hi - lo > 40 and lum > 150:
        base = 46.0                                       # motorway, trunk, primary ...
    elif lum >= 252:
        base = 64.0                                       # streets
    elif lum >= 244:
        base = 18.0 + (lum - 244) * 46.0 / 8.0            # the soft edges of streets
    elif lum >= 228:
        base = 18.0                                       # land
    elif lum >= 150:
        base = 18.0 + (228 - lum) * 0.2                   # buildings, water, parks
    else:
        base = 70.0 + (150 - lum) * 0.8                   # labels
    return tuple(max(0, min(255, int(base + (c - lum) * 0.4))) for c in (r, g, b))

def dark_frame(frame):
    """A tile frame (blue, green, red bytes) in the dark style."""
    out = bytearray(len(frame))
    for i in range(0, len(frame) - 2, 3):
        key = frame[i:i + 3]
        c = _dark.get(key)
        if c is None:
            if len(_dark) > 20000:
                _dark.clear()
            r, g, b = dark_rgb(key[2], key[1], key[0])
            c = _dark[key] = bytes((b, g, r))
        out[i:i + 3] = c
    return bytes(out)

def decode_tile(data):
    """PNG bytes of a 256 px tile -> a half-size frame in the dark style, or None."""
    f = load_frame(data, HALF, HALF, "fill")
    return dark_frame(f) if f and len(f) == HALF * HALF * 3 else None

# ---------------------------------------------------------------- fetching
class HttpError(Exception):
    def __init__(self, code):
        super().__init__("HTTP %d" % code)
        self.code = code

def http_get(url, headers=None, data=None, limit=4_000_000, timeout=25):
    """GET (or POST with data) -> the body as bytes, gzip undone. Errors carry the status only (never a header)."""
    h = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise HttpError(e.code) from None
    if body[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(47)
        body = d.decompress(body, limit + 1)
        if d.unconsumed_tail:
            raise ValueError("response too large")
    if len(body) > limit:
        raise ValueError("response too large")
    return body

def locate():
    """(lat, lon) of this PC's internet address, city level."""
    try:
        j = http_json("https://ipwho.is/?fields=success,latitude,longitude")
        if j.get("success") and j.get("latitude") is not None:
            return float(j["latitude"]), float(j["longitude"])
    except Exception:
        pass
    j = http_json("https://get.geojs.io/v1/ip/geo.json")
    return float(j["latitude"]), float(j["longitude"])

class TileStore:
    """OpenStreetMap tiles on disk, in the app's data folder: fresh for TILE_DAYS, then fetched again when needed."""
    def __init__(self, folder):
        self.dir = folder
    def path(self, z, x, y):
        return os.path.join(self.dir, "%d_%d_%d.png" % (z, x, y))
    def read(self, key, now):
        """(bytes or None, still fresh?)"""
        p = self.path(*key)
        try:
            age = now - os.stat(p).st_mtime
            with open(p, "rb") as f:
                return f.read(2_000_000), age < TILE_DAYS * 86400
        except OSError:
            return None, False
    def write(self, key, data):
        try:
            os.makedirs(self.dir, exist_ok=True)
            p = self.path(*key)
            with open(p + ".tmp", "wb") as f:
                f.write(data)
            os.replace(p + ".tmp", p)
        except OSError:
            pass
    def prune(self, now):
        """Delete tiles not used for TILE_KEEP_DAYS, and the oldest beyond TILE_FILES."""
        try:
            files = []
            for name in os.listdir(self.dir):
                if name.endswith(".png"):
                    p = os.path.join(self.dir, name)
                    files.append((os.stat(p).st_mtime, p))
            files.sort(reverse=True)
            for i, (t, p) in enumerate(files):
                if i >= TILE_FILES or now - t > TILE_KEEP_DAYS * 86400:
                    os.remove(p)
        except OSError:
            pass

class TdxAuth:
    """The TDX access token (OAuth client credentials), kept in memory until shortly before it expires."""
    def __init__(self, post):
        self.post, self.tok, self.exp, self.who, self.fetches = post, None, 0.0, None, 0
    def token(self, cid, secret, now):
        if self.tok and self.who == (cid, secret) and now < self.exp - 120:
            return self.tok
        self.tok = None
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid,
                                       "client_secret": secret}).encode()
        self.fetches += 1
        j = json.loads(self.post(TOKEN_URL, body).decode("utf-8"))
        tok = j.get("access_token") if isinstance(j, dict) else None
        if not isinstance(tok, str) or not tok:
            raise ValueError("no token in the answer")
        life = j.get("expires_in")
        life = float(life) if isinstance(life, (int, float)) and life > 0 else 3600.0
        self.tok, self.exp, self.who = tok, now + life, (cid, secret)
        return tok
    def drop(self):
        self.tok = None

# ---------------------------------------------------------------- TDX data
def items(j, *names):
    """The list of records in a TDX answer: under one of `names`, or the answer itself when it is a list."""
    if isinstance(j, list):
        return [x for x in j if isinstance(x, dict)]
    if isinstance(j, dict):
        for n in names:
            if isinstance(j.get(n), list):
                return [x for x in j[n] if isinstance(x, dict)]
    return []

def road_short(name):
    """國道1號 -> 國1, 國道3甲 -> 國3甲, 台61線 -> 台61; anything else: its first characters."""
    s = str(name or "").strip()
    m = re.match(r"^國道\s*(\d+)\s*號?(甲|乙)?", s)
    if m:
        return "國" + m.group(1) + (m.group(2) or "")
    m = re.match(r"^[台臺](\d+)(甲|乙)?線?", s)
    if m:
        return "台" + m.group(1) + (m.group(2) or "")
    return s[:4]

def road_num(short):
    """國3甲 -> 3A, for the English fallback."""
    return "".join(ch for ch in short if ch.isdigit()) + ("A" if "甲" in short else "B" if "乙" in short else "")

def parse_wkt(s):
    """LINESTRING / MULTILINESTRING text -> lists of (lon, lat); anything unreadable is skipped."""
    out = []
    for part in re.findall(r"\(([^()]+)\)", str(s or "")):
        pts = []
        for pair in part.split(","):
            xy = pair.split()
            try:
                lon, lat = float(xy[0]), float(xy[1])
            except (IndexError, ValueError):
                continue
            if -180 <= lon <= 180 and -85 <= lat <= 85:
                pts.append((lon, lat))
        if len(pts) >= 2:
            out.append(pts)
    return out

def parse_static(sec_j, shape_j):
    """{SectionID: [road, direction, name, km, lines]}: lines are lists of [u, v] world points (shapes thinned to
    about 30 m). Sections without a usable shape are left out."""
    shapes = {}
    for sh in items(shape_j, "SectionShapes", "SectionShapeList"):
        sid = str(sh.get("SectionID") or "").strip()
        lines = parse_wkt(sh.get("Geometry"))
        if sid and lines:
            shapes[sid] = lines
    out = {}
    for s in items(sec_j, "Sections", "SectionList"):
        sid = str(s.get("SectionID") or "").strip()
        if sid not in shapes:
            continue
        rs = s.get("RoadSection") if isinstance(s.get("RoadSection"), dict) else {}
        a, b = str(rs.get("Start") or "").strip(), str(rs.get("End") or "").strip()
        name = ("%s-%s" % (a, b)) if a and b else str(s.get("SectionName") or "").strip()
        mile = s.get("SectionMile") if isinstance(s.get("SectionMile"), dict) else {}
        km = re.match(r"^\s*(\d+(?:\.\d+)?)\s*K", str(mile.get("StartKM") or ""))
        lines = []
        for pts in shapes[sid]:
            keep = []
            for lon, lat in pts:
                u, v = world(lat, lon)
                if not keep or abs(u - keep[-1][0]) + abs(v - keep[-1][1]) > 3e-7 or (lon, lat) == pts[-1]:
                    keep.append([round(u, 8), round(v, 8)])
            lines.append(keep)
        d = str(s.get("RoadDirection") or "").strip().upper()
        out[sid] = [road_short(s.get("RoadName")), d if d in DIRS else "", name[:20], km.group(1) if km else "", lines]
    return out

def parse_live(j):
    """({SectionID: (speed km/h or -1, congestion level text)}, "HH:MM" of the data or "")."""
    out = {}
    for t in items(j, "LiveTraffics", "LiveTrafficList"):
        sid = str(t.get("SectionID") or "").strip()
        if not sid:
            continue
        sp = t.get("TravelSpeed")
        try:
            sp = float(sp)
        except (TypeError, ValueError):
            sp = -1.0
        lv = t.get("CongestionLevel", t.get("CongestionLevelID", ""))
        out[sid] = (sp if 0 < sp < 250 else -1.0, str(lv if lv is not None else "").strip())
    at = j.get("UpdateTime") or j.get("SrcUpdateTime") if isinstance(j, dict) else ""
    m = re.search(r"T(\d\d):(\d\d)", str(at or ""))
    return out, ("%s:%s" % m.groups()) if m else ""

def level_of(speed, level=""):
    """0 no data, 1 flowing (80+ km/h), 2 busy (60-79), 3 slow (40-59), 4 jammed (under 40). The speed decides;
    without one, TDX's own congestion level (1-5) does."""
    if isinstance(speed, (int, float)) and 0 < speed < 250:
        return 1 if speed >= 80 else 2 if speed >= 60 else 3 if speed >= 40 else 4
    return {"1": 1, "2": 2, "3": 3, "4": 4, "5": 4}.get(str(level).strip(), 0)

def project(line, left, top, scale, side=1.3):
    """World points -> screen points, shifted `side` pixels to the right of the direction of travel, so that the two
    directions of a freeway show side by side."""
    pts = [((u * scale - left) + X0, (v * scale - top) + MAP_TOP) for u, v in line]
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    d = math.hypot(x1 - x0, y1 - y0)
    if d > 0:
        ox, oy = -(y1 - y0) / d * side, (x1 - x0) / d * side     # screen y grows downwards: right of travel
        pts = [(x + ox, y + oy) for x, y in pts]
    return tuple((round(x, 1), round(y, 1)) for x, y in pts)

def visible(pts):
    return any(X0 - 4 <= x <= X1 + 4 for x, _ in pts) and any(MAP_TOP - 4 <= y <= MAP_TOP + MAP_H + 4 for _, y in pts)

def clip_pts(pts):
    """Points of a polyline near the view only (long shapes would cost drawing time off screen)."""
    keep = [i for i, (x, y) in enumerate(pts) if X0 - 30 <= x <= X1 + 30 and MAP_TOP - 30 <= y <= MAP_TOP + MAP_H + 30]
    if not keep:
        return pts
    return pts[max(0, keep[0] - 1):keep[-1] + 2]

def parse_options(o):
    """(place key or "custom" / "auto", lat, lon, zoom, every minutes, client id, secret), all validated."""
    o = o if isinstance(o, dict) else {}
    ll = str(o.get("latlon") or "").replace("，", ",").strip()
    lat = lon = None
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$", ll)
    if m and abs(float(m.group(1))) <= 85 and abs(float(m.group(2))) <= 180:
        key, lat, lon = "custom", float(m.group(1)), float(m.group(2))
    elif o.get("place") in PLACE_BY_KEY:
        key = o["place"]
        lat, lon = PLACE_BY_KEY[key][3], PLACE_BY_KEY[key][4]
    else:
        key = "auto"
    z = o.get("zoom")
    z = int(z) if isinstance(z, (int, float)) and int(z) in ZOOMS else OPT_DEFAULTS["zoom"]
    ev = o.get("every")
    ev = int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_MIN else OPT_DEFAULTS["every"]
    cid = str(o.get("tdx_id") or "").strip()[:200]
    sec = str(o.get("tdx_secret") or "").strip()[:200]
    return key, lat, lon, z, ev, cid, sec

def backoff(fails):
    """Seconds to wait after `fails` failures in a row: 1, 2, 4 ... minutes, at most 15."""
    return min(900, 60 * 2 ** max(0, fails - 1))

# ---------------------------------------------------------------- Chinese text (the approach of the news and horoscope apps)
def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows."""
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
                self.missing.add((px, ch))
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
    def fit(self, s, px, width):
        """A raster of s, shortened until it is at most `width` pixels wide; None when GDI fails."""
        key = (s, px, width)
        if key not in self.cache:
            if len(self.cache) > 200:
                self.cache.clear()
            try:
                while len(s) > 1 and self.text.width(s, px) > width:
                    s = s[:-1]
                self.cache[key] = self.text.raster(s, px)
            except Exception:
                self.text = None
                return None
        return self.cache[key]

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; nothing outside the safe area."""
    _, rows = r
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, mono=time.monotonic, options=None, get=None, post=None, locate_fn=None,
                 store=None, decode=None, text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        self.get = get or (lambda url, headers=None: http_get(url, headers, limit=40_000_000))
        self.auth = TdxAuth(post or (lambda url, body: http_get(
            url, {"Content-Type": "application/x-www-form-urlencoded"}, body, limit=100_000)))
        self.locate = locate_fn or locate
        folder = os.path.dirname(SAVE)
        self.store = store if store is not None else (TileStore(os.path.join(folder, "osm_tiles")) if persist else None)
        self.static_path = os.path.join(folder, "azoth_traffic_freeway.json") if persist else None
        self.decode = decode or decode_tile
        self.zh = Zh(text)
        d = {"view": 0, "zoom": OPT_DEFAULTS["zoom"], "pan_u": 0.0, "pan_v": 0.0, "home": "", "opt_zoom": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["view"] < len(VIEWS):
            self.s["view"] = 0
        if self.s["zoom"] not in ZOOMS:
            self.s["zoom"] = OPT_DEFAULTS["zoom"]
        self.s["pan_u"] = max(-PAN_MAX, min(PAN_MAX, float(self.s["pan_u"])))
        self.s["pan_v"] = max(-PAN_MAX, min(PAN_MAX, float(self.s["pan_v"])))
        self.place, self.lat, self.lon, self.every, self.cid, self.secret = "auto", None, None, 3, "", ""
        self.opt_at = -1e9
        self.auto = None                                       # (lat, lon) found from the internet address
        self.wait = {}                                         # what -> (failures in a row, next try at)
        self.tiles, self.tile_err = {}, ""
        self.sections, self.live, self.live_at, self.data_time = None, None, 0.0, ""
        self.tdx_err, self.bad_key, self.key_seen = "", False, ("", "")
        self.scene_key, self.scene_ref, self.scene = None, (), None
        self.stop_flag, self.wake = threading.Event(), threading.Event()
        m = mono()
        self.hint_from, self.hint_until = m, m + HINT_S
    # ---- options and the view
    def _opts(self, force=False):
        m = self.mono()
        if m < self.opt_at and not force:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
        except Exception:
            o = {}
        key, lat, lon, z, ev, cid, sec = parse_options(o)
        home = key if key != "custom" else "%.4f,%.4f" % (lat, lon)
        if home != self.s["home"]:                             # a new place: start from its middle
            self.s.update(home=home, pan_u=0.0, pan_v=0.0)
        if z != self.s["opt_zoom"]:                            # the store page's zoom wins once each time it changes
            self.s.update(zoom=z, opt_zoom=z)
        if (cid, sec) != self.key_seen:                        # new credentials: try again at once
            self.key_seen, self.bad_key = (cid, sec), False
            self.wait.pop("token", None); self.wait.pop("static", None); self.wait.pop("live", None)
            self.auth.drop()
            self.wake.set()
        self.place, self.lat, self.lon, self.every, self.cid, self.secret = key, lat, lon, ev, cid, sec
    def home(self):
        """(lat, lon) of the chosen place, or None while AUTO has not found one."""
        if self.place == "auto":
            return self.auto
        return self.lat, self.lon
    def centre(self):
        h = self.home()
        if h is None:
            return None
        u, v = world(*h)
        return (u + self.s["pan_u"]) % 1.0, max(0.0, min(1.0, v + self.s["pan_v"]))
    def view_keys(self):
        c = self.centre()
        if c is None:
            return []
        left, top, _ = view_box(c[0], c[1], self.s["zoom"])
        return view_tiles(left, top, self.s["zoom"])
    def due(self, what, now):
        return now >= self.wait.get(what, (0, 0.0))[1]
    def failed(self, what, now, pause=None):
        fails = self.wait.get(what, (0, 0.0))[0] + 1
        self.wait[what] = (fails, now + (pause if pause is not None else backoff(fails)))
    # ---- the background work: one network request per call at most
    def work(self, now):
        """Find the place, then the tiles under the view, then the TDX data. Returns what it fetched ("" if nothing)."""
        if self.place == "auto" and self.auto is None:
            if not self.due("locate", now):
                return ""
            try:
                lat, lon = self.locate()
                if not (-85 <= lat <= 85 and -180 <= lon <= 180):
                    raise ValueError("bad location")
                self.auto = (lat, lon)
                self.wait.pop("locate", None)
            except Exception:
                self.failed("locate", now)
            return "locate"
        for key in self.view_keys():
            if key in self.tiles:
                continue
            data, fresh = self.store.read(key, now) if self.store else (None, False)
            if data is not None and fresh and self._put_tile(key, data):
                continue
            if not self.due(key, now):
                if data is not None:
                    self._put_tile(key, data)                  # waiting after a failure: the old tile meanwhile
                continue
            try:
                new = self.get(TILE_URL % key, None)
                if not self._put_tile(key, new):
                    raise ValueError("unreadable tile")
                if self.store:
                    self.store.write(key, new)
                self.wait.pop(key, None)
                self.tile_err = ""
            except Exception as e:
                self.tile_err = type(e).__name__
                self.failed(key, now)
                if data is not None:
                    self._put_tile(key, data)                  # an old tile is better than none
            return "tile"
        return self._tdx_work(now)
    def _put_tile(self, key, data):
        try:
            f = self.decode(data)
        except Exception:
            f = None
        if not f:
            return False
        t = dict(self.tiles)                                   # replaced as a whole: snapshot() may be reading it
        t[key] = f
        for k in list(t)[:-12]:                                # keep the dozen most recent tiles
            del t[k]
        self.tiles = t
        return True
    def _tdx(self, url, now):
        """A TDX answer as JSON; a refused token is fetched again once."""
        for attempt in (0, 1):
            try:
                tok = self.auth.token(self.cid, self.secret, now)
            except HttpError as e:
                if e.code in (400, 401, 403):
                    self.bad_key = True
                raise
            try:
                return json.loads(self.get(url, {"authorization": "Bearer " + tok, "Accept": "application/json"}))
            except HttpError as e:
                if e.code != 401 or attempt:
                    raise
                self.auth.drop()
    def _tdx_work(self, now):
        if not (self.cid and self.secret) or self.bad_key:
            return ""
        if self.sections is None:
            if not self.due("static", now):
                return ""
            cached = self._read_static(now)
            if cached is not None and cached[1]:
                self.sections = cached[0]
                return ""
            try:
                sec = self._tdx(SECTION_URL, now)
                shape = self._tdx(SHAPE_URL, now)
                self.sections = parse_static(sec, shape)
                if not self.sections:
                    raise ValueError("no sections")
                self._write_static(now)
                self.wait.pop("static", None)
            except Exception as e:
                self.tdx_err = "KEY" if self.bad_key else type(e).__name__
                self.failed("static", now, 600 if self.bad_key else None)
                if cached is not None:
                    self.sections = cached[0]
            return "static"
        if now - self.live_at < self.every * 60 or not self.due("live", now):
            return ""
        try:
            live, at = parse_live(self._tdx(LIVE_URL, now))
            if not live:
                raise ValueError("no live data")
            self.live, self.live_at, self.data_time, self.tdx_err = live, now, at, ""
            self.wait.pop("live", None)
        except Exception as e:
            self.tdx_err = "KEY" if self.bad_key else type(e).__name__
            self.failed("live", now, 600 if self.bad_key else None)
        return "live"
    def _read_static(self, now):
        """(sections, still fresh?) from the disk cache, or None."""
        if not self.static_path:
            return None
        try:
            with open(self.static_path, encoding="utf-8") as f:
                d = json.load(f)
            secs = d["sections"]
            if not isinstance(secs, dict) or not secs:
                return None
            return secs, now - float(d["at"]) < STATIC_DAYS * 86400
        except (OSError, ValueError, KeyError, TypeError):
            return None
    def _write_static(self, now):
        if self.static_path:
            try:
                with open(self.static_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump({"at": now, "sections": self.sections}, f, ensure_ascii=False, separators=(",", ":"))
                os.replace(self.static_path + ".tmp", self.static_path)
            except OSError:
                pass
    def _run(self):
        if self.store:
            self.store.prune(self.now())
        while not self.stop_flag.is_set():
            try:
                did = self.work(self.now())
            except Exception:                                  # never let the worker die
                did = ""
            self.wake.wait(0.2 if did == "tile" else WORK_S)
            self.wake.clear()
    def start(self):
        self._opts(True)
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stop_flag.set(); self.wake.set()
        if self.persist:
            save_settings(self.s)
    # ---- keys
    def on_key(self, key):
        self._opts()
        z = self.s["zoom"]
        step_u, step_v = PAN_X / (HALF * 2.0 ** z), PAN_Y / (HALF * 2.0 ** z)
        if key == "F9":
            self.s["view"] = (self.s["view"] + 1) % len(VIEWS)
        elif key == "F10":
            self.s["zoom"] = ZOOMS[(ZOOMS.index(z) + 1) % len(ZOOMS)] if z in ZOOMS else ZOOMS[0]
        elif key == "F11":
            self.s.update(pan_u=0.0, pan_v=0.0, view=0)
        elif key in ("F13", "F14", "F15", "F16"):
            du = {"F13": -step_u, "F14": step_u}.get(key, 0.0)
            dv = {"F15": -step_v, "F16": step_v}.get(key, 0.0)
            self.s["pan_u"] = max(-PAN_MAX, min(PAN_MAX, self.s["pan_u"] + du))
            self.s["pan_v"] = max(-PAN_MAX, min(PAN_MAX, self.s["pan_v"] + dv))
            self.s["view"] = 0
        if self.persist:
            save_settings(self.s)
        m = self.mono()
        self.hint_from, self.hint_until = m, m + HINT_S
        self.wake.set()                                        # the worker fetches the new tiles at once
    # ---- the picture
    def _scene(self, c, z):
        """(map bytes or None, segments, my place on screen or None, slowest rows): kept until something changes."""
        ref, key = (self.tiles, self.sections, self.live), (c, z, self.home())
        if key == self.scene_key and all(x is y for x, y in zip(ref, self.scene_ref)):
            return self.scene
        tiles, secs, live = ref
        left, top, scale = view_box(c[0], c[1], z)
        bg = compose(tiles, left, top, z) if tiles else None
        segs, near = [], []
        lat0 = latlon(*c)[0]
        km_per = EARTH_KM * math.cos(math.radians(lat0))
        for sid, sec in (secs or {}).items():
            try:
                road, d, name, km, lines = sec
                sp, lv = (live or {}).get(sid, (-1.0, ""))
                level = level_of(sp, lv) if live else 0
                for line in lines:
                    pts = project(line, left, top, scale)
                    if visible(pts):
                        segs.append((level, clip_pts(pts)))
                if live and sp > 0:
                    mu, mv = lines[0][len(lines[0]) // 2]
                    dist = math.hypot(mu - c[0], mv - c[1]) * km_per
                    if dist <= NEAR_KM:
                        near.append((sp, road, d, name, km, level_of(sp, lv)))
            except (TypeError, ValueError, IndexError):
                continue                                       # one odd section is skipped, not the map
        segs.sort(key=lambda s: s[0])                          # the jams are drawn last, on top
        near.sort(key=lambda r: (r[0], r[1], r[2]))
        h = self.home()
        mark = None
        if h:
            hu, hv = world(*h)
            mx, my = (hu * scale - left) + X0, (hv * scale - top) + MAP_TOP
            if X0 + 3 <= mx <= X1 - 3 and MAP_TOP + 3 <= my <= MAP_TOP + MAP_H - 3:
                mark = (round(mx, 1), round(my, 1))
        self.scene_key, self.scene_ref, self.scene = key, ref, (bg, tuple(segs), mark, tuple(near[:4]))
        return self.scene
    def status(self):
        """What the map has to say instead of (or besides) traffic: a tuple of lines, or ()."""
        if not (self.cid and self.secret):
            return ("ADD TDX KEY", "ON THE STORE PAGE")
        if self.bad_key:
            return ("TDX KEY REFUSED", "CHECK STORE PAGE")
        if self.live is None:
            return ("TDX: " + self.tdx_err.upper()[:12],) if self.tdx_err else ("LOADING TRAFFIC",)
        return ()
    def snapshot(self):
        self._opts()
        m, now = self.mono(), self.now()
        view, z = VIEWS[self.s["view"]], self.s["zoom"]
        hint = 0 if m >= self.hint_until else min(3, 1 + int((m - self.hint_from) * 3 / HINT_S))
        old = self.live is not None and (now - self.live_at > self.every * 60 * 2 + 60)     # two updates missed
        base = dict(view=view, zoom=z, hint=hint, msg=self.status(), time=self.data_time, old=old,
                    place=self.place, every=self.every)
        c = self.centre()
        if c is None:
            return dict(base, wait="LOCATING" if self.place == "auto" else "NO PLACE", bg=None, segs=(), mark=None,
                        rows=())
        bg, segs, mark, near = self._scene(c, z)
        rows = ()
        if view == "slowest":
            zh = self.zh.ok()
            out = []
            for sp, road, d, name, km, level in near:
                text = ("%s%s %s" % (road, DIRS.get(d, ""), name)).strip() if zh else ""
                r = self.zh.fit(text, ROW_PX, ROW_W) if zh else None
                en = "%s %s %s" % ("FWY " + road_num(road), d, (km + "K") if km else "")
                out.append((r, en.strip(), int(round(sp)), level))
            rows = tuple(out)
        return dict(base, wait="", bg=bg if view == "map" else None, segs=segs if view == "map" else (),
                    mark=mark if view == "map" else None, rows=rows, near=len(near))

# ---------------------------------------------------------------- drawing
def copyright_mark(cv, x, y, color):
    """A small (c) sign: the smooth typeface has none."""
    cv.ring(x + 3.5, y + 3.5, 3.2, 1.0, color)
    cv.ring(x + 3.5, y + 3.5, 1.3, 1.0, color, 0.72, 40)

def hint_text(stage):
    if stage == 1:
        return "%s NEXT VIEW" % ins_label("F9", INS_KEYS)
    if stage == 2:
        return "%s ZOOM" % ins_label("F10", INS_KEYS)
    return "INS+ARROWS MOVE"

def map_right(s):
    """The header's right side on the map: the time of the traffic data (or OLD) and the zoom."""
    return ("OLD " if s["old"] else (s["time"] + " ") if s["time"] else "") + "Z%d" % s["zoom"]

def legend_line(s):
    return "MOTC TDX  EVERY %d MIN" % s["every"]

def render_map(cv, s):
    if s["bg"]:
        bg = s["bg"]
        for r in range(MAP_H):
            i = ((MAP_TOP + r) * W + X0) * 3
            cv.px[i:i + VW * 3] = bg[r * VW * 3:(r + 1) * VW * 3]
    for level, pts in s["segs"]:
        cv.polyline(list(pts), 2.0, LEVEL_COLOUR[level])
    if s["mark"]:
        x, y = s["mark"]
        cv.dot(x, y, 3.2, (0, 0, 0))
        cv.dot(x, y, 2.2, LABEL)
    cv.rect(0, 0, W, MAP_TOP, BLACK)                          # whatever crossed the edges of the map goes
    cv.rect(0, MAP_TOP + MAP_H, W, H - MAP_TOP - MAP_H, BLACK)
    cv.rect(0, 0, X0, H, BLACK)
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    if s["hint"]:
        csmooth(cv, hint_text(s["hint"]), 2, 7, GRAY1, 0.15)
    else:
        header(cv, "TRAFFIC", SYS_ORANGE, map_right(s), SYS_ORANGE if s["old"] else LABEL2)
    if s["wait"]:
        csmooth(cv, s["wait"], 38, 8, LABEL2, 0.15)
    elif s["msg"]:
        n = len(s["msg"])
        cv.rrect(L + 2, 43 - n * 7, R - L - 3, n * 14 + 4, 5, GRAY6, 0.88)
        for i, ln in enumerate(s["msg"]):
            csmooth(cv, ln, 46 - n * 7 + i * 14, 8 if smooth_width(ln, 8) <= R - L - 8 else 7, LABEL, 0.16)
    copyright_mark(cv, L, 77, GRAY1)
    draw_smooth(cv, "OPENSTREETMAP", L + 10, 77, 7, GRAY1, 0.15)

def render_slowest(cv, s):
    header(cv, "SLOWEST", SYS_ORANGE, "KM/H")
    if s["wait"] or s["msg"]:
        lines = (s["wait"],) if s["wait"] else s["msg"]
        for i, ln in enumerate(lines):
            csmooth(cv, ln, 32 + i * 14 - (len(lines) - 1) * 7, 8 if smooth_width(ln, 8) <= R - L else 7, LABEL2, 0.15)
    elif not s["rows"]:
        csmooth(cv, "NO FREEWAY", 30, 8, LABEL2, 0.15)
        csmooth(cv, "WITHIN %d KM" % NEAR_KM, 44, 8, LABEL2, 0.15)
    for i, (r, en, sp, level) in enumerate(s["rows"]):
        y = 15 + i * 15
        col = LEVEL_COLOUR[level]
        if r:
            blit(cv, r, L, y - 2, LABEL)
        else:
            draw_smooth(cv, en, L, y + 2, 7, LABEL, 0.15)
        rsmooth(cv, str(sp), R, y + 1, 9, col, 0.17)
    if s["hint"]:
        footer(cv, hint_text(s["hint"]))
    elif s["rows"] and s["time"]:
        footer(cv, ("OLD DATA " if s["old"] else "TDX ") + s["time"], SYS_ORANGE if s["old"] else GRAY2)

def render_legend(cv, s):
    header(cv, "LEGEND", SYS_ORANGE, "KM/H")
    for i in range(4):
        level = i + 1
        y = 15 + i * 12
        cv.polyline([(L + 1, y + 3.5), (L + 13, y + 3.5)], 2.6, LEVEL_COLOUR[level])
        draw_smooth(cv, LEVEL_TEXT[level][0], L + 19, y, 7, LABEL, 0.15)
        rsmooth(cv, LEVEL_TEXT[level][1], R, y, 7, LABEL2, 0.15)
    draw_smooth(cv, legend_line(s), L, 64, 7, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, hint_text(s["hint"]))
    else:
        copyright_mark(cv, L, 77, GRAY1)
        draw_smooth(cv, "OPENSTREETMAP", L + 10, 77, 7, GRAY1, 0.15)

DRAW = {"map": render_map, "slowest": render_slowest, "legend": render_legend}

def render(s):
    cv = Canvas()
    DRAW[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqtl81u1DAQx99lz0Xyt+O+StWDZ+y8RNUjQggqQEjtpRJHONIDEvA8gMRbMP5MQjdLAkS7kX/ricf/zHjsvTpwfji/Ojw5nF/Is4sDY+xwtuOOqDZZXl6e"
    "HcjRhS0+WO850pJjbVnfWgMbu92mlkAcEfmqj99baX5y2/wUAKrc8pyJ2HollpYNUbTfDOQWp2a2Ixumip1BBM52ze/b5+c0Q86nKS6NjhPWC/5oKYrh8Ocx"
    "T9DQ/LXE2PRckvf96fut8ryck/CdAHPcq1h623wUjIVGBt1EHBnIRpxCKlBW8ioNq/tz+SoEuS3jwPbKe3m3Ko/nT6OQP42QlRnMSGd5CEDJjhZmfaM59Vwj"
    "FTNJk0ZxJDO/G9O9e8Qo+8w2yru5OxE9sSBs5ICumG72UV9O3EBfX6OAglnDyupBOaCJmlfiUqKUjVwe02KPXvlOJIPdHb1XH7cmpxzmkcW5dMq3VDQKJeAG"
    "a+IGAO8G7xZjljLDxryeQn0OazYeozG9Swhst7zXb7bKc3NBEmaFBkJI3t2RVYN5ZU6ENcuPEmXfbM3WrJjWnvqL6N2/2CQvpvccA47duRigFnZabkB9oZJQ"
    "ijvRUg6ocvjJkgQA9pQTSnjT+tBqP8DY09GlulNorIVz3C/v7XZ53QHFxBgz9GnGvNYa6XQ1El4p1QWJmEPUCMgwNOIhYuh9lpKFO/2v8h4eNu97sKAwbdqV"
    "yooKlcJ/pLbthcXMhg3yvt5tludtp7TUU05CLwNTgU+tVFblSt+MZMizLgcAV2pXIatmRE0VJ8sd0ftxu7FymuxN1KOVBzDoB51Jeio0bdLSU3n3SbrIhyuO"
    "9GGljnLaE8E1YlyjZp28RKegUk58ZypJ5h13rFnukXf/4YQ8tZKOi50un7vy6mjn1WG0sy2EyupEXqOxjayjUbwp5CCP6X0axbnqQYvj3vlGee8+rcmzCyJf"
    "MYzoOqFFkUmTNtWJzsl86mOO0nik52Krjnx6zs5HMYsxq4fQiE6AMDDQu6P35XY9eqqToFebsqOeK63hjrNaD1U65htRKQXDpR27CFJag2mWdKJMrdZnc9a2"
    "Pqq8OPJaf6Vjks4Rqo6pKVxuYD4XE/74PLUq7+ezm3V5XEhty18V2tUgDtbmPyRC0hXSLSWSSvtASDdZopdTNZS/LtIpFZSCo7SwVHWU4k/QFejL+yEwX2ZX"
    "9K6vfwHj0D28"
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

def png_bytes(w, h, rows):
    """A PNG (8-bit RGB) from rows of bytes: sample tiles for the previews and checks."""
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

# OpenStreetMap's own colours, so that the sample tiles go through the dark style like real ones
OSM_LAND, OSM_STREET, OSM_WATER = (242, 239, 233), (255, 255, 255), (170, 211, 223)
OSM_PARK, OSM_BUILDING, OSM_PRIMARY = (200, 250, 204), (217, 208, 201), (252, 214, 164)
_tiles_made = {}

def sample_tile(z, x, y):
    """A made-up 256 px tile in OSM colours, continuous across tiles: blocks of streets, a river, parks, avenues."""
    key = (z, x, y)
    if key not in _tiles_made:
        k = 2 ** (z - 12)                                      # the pattern keeps its size on the ground
        rows = []
        for py in range(256):
            gy = (y * 256 + py) / k
            row = bytearray()
            for px in range(256):
                gx = (x * 256 + px) / k
                if abs((gy % 900) - 450 - 50 * math.sin(gx / 110.0)) < 16:
                    c = OSM_WATER
                elif (gx % 230) < 5 or (gy % 170) < 5:
                    c = OSM_PRIMARY
                elif (gx % 46) < 2 or (gy % 38) < 2:
                    c = OSM_STREET
                elif int(gx // 46 + gy // 38) % 9 == 0:
                    c = OSM_PARK
                elif int(gx // 23 + 3 * (gy // 19)) % 4 == 0:
                    c = OSM_BUILDING
                else:
                    c = OSM_LAND
                row += bytes(c)
            rows.append(row)
        _tiles_made[key] = png_bytes(256, 256, rows)
    return _tiles_made[key]

# freeway sections around Taipei for the previews and checks, in TDX's own format
SAMPLE_SECTIONS = {"Sections": [
    {"SectionID": "0010", "SectionName": "台北交流道到三重交流道", "RoadID": "000010", "RoadName": "國道1號",
     "RoadDirection": "S", "RoadSection": {"Start": "台北", "End": "三重"}, "SectionMile": {"StartKM": "25K+300"}},
    {"SectionID": "0011", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "三重", "End": "台北"},
     "SectionMile": {"StartKM": "23K+000"}},
    {"SectionID": "0012", "RoadName": "國道1號", "RoadDirection": "S", "RoadSection": {"Start": "圓山", "End": "台北"}},
    {"SectionID": "0013", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "台北", "End": "圓山"}},
    {"SectionID": "0014", "RoadName": "國道1號", "RoadDirection": "S", "RoadSection": {"Start": "內湖", "End": "圓山"}},
    {"SectionID": "0015", "RoadName": "國道1號", "RoadDirection": "N", "RoadSection": {"Start": "圓山", "End": "內湖"}},
    {"SectionID": "0030", "RoadName": "國道3號", "RoadDirection": "S", "RoadSection": {"Start": "木柵", "End": "新店"}},
    {"SectionID": "0031", "RoadName": "國道3號", "RoadDirection": "N", "RoadSection": {"Start": "新店", "End": "木柵"}},
    {"SectionID": "0099", "RoadName": "國道5號", "RoadDirection": "S"},                         # no shape: left out
    "not a record",
]}
SAMPLE_SHAPES = {"SectionShapes": [
    {"SectionID": "0010", "Geometry": "LINESTRING(121.5050 25.0610,121.4900 25.0640,121.4750 25.0660)"},
    {"SectionID": "0011", "Geometry": "LINESTRING(121.4750 25.0660,121.4900 25.0640,121.5050 25.0610)"},
    {"SectionID": "0012", "Geometry": "LINESTRING (121.5270 25.0705, 121.5150 25.0640, 121.5050 25.0610)"},
    {"SectionID": "0013",
     "Geometry": "MULTILINESTRING((121.5050 25.0610,121.5150 25.0640),(121.5150 25.0640,121.5270 25.0705))"},
    {"SectionID": "0014", "Geometry": "LINESTRING(121.5800 25.0760,121.5550 25.0760,121.5400 25.0730,121.5270 25.0705)"},
    {"SectionID": "0015", "Geometry": "LINESTRING(121.5270 25.0705,121.5400 25.0730,121.5550 25.0760,121.5800 25.0760)"},
    {"SectionID": "0030", "Geometry": "LINESTRING(121.5700 24.9950,121.5450 24.9750)"},
    {"SectionID": "0031", "Geometry": "LINESTRING(121.5450 24.9750,121.5700 24.9950)"},
    {"SectionID": "0040", "Geometry": "LINESTRING(nonsense)"},
]}
SAMPLE_LIVE = {"UpdateTime": "2026-12-02T08:41:00+08:00", "UpdateInterval": 60, "LiveTraffics": [
    {"SectionID": "0010", "TravelSpeed": 23, "TravelTime": 180, "CongestionLevel": "3"},
    {"SectionID": "0011", "TravelSpeed": 88, "CongestionLevel": "1"},
    {"SectionID": "0012", "TravelSpeed": 58, "CongestionLevel": "2"},
    {"SectionID": "0013", "TravelSpeed": "74", "CongestionLevel": "1"},
    {"SectionID": "0014", "TravelSpeed": 31, "CongestionLevel": "3"},
    {"SectionID": "0015", "TravelSpeed": 92, "CongestionLevel": "1"},
    {"SectionID": "0030", "TravelSpeed": 46, "CongestionLevel": "2"},
    {"SectionID": "0031", "TravelSpeed": -99, "CongestionLevel": "-99"},
    {"SectionID": "", "TravelSpeed": 10},
]}

class FakeNet:
    """TDX and the tile server as the previews and checks see them: canned answers, counted, failures on demand."""
    def __init__(self):
        self.calls, self.fail, self.token_fail, self.expired = [], set(), 0, False
        self.tokens = 0
    def get(self, url, headers=None):
        self.calls.append(url.split("?")[0].rsplit("/", 2)[-2:] if "tdx" in url else ["tile"])
        if "tile" in self.fail and "openstreetmap" in url or "tdx" in self.fail and "tdx" in url:
            raise HttpError(503)
        if "openstreetmap" in url:
            z, x, y = (int(v) for v in url[:-4].rsplit("/", 3)[1:])
            return sample_tile(z, x, y)
        if self.expired:
            self.expired = False
            raise HttpError(401)
        if not (headers or {}).get("authorization", "").startswith("Bearer tok"):
            raise HttpError(401)
        j = SAMPLE_LIVE if "/Live/" in url else SAMPLE_SHAPES if "SectionShape" in url else SAMPLE_SECTIONS
        return json.dumps(j).encode()
    def post(self, url, body):
        self.calls.append(["token"])
        if self.token_fail:
            raise HttpError(self.token_fail)
        self.tokens += 1
        return json.dumps({"access_token": "tok%d" % self.tokens, "expires_in": 86400, "token_type": "Bearer"}).encode()

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _app(text="glyphs", net=None, **opts):
    c, wall = FakeClock(), FakeClock(1_790_000_000.0)
    net = net or FakeNet()
    o = dict(OPT_DEFAULTS, **opts)
    a = App(now=wall, mono=c, options=lambda: dict(o), get=net.get, post=net.post, locate_fn=lambda: (25.0478, 121.517),
            text=preview_text() if text == "glyphs" else text, persist=False)
    return a, c, wall, net, o

def settle(a, c, wall, n=20):
    for _ in range(n):
        a.snapshot()
        a.work(wall.t)
        wall.t += 1; c.t += 1

def previews(text=None):
    text = text or preview_text()
    a, c, wall, _, _ = _app(text, latlon="25.060,121.525", tdx_id="demo", tdx_secret="demo")
    settle(a, c, wall)
    c.t += HINT_S
    one = a.snapshot()
    a.on_key("F9"); c.t += HINT_S
    two = a.snapshot()
    b, cb, wb, _, _ = _app(text, place="taichung", zoom=13)
    settle(b, cb, wb, 8)
    cb.t += HINT_S
    three = b.snapshot()
    return [("1_map.png", one), ("2_slowest.png", two), ("3_no_key.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else half of that."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # tile maths
    def classic(lat, lon, z):                                  # the formula as the OSM wiki writes it
        n = 2 ** z
        r = math.radians(lat)
        return int((lon + 180.0) / 360.0 * n), int((1.0 - math.asinh(math.tan(r)) / math.pi) / 2.0 * n)
    spots = [(25.0478, 121.517), (22.6273, 120.3014), (51.5, -0.12), (-33.86, 151.2), (0.0, 0.0), (60.0, -150.0)]
    check("tiles like the OSM wiki", [tile_of(la, lo, z) for la, lo in spots for z in (0, 5, 12, 15)],
          [classic(la, lo, z) for la, lo in spots for z in (0, 5, 12, 15)])
    check("Taipei at zoom 12", tile_of(25.0478, 121.517, 12), (3430, 1753))
    back = [latlon(*world(la, lo)) for la, lo in spots]
    check("lat/lon round trip", all(abs(a - la) < 1e-9 and abs(b - lo) < 1e-9 for (a, b), (la, lo) in zip(back, spots)), True)
    check("the poles are clamped", (abs(world(89.9, 0)[1]) < 1e-6, abs(world(-89.9, 0)[1] - 1) < 1e-6), (True, True))
    many = []
    for i in range(400):
        u, v = (i * 0.618034) % 1.0, 0.2 + (i * 0.414214) % 0.6
        for z in ZOOMS:
            left, top, _ = view_box(u, v, z)
            many.append(len(view_tiles(left, top, z)))
    check("never more than 2 x 2 tiles", max(many) <= 4 and min(many) >= 1, True)
    check("tiles at the date line wrap", sorted(view_tiles(-10, 100, 2)), [(2, 0, 0), (2, 0, 1), (2, 3, 0), (2, 3, 1)])
    frames = {(3, x, y): bytes((x * 30, y * 30, 7)) * (HALF * HALF) for x in range(8) for y in range(8)}
    m = compose(frames, 100, 120, 3)
    check("compose: size", len(m), VW * MAP_H * 3)
    check("compose: corners from the right tiles", (m[0:3], m[(VW - 1) * 3:VW * 3], m[-3:]),
          (bytes((0, 0, 7)), bytes((30, 0, 7)), bytes((30, 30, 7))))
    check("compose: a missing tile is dark", compose({}, 0, 0, 3)[:3], EMPTY_PX)
    check("compose: above the top row", compose(frames, 0, -200, 3)[:3], EMPTY_PX)
    # the dark style
    land, street, water = dark_rgb(*OSM_LAND), dark_rgb(*OSM_STREET), dark_rgb(*OSM_WATER)
    check("dark map: land darker than streets", sum(land) < sum(street) and max(land) < 40, True)
    check("dark map: water stays blue", water[2] > water[0], True)
    check("dark map: labels turn light", sum(dark_rgb(40, 40, 40)) > 300, True)
    png = png_bytes(4, 4, [bytes(OSM_LAND) * 4] * 4)
    f = decode_tile(png)
    check("a PNG tile decodes to a dark frame", (len(f), f[:3]), (HALF * HALF * 3, bytes(dark_rgb(*OSM_LAND)[::-1])))
    check("junk is not a tile", (decode_tile(b"<html>"), decode_tile(b"")), (None, None))
    # the tile cache on disk
    folder = tempfile.mkdtemp(prefix="azoth_traffic_")
    try:
        st = TileStore(folder)
        check("cache: nothing yet", st.read((12, 1, 2), 5000.0), (None, False))
        st.write((12, 1, 2), b"abc")
        t0 = os.stat(st.path(12, 1, 2)).st_mtime
        check("cache: fresh", st.read((12, 1, 2), t0 + 6 * 86400), (b"abc", True))
        check("cache: older than 7 days", st.read((12, 1, 2), t0 + 7 * 86400 + 1), (b"abc", False))
        for i in range(5):
            st.write((12, i, 9), b"x")
            os.utime(st.path(12, i, 9), (t0 - i * 10 * 86400, t0 - i * 10 * 86400))
        st.prune(t0)
        check("cache: tiles unused for 30 days go", sorted(os.listdir(folder)),
              ["12_0_9.png", "12_1_2.png", "12_1_9.png", "12_2_9.png", "12_3_9.png"])
        net = FakeNet()
        a = App(now=FakeClock(t0), mono=FakeClock(), options=lambda: dict(OPT_DEFAULTS, place="taipei"), get=net.get,
                post=net.post, store=st, text=BoxText(), persist=False)
        a._opts(True)
        keys = a.view_keys()
        for k in keys:
            st.write(k, sample_tile(*k))
        for _ in range(6):
            a.work(t0 + 100)
        check("cache: fresh tiles are not fetched", (net.calls, sorted(a.tiles) == sorted(keys)), ([], True))
        a.tiles = {}
        net.fail.add("tile")
        for _ in range(6):
            a.work(t0 + 8 * 86400)
        check("cache: stale tiles are fetched again, and used when that fails",
              (len(net.calls), sorted(a.tiles) == sorted(keys), a.tile_err), (len(keys), True, "HttpError"))
        n = len(net.calls)
        a.tiles = {}
        for _ in range(6):
            a.work(t0 + 8 * 86400 + 10)
        check("cache: no tile is re-fetched while it waits, the old one shows", (len(net.calls), len(a.tiles)), (n, len(keys)))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    # TDX token
    net, wallt = FakeNet(), [5000.0]
    auth = TdxAuth(net.post)
    t1 = auth.token("id", "sec", wallt[0])
    check("token fetched once and kept", (t1, auth.token("id", "sec", wallt[0] + 3600), auth.fetches), ("tok1", "tok1", 1))
    check("token renewed before it expires", (auth.token("id", "sec", wallt[0] + 86400 - 100), auth.fetches), ("tok2", 2))
    check("new credentials, new token", (auth.token("id2", "sec", wallt[0] + 86400), auth.fetches), ("tok3", 3))
    auth.drop()
    check("a dropped token is fetched again", (auth.token("id2", "sec", wallt[0] + 86400), auth.fetches), ("tok4", 4))
    bad = TdxAuth(lambda url, body: b'{"error": "invalid_client"}')
    try:
        bad.token("a", "b", 0.0)
        check("an answer without a token is an error", False, True)
    except ValueError:
        pass
    # the app with TDX
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="demo", tdx_secret="s3cret")
    v = a.snapshot()
    check("before any data", (v["msg"], v["bg"]), (("LOADING TRAFFIC",), None))
    settle(a, c, wall)
    v = a.snapshot()
    check("one token, section data once, live once", ([x for x in net.calls if x != ["tile"]],),
          ([["token"], ["Section", "Freeway"], ["SectionShape", "Freeway"], ["Live", "Freeway"]],))
    check("the map is there", (v["msg"], v["time"], len(v["bg"]), v["mark"] is not None), ((), "08:41", VW * MAP_H * 3, True))
    check("sections in view, coloured", sorted({lv for lv, _ in v["segs"]}), [1, 2, 3, 4])
    check("the secret and the token are never in a snapshot", any(w in repr(v) for w in ("s3cret", "tok1", "Bearer")), False)
    check("tiles: at most four", len([x for x in net.calls if x == ["tile"]]) <= 4, True)
    n = len(net.calls)
    settle(a, c, wall, 100)
    check("live data is not fetched before its time", len(net.calls), n)
    wall.t += 3 * 60
    settle(a, c, wall, 2)
    check("then it is, with the same token", net.calls[n:], [["Live", "Freeway"]])
    net.expired = True
    wall.t += 3 * 60
    settle(a, c, wall, 2)
    check("a refused token is renewed once", net.calls[n + 1:], [["Live", "Freeway"], ["token"], ["Live", "Freeway"]])
    net.fail.add("tdx")
    times = []
    for _ in range(4000):
        wall.t += 1
        if a.work(wall.t) == "live":
            times.append(wall.t)
        if len(times) == 4:
            break
    gaps = [round(y - x) for x, y in zip(times, times[1:])]
    check("errors back off", gaps, [60, 120, 240])
    check("old data is kept and marked", (a.snapshot()["msg"], a.snapshot()["old"], a.tdx_err), ((), True, "HttpError"))
    net.fail.discard("tdx")
    wall.t += 900
    settle(a, c, wall, 3)
    check("and recovers", (a.tdx_err, a.snapshot()["old"]), ("", False))
    o["every"] = 7
    c.t += OPT_S
    a.snapshot()
    check("a bad interval falls back", a.every, 3)
    # no key, a refused key
    a, c, wall, net, o = _app(BoxText(), place="taipei")
    settle(a, c, wall)
    v = a.snapshot()
    check("no key: the map, and a message", (v["msg"], v["bg"] is not None, [x for x in net.calls if x != ["tile"]]),
          (("ADD TDX KEY", "ON THE STORE PAGE"), True, []))
    net.token_fail = 401
    o.update(tdx_id="x", tdx_secret="y")
    c.t += OPT_S
    settle(a, c, wall)
    check("a refused key is said so and not hammered", (a.snapshot()["msg"], net.calls.count(["token"])),
          (("TDX KEY REFUSED", "CHECK STORE PAGE"), 1))
    net.token_fail = 0
    o.update(tdx_secret="z")
    c.t += OPT_S
    settle(a, c, wall, 5)
    check("a new key is tried at once", (a.snapshot()["msg"], a.bad_key), ((), False))
    # parsing odd data
    secs = parse_static(SAMPLE_SECTIONS, SAMPLE_SHAPES)
    check("sections with shapes only", sorted(secs), ["0010", "0011", "0012", "0013", "0014", "0015", "0030", "0031"])
    check("a section", secs["0010"][:4], ["國1", "S", "台北-三重", "25"])
    check("MULTILINESTRING gives two lines", len(secs["0013"][4]), 2)
    check("odd answers", (parse_static({}, {}), parse_static([], None), parse_static({"Sections": "x"}, [1, 2])), ({}, {}, {}))
    check("wkt", parse_wkt("LINESTRING(1 2, 3 4, x y, 500 1)"), [[(1.0, 2.0), (3.0, 4.0)]])
    check("wkt nonsense", (parse_wkt(None), parse_wkt("POINT(1 2)"), parse_wkt(12)), ([], [], []))
    live, at = parse_live(SAMPLE_LIVE)
    check("live", (live["0010"], live["0013"], live["0031"], at, "" in live),
          ((23.0, "3"), (74.0, "1"), (-1.0, "-99"), "08:41", False))
    check("odd live answers",
          (parse_live(None), parse_live([{"SectionID": 5, "TravelSpeed": None}]), parse_live({"UpdateTime": 3})),
          (({}, ""), ({"5": (-1.0, "")}, ""), ({}, "")))
    check("road names", [road_short(x) for x in ("國道1號", "國道3甲", "國道 5 號", "台61線", "臺62甲線", None, "環河快速道路")],
          ["國1", "國3甲", "國5", "台61", "台62甲", "", "環河快速"])
    check("English road numbers", [road_num(x) for x in ("國1", "國3甲", "")], ["1", "3A", ""])
    # congestion colours
    check("levels from speed", [level_of(s) for s in (110, 80, 79.9, 60, 45, 40, 39, 5, 0, -99, 300, None)],
          [1, 1, 2, 2, 3, 3, 4, 4, 0, 0, 0, 0])
    check("levels from TDX's level", [level_of(-1, x) for x in ("1", "2", "3", "4", "5", "-99", None)], [1, 2, 3, 4, 4, 0, 0])
    check("speed wins over the level", level_of(25, "1"), 4)
    # projection onto the view
    u, v0 = world(25.05, 121.52)
    left, top, scale = view_box(u, v0, 12)
    p = project([[u, v0], [u + 10 / scale, v0]], left, top, scale, 0)
    check("the middle of the view is the middle of the map",
          (abs(p[0][0] - X0 - VW / 2.0) <= 1, abs(p[0][1] - MAP_TOP - MAP_H / 2.0) <= 1), (True, True))
    check("ten pixels east", round(p[1][0] - p[0][0], 1), 10.0)
    east = project([[u, v0], [u + 10 / scale, v0]], left, top, scale)
    west = project([[u + 10 / scale, v0], [u, v0]], left, top, scale)
    check("driving on the right: eastbound south of westbound", east[0][1] > west[0][1], True)
    check("off the view", (visible(((0, 0), (5, 5))), visible(((50, 30), (60, 40)))), (False, True))
    long = tuple((X0 - 500 + i * 10.0, 40.0) for i in range(120))
    check("long shapes are clipped near the view", len(clip_pts(long)) < 30, True)
    # panning and zoom
    a, c, wall, net, o = _app(BoxText(), place="taipei", zoom=12)
    a.snapshot()
    u0, v0 = a.centre()
    a.on_key("F14")
    check("INS+> pans east by 40 pixels", round((a.centre()[0] - u0) * HALF * 2 ** 12, 3), 40.0)
    a.on_key("F13"); a.on_key("F13")
    check("INS+< pans west", round((a.centre()[0] - u0) * HALF * 2 ** 12, 3), -40.0)
    a.on_key("F15")
    check("INS+UP pans north", round((a.centre()[1] - v0) * HALF * 2 ** 12, 3), -24.0)
    a.on_key("F16"); a.on_key("F16")
    check("INS+DOWN pans south", round((a.centre()[1] - v0) * HALF * 2 ** 12, 3), 24.0)
    for _ in range(400):
        a.on_key("F14")
    check("panning stops at about 100 km", a.s["pan_u"], PAN_MAX)
    a.on_key("F11")
    check("INS+BACKSPACE: home", (a.centre(), a.s["view"]), ((u0, v0), 0))
    zs = []
    for _ in range(4):
        a.on_key("F10"); zs.append(a.s["zoom"])
    check("INS+ENTER cycles the zoom", zs, [13, 14, 11, 12])
    vs = []
    for _ in range(3):
        a.on_key("F9"); vs.append(a.snapshot()["view"])
    check("INS walks the views", vs, ["slowest", "legend", "map"])
    a.on_key("F9"); a.on_key("F15")
    check("panning shows the map", a.snapshot()["view"], "map")
    o["zoom"] = 14; c.t += OPT_S; a.snapshot()
    check("a new zoom on the store page wins", a.s["zoom"], 14)
    a.on_key("F10"); c.t += OPT_S; a.snapshot()
    check("then the keys decide", a.s["zoom"], 11)
    o["place"] = "kaohsiung"; c.t += OPT_S; a.snapshot()
    check("a new place starts at its middle", (a.s["pan_u"], a.s["pan_v"], round(latlon(*a.centre())[0], 4)),
          (0.0, 0.0, 22.6273))
    # options
    check("options: lat,lon wins", parse_options({"latlon": " 24.15 , 120.67", "place": "taipei"})[:3],
          ("custom", 24.15, 120.67))
    check("options: full-width comma", parse_options({"latlon": "24.15，120.67"})[:3], ("custom", 24.15, 120.67))
    check("options: bad lat,lon", [parse_options({"latlon": x})[0] for x in ("95,10", "abc", "1,2,3", "24.1")], ["auto"] * 4)
    check("options: unknown place", parse_options({"place": "atlantis"})[0], "auto")
    check("options: zoom and interval", [parse_options({"zoom": z, "every": e})[3:5] for z, e in
                                         ((13, 5), (16, 1), ("12", "2"), (11.0, 2.0))],
          [(13, 5), (12, 3), (12, 3), (11, 2)])
    check("options: not a dict", parse_options(None)[0], "auto")
    check("options: keys trimmed", parse_options({"tdx_id": " a ", "tdx_secret": 5})[5:], ("a", "5"))
    # AUTO location
    a, c, wall, net, o = _app(BoxText())
    v = a.snapshot()
    check("AUTO: locating first", (v["wait"], a.work(wall.t), a.home()), ("LOCATING", "locate", (25.0478, 121.517)))
    def nowhere():
        raise OSError("offline")
    b = App(now=wall, mono=c, options=lambda: dict(OPT_DEFAULTS), get=net.get, post=net.post, locate_fn=nowhere,
            text=BoxText(), persist=False)
    b.snapshot()
    check("AUTO: a failure waits", (b.work(wall.t), b.work(wall.t + 1), b.home()), ("locate", "", None))
    check("AUTO: odd answers are refused", (App(locate_fn=lambda: (500, 1), persist=False).work(1.0),), ("locate",))
    # SLOWEST list
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="d", tdx_secret="d")
    settle(a, c, wall)
    a.on_key("F9")
    v = a.snapshot()
    check("slowest first", [(r[2], r[3]) for r in v["rows"]], [(23, 4), (31, 4), (46, 3), (58, 3)])
    check("rows in Chinese", (v["rows"][0][0][0] <= ROW_W, v["rows"][0][1]), (True, "FWY 1 S 25K"))
    a.zh.text = None
    v = a.snapshot()
    check("without Chinese: English rows", [r[1] for r in v["rows"]][:2], ["FWY 1 S 25K", "FWY 1 S"])
    o["place"] = "hualien"; c.t += OPT_S
    check("nothing near", a.snapshot()["rows"], ())
    # misc
    check("hints fit", [smooth_width(hint_text(k), 7) <= R - L + 1 for k in (1, 2, 3)], [True] * 3)
    check("header fits", all(smooth_width("TRAFFIC", 8, 0.17) + 6 + smooth_width(map_right(
        {"old": old, "time": "23:59", "zoom": 14}), 8, 0.14) <= R - L + 1 for old in (True, False)), True)
    check("legend line fits", smooth_width(legend_line({"every": 5}), 7) <= R - L + 1, True)
    check("message lines fit", all(smooth_width(x, 7) <= R - L - 8 for x in ("TDX KEY REFUSED", "CHECK STORE PAGE",
                                                                         "ADD TDX KEY", "ON THE STORE PAGE")), True)
    check("INS chords", ins_table(KEYS, INS_KEYS)["INS+LEFT"], "F13")
    check("hint labels", (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)), ("INS", "INS+ENTER"))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("App() without arguments starts no thread and fetches nothing", App(persist=False).snapshot()["wait"], "LOCATING")
    g = preview_text()
    previews(g)
    check("the glyph table covers the previews", sorted(g.missing), [])
    snaps = [p for _, p in previews()]
    a, c, wall, net, o = _app(BoxText(), place="taipei", tdx_id="d", tdx_secret="d")
    snaps.append(a.snapshot())
    settle(a, c, wall)
    for k in ("F9", "F9", "F9", "F14", "F14", "F16", "F10", "F10", "F9"):
        a.on_key(k); snaps.append(a.snapshot()); c.t += HINT_S / 2; snaps.append(a.snapshot())
    a.on_key("F9"); a.zh.text = None; snaps.append(a.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s" % sn["view"], False, True)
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
    print("traffic sim:", "ok" if ok else "FAILED")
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
