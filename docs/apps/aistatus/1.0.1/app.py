"""ROG AZOTH II AI Service Status.

A street of traffic lights, one for each AI service: green when its own status page says all is well, amber for a
minor incident or maintenance, red for a major outage, and dark with a question mark when the page cannot be read.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next service   INS+LEFT previous   INS+ENTER details / board   INS+BACKSPACE check now   INS+ESC quit
  (F12 is not taken)
Data: the public status pages of the services (the Statuspage "/api/v2/summary.json" format; DeepSeek's page has no such
address, so its Atom feed of incidents is read). No key or account.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
import xml.etree.ElementTree, zlib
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
APP = "aistatus"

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
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": "F16"}
# name -> (status page, component to look at; "" = the page's overall state)
SERVICES = {
    "CLAUDE": ("https://status.claude.com", ""),
    "COPILOT": ("https://www.githubstatus.com", "copilot"),
    "CURSOR": ("https://status.cursor.com", ""),
    "DEEPSEEK": ("https://status.deepseek.com/feed.atom?lang=en", ""),
    "GROQ": ("https://groqstatus.com", ""),
    "OPENAI": ("https://status.openai.com", ""),
    "COHERE": ("https://status.cohere.com", ""),
    "ELEVENLABS": ("https://status.elevenlabs.io", ""),
}
DEFAULT = ("CLAUDE", "COHERE", "COPILOT", "DEEPSEEK", "GROQ", "OPENAI")
MAX_SERVICES = 18
PER_PAGE = 6
MANUAL_S = 30
FETCH_TIMEOUT = 8
SKY_TOP, SKY_LOW = (10, 14, 38), (58, 40, 74)
LAMPS = ((255, 66, 56), (255, 178, 24), (52, 224, 104))                # red, amber, green
RANK = {"major": 0, "minor": 1, "maint": 2, "unknown": 3, "ok": 4}
WORDS = {"ok": "OPERATIONAL", "minor": "MINOR ISSUE", "major": "MAJOR OUTAGE", "maint": "MAINTENANCE",
         "unknown": "NO ANSWER"}
TINT = {"ok": LAMPS[2], "minor": LAMPS[1], "major": LAMPS[0], "maint": LAMPS[1], "unknown": GRAY1}

# ---------------------------------------------------------------- what to watch
def plain(s, n=90):
    """Text from a status page or the settings, reduced to what the screen font can show."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-")
    s = s.replace("[", "(").replace("]", ")").replace('"', "'").replace(";", ",").upper()
    return " ".join("".join(c if c in GLYPHS else " " for c in s).split())[:n]

def page_url(base):
    """The address asked for a page: its summary, unless the address already names a summary or a feed."""
    return base if base.split("?")[0].endswith((".json", ".atom")) else base.rstrip("/") + "/api/v2/summary.json"

def watch_list(lines):
    """The services chosen in the settings -> [(label, summary url, component)]. A line is a built-in name or
    "NAME|https://status.host" for another page in the same format. Nothing usable = the default six."""
    out = []
    for no, line in enumerate(lines if isinstance(lines, list) else []):
        if not isinstance(line, str):
            continue
        name, sep, url = line.partition("|")
        label = plain(name, 12)
        if not sep:
            if label not in SERVICES:
                continue
            base, comp = SERVICES[label]
        else:
            base, comp = url.strip(), ""
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?", base):
                continue
            label = label or "SITE %d" % (no + 1)               # a name the screen font cannot write (Chinese ...)
        if label not in [o[0] for o in out]:
            out.append((label, page_url(base), comp))
    if not out:
        out = [(n, page_url(SERVICES[n][0]), SERVICES[n][1]) for n in DEFAULT]
    return out[:MAX_SERVICES]

def dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

def parse_summary(j, component=""):
    """A Statuspage summary -> {"state", "note"}. ValueError when the answer is something else."""
    if not isinstance(j, dict):
        raise ValueError("unexpected answer")
    incidents = dicts(j.get("incidents"))
    if component:
        comps = [c for c in dicts(j.get("components")) if component in str(c.get("name", "")).lower()]
        if not comps:
            raise ValueError("component not listed")
        table = {"operational": "ok", "degraded_performance": "minor", "partial_outage": "minor",
                 "major_outage": "major", "under_maintenance": "maint"}
        states = [table.get(c.get("status"), "unknown") for c in comps]
        state = min(states, key=lambda s: RANK[s])
        ids = {c.get("id") for c in comps}
        incidents = [i for i in incidents if component in str(i.get("name", "")).lower()
                     or ids & {c.get("id") for c in dicts(i.get("components"))}]
    else:
        status = j.get("status")
        if not isinstance(status, dict):
            raise ValueError("unexpected answer")
        table = {"none": "ok", "minor": "minor", "major": "major", "critical": "major", "maintenance": "maint"}
        state = table.get(status.get("indicator"), "unknown")
    note = next((plain(i.get("name")) for i in incidents if plain(i.get("name"))), "")
    return {"state": state, "note": note}

def parse_feed(data):
    """An Atom feed of incidents -> {"state", "note"}. Every entry states its status; only unfinished ones count, and an
    entry without a status means the format is not the one known here (never "all is well" then)."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("entities are not expected")
    try:
        root = xml.etree.ElementTree.fromstring(data)
    except xml.etree.ElementTree.ParseError:
        raise ValueError("not XML")
    atom = "{http://www.w3.org/2005/Atom}"
    if root.tag != atom + "feed":
        raise ValueError("unexpected answer")
    found = []
    for e in root.findall(atom + "entry"):
        m = re.search(r"Status:(?:</strong>)?\s*([A-Za-z]+)", e.findtext(atom + "summary") or "")
        if not m:
            raise ValueError("an incident without a status")
        status = m.group(1).lower()
        if status in ("resolved", "completed", "scheduled", "postmortem"):
            continue
        title = e.findtext(atom + "title") or ""
        english = re.search(r"[(\uff08]([ -~]+)[)\uff09]\s*$", title)        # "Chinese (English)": keep the English
        title = english.group(1) if english else title
        down = re.search(r"(?<!partially )(not |un)available|full outage", title, re.I)
        found.append(("maint" if status == "ongoing" else "major" if down else "minor", plain(title)))
    state, note = min(found, key=lambda f: RANK[f[0]]) if found else ("ok", "")
    return {"state": state, "note": note}

def fetch_one(url, component):
    if url.split("?")[0].endswith(".atom"):
        req = urllib.request.Request(url, headers={"User-Agent": "azoth-aistatus", "Accept": "application/atom+xml"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read(3_000_001)
        if len(data) > 3_000_000:
            raise ValueError("response too large")
        return parse_feed(data)
    return parse_summary(http_json(url, FETCH_TIMEOUT, 3_000_000), component)

class Board:
    """The last known state of every service. A page that fails to answer keeps its old state for a while."""
    def __init__(self, fetch=fetch_one, now=time.time):
        self.fetch, self.now, self.known = fetch, now, {}
    def refresh(self, watch, keep_s):
        answered = 0
        for label, url, comp in watch:
            try:
                got = self.fetch(url, comp)
                self.known[label] = dict(got, at=self.now(), url=url)
                answered += 1
            except Exception as e:
                old = self.known.get(label)
                if not old or old["url"] != url or old["state"] == "unknown" or self.now() - old["at"] > keep_s:
                    self.known[label] = {"state": "unknown", "note": plain(type(e).__name__), "at": self.now(), "url": url}
        if not answered:
            raise OSError("no status page answered")
        return dict(self.known)

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"services": [], "every": 5, "beep": False}

class App:
    def __init__(self, now=time.time, fetch=fetch_one, options=None, persist=True):
        self.now, self.persist = now, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.watch = watch_list(self.opts["services"])
        self.board = Board(fetch, now)
        self.poller = Poller(self._fetch, self._every())
        self.view, self.sel, self.touched, self.before = "board", 0, -1e9, {}
        self.read_at = 0.0

    def _every(self):
        return 60 * (self.opts["every"] if self.opts["every"] in (3, 5, 10) else 5)

    def _reload(self):
        """Settings changed on the store page: a different list of services is asked about at once."""
        if not self.persist:
            return
        self.opts = load_options(OPTION_DEFAULTS)
        watch = watch_list(self.opts["services"])
        self.poller.every = self._every()
        if watch != self.watch:
            self.watch = watch
            self.poller.poke()

    def _fetch(self):
        got = self.board.refresh(self.watch, self._every() * 2 + 60)
        worse = any(RANK[v["state"]] < 3 and self.before.get(k) == "ok" for k, v in got.items())
        if worse and self.opts["beep"]:
            beep((660, 120), (440, 180))
        self.before = {k: v["state"] for k, v in got.items()}
        return got

    def start(self):
        self._reload()
        self.poller.start()

    def stop(self):
        pass

    def states(self):
        known = dict(self.board.known)                                   # also the failures when nothing answers
        data = self.poller.get()[0] or {}
        out = []
        for label, url, _ in self.watch:
            v = known.get(label) or data.get(label)
            out.append(v if v and v.get("url") == url else None)
        return out

    def chosen(self, states, now):
        """The highlighted light: the one picked with the keys, else the troubled ones in turn, else none."""
        if now - self.touched < MANUAL_S:
            return self.sel % len(self.watch)
        bad = [i for i, v in enumerate(states) if v and v["state"] != "ok"]
        if bad:
            return bad[int(now / 4) % len(bad)]
        return int(now / 4) % len(self.watch) if self.view == "detail" else -1

    def on_key(self, key):
        now = self.now()
        if key == "F16":
            self.poller.poke()
            return
        shown = self.chosen(self.states(), now)
        if key == "F15":
            self.view = "detail" if self.view == "board" else "board"
            self.sel = max(0, shown)
        elif shown < 0:
            self.sel = 0 if key == "F13" else len(self.watch) - 1
        else:
            self.sel = (shown + (1 if key == "F13" else -1)) % len(self.watch)
        self.touched = now

    def snapshot(self):
        now = self.now()
        if now - self.read_at >= 5:
            self.read_at = now
            self._reload()
        states = self.states()
        sel = self.chosen(states, now)
        page = max(0, sel) // PER_PAGE
        lights = [{"name": w[0], "state": v["state"] if v else "wait", "note": v["note"] if v else ""}
                  for w, v in zip(self.watch, states)]
        have = [v["at"] for v in states if v and v["state"] != "unknown"]
        stamp = time.strftime("%H:%M", time.localtime(max(have))) if have else ""
        troubled = [x["state"] for x in lights if x["state"] in ("major", "minor", "maint")]
        unknown = sum(x["state"] == "unknown" for x in lights)
        waiting = any(x["state"] == "wait" for x in lights)
        moving = troubled or waiting
        return {"view": self.view, "lights": lights[page * PER_PAGE:(page + 1) * PER_PAGE], "sel": sel - page * PER_PAGE
                if sel >= 0 else -1, "page": page, "pages": (len(lights) + PER_PAGE - 1) // PER_PAGE,
                "issues": len(troubled), "worst": min(troubled, key=lambda s: RANK[s]) if troubled else "",
                "unknown": unknown, "wait": waiting, "stamp": stamp,
                "old": bool(have) and now - max(have) > self._every() * 2 + 60,
                "t": int(now) if moving else int(now) // 4 % 2, "sample": getattr(self, "sample", False)}

# ---------------------------------------------------------------- drawing
def sky(cv):
    viz_h = 76
    for y in range(viz_h):
        f = y / (viz_h - 1.0)
        cv.rect(X0, y, X1 - X0 + 1, 1, tuple(int(a + (b - a) * f * f) for a, b in zip(SKY_TOP, SKY_LOW)))
    cv.rect(X0, viz_h, X1 - X0 + 1, H - viz_h, (14, 12, 20))
    cv.rect(X0, viz_h, X1 - X0 + 1, 1, (92, 76, 112))

def signal(cv, cx, cy, r, state, t, across=True, selected=False):
    """A three-lamp signal head centred on (cx, cy), lamps side by side (or one above the other); r = lamp radius."""
    step = r * 2 + 2
    long, short = int(step * 3 + 3), int(r * 2 + 5)
    w, h = (long, short) if across else (short, long)
    x, y = int(cx - w / 2.0 + 0.5), int(cy - h / 2.0 + 0.5)
    if selected:
        cv.rrect(x - 2, y - 2, w + 4, h + 4, short / 2.0 + 2, LABEL)
    cv.rrect(x, y, w, h, short / 2.0, (24, 24, 32))
    lit = {"major": 0, "minor": 1, "maint": 1, "ok": 2}.get(state)
    mx, my = x + w / 2.0, y + h / 2.0
    spots = [(mx + (i - 1) * step, my) if across else (mx, my + (i - 1) * step) for i in range(3)]
    for i, (lx, ly) in enumerate(spots):
        if i != lit:
            dark = tuple(v // 6 + 14 for v in LAMPS[i])
            cv.dot(lx, ly, r, (LABEL2 if t % 3 == i else (52, 52, 62)) if state == "wait" else dark)
    if lit is not None:
        lx, ly = spots[lit]
        cv.dot(lx, ly, r + 3.0, LAMPS[lit], 0.2 if state == "ok" or t % 2 == 0 else 0.4)
        cv.dot(lx, ly, r, LAMPS[lit])
        cv.dot(lx - r * 0.3, ly - r * 0.34, r * 0.28, LABEL, 0.75)
    if state == "unknown":
        csmooth(cv, "?", int(my - r - 0.5), int(r * 2 + 2), LABEL, 0.2, int(mx))

def row_labels(cv, names, y, colours):
    """The names under one gantry: centred on their lights when there is room, pushed apart when one is long, and only
    cut (the longest first) when the three together are wider than the screen."""
    sizes = [fit_size(n, 38, (7, 6), 0.15) for n in names]
    shown = list(names)
    wide = [smooth_width(n, z, 0.15) for n, z in zip(shown, sizes)]
    keep = [len(n) for n in names]
    while sum(wide) + 3 * (len(wide) - 1) > X1 - X0 - 1:
        i = wide.index(max(wide))
        keep[i] -= 1
        shown[i] = names[i][:keep[i]].rstrip() + ".."
        wide[i] = smooth_width(shown[i], sizes[i], 0.15)
    xs = [CX + (i - 1) * 38 - w / 2.0 for i, w in enumerate(wide)]
    for i in range(len(xs)):
        xs[i] = max(xs[i], xs[i - 1] + wide[i - 1] + 3 if i else X0 + 1)
    for i in reversed(range(len(xs))):
        xs[i] = min(xs[i], (xs[i + 1] - 3 if i + 1 < len(xs) else X1) - wide[i])
    for n, x, z, colour in zip(shown, xs, sizes, colours):
        draw_smooth(cv, n, x, y, z, colour, 0.15)

def headline(s):
    if s["wait"]:
        return "CHECKING", LABEL
    if s["old"]:
        return "OLD DATA", SYS_ORANGE
    if s["issues"]:
        return "%d ISSUE%s" % (s["issues"], "" if s["issues"] == 1 else "S"), TINT[s["worst"]]
    if s["unknown"]:
        return "%d NO ANSWER" % s["unknown"], GRAY1
    return "ALL CLEAR", LAMPS[2]

def render_detail(cv, s):
    i = max(0, s["sel"])
    x = s["lights"][i]
    cv.rect(33, 52, 3, 24, (74, 70, 92))
    signal(cv, 34.5, 34, 7, x["state"], s["t"], across=False)
    left = 50
    size = fit_size(x["name"], R - left, (11, 9, 7), 0.18)
    draw_smooth(cv, x["name"], left, 6, size, LABEL, 0.18)
    word = WORDS.get(x["state"], "CHECKING")
    cv.rrect(left, 21, smooth_width(word, 6, 0.19) + 8, 11, 5, TINT.get(x["state"], GRAY2))
    draw_smooth(cv, word, left + 4, 24, 6, (12, 10, 20), 0.19)
    note = x["note"] or {"ok": "NO INCIDENT IS REPORTED", "wait": "ASKING THE STATUS PAGE"}.get(
        x["state"], "SEE THE STATUS PAGE FOR MORE")
    if x["state"] == "unknown":                                  # the note is then an error's class name: not for reading
        note = "THE PAGE COULD NOT BE READ"
    lines = wrap_text(note, 14)
    if len(lines) > 4:
        lines = lines[:3] + [lines[3][:12] + ".."]
    for n, line in enumerate(lines):
        draw_text(cv, line, left, 37 + n * 9, 1, (222, 214, 240))
    if s["stamp"]:
        draw_smooth(cv, "SAMPLE DATA" if s.get("sample") else "AS OF " + s["stamp"], left, 79, 6, GRAY1, 0.17)

def render(s):
    cv = Canvas()
    sky(cv)
    if s["view"] == "detail":
        render_detail(cv, s)
        return cv
    text, colour = headline(s)
    draw_smooth(cv, text, L, 2, 8, colour, 0.19)
    if s["pages"] > 1:
        rsmooth(cv, "%d/%d" % (s["page"] + 1, s["pages"]), R, 2, 7, LABEL2, 0.16)
    else:
        rsmooth(cv, "SAMPLE" if s.get("sample") else s["stamp"] or "AI", R, 2, 7, LABEL2, 0.16)
    steel = (92, 86, 116)
    cv.rect(X0 + 1, 13, 2, 63, steel)                            # two gantries over the road, three signals on each
    cv.rect(X1 - 2, 13, 2, 63, steel)
    for row in range((len(s["lights"]) + 2) // 3):
        cv.rect(X0 + 1, 13 + row * 31, X1 - X0 - 1, 2, steel)
    for i, x in enumerate(s["lights"]):
        row, col = divmod(i, 3)
        cx, top = CX + (col - 1) * 38, 13 + row * 31
        cv.rect(cx - 9, top + 2, 1, 4, steel)
        cv.rect(cx + 9, top + 2, 1, 4, steel)
        signal(cv, cx, top + 12, 4.2, x["state"], s["t"], selected=i == s["sel"])
    for first in range(0, len(s["lights"]), 3):
        three = s["lights"][first:first + 3]
        row_labels(cv, [x["name"] for x in three], 13 + first // 3 * 31 + 22,
                   [LABEL if first + i == s["sel"] else (196, 190, 218) for i in range(len(three))])
    if s["sel"] >= 0:
        x = s["lights"][s["sel"]]
        word = WORDS.get(x["state"], "CHECKING")
        csmooth(cv, word, 79, 6, TINT.get(x["state"], LABEL2), 0.19)
    else:
        csmooth(cv, "PUBLIC STATUS PAGES", 79, 6, GRAY1, 0.17)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def summary(indicator, incident="", parts=()):
    return {"page": {"name": "sample"}, "status": {"indicator": indicator, "description": "sample"},
            "components": [{"id": "c%d" % i, "name": n, "status": st} for i, (n, st) in enumerate(parts)],
            "incidents": [{"name": incident, "status": "investigating", "components": []}] if incident else []}

def sample_feed(*entries):
    """The shape of DeepSeek's feed (checked 2026-12-25) with invented incidents: (title, status) pairs."""
    body = "".join("<entry><title>%s</title><updated>2026-12-01T10:00:00+08:00</updated><id>urn:sample:%d</id><summary "
                   "type=\"html\">&lt;p&gt;&lt;strong&gt;Status:&lt;/strong&gt; %s&lt;/p&gt;&lt;p&gt;sample&lt;/p&gt;"
                   "</summary></entry>" % (title, i, status) for i, (title, status) in enumerate(entries))
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Sample</title>'
            "%s</feed>" % body).encode("utf-8")

def sample_app(states, t=1_800_000_000.0, **options):
    """An app whose status pages answer from `states`: {label: (indicator, incident)}; a missing label fails."""
    clock = [t]

    def fetch(url, comp):
        for label, (base, part) in SERVICES.items():
            if url.startswith(base) and comp == part:
                if label not in states:
                    raise OSError("unreachable")
                ind, inc = states[label]
                if comp:
                    st = {"none": "operational", "minor": "degraded_performance", "major": "major_outage"}[ind]
                    return parse_summary(summary("none", inc and inc + " COPILOT", [("Copilot", st)]), comp)
                return parse_summary(summary(ind, inc))
        raise OSError("unknown page")
    a = App(now=lambda: clock[0], fetch=fetch, options=options, persist=False)
    a.sample = True                                            # the screen says so: the incidents here are invented

    def refresh():
        try:
            a.poller.data = a._fetch()
        except OSError:
            pass
    return a, clock, refresh

ALL_GOOD = {n: ("none", "") for n in DEFAULT}
ONE_DOWN = dict(ALL_GOOD, COHERE=("minor", "Delayed responses for some requests"))
TWO_DOWN = dict(ONE_DOWN, GROQ=("major", "Elevated error rates on the API"))

def previews():
    a, clock, refresh = sample_app(ALL_GOOD)
    refresh()
    good = a.snapshot()
    b, clock, refresh = sample_app(TWO_DOWN)
    refresh()
    bad = b.snapshot()
    b.on_key("F15")
    detail = b.snapshot()
    return [("1_clear.png", good), ("2_issues.png", bad), ("3_detail.png", detail)]

def demo():
    a, clock, refresh = sample_app(ALL_GOOD)
    frames = [a.snapshot()]
    clock[0] += 1
    frames.append(a.snapshot())
    refresh()
    states = {5: ONE_DOWN, 10: TWO_DOWN, 22: ONE_DOWN}
    for i in range(2, 26):
        clock[0] += 1
        if i in states:
            a.board.fetch = sample_app(states[i])[0].board.fetch
            refresh()
        if i in (16, 22):
            a.on_key("F15")
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("aistatus sim FAIL %s: got %r want %r" % (name, got, want))
    check("overall states", [parse_summary(summary(i))["state"] for i in ("none", "minor", "major", "critical", "x")],
          ["ok", "minor", "major", "major", "unknown"])
    check("incident name", parse_summary(summary("minor", "Slow [API] \u2013 it\u2019s us"))["note"], "SLOW (API) - IT'S US")
    j = summary("major", "Actions are delayed", [("Actions", "major_outage"), ("Copilot", "operational")])
    check("component only", parse_summary(j, "copilot"), {"state": "ok", "note": ""})
    j = summary("minor", "Copilot is slow", [("Copilot", "partial_outage"), ("Copilot AI Model Providers", "operational")])
    check("worst component", parse_summary(j, "copilot"), {"state": "minor", "note": "COPILOT IS SLOW"})
    # some live pages (checked 2026-12-25) send only these keys: no "incidents" at all
    check("a short summary", parse_summary({"page": {"name": "sample"}, "status": {"description": "All Systems Operational",
          "indicator": "none"}, "components": [{"id": "1", "name": "API", "status": "operational"}]}), {"state": "ok", "note": ""})
    for bad in ([], {"page": 1}, "x"):
        try:
            parse_summary(bad)
            check("rejects %r" % (bad,), "accepted", "ValueError")
        except ValueError:
            pass
    half = "\u670d\u52a1\uff08Sample API Partially Unavailable\uff09"
    check("feed: finished incidents", parse_feed(sample_feed((half, "Resolved"), ("Old work", "Completed"),
          ("Next week", "Scheduled"))), {"state": "ok", "note": ""})
    check("feed: an open incident", parse_feed(sample_feed((half, "Investigating"), ("Older", "Resolved"))),
          {"state": "minor", "note": "SAMPLE API PARTIALLY UNAVAILABLE"})
    check("feed: the worst counts", [parse_feed(sample_feed((half, "Monitoring"), (t, "Identified")))["state"]
          for t in ("Web Service is not available", "API Unavailable", "API Degraded Performance")],
          ["major", "major", "minor"])
    check("feed: maintenance and empty", [parse_feed(sample_feed(("Work", "Ongoing")))["state"],
          parse_feed(sample_feed())["state"]], ["maint", "ok"])
    for bad in (b"<html></html>", b"oops", b'<!DOCTYPE x [<!ENTITY a "b">]><feed/>',
                sample_feed(("x", "Resolved")).replace(b"Status:", b"State:")):
        try:
            parse_feed(bad)
            check("feed rejects %r" % bad[:30], "accepted", "ValueError")
        except ValueError:
            pass
    check("default list", [w[0] for w in watch_list([])], list(DEFAULT))
    check("DeepSeek is read from its feed", [w[1] for w in watch_list(["deepseek"])],
          ["https://status.deepseek.com/feed.atom?lang=en"])
    got = watch_list(["claude", "Nope", "My API|https://status.example.com/", "Plain|http://x.example.com", "claude"])
    check("own list", [(w[0], w[1]) for w in got],
          [("CLAUDE", "https://status.claude.com/api/v2/summary.json"),
           ("MY API", "https://status.example.com/api/v2/summary.json")])
    check("a Chinese name is kept", [w[0] for w in watch_list(["我的服務|https://status.example.com"])], ["SITE 1"])

    a, clock, refresh = sample_app(ALL_GOOD)
    check("waiting", (a.snapshot()["wait"], a.snapshot()["lights"][0]["state"]), (True, "wait"))
    refresh()
    s = a.snapshot()
    check("all clear", (headline(s)[0], s["sel"]), ("ALL CLEAR", -1))
    a.board.fetch = sample_app(TWO_DOWN)[0].board.fetch
    refresh()
    s = a.snapshot()
    check("two issues", (headline(s)[0], s["worst"], s["lights"][s["sel"]]["state"] != "ok"), ("2 ISSUES", "major", True))
    a.on_key("F13")
    first = a.snapshot()["sel"]
    a.on_key("F14")
    a.on_key("F14")
    check("keys move", a.snapshot()["sel"], (first - 2) % 6)
    a.on_key("F15")
    check("detail", a.snapshot()["view"], "detail")
    a.board.fetch = sample_app({})[0].board.fetch
    refresh()
    check("short outage of a page keeps the light", a.snapshot()["lights"][0]["state"], "ok")
    clock[0] += 3600
    refresh()
    check("then dark", a.snapshot()["lights"][0]["state"], "unknown")
    dead, _, again = sample_app({})
    again()
    s = dead.snapshot()
    check("never answered", (headline(s)[0], s["stamp"]), ("6 NO ANSWER", ""))
    many, _, again = sample_app(dict(ALL_GOOD, ELEVENLABS=("none", "")), services=list(DEFAULT) + ["ELEVENLABS"])
    again()
    check("second page", many.snapshot()["pages"], 2)
    many.on_key("F14")
    check("wraps to it", (many.snapshot()["page"], many.snapshot()["sel"]), (1, 0))
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    wide = dict(previews()[0][1], lights=[{"name": n, "state": "ok", "note": ""}
                                          for n in ("ELEVENLABS", "DEEPSEEK", "WWWWWWWWWWWW")])
    snaps = [a.snapshot(), dead.snapshot(), many.snapshot(), wide] + [p[1] for p in previews()] + demo()
    dead.view = "detail"
    for snap in snaps + [dead.snapshot()]:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("aistatus sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]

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
