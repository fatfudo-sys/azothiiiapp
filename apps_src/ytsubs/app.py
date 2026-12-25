"""ROG AZOTH II YouTube subscribers -- the subscriber count of the YouTube channels you list.

One channel at a time: a play-button glyph and the channel name, the subscriber count in large print as YouTube shows
it (e.g. 1.23M), how much it changed since yesterday and since this app first saw it, a 14-day mini chart and the
latest video title scrolling at the bottom. A list view shows every channel. No API key: the PUBLIC channel web page
is read, so this is unofficial, may break when YouTube changes its pages and may be refused (state BLOCKED).
YouTube abbreviates counts above 1000 (12.3K, 1.23M), so a change shows only when the rounded value changes.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next channel   INS+LEFT previous   INS+ENTER card / big / list view   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 view   F12 quit
Data: www.youtube.com channel pages (and the channel's public RSS feed for the latest video title). One request at a
time, a random pause between requests, each channel at most every 15 minutes, and one hour of rest when blocked.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, html, json, math, os, queue, random, re, struct, subprocess, sys, tempfile, threading, time, unicodedata
import urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree, zlib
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
APP = "ytsubs"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None}
OPTIONS = {"channels": [], "every": 30, "style": "card", "show_videos": True, "latest_video": True, "rotate_seconds": 15}
EVERY_CHOICES = (15, 30, 60)                    # minutes, as offered on the store page
ROTATE_CHOICES = (0, 10, 15, 20, 30)
STYLES = ("card", "big")
VIEWS = ("card", "big", "list")
MAX_CHANNELS, KEEP_DAYS, CHART_DAYS = 10, 60, 14
MIN_EVERY_S = 900                               # never faster than every 15 minutes, whatever the options say
TICK_S, RETRY_S, GONE_S, BLOCK_S = 5, 600, 6 * 3600, 3600
GAP_S = (6.0, 15.0)                             # random pause between two requests (any channel)
PAGE_LIMIT, FEED_LIMIT = 3_500_000, 400_000
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}
YT_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com")
CID_RX = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HANDLE_RX = re.compile(r"^[\w.\-]{3,30}$")
LEGACY_RX = re.compile(r"^[\w.\-]{1,60}$")

class Blocked(Exception):
    """YouTube answered with a consent wall, a captcha ("unusual traffic") or a refusal."""

# ---------------------------------------------------------------- channel names typed on the store page
def parse_channel(line):
    """'Name=@handle', '@handle', 'handle', 'UC...' or a youtube.com address -> dict(key, kind, ident, shown, label, url,
    err). `err` is set (and url empty) when the entry cannot be used. Everything is checked character by character
    before an address is built."""
    raw = line.strip() if isinstance(line, str) else ""
    label = ""
    if "=" in raw and not raw.lower().startswith(("http", "www.", "youtube.", "m.youtube.")):
        label, _, raw = raw.partition("=")
        label, raw = label.strip()[:40], raw.strip()
    out = dict(key=raw.lower()[:120], kind="", ident="", shown=raw.upper().replace("@", "")[:40], label=label, url="", err="")
    if not raw:
        return dict(out, err="BAD CHANNEL")
    kind, ident = "", ""
    if "/" in raw or "." in raw.split("@")[0] and raw.lower().startswith(("youtube.", "www.", "m.")):
        u = urllib.parse.urlsplit(raw if "://" in raw else "https://" + raw)
        if (u.hostname or "").lower() not in YT_HOSTS:
            return dict(out, err="NOT YOUTUBE")
        parts = [urllib.parse.unquote(p) for p in u.path.split("/") if p]
        if parts and parts[0].startswith("@"):
            kind, ident = "handle", parts[0][1:]
        elif len(parts) > 1 and parts[0] == "channel":
            kind, ident = "id", parts[1]
        elif len(parts) > 1 and parts[0] in ("c", "user"):
            kind, ident = "legacy", parts[1]
        else:
            return dict(out, err="BAD CHANNEL")
    else:
        bare = raw.lstrip("@")
        kind, ident = ("id", bare) if CID_RX.match(bare) else ("handle", bare)
    if kind == "id" and not CID_RX.match(ident):
        return dict(out, err="BAD CHANNEL ID")
    if kind == "handle" and not HANDLE_RX.match(ident):
        return dict(out, err="BAD CHANNEL")
    if kind == "legacy" and not LEGACY_RX.match(ident):
        return dict(out, err="BAD CHANNEL")
    q = urllib.parse.quote(ident, safe="")
    path = {"handle": "@" + q, "id": "channel/" + q, "legacy": "c/" + q}[kind]
    key = {"handle": "@" + ident.lower(), "id": "id:" + ident, "legacy": "c:" + ident.lower()}[kind]
    return dict(out, key=key, kind=kind, ident=ident, shown=ident.upper()[:40] if kind != "id" else "CHANNEL",
                url="https://www.youtube.com/%s?hl=en" % path)

def channels_of(lines):
    """The store page's lines -> entries (blank lines, comments and repeats left out), at most MAX_CHANNELS."""
    out, keys = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_channel(ln)
        if e["key"] not in keys:
            keys.add(e["key"]); out.append(e)
    return out[:MAX_CHANNELS]

def feed_url(cid):
    return "https://www.youtube.com/feeds/videos.xml?channel_id=" + cid

# ---------------------------------------------------------------- numbers: YouTube's abbreviated counts
UNITS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}
NUM = r"(\d[\d.,]*)\s*(thousand|million|billion|k|m|b)?"
SUBS_RX = re.compile(r"(?<![\w.,])" + NUM + r"\s+subscribers?\b", re.I)
VIDEOS_RX = re.compile(r"(?<![\w.,])" + NUM + r"\s+videos?\b", re.I)

def to_number(num, unit):
    """'1.23' + 'M' -> 1230000; '1,234' -> 1234; '1,5' + 'K' -> 1500 (a decimal comma); None when it is not a number."""
    num = num.strip(".,")
    if not num:
        return None
    if unit:
        if "," in num and "." not in num and re.search(r",\d{1,2}$", num):
            num = num.replace(",", ".")
        num = num.replace(",", "")
        mult = UNITS[unit.lower()]
    else:
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", num):
            num = re.sub(r"[.,]", "", num)
        elif "," in num or num.count(".") > 1:
            return None
        mult = 1
    try:
        v = float(num) * mult
    except ValueError:
        return None
    return int(round(v)) if 0 <= v < 1e12 else None

def parse_subs_text(t):
    """'1.23M subscribers' / '12.3 thousand subscribers' / '1 subscriber' / 'No subscribers' -> int; None when not one."""
    t = (t or "").replace("\xa0", " ")
    if re.search(r"\bno subscribers?\b", t, re.I):
        return 0
    m = SUBS_RX.search(t)
    return to_number(m.group(1), m.group(2)) if m else None

def parse_videos_text(t):
    t = (t or "").replace("\xa0", " ")
    if re.search(r"\bno videos?\b", t, re.I):
        return 0
    m = VIDEOS_RX.search(t)
    return to_number(m.group(1), m.group(2)) if m else None

def fmt_count(n):
    """The count the way YouTube shows it: 3 significant digits above 1000 (999, 1K, 1.23K, 12.3K, 123K, 1.23M ...)."""
    if n is None:
        return "--"
    n = int(n)
    if n < 0:
        return "-" + fmt_count(-n)
    if n < 1000:
        return str(n)
    for div, suf in ((1e3, "K"), (1e6, "M"), (1e9, "B")):
        v = n / div
        if v >= 999.5 and suf != "B":
            continue
        s = "%.*f" % (2 if v < 9.995 else 1 if v < 99.95 else 0, v)
        return (s.rstrip("0").rstrip(".") if "." in s else s) + suf
    return str(n)

def signed(n):
    return "--" if n is None else "+0" if n == 0 else ("+" if n > 0 else "-") + fmt_count(abs(n))

# ---------------------------------------------------------------- reading the channel page
def unhex(page):
    """Some page versions carry the data as a JavaScript string with \\x22 for quotes: turn those back."""
    if '"subscriberCountText"' in page or "\\x22" not in page:
        return page
    for h, ch in (("22", '"'), ("7b", "{"), ("7d", "}"), ("5b", "["), ("5d", "]"), ("3a", ":"), ("2c", ","), ("5c", "\\")):
        page = page.replace("\\x" + h, ch).replace("\\x" + h.upper(), ch)
    return page

def unesc(s):
    """A JSON string body (as found in the page) -> text."""
    try:
        s = json.loads('"%s"' % s)
    except ValueError:
        pass
    return html.unescape(s).replace("\xa0", " ").replace("\u202f", " ")

def brace_slice(s, i, limit=40000):
    """The balanced {...} text that starts at s[i] ('' when it does not close within `limit` characters)."""
    depth, instr, esc = 0, False, False
    for j in range(i, min(len(s), i + limit)):
        c = s[j]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i:j + 1]
    return ""

def obj_after(page, keys):
    """The {...} object that follows the first `"key":` of the page, for any of the keys ('' when none)."""
    pos = [(page.find('"%s"' % k), k) for k in keys]
    for i, k in sorted(p for p in pos if p[0] >= 0):
        at = i
        for _ in range(8):                                      # a key can also be followed by something else
            m = re.compile(r'"%s"\s*:\s*\{' % re.escape(k)).match(page, at)
            if m:
                return brace_slice(page, m.end() - 1)
            at = page.find('"%s"' % k, at + 1)
            if at < 0:
                break
    return ""

STR_RX = re.compile(r'"(simpleText|content|text|label)"\s*:\s*"((?:[^"\\]|\\.){0,300})"')

def strs_in(obj):
    return [(m.group(1), unesc(m.group(2))) for m in STR_RX.finditer(obj)]

def subs_from_obj(obj):
    """The count inside a subscriberCountText object: its simpleText first, then the accessibility label, then runs."""
    items = strs_in(obj)
    order = ([v for k, v in items if k == "simpleText"] + [v for k, v in items if k == "label"] +
             [v for k, v in items if k in ("text", "content")] + ["".join(v for k, v in items if k == "text")])
    for t in order:
        n = parse_subs_text(t)
        if n is not None:
            return n
    return None

def videos_from_obj(obj):
    items = strs_in(obj)
    for t in [v for k, v in items if k == "simpleText"] + ["".join(v for k, v in items if k == "text")] + \
             [v for k, v in items]:
        n = parse_videos_text(t)
        if n is not None:
            return n
    return None

META_RX = re.compile(r"<meta\s[^>]{1,800}>", re.I)
ATTR_RX = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')

def metas(page):
    """{property / name / itemprop (lower case): content} of the <meta> tags near the top of the page."""
    out = {}
    for n, m in enumerate(META_RX.finditer(page[:400000])):
        if n > 300:
            break
        a = {k.lower(): v for k, v in ATTR_RX.findall(m.group(0))}
        name = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
        if name and "content" in a:
            out.setdefault(name, html.unescape(a["content"]))
    return out

HIDDEN_RX = re.compile(r"subscribers?\s+(?:count\s+)?(?:is\s+|are\s+)?hidden|hidden\s+subscribers?|"
                       r'"hiddenSubscriberCount"\s*:\s*true', re.I)

def parse_page(page):
    """A channel page -> dict(subs, hidden, title, videos, cid, how) or None when it does not look like a channel page.
    `subs` is None for a hidden count. Strategies, in order: (a) subscriberCountText, (b) contentMetadataViewModel,
    (c) meta description tags, (d) a plain 'N subscribers' anywhere. Each one is bounded and may find nothing."""
    page = unhex(page)
    subs, videos, how = None, None, ""
    obj = obj_after(page, ("subscriberCountText",))
    if obj:
        subs = subs_from_obj(obj)
        how = "a" if subs is not None else ""
    vobj = obj_after(page, ("videoCountText", "videosCountText"))
    if vobj:
        videos = videos_from_obj(vobj)
    cm = obj_after(page, ("contentMetadataViewModel",))
    for k, t in strs_in(cm):
        if k != "content":
            continue
        if subs is None and parse_subs_text(t) is not None:
            subs, how = parse_subs_text(t), "b"
        if videos is None and parse_videos_text(t) is not None:
            videos = parse_videos_text(t)
    meta = metas(page)
    for name in ("og:description", "description", "twitter:description"):
        t = meta.get(name, "")
        if subs is None and parse_subs_text(t) is not None:
            subs, how = parse_subs_text(t), "c"
        if videos is None and parse_videos_text(t) is not None:
            videos = parse_videos_text(t)
    if subs is None:
        m = SUBS_RX.search(page)
        if m and to_number(m.group(1), m.group(2)) is not None:
            subs, how = to_number(m.group(1), m.group(2)), "d"
        elif re.search(r'"(?:simpleText|content|text)"\s*:\s*"No subscribers"', page):
            subs, how = 0, "d"
    # title and channel id: the channel's own metadata first, then the usual page tags
    md = obj_after(page, ("channelMetadataRenderer",))
    title, cid = "", ""
    m = re.search(r'"title"\s*:\s*"((?:[^"\\]|\\.){1,200})"', md)
    if m:
        title = unesc(m.group(1))
    if not title:
        title = meta.get("og:title", "") or (re.search(r"<title>([^<]{1,200})</title>", page) or [0, ""])[1]
        title = re.sub(r"\s*-\s*YouTube\s*$", "", html.unescape(title)).strip()
    for rx in (r'"externalId"\s*:\s*"(UC[\w-]{22})"',
               r'rel="canonical"\s+href="https://www\.youtube\.com/channel/(UC[\w-]{22})',
               r'"channelId"\s*:\s*"(UC[\w-]{22})"', r'"browseId"\s*:\s*"(UC[\w-]{22})"'):
        m = re.search(rx, md + "\n" + page if "externalId" in rx else page)
        if m:
            cid = m.group(1); break
    if not cid:
        v = meta.get("channelid") or meta.get("identifier") or ""
        cid = v if CID_RX.match(v) else ""
    chan = bool(cid or md or cm)
    hidden = False
    if subs is None:
        hidden = bool(HIDDEN_RX.search(page)) or chan
        if not hidden:
            return None
    return dict(subs=subs, hidden=hidden, title=title.strip()[:80], videos=videos, cid=cid, how=how)

BLOCK_MARKERS = ("unusual traffic", "/sorry/", "consent.youtube.com", "consent.google", "before you continue", "recaptcha",
                 "our systems have detected")

def check_final(final_url):
    """Blocked when a redirect ended on a consent wall or the 'sorry' (captcha) page, or left YouTube."""
    u = urllib.parse.urlsplit(final_url or "")
    host, path = (u.hostname or "").lower(), u.path or ""
    if host.startswith("consent.") or path.startswith("/sorry") or "/sorry/" in path:
        raise Blocked("consent or captcha page")
    if host and not (host in YT_HOSTS or host.endswith(".youtube.com")):
        raise Blocked("redirected away from youtube.com")

def analyse(final_url, text):
    """The answer to a channel page request -> parse_page() result; Blocked, or ValueError when it is no channel page."""
    check_final(final_url)
    r = parse_page(text)
    if r is None:
        low = text.lower()
        if any(m in low for m in BLOCK_MARKERS):
            raise Blocked("blocked page")
        raise ValueError("no channel data")
    return r

def parse_feed(text):
    """The channel's Atom feed -> dict(title, published, vid) of its newest video; ValueError when there is none."""
    if "<!DOCTYPE" in text[:2000].upper() or "<!ENTITY" in text.upper():
        raise ValueError("feed refused")
    try:
        root = xml.etree.ElementTree.fromstring(text.strip().encode("utf-8"))
    except (xml.etree.ElementTree.ParseError, ValueError):
        raise ValueError("bad feed")
    ns, yt = "{http://www.w3.org/2005/Atom}", "{http://www.youtube.com/xml/schemas/2015}"
    best = None
    for e in root.iter(ns + "entry"):
        title = (e.findtext(ns + "title") or "").strip()
        pub = (e.findtext(ns + "published") or "").strip()
        if title and (best is None or pub > best["published"]):
            best = dict(title=title[:140], published=pub, vid=(e.findtext(yt + "videoId") or "").strip()[:20])
    if best is None:
        raise ValueError("no videos")
    return best

def get_page(url, timeout=20, limit=PAGE_LIMIT):
    """GET over https only with the browser-like headers; returns (the final address after redirects, the text)."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)[:limit]
        final = r.geturl()
    return final, data.decode("utf-8", errors="replace")

# ---------------------------------------------------------------- the feed: one request at a time, politely
class Feed:
    """Reads the channels one request at a time, each when it is due (the one on screen first), with a random pause
    between requests; stays away for an hour after a block."""
    def __init__(self, fetch=None, rng=None):
        self.fetch = fetch or get_page
        self.rng = rng or random.Random()
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.accts, self.every, self.sel, self.want_feed = [], MIN_EVERY_S * 2, 0, True
        self.data, self.rss, self.tried, self.rtried, self.gone, self.err = {}, {}, {}, {}, {}, {}
        self.blocked_until, self.next_ok = 0.0, 0.0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def setup(self, accts, every, sel, want_feed):
        with self.lock:
            self.accts, self.every, self.sel, self.want_feed = list(accts), max(MIN_EVERY_S, every), sel, want_feed
    def target(self, now):
        """(channel, 'page' or 'feed') to ask now, or None: nothing while resting after a block or between requests."""
        if now < self.blocked_until or now < self.next_ok or not self.accts:
            return None
        def due(a):
            k = a["key"]
            if not a["url"] or now - self.tried.get(k, -1e9) < RETRY_S or now - self.gone.get(k, -1e9) < GONE_S:
                return False
            return k not in self.data or now - self.data[k]["at"] >= self.every
        todo = [a for a in self.accts if due(a)]
        if todo:
            shown = self.accts[self.sel % len(self.accts)]
            if shown in todo and shown["key"] not in self.data:
                return shown, "page"
            return min(todo, key=lambda a: self.data[a["key"]]["at"] if a["key"] in self.data else 0.0), "page"
        if self.want_feed:
            def feed_due(a):
                k = a["key"]
                d = self.data.get(k)
                return bool(d and d.get("cid")) and now - self.rtried.get(k, -1e9) >= RETRY_S and \
                    (k not in self.rss or now - self.rss[k]["at"] >= self.every)
            todo = [a for a in self.accts if feed_due(a)]
            if todo:
                return min(todo, key=lambda a: self.rss[a["key"]]["at"] if a["key"] in self.rss else 0.0), "feed"
        return None
    def step(self, now):
        """At most one request. Returns (channel, kind) asked for, or None."""
        with self.lock:
            job = self.target(now)
            if job is None:
                return None
            self.next_ok = now + self.rng.uniform(*GAP_S)
        a, kind = job
        k = a["key"]
        try:
            if kind == "page":
                r = analyse(*self.fetch(a["url"]))
                with self.lock:
                    self.data[k] = dict(r, at=now)
                    self.err.pop(k, None); self.gone.pop(k, None)
            else:
                final, text = self.fetch(feed_url(self.data[k]["cid"]))
                check_final(final)
                r = parse_feed(text)
                with self.lock:
                    self.rss[k] = dict(r, at=now)
        except Blocked:
            with self.lock:
                self.blocked_until = now + BLOCK_S
                self.tried[k] = now
                if kind == "page":
                    self.err[k] = "BLOCKED"
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.blocked_until = now + BLOCK_S
                    self.tried[k] = now
                    self.err[k] = "BLOCKED"
                elif kind == "feed":
                    self.rtried[k] = now
                elif e.code in (404, 410):
                    self.gone[k], self.err[k] = now, "NOT FOUND"
                else:
                    self.tried[k], self.err[k] = now, "HTTP %d" % e.code
        except Exception as e:
            with self.lock:
                if kind == "feed":
                    self.rtried[k] = now
                else:
                    self.tried[k] = now
                    self.err[k] = "OFFLINE" if isinstance(e, (OSError, urllib.error.URLError, TimeoutError)) else \
                        "NO DATA" if isinstance(e, ValueError) else type(e).__name__
        return job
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
            return dict(data=dict(self.data), rss=dict(self.rss), err=dict(self.err), blocked=self.blocked_until)

# ---------------------------------------------------------------- history: daily snapshots
def _count(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e12 else None

def day_of(ts):
    """The local calendar day of a time, as 'YYYY-MM-DD' (the key of the daily history)."""
    return time.strftime("%Y-%m-%d", time.localtime(ts))

def record(hist, first, key, n, now):
    """Note a count: the day's entry keeps the latest count of that day, `first` the first count ever seen. Days beyond
    KEEP_DAYS are dropped. Returns True when something changed (worth saving)."""
    h = hist.setdefault(key, {})
    day = day_of(now)
    changed = h.get(day) != n
    h[day] = n
    for old in sorted(h)[:-KEEP_DAYS]:
        del h[old]
    if key not in first:
        first[key] = [day, n]; changed = True
    return changed

def changes(hist, first, key, now):
    """(change since yesterday, change since first seen, the last CHART_DAYS daily counts oldest first). 'Since
    yesterday' compares with the last count of the most recent earlier day that has one; None without one. The chart is
    empty until at least two different values exist."""
    h = hist.get(key) or {}
    today = day_of(now)
    if today not in h:
        return None, None, []
    n = h[today]
    before = [d for d in sorted(h) if d < today]
    d1 = n - h[before[-1]] if before else None
    f = first.get(key)
    d0 = n - f[1] if isinstance(f, list) and len(f) == 2 and _count(f[1]) is not None else None
    vals = [h[d] for d in sorted(h)[-CHART_DAYS:]]
    return d1, d0, vals if len(set(vals)) >= 2 else []

def clean_hist(v):
    """The saved history, keeping only well-formed days and counts."""
    out = {}
    for k, h in (v.items() if isinstance(v, dict) else ()):
        if isinstance(k, str) and isinstance(h, dict):
            days = {d: n for d, n in h.items() if isinstance(d, str) and re.match(r"^\d{4}-\d\d-\d\d$", d)
                    and _count(n) is not None}
            if days:
                out[k] = dict(sorted(days.items())[-KEEP_DAYS:])
    return out

# ---------------------------------------------------------------- text: Latin in the kit typeface, others through GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f. Built only
    when needed and only on Windows; any failure leaves the app with the kit typeface."""
    WB, HB = 256, 28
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
                                                                 ctypes.POINTER(wt.SIZE)])):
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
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

def draw_item(cv, it, x, y, color, weight=0.15):
    """One text item: ("S", text, size) in the kit typeface, or ("R", width, rows, px) rasterised by Windows (its glyphs
    sit a little lower in their box, so it is drawn 3 pixels higher)."""
    if it[0] == "S":
        draw_smooth(cv, it[1], x, y, it[2], color, weight)
        return
    lim = X1 + 1 - x
    for dy, row in enumerate(it[2]):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0" and x + dx >= X0:
                cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)

def marquee(cv, it, off, y, color):
    """A text item scrolled by `off` pixels inside the margins; the copy that wraps round follows after a gap."""
    w, tw = R - L + 1, item_width(it)
    tmp = Canvas()
    for sx in (L - off, L - off + tw + 28):
        draw_item(tmp, it, sx, y, color)
    for yy in range(max(0, y - 1), min(H, y + 10)):
        i = (yy * W + L) * 3
        cv.px[i:i + w * 3] = tmp.px[i:i + w * 3]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None, rng=None, text=None):
        self.persist, self.now, self.mono = persist, now, mono
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        d = {"hist": {}, "first": {}, "sel": 0, "view": "", "style_seen": ""}
        self.s = load_settings(d) if persist else d
        self.s["hist"] = clean_hist(self.s["hist"])
        self.s["first"] = {k: v for k, v in self.s["first"].items() if isinstance(v, list) and len(v) == 2}
        self.feed = Feed(fetch, rng)
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.accts, self.every, self.opt_at = [], 1800, -1e9
        self.show_videos, self.latest, self.rotate = True, True, 15
        self.rot_at = mono()
        self.reload(mono())
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs). Values that are
        not on offer fall back to the defaults."""
        self.opt_at = m
        o = self.options()
        pick = lambda k, ok: o.get(k) if isinstance(o.get(k), (int, float)) and not isinstance(o.get(k), bool) and \
            int(o.get(k)) in ok else OPTIONS[k]
        self.accts = channels_of(o.get("channels"))
        self.every = 60 * int(pick("every", EVERY_CHOICES))
        self.rotate = int(pick("rotate_seconds", ROTATE_CHOICES))
        style = o.get("style") if o.get("style") in STYLES else OPTIONS["style"]
        self.show_videos = o.get("show_videos") if isinstance(o.get("show_videos"), bool) else OPTIONS["show_videos"]
        self.latest = o.get("latest_video") if isinstance(o.get("latest_video"), bool) else OPTIONS["latest_video"]
        if self.s["style_seen"] != style or self.s["view"] not in VIEWS:
            self.s["style_seen"], self.s["view"] = style, style
        if not 0 <= self.s["sel"] < max(1, len(self.accts)):
            self.s["sel"] = 0
        self.feed.setup(self.accts, self.every, self.s["sel"], self.latest)
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        self.hint_until = self.mono() + 5
        self.rot_at = self.mono()
        n = len(self.accts)
        if key in ("F9", "F10") and n:
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % n
            self.feed.setup(self.accts, self.every, self.s["sel"], self.latest)
            self.feed.wake.set()
        elif key == "F11":
            self.s["view"] = VIEWS[(VIEWS.index(self.s["view"]) + 1) % len(VIEWS)]
        else:
            return
        self.save()
    def item(self, s, px, size, width, weight=0.15, long=False):
        """A text as a drawable item fitted to `width` (`long`: not cut, for scrolling; at most ~250 pixels through
        Windows, 90 letters in the kit typeface)."""
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                key = (s, px, width, long)
                if key not in self.cache:
                    if len(self.cache) > 200:
                        self.cache.clear()
                    try:
                        lim = 250 if long else width
                        t = s.strip()
                        while len(t) > 1 and self.text.width(t, px) > lim:
                            t = t[:-1].rstrip()
                        self.cache[key] = ("R",) + self.text.raster(t, px) + (px,)
                    except Exception:
                        self.text = None                       # GDI failed: the kit typeface from now on
                        return self.item(s, px, size, width, weight, long)
                return self.cache[key]
        a = ascii_only(s)
        if not a:
            return ("S", "?", size)
        return ("S", a[:90] if long else clip(a, width, size, weight), size)
    def card(self, a, st, now):
        """What one channel shows: its count, changes and latest video, or why there is none."""
        k = a["key"]
        d = st["data"].get(k)
        name = a["label"] or (d["title"] if d and d["title"] else "") or a["shown"]
        short = ascii_only(a["label"] or (d["title"] if d else "")) or a["shown"]
        c = dict(name=self.item(name, 11, 8, R - L - 22, 0.15), short=short, count=None, d1=None, d0=None, chart=[],
                 videos=None, note="", dim=0, latest=None, off=0, wait=0)
        if a["err"]:
            return dict(c, note=a["err"])
        left = st["blocked"] - now
        err = st["err"].get(k, "")
        if left > 0:
            err = "BLOCKED"
            c["wait"] = int(-(-left // 60))
        if d is None:
            return dict(c, note=err or "LOADING")
        age = now - d["at"]
        c["dim"] = 0 if age <= 3 * self.every else 1 if age <= 12 * self.every else 2
        c["videos"] = d["videos"]
        if d["subs"] is None:
            c["note"] = "HIDDEN"
        else:
            if record(self.s["hist"], self.s["first"], k, d["subs"], now):
                self.save()
            d1, d0, chart = changes(self.s["hist"], self.s["first"], k, now)
            c.update(count=d["subs"], d1=d1, d0=d0, chart=chart, note=err)
        r = st["rss"].get(k)
        if self.latest and r:
            it = self.item(r["title"], 11, 7, R - L + 1, 0.15, long=True)
            tw = item_width(it)
            c["latest"] = it
            c["off"] = 0 if tw <= R - L + 1 else (int(now) * 8) % (tw + 28)
        return c
    def tick(self, mono):
        """Auto-rotation between channels (not in the list view, and never while there is only one)."""
        n = len(self.accts)
        if self.rotate and n > 1 and self.s["view"] != "list" and mono - self.rot_at >= self.rotate:
            self.rot_at = mono
            self.s["sel"] = (self.s["sel"] + 1) % n
            self.feed.setup(self.accts, self.every, self.s["sel"], self.latest)
    def view(self, st, now, mono):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if mono - self.opt_at >= 5:
            self.reload(mono)
        self.tick(mono)
        base = dict(hint=mono < self.hint_until, n=len(self.accts), videos_on=self.show_videos)
        if not self.accts:
            return dict(base, mode="empty")
        cards = [self.card(a, st, now) for a in self.accts]
        sel = self.s["sel"] % len(cards)
        if self.s["view"] == "list":
            return dict(base, mode="list", sel=sel, rows=[(c["short"], c["count"], c["note"], c["dim"]) for c in cards])
        return dict(base, mode=self.s["view"], pos=sel + 1, **cards[sel])
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
def tri(cv, pts, c):
    """A filled triangle with soft edges (edge distances, smallest wins) and rounded corners from a thin outline."""
    (x0, y0), (x1, y1), (x2, y2) = pts
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    sg = 1.0 if area > 0 else -1.0
    edges = []
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y1)), ((x1, y1), (x2, y2)), ((x2, y2), (x0, y0))):
        ln = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 or 1.0
        edges.append((ax, ay, bx - ax, by - ay, ln))
    for yy in range(int(min(y0, y1, y2)) - 1, int(max(y0, y1, y2)) + 2):
        for xx in range(int(min(x0, x1, x2)) - 1, int(max(x0, x1, x2)) + 2):
            d = min(sg * ((yy + 0.5 - ay) * ex - (xx + 0.5 - ax) * ey) / ln for ax, ay, ex, ey, ln in edges)
            cv.blend(xx, yy, c, _cov(d))
    cv.polyline(list(pts) + [pts[0]], 0.8, c)

def play_glyph(cv, x, y, w=18, h=13, fade=1.0):
    """The YouTube play button: a rounded red rectangle with a white triangle."""
    red = tuple(int(v * fade) for v in SYS_RED)
    cv.rrect(x, y, w, h, min(5, h // 2.2), red)
    cx, cy, k = x + w / 2.0 + 0.7, y + h / 2.0, h / 5.2
    tri(cv, [(cx - k * 0.8, cy - k * 1.1), (cx - k * 0.8, cy + k * 1.1), (cx + k * 1.3, cy)], (255, 255, 255))

def err_words(err):
    """'OSError' -> 'OS ERROR'; a long name loses its 'Error'."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def hint_text():
    a, b, c = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
    for h in ("%s NEXT  %s PREV  %s VIEW" % (a, b, c), "%s NEXT  %s VIEW" % (a, c), "%s NEXT" % a):
        if smooth_width(h, 7) <= R - L + 1:
            return h
    return a

def sparkline(cv, vals, x, y, w, h, color):
    """The daily counts as a smooth line over a faint base line."""
    cv.rect(x, y + h, w, 1, GRAY5)
    lo, hi = min(vals), max(vals)
    span = hi - lo or 1
    step = (w - 3) / float(CHART_DAYS - 1)
    x0 = x + w - 2 - step * (len(vals) - 1)
    pts = [(x0 + i * step, y + h - 1 - (v - lo) / span * (h - 2)) for i, v in enumerate(vals)]
    cv.polyline(pts, 1.5, color)
    cv.dot(pts[-1][0], pts[-1][1], 1.8, color)

def capsule(cv, x, y, val, cap, h=10):
    """A capsule holding a change ('+1.2K') in green / red / grey and its caption; returns the right edge."""
    txt = signed(val)
    col = GRAY1 if not val else SYS_GREEN if val > 0 else SYS_RED
    w = smooth_width(txt, 7, 0.16) + 3 + smooth_width(cap, 7) + 10
    cv.rrect(x, y, w, h, h / 2.0, tuple(v // 5 for v in col))
    draw_smooth(cv, txt, x + 5, y + 2, 7, col, 0.16)
    draw_smooth(cv, cap, x + 8 + smooth_width(txt, 7, 0.16), y + 2, 7, GRAY1)
    return x + w

def capsule_width(val, cap):
    return smooth_width(signed(val), 7, 0.16) + 3 + smooth_width(cap, 7) + 10

COUNT_COLOR = (LABEL, LABEL2, GRAY2)
NOTE_HELP = {"LOADING": "", "BLOCKED": "YOUTUBE REFUSED THE PAGE", "NOT FOUND": "CHECK THE CHANNEL NAME",
             "HIDDEN": "NO COUNT ON THE PAGE", "OFFLINE": "NO CONNECTION", "NO DATA": "PAGE HAS NO COUNT",
             "BAD CHANNEL": "USE @HANDLE OR UC ID", "BAD CHANNEL ID": "UC + 22 LETTERS",
             "NOT YOUTUBE": "YOUTUBE.COM ONLY"}
SHORT_NOTES = ("BLOCKED", "OFFLINE", "HIDDEN", "NOT FOUND", "NO DATA", "LOADING")

def name_row(cv, s, y, centre):
    """The play glyph and the channel name (an item), on the line starting at y."""
    nm = s["name"]
    nw = item_width(nm)
    gw = 18
    x = int((X0 + X1) / 2.0 - (gw + 5 + nw) / 2.0) if centre else L
    play_glyph(cv, x, y, gw, 13, 0.55 if s.get("dim", 0) == 2 else 1.0)
    draw_item(cv, nm, x + gw + 5, y + 3 + (8 - nm[2] if nm[0] == "S" else 0), LABEL2 if s.get("dim", 0) else LABEL)

def footer_line(cv, s, fallback=""):
    """Key hint, else the latest video title (scrolling when long), else the note, else the fallback caption."""
    if s["hint"]:
        footer(cv, hint_text())
    elif s["latest"] is not None:
        it = s["latest"]
        if item_width(it) <= R - L + 1:
            draw_item(cv, it, int(CX - item_width(it) / 2.0), 77, GRAY1)
        else:
            marquee(cv, it, s["off"], 77, GRAY1)
    elif s["note"] and s["count"] is not None:
        footer(cv, clip(err_words(s["note"]), R - L + 1, 7), SYS_ORANGE)
    elif fallback:
        footer(cv, clip(fallback, R - L + 1, 7), GRAY1)

def render(s):
    cv = Canvas()
    if s["mode"] == "empty":
        header(cv, "YOUTUBE", SYS_RED)
        play_glyph(cv, CX - 9, 13)
        for i, ln in enumerate(("ADD CHANNELS", "ON THE STORE PAGE")):
            csmooth(cv, ln, 31 + i * 12, 9, LABEL, 0.16)
        csmooth(cv, "@HANDLE OR UC ID", 59, 7, LABEL2)
        footer(cv, "SUBSCRIBER COUNTER", GRAY2)
        return cv
    if s["mode"] == "list":
        header(cv, "YOUTUBE", SYS_RED, "%d/%d" % (s["sel"] + 1, s["n"]))
        rows = s["rows"]
        top = max(0, min(s["sel"] - 2, len(rows) - 5))
        for i, (name, count, note, dim) in enumerate(rows[top:top + 5]):
            y = 13 + i * 12
            on = top + i == s["sel"]
            if on:
                cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, 12, 4, GRAY6)
            cv.dot(L + 3, y + 5, 2.5, SYS_RED if count is not None and dim < 2 else GRAY3)
            val = fmt_count(count) if count is not None else (note or "--")
            vsize = 8 if count is not None else 7
            vcol = COUNT_COLOR[dim] if count is not None else GRAY2 if note == "LOADING" else SYS_ORANGE
            val = clip(val, 52, vsize)
            vw = smooth_width(val, vsize, 0.15)
            rsmooth(cv, val, R - 1, y + 2 + (8 - vsize), vsize, vcol)
            draw_smooth(cv, clip(name, R - 1 - vw - 6 - (L + 9), 7), L + 9, y + 3, 7, LABEL if on else LABEL2)
        footer(cv, hint_text() if s["hint"] else "%d CHANNELS" % s["n"], GRAY1)
        return cv
    big = s["mode"] == "big"
    header(cv, "YOUTUBE", SYS_RED, "OLD" if s["dim"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["dim"] else LABEL2)
    if s["count"] is None:                                       # LOADING, BLOCKED, NOT FOUND, HIDDEN, OFFLINE ...
        name_row(cv, s, 13, False)
        note = s["note"]
        words = err_words(note)
        size = fit_size(words, R - L + 1, (14, 12, 10, 9, 8, 7), 0.17)
        csmooth(cv, clip(words, R - L + 1, size, 0.17), 34, size, GRAY1 if note == "LOADING" else SYS_ORANGE, 0.17)
        sub = "RETRY IN %dM" % s["wait"] if note == "BLOCKED" and s["wait"] else NOTE_HELP.get(note, "RETRYING")
        if sub:
            csmooth(cv, clip(sub, R - L + 1, 7), 54, 7, GRAY1)
        footer_line(cv, dict(s, count=None), "")
        return cv
    text = fmt_count(s["count"])
    col = COUNT_COLOR[s["dim"]]
    if big:
        size = fit_size(text, R - L + 1, range(30, 13, -1), 0.17)
        csmooth(cv, text, 15 + 30 - size, size, col, 0.17)
        name_row(cv, s, 49, True)
        caps = [(v, c) for v, c in ((s["d1"], "1D"), (s["d0"], "ALL")) if v is not None]
        if len(caps) == 2 and capsule_width(*caps[0]) + capsule_width(*caps[1]) + 4 > R - L + 1:
            caps = caps[:1]
        total = sum(capsule_width(*c) for c in caps) + 4 * (len(caps) - 1)
        x = int(CX - total / 2.0)
        for v, c in caps:
            x = capsule(cv, x, 62, v, c) + 4
        if not caps:
            csmooth(cv, "FIRST READ", 63, 7, GRAY2)
        vid = " %s VIDEOS" % fmt_count(s["videos"]) if s["videos_on"] and s["videos"] is not None else ""
        footer_line(cv, s, "SUBSCRIBERS" + vid)
        return cv
    name_row(cv, s, 13, False)
    size = fit_size(text, R - L + 1, range(22, 11, -1), 0.17)
    draw_smooth(cv, text, L, 29 + 22 - size, size, col, 0.17)
    cap = "SUBSCRIBERS"
    vid = "%s VIDEOS" % fmt_count(s["videos"]) if s["videos_on"] and s["videos"] is not None else ""
    if vid and smooth_width(cap, 7) + smooth_width(vid, 7) + 6 > R - L + 1:
        cap = "SUBS"
    draw_smooth(cv, cap, L, 54, 7, GRAY1)
    if vid:
        rsmooth(cv, vid, R, 54, 7, LABEL2)
    if s["d1"] is not None:
        edge = capsule(cv, L, 63, s["d1"], "1D")
    else:
        edge = L
        draw_smooth(cv, "FIRST READ", L, 65, 7, GRAY2)
        edge = L + smooth_width("FIRST READ", 7)
    if s["chart"]:
        sparkline(cv, s["chart"], edge + 6, 63, R - edge - 6 + 1, 9, SYS_RED)
    elif s["d0"] is not None and s["d1"] is not None and capsule_width(s["d0"], "ALL") <= R - edge - 4:
        capsule(cv, R - capsule_width(s["d0"], "ALL") + 1, 63, s["d0"], "ALL")
    footer_line(cv, s, "")
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
DAY = 86400
CID = "UCabcdefghijklmnopqrstuv"

def page_new(title, subs, videos, cid=CID, handle="SomeChannel"):
    """A channel page in the newer layout (contentMetadataViewModel), trimmed."""
    return ('<html><head><meta property="og:title" content="%s"><meta property="og:description" content="A channel.">'
            '<link rel="canonical" href="https://www.youtube.com/channel/%s"><title>%s - YouTube</title></head><body>'
            '<script>var ytInitialData = {"header":{"pageHeaderRenderer":{"content":{"pageHeaderViewModel":{"title":'
            '{"dynamicTextViewModel":{"text":{"content":"%s"}}},"metadata":{"contentMetadataViewModel":{"metadataRows":'
            '[{"metadataParts":[{"text":{"content":"@%s"}}]},{"metadataParts":[{"text":{"content":"%s subscribers",'
            '"styleRuns":[{"startIndex":0,"length":10}]}},{"text":{"content":"%s videos"}}]}],"delimiter":"\\u2022"}}}}}},'
            '"metadata":{"channelMetadataRenderer":{"title":"%s","externalId":"%s","description":"x {y}"}}};</script>'
            '</body></html>' % (title, cid, title, title, handle, subs, videos, title, cid))

def page_old(title, subs_text, cid=CID, label="1.23 million subscribers"):
    """A channel page in the older layout (c4TabbedHeaderRenderer with subscriberCountText), trimmed."""
    return ('<html><head><meta property="og:title" content="%s"><title>%s - YouTube</title></head><body><script>'
            'var ytInitialData = {"header":{"c4TabbedHeaderRenderer":{"channelId":"%s","title":"%s",'
            '"subscriberCountText":{"accessibility":{"accessibilityData":{"label":"%s"}},"simpleText":"%s"},'
            '"videosCountText":{"runs":[{"text":"456"},{"text":" videos"}]}}},"metadata":{"channelMetadataRenderer":'
            '{"title":"%s","externalId":"%s"}}};</script></body></html>' % (title, title, cid, title, label,
                                                                           subs_text, title, cid))

PAGE_RUNS = ('<script>{"header":{"c4TabbedHeaderRenderer":{"channelId":"%s","title":"R","subscriberCountText":'
             '{"runs":[{"text":"12.3K"},{"text":" subscribers"}]},"videoCountText":{"simpleText":"1 video"}}}}</script>' % CID)
PAGE_HEX = ('<script>var d = JSON.parse(\'\\x7b\\x22header\\x22:\\x7b\\x22subscriberCountText\\x22:\\x7b\\x22simpleText\\x22:'
            '\\x2212.5M subscribers\\x22\\x7d\\x7d\\x7d\');</script>')
PAGE_META = ('<html><head><meta name="description" content="12.3K subscribers \\u00b7 200 videos"></head><body>x</body></html>')
PAGE_PLAIN = '<html><body><div class="x">  45.6K subscribers </div></body></html>'
PAGE_HIDDEN = ('<html><head><meta property="og:title" content="Quiet"></head><body><script>{"metadata":'
               '{"channelMetadataRenderer":{"title":"Quiet","externalId":"%s"}}}</script></body></html>' % CID)
PAGE_CONSENT = ('<html><body>Before you continue to YouTube '
                '<form action="https://consent.youtube.com/save"></form></body></html>')
PAGE_TRAFFIC = '<html><body>Our systems have detected unusual traffic from your computer network.</body></html>'
FEED_XML = ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
            'xmlns="http://www.w3.org/2005/Atom"><title>Some Channel</title>'
            '<entry><id>yt:video:AAAAAAAAAAA</id><yt:videoId>AAAAAAAAAAA</yt:videoId>'
            '<title>10 tips &amp; tricks</title>'
            '<published>2026-12-01T10:00:00+00:00</published></entry>'
            '<entry><id>yt:video:BBBBBBBBBBB</id><yt:videoId>BBBBBBBBBBB</yt:videoId><title>Older video</title>'
            '<published>2026-11-20T10:00:00+00:00</published></entry></feed>')

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _http(code):
    return urllib.error.HTTPError("https://www.youtube.com/", code, "x", {}, None)

SAMPLE = ["Fox=@PixelFoxTV", "@SomeChannel", "UC" + "b" * 22, "https://www.youtube.com/@Gadgets"]
SAMPLE_PAGES = {"@pixelfoxtv": ("Pixel Fox TV", "1.23M", "456"), "@somechannel": ("Some Channel", "12.3K", "88"),
                "id:UC" + "b" * 22: ("Tiny Cooking", "999", "12"), "@gadgets": ("Gadgets", "5.4M", "2.1K")}

def _app(lines=SAMPLE, pages=None, opts=None, **kw):
    """An app whose requests are answered from `pages` (channel key -> (title, subs, videos), an HTML string or an
    exception) and whose feed requests give FEED_XML."""
    f, asked = FakeTime(), []
    pages = dict(SAMPLE_PAGES if pages is None else pages)
    options = dict(OPTIONS, channels=list(lines), **(opts or {}))
    by_url = {}
    def fetch(url):
        asked.append(url)
        if "/feeds/" in url:
            v = pages.get("feed", FEED_XML)
            if isinstance(v, Exception):
                raise v
            return url, v
        a = by_url[url]
        v = pages.get(a["key"])
        if isinstance(v, Exception):
            raise v
        if isinstance(v, tuple):
            v = page_new(*v)
        return (v[0], v[1]) if isinstance(v, list) else (url, v)
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch, options=lambda: options, rng=random.Random(7), **kw)
    for e in a.accts:
        by_url[e["url"]] = e
    a.hint_until = 0
    a.rot_at = f.mono()
    return a, f, asked, pages, options

def _run(a, f, secs, tick=TICK_S):
    for _ in range(int(secs // tick)):
        a.feed.step(f.now()); f.go(tick)

def _history(a, key, vals, now=T0):
    for i, v in enumerate(vals):
        record(a.s["hist"], a.s["first"], key, v, now - (len(vals) - i) * DAY)

def previews():
    a, f, _, _, _ = _app(opts=dict(rotate_seconds=0))
    _history(a, "@pixelfoxtv", [1180000, 1182000, 1184000, 1184000, 1190000, 1196000, 1201000, 1204000, 1210000, 1214000,
                                1219000, 1222000, 1226000])
    _history(a, "@somechannel", [12100, 12100, 12200])
    _run(a, f, 400)
    one = a.snapshot()
    a.on_key("F9"); a.hint_until = 0
    two_a = a.snapshot()
    a.on_key("F10"); a.on_key("F11"); a.hint_until = 0                       # big style
    two = a.snapshot()
    a.on_key("F11"); a.hint_until = 0
    three = a.snapshot()
    return [("1_card.png", one), ("2_big.png", dict(two, name=two["name"])), ("3_list.png", three)]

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

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # normalising what is typed on the store page
    e = [parse_channel(x) for x in ("@SomeChannel", "somechannel", " Name = @SomeChannel ",
                                     "https://www.youtube.com/@SomeChannel/videos", "youtube.com/@SomeChannel?si=1",
                                     "UC" + "a" * 22, "/channel/x", "m.youtube.com/channel/UC" + "a" * 22,
                                     "https://www.youtube.com/c/OldName", "https://www.youtube.com/user/OldUser")]
    check("keys", [x["key"] for i, x in enumerate(e) if i != 6], ["@somechannel"] * 5 + ["id:UC" + "a" * 22] * 2 +
          ["c:oldname", "c:olduser"])
    check("urls", [x["url"] for i, x in enumerate(e) if i != 6],
          ["https://www.youtube.com/@SomeChannel?hl=en", "https://www.youtube.com/@somechannel?hl=en"] +
          ["https://www.youtube.com/@SomeChannel?hl=en"] * 3 +
          ["https://www.youtube.com/channel/UC" + "a" * 22 + "?hl=en"] * 2 +
          ["https://www.youtube.com/c/OldName?hl=en", "https://www.youtube.com/c/OldUser?hl=en"])
    check("no host in the address", (e[6]["err"], e[6]["url"]), ("NOT YOUTUBE", ""))
    check("label", (e[2]["label"], e[0]["label"]), ("Name", ""))
    bad = {"": "BAD CHANNEL", "a": "BAD CHANNEL", "bad name": "BAD CHANNEL", "@a/b": "NOT YOUTUBE",
           "https://example.com/@x": "NOT YOUTUBE",
           "https://youtube.com.evil.org/@abc": "NOT YOUTUBE", "https://www.youtube.com/watch?v=abc": "BAD CHANNEL",
           "https://www.youtube.com/channel/UCshort": "BAD CHANNEL ID", "@" + "a" * 31: "BAD CHANNEL", "a?b=c": "BAD CHANNEL"}
    check("refused", {k: (parse_channel(k)["err"], parse_channel(k)["url"]) for k in bad}, {k: (v, "") for k, v in bad.items()})
    check("list", [x["key"] for x in channels_of(["@abc", "", "# c", "ABC", 5, "@def"])], ["@abc", "@def"])
    check("list bounded", (len(channels_of(["@chan%02d" % i for i in range(30)])), channels_of("x")), (MAX_CHANNELS, []))
    # numbers
    check("parse subs", [parse_subs_text(t) for t in ("999 subscribers", "1.2K subscribers", "12.3K subscribers",
          "123K subscribers",
          "1.23M subscribers", "12.5M subscribers", "1.2B subscribers", "1 subscriber", "No subscribers", "1,234 subscribers",
          "1.23 million subscribers", "12.3 thousand subscribers", "1.23M\xa0subscribers", "@x \u2022 5.4M subscribers",
          "1,23 M subscribers",
          "hello", "", None, "5 videos")],
          [999, 1200, 12300, 123000, 1230000, 12500000, 1200000000, 1, 0, 1234, 1230000, 12300, 1230000, 5400000, 1230000,
           None, None, None, None])
    check("parse videos", [parse_videos_text(t) for t in ("456 videos", "1 video", "No videos", "2.1K videos",
                                                          "12 subscribers")],
          [456, 1, 0, 2100, None])
    check("format", [fmt_count(n) for n in (None, 0, 999, 1000, 1200, 1234, 9995, 12300, 123000, 999499, 999500, 1230000,
                                          12500000, 123000000, 1200000000, -1500)],
          ["--", "0", "999", "1K", "1.2K", "1.23K", "10K", "12.3K", "123K", "999K", "1M", "1.23M", "12.5M", "123M",
           "1.2B", "-1.5K"])
    check("round trip", all(parse_subs_text(fmt_count(n) + " subscribers") == n for n in
                            (7, 999, 1000, 1200, 12300, 123000, 1230000, 12500000, 1200000000)), True)
    check("signed", [signed(n) for n in (None, 0, 5, -12, 15000, 1200)], ["--", "+0", "+5", "-12", "+15K", "+1.2K"])
    # the page parsers: every strategy on its own
    for name, page, want in (("a: simpleText", page_old("Some Channel", "1.23M subscribers"), (1230000, "a", 456)),
                             ("a: label only", page_old("X", "?", label="12.3 thousand subscribers"), (12300, "a", 456)),
                             ("a: runs", PAGE_RUNS, (12300, "a", 1)),
                             ("a: hex-escaped", PAGE_HEX, (12500000, "a", None)),
                             ("b: new layout", page_new("Some Channel", "4.56M", "789"), (4560000, "b", 789)),
                             ("b: one subscriber", page_new("S", "1", "0").replace("1 subscribers", "1 subscriber"),
                              (1, "b", 0)),
                             ("b: no subscribers", page_new("S", "No", "0"), (0, "b", 0)),
                             ("c: meta tag", PAGE_META, (12300, "c", 200)),
                             ("d: plain text", PAGE_PLAIN, (45600, "d", None))):
        r = parse_page(page)
        check("parse " + name, (r["subs"], r["how"], r["videos"]) if r else r, want)
    r = parse_page(page_new("Some Channel", "1.23M", "456"))
    check("title and id", (r["title"], r["cid"], r["hidden"]), ("Some Channel", CID, False))
    r = parse_page(page_old("Old &amp; Co", "999 subscribers"))
    check("old title and id", (r["title"], r["cid"]), ("Old & Co", CID))
    r = parse_page(PAGE_HIDDEN)
    check("hidden", (r["subs"], r["hidden"], r["title"], r["cid"]), (None, True, "Quiet", CID))
    check("not a channel", parse_page("<html><body>hello world</body></html>"), None)
    junk = ('"subscriberCountText":{', '"subscriberCountText":{"simpleText":"', "{" * 500,
            '"contentMetadataViewModel":{"x":"\\', "<meta " + "a" * 5000, "")
    check("no crash on junk", [parse_page(x) for x in junk], [None] * 6)
    # blocked / consent / captcha detection and the rest of analyse()
    for what, url, text, want in (("consent redirect", "https://consent.youtube.com/m?continue=x", "<html></html>", "Blocked"),
                                   ("captcha redirect", "https://www.google.com/sorry/index?x", "", "Blocked"),
                                   ("sorry path", "https://www.youtube.com/sorry/index", "", "Blocked"),
                                   ("left youtube", "https://example.org/x", page_old("a", "5 subscribers"), "Blocked"),
                                   ("consent page text", "https://www.youtube.com/@x", PAGE_CONSENT, "Blocked"),
                                   ("unusual traffic", "https://www.youtube.com/@x", PAGE_TRAFFIC, "Blocked"),
                                   ("no channel data", "https://www.youtube.com/@x", "<html>ok</html>", "ValueError"),
                                   ("fine", "https://www.youtube.com/@x", page_old("a", "5 subscribers"), "ok")):
        try:
            got = "ok" if analyse(url, text)["subs"] == 5 else "wrong"
        except Blocked:
            got = "Blocked"
        except ValueError:
            got = "ValueError"
        check("analyse: " + what, got, want)
    # the feed of the latest video
    check("rss", parse_feed(FEED_XML), dict(title="10 tips & tricks", published="2026-12-01T10:00:00+00:00",
                                           vid="AAAAAAAAAAA"))
    for what, x in (("garbage", "<<<"), ("empty", ""), ("no entries", '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'),
                    ("entity bomb", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><feed>&a;</feed>')):
        try:
            parse_feed(x); check("rss " + what, True, False)
        except ValueError:
            pass
    # history, deltas and the chart (fake clock)
    h, first = {}, {}
    record(h, first, "k", 1000, T0 - 3 * DAY)
    record(h, first, "k", 1100, T0 - 2 * DAY)
    record(h, first, "k", 1200, T0 - 2 * DAY + 600)
    check("no today yet", changes(h, first, "k", T0), (None, None, []))
    record(h, first, "k", 1250, T0)
    check("changes", changes(h, first, "k", T0), (50, 250, [1000, 1200, 1250]))
    record(h, first, "k", 1190, T0 + 60)
    check("a loss", changes(h, first, "k", T0 + 60)[:2], (-10, 190))
    flat = {"n": {day_of(T0 - DAY): 5, day_of(T0): 5}}
    check("chart needs two different values", changes(flat, {"n": [day_of(T0 - DAY), 5]}, "n", T0), (0, 0, []))
    check("first day only", changes({"n": {day_of(T0): 5}}, {"n": [day_of(T0), 5]}, "n", T0), (None, 0, []))
    for i in range(80):
        record(h, first, "k", 2000 + i, T0 + i * DAY)
    check("history bounded, first kept", (len(h["k"]), first["k"][1], len(changes(h, first, "k", T0 + 79 * DAY)[2])),
          (KEEP_DAYS, 1000, CHART_DAYS))
    check("saved history checked", clean_hist({"a": {"2026-12-01": 5, "bad": 3, "2026-12-02": "x"}, "b": 4, 5: {}}),
          {"a": {"2026-12-01": 5}})
    # the feed: one request at a time, random pauses, the one on screen first, each channel when it is due
    a, f, asked, pages, opts = _app(opts=dict(rotate_seconds=0))
    a.s["sel"] = 2; a.reload(f.mono())
    w = a.snapshot()
    check("nothing yet", (w["mode"], w["count"], w["note"], w["pos"], w["n"]), ("card", None, "LOADING", 3, 4))
    a.feed.step(f.now())
    check("on-screen channel first", asked, ["https://www.youtube.com/channel/UC" + "b" * 22 + "?hl=en"])
    a.feed.step(f.now())
    check("pause between requests", len(asked), 1)
    f.go(GAP_S[1] + 1)
    for _ in range(40):
        a.feed.step(f.now()); f.go(GAP_S[1] + 1)
    pg = [x for x in asked if "/feeds/" not in x]
    check("all four read once, then the four feeds", (len(pg), len(asked) - len(pg), len(set(pg))), (4, 4, 4))
    a2, f2, asked2, _, _ = _app()
    times = []
    for _ in range(400):
        n0 = len(asked2); a2.feed.step(f2.now())
        if len(asked2) > n0:
            times.append(f2.now())
        f2.go(1)
    gaps = [b - c for b, c in zip(times[1:], times)]
    check("pauses are jittered between %s and %s" % GAP_S, (len(gaps) > 5, min(gaps) >= GAP_S[0], max(gaps) <= GAP_S[1] + 1,
                                                       len(set(round(g) for g in gaps)) > 1), (True, True, True, True))
    v = a.snapshot()
    check("card", (v["count"], v["videos"], v["d1"], v["d0"], v["chart"], v["dim"], v["note"]), (999, 12, None, 0, [], 0, ""))
    check("latest video", v["latest"], ("S", "10 TIPS & TRICKS", 7))
    pages["id:UC" + "b" * 22] = ("Tiny Cooking", "1.05K", "13")
    f.go(DAY)
    _run(a, f, 3600)
    v = a.snapshot()
    check("next day", (v["count"], v["d1"], v["d0"], len(v["chart"])), (1050, 51, 51, 2))
    # per-channel spacing: 30 minutes default, never less than 15
    for every, want in ((15, 900), (30, 1800), (60, 3600), (5, 1800), (0, 1800), ("x", 1800), (True, 1800)):
        opts["every"] = every; f.go(5); a.snapshot()
        check("every %r" % (every,), a.feed.every, want)
    fd = Feed(); fd.setup([], 60, 0, True)
    check("never faster than 15 minutes", fd.every, MIN_EVERY_S)
    opts["every"] = 30
    b, fb, askedb, pagesb, optsb = _app(lines=["@one11"], opts=dict(rotate_seconds=0))
    pagesb["@one11"] = ("One", "5K", "1")
    _run(b, fb, 100)
    n_page = len([x for x in askedb if "/feeds/" not in x])
    _run(b, fb, 1700)
    check("a channel is read once in 30 minutes", len([x for x in askedb if "/feeds/" not in x]), n_page)
    _run(b, fb, 200)
    check("and again after", len([x for x in askedb if "/feeds/" not in x]), n_page + 1)
    # option clamping
    opts.update(style="weird", show_videos="yes", latest_video=3, rotate_seconds=99, channels="nope")
    f.go(5); s0 = a.snapshot()
    check("bad options", (s0["mode"], a.rotate, a.show_videos, a.latest, len(a.accts)), ("empty", 15, True, True, 0))
    opts.update(channels=list(SAMPLE), style="big", rotate_seconds=20, show_videos=False, latest_video=False)
    f.go(5); s1 = a.snapshot()
    check("good options", (s1["mode"], a.rotate, a.show_videos, a.latest, s1["videos_on"], s1["latest"]),
          ("big", 20, False, False, False, None))
    opts.update(style="card", rotate_seconds=0, show_videos=True, latest_video=True)
    f.go(5); a.snapshot()
    check("a new style option applies", a.s["view"], "card")
    # keys and views: INS = next, INS+LEFT previous, INS+ENTER cycles card, big, list
    a.hint_until = 0
    sel0 = a.s["sel"]
    a.on_key("F9"); check("next", (a.s["sel"], a.snapshot()["hint"]), ((sel0 + 1) % 4, True))
    a.on_key("F10"); a.on_key("F10"); check("previous wraps", a.s["sel"], (sel0 - 1) % 4)
    a.on_key("F11"); check("view big", a.snapshot()["mode"], "big")
    a.on_key("F11"); l = a.snapshot()
    check("view list", (l["mode"], l["sel"], len(l["rows"])), ("list", a.s["sel"], 4))
    a.on_key("F11"); check("view card again", a.snapshot()["mode"], "card")
    a.on_key("F7"); check("other keys change nothing", a.s["view"], "card")
    ins = ins_table(KEYS, INS_KEYS)
    check("INS chords", (ins["INS"], ins["INS+RIGHT"], ins["INS+LEFT"], ins["INS+ENTER"], ins["INS+ESC"],
                         [c for c in ("INS+1", "INS+2", "INS+3", "INS+BACKSPACE", "INS+UP", "INS+DOWN") if c in ins]),
          ("F9", "F9", "F10", "F11", "QUIT", []))
    # rotation between channels
    a.s["sel"] = 0; a.s["view"] = "card"; opts["rotate_seconds"] = 10; f.go(5); a.snapshot(); a.hint_until = 0
    seen = []
    for _ in range(30):
        f.go(5); seen.append(a.snapshot()["pos"])
    check("rotation every 10 s", seen[:8], [2, 2, 3, 3, 4, 4, 1, 1])
    check("rotation visits all", sorted(set(seen)), [1, 2, 3, 4])
    a.on_key("F11"); a.on_key("F11"); pos = a.s["sel"]
    f.go(60); a.snapshot()
    check("no rotation in the list", a.s["sel"], pos)
    a.on_key("F11"); opts["rotate_seconds"] = 0; pos = a.s["sel"]; f.go(300); a.snapshot()
    check("rotation off", a.s["sel"], pos)
    one_ch, f1, _, _, _ = _app(lines=["@solo11"], opts=dict(rotate_seconds=10), pages={"@solo11": ("Solo", "1K", "1")})
    f1.go(60); one_ch.snapshot()
    check("one channel does not rotate", one_ch.s["sel"], 0)
    # failures and states
    c, fc, askedc, pc, _ = _app(lines=["@gone11", "@down11", "@odd111", "@quiet1", "@empty1"],
                                pages={"@gone11": _http(404), "@down11": OSError("x"), "@odd111": "<html>nothing</html>",
                                       "@quiet1": PAGE_HIDDEN, "@empty1": "<html>x</html>", "feed": _http(404)},
                                opts=dict(rotate_seconds=0))
    _run(c, fc, 200)
    notes = []
    for _ in range(5):
        sn = c.snapshot(); notes.append((sn["note"], sn["count"])); c.on_key("F9")
    check("states", notes, [("NOT FOUND", None), ("OFFLINE", None), ("NO DATA", None), ("HIDDEN", None), ("NO DATA", None)])
    n0 = len(askedc); _run(c, fc, 300)
    check("a failed one rests", len(askedc) - n0 <= 1, True)
    check("no retry storm", len(askedc) <= 4 + 3, True)
    pc["@down11"] = ("Back Up", "7", "1")
    _run(c, fc, RETRY_S + 100)
    c.s["sel"] = 1
    check("recovers", c.snapshot()["count"], 7)
    check("not found is not retried for hours", len([x for x in askedc if "gone11" in x]), 1)
    pc["@down11"] = _http(500)
    _run(c, fc, 1900)
    o = c.snapshot()
    check("old count stays with a note", (o["count"], o["note"]), (7, "HTTP 500"))
    _run(c, fc, 4 * 3600)
    check("and turns old", c.snapshot()["dim"] >= 1, True)
    # stale data dims with age: fresh, then OLD (3 intervals), then dimmer (12 intervals)
    ages = []
    for secs in (0, 5300, 5400, 21500, 21700):
        dd, fdd, _, _, _ = _app(lines=["@dim111"], pages={"@dim111": ("D", "5K", "1")}, opts=dict(rotate_seconds=0))
        _run(dd, fdd, 60)
        fdd.go(secs)
        dd.feed.blocked_until = fdd.now() + 99999
        ages.append(dd.snapshot()["dim"])
    check("dimming by age", ages, [0, 0, 1, 1, 2])
    # blocked: consent wall, captcha, 429; one hour of rest
    d, fd2, askedd, pd, _ = _app(lines=["@aaa111", "@bbb222"], pages={"@aaa111": "", "@bbb222": ("B", "5", "1")},
                                 opts=dict(rotate_seconds=0))
    pd["@aaa111"] = ["https://consent.youtube.com/m?x", "<html></html>"]
    d.feed.step(fd2.now())
    sn = d.snapshot()
    check("blocked", (sn["note"], sn["count"], sn["wait"]), ("BLOCKED", None, 60))
    n0 = len(askedd); _run(d, fd2, 3500)
    check("rest for an hour", len(askedd), n0)
    fd2.go(200); pd["@aaa111"] = ("A", "9", "1"); _run(d, fd2, 100)
    check("tries again after the hour", d.snapshot()["count"] in (9, None), True)
    for code in (429, 403):
        d2, fd3, ask3, pd2, _ = _app(lines=["@aaa111", "@bbb222"], pages={"@aaa111": _http(code), "@bbb222": ("B", "5", "1")})
        d2.feed.step(fd3.now()); _run(d2, fd3, 600)
        check("HTTP %d is a block" % code, (d2.snapshot()["note"], len(ask3)), ("BLOCKED", 1))
    # hidden counts and the latest-video option
    hd, fh, _, ph, _ = _app(lines=["@quiet1"], pages={"@quiet1": PAGE_HIDDEN}, opts=dict(rotate_seconds=0))
    _run(hd, fh, 100)
    sn = hd.snapshot()
    check("hidden", (sn["note"], sn["count"], sn["dim"]), ("HIDDEN", None, 0))
    nf, fnf, askednf, _, _ = _app(lines=["@someone"], pages={"@someone": ("S", "1K", "1")},
                                  opts=dict(latest_video=False, rotate_seconds=0))
    _run(nf, fnf, 300)
    check("latest_video off: no feed request, no title",
          ([x for x in askednf if "/feeds/" in x], nf.snapshot()["latest"]), ([], None))
    # long and non-ASCII names, the Windows text path and the kit-typeface fallback
    g, fg, _, _, _ = _app(lines=["Name=@caf\u00e9tv"], pages={"@caf\u00e9tv": ("x", "1K", "1")}, opts=dict(rotate_seconds=0))
    check("accents drop to letters", g.snapshot()["name"], ("S", "NAME", 8))
    g.text, g.text_ready = FakeGdi(), True
    nm = g.item("\u4e2d\u6587\u983b\u9053\u540d\u7a31", 11, 8, 93)
    check("windows text", (nm[0], nm[1] <= 93, len(nm[2])), ("R", True, 12))
    g2, _, _, _, _ = _app(lines=["@ab\u00e9cd"])
    g2.text, g2.text_ready = None, True
    check("no font: kit letters", g2.item("\u4e2d\u6587 ABC", 11, 8, 93), ("S", "ABC", 8))
    check("only unsupported letters", g2.item("\u4e2d\u6587", 11, 8, 93), ("S", "?", 8))
    # every state draws inside the safe area
    shots = [x[1] for x in previews()]
    base = dict(shots[0])
    states = shots + [w, v, o, l, sn, dict(base, mode="empty"), dict(base, mode="big"), dict(base, hint=True),
                      dict(base, hint=True, latest=None, mode="big"), dict(base, dim=1), dict(base, dim=2, mode="big"),
                      dict(base, count=1234567890, d1=-123456, d0=98765432), dict(base, count=0, d1=0, d0=0, chart=[]),
                      dict(base, d1=None, d0=None, chart=[]), dict(base, d1=None, d0=5, chart=[], mode="big"),
                      dict(base, name=("S", clip("A VERY LONG CHANNEL NAME THAT NEVER ENDS", R - L - 22, 8), 8)),
                      dict(base, name=("R", 90, tuple("f" * 90 for _ in range(12)), 11)),
                      dict(base, latest=("R", 400, tuple("f" * 400 for _ in range(12)), 11), off=137),
                      dict(base, latest=("S", "A LONG LATEST VIDEO TITLE THAT SCROLLS ALONG THE BOTTOM", 7), off=61),
                      dict(base, latest=("S", "SHORT", 7), off=0), dict(base, videos=2100, videos_on=True, mode="big"),
                      dict(base, mode="list", sel=3, rows=[("N%d" % i, i * 1000, "", i % 3) for i in range(10)]),
                      dict(base, mode="list", sel=0, rows=[("A", None, "LOADING", 0), ("B", None, "BLOCKED", 0),
                                                           ("A VERY LONG CHANNEL NAME HERE", 999999999, "", 0)])]
    for note in ("LOADING", "BLOCKED", "NOT FOUND", "HIDDEN", "OFFLINE", "NO DATA", "HTTP 500", "BAD CHANNEL", "BAD CHANNEL ID",
                 "NOT YOUTUBE", "ConnectionResetError"):
        for dim in (0, 1):
            states.append(dict(base, count=None, note=note, wait=45, dim=dim, mode="card", latest=None))
    for i, sn2 in enumerate(states):
        try:
            if not inside(render(sn2)):
                ok = False; print("FAIL drawing outside x 21..139 in state", i, sn2.get("mode"), sn2.get("note"))
        except Exception as ex:
            ok = False; print("FAIL render state", i, type(ex).__name__, ex)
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
    print("ytsubs sim:", "ok" if ok else "FAILED")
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

def start_hook(swallow, repeat=(), watch=None, ins=None):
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
        start_hook(KEYS, REPEAT, globals().get("watch_key"), None if keyless else ins_table(KEYS, globals().get("INS_KEYS")))
        print("Running. F12 or Ctrl+Alt+Q quits." if keyless else "Running. F12, INS+Esc or Ctrl+Alt+Q quits.")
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
