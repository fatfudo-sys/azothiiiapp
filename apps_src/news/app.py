"""ROG AZOTH II live news ticker (Traditional Chinese).

Taiwan headlines from Google News, one at a time, up to four lines, with the news source below and the place in the
list and the time of the last update on top. The next headline comes every 8 seconds; 15 headlines are kept.
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI) and blended into the frame, because
the kit's own typeface only has Latin capitals and digits.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  INS next headline   INS+RIGHT / INS+LEFT next / previous   INS+ENTER or INS+SPACE pause / resume
  spare keys: F9 next   F10 previous   F11 pause / resume   F12 quit
Headlines: the Google News Taiwan RSS feed (news.google.com, zh-TW, no key), fetched every 5 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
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
APP = "news"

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
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next, INS+RIGHT / LEFT = next / previous, INS+ENTER / SPACE = pause
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11",
            "INS+BACKSPACE": None}
FEED = "https://news.google.com/rss?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
ROTATE_S, POLL_S, MAX_ITEMS = 8, 300, 15
ACCENT = SYS_CYAN
TITLE_PX, SOURCE_PX = 13, 12                   # font heights in pixels, as in the first version
PITCH, TEXT_W, MAX_LINES = 14, R - L + 1, 4
BOX_TOP, BOX_BOT, SOURCE_Y = 12, 70, 71
ELLIPSIS = chr(0x2026)

def fetch_feed():
    req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0",
                                                "Accept": "application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("response too large")
    return data

def parse(feed, limit=MAX_ITEMS):
    """RSS -> [(headline, source)]. Google News writes "headline - source" in the title; <source> wins when present."""
    root = xml.etree.ElementTree.fromstring(feed)
    items = []
    for it in root.iter("item"):
        t = " ".join((it.findtext("title") or "").split())
        src = " ".join((it.findtext("source") or "").split())
        if " - " in t:
            t, s2 = t.rsplit(" - ", 1)
            src = src or s2
        if t:
            items.append((t, src))
        if len(items) >= limit:
            break
    if not items:
        raise ValueError("no headlines")
    return items

def wrap(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels, character by character (Chinese has no spaces).
    More than `maxlines`: the last line ends with an ellipsis."""
    lines, cur = [], ""
    for ch in text:
        if cur and measure(cur + ch) > width:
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

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, clock_text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist          # nothing is saved: the app has no settings
        self.text, self.text_ready = text, text is not None
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.poller = Poller(lambda: parse(fetch_feed()), POLL_S, 60)
        self.idx, self.next_at, self.paused = 0, mono() + ROTATE_S, False
        self.shown, self.ver, self.n = "", -1, 0
        self.cache = {}
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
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
    def layout(self, title, src):
        """(headline lines, source) as rasters, or as ASCII text when there is no way to draw Chinese."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None, None
        key = ("layout", title, src)
        if key not in self.cache:
            try:
                lines = wrap(lambda s: self.text.width(s, TITLE_PX), title, TEXT_W, MAX_LINES)
                src_line = clip(lambda s: self.text.width(s, SOURCE_PX), src, TEXT_W)
                self.cache[key] = (tuple(self._raster(ln, TITLE_PX) for ln in lines),
                                   self._raster(src_line, SOURCE_PX) if src_line else None)
            except Exception:
                self.text = None                               # GDI failed: fall back for good
                return None, None
        return self.cache[key]
    def view(self, data, at, err, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        m, now = self.mono(), self.now()
        hint = m < self.hint_until
        if not data:
            return dict(wait=True, err=err, hint=hint)
        n = self.n = len(data)
        if ver != self.ver:                                    # a new list: stay on the headline shown if still there
            self.ver = ver
            titles = [t for t, _ in data]
            self.idx = titles.index(self.shown) if self.shown in titles else 0
        if self.paused:
            self.next_at = m + ROTATE_S
        elif m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        title, src = data[self.idx]
        self.shown = title
        lines, src_r = self.layout(title, src)
        return dict(wait=False, err=bool(err), hint=hint, i=self.idx + 1, n=n, paused=self.paused,
                    at=self.clock_text(at), old=now - at > 3 * POLL_S, lines=lines, src=src_r,
                    ascii=ascii_only(title) if lines is None else "", ascii_src=ascii_only(src) if lines is None else "")
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver)

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT = "INS NEXT  INS+< BACK"

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "NEWS", 10, 12, ACCENT, 0.17)
        csmooth(cv, "TAIWAN", 32, 12, LABEL)
        note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "NEWS.GOOGLE.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "NEWS", ACCENT, "%d/%d  %s" % (s["i"], s["n"], "OLD" if s["old"] else s["at"]),
           SYS_ORANGE if warn else LABEL2)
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
    elif s["paused"]:
        footer(cv, "PAUSED", SYS_ORANGE)
    elif s["src"] is not None:
        blit(cv, s["src"], L, SOURCE_Y, SYS_YELLOW)
    elif s["ascii_src"]:
        footer(cv, s["ascii_src"][:20], SYS_YELLOW)
    return cv

# the shape of a real Google News answer (trimmed), plus items that test the parser
SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><generator>NFE/5.0</generator><title>Google 新聞</title><link>https://news.google.com/?hl=zh-TW&amp;gl=TW</link>
<language>zh-TW</language><lastBuildDate>Wed, 02 Dec 2026 06:05:00 GMT</lastBuildDate>
<item><title>東北季風增強 北部明起轉涼有雨 氣象署提醒民眾外出注意保暖 - 範例新聞</title>
<link>https://news.google.com/rss/articles/a1?oc=5</link><guid isPermaLink="false">a1</guid>
<pubDate>Wed, 02 Dec 2026 05:40:00 GMT</pubDate><description>&lt;ol&gt;&lt;li&gt;...&lt;/li&gt;&lt;/ol&gt;</description>
<source url="https://example.com">範例新聞</source></item>
<item><title>捷運新路線今起試營運 首週免費搭乘 通勤族嘗鮮 - 範例新聞</title><pubDate>Wed, 02 Dec 2026 05:00:00 GMT</pubDate></item>
<item><title>颱風外圍環流影響 東半部及恆春半島留意豪雨 山區慎防落石坍方 民眾避免前往海邊及山區活動 各地災情持續更新中 - 範例新聞</title>
<source url="https://example.com">範例新聞</source></item>
<item><title>   </title></item>
<item><title>A - B - C</title></item>
<item><title>沒有來源的標題</title></item>
</channel></rss>"""
SAMPLE_NOW = 1796191500.0                                     # 2026-12-02 06:05 GMT, when the sample was built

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

def _app(text="glyphs"):
    c = FakeClock()
    if text == "glyphs":
        text = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    a = App(now=c.wall, mono=c.mono, text=text, clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            persist=False)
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
    data = parse(SAMPLE)
    a, c = _app()
    one = a.view(data, c.wall() - 60, "", 1)
    c.t += 2 * ROTATE_S
    a.view(data, c.wall() - 60, "", 1)
    a.on_key("F11"); a.hint_until = 0
    two = a.view(data, c.wall() - 60, "", 1)                   # the long one, paused
    a.on_key("F11"); a.on_key("F10")
    three = a.view(data, c.wall() - 60, "", 1)                 # just browsed back: the key hint shows
    return [("1_headline.png", one), ("2_long_paused.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    data = parse(SAMPLE)
    check("headlines, sources split off the title as the first version did", data,
          [("東北季風增強 北部明起轉涼有雨 氣象署提醒民眾外出注意保暖", "範例新聞"),
           ("捷運新路線今起試營運 首週免費搭乘 通勤族嘗鮮", "範例新聞"),
           ("颱風外圍環流影響 東半部及恆春半島留意豪雨 山區慎防落石坍方 民眾避免前往海邊及山區活動 各地災情持續更新中", "範例新聞"),
           ("A - B", "C"), ("沒有來源的標題", "")])
    check("limit", len(parse(SAMPLE.encode("utf-8"), 2)), 2)
    for bad in ("", "<rss><channel></channel></rss>", "<html><body>503</body></html>"):
        try:
            parse(bad); check("bad feed is refused: " + bad[:12], "accepted", "error")
        except Exception:
            pass
    bw = lambda s: BoxText().width(s, 13)
    check("wrap: Chinese breaks anywhere", wrap(bw, "一二三四五六七八九十", 4 * 13, 4), ["一二三四", "五六七八", "九十"])
    check("wrap: too long ends with an ellipsis", wrap(bw, "一" * 40, 4 * 13, 2), ["一" * 4, "一" * 3 + ELLIPSIS])
    check("wrap: a space at a break is dropped", wrap(bw, "一二 三四", 2 * 13, 4), ["一二", "三四"])
    check("wrap: empty", wrap(bw, "", 50, 4), [])
    check("clip", clip(bw, "一二三四", 30), "一二")
    a, c = _app(BoxText())
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"]), (True, "URLError"))
    v = a.view(data, c.wall(), "", 1)
    check("first headline", (v["i"], v["n"], v["at"], v["old"], v["paused"], len(v["lines"]), v["src"][0]),
          (1, 5, "14:05", False, False, 4, 48))
    check("lines fit the width", all(r[0] <= TEXT_W for r in v["lines"]), True)
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, c.wall(), "", 1)["i"], 1)
    c.t += 1
    check("then the next", a.view(data, c.wall(), "", 1)["i"], 2)
    c.t += ROTATE_S * 4
    check("round the end", a.view(data, c.wall(), "", 1)["i"], 1)
    a.on_key("F10")
    check("previous wraps", a.view(data, c.wall(), "", 1)["i"], 5)
    a.on_key("F9"); a.on_key("F9")
    check("next", a.view(data, c.wall(), "", 1)["i"], 2)
    a.on_key("F11"); c.t += ROTATE_S * 5
    check("paused", (a.view(data, c.wall(), "", 1)["i"], a.paused), (2, True))
    a.on_key("F11"); c.t += ROTATE_S
    check("resumed", a.view(data, c.wall(), "", 1)["i"], 3)
    check("a new list keeps the headline on screen", a.view([("新", "")] + data, c.wall(), "", 2)["i"], 4)
    c.t += 3 * POLL_S + 1
    v = a.view(data, c.wall() - 3 * POLL_S - 1, "URLError", 3)
    check("old data is flagged", (v["old"], v["err"]), (True, True))
    b, c = _app(None)
    b.text_ready = True                                        # as if GDI were missing
    v2 = b.view(data, c.wall(), "", 1)
    check("without a Chinese font: ASCII fallback", (v2["lines"], v2["ascii"], v2["src"]), (None, "", None))
    check("fallback keeps Latin text", b.view([("ABC 新聞 123", "CNA 中央社")], c.wall(), "", 2)["ascii"], "ABC 123")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
    d, c = _app(Broken())
    check("a failing GDI falls back", (d.view(data, c.wall(), "", 1)["lines"], d.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    g, c = _app()
    r = g.view(data, c.wall(), "", 1)
    check("glyph rasters", (len(r["lines"]), len(r["lines"][0][1]), all(len(x) == r["lines"][0][0] for x in r["lines"][0][1])),
          (4, 17, True))
    check("footers fit", [smooth_width(t, 7) <= TEXT_W for t in (HINT, "NEWS.GOOGLE.COM")], [True, True])
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+SPACE": "F11", "INS+1": "F9",
           "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", v), ("", v2), ("", dict(v, hint=True)), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v2, ascii="A" * 200, ascii_src="SOURCE"))]:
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
    print("news sim:", "ok" if ok else "FAILED")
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
