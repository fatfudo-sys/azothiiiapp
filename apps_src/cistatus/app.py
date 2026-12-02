"""ROG AZOTH II CI status -- did the latest GitHub Actions run of a few public repositories pass?

One repository per screen: PASSING, FAILING, RUNNING or NO RUNS in large print with a coloured dot, the workflow,
its branch, the run number and how long ago it was updated. A second view lists all repositories with their dots.
The repositories are the `repos` setting ("owner/name" entries in the save file, at most five). Inside the
carousel the page comes to the front for a minute when a repository that passed now fails.
Keys (only these are swallowed, normal typing is untouched):
  F9 next repository   F10 previous   F11 one / list   F12 quit
Data: the public GitHub REST API (api.github.com/repos/OWNER/NAME/actions/runs) without a key. GitHub allows 60
such requests an hour per address, so each repository is read at most every 10 minutes and the page waits when
GitHub answers "rate limited".
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.error
import urllib.request, zlib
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
APP = "cistatus"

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
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11"}
API = "https://api.github.com/repos/%s/actions/runs?per_page=1"
DEFAULT = ["python/cpython", "microsoft/vscode", "rust-lang/rust"]
MAX_REPOS = 5                                  # 5 repositories every 10 minutes = 30 of the 60 requests an hour
POLL_S, RETRY_S, TICK_S = 600, 300, 20         # age at which a repository is read again; after an error; thread tick
LIMIT_S, GONE_S, ALERT_S = 900, 6 * 3600, 60
FAILED = ("failure", "timed_out", "startup_failure")
WORDS = {"pass": "PASSING", "fail": "FAILING", "run": "RUNNING", "none": "NO RUNS"}
SHORT = {"pass": "PASS", "fail": "FAIL", "run": "RUN", "none": "NONE"}

def valid_repos(v):
    """The usable "owner/name" entries of a setting, without repeats; the default list when none is usable."""
    out = []
    for r in v if isinstance(v, list) else []:
        p = r.strip().strip("/").split("/") if isinstance(r, str) else []
        if len(p) == 2 and all(x and all(c.isascii() and (c.isalnum() or c in "-_.") for c in x) for x in p):
            if "/".join(p) not in out:
                out.append("/".join(p))
    return out[:MAX_REPOS] or list(DEFAULT)

def clean(s):
    """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                if not unicodedata.combining(ch)).upper()
    return " ".join(s.split())

def iso_time(s):
    """'2026-12-01T10:00:00Z' -> seconds since 1970, None when it is not such a text."""
    try:
        d = datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return d.replace(tzinfo=datetime.timezone.utc).timestamp()

def parse(j):
    """The answer of /actions/runs?per_page=1 -> dict(state, word, wf, branch, num, at, event).
    state: pass, fail, run (queued or in progress), other (cancelled, skipped, ...: `word` says which) or none."""
    runs = j.get("workflow_runs") if isinstance(j, dict) else None
    if not isinstance(runs, list):
        raise ValueError("not a list of runs")
    r = runs[0] if runs and isinstance(runs[0], dict) else None
    if r is None:
        return dict(state="none", word=WORDS["none"], wf="", branch="", num=None, at=None, event="")
    status, concl = r.get("status"), r.get("conclusion")
    if status == "completed" or (status is None and concl):
        state = "pass" if concl == "success" else "fail" if concl in FAILED else "other"
    else:
        state = "run"
    num = r.get("run_number")
    return dict(state=state, word=WORDS.get(state) or clean(str(concl or "unknown").replace("_", " ")) or "UNKNOWN",
                wf=clean(r.get("name")), branch=clean(r.get("head_branch")), at=iso_time(r.get("updated_at")),
                num=num if isinstance(num, int) and not isinstance(num, bool) and num >= 0 else None,
                event=clean(str(r.get("event") or "").replace("_", " ")))

def ago(secs):
    secs = max(0, int(secs))
    if secs < 3600: return "%dM" % (secs // 60)
    if secs < 2 * 86400: return "%dH" % (secs // 3600)
    return "%dD" % (secs // 86400)

def limit_wait(e, now):
    """Seconds to stay quiet after a 403/429: what GitHub asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

class Feed:
    """One entry per repository, read one at a time and never more often than POLL_S each. It also remembers
    how each repository's last finished run ended, to notice the step from passing to failing."""
    def __init__(self, repos, fetch=None):
        self.repos, self.fetch = repos, fetch or (lambda name: http_json(API % name))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.tried, self.gone, self.done = {}, {}, {}, {}
        self.err, self.limited_until, self.sel = "", 0.0, 0
        self.broke, self.serial = "", 0            # the repository that went from passing to failing, and a count
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
        self.wake.set()
    def target(self, now):
        """The repository to read now: the one on screen if it has nothing yet, else the stalest one that is due."""
        def due(name):
            if now - self.tried.get(name, -1e9) < RETRY_S or now - self.gone.get(name, -1e9) < GONE_S:
                return False
            return name not in self.data or now - self.data[name]["got"] >= POLL_S
        if now < self.limited_until:
            return None
        names = [n for n in self.repos if due(n)]
        if not names:
            return None
        shown = self.repos[self.sel % len(self.repos)]
        if shown in names and shown not in self.data:
            return shown
        return min(names, key=lambda n: self.data[n]["got"] if n in self.data else 0.0)
    def step(self, now):
        """At most one request. Returns the repository asked for, or None."""
        with self.lock:
            name = self.target(now)
        if name is None:
            return None
        try:
            d = dict(parse(self.fetch(name)), got=now)
            with self.lock:
                self.data[name] = d; self.err = ""
                self.gone.pop(name, None)
                if d["state"] in ("pass", "fail"):     # a run in progress or a cancelled one says nothing new
                    if self.done.get(name) == "pass" and d["state"] == "fail":
                        self.broke = name; self.serial += 1
                    self.done[name] = d["state"]
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.limited_until, self.err = now + limit_wait(e, now), "RATE"
                elif e.code == 404:
                    self.gone[name] = now
                else:
                    self.tried[name], self.err = now, "HTTP %d" % e.code
        except Exception as e:
            with self.lock:
                self.tried[name], self.err = now, type(e).__name__
        return name
    def _run(self):
        while True:
            self.wake.clear()
            self.step(time.time())
            self.wake.wait(TICK_S)
    def get(self):
        with self.lock:
            return dict(data=dict(self.data), err=self.err, limited_until=self.limited_until, gone=set(self.gone),
                        broke=self.broke, serial=self.serial)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"repos": list(DEFAULT), "sel": 0, "board": False}
        self.s = load_settings(d) if persist else d
        self.set_repos(self.s["repos"])
        self.feed = Feed(self.repos, fetch)
        self.feed.sel = self.s["sel"]
        self.serial, self.alert_until, self.alert_repo = 0, 0.0, ""
        self.hint_until = mono() + 8
    def set_repos(self, v):
        self.repos = valid_repos(v)
        self.s["sel"] = self.s["sel"] % len(self.repos) if 0 <= self.s["sel"] < 10 ** 6 else 0
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.repos)
            self.feed.select(self.s["sel"])
        elif key == "F11":
            self.s["board"] = not self.s["board"]
        self.alert_until = 0.0                     # any key answers the alert
        self.hint_until = self.mono() + 5
        if self.persist and key in KEYS.values():
            save_settings(self.s)
    def view(self, st, now, mono=0.0):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if st["serial"] != self.serial:            # a repository broke: show it, in red, for a minute
            self.serial = st["serial"]
            if st["broke"] in self.repos:
                self.alert_until, self.alert_repo = mono + ALERT_S, st["broke"]
                self.s["sel"] = self.repos.index(st["broke"])
                self.feed.select(self.s["sel"])
        name = self.repos[self.s["sel"]]
        d = st["data"].get(name)
        left = st["limited_until"] - now
        hint = mono < self.hint_until
        alert = (mono < self.alert_until and name == self.alert_repo and bool(d) and d["state"] == "fail")
        if self.s["board"] and not alert:
            rows = [(r.split("/")[1].upper(), st["data"][r]["state"] if r in st["data"] else "",
                     SHORT.get(st["data"][r]["state"], st["data"][r]["word"][:6]) if r in st["data"] else "--",
                     r == name) for r in self.repos]
            return dict(board=True, rows=rows, hint=hint, alert=False)
        base = dict(board=False, name=name.upper(), pos=self.s["sel"] + 1, n=len(self.repos), hint=hint, alert=alert,
                    limited=int(-(-left // 60)) if left > 0 else 0)
        if not d:
            return dict(base, wait=True, err=st["err"], gone=name in st["gone"])
        return dict(base, wait=False, state=d["state"], word=d["word"], wf=d["wf"], branch=d["branch"],
                    num="" if d["num"] is None else "#%d" % d["num"], event=d["event"],
                    when="" if d["at"] is None else "%s AGO" % ago(now - d["at"]), old=now - d["got"] > 3 * POLL_S)
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

def attention(s):
    """Inside the carousel: come to the front for a minute when a repository that passed now fails."""
    return bool(s.get("alert"))

ACCENT = SYS_TEAL
COLOURS = {"pass": SYS_GREEN, "fail": SYS_RED, "run": SYS_YELLOW, "none": GRAY1, "other": GRAY1, "": GRAY3}

def clip(s, width, size, weight=0.15):
    """The text cut at the right until it fits the width."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'."""
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def message(cv, title, color, lines):
    """A state without data: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 29, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 48 + i * 11, 7, col)

def move_hint(what):
    """The keys that move between repositories: INS+1/2 PICK inside the carousel, else the next key alone (INS NEXT)."""
    nxt, back = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
    return nxt + "/" + back[4:] + " PICK" if nxt[:4] == back[:4] == "INS+" else nxt + " " + what

def render(s):
    cv = Canvas()
    if s["board"]:                                 # every repository on its own rounded card, with its dot
        header(cv, "CI STATUS", ACCENT)
        for i, (name, state, word, sel) in enumerate(s["rows"]):
            y, col = 13 + i * 12, COLOURS.get(state, GRAY1)
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            cv.dot(L + 6.5, y + 5.5, 2.6, col)
            word = clip(word, 50, 7, 0.16)
            rsmooth(cv, word, R - 3, y + 2, 7, col if state else GRAY2, 0.16)
            fitted(cv, name, L + 13, y + 2, R - L - 21 - smooth_width(word, 7, 0.16), (8, 7), LABEL if sel else LABEL2,
                   0.17 if sel else 0.15)
        if s["hint"]:
            footer(cv, "%s  %s ONE" % (move_hint("NEXT"), ins_label("F11", INS_KEYS)))
        return cv
    hint = "%s  %s LIST" % (move_hint("NEXT"), ins_label("F11", INS_KEYS))
    if s["alert"]:                                 # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        csmooth(cv, "CI FAILED", 8, 15, BLACK, 0.18)
        size = fit_size(s["name"], R - L - 7, (10, 9, 8, 7), 0.17)
        csmooth(cv, clip(s["name"], R - L - 7, size, 0.17), 32, size, BLACK, 0.17)
        csmooth(cv, clip(s["wf"] or "WORKFLOW", R - L - 7, 8, 0.16), 48, 8, BLACK, 0.16)
        csmooth(cv, clip(" ".join(x for x in (s["branch"], s["num"]) if x), R - L - 7, 8, 0.16), 61, 8, BLACK, 0.16)
        return cv
    header(cv, "CI STATUS", ACCENT, "%d/%d" % (s["pos"], s["n"]))
    fitted(cv, s["name"], L, 14, R - L + 1, (9, 8, 7), LABEL2)
    if s["wait"]:
        if s["limited"]:
            message(cv, "RATE LIMITED", SYS_ORANGE, [("60 REQUESTS AN HOUR", LABEL2),
                                                     ("NEXT TRY IN %dM" % s["limited"], GRAY2)])
        elif s["gone"]:
            message(cv, "NOT FOUND", SYS_ORANGE, [("CHECK THE REPOS SETTING", LABEL2)])
        elif s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("API.GITHUB.COM", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        return cv
    if s["old"]:
        cv.rect(R - 44, 0, 45, 12, BLACK)
        rsmooth(cv, "LIMITED" if s["limited"] else "OLD", R, 2, 8, SYS_ORANGE, 0.14)
    col = COLOURS.get(s["state"], GRAY1)
    size = fit_size(s["word"], R - L - 14, range(16, 8, -1), 0.17)
    word = clip(s["word"], R - L - 14, size, 0.17)
    cv.dot(L + 5.5, 37, 4.5, col)
    draw_smooth(cv, word, L + 15, 37 - size // 2, size, col, 0.17)
    if s["state"] == "none":
        draw_smooth(cv, "NO WORKFLOW HAS RUN", L, 52, 7, GRAY1)
    else:
        fitted(cv, s["wf"] or "WORKFLOW", L, 50, R - L + 1, (8, 7), LABEL, 0.16)
        w = smooth_width(s["num"], 8)
        rsmooth(cv, s["num"], R, 63, 8, LABEL2)
        fitted(cv, s["branch"], L, 63, R - L - 4 - w, (8, 7), LABEL2)
    footer(cv, hint if s["hint"] else clip(" ".join(x for x in (s["when"], s["event"]) if x), R - L + 1, 7),
           GRAY1 if s["hint"] else LABEL2)
    return cv

# the documented shape of an answer (trimmed to the fields the page reads, plus a few it must ignore)
def _run(concl="success", status="completed", name="Tests", branch="main", num=48211, at="2026-12-02T07:46:00Z",
         event="push", **more):
    return dict({"id": 99, "name": name, "head_branch": branch, "run_number": num, "event": event, "status": status,
                 "conclusion": concl, "updated_at": at, "html_url": "https://github.com/x/y/actions/runs/99"}, **more)

def _runs(*runs):
    return {"total_count": len(runs), "workflow_runs": list(runs)}

T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
SAMPLE = {"python/cpython": _runs(_run()),
          "microsoft/vscode": _runs(_run(None, "in_progress", "Code OSS CI", "release/1.108", 91530,
                                         "2026-12-02T07:58:30Z", "pull_request")),
          "rust-lang/rust": _runs(_run("failure", name="CI", branch="auto", num=160233, at="2026-12-02T05:10:00Z"))}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(answers=None, **kw):
    """An app whose requests are answered from `answers` (name -> JSON, or an exception to raise)."""
    f = FakeTime()
    asked = []
    answers = dict(SAMPLE) if answers is None else answers
    def fetch(name):
        asked.append(name)
        v = answers.get(name)
        if isinstance(v, Exception):
            raise v
        return v
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
    a.s.update(kw)
    a.set_repos(a.s["repos"])
    a.feed.repos, a.feed.sel = a.repos, a.s["sel"]
    a.hint_until = 0
    return a, f, answers

def _http(code, headers=None):
    return urllib.error.HTTPError("https://api.github.com/", code, "x", headers or {}, None)

def _load(a, f, n=3):
    for _ in range(n):
        a.feed.step(f.now())

def previews():
    a, f, _ = _app()
    _load(a, f)
    one = a.snapshot()
    b, f, _ = _app(board=True, sel=1, repos=DEFAULT + ["torvalds/linux", "golang/go"])
    b.feed.fetch = lambda name: SAMPLE.get(name) or (_runs() if name == "torvalds/linux" else _runs(_run("cancelled")))
    _load(b, f, 5)
    two = b.snapshot()
    c, f, answers = _app()
    _load(c, f)
    c.snapshot()
    answers["python/cpython"] = _runs(_run("failure", num=48212, at="2026-12-02T08:09:00Z"))
    f.go(POLL_S); _load(c, f)
    three = c.snapshot()
    return [("1_passing.png", one), ("2_list.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("repos setting", valid_repos(["a/b", " a/b ", "bad", "x/y/z", 5, "A-1/b_c.d", "sp ace/x", "/x", ""]),
          ["a/b", "A-1/b_c.d"])
    check("no usable entry: the default list", (valid_repos(None), len(valid_repos(["a/b%d" % i for i in range(20)]))),
          (DEFAULT, MAX_REPOS))
    d = parse(SAMPLE["python/cpython"])
    check("parse", (d["state"], d["word"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
          ("pass", "PASSING", "TESTS", "MAIN", 48211, T0 - 840, "PUSH"))
    states = [parse(_runs(_run(c, st)))["state"] for c, st in (
        ("success", "completed"), ("failure", "completed"), ("timed_out", "completed"), ("startup_failure", "completed"),
        ("cancelled", "completed"), ("skipped", "completed"), (None, "queued"), (None, "in_progress"), (None, "waiting"),
        (None, "completed"), ("success", None), (None, None))]
    check("states", states, ["pass", "fail", "fail", "fail", "other", "other", "run", "run", "run", "other", "pass", "run"])
    check("words", [parse(_runs(_run(c)))["word"] for c in ("cancelled", "action_required", None, 7)],
          ["CANCELLED", "ACTION REQUIRED", "UNKNOWN", "7"])
    check("no runs", (parse(_runs())["state"], parse({"workflow_runs": [None]})["state"], parse(_runs())["word"]),
          ("none", "none", "NO RUNS"))
    d = parse(_runs({"name": "D\u00e9ploiement \u2714 [prod]", "head_branch": None, "run_number": "12", "updated_at": 5}))
    check("odd and missing fields", (d["state"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
          ("run", "DEPLOIEMENT PROD", "", None, None, ""))
    for bad in ({}, [], None, {"message": "Not Found"}, {"workflow_runs": {}}, "x"):
        try:
            parse(bad); check("not a run list raises", bad, "ValueError")
        except ValueError:
            pass
    check("ago", [ago(x) for x in (-5, 59, 3599, 3600, 47 * 3600, 48 * 3600)], ["0M", "0M", "59M", "1H", "47H", "2D"])
    # the feed: one request per step, the repository on screen first, then nothing for ten minutes
    a, f, answers = _app(sel=2)
    asked = []
    inner = a.feed.fetch
    a.feed.fetch = lambda name: (asked.append(name), inner(name))[1]
    w = a.snapshot()
    check("nothing yet", (w["wait"], w["err"], w["name"], w["pos"], w["n"], attention(w)),
          (True, "", "RUST-LANG/RUST", 3, 3, False))
    for _ in range(5):
        a.feed.step(f.now()); f.go(TICK_S)
    check("on-screen first, each one once", asked, ["rust-lang/rust", "python/cpython", "microsoft/vscode"])
    v = a.snapshot()
    check("card", (v["state"], v["word"], v["wf"], v["branch"], v["num"], v["when"], v["event"], v["old"], v["alert"]),
          ("fail", "FAILING", "CI", "AUTO", "#160233", "2H AGO", "PUSH", False, False))
    check("failing at the first load is no alert", attention(v), False)
    for _ in range(175):                                   # nearly an hour of ticks
        a.feed.step(f.now()); f.go(TICK_S)
    check("at most six requests an hour per repository", len(asked) <= 3 + 6 * 3, True)
    # attention: only the step from passing to failing, for a minute, and a key answers it
    a, f, answers = _app()
    _load(a, f); a.snapshot()
    answers["python/cpython"] = _runs(_run(None, "in_progress", num=48212))
    f.go(POLL_S); _load(a, f)
    v = a.snapshot()
    check("a run in progress", (v["state"], v["word"], attention(v)), ("run", "RUNNING", False))
    answers["python/cpython"] = _runs(_run("failure", num=48212))
    answers["microsoft/vscode"] = _runs(_run("failure", num=91530))
    a.on_key("F9"); a.on_key("F11"); a.hint_until = 0
    f.go(POLL_S); _load(a, f)
    v = a.snapshot()
    check("passing, running, failing: attention, and it is the one shown, even from the list",
          (v["board"], v["name"], v["state"], attention(v)), (False, "PYTHON/CPYTHON", "fail", True))
    check("the one that only ran before does not count", a.feed.serial, 1)
    f.go(ALERT_S - 1); check("for a minute", attention(a.snapshot()), True)
    f.go(1); v = a.snapshot(); check("then no longer, back in the list", (attention(v), v["board"]), (False, True))
    f.go(POLL_S); _load(a, f); check("not again while it keeps failing", attention(a.snapshot()), False)
    answers["python/cpython"] = _runs(_run("cancelled", num=48213))
    f.go(POLL_S); _load(a, f)
    answers["python/cpython"] = _runs(_run("success", num=48214))
    f.go(POLL_S); _load(a, f); check("fixed: no alert", attention(a.snapshot()), False)
    answers["python/cpython"] = _runs(_run("timed_out", num=48215))
    f.go(POLL_S); _load(a, f); check("broken again: alert", attention(a.snapshot()), True)
    a.on_key("F10"); check("a key answers the alert", attention(a.snapshot()), False)
    # keys
    k, f, _ = _app()
    _load(k, f)
    k.on_key("F9"); check("next", (k.s["sel"], k.feed.sel, k.snapshot()["name"], k.snapshot()["hint"]),
                          (1, 1, "MICROSOFT/VSCODE", True))
    k.on_key("F10"); k.on_key("F10"); check("previous wraps", k.s["sel"], 2)
    k.on_key("F11"); b = k.snapshot()
    check("list", (b["board"], b["rows"]), (True, [("CPYTHON", "pass", "PASS", False), ("VSCODE", "run", "RUN", False),
                                                  ("RUST", "fail", "FAIL", True)]))
    f.go(6); check("the hint goes away", k.snapshot()["hint"], False)
    k.on_key("F11"); check("and back", k.snapshot()["board"], False)
    # rate limit and other failures
    c, f, _ = _app({"python/cpython": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))})})
    c.feed.step(f.now()); w1 = c.snapshot()
    check("rate limited", (w1["wait"], w1["err"], w1["limited"]), (True, "RATE", 20))
    f.go(600); check("no request while limited", (c.feed.step(f.now()), c.snapshot()["limited"]), (None, 10))
    check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(403), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": str(T0 + 99999)}), T0)), (60.0, 900.0, 3600.0))
    c, f, answers = _app()
    _load(c, f)
    for r in DEFAULT:
        answers[r] = _http(429)
    f.go(POLL_S); _load(c, f); v2 = c.snapshot()
    check("old status stays while limited", (v2["wait"], v2["word"], v2["old"], v2["limited"]), (False, "PASSING", False, 15))
    f.go(3 * POLL_S); v2 = c.snapshot(); check("and is marked old", (v2["old"], attention(v2)), (True, False))
    e, f, _ = _app({"python/cpython": _http(404), "microsoft/vscode": OSError("down"), "rust-lang/rust": {"x": 1}})
    e.feed.step(f.now()); w2 = e.snapshot()
    check("not found", (w2["wait"], w2["gone"], w2["err"]), (True, True, ""))
    e.on_key("F9"); e.feed.step(f.now()); w3 = e.snapshot()
    check("offline", (w3["wait"], w3["gone"], w3["err"]), (True, False, "OSError"))
    e.on_key("F9"); e.feed.step(f.now()); w4 = e.snapshot()
    check("bad answer", (w4["wait"], w4["err"]), (True, "ValueError"))
    e.on_key("F11"); eb = e.snapshot()
    check("list without data", [r[1:3] for r in eb["rows"]], [("", "--")] * 3)
    long, f, _ = _app({"some-very-long-owner/a-very-long-repository-name": _runs(_run(
        "action_required", name="Build, test and publish the nightly packages", branch="dependabot/npm/very-long-branch",
        num=1234567, event="workflow_dispatch"))}, repos=["some-very-long-owner/a-very-long-repository-name"])
    long.feed.step(f.now()); lv = long.snapshot()
    long.on_key("F11"); lb = long.snapshot()
    n = parse(_runs())
    nv = dict(v2, state="none", word=n["word"], wf="", branch="", num="", when="", event="")
    for sn in [x[1] for x in previews()] + [v, v2, w, w1, w2, w3, w4, b, eb, lv, lb, nv, dict(lv, hint=True, old=True),
                                           dict(lv, alert=True), dict(lv, alert=True, wf="", branch="", num=""),
                                           dict(b, hint=True), dict(w1, hint=True), dict(v2, limited=3)]:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("cistatus sim:", "ok" if ok else "FAILED")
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
