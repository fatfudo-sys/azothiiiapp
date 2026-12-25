"""ROG AZOTH II Taiwan business news (Traditional Chinese) with a TAIEX strip.

Taiwan economy and business headlines, one at a time, up to four lines, with the news source in colour, the place in
the list and how long ago it was published below. A strip on top shows the TAIEX (weighted index) and its change since
the previous close: red = up, green = down (the Taiwan convention). The next headline comes every 8 seconds.
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI), as in the news app.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  INS next headline   INS+RIGHT / INS+LEFT next / previous   INS+ENTER or INS+SPACE pause / resume
  spare keys: F9 next   F10 previous   F11 pause / resume   F12 quit
Headlines: Google News Taiwan, business section and a search for 台股 (news.google.com RSS, no key), and the CNA
(Central News Agency) finance RSS when switched on; every 10, 15 or 30 minutes. Repeated stories are shown once.
TAIEX: the TWSE public quote feed (mis.twse.com.tw), Yahoo Finance when TWSE does not answer; every 60 s while the
market is open, every 10 minutes when it is shut. Headlines and data only, not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, calendar, datetime, email.utils, json, math, os, queue, ssl, struct, subprocess, sys, tempfile, threading
import time, unicodedata, urllib.request, xml.etree.ElementTree, zlib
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
APP = "twbiznews"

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
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next, INS+RIGHT / LEFT = next / previous, INS+ENTER / SPACE = pause
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11",
            "INS+BACKSPACE": None}
GN = "https://news.google.com/rss/%s&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
# option key -> (url, source name when the feed has none, Google style "headline - source" titles)
FEEDS = {"google": (GN % "headlines/section/topic/BUSINESS?", "", True),
         "stocks": (GN % "search?q=%E5%8F%B0%E8%82%A1+when:1d", "", True),               # 台股, last day
         "cna": ("https://feeds.feedburner.com/rsscna/finance", "中央社", False)}
OPTS = {"google": True, "stocks": True, "cna": False, "every": 15}
EVERY_CHOICES = (10, 15, 30)
QUOTE_TWSE = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_t00.tw&json=1&delay=0"
QUOTE_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=1d&range=1d"
QUOTE_OPEN_S, QUOTE_SHUT_S = 60, 600
ROTATE_S, MAX_ITEMS, OPTS_S = 8, 20, 5
ACCENT = SYS_TEAL
UP, DOWN = SYS_RED, SYS_GREEN                  # Taiwan: red up, green down
TITLE_PX, SOURCE_PX = 13, 12                   # font heights in pixels, as in the news app
PITCH, TEXT_W, MAX_LINES = 14, R - L + 1, 4
BOX_TOP, BOX_BOT, SOURCE_Y = 12, 70, 71
ELLIPSIS = chr(0x2026)

# ---------------------------------------------------------------- fetching and parsing
def get_url(url, timeout=15, limit=3_000_000, accept="application/rss+xml, application/xml, text/xml"):
    # TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under VERIFY_X509_STRICT.
    # Keep full chain + hostname verification, just drop that one strictness flag (as the stock app does).
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data

def pub_time(s):
    """RSS pubDate (RFC 822) or Atom date (ISO 8601) -> seconds since 1970, or None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    try:
        t = s.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(t).timestamp() if "T" in t else None
    except (ValueError, OverflowError):
        return None

def _local(tag):
    return tag.rsplit("}", 1)[-1]

def parse(feed, src_name="", google=True, limit=40):
    """RSS (or Atom) -> [(headline, source, published or None)]. Google News writes "headline - source" in the
    title; <source> wins when present. Feeds without a source get `src_name`."""
    root = xml.etree.ElementTree.fromstring(feed)
    items = []
    for it in root.iter():
        if _local(it.tag) not in ("item", "entry"):
            continue
        f = {}
        for ch in it:
            f.setdefault(_local(ch.tag), " ".join("".join(ch.itertext()).split()))
        t, src = f.get("title", ""), f.get("source", "") if google else ""
        if google and " - " in t:
            t, s2 = t.rsplit(" - ", 1)
            src = src or s2.strip()
        t = t.strip()
        if t:
            items.append((t, src or src_name, pub_time(f.get("pubDate") or f.get("published") or f.get("updated"))))
        if len(items) >= limit:
            break
    if not items:
        raise ValueError("no headlines")
    return items

def norm(t):
    """A headline reduced to letters and digits, for spotting the same story in two feeds."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", t).casefold() if ch.isalnum())

def merge(lists, limit=MAX_ITEMS):
    """Several feeds -> one list, newest first (undated last, in feed order), each story once."""
    seen, out = set(), []
    for items in lists:
        for t, s, ts in items:
            k = norm(t)
            if k and k not in seen:
                seen.add(k); out.append((t, s, ts))
    out.sort(key=lambda x: -(x[2] or 0.0))                     # stable: undated keep their order
    return out[:limit]

def ago(now, ts):
    """How long ago, for the screen: NOW, 12M, 5H, 3D; '' when unknown."""
    if ts is None:
        return ""
    m = int(max(0, now - ts) // 60)
    return "NOW" if m < 1 else "%dM" % m if m < 60 else "%dH" % (m // 60) if m < 48 * 60 else "%dD" % (m // 1440)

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

def parse_twse(j, last_trade):
    """TWSE getStockInfo JSON -> dict(price, prev, time, src). `last_trade` keeps the last traded price, because z is
    '-' in a tick without a trade."""
    m = j["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        last_trade["z"] = z
    price = last_trade.get("z") or _num(m.get("o")) or _num(m.get("y"))
    if not price:
        raise ValueError("no price")
    return dict(price=price, prev=_num(m.get("y")) or price, time=str(m.get("t", ""))[:5], src="TWSE")

def parse_yahoo(j):
    """Yahoo chart JSON (range=1d) -> the same dict, from its header."""
    m = j["chart"]["result"][0].get("meta") or {}
    price = _num(m.get("regularMarketPrice"))
    if not price:
        raise ValueError("no price")
    t = m.get("regularMarketTime")
    return dict(price=price, prev=_num(m.get("previousClose") or m.get("chartPreviousClose")) or price,
                time=time.strftime("%H:%M", time.gmtime(t + 8 * 3600)) if isinstance(t, int) else "", src="YAHOO")

def fetch_quote(get, last_trade):
    """TWSE first; Yahoo when TWSE fails. Raises only when both fail."""
    try:
        return parse_twse(json.loads(get(QUOTE_TWSE, 10, 1_000_000, "application/json").decode("utf-8")), last_trade)
    except Exception:
        return parse_yahoo(json.loads(get(QUOTE_YAHOO, 15, 1_000_000, "application/json").decode("utf-8")))

def quote_view(q, old):
    """Quote -> what the strip draws: index value, change in points and percent, direction (+1 / -1 / 0)."""
    if not q:
        return None
    d = q["price"] - q["prev"]
    sign = 1 if d > 0.005 else -1 if d < -0.005 else 0
    arrow = {1: "▲", -1: "▼", 0: ""}[sign]
    return dict(price="{:,.0f}".format(q["price"]), chg=arrow + "{:,.0f}".format(abs(d)),
                pct="%.2f%%" % (abs(d) / q["prev"] * 100 if q["prev"] else 0.0), dir=sign, old=old)

class Ticker:
    """Background thread for the TAIEX: every 60 s while the market is open, every 10 minutes when shut, slower
    after errors. step() does one round and says how long to wait, so the checks can drive it."""
    def __init__(self, fetch, clock=time.time):
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.data, self.at, self.err, self.next_at, self.fails = None, 0.0, "", 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def step(self):
        now = self.clock()
        if now < self.next_at:
            return min(5.0, self.next_at - now)
        try:
            d = self.fetch()
            with self.lock:
                self.data, self.at, self.err, self.fails = d, now, "", 0
            self.next_at = now + (QUOTE_OPEN_S if market_open(now) else QUOTE_SHUT_S)
        except Exception as e:
            with self.lock:
                self.err, self.fails = type(e).__name__, self.fails + 1
            self.next_at = now + min(QUOTE_SHUT_S, 30 * self.fails)
        return 1.0
    def _run(self):
        while True:
            try:
                pause = self.step()
            except Exception:
                pause = 30
            time.sleep(pause)
    def get(self):
        with self.lock:
            return self.data, self.at, self.err

# ---------------------------------------------------------------- Chinese text (as in the news app)
def wrap(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels, character by character (Chinese has no spaces),
    but not inside a Latin word.
    More than `maxlines`: the last line ends with an ellipsis."""
    lines, cur = [], ""
    latin = lambda c: ord(c) < 0x2E80 and not c.isspace()
    for ch in text:
        if cur and measure(cur + ch) > width:
            cut = cur.rfind(" ")
            if cut > 0 and latin(ch) and latin(cur[-1]):       # a Latin word stays whole when it can
                lines.append(cur[:cut].rstrip())
                cur = cur[cut + 1:] + ch
            else:
                lines.append(cur.rstrip())
                cur = "" if ch == " " else ch
            if len(lines) == maxlines:
                break
        else:
            cur += ch
    else:
        if cur.strip():
            lines.append(cur.rstrip())
        return lines
    last = lines[-1]
    while last and measure(last + ELLIPSIS) > width:
        last = last[:-1]
    lines[-1] = last + ELLIPSIS
    return lines

def clip(measure, text, width):
    while text and measure(text) > width:
        text = text[:-1]
    return text

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the ASCII fallback."""
    WB, HB = 256, 24                                           # the drawing surface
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
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: ASCII fallback
        return None

# characters the kit typeface lacks, for the fallback without GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

# ---------------------------------------------------------------- the app
def clean_opts(o):
    o = dict(o)
    if o.get("every") not in EVERY_CHOICES:
        o["every"] = OPTS["every"]
    return o

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, clock_text=None, get=get_url, options=None,
                 persist=True):
        self.now, self.mono, self.persist, self.get = now, mono, persist, get
        self.fixed_opts = options                               # the checks pass options; otherwise the store's
        self.opts = clean_opts(options if options is not None else load_options(OPTS) if persist else OPTS)
        self.opts_at = mono()
        self.text, self.text_ready = text, text is not None
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.poller = Poller(self.fetch_news, self.opts["every"] * 60, 60)
        self.last_trade = {}
        self.ticker = Ticker(lambda: fetch_quote(self.get, self.last_trade), now)
        self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
        self.shown, self.ver, self.n = "", -1, 0
        self.cache = {}
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
        self.ticker.start()
    def stop(self): pass
    def fetch_news(self):
        """Every switched-on feed; a feed that fails is left out, as long as one answers."""
        lists, err = [], None
        for key in ("google", "stocks", "cna"):
            if self.opts.get(key):
                url, name, google = FEEDS[key]
                try:
                    lists.append(parse(self.get(url), name, google))
                except Exception as e:
                    err = e
        if not lists:
            raise err or ValueError("no source")
        return merge(lists)
    def reload_opts(self):
        """Pick up changes made on the store page (every few seconds); new sources are fetched at once."""
        m = self.mono()
        if self.fixed_opts is not None or not self.persist or m - self.opts_at < OPTS_S:
            return False
        self.opts_at = m
        o = clean_opts(load_options(OPTS))
        if o == self.opts:
            return False
        self.opts = o
        self.poller.every = o["every"] * 60
        self.poller.poke()
        return True
    def on_key(self, key):
        n = self.n or 1                                        # how many headlines the last snapshot had
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":
            self.paused = not self.paused
        m = self.mono()
        self.next_at = m + ROTATE_S                            # the headline just chosen stays for a full turn
        self.hint_until = m + 5
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def layout(self, title, src, src_w):
        """(headline lines, source) as rasters, or (None, None) when there is no way to draw Chinese."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None, None
        key = ("layout", title, src, src_w)
        if key not in self.cache:
            try:
                lines = wrap(lambda s: self.text.width(s, TITLE_PX), title, TEXT_W, MAX_LINES)
                src_line = clip(lambda s: self.text.width(s, SOURCE_PX), src, src_w)
                self.cache[key] = (tuple(self._raster(ln, TITLE_PX) for ln in lines),
                                   self._raster(src_line, SOURCE_PX) if src_line else None)
            except Exception:
                self.text = None                               # GDI failed: fall back for good
                return None, None
        return self.cache[key]
    def view(self, data, at, err, ver=0, quote=(None, 0.0, "")):
        """The snapshot for the given news and quote state (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        hint = m < self.hint_until
        q, qat, _ = quote
        strip = quote_view(q, now - qat > 3 * (QUOTE_OPEN_S if market_open(now) else QUOTE_SHUT_S))
        if not data:
            return dict(wait=True, err=err, hint=hint, quote=strip)
        n = self.n = len(data)
        if ver != self.ver:                                    # a new list: stay on the headline shown if still there
            self.ver = ver
            titles = [t for t, _, _ in data]
            self.idx = titles.index(self.shown) if self.shown in titles else 0
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        title, src, ts = data[self.idx]
        self.shown = title
        old = now - at > 3 * self.opts["every"] * 60
        info = "%d/%d %s" % (self.idx + 1, n, "OLD" if old else ago(now, ts))
        lines, src_r = self.layout(title, src, TEXT_W - smooth_width(info.strip(), 7) - 5)
        return dict(wait=False, err=bool(err), hint=hint, info=info.strip(), paused=self.paused, old=old, quote=strip,
                    lines=lines, src=src_r, ascii=ascii_only(title) if lines is None else "",
                    ascii_src=ascii_only(src) if lines is None else "")
    def snapshot(self):
        self.reload_opts()
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver, self.ticker.get())

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT = "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def draw_strip(cv, q):
    """The TAIEX line on top: name, value, change (points and percent when they fit)."""
    draw_smooth(cv, "TAIEX", L, 3, 7, ACCENT, 0.17)
    x = L + smooth_width("TAIEX", 7, 0.17) + 5
    if q is None:
        draw_smooth(cv, "--", x, 2, 8, GRAY2)
        return
    col = UP if q["dir"] > 0 else DOWN if q["dir"] < 0 else LABEL2
    draw_smooth(cv, q["price"], x, 2, 8, LABEL2 if q["old"] else LABEL)
    room = R - (x + smooth_width(q["price"], 8) + 5)
    for s in (q["chg"] + " " + q["pct"], q["chg"], q["pct"]):
        if smooth_width(s, 8, 0.14) <= room:
            rsmooth(cv, s, R, 2, 8, col, 0.14)
            break

def render(s):
    cv = Canvas()
    draw_strip(cv, s["quote"])
    if s["wait"]:
        csmooth(cv, "BUSINESS", 20, 12, ACCENT, 0.17)
        csmooth(cv, "NEWS", 38, 12, LABEL)
        note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
        csmooth(cv, note, 58, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "NEWS.GOOGLE.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    if s["lines"] is not None:
        lines = s["lines"]
        y = BOX_TOP + max(0, (BOX_BOT - BOX_TOP - len(lines) * PITCH) // 2)
        for r in lines:
            blit(cv, r, L, y, LABEL)
            y += PITCH
    else:                                                      # no Chinese font: what the kit typeface can show
        text = s["ascii"] or "CHINESE TEXT NEEDS WINDOWS"
        for i, ln in enumerate(wrap(lambda t: smooth_width(t, 8), text, TEXT_W, 5)):
            draw_smooth(cv, ln.replace(ELLIPSIS, "..."), L, 16 + i * 11, 8, LABEL)
    if s["hint"]:
        footer(cv, HINT)
        return cv
    if s["paused"]:
        rsmooth(cv, "PAUSED", R, 77, 7, SYS_ORANGE)
    else:
        rsmooth(cv, s["info"], R, 77, 7, SYS_ORANGE if s["old"] or s["err"] else LABEL2)
    if s["src"] is not None:
        blit(cv, s["src"], L, SOURCE_Y, SYS_YELLOW)
    elif s["ascii_src"]:
        draw_smooth(cv, s["ascii_src"][:12], L, 77, 7, SYS_YELLOW)
    return cv

# ---------------------------------------------------------------- sample data (no network) and checks
# the shape of a real Google News answer (trimmed), plus items that test the parser; all headlines are samples
SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><generator>NFE/5.0</generator><title>財經 - Google 新聞</title>
<language>zh-TW</language><lastBuildDate>Wed, 02 Dec 2026 06:05:00 GMT</lastBuildDate>
<item><title>範例標題：外銷訂單連續三個月成長 電子零組件需求回溫 - 範例新聞</title>
<link>https://news.google.com/rss/articles/b1?oc=5</link><guid isPermaLink="false">b1</guid>
<pubDate>Wed, 02 Dec 2026 05:47:00 GMT</pubDate><description>&lt;ol&gt;&lt;li&gt;...&lt;/li&gt;&lt;/ol&gt;</description>
<source url="https://example.com">範例新聞</source></item>
<item><title>範例標題：AI 伺服器出貨暢旺 供應鏈營收創新高 法人看好明年成長動能延續 多檔個股目標價獲調升 - 範例新聞</title>
<pubDate>Wed, 02 Dec 2026 03:50:00 GMT</pubDate><source url="https://example.com">範例新聞</source></item>
<item><title>範例標題：央行利率決議維持不變 - 範例新聞</title><pubDate>Tue, 01 Dec 2026 23:05:00 GMT</pubDate></item>
<item><title>   </title></item>
<item><title>A - B - C</title><pubDate>not a date</pubDate></item>
<item><title>沒有來源也沒有時間的標題</title></item>
</channel></rss>"""
# the same story from the 台股 search, and a CNA-style feed (no source in the title, a " - " that is not one)
SAMPLE_STOCKS = """<rss version="2.0"><channel><title>台股 - Google 新聞</title>
<item><title>範例標題：外銷訂單連續三個月成長　電子零組件需求回溫 - 範例新聞</title>
<pubDate>Wed, 02 Dec 2026 05:47:00 GMT</pubDate></item>
<item><title>範例標題：台股午盤小漲 - 另一家範例</title><pubDate>Wed, 02 Dec 2026 04:30:00 +0000</pubDate></item>
</channel></rss>"""
SAMPLE_CNA = """<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>中央社 財經</title>
<item><title><![CDATA[範例：新台幣 - 美元匯率收盤]]></title><pubDate>Wed, 02 Dec 2026 13:40:00 +0800</pubDate></item>
</channel></rss>"""
SAMPLE_ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><title>x</title>
<entry><title>範例 Atom 標題</title><updated>2026-12-02T05:00:00Z</updated></entry></feed>"""
SAMPLE_TWSE = """{"msgArray":[{"tv":"-","z":"23455.12","t":"11:02:05","n":"發行量加權股價指數","y":"23310.50",
"o":"23320.00","h":"23480.40","l":"23300.10","ex":"tse","c":"t00","d":"20261202"}],"rtcode":"0000"}"""
SAMPLE_YAHOO = """{"chart":{"result":[{"meta":{"currency":"TWD","symbol":"^TWII","regularMarketPrice":23101.5,
"chartPreviousClose":23310.5,"regularMarketTime":1796189595,"gmtoffset":28800},"timestamp":[1796175000],
"indicators":{"quote":[{"close":[23101.5]}]}}],"error":null}}"""
SAMPLE_NOW = 1796191500.0                                     # 2026-12-02 06:05 GMT = 14:05 Taipei, when the sample was built

# glyphs of the sample headlines (WenQuanYi Zen Hei, 13 and 12 px, anti-aliased), so that the previews can show
# Chinese without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
)

class FakeClock:
    def __init__(self, wall=SAMPLE_NOW):
        self.t, self.w0 = 1000.0, wall - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t

def glyph_text():
    raw = "".join(CJK_GLYPHS)
    return GlyphText(json.loads(zlib.decompress(base64.b64decode(raw)).decode("utf-8")) if raw else {})

def _app(text="glyphs", get=None, options=None):
    c = FakeClock()
    if text == "glyphs":
        text = glyph_text()
    a = App(now=c.wall, mono=c.mono, text=text, clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            get=get or (lambda *a, **k: (_ for _ in ()).throw(OSError("no network in checks"))),
            options=dict(OPTS) if options is None else options, persist=False)
    a.hint_until = 0
    return a, c

class BoxText:
    """For the checks: every character a full box, 13 px wide (Chinese) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def previews():
    data = merge([parse(SAMPLE), parse(SAMPLE_STOCKS)])
    up = parse_twse(json.loads(SAMPLE_TWSE), {})
    down = parse_yahoo(json.loads(SAMPLE_YAHOO))
    a, c = _app()
    one = a.view(data, c.wall() - 60, "", 1, (up, c.wall() - 20, ""))
    c.t += 2 * ROTATE_S
    a.view(data, c.wall() - 60, "", 1)
    a.on_key("F11"); a.hint_until = 0
    two = a.view(data, c.wall() - 60, "", 1, (down, c.wall() - 20, ""))          # the long one, paused
    a.on_key("F11"); a.on_key("F9")
    three = a.view(data, c.wall() - 60, "", 1, (up, c.wall() - 20, ""))          # just browsed: the key hint shows
    return [("1_headline.png", one), ("2_long_paused.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t0 = SAMPLE_NOW
    g = parse(SAMPLE)
    check("headlines, sources split off the title", [(t, s) for t, s, _ in g],
          [("範例標題：外銷訂單連續三個月成長 電子零組件需求回溫", "範例新聞"),
           ("範例標題：AI 伺服器出貨暢旺 供應鏈營收創新高 法人看好明年成長動能延續 多檔個股目標價獲調升", "範例新聞"),
           ("範例標題：央行利率決議維持不變", "範例新聞"), ("A - B", "C"), ("沒有來源也沒有時間的標題", "")])
    check("dates", [x[2] for x in g], [t0 - 18 * 60, t0 - 135 * 60, t0 - 7 * 3600, None, None])
    check("limit", len(parse(SAMPLE.encode("utf-8"), limit=2)), 2)
    cna = parse(SAMPLE_CNA, "中央社", False)
    check("CNA: no split, own source, +0800 date", cna, [("範例：新台幣 - 美元匯率收盤", "中央社", t0 - 25 * 60)])
    check("Atom entries", parse(SAMPLE_ATOM, "X"), [("範例 Atom 標題", "X", t0 - 65 * 60)])
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>", "<rss><channel><item>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    st = parse(SAMPLE_STOCKS)
    m = merge([g, st, cna])
    check("merge: the story in both feeds once (full-width space too), newest first",
          [t[:7] for t, _, _ in m], ["範例標題：外銷", "範例：新台幣 ", "範例標題：台股", "範例標題：AI", "範例標題：央行",
                                     "A - B", "沒有來源也沒有"])
    check("merge limit", len(merge([g, st], 3)), 3)
    check("norm", norm("ＡＩ 伺服器，出貨！"), "ai伺服器出貨")
    check("ago", [ago(t0, x) for x in (None, t0 + 30, t0 - 59, t0 - 60, t0 - 3599, t0 - 3600, t0 - 47 * 3600,
                                       t0 - 49 * 3600)], ["", "NOW", "NOW", "1M", "59M", "1H", "47H", "2D"])
    bw = lambda s: BoxText().width(s, 13)
    check("wrap: Chinese breaks anywhere", wrap(bw, "一二三四五六七八九十", 4 * 13, 4), ["一二三四", "五六七八", "九十"])
    check("wrap: too long ends with an ellipsis", wrap(bw, "一" * 40, 4 * 13, 2), ["一" * 4, "一" * 3 + ELLIPSIS])
    check("wrap: Latin words stay whole", wrap(bw, "AB CDE FG", 35, 4), ["AB", "CDE", "FG"])
    check("wrap: a word too long for a line is cut", wrap(bw, "ABCDEFGHIJ", 35, 4), ["ABCDE", "FGHIJ"])
    check("wrap: mixed", wrap(bw, "華碩 ROG ALLY", 60, 4), ["華碩 ROG", "ALLY"])
    check("wrap: empty", wrap(bw, "", 50, 4), [])
    # quotes and colours
    lt = {}
    q = parse_twse(json.loads(SAMPLE_TWSE), lt)
    check("TWSE quote", (q["price"], q["prev"], q["time"], q["src"]), (23455.12, 23310.5, "11:02", "TWSE"))
    nt = json.loads(SAMPLE_TWSE); nt["msgArray"][0]["z"] = "-"
    check("TWSE tick without a trade keeps the last price", parse_twse(nt, lt)["price"], 23455.12)
    check("TWSE first tick without a trade: the open", parse_twse(nt, {})["price"], 23320.0)
    y = parse_yahoo(json.loads(SAMPLE_YAHOO))
    check("Yahoo quote", (y["price"], y["prev"], y["time"], y["src"]), (23101.5, 23310.5, "13:33", "YAHOO"))
    v = quote_view(q, False)
    check("up = red, arrow and percent", (v["price"], v["chg"], v["pct"], v["dir"]), ("23,455", "▲145", "0.62%", 1))
    v = quote_view(y, True)
    check("down = green", (v["chg"], v["pct"], v["dir"], v["old"]), ("▼209", "0.90%", -1, True))
    check("flat", quote_view(dict(price=100.0, prev=100.0), False)["dir"], 0)
    check("no quote", quote_view(None, False), None)
    for bad in ('{"msgArray":[]}', '{"msgArray":[{"z":"-","y":"-","o":"-"}]}', '{}'):
        try:
            parse_twse(json.loads(bad), {}); check("bad TWSE refused " + bad, "accepted", "error")
        except Exception:
            pass
    urls = []
    def fake_get(url, *a):
        urls.append(url)
        if "twse" in url:
            raise OSError("blocked")
        return SAMPLE_YAHOO.encode("utf-8")
    check("TWSE down: Yahoo", fetch_quote(fake_get, {})["src"], "YAHOO")
    check("both tried", urls, [QUOTE_TWSE, QUOTE_YAHOO])
    # market hours and polling
    mon = calendar.timegm((2026, 11, 30, 0, 0, 0)) - 8 * 3600          # Monday 00:00 Taipei
    check("market hours", [market_open(mon + h * 3600) for h in (8.9, 9, 13.49, 13.5, 24 * 5 + 10)],
          [False, True, True, False, False])
    clk = [mon + 10 * 3600]
    calls = []
    def qf():
        calls.append(clk[0])
        if len(calls) == 3:
            raise OSError("down")
        return q
    tk = Ticker(qf, lambda: clk[0])
    tk.step()
    check("ticker: first fetch, 60 s while open", (len(calls), tk.next_at - clk[0]), (1, 60))
    clk[0] += 30; tk.step()
    check("ticker: not yet", len(calls), 1)
    clk[0] += 30; tk.step(); clk[0] += 60; tk.step()
    check("ticker: error kept, data kept", (len(calls), tk.get()[0] is q, tk.get()[2], tk.next_at - clk[0]),
          (3, True, "OSError", 30))
    clk[0] = mon + 14 * 3600; tk.step()
    check("ticker: 10 minutes when shut", (len(calls), tk.get()[2], tk.next_at - clk[0]), (4, "", 600))
    # options and fetching
    got = []
    def feeds(url, *a):
        got.append(url)
        if "feedburner" in url:
            raise OSError("down")
        return (SAMPLE_STOCKS if "search" in url else SAMPLE).encode("utf-8")
    a, c = _app(BoxText(), feeds, dict(OPTS, cna=True))
    check("all feeds asked, a failing one left out", (len(a.fetch_news()), len(got)), (6, 3))
    a.opts = dict(OPTS, google=False, stocks=False, cna=True)
    try:
        a.fetch_news(); check("only failing feeds: error", "ok", "error")
    except OSError:
        pass
    a.opts = dict(OPTS, google=False, stocks=False)
    try:
        a.fetch_news(); check("no feed: error", "ok", "error")
    except ValueError:
        pass
    check("options cleaned", (clean_opts(dict(OPTS, every=7))["every"], clean_opts(dict(OPTS, every=30))["every"]),
          (15, 30))
    # rotation and keys
    data = merge([g, st])
    a, c = _app(BoxText())
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], v["quote"]), (True, "URLError", None))
    v = a.view(data, c.wall(), "", 1, (q, c.wall(), ""))
    check("first headline", (v["info"], v["old"], v["paused"], len(v["lines"]), v["src"][0], v["quote"]["dir"]),
          ("1/6 18M", False, False, 4, 48, 1))
    check("lines fit the width", all(r[0] <= TEXT_W for r in v["lines"]), True)
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, c.wall(), "", 1)["info"][:3], "1/6")
    c.t += 1
    check("then the next", a.view(data, c.wall(), "", 1)["info"], "2/6 1H")
    c.t += ROTATE_S * 5
    check("round the end", a.view(data, c.wall(), "", 1)["info"][:3], "1/6")
    a.on_key("F10")
    check("previous wraps", a.view(data, c.wall(), "", 1)["info"], "6/6")
    a.on_key("F9"); a.on_key("F9")
    check("next", a.view(data, c.wall(), "", 1)["info"][:3], "2/6")
    a.on_key("F11"); c.t += ROTATE_S * 5
    check("paused", (a.view(data, c.wall(), "", 1)["info"][:3], a.paused), ("2/6", True))
    a.on_key("F11"); c.t += ROTATE_S
    check("resumed", a.view(data, c.wall(), "", 1)["info"][:3], "3/6")
    check("a new list keeps the headline on screen", a.view([("新", "", None)] + data, c.wall(), "", 2)["info"][:3], "4/7")
    c.t += 3 * 15 * 60 + 1
    v = a.view(data, c.wall() - 3 * 15 * 60 - 1, "URLError", 3, (q, c.wall() - 3 * QUOTE_SHUT_S - 1, ""))
    check("old data is flagged", (v["old"], v["err"], v["info"][-3:], v["quote"]["old"]), (True, True, "OLD", True))
    b, c = _app(None)
    b.text_ready = True                                        # as if GDI were missing
    v2 = b.view(data, c.wall(), "", 1)
    check("without a Chinese font: ASCII fallback", (v2["lines"], v2["src"]), (None, None))
    check("fallback keeps Latin text", b.view([("ABC 新聞 123", "CNA 中央社", None)], c.wall(), "", 2)["ascii"], "ABC 123")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
    d, c = _app(Broken())
    check("a failing GDI falls back", (d.view(data, c.wall(), "", 1)["lines"], d.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    g2, c = _app()
    r = g2.view(data, c.wall(), "", 1)
    check("glyph rasters", (len(r["lines"]), len(r["lines"][0][1]), all(len(x) == r["lines"][0][0] for x in r["lines"][0][1])),
          (4, 17, True))
    check("footers fit", [smooth_width(t, 7) <= TEXT_W for t in (HINT, "NEWS.GOOGLE.COM")], [True, True])
    check("hint", HINT, "INS NEXT  INS+< BACK")
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11", "INS+1": "F9",
           "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    big = dict(price=123456.0, prev=100000.0)
    for _, sn in previews() + [("", v), ("", v2), ("", dict(v, hint=True)), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v2, ascii="A" * 200, ascii_src="SOURCE")), ("", dict(v, paused=True)),
                               ("", dict(v, quote=quote_view(big, False))), ("", dict(v, quote=None)),
                               ("", a.view(None, 0.0, "", 0, (big, 0.0, "")))]:
        render(sn)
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
    print("twbiznews sim:", "ok" if ok else "FAILED")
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
